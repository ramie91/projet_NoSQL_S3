import csv
import hashlib
import io
import json
import struct

import pytest

from mapgarage.ecu import describe

A2L = b"""
ASAP2_VERSION 1 71
/begin PROJECT Test "API acceptance"
 /begin MODULE ECU "fixture"
  /begin MOD_PAR "" EPK "API_EPK" ADDR_EPK 0x20 ECU "test" /end MOD_PAR
  /begin MOD_COMMON "" BYTE_ORDER MSB_LAST ALIGNMENT_WORD 2 /end MOD_COMMON
  /begin COMPU_METHOD physical "Torque" LINEAR "%f" "Nm" COEFFS_LINEAR 0.1 0 /end COMPU_METHOD
  /begin COMPU_METHOD rpm "Speed" IDENTICAL "%f" "rpm" /end COMPU_METHOD
  /begin RECORD_LAYOUT Grid
   NO_AXIS_PTS_X 1 UBYTE NO_AXIS_PTS_Y 2 UBYTE
   AXIS_PTS_X 3 UWORD INDEX_INCR DIRECT AXIS_PTS_Y 4 UBYTE INDEX_INCR DIRECT
   FNC_VALUES 5 UWORD COLUMN_DIR DIRECT
  /end RECORD_LAYOUT
  /begin RECORD_LAYOUT Scalar FNC_VALUES 1 UWORD ROW_DIR DIRECT /end RECORD_LAYOUT
  /begin CHARACTERISTIC Torque "Requested torque" MAP 0x100 Grid 0 physical 0 1000
   /begin AXIS_DESCR STD_AXIS Speed rpm 2 0 10000 /end AXIS_DESCR
   /begin AXIS_DESCR STD_AXIS Load NO_COMPU_METHOD 2 0 100 /end AXIS_DESCR
  /end CHARACTERISTIC
  /begin CHARACTERISTIC DFES_DTCO.DFC_Test_C "OBD specific diagnostic trouble code" VALUE 0x130 Scalar 0 NO_COMPU_METHOD 0 65535 /end CHARACTERISTIC
 /end MODULE
/end PROJECT
"""


def original():
    data = bytearray(512)
    data[0x20:0x27] = b"API_EPK"
    data[0x100:0x110] = (
        bytes([2, 2])
        + struct.pack("<2H", 1000, 2000)
        + bytes([20, 80])
        + struct.pack("<4H", 100, 200, 300, 400)
    )
    data[0x130:0x132] = b"\x13\xd1"
    return bytes(data)


def insert(store, data, filename):
    record = describe(io.BytesIO(data), filename)
    assert store.insert_ecu(io.BytesIO(data), record)
    return record


@pytest.fixture
def atelier(context):
    app, client, store, headers = context
    firmware = insert(store, original(), "reference.bin")
    definition = insert(store, A2L, "reference.a2l")
    return app, client, store, headers, firmware, definition


def endpoint(firmware, definition, suffix="map", **params):
    from urllib.parse import urlencode

    settings = {"definition": definition["id"], "name": "Torque", **params}
    return f"/api/ecu/{firmware['id']}/calibration/{suffix}?" + urlencode(settings)


def test_workbench_decodes_physical_axes_orientation_and_provenance(atelier):
    _, client, store, _, firmware, definition = atelier
    response = client.get(endpoint(firmware, definition))
    assert response.status_code == 200
    data = response.json
    assert data["matrix"] == [[10, 30], [20, 40]]
    assert data["values"] == [10, 30, 20, 40]
    assert data["raw_values"] == [100, 300, 200, 400]
    assert data["storage_raw_values"] == [100, 200, 300, 400]
    assert data["value_order"] == "row_major_y_x"
    assert data["axes"][0]["values"] == [1000, 2000]
    assert data["axes"][1]["values"] == [20, 80]
    assert data["unit"] == "Nm"
    assert data["provenance"]["matching"]["status"] == "epk_match"
    assert data["provenance"]["firmware_id"] == firmware["id"]
    assert data["definition_sha256"] == definition["id"]
    assert data["firmware_derived"] and not data["measured"]
    assert store.open_ecu(firmware["id"]).read() == original()
    assert store.redis.xlen("mapgarage:events") == 0


