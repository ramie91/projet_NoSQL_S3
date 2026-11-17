"""Bounded, read-only decoding of explicitly described ASAP2 calibration objects.

This is a declared subset of ASAM MCD-2 MC, not an automatic ECU compatibility
validator. Address shifts are explicit and an EPK match is only identity evidence.
"""

import hashlib
import math
import re
import struct
from bisect import bisect_left
from decimal import Decimal, DecimalException, localcontext
from fractions import Fraction

MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_TOKENS = 2_000_000
MAX_BLOCKS = 200_000
MAX_DEPTH = 48
MAX_CHARACTERISTICS = 50_000
MAX_VALUES = 4096
MAX_AXIS_POINTS = 1024
TYPES = {
    "UBYTE": ("B", 1, "BYTE"),
    "SBYTE": ("b", 1, "BYTE"),
    "UWORD": ("H", 2, "WORD"),
    "SWORD": ("h", 2, "WORD"),
    "ULONG": ("I", 4, "LONG"),
    "SLONG": ("i", 4, "LONG"),
    "A_UINT64": ("Q", 8, "INT64"),
    "A_INT64": ("q", 8, "INT64"),
    "FLOAT32_IEEE": ("f", 4, "FLOAT32_IEEE"),
    "FLOAT64_IEEE": ("d", 8, "FLOAT64_IEEE"),
}
TOKEN = re.compile(r'\s+|/\*[\s\S]*?\*/|//[^\r\n]*|"(?:\\[\s\S]|[^"\\])*"|(?:(?!/\*|//)[^\s"])+')
ORDER = {"MSB_LAST": "little", "MSB_FIRST": "big"}


class _Quoted(str):
    """Keep keywords inside quoted strings from becoming structural tokens."""


def _decimal_number(value):
    """Validate the literal before any IEEE-754 rounding changes its meaning."""
    if isinstance(value, bool):
        raise ValueError("Nombre A2L invalide.")
    try:
        number = Decimal(str(value))
    except DecimalException:
        try:
            number = Decimal(int(value, 0))
        except (ValueError, TypeError):
            raise ValueError("Nombre A2L invalide.") from None
    if not number.is_finite() or number.copy_abs() > Decimal("1e100"):
        raise ValueError("Nombre A2L non fini ou excessif.")
    return number


def _number(value):
    number = _decimal_number(value)
    if number == number.to_integral_value():
        return int(number)
    converted = float(number)
    if not math.isfinite(converted) or converted == 0 or converted.is_integer():
        raise ValueError("Nombre A2L non représentable sans perte de sa fraction.")
    return converted


def _integer(value, minimum=0, maximum=0xFFFFFFFF):
    number = _decimal_number(value)
    if number != number.to_integral_value() or not minimum <= number <= maximum:
        raise ValueError("Entier A2L hors limites.")
    return int(number)


def _lex(text):
    position = count = 0
    for match in TOKEN.finditer(text):
        if match.start() != position:
            raise ValueError("Chaîne A2L non terminée.")
        position = match.end()
        value = match.group()
        if value.startswith("/*") and not value.endswith("*/"):
            raise ValueError("Commentaire A2L non terminé.")
        if value.isspace() or value.startswith(("/*", "//")):
            continue
        if value.startswith('"'):
            value = value[1:-1]
            value = _Quoted(re.sub(r'\\(["\\])', r"\1", value))
        elif value.startswith("/*") or value == "*/":
            raise ValueError("Commentaire A2L non terminé.")
        count += 1
        if count > MAX_TOKENS:
            raise ValueError("Définition A2L trop complexe.")
        yield value
    if position != len(text):
        raise ValueError("Définition A2L malformée.")


