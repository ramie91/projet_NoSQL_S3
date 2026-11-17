import hashlib
import struct

import pytest

from mapgarage.calibration import decode_characteristic, parse_a2l

MINIMAL_A2L = b"""
ASAP2_VERSION 1 71
/begin PROJECT Test "test"
 /begin MODULE ECU "test"
  /begin MOD_PAR "test" EPK "TEST_EPK" ADDR_EPK 0x80 ECU "TEST" /end MOD_PAR
  /begin MOD_COMMON "" BYTE_ORDER MSB_LAST ALIGNMENT_BYTE 1 ALIGNMENT_WORD 2 /end MOD_COMMON
  /begin COMPU_METHOD rpm "rpm" RAT_FUNC "%6.1" "rpm" COEFFS 0 1 0 0 0 0.25 /end COMPU_METHOD
  /begin COMPU_METHOD torque "Torque" LINEAR "%6.1" "Nm" COEFFS_LINEAR 0.1 0 /end COMPU_METHOD
  /begin RECORD_LAYOUT Table
   NO_AXIS_PTS_X 1 UBYTE
   NO_AXIS_PTS_Y 2 UBYTE
   AXIS_PTS_X 3 UWORD INDEX_INCR DIRECT
   AXIS_PTS_Y 4 UWORD INDEX_INCR DIRECT
   FNC_VALUES 5 UWORD COLUMN_DIR DIRECT
  /end RECORD_LAYOUT
  /begin CHARACTERISTIC Limit "Torque table" MAP 0x100 Table 0 torque 0 1000
   /begin AXIS_DESCR STD_AXIS Speed rpm 2 0 10000 /end AXIS_DESCR
   /begin AXIS_DESCR STD_AXIS Load NO_COMPU_METHOD 3 0 100 /end AXIS_DESCR
  /end CHARACTERISTIC
 /end MODULE
/end PROJECT
"""


class Image:
    def __init__(self, data, base=0):
        self.data, self.base = data, base
        self.source_sha256 = hashlib.sha256(data).hexdigest()

    def read(self, address, size):
        offset = address - self.base
        if offset < 0 or offset + size > len(self.data):
            raise ValueError("Trou dans l'image mémoire.")
        return self.data[offset : offset + size]


def table_image():
    return Image(
        bytes([2, 3]) + struct.pack("<11H", 4000, 8000, 10, 20, 30, 100, 200, 300, 400, 500, 600),
        0x100,
    )


def test_nested_parser_preserves_identity_and_decodes_column_order():
    description = parse_a2l(MINIMAL_A2L)
    assert description["identity"] == {"epk": "TEST_EPK", "epk_address": 128, "ecu": "TEST"}
    assert len(description["characteristics"]) == 1
    result = decode_characteristic(description, "Limit", table_image())
    assert result["axes"][0]["values"] == [1000, 2000]
    assert result["axes"][1]["values"] == [10, 20, 30]
    assert result["matrix"] == [[10, 40], [20, 50], [30, 60]]
    assert result["raw_matrix"] == [[100, 400], [200, 500], [300, 600]]
    assert result["unit"] == "Nm" and result["firmware_derived"] and not result["measured"]
    assert result["read_ranges"][2] == {"address": 258, "size": 4}
    assert result["definition_sha256"] == hashlib.sha256(MINIMAL_A2L).hexdigest()


def test_padding_for_word_after_byte_count_and_explicit_address_shift():
    source = b"""
    /begin MODULE Demo ""
      /begin MOD_COMMON "" BYTE_ORDER MSB_LAST ALIGNMENT_WORD 2 /end MOD_COMMON
      /begin COMPU_METHOD id "" IDENTICAL "%f" "s" /end COMPU_METHOD
      /begin RECORD_LAYOUT Curve NO_AXIS_PTS_X 1 UBYTE AXIS_PTS_X 2 UWORD INDEX_INCR DIRECT FNC_VALUES 3 UBYTE ROW_DIR DIRECT /end RECORD_LAYOUT
      /begin CHARACTERISTIC Cooling "" CURVE 0x100 Curve 0 id 0 255
       /begin AXIS_DESCR STD_AXIS time id 3 0 65535 /end AXIS_DESCR
      /end CHARACTERISTIC
    /end MODULE
    """
    data = bytes([3, 0xAA]) + struct.pack("<3H", 0, 10, 100) + bytes([128, 64, 0])
    result = decode_characteristic(
        parse_a2l(source), "Cooling", Image(data, 0x200), address_shift=0x100
    )
    assert result["axes"][0]["values"] == [0, 10, 100]
    assert result["values"] == [128, 64, 0]
    assert result["read_ranges"][1]["address"] == 0x202


