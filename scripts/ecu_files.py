"""Utilitaires communs aux commandes de préparation des échantillons ECU."""

import hashlib
import json
import re
from pathlib import Path, PurePosixPath

CHUNK_BYTES = 1024 * 1024
MIN_FILE_BYTES = 512
MAX_EXCERPT_FILE_BYTES = 16 * 1024 * 1024
DEFAULT_TARGET_BYTES = 1_000_000_000
FORMATS = {
    ".bin",
    ".ori",
    ".org",
    ".mod",
    ".hex",
    ".s19",
    ".s28",
    ".s37",
    ".srec",
    ".mot",
    ".a2l",
    ".dam",
    ".ols",
    ".kp",
    ".xdf",
    ".dcm",
    ".cdfx",
    ".odx",
    ".odx-c",
    ".odx-d",
    ".odx-f",
    ".odx-m",
    ".odx-v",
}
SKIP = {
    ".dlcnt",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".txt",
    ".doc",
    ".docx",
    ".pdf",
    ".db",
    ".exe",
    ".dll",
    ".lnk",
    ".url",
    ".ini",
}


def reading(path):
    """Type de lecture déclaré par le chemin, sans interprétation du firmware."""
    text = path.as_posix().lower()
    if "bdm" in text:
        return "full_bdm" if "full bdm" in text else "bdm"
    if "obd" in text:
        return "obd"
    return "unspecified"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, value):
    """Remplacer un manifeste seulement après l'écriture complète du JSON."""
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def entry_name(value):
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            # Anciens ZIP Windows : noms OEM sans indication d'encodage UTF-8.
            return value.decode("cp437")
    return value


def member_path(name):
    """Chemin relatif portable Windows/Linux, sans traversée ni flux NTFS."""
    name = entry_name(name).replace("\\", "/")
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts or re.match(r"^[a-zA-Z]:", name):
        raise ValueError("Chemin dangereux dans une archive : " + name)
    parts = []
    for part in path.parts:
        safe = re.sub(r'[<>:"|?*\x00-\x1f]', "_", part).rstrip(" .")
        if not safe:
            raise ValueError("Nom de fichier vide dans une archive : " + name)
        if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", safe):
            safe = "_" + safe
        if safe != part or len(safe) > 120:
            suffix = PurePosixPath(safe).suffix[:16]
            safe = safe[:90] + "~" + hashlib.sha256(part.encode()).hexdigest()[:12] + suffix
        parts.append(safe)
    if not parts:
        raise ValueError("Chemin vide dans une archive.")
    return Path(*parts)
