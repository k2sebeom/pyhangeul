"""DocInfo → ``Contents/header.xml``.

Every DocInfo list (fonts, border fills, char shapes, tabs, numberings, bullets, paragraph
shapes, styles, memo shapes, track changes) is carried over in id order. The header is
written in the form Hancom 2022+ uses (xml 1.5): values whose unit changed (paragraph
margins, tab positions) get an ``hp:switch`` whose HwpUnitChar case holds HWPUNIT and whose
default branch holds the record value (records store twice HWPUNIT).
"""

from __future__ import annotations

import datetime as _dt
import struct
from collections.abc import Callable
from dataclasses import dataclass

from ..hwp5.records import Record
from ..hwp5.tags import Tag
from ._util import (
    BORDER_TYPES,
    BORDER_WIDTHS,
    LINE_SHAPES,
    NS,
    NUM_FORMATS,
    XML_DECL,
    Cur,
    bit,
    bits,
    color,
    el,
    esc_text,
    pick,
)

BinRef = Callable[[int], str]

UNIT_CASE = "http://www.hancom.co.kr/hwpml/2016/HwpUnitChar"


def unit_switch(case_xml: str, default_xml: str) -> str:
    return (
        f'<hp:switch><hp:case hp:required-namespace="{UNIT_CASE}">{case_xml}</hp:case>'
        f"<hp:default>{default_xml}</hp:default></hp:switch>"
    )


LANGS = ("HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER")
LANG_ATTRS = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")
FONT_TYPES = ("REP", "TTF", "HFT")
FONT_FAMILIES = (
    "FCAT_UNKNOWN", "FCAT_MYUNGJO", "FCAT_GOTHIC", "FCAT_SSERIF", "FCAT_BRUSHSCRIPT",
    "FCAT_DECORATIVE", "FCAT_NONRECTMJ", "FCAT_NONRECTGT",
)  # fmt: skip
SLASH_TYPES = ("NONE", "NONE", "CENTER", "CENTER_BELOW", "NONE", "NONE", "CENTER_ABOVE", "ALL")
UNDERLINE_TYPES = ("NONE", "BOTTOM", "CENTER", "TOP")
OUTLINE_TYPES = ("NONE", "SOLID", "DOT", "BOLD", "DASH", "DASH_DOT", "DASH_DOT_DOT")
SHADOW_TYPES = ("NONE", "DROP", "CONTINUOUS")
SYM_MARKS = (
    "NONE", "DOT_ABOVE", "RING_ABOVE", "TILDE", "CARON", "SIDE", "COLON", "GRAVE_ACCENT",
    "ACUTE_ACCENT", "CIRCUMFLEX", "MACRON", "HOOK_ABOVE", "DOT_BELOW",
)  # fmt: skip
TAB_TYPES = ("LEFT", "RIGHT", "CENTER", "DECIMAL")
HEAD_ALIGNS = ("LEFT", "CENTER", "RIGHT")
PARA_ALIGNS = ("JUSTIFY", "LEFT", "RIGHT", "CENTER", "DISTRIBUTE", "DISTRIBUTE_SPACE")
VERT_ALIGNS = ("BASELINE", "TOP", "CENTER", "BOTTOM")
HEADING_TYPES = ("NONE", "OUTLINE", "NUMBER", "BULLET")
LATIN_BREAKS = ("KEEP_WORD", "HYPHENATION", "BREAK_WORD")
LINE_WRAPS = ("BREAK", "SQUEEZE", "KEEP")
LINE_SPACINGS = ("PERCENT", "FIXED", "BETWEEN_LINES", "AT_LEAST")
GRADATIONS = ("LINEAR", "LINEAR", "RADIAL", "CONICAL", "SQUARE")
IMG_MODES = (
    "TILE", "TILE_HORZ_TOP", "TILE_HORZ_BOTTOM", "TILE_VERT_LEFT", "TILE_VERT_RIGHT", "TOTAL",
    "CENTER", "CENTER_TOP", "CENTER_BOTTOM", "LEFT_CENTER", "LEFT_TOP", "LEFT_BOTTOM",
    "RIGHT_CENTER", "RIGHT_TOP", "RIGHT_BOTTOM", "ZOOM",
)  # fmt: skip
IMG_EFFECTS = ("REAL_PIC", "GRAY_SCALE", "BLACK_WHITE", "PATTERN8x8")
TARGET_PROGRAMS = ("HWP201X", "HWP200X", "MS_WORD")
MEMO_TYPES = ("NOMAL", "USER_INSERT", "USER_DELETE", "USER_UPDATE")
HATCHES = ("HORIZONTAL", "VERTICAL", "BACK_SLASH", "SLASH", "CROSS", "CROSS_DIAGONAL")
_MAX_GRADATION_COLORS = 256


