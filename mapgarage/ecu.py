import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, send_file
from redis.exceptions import RedisError

from .assets import classify_asset
from .identification import identify
from .vehicles import infer_vehicle

bp = Blueprint("ecu", __name__)
READ_TYPES = {"full_bdm", "bdm", "obd", "unspecified"}
MAX_FILE = 16 * 1024 * 1024
MAX_IMPORT_FILE = 512 * 1024 * 1024


def validate_id(digest):
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Identifiant SHA-256 invalide.")


def describe(
    stream,
    filename,
    read_type="unspecified",
    source_group="Upload",
    source_path="",
    *,
    max_size=MAX_FILE,
):
    if read_type not in READ_TYPES:
        raise ValueError("Type de lecture invalide.")
    if not filename or len(filename) > 255:
        raise ValueError("Nom de fichier invalide.")
    checksum = hashlib.sha256()
    size = 0
    header = b""
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        if not header:
            header = chunk[:64]
        size += len(chunk)
        if size > max_size:
            raise ValueError(
                f"Fichier ECU trop volumineux (maximum {max_size // (1024 * 1024)} Mio)."
            )
        checksum.update(chunk)
    if size < 512:
        raise ValueError("Fichier ECU trop petit (minimum 512 octets).")
    stream.seek(0)
    record = {
        "id": checksum.hexdigest(),
        "sha256": checksum.hexdigest(),
        "filename": filename,
        "size_bytes": size,
        "extension": Path(filename).suffix.lower() or "[none]",
        "read_type": read_type,
        "source_group": source_group[:100],
        "source_path": source_path[:4096],
        "classification_basis": "declared filename/path; not verified ECU content",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "redis_synced": False,
    }
    record.update(infer_vehicle(record))
    record.update(classify_asset(filename, header, size))
    record["ecu_identity"] = identify(stream, record)
    return record


def persist(stream, metadata):
    store = current_app.extensions["storage"]
    created = store.insert_ecu(stream, metadata)
    record = store.get_ecu(metadata["id"])
    store.sync_ecu(record)
    return created


@bp.get("/api/ecu")
def catalog():
    query = request.args.get("q", "").strip()
    read_type = request.args.get("read_type", "")
    if len(query) > 100 or (read_type and read_type not in READ_TYPES):
        raise ValueError("Filtre invalide.")
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        raise ValueError("Page invalide.")
    if not 1 <= page <= 100000:
        raise ValueError("Page invalide.")
    make, model = request.args.get("make", ""), request.args.get("model", "")
    if len(make) > 100 or len(model) > 100 or (model and not make):
        raise ValueError("Choisissez une marque avant le modèle.")
    return jsonify(current_app.extensions["storage"].list_ecu(query, read_type, page, make, model))


@bp.get("/api/ecu/stats")
def stats():
    return jsonify(current_app.extensions["storage"].ecu_stats())


@bp.get("/api/ecu/<digest>")
def details(digest):
    validate_id(digest)
    store = current_app.extensions["storage"]
    record = store.get_ecu(digest)
    if not record:
        return jsonify(error="Fichier ECU introuvable."), 404
    stream = store.open_ecu(digest)
    try:
        record["header_hex"] = stream.read(64).hex(" ")
    finally:
        stream.close()
    return jsonify(record)


@bp.get("/api/ecu/<digest>/download")
def download(digest):
    validate_id(digest)
    store = current_app.extensions["storage"]
    record = store.get_ecu(digest)
    if not record:
        return jsonify(error="Fichier ECU introuvable."), 404
    stream = store.open_ecu(digest)
    response = send_file(
        stream,
        mimetype="application/octet-stream",
        as_attachment=True,
        download_name=record["filename"],
        etag=digest,
    )
    response.content_length = record["size_bytes"]
    response.call_on_close(stream.close)
    return response


@bp.post("/api/ecu")
def upload():
    file = request.files.get("file")
    if not file or not file.filename:
        raise ValueError("Sélectionnez un fichier ECU.")
    # Le nom est affiché et transmis en pièce jointe, jamais utilisé comme chemin serveur.
    filename = file.filename.replace("\\", "/").split("/")[-1]
    metadata = describe(file.stream, filename, request.form.get("read_type", "unspecified"))
    try:
        created = persist(file.stream, metadata)
    except RedisError:
        return jsonify(
            id=metadata["id"],
            pending=True,
            message="Fichier sauvegardé dans MongoDB ; événement Redis en attente.",
        ), 202
    from . import socketio

    socketio.emit("ecu_imported", {"id": metadata["id"], "filename": filename})
    return jsonify(id=metadata["id"], duplicate=not created), 201 if created else 200


@bp.get("/api/ecu/vehicles")
def vehicle_options():
    make = request.args.get("make", "")
    if len(make) > 100:
        raise ValueError("Marque invalide.")
    return jsonify(current_app.extensions["storage"].vehicle_options(make))
