"""Cell borders and fills (테두리/배경), shared by the HWP 5 and HWPX backends.

Both formats store them in a shared list (HWP 5 ``BORDER_FILL``, HWPX ``hh:borderFill``) that
cells refer to by a 1-based id. Line types and widths are Hancom's enumerations; HWP 5 codes
are the index into ``LINE_TYPES`` / ``LINE_WIDTHS_MM`` (hwp2hwpx: codes 2 and 3 are DOT and
DASH, the reverse of hwplib's names).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .model import color_from_colorref, colorref_from_color, parse_color
from .units import mm

LINE_TYPES = (
    "none", "solid", "dot", "dash", "dash_dot", "dash_dot_dot", "long_dash", "circle",
    "double", "thin_thick", "thick_thin", "thin_thick_thin",
)  # fmt: skip
# HWPX LineType2 names, same order.
_HWPX_TYPES = (
    "NONE", "SOLID", "DOT", "DASH", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE",
    "DOUBLE_SLIM", "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM",
)  # fmt: skip
LINE_WIDTHS_MM = (
    0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0,
)  # fmt: skip


# HWPX writes the width as text (hwpxlib LineWidth), same order.
_HWPX_WIDTHS = (
    "0.1 mm", "0.12 mm", "0.15 mm", "0.2 mm", "0.25 mm", "0.3 mm", "0.4 mm", "0.5 mm",
    "0.6 mm", "0.7 mm", "1.0 mm", "1.5 mm", "2.0 mm", "3.0 mm", "4.0 mm", "5.0 mm",
)  # fmt: skip


def _width_code(width: int) -> int:
    """Nearest Hancom line width to ``width`` HWPUNIT."""
    return min(range(len(LINE_WIDTHS_MM)), key=lambda i: abs(mm(LINE_WIDTHS_MM[i]) - width))


@dataclass(frozen=True)
class Border:
    """One border line. ``width`` is HWPUNIT (``mm(0.4)``), snapped to Hancom's widths
    (0.1 … 5.0 mm); ``type`` is one of ``LINE_TYPES``."""

    type: str = "solid"
    width: int = mm(0.12)
    color: str = "#000000"

    def __post_init__(self):
        if self.type not in LINE_TYPES:
            raise ValueError(f"border type must be one of {LINE_TYPES}, not {self.type!r}")
        object.__setattr__(self, "width", mm(LINE_WIDTHS_MM[_width_code(int(self.width))]))
        object.__setattr__(self, "color", parse_color(self.color))

    @property
    def width_mm(self) -> float:
        return LINE_WIDTHS_MM[_width_code(self.width)]


def _coerce_border(value) -> Border | None:
    if value is None or isinstance(value, Border):
        return None if value is not None and value.type == "none" else value
    if isinstance(value, str):
        return _coerce_border(Border(value))
    raise TypeError(f"a border is a Border, a line type name or None, not {value!r}")


@dataclass(frozen=True)
class Borders:
    """The four borders of a cell; None means no line."""

    left: Border | None = Border()
    right: Border | None = Border()
    top: Border | None = Border()
    bottom: Border | None = Border()

    def __post_init__(self):
        for side in ("left", "right", "top", "bottom"):
            object.__setattr__(self, side, _coerce_border(getattr(self, side)))

    @classmethod
    def all(cls, border: Border | str | None = Border()) -> Borders:
        return cls(border, border, border, border)

    @classmethod
    def none(cls) -> Borders:
        return cls(None, None, None, None)

    @classmethod
    def coerce(cls, value) -> Borders:
        """Borders, or one Border / type name / None for all four sides."""
        return value if isinstance(value, cls) else cls.all(value)


@dataclass(frozen=True)
class Margins:
    """Inner margins of a cell in HWPUNIT."""

    left: int = 510
    right: int = 510
    top: int = 141
    bottom: int = 141


@dataclass(frozen=True)
class BorderFill:
    """What a borderFill entry holds that pyhangeul reads and writes."""

    borders: Borders = field(default_factory=Borders)
    fill: str | None = None  # background color, None: no fill
    rest: tuple = ()  # format-specific parts kept as they were (diagonals, gradients …)

    # -- HWP 5 ---------------------------------------------------------------

    @classmethod
    def from_hwp5(cls, payload: bytes) -> BorderFill:
        sides = []
        for i in range(4):
            t, w, c = struct.unpack_from("<BBI", payload, 2 + 6 * i)
            sides.append(_hwp5_border(t, w, c))
        fill = None
        if len(payload) >= 36:
            (kind,) = struct.unpack_from("<I", payload, 32)
            if kind & 1 and len(payload) >= 44:
                fill = color_from_colorref(struct.unpack_from("<I", payload, 36)[0])
        return cls(Borders(*sides), fill, ("hwp5", payload))

    def to_hwp5(self) -> bytes:
        base = self.rest[1] if self.rest and self.rest[0] == "hwp5" else None
        attr = base[:2] if base else b"\x00\x00"
        out = bytearray(attr)
        for side in (self.borders.left, self.borders.right, self.borders.top, self.borders.bottom):
            out += _hwp5_side(side)
        # diagonal: keep the original's, else Hancom's default (solid 0.1 mm, not drawn)
        out += base[26:32] if base else struct.pack("<BBI", 1, 0, 0)
        if self.fill is None:
            if base and struct.unpack_from("<I", base, 32)[0] == 0:
                out += base[32:]
            else:
                out += struct.pack("<II", 0, 0)
        else:
            # pattern fill: face color, hatch color, hatch style none (-1), no extra bytes
            out += struct.pack("<IIIiI", 1, colorref_from_color(self.fill), 0, -1, 0) + b"\x00"
        return bytes(out)

    # -- HWPX ----------------------------------------------------------------

    @classmethod
    def from_hwpx(cls, el) -> BorderFill:
        from ._xml import child, localname

        sides = []
        for name in ("leftBorder", "rightBorder", "topBorder", "bottomBorder"):
            b = child(el, name)
            sides.append(_hwpx_border(b) if b is not None else None)
        fill = None
        brush = next((e for e in el.iter() if localname(e.tag) == "winBrush"), None)
        if brush is not None and brush.get("faceColor", "none").startswith("#"):
            fill = parse_color(brush.get("faceColor"))
        return cls(Borders(*sides), fill, ("hwpx", el))

    def to_hwpx(self) -> str:
        """A borderFill template for ``Header.intern_border_fill`` (``{hh}`` placeholder)."""
        from lxml import etree

        sides = {
            "leftBorder": self.borders.left,
            "rightBorder": self.borders.right,
            "topBorder": self.borders.top,
            "bottomBorder": self.borders.bottom,
        }
        base = self.rest[1] if self.rest and self.rest[0] == "hwpx" else None
        attrs = (
            " ".join(f'{k}="{v}"' for k, v in base.attrib.items() if k != "id")
            if base is not None
            else 'threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0"'
        )
        parts = [f'<hh:borderFill xmlns:hh="{{hh}}" xmlns:hc="{_HC}" id="0" {attrs}>']
        kept = {}
        if base is not None:
            for c in base:
                name = etree.QName(c).localname if isinstance(c.tag, str) else ""
                kept[name] = etree.tostring(c, with_tail=False).decode()
        parts.append(kept.get("slash", '<hh:slash type="NONE" Crooked="0" isCounter="0"/>'))
        parts.append(kept.get("backSlash", '<hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'))
        for name, side in sides.items():
            parts.append(_hwpx_side(name, side))
        parts.append(
            kept.get("diagonal", '<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/>')
        )
        if self.fill is not None:
            parts.append(
                f'<hc:fillBrush><hc:winBrush faceColor="{self.fill}" hatchColor="#000000" '
                'alpha="0"/></hc:fillBrush>'
            )
        parts.append("</hh:borderFill>")
        return "".join(parts).replace("{", "{{").replace("}", "}}").replace("{{hh}}", "{hh}")


_HC = "http://www.hancom.co.kr/hwpml/2011/core"


def _hwp5_border(t: int, w: int, c: int) -> Border | None:
    if t == 0 or t >= len(LINE_TYPES):
        return None
    color = color_from_colorref(c) or "#000000"
    return Border(LINE_TYPES[t], mm(LINE_WIDTHS_MM[min(w, len(LINE_WIDTHS_MM) - 1)]), color)


def _hwp5_side(b: Border | None) -> bytes:
    if b is None:
        return struct.pack("<BBI", 0, 0, 0)  # as Hancom writes "no line" (1,041 of 1,080)
    return struct.pack(
        "<BBI", LINE_TYPES.index(b.type), _width_code(b.width), colorref_from_color(b.color)
    )


def _hwpx_border(el) -> Border | None:
    t = el.get("type", "NONE")
    if t not in _HWPX_TYPES or t == "NONE":
        return None
    w = el.get("width", "0.12 mm").replace("mm", "").strip()
    try:
        width = mm(float(w))
    except ValueError:
        width = mm(0.12)
    color = el.get("color", "#000000")
    if not color.startswith("#"):
        color = "#000000"
    return Border(LINE_TYPES[_HWPX_TYPES.index(t)], width, color)


def _hwpx_side(name: str, b: Border | None) -> str:
    if b is None:
        return f'<hh:{name} type="NONE" width="0.1 mm" color="#000000"/>'
    w = _HWPX_WIDTHS[_width_code(b.width)]
    return (
        f'<hh:{name} type="{_HWPX_TYPES[LINE_TYPES.index(b.type)]}" width="{w}" color="{b.color}"/>'
    )
