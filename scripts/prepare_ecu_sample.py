"""Copier un échantillon diversifié depuis une bibliothèque déjà décompressée."""

import argparse
import json
import random
import shutil
from collections import Counter, defaultdict, deque
from pathlib import Path

if __package__:
    from .ecu_files import SKIP, reading, sha256, write_json
else:
    from ecu_files import SKIP, reading, sha256, write_json


def prepare(source, destination, target_bytes=1_000_000_000):
    source = source.resolve()
    destination = destination.resolve()
    if source == destination or destination.is_relative_to(source):
        raise ValueError("La destination doit être hors du dossier source.")
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise ValueError("La destination doit être vide pour préserver un échantillon existant.")
    items = []
    for path in source.rglob("*"):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() in SKIP:
            continue
        size = path.stat().st_size
        if size < 512:
            continue
        relative = path.relative_to(source)
        items.append(
            {
                "path": relative.as_posix(),
                "size_bytes": size,
                "extension": path.suffix.lower() or "[none]",
                "read_type": reading(relative),
                "source_group": relative.parts[0] if len(relative.parts) > 1 else "[root]",
                "classification_basis": "filename/path; not verified ECU content",
            }
        )
    items.sort(key=lambda item: item["path"])
    random.Random(42).shuffle(items)
    # Les rares lectures explicitement BDM/OBD passent en premier.
    priority = [item for item in items if item["read_type"] != "unspecified"]
    buckets = defaultdict(deque)
    for item in items:
        if item["read_type"] == "unspecified":
            buckets[(item["source_group"], item["extension"])].append(item)
    ordered = priority[:]
    while any(buckets.values()):
        for key in sorted(buckets):
            if buckets[key]:
                ordered.append(buckets[key].popleft())
    seen = set()
    entries = []
    total = 0
    duplicates = 0
    for item in ordered:
        if total + item["size_bytes"] > target_bytes:
            continue
        src = source / item["path"]
        digest = sha256(src)
        if digest in seen:
            duplicates += 1
            continue
        seen.add(digest)
        dest = destination / "files" / item["path"]
        if not dest.resolve().is_relative_to(destination):
            raise ValueError("Chemin de destination invalide.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        if sha256(dest) != digest:
            raise IOError("Échec de vérification de la copie : " + item["path"])
        entries.append({**item, "sha256": digest, "sample_path": "files/" + item["path"]})
        total += item["size_bytes"]
        if len(entries) % 500 == 0:
            print(f"{len(entries)} fichiers / {total / 1e6:.1f} Mo", flush=True)
    manifest = {
        "schema_version": 1,
        "target_bytes": target_bytes,
        "total_bytes": total,
        "file_count": len(entries),
        "selection": "seed 42; priority explicit BDM/OBD; round-robin source-group/extension; SHA256 dedup",
        "read_types": dict(Counter(item["read_type"] for item in entries)),
        "formats": dict(Counter(item["extension"] for item in entries)),
        "duplicate_candidates_skipped": duplicates,
        "files": entries,
    }
    write_json(destination / "manifest.json", manifest)
    print(
        json.dumps(
            {
                k: manifest[k]
                for k in ("file_count", "total_bytes", "read_types", "duplicate_candidates_skipped")
            },
            ensure_ascii=False,
            indent=2,
        ),
        flush=True,
    )
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Échantillon diversifié de lectures ECU, sans modifier les sources."
    )
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--target-bytes", type=int, default=1_000_000_000)
    args = parser.parse_args()
    if args.target_bytes < 1:
        parser.error("La taille cible doit être positive.")
    prepare(args.source, args.destination, args.target_bytes)