def img_xml(c: Cur, alpha: int, ref: BinRef) -> str:
    """Picture of a picture fill: contrast, brightness, effect, BinData id."""
    contrast, bright, effect, bin_id = c.i8(), c.i8(), c.u8(), c.u16()
    return el(
        "hc:img",
        [
            ("binaryItemIDRef", ref(bin_id) if bin_id else ""),
            ("bright", bright),
            ("contrast", contrast),
            ("effect", pick(IMG_EFFECTS, effect)),
            ("alpha", alpha),
        ],
    )


def fill_brush_xml(c: Cur, ref: BinRef) -> str:
    """Fill info (BORDER_FILL and shapes) → ``hc:fillBrush``. Fill kind DWORD (1 colour,
    2 picture, 4 gradation), the per-kind data, an extra-data length and data, then one
    alpha byte per kind present."""
    kind = c.u32()
    if not kind:
        c.skip(c.u32())
        return ""
    win_face = win_hatch = 0
    hatch_style = -1
    if kind & 1:
        win_face, win_hatch, hatch_style = c.u32(), c.u32(), c.i32()
    grad_attrs: list = []
    grad_colors: list[int] = []
    if kind & 4:
        gtype, angle, cx, cy, step, num = c.u8(), c.i32(), c.i32(), c.i32(), c.i32(), c.i32()
        n = max(0, num)
        if n > 2:
            c.skip(4 * n)
        k = min(n, max(0, c.rest // 4), _MAX_GRADATION_COLORS)
        grad_colors = [c.u32() for _ in range(k)]
        c.skip(4 * (n - k))
        grad_attrs = [
            ("type", pick(GRADATIONS, gtype)),
            ("angle", angle),
            ("centerX", cx),
            ("centerY", cy),
            ("step", step),
            ("colorNum", k),
        ]
    img_mode, img_start = 0, -1
    if kind & 2:
        img_mode = c.u8()
        img_start = c.o
        c.skip(5)
    extra = c.u32()
    step_center = 50
    if extra and kind & 4:
        step_center = c.d[c.o] if 0 <= c.o < len(c.d) else 50
    c.skip(extra)
    win_alpha = c.u8() if kind & 1 else 0
    grad_alpha = c.u8() if kind & 4 else 0
    img_alpha = c.u8() if kind & 2 else 0
    out = ["<hc:fillBrush>"]
    if kind & 1:
        a = [("faceColor", color(win_face)), ("hatchColor", color(win_hatch))]
        if hatch_style >= 0:
            a.append(("hatchStyle", pick(HATCHES, hatch_style)))
        a.append(("alpha", win_alpha))
        out.append(el("hc:winBrush", a))
    if kind & 4:
        out.append(
            el(
                "hc:gradation",
                [*grad_attrs, ("stepCenter", step_center), ("alpha", grad_alpha)],
                "".join(el("hc:color", [("value", color(v))]) for v in grad_colors),
            )
        )
    if kind & 2:
        out.append(
            el(
                "hc:imgBrush",
                [("mode", pick(IMG_MODES, img_mode))],
                img_xml(Cur(c.d, img_start), img_alpha, ref),
            )
        )
    out.append("</hc:fillBrush>")
    return "".join(out)


def _font_faces(recs: list[Record], counts: list[int]) -> str:
    k = 0
    out = []
    for li, lang in enumerate(LANGS):
        n = counts[li] if li < len(counts) else 0
        fonts = []
        for fid in range(n):
            if k >= len(recs):
                break
            c = Cur(recs[k].payload)
            k += 1
            flags = c.u8()
            face = c.str()
            inner = ""
            if flags & 0x80:
                t = c.u8()
                alt = c.str()
                inner += el(
                    "hh:substFont",
                    [
                        ("face", alt),
                        ("type", pick(FONT_TYPES, t)),
                        ("isEmbedded", 0),
                        ("binaryItemIDRef", ""),
                    ],
                )
            if flags & 0x40:
                p = [c.u8() for _ in range(10)]
                if p[0] != 0xFF:
                    # Hancom writes its default fonts with the installed weight (old 8 → 6)
                    weight = 6 if face in ("함초롬바탕", "함초롬돋움") else p[2]
                    inner += el(
                        "hh:typeInfo",
                        [
                            ("familyType", pick(FONT_FAMILIES, p[0])),
                            ("weight", weight),
                            ("proportion", p[3]),
                            ("contrast", p[4]),
                            ("strokeVariation", p[5]),
                            ("armStyle", p[6]),
                            ("letterform", p[7]),
                            ("midline", p[8]),
                            ("xHeight", p[9]),
                        ],
                    )
            fonts.append(
                el(
                    "hh:font",
                    [
                        ("id", fid),
                        ("face", face),
                        ("type", pick(FONT_TYPES, flags & 3)),
                        ("isEmbedded", 0),
                    ],
                    inner or None,
                )
            )
        out.append(el("hh:fontface", [("lang", lang), ("fontCnt", n)], "".join(fonts)))
    return el("hh:fontfaces", [("itemCnt", len(LANGS))], "".join(out))


def _border_fill(r: Record, fid: int, ref: BinRef) -> str:
    c = Cur(r.payload)
    a = c.u16()

    def side() -> list:
        t, w, col = c.u8(), c.u8(), c.u32()
        return [
            ("type", pick(BORDER_TYPES, t)),
            ("width", pick(BORDER_WIDTHS, w)),
            ("color", color(col)),
        ]

    left, right, top, bottom = side(), side(), side(), side()
    d_type, d_width, d_color = c.u8(), c.u8(), c.u32()
    slash, back = bits(a, 2, 3), bits(a, 5, 3)
    inner = (
        el(
            "hh:slash",
            [
                ("type", pick(SLASH_TYPES, slash)),
                ("Crooked", bits(a, 8, 2)),
                ("isCounter", bit(a, 11)),
            ],
        )
        + el(
            "hh:backSlash",
            [("type", pick(SLASH_TYPES, back)), ("Crooked", 0), ("isCounter", bit(a, 12))],
        )
        + el("hh:leftBorder", left)
        + el("hh:rightBorder", right)
        + el("hh:topBorder", top)
        + el("hh:bottomBorder", bottom)
    )
    if d_type:
        inner += el(
            "hh:diagonal",
            [
                ("type", pick(BORDER_TYPES, d_type)),
                ("width", pick(BORDER_WIDTHS, d_width)),
                ("color", color(d_color)),
            ],
        )
    inner += fill_brush_xml(c, ref)
    return el(
        "hh:borderFill",
        [
            ("id", fid),
            ("threeD", bit(a, 0)),
            ("shadow", bit(a, 1)),
            ("centerLine", "VERTICAL" if bit(a, 13) else "NONE"),
            ("breakCellSeparateLine", bit(a, 10)),
        ],
        inner,
    )


def _char_pr(r: Record, cid: int) -> str:
    c = Cur(r.payload)

    def lang(read) -> list:
        return [(k, read()) for k in LANG_ATTRS]

    font_ref = lang(c.u16)
    ratio = lang(c.u8)
    spacing = lang(c.i8)
    rel_sz = lang(c.u8)
    offset = lang(c.i8)
    height = c.i32()
    a = c.u32()
    shadow_x, shadow_y = c.i8(), c.i8()
    text_color, under_color, shade_color, shadow_color = c.u32(), c.u32(), c.u32(), c.u32()
    border_fill_id = c.u16() if len(r.payload) >= 70 else 0
    strike_color = c.u32() if len(r.payload) >= 74 else 0
    # Hancom writes underline kind 2 (centre) with every strikeout: no underline then. Kind 2
    # alone is a centre underline (#75).
    under = bits(a, 2, 2)
    struck = under == 2 and bits(a, 18, 3) != 0
    parts = [
        el("hh:fontRef", font_ref),
        el("hh:ratio", ratio),
        el("hh:spacing", spacing),
        el("hh:relSz", rel_sz),
        el("hh:offset", offset),
    ]
    if bit(a, 0):
        parts.append("<hh:italic/>")
    if bit(a, 1):
        parts.append("<hh:bold/>")
    parts.append(
        el(
            "hh:underline",
            [
                ("type", "NONE" if struck else pick(UNDERLINE_TYPES, under)),
                ("shape", "SOLID" if struck else pick(LINE_SHAPES, bits(a, 4, 4))),
                ("color", "#000000" if struck else color(under_color)),
            ],
        )
    )
    parts.append(
        el(
            "hh:strikeout",
            [
                ("shape", pick(LINE_SHAPES, bits(a, 26, 4)) if bits(a, 18, 3) else "NONE"),
                ("color", color(strike_color)),
            ],
        )
    )
    parts.append(el("hh:outline", [("type", pick(OUTLINE_TYPES, bits(a, 8, 3)))]))
    parts.append(
        el(
            "hh:shadow",
            [
                ("type", pick(SHADOW_TYPES, bits(a, 11, 2))),
                ("color", color(shadow_color)),
                ("offsetX", shadow_x),
                ("offsetY", shadow_y),
            ],
        )
    )
    for b, tag in ((13, "emboss"), (14, "engrave"), (15, "supscript"), (16, "subscript")):
        if bit(a, b):
            parts.append(f"<hh:{tag}/>")
    return el(
        "hh:charPr",
        [
            ("id", cid),
            ("height", height),
            ("textColor", color(text_color)),
            ("shadeColor", color(shade_color)),
            ("useFontSpace", bit(a, 25)),
            ("useKerning", bit(a, 30)),
            ("symMark", pick(SYM_MARKS, bits(a, 21, 4))),
            ("borderFillIDRef", border_fill_id),
        ],
        "".join(parts),
    )


def _tab_pr(r: Record, tid: int) -> str:
    c = Cur(r.payload)
    a = c.u32()
    n = c.i32()
    items = []
    i = 0
    while i < n and c.rest >= 8:
        pos, typ, leader = c.i32(), c.u8(), c.u8()
        c.skip(2)
        common = [("type", pick(TAB_TYPES, typ)), ("leader", pick(BORDER_TYPES, leader))]
        items.append(
            unit_switch(
                el(
                    "hh:tabItem",
                    [
                        ("pos", int(pos / 2)),
                        *common,
                        ("unit", "CHAR" if pos % 2 else "HWPUNIT"),
                    ],
                ),
                el("hh:tabItem", [("pos", pos), *common]),
            )
        )
        i += 1
    return el(
        "hh:tabPr",
        [("id", tid), ("autoTabLeft", bit(a, 0)), ("autoTabRight", bit(a, 1))],
        "".join(items) or None,
    )


def _para_head_attrs(c: Cur) -> list:
    a, width_adjust, text_offset, char_shape = c.u32(), c.i16(), c.i16(), c.u32()
    return [
        ("align", pick(HEAD_ALIGNS, bits(a, 0, 2))),
        ("useInstWidth", bit(a, 2)),
        ("autoIndent", bit(a, 3)),
        ("widthAdjust", width_adjust),
        ("textOffsetType", "HWPUNIT" if bit(a, 4) else "PERCENT"),
        ("textOffset", text_offset),
        ("numFormat", pick(NUM_FORMATS, bits(a, 5, 4))),
        ("charPrIDRef", char_shape),
        ("checkable", bit(a, 5)),
    ]


def _numbering(r: Record, nid: int) -> str:
    c = Cur(r.payload)
    heads = []
    for _ in range(7):
        heads.append((_para_head_attrs(c), c.str()))
    start = c.u16()
    starts = [c.u32() if c.rest >= 4 else 1 for _ in heads]
    if c.rest >= 3 * 14 + 12:  # levels 8-10 (Hancom 2018+)
        ext = [(_para_head_attrs(c), c.str()) for _ in range(3)]
        heads.extend(ext)
        starts.extend(c.u32() for _ in range(3))
    else:
        for _ in range(3):
            heads.append((_para_head_attrs(Cur(bytes(12))), ""))
            starts.append(1)
    inner = "".join(
        el(
            "hh:paraHead",
            [("start", starts[i] if i < len(starts) else 1), ("level", i + 1), *h],
            esc_text(fmt) if fmt else None,
        )
        for i, (h, fmt) in enumerate(heads)
    )
    return el("hh:numbering", [("id", nid), ("start", start)], inner)


def _bullet(r: Record, bid: int) -> str:
    c = Cur(r.payload)
    head = _para_head_attrs(c)
    ch = chr(c.u16())
    image_id = c.i32()
    d = r.payload
    checked = struct.unpack_from("<H", d, len(d) - 2)[0] if len(d) >= 24 else 0
    inner = el("hh:paraHead", [("level", 0), *head])
    if image_id:
        inner = el("hc:img") + inner
    a = [("id", bid), ("char", ch)]
    if checked > 0x20:
        a.append(("checkedChar", chr(checked)))
    a.append(("useImage", 1 if image_id else 0))
    return el("hh:bullet", a, inner)


def _para_pr(r: Record, pid: int) -> str:
    d = r.payload
    c = Cur(d)
    a1 = c.u32()
    left, right, indent, prev, nxt = c.i32(), c.i32(), c.i32(), c.i32(), c.i32()
    old_spacing = c.i32()
    tab_def, head_id, border_fill_id = c.u16(), c.u16(), c.u16()
    off = [c.i16(), c.i16(), c.i16(), c.i16()]
    a2 = c.u32()
    has_new = len(d) >= 54
    a3 = c.u32() if has_new else 0
    spacing = c.u32() if has_new else old_spacing
    sp_type = bits(a3, 0, 5) if has_new else bits(a1, 0, 2)
    level = c.u32() if len(d) >= 58 else bits(a1, 25, 3)
    head_type = pick(HEADING_TYPES, bits(a1, 23, 2))
    if level >= 7:
        heading = (
            '<hp:switch><hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/'
            'paragraph">'
            + el("hh:heading", [("type", head_type), ("idRef", head_id), ("level", level)])
            + "</hp:case><hp:default>"
            + el("hh:heading", [("type", "NONE"), ("idRef", 0), ("level", 0)])
            + "</hp:default></hp:switch>"
        )
    else:
        heading = el("hh:heading", [("type", head_type), ("idRef", head_id), ("level", level)])

    def margins(div: int) -> str:
        def m(tag: str, x: int) -> str:
            return el(
                tag,
                [
                    # floor, as Hancom: default -399 is case -200 (2·case + 1, #61)
                    ("value", x if div == 1 else x // div),
                    ("unit", "CHAR" if div != 1 and x % 2 else "HWPUNIT"),
                ],
            )

        return (
            "<hh:margin>"
            + m("hc:intent", indent)
            + m("hc:left", left)
            + m("hc:right", right)
            + m("hc:prev", prev)
            + m("hc:next", nxt)
            + "</hh:margin>"
        )

    def line_spacing(div: int) -> str:
        return el(
            "hh:lineSpacing",
            [
                ("type", pick(LINE_SPACINGS, sp_type)),
                ("value", spacing if sp_type == 0 or div == 1 else int(spacing / div)),
                ("unit", "HWPUNIT"),
            ],
        )

    inner = (
        el(
            "hh:align",
            [
                ("horizontal", pick(PARA_ALIGNS, bits(a1, 2, 3))),
                ("vertical", pick(VERT_ALIGNS, bits(a1, 20, 2))),
            ],
        )
        + heading
        + el(
            "hh:breakSetting",
            [
                ("breakLatinWord", pick(LATIN_BREAKS, bits(a1, 5, 2))),
                ("breakNonLatinWord", "KEEP_WORD" if bit(a1, 7) else "BREAK_WORD"),
                ("widowOrphan", bit(a1, 16)),
                ("keepWithNext", bit(a1, 17)),
                ("keepLines", bit(a1, 18)),
                ("pageBreakBefore", bit(a1, 19)),
                ("lineWrap", pick(LINE_WRAPS, bits(a2, 0, 2))),
            ],
        )
        + el("hh:autoSpacing", [("eAsianEng", bit(a2, 4)), ("eAsianNum", bit(a2, 5))])
        + unit_switch(margins(2) + line_spacing(2), margins(1) + line_spacing(1))
        + el(
            "hh:border",
            [
                ("borderFillIDRef", border_fill_id),
                ("offsetLeft", off[0]),
                ("offsetRight", off[1]),
                ("offsetTop", off[2]),
                ("offsetBottom", off[3]),
                ("connect", bit(a1, 28)),
                ("ignoreMargin", bit(a1, 29)),
            ],
        )
    )
    return el(
        "hh:paraPr",
        [
            ("id", pid),
            ("tabPrIDRef", tab_def),
            ("condense", bits(a1, 9, 7)),
            ("fontLineHeight", bit(a1, 22)),
            ("snapToGrid", bit(a1, 8)),
            ("suppressLineNumbers", bit(a2, 2)),
            ("checked", 0),
            ("textDir", "LTR" if bit(a2, 3) else "AUTO"),
        ],
        inner,
    )


def _style(r: Record, sid: int, para_ids: list[int]) -> str:
    c = Cur(r.payload)
    name, eng = c.str(), c.str()
    a, next_id, lang_id, para_shape, char_shape = c.u8(), c.u8(), c.i16(), c.u16(), c.u16()
    return el(
        "hh:style",
        [
            ("id", sid),
            ("type", "CHAR" if bits(a, 0, 2) == 1 else "PARA"),
            ("name", name),
            ("engName", eng),
            ("paraPrIDRef", para_ids[para_shape] if para_shape < len(para_ids) else para_shape),
            ("charPrIDRef", char_shape),
            ("nextStyleIDRef", next_id),
            ("langID", lang_id),
            ("lockForm", bit(a, 2)),
        ],
    )


def _memo_pr(r: Record, mid: int) -> str:
    c = Cur(r.payload)
    width, line_type, line_width = c.u32(), c.u8(), c.u8()
    line_color, fill_color, active_color, typ = c.u32(), c.u32(), c.u32(), c.u16()
    return el(
        "hh:memoPr",
        [
            ("id", mid),
            ("width", width),
            ("lineWidth", line_width),
            ("lineType", pick(BORDER_TYPES, line_type)),
            ("lineColor", color(line_color)),
            ("fillColor", color(fill_color)),
            ("activeColor", color(active_color)),
            ("memoType", pick(MEMO_TYPES, typ)),
        ],
    )


_TRACK_TYPES = {0x10: "Insert", 0x11: "Delete", 0x12: "CharShape", 0x13: "ParaShape"}


def _track_change(r: Record, tid: int, para_ids: list[int]) -> str:
    c = Cur(r.payload)
    typ, y, mo, d, h, mi = c.u32(), c.u16(), c.u16(), c.u16(), c.u16(), c.u16()
    author, n = c.u32(), c.u32()
    shape = c.u32() if n >= 4 else 0
    c.skip(max(0, n - 4))
    hide = c.u32()
    name = _TRACK_TYPES.get(typ, "UnKnown")
    try:
        when = _dt.datetime(y, mo, d, h, mi).astimezone(_dt.UTC)
        date = when.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError):
        date = ""
    a = [("type", name), ("date", date), ("authorID", author), ("hide", hide), ("id", tid)]
    if name == "CharShape":
        a.append(("charshapeID", shape))
    if name == "ParaShape":
        a.append(("parashapeID", para_ids[shape] if shape < len(para_ids) else shape))
    return el("hh:trackChange", a)


def _track_change_author(r: Record, aid: int) -> str:
    c = Cur(r.payload)
    n = c.u32()
    raw = r.payload[c.o : c.o + n * 2]
    name = raw[: len(raw) & ~1].decode("utf-16-le", "replace")
    c.skip(n * 2)
    return el("hh:trackChangeAuthor", [("name", name), ("mark", c.u32()), ("id", aid)])


@dataclass
class DocProps:
    sec_cnt: int
    begin: list[int]
    caret: tuple[int, int, int]


def doc_props(recs: list[Record]) -> DocProps:
    r = next((x for x in recs if x.tag == Tag.DOCUMENT_PROPERTIES), None)
    c = Cur(r.payload if r else b"")
    sec_cnt = c.u16()
    begin = [c.u16() for _ in range(6)]
    return DocProps(sec_cnt, begin, (c.u32(), c.u32(), c.u32()))


_SLOT = {
    Tag.BORDER_FILL: 8,
    Tag.CHAR_SHAPE: 9,
    Tag.TAB_DEF: 10,
    Tag.NUMBERING: 11,
    Tag.BULLET: 12,
    Tag.PARA_SHAPE: 13,
    Tag.STYLE: 14,
    Tag.MEMO_SHAPE: 15,
}


def id_counts(recs: list[Record]) -> list[int]:
    r = next((x for x in recs if x.tag == Tag.ID_MAPPINGS), None)
    d = r.payload if r else b""
    return list(struct.unpack_from(f"<{len(d) // 4}i", d))


def records_of(recs: list[Record], counts: list[int], tag: int) -> list[Record]:
    """One DocInfo list; ID_MAPPINGS gives its length (surplus records are not used)."""
    found = [r for r in recs if r.tag == tag]
    slot = _SLOT.get(tag, -1)
    if 0 <= slot < len(counts) and counts[slot] >= 0:
        return found[: counts[slot]]
    return found


def para_shape_ids(recs: list[Record]) -> list[int]:
    """Paragraph shape index → paraPr id. Byte-identical paragraph shapes are merged into
    the first one, as Hancom does (char shapes and border fills are not merged)."""
    seen: dict[bytes, int] = {}
    out = []
    for r in records_of(recs, id_counts(recs), Tag.PARA_SHAPE):
        out.append(seen.setdefault(r.payload, len(seen)))
    return out


def flat_docinfo(roots: list[Record]) -> list[Record]:
    out: list[Record] = []
    for r in roots:
        out.extend(r.walk())
    return out


def header_xml(recs: list[Record], link: tuple[str, int, int], ref: BinRef, sec_cnt: int) -> str:
    props = doc_props(recs)
    counts = id_counts(recs)

    def of(tag: int) -> list[Record]:
        return records_of(recs, counts, tag)

    para_ids = para_shape_ids(recs)

    def lst(name: str, items: list[str]) -> str:
        return el(name, [("itemCnt", len(items))], "".join(items)) if items else ""

    b = props.begin
    seen_para: set[int] = set()
    para_items = []
    for i, r in enumerate(of(Tag.PARA_SHAPE)):
        if para_ids[i] not in seen_para:
            seen_para.add(para_ids[i])
            para_items.append(_para_pr(r, para_ids[i]))
    ref_list = (
        _font_faces(of(Tag.FACE_NAME), counts[1:8])
        + lst(
            "hh:borderFills",
            [_border_fill(r, i + 1, ref) for i, r in enumerate(of(Tag.BORDER_FILL))],
        )
        + lst("hh:charProperties", [_char_pr(r, i) for i, r in enumerate(of(Tag.CHAR_SHAPE))])
        + lst("hh:tabProperties", [_tab_pr(r, i) for i, r in enumerate(of(Tag.TAB_DEF))])
        + lst("hh:numberings", [_numbering(r, i + 1) for i, r in enumerate(of(Tag.NUMBERING))])
        + lst("hh:bullets", [_bullet(r, i + 1) for i, r in enumerate(of(Tag.BULLET))])
        + lst("hh:paraProperties", para_items)
        + lst("hh:styles", [_style(r, i, para_ids) for i, r in enumerate(of(Tag.STYLE))])
        + lst("hh:memoProperties", [_memo_pr(r, i + 1) for i, r in enumerate(of(Tag.MEMO_SHAPE))])
        + lst(
            "hh:trackChanges",
            [
                _track_change(r, i + 1, para_ids)
                for i, r in enumerate(x for x in recs if x.tag == Tag.TRACK_CHANGE)
            ],
        )
        + lst(
            "hh:trackChangeAuthors",
            [
                _track_change_author(r, i + 1)
                for i, r in enumerate(x for x in recs if x.tag == Tag.TRACK_CHANGE_AUTHOR)
            ],
        )
    )
    compat_rec = next((x for x in recs if x.tag == Tag.COMPATIBLE_DOCUMENT), None)
    compat = Cur(compat_rec.payload).u32() if compat_rec else 0
    track_rec = next((x for x in recs if x.tag == Tag.TRACKCHANGE), None)
    track = Cur(track_rec.payload).u32() if track_rec else 56
    return (
        XML_DECL
        + f'<hh:head {NS} version="1.5" secCnt="{sec_cnt}">'
        + el(
            "hh:beginNum",
            [
                ("page", b[0]),
                ("footnote", b[1]),
                ("endnote", b[2]),
                ("pic", b[3]),
                ("tbl", b[4]),
                ("equation", b[5]),
            ],
        )
        + f"<hh:refList>{ref_list}</hh:refList>"
        + el(
            "hh:compatibleDocument",
            [("targetProgram", pick(TARGET_PROGRAMS, compat))],
            "<hh:layoutCompatibility/>",
        )
        + el(
            "hh:docOption",
            [],
            el(
                "hh:linkinfo",
                [("path", link[0]), ("pageInherit", link[1]), ("footnoteInherit", link[2])],
            ),
        )
        + el("hh:trackchageConfig", [("flags", track)])
        + "</hh:head>"
    )