def _tree(text):
    root = {"kind": "ROOT", "tokens": [], "children": []}
    stack = [root]
    tokens = iter(_lex(text))
    blocks = 0
    for token in tokens:
        if token == "/include" and not isinstance(token, _Quoted):
            raise ValueError("Les /include A2L externes doivent être résolus avant l'import.")
        if token == "/begin" and not isinstance(token, _Quoted):
            kind = next(tokens, None)
            if kind is None or kind.startswith("/") or isinstance(kind, _Quoted):
                raise ValueError("Début de bloc A2L invalide.")
            blocks += 1
            if blocks > MAX_BLOCKS or len(stack) >= MAX_DEPTH:
                raise ValueError("Imbrication ou nombre de blocs A2L excessif.")
            node = {"kind": kind, "tokens": [], "children": []}
            stack[-1]["children"].append(node)
            stack.append(node)
        elif token == "/end" and not isinstance(token, _Quoted):
            kind = next(tokens, None)
            if len(stack) == 1 or kind != stack[-1]["kind"]:
                raise ValueError("Fin de bloc A2L incohérente.")
            stack.pop()
        else:
            stack[-1]["tokens"].append(token)
    if len(stack) != 1:
        raise ValueError("Bloc A2L non terminé.")
    return root


def _walk(node, kind):
    for child in node["children"]:
        if child["kind"] == kind:
            yield child
        yield from _walk(child, kind)


def _option(tokens, key, count=1):
    indexes = [
        i for i, value in enumerate(tokens) if value == key and not isinstance(value, _Quoted)
    ]
    if not indexes:
        return None
    if len(indexes) > 1:
        raise ValueError(f"Option A2L dupliquée : {key}.")
    index = indexes[0] + 1
    values = tokens[index : index + count]
    if len(values) != count:
        raise ValueError(f"Option A2L incomplète : {key}.")
    return values[0] if count == 1 else values


def _byte_order(tokens):
    order = _option(tokens, "BYTE_ORDER")
    if order is not None and order not in ORDER:
        raise ValueError("Ordre d'octets A2L non pris en charge : " + order)
    return ORDER.get(order)


def _unique(target, name, value):
    if name in target:
        raise ValueError(f"Identifiant A2L dupliqué : {name}.")
    target[name] = value


def _axis(node):
    t = node["tokens"]
    if len(t) < 6:
        raise ValueError("Description d'axe A2L incomplète.")
    result = {
        "kind": t[0],
        "input_quantity": t[1],
        "conversion": t[2],
        "max_points": _integer(t[3], 1, MAX_AXIS_POINTS),
        "lower_limit": _number(t[4]),
        "upper_limit": _number(t[5]),
        "axis_pts_ref": _option(t[6:], "AXIS_PTS_REF"),
        "deposit": _option(t[6:], "DEPOSIT") or "ABSOLUTE",
    }
    if result["lower_limit"] > result["upper_limit"]:
        raise ValueError("Limites d'axe A2L inversées.")
    if result["kind"] == "FIX_AXIS":
        fixed = [c for c in node["children"] if c["kind"] == "FIX_AXIS_PAR_LIST"]
        distance_parameters = _option(t[6:], "FIX_AXIS_PAR_DIST", 3)
        shift_parameters = _option(t[6:], "FIX_AXIS_PAR", 3)
        if len(fixed) + (distance_parameters is not None) + (shift_parameters is not None) != 1:
            raise ValueError("Un axe fixe exige une seule définition explicite de ses points.")
        if fixed:
            result["fixed_values"] = [_number(v) for v in fixed[0]["tokens"]]
        elif distance_parameters is not None:
            offset, distance, count = distance_parameters
            count = _integer(count, 1, MAX_AXIS_POINTS)
            result["fixed_values"] = [_number(offset) + i * _number(distance) for i in range(count)]
        else:
            offset, shift, count = shift_parameters
            shift, count = _integer(shift, -32, 32), _integer(count, 1, MAX_AXIS_POINTS)
            result["fixed_values"] = [_number(offset) + i * 2.0**shift for i in range(count)]
        result["fixed_values"] = [_number(value) for value in result["fixed_values"]]
        if not result["fixed_values"]:
            raise ValueError("Un axe fixe ne peut pas être vide.")
        if len(result.get("fixed_values", [])) > result["max_points"]:
            raise ValueError("Axe fixe plus grand que sa dimension déclarée.")
    return result


