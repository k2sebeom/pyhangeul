"""Drawing objects (lines, rectangles, text boxes) in HWPX documents.

Element order and attributes follow what Hancom Office writes (hwp2hwpx ``line`` and
``rectangle``; 700+ rectangles in the corpus share the order; Hancom 2024 draws them with
``numberingType="NONE"``, tests/fixtures/hancom/shapes)::

    <hp:rect id zOrder numberingType="NONE" textWrap textFlow lock dropcapstyle href
             groupLevel instid ratio>
      offset orgSz curSz flip rotationInfo renderingInfo lineShape [hc:fillBrush] shadow
      [drawText] hc:pt0 … hc:pt3 sz pos outMargin
    <hp:line … isReverseHV="0">
      offset orgSz curSz flip rotationInfo renderingInfo lineShape shadow hc:startPt hc:endPt
      sz pos outMargin

``curSz`` is 0 × 0 while the shape is not scaled (Hancom's form). A text box's ``drawText``
holds ``hp:subList`` (vertical alignment, its paragraphs) and ``hp:textMargin``.
"""

from __future__ import annotations

from lxml import etree

from .._xml import Element, child, localname
from ..borders import _HWPX_TYPES, LINE_TYPES, Border
from ..model import color_from_hwpx
from ..shapes import DEFAULT_LINE_WIDTH
from ..shapes import group_box as shapes_group_box
from .picture import _IDENTITY, HC

VALIGNS = {"top": "TOP", "center": "CENTER", "bottom": "BOTTOM"}


def _el(parent: Element, ns: str, tag: str, **attrs) -> Element:
    el = etree.SubElement(parent, f"{{{ns}}}{tag}")
    for k, v in attrs.items():
        el.set(k, str(v))
    return el


