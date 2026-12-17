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
        """Underline, its name in any case ('bottom', 'center', 'top', 'none'), or a bool
        (True: underline below the text)."""
        if isinstance(value, bool):
            return cls.BOTTOM if value else cls.NONE
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).upper())
        except ValueError:
            raise ValueError(
                f"underline must be True/False or 'bottom', 'center', 'top', 'none', not {value!r}"
            ) from None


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


def color_from_hwpx(value: str | None) -> str | None:
    """HWPX colour attribute (``#RRGGBB``) → ``"#RRGGBB"``; ``none``, a missing value and a
    colour with an alpha byte in front (Hancom writes ``#FF000000``, unpadded ``#A10FCA0``)
    mean 'none', as in ``color_from_colorref``."""
    if not value or not value.startswith("#"):
        return None
    s = value[1:]
    if len(s) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in s):
        return None
    return "#" + s.upper()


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


class Emphasis(Enum):
    """Emphasis mark (강조점) drawn with each character."""

    NONE = "NONE"
    DOT_ABOVE = "DOT_ABOVE"
    RING_ABOVE = "RING_ABOVE"
    TILDE = "TILDE"
    CARON = "CARON"
    SIDE = "SIDE"
    COLON = "COLON"
    GRAVE_ACCENT = "GRAVE_ACCENT"
    ACUTE_ACCENT = "ACUTE_ACCENT"
    CIRCUMFLEX = "CIRCUMFLEX"
    MACRON = "MACRON"
    HOOK_ABOVE = "HOOK_ABOVE"
    DOT_BELOW = "DOT_BELOW"

    @classmethod
    def coerce(cls, value) -> Emphasis:
        """Emphasis, its name in any case, ``"dot"``/``"ring"`` or None (no mark)."""
        if isinstance(value, cls):
            return value
        if value is None or value is False:
            return cls.NONE
        name = str(value).upper()
        name = {"DOT": "DOT_ABOVE", "RING": "RING_ABOVE"}.get(name, name)
        try:
            return cls(name)
        except ValueError:
            raise ValueError(f"unknown emphasis mark {value!r}") from None


# HWP 5 CHAR_SHAPE attr bits 21-24 (hwplib EmphasisSort), in this order.
EMPHASIS_CODES = {e: i for i, e in enumerate(Emphasis)}

LANGS = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")


@dataclass(frozen=True)
class Fonts:
    """Face names per script slot (한글, 영문, 한자, 일어, 외국어, 기호, 사용자)."""

    hangul: str | None = None
    latin: str | None = None
    hanja: str | None = None
    japanese: str | None = None
    other: str | None = None
    symbol: str | None = None
    user: str | None = None

    @classmethod
    def coerce(cls, value) -> Fonts:
        """Fonts, a mapping of slot → face, or one face name for every slot."""
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            return cls(*([value] * len(LANGS)))
        if isinstance(value, dict):
            unknown = set(value) - set(LANGS)
            if unknown:
                raise ValueError(f"unknown font slots {sorted(unknown)}; use {LANGS}")
            return cls(**value)
        raise TypeError(f"fonts must be Fonts, a dict or a face name, not {value!r}")

    def items(self) -> list[tuple[str, str]]:
        """(slot, face) for the slots that name a face."""
        return [(lang, getattr(self, lang)) for lang in LANGS if getattr(self, lang)]


# Ranges HWP 5 can store (CHAR_SHAPE byte arrays); HWPX uses the same. ``size`` (HWPUNIT) is
# what Hancom's 글자 모양 dialog takes: "1.0 ~ 4096.0 pt 사이의 숫자를 입력하세요."
CHAR_RANGES = {
    "size": (100, 409600),
    "spacing": (-50, 50),
    "ratio": (50, 200),
    "relative_size": (10, 250),
    "offset": (-100, 100),
}


