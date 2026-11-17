"""Atelier de lecture sémantique : sources immuables, associations traçables et exports."""

import csv
import hashlib
import io
import json
import math
import re
import secrets
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, current_app, jsonify, render_template, request, send_file, session

from .calibration_profiles import REFERENCE_PAIRS
from .diagnostics import obd_code, parse_odx
from .ecu import validate_id
from .s3 import BlobStorageError

bp = Blueprint("calibration", __name__)
MAX_SOURCE_BYTES = 16 * 1024 * 1024
PAGE_SIZE = 100


class AnalysisCache:
    """Deux définitions et deux images ; un seul parsing lourd à la fois par processus."""

    def __init__(self):
        self.lock = threading.RLock()
        self.items = {
            "definition": OrderedDict(),
            "image": OrderedDict(),
            "odx": OrderedDict(),
            "dtc": OrderedDict(),
        }

    def get(self, kind, key, loader):
        with self.lock:
            cache = self.items[kind]
            if key not in cache:
                cache[key] = loader()
                while len(cache) > 2:
                    cache.popitem(last=False)
            cache.move_to_end(key)
            return cache[key]


def cache():
    return current_app.extensions["calibration_cache"]


def store():
    return current_app.extensions["storage"]


def record_for(digest):
    validate_id(digest)
    record = store().get_ecu(digest)
    if record is None:
        from werkzeug.exceptions import NotFound

        raise NotFound("Fichier ECU introuvable.")
    return record


def read_source(record):
    if not 0 < record["size_bytes"] <= MAX_SOURCE_BYTES:
        raise ValueError("L’atelier accepte des sources de 16 Mio maximum.")
    with store().open_ecu(record["id"]) as stream:
        data = stream.read(MAX_SOURCE_BYTES + 1)
    if len(data) != record["size_bytes"] or hashlib.sha256(data).hexdigest() != record["id"]:
        raise BlobStorageError("Le contenu ne correspond pas à la source attendue.")
    return data


def definition_for(digest):
    from .calibration import parse_a2l

    record = record_for(digest)
    if Path(record["filename"]).suffix.lower() != ".a2l":
        raise ValueError("Sélectionnez une définition A2L.")
    return record, cache().get("definition", digest, lambda: parse_a2l(read_source(record)))


def image_for(digest, base):
    from .memory import load_image

    record = record_for(digest)
    if record.get("asset_type") not in ("binary", "firmware_text"):
        raise ValueError("Sélectionnez une lecture BIN, Intel HEX ou Motorola S-record.")
    image = cache().get(
        "image", (digest, base), lambda: load_image(read_source(record), record["filename"], base)
    )
    return record, image


def parameter_integer(value, label, minimum=0, maximum=0xFFFFFFFF):
    if isinstance(value, bool):
        raise ValueError(f"{label} : entier attendu.")
    text = str(value)
    if not re.fullmatch(r"-?(?:0[xX][0-9a-fA-F]+|[0-9]+)", text):
        raise ValueError(f"{label} : entier décimal ou hexadécimal attendu.")
    number = int(text, 16 if "x" in text.lower() else 10)
    if not minimum <= number <= maximum:
        raise ValueError(f"{label} : valeur hors limites.")
    return number


def page_number():
    return parameter_integer(request.args.get("page", "1"), "Page", 1, 100_000)


def search_text():
    query = request.args.get("q", "").strip()
    if len(query) > 100:
        raise ValueError("La recherche est limitée à 100 caractères.")
    return query


def reference_pair(digest):
    return next((pair for pair in REFERENCE_PAIRS if pair["firmware_id"] == digest), None)


def selection(digest, options=None):
    options = request.args if options is None else options
    saved = store().calibration_link(digest) or {}
    profile = reference_pair(digest) or {}
    definition_id = (
        options.get("definition")
        or options.get("definition_id")
        or saved.get("definition_id")
        or profile.get("definition_id")
    )
    if not isinstance(definition_id, str):
        raise ValueError("Sélectionnez la définition A2L correspondant à cette lecture.")
    base = parameter_integer(
        options.get("base", options.get("base_address", saved.get("base_address", 0))), "Base BIN"
    )
    shift = parameter_integer(
        options.get("shift", options.get("address_shift", saved.get("address_shift", 0))),
        "Décalage des adresses",
        -0xFFFFFFFF,
    )
    definition_record, description = definition_for(definition_id)
    record, image = image_for(digest, base)
    return record, image, definition_record, description, base, shift


