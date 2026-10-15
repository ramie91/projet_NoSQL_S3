import io
import math
import struct
import zipfile

import pytest

from mapgarage.assets import classify_asset
from mapgarage.binary import archive_kind, decode_region, read_archive


def test_integer_decoding_endianness_signedness_scaling_and_offset():
    data = b"HEAD" + struct.pack(">4h", -2, -1, 100, 200)
    result = decode_region(
        data,
        {
            "offset": "0x4",
            "rows": "2",
            "columns": "2",
            "dtype": "s16",
            "endian": "big",
            "factor": "0.5",
            "bias": "10",
        },
    )
    assert result["matrix"] == [[9, 9.5], [60, 110]]
    assert result["end_offset"] == 12
    little = decode_region(
        struct.pack("<4H", 0, 255, 32768, 65535), {"rows": "1", "columns": "4", "dtype": "u16"}
    )
    assert little["values"] == [0, 255, 32768, 65535]


def test_float_nonfinite_values_are_explicit_gaps():
    result = decode_region(
        struct.pack("<4f", 1.5, math.nan, math.inf, -2),
        {"rows": "1", "columns": "4", "dtype": "f32"},
    )
    assert result["values"] == [1.5, None, None, -2]


@pytest.mark.parametrize(
    "settings",
    [
        {"offset": "-1"},
        {"offset": "0xFFF"},
        {"rows": "64", "columns": "512"},
        {"dtype": "invalid"},
        {"endian": "invalid"},
        {"factor": "nan"},
        {"columns": "0"},
        {"offset": True},
    ],
)
def test_invalid_or_out_of_bounds_regions_rejected(settings):
    with pytest.raises(ValueError):
        decode_region(b"x" * 1024, settings)


def make_zip(data):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("BDM/flash.bin", data)
        archive.writestr("EEPROM.bin", b"e" * 512)
    return buffer.getvalue()


def test_zip_member_selected_without_decoding_compressed_bytes():
    raw = struct.pack("<256H", *range(256))
    data = make_zip(raw)
    assert read_archive(data)["content"] is None
    contents = read_archive(data, 0)
    assert contents["member_name"] == "BDM/flash.bin"
    assert decode_region(contents["content"], {})["values"] == list(range(256))
    with pytest.raises(ValueError):
        read_archive(data, 100)


def test_viewer_endpoints_use_gridfs_content_and_require_archive_member(context):
    _, client, _, headers = context
    raw = struct.pack("<512H", *range(512))
    response = client.post(
        "/api/ecu", data={"file": (io.BytesIO(raw), "VW Golf.ori")}, headers=headers
    )
    digest = response.json["id"]
    assert client.get(f"/ecu/{digest}").status_code == 200
    assert client.get(f"/api/ecu/{digest}/sources").json["kind"] == "binary"
    region = client.get(f"/api/ecu/{digest}/region?offset=0x10&rows=2&columns=4").json
    assert region["values"] == list(range(8, 16))
    assert region["interpretation"] == "manual_binary_view"
    assert client.get(f"/api/ecu/{digest}/region?offset=0xFFFF").status_code == 400
    archive = make_zip(raw)
    response = client.post(
        "/api/ecu", data={"file": (io.BytesIO(archive), "full_bdm.zip")}, headers=headers
    )
    zip_id = response.json["id"]
    assert client.get(f"/api/ecu/{zip_id}/region").status_code == 400
    assert client.get(f"/api/ecu/{zip_id}/region?member=0").json["values"] == list(range(256))
    assert client.get(f"/api/ecu/{zip_id}/region?member=-1").status_code == 400


def test_archive_signature_takes_priority_over_filename_extension(context):
    _, client, _, headers = context
    data = make_zip(struct.pack("<256H", *range(256)))
    # Certains fichiers .ori du mappack sont en réalité des archives ZIP.
    response = client.post(
        "/api/ecu", data={"file": (io.BytesIO(data), "VW Golf.ori")}, headers=headers
    )
    digest = response.json["id"]
    assert client.get(f"/api/ecu/{digest}/sources").json["kind"] == "zip"
    assert client.get(f"/api/ecu/{digest}/region").status_code == 400


@pytest.mark.parametrize(
    "name,header,kind,available",
    [
        ("definition.a2l", b"ASAP2_VERSION", "definition", False),
        ("description.odx-d", b"<?xml", "definition", False),
        ("project.ols", b"WinOLS", "project", False),
        ("flash.hex", b":10000000", "firmware_text", False),
        ("flash.s19", b"S1234567", "firmware_text", False),
        ("flash.mot", b"S1234567", "firmware_text", False),
        ("flash.hex", b"\xff\x00" * 32, "binary", True),
        ("flash.bin", b"\x00" * 64, "binary", True),
        ("data.ori", b"7z\xbc\xaf\x27\x1c", "archive", True),
    ],
)
def test_asset_formats_are_not_misrepresented_as_binary_maps(name, header, kind, available):
    record = classify_asset(name, header, 1024)
    assert record["asset_type"] == kind
    assert record["viewer_available"] is available


def test_7z_signature_and_nested_archive_rejection():
    data = b"7z\xbc\xaf\x27\x1c" + b"x" * 512
    assert archive_kind(data) == "7z"
    with pytest.raises(ValueError, match="imbriquée"):
        read_archive(make_zip(data), 0)


def test_definition_inside_zip_cannot_be_viewed_as_raw_firmware(context):
    _, client, _, headers = context
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("definition.a2l", b"ASAP2_VERSION " * 100)
    response = client.post(
        "/api/ecu", data={"file": (io.BytesIO(buffer.getvalue()), "maps.zip")}, headers=headers
    )
    digest = response.json["id"]
    region = client.get(f"/api/ecu/{digest}/region?member=0")
    assert region.status_code == 400
    assert "Définition" in region.json["error"]
