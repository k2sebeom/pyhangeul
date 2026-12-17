"""Drawing objects ('gso ') → ``hp:pic``, ``hp:rect``, ``hp:ellipse``, ``hp:arc``,
``hp:polygon``, ``hp:curve``, ``hp:line``, ``hp:connectLine``, ``hp:container``, ``hp:ole``.

Under the CTRL_HEADER (common object attributes) a SHAPE_COMPONENT holds the element
(position, size, flip, rotation, matrices; for drawings also line, fill and shadow); its
children are the per-kind record and an optional text box (LIST_HEADER + paragraphs).
Children of a group ($con) are SHAPE_COMPONENTs without common attributes: id and zOrder
are 0 and there is no sz/pos. Numbers are written the way Hancom writes them: coordinates
unsigned 32-bit, matrices to six decimals.
"""

from __future__ import annotations

import math
import struct

from ..hwp5.records import Record
from ..hwp5.tags import Tag
from ._util import (
    BORDER_TYPES,
    Cur,
    bit,
    bits,
    color,
    el,
    esc_text,
    pick,
    read_param_set,
    sub_set,
    u32,
)
from .controls import ObjCommon, caption_xml, obj_head_attrs, obj_placement_xml, sub_list_attrs
from .header import IMG_EFFECTS, fill_brush_xml
from .section import Context, list_groups, paragraphs_xml


def num6(v: float) -> str:
    if v != v:  # NaN (a line's scale matrix, 0/0): as Hancom's C runtime prints it
        return "-nan(ind)" if math.copysign(1.0, v) < 0 else "nan"
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class _Component:
    __slots__ = (
        "angle", "cur_h", "cur_w", "cx", "cy", "flip", "group_level", "kind", "offset_x",
        "offset_y", "org_h", "org_w", "rendering", "rest",
    )  # fmt: skip