def matching(description, image, shift):
    identity = description.get("identity", {})
    epk, address = identity.get("epk"), identity.get("epk_address")
    result = {
        "status": "unverified",
        "expected_epk": epk,
        "address": None,
        "observed_epk": None,
        "notice": "Association non validée par un identifiant EPK en mémoire.",
    }
    if not epk or address is None:
        return result
    try:
        expected = epk.encode("latin-1")
        if not 0 < len(expected) <= 512:
            return result
        result["address"] = address + shift
        observed = image.read(address + shift, len(expected))
        result["observed_epk"] = observed.decode("latin-1")
    except (ValueError, UnicodeError):
        result["status"] = "epk_unmapped"
        result["notice"] = "L’adresse EPK de la définition n’est pas lisible dans cette image."
        return result
    if observed == expected:
        result["status"] = "epk_match"
        result["notice"] = (
            "EPK concordant à l’adresse déclarée. Cela établit un indice structurel ; l’authenticité OEM et les signatures du firmware ne sont pas vérifiées."
        )
    else:
        result["status"] = "epk_mismatch"
        result["notice"] = "L’EPK de la définition diffère de celui lu dans le firmware."
    return result


def provenance(record, definition_record, description, image, base, shift):
    return {
        "firmware_id": record["id"],
        "definition_id": definition_record["id"],
        "firmware_filename": record["filename"],
        "definition_filename": definition_record["filename"],
        "base_address": base,
        "address_shift": shift,
        "matching": matching(description, image, shift),
        "read_only": True,
        "measured": False,
    }


def decode(context, name):
    from .calibration import decode_characteristic

    record, image, definition_record, description, base, shift = context
    if not isinstance(name, str) or not 0 < len(name) <= 512:
        raise ValueError("Nom de paramètre A2L invalide.")
    if matching(description, image, shift)["status"] == "epk_mismatch":
        raise ValueError(
            "Lecture sémantique refusée : les identifiants EPK diffèrent. Sélectionnez une autre définition."
        )
    result = decode_characteristic(description, name, image, address_shift=shift)
    result["storage_values"] = result["values"]
    result["storage_raw_values"] = result["raw_values"]
    result["values"] = [value for row in result["matrix"] for value in row]
    result["raw_values"] = [value for row in result["raw_matrix"] for value in row]
    result["value_order"] = "row_major_y_x"
    result["browser_values"] = browser_numbers(result["values"])
    result["browser_raw_values"] = browser_numbers(result["raw_values"])
    for axis in result["axes"]:
        axis["browser_values"] = browser_numbers(axis["values"])
    result["provenance"] = provenance(record, definition_record, description, image, base, shift)
    return result


def browser_numbers(values):
    """Preserve large integer digits in the UI; JSON/CSV retain their numeric source types."""
    return [
        str(value) if isinstance(value, int) and abs(value) > 2**53 - 1 else value
        for value in values
    ]


@bp.get("/calibration")
def landing():
    return render_template("calibration_catalog.html")


@bp.get("/api/calibration/catalog")
def catalog():
    kind = request.args.get("kind", "firmware")
    result = store().calibration_catalog(kind, search_text(), page_number())
    included = request.args.getlist("include")
    if len(included) > 3:
        raise ValueError("Trois sélections explicites maximum sont acceptées.")
    result["selected_items"] = []
    for digest in included:
        record = record_for(digest)
        valid = (
            (kind == "a2l" and record["filename"].lower().endswith(".a2l"))
            or (kind == "firmware" and record.get("asset_type") in ("binary", "firmware_text"))
            or (kind == "odx" and re.search(r"\.odx(?:-[a-z])?$", record["filename"], re.I))
        )
        if valid:
            result["selected_items"].append(
                {key: record.get(key) for key in ("id", "filename", "size_bytes", "asset_type")}
            )
    result["reference_pairs"] = [
        pair
        for pair in REFERENCE_PAIRS
        if store().get_ecu(pair["firmware_id"]) and store().get_ecu(pair["definition_id"])
    ]
    return jsonify(result)


@bp.get("/ecu/<digest>/calibration")
def page(digest):
    record = record_for(digest)
    session.setdefault("csrf_token", secrets.token_hex(32))
    return render_template("calibration.html", record=record, csrf_token=session["csrf_token"])


