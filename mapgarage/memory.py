"""Images mémoire RAW, Intel HEX et Motorola S-record, sans remplissage des trous.

Les adresses sont des adresses d'octets sur 32 bits. Les formats texte sont
vérifiés avant utilisation ; aucun checksum ECU ni contenu n'est modifié.
Références : spécification Intel HEX (Microchip Hexmate) et srec_motorola(5).
"""

import hashlib
import io
import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

MAX_SOURCE_BYTES = 32 * 1024 * 1024
MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_RECORDS = 600_000
MAX_SEGMENTS = 4096
MAX_LINE_BYTES = 2048
ADDRESS_LIMIT = 1 << 32
HEX_DIGITS = re.compile(rb"[0-9a-fA-F]+")
TEXT_EXTENSIONS = {".hex", ".ihex", ".ihx", ".s19", ".s28", ".s37", ".srec", ".mot"}


def _range(address, size):
    if (
        isinstance(address, bool)
        or not isinstance(address, int)
        or isinstance(size, bool)
        or not isinstance(size, int)
        or address < 0
        or size < 0
        or address + size > ADDRESS_LIMIT
    ):
        raise ValueError("Adresse ou longueur mémoire invalide (adresses d'octets sur 32 bits).")


@dataclass(frozen=True, slots=True)
class MemorySegment:
    address: int
    data: bytes

    @property
    def end_address(self):
        """Adresse exclusive de fin du segment."""
        return self.address + len(self.data)


@dataclass(frozen=True, slots=True)
class MemoryImage:
    format: str
    source_sha256: str
    segments: tuple[MemorySegment, ...]
    source_size_bytes: int
    entry_point: int | None = None
    warnings: tuple[str, ...] = ()
    _starts: tuple[int, ...] = field(init=False, repr=False)

    def __post_init__(self):
        if not isinstance(self.segments, tuple) or not self.segments:
            raise ValueError("Une image mémoire exige une liste immuable de segments non vide.")
        if len(self.segments) > MAX_SEGMENTS:
            raise ValueError("L'image mémoire dépasse la limite de segmentation.")
        previous_end = -1
        total = 0
        for segment in self.segments:
            if (
                not isinstance(segment, MemorySegment)
                or not isinstance(segment.data, bytes)
                or not segment.data
            ):
                raise ValueError("Segment mémoire vide ou non immuable.")
            _range(segment.address, len(segment.data))
            if segment.address <= previous_end:
                raise ValueError("Segments mémoire non triés, superposés ou non fusionnés.")
            previous_end = segment.end_address
            total += len(segment.data)
        if total > MAX_IMAGE_BYTES:
            raise ValueError("L'image mémoire dépasse la limite de taille.")
        object.__setattr__(self, "_starts", tuple(segment.address for segment in self.segments))

    @property
    def base_address(self):
        return self.segments[0].address

    @property
    def end_address(self):
        return self.segments[-1].end_address

    @property
    def size_bytes(self):
        """Nombre d'octets présents, sans compter les trous entre segments."""
        return sum(len(segment.data) for segment in self.segments)

    def contains(self, address, size):
        try:
            _range(address, size)
        except ValueError:
            return False
        if not size:
            return True
        index = bisect_right(self._starts, address) - 1
        return index >= 0 and address + size <= self.segments[index].end_address

    def read(self, address, size):
        _range(address, size)
        if not size:
            return b""
        if not self.contains(address, size):
            raise ValueError(f"Zone mémoire absente ou incomplète à 0x{address:X} ({size} octets).")
        segment = self.segments[bisect_right(self._starts, address) - 1]
        offset = address - segment.address
        return segment.data[offset : offset + size]

    def summary(self):
        span = self.end_address - self.base_address
        size = self.size_bytes
        return {
            "format": self.format,
            "source_sha256": self.source_sha256,
            "source_size_bytes": self.source_size_bytes,
            "size_bytes": size,
            "base_address": self.base_address,
            "end_address": self.end_address,
            "span_bytes": span,
            "gap_bytes": span - size,
            "entry_point": self.entry_point,
            "warnings": list(self.warnings),
            "segments": [
                {
                    "address": segment.address,
                    "end_address": segment.end_address,
                    "size_bytes": len(segment.data),
                }
                for segment in self.segments
            ],
        }