def _characteristic(node):
    t = node["tokens"]
    if len(t) < 9:
        raise ValueError("En-tête CHARACTERISTIC incomplet.")
    result = {
        "name": t[0],
        "description": t[1],
        "kind": t[2],
        "address": _integer(t[3]),
        "record_layout": t[4],
        "conversion": t[6],
        "lower_limit": _number(t[7]),
        "upper_limit": _number(t[8]),
        "axis_descriptors": [_axis(c) for c in node["children"] if c["kind"] == "AXIS_DESCR"],
        "byte_order": _byte_order(t[9:]),
        "unit": _option(t[9:], "PHYS_UNIT"),
        "unsupported_reason": None,
    }
    if result["lower_limit"] > result["upper_limit"]:
        raise ValueError("Limites de caractéristique inversées.")
    unsupported = {
        "BIT_MASK",
        "NUMBER",
        "MATRIX_DIM",
        "ECU_ADDRESS_EXTENSION",
        "TRANSFORMER_REF",
    }.intersection(t[9:])
    unsupported.update(
        c["kind"]
        for c in node["children"]
        if c["kind"]
        in {
            "DEPENDENT_CHARACTERISTIC",
            "VIRTUAL_CHARACTERISTIC",
            "MAP_LIST",
            "BIT_OPERATION",
        }
    )
    if result["kind"] not in {"VALUE", "CURVE", "MAP"}:
        result["unsupported_reason"] = (
            "Type de caractéristique non pris en charge : " + result["kind"]
        )
    elif unsupported:
        result["unsupported_reason"] = "Options non prises en charge : " + ", ".join(
            sorted(unsupported)
        )
    elif len(result["axis_descriptors"]) != {"VALUE": 0, "CURVE": 1, "MAP": 2}[result["kind"]]:
        result["unsupported_reason"] = "Nombre d'axes incohérent avec le type déclaré."
    return result


def _layout(node):
    t = node["tokens"]
    if not t:
        raise ValueError("RECORD_LAYOUT sans identifiant.")
    fields, alignments, unsupported = [], {}, []
    index = 1
    while index < len(t):
        key = t[index]
        index += 1
        if key.startswith("ALIGNMENT_"):
            if index >= len(t):
                raise ValueError("Alignement A2L incomplet.")
            alignments[key[10:]] = _integer(t[index], 1, 64)
            index += 1
            continue
        if key == "STATIC_RECORD_LAYOUT":
            continue
        count = (
            4
            if key == "FNC_VALUES" or key.startswith("AXIS_PTS_")
            else 2
            if key.startswith("NO_AXIS_PTS_") or key == "RESERVED"
            else None
        )
        if count is None:
            unsupported.append(key)
            break
        values = t[index : index + count]
        if len(values) != count:
            raise ValueError("Champ RECORD_LAYOUT incomplet.")
        field = {"kind": key, "position": _integer(values[0], 1, 256), "dtype": values[1]}
        if count == 4:
            field.update(order=values[2], addressing=values[3])
        fields.append(field)
        index += count
    positions = [f["position"] for f in fields]
    if len(set(positions)) != len(positions):
        raise ValueError("Positions RECORD_LAYOUT dupliquées.")
    kinds = [f["kind"] for f in fields if f["kind"] != "RESERVED"]
    if len(set(kinds)) != len(kinds):
        raise ValueError("Composants RECORD_LAYOUT dupliqués.")
    return {
        "name": t[0],
        "fields": sorted(fields, key=lambda f: f["position"]),
        "alignments": alignments,
        "static": "STATIC_RECORD_LAYOUT" in t,
        "unsupported_reason": ", ".join(unsupported) or None,
    }


