"""Page setup shared by both backends: paper size, orientation, margins, page numbers.

HWP 5 keeps these in the section's PAGE_DEF record and the ``pgnp`` control, HWPX in
``hp:secPr/hp:pagePr`` and ``hp:ctrl/hp:pageNum``. Sizes are HWPUNIT (``mm(20)``).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import NamedTuple

from .model import ParaRoom


class PageSize(NamedTuple):
    """Paper size, portrait (as both formats store it; ``landscape`` turns the page)."""

    width: int
    height: int


# Hancom's paper sizes (용지 종류), HWPUNIT; B4/B5 are JIS (257×364, 182×257 mm).
A3 = PageSize(84188, 119055)
A4 = PageSize(59528, 84188)
A5 = PageSize(41952, 59528)
B4 = PageSize(72852, 103180)
B5 = PageSize(51591, 72852)
LETTER = PageSize(61200, 79200)
LEGAL = PageSize(61200, 100800)
PAPER_SIZES = {"A3": A3, "A4": A4, "A5": A5, "B4": B4, "B5": B5, "LETTER": LETTER, "LEGAL": LEGAL}


def coerce_page_size(value) -> PageSize:
    if isinstance(value, str):
        try:
            return PAPER_SIZES[value.upper()]
        except KeyError:
            raise ValueError(f"unknown paper {value!r}; use one of {list(PAPER_SIZES)}") from None
    w, h = (int(v) for v in value)
    if w <= 0 or h <= 0:
        raise ValueError(f"paper size must be positive, not {value!r}")
    return PageSize(w, h)


@dataclass(frozen=True)
class PageMargins:
    """Page margins (쪽 여백), HWPUNIT. Defaults: Hancom's new-document values. ``header``
    and ``footer`` may be negative (Hancom saves -4000 as 4294963296, the unsigned form)."""

    left: int = 8504
    right: int = 8504
    top: int = 5668
    bottom: int = 4252
    header: int = 4252
    footer: int = 4252
    gutter: int = 0

    def __post_init__(self):
        for k in ("left", "right", "top", "bottom", "header", "footer", "gutter"):
            v = int(getattr(self, k))
            if v >= 1 << 31:  # read from a file as unsigned
                v -= 1 << 32
            if v < 0 and k not in ("header", "footer"):
                raise ValueError(f"margin {k} must not be negative, not {v}")
            object.__setattr__(self, k, v)

    def replace(self, **kw) -> PageMargins:
        return replace(self, **kw)


# Page number position (HWP 5 pgnp attr bits 8-11 = index; HWPX pos = upper name).
PAGE_NUMBER_POSITIONS = (
    "none", "top-left", "top-center", "top-right", "bottom-left", "bottom-center",
    "bottom-right", "outside-top", "outside-bottom", "inside-top", "inside-bottom",
)  # fmt: skip
# Number format (HWP 5 pgnp attr bits 0-7 = index; HWPX formatType = NumberType1 name).
PAGE_NUMBER_FORMATS = (
    "digit", "circled_digit", "roman_capital", "roman_small", "latin_capital", "latin_small",
    "circled_latin_capital", "circled_latin_small", "hangul_syllable",
    "circled_hangul_syllable", "hangul_jamo", "circled_hangul_jamo", "hangul_phonetic",
    "ideograph", "circled_ideograph",
)  # fmt: skip


def hwpx_position(pos: str) -> str:
    """'bottom-center' → 'BOTTOM_CENTER' (hwpxlib PageNumPosition)."""
    return pos.upper().replace("-", "_")


def from_hwpx_format(name: str | None) -> str:
    """HWPX formatType → our name. hwpxlib writes CIRCLED_LATIN_CAPTION; Hancom writes
    CIRCLED_LATIN_CAPITAL (corpus)."""
    name = (name or "DIGIT").upper().replace("CAPTION", "CAPITAL")
    return name.lower() if name.lower() in PAGE_NUMBER_FORMATS else "digit"


@dataclass(frozen=True)
class PageNumber:
    """쪽 번호 매기기: where and how the page number is printed. ``side_char`` is drawn on
    both sides ("-" gives "- 1 -"); "" for none."""

    pos: str = "bottom-center"
    format: str = "digit"
    side_char: str = "-"

    def __post_init__(self):
        pos = str(self.pos).lower().replace("_", "-")
        if pos not in PAGE_NUMBER_POSITIONS:
            raise ValueError(
                f"page number pos must be one of {PAGE_NUMBER_POSITIONS}, not {self.pos!r}"
            )
        fmt = str(self.format).lower()
        if fmt not in PAGE_NUMBER_FORMATS:
            raise ValueError(
                f"page number format must be one of {PAGE_NUMBER_FORMATS}, not {self.format!r}"
            )
        if len(self.side_char) > 1:
            raise ValueError(f"side_char is one character or '', not {self.side_char!r}")
        object.__setattr__(self, "pos", pos)
        object.__setattr__(self, "format", fmt)


class PageSetupMixin:
    """``section.page_size``, ``landscape``, ``margins``. Backends supply ``_page()`` →
    (PageSize, landscape, PageMargins) and ``_set_page(size, landscape, margins)``."""

    def _page(self) -> tuple[PageSize, bool, PageMargins]: ...
    def _set_page(self, size: PageSize, landscape: bool, margins: PageMargins) -> None: ...

    @property
    def page_size(self) -> PageSize:
        """Paper size, portrait (width < height for every standard paper)."""
        return self._page()[0]

    @page_size.setter
    def page_size(self, value) -> None:
        _, landscape, margins = self._page()
        self._set_page(coerce_page_size(value), landscape, margins)

    @property
    def landscape(self) -> bool:
        return self._page()[1]

    @landscape.setter
    def landscape(self, value: bool) -> None:
        size, _, margins = self._page()
        self._set_page(size, bool(value), margins)

    @property
    def margins(self) -> PageMargins:
        """Page margins; left/right/top/bottom are those of the page as printed (turned)."""
        return self._page()[2]

    @margins.setter
    def margins(self, value: PageMargins) -> None:
        if not isinstance(value, PageMargins):
            raise TypeError(f"margins must be PageMargins, not {value!r}")
        size, landscape, _ = self._page()
        self._set_page(size, landscape, value)

    def set_page(self, *, size=None, landscape=None, margins=None, **margin_kw) -> None:
        """Change several settings at once: ``set_page(size="A4", left=mm(20), right=mm(20))``."""
        cur_size, cur_land, cur_margins = self._page()
        size = cur_size if size is None else coerce_page_size(size)
        landscape = cur_land if landscape is None else bool(landscape)
        margins = cur_margins if margins is None else margins
        if margin_kw:
            margins = replace(margins, **margin_kw)
        self._set_page(size, landscape, margins)


def para_room(doc) -> ParaRoom | None:
    """The widest body and the tallest paper of ``doc``'s sections: how far paragraph
    margins, indents and spaces may go (see ``ParaRoom``); None without a page setup."""
    widths, heights = [], []
    for section in doc.sections:
        try:
            size, landscape, m = section._page()
        except ValueError:  # negative page margins in the file
            continue
        w, h = (size.height, size.width) if landscape else size
        widths.append(w - m.left - m.right - m.gutter)
        heights.append(h)
    if not widths:
        return None
    return ParaRoom(max(max(widths), 0), max(heights))


def check_page(size: PageSize, landscape: bool, m: PageMargins) -> None:
    """The body must keep some room (Hancom refuses margins that eat the page)."""
    w, h = (size.height, size.width) if landscape else size
    if m.left + m.right + m.gutter >= w or m.top + m.bottom + m.header + m.footer >= h:
        raise ValueError(f"margins {m} leave no room on a {w}x{h} page")


# what a 새 번호로 시작 (new number) restarts, by HWP 5 number; HWPX ``numType``
NUMBER_KINDS = ("PAGE", "FOOTNOTE", "ENDNOTE", "PICTURE", "TABLE", "EQUATION", "TOTAL_PAGE")


@dataclass(frozen=True)
class NewNumber:
    """새 번호로 시작 in a paragraph: from its page on, ``kind`` (``"PAGE"``,
    ``"FOOTNOTE"`` …, HWPX ``numType``) counts from ``start`` (HWP 5 'nwno': ctrl id,
    attribute UINT32 with the kind in bits 0-3, number UINT16; HWPX ``hp:newNum``)."""

    kind: str
    start: int


@dataclass(frozen=True)
class PageHiding:
    """감추기 in a paragraph: what its page does not show (HWP 5 'pghd': ctrl id,
    attribute UINT32, bits 0-5 in this order; HWPX ``hp:pageHiding`` ``hideHeader`` …)."""

    header: bool = False
    footer: bool = False
    master_page: bool = False
    border: bool = False
    fill: bool = False
    page_number: bool = False

    @classmethod
    def from_bits(cls, bits: int) -> PageHiding:
        return cls(*(bool(bits >> i & 1) for i in range(6)))