def _coalesce(chunks):
    if not chunks:
        raise ValueError("Le fichier ne contient aucun octet de données mémoire.")
    chunks.sort(key=lambda chunk: chunk[0])
    segments = []
    start, first = chunks[0]
    current = bytearray(first)
    total = len(current)
    for address, data in chunks[1:]:
        end = start + len(current)
        if address > end:
            segments.append(MemorySegment(start, bytes(current)))
            if len(segments) >= MAX_SEGMENTS:
                raise ValueError("Le fichier contient trop de segments mémoire disjoints.")
            start, current = address, bytearray(data)
            total += len(data)
        else:
            overlap = min(end - address, len(data))
            offset = address - start
            if current[offset : offset + overlap] != data[:overlap]:
                raise ValueError(f"Données contradictoires à l'adresse mémoire 0x{address:X}.")
            extension = data[overlap:]
            current.extend(extension)
            total += len(extension)
        if total > MAX_IMAGE_BYTES:
            raise ValueError("L'image mémoire dépasse la taille maximale autorisée.")
    segments.append(MemorySegment(start, bytes(current)))
    return tuple(segments)


def _records(data):
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    # Seul le conteneur texte est normalisé ; le SHA-256 publié reste celui
    # de la source et les octets mémoire décodés ne changent pas.
    if b"\r" in data:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    tail = data.rstrip(b" \t\n")
    if tail.endswith(b"\x1a"):
        data = tail[:-1] + b"\n\x1a\n"
    stream = io.BytesIO(data)
    line_number = 0
    while line := stream.readline(MAX_LINE_BYTES + 1):
        line_number += 1
        if len(line) > MAX_LINE_BYTES:
            raise ValueError(f"Ligne {line_number} trop longue pour un enregistrement mémoire.")
        if line_number > MAX_RECORDS:
            raise ValueError("Le fichier dépasse le nombre maximal de lignes mémoire.")
        line = line.strip()
        if line:
            yield line_number, line


def _decode_record(line, prefix_bytes, line_number):
    value = line[prefix_bytes:]
    if not value or len(value) % 2 or not HEX_DIGITS.fullmatch(value):
        raise ValueError(f"Enregistrement hexadécimal invalide à la ligne {line_number}.")
    return bytes.fromhex(value.decode("ascii"))


def _intel_hex(data):
    chunks, base, ended, entry_point, dos_end = [], 0, False, None, False
    for number, line in _records(data):
        if ended:
            if line == b"\x1a" and not dos_end:
                dos_end = True
                continue
            raise ValueError(f"Enregistrement après la fin Intel HEX, ligne {number}.")
        if not line.startswith(b":"):
            raise ValueError(f"Début d'enregistrement Intel HEX invalide, ligne {number}.")
        record = _decode_record(line, 1, number)
        if len(record) < 5 or len(record) != record[0] + 5:
            raise ValueError(f"Longueur Intel HEX incorrecte à la ligne {number}.")
        if sum(record) & 0xFF:
            raise ValueError(f"Checksum Intel HEX incorrect à la ligne {number}.")
        count, offset, kind = record[0], int.from_bytes(record[1:3], "big"), record[3]
        payload = record[4:-1]
        if kind == 0:
            if not count:
                raise ValueError(f"Enregistrement de données Intel HEX vide, ligne {number}.")
            address = base + offset
            _range(address, count)
            chunks.append((address, payload))
        else:
            lengths = {1: 0, 2: 2, 3: 4, 4: 2, 5: 4}
            if kind not in lengths:
                raise ValueError(f"Type Intel HEX non pris en charge à la ligne {number}.")
            if offset != 0 or count != lengths[kind]:
                raise ValueError(f"Champs de contrôle Intel HEX invalides à la ligne {number}.")
            if kind == 1:
                ended = True
            elif kind in (2, 4):
                base = int.from_bytes(payload, "big") << (4 if kind == 2 else 16)
            else:
                address = (
                    (int.from_bytes(payload[:2], "big") << 4) + int.from_bytes(payload[2:], "big")
                    if kind == 3
                    else int.from_bytes(payload, "big")
                )
                if entry_point is not None and entry_point != address:
                    raise ValueError("Plusieurs adresses de démarrage Intel HEX contradictoires.")
                entry_point = address
    if not ended:
        raise ValueError("Enregistrement de fin Intel HEX manquant.")
    warnings = ("Marqueur DOS EOF final ignoré (0x1A).",) if dos_end else ()
    return _coalesce(chunks), entry_point, warnings


