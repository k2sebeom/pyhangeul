"""Format-neutral value types shared by the HWP 5 and HWPX backends."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Underline(Enum):
    NONE = "NONE"
    BOTTOM = "BOTTOM"
    CENTER = "CENTER"
    TOP = "TOP"

    @classmethod
    def coerce(cls, value) -> Underline:
        """Underline, its value, or a bool (True: underline below the text)."""
        if isinstance(value, bool):
            return cls.BOTTOM if value else cls.NONE
        return value if isinstance(value, cls) else cls(value)


class PageType(Enum):
    """Pages a header or footer applies to."""

    BOTH = "BOTH"
    EVEN = "EVEN"
    ODD = "ODD"

    @classmethod
    def coerce(cls, value) -> PageType:
        """PageType or its name in any case ('both', 'even', 'odd')."""
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).upper())
        except ValueError:
            raise ValueError(f"page must be 'both', 'even' or 'odd', not {value!r}") from None


# HWP 5 stores the page type as 0/1/2 (hwplib HeaderFooterApplyPage).
PAGE_TYPE_CODES = {PageType.BOTH: 0, PageType.EVEN: 1, PageType.ODD: 2}


def color_from_colorref(v: int) -> str | None:
    """HWP 5 ``COLORREF`` (0x00BBGGRR) → ``"#RRGGBB"``; values with a high byte mean 'none'."""
    if v >> 24:
        return None
    return f"#{v & 0xFF:02X}{(v >> 8) & 0xFF:02X}{(v >> 16) & 0xFF:02X}"


def colorref_from_color(c: str | None) -> int:
    if c is None:
        return 0xFFFFFFFF
    c = parse_color(c)
    r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
    return r | (g << 8) | (b << 16)


def parse_color(c: str) -> str:
    """Normalize '#rgb', '#rrggbb' or 'rrggbb' to '#RRGGBB'."""
    s = c.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in s):
        raise ValueError(f"invalid color {c!r}")
    return "#" + s.upper()


@dataclass(frozen=True)
class CharFormat:
    """Character formatting of a run, as a comparable value.

    ``size`` is in HWPUNIT (1 pt = 100). ``font`` is the Hangul face name
    (the face used for the Korean script slot).
    """

    font: str | None = None
    size: int = 1000
    bold: bool = False
    italic: bool = False
    underline: Underline = Underline.NONE
    strike: bool = False
    superscript: bool = False
    subscript: bool = False
    color: str = "#000000"

    @property
    def size_pt(self) -> float:
        return self.size / 100
