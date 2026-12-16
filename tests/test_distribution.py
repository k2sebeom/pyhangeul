"""Distribution documents (배포용 문서, #56): the body sits in ``ViewText``, each section
AES-128 encrypted with a key scrambled into its first record. The fixture is made here
from a new document, so this runs anywhere."""

import os
import struct

import pytest

import pyhangeul
from pyhangeul import UnsupportedFileError
from pyhangeul._aes import decrypt_ecb, encrypt_ecb
from pyhangeul.hwp5.file import Hwp5File, distribution_key

# FIPS-197 appendix C.1
KEY = bytes(range(16))
PLAIN = bytes.fromhex("00112233445566778899aabbccddeeff")
CIPHER = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")


def test_aes_128_known_answer():
    assert encrypt_ecb(KEY, PLAIN) == CIPHER
    assert decrypt_ecb(KEY, CIPHER) == PLAIN
    data = os.urandom(160)
    assert decrypt_ecb(KEY, encrypt_ecb(KEY, data)) == data
    with pytest.raises(ValueError):
        decrypt_ecb(KEY, b"short")


def _scramble(data: bytes) -> bytes:
    """The XOR of ``distribution_key`` (it undoes itself)."""
    seed = int.from_bytes(data[:4], "little")
    out, value, left = bytearray(data), 0, 0
    for i in range(256):
        if left == 0:
            seed = (seed * 214013 + 2531011) & 0xFFFFFFFF
            value = (seed >> 16) & 0x7FFF & 0xFF
            seed = (seed * 214013 + 2531011) & 0xFFFFFFFF
            left = (((seed >> 16) & 0x7FFF) & 0xF) + 1
        if i >= 4:
            out[i] ^= value
        left -= 1
    return bytes(out)


def make_distribution(data: bytes, *, seed: int = 0x1234567B) -> bytes:
    """``data`` (an HWP 5 document) as a distribution document: its sections moved into
    ``ViewText``, encrypted the way Hancom does, and a note left in ``BodyText``."""
    f = Hwp5File(data)
    plain = bytearray(os.urandom(256))
    plain[:4] = seed.to_bytes(4, "little")
    at = 4 + (seed & 0xF)
    key = bytes(plain[at : at + 16])
    record = struct.pack("<I", (0x10 + 12) | (256 << 20)) + _scramble(bytes(plain))
    for name in f.section_streams:
        body = f.raw_stream(name)  # compressed, as the file is
        pad = 16 - len(body) % 16
        cipher = encrypt_ecb(key, body + bytes([pad]) * pad)
        f.set_stream("ViewText/" + name.split("/")[1], record + cipher, compress=False)
    note = pyhangeul.new("hwp")
    note.paragraphs[0].text = "배포용 문서입니다"
    stub = Hwp5File(note.to_bytes())
    f.set_stream("BodyText/Section0", stub.raw_stream("BodyText/Section0"), compress=False)
    header = bytearray(f.raw_stream("FileHeader"))
    struct.pack_into("<I", header, 36, struct.unpack_from("<I", header, 36)[0] | 0b100)
    f.set_stream("FileHeader", bytes(header), compress=False)
    return f.to_bytes()


def _source():
    d = pyhangeul.new("hwp")
    d.paragraphs[0].text = "배포용 본문 첫 문단"
    d.add_paragraph("둘째 문단 " * 200)  # several AES blocks, compressed
    d.add_table(2, 2).cell(0, 0).paragraphs[0].text = "표 안"
    return d.to_bytes()


def test_key_from_the_scrambled_record():
    plain = bytes(range(256))
    seed = int.from_bytes(plain[:4], "little")
    at = 4 + (seed & 0xF)
    assert distribution_key(_scramble(plain)) == plain[at : at + 16]


def test_distribution_document_reads():
    data = make_distribution(_source())
    d = pyhangeul.open(data)
    assert d.file.header.distribution
    assert d.paragraphs[0].text == "배포용 본문 첫 문단"
    assert d.paragraphs[1].text.startswith("둘째 문단 둘째 문단")
    assert "표 안" in d.to_markdown()
    assert "배포용 문서입니다" not in d.to_markdown()  # the BodyText note is not the body
    assert "표 안" in d.to_html()
    assert d.validate() == []
    assert "배포용 본문 첫 문단" in pyhangeul.extract_text(data)


def test_distribution_document_is_read_only():
    data = make_distribution(_source())
    d = pyhangeul.open(data)
    with pytest.raises(UnsupportedFileError, match="read-only"):
        d.to_bytes()
    with pytest.raises(UnsupportedFileError, match="not converted"):
        pyhangeul.convert(data)


def test_uncompressed_distribution_document():
    d = pyhangeul.open(_source())
    f = d.file
    header = bytearray(f.raw_stream("FileHeader"))
    struct.pack_into("<I", header, 36, struct.unpack_from("<I", header, 36)[0] & ~1)
    for name in [*f.section_streams, "DocInfo"]:
        f.set_stream(name, f.stream(name), compress=False)
    f.set_stream("FileHeader", bytes(header), compress=False)
    plain = make_distribution(f.to_bytes(), seed=0xABCDEF00)
    assert pyhangeul.open(plain).paragraphs[0].text == "배포용 본문 첫 문단"