def test_common_axes_and_signed_values():
    source = b"""
    /begin MODULE Demo ""
     /begin MOD_COMMON "" BYTE_ORDER MSB_FIRST ALIGNMENT_WORD 2 /end MOD_COMMON
     /begin COMPU_METHOD id "" IDENTICAL "%f" "rpm" /end COMPU_METHOD
     /begin RECORD_LAYOUT Shared NO_AXIS_PTS_X 1 UWORD AXIS_PTS_X 2 UWORD INDEX_INCR DIRECT /end RECORD_LAYOUT
     /begin RECORD_LAYOUT Values FNC_VALUES 1 SBYTE ROW_DIR DIRECT /end RECORD_LAYOUT
     /begin AXIS_PTS Speed "" 0x100 n Shared 0 id 3 0 10000 /end AXIS_PTS
     /begin CHARACTERISTIC Angle "" CURVE 0x108 Values 0 id -128 127
      /begin AXIS_DESCR COM_AXIS n id 3 0 10000 AXIS_PTS_REF Speed /end AXIS_DESCR
     /end CHARACTERISTIC
    /end MODULE
    """
    image = Image(struct.pack(">4H", 3, 1000, 2000, 3000) + bytes([255, 0, 16]), 0x100)
    result = decode_characteristic(parse_a2l(source), "Angle", image)
    assert result["axes"][0]["values"] == [1000, 2000, 3000]
    assert result["values"] == [-1, 0, 16]


def scalar_source(method, extra=""):
    return f"""
    /begin MODULE Demo ""
     /begin MOD_COMMON "" BYTE_ORDER MSB_LAST /end MOD_COMMON
     {method}
     {extra}
     /begin RECORD_LAYOUT Value FNC_VALUES 1 UWORD ROW_DIR DIRECT /end RECORD_LAYOUT
     /begin CHARACTERISTIC Sample "" VALUE 0 Value 0 convert -1000 1000 /end CHARACTERISTIC
    /end MODULE
    """.encode()


def test_rational_conversion_is_inverted_and_reciprocal_poles_rejected():
    source = scalar_source(
        '/begin COMPU_METHOD convert "" RAT_FUNC "%f" "s" COEFFS 0 0 256 0 1 0 /end COMPU_METHOD'
    )
    assert decode_characteristic(parse_a2l(source), "Sample", Image(struct.pack("<H", 128)))[
        "values"
    ] == [2]
    with pytest.raises(ValueError, match="singulière"):
        decode_characteristic(parse_a2l(source), "Sample", Image(b"\0\0"))


def test_ambiguous_quadratic_conversion_is_rejected():
    source = scalar_source(
        '/begin COMPU_METHOD convert "" RAT_FUNC "%f" "" COEFFS 1 0 0 0 0 1 /end COMPU_METHOD'
    )
    with pytest.raises(ValueError, match="ambiguë"):
        decode_characteristic(parse_a2l(source), "Sample", Image(b"\x04\0"))


def test_quadratic_inverse_avoids_cancellation_and_selects_unique_physical_root():
    source = scalar_source(
        '/begin COMPU_METHOD convert "" RAT_FUNC "%f" "" COEFFS 1 1e8 0 0 0 1 /end COMPU_METHOD'
    )
    result = decode_characteristic(parse_a2l(source), "Sample", Image(b"\x01\0"))
    assert result["values"][0] == pytest.approx(1e-8)


def rational_source(coefficients, dtype="UWORD"):
    source = scalar_source(
        '/begin COMPU_METHOD convert "" RAT_FUNC "%f" "" COEFFS '
        + coefficients
        + " /end COMPU_METHOD"
    )
    return source.replace(b"-1000 1000", b"0 1e100").replace(b"UWORD", dtype.encode())


