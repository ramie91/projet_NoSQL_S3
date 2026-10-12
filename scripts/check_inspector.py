"""Contrôle en lecture seule du visualiseur sur un échantillon ECU déjà importé."""
import argparse
import io
import json
import struct
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path


def check(base_url, manifest_path):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    def get(path):
        return json.load(urllib.request.urlopen(base_url.rstrip("/") + path, timeout=30))
    makes = get("/api/ecu/vehicles")
    models = get("/api/ecu/vehicles?make=Volkswagen")
    assert any(m["name"] == "Volkswagen" for m in makes)
    assert any(m["name"] == "Golf" for m in models)
    files = get("/api/ecu?make=Volkswagen&model=Golf")
    assert files["total"] > 0
    assert all(f["vehicle_make"] == "Volkswagen" and f["vehicle_model"] == "Golf" for f in files["items"])
    reports = []
    for kind in ("binary", "zip", "rar"):
        candidates = []
        for entry in manifest["files"]:
            if entry["size_bytes"] < 512:
                continue
            with (manifest_path.parent / entry["sample_path"]).open("rb") as stream:
                header = stream.read(8)
            detected = "zip" if header.startswith(b"PK") else "rar" if header.startswith(b"Rar!") else "binary"
            if detected == kind:
                candidates.append(entry)
        selected = candidates[0]
        source = get(f"/api/ecu/{selected['sha256']}/sources")
        params = {"rows": 16, "columns": 16, "dtype": "u16", "endian": "little", "offset": "0x0"}
        member = None
        if source["kind"] != "binary":
            for candidate in candidates:
                source = get(f"/api/ecu/{candidate['sha256']}/sources")
                usable = [e for e in source["entries"] if e["readable"] and e["size_bytes"] >= 512
                          and not e["name"].lower().endswith((".bdmtogo", ".ols", ".kp", ".zip", ".rar"))]
                if usable:
                    selected, member = candidate, usable[0]
                    break
            if member is None:
                raise AssertionError("Pas de membre binaire compatible dans les archives de test.")
            params["member"] = member["id"]
        region = get(f"/api/ecu/{selected['sha256']}/region?" + urllib.parse.urlencode(params))
        assert len(region["values"]) == 256 and len(region["matrix"]) == 16
        original = (manifest_path.parent / selected["sample_path"]).read_bytes()
        if source["kind"] == "binary":
            assert region["values"] == list(struct.unpack("<256H", original[:512]))
        elif source["kind"] == "zip":
            with zipfile.ZipFile(io.BytesIO(original)) as archive:
                raw = archive.read(member["name"])
            assert region["values"] == list(struct.unpack("<256H", raw[:512]))
        reports.append({"format": source["kind"], "file": selected["path"], "member": region["member_name"], "values": len(region["values"]), "sha256": region["source_sha256"]})
    print(json.dumps({"brands": len(makes), "golf_files": files["total"], "sources": reports}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--base-url", default="http://localhost:8000")
    args = parser.parse_args()
    check(args.base_url, args.manifest)