@dataclass(frozen=True)
class CharFormat:
    """Character formatting of a run, as a comparable value.

    ``size`` is in HWPUNIT (1 pt = 100). ``font`` is the Hangul face name
    (the face used for the Korean script slot); ``fonts`` names the face of every slot.
    ``spacing`` (자간), ``ratio`` (장평), ``relative_size`` (상대 크기) and ``offset``
    (글자 위치) are percentages; they are stored per script slot, and reading returns the
    Hangul slot's value. ``shade_color`` is the highlight behind the text (None: none).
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
    spacing: int = 0
    ratio: int = 100
    relative_size: int = 100
    offset: int = 0
    shade_color: str | None = None
    emphasis: Emphasis = Emphasis.NONE
    fonts: Fonts = Fonts()

    @property
    def size_pt(self) -> float:
        return self.size / 100


CHAR_FORMAT_FIELDS = tuple(CharFormat.__dataclass_fields__)


def check_char_changes(changes: dict) -> dict:
    """Validate and normalize character format keywords (``set_format``, ``add_run``),
    all of them before anything changes: TypeError for an unknown one, ValueError for a
    value out of range."""
    unknown = set(changes) - set(CHAR_FORMAT_FIELDS)
    if unknown:
        raise TypeError(f"unknown character format fields {sorted(unknown)}")
    return {k: check_char_value(k, v) for k, v in changes.items()}


def check_char_value(key: str, value):
    """Validate one ``set_format`` keyword; returns the normalized value. Numbers out of
    ``CHAR_RANGES`` (``size`` 1–4096 pt, as Hancom's dialog) raise ValueError."""
    if key in CHAR_RANGES:
        lo, hi = CHAR_RANGES[key]
        v = int(value)
        if not lo <= v <= hi:
            raise ValueError(f"{key} must be between {lo} and {hi}, not {value!r}")
        return v
    if key == "shade_color":
        return None if value is None else parse_color(value)
    if key == "emphasis":
        return Emphasis.coerce(value)
    if key == "fonts":
        return Fonts.coerce(value)
    return value


class Align(Enum):
    """Horizontal paragraph alignment."""

    JUSTIFY = "JUSTIFY"
    LEFT = "LEFT"
    RIGHT = "RIGHT"
    CENTER = "CENTER"
    DISTRIBUTE = "DISTRIBUTE"  # 배분 정렬
    DISTRIBUTE_SPACE = "DISTRIBUTE_SPACE"  # 나눔 정렬

    @classmethod
    def coerce(cls, value) -> Align:
        """Align or its name in any case ('center', 'justify' …)."""
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).upper())
        except ValueError:
            names = ", ".join(a.name.lower() for a in cls)
            raise ValueError(f"align must be one of {names}, not {value!r}") from None


# HWP 5 PARA_SHAPE alignment codes (hwplib Alignment).
ALIGN_CODES = {
    Align.JUSTIFY: 0,
    Align.LEFT: 1,
    Align.RIGHT: 2,
    Align.CENTER: 3,
    Align.DISTRIBUTE: 4,
    Align.DISTRIBUTE_SPACE: 5,
}


@dataclass(frozen=True)
class LineSpacing:
    """Line spacing: ``percent`` of the font size, or a length in HWPUNIT that is the whole
    line (``fixed``), the gap between lines (``between_lines``) or a minimum (``at_least``)."""

    kind: str = "percent"
    value: int = 160

    KINDS = ("percent", "fixed", "between_lines", "at_least")

    def __post_init__(self):
        if self.kind not in self.KINDS:
            raise ValueError(f"line spacing kind must be one of {self.KINDS}, not {self.kind!r}")

    @classmethod
    def percent(cls, value: int) -> LineSpacing:
        return cls("percent", int(value))

    @classmethod
    def fixed(cls, value: int) -> LineSpacing:
        return cls("fixed", int(value))

    @classmethod
    def between_lines(cls, value: int) -> LineSpacing:
        return cls("between_lines", int(value))

    @classmethod
    def at_least(cls, value: int) -> LineSpacing:
        return cls("at_least", int(value))

    @classmethod
    def coerce(cls, value) -> LineSpacing:
        """LineSpacing, or a number meaning a percentage."""
        if isinstance(value, cls):
            return value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"line_spacing must be a percentage or LineSpacing, not {value!r}")
        return cls.percent(round(value))

    def gap(self, line_height: int) -> int:
        """Space below a line of ``line_height`` (what the HWP 5 line cache stores)."""
        if self.kind == "percent":
            return round(line_height * (self.value - 100) / 100)
        if self.kind == "fixed":
            return self.value - line_height
        if self.kind == "between_lines":
            return self.value
        return max(self.value - line_height, 0)


# HWP 5 line spacing codes (hwplib LineSpaceSort) and HWPX type names, by kind.
LINE_SPACING_CODES = {"percent": 0, "fixed": 1, "between_lines": 2, "at_least": 3}
LINE_SPACING_TYPES = {
    "percent": "PERCENT",
    "fixed": "FIXED",
    "between_lines": "BETWEEN_LINES",
    "at_least": "AT_LEAST",
}

WORD_BREAKS = ("word", "char")  # Korean line breaking: 어절 / 글자
LATIN_BREAKS = ("word", "hyphen", "char")