def parse_a2l(data):
    """Read one self-contained module without resolving includes or executing code."""
    if not isinstance(data, bytes) or not data or len(data) > MAX_SOURCE_BYTES or b"\0" in data:
        raise ValueError("Définition A2L vide, binaire ou supérieure à 16 Mio.")
    try:
        text, encoding = data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        text, encoding = data.decode("latin-1"), "latin-1"
    tree = _tree(text)
    modules = list(_walk(tree, "MODULE"))
    if len(modules) != 1:
        raise ValueError("Une définition A2L doit contenir exactement un MODULE.")
    module = modules[0]
    singular = {}
    for kind in ("MOD_COMMON", "MOD_PAR"):
        nodes = [node for node in module["children"] if node["kind"] == kind]
        if len(nodes) > 1:
            raise ValueError("Bloc A2L singulier dupliqué : " + kind + ".")
        singular[kind] = nodes[0] if nodes else None
    common, parameters = singular["MOD_COMMON"], singular["MOD_PAR"]
    ct = common["tokens"] if common else []
    pt = parameters["tokens"] if parameters else []
    address = _option(pt, "ADDR_EPK")
    result = {
        "schema_version": 1,
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "encoding": encoding,
        "module": module["tokens"][0] if module["tokens"] else "",
        "identity": {
            "epk": _option(pt, "EPK"),
            "epk_address": _integer(address) if address else None,
            "ecu": _option(pt, "ECU"),
        },
        "byte_order": _byte_order(ct),
        "alignments": {},
        "characteristics": [],
        "axes": {},
        "record_layouts": {},
        "compu_methods": {},
        "compu_tables": {},
        "warnings": [],
        "parse_errors": [],
        "limits": {
            "max_values": MAX_VALUES,
            "max_axis_points": MAX_AXIS_POINTS,
            "max_source_bytes": MAX_SOURCE_BYTES,
        },
    }
    for key in ("BYTE", "WORD", "LONG", "INT64", "FLOAT32_IEEE", "FLOAT64_IEEE"):
        value = _option(ct, "ALIGNMENT_" + key)
        if value is not None:
            result["alignments"][key] = _integer(value, 1, 64)
    seen = set()
    for node in module["children"]:
        kind, t = node["kind"], node["tokens"]
        if kind == "CHARACTERISTIC":
            try:
                item = _characteristic(node)
            except ValueError as error:
                if not t:
                    raise
                item = {
                    "name": t[0],
                    "description": t[1] if len(t) > 1 else "",
                    "kind": "UNSUPPORTED",
                    "address": None,
                    "record_layout": None,
                    "conversion": None,
                    "axis_descriptors": [],
                    "unsupported_reason": "En-tête A2L invalide : " + str(error),
                }
                if len(result["parse_errors"]) < 100:
                    result["parse_errors"].append(
                        {"name": item["name"], "reason": item["unsupported_reason"]}
                    )
            if item["name"] in seen:
                raise ValueError("Nom de caractéristique dupliqué.")
            seen.add(item["name"])
            result["characteristics"].append(item)
            if len(seen) > MAX_CHARACTERISTICS:
                raise ValueError("Trop de caractéristiques A2L.")
        elif kind == "RECORD_LAYOUT":
            item = _layout(node)
            _unique(result["record_layouts"], item["name"], item)
        elif kind == "AXIS_PTS":
            if len(t) < 10:
                raise ValueError("AXIS_PTS incomplet.")
            item = {
                "name": t[0],
                "description": t[1],
                "address": _integer(t[2]),
                "input_quantity": t[3],
                "record_layout": t[4],
                "conversion": t[6],
                "max_points": _integer(t[7], 1, MAX_AXIS_POINTS),
                "lower_limit": _number(t[8]),
                "upper_limit": _number(t[9]),
                "byte_order": _byte_order(t[10:]),
                "deposit": _option(t[10:], "DEPOSIT") or "ABSOLUTE",
                "unsupported_reason": "Extension d'adresse d'axe non prise en charge."
                if "ECU_ADDRESS_EXTENSION" in t[10:]
                else None,
            }
            if item["lower_limit"] > item["upper_limit"]:
                raise ValueError("Limites d'axe commun inversées.")
            _unique(result["axes"], item["name"], item)
        elif kind == "COMPU_METHOD":
            if len(t) < 5:
                raise ValueError("COMPU_METHOD incomplet.")
            coefficients = _option(t[5:], "COEFFS", 6)
            linear = _option(t[5:], "COEFFS_LINEAR", 2)
            item = {
                "name": t[0],
                "description": t[1],
                "kind": t[2],
                "format": t[3],
                "unit": t[4],
                "coefficients": [_number(v) for v in coefficients] if coefficients else None,
                "linear": [_number(v) for v in linear] if linear else None,
                "table_ref": _option(t[5:], "COMPU_TAB_REF"),
            }
            _unique(result["compu_methods"], item["name"], item)
        elif kind in {"COMPU_TAB", "COMPU_VTAB"}:
            if not t:
                raise ValueError("Table de conversion sans identifiant.")
            try:
                if len(t) < 4:
                    raise ValueError("Table de conversion incomplète.")
                count = _integer(t[3], 0, MAX_VALUES)
                if len(t) < 4 + count * 2:
                    raise ValueError("Valeurs de table de conversion manquantes.")
                pairs = [
                    [
                        _number(t[4 + i * 2]),
                        t[5 + i * 2] if kind == "COMPU_VTAB" else _number(t[5 + i * 2]),
                    ]
                    for i in range(count)
                ]
                tail = t[4 + count * 2 :]
                item = {
                    "name": t[0],
                    "kind": t[2],
                    "pairs": pairs,
                    "default": _option(tail, "DEFAULT_VALUE")
                    if kind == "COMPU_VTAB"
                    else _option(tail, "DEFAULT_VALUE_NUMERIC"),
                }
            except ValueError as error:
                item = {
                    "name": t[0],
                    "kind": "UNSUPPORTED",
                    "pairs": [],
                    "default": None,
                    "unsupported_reason": "Table de conversion A2L invalide : " + str(error),
                }
                if len(result["parse_errors"]) < 100:
                    result["parse_errors"].append(
                        {"name": item["name"], "reason": item["unsupported_reason"]}
                    )
            _unique(result["compu_tables"], item["name"], item)
    if not result["characteristics"]:
        result["warnings"].append("Aucune caractéristique décodable dans ce module.")
    if result["parse_errors"]:
        result["warnings"].append("Certains objets A2L malformés sont exclus du décodage.")
    return result


