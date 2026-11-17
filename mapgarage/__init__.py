import hmac
import os
import secrets
from datetime import datetime, timezone
from uuid import UUID, uuid4

from flask import Flask, jsonify, render_template, request, session
from flask_socketio import SocketIO, join_room, leave_room, rooms
from pymongo.errors import PyMongoError
from redis.exceptions import RedisError
from werkzeug.exceptions import RequestEntityTooLarge

from .analysis import bp as analysis_bp
from .calibration_web import AnalysisCache
from .calibration_web import bp as calibration_bp
from .cli import register_cli
from .ecu import bp as ecu_bp
from .inspector import bp as inspector_bp
from .s3 import BlobStorageError
from .storage import Storage
from .validation import validate_carto, validate_comment

socketio = SocketIO(async_mode="threading", max_http_buffer_size=65536)


def create_app(storage=None, testing=False):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
        MAX_CONTENT_LENGTH=20 * 1024 * 1024,
        TESTING=testing,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower() == "true",
    )
    app.extensions["storage"] = storage or Storage.from_env()
    app.extensions["calibration_cache"] = AnalysisCache()
    socketio.init_app(
        app,
        message_queue=os.getenv("REDIS_URL", "redis://localhost:6379/0")
        if storage is None
        else None,
    )
    for blueprint in (ecu_bp, inspector_bp, analysis_bp, calibration_bp):
        app.register_blueprint(blueprint)
    register_cli(app)

    @app.before_request
    def csrf_check():
        if request.method == "POST":
            if request.path != "/api/ecu" and (request.content_length or 0) > 256 * 1024:
                raise RequestEntityTooLarge()
            expected = session.get("csrf_token", "")
            actual = request.headers.get("X-CSRF-Token", "")
            if not expected or not hmac.compare_digest(expected, actual):
                return jsonify(error="Session expirée. Rechargez la page."), 403

    @app.get("/")
    def home():
        session.setdefault("csrf_token", secrets.token_hex(32))
        return render_template("index.html", csrf_token=session["csrf_token"])

    @app.get("/vehicles")
    def vehicles():
        session.setdefault("csrf_token", secrets.token_hex(32))
        return render_template("vehicles.html", csrf_token=session["csrf_token"])

    @app.get("/health")
    def health():
        state = app.extensions["storage"].health()
        return jsonify(state), 200 if all(state.values()) else 503

    @app.get("/api/cartos")
    def cartos():
        return jsonify(app.extensions["storage"].list_cartos())

    @app.post("/api/cartos")
    def create_carto():
        data = validate_carto(request.get_json(silent=True))
        data.update(
            id=str(uuid4()), created_at=datetime.now(timezone.utc).isoformat(), redis_synced=False
        )
        store = app.extensions["storage"]
        store.insert_carto(data)
        try:
            store.sync_carto(data)
        except RedisError:
            app.logger.warning("Cartographie %s en attente de synchronisation Redis", data["id"])
            return jsonify(
                id=data["id"],
                pending=True,
                message="Enregistrée dans MongoDB. Synchronisation Redis en attente.",
            ), 202
        data["redis_synced"] = True
        socketio.emit("carto_created", {"id": data["id"], "name": data["name"]})
        return jsonify(data), 201

    def get_carto(carto_id):
        try:
            UUID(carto_id)
        except ValueError:
            raise ValueError("Identifiant de cartographie invalide.")
        return app.extensions["storage"].get_carto(carto_id)

    @app.get("/api/cartos/<carto_id>/comments")
    def comments(carto_id):
        if not get_carto(carto_id):
            return jsonify(error="Cartographie introuvable."), 404
        return jsonify(app.extensions["storage"].comments(carto_id))

    @app.post("/api/cartos/<carto_id>/comments")
    def create_comment(carto_id):
        if not get_carto(carto_id):
            return jsonify(error="Cartographie introuvable."), 404
        data = validate_comment(request.get_json(silent=True))
        comment = {**data, "created_at": datetime.now(timezone.utc).isoformat()}
        comment["id"] = app.extensions["storage"].add_comment(carto_id, comment)
        socketio.emit("comment_added", {**comment, "carto_id": carto_id}, to=carto_id)
        return jsonify(comment), 201

    @socketio.on("watch_carto")
    def watch_carto(data):
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            return {"error": "Identifiant invalide."}
        try:
            if not get_carto(data["id"]):
                return {"error": "Cartographie introuvable."}
            # Une seule cartographie suivie par connexion.
            for room in rooms():
                if room != request.sid:
                    leave_room(room)
            join_room(data["id"])
            return {"ok": True}
        except (ValueError, PyMongoError):
            return {"error": "Cartographie indisponible."}

    @app.errorhandler(ValueError)
    def bad_request(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(PyMongoError)
    @app.errorhandler(RedisError)
    @app.errorhandler(BlobStorageError)
    def unavailable(error):
        app.logger.error("Stockage indisponible: %s", type(error).__name__)
        return jsonify(
            error="Un service de stockage est indisponible. Réessayez dans quelques instants."
        ), 503

    @app.errorhandler(413)
    def too_large(error):
        return jsonify(
            error="Requête trop volumineuse (JSON : 256 Ko ; formulaire ECU : 20 Mo)."
        ), 413

    return app


def start_reconciler(app):
    def run():
        with app.app_context():
            while True:
                try:
                    store = app.extensions["storage"]
                    store.ensure_indexes()
                    store.index_vehicles()
                    for carto in store.pending_cartos():
                        store.sync_carto(carto)
                        socketio.emit("carto_created", {"id": carto["id"], "name": carto["name"]})
                    for record in store.pending_ecu():
                        store.sync_ecu(record)
                        socketio.emit(
                            "ecu_imported", {"id": record["id"], "filename": record["filename"]}
                        )
                except (PyMongoError, RedisError):
                    app.logger.warning("Synchronisation différée : stockage indisponible")
                socketio.sleep(5)

    socketio.start_background_task(run)