def _srecord(data):
    chunks, data_count, declared_count, ended, entry_point = [], 0, None, False, None
    dos_end = False
    widths = {0: 2, 1: 2, 2: 3, 3: 4, 5: 2, 6: 3, 7: 4, 8: 3, 9: 2}
    widest = 0
    for number, line in _records(data):
        if ended:
            if line == b"\x1a" and not dos_end:
                dos_end = True
                continue
            raise ValueError(f"Enregistrement après la fin S-record, ligne {number}.")
        if len(line) < 4 or line[:1] != b"S" or line[1:2] not in b"012356789":
            raise ValueError(f"Type S-record invalide à la ligne {number}.")
        kind = line[1] - ord("0")
        record = _decode_record(line, 2, number)
        width = widths[kind]
        if len(record) < width + 2 or len(record) != record[0] + 1:
            raise ValueError(f"Longueur S-record incorrecte à la ligne {number}.")
        if sum(record) & 0xFF != 0xFF:
            raise ValueError(f"Checksum S-record incorrect à la ligne {number}.")
        address = int.from_bytes(record[1 : width + 1], "big")
        payload = record[width + 1 : -1]
        if kind in (1, 2, 3):
            if declared_count is not None:
                raise ValueError("Données S-record placées après l'enregistrement de comptage.")
            if not payload:
                raise ValueError(f"Enregistrement de données S-record vide, ligne {number}.")
            _range(address, len(payload))
            if address + len(payload) > 1 << (width * 8):
                raise ValueError(f"Débordement d'adresse S-record à la ligne {number}.")
            chunks.append((address, payload))
            data_count += 1
            widest = max(widest, width)
        elif kind in (5, 6):
            if payload or declared_count is not None or address != data_count:
                raise ValueError(f"Comptage S-record incorrect ou ambigu à la ligne {number}.")
            declared_count = address
        elif kind in (7, 8, 9):
            if payload or widest != width:
                raise ValueError(f"Fin S-record incompatible avec les données, ligne {number}.")
            ended, entry_point = True, address
        elif data_count or declared_count is not None:
            raise ValueError("En-tête S-record placé après les données.")
    if not ended:
        raise ValueError("Enregistrement de fin S-record manquant.")
    warnings = ("Marqueur DOS EOF final ignoré (0x1A).",) if dos_end else ()
    return _coalesce(chunks), entry_point, warnings


def load_image(data, filename="", base_address=0):
    """Charger une image sans modifier les octets ni deviner une adresse RAW.

    HEX/S-record gardent leurs adresses explicites. Une base RAW non nulle est
    un choix de l'appelant, jamais une preuve de compatibilité avec une A2L.
    Les formats texte ne sont pas reclassés RAW après une erreur de syntaxe.
    """
    if not isinstance(data, bytes) or not data:
        raise ValueError("Un fichier mémoire non vide est requis.")
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError("Fichier mémoire trop volumineux (maximum 32 Mio).")
    _range(base_address, 0)
    prefix = data[:MAX_LINE_BYTES].removeprefix(b"\xef\xbb\xbf").lstrip()
    first = prefix.splitlines()[0] if prefix else b""
    suffix = Path(filename).suffix.lower()
    looks_hex = len(first) >= 11 and first.startswith(b":") and HEX_DIGITS.fullmatch(first[1:])
    looks_srec = (
        len(first) >= 10
        and first[:1] == b"S"
        and first[1:2] in b"012356789"
        and HEX_DIGITS.fullmatch(first[2:])
    )
    if suffix in TEXT_EXTENSIONS or looks_hex or looks_srec:
        if base_address:
            raise ValueError("Une base RAW ne s'applique pas à un fichier déjà adressé.")
        if first.startswith(b":"):
            format_name, parsed = "intel_hex", _intel_hex(data)
        elif first.startswith(b"S"):
            format_name, parsed = "srec", _srecord(data)
        else:
            raise ValueError("Format mémoire texte non reconnu (Intel HEX ou Motorola S-record).")
        segments, entry_point, warnings = parsed
    else:
        _range(base_address, len(data))
        if len(data) > MAX_IMAGE_BYTES:
            raise ValueError("Image RAW trop volumineuse.")
        format_name, segments, entry_point = "raw", (MemorySegment(base_address, data),), None
        warnings = ()
    return MemoryImage(
        format_name, hashlib.sha256(data).hexdigest(), segments, len(data), entry_point, warnings
    )