def test_nonzero_quadratic_terms_are_not_dropped_by_absolute_tolerance():
    source = rational_source("1e-16 1 0 0 0 1e100")
    result = decode_characteristic(parse_a2l(source), "Sample", Image(b"\x01\0"))
    assert result["values"] == pytest.approx([1e58])


@pytest.mark.parametrize(
    "coefficients,raw,expected",
    [
        ("0 1e-300 0 0 0 2.5e-301", 4, 1),
        ("0 1e100 0 0 0 2.5e99", 4, 1),
        ("1 2 0 1 1 1", 1, 1),
        ("1 -2 1 0 0 1", 0, 1),
        ("1 0 0 0 1 0", 3, 3),
    ],
)
def test_rational_scale_invariance_exact_degeneracy_and_repeated_roots(coefficients, raw, expected):
    result = decode_characteristic(
        parse_a2l(rational_source(coefficients)), "Sample", Image(struct.pack("<H", raw))
    )
    assert result["values"] == pytest.approx([expected])


@pytest.mark.parametrize(
    "coefficients,raw,expected",
    [
        ("0 1 0 0 0 1e-208", 1e308, 1e100),
        ("1e100 0 0 0 0 1e-100", 1e308, 1e54),
        ("0 1 0 0 0 1", 1e-300, 1e-300),
    ],
)
def test_finite_extremes_are_solved_without_intermediate_float_overflow(
    coefficients, raw, expected
):
    result = decode_characteristic(
        parse_a2l(rational_source(coefficients, "FLOAT64_IEEE")),
        "Sample",
        Image(struct.pack("<d", raw)),
    )
    assert result["values"][0] == pytest.approx(expected, rel=1e-12, abs=0)


@pytest.mark.parametrize(
    "coefficients,raw",
    [("1 1 1 1 1 1", 1), ("0 0 0 0 0 1", 1), ("1 0 1 0 0 1", 0), ("0 1 -1 0 1 -1", 0)],
)
def test_rational_constant_cases_no_real_roots_and_denominator_poles_are_rejected(
    coefficients, raw
):
    with pytest.raises(ValueError, match="rationnelle"):
        decode_characteristic(
            parse_a2l(rational_source(coefficients)), "Sample", Image(struct.pack("<H", raw))
        )


def test_close_distinct_inverse_branches_are_not_merged_as_one_root():
    source = rational_source("1 -2 1 0 0 1", "FLOAT64_IEEE").replace(b"0 1e100", b"0 2")
    with pytest.raises(ValueError, match="ambiguë"):
        decode_characteristic(parse_a2l(source), "Sample", Image(struct.pack("<d", 1e-20)))


def test_published_float_must_reproduce_tiny_and_large_raw_values():
    source = rational_source("0 1 0 0 0 1e-100", "FLOAT64_IEEE")
    with pytest.raises(ValueError, match="précision"):
        decode_characteristic(parse_a2l(source), "Sample", Image(struct.pack("<d", 1e-300)))
    source = rational_source("0 1 0 0 0 1", "A_UINT64")
    with pytest.raises(ValueError, match="précision"):
        decode_characteristic(parse_a2l(source), "Sample", Image(struct.pack("<Q", 2**53 + 1)))


def test_address_and_counter_literals_are_checked_before_float_rounding():
    for address in ["256.00000000000000001", "4294967295.00000001"]:
        source = MINIMAL_A2L.replace(b"MAP 0x100", ("MAP " + address).encode())
        description = parse_a2l(source)
        assert description["characteristics"][0]["address"] is None
        assert description["parse_errors"]
    source = MINIMAL_A2L.replace(b"ADDR_EPK 0x80", b"ADDR_EPK 128.00000000000000001")
    with pytest.raises(ValueError, match="Entier A2L hors limites"):
        parse_a2l(source)
    source = MINIMAL_A2L.replace(b"rpm 2 0", b"rpm 2.0000000000000000001 0")
    assert parse_a2l(source)["characteristics"][0]["unsupported_reason"]


