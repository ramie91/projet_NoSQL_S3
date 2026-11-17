"""Recette HTTP de calibration, en lecture seule et sans données locales.

Usage : python scripts/check_calibration.py --url http://127.0.0.1:8000
Toutes les requêtes sont des GET. Aucun import, upload ou enregistrement d'association.
"""

import argparse
import csv
import io
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request

MAX_RESPONSE_BYTES = 32 * 1024 * 1024
DTC_PROFILES = {
    "30652d5acf5dc3cdc6fac0dead978cd8efe96c43bda7d11ebc7170694447bc32": {
        "name": "Bentley",
        "definition": "51b593fb74550f1706d6161e96ac26b1dc083de9a636c4db66f1f23aecfabb72",
        "count": 883,
    },
    "074aa5614fc250c5987ceffcf16c7ce5fd5b8960084d87117aff7befa8379223": {
        "name": "Fiat Freemont",
        "definition": "1787fe9aa6584909479b204a318063622a3451e98c65c935221e1ff34e216008",
        "count": 808,
    },
}
ODX_SOURCES = (
    {
        "name": "MG1",
        "filename": "EV_ECM20TFS0118W0907115J_002001.odx",
        "sha256": "8c02a93397b7c525a0f44aac31d83eaa6bb9878ac631f1e4dcd4e9906f4df5e4",
        "count": 715,
        "display_example": (32067, "U300100"),
    },
    {
        "name": "EDC17CP14",
        "filename": "EV_ECM20TDI03L906019BD_A01002.odx",
        "sha256": "7e69cafc130587d7462b0d5f2aca56b74767fabe51204fc35e63b1733d4d638f",
        "count": 451,
        "display_example": (5376, "U111200"),
    },
)


class CheckFailure(Exception):
    """Un résultat observé ne respecte pas le contrat de l'atelier."""


def require(condition, message):
    if not condition:
        raise CheckFailure(message)


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def digest(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value), "SHA-256 invalide.")
    return value


def csv_text(value):
    """Reproduire uniquement la protection des chaînes à l'export CSV."""
    if value is None:
        return ""
    if isinstance(value, str) and (
        value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))
    ):
        return "'" + value
    return str(value)


def check_cell(actual, expected, label):
    if integer(expected):
        try:
            number = int(actual)
        except (TypeError, ValueError):
            raise CheckFailure(f"{label} : cellule entière CSV invalide.") from None
        require(number == expected, f"{label} : entier CSV différent du JSON.")
    elif finite(expected):
        try:
            number = float(actual)
        except ValueError:
            raise CheckFailure(f"{label} : cellule numérique CSV invalide.") from None
        require(math.isfinite(number) and number == expected, f"{label} : CSV différent du JSON.")
    else:
        require(actual == csv_text(expected), f"{label} : CSV différent du JSON.")


def csv_document(payload, columns):
    try:
        rows = list(csv.reader(io.StringIO(payload.decode("utf-8-sig")), strict=True))
    except (UnicodeError, csv.Error) as error:
        raise CheckFailure(f"CSV invalide : {error}") from None
    indices = [index for index, row in enumerate(rows) if row == columns]
    require(len(indices) == 1, "En-tête CSV absent ou ambigu.")
    index = indices[0]
    metadata = {}
    for row in rows[:index]:
        require(
            len(row) == 2 and row[0] not in metadata, "Métadonnées CSV invalides ou dupliquées."
        )
        metadata[row[0]] = row[1]
    cells = rows[index + 1 :]
    require(all(len(row) == len(columns) for row in cells), "Largeur de ligne CSV incohérente.")
    return metadata, cells


