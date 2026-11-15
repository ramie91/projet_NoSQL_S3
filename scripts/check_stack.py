"""Vérification HTTP de vrais conteneurs, avec échantillon local ou fixture CI."""

import argparse
import hashlib
import http.cookiejar
import json
import re
import urllib.request
from pathlib import Path


def check(base_url, manifest_path=None):
    base_url = base_url.rstrip("/")
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
    )

    def get(path):
        return opener.open(base_url + path, timeout=20).read()

    health = json.loads(get("/health"))
    assert health.get("mongodb") and health.get("redis") and all(health.values()), health
    page = get("/").decode()
    token = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
    if manifest_path:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        record = next(
            item for item in manifest["files"] if 512 <= item["size_bytes"] <= 16 * 1024 * 1024
        )
        data = (manifest_path.parent / record["sample_path"]).read_bytes()
        filename = Path(record["sample_path"]).name
        read_type = record["read_type"]
    else:
        data = b"MapGarage integration test fixture. " * 64
        filename, read_type = "fixture-ci.bin", "unspecified"
    digest = hashlib.sha256(data).hexdigest()
    boundary = "MapGarageBoundary7e4ee2"
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="read_type"\r\n\r\n{read_type}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        + data
        + f"\r\n--{boundary}--\r\n".encode()
    )
    for attempt in range(2):
        request = urllib.request.Request(
            base_url + "/api/ecu",
            data=body,
            headers={
                "Content-Type": "multipart/form-data; boundary=" + boundary,
                "X-CSRF-Token": token,
            },
        )
        with opener.open(request, timeout=30) as response:
            result = json.load(response)
            assert result["id"] == digest
            if attempt == 1:
                assert response.status == 200 and result["duplicate"]
    downloaded = get(f"/api/ecu/{digest}/download")
    assert hashlib.sha256(downloaded).hexdigest() == digest
    record = json.loads(get(f"/api/ecu/{digest}"))
    assert record["redis_synced"] is True
    stats = json.loads(get("/api/ecu/stats"))
    if manifest_path:
        assert stats["count"] == manifest["file_count"], stats
        assert stats["total_bytes"] == manifest["total_bytes"], stats
    print(
        json.dumps(
            {
                "health": health,
                "catalog": stats,
                "download_sha256_verified": digest,
                "upload_deduplication": True,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    check(args.base_url, args.manifest)
