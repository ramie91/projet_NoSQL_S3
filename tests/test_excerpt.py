import hashlib
import io
import json
import zipfile

import pytest

from scripts.prepare_ecu_excerpt import prepare
from scripts.prune_ecu_sample import prune


def test_excerpt_writes_only_selected_files_and_reuses_them(tmp_path):
    pytest.importorskip("libarchive", exc_type=(ImportError, OSError))
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("ECU/flash.bin", b"x" * 700)
        archive.writestr("ECU/definition.a2l", b"a" * 800)
        archive.writestr("documentation.pdf", b"p" * 10000)
        archive.writestr("huge.bin", b"h" * 4000)
    source = tmp_path / "BMW.7z"
    source.write_bytes(data.getvalue())
    result = prepare(tmp_path, 1600)
    assert result["total_bytes"] == 1500 and result["file_count"] == 2
    assert {p.name for p in (tmp_path / "files").rglob("*") if p.is_file()} == {
        "flash.bin",
        "definition.a2l",
    }
    assert prepare(tmp_path, 1600) == result
    assert source.read_bytes() == data.getvalue()


def fixture(tmp_path):
    root = tmp_path / "files"
    root.mkdir()
    raw = b"ECU" * 400
    (root / "keep.bin").write_bytes(raw)
    (root / "discard.bin").write_bytes(b"discard" * 500)
    source = tmp_path / "BMW.7z"
    source.write_bytes(b"original")
    manifest = {
        "files": [
            {
                "sample_path": "files/keep.bin",
                "size_bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        ],
        "file_count": 1,
        "total_bytes": len(raw),
    }
    (tmp_path / "sample-manifest.json").write_text(json.dumps(manifest))
    return root, source


def test_prune_only_removes_generated_files_outside_verified_sample(tmp_path):
    root, source = fixture(tmp_path)
    result = prune(tmp_path)
    assert result["reclaimed_bytes"] == 3500 and result["removed_generated_files"] == 1
    assert (root / "keep.bin").exists() and not (root / "discard.bin").exists()
    assert source.read_bytes() == b"original"


def test_prune_aborts_before_deletion_if_sample_is_corrupt(tmp_path):
    root, _ = fixture(tmp_path)
    (root / "keep.bin").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="différent"):
        prune(tmp_path)
    assert (root / "discard.bin").exists()


def test_prune_refuses_a_link_in_place_of_the_generated_directory(tmp_path):
    original = tmp_path / "original"
    original.mkdir()
    (original / "source.bin").write_bytes(b"original")
    try:
        (tmp_path / "files").symlink_to(original, target_is_directory=True)
    except OSError:
        pytest.skip("Création de liens non autorisée sur cet hôte")
    with pytest.raises(ValueError, match="lien"):
        prune(tmp_path)
    assert (original / "source.bin").read_bytes() == b"original"