@pytest.mark.parametrize("literal", ["1e-400", "1.0000000000000000001"])
def test_unrepresentable_conversion_literals_are_not_silently_zero_or_integer(literal):
    source = scalar_source(
        '/begin COMPU_METHOD convert "" LINEAR "%f" "" COEFFS_LINEAR '
        + literal
        + " 0 /end COMPU_METHOD"
    )
    with pytest.raises(ValueError, match="non représentable"):
        parse_a2l(source)


def test_64_bit_integer_conversion_keys_remain_exact_and_distinct():
    source = scalar_source(
        '/begin COMPU_METHOD convert "" TAB_NOINTP "%f" "" COMPU_TAB_REF table /end COMPU_METHOD',
        '/begin COMPU_TAB table "" TAB_NOINTP 2 9007199254740992 3 9007199254740993 7 /end COMPU_TAB',
    ).replace(b"UWORD", b"A_UINT64")
    description = parse_a2l(source)
    assert description["compu_tables"]["table"]["pairs"] == [[2**53, 3], [2**53 + 1, 7]]
    assert decode_characteristic(description, "Sample", Image(struct.pack("<Q", 2**53 + 1)))[
        "values"
    ] == [7]


def test_large_integer_coefficients_keep_exact_cancellation_in_inverse_polynomial():
    common = 10**99
    source = rational_source(f"{2 * common + 3} 0 0 {common + 1} 0 1")
    result = decode_characteristic(parse_a2l(source), "Sample", Image(b"\x02\0"))
    assert result["values"][0] == pytest.approx(2**0.5)


def test_tiny_discriminant_does_not_turn_distinct_branches_into_repeated_root():
    source = rational_source("1 -2 2 5e-324 0 1").replace(b"0 1e100", b"0 2")
    with pytest.raises(ValueError, match="ambiguë"):
        decode_characteristic(parse_a2l(source), "Sample", Image(b"\x01\0"))


def test_numeric_magnitude_bound_is_compared_without_decimal_context_rounding():
    source = rational_source(f"0 {10**100 + 1} 0 0 0 1")
    with pytest.raises(ValueError, match="excessif"):
        parse_a2l(source)


@pytest.mark.parametrize(
    "kind,raw,expected", [("TAB_INTP", 5, 50), ("TAB_NOINTP", 10, 100), ("TAB_VERB", 10, "on")]
)
def test_explicit_conversion_tables(kind, raw, expected):
    method = f'/begin COMPU_METHOD convert "" {kind} "%f" "" COMPU_TAB_REF table /end COMPU_METHOD'
    pairs = '0 "off" 10 "on"' if kind == "TAB_VERB" else "0 0 10 100"
    token = "COMPU_VTAB" if kind == "TAB_VERB" else "COMPU_TAB"
    source = scalar_source(method, f'/begin {token} table "" {kind} 2 {pairs} /end {token}')
    assert decode_characteristic(parse_a2l(source), "Sample", Image(struct.pack("<H", raw)))[
        "values"
    ] == [expected]
    with pytest.raises(ValueError, match="domaine"):
        decode_characteristic(parse_a2l(source), "Sample", Image(struct.pack("<H", 11)))


def test_fixed_axis_and_quoted_markers_do_not_become_syntax():
    source = b"""
    /begin MODULE Demo "/begin"
     /begin MOD_COMMON "" BYTE_ORDER MSB_LAST /end MOD_COMMON
     /begin COMPU_METHOD id "/end" IDENTICAL "%f" "" /end COMPU_METHOD
     /begin RECORD_LAYOUT Value FNC_VALUES 1 UBYTE ROW_DIR DIRECT /end RECORD_LAYOUT
     /begin CHARACTERISTIC Gear "/* not a comment */" CURVE 0 Value 0 id 0 100
      /begin AXIS_DESCR FIX_AXIS gear id 4 0 3 FIX_AXIS_PAR 0 0 4 /end AXIS_DESCR
     /end CHARACTERISTIC
    /end MODULE
    """
    result = decode_characteristic(parse_a2l(source), "Gear", Image(bytes([1, 2, 3, 4])))
    assert result["axes"][0]["values"] == [0, 1, 2, 3]


