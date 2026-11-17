import pytest

from mapgarage.diagnostics import parse_odx


def odx(body):
    return f'<ODX xmlns="urn:asam"><ECU-VARIANT ID="V"><SHORT-NAME>ECU_V1</SHORT-NAME>{body}</ECU-VARIANT></ODX>'.encode()


def dtc(identifier="first", code="32067", display="U300100"):
    return f'<DTC ID="{identifier}"><SHORT-NAME>Fault</SHORT-NAME><TROUBLE-CODE>{code}</TROUBLE-CODE><DISPLAY-TROUBLE-CODE>{display}</DISPLAY-TROUBLE-CODE><LONG-NAME>Défaut fourni</LONG-NAME></DTC>'


def test_odx_preserves_manufacturer_numeric_display_mapping_and_duplicates():
    result = parse_odx(odx(dtc() + dtc("second", "32068")))
    assert result["dtc_count"] == 2
    assert result["dtcs"][0]["numeric_code"] == 32067
    assert result["dtcs"][0]["display_code"] == "U300100"
    assert result["dtcs"][1]["display_code"] == "U300100"
    assert result["dtcs"][0]["layer"] == "ECU_V1"
    assert not result["vehicle_faults_observed"] and not result["firmware_addresses_resolved"]


def test_odx_distinguishes_all_dtcs_selector_from_fault_definition():
    result = parse_odx(
        odx(dtc("selector", "16777215", "All Supported DTCs") + '<DTC-REF ID-REF="external"/>')
    )
    assert result["dtc_count"] == 0 and result["selector_count"] == 1
    assert result["reference_count"] == 1
    assert result["dtcs"][0]["is_selector"]


@pytest.mark.parametrize(
    "body", [dtc(code="garbage"), dtc(code="16777216"), dtc(code="-1"), dtc() + dtc()]
)
def test_odx_rejects_invalid_codes_and_ambiguous_ids(body):
    with pytest.raises(ValueError):
        parse_odx(odx(body))


def test_odx_does_not_invent_faults_for_missing_external_definitions():
    result = parse_odx(odx('<DTC-REF ID-REF="missing"/>'))
    assert result["dtc_count"] == 0 and result["reference_count"] == 1


@pytest.mark.parametrize("data", [b"", b"<ODX>", b'<!DOCTYPE x [<!ENTITY e "boom">]><ODX/>'])
def test_odx_refuses_malformed_and_entity_documents(data):
    with pytest.raises(ValueError):
        parse_odx(data)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-32"])
def test_odx_blocks_dtd_and_entities_in_all_encodings(encoding):
    text = (
        '<?xml version="1.0" encoding="'
        + encoding
        + '"?><!DOCTYPE ODX [<!ENTITY unsafe "EXPANDED">]><ODX><DTC ID="a"><TROUBLE-CODE>1</TROUBLE-CODE><LONG-NAME>&unsafe;</LONG-NAME></DTC></ODX>'
    )
    with pytest.raises(ValueError):
        parse_odx(text.encode(encoding))


def test_odx_accepts_utf16_without_dtd():
    text = '<?xml version="1.0" encoding="utf-16"?><ODX><DTC ID="a"><TROUBLE-CODE>256</TROUBLE-CODE><DISPLAY-TROUBLE-CODE>P0100</DISPLAY-TROUBLE-CODE></DTC></ODX>'
    assert parse_odx(text.encode("utf-16"))["dtcs"][0]["display_code"] == "P0100"


def test_unknown_xml_encoding_fails_as_invalid_source():
    with pytest.raises(ValueError, match="XML valide"):
        parse_odx(b'<?xml version="1.0" encoding="XYZ-INVALID"?><ODX/>')