def _head(hp: str, tag: str, shape_id: int, inst: int, width: int, height: int) -> Element:
    el = etree.Element(f"{{{hp}}}{tag}", nsmap={"hp": hp, "hc": HC})
    for k, v in (
        ("id", shape_id), ("zOrder", 0), ("numberingType", "NONE"),
        ("textWrap", "TOP_AND_BOTTOM"), ("textFlow", "BOTH_SIDES"), ("lock", 0),
        ("dropcapstyle", "None"), ("href", ""), ("groupLevel", 0), ("instid", inst),
    ):  # fmt: skip
        el.set(k, str(v))
    _el(el, hp, "offset", x=0, y=0)
    _el(el, hp, "orgSz", width=width, height=height)
    _el(el, hp, "curSz", width=0, height=0)
    _el(el, hp, "flip", horizontal=0, vertical=0)
    _el(el, hp, "rotationInfo", angle=0, centerX=width // 2, centerY=height // 2, rotateimage=1)
    ri = _el(el, hp, "renderingInfo")
    for m in ("transMatrix", "scaMatrix", "rotMatrix"):
        _el(ri, HC, m, **_IDENTITY)
    return el


def _style(el: Element, hp: str, line: Border | None, fill: str | None) -> None:
    if line is None:
        color, width, style = "#000000", DEFAULT_LINE_WIDTH, "NONE"
    else:
        color, width, style = line.color, line.width, _HWPX_TYPES[LINE_TYPES.index(line.type)]
    _el(el, hp, "lineShape", color=color, width=width, style=style, endCap="FLAT",
        headStyle="NORMAL", tailStyle="NORMAL", headfill=1, tailfill=1, headSz="MEDIUM_MEDIUM",
        tailSz="MEDIUM_MEDIUM", outlineStyle="NORMAL", alpha=0)  # fmt: skip
    if fill is not None:
        brush = _el(el, HC, "fillBrush")
        _el(brush, HC, "winBrush", faceColor=fill, hatchColor="#000000", alpha=0)
    _el(el, hp, "shadow", type="NONE", color="#B2B2B2", offsetX=0, offsetY=0, alpha=0)


def _tail(el: Element, hp: str, width: int, height: int) -> None:
    _el(el, hp, "sz", width=width, widthRelTo="ABSOLUTE", height=height, heightRelTo="ABSOLUTE",
        protect=0)  # fmt: skip
    _el(el, hp, "pos", treatAsChar=1, affectLSpacing=0, flowWithText=1, allowOverlap=0,
        holdAnchorAndSO=0, vertRelTo="PARA", horzRelTo="PARA", vertAlign="TOP",
        horzAlign="LEFT", vertOffset=0, horzOffset=0)  # fmt: skip
    _el(el, hp, "outMargin", left=0, right=0, top=0, bottom=0)


def build_rect(
    hp: str,
    *,
    width: int,
    height: int,
    line: Border | None,
    fill: str | None,
    shape_id: int,
    inst: int,
    text: tuple[Element, int, str] | None = None,
) -> Element:
    """A rectangle; ``text`` = (paragraph, inner margin, vertical alignment) makes it a text
    box holding that paragraph."""
    el = _head(hp, "rect", shape_id, inst, width, height)
    el.set("ratio", "0")
    _style(el, hp, line, fill)
    if text is not None:
        para, margin, valign = text
        dt = _el(el, hp, "drawText", lastWidth=width, name="", editable=0)
        sub = _el(dt, hp, "subList", id="", textDirection="HORIZONTAL", lineWrap="BREAK",
                  vertAlign=VALIGNS[valign], linkListIDRef=0, linkListNextIDRef=0, textWidth=0,
                  textHeight=0, hasTextRef=0, hasNumRef=0)  # fmt: skip
        sub.append(para)
        _el(dt, hp, "textMargin", left=margin, right=margin, top=margin, bottom=margin)
    for i, (x, y) in enumerate(((0, 0), (width, 0), (width, height), (0, height))):
        _el(el, HC, f"pt{i}", x=x, y=y)
    _tail(el, hp, width, height)
    return el


def build_line(
    hp: str, *, width: int, height: int, line: Border, shape_id: int, inst: int
) -> Element:
    el = _head(hp, "line", shape_id, inst, width, height)
    el.set("isReverseHV", "0")
    _style(el, hp, line, None)
    _el(el, HC, "startPt", x=0, y=0)
    _el(el, HC, "endPt", x=width, y=height)
    # Hancom does not draw a shape whose box is 0 high (or wide); it writes a horizontal
    # line with hp:sz height 1 (docs/hwp5/hancom-verified-rules.md, "선(가로·세로)").
    _tail(el, hp, max(width, 1), max(height, 1))
    return el


# -- reading ----------------------------------------------------------------------


def size(el: Element) -> tuple[int, int]:
    """Size of a shape: ``hp:sz`` of a placed one, else its current (or original) size."""
    sz = child(el, "sz")
    if sz is not None:
        return int(sz.get("width", 0)), int(sz.get("height", 0))
    cur, org = child(el, "curSz"), child(el, "orgSz")
    w = int(cur.get("width", 0)) if cur is not None else 0
    h = int(cur.get("height", 0)) if cur is not None else 0
    if org is not None:
        w = w or int(org.get("width", 0))
        h = h or int(org.get("height", 0))
    return w, h


def outline(el: Element) -> Border | None:
    ls = child(el, "lineShape")
    if ls is None or localname(el.tag) in ("pic", "ole", "container", "chart"):
        return None
    style = ls.get("style", "SOLID")
    width = int(ls.get("width", "0") or 0)
    if style not in _HWPX_TYPES or style == "NONE" or width <= 0:
        return None
    color = color_from_hwpx(ls.get("color", "#000000")) or "#000000"
    return Border(LINE_TYPES[_HWPX_TYPES.index(style)], width, color)


def fill_color(el: Element) -> str | None:
    brush = child(el, "fillBrush")
    win = child(brush, "winBrush") if brush is not None else None
    face = win.get("faceColor") if win is not None else None
    return color_from_hwpx(face)


def set_size(el: Element, width: int, height: int) -> None:
    """Resize an unscaled rectangle or line (sizes, rotation centre, corner/end points)."""
    for name in ("sz", "orgSz"):
        e = child(el, name)
        if e is not None:
            e.set("width", str(width))
            e.set("height", str(height))
    rot = child(el, "rotationInfo")
    if rot is not None:
        rot.set("centerX", str(width // 2))
        rot.set("centerY", str(height // 2))
    points = {
        "pt0": (0, 0), "pt1": (width, 0), "pt2": (width, height), "pt3": (0, height),
        "startPt": (0, 0), "endPt": (width, height),
    }  # fmt: skip
    for e in el:
        xy = points.get(localname(e.tag))
        if xy is not None:
            e.set("x", str(xy[0]))
            e.set("y", str(xy[1]))
    dt = child(el, "drawText")
    if dt is not None:
        dt.set("lastWidth", str(width))


def text_margins(el: Element) -> tuple[int, int, int, int]:
    dt = child(el, "drawText")
    m = child(dt, "textMargin") if dt is not None else None
    if m is None:
        return 0, 0, 0, 0
    return tuple(int(m.get(k, 0)) for k in ("left", "right", "top", "bottom"))


def is_unscaled(el: Element) -> bool:
    cur = child(el, "curSz")
    return cur is None or (cur.get("width", "0") == "0" and cur.get("height", "0") == "0")


def members(el: Element, kinds) -> list[Element]:
    return [c for c in el if localname(c.tag) in kinds] if localname(el.tag) == "container" else []


def _signed(v: str | None) -> int:
    """An ``hp:offset`` coordinate: Hancom writes a negative one as an unsigned 32-bit
    number (-310 → 4294966986)."""
    try:
        n = int(v or 0)
    except ValueError:
        return 0
    return n - (1 << 32) if n >= 1 << 31 else n


def group_box(el: Element) -> tuple[int, int, int, int] | None:
    """Where a group member is drawn in its group (``shapes.group_box``): its ``orgSz``
    mapped by its ``hp:renderingInfo`` matrices, else its offset and size."""
    org, ri = child(el, "orgSz"), child(el, "renderingInfo")
    if org is not None and ri is not None:
        try:
            matrices = [tuple(float(m.get(f"e{i}", "")) for i in range(1, 7)) for m in ri]
        except ValueError:
            matrices = []
        w, h = int(org.get("width", 0)), int(org.get("height", 0))
        box = shapes_group_box(w, h, matrices)
        if box is not None:
            return box
    off = child(el, "offset")
    if off is None:
        return None
    return (_signed(off.get("x")), _signed(off.get("y")), *size(el))