def _inverse_rational(coefficients, raw, limits):
    """Invert the declared physical-to-internal function without dropping terms.

    Rational arithmetic preserves the degree and discriminant exactly, including
    cancellation between widely scaled coefficients. Bounded-precision Decimal
    square roots supply candidates; their published floats must reproduce the
    source through the original rational function. Limits select inverse branches.
    An unresolved branch, pole or precision loss is rejected.
    """
    try:
        with localcontext() as context:
            context.prec = 96
            a, b, c, d, e, f = [Fraction(str(value)) for value in coefficients]
            target = Fraction(str(raw))
            aa, bb, cc = a - target * d, b - target * e, c - target * f

            def decimal(value):
                return Decimal(value.numerator) / Decimal(value.denominator)

            if aa == 0:
                if bb == 0:
                    raise ValueError("Conversion rationnelle indéterminée ou singulière.")
                candidates = [decimal(-cc / bb)]
            else:
                discriminant = bb * bb - 4 * aa * cc
                if discriminant < 0:
                    raise ValueError("Conversion rationnelle sans solution réelle.")
                if discriminant == 0:
                    candidates = [decimal(-bb / (2 * aa))]
                else:
                    square_root = decimal(discriminant).sqrt()
                    decimal_b = decimal(bb)
                    q = -(decimal_b + square_root.copy_sign(decimal_b)) / 2
                    candidates = [q / decimal(aa), decimal(cc) / q]
            lower, upper = [Decimal(str(value)) for value in limits]
            valid = []
            for root in candidates:
                if len(candidates) > 1 and not lower <= root <= upper:
                    continue
                value = float(root)
                if not math.isfinite(value) or abs(value) > 1e100:
                    continue
                published = Fraction(str(value))
                denominator = (d * published + e) * published + f
                if denominator == 0:
                    continue
                forward = ((a * published + b) * published + c) / denominator
                tolerance = abs(target) / 10**10 if target else Fraction(1, 10**12)
                if isinstance(raw, int):
                    tolerance = min(tolerance, Fraction(1, 10**7))
                if abs(forward - target) > tolerance:
                    continue
                valid.append(value)
            if len(valid) != 1:
                raise ValueError(
                    "Conversion rationnelle ambiguë, singulière, hors domaine ou précision insuffisante."
                )
            return valid[0]
    except (DecimalException, OverflowError, ZeroDivisionError) as error:
        raise ValueError("Conversion rationnelle numériquement indéterminée.") from error