class Recipe:
    def __init__(self, base_url, timeout):
        parsed = urllib.parse.urlsplit(base_url)
        require(
            parsed.scheme in ("http", "https") and parsed.hostname, "URL HTTP(S) absolue attendue."
        )
        require(
            not parsed.username and not parsed.password, "Les identifiants dans l'URL sont refusés."
        )
        require(
            not parsed.query and not parsed.fragment,
            "L'URL de base ne doit pas contenir de requête ou fragment.",
        )
        self.url = base_url.rstrip("/")
        self.timeout = timeout
        self.requests = 0
        self.report = {
            "status": "ok",
            "url": self.url,
            "read_only": True,
            "http_methods": ["GET"],
            "pairs": [],
            "dtcs": [],
            "odx": [],
            "skipped": [],
            "failures": [],
        }

    def get(self, path, params=None):
        if params:
            path += "?" + urllib.parse.urlencode(params)
        self.requests += 1
        request = urllib.request.Request(
            self.url + path, method="GET", headers={"Accept": "application/json, text/csv"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                body = json.loads(error.read(4096))
                if isinstance(body, dict) and isinstance(body.get("error"), str):
                    detail = ": " + body["error"][:240]
            except (ValueError, UnicodeError, OSError):
                pass
            finally:
                error.close()
            raise CheckFailure(f"GET {path.split('?')[0]} : HTTP {error.code}{detail}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise CheckFailure(
                f"GET {path.split('?')[0]} : connexion impossible ({error})."
            ) from None
        require(len(payload) <= MAX_RESPONSE_BYTES, "Réponse HTTP supérieure à 32 Mio.")
        return payload

    def get_json(self, path, params=None):
        def invalid_constant(value):
            raise ValueError(f"constante non finie {value}")

        try:
            data = json.loads(self.get(path, params), parse_constant=invalid_constant)
        except (ValueError, UnicodeError) as error:
            raise CheckFailure(f"GET {path} : JSON invalide ({error}).") from None
        require(isinstance(data, dict), f"GET {path} : objet JSON attendu.")
        return data

    def attempt(self, name, action):
        try:
            return action()
        except Exception as error:
            self.report["failures"].append(
                {"check": name, "reason": f"{type(error).__name__}: {error}"[:500]}
            )
            return None

    def proof(self, data, pair):
        proof = data["provenance"]
        require(proof["firmware_id"] == pair["firmware_id"], "Provenance : mauvais firmware.")
        require(
            proof["definition_id"] == pair["definition_id"], "Provenance : mauvaise définition."
        )
        require(
            proof["base_address"] == 0 and proof["address_shift"] == 0,
            "Provenance : base ou décalage inattendu.",
        )
        require(
            proof["read_only"] is True and proof["measured"] is False,
            "Provenance : lecture seule / absence de mesure non déclarée.",
        )
        epk = proof["matching"]
        require(epk["status"] == "epk_match", f"EPK non concordant : {epk['status']}.")
        require(
            epk["expected_epk"] and epk["expected_epk"] == epk["observed_epk"],
            "Preuve EPK incohérente.",
        )
        require(integer(epk["address"]) and epk["address"] >= 0, "Adresse de preuve EPK invalide.")
        return proof

    def csv_proof(self, metadata, proof):
        expected = {
            "firmware_sha256": proof["firmware_id"],
            "definition_sha256": proof["definition_id"],
            "base_address": proof["base_address"],
            "address_shift": proof["address_shift"],
            "matching": proof["matching"]["status"],
            "expected_epk": proof["matching"]["expected_epk"],
        }
        for key, value in expected.items():
            require(key in metadata, f"Métadonnée CSV absente : {key}.")
            check_cell(metadata[key], value, key)

    @staticmethod
    def parameters(pair, **extra):
        return {"definition": pair["definition_id"], "base": 0, "shift": 0, **extra}

    def check_map(self, pair, name):
        require(
            isinstance(name, str) and 0 < len(name) <= 512, "Nom de carte de référence invalide."
        )
        path = f"/api/ecu/{pair['firmware_id']}/calibration/map"
        params = self.parameters(pair, name=name)
        data = self.get_json(path, params)
        proof = self.proof(data, pair)
        require(
            data["name"] == name
            and data["source_sha256"] == pair["firmware_id"]
            and data["definition_sha256"] == pair["definition_id"],
            "Identité de carte ou SHA source incorrect.",
        )
        require(
            data["interpretation"] == "a2l_calibration"
            and data["measured"] is False
            and data["firmware_derived"] is True,
            "Interprétation de la carte incorrecte.",
        )
        rows, columns = data["rows"], data["columns"]
        require(
            integer(rows)
            and integer(columns)
            and rows > 0
            and columns > 0
            and rows * columns <= 4096,
            "Dimensions de carte invalides.",
        )
        count = rows * columns
        for matrix_key, values_key in (("matrix", "values"), ("raw_matrix", "raw_values")):
            matrix = data[matrix_key]
            require(
                len(matrix) == rows and all(len(row) == columns for row in matrix),
                f"Géométrie {matrix_key} incohérente.",
            )
            require(
                len(data[values_key]) == count
                and data[values_key] == [value for row in matrix for value in row],
                f"Ordre {values_key} différent de la matrice.",
            )
        require(data["value_order"] == "row_major_y_x", "Ordre d'export non explicite.")
        axes = data["axes"]
        expected_axes = {"VALUE": 0, "CURVE": 1, "MAP": 2}.get(data["kind"])
        require(
            expected_axes is not None and len(axes) == expected_axes,
            "Nombre d'axes incohérent avec le type de carte.",
        )
        require(len(axes) == 2 or rows == 1, "Une carte à zéro/un axe doit avoir une seule ligne.")
        for index, axis in enumerate(axes):
            require(
                len(axis["values"]) == (columns if index == 0 else rows),
                "Longueur d'axe différente des dimensions.",
            )
            require(
                all(finite(value) for value in axis["values"]),
                "Axe physique non numérique ou non fini.",
            )
        require(
            all(finite(value) or isinstance(value, str) for value in data["values"]),
            "Valeur physique non finie ou invalide.",
        )
        exported = self.get_json(path + "/export", {**params, "format": "json"})
        require(exported == data, "Export JSON différent de l'API de lecture.")
        header = [
            "row",
            "column",
            "x",
            "y",
            "raw",
            "value",
            "other_value",
            "delta",
            "delta_percent",
        ]
        metadata, cells = csv_document(
            self.get(path + "/export", {**params, "format": "csv"}), header
        )
        self.csv_proof(metadata, proof)
        for key, expected in (
            ("map", name),
            ("unit", data["unit"]),
            ("map_address", data["address"]),
            ("value_order", data["value_order"]),
        ):
            check_cell(metadata.get(key), expected, key)
        for index, axis in enumerate(axes):
            prefix = "axis_x_" if index == 0 else "axis_y_"
            for key, value in (("quantity", axis["input_quantity"]), ("unit", axis["unit"])):
                check_cell(metadata.get(prefix + key), value, prefix + key)
        require(len(cells) == count, "Nombre de cellules CSV différent du JSON.")
        for index, cell in enumerate(cells):
            row, column = divmod(index, columns)
            expected = [
                row,
                column,
                axes[0]["values"][column] if axes else "",
                axes[1]["values"][row] if len(axes) > 1 else "",
                data["raw_values"][index],
                data["values"][index],
                "",
                "",
                "",
            ]
            for key, actual, value in zip(header, cell, expected, strict=True):
                check_cell(actual, value, f"{name} cellule ({row},{column}) {key}")
        return {"name": name, "shape": [rows, columns], "csv_cells_verified": count}

    def check_pair(self, pair):
        digest(pair["firmware_id"])
        digest(pair["definition_id"])
        names = pair["map_names"]
        require(
            isinstance(names, list) and names and len(names) == len(set(names)),
            "Aucun raccourci de référence, ou noms dupliqués.",
        )
        data = self.get_json(
            f"/api/ecu/{pair['firmware_id']}/calibration/maps", self.parameters(pair, mapped=1)
        )
        self.proof(data, pair)
        require(
            data["characteristic_count"] > 0 and data["total"] > 0,
            "La définition ne présente aucune adresse dans l'image.",
        )
        require(
            data["image"]["source_sha256"] == pair["firmware_id"] and data["image"]["segments"],
            "Image mémoire ou SHA incohérent.",
        )
        result = {
            "id": pair["id"],
            "firmware_sha256": pair["firmware_id"],
            "epk": "match",
            "maps": [],
        }
        self.report["pairs"].append(result)
        for name in names:
            checked = self.attempt(
                f"{pair['id']} / {name}", lambda name=name: self.check_map(pair, name)
            )
            if checked is not None:
                result["maps"].append(checked)

    def check_dtcs(self, pair, expected):
        require(
            pair["definition_id"] == expected["definition"],
            "Le profil DTC connu est associé à un autre SHA de définition.",
        )
        path = f"/api/ecu/{pair['firmware_id']}/calibration/dtcs"
        params = self.parameters(pair)
        api = self.get_json(path, params)
        data = self.get_json(path + "/export", {**params, "format": "json"})
        proof = self.proof(data, pair)
        require(
            api["declared_count"] == api["total"] == len(data["entries"]) == expected["count"],
            "Total de constantes DTC différent de l'audit de référence.",
        )
        require(
            not api["failures"] and not data["failures"],
            "Certaines constantes DTC ne sont pas lues.",
        )
        require(
            api["items"] == data["entries"][: api["page_size"]],
            "La première page DTC diffère de l'export.",
        )
        limits = {
            "interpretation": "a2l_declared_obd16_codes",
            "activation_state_inferred": False,
            "vehicle_faults_observed": False,
            "failed_constant_count": 0,
            "notice": data["notice"],
        }
        require(
            data["notice"]
            and all(
                data[key] == value
                for key, value in limits.items()
                if key != "failed_constant_count"
            ),
            "Limites d'interprétation DTC absentes ou incorrectes.",
        )
        columns = [
            "name",
            "description",
            "address",
            "numeric_code",
            "numeric_hex",
            "display_code",
            "reserved_value",
        ]
        metadata, rows = csv_document(
            self.get(path + "/export", {**params, "format": "csv"}), columns
        )
        self.csv_proof(metadata, proof)
        for key, value in limits.items():
            check_cell(metadata.get(key), value, key)
        require(len(rows) == len(data["entries"]), "Le CSV DTC omet des constantes.")
        for row, item in zip(rows, data["entries"], strict=True):
            for key, cell in zip(columns, row, strict=True):
                check_cell(cell, item[key], f"DTC {item['name']} {key}")
        return {
            "profile": expected["name"],
            "constants": len(rows),
            "failures": 0,
            "csv_limits_verified": True,
        }

    def find_odx(self, source):
        page = 1
        while page <= 100:
            data = self.get_json(
                "/api/calibration/catalog", {"kind": "odx", "q": source["filename"], "page": page}
            )
            for item in data["items"]:
                if item["id"] == source["sha256"]:
                    return item
            if page * data["page_size"] >= data["total"]:
                return None
            page += 1
        raise CheckFailure("Recherche ODX interrompue après 100 pages de catalogue.")

    def check_odx(self, source):
        if self.find_odx(source) is None:
            self.report["skipped"].append(
                {
                    "check": f"ODX {source['name']}",
                    "reason": "SHA de référence absent du catalogue pour ce nom de fichier.",
                }
            )
            return None
        path = f"/api/ecu/{source['sha256']}/diagnostics"
        api = self.get_json(path)
        data = self.get_json(path + "/export", {"format": "json"})
        require(data["source_sha256"] == source["sha256"], "SHA de provenance ODX incorrect.")
        require(
            api["dtc_count"] == data["dtc_count"] == source["count"]
            and data["selector_count"] == 0,
            "Nombre de DTC/sélecteurs ODX incorrect.",
        )
        require(len(data["dtcs"]) == api["total"] == source["count"], "L'export ODX omet des DTC.")
        require(
            api["items"] == data["dtcs"][: api["page_size"]],
            "La première page ODX diffère de l'export.",
        )
        require(
            len({item["id"] for item in data["dtcs"]}) == len(data["dtcs"]),
            "Identifiants ODX dupliqués.",
        )
        number, display = source["display_example"]
        require(
            any(
                item["numeric_code"] == number and item["display_code"] == display
                for item in data["dtcs"]
            ),
            "Code d'affichage ODX de référence perdu ou recalculé.",
        )
        limits = {
            "interpretation": "odx_declared_dtc_catalogue",
            "firmware_addresses_resolved": False,
            "vehicle_faults_observed": False,
            "reference_count": data["reference_count"],
            "notice": data["notice"],
        }
        require(
            data["notice"] and all(data[key] == value for key, value in limits.items()),
            "Limites d'interprétation ODX absentes ou incorrectes.",
        )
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
        metadata, rows = csv_document(self.get(path + "/export", {"format": "csv"}), columns)
        check_cell(metadata.get("source_sha256"), source["sha256"], "source_sha256")
        for key, value in limits.items():
            check_cell(metadata.get(key), value, key)
        require(len(rows) == len(data["dtcs"]), "Le CSV ODX omet des DTC.")
        for row, item in zip(rows, data["dtcs"], strict=True):
            for key, cell in zip(columns, row, strict=True):
                check_cell(cell, item[key], f"ODX {item['id']} {key}")
        return {
            "source": source["name"],
            "sha256": source["sha256"],
            "dtcs": len(rows),
            "display_preserved": True,
            "csv_limits_verified": True,
        }

    def run(self):
        catalogue = self.attempt(
            "Découverte des paires",
            lambda: self.get_json("/api/calibration/catalog", {"kind": "firmware"}),
        )
        pairs = catalogue.get("reference_pairs", []) if catalogue else []
        if not pairs:
            self.report["failures"].append(
                {
                    "check": "Calibration",
                    "reason": "Aucune paire de référence disponible : aucune carte ne peut être vérifiée.",
                }
            )
        for pair in pairs:
            self.attempt(f"Paire {pair.get('id', '?')}", lambda pair=pair: self.check_pair(pair))
        for firmware, expected in DTC_PROFILES.items():
            pair = next((pair for pair in pairs if pair.get("firmware_id") == firmware), None)
            if pair is None:
                self.report["skipped"].append(
                    {
                        "check": f"DTC {expected['name']}",
                        "reason": "Paire SHA de référence absente du catalogue.",
                    }
                )
            else:
                result = self.attempt(
                    f"DTC {expected['name']}",
                    lambda pair=pair, expected=expected: self.check_dtcs(pair, expected),
                )
                if result is not None:
                    self.report["dtcs"].append(result)
        for source in ODX_SOURCES:
            result = self.attempt(
                f"ODX {source['name']}", lambda source=source: self.check_odx(source)
            )
            if result is not None:
                self.report["odx"].append(result)
        self.report["requests"] = self.requests
        self.report["maps_verified"] = sum(len(pair["maps"]) for pair in self.report["pairs"])
        self.report["status"] = "failed" if self.report["failures"] else "ok"
        return self.report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url", default="http://127.0.0.1:8000", help="URL de MapGarage, sans identifiants."
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60,
        help="Délai maximum par requête, en secondes (défaut : 60).",
    )
    args = parser.parse_args()
    try:
        require(
            math.isfinite(args.timeout) and args.timeout > 0,
            "Le délai doit être un nombre positif fini.",
        )
        report = Recipe(args.url, args.timeout).run()
    except Exception as error:
        report = {
            "status": "failed",
            "read_only": True,
            "failures": [{"check": "Recette", "reason": f"{type(error).__name__}: {error}"[:500]}],
        }
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 1 if report["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
