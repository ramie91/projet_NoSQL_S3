"""Indices ECU trouvés dans les noms et chaînes de fichiers, sans compatibilité garantie."""

import re

VERSION = 3
WINDOW = 256 * 1024
FAMILY = re.compile(
    r"(?<![A-Z0-9])(?:EDC\s*[-_ ]?\s*(?:7|15|16|17)(?:\s*(?:CP|CV|UC|C|U|VM|V|P|M)[0-9]{0,2})?|"
    r"M(?:EVD|EDG|ED|EV|EG|E)\s*[-_ ]?\s*(?:17|9|7|5|4|2|1)(?:\s*[.]\s*[0-9A-Z]{1,2}){0,3}|"
    r"M\s*(?:2[.]7|4[.]4|5[.]2(?:[.]1)?|7[.]3(?:[.]1)?)|"
    r"M[DG]1(?:\s*[-_ ]?\s*(?:CP|CS)\s*\d{3})?|DCM\s*(?:I|\d(?:[.]\d){0,2})|ETC\s*3|"
    r"SID\s*\d{3}|SIMOS\s*\d{1,2}(?:[.]\d{1,2})?|"
    r"SIM\s*(?:32|266)|SIRIUS\s*D\d{2}|MS\s*4[0-6]|MSD\s*8[0-9]|MSS\s*[567][0-9]|MSV\s*[789][0-9]|MSA\s*[- ]?\s*15(?:[.]\d)?|EMS\s*\d{3,4}|"
    r"MM\s*(?:10JA|8GM[FK])|MJD\s*[689][A-Z0-9]{0,3}|IAW\s*[0-9][A-Z0-9]{2,8}|"
    r"8GM[FK]|CM\s*(?:2150E?|2350)|TRIONIC\s*8|VD\s*46)(?![A-Z0-9])",
    re.I,
)
REFERENCES = [
    ("bosch_reference", re.compile(r"(?<![A-Z0-9])(0(?:281|261)[A-Z0-9]{6})(?![A-Z0-9])", re.I)),
    ("software_reference", re.compile(r"(?<![A-Z0-9])(1037\d{6})(?![A-Z0-9])", re.I)),
    (
        "vag_reference",
        re.compile(r"(?<![A-Z0-9])([0-9][A-Z0-9]{2}90[67][0-9]{3}[A-Z]{0,3})(?![A-Z0-9])", re.I),
    ),
    ("hardware_declared", re.compile(r"\bHW\s*[:=_ -]?\s*([A-Z0-9][A-Z0-9.]{4,24})\b", re.I)),
    ("software_declared", re.compile(r"\bSW\s*[:=_ -]?\s*([A-Z0-9][A-Z0-9.]{4,24})\b", re.I)),
    ("a2l_epk", re.compile(r'\bEPK\s+"([^"\r\n]{3,100})"', re.I)),
    ("a2l_ecu", re.compile(r'\bECU\s+"([^"\r\n]{3,100})"', re.I)),
]
POWER = re.compile(r"(?<![A-Z0-9.+-])(\d{2,4}(?:[.,]\d{1,2})?)\s*(KW|HP|PS|CV|CH)(?![A-Z])", re.I)


