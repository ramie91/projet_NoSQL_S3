"""Extraction locale, reprise vérifiée et manifeste compatible avec import-ecu.

À exécuter dans l'image Docker (libarchive y est déjà installé).
Les archives d'origine et les fichiers annexes sont conservés sur disque.
"""

import argparse
import hashlib
import json
import shutil
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath

if __package__:
    from .ecu_files import SKIP, entry_name, member_path, reading, sha256, write_json
else:
    from ecu_files import SKIP, entry_name, member_path, reading, sha256, write_json

MAX_IMPORT_BYTES = 512 * 1024 * 1024
ANNEXES = SKIP | {
    ".bat",
    ".cmd",
    ".ps1",
    ".htm",
    ".html",
    ".xlsx",
    ".xls",
    ".pptx",
    ".rtf",
    ".log",
    ".tmp",
    ".bak",
    ".idx",
    ".dbf",
    ".jar",
    ".class",
    ".so",
    ".dylib",
    ".o",
    ".obj",
    ".py",
    ".pyc",
    ".vbs",
    ".js",
    ".css",
}
ARCHIVE_SIGNATURES = (b"7z\xbc\xaf\x27\x1c", b"PK\x03\x04", b"Rar!\x1a\x07")


class ExtractionLimitError(ValueError):
    pass


def extract_one(archive_path, destination, root, state, budget):
    import libarchive

    source_digest = sha256(archive_path)
    key = archive_path.relative_to(root).as_posix()
    receipt_path = state / (hashlib.sha256(key.encode()).hexdigest() + ".json")
    if receipt_path.exists():
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        if receipt["archive_sha256"] != source_digest:
            raise ValueError("Archive modifiée depuis la préparation : " + key)
        for item in receipt["files"]:
            target = (root / item["sample_path"]).resolve()
            if (
                not target.is_relative_to(root)
                or not target.is_file()
                or sha256(target) != item["sha256"]
            ):
                raise ValueError("Extraction existante différente du reçu : " + item["sample_path"])
        budget[0] -= receipt["total_bytes"]
        if budget[0] < 0:
            raise ExtractionLimitError("Limite totale de décompression dépassée.")
        print("Déjà vérifiée : " + key, flush=True)
        return receipt["files"]

    records, names = [], set()
    with libarchive.file_reader(str(archive_path)) as archive:
        for entry in archive:
            if entry.isdir:
                continue
            if not entry.isfile or entry.issym or entry.islnk:
                raise ValueError("Lien ou fichier spécial refusé : " + str(entry.pathname))
            name = entry_name(entry.pathname)
            relative = member_path(name)
            portable = relative.as_posix().casefold()
            if portable in names:
                relative = relative.with_name(
                    relative.stem
                    + "~"
                    + hashlib.sha256(name.encode()).hexdigest()[:12]
                    + relative.suffix
                )
                portable = relative.as_posix().casefold()
                if portable in names:
                    raise ValueError("Chemin répété dans une archive : " + name)
            names.add(portable)
            target = (destination / relative).resolve()
            if not target.is_relative_to(root):
                raise ValueError("Extraction hors du dossier de données.")
            if (entry.size or 0) > budget[0]:
                raise ExtractionLimitError("Limite totale de décompression dépassée.")
            target.parent.mkdir(parents=True, exist_ok=True)
            checksum, size = hashlib.sha256(), 0
            with tempfile.NamedTemporaryFile(
                dir=target.parent, prefix=".extract-", buffering=1024 * 1024, delete=False
            ) as stream:
                temporary = Path(stream.name)
                try:
                    for block in entry.get_blocks():
                        size += len(block)
                        budget[0] -= len(block)
                        if budget[0] < 0:
                            raise ExtractionLimitError("Limite totale de décompression dépassée.")
                        checksum.update(block)
                        stream.write(block)
                except BaseException:
                    stream.close()
                    temporary.unlink(missing_ok=True)
                    raise
            try:
                if entry.size is not None and size != entry.size:
                    raise ValueError("Taille décompressée incorrecte : " + name)
                digest = checksum.hexdigest()
                if target.exists():
                    if sha256(target) != digest:
                        raise FileExistsError(
                            "Fichier existant différent, conservé : " + str(target)
                        )
                else:
                    temporary.replace(target)
                source_path = key + "!/" + name.replace("\\", "/")
                group = key.split("/")[1] if key.startswith("files/") else archive_path.stem
                records.append(
                    {
                        "sample_path": target.relative_to(root).as_posix(),
                        "path": source_path,
                        "source_archive": key,
                        "source_group": group,
                        "extension": target.suffix.lower() or "[none]",
                        "size_bytes": size,
                        "sha256": digest,
                        "read_type": reading(PurePosixPath(source_path)),
                    }
                )
            finally:
                temporary.unlink(missing_ok=True)
    write_json(
        receipt_path,
        {
            "archive_sha256": source_digest,
            "total_bytes": sum(r["size_bytes"] for r in records),
            "files": records,
        },
    )
    print(f"{key} : {len(records)} fichiers extraits", flush=True)
    return records