@bp.get("/api/ecu/<digest>/calibration")
def overview(digest):
    record = record_for(digest)
    saved = store().calibration_link(digest)
    return jsonify(
        record={key: record.get(key) for key in ("id", "filename", "size_bytes", "asset_type")},
        saved_link=saved,
        reference_pair=reference_pair(digest),
        definitions=store().calibration_catalog("a2l"),
        notice="Tables de calibration et diagnostics déclarés ; aucune mesure de puissance n’est déduite de ces valeurs.",
    )


@bp.get("/api/ecu/<digest>/calibration/maps")
def maps(digest):
    context = selection(digest)
    record, image, definition_record, description, base, shift = context
    query, kind = search_text().casefold(), request.args.get("kind", "")
    if kind not in ("", "MAP", "CURVE", "VALUE", "VAL_BLK", "ASCII", "CUBOID", "UNSUPPORTED"):
        raise ValueError("Type de paramètre A2L invalide.")
    only_mapped = request.args.get("mapped", "0") == "1"
    selected = [
        item
        for item in description["characteristics"]
        if (not query or query in (item["name"] + " " + item.get("description", "")).casefold())
        and (not kind or item["kind"] == kind)
        and (
            not only_mapped
            or (item["address"] is not None and image.contains(item["address"] + shift, 1))
        )
    ]
    page = page_number()
    fields = (
        "name",
        "description",
        "kind",
        "address",
        "record_layout",
        "conversion",
        "lower_limit",
        "upper_limit",
        "unsupported_reason",
    )
    items = [
        {
            **{key: item.get(key) for key in fields},
            "memory_address_present": item["address"] is not None
            and image.contains(item["address"] + shift, 1),
        }
        for item in selected[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    ]
    return jsonify(
        items=items,
        total=len(selected),
        page=page,
        page_size=PAGE_SIZE,
        characteristic_count=len(description["characteristics"]),
        identity=description.get("identity"),
        image=image.summary(),
        warnings=description.get("warnings", []),
        provenance=provenance(record, definition_record, description, image, base, shift),
    )


def selected_map(digest):
    context = selection(digest)
    result = decode(context, request.args.get("name", ""))
    other = request.args.get("other")
    if other:
        other_options = {
            "definition_id": context[2]["id"],
            "base_address": request.args.get("other_base", context[4]),
            "address_shift": request.args.get("other_shift", context[5]),
        }
        alternative = decode(selection(other, other_options), result["name"])
        if (
            result["rows"] != alternative["rows"]
            or result["columns"] != alternative["columns"]
            or result["unit"] != alternative["unit"]
        ):
            raise ValueError(
                "Les dimensions ou unités diffèrent ; comparaison point par point impossible."
            )
        left_axes = [(axis["values"], axis.get("unit", "")) for axis in result["axes"]]
        right_axes = [(axis["values"], axis.get("unit", "")) for axis in alternative["axes"]]
        if left_axes != right_axes:
            raise ValueError(
                "Les axes physiques diffèrent ; aucune interpolation implicite n’est appliquée."
            )
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in result["values"] + alternative["values"]
        ):
            raise ValueError("La comparaison de valeurs catégorielles n’est pas prise en charge.")
        delta = [
            right - left
            for left, right in zip(result["values"], alternative["values"], strict=True)
        ]
        if any(not math.isfinite(value) for value in delta):
            raise ValueError("Les écarts dépassent la plage numérique représentable.")
        percent = []
        for left, difference in zip(result["values"], delta, strict=True):
            ratio = difference / left * 100 if left else None
            percent.append(ratio if ratio is not None and math.isfinite(ratio) else None)
        result["comparison"] = {
            "other": alternative["provenance"],
            "values": alternative["values"],
            "browser_values": alternative["browser_values"],
            "delta": delta,
            "browser_delta": browser_numbers(delta),
            "percent": percent,
            "changed_count": sum(value != 0 for value in delta),
            "percent_unavailable_count": sum(value is None for value in percent),
            "percent_notice": "Un pourcentage absent correspond à une référence nulle ou à un rapport hors plage numérique.",
            "delta_matrix": [
                delta[i : i + result["columns"]] for i in range(0, len(delta), result["columns"])
            ],
        }
    return result


@bp.get("/api/ecu/<digest>/calibration/map")
def map_data(digest):
    return jsonify(selected_map(digest))


def csv_cell(value):
    if isinstance(value, str) and (
        value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))
    ):
        return "'" + value
    return value


