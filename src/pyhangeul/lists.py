"""Paragraph heads (문단 머리): bullets (글머리표), paragraph numbers (문단 번호), outline
numbers (개요 번호).

Both formats store them the same way: the paragraph shape names a kind (HWP 5 PARA_SHAPE
attr1 bits 23-24, HWPX ``hh:heading@type``), a definition id (``head_id`` /
``heading@idRef``, 1-based) and a level (bits 25-27 / ``heading@level``, 0-based). A
numbering definition holds, per level, a format string such as ``"^1."`` (``^n`` = the
number of level n) and a number style. The numbers themselves are not stored: they are
counted in reading order, which ``compute_markers`` does.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from ._textedit import check_text
from .page import PAGE_NUMBER_FORMATS as NUMBER_STYLES

LEVELS = 7  # levels a numbering has in the templates (Hancom 2014+ writes 10)
# Hancom's default 문단 번호 (the templates' numbering 1): 1. 가. 1) 가) (1) (가) ①
DEFAULT_FORMATS = ("^1.", "^2.", "^3)", "^4)", "(^5)", "(^6)", "^7")
DEFAULT_STYLES = (
    "digit", "hangul_syllable", "digit", "hangul_syllable", "digit", "hangul_syllable",
    "circled_digit",
)  # fmt: skip
KINDS = ("none", "outline", "number", "bullet")  # HWP 5 code order; HWPX names upper-cased


@dataclass(frozen=True)
class Numbering:
    """A paragraph number (문단 번호) at ``level`` (0-based) of a numbering definition with
    per-level ``formats`` (``"^1."``) and number ``styles`` (``"digit"``, ``"hangul_syllable"``
    …, the page number formats). Paragraphs with equal definitions count together."""

    level: int = 0
    formats: tuple[str, ...] = DEFAULT_FORMATS
    styles: tuple[str, ...] = DEFAULT_STYLES
    start: int = 1

    def __post_init__(self):
        object.__setattr__(self, "formats", tuple(self.formats))
        object.__setattr__(self, "styles", tuple(s.lower() for s in self.styles))
        if not 0 <= self.level < LEVELS:
            raise ValueError(f"numbering level must be 0 … {LEVELS - 1}, not {self.level!r}")
        if len(self.formats) != LEVELS or len(self.styles) != LEVELS:
            raise ValueError(f"give {LEVELS} formats and {LEVELS} styles (one per level)")
        bad = [s for s in self.styles if s not in NUMBER_STYLES]
        if bad:
            raise ValueError(f"unknown number style {bad[0]!r}; use one of {NUMBER_STYLES}")
        if not 1 <= int(self.start) <= 0xFFFF:
            # HWP 5 stores the start in a UINT16; Hancom saved a requested 65536 as
            # numbering@start=0 and a requested 0 as level start 1 (hancom_saved/list_start_*)
            raise ValueError(f"start must be 1 … 65535, not {self.start!r}")

    @classmethod
    def coerce(cls, value) -> Numbering | None:
        if value is None or isinstance(value, Numbering):
            return value
        if isinstance(value, int) and not isinstance(value, bool):
            return cls(level=value)
        raise TypeError(f"numbering must be Numbering, a level or None, not {value!r}")

    def definition(self) -> tuple:
        return self.formats, self.styles, self.start


class ListMarker(NamedTuple):
    """What Hancom draws before a paragraph: ``kind`` is "bullet", "number" or "outline",
    ``text`` the bullet character or the counted number ("1.", "가."), ``level`` 0-based."""

    kind: str
    text: str
    level: int


class Heading(NamedTuple):
    kind: str  # one of KINDS
    id: int  # 1-based definition id (outline: unused, the section's numbering counts)
    level: int


def check_bullet(char: str | None) -> str | None:
    if char is None:
        return None
    if not isinstance(char, str) or len(char) != 1:
        raise ValueError(f"a bullet is one character, not {char!r}")
    return check_text(char, "bullet")


def split_list_keywords(fmt: dict) -> tuple[dict, str | None, Numbering | None, bool]:
    """Pop ``bullet=`` / ``numbering=`` from paragraph keywords."""
    has = "bullet" in fmt or "numbering" in fmt
    bullet = check_bullet(fmt.pop("bullet", None))
    numbering = Numbering.coerce(fmt.pop("numbering", None))
    if bullet is not None and numbering is not None:
        raise ValueError("a paragraph has a bullet or a number, not both")
    return fmt, bullet, numbering, has


# -- number styles --------------------------------------------------------------

_HANGUL = "가나다라마바사아자차카타파하"
_JAMO = "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ"
_PHONETIC = "일이삼사오육칠팔구"
_IDEOGRAPH = "一二三四五六七八九"
_ROMAN = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
          (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))  # fmt: skip


def _roman(n: int) -> str:
    out = []
    for value, sym in _ROMAN:
        while n >= value:
            out.append(sym)
            n -= value
    return "".join(out)


def _cycle(n: int, alphabet: str) -> str:
    return alphabet[(n - 1) % len(alphabet)]


def _tens(n: int, digits: str, ten: str) -> str:
    """Korean/Chinese reading of 1 … 99 (일, 십일, 이십 …)."""
    if n <= 0 or n >= 100:
        return str(n)
    t, u = divmod(n, 10)
    head = "" if t == 0 else (ten if t == 1 else digits[t - 1] + ten)
    return head + (digits[u - 1] if u else "")


def format_number(n: int, style: str) -> str:
    """``n`` in a Hancom number style. Values past a style's range (e.g. ① beyond 20)
    fall back to digits; alphabetic styles cycle (가 … 하, 가 …)."""
    if n <= 0:
        return str(n)
    if style == "digit":
        return str(n)
    if style == "circled_digit":
        return chr(0x2460 + n - 1) if n <= 20 else str(n)
    if style == "roman_capital":
        return _roman(n)
    if style == "roman_small":
        return _roman(n).lower()
    if style in ("latin_capital", "latin_small"):
        s = _cycle(n, "ABCDEFGHIJKLMNOPQRSTUVWXYZ") * ((n - 1) // 26 + 1)
        return s if style == "latin_capital" else s.lower()
    if style == "circled_latin_capital":
        return chr(0x24B6 + n - 1) if n <= 26 else str(n)
    if style == "circled_latin_small":
        return chr(0x24D0 + n - 1) if n <= 26 else str(n)
    if style == "hangul_syllable":
        return _cycle(n, _HANGUL)
    if style == "circled_hangul_syllable":
        return chr(0x326E + (n - 1) % 14)
    if style == "hangul_jamo":
        return _cycle(n, _JAMO)
    if style == "circled_hangul_jamo":
        return chr(0x3260 + (n - 1) % 14)
    if style == "hangul_phonetic":
        return _tens(n, _PHONETIC, "십")
    if style == "ideograph":
        return _tens(n, _IDEOGRAPH, "十")
    if style == "circled_ideograph":
        return chr(0x3280 + n - 1) if n <= 10 else str(n)
    return str(n)


_PLACEHOLDER = re.compile(r"\^([1-9N])")


def render(fmt: str, counters: list[int], styles: tuple[str, ...], level: int = 0) -> str:
    """Fill a level format such as ``"^1.^2."`` with the current counters (``^N``: the
    paragraph's own level)."""

    def one(m: re.Match) -> str:
        k = level if m.group(1) == "N" else int(m.group(1)) - 1
        n = counters[k] if k < len(counters) else 1
        return format_number(n, styles[k] if k < len(styles) else "digit")

    return _PLACEHOLDER.sub(one, fmt)


def compute_markers(
    paras: Iterable[tuple[object, Heading | None, int]],
    numbering: callable,
    bullet: callable,
) -> dict[object, ListMarker]:
    """Markers of paragraphs given in reading order as (key, heading, outline numbering id).

    Each numbering definition counts on its own through the document: a paragraph at level
    L counts L up and restarts the deeper levels; paragraphs without a head leave the
    counters alone. ``numbering(id)`` returns (formats, styles, starts) or None,
    ``bullet(id)`` the bullet character or None.
    """
    counters: dict[int, list[int]] = {}
    out: dict[object, ListMarker] = {}
    for key, head, outline_id in paras:
        if head is None or head.kind == "none":
            continue
        if head.kind == "bullet":
            char = bullet(head.id)
            if char is not None:
                out[key] = ListMarker("bullet", char, head.level)
            continue
        nid = outline_id if head.kind == "outline" else head.id
        d = numbering(nid)
        if d is None:
            continue
        formats, styles, starts = d
        level = min(head.level, len(formats) - 1)
        c = counters.setdefault(nid, [s - 1 for s in starts])
        c[level] += 1
        for k in range(level + 1, len(c)):
            c[k] = starts[k] - 1
        for k in range(level):  # an unopened outer level shows its start
            c[k] = max(c[k], starts[k])
        out[key] = ListMarker(head.kind, render(formats[level], c, styles, level), head.level)
    return out


class ListParagraphMixin:
    """``bullet``, ``numbering`` and ``list_marker`` on top of the backend's
    ``_heading()`` / ``_set_heading(kind, id, level)`` and the document's definitions."""

    def _heading(self) -> Heading | None:
        raise NotImplementedError

    def _set_heading(self, kind: str, id_: int, level: int) -> None:
        raise NotImplementedError

    @property
    def bullet(self) -> str | None:
        """The bullet character (글머리표) drawn before the paragraph, or None."""
        h = self._heading()
        return self.doc._bullet_char(h.id) if h is not None and h.kind == "bullet" else None

    @bullet.setter
    def bullet(self, char: str | None) -> None:
        char = check_bullet(char)
        if char is None:
            h = self._heading()
            if h is not None and h.kind == "bullet":
                self._set_heading("none", 0, 0)
            return
        self._set_heading("bullet", self.doc._intern_bullet(char), 0)

    @property
    def numbering(self) -> Numbering | None:
        """The paragraph number (문단 번호) definition and level, or None."""
        h = self._heading()
        if h is None or h.kind != "number":
            return None
        d = self.doc._numbering_def(h.id)
        if d is None or len(d[0]) < LEVELS:
            return None
        formats, styles, starts = (tuple(x[:LEVELS]) for x in d)
        try:
            return Numbering(min(h.level, LEVELS - 1), formats, styles, starts[0])
        except ValueError:  # e.g. a start Hancom stores past 65535 (list_start_65536)
            return None

    @numbering.setter
    def numbering(self, value) -> None:
        n = Numbering.coerce(value)
        if n is None:
            h = self._heading()
            if h is not None and h.kind == "number":
                self._set_heading("none", 0, 0)
            return
        self._set_heading("number", self.doc._intern_numbering(n), n.level)

    @property
    def list_marker(self) -> ListMarker | None:
        """What Hancom draws before the paragraph (bullet, "1.", "가." …), or None. Numbers
        are counted over the whole document, so this walks it."""
        if self._heading() is None:
            return None
        return self.doc.list_markers().get(self._list_key)

    def _apply_list(self, bullet: str | None, numbering: Numbering | None) -> None:
        if bullet is not None:
            self.bullet = bullet
        elif numbering is not None:
            self.numbering = numbering
        else:
            h = self._heading()
            if h is not None and h.kind in ("bullet", "number"):
                self._set_heading("none", 0, 0)


class ListDocumentMixin:
    def list_markers(self) -> dict:
        """Markers of every paragraph with a head, keyed by the paragraph's record/element."""

        def rows():
            for s in self.sections:
                outline = s._outline_id
                for p in s.paragraphs:
                    for q in (p, *p.iter_nested()):
                        yield q._list_key, q._heading(), outline

        return compute_markers(rows(), self._numbering_def, self._bullet_char)

    def _numbering_ids_for_outline(self) -> set[int]:
        return {s._outline_id for s in self.sections}

    def _matching_numbering(self, n: Numbering, count: int) -> int | None:
        """1-based id of an existing (non-outline) numbering equal to ``n``."""
        skip = self._numbering_ids_for_outline()
        for i in range(1, count + 1):
            d = self._numbering_def(i)
            if i in skip or d is None or len(d[0]) < LEVELS:
                continue
            formats, styles, starts = d
            if (
                tuple(formats[:LEVELS]) == n.formats
                and tuple(styles[:LEVELS]) == n.styles
                and starts[0] == n.start
                and all(s == 1 for s in starts[1:LEVELS])
            ):
                return i
        return None
