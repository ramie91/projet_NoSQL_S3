import io

import pytest

from mapgarage.vehicles import infer_vehicle


@pytest.mark.parametrize(
    "path,group,make,model",
    [
        ("Audi/A4/A4 2.0 TDI 140PS.bin", "Audi", "Audi", "A4"),
        ("VW/GOLF/file.ori", "VW", "Volkswagen", "Golf"),
        ("Volkswagen/golf4/EyGolf709B.065", "Volkswagen", "Volkswagen", "Golf"),
        ("1 Full BDM/Alfa159 19JTDM 150hp.zip", "1 Full BDM", "Alfa Romeo", "159"),
        ("BMW/330/file.bin", "BMW", "BMW", "330"),
        ("Fiat/PUNTO/EkPand8F5TM.bin", "Fiat", "Fiat", "Punto"),
        ("generic/unknown.bin", "generic", "Marque non identifiée", "Modèle non identifié"),
        ("Bentley.7z!/Bentley/EDC17/flash.bin", "Bentley", "Bentley", "Modèle non identifié"),
        ("VAG.7z!/VAG/Audi/A4/flash.bin", "VAG", "Audi", "A4"),
        ("files/Hyundai Kia/Kia/Sportage/flash.bin", "Hyundai Kia", "Kia", "Sportage"),
    ],
)
def test_inference(path, group, make, model):
    result = infer_vehicle({"source_path": path, "source_group": group})
    assert (result["vehicle_make"], result["vehicle_model"]) == (make, model)


def test_make_model_filters_and_existing_record_migration(context):
    _, client, store, headers = context
    response = client.post(
        "/api/ecu", data={"file": (io.BytesIO(b"ECU" * 256), "VW Golf.bin")}, headers=headers
    )
    digest = response.json["id"]
    assert client.get("/vehicles").status_code == 200
    assert client.get("/api/ecu/vehicles").json == [{"name": "Volkswagen", "count": 1}]
    assert client.get("/api/ecu/vehicles?make=Volkswagen").json == [{"name": "Golf", "count": 1}]
    assert client.get("/api/ecu?make=Volkswagen&model=Golf").json["total"] == 1
    assert client.get("/api/ecu?make=Audi").json["total"] == 0
    assert client.get("/api/ecu?model=Golf").status_code == 400
    store.db.ecu_maps.update_one(
        {"_id": digest},
        {"$unset": {"vehicle_index_version": "", "vehicle_make": "", "vehicle_model": ""}},
    )
    assert store.index_vehicles() == 1
    assert store.index_vehicles() == 0
    assert store.get_ecu(digest)["vehicle_model"] == "Golf"