def identify(stream, record):
    position = stream.tell()
    try:
        stream.seek(0, 2)
        size = stream.tell()
        stream.seek(0)
        chunks = [(0, stream.read(WINDOW))]
        if size > WINDOW:
            offset = max(WINDOW, size - WINDOW)
            stream.seek(offset)
            chunks.append((offset, stream.read(WINDOW)))
    finally:
        stream.seek(position)
    filename = record.get("filename", "")
    path = record.get("source_path") or filename
    sources = [("filename/path", path, None)]
    if record.get("asset_type") != "archive":
        label = "definition_text" if record.get("asset_type") == "definition" else "file_content"
        sources.extend((label, raw.decode("latin-1"), offset) for offset, raw in chunks)
    families, references, evidence = set(), [], []
    path_families = set()
    seen = set()
    for origin, text, base in sources:
        for match in FAMILY.finditer(text.replace("_", " ")):
            family = re.sub(r"[\s_-]", "", match.group().upper())
            if origin == "filename/path":
                path_families.add(family)
            elif re.fullmatch(r"M[DG]1|ME[0-9]+|MED[0-9]+|EDC[0-9]+", family):
                contextual = re.search(
                    r"(?:BOSCH|ECU|CONTROL UNIT)[^\r\n]{0,20}$",
                    text[max(0, match.start() - 30) : match.start()],
                    re.I,
                )
                if not contextual and not any(f.startswith(family) for f in path_families):
                    continue
            families.add(family)
            key = ("family", family, origin)
            if key not in seen and len(evidence) < 24:
                evidence.append(
                    {
                        "kind": "family",
                        "value": family,
                        "source": origin,
                        "offset": base + match.start() if base is not None else None,
                    }
                )
                seen.add(key)
        for kind, pattern in REFERENCES:
            for match in pattern.finditer(text):
                value = match.group(1).strip().upper()
                if kind in {"hardware_declared", "software_declared"} and not any(
                    c.isdigit() for c in value
                ):
                    continue
                key = (kind, value)
                if key in seen or len(references) >= 32:
                    continue
                seen.add(key)
                references.append(
                    {
                        "kind": kind,
                        "value": value,
                        "source": origin,
                        "offset": base + match.start() if base is not None else None,
                    }
                )
    # Une famille générale (EDC16) et sa variante (EDC16C39) sont cohérentes.
    specific = sorted(
        f for f in families if not any(other != f and other.startswith(f) for other in families)
    )
    family = specific[0] if len(specific) == 1 else None
    status = "conflict" if len(specific) > 1 else "probable" if family else "unknown"
    if family and any(e["source"] != "filename/path" and e["value"] == family for e in evidence):
        status = "supported_by_content"
    maker = None
    fuel = None
    if family:
        if family.startswith(("EDC", "MD1", "MSA")):
            maker, fuel = "Bosch", "diesel"
        elif family.startswith(("ME", "MG1")) or re.match(r"^M[0-9]", family):
            maker, fuel = "Bosch", "petrol"
        elif family.startswith(("DCM", "ETC")):
            maker, fuel = "Delphi", "diesel"
        elif family.startswith("SID"):
            maker, fuel = "Siemens/Continental", "diesel"
        elif family.startswith(("SIM", "SIRIUS", "MS", "EMS")):
            maker, fuel = "Siemens/Continental", "petrol"
        elif family.startswith(("MM", "MJD", "IAW", "8GM")):
            maker = "Magneti Marelli"
            fuel = "diesel" if family.startswith("MJD") else None
        elif family.startswith("CM2"):
            maker, fuel = "Cummins", "diesel"
    if not maker:
        named = re.search(
            r"(?<![a-z])(Bosch|Delphi|Denso|Hitachi|Delco|Valeo|Cummins)(?![a-z])", path, re.I
        )
        if named:
            maker = named.group().title()
    role_text = path.replace("_", " ")
    role = (
        "transmission"
        if re.search(r"gearbox|transmission|\bTCU\b|\bDSG\b|\bDQ\d{3}\b|\bNAG2\b", role_text, re.I)
        else "flash_driver"
        if re.search(r"flash.?driver", filename, re.I)
        else "engine_or_description"
    )
    hybrid = bool(re.search(r"\b(?:PHEV|MHEV|hybrid)\b", role_text, re.I))
    powers = []
    for match in POWER.finditer(path):
        context = path[max(0, match.start() - 25) : match.start()].lower()
        if re.search(r"(?:gain|tuning|stage|\+|\d\s*[-–])", context):
            continue
        number = float(match.group(1).replace(",", "."))
        unit = match.group(2).upper()
        kw = number if unit == "KW" else number * (0.7456998716 if unit == "HP" else 0.73549875)
        if 10 <= kw <= 1500 and not any(abs(item["power_kw"] - kw) / kw < 0.02 for item in powers):
            powers.append(
                {
                    "value": number,
                    "unit": unit,
                    "power_kw": round(kw, 6),
                    "source": "filename/path",
                    "claim": match.group(),
                }
            )
    modified = bool(re.search(r"\bstage\s*[1-9]|\btun(?:ed|ing)\b|dpf.?off|egr.?off", path, re.I))
    return {
        "version": VERSION,
        "status": status,
        "family": family,
        "manufacturer": maker,
        "family_candidates": specific[:16],
        "fuel_hint": fuel,
        "controller_role": role,
        "hybrid_hint": hybrid,
        "references": references,
        "evidence": evidence,
        "scanned_bytes": sum(len(raw) for _, raw in chunks),
        "scan_truncated": size > sum(len(raw) for _, raw in chunks),
        "nominal_power": powers[0] if len(powers) == 1 else None,
        "nominal_power_candidates": powers[:8],
        "modified_name_hint": modified,
        "notice": "Indices de nom/contenu, sans validation de compatibilité ECU. Une famille ECU ne détermine pas une motorisation unique.",
    }
