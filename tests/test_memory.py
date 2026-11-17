import hashlib

import pytest

from mapgarage import memory
from mapgarage.memory import MemoryImage, MemorySegment, load_image


def ihex(kind, address=0, data=b""):
    record = bytes([len(data)]) + address.to_bytes(2, "big") + bytes([kind]) + data
    return b":" + (record + bytes([-sum(record) & 255])).hex().upper().encode()


def hex_file(*records):
    return b"\n".join([*records, ihex(1)]) + b"\n"


def srec(kind, address=0, data=b""):
    widths = {0: 2, 1: 2, 2: 3, 3: 4, 5: 2, 6: 3, 7: 4, 8: 3, 9: 2}
    payload = address.to_bytes(widths[kind], "big") + data
    record = bytes([len(payload) + 1]) + payload
    return ("S" + str(kind)).encode() + (
        record + bytes([~sum(record) & 255])
    ).hex().upper().encode()


def test_raw_addresses_are_explicit_and_never_confused_with_file_offsets():
    raw = b"ECU\0" + b"\x10\x20\x30\x40"
    image = load_image(raw, "original.bin", 0x80000000)
    assert image.format == "raw"
    assert image.source_sha256 == hashlib.sha256(raw).hexdigest()
    assert image.read(0x80000004, 4) == b"\x10\x20\x30\x40"
    assert not image.contains(4, 4)
    with pytest.raises(ValueError, match="absente"):
        image.read(4, 4)
    assert image.summary()["base_address"] == 0x80000000
    assert image.summary()["size_bytes"] == len(raw)
    assert image.read(0x80000008, 0) == b""


def test_ihex_linear_extended_address_sparse_ranges_and_start_address():
    source = hex_file(
        ihex(4, data=b"\x80\x00"),
        ihex(0, 0x10, b"AB"),
        ihex(0, 0x12, b"CD"),
        ihex(0, 0x20, b"EF"),
        ihex(5, data=b"\x80\x00\x00\x10"),
    )
    image = load_image(source, "calibration.hex")
    assert image.format == "intel_hex"
    assert image.read(0x80000010, 4) == b"ABCD"
    assert image.entry_point == 0x80000010
    assert len(image.segments) == 2
    assert image.summary()["gap_bytes"] == 12
    assert not image.contains(0x80000012, 15)
    with pytest.raises(ValueError, match="incomplète"):
        image.read(0x80000012, 15)
    with pytest.raises(ValueError, match="base RAW"):
        load_image(source, "calibration.hex", 0x80000000)


def test_ihex_segment_address_and_execution_entry_are_separate():
    source = hex_file(
        ihex(2, data=b"\x12\x34"),
        ihex(0, 0x20, b"ABC"),
        ihex(3, data=b"\x12\x34\x00\x21"),
    )
    image = load_image(source)
    assert image.read(0x12360, 3) == b"ABC"
    assert image.entry_point == 0x12361


def test_text_signature_detection_accepts_bom_blank_lines_and_lowercase():
    source = b"\xef\xbb\xbf\r\n  " + hex_file(ihex(0, 0x10, b"hello")).lower()
    image = load_image(source, "unknown.dat")
    assert image.read(0x10, 5) == b"hello"
    assert image.source_sha256 == hashlib.sha256(source).hexdigest()
    assert load_image(b":not a record\0", "original.bin").format == "raw"
    assert load_image(b"S3\x00\xff", "original.bin").format == "raw"


def test_classic_mac_record_separators_preserve_source_hash():
    source = hex_file(ihex(0, 0x10, b"hello")).replace(b"\n", b"\r")
    image = load_image(source, "legacy.hex")
    assert image.read(0x10, 5) == b"hello"
    assert image.source_sha256 == hashlib.sha256(source).hexdigest()