def test_search_pagination_catalog_and_page_templates(atelier):
    _, client, _, _, firmware, definition = atelier
    assert client.get("/calibration").status_code == 200
    assert client.get(f"/ecu/{firmware['id']}/calibration").status_code == 200
    catalog = client.get("/api/calibration/catalog?kind=a2l&q=reference").json
    assert catalog["total"] == 1 and catalog["items"][0]["id"] == definition["id"]
    maps = client.get(endpoint(firmware, definition, "maps", q="requested", kind="MAP")).json
    assert maps["total"] == 1 and maps["items"][0]["name"] == "Torque"
    assert client.get(endpoint(firmware, definition, "maps", page="0")).status_code == 400
    assert client.get(endpoint(firmware, definition, "maps", q="a" * 101)).status_code == 400


def test_epk_conflict_blocks_decode_and_saved_link(atelier):
    _, client, store, headers, firmware, definition = atelier
    wrong = insert(store, A2L.replace(b"API_EPK", b"BAD_EPK"), "different.a2l")
    maps = client.get(endpoint(firmware, wrong, "maps"))
    assert maps.json["provenance"]["matching"]["status"] == "epk_mismatch"
    assert client.get(endpoint(firmware, wrong)).status_code == 400
    result = client.post(
        f"/api/ecu/{firmware['id']}/calibration/link",
        json={"definition_id": wrong["id"]},
        headers=headers,
    )
    assert result.status_code == 400
    assert store.db.ecu_calibration_links.count_documents({}) == 0


def test_association_history_is_csrf_protected_and_does_not_change_blobs(atelier):
    _, client, store, headers, firmware, definition = atelier
    url = f"/api/ecu/{firmware['id']}/calibration/link"
    payload = {"definition_id": definition["id"], "base_address": 0, "address_shift": 0}
    assert client.post(url, json=payload).status_code == 403
    for _ in range(2):
        response = client.post(url, json=payload, headers=headers)
        assert response.status_code == 201
        assert response.json["matching"]["status"] == "epk_match"
    assert store.db.ecu_calibration_links.count_documents({"firmware_id": firmware["id"]}) == 2
    summary = client.get(f"/api/ecu/{firmware['id']}/calibration").json
    assert summary["saved_link"]["definition_id"] == definition["id"]
    assert client.get(f"/api/ecu/{firmware['id']}/calibration/map?name=Torque").status_code == 200
    assert len(list(store.files.find({}))) == 2
    assert store.redis.xlen("mapgarage:events") == 0


def test_exports_keep_values_hashes_and_comparison(atelier):
    _, client, store, _, firmware, definition = atelier
    modified = bytearray(original())
    modified[0x108:0x10A] = struct.pack("<H", 110)
    alternative = insert(store, bytes(modified), "changed.bin")
    data = client.get(endpoint(firmware, definition, other=alternative["id"])).json
    assert data["comparison"]["delta"] == [1, 0, 0, 0]
    assert data["comparison"]["percent"] == [10, 0, 0, 0]
    assert data["comparison"]["changed_count"] == 1
    response = client.get(
        endpoint(firmware, definition, "map/export", format="json", other=alternative["id"])
    )
    assert response.status_code == 200 and response.headers["Content-Disposition"].startswith(
        "attachment;"
    )
    assert json.loads(response.data)["comparison"]["other"]["firmware_id"] == alternative["id"]
    response = client.get(endpoint(firmware, definition, "map/export", format="csv"))
    rows = list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))
    assert rows[0] == ["firmware_sha256", firmware["id"]]
    assert rows[1] == ["definition_sha256", definition["id"]]
    header_index = next(i for i, row in enumerate(rows) if row[:2] == ["row", "column"])
    cells = rows[header_index + 1 :]
    assert [float(value) for value in cells[0][:6]] == [0, 0, 1000, 20, 100, 10]
    assert [float(value) for value in cells[1][:6]] == [0, 1, 2000, 20, 300, 30]
    assert [float(value) for value in cells[2][:6]] == [1, 0, 1000, 80, 200, 20]


def test_comparison_cell_order_and_csv_retain_other_source_mapping(atelier):
    _, client, store, _, firmware, definition = atelier
    changed = bytearray(original())
    changed[0x10A:0x10C] = struct.pack("<H", 210)
    other = insert(store, bytes(changed), "second-cell.bin")
    result = client.get(endpoint(firmware, definition, other=other["id"])).json
    assert result["comparison"]["delta"] == [0, 0, 1, 0]
    assert result["comparison"]["delta_matrix"] == [[0, 0], [1, 0]]
    response = client.get(
        endpoint(firmware, definition, "map/export", other=other["id"], format="csv")
    )
    rows = list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))
    assert ["other_firmware_sha256", other["id"]] in rows
    assert ["other_base_address", "0"] in rows
    assert ["other_address_shift", "0"] in rows
    assert ["axis_x_unit", "rpm"] in rows
    assert ["axis_y_unit", ""] in rows


