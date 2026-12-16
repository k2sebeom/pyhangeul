"""Object placement (개체 배치): how a table, picture or shape sits on the page.

An object is either *treated as a character* (글자처럼 취급: it sits in its line and moves
with the text) or placed on its own: relative to the paper, the page, the column or its
paragraph, with an alignment and offsets, and a way for the text to flow around it.

Both formats store the same fields (hwp2hwpx pairs: 610 of 612 fields agree):

* HWP 5 — the common object attributes at the start of the object's ``CTRL_HEADER``:
  attribute UINT32 (bit 0 treat as char, 2 affects line spacing, 3-4 vertical base,
  5-7 vertical alignment, 8-9 horizontal base, 10-12 horizontal alignment, 13 flow with
  text, 14 allow overlap, 15-17 width base, 18-19 height base, 20 protect size,
  21-23 text wrap, 24-25 text side), vertical/horizontal offset INT32, …, outer margins
  4 × UINT16 at offset 28 (hwplib ``GsoHeaderProperty``).
* HWPX — ``@textWrap``/``@textFlow`` on the object, ``hp:pos`` (``treatAsChar``,
  ``vertRelTo``, ``horzRelTo``, ``vertAlign``, ``horzAlign``, offsets, ``flowWithText``,
  ``allowOverlap``) and ``hp:outMargin``. Negative offsets are written as unsigned 32-bit
  numbers, as Hancom does (52 in the corpus).
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

from .borders import Margins

WRAPS = ("square", "top_and_bottom", "behind_text", "in_front_of_text")
TEXT_FLOWS = ("both_sides", "left_only", "right_only", "largest_only")
VERT_RELS = ("paper", "page", "para")
HORZ_RELS = ("paper", "page", "column", "para")
ALIGNS = ("top", "center", "bottom", "inside", "outside")  # vertical names
HORZ_ALIGNS = ("left", "center", "right", "inside", "outside")

# Accepted spellings of the wraps (Hancom's Korean names too).
_WRAP_ALIASES = {
    "어울림": "square",
    "자리 차지": "top_and_bottom",
    "자리차지": "top_and_bottom",
    "글 뒤로": "behind_text",
    "글 앞으로": "in_front_of_text",
    "behind": "behind_text",
    "in_front": "in_front_of_text",
    "front": "in_front_of_text",
}


def _choice(name: str, value, allowed: tuple[str, ...]) -> str:
    v = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    if v not in allowed:
        raise ValueError(f"{name} must be one of {', '.join(allowed)}, not {value!r}")
    return v


@dataclass(frozen=True)
class Placement:
    """Where an object sits and how text flows around it. Lengths are HWPUNIT.

    ``treat_as_char=True`` (글자처럼 취급) puts the object in its line; the other fields then
    don't move it. Otherwise ``vert_rel``/``horz_rel`` (``"paper"``, ``"page"``, ``"para"``;
    horizontally also ``"column"``) is what ``vert_align``/``horz_align`` and the offsets
    are measured from. ``wrap`` is ``"top_and_bottom"`` (자리 차지: text above and below),
    ``"square"`` (어울림: text beside it, on ``text_flow`` sides), ``"behind_text"`` or
    ``"in_front_of_text"``. ``margins`` is the outer margin (바깥 여백); None keeps the
    object's own. ``flow_with_text`` keeps an object placed by its paragraph inside the
    body; ``allow_overlap`` lets it overlap other objects.
    """

    treat_as_char: bool = False
    wrap: str = "top_and_bottom"
    vert_rel: str = "para"
    horz_rel: str = "column"
    vert_align: str = "top"
    horz_align: str = "left"
    vert_offset: int = 0
    horz_offset: int = 0
    text_flow: str = "both_sides"
    flow_with_text: bool = True
    allow_overlap: bool = False
    margins: Margins | None = None

    def __post_init__(self):
        wrap = _WRAP_ALIASES.get(str(self.wrap).strip(), self.wrap)
        set_ = object.__setattr__
        set_(self, "wrap", _choice("wrap", wrap, WRAPS))
        set_(self, "text_flow", _choice("text_flow", self.text_flow, TEXT_FLOWS))
        set_(self, "vert_rel", _choice("vert_rel", self.vert_rel, VERT_RELS))
        set_(self, "horz_rel", _choice("horz_rel", self.horz_rel, HORZ_RELS))
        set_(self, "vert_align", _choice("vert_align", self.vert_align, ALIGNS))
        set_(self, "horz_align", _choice("horz_align", self.horz_align, HORZ_ALIGNS))
        for name in ("vert_offset", "horz_offset"):
            v = int(getattr(self, name))
            if not -(2**31) <= v < 2**31:
                raise ValueError(f"{name} out of range: {v}")
            set_(self, name, v)
        set_(self, "treat_as_char", bool(self.treat_as_char))
        set_(self, "flow_with_text", bool(self.flow_with_text))
        set_(self, "allow_overlap", bool(self.allow_overlap))
        m = self.margins
        if m is not None:
            if isinstance(m, (int, float)):
                m = Margins(int(m), int(m), int(m), int(m))
            elif isinstance(m, (tuple, list)):
                m = Margins(*(int(x) for x in m))
            if any(not 0 <= v <= 0xFFFF for v in (m.left, m.right, m.top, m.bottom)):
                raise ValueError(f"outer margins must be 0…65535 HWPUNIT, not {m!r}")
            set_(self, "margins", m)

    @classmethod
    def inline(cls) -> Placement:
        """Treated as a character (how pyhangeul creates tables and pictures by default)."""
        return cls(treat_as_char=True)

    @classmethod
    def coerce(cls, value) -> Placement:
        """Placement, a dict of its fields, or a wrap name (``"square"``)."""
        if isinstance(value, cls):
            return value
        if isinstance(value, dict):
            return cls(**value)
        if isinstance(value, str):
            return cls(wrap=value)
        raise TypeError(f"placement must be a Placement, a dict or a wrap name, not {value!r}")

    def merged(self, current: Placement) -> Placement:
        """This placement with ``margins=None`` filled in from ``current``."""
        return self if self.margins is not None else replace(self, margins=current.margins)

    @property
    def pushes_text(self) -> bool:
        """Takes room in the paragraph flow (자리 차지 placed by its paragraph)."""
        return not self.treat_as_char and self.wrap == "top_and_bottom" and self.vert_rel == "para"


PLACEMENT_FIELDS = tuple(f.name for f in fields(Placement))


# -- HWP 5 common object attributes ---------------------------------------------------------


def _bits(v: int, lo: int, hi: int) -> int:
    return (v >> lo) & ((1 << (hi - lo + 1)) - 1)


def _put(v: int, lo: int, hi: int, x: int) -> int:
    mask = ((1 << (hi - lo + 1)) - 1) << lo
    return (v & ~mask) | ((x << lo) & mask)


def _pick(names: tuple[str, ...], i: int, default: str) -> str:
    return names[i] if i < len(names) else default


def from_hwp5(attr: int, vert_offset: int, horz_offset: int, margins: tuple) -> Placement:
    return Placement(
        treat_as_char=bool(attr & 1),
        wrap=_pick(WRAPS, _bits(attr, 21, 23), "top_and_bottom"),
        vert_rel=_pick(VERT_RELS, _bits(attr, 3, 4), "para"),
        horz_rel=_pick(HORZ_RELS, _bits(attr, 8, 9), "column"),
        vert_align=_pick(ALIGNS, _bits(attr, 5, 7), "top"),
        horz_align=_pick(HORZ_ALIGNS, _bits(attr, 10, 12), "left"),
        vert_offset=vert_offset,
        horz_offset=horz_offset,
        text_flow=TEXT_FLOWS[_bits(attr, 24, 25)],
        flow_with_text=bool(attr & (1 << 13)),
        allow_overlap=bool(attr & (1 << 14)),
        margins=Margins(*margins),
    )


def to_hwp5_attr(p: Placement, attr: int) -> int:
    """``attr`` with the placement bits of ``p`` (sizes, numbering, caption bits kept)."""
    attr = _put(attr, 0, 0, int(p.treat_as_char))
    attr = _put(attr, 3, 4, VERT_RELS.index(p.vert_rel))
    attr = _put(attr, 5, 7, ALIGNS.index(p.vert_align))
    attr = _put(attr, 8, 9, HORZ_RELS.index(p.horz_rel))
    attr = _put(attr, 10, 12, HORZ_ALIGNS.index(p.horz_align))
    attr = _put(attr, 13, 13, int(p.flow_with_text))
    attr = _put(attr, 14, 14, int(p.allow_overlap))
    attr = _put(attr, 21, 23, WRAPS.index(p.wrap))
    return _put(attr, 24, 25, TEXT_FLOWS.index(p.text_flow))


def hwp5_attr_problems(attr: int) -> list[str]:
    """Placement bits outside their enumerations (validator)."""
    out = []
    for name, lo, hi, n in (
        ("vertical base", 3, 4, len(VERT_RELS)),
        ("vertical alignment", 5, 7, len(ALIGNS)),
        ("horizontal alignment", 10, 12, len(HORZ_ALIGNS)),
        ("text wrap", 21, 23, len(WRAPS)),
    ):
        if _bits(attr, lo, hi) >= n:
            out.append(f"{name} code {_bits(attr, lo, hi)}")
    return out


# -- HWPX -----------------------------------------------------------------------------------


def _upper(v: str) -> str:
    return v.upper()


def signed32(text: str | None) -> int:
    v = int(text or 0)
    return v - 2**32 if v >= 2**31 else v


def from_hwpx(obj_attrs: dict, pos: dict, out_margin: dict | None) -> Placement:
    def low(d: dict, key: str, default: str, allowed: tuple[str, ...]) -> str:
        v = str(d.get(key, default)).lower()
        return v if v in allowed else default

    m = out_margin or {}
    wrap = str(obj_attrs.get("textWrap", "")).upper()
    return Placement(
        treat_as_char=pos.get("treatAsChar", "1") == "1",
        # TIGHT and THROUGH (OWPML) wrap text round the object like SQUARE (#54)
        wrap="square"
        if wrap in _HWPX_SQUARE_LIKE
        else low(obj_attrs, "textWrap", "top_and_bottom", WRAPS),
        vert_rel=low(pos, "vertRelTo", "para", VERT_RELS),
        horz_rel=low(pos, "horzRelTo", "column", HORZ_RELS),
        vert_align=low(pos, "vertAlign", "top", ALIGNS),
        horz_align=low(pos, "horzAlign", "left", HORZ_ALIGNS),
        vert_offset=signed32(pos.get("vertOffset")),
        horz_offset=signed32(pos.get("horzOffset")),
        text_flow=low(obj_attrs, "textFlow", "both_sides", TEXT_FLOWS),
        flow_with_text=pos.get("flowWithText", "1") == "1",
        allow_overlap=pos.get("allowOverlap", "0") == "1",
        margins=Margins(*(int(m.get(k, 0)) for k in ("left", "right", "top", "bottom"))),
    )


def hwpx_object_attrs(p: Placement) -> dict[str, str]:
    return {"textWrap": _upper(p.wrap), "textFlow": _upper(p.text_flow)}


def hwpx_pos_attrs(p: Placement) -> dict[str, str]:
    return {
        "treatAsChar": "1" if p.treat_as_char else "0",
        "flowWithText": "1" if p.flow_with_text else "0",
        "allowOverlap": "1" if p.allow_overlap else "0",
        "vertRelTo": _upper(p.vert_rel),
        "horzRelTo": _upper(p.horz_rel),
        "vertAlign": _upper(p.vert_align),
        "horzAlign": _upper(p.horz_align),
        "vertOffset": str(p.vert_offset & 0xFFFFFFFF),
        "horzOffset": str(p.horz_offset & 0xFFFFFFFF),
    }


HWPX_POS_VALUES = {
    "vertRelTo": {v.upper() for v in VERT_RELS},
    "horzRelTo": {v.upper() for v in HORZ_RELS},
    "vertAlign": {v.upper() for v in ALIGNS},
    "horzAlign": {v.upper() for v in HORZ_ALIGNS},
}
_HWPX_SQUARE_LIKE = {"TIGHT", "THROUGH"}  # 어울림 variants HWP 5 bits do not have
HWPX_OBJECT_VALUES = {
    "textWrap": {v.upper() for v in WRAPS} | _HWPX_SQUARE_LIKE,
    "textFlow": {v.upper() for v in TEXT_FLOWS},
}