def _conversion(description, name, values, limits):
    if name == "NO_COMPU_METHOD":
        return values[:], ""
    method = description["compu_methods"].get(name)
    if method is None:
        raise ValueError(f"Conversion A2L absente : {name}.")
    kind = method["kind"]
    table = None
    keys = []
    if kind in {"TAB_INTP", "TAB_NOINTP", "TAB_VERB"}:
        table = description["compu_tables"].get(method["table_ref"])
        if table and table.get("unsupported_reason"):
            raise ValueError(table["unsupported_reason"])
        if not table or table["kind"] != kind:
            raise ValueError("Table de conversion absente ou incohérente.")
        keys = [pair[0] for pair in table["pairs"]]
        if any(left >= right for left, right in zip(keys, keys[1:])):
            raise ValueError("Entrées de conversion non strictement croissantes.")
    result = []
    for raw in values:
        if kind == "IDENTICAL":
            value = raw
        elif kind == "LINEAR" and method["linear"]:
            factor, offset = method["linear"]
            value = raw * factor + offset
        elif kind == "RAT_FUNC" and method["coefficients"]:
            value = _inverse_rational(method["coefficients"], raw, limits)
        elif kind in {"TAB_INTP", "TAB_NOINTP", "TAB_VERB"}:
            pairs = table["pairs"]
            index = bisect_left(keys, raw)
            if index < len(keys) and keys[index] == raw:
                value = pairs[index][1]
            elif kind == "TAB_INTP" and 0 < index < len(keys):
                x0, y0 = pairs[index - 1]
                x1, y1 = pairs[index]
                value = y0 + (raw - x0) * (y1 - y0) / (x1 - x0)
            elif table["default"] is not None:
                value = table["default"] if kind == "TAB_VERB" else _number(table["default"])
            else:
                raise ValueError("Valeur absente du domaine de la table de conversion.")
        else:
            raise ValueError(f"Conversion non prise en charge : {kind}.")
        if not isinstance(value, str) and (not math.isfinite(value) or abs(value) > 1e100):
            raise ValueError("Résultat de conversion non fini ou excessif.")
        result.append(value)
    return result, method["unit"]


