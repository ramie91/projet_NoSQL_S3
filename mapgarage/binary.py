"""Lecture de zones binaires : aucune identification sémantique des tables ECU."""

import hashlib
import io
import math
import struct
import zipfile

MAX_BYTES = 16 * 1024 * 1024
MAX_ENTRIES = 2000
TYPES = {"u8": "B", "s8": "b", "u16": "H", "s16": "h", "u32": "I", "s32": "i", "f32": "f"}


def archive_kind(data):
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return "zip"
    if data.startswith(b"Rar!\x1a\x07"):
        return "rar"
    if data.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z"
    return "binary"


def member_id(value):
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (ValueError, TypeError):
        raise ValueError("Fichier d’archive invalide.")
    if number < 0 or number >= MAX_ENTRIES:
        raise ValueError("Fichier d’archive invalide.")
    return number


def read_archive(data, selected=None):
    kind = archive_kind(data)
    if kind == "binary":
        if selected is not None:
            raise ValueError("Ce fichier n’est pas une archive.")
        return {"kind": kind, "entries": [], "content": data, "member_name": None}
    entries, content, name = [], None, None
    if kind == "zip":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                if len(infos) > MAX_ENTRIES:
                    raise ValueError("Archive trop volumineuse : maximum 2 000 entrées.")
                for index, info in enumerate(infos):
                    if info.is_dir():
                        continue
                    readable = not (info.flag_bits & 1) and 0 < info.file_size <= MAX_BYTES
                    entries.append(
                        {
                            "id": index,
                            "name": info.filename,
                            "size_bytes": info.file_size,
                            "readable": readable,
                        }
                    )
                    if selected == index:
                        if not readable:
                            raise ValueError("Fichier chiffré, vide ou supérieur à 16 Mo.")
                        with archive.open(info) as stream:
                            content = stream.read(MAX_BYTES + 1)
                        name = info.filename
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as error:
            raise ValueError("Archive ZIP illisible ou compression non prise en charge.") from error
    else:
        try:
            import libarchive
        except (ImportError, OSError) as error:
            raise ValueError(
                "Lecture RAR/7z disponible dans Docker avec libarchive installé."
            ) from error
        try:
            with libarchive.memory_reader(data) as archive:
                for index, entry in enumerate(archive):
                    if index >= MAX_ENTRIES:
                        raise ValueError("Archive trop volumineuse : maximum 2 000 entrées.")
                    if not entry.isfile or entry.issym or entry.islnk:
                        continue
                    size = entry.size or 0
                    readable = 0 < size <= MAX_BYTES
                    pathname = entry.pathname
                    if isinstance(pathname, bytes):
                        pathname = pathname.decode("utf-8", errors="replace")
                    entries.append(
                        {"id": index, "name": pathname, "size_bytes": size, "readable": readable}
                    )
                    if selected == index:
                        if not readable:
                            raise ValueError("Fichier vide ou supérieur à 16 Mo.")
                        chunks = bytearray()
                        for block in entry.get_blocks():
                            if len(chunks) + len(block) > MAX_BYTES:
                                raise ValueError("Fichier décompressé supérieur à 16 Mo.")
                            chunks.extend(block)
                        content, name = bytes(chunks), pathname
        except libarchive.exception.ArchiveError as error:
            raise ValueError(
                "Archive RAR/7z illisible, chiffrée ou compression non prise en charge."
            ) from error
    if selected is not None and content is None:
        raise ValueError("Fichier introuvable dans l’archive.")
    if content is not None and len(content) > MAX_BYTES:
        raise ValueError("Fichier décompressé supérieur à 16 Mo.")
    if content is not None and archive_kind(content) != "binary":
        raise ValueError("Archive imbriquée : sélectionnez un binaire non compressé.")
    return {"kind": kind, "entries": entries, "content": content, "member_name": name}


def integer(value, label, minimum, maximum):
    try:
        if isinstance(value, bool):
            raise ValueError()
        if isinstance(value, int):
            number = value
        elif isinstance(value, str):
            number = int(value, 16) if value.lower().startswith("0x") else int(value, 10)
        else:
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError(f"{label} : entier attendu, en décimal ou hexadécimal (0x…).")
    if not minimum <= number <= maximum:
        raise ValueError(f"{label} : valeur entre {minimum} et {maximum} attendue.")
    return number


def decode_region(data, settings):
    offset = integer(settings.get("offset", "0"), "Adresse", 0, len(data))
    rows = integer(settings.get("rows", "16"), "Lignes", 1, 64)
    columns = integer(settings.get("columns", "16"), "Colonnes", 1, 512)
    if rows * columns > 4096:
        raise ValueError("La sélection est limitée à 4 096 valeurs.")
    dtype = settings.get("dtype", "u16")
    endian = settings.get("endian", "little")
    if dtype not in TYPES or endian not in ("little", "big"):
        raise ValueError("Format numérique ou ordre des octets invalide.")
    try:
        factor = float(settings.get("factor", 1))
        bias = float(settings.get("bias", 0))
    except (ValueError, TypeError):
        raise ValueError("Facteur et décalage : nombres finis attendus.")
    if (
        not math.isfinite(factor)
        or not math.isfinite(bias)
        or abs(factor) > 1e9
        or abs(bias) > 1e12
    ):
        raise ValueError("Échelle invalide.")
    fmt = ("<" if endian == "little" else ">") + TYPES[dtype]
    width = struct.calcsize(fmt)
    end = offset + rows * columns * width
    if end > len(data):
        raise ValueError(
            "La sélection dépasse la fin du fichier. Réduisez les dimensions ou l’adresse."
        )
    raw = [value[0] for value in struct.iter_unpack(fmt, data[offset:end])]
    values = [value * factor + bias if math.isfinite(value) else None for value in raw]
    return {
        "offset": offset,
        "end_offset": end,
        "word_bytes": width,
        "rows": rows,
        "columns": columns,
        "dtype": dtype,
        "endian": endian,
        "factor": factor,
        "bias": bias,
        "size_bytes": len(data),
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "values": values,
        "matrix": [values[i * columns : (i + 1) * columns] for i in range(rows)],
        "hex": data[offset : min(end, offset + 256)].hex(" "),
        "interpretation": "manual_binary_view",
    }