@dataclass(frozen=True)
class ParaFormat:
    """Paragraph formatting, as a comparable value. Lengths are HWPUNIT (1 pt = 100).

    ``indent`` > 0 indents the first line (들여쓰기); < 0 is a hanging indent (내어쓰기).
    ``word_break`` is how Korean text breaks across lines: ``"word"`` (어절) or ``"char"``
    (글자); ``latin_break`` is the same for Latin text (``"word"``, ``"hyphen"``, ``"char"``).
    """

    align: Align = Align.JUSTIFY
    left: int = 0
    right: int = 0
    indent: int = 0
    space_before: int = 0
    space_after: int = 0
    line_spacing: LineSpacing = LineSpacing()
    word_break: str = "char"
    latin_break: str = "word"
    keep_with_next: bool = False
    keep_lines: bool = False
    widow_orphan: bool = False
    page_break_before: bool = False


PARA_FORMAT_FIELDS = tuple(ParaFormat.__dataclass_fields__)


# Line spacing in percent: what Hancom's 문단 모양 dialog takes ("0 ~ 500 % 사이의 숫자를
# 입력하세요."). The other kinds are lengths; HWP 5 stores them doubled in an INT32.
LINE_SPACING_PERCENT = (0, 500)
_MAX_LENGTH = (1 << 31) // 2 - 1  # a doubled HWP 5 PARA_SHAPE length still fits an INT32


@dataclass(frozen=True)
class ParaRoom:
    """What paragraph lengths may be, from the page: Hancom's 문단 모양 dialog keeps the
    left and right margins and the indent within the body width (A4 with 30 mm margins:
    −415 ~ 415 pt, indent 0 ~ 400.2 pt) and the space before and after within the paper
    height (0 ~ 841.8 pt). pyhangeul allows the widest body and tallest paper of the
    document, without Hancom's few points less."""

    body_width: int
    paper_height: int


def check_para_changes(changes: dict, room: ParaRoom | None = None) -> dict:
    """Validate and normalize ``set_para_format`` keyword arguments, all of them before
    anything changes. ValueError for a value Hancom does not take: line spacing in percent
    outside 0–500, a negative line spacing length or space before/after, and (with
    ``room``) margins and indent wider than the body, spaces taller than the paper."""
    out = {}
    for key, value in changes.items():
        if key not in PARA_FORMAT_FIELDS:
            raise TypeError(f"unknown paragraph format field {key!r}")
        if key == "align":
            value = Align.coerce(value)
        elif key == "line_spacing":
            value = LineSpacing.coerce(value)
            lo, hi = LINE_SPACING_PERCENT if value.kind == "percent" else (0, _MAX_LENGTH)
            if not lo <= value.value <= hi:
                unit = "%" if value.kind == "percent" else "HWPUNIT"
                raise ValueError(
                    f"{value.kind} line spacing must be between {lo} and {hi} {unit}, "
                    f"not {value.value}"
                )
        elif key == "word_break" and value not in WORD_BREAKS:
            raise ValueError(f"word_break must be one of {WORD_BREAKS}, not {value!r}")
        elif key == "latin_break" and value not in LATIN_BREAKS:
            raise ValueError(f"latin_break must be one of {LATIN_BREAKS}, not {value!r}")
        elif key in ("left", "right", "indent", "space_before", "space_after"):
            value = int(value)
            spacing = key.startswith("space_")
            hi = _MAX_LENGTH
            if room is not None:
                hi = room.paper_height if spacing else room.body_width
            lo = 0 if spacing else -hi
            if not lo <= value <= hi:
                raise ValueError(f"{key} must be between {lo} and {hi} HWPUNIT, not {value}")
        elif key in ("keep_with_next", "keep_lines", "widow_orphan", "page_break_before"):
            value = bool(value)
        out[key] = value
    return out


def split_format(fmt: dict) -> tuple[dict, dict]:
    """Split ``add_paragraph`` keywords into (character format, paragraph format)."""
    para = {k: v for k, v in fmt.items() if k in PARA_FORMAT_FIELDS}
    return {k: v for k, v in fmt.items() if k not in para}, para


def add_para_props(cls):
    """Give a paragraph class one property per ParaFormat field (``p.align = "center"``)."""
    for name in PARA_FORMAT_FIELDS:

        def getter(self, _n=name):
            return getattr(self.para_format, _n)

        def setter(self, value, _n=name):
            self.set_para_format(**{_n: value})

        setattr(cls, name, property(getter, setter, doc=f"Paragraph format field {name!r}."))
    return cls
