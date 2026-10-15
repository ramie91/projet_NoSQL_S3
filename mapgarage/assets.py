"""Nature d'un fichier : indication de format, sans décodage de cartographie."""

from pathlib import Path


def classify_asset(filename, header, size):
    extension = Path(filename).suffix.lower()
    notice = None
    if header.startswith((b"PK\x03\x04", b"PK\x05\x06", b"Rar!\x1a\x07", b"7z\xbc\xaf\x27\x1c")):
        kind = "archive"
    elif extension in {
        ".a2l",
        ".dam",
        ".xdf",
        ".dcm",
        ".cdfx",
        ".odx",
        ".odx-c",
        ".odx-d",
        ".odx-f",
        ".odx-m",
        ".odx-v",
        ".arxml",
        ".xml",
    }:
        kind = "definition"
        notice = "Définition de calibration ou description structurée : téléchargez ce fichier pour un outil compatible. Les tables et leurs liens au firmware ne sont pas importés."
    elif extension in {".ols", ".kp", ".bdmtogo"}:
        kind = "project"
        notice = "Projet WinOLS/BDM propriétaire : téléchargeable, sans conversion en image ECU ni import des tables."
    elif (extension == ".hex" and header.lstrip().startswith(b":")) or (
        extension in {".hex", ".s19", ".s28", ".s37", ".srec", ".mot"} and header.startswith(b"S")
    ):
        kind = "firmware_text"
        notice = "Firmware texte Intel HEX / Motorola S-record : téléchargeable. Les adresses et les octets ne sont pas convertis en image binaire par ce visualiseur."
    else:
        kind = "binary"
    available = kind in {"binary", "archive"} and size <= 16 * 1024 * 1024
    if not available and notice is None:
        notice = "Fichier téléchargeable ; visualiseur limité à 16 Mio."
    return {"asset_type": kind, "viewer_available": available, "asset_notice": notice}