def _record(description, layout_name, address, dimensions, image, endian, ranges):
    layout = description["record_layouts"].get(layout_name)
    if not layout or layout["unsupported_reason"]:
        raise ValueError("Disposition mémoire absente ou non prise en charge.")
    alignments = {**description["alignments"], **layout["alignments"]}
    dimensions = dimensions[:]
    counts, axes, functions = {}, {}, None
    cursor = address
    fields = layout["fields"]
    for field in fields:
        kind, dtype = field["kind"], field["dtype"]
        if kind == "RESERVED":
            dtype = {"BYTE": "UBYTE", "WORD": "UWORD", "LONG": "ULONG"}.get(dtype, dtype)
        if dtype not in TYPES:
            raise ValueError(f"Type de stockage non pris en charge : {dtype}.")
        fmt, width, alignment_key = TYPES[dtype]
        alignment = alignments.get(alignment_key, 1)
        cursor += (-cursor) % alignment
        if kind.startswith("NO_AXIS_PTS_"):
            axis = ord(kind[-1]) - ord("X")
            if axis not in range(len(dimensions)) or dtype.startswith("FLOAT"):
                raise ValueError("Compteur d'axe incompatible avec l'objet.")
            count = 1
        elif kind.startswith("AXIS_PTS_"):
            axis = ord(kind[-1]) - ord("X")
            if axis not in range(len(dimensions)):
                raise ValueError("Axe mémoire incompatible avec l'objet.")
            count = dimensions[axis]
            if field.get("addressing") != "DIRECT" or field.get("order") != "INDEX_INCR":
                raise ValueError("Adressage indirect ou ordre d'axe non pris en charge.")
            later_count = any(
                f["kind"] == "NO_AXIS_PTS_" + kind[-1] and f["position"] > field["position"]
                for f in fields
            )
            if later_count:
                raise ValueError(
                    "Compteur d'axe placé après ses valeurs : disposition non prise en charge."
                )
        elif kind == "FNC_VALUES":
            if field.get("addressing") != "DIRECT" or field.get("order") not in {
                "ROW_DIR",
                "COLUMN_DIR",
            }:
                raise ValueError("Adressage ou ordre de table non pris en charge.")
            if any(
                f["kind"].startswith("NO_AXIS_PTS_") and f["position"] > field["position"]
                for f in fields
            ):
                raise ValueError("Compteur d'axe placé après les valeurs de table.")
            count = math.prod(dimensions) if dimensions else 1
        elif kind == "RESERVED":
            count = 1
        else:
            raise ValueError("Élément de disposition mémoire non pris en charge.")
        if count < 1 or count > MAX_VALUES:
            raise ValueError("Taille de table hors limites.")
        size = count * width
        raw = image.read(cursor, size)
        values = [v[0] for v in struct.iter_unpack(("<" if endian == "little" else ">") + fmt, raw)]
        if any(not math.isfinite(value) for value in values):
            raise ValueError("Valeur mémoire non finie.")
        ranges.append({"address": cursor, "size": size})
        cursor += size
        if kind.startswith("NO_AXIS_PTS_"):
            actual = _integer(values[0], 1, min(MAX_AXIS_POINTS, dimensions[axis]))
            if layout["static"] and actual != dimensions[axis]:
                raise ValueError(
                    "Disposition statique avec dimensions variables non prise en charge."
                )
            dimensions[axis] = actual
            counts[axis] = actual
        elif kind.startswith("AXIS_PTS_"):
            axes[axis] = values
        elif kind == "FNC_VALUES":
            if functions is not None:
                raise ValueError("Plusieurs blocs de valeurs dans une disposition.")
            functions = {"raw_values": values, "order": field["order"], "dtype": dtype}
    return {"dimensions": dimensions, "axes": axes, "functions": functions, "counts": counts}


