import hashlib
import json

from scripts import prepare_ecu_sample as sampler
from scripts.select_ecu_manifest import select


def test_sample_includes_explicit_bdm_obd_deduplicates_and_preserves_sources(tmp_path):
    source = tmp_path / "source"
    records = {
        "Full BDM/a.bin": b"a" * 600,
        "OBD/b.ori": b"b" * 700,
        "VW/c.mod": b"c" * 800,
        "VW/duplicate.mod": b"c" * 800,
        "VW/ignored.dlcnt": b"meta",
    }
    for name, data in records.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    destination = tmp_path / "sample"
    result = sampler.prepare(source, destination, target_bytes=3000)
    assert result["total_bytes"] == 2100
    assert result["file_count"] == 3
    assert result["read_types"]["full_bdm"] == 1
    assert result["read_types"]["obd"] == 1
    assert result["duplicate_candidates_skipped"] == 1
    for record in result["files"]:
        data = (destination / record["sample_path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == record["sha256"]
        assert (source / record["path"]).read_bytes() == data


def test_manifest_excerpt_is_bounded_diverse_and_keeps_full_dataset(tmp_path):
    files = []
    for group, ext, value in [
        ("BMW", ".bin", b"b"),
        ("Fiat", ".a2l", b"a"),
        ("Ford", ".ols", b"o"),
        ("BMW", ".java", b"j"),
    ]:
        name = group + ext
        content = value * 700
        (tmp_path / name).write_bytes(content)
        files.append(
            {
                "path": name,
                "sample_path": name,
                "source_group": group,
                "extension": ext,
                "read_type": "unspecified",
                "size_bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    manifest = tmp_path / "manifest.json"
    original = json.dumps({"files": files})
    manifest.write_text(original)
    result = select(manifest, 2200)
    assert result["file_count"] == 3 and result["total_bytes"] == 2100
    assert result["source_groups"] == 3
    assert set(result["formats"]) == {".bin", ".a2l", ".ols"}
    assert manifest.read_text() == original
    assert select(manifest, 2200) == result
    assert select(manifest, 1000)["total_bytes"] <= 1000
