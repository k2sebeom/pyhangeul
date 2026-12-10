"""File format detection by magic bytes (never by extension)."""

from __future__ import annotations

from enum import Enum

from .errors import InvalidFileError, UnsupportedFileError
from .hwp5.cfb import SIGNATURE as CFB_SIGNATURE


class Format(Enum):
    HWP5 = "hwp5"
    HWPX = "hwpx"


def detect(data: bytes) -> Format:
    if data.startswith(CFB_SIGNATURE):
        return Format.HWP5
    if data.startswith(b"PK\x03\x04"):
        return Format.HWPX
    if data.startswith(b"HWP Document File V3"):
        raise UnsupportedFileError("HWP 3.x documents are not supported (only HWP 5.0 and HWPX)")
    if data.lstrip()[:5] == b"<?xml" or data.startswith(b"\xef\xbb\xbf<?xml"):
        raise UnsupportedFileError("HWPML (.hml) documents are not supported")
    raise InvalidFileError("not an HWP 5.0 or HWPX document")
