"""Read the pixel size of an image from its header (PNG, JPEG, GIF, BMP), without decoding it."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

from .errors import UnsupportedFileError

# Hancom sizes a picture's original dimensions as 96 dpi: 7200 HWPUNIT per inch / 96.
HWPUNIT_PER_PIXEL = 75


@dataclass(frozen=True)
class ImageInfo:
    ext: str  # file extension Hancom uses for the BinData item ("png", "jpg", ...)
    media_type: str
    width: int  # pixels
    height: int
    compressed: bool  # already compressed, so storing it deflated again gains nothing

    @property
    def size(self) -> tuple[int, int]:
        """Natural size in HWPUNIT (96 dpi)."""
        return self.width * HWPUNIT_PER_PIXEL, self.height * HWPUNIT_PER_PIXEL


def fit_size(info: ImageInfo, width: int | None, height: int | None, line: int) -> tuple[int, int]:
    """Display size in HWPUNIT: as given (one side keeps the aspect ratio), or the 96-dpi
    size shrunk to ``line`` when it would be wider."""
    nat_w, nat_h = info.size
    if width and height:
        return int(width), int(height)
    if width:
        return int(width), max(1, round(nat_h * width / nat_w))
    if height:
        return max(1, round(nat_w * height / nat_h)), int(height)
    if nat_w > line:
        return line, max(1, round(nat_h * line / nat_w))
    return nat_w, nat_h


def load(image: bytes | bytearray | str | PathLike) -> bytes:
    return bytes(image) if isinstance(image, (bytes, bytearray)) else Path(image).read_bytes()


def sniff_ext(data: bytes) -> str | None:
    """The file type of an image from its first bytes (``png``, ``jpg``, ``gif``, ``bmp``,
    ``wmf``, ``emf``), for a binary item stored without an extension (#55)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:2] == b"\xff\xd8":
        return "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:2] == b"BM":
        return "bmp"
    if data[:4] == b"\xd7\xcd\xc6\x9a":
        return "wmf"
    if data[:4] == b"\x01\x00\x00\x00" and data[40:44] == b" EMF":
        return "emf"
    return None


def probe(data: bytes) -> ImageInfo:
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = struct.unpack_from(">II", data, 16)
        return _info("png", "image/png", w, h, True)
    if data[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack_from("<HH", data, 6)
        return _info("gif", "image/gif", w, h, True)
    if data[:2] == b"BM" and len(data) >= 26:
        header = struct.unpack_from("<I", data, 14)[0]
        if header == 12:  # OS/2 BITMAPCOREHEADER
            w, h = struct.unpack_from("<HH", data, 18)
        else:
            w, h = struct.unpack_from("<ii", data, 18)
        return _info("bmp", "image/bmp", w, abs(h), False)
    if data[:2] == b"\xff\xd8":
        w, h = _jpeg_size(data)
        return _info("jpg", "image/jpeg", w, h, True)
    raise UnsupportedFileError("unsupported image format (expected PNG, JPEG, GIF or BMP)")


def _info(ext, media_type, w, h, compressed) -> ImageInfo:
    if w <= 0 or h <= 0:
        raise UnsupportedFileError(f"image has an invalid size {w}x{h}")
    return ImageInfo(ext, media_type, w, h, compressed)


# Start-of-frame markers carry the size; DHT (C4), JPG (C8) and DAC (CC) don't.
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _jpeg_size(data: bytes) -> tuple[int, int]:
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0x01, *range(0xD0, 0xD8)):  # standalone markers
            i += 2
            continue
        (length,) = struct.unpack_from(">H", data, i + 2)
        if marker in _SOF and i + 9 <= len(data):
            h, w = struct.unpack_from(">HH", data, i + 5)
            return w, h
        if marker == 0xDA:  # start of scan before any frame header
            break
        i += 2 + length
    raise UnsupportedFileError("JPEG without a frame header")