def _read_component(node: Record) -> _Component:
    d = node.payload
    two = len(d) >= 8 and d[0:4] == d[4:8]
    k = _Component()
    k.kind = d[3::-1].decode("latin-1") if len(d) >= 4 else ""
    c = Cur(d, 8 if two else 4)
    k.offset_x, k.offset_y, k.group_level = c.i32(), c.i32(), c.u16()
    c.u16()
    k.org_w, k.org_h, k.cur_w, k.cur_h, k.flip = c.u32(), c.u32(), c.u32(), c.u32(), c.u32()
    k.angle, k.cx, k.cy = c.i16(), c.i32(), c.i32()
    n = c.u16()

    def matrix(name: str) -> str:
        vals = []
        for _ in range(6):
            vals.append(struct.unpack_from("<d", d, c.o)[0] if c.o + 8 <= len(d) else 0.0)
            c.o += 8
        return el(name, [(f"e{i + 1}", num6(x)) for i, x in enumerate(vals)])

    parts = [matrix("hc:transMatrix")]
    pairs = min(n, -(-max(0, c.rest) // 96))
    for _ in range(pairs):
        parts.append(matrix("hc:scaMatrix") + matrix("hc:rotMatrix"))
    c.skip(96 * (n - pairs))
    k.rendering = f"<hp:renderingInfo>{''.join(parts)}</hp:renderingInfo>"
    k.rest = c
    return k


def _component_head_xml(k: _Component) -> str:
    return (
        el("hp:offset", [("x", u32(k.offset_x)), ("y", u32(k.offset_y))])
        + el("hp:orgSz", [("width", k.org_w), ("height", k.org_h)])
        + el(
            "hp:curSz",
            [
                ("width", 0 if k.cur_w == k.org_w else k.cur_w),
                ("height", 0 if k.cur_h == k.org_h else k.cur_h),
            ],
        )
        + el("hp:flip", [("horizontal", bit(k.flip, 0)), ("vertical", bit(k.flip, 1))])
        + el(
            "hp:rotationInfo",
            [
                ("angle", k.angle),
                ("centerX", k.cx),
                ("centerY", k.cy),
                ("rotateimage", bit(k.flip, 19)),
            ],
        )
        + k.rendering
    )


ARROW_STYLES = (
    "NORMAL", "ARROW", "SPEAR", "CONCAVE_ARROW", "EMPTY_DIAMOND", "EMPTY_CIRCLE", "EMPTY_BOX",
    "FILLED_DIAMOND", "FILLED_CIRCLE", "FILLED_BOX",
)  # fmt: skip
ARROW_SIZES = (
    "SMALL_SMALL", "SMALL_MEDIUM", "SMALL_LARGE", "MEDIUM_SMALL", "MEDIUM_MEDIUM",
    "MEDIUM_LARGE", "LARGE_SMALL", "LARGE_MEDIUM", "LARGE_LARGE",
)  # fmt: skip
OUTLINE_STYLES = ("NORMAL", "OUTER", "INNER")
END_CAPS = ("ROUND", "FLAT")
SHADOW_TYPES = (
    "NONE", "PARELLEL_LEFTTOP", "PARELLEL_RIGHTTOP", "PARELLEL_LEFTBOTTOM",
    "PARELLEL_RIGHTBOTTOM", "SHEAR_LEFTTOP", "SHEAR_RIGHTTOP", "SHEAR_LEFTBOTTOM",
    "SHEAR_RIGHTBOTTOM", "SHEAR_LEFTTOP", "SHEAR_RIGHTTOP",
)  # fmt: skip
ELLIPSE_ARC = ("NORMAL", "PIE", "CHORD")
CONNECT_TYPES = (
    "STRAIGHT_NOARROW", "STRAIGHT_ONEWAY", "STRAIGHT_BOTH", "STROKE_NOARROW", "STROKE_ONEWAY",
    "STROKE_BOTH", "ARC_NOARROW", "ARC_ONEWAY", "ARC_BOTH",
)  # fmt: skip
OLE_ASPECTS = {1: "CONTENT", 2: "THUMBNAIL", 4: "ICON", 8: "DOCPRINT"}
OLE_TYPES = ("UNKNOWN", "EMBEDDED", "LINK", "STATIC", "EQUATION")


def _line_shape_xml(line_color: int, width: int, a: int, outline: int, alpha: int = 0) -> str:
    return el(
        "hp:lineShape",
        [
            ("color", color(line_color)),
            ("width", width),
            ("style", pick(BORDER_TYPES, bits(a, 0, 6))),
            ("endCap", pick(END_CAPS, bits(a, 6, 4))),
            ("headStyle", pick(ARROW_STYLES, bits(a, 10, 6))),
            ("tailStyle", pick(ARROW_STYLES, bits(a, 16, 6))),
            ("headfill", bit(a, 30)),
            ("tailfill", bit(a, 31)),
            ("headSz", pick(ARROW_SIZES, bits(a, 22, 4))),
            ("tailSz", pick(ARROW_SIZES, bits(a, 26, 4))),
            ("outlineStyle", pick(OUTLINE_STYLES, outline)),
            ("alpha", alpha),
        ],
    )


def _drawing_style(k: _Component, ctx: Context) -> tuple[str, int, tuple[int, int, int]]:
    c = k.rest
    line_color, width, a, outline = c.u32(), c.i32(), c.u32(), c.u8()
    fill = fill_brush_xml(c, ctx.bin_ref)
    s_type, s_color, sx, sy = c.u32(), c.u32(), c.i32(), c.i32()
    inst = c.u32()
    line_alpha, s_alpha = c.u8(), c.u8()
    line = _line_shape_xml(line_color, width, a, outline, line_alpha)
    shadow = el(
        "hp:shadow",
        [
            ("type", pick(SHADOW_TYPES, s_type)),
            ("color", color(s_color)),
            ("offsetX", sx),
            ("offsetY", sy),
            ("alpha", s_alpha),
        ],
    )
    return line + fill + shadow, inst, (s_type, sx, sy)


def _shadow_margin(m: list[int], shadow: tuple[int, int, int]) -> list[int]:
    """A shadow is part of the outer margin in HWP but not in HWPX. Parallel shadows (kinds
    1-4): offset ± 600 on the shadow's side. Shear shadows (5-10): the left and right
    margins (one Hancom pair, hwp2hwpx ``rectangle``: 2749/1133 in HWP, 0/0 in HWPX)."""
    typ, sx, sy = shadow
    if 5 <= typ <= 10:
        return [0, 0, m[2], m[3]]
    if typ < 1 or typ > 4:
        return m
    h = sx + (600 if typ in (2, 4) else -600)
    v = sy + (600 if typ >= 3 else -600)

    def cut(x: int, d: int) -> int:
        return u32(x - d) if d > 0 else x

    return [cut(m[0], -h), cut(m[1], h), cut(m[2], -v), cut(m[3], v)]


def _draw_text_xml(comp: Record, ctx: Context) -> str:
    gs = list_groups(comp.children)
    if not gs:
        return ""
    g = gs[0]
    c = Cur(g.head.payload, 8)
    lft, rgt, top, bot = c.i16(), c.i16(), c.i16(), c.i16()
    last_width = c.u32()
    list_id = c.u32()
    linked = ctx.linked_paras.pop(list_id, None) if list_id else None
    paras = linked or g.paras
    return el(
        "hp:drawText",
        [("lastWidth", last_width), ("name", ""), ("editable", 0)],
        el("hp:subList", sub_list_attrs(g.head.payload), paragraphs_xml(paras, ctx))
        + el("hp:textMargin", [("left", lft), ("right", rgt), ("top", top), ("bottom", bot)]),
    )


def _pt(name: str, c: Cur) -> str:
    return el(name, [("x", c.i32()), ("y", c.i32())])


def _shape_href(comp: Record) -> str:
    cd = next((x for x in comp.children if x.tag == Tag.CTRL_DATA), None)
    s = sub_set(read_param_set(cd.payload), 0x26F) if cd is not None else None
    v = s.get(0x265) if s else None
    return v.replace("\\:", ":") if isinstance(v, str) else ""


_DEFAULT_HEAD = [
    ("id", 0),
    ("zOrder", 0),
    ("numberingType", "NONE"),
    ("textWrap", "TOP_AND_BOTTOM"),
    ("textFlow", "BOTH_SIDES"),
    ("lock", 0),
    ("dropcapstyle", "None"),
]


def _shape_xml(
    comp: Record, o: ObjCommon | None, description: str, ctx: Context, caption: str
) -> str:
    k = _read_component(comp)

    def sub(tag: int) -> Cur:
        rec = next((x for x in comp.children if x.tag == tag), None)
        return Cur(rec.payload if rec is not None else b"")

    head = obj_head_attrs(o) if o is not None else _DEFAULT_HEAD
    comment = (
        f"<hp:shapeComment>{esc_text(description)}</hp:shapeComment>"
        if o is not None and description
        else ""
    )
    tail = (obj_placement_xml(o) + comment + caption) if o is not None else comment
    common = _component_head_xml(k)
    href = _shape_href(comp)

    if k.kind == "$pic":
        p = sub(Tag.SHAPE_COMPONENT_PICTURE)
        border_color, border_width, border_attr = p.u32(), p.i32(), p.u32()
        xs, ys = [], []
        for _ in range(4):
            xs.append(p.i32())
            ys.append(p.i32())
        cl, ct, cr, cb = p.i32(), p.i32(), p.i32(), p.i32()
        m = [p.i16(), p.i16(), p.i16(), p.i16()]
        contrast, bright, effect, bin_id = p.i8(), p.i8(), p.u8(), p.u16()
        border_alpha = p.u8()
        inst = p.u32()
        # Hancom writes a picture's border as an outer line (hwp2hwpx pairs)
        border = (
            _line_shape_xml(border_color, border_width, border_attr, 1, border_alpha)
            if bits(border_attr, 0, 6)
            else ""
        )
        effects = _picture_effects(p)
        dim_w, dim_h = p.u32(), p.u32()
        alpha = p.d[-1] if p.rest >= 1 else 0
        img = el(
            "hc:img",
            [
                ("binaryItemIDRef", ctx.bin_ref(bin_id) if bin_id else ""),
                ("bright", bright),
                ("contrast", contrast),
                ("effect", pick(IMG_EFFECTS, effect)),
                ("alpha", alpha),
            ],
        )
        rect = (
            "<hp:imgRect>"
            + "".join(el(f"hc:pt{i}", [("x", xs[i]), ("y", ys[i])]) for i in range(4))
            + "</hp:imgRect>"
        )
        return el(
            "hp:pic",
            [
                *head,
                ("href", href),
                ("groupLevel", k.group_level),
                ("instid", inst),
                ("reverse", bit(k.flip, 24)),  # SHAPE_COMPONENT property bit 24: 색 반전
            ],
            # Hancom 2024's order: the image right after renderingInfo, then the border
            # (Hancom 2014, the hwp2hwpx pairs, put it after imgDim)
            common
            + img
            + border
            + rect
            + el("hp:imgClip", [("left", cl), ("right", cr), ("top", ct), ("bottom", cb)])
            + el("hp:inMargin", [("left", m[0]), ("right", m[1]), ("top", m[2]), ("bottom", m[3])])
            + el("hp:imgDim", [("dimwidth", dim_w), ("dimheight", dim_h)])
            + effects
            + tail,
        )

    if k.kind == "$ole":
        return _ole_xml(comp, k, head, common, o, caption, comment, ctx)

    if k.kind == "$con":
        kids = "".join(
            _shape_xml(x, None, "", ctx, "") for x in comp.children if x.tag == Tag.SHAPE_COMPONENT
        )
        k.rest.skip(4 * k.rest.u16())
        inst = k.rest.u32() if k.rest.rest >= 4 else 0
        return el(
            "hp:container",
            [*head, ("href", href), ("groupLevel", k.group_level), ("instid", inst)],
            common + kids + tail,
        )

    style_xml, inst, shadow = _drawing_style(k, ctx)
    if o is not None:
        tail = obj_placement_xml(o, _shadow_margin(o.margin, shadow)) + comment + caption
    text = _draw_text_xml(comp, ctx)
    ref = [("href", href), ("groupLevel", k.group_level), ("instid", inst)]
    if k.kind == "$rec":
        r = sub(Tag.SHAPE_COMPONENT_RECTANGLE)
        ratio = r.u8()
        pts = "".join(_pt(f"hc:pt{i}", r) for i in range(4))
        return el(
            "hp:rect", [*head, *ref, ("ratio", ratio)], common + style_xml + text + pts + tail
        )
    if k.kind == "$ell":
        r = sub(Tag.SHAPE_COMPONENT_ELLIPSE)
        a = r.u32()
        names = ("hc:center", "hc:ax1", "hc:ax2", "hc:start1", "hc:end1", "hc:start2", "hc:end2")
        pts = "".join(_pt(nm, r) for nm in names)
        return el(
            "hp:ellipse",
            [
                *head,
                *ref,
                ("intervalDirty", bit(a, 0)),
                ("hasArcPr", bit(a, 1)),
                ("arcType", pick(ELLIPSE_ARC, bits(a, 2, 8))),
            ],
            common + style_xml + text + pts + tail,
        )
    if k.kind == "$arc":
        r = sub(Tag.SHAPE_COMPONENT_ARC)
        typ = r.u8()
        pts = "".join(_pt(nm, r) for nm in ("hc:center", "hc:ax1", "hc:ax2"))
        return el(
            "hp:arc",
            [*head, *ref, ("type", pick(ELLIPSE_ARC, typ))],
            common + style_xml + text + pts + tail,
        )
    if k.kind == "$pol":
        r = sub(Tag.SHAPE_COMPONENT_POLYGON)
        n = r.i32()
        pts = []
        i = 0
        while i < n and r.rest >= 8:
            pts.append(_pt("hc:pt", r))
            i += 1
        return el("hp:polygon", [*head, *ref], common + style_xml + text + "".join(pts) + tail)
    if k.kind == "$cur":
        r = sub(Tag.SHAPE_COMPONENT_CURVE)
        n = r.i32()
        ps = []
        i = 0
        while i < n and r.rest >= 8:
            ps.append((r.i32(), r.i32()))
            i += 1
        types = [r.u8() for _ in ps[1:]]
        segs = "".join(
            el(
                "hp:seg",
                [
                    ("type", "CURVE" if t else "LINE"),
                    ("x1", ps[i][0]),
                    ("y1", ps[i][1]),
                    ("x2", ps[i + 1][0]),
                    ("y2", ps[i + 1][1]),
                ],
            )
            for i, t in enumerate(types)
        )
        return el("hp:curve", [*head, *ref], common + style_xml + text + segs + tail)
    if k.kind == "$col":
        r = sub(Tag.SHAPE_COMPONENT_LINE)
        sx, sy, ex, ey, typ = r.i32(), r.i32(), r.i32(), r.i32(), r.u32()
        ends = [r.u32(), r.u32(), r.u32(), r.u32()]
        n = r.u32()
        cps = []
        i = 0
        while i < n and r.rest >= 10:
            cps.append(el("hp:point", [("x", r.i32()), ("y", r.i32()), ("type", r.u16())]))
            i += 1
        return el(
            "hp:connectLine",
            [*head, *ref, ("type", pick(CONNECT_TYPES, typ))],
            common
            + style_xml
            + el(
                "hp:startPt",
                [("x", sx), ("y", sy), ("subjectIDRef", ends[0]), ("subjectIdx", ends[1])],
            )
            + el(
                "hp:endPt",
                [("x", ex), ("y", ey), ("subjectIDRef", ends[2]), ("subjectIdx", ends[3])],
            )
            + f"<hp:controlPoints>{''.join(cps)}</hp:controlPoints>"
            + tail,
        )
    if k.kind == "$lin":
        r = sub(Tag.SHAPE_COMPONENT_LINE)
        sp, ep = _pt("hc:startPt", r), _pt("hc:endPt", r)
        rev = r.u16()
        return el(
            "hp:line",
            [*head, *ref, ("isReverseHV", 1 if rev else 0)],
            common + style_xml + sp + ep + tail,
        )
    if k.kind == "$tat":
        return _text_art_xml(sub(Tag.SHAPE_COMPONENT_TEXTART), head, ref, common + style_xml, tail)
    ctx.skip(f"drawing object {k.kind!r}", comp)
    return ""


TEXT_ART_SHAPES = (
    "PARALLELOGRAM", "INVERTED_PARALLELOGRAM", "INVERTED_UPWARD_CASCADE",
    "INVERTED_DOWNWARD_CASCADE", "UPWARD_CASCADE", "DOWNWARD_CASCADE", "REDUCE_RIGHT",
    "REDUCE_LEFT", "ISOSCELES_TRAPEZOID", "INVERTED_ISOSCELES_TRAPEZOID",
    "TOP_RIBBON_RECTANGLE", "BOTTOM_RIBBON_RECTANGLE", "CHEVRON_DOWN", "CHEVRON", "BOW_TIE",
    "HEXAGON", "WAVE1", "WAVE2", "WAVE3", "WAVE4", "LEFT_TILT_CYLINDER", "RIGHT_TILT_CYLINDER",
    "BOTTOM_WIDE_CYLINDER", "TOP_WIDE_CYLINDER", "THIN_CURVE_UP1", "THIN_CURVE_UP2",
    "THIN_CURVE_DOWN1", "THIN_CURVE_DOWN2", "INVERSED_FINGERNAIL", "FINGERNAIL", "GINKO_LEAF1",
    "GINKO_LEAF2", "INFLATE_RIGHT", "INFLATE_LEFT", "INFLATE_UP_CONVEX",
    "INFLATE_BOTTOM_CONVEX", "DEFLATE_TOP", "DEFLATE_BOTTOM", "DEFLATE", "INFLATE",
    "INFLATE_TOP", "INFLATE_BOTTOM", "RECTANGLE", "LEFT_CYLINDER", "CYLINDER",
    "RIGHT_CYLINDER", "CIRCLE", "CURVE_DOWN", "ARCH_UP", "ARCH_DOWN", "SINGLE_LINE_CIRCLE1",
    "SINGLE_LINE_CIRCLE2", "TRIPLE_LINE_CIRCLE1", "TRIPLE_LINE_CIRCLE2", "DOUBLE_LINE_CIRCLE",
)  # fmt: skip
TEXT_ART_ALIGNS = ("LEFT", "RIGHT", "CENTER", "FULL", "TABLE")
TEXT_ART_FONT_TYPES = ("", "TTF", "HFT")


def _text_art_xml(r: Cur, head: list, ref: list, styled: str, tail: str) -> str:
    """SHAPE_COMPONENT_TEXTART (layout from hwplib): four corners, text, font name and
    style, font type, shape, line and char spacing, alignment, shadow, outline points."""
    pts = "".join(_pt(f"hc:pt{i}", r) for i in range(4))
    text, font_name, font_style = r.str(), r.str(), r.str()
    font_type, shape, line_sp, char_sp, align = r.i32(), r.i32(), r.i32(), r.i32(), r.i32()
    s_type, sx, sy, s_color = r.i32(), r.i32(), r.i32(), r.u32()
    n = r.i32()
    outline = []
    i = 0
    while i < n and r.rest >= 8:
        outline.append(_pt("hc:pt", r))
        i += 1
    pr = [("fontName", font_name), ("fontStyle", font_style)]
    if 0 < font_type < len(TEXT_ART_FONT_TYPES):
        pr.append(("fontType", TEXT_ART_FONT_TYPES[font_type]))
    pr += [
        ("textShape", pick(TEXT_ART_SHAPES, shape)),
        ("lineSpacing", line_sp),
        ("charSpacing", char_sp),
        ("align", pick(TEXT_ART_ALIGNS, align)),
    ]
    shadow = el(
        "hp:shadow",
        [
            ("type", pick(SHADOW_TYPES, s_type)),
            ("color", color(s_color)),
            ("offsetX", sx),
            ("offsetY", sy),
            ("alpha", 0),
        ],
    )
    return el(
        "hp:textart",
        [*head, *ref, ("text", text)],
        styled
        + pts
        + el("hp:textartPr", pr, shadow)
        + (f"<hp:outline>{''.join(outline)}</hp:outline>" if outline else "")
        + tail,
    )


def f32(v: float) -> str:
    """A single-precision value written the shortest way that reads back the same."""
    target = struct.pack("<f", v)
    for prec in range(1, 10):
        txt = f"{v:.{prec}g}"
        if struct.pack("<f", float(txt)) == target:
            break
    if "e" in txt:
        txt = f"{float(txt):f}".rstrip("0").rstrip(".")
    return "0" if txt in ("-0", "") else txt


def _f(c: Cur) -> float:
    o = c.o
    c.o += 4
    return struct.unpack_from("<f", c.d, o)[0] if o >= 0 and o + 4 <= len(c.d) else 0.0


ALIGN_STYLES = (
    "TOP_LEFT", "TOP", "TOP_RIGHT", "LEFT", "CENTER", "RIGHT", "BOTTOM_LEFT", "BOTTOM",
    "BOTTOM_RIGHT",
)  # fmt: skip
COLOR_EFFECTS = (
    "ALPHA", "ALPHA_MOD", "ALPHA_OFF", "RED", "RED_MOD", "RED_OFF", "GREEN", "GREEN_MOD",
    "GREEN_OFF", "BLUE", "BLUE_MOD", "BLUE_OFF", "HUE", "HUE_MOD", "HUE_OFF", "SAT", "SAT_MOD",
    "SAT_OFF", "LUM", "LUM_MOD", "LUM_OFF", "SHADE", "TINT", "GRAY", "COMP", "GAMMA",
    "INV_GAMMA", "INV",
)  # fmt: skip


def _effects_color(c: Cur) -> str:
    c.i32()  # colour type: 0 = RGB, the only one Hancom writes
    raw = c.d[c.o : c.o + 4].ljust(4, b"\0")
    c.skip(4)
    n = c.u32()
    inner = el("hp:rgb", [("r", raw[2]), ("g", raw[1]), ("b", raw[0])])
    i = 0
    while i < n and c.rest >= 8:
        sort, value = c.i32(), _f(c)
        inner += el("hp:effect", [("type", pick(COLOR_EFFECTS, sort % 500)), ("value", f32(value))])
        i += 1
    return el(
        "hp:effectsColor",
        [("type", "RGB"), ("schemeIdx", -1), ("systemIdx", -1), ("presetIdx", -1)],
        inner,
    )


def _picture_effects(c: Cur) -> str:
    """Picture effects (layout from hwplib): a flag DWORD, then shadow, glow (neon), soft
    edge and reflection blocks for the bits that are set."""
    if c.rest < 4:
        c.skip(4)
        return "<hp:effects/>"
    flags = c.u32()
    out = []
    if flags & 1:
        style, alpha, radius, direction, distance = c.i32(), _f(c), _f(c), _f(c), _f(c)
        sort, skew_x, skew_y, zoom_x, zoom_y, rotate = c.i32(), _f(c), _f(c), _f(c), _f(c), c.i32()
        out.append(
            el(
                "hp:shadow",
                [
                    ("style", "INSIDE" if style == 1 else "OUTSIDE"),
                    ("alpha", f32(alpha)),
                    ("radius", f32(radius)),
                    ("direction", int(direction)),
                    ("distance", f32(distance)),
                    ("alignStyle", pick(ALIGN_STYLES, sort)),
                    ("rotationStyle", 1 if rotate else 0),
                ],
                el("hp:skew", [("x", f32(skew_x)), ("y", f32(skew_y))])
                + el("hp:scale", [("x", f32(zoom_x)), ("y", f32(zoom_y))])
                + _effects_color(c),
            )
        )
    if flags & 2:
        alpha, radius = _f(c), _f(c)
        out.append(
            el("hp:glow", [("alpha", f32(alpha)), ("radius", f32(radius))], _effects_color(c))
        )
    if flags & 4:
        out.append(el("hp:softEdge", [("radius", f32(_f(c)))]))
    if flags & 8:
        style, radius, direction, distance = c.i32(), _f(c), _f(c), _f(c)
        skew_x, skew_y, zoom_x, zoom_y, rotate = _f(c), _f(c), _f(c), _f(c), c.i32()
        a0, p0, a1, p1, fade = _f(c), _f(c), _f(c), _f(c), _f(c)
        out.append(
            el(
                "hp:reflection",
                [
                    ("alignStyle", pick(ALIGN_STYLES, style)),
                    ("radius", f32(radius)),
                    ("direction", int(direction)),
                    ("distance", f32(distance)),
                    ("rotationStyle", 1 if rotate else 0),
                    ("fadeDirection", int(fade)),
                ],
                el("hp:skew", [("x", f32(skew_x)), ("y", f32(skew_y))])
                + el("hp:scale", [("x", f32(zoom_x)), ("y", f32(zoom_y))])
                + el("hp:alpha", [("start", f32(a0)), ("end", f32(a1))])
                + el("hp:pos", [("start", f32(p0)), ("end", f32(p1))]),
            )
        )
    return f"<hp:effects>{''.join(out)}</hp:effects>" if out else "<hp:effects/>"


def _ole_xml(comp, k, head, common, o, caption, comment, ctx: Context) -> str:
    rec = next((x for x in comp.children if x.tag == Tag.SHAPE_COMPONENT_OLE), None)
    r = Cur(rec.payload if rec is not None else b"")
    a, ex, ey, bin_id = r.u32(), r.i32(), r.i32(), r.u16()
    line_color, line_width, la = r.u32(), r.i32(), r.u32()
    inst = r.u32() if r.rest >= 4 else 0
    line = _line_shape_xml(line_color, line_width, la, 0)
    ole = el(
        "hp:ole",
        [
            *head,
            ("href", _shape_href(comp)),
            ("groupLevel", k.group_level),
            ("instid", inst),
            ("objectType", pick(OLE_TYPES, bits(a, 16, 6))),
            ("binaryItemIDRef", ctx.ole_ref(bin_id)),
            ("hasMoniker", bit(a, 8)),
            ("drawAspect", OLE_ASPECTS.get(bits(a, 0, 8), "CONTENT")),
            ("eqBaseLine", bits(a, 9, 7)),
        ],
        common
        + el("hc:extent", [("x", ex), ("y", ey)])
        + line
        + ((obj_placement_xml(o) + caption) if o is not None else "")
        + comment,
    )
    chart = ctx.chart_ref(bin_id) if o is not None else None
    if chart is None:
        return ole
    # Hancom 2024 writes a chart as hp:chart on its OOXML part, the OLE object for readers
    # without charts (fixture chart: the same document in both formats, #76)
    return (
        f'<hp:switch><hp:case hp:required-namespace="{_OOXML_CHART_NS}">'
        + el(
            "hp:chart",
            [*head, ("chartIDRef", chart)],
            obj_placement_xml(o) + caption + comment,
        )
        + f"</hp:case><hp:default>{ole}</hp:default></hp:switch>"
    )


_OOXML_CHART_NS = "http://www.hancom.co.kr/hwpml/2016/ooxmlchart"


def _param_set_xml(name: int, s: dict, tag: str) -> str | None:
    inner = []
    for key, v in s.items():
        if isinstance(v, str):
            inner.append(el("hp:stringParam", [("name", str(key))], esc_text(v)))
        elif isinstance(v, dict):
            x = _param_set_xml(key, v, "hp:listParam")
            if x is None:
                return None
            inner.append(x)
        else:
            return None
    return el(tag, [("cnt", len(s)), ("name", name)], "".join(inner))


def gso_xml(node: Record, ctx: Context) -> str:
    o = ObjCommon(node)
    c = Cur(node.payload, 4 + 4 * 6 + 2 * 4 + 4)
    c.i32()
    description = c.str() if c.rest >= 2 else ""
    kids = node.children
    idx = next((i for i, k in enumerate(kids) if k.tag == Tag.SHAPE_COMPONENT), -1)
    if idx < 0:
        ctx.skip("drawing object without a shape component", node)
        return ""
    comp = kids[idx]
    cap = list_groups(kids[:idx])
    cd = next((k for k in kids[:idx] if k.tag == Tag.CTRL_DATA), None)
    params = ""
    if cd is not None and len(cd.payload) >= 2:
        set_id = struct.unpack_from("<H", cd.payload)[0]
        params = _param_set_xml(set_id, read_param_set(cd.payload), "hp:parameterset") or ""
    return _shape_xml(comp, o, description, ctx, (caption_xml(cap[0], ctx) if cap else "") + params)
