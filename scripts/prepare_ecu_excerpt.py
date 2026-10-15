"""Préparer uniquement un extrait, sans décompresser la bibliothèque complète."""

import argparse
import hashlib
import json
import random
import tempfile
from collections import Counter, defaultdict, deque
from pathlib import Path

if __package__:
    from .ecu_files import (
        CHUNK_BYTES,
        DEFAULT_TARGET_BYTES,
        FORMATS,
        MAX_EXCERPT_FILE_BYTES,
        MIN_FILE_BYTES,
        entry_name,
        member_path,
        reading,
        sha256,
        write_json,
    )
else:
    from ecu_files import (
        CHUNK_BYTES,
        DEFAULT_TARGET_BYTES,
        FORMATS,
        MAX_EXCERPT_FILE_BYTES,
        MIN_FILE_BYTES,
        entry_name,
        member_path,
        reading,
        sha256,
        write_json,
    )


def reuse_manifest(root, target_bytes):
    """Réutiliser un extrait existant après vérification des chemins et tailles."""
    existing = root / "sample-manifest.json"
    if existing.exists():
        manifest = json.loads(existing.read_text(encoding="utf-8"))
        if manifest["total_bytes"] > target_bytes:
            raise ValueError(
                "L’extrait existant dépasse la cible. Réduisez son manifeste avant nettoyage."
            )
        for item in manifest["files"]:
            path = (root / item["sample_path"]).resolve()
            if (
                not path.is_relative_to(root)
                or not path.is_file()
                or path.stat().st_size != item["size_bytes"]
            ):
                raise ValueError("Extrait existant incomplet : " + item["sample_path"])
        print(
            json.dumps(
                {
                    "reused": True,
                    "file_count": manifest["file_count"],
                    "total_bytes": manifest["total_bytes"],
                }
            ),
            flush=True,
        )
        return manifest
    return None


def select_members(root, target_bytes):
    """Répartir le budget entre archives et formats sans décompresser leur contenu."""
    import libarchive

    buckets = defaultdict(list)
    for archive in sorted(root.glob("*.7z")):
        with libarchive.file_reader(str(archive)) as entries:
            for entry in entries:
                if not entry.isfile or entry.issym or entry.islnk:
                    continue
                name = entry_name(entry.pathname)
                relative = member_path(name)
                if (
                    relative.suffix.lower() not in FORMATS
                    or not MIN_FILE_BYTES <= (entry.size or 0) <= MAX_EXCERPT_FILE_BYTES
                ):
                    continue
                buckets[(archive.name, relative.suffix.lower())].append((archive, name, entry.size))
    rng = random.Random(42)
    for items in buckets.values():
        rng.shuffle(items)
    queues = {key: deque(items) for key, items in buckets.items()}
    selected, total = defaultdict(set), 0
    while any(queues.values()):
        for key in sorted(queues):
            if not queues[key]:
                continue
            archive, name, size = queues[key].popleft()
            if total + size <= target_bytes:
                selected[archive].add(name)
                total += size
    return selected


def prepare(directory, target_bytes=DEFAULT_TARGET_BYTES):
    root = directory.resolve()
    root.mkdir(parents=True, exist_ok=True)
    existing = reuse_manifest(root, target_bytes)
    if existing is not None:
        return existing
    import libarchive

    selected = select_members(root, target_bytes)
    files, seen = [], set()
    total_bytes = 0
    for archive, names in selected.items():
        with libarchive.file_reader(str(archive)) as entries:
            for entry in entries:
                name = entry_name(entry.pathname)
                if name not in names or not entry.isfile or entry.issym or entry.islnk:
                    continue
                target = (root / "files" / member_path(archive.stem) / member_path(name)).resolve()
                if not target.is_relative_to(root):
                    raise ValueError("Chemin de sortie invalide.")
                target.parent.mkdir(parents=True, exist_ok=True)
                digest, size = hashlib.sha256(), 0
                with tempfile.NamedTemporaryFile(
                    dir=target.parent, prefix=".excerpt-", buffering=CHUNK_BYTES, delete=False
                ) as stream:
                    temporary = Path(stream.name)
                    try:
                        for block in entry.get_blocks():
                            size += len(block)
                            if size > MAX_EXCERPT_FILE_BYTES or total_bytes + size > target_bytes:
                                raise ValueError("Limite de décompression de l’extrait dépassée.")
                            stream.write(block)
                            digest.update(block)
                    except BaseException:
                        stream.close()
                        temporary.unlink(missing_ok=True)
                        raise
                try:
                    checksum = digest.hexdigest()
                    if size != entry.size:
                        raise ValueError("Taille extraite incorrecte.")
                    if checksum in seen:
                        continue
                    if target.exists():
                        if sha256(target) != checksum:
                            raise ValueError(
                                "Fichier existant différent, conservé : " + str(target)
                            )
                    else:
                        temporary.replace(target)
                    seen.add(checksum)
                    total_bytes += size
                    source = archive.name + "!/" + name
                    files.append(
                        {
                            "sample_path": target.relative_to(root).as_posix(),
                            "path": source,
                            "source_group": archive.stem,
                            "source_archive": archive.name,
                            "extension": target.suffix.lower(),
                            "read_type": reading(Path(source)),
                            "size_bytes": size,
                            "sha256": checksum,
                        }
                    )
                finally:
                    temporary.unlink(missing_ok=True)
        print(archive.name + " : extrait préparé", flush=True)
    manifest = {
        "schema_version": 1,
        "selection": "bounded direct archive excerpt; seed 42; round-robin archive/format",
        "target_bytes": target_bytes,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "read_types": dict(Counter(f["read_type"] for f in files)),
        "formats": dict(Counter(f["extension"] for f in files)),
        "files": files,
    }
    if not files:
        raise ValueError("Aucun fichier ECU admissible dans les archives.")
    for name in ["manifest.json", "sample-manifest.json"]:
        write_json(root / name, manifest)
    print(json.dumps({key: value for key, value in manifest.items() if key != "files"}), flush=True)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("/data/ecu"))
    parser.add_argument("--target-bytes", type=int, default=DEFAULT_TARGET_BYTES)
    args = parser.parse_args()
    if args.target_bytes < 512:
        parser.error("La taille cible doit être au moins 512 octets.")
    prepare(args.directory, args.target_bytes)
