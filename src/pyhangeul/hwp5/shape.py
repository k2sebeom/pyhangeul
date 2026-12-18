"""Drawing objects (lines, rectangles, text boxes) in HWP 5 documents.

Field values follow shapes drawn by Hancom Office 2018+ (5.1.x, hwp2hwpx ``line``,
``rectangle``; kordoc ``textbox-nested.hwp``):

* CTRL_HEADER 'gso ' — 46 bytes of common object attributes: treated as a character,
  top and bottom, relative to the paragraph, absolute size, numbered as a figure
  (0x042A2311, Hancom's inline text box in kordoc ``textbox-nested.hwp``); empty description
  (Hancom writes "사각형입니다." / "선입니다." there, it is optional)
* SHAPE_COMPONENT — kind id twice ('$rec' / '$lin'), offsets 0, group level 0, version 1,
  original size = current size, attributes 0x00080000 (bit 24 set for a text box),
  rotation centre = middle, one identity matrix triple; then the drawing style: line colour,
  width, attributes (bits 0-5 line type, 6-9 end cap 1 = flat, 22-29 arrow sizes
  medium/medium, 30-31 arrow fill), outline 0, fill (kind 0 none / 1 colour: face, hatch
  colour, hatch style -1, extra 0, alpha), shadow none (colour #B2B2B2), instance id
  (CTRL_HEADER's + 1 in the low 30 bits), line and shadow alpha
* a text box: LIST_HEADER (paragraph count, attributes with the vertical alignment in bits
  5-6, inner margins 4 × UINT16, last width = box width, 13 zero bytes; 33 bytes) and its
  paragraphs, before the kind record
* SHAPE_COMPONENT_RECTANGLE — corner ratio 0 and the four corners (33 bytes);
  SHAPE_COMPONENT_LINE — start and end point, 0 (20 bytes)
"""

from __future__ import annotations

import struct

from ..borders import LINE_TYPES, Border
from ..model import color_from_colorref, colorref_from_color
from ..shapes import DEFAULT_LINE_WIDTH, HWP5_KINDS
from ..shapes import group_box as shapes_group_box
from .picture import CTRL_GSO
from .records import Record
from .tags import Tag, make_ctrl_id

CTRL_REC = make_ctrl_id("$rec")
CTRL_LIN = make_ctrl_id("$lin")
# bits 26-28: the caption numbering kind, 0 (none) on the shapes Hancom 2024 draws (Hancom
# 2014's hwp2hwpx pairs had 1, figure)
INLINE_ATTR = 0x002A2311
SHAPE_ATTR = 0x00080000
TEXT_BOX_ATTR = 0x01000000  # set on every text box in the corpus
LINE_STYLE = 0xD1000040  # flat end, medium arrows, filled heads; | line type
SHADOW_COLOR = 0xB2B2B2
VALIGNS = ("top", "center", "bottom")
_IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
_HEAD = struct.Struct("<iiHHIIIIIhiiH")  # after the kind id(s): 44 bytes


def ctrl_header(level: int, width: int, height: int, inst: int) -> Record:
    payload = struct.pack(
        "<IIiiIIi4HIIH", CTRL_GSO, INLINE_ATTR, 0, 0, width, height, 0, 0, 0, 0, 0, inst, 0, 0
    )
    return Record(Tag.CTRL_HEADER, level, payload)


def _style(line: Border | None, fill: str | None, inst: int) -> bytes:
    if line is None:
        out = struct.pack("<IiIB", 0, DEFAULT_LINE_WIDTH, LINE_STYLE, 0)  # as Hancom: type 0
    else:
        code = LINE_TYPES.index(line.type)
        out = struct.pack(
            "<IiIB", colorref_from_color(line.color), line.width, LINE_STYLE | code, 0
        )
    if fill is None:
        out += struct.pack("<II", 0, 0)
    else:
        out += struct.pack("<IIIiIB", 1, colorref_from_color(fill), 0, -1, 0, 0)
    out += struct.pack("<IIiiIBB", 0, SHADOW_COLOR, 0, 0, (inst + 1) & 0x3FFFFFFF, 0, 0)
    return out


def shape_component(
    level: int, kind: int, width: int, height: int, attr: int, style: bytes
) -> Record:
    payload = struct.pack("<II", kind, kind) + _HEAD.pack(
        0, 0, 0, 1, width, height, width, height, attr, 0, width // 2, height // 2, 1
    )
    payload += struct.pack("<18d", *(_IDENTITY * 3)) + style
    return Record(Tag.SHAPE_COMPONENT, level, payload)


def text_list_header(level: int, width: int, margin: int, valign: str) -> Record:
    attr = VALIGNS.index(valign) << 5
    payload = struct.pack("<iI4HI", 1, attr, margin, margin, margin, margin, width) + bytes(13)
    return Record(Tag.LIST_HEADER, level, payload)


def rect_record(level: int, width: int, height: int) -> Record:
    payload = struct.pack("<B8i", 0, 0, 0, width, 0, width, height, 0, height)
    return Record(Tag.SHAPE_COMPONENT_RECTANGLE, level, payload)


def line_record(level: int, width: int, height: int) -> Record:
    return Record(Tag.SHAPE_COMPONENT_LINE, level, struct.pack("<iiiiI", 0, 0, width, height, 0))


