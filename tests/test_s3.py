import base64
import hashlib
import io

import boto3
import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber
from pymongo.errors import PyMongoError

from mapgarage import create_app
from mapgarage.ecu import describe
from mapgarage.s3 import BlobStorageError, S3Blobs, S3Reader
from mapgarage.storage import Storage


def client_error(code, status):
    return ClientError(
        {"Error": {"Code": code, "Message": code}, "ResponseMetadata": {"HTTPStatusCode": status}},
        "S3",
    )


class MemoryS3:
    def __init__(self):
        self.objects = {}
        self.requests = []
        self.corrupt_reads = False
        self.unavailable = False

    def head_bucket(self, **params):
        self.requests.append(("head_bucket", params))
        if self.unavailable:
            raise client_error("AccessDenied", 403)
        return {}

    def put_object(self, **params):
        self.requests.append(("put", params.copy()))
        key = params["Key"]
        if key in self.objects:
            raise client_error("PreconditionFailed", 412)
        data = params["Body"].read()
        assert params["IfNoneMatch"] == "*"
        assert len(data) == params["ContentLength"]
        assert params["ChecksumSHA256"] == base64.b64encode(hashlib.sha256(data).digest()).decode()
        self.objects[key] = data
        return {"ETag": '"test-etag"'}

    def head_object(self, **params):
        self.requests.append(("head", params.copy()))
        data = self.objects[params["Key"]]
        return {
            "ContentLength": len(data),
            "ETag": '"test-etag"',
            "ChecksumSHA256": base64.b64encode(hashlib.sha256(data).digest()).decode(),
        }

    def get_object(self, **params):
        self.requests.append(("get", params.copy()))
        if self.unavailable:
            raise client_error("AccessDenied", 403)
        data = self.objects[params["Key"]]
        if self.corrupt_reads:
            data = b"!" * len(data)
        start = int(params["Range"][6:-1]) if "Range" in params else 0
        data = data[start:]
        return {"Body": StreamingBody(io.BytesIO(data), len(data)), "ContentLength": len(data)}


@pytest.fixture
def s3_store(context):
    _, _, original, _ = context
    client = MemoryS3()
    store = Storage(
        original.db, original.redis, s3=S3Blobs(client, "test-bucket"), blob_backend="s3"
    )
    return store, client


def metadata(data=b"ECU" * 512):
    return describe(io.BytesIO(data), "EDC17C70 Ford Fiesta 95PS.bin")


def test_sdk_put_is_conditional_and_contains_expected_checksum():
    data = b"ECU" * 512
    record = metadata(data)
    client = boto3.client(
        "s3", region_name="eu-north-1", aws_access_key_id="testing", aws_secret_access_key="testing"
    )
    expected = {
        "Bucket": "test-bucket",
        "Key": "cartos/" + record["sha256"],
        "Body": ANY,
        "ContentLength": len(data),
        "ContentType": "application/octet-stream",
        "Metadata": {"sha256": record["sha256"]},
        "IfNoneMatch": "*",
        "ChecksumSHA256": base64.b64encode(hashlib.sha256(data).digest()).decode(),
    }
    with Stubber(client) as stub:
        stub.add_response("put_object", {"ETag": '"test"'}, expected)
        location = S3Blobs(client, "test-bucket").put(io.BytesIO(data), record)
        stub.assert_no_pending_responses()
    assert location["key"].endswith(record["sha256"])


def test_sequential_reads_share_one_http_response_and_seek_uses_range():
    client = MemoryS3()
    data = b"0123456789"
    client.objects["cartos/test"] = data
    location = {"bucket": "test-bucket", "key": "cartos/test", "size_bytes": len(data)}
    stream = S3Reader(client, location)
    assert stream.read(0) == b"" and client.requests == []
    assert stream.read(2) == b"01"
    assert stream.read(3) == b"234"
    assert len(client.requests) == 1
    assert stream.seek(-3, io.SEEK_END) == 7
    assert stream.read() == b"789"
    assert client.requests[-1][1]["Range"] == "bytes=7-"
    assert stream.read() == b""
    assert stream.seek(20) == 20 and stream.read() == b""
    with pytest.raises(ValueError):
        stream.seek(-1)
    with pytest.raises(TypeError):
        stream.seek(1.5)
    stream.close()
    with pytest.raises(ValueError):
        stream.read(1)


def test_s3_upload_download_and_metadata_deduplication(s3_store):
    store, client = s3_store
    data = b"ECU" * 512
    record = metadata(data)
    assert store.insert_ecu(io.BytesIO(data), record)
    store.sync_ecu(record)
    assert not store.insert_ecu(io.BytesIO(data), record)
    assert len(client.objects) == 1
    assert store.files.list() == []
    public = store.get_ecu(record["id"])
    assert "blob_storage" not in public and "file_id" not in public
    app = create_app(store, testing=True)
    response = app.test_client().get(f"/api/ecu/{record['id']}/download")
    assert response.status_code == 200 and response.data == data
    assert store.redis.xlen("mapgarage:events") == 1


