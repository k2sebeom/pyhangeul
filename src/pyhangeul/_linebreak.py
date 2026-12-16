"""Estimated line breaking, for the line cache of edited HWP 5 paragraphs.

Hancom draws the cached lines of some HWP 5 files as they are (#43): a long paragraph cached as
one line is squeezed onto it. So an edited paragraph gets one cached line per line Hancom would
probably make, from character widths guessed without the fonts.

Without fonts, widths are in em by character class, fitted to the line breaks Hancom cached
in 11,191 lines of the corpus and government files (mostly 휴먼명조, 한양중고딕, 맑은 고딕,
바탕): the line's text fits the width, the text plus the next word does not. The table
predicts Hancom's break exactly for 89% of the lines. It is scaled up 2% so that a line rarely
holds more than Hancom would put on it (4% of lines, against 9% unscaled). Breaking one word
early just leaves a short line; breaking late squeezes the text when Hancom trusts the cache.

With fonts (``pyhangeul.use_fonts``), a character is measured in the face of its script slot
(``fonts.script_slot``): 98% of the cached lines in installed fonts break where Hancom broke
them (함초롬바탕 69% → 97%, 맑은 고딕 93% → 98%). A space is half the font size whatever the font
says (Hancom's PDFs; 98.3% of the lines against 97.9% with the font's own space).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

from .fonts import active_fonts, measuring_face, script_slot

# em per character class (see the module docstring)
_EM = {
    "hangul": 0.96,
    "space": 0.60,
    "digit": 0.51,
    "lower": 0.49,
    "upper": 0.64,
    "punct": 0.36,
    "wide": 0.98,
    "ambiguous": 0.56,
    "other": 0.73,
}
TAB_STOP = 4000  # HWPUNIT: Hancom's default tab stops (DEFAULT_TAB_DATA)


def char_class(ch: str) -> str:
    o = ord(ch)
    if 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
        return "hangul"
    if ch == " ":
        return "space"
    if o < 128:
        if ch.isdigit():
            return "digit"
        if "a" <= ch <= "z":
            return "lower"
        if "A" <= ch <= "Z":
            return "upper"
        return "punct"
    eaw = unicodedata.east_asian_width(ch)
    if eaw in ("W", "F"):
        return "wide"
    if eaw == "A":
        return "ambiguous"
    return "other"


@dataclass(frozen=True)
class Metrics:
    """What decides a character's width: font size (HWPUNIT, relative size applied), width
    ratio (장평, %), character spacing (자간, % of the size) and, when fonts are in use
    (``pyhangeul.use_fonts``), the faces of the script slots (a ``model.Fonts``) and bold."""

    size: int
    ratio: int = 100
    spacing: int = 0
    fonts: object = None
    bold: bool = False

    def em(self, ch: str) -> float:
        """``ch``'s advance in em: measured in its slot's face, else guessed by class."""
        if self.fonts is not None and active_fonts() is not None:
            if ch == " ":
                return 0.5  # Hancom's space: half the size in every font (#48)
            name = getattr(self.fonts, script_slot(ch), None) or self.fonts.hangul
            face = measuring_face(name, self.bold)
            if face is not None and face.has(ch):
                return face.advance(ch) / face.units_per_em
        return _EM[char_class(ch)]

    def width(self, ch: str) -> float:
        return self.size * (self.ratio * self.em(ch) + self.spacing) / 100


@dataclass
class Unit:
    """One UTF-16 position of a paragraph's text: a character (``ch``), a tab (``"\\t"``) or
    another control (``ch`` empty, no width, no break)."""

    pos: int
    ch: str
    metrics: Metrics


def _can_break_before(prev: Unit, cur: Unit, word_break: str, latin_break: str) -> bool:
    if prev.ch in (" ", "\t"):
        return True
    a, b = char_class(prev.ch) if prev.ch else "", char_class(cur.ch) if cur.ch else ""
    if word_break == "char" and a in ("hangul", "wide") and b in ("hangul", "wide"):
        return True
    return latin_break == "char" and a in ("lower", "upper", "digit") and b == a


def soft_breaks(
    units: Iterable[Unit],
    width: int,
    *,
    indent: int = 0,
    word_break: str = "word",
    latin_break: str = "word",
) -> list[int]:
    """Positions where the lines after the first start, for one hard line of text in
    ``width`` HWPUNIT. ``indent`` > 0 narrows the first line, < 0 the others (내어쓰기).
    Spaces at the end of a line hang past the width (they never push a word down); a word
    longer than a line is broken where it overflows."""
    units = list(units)
    first_width = width - max(indent, 0)
    other_width = width - max(-indent, 0)
    starts: list[int] = []
    line_start, x, avail, last_break = 0, 0.0, first_width, None
    for i, u in enumerate(units):
        if i > line_start and _can_break_before(units[i - 1], u, word_break, latin_break):
            last_break = i
        if u.ch == "\t":
            x = (int(x) // TAB_STOP + 1) * TAB_STOP
            continue
        w = u.metrics.width(u.ch) if u.ch else 0.0
        if u.ch != " " and w and x + w > avail and i > line_start:
            b = last_break if last_break is not None and last_break > line_start else i
            starts.append(units[b].pos)
            line_start, avail, last_break = b, other_width, None
            x = _width(units[b:i])
        x += w
    return starts


def _width(units: list[Unit]) -> float:
    x = 0.0
    for u in units:
        if u.ch == "\t":
            x = (int(x) // TAB_STOP + 1) * TAB_STOP
        elif u.ch:
            x += u.metrics.width(u.ch)
    return x
