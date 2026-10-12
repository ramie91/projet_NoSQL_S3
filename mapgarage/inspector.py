from flask import Blueprint, current_app, jsonify, render_template, request
from .binary import MAX_BYTES, read_archive, member_id, decode_region
from .ecu import validate_id

bp = Blueprint("inspector", __name__)


def source(digest):
    validate_id(digest)
    store = current_app.extensions["storage"]
    record = store.get_ecu(digest)
    if not record:
        return None, None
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
    result = decode_region(archive["content"], request.args)
    result["member_name"] = archive["member_name"]
    result["container_sha256"] = digest
    name = archive["member_name"] or record["filename"]
    if name.lower().endswith((".bdmtogo", ".ols", ".kp")):
        result["format_notice"] = "Nom associé à un format WinOLS/BDM propriétaire : affichage des octets du conteneur, sans conversion en image ECU ni import de définitions."
    else:
        result["format_notice"] = None
    return jsonify(result)
