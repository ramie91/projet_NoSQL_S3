import hashlib
import io
import json

from redis.exceptions import ConnectionError


def upload(client, headers, data=b"ecu-map" * 100, read_type="obd"):
    return client.post(
        "/api/ecu",
        data={"file": (io.BytesIO(data), "lecture.ori"), "read_type": read_type},
        headers=headers,
    )


def test_ecu_upload_gridfs_redis_download_and_dedup(context):
    _, client, store, headers = context
    data = b"ecu-map" * 100
    first = upload(client, headers, data)
    assert first.status_code == 201
    digest = hashlib.sha256(data).hexdigest()
    assert first.json["id"] == digest
    assert store.get_ecu(digest)["redis_synced"] is True
    assert client.get(f"/api/ecu/{digest}/download").data == data
    assert client.get(f"/api/ecu/{digest}").json["header_hex"] == data[:64].hex(" ")
    second = upload(client, headers, data)
    assert second.status_code == 200 and second.json["duplicate"]
    assert store.db.ecu_maps.count_documents({}) == 1
    assert store.db.ecu_blobs.files.count_documents({}) == 1
    assert store.redis.xlen("mapgarage:events") == 1


def test_catalog_filters_and_pagination(context):
    _, client, _, headers = context
    upload(client, headers, read_type="obd")
    assert client.get("/api/ecu?read_type=obd").json["total"] == 1
    assert client.get("/api/ecu?read_type=bdm").json["total"] == 0
    assert client.get("/api/ecu?q=lecture").json["total"] == 1
    assert client.get("/api/ecu?q=.%2A").json["total"] == 0
    assert client.get("/api/ecu?page=2").json["items"] == []
    assert client.get("/api/ecu?page=0").status_code == 400
    assert client.get("/api/ecu?read_type=invalid").status_code == 400
    assert client.get("/api/ecu/stats").json["total_bytes"] == 700


def test_ecu_redis_failure_recovers(context, monkeypatch):
    _, client, store, headers = context
    original = store.sync_ecu

    def fail(record):
        raise ConnectionError("test outage")

    monkeypatch.setattr(store, "sync_ecu", fail)
    response = upload(client, headers)
    assert response.status_code == 202
    assert len(store.pending_ecu()) == 1
    monkeypatch.setattr(store, "sync_ecu", original)
    record = store.pending_ecu()[0]
    store.sync_ecu(record)
    store.sync_ecu(record)
    assert store.pending_ecu() == []
    assert store.redis.xlen("mapgarage:events") == 1


def test_upload_rejects_invalid_files_and_csrf(context):
    _, client, store, headers = context
    assert upload(client, headers, b"x").status_code == 400
    assert upload(client, headers, read_type="unknown").status_code == 400
    assert upload(client, {}).status_code == 403
    assert client.get("/api/ecu/invalid").status_code == 400
    assert client.get("/api/ecu/" + "0" * 64).status_code == 404
    assert store.db.ecu_maps.count_documents({}) == 0


def make_manifest(tmp_path, data):
    file = tmp_path / "read.bin"
    file.write_bytes(data)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "files": [
                    {
                        "sample_path": "read.bin",
                        "path": "OBD/read.bin",
                        "read_type": "obd",
                        "source_group": "OBD",
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "size_bytes": len(data),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return manifest


def test_cli_import_verifies_checksum_and_is_idempotent(context, tmp_path):
    app, _, store, _ = context
    manifest = make_manifest(tmp_path, b"ECU" * 256)
    runner = app.test_cli_runner()
    first = runner.invoke(args=["import-ecu", "--manifest", str(manifest)])
    assert first.exit_code == 0, first.output
    assert '"created": 1' in first.output
    second = runner.invoke(args=["import-ecu", "--manifest", str(manifest)])
    assert second.exit_code == 0
    assert '"duplicates": 1' in second.output
    assert store.db.ecu_blobs.files.count_documents({}) == 1
    (tmp_path / "read.bin").write_bytes(b"BAD" * 256)
    invalid = runner.invoke(args=["import-ecu", "--manifest", str(manifest)])
    assert invalid.exit_code != 0
    assert "différent" in invalid.output


def test_cli_rejects_path_traversal(context, tmp_path):
    app, _, _, _ = context
    manifest = make_manifest(tmp_path, b"ECU" * 256)
    content = json.loads(manifest.read_text())
    content["files"][0]["sample_path"] = "../outside.bin"
    manifest.write_text(json.dumps(content))
    response = app.test_cli_runner().invoke(args=["import-ecu", "--manifest", str(manifest)])
    assert response.exit_code != 0
    assert "hors du dossier" in response.output


def test_json_limit_and_page_assets(context):
    _, client, _, headers = context
    assert "Bibliothèque de cartographies" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    assert (
        client.post(
            "/api/cartos", data="x" * 300000, content_type="application/json", headers=headers
        ).status_code
        == 413
    )


def test_format_index_restores_metadata_without_changing_content_or_events(context):
    app, client, store, headers = context
    data = b"ASAP2_VERSION " * 100
    response = client.post(
        "/api/ecu", data={"file": (io.BytesIO(data), "description.a2l")}, headers=headers
    )
    digest = response.json["id"]
    store.db.ecu_maps.update_one(
        {"_id": digest}, {"$unset": {"asset_type": "", "viewer_available": "", "asset_notice": ""}}
    )
    runner = app.test_cli_runner()
    result = runner.invoke(args=["index-ecu-formats"])
    assert result.exit_code == 0 and '"indexed": 1' in result.output
    assert store.get_ecu(digest)["viewer_available"] is False
    assert store.open_ecu(digest).read() == data
    assert store.redis.xlen("mapgarage:events") == 1
    assert '"indexed": 0' in runner.invoke(args=["index-ecu-formats"]).output
