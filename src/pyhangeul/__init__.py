"""pyhangeul — read and write HWP 5.0 and HWPX documents in pure Python.

본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""

from __future__ import annotations

from os import PathLike
from pathlib import Path

from ._detect import Format, detect
from .borders import Border, Borders, Margins
from .errors import InvalidFileError, PyHangeulError, UnsupportedFileError, ValidationError
from .fonts import FontSet, use_fonts
from .lists import ListMarker, Numbering
from .model import Align, CharFormat, Emphasis, Fonts, LineSpacing, ParaFormat, Underline
from .page import NewNumber, PageHiding, PageMargins, PageNumber, PageSize
from .placement import Placement
from .shapes import ChartData, ChartSeries

__version__ = "0.1.0"

__all__ = [
    "Align",
    "Border",
    "Borders",
    "CharFormat",
    "ChartData",
    "ChartSeries",
    "Emphasis",
    "FontSet",
    "Fonts",
    "Format",
    "InvalidFileError",
    "LineSpacing",
    "ListMarker",
    "Margins",
    "NewNumber",
    "Numbering",
    "PageHiding",
    "PageMargins",
    "PageNumber",
    "PageSize",
    "ParaFormat",
    "Placement",
    "PyHangeulError",
    "Underline",
    "UnsupportedFileError",
    "ValidationError",
    "convert",
    "detect_format",
    "extract_text",
    "new",
    "open",
    "use_fonts",
]

Source = str | PathLike[str] | bytes


def _read(source: Source) -> bytes:
    return bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()


def detect_format(source: Source) -> Format:
    """Return the format of a file (path or bytes), judged by its content."""
    return detect(_read(source))


def extract_text(source: Source, *, markers: bool = False) -> str:
    """Plain text of every paragraph, one per line, including tables, text boxes, headers
    and footers. Memo contents are left out (the text the memo is attached to stays), in
    both formats and with or without ``markers``, as in Hancom's own text export.

    ``markers=True`` puts each paragraph's bullet or number ("•", "1.", "가.") in front,
    counted as Hancom does (this goes through the document model, so it is slower).
    """
    data = _read(source)
    if markers:
        doc = open(data)
        found = doc.list_markers()
        lines = []
        for p in doc.iter_paragraphs():
            m = found.get(p._list_key)
            lines.append(f"{m.text} {p.text}" if m is not None else p.text)
        return "\n".join(lines)
    if detect(data) is Format.HWP5:
        from .hwp5.extract import extract_text as hwp5_text
        from .hwp5.file import Hwp5File

        return hwp5_text(Hwp5File(data))
    from .hwpx.extract import extract_text as hwpx_text
    from .hwpx.package import HwpxPackage

    return hwpx_text(HwpxPackage(data))


def convert(source: Source, target: str | PathLike[str] | None = None, *, validate: bool = True):
    """Convert an HWP 5 document to HWPX, keeping the formatting; write it to ``target``
    if given. Returns a :class:`~pyhangeul.conversion.Conversion` with the HWPX bytes
    (``data``) and ``warnings`` for anything that could not be carried over.

    ``target`` must end in ``.hwpx`` (any case) and must not be the source file; otherwise
    :class:`ValueError` is raised before anything is read or written, as ``save_as`` does."""
    from ._paths import refuse_same_file, target_suffix
    from .conversion import convert as _convert

    if target is not None:
        target_suffix(target, (".hwpx",), "convert")  # not a ZIP named .hwp or .txt (#95)
        refuse_same_file(source, target, "convert")
    data = _read(source)
    if detect(data) is not Format.HWP5:
        raise UnsupportedFileError("convert: the source is not an HWP 5 document")
    return _convert(data, target, validate=validate)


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


def new(format: str | Format = Format.HWPX):
    """A new, empty document (one empty paragraph, A4, Hancom's default styles).

    ``format`` is ``"hwpx"`` (default) or ``"hwp"``; both templates come from the same
    Hancom-saved blank document, so they start with identical defaults.
    """
    from importlib.resources import files

    fmt = Format(format) if isinstance(format, Format) else _FORMAT_NAMES.get(str(format).lower())
    if fmt is None:
        raise ValueError(f"unknown format {format!r}; use 'hwp' or 'hwpx'")
    name = "blank.hwp" if fmt is Format.HWP5 else "blank.hwpx"
    return open((files(__package__) / "templates" / name).read_bytes())


_FORMAT_NAMES = {"hwp": Format.HWP5, "hwp5": Format.HWP5, "hwpx": Format.HWPX}