@pytest.mark.parametrize("block", ["MOD_COMMON", "MOD_PAR"])
def test_duplicate_singular_module_metadata_cannot_select_one_silently(block):
    source = MINIMAL_A2L.replace(
        b"/end MODULE", f'/begin {block} "duplicate" /end {block} /end MODULE'.encode()
    )
    with pytest.raises(ValueError, match="singulier dupliqué"):
        parse_a2l(source)


def test_fixed_axis_option_name_in_header_does_not_become_an_option():
    source = b"""
    /begin MODULE M ""
     /begin MOD_COMMON "" BYTE_ORDER MSB_LAST /end MOD_COMMON
     /begin RECORD_LAYOUT L FNC_VALUES 1 UWORD ROW_DIR DIRECT /end RECORD_LAYOUT
     /begin CHARACTERISTIC V "" CURVE 0 L 0 NO_COMPU_METHOD 0 65535
      /begin AXIS_DESCR FIX_AXIS FIX_AXIS_PAR_DIST NO_COMPU_METHOD 1 0 10 /end AXIS_DESCR
     /end CHARACTERISTIC
    /end MODULE
    """
    description = parse_a2l(source)
    assert description["parse_errors"]
    with pytest.raises(ValueError, match="une seule définition"):
        decode_characteristic(description, "V", Image(b"\0\0"))
    valid = source.replace(b"1 0 10 /end AXIS_DESCR", b"1 0 10 FIX_AXIS_PAR 5 0 1 /end AXIS_DESCR")
    assert decode_characteristic(parse_a2l(valid), "V", Image(b"\0\0"))["axes"][0]["values"] == [5]


def test_conflicting_fixed_axis_options_are_not_selected_by_priority():
    source = b"""
    /begin MODULE M ""
     /begin MOD_COMMON "" BYTE_ORDER MSB_LAST /end MOD_COMMON
     /begin RECORD_LAYOUT L FNC_VALUES 1 UWORD ROW_DIR DIRECT /end RECORD_LAYOUT
     /begin CHARACTERISTIC V "" CURVE 0 L 0 NO_COMPU_METHOD 0 65535
      /begin AXIS_DESCR FIX_AXIS gear NO_COMPU_METHOD 1 0 10
       FIX_AXIS_PAR 5 0 1 FIX_AXIS_PAR_DIST 6 1 1
      /end AXIS_DESCR
     /end CHARACTERISTIC
    /end MODULE
    """
    description = parse_a2l(source)
    with pytest.raises(ValueError, match="une seule définition"):
        decode_characteristic(description, "V", Image(b"\0\0"))


def test_malformed_unused_conversion_table_is_isolated_without_repairing_it():
    extra = (
        '/begin COMPU_VTAB broken "description "inside" text" TAB_VERB 1 0 "off" /end COMPU_VTAB'
    )
    source = scalar_source(
        '/begin COMPU_METHOD convert "" IDENTICAL "%f" "" /end COMPU_METHOD', extra
    )
    description = parse_a2l(source)
    assert description["compu_tables"]["broken"]["kind"] == "UNSUPPORTED"
    assert description["parse_errors"][0]["name"] == "broken" and description["warnings"]
    assert decode_characteristic(description, "Sample", Image(b"\x01\0"))["values"] == [1]
    source = scalar_source(
        '/begin COMPU_METHOD convert "" TAB_VERB "%f" "" COMPU_TAB_REF broken /end COMPU_METHOD',
        extra,
    )
    with pytest.raises(ValueError, match="Table de conversion A2L invalide"):
        decode_characteristic(parse_a2l(source), "Sample", Image(b"\x01\0"))
    with pytest.raises(ValueError, match="dupliqué"):
        parse_a2l(source.replace(extra.encode(), (extra + "\n" + extra).encode()))


def test_adjacent_comments_and_a2ml_punctuation_are_lexed_separately():
    source = MINIMAL_A2L.replace(
        b"ASAP2_VERSION 1 71",
        b"ASAP2_VERSION 1 71 /* before */\n/begin A2ML struct { ulong;/* adjacent */ }; /end A2ML",
    )
    assert parse_a2l(source)["characteristics"][0]["name"] == "Limit"