def prepare(directory, max_bytes=80 * 1024**3, nested_depth=3):
    root = directory.resolve()
    archives = sorted(root.glob("*.7z"))
    if not archives:
        raise ValueError("Aucune archive .7z dans " + str(root))
    state = root / ".extraction"
    state.mkdir(exist_ok=True)
    if shutil.disk_usage(root).free < min(max_bytes, sum(p.stat().st_size for p in archives)):
        raise ValueError("Espace disque insuffisant pour commencer la décompression.")
    budget, records, expanded, errors = [max_bytes], [], set(), []
    queue = [(path, root / "files" / member_path(path.stem), 0) for path in archives]
    while queue:
        path, destination, depth = queue.pop(0)
        try:
            items = extract_one(path, destination, root, state, budget)
        except ExtractionLimitError:
            raise
        except Exception as error:
            if depth == 0:
                raise
            errors.append({"path": path.relative_to(root).as_posix(), "error": str(error)})
            print("Archive imbriquée conservée : " + str(error), flush=True)
            continue
        expanded.add(path.relative_to(root).as_posix())
        records.extend(items)
        if depth < nested_depth:
            for item in items:
                candidate = root / item["sample_path"]
                if candidate.suffix.lower() in ANNEXES:
                    continue
                with candidate.open("rb") as stream:
                    header = stream.read(8)
                if header.startswith(ARCHIVE_SIGNATURES):
                    queue.append(
                        (candidate, candidate.with_name(candidate.name + ".contents"), depth + 1)
                    )

    seen, selected, excluded, duplicates = set(), [], Counter(), 0
    for item in records:
        if item["sample_path"] in expanded:
            excluded["expanded_archives"] += 1
        elif item["extension"] in ANNEXES:
            excluded["annexes"] += 1
        elif not 512 <= item["size_bytes"] <= MAX_IMPORT_BYTES:
            excluded["size_outside_import_limits"] += 1
        elif item["sha256"] in seen:
            duplicates += 1
        else:
            selected.append(item)
            seen.add(item["sha256"])
    manifest = {
        "schema_version": 1,
        "selection": "all extracted ECU assets; SHA256 dedup; annexes excluded",
        "file_count": len(selected),
        "total_bytes": sum(r["size_bytes"] for r in selected),
        "read_types": dict(Counter(r["read_type"] for r in selected)),
        "formats": dict(Counter(r["extension"] for r in selected)),
        "duplicate_candidates_skipped": duplicates,
        "files": selected,
    }
    report = {k: v for k, v in manifest.items() if k != "files"}
    report.update(
        source_archives=len(archives),
        expanded_archives=len(expanded),
        extracted_file_count=len(records),
        extracted_bytes=max_bytes - budget[0],
        excluded=dict(excluded),
        nested_archive_errors=errors,
        note="Définitions et projets téléchargeables ; visualiseur binaire manuel limité à 16 Mio. Les annexes restent sur disque.",
    )
    write_json(root / "manifest.json", manifest)
    write_json(root / "preparation-report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return manifest, report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("/data/ecu"))
    parser.add_argument("--max-bytes", type=int, default=80 * 1024**3)
    parser.add_argument("--nested-depth", type=int, choices=range(5), default=3)
    parser.add_argument(
        "--sample-bytes",
        type=int,
        default=None,
        help="Créer aussi sample-manifest.json, sans recopier les données.",
    )
    args = parser.parse_args()
    if args.max_bytes < 1:
        parser.error("--max-bytes doit être positif.")
    if args.sample_bytes is not None and args.sample_bytes < 512:
        parser.error("--sample-bytes doit être au moins 512.")
    prepare(args.directory, args.max_bytes, args.nested_depth)
    if args.sample_bytes is not None:
        if __package__:
            from .select_ecu_manifest import select
        else:
            from select_ecu_manifest import select
        select(args.directory / "manifest.json", args.sample_bytes)