def export_data(data, filename, rows):
    kind = request.args.get("format", "json")
    if kind == "json":
        content, mime, suffix = (
            json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode(),
            "application/json",
            "json",
        )
    elif kind == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        for row in rows:
            writer.writerow([csv_cell(value) for value in row])
        content, mime, suffix = (
            output.getvalue().encode("utf-8-sig"),
            "text/csv; charset=utf-8",
            "csv",
        )
    else:
        raise ValueError("Formats disponibles : JSON ou CSV.")
    return send_file(
        io.BytesIO(content), mimetype=mime, as_attachment=True, download_name=f"{filename}.{suffix}"
    )


@bp.get("/api/ecu/<digest>/calibration/map/export")
def map_export(digest):
    data = selected_map(digest)
    axes = data["axes"]
    rows = csv_provenance(data["provenance"]) + [
        ["map", data["name"]],
        ["interpretation", data["interpretation"]],
        ["measured", data["measured"]],
        ["unit", data["unit"]],
        ["map_address", data["address"]],
        ["value_order", data["value_order"]],
    ]
    for index, axis in enumerate(axes):
        prefix = "axis_x_" if index == 0 else "axis_y_"
        rows.extend(
            [
                [prefix + "quantity", axis.get("input_quantity", "")],
                [prefix + "unit", axis.get("unit", "")],
            ]
        )
    comparison = data.get("comparison", {})
    if comparison:
        rows.extend(csv_provenance(comparison["other"], prefix="other_"))
    rows.append(
        ["row", "column", "x", "y", "raw", "value", "other_value", "delta", "delta_percent"]
    )
    for index, value in enumerate(data["values"]):
        row, column = divmod(index, data["columns"])
        rows.append(
            [
                row,
                column,
                axes[0]["values"][column] if axes else "",
                axes[1]["values"][row] if len(axes) > 1 else "",
                data["raw_values"][index],
                value,
                *[
                    comparison.get(key, [""] * len(data["values"]))[index]
                    for key in ("values", "delta", "percent")
                ],
            ]
        )
    return export_data(data, f"calibration-{digest[:12]}", rows)


def csv_provenance(proof, prefix=""):
    return [
        [prefix + "firmware_sha256", proof["firmware_id"]],
        [prefix + "definition_sha256", proof["definition_id"]],
        [prefix + "base_address", proof["base_address"]],
        [prefix + "address_shift", proof["address_shift"]],
        [prefix + "matching", proof["matching"]["status"]],
        [prefix + "expected_epk", proof["matching"]["expected_epk"]],
    ]


