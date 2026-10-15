import hashlib
import io
import math

import pytest

from mapgarage.identification import WINDOW, identify
from mapgarage.performance import curve, estimate, reference_curve


def identify_bytes(path, raw=b"x" * 1024, kind="binary"):
    return identify(
        io.BytesIO(raw), {"filename": path.split("/")[-1], "source_path": path, "asset_type": kind}
    )


def test_family_references_content_offsets_and_stream_position():
    stream = io.BytesIO(
        b"\x00" * 64 + b"Bosch EDC17CP14 HW 0281013253 SW 1037379334 03L906019AH " + b"\x00" * 512
    )
    stream.seek(20)
    result = identify(stream, {"filename": "VW Golf EDC17.bin", "asset_type": "binary"})
    assert stream.tell() == 20
    assert result["family"] == "EDC17CP14"
    assert result["status"] == "supported_by_content"
    assert result["manufacturer"] == "Bosch"
    assert result["evidence"][-1]["offset"] == 70
    assert {"0281013253", "1037379334", "03L906019AH"} <= {r["value"] for r in result["references"]}


@pytest.mark.parametrize(
    "path,family",
    [
        ("BMW/MEVD 17.2.G/M3.bin", "MEVD17.2.G"),
        ("VW/EDC17_CP74/flash.bin", "EDC17CP74"),
        ("Renault/EMS3110/Kangoo 105cv.bin", "EMS3110"),
        ("BMW/Siemens MSD80/335i.bin", "MSD80"),
        ("Ford/Delphi DCM3.5/flash.bin", "DCM3.5"),
        ("VW/MG1 CS003/flash.bin", "MG1CS003"),
        ("Iveco/EDC 7UC31/read.bin", "EDC7UC31"),
        ("Fiat/ME2.1/read.bin", "ME2.1"),
        ("Ford/MSA-15.6/read.dam", "MSA15.6"),
        ("Smart/Meg 1.1/read.ori", "MEG1.1"),
        ("Mercedes/Delphi DCMI/read.a2l", "DCMI"),
    ],
)
def test_common_families_from_paths_are_only_probable(path, family):
    result = identify_bytes(path)
    assert result["family"] == family and result["status"] == "probable"


def test_conflicting_families_and_unknown_data_do_not_get_a_false_identity():
    conflict = identify_bytes("Ford/SID208/EDC17C46.bin")
    assert conflict["status"] == "conflict" and conflict["family"] is None
    assert estimate({"ecu_identity": conflict}) is None
    unknown = identify_bytes("read.bin")
    assert unknown["status"] == "unknown" and unknown["references"] == []


def test_model_numbers_and_generic_variable_names_are_not_ecu_families():
    result = identify_bytes("Alfa/EDC15C 147/flash.bin", b" MS100 MM3PS MD1 MJDHW03 " + b"x" * 600)
    assert result["family"] == "EDC15C"
    assert result["family_candidates"] == ["EDC15C"]
    assert identify_bytes("Ferrari/M2.7/map.dam", b"M2.7.69 " + b"x" * 600)["family"] == "M2.7"


def test_definition_epk_and_ecu_text_are_indices_not_firmware_verification():
    result = identify_bytes(
        "definition.a2l", b'ECU "EDC16C39" EPK "FIRMWARE_001" ' + b" " * 600, "definition"
    )
    assert result["family"] == "EDC16C39"
    assert any(
        ref["kind"] == "a2l_epk" and ref["value"] == "FIRMWARE_001" for ref in result["references"]
    )


def test_scanning_is_bounded_includes_tail_and_ignores_archive_compressed_bytes():
    data = b"x" * (WINDOW * 5) + b" EDC16C39 1037379334 "
    result = identify_bytes("read.bin", data)
    assert result["scan_truncated"] and result["scanned_bytes"] == WINDOW * 2
    assert result["family"] == "EDC16C39"
    assert result["evidence"][0]["offset"] == WINDOW * 5 + 1
    assert identify_bytes("maps.zip", data, "archive")["family"] is None


def test_declared_power_units_and_ambiguous_or_tuning_gains():
    metric = identify_bytes("Renault/EMS3110/Kangoo 105cv.bin")
    assert metric["nominal_power"]["power_kw"] == pytest.approx(105 * 0.73549875)
    mechanical = identify_bytes("Ford/MED17.2/Fiesta 100hp.bin")
    assert mechanical["nominal_power"]["power_kw"] == pytest.approx(74.56998716)
    assert identify_bytes("VW/EDC17/Golf 110kW 170PS.bin")["nominal_power"] is None
    assert identify_bytes("VW/EDC17/Tuning 18-20PS.bin")["nominal_power"] is None