def test_migration_verifies_and_retains_gridfs_and_supports_rollback(context, s3_store):
    _, _, original, _ = context
    store, client = s3_store
    data = b"ECU" * 512
    record = metadata(data)
    original.insert_ecu(io.BytesIO(data), record)
    original.sync_ecu(record)
    raw = original.db.ecu_maps.find_one({"_id": record["id"]})
    before_events = original.redis.xlen("mapgarage:events")
    result = store.migrate_ecu_to_s3(dry_run=True)
    assert result["eligible"] == 1 and result["migrated"] == 0
    assert client.requests == []
    assert store.migrate_ecu_to_s3()["migrated"] == 1
    migrated = store.db.ecu_maps.find_one({"_id": record["id"]})
    assert migrated["file_id"] == raw["file_id"]
    assert migrated["blob_storage"]["backend"] == "s3"
    assert store.open_ecu(record["id"]).read() == data
    assert original.files.get(raw["file_id"]).read() == data
    assert store.migrate_ecu_to_s3()["eligible"] == 0
    assert store.restore_gridfs_copies(dry_run=True)["restored"] == 0
    assert store.restore_gridfs_copies()["restored"] == 1
    assert "blob_storage" not in store.db.ecu_maps.find_one({"_id": record["id"]})
    assert len(client.objects) == 1
    assert store.open_ecu(record["id"]).read() == data
    assert original.redis.xlen("mapgarage:events") == before_events


def test_migration_does_not_switch_metadata_when_readback_is_corrupt(context, s3_store):
    _, _, original, _ = context
    store, client = s3_store
    data = b"ECU" * 512
    record = metadata(data)
    original.insert_ecu(io.BytesIO(data), record)
    client.corrupt_reads = True
    with pytest.raises(BlobStorageError, match="SHA-256"):
        store.migrate_ecu_to_s3()
    raw = store.db.ecu_maps.find_one({"_id": record["id"]})
    assert "blob_storage" not in raw and store.open_ecu(record["id"]).read() == data


def test_existing_s3_object_is_not_overwritten_and_corrupt_collision_is_rejected(s3_store):
    store, client = s3_store
    data = b"ECU" * 512
    record = metadata(data)
    first = store.s3.put(io.BytesIO(data), record)
    assert store.s3.put(io.BytesIO(data), record) == first
    client.objects[first["key"]] = b"!" * len(data)
    with pytest.raises(BlobStorageError, match="différent"):
        store.s3.put(io.BytesIO(data), record)
    assert client.objects[first["key"]] == b"!" * len(data)


def test_failed_metadata_write_does_not_delete_shared_s3_object(s3_store, monkeypatch):
    store, client = s3_store
    data = b"ECU" * 512
    record = metadata(data)

    def fail(*args, **kwargs):
        raise PyMongoError("database unavailable")

    monkeypatch.setattr(store.db.ecu_maps, "update_one", fail)
    with pytest.raises(PyMongoError):
        store.insert_ecu(io.BytesIO(data), record)
    assert len(client.objects) == 1 and store.db.ecu_maps.count_documents({}) == 0


def test_storage_failure_returns_503_without_exposing_aws_details(s3_store):
    store, client = s3_store
    data = b"ECU" * 512
    record = metadata(data)
    store.insert_ecu(io.BytesIO(data), record)
    client.unavailable = True
    app = create_app(store, testing=True)
    response = app.test_client().get(f"/api/ecu/{record['id']}/download")
    assert response.status_code == 503
    assert "test-bucket" not in response.text and "AccessDenied" not in response.text
    assert store.s3.health() is False


def test_indexes_read_s3_and_do_not_modify_events(s3_store):
    store, client = s3_store
    data = b"ECU EDC17C70 HW 0281013253 SW 1037379334 " + b"\0" * 1500
    record = metadata(data)
    store.insert_ecu(io.BytesIO(data), record)
    store.db.ecu_maps.update_one(
        {"_id": record["id"]}, {"$unset": {"asset_type": "", "ecu_identity": ""}}
    )
    assert store.index_ecu_formats() == 1
    assert store.identify_ecu()["indexed"] == 1
    assert store.get_ecu(record["id"])["ecu_identity"]["family"] == "EDC17C70"
    assert store.redis.xlen("mapgarage:events") == 0


def test_cli_migration_and_restore_use_retained_copies(context, s3_store):
    _, _, original, _ = context
    store, client = s3_store
    data = b"ECU" * 512
    original.insert_ecu(io.BytesIO(data), metadata(data))
    runner = create_app(store, testing=True).test_cli_runner()
    dry = runner.invoke(args=["migrate-ecu-s3", "--dry-run"])
    assert dry.exit_code == 0 and '"migrated": 0' in dry.output
    migrated = runner.invoke(args=["migrate-ecu-s3", "--limit", "1"])
    assert migrated.exit_code == 0 and '"migrated": 1' in migrated.output
    restored = runner.invoke(args=["restore-gridfs-copies"])
    assert restored.exit_code == 0 and '"restored": 1' in restored.output
