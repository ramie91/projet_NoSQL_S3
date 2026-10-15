import hashlib
import io
import json
import shutil
import subprocess
import zipfile

import pytest

from scripts.ecu_files import member_path
from scripts.extract_ecu_archives import prepare


def archive_bytes(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_extract_nested_manifest_dedup_and_verified_resume(tmp_path):
    pytest.importorskip("libarchive", exc_type=(ImportError, OSError))
    raw = b"ECU" * 256
    original = archive_bytes(
        {
            "VW/Golf/flash.bin": raw,
            "duplicate.ori": raw,
            "notes.pdf": b"document" * 100,
            "notes.xlsx": archive_bytes({"xl/workbook.xml": b"document" * 100}),
            "jobs.jar": archive_bytes({"Job.class": b"class" * 100}),
            "inner.zip": archive_bytes({"VW/Golf/calibration.a2l": b"A2L" * 400}),
        }
    )
    source = tmp_path / "VAG.7z"
    source.write_bytes(original)
    manifest, report = prepare(tmp_path)
    assert manifest["file_count"] == 2
    assert manifest["total_bytes"] == len(raw) + 1200
    assert manifest["duplicate_candidates_skipped"] == 1
    assert report["expanded_archives"] == 2
    assert report["excluded"] == {"annexes": 3, "expanded_archives": 1}
    assert report["nested_archive_errors"] == []
    assert source.read_bytes() == original
    for entry in manifest["files"]:
        assert entry["source_group"] == "VAG"
        assert (
            hashlib.sha256((tmp_path / entry["sample_path"]).read_bytes()).hexdigest()
            == entry["sha256"]
        )
    assert prepare(tmp_path) == (manifest, report)
    (tmp_path / manifest["files"][0]["sample_path"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="différente du reçu"):
        prepare(tmp_path)


@pytest.mark.parametrize(
    "name", ["../escape.bin", "/absolute.bin", "C:\\escape.bin", "..\\escape.bin"]
)
def test_member_path_rejects_traversal_and_absolute_paths(name):
    with pytest.raises(ValueError):
        member_path(name)


def test_portable_names_preserve_extension_and_are_distinct():
    first = member_path("folder/test:one.bin")
    second = member_path("folder/test?one.bin")
    assert first != second
    assert first.suffix == ".bin"
    assert ":" not in first.name
    assert member_path("CON.txt").name.startswith("_CON")
    assert member_path("CON.txt").suffix == ".txt"
    assert len(member_path("x" * 300 + ".a2l").name) < 125


def test_extraction_budget_and_existing_files_are_protected(tmp_path):
    pytest.importorskip("libarchive", exc_type=(ImportError, OSError))
    source = tmp_path / "BMW.7z"
    source.write_bytes(archive_bytes({"flash.bin": b"ECU" * 1024}))
    with pytest.raises(ValueError, match="Limite totale"):
        prepare(tmp_path, max_bytes=2048)
    assert not (tmp_path / "manifest.json").exists()
    target = tmp_path / "files/BMW/flash.bin"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"existing data")
    with pytest.raises(FileExistsError):
        prepare(tmp_path)
    assert target.read_bytes() == b"existing data"


def test_import_accepts_large_local_assets_but_upload_remains_limited(context, tmp_path):
    app, client, store, headers = context
    raw = b"x" * (17 * 1024 * 1024)
    path = tmp_path / "definition.a2l"
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "files": [
                    {
                        "sample_path": path.name,
                        "path": "BMW/definition.a2l",
                        "source_archive": "BMW.7z",
                        "source_group": "BMW",
                        "read_type": "unspecified",
                        "size_bytes": len(raw),
                        "sha256": digest,
                    }
                ]
            }
        )
    )
    result = app.test_cli_runner().invoke(args=["import-ecu", "--manifest", str(manifest)])
    assert result.exit_code == 0, result.output
    record = store.get_ecu(digest)
    assert record["asset_type"] == "definition"
    assert record["viewer_available"] is False
    assert record["source_archive"] == "BMW.7z"
    assert store.open_ecu(digest).read() == raw
    assert client.get(f"/api/ecu/{digest}/sources").status_code == 400
    upload = client.post("/api/ecu", data={"file": (io.BytesIO(raw), path.name)}, headers=headers)
    assert upload.status_code == 400


def test_real_7z_extraction_and_viewer(tmp_path):
    pytest.importorskip("libarchive", exc_type=(ImportError, OSError))
    from mapgarage.binary import archive_kind, read_archive

    if not shutil.which("bsdtar"):
        pytest.skip("bsdtar disponible dans Docker pour créer la fixture 7z")
    raw = b"ECU" * 1024
    (tmp_path / "flash.bin").write_bytes(raw)
    archive = tmp_path / "BMW.7z"
    subprocess.run(
        ["bsdtar", "--format=7zip", "-cf", str(archive), "-C", str(tmp_path), "flash.bin"],
        check=True,
    )
    assert archive_kind(archive.read_bytes()) == "7z"
    assert read_archive(archive.read_bytes(), 0)["content"] == raw
    manifest, _ = prepare(tmp_path)
    assert manifest["file_count"] == 1
    assert (tmp_path / manifest["files"][0]["sample_path"]).read_bytes() == raw


def test_legacy_windows_zip_names_are_extracted(tmp_path):
    pytest.importorskip("libarchive", exc_type=(ImportError, OSError))
    raw = b"ECU" * 1024
    payload = archive_bytes({"name.bin": raw}).replace(b"name.bin", b"caf\x82.bin")
    (tmp_path / "BMW.7z").write_bytes(payload)
    manifest, report = prepare(tmp_path)
    assert report["nested_archive_errors"] == []
    assert manifest["file_count"] == 1
    assert "café.bin" in manifest["files"][0]["path"]
    assert (tmp_path / manifest["files"][0]["sample_path"]).read_bytes() == raw
