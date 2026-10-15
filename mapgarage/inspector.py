from flask import Blueprint, current_app, jsonify, render_template, request

from .assets import classify_asset
from .binary import MAX_BYTES, decode_region, member_id, read_archive
from .ecu import validate_id

bp = Blueprint("inspector", __name__)


def source(digest):
    validate_id(digest)
    store = current_app.extensions["storage"]
    record = store.get_ecu(digest)
    if not record:
        return None, None
    if record.get("viewer_available") is False:
        raise ValueError(record["asset_notice"])
    stream = store.open_ecu(digest)
    try:
        data = stream.read(MAX_BYTES + 1)
    finally:
        stream.close()
    if len(data) > MAX_BYTES:
        raise ValueError("Fichier trop volumineux pour le visualiseur (maximum 16 Mo).")
    return record, data


@bp.get("/ecu/<digest>")
def page(digest):
    validate_id(digest)
    record = current_app.extensions["storage"].get_ecu(digest)
    if not record:
        return "Fichier ECU introuvable.", 404
    return render_template("inspector.html", record=record)


@bp.get("/api/ecu/<digest>/sources")
def sources(digest):
    record, data = source(digest)
    if not record:
        return jsonify(error="Fichier ECU introuvable."), 404
    archive = read_archive(data)
    return jsonify(kind=archive["kind"], entries=archive["entries"], size_bytes=len(data))


@bp.get("/api/ecu/<digest>/region")
def region(digest):
    record, data = source(digest)
    if not record:
        return jsonify(error="Fichier ECU introuvable."), 404
    archive = read_archive(data, member_id(request.args.get("member")))
    if archive["content"] is None:
        raise ValueError("Sélectionnez d’abord un fichier dans l’archive.")
    name = archive["member_name"] or record["filename"]
    asset = classify_asset(name, archive["content"][:64], len(archive["content"]))
    if not asset["viewer_available"]:
        raise ValueError(asset["asset_notice"])
    result = decode_region(archive["content"], request.args)
    result["member_name"] = archive["member_name"]
    result["container_sha256"] = digest
    result["format_notice"] = None
    return jsonify(result)
