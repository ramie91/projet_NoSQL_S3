"""Sélection représentative sans recopier les fichiers déjà décompressés."""

import argparse
import json
import random
from collections import Counter, defaultdict, deque
from pathlib import Path

if __package__:
    from .ecu_files import (
        DEFAULT_TARGET_BYTES,
        FORMATS,
        MAX_EXCERPT_FILE_BYTES,
        MIN_FILE_BYTES,
        write_json,
    )
else:
    from ecu_files import (
        DEFAULT_TARGET_BYTES,
        FORMATS,
        MAX_EXCERPT_FILE_BYTES,
        MIN_FILE_BYTES,
        write_json,
    )


def select(manifest_path, target_bytes=DEFAULT_TARGET_BYTES):
    manifest_path = manifest_path.resolve()
    original = json.loads(manifest_path.read_text(encoding="utf-8"))
    candidates = [
        item
        for item in original["files"]
        if item["extension"] in FORMATS
        and MIN_FILE_BYTES <= item["size_bytes"] <= MAX_EXCERPT_FILE_BYTES
    ]
    candidates.sort(key=lambda item: item["path"])
    random.Random(42).shuffle(candidates)
    buckets = defaultdict(deque)
    for item in candidates:
        buckets[(item["source_group"], item["extension"])].append(item)
    ordered = [item for item in candidates if item["read_type"] != "unspecified"]
    while any(buckets.values()):
        for key in sorted(buckets):
            if buckets[key]:
                ordered.append(buckets[key].popleft())
    files, seen, total = [], set(), 0
    for item in ordered:
        if item["sha256"] in seen or total + item["size_bytes"] > target_bytes:
            continue
        path = (manifest_path.parent / item["sample_path"]).resolve()
        if not path.is_relative_to(manifest_path.parent) or not path.is_file():
            raise ValueError("Chemin de fichier invalide : " + item["sample_path"])
        files.append(item)
        seen.add(item["sha256"])
        total += item["size_bytes"]
    result = {
        "schema_version": 1,
        "selection": "seed 42; explicit reading priority; round-robin source-group/format; existing extracted files",
        "source_manifest": manifest_path.name,
        "target_bytes": target_bytes,
        "file_count": len(files),
        "total_bytes": total,
        "read_types": dict(Counter(item["read_type"] for item in files)),
        "formats": dict(Counter(item["extension"] for item in files)),
        "source_groups": len({item["source_group"] for item in files}),
        "files": files,
    }
    output = manifest_path.with_name("sample-manifest.json")
    if output == manifest_path:
        raise ValueError("Utilisez le manifeste complet comme source, pas sample-manifest.json.")
    write_json(output, result)
    print(
        json.dumps(
            {key: value for key, value in result.items() if key != "files"},
            ensure_ascii=False,
            indent=2,
        ),
        flush=True,
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("/data/ecu/manifest.json"))
    parser.add_argument("--target-bytes", type=int, default=DEFAULT_TARGET_BYTES)
    args = parser.parse_args()
    if args.target_bytes < 512:
        parser.error("--target-bytes doit être au moins 512.")
    select(args.manifest, args.target_bytes)