def build_rect(
    level: int,
    width: int,
    height: int,
    *,
    line: Border | None,
    fill: str | None,
    inst: int,
    text: tuple[Record, int, str] | None = None,
) -> Record:
    """A rectangle; ``text`` = (paragraph, inner margin, vertical alignment) makes it a text
    box holding that one paragraph (built by the caller at ``level + 2``)."""
    ctrl = ctrl_header(level, width, height, inst)
    attr = SHAPE_ATTR | (TEXT_BOX_ATTR if text is not None else 0)
    sc = shape_component(level + 1, CTRL_REC, width, height, attr, _style(line, fill, inst))
    if text is not None:
        para, margin, valign = text
        sc.children = [text_list_header(level + 2, width, margin, valign), para]
    sc.children.append(rect_record(level + 2, width, height))
    ctrl.children = [sc]
    return ctrl


def build_line(level: int, width: int, height: int, *, line: Border, inst: int) -> Record:
    # A 0-high (or 0-wide) object box is not drawn by Hancom: give the box at least 1 unit
    # (docs/hwp5/hancom-verified-rules.md, "선(가로·세로)").
    ctrl = ctrl_header(level, max(width, 1), max(height, 1), inst)
    sc = shape_component(level + 1, CTRL_LIN, width, height, SHAPE_ATTR, _style(line, None, inst))
    sc.children = [line_record(level + 2, width, height)]
    ctrl.children = [sc]
    return ctrl


# -- reading ----------------------------------------------------------------------


def kind_id(sc: Record) -> str:
    return sc.payload[3::-1].decode("latin-1") if len(sc.payload) >= 4 else ""


def kind(sc: Record) -> str:
    return HWP5_KINDS.get(kind_id(sc), kind_id(sc).lstrip("$") or "unknown")


def _base(sc: Record) -> int:
    """Offset of the fields after the kind id(s): two for a top-level object, one for a
    group member."""
    d = sc.payload
    return 8 if len(d) >= 8 and d[0:4] == d[4:8] else 4


def current_size(sc: Record) -> tuple[int, int]:
    d, b = sc.payload, _base(sc)
    if len(d) < b + 28:
        return 0, 0
    return struct.unpack_from("<II", d, b + 20)


def group_box(sc: Record) -> tuple[int, int, int, int] | None:
    """Where a group member is drawn in its group (``shapes.group_box``): its original size
    mapped by its matrices, else its offset and current size."""
    d, b = sc.payload, _base(sc)
    if len(d) < b + _HEAD.size:
        return None
    x, y, _, _, org_w, org_h, cur_w, cur_h, *_, n = _HEAD.unpack_from(d, b)
    count = 6 * (1 + 2 * n)
    o = b + _HEAD.size
    if len(d) >= o + 8 * count:
        m = struct.unpack_from(f"<{count}d", d, o)
        box = shapes_group_box(org_w, org_h, [m[i : i + 6] for i in range(0, count, 6)])
        if box is not None:
            return box
    return x, y, cur_w, cur_h


def _style_offset(sc: Record) -> int | None:
    d, b = sc.payload, _base(sc)
    if len(d) < b + _HEAD.size:
        return None
    n = struct.unpack_from("<H", d, b + 42)[0]
    o = b + 44 + 48 * (1 + 2 * n)
    return o if len(d) >= o + 13 else None


def is_drawing(sc: Record) -> bool:
    """A shape with a drawing style (line, fill, shadow): not a picture, OLE or group."""
    return kind_id(sc) in ("$lin", "$rec", "$ell", "$arc", "$pol", "$cur", "$col", "$tat")


def outline(sc: Record) -> Border | None:
    """The shape's outline as a ``Border`` (width in HWPUNIT, snapped), None for no line."""
    o = _style_offset(sc) if is_drawing(sc) else None
    if o is None:
        return None
    color, width, attr = struct.unpack_from("<IiI", sc.payload, o)
    code = attr & 0x3F
    if code == 0 or code >= len(LINE_TYPES) or width <= 0:
        return None
    return Border(LINE_TYPES[code], width, color_from_colorref(color) or "#000000")


def fill_color(sc: Record) -> str | None:
    """Face colour of a colour fill, None without one (gradients and pictures too)."""
    o = _style_offset(sc) if is_drawing(sc) else None
    if o is None or len(sc.payload) < o + 21:
        return None
    kind_, face = struct.unpack_from("<II", sc.payload, o + 13)
    return color_from_colorref(face) if kind_ & 1 else None


def set_size(ctrl: Record, width: int, height: int) -> None:
    """Resize a rectangle or line built like ours (CTRL_HEADER, component, kind record)."""
    p = bytearray(ctrl.payload)
    struct.pack_into("<II", p, 16, width, height)
    ctrl.payload = bytes(p)
    sc = ctrl.child(Tag.SHAPE_COMPONENT)
    d, b = bytearray(sc.payload), _base(sc)
    struct.pack_into("<IIII", d, b + 12, width, height, width, height)
    struct.pack_into("<ii", d, b + 34, width // 2, height // 2)
    sc.payload = bytes(d)
    for c in sc.children:
        if c.tag == Tag.SHAPE_COMPONENT_RECTANGLE:
            c.payload = rect_record(c.level, width, height).payload
        elif c.tag == Tag.SHAPE_COMPONENT_LINE:
            c.payload = line_record(c.level, width, height).payload
        elif c.tag == Tag.LIST_HEADER and len(c.payload) >= 20:
            c.payload = c.payload[:16] + struct.pack("<I", width) + c.payload[20:]


def text_margins(lh: Record) -> tuple[int, int, int, int]:
    return struct.unpack_from("<4H", lh.payload, 8) if len(lh.payload) >= 16 else (0, 0, 0, 0)
