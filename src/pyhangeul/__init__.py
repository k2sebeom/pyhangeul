"""pyhangeul — read and write HWP 5.0 and HWPX documents in pure Python."""

from __future__ import annotations

from os import PathLike
from pathlib import Path

from ._detect import Format, detect
from .errors import InvalidFileError, PyHangeulError, UnsupportedFileError, ValidationError

__version__ = "0.1.0"

__all__ = [
    "Format",
    "InvalidFileError",
    "PyHangeulError",
    "UnsupportedFileError",
    "ValidationError",
    "detect_format",
    "extract_text",
    "open",
]

Source = str | PathLike[str] | bytes


def _read(source: Source) -> bytes:
    return bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()


def detect_format(source: Source) -> Format:
    """Return the format of a file (path or bytes), judged by its content."""
    return detect(_read(source))


def extract_text(source: Source) -> str:
    """Plain text of every paragraph, one per line, including tables and text boxes."""
    data = _read(source)
    if detect(data) is Format.HWP5:
        from .hwp5.extract import extract_text as hwp5_text
        from .hwp5.file import Hwp5File

        return hwp5_text(Hwp5File(data))
    from .hwpx.extract import extract_text as hwpx_text
    from .hwpx.package import HwpxPackage

    return hwpx_text(HwpxPackage(data))


def open(source: Source):
    """Open an HWP 5.0 or HWPX document (format detected from content)."""
    data = _read(source)
    if detect(data) is Format.HWP5:
        from .hwp5.document import Hwp5Document
        from .hwp5.file import Hwp5File

        return Hwp5Document(Hwp5File(data))
    from .hwpx.document import HwpxDocument
    from .hwpx.package import HwpxPackage

    return HwpxDocument(HwpxPackage(data))