def test_comparison_ratio_overflow_is_null_not_invalid_json(atelier):
    _, client, store, _, firmware, _ = atelier
    definition = insert(
        store, A2L.replace(b"COEFFS_LINEAR 0.1 0", b"COEFFS_LINEAR 1e100 1e-300"), "extreme.a2l"
    )
    first = bytearray(original())
    first[0x108:0x110] = b"\0" * 8
    second = bytearray(first)
    second[0x108:0x10A] = b"\x01\0"
    left, right = insert(store, bytes(first), "tiny.bin"), insert(store, bytes(second), "large.bin")
    response = client.get(endpoint(left, definition, other=right["id"]))
    assert response.status_code == 200 and b"Infinity" not in response.data
    assert response.json["comparison"]["percent"][0] is None
    assert response.json["comparison"]["percent_unavailable_count"] == 1


def test_large_integer_keeps_exact_digits_for_browser_and_csv(atelier):
    _, client, store, _, firmware, _ = atelier
    source = A2L.replace(b"Scalar FNC_VALUES 1 UWORD", b"Scalar FNC_VALUES 1 A_UINT64")
    definition = insert(store, source, "uint64.a2l")
    binary = bytearray(original())
    value = 2**60 + 1
    binary[0x130:0x138] = struct.pack("<Q", value)
    firmware = insert(store, bytes(binary), "uint64.bin")
    params = {"name": "DFES_DTCO.DFC_Test_C"}
    data = client.get(endpoint(firmware, definition, **params)).json
    assert data["values"] == [value] and data["browser_values"] == [str(value)]
    assert data["browser_raw_values"] == [str(value)]
    output = client.get(endpoint(firmware, definition, "map/export", format="csv", **params))
    rows = list(csv.reader(io.StringIO(output.data.decode("utf-8-sig"))))
    assert rows[-1][4:6] == [str(value), str(value)]


def test_comparison_refuses_different_axes_and_supports_explicit_raw_base(atelier):
    _, client, store, _, firmware, definition = atelier
    changed = bytearray(original())
    changed[0x102:0x104] = struct.pack("<H", 1100)
    other = insert(store, bytes(changed), "other-axes.bin")
    response = client.get(endpoint(firmware, definition, other=other["id"]))
    assert response.status_code == 400 and "axes" in response.json["error"]
    shifted = client.get(endpoint(firmware, definition, base="0x1000", shift="0x1000"))
    assert shifted.status_code == 200
    assert shifted.json["address"] == 0x1100
    assert shifted.json["provenance"]["matching"]["status"] == "epk_match"


def test_verified_sources_are_loaded_once_instead_of_each_memory_read(atelier, monkeypatch):
    _, client, store, _, firmware, definition = atelier
    opened = []
    actual = store.open_ecu

    def tracked(digest):
        opened.append(digest)
        return actual(digest)

    monkeypatch.setattr(store, "open_ecu", tracked)
    for _ in range(3):
        assert client.get(endpoint(firmware, definition)).status_code == 200
    assert opened == [definition["id"], firmware["id"]]


def test_source_checksum_mismatch_and_size_limit_fail_before_decoding(atelier, monkeypatch):
    app, client, store, _, firmware, definition = atelier
    monkeypatch.setattr(store, "open_ecu", lambda digest: io.BytesIO(b"X" * 512))
    result = client.get(endpoint(firmware, definition))
    assert result.status_code == 503 and "X" * 40 not in result.text
    app.extensions["calibration_cache"].items["definition"].clear()
    store.db.ecu_maps.update_one(
        {"_id": definition["id"]}, {"$set": {"size_bytes": 17 * 1024 * 1024}}
    )
    result = client.get(endpoint(firmware, definition))
    assert result.status_code == 400 and "16 Mio" in result.json["error"]


