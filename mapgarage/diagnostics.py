"""Catalogue DTC déclaré dans un ODX, sans diagnostic véhicule ni adresse firmware inférée."""

import hashlib
import io
import re
import xml.etree.ElementTree as ET

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

MAX_ODX_BYTES = 16 * 1024 * 1024
MAX_ELEMENTS = 250_000
MAX_DTCS = 25_000
LAYERS = {"ECU-VARIANT", "BASE-VARIANT", "PROTOCOL", "FUNCTIONAL-GROUP", "ECU-SHARED-DATA"}


def obd_code(value):
    """Affichage SAE sur 16 bits, uniquement lorsque le profil annonce ce format."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 0xFFFF:
        raise ValueError("Un code OBD sur 16 bits est attendu.")
    return f"{'PCBU'[value >> 14]}{(value >> 12) & 3}{value & 0xFFF:03X}"


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def child_text(element, tag, limit=2048):
    child = next((node for node in element if local_name(node.tag) == tag), None)
    if child is None:
        return ""
    value = " ".join("".join(child.itertext()).split())
    if len(value) > limit:
        raise ValueError("Texte ODX trop long pour le catalogue de diagnostic.")
    return value


def parse_odx(data):
    if not data or len(data) > MAX_ODX_BYTES:
        raise ValueError("Définition ODX vide ou supérieure à 16 Mio.")
    if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", data, re.I):
        raise ValueError("Les DTD et entités XML ne sont pas acceptées.")
    records, stack, ids = [], [], set()
    nodes = references = 0
    try:
        for event, element in SafeET.iterparse(
            io.BytesIO(data),
            events=("start", "end"),
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        ):
            tag = local_name(element.tag)
            if event == "start":
                nodes += 1
                stack.append(element)
                if nodes == 1 and tag != "ODX":
                    raise ValueError("Une description ODX est attendue.")
                if nodes > MAX_ELEMENTS or len(stack) > 64:
                    raise ValueError("Structure ODX trop volumineuse ou trop imbriquée.")
                if tag == "DTC-REF":
                    references += 1
                continue
            if tag == "DTC":
                if len(records) >= MAX_DTCS:
                    raise ValueError("Trop de définitions DTC dans ce fichier.")
                raw_code = child_text(element, "TROUBLE-CODE", 32)
                try:
                    code = int(raw_code, 16 if raw_code.lower().startswith("0x") else 10)
                except ValueError:
                    raise ValueError("Un DTC ODX possède un TROUBLE-CODE invalide.") from None
                if not 0 <= code <= 0xFFFFFF:
                    raise ValueError("Un code DTC ODX dépasse 24 bits.")
                identifier = element.get("ID") or f"dtc-{len(records)}"
                if len(identifier) > 512 or identifier in ids:
                    raise ValueError("Identifiant DTC ODX dupliqué ou trop long.")
                ids.add(identifier)
                layer = next(
                    (item for item in reversed(stack[:-1]) if local_name(item.tag) in LAYERS), None
                )
                records.append(
                    {
                        "id": identifier,
                        "short_name": child_text(element, "SHORT-NAME", 512),
                        "display_code": child_text(element, "DISPLAY-TROUBLE-CODE", 256),
                        "numeric_code": code,
                        "numeric_hex": f"0x{code:06X}",
                        "description": child_text(element, "LONG-NAME")
                        or child_text(element, "DESC"),
                        "layer": child_text(layer, "SHORT-NAME", 512) if layer is not None else "",
                        "is_selector": code == 0xFFFFFF,
                    }
                )
            stack.pop()
    except DefusedXmlException:
        raise ValueError("Les DTD et entités XML ne sont pas acceptées.") from None
    except (ET.ParseError, LookupError):
        raise ValueError("Le fichier ODX n’est pas un XML valide.") from None
    selectors = sum(item["is_selector"] for item in records)
    return {
        "schema_version": 1,
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "interpretation": "odx_declared_dtc_catalogue",
        "dtcs": records,
        "dtc_count": len(records) - selectors,
        "selector_count": selectors,
        "reference_count": references,
        "firmware_addresses_resolved": False,
        "vehicle_faults_observed": False,
        "notice": "Codes déclarés dans cette description ODX. Les références externes et l’héritage ne sont pas résolus ; ce catalogue ne décrit pas les défauts présents sur un véhicule.",
    }