def test_malformed_characteristic_is_reported_without_guessing_its_address():
    source = MINIMAL_A2L.replace(
        b"/end MODULE",
        b'/begin CHARACTERISTIC Broken "text "inside" text" VALUE 0 Table 0 torque 0 100 /end CHARACTERISTIC /end MODULE',
    )
    description = parse_a2l(source)
    invalid = description["characteristics"][1]
    assert invalid["name"] == "Broken" and invalid["address"] is None
    assert invalid["kind"] == "UNSUPPORTED" and description["parse_errors"]
    assert decode_characteristic(description, "Limit", table_image())["matrix"][0] == [10, 40]
    with pytest.raises(ValueError, match="En-tête"):
        decode_characteristic(description, "Broken", table_image())


def test_unknown_byte_orders_duplicate_fields_and_formulas_are_not_approximated():
    with pytest.raises(ValueError, match="Ordre d'octets"):
        parse_a2l(MINIMAL_A2L.replace(b"MSB_LAST", b"MSB_FIRST_MSW_LAST"))
    with pytest.raises(ValueError, match="Composants"):
        parse_a2l(
            MINIMAL_A2L.replace(
                b"NO_AXIS_PTS_X 1 UBYTE", b"NO_AXIS_PTS_X 1 UBYTE NO_AXIS_PTS_X 6 UBYTE"
            )
        )
    source = scalar_source(
        '/begin COMPU_METHOD convert "" FORM "%f" "" /begin FORMULA "os.system(...)" /end FORMULA /end COMPU_METHOD'
    )
    with pytest.raises(ValueError, match="FORM"):
        decode_characteristic(parse_a2l(source), "Sample", Image(b"\0\0"))


@pytest.mark.parametrize(
    "source",
    [
        b'/begin MODULE Demo "" /end PROJECT',
        b'/begin MODULE Demo "unterminated',
        b'/begin MODULE Demo "" /* unterminated',
        b'/include "external.a2l"',
        b'/begin MODULE A "" /end MODULE /begin MODULE B "" /end MODULE',
    ],
)
def test_malformed_and_external_inputs_are_rejected(source):
    with pytest.raises(ValueError):
        parse_a2l(source)


def test_unsupported_memory_constructs_are_never_silently_decoded():
    for original, replacement in [
        (b"COLUMN_DIR DIRECT", b"COLUMN_DIR PWORD"),
        (b"COLUMN_DIR", b"ALTERNATE_WITH_X"),
    ]:
        description = parse_a2l(MINIMAL_A2L.replace(original, replacement))
        with pytest.raises(ValueError, match="Adressage"):
            decode_characteristic(description, "Limit", table_image())
    description = parse_a2l(MINIMAL_A2L.replace(b"FORMAT_NEVER", b"FORMAT_NEVER"))
    with pytest.raises(ValueError, match="introuvable"):
        decode_characteristic(description, "missing", table_image())
    bad = parse_a2l(MINIMAL_A2L.replace(b"0 torque 0 1000", b"0 torque 0 1000 BIT_MASK 0xFF"))
    with pytest.raises(ValueError, match="BIT_MASK"):
        decode_characteristic(bad, "Limit", table_image())


def test_unmapped_data_nonfinite_values_and_oversized_counts_are_rejected():
    description = parse_a2l(MINIMAL_A2L)
    with pytest.raises(ValueError, match="Trou"):
        decode_characteristic(description, "Limit", Image(b"\x02\x03", 0x100))
    with pytest.raises(ValueError, match="limites"):
        decode_characteristic(description, "Limit", Image(bytes([255, 3]) + b"\0" * 32, 0x100))
    source = scalar_source(
        '/begin COMPU_METHOD convert "" IDENTICAL "%f" "" /end COMPU_METHOD'
    ).replace(b"UWORD", b"FLOAT32_IEEE")
    with pytest.raises(ValueError, match="non finie"):
        decode_characteristic(parse_a2l(source), "Sample", Image(struct.pack("<f", float("nan"))))