def test_out_of_order_records_and_identical_overlap_are_unambiguous():
    source = hex_file(ihex(0, 0x12, b"CDEF"), ihex(0, 0x10, b"ABCD"), ihex(0, 0x11, b"BC"))
    image = load_image(source)
    assert image.segments == (MemorySegment(0x10, b"ABCDEF"),)
    corrupt = hex_file(ihex(0, 0x10, b"ABCD"), ihex(0, 0x12, b"XX"))
    with pytest.raises(ValueError, match="contradictoires"):
        load_image(corrupt)


@pytest.mark.parametrize(
    "source, message",
    [
        (b":0100000041BF\n:00000001FF", "Checksum"),
        (b":0200000041BD\n:00000001FF", "Longueur"),
        (b":01000000GG00\n:00000001FF", "hexadécimal"),
        (ihex(0, 0, b"A"), "fin Intel HEX manquant"),
        (hex_file(ihex(4, 1, b"\0\0")), "Champs de contrôle"),
        (hex_file(ihex(4, 0, b"\0")), "Champs de contrôle"),
        (hex_file(ihex(6)), "non pris en charge"),
        (hex_file(ihex(0)), "vide"),
        (hex_file(ihex(0, 0, b"A")) + ihex(0, 1, b"B"), "après la fin"),
        (hex_file(ihex(0, 0, b"A")) + b"\x1a\n\x1a", "après la fin"),
        (b"not a hex file", "non reconnu"),
    ],
)
def test_malformed_ihex_is_not_silently_treated_as_raw(source, message):
    with pytest.raises(ValueError, match=message):
        load_image(source, "bad.hex")


def test_ihex_address_overflow_and_conflicting_entrypoints_are_rejected():
    with pytest.raises(ValueError, match="Adresse"):
        load_image(hex_file(ihex(4, data=b"\xff\xff"), ihex(0, 0xFFFF, b"AB")))
    with pytest.raises(ValueError, match="démarrage"):
        load_image(hex_file(ihex(0, 0, b"A"), ihex(5, data=b"\0" * 4), ihex(5, data=b"\0\0\0\1")))


@pytest.mark.parametrize(
    "data_kind, end_kind, address", [(1, 9, 0x1000), (2, 8, 0x123400), (3, 7, 0x80000000)]
)
def test_srecord_variants_count_and_termination(data_kind, end_kind, address):
    source = b"\n".join(
        [
            srec(0, data=b"HEADER"),
            srec(data_kind, address, b"ABCD"),
            srec(5, 1),
            srec(end_kind, address),
        ]
    )
    image = load_image(source, "calibration.s19")
    assert image.format == "srec" and image.entry_point == address
    assert image.read(address, 4) == b"ABCD"
    assert image.summary()["gap_bytes"] == 0


def test_srecord_s6_count_and_sparse_image_do_not_allocate_address_span():
    source = b"\n".join([srec(3, 0, b"A"), srec(3, 0xFFFFFFFE, b"BC"), srec(6, 2), srec(7, 0)])
    image = load_image(source)
    assert image.size_bytes == 3
    assert image.summary()["span_bytes"] == 1 << 32
    assert not image.contains(1, 1)
    assert image.read(0xFFFFFFFF, 1) == b"C"


@pytest.mark.parametrize(
    "source, message",
    [
        (b"S10400004100\nS9030000FC", "Checksum"),
        (b"S105000041BA\nS9030000FC", "Longueur"),
        (b"S4030000FC", "Type"),
        (srec(1, 0, b"A"), "fin S-record manquant"),
        (b"\n".join([srec(1, 0, b"A"), srec(5, 2), srec(9)]), "Comptage"),
        (b"\n".join([srec(1, 0, b"A"), srec(5, 1), srec(6, 1), srec(9)]), "Comptage"),
        (b"\n".join([srec(1, 0, b"A"), srec(5, 1), srec(1, 1, b"B"), srec(9)]), "comptage"),
        (b"\n".join([srec(3, 0, b"A"), srec(9)]), "incompatible"),
        (b"\n".join([srec(1, 0, b"A"), srec(9, data=b"X")]), "incompatible"),
        (b"\n".join([srec(1, 0, b"A"), srec(0), srec(9)]), "En-tête"),
        (b"\n".join([srec(1, 0xFFFF, b"AB"), srec(9)]), "Débordement"),
        (b"\n".join([srec(1), srec(9)]), "vide"),
        (b"\n".join([srec(1, 0, b"A"), srec(9), srec(9)]), "après la fin"),
    ],
)
def test_malformed_srecords_are_rejected(source, message):
    with pytest.raises(ValueError, match=message):
        load_image(source, "bad.srec")