@bp.post("/api/ecu/<digest>/calibration/link")
def save_link(digest):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or set(body) - {"definition_id", "base_address", "address_shift"}:
        raise ValueError("Une association de définition JSON est attendue.")
    record, image, definition_record, description, base, shift = selection(digest, body)
    proof = matching(description, image, shift)
    if proof["status"] == "epk_mismatch":
        raise ValueError("Association refusée : les identifiants EPK diffèrent.")
    link = {
        "id": str(uuid4()),
        "firmware_id": record["id"],
        "definition_id": definition_record["id"],
        "base_address": base,
        "address_shift": shift,
        "matching": proof,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return jsonify(store().save_calibration_link(link)), 201


def firmware_dtcs(context):
    record, image, definition_record, description, base, shift = context
    pair = reference_pair(record["id"])
    if (
        not pair
        or pair["definition_id"] != definition_record["id"]
        or not pair["id"].startswith(("bentley-", "fiat-"))
    ):
        raise ValueError("Aucun profil de lecture DTC vérifié n’est disponible pour cette paire.")
    if matching(description, image, shift)["status"] != "epk_match":
        raise ValueError("L’EPK doit être concordant pour utiliser ce profil DTC.")

    def read():
        entries, failures = [], []
        for item in description["characteristics"]:
            if (
                not re.fullmatch(r"DFES_DTCO\.DFC_[A-Za-z0-9_.]+_C", item["name"])
                or item["kind"] != "VALUE"
            ):
                continue
            try:
                decoded = decode(context, item["name"])
                value = decoded["raw_values"][0]
                if (
                    decoded["dtype"] != "UWORD"
                    or decoded["byte_order"] != "little"
                    or not isinstance(value, int)
                    or not 0 <= value <= 0xFFFF
                    or decoded["values"] != [value]
                ):
                    raise ValueError("Conversion DTC non identique ou code hors 16 bits.")
                entries.append(
                    {
                        "name": item["name"],
                        "description": item["description"],
                        "address": decoded["address"],
                        "numeric_code": value,
                        "numeric_hex": f"0x{value:04X}",
                        "display_code": obd_code(value) if value not in (0, 0xFFFF) else "",
                        "reserved_value": value in (0, 0xFFFF),
                    }
                )
            except ValueError as error:
                failures.append({"name": item["name"], "error": str(error)})
        return {"entries": entries, "failures": failures}

    data = cache().get("dtc", (record["id"], definition_record["id"], base, shift), read)
    return {
        **data,
        "provenance": provenance(record, definition_record, description, image, base, shift),
        "interpretation": "a2l_declared_obd16_codes",
        "profile": pair["id"],
        "vehicle_faults_observed": False,
        "activation_state_inferred": False,
        "notice": "Codes OBD sur 16 bits déclarés par les constantes DFES_DTCO de cette paire. Les valeurs 0/FFFF n’indiquent pas qu’un défaut est désactivé. Aucun défaut véhicule ni état d’activation n’est lu.",
    }


@bp.get("/api/ecu/<digest>/calibration/dtcs")
def dtcs(digest):
    result = firmware_dtcs(selection(digest))
    query = search_text().casefold()
    filtered = [
        item
        for item in result["entries"]
        if not query or query in json.dumps(item, ensure_ascii=False).casefold()
    ]
    page = page_number()
    return jsonify(
        **{key: value for key, value in result.items() if key != "entries"},
        total=len(filtered),
        declared_count=len(result["entries"]),
        page=page,
        page_size=PAGE_SIZE,
        items=filtered[(page - 1) * PAGE_SIZE : page * PAGE_SIZE],
    )


@bp.get("/api/ecu/<digest>/calibration/dtcs/export")
def dtcs_export(digest):
    data = firmware_dtcs(selection(digest))
    columns = [
        "name",
        "description",
        "address",
        "numeric_code",
        "numeric_hex",
        "display_code",
        "reserved_value",
    ]
    rows = csv_provenance(data["provenance"]) + [
        ["interpretation", data["interpretation"]],
        ["activation_state_inferred", data["activation_state_inferred"]],
        ["vehicle_faults_observed", data["vehicle_faults_observed"]],
        ["failed_constant_count", len(data["failures"])],
        ["notice", data["notice"]],
        columns,
    ]
    rows.extend([[item.get(key, "") for key in columns] for item in data["entries"]])
    return export_data(data, f"dtc-definitions-{digest[:12]}", rows)


@bp.get("/ecu/<digest>/diagnostics")
def diagnostics_page(digest):
    return render_template("diagnostics.html", record=record_for(digest))


def odx_definition(digest):
    record = record_for(digest)
    if not re.search(r"\.odx(?:-[a-z])?$", record["filename"], re.I):
        raise ValueError("Sélectionnez une description ODX.")
    return cache().get("odx", digest, lambda: parse_odx(read_source(record)))


@bp.get("/api/ecu/<digest>/diagnostics")
def diagnostics(digest):
    data = odx_definition(digest)
    query = search_text().casefold()
    filtered = [
        item
        for item in data["dtcs"]
        if not query or query in json.dumps(item, ensure_ascii=False).casefold()
    ]
    page = page_number()
    return jsonify(
        **{key: value for key, value in data.items() if key != "dtcs"},
        items=filtered[(page - 1) * PAGE_SIZE : page * PAGE_SIZE],
        total=len(filtered),
        page=page,
        page_size=PAGE_SIZE,
    )


@bp.get("/api/ecu/<digest>/diagnostics/export")
def diagnostics_export(digest):
    data = odx_definition(digest)
    columns = [
        "id",
        "layer",
        "short_name",
        "display_code",
        "numeric_code",
        "numeric_hex",
        "description",
        "is_selector",
    ]
    rows = [
        ["source_sha256", digest],
        ["interpretation", data["interpretation"]],
        ["firmware_addresses_resolved", data["firmware_addresses_resolved"]],
        ["vehicle_faults_observed", data["vehicle_faults_observed"]],
        ["reference_count", data["reference_count"]],
        ["notice", data["notice"]],
        columns,
    ]
    rows.extend([[item[key] for key in columns] for item in data["dtcs"]])
    return export_data(data, f"odx-dtc-{digest[:12]}", rows)