def test_estimate_uses_visible_hypotheses_and_cannot_claim_measured_tuning_gains():
    identity = identify_bytes("Ford/EDC17C70/Fiesta 95PS.bin")
    result = estimate({"ecu_identity": identity})
    assert result["basis"] == "filename_power_generic_engine_model"
    assert result["confidence"] == "low"
    assert not result["measured"] and not result["firmware_derived"]
    assert result["assumptions"] and result["source"]["source"] == "filename/path"
    assert max(p["power_kw"] for p in result["points"]) == pytest.approx(95 * 0.73549875, abs=1e-6)
    for point in result["points"]:
        assert point["power_kw"] == pytest.approx(
            point["torque_nm"] * point["rpm"] * 2 * math.pi / 60000, abs=1e-6
        )
    assert estimate({"ecu_identity": identify_bytes("EDC17/flash.bin")}) is None


def test_hybrids_transmission_and_flash_drivers_do_not_get_an_engine_prediction():
    for path in [
        "VW/SIMOS18.5 PHEV 185kW/read.bin",
        "BMW/Gearbox/EDC17 120PS.bin",
        "Audi/MG1CS002 250kW/FlashDriver.bin",
    ]:
        assert estimate({"ecu_identity": identify_bytes(path)}) is None


def test_manufacturer_reference_is_an_interpolation_with_provenance():
    result = reference_curve("golf7-gti-230")
    assert result["source"]["url"].startswith("https://www.volkswagen-newsroom.com/")
    assert result["basis"] == "manufacturer_nominal_specs_interpolation"
    assert max(p["power_kw"] for p in result["points"]) == pytest.approx(169)
    assert max(p["torque_nm"] for p in result["points"]) == pytest.approx(350)


@pytest.mark.parametrize(
    "changes",
    [
        {"power_kw": math.nan},
        {"torque_nm": True},
        {"torque_end_rpm": 9000},
        {"rpm_max": 1e20},
        {"torque_nm": 50},
        {"power_kw": 0},
    ],
)
def test_invalid_or_physically_inconsistent_parameters_rejected(changes):
    params = reference_curve("golf7-gti-230")["parameters"] | changes
    with pytest.raises(ValueError):
        curve(params)


def test_analysis_api_preview_csrf_and_idempotent_backfill(context):
    app, client, store, headers = context
    raw = b" EDC17C70 HW 0281013253 SW 1037379334 " + b"\x00" * 1024
    response = client.post(
        "/api/ecu",
        data={"file": (io.BytesIO(raw), "Ford Fiesta 95PS EDC17C70.bin")},
        headers=headers,
    )
    digest = response.json["id"]
    result = client.get(f"/api/ecu/{digest}/analysis")
    assert result.status_code == 200 and result.json["identity"]["family"] == "EDC17C70"
    assert result.json["theoretical_curve"]["measured"] is False
    assert result.json["theoretical_curve"]["container_sha256"] == digest
    assert client.get(f"/ecu/{digest}/analysis").status_code == 200
    params = reference_curve("golf7-gti-230")["parameters"]
    assert (
        client.post(f"/api/ecu/{digest}/performance", json={"parameters": params}).status_code
        == 403
    )
    simulation = client.post(
        f"/api/ecu/{digest}/performance", json={"parameters": params}, headers=headers
    )
    assert simulation.status_code == 200 and simulation.json["container_sha256"] == digest
    for value in ["unknown", [], "golf7-gti-230"]:
        assert (
            client.post(
                f"/api/ecu/{digest}/performance", json={"reference_id": value}, headers=headers
            ).status_code
            == 400
        )
    store.db.ecu_maps.update_one({"_id": digest}, {"$unset": {"ecu_identity": ""}})
    first = app.test_cli_runner().invoke(args=["identify-ecu"])
    assert first.exit_code == 0, first.output
    assert '"indexed": 1' in first.output
    assert '"indexed": 0' in app.test_cli_runner().invoke(args=["identify-ecu"]).output
    assert store.redis.xlen("mapgarage:events") == 1
    assert hashlib.sha256(store.open_ecu(digest).read()).hexdigest() == digest


def test_definition_links_require_shared_references_not_just_family(context):
    _, client, _, headers = context

    def upload(name, data):
        return client.post(
            "/api/ecu", data={"file": (io.BytesIO(data + b" " * 1024), name)}, headers=headers
        ).json["id"]

    digest = upload("VW Golf EDC17.bin", b"EDC17 SW 1037379334 ")
    same = upload("definition.a2l", b'ECU "EDC17" EPK "1037379334" ')
    other = upload("unrelated.a2l", b'ECU "EDC17" EPK "1037000000" ')
    related = client.get(f"/api/ecu/{digest}/analysis").json["related_definitions"]
    assert [item["id"] for item in related] == [same]
    assert related[0]["compatibility_verified"] is False
    assert all(item["id"] != other for item in related)