def test_single_legacy_dos_eof_marker_after_termination_is_reported():
    for source, filename in [
        (hex_file(ihex(0, 0x10, b"AB")), "legacy.hex"),
        (srec(1, 0x10, b"AB") + b"\n" + srec(9), "legacy.s19"),
    ]:
        image = load_image(source + b"\n\x1a\n", filename)
        assert image.read(0x10, 2) == b"AB"
        assert "0x1A" in image.warnings[0]
        assert image.summary()["warnings"] == list(image.warnings)
        attached = load_image(source.rstrip(b"\n") + b"\x1a", filename)
        assert attached.read(0x10, 2) == b"AB" and attached.warnings == image.warnings


def test_source_image_record_and_segment_limits_are_enforced(monkeypatch):
    monkeypatch.setattr(memory, "MAX_SOURCE_BYTES", 10)
    with pytest.raises(ValueError, match="volumineux"):
        load_image(b"a" * 11)
    monkeypatch.setattr(memory, "MAX_SOURCE_BYTES", 1024)
    monkeypatch.setattr(memory, "MAX_IMAGE_BYTES", 3)
    with pytest.raises(ValueError, match="volumineuse"):
        load_image(b"1234")
    with pytest.raises(ValueError, match="taille maximale"):
        load_image(hex_file(ihex(0, 0, b"AB"), ihex(0, 2, b"CD")))
    monkeypatch.setattr(memory, "MAX_IMAGE_BYTES", 1024)
    monkeypatch.setattr(memory, "MAX_RECORDS", 1)
    with pytest.raises(ValueError, match="nombre maximal"):
        load_image(hex_file(ihex(0, 0, b"A")))
    monkeypatch.setattr(memory, "MAX_RECORDS", 100)
    monkeypatch.setattr(memory, "MAX_SEGMENTS", 1)
    with pytest.raises(ValueError, match="segments"):
        load_image(hex_file(ihex(0, 0, b"A"), ihex(0, 2, b"B")))
    monkeypatch.setattr(memory, "MAX_SOURCE_BYTES", 4096)
    with pytest.raises(ValueError, match="trop longue"):
        load_image(b":" + b"0" * 2050, "long.hex")


@pytest.mark.parametrize(
    "address,size", [(-1, 1), (True, 1), (1.5, 1), (0, -1), (0, True), (1 << 32, 1)]
)
def test_invalid_memory_ranges_cannot_be_read(address, size):
    image = load_image(b"data")
    assert not image.contains(address, size)
    with pytest.raises(ValueError):
        image.read(address, size)


def test_empty_sources_and_invalid_explicit_segment_sets_are_rejected():
    with pytest.raises(ValueError):
        load_image(b"")
    with pytest.raises(ValueError):
        load_image(bytearray(b"data"))
    with pytest.raises(ValueError):
        MemoryImage("raw", "", (), 0)
    with pytest.raises(ValueError, match="fusionnés"):
        MemoryImage("raw", "", (MemorySegment(0, b"AB"), MemorySegment(2, b"CD")), 4)


@pytest.mark.parametrize(
    "segments",
    [
        [MemorySegment(0, b"AB")],
        (None,),
        (MemorySegment(0, None),),
        (MemorySegment(0, bytearray(b"AB")),),
    ],
)
def test_explicit_images_cannot_bypass_immutability_or_break_address_index(segments):
    with pytest.raises(ValueError):
        MemoryImage("raw", "", segments, 2)
