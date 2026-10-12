from pathlib import Path
import importlib.util
import hashlib


def test_sample_includes_explicit_bdm_obd_deduplicates_and_preserves_sources(tmp_path):
    spec = importlib.util.spec_from_file_location("sampler", Path(__file__).parents[1] / "scripts" / "prepare_ecu_sample.py")
    sampler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sampler)
    source = tmp_path / "source"
    records = {"Full BDM/a.bin": b"a" * 600, "OBD/b.ori": b"b" * 700,
               "VW/c.mod": b"c" * 800, "VW/duplicate.mod": b"c" * 800,
               "VW/ignored.dlcnt": b"meta"}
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