def test_dtc_profile_requires_exact_reference_and_keeps_fault_state_unknown(atelier, monkeypatch):
    from mapgarage import calibration_web

    _, client, _, _, firmware, definition = atelier
    assert client.get(endpoint(firmware, definition, "dtcs")).status_code == 400
    monkeypatch.setattr(
        calibration_web,
        "REFERENCE_PAIRS",
        [
            {
                "id": "bentley-fixture",
                "firmware_id": firmware["id"],
                "definition_id": definition["id"],
            }
        ],
    )
    response = client.get(endpoint(firmware, definition, "dtcs"))
    assert response.status_code == 200
    data = response.json
    assert data["declared_count"] == 1 and data["failures"] == []
    assert data["items"][0]["display_code"] == "U1113"
    assert not data["activation_state_inferred"] and not data["vehicle_faults_observed"]
    output = client.get(endpoint(firmware, definition, "dtcs/export", format="csv"))
    rows = list(csv.reader(io.StringIO(output.data.decode("utf-8-sig"))))
    assert ["activation_state_inferred", "False"] in rows
    assert ["vehicle_faults_observed", "False"] in rows
    assert ["failed_constant_count", "0"] in rows
    assert any(row[0] == "notice" for row in rows)


def test_odx_api_preserves_display_mapping_and_sanitizes_csv_formulas(context):
    _, client, store, _ = context
    source = b'<ODX><DTC ID="one"><SHORT-NAME>One</SHORT-NAME><TROUBLE-CODE>32067</TROUBLE-CODE><DISPLAY-TROUBLE-CODE>U300100</DISPLAY-TROUBLE-CODE><LONG-NAME>=HYPERLINK(&quot;x&quot;)</LONG-NAME></DTC></ODX>'
    source += b" " * (512 - len(source))
    record = insert(store, source, "engine.odx")
    result = client.get(f"/api/ecu/{record['id']}/diagnostics").json
    assert result["items"][0]["numeric_code"] == 32067
    assert result["items"][0]["display_code"] == "U300100"
    assert client.get(f"/ecu/{record['id']}/diagnostics").status_code == 200
    output = client.get(f"/api/ecu/{record['id']}/diagnostics/export?format=csv")
    rows = list(csv.reader(io.StringIO(output.data.decode("utf-8-sig"))))
    assert rows[-1][6] == '\'=HYPERLINK("x")'
    assert ["firmware_addresses_resolved", "False"] in rows
    assert ["vehicle_faults_observed", "False"] in rows


def test_missing_records_and_unknown_parameters_fail_cleanly(atelier):
    _, client, _, _, firmware, definition = atelier
    missing = hashlib.sha256(b"missing").hexdigest()
    assert client.get(f"/api/ecu/{missing}/calibration").status_code == 404
    assert client.get(endpoint(firmware, definition, name="missing")).status_code == 400
    assert client.get(endpoint(firmware, definition, base="1.5")).status_code == 400
    assert client.get(endpoint(firmware, definition, "map/export", format="bin")).status_code == 400


def test_catalog_retains_explicit_selection_outside_first_page_and_current_filter(atelier):
    _, client, store, _, firmware, definition = atelier
    for index in range(103):
        insert(store, A2L + f"\n/* {index} */".encode(), f"aaa-{index:03}.a2l")
    url = f"/api/calibration/catalog?kind=a2l&q=aaa&include={definition['id']}"
    data = client.get(url).json
    assert data["total"] == 103 and len(data["items"]) == 100
    assert data["selected_items"][0]["id"] == definition["id"]
    assert (
        client.get(url + f"&include={firmware['id']}").json["selected_items"]
        == data["selected_items"]
    )
    assert client.get(url + "&include=x&include=y&include=z").status_code == 400


def test_address_filter_excludes_unmapped_start_without_promising_complete_decode(atelier):
    _, client, store, _, firmware, _ = atelier
    definition = insert(store, A2L.replace(b"MAP 0x100", b"MAP 0x200"), "unmapped.a2l")
    data = client.get(endpoint(firmware, definition, "maps", kind="MAP", mapped="1")).json
    assert data["total"] == 0
    data = client.get(endpoint(firmware, definition, "maps", kind="MAP", mapped="0")).json
    assert data["total"] == 1 and not data["items"][0]["memory_address_present"]


@pytest.mark.parametrize("value", ["\t=1+2", "\u2003=1+2", "\n+1+2", "  @SUM(A1)"])
def test_csv_escapes_formula_prefix_even_after_unicode_whitespace(value):
    from mapgarage.calibration_web import csv_cell

    assert csv_cell(value) == "'" + value
