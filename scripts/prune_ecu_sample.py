"""Conserver uniquement les fichiers du manifeste de démonstration déjà vérifiés."""

import argparse
import json
from pathlib import Path

if __package__:
    from .ecu_files import sha256, write_json
else:
    from ecu_files import sha256, write_json


def prune(directory):
    root = directory.resolve(strict=True)
    if (root / "files").is_symlink():
        raise ValueError("Le dossier généré ne doit pas être un lien.")
    files_root = (root / "files").resolve(strict=True)
    if not files_root.is_relative_to(root) or files_root == root or files_root.is_symlink():
        raise ValueError("Dossier généré invalide.")
    manifest_path = root / "sample-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    keep = set()
    for item in manifest["files"]:
        path = (root / item["sample_path"]).resolve(strict=True)
        if not path.is_relative_to(files_root) or path.is_symlink():
            raise ValueError("Fichier hors du dossier généré.")
        if sha256(path) != item["sha256"] or path.stat().st_size != item["size_bytes"]:
            raise ValueError("Extrait différent du manifeste : " + str(path))
        keep.add(path)
    paths = list(files_root.rglob("*"))
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(files_root):
            raise ValueError("Lien ou chemin extérieur dans les fichiers générés.")
    removed = reclaimed = 0
    for path in paths:
        if path.is_file() and path.resolve() not in keep:
            reclaimed += path.stat().st_size
            path.unlink()
            removed += 1
    for path in sorted(paths, key=lambda value: len(value.parts), reverse=True):
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    # Les anciens reçus décrivent l'extraction complète et deviennent obsolètes.
    state = root / ".extraction"
    if state.exists():
        if state.is_symlink() or not state.resolve().is_relative_to(root):
            raise ValueError("Dossier de reçus invalide.")
        for receipt in state.glob("*.json"):
            if receipt.is_symlink() or not receipt.resolve().is_relative_to(state.resolve()):
                raise ValueError("Reçu extérieur.")
            receipt.unlink()
        if not any(state.iterdir()):
            state.rmdir()
    full = root / "manifest.json"
    inventory = root / "source-inventory.json"
    if full.exists() and not inventory.exists():
        inventory.write_bytes(full.read_bytes())
    write_json(full, manifest)
    result = {
        "retained_files": len(keep),
        "retained_bytes": manifest["total_bytes"],
        "removed_generated_files": removed,
        "reclaimed_bytes": reclaimed,
        "original_archives_preserved": True,
    }
    write_json(root / "cleanup-report.json", result)
    print(json.dumps(result, indent=2), flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data/ecu-sample"))
    prune(parser.parse_args().directory)