def decode_characteristic(description, name, image, address_shift=0):
    """Decode only explicit direct-addressed objects; never alter firmware contents."""
    if (
        isinstance(address_shift, bool)
        or not isinstance(address_shift, int)
        or abs(address_shift) > 0xFFFFFFFF
    ):
        raise ValueError("Décalage d'adresse invalide.")
    matches = [c for c in description["characteristics"] if c["name"] == name]
    if len(matches) != 1:
        raise ValueError("Caractéristique introuvable ou ambiguë.")
    characteristic = matches[0]
    if characteristic["unsupported_reason"]:
        raise ValueError(characteristic["unsupported_reason"])
    endian = characteristic["byte_order"] or description["byte_order"]
    if endian not in {"little", "big"}:
        raise ValueError("Ordre des octets absent ou non pris en charge dans l'A2L.")
    ranges, axes, dimensions, warnings = [], [], [], []
    for axis in characteristic["axis_descriptors"]:
        if axis["deposit"] != "ABSOLUTE":
            raise ValueError("Axes différentiels non pris en charge.")
        prepared = {**axis, "raw_values": None}
        if axis["kind"] == "FIX_AXIS":
            raw = axis.get("fixed_values")
            if not raw:
                raise ValueError("Valeurs d'axe fixe manquantes.")
            prepared["raw_values"] = raw
        elif axis["kind"] == "COM_AXIS":
            shared = description["axes"].get(axis["axis_pts_ref"])
            if not shared or shared["deposit"] != "ABSOLUTE" or shared.get("unsupported_reason"):
                raise ValueError("Axe commun absent ou différentiel.")
            if axis["conversion"] not in {"NO_COMPU_METHOD", shared["conversion"]}:
                raise ValueError("Conversions contradictoires pour un axe commun.")
            memory = _record(
                description,
                shared["record_layout"],
                shared["address"] + address_shift,
                [shared["max_points"]],
                image,
                shared["byte_order"] or endian,
                ranges,
            )
            raw = memory["axes"].get(0)
            if raw is None:
                raise ValueError("Disposition d'axe commun sans points d'axe.")
            if len(raw) > axis["max_points"]:
                raise ValueError("Axe commun plus grand que l'axe de la caractéristique.")
            prepared.update(
                raw_values=raw,
                conversion=shared["conversion"],
                address=shared["address"] + address_shift,
            )
        elif axis["kind"] != "STD_AXIS":
            raise ValueError("Type d'axe non pris en charge : " + axis["kind"])
        dimensions.append(
            len(prepared["raw_values"])
            if prepared["raw_values"] is not None
            else axis["max_points"]
        )
        axes.append(prepared)
    address = characteristic["address"] + address_shift
    memory = _record(
        description, characteristic["record_layout"], address, dimensions, image, endian, ranges
    )
    if memory["functions"] is None:
        raise ValueError("Disposition mémoire sans valeurs de caractéristique.")
    for index, axis in enumerate(axes):
        if axis["kind"] != "STD_AXIS" and index in memory["axes"]:
            raise ValueError(
                "Axe externe ou fixe contredit par des points stockés dans la caractéristique."
            )
        raw = memory["axes"].get(index) if axis["kind"] == "STD_AXIS" else axis["raw_values"]
        if raw is None or len(raw) != memory["dimensions"][index]:
            raise ValueError("Points d'axe absents ou dimensions contradictoires.")
        converted, unit = _conversion(
            description, axis["conversion"], raw, (axis["lower_limit"], axis["upper_limit"])
        )
        if any(isinstance(value, str) for value in converted):
            raise ValueError("Axes textuels non pris en charge.")
        if any(a >= b for a, b in zip(converted, converted[1:])):
            warnings.append("Axe non strictement croissant : " + axis["input_quantity"])
        axis.update(raw_values=raw, values=converted, unit=unit)
    raw = memory["functions"]["raw_values"]
    values, unit = _conversion(
        description,
        characteristic["conversion"],
        raw,
        (characteristic["lower_limit"], characteristic["upper_limit"]),
    )
    if any(
        isinstance(value, (float, int))
        and not characteristic["lower_limit"] - 1e-9
        <= value
        <= characteristic["upper_limit"] + 1e-9
        for value in values
    ):
        warnings.append("Certaines valeurs dépassent les limites physiques déclarées.")
    nx = memory["dimensions"][0] if memory["dimensions"] else 1
    ny = memory["dimensions"][1] if len(memory["dimensions"]) > 1 else 1

    def matrix(sequence):
        if memory["functions"]["order"] == "COLUMN_DIR" and len(memory["dimensions"]) == 2:
            return [[sequence[x * ny + y] for x in range(nx)] for y in range(ny)]
        return [sequence[y * nx : (y + 1) * nx] for y in range(ny)]

    return {
        "name": name,
        "description": characteristic["description"],
        "kind": characteristic["kind"],
        "address": address,
        "declared_address": characteristic["address"],
        "address_shift": address_shift,
        "source_sha256": image.source_sha256,
        "definition_sha256": description["source_sha256"],
        "unit": characteristic["unit"] or unit,
        "raw_values": raw,
        "values": values,
        "matrix": matrix(values),
        "raw_matrix": matrix(raw),
        "axes": axes,
        "columns": nx,
        "rows": ny,
        "dtype": memory["functions"]["dtype"],
        "storage_order": memory["functions"]["order"],
        "byte_order": endian,
        "interpretation": "a2l_calibration",
        "firmware_derived": True,
        "measured": False,
        "read_ranges": ranges,
        "warnings": warnings,
        "compatibility_notice": "Décodage selon la définition fournie ; la compatibilité complète du firmware doit être validée.",
    }
