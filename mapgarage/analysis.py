import secrets

from flask import Blueprint, current_app, jsonify, render_template, request, session

from .ecu import validate_id
from .identification import identify
from .performance import REFERENCES, curve, estimate, reference_curve

bp = Blueprint("analysis", __name__)


def analyzed_record(digest):
    validate_id(digest)
    store = current_app.extensions["storage"]
    record = store.get_ecu(digest)
    if record and "ecu_identity" not in record:
        stream = store.open_ecu(digest)
        try:
            record["ecu_identity"] = identify(stream, record)
        finally:
            stream.close()
    return record


def candidates(record):
    if record.get("ecu_identity", {}).get("fuel_hint") not in (None, "petrol"):
        return []
    return [
        r
        for r in REFERENCES
        if r["make"] == record.get("vehicle_make") and r["model"] == record.get("vehicle_model")
    ]


@bp.get("/ecu/<digest>/analysis")
def page(digest):
    record = analyzed_record(digest)
    if not record:
        return "Fichier ECU introuvable.", 404
    session.setdefault("csrf_token", secrets.token_hex(32))
    return render_template("analysis.html", record=record, csrf_token=session["csrf_token"])


@bp.get("/api/ecu/<digest>/analysis")
def analysis(digest):
    record = analyzed_record(digest)
    if not record:
        return jsonify(error="Fichier ECU introuvable."), 404
    result = estimate(record)
    if result:
        result["container_sha256"] = digest
    return jsonify(
        id=digest,
        filename=record["filename"],
        identity=record["ecu_identity"],
        theoretical_curve=result,
        reference_candidates=candidates(record),
        related_definitions=current_app.extensions["storage"].related_ecu_definitions(record),
        reference_notice="Candidats par véhicule seulement : année, moteur et variante doivent être confirmés. Aucune correspondance firmware validée.",
    )


@bp.post("/api/ecu/<digest>/performance")
def simulate(digest):
    record = analyzed_record(digest)
    if not record:
        return jsonify(error="Fichier ECU introuvable."), 404
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("Paramètres de simulation JSON attendus.")
    if "reference_id" in data:
        if not isinstance(data["reference_id"], str) or data["reference_id"] not in {
            r["id"] for r in candidates(record)
        }:
            raise ValueError(
                "Cette référence ne correspond pas au véhicule classé. Utilisez les paramètres manuels si le classement est inconnu."
            )
        result = reference_curve(data["reference_id"])
    else:
        parameters = data.get("parameters")
        if not isinstance(parameters, dict):
            raise ValueError("Renseignez les caractéristiques nominales du moteur.")
        result = curve(
            parameters,
            assumptions=[
                "Caractéristiques fournies manuellement, non vérifiées contre le firmware.",
                "Interpolation de couple et plateaux de puissance ; montée basse et décroissance haute supposées.",
            ],
        )
    result["container_sha256"] = digest
    return jsonify(result)
