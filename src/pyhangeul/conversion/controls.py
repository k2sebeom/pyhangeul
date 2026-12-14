"""Extended controls (CTRL_HEADER) → HWPX elements: section/column definitions, tables,
the common object attributes, fields, headers/footers, notes, numbers, bookmarks and the
other small controls. Drawing objects ('gso ') are in :mod:`.shapes`."""

from __future__ import annotations

import re
import struct

from ..hwp5.records import Record
from ..hwp5.tags import Tag
from ._util import (
    NUM_FORMATS,
    Cur,
    bit,
    bits,
    color,
    ctrl_id,
    el,
    esc_text,
    pick,
    read_param_set,
    sub_set,
    u32,
)
from .section import (
    Context,
    Group,
    col_pr_xml,
    file_time_text,
    list_groups,
    paragraphs_xml,
    sec_pr_xml,
)

# (xml, obj, defn): obj = an object that opens a text slot after it; defn = a section or
# column definition (what follows goes into a new run)
CtrlXml = tuple[str, bool, bool]


def control_xml(node: Record, ctx: Context) -> CtrlXml | None:
    cid = ctrl_id(node)
    if cid.startswith("%"):
        return field_begin_xml(node, cid, ctx), False, False
    if cid == "secd":
        return sec_pr_xml(node, ctx), False, True
    if cid == "cold":
        return col_pr_xml(node), False, True
    if cid == "tbl ":
        return table_xml(node, ctx), True, False
    if cid == "gso ":
        from .shapes import gso_xml

        xml = gso_xml(node, ctx)
        return (xml, True, False) if xml else None
    r = other_control_xml(cid, node, ctx)
    if r is None:
        ctx.skip(f"control {cid!r}", node)
    return r


# -- common object attributes --------------------------------------------------

VERT_RELS = ("PAPER", "PAGE", "PARA")
HORZ_RELS = ("PAPER", "PAGE", "COLUMN", "PARA")
VERT_ALIGNS = ("TOP", "CENTER", "BOTTOM", "INSIDE", "OUTSIDE")
HORZ_ALIGNS = ("LEFT", "CENTER", "RIGHT", "INSIDE", "OUTSIDE")
WIDTH_RELS = ("PAPER", "PAGE", "COLUMN", "PARA", "ABSOLUTE")
HEIGHT_RELS = ("PAPER", "PAGE", "ABSOLUTE")
TEXT_WRAPS = ("SQUARE", "TOP_AND_BOTTOM", "BEHIND_TEXT", "IN_FRONT_OF_TEXT")
TEXT_FLOWS = ("BOTH_SIDES", "LEFT_ONLY", "RIGHT_ONLY", "LARGEST_ONLY")
NUMBERING_TYPES = ("NONE", "PICTURE", "TABLE", "EQUATION")


class ObjCommon:
    __slots__ = (
        "attr",
        "height",
        "horz_offset",
        "instance_id",
        "keep_with_anchor",
        "margin",
        "vert_offset",
        "width",
        "z_order",
    )

    def __init__(self, node: Record):
        c = Cur(node.payload, 4)
        self.attr = c.u32()
        self.vert_offset, self.horz_offset = c.i32(), c.i32()
        self.width, self.height = c.u32(), c.u32()
        self.z_order = c.i32()
        self.margin = [c.i16(), c.i16(), c.i16(), c.i16()]
        self.instance_id = c.u32()
        self.keep_with_anchor = c.i32() & 1


def obj_head_attrs(o: ObjCommon) -> list:
    a = o.attr
    return [
        ("id", o.instance_id),
        ("zOrder", o.z_order),
        ("numberingType", pick(NUMBERING_TYPES, bits(a, 26, 2))),
        ("textWrap", pick(TEXT_WRAPS, bits(a, 21, 3))),
        ("textFlow", pick(TEXT_FLOWS, bits(a, 24, 2))),
        ("lock", bit(a, 30)),
        ("dropcapstyle", "None"),
    ]


def obj_placement_xml(o: ObjCommon, margin: list[int] | None = None) -> str:
    """``hp:sz``, ``hp:pos`` and ``hp:outMargin``."""
    a = o.attr
    m = margin if margin is not None else o.margin
    return (
        el(
            "hp:sz",
            [
                ("width", o.width),
                ("widthRelTo", pick(WIDTH_RELS, bits(a, 15, 3))),
                ("height", o.height),
                ("heightRelTo", pick(HEIGHT_RELS, bits(a, 18, 2))),
                ("protect", bit(a, 20)),
            ],
        )
        + el(
            "hp:pos",
            [
                ("treatAsChar", bit(a, 0)),
                ("affectLSpacing", bit(a, 2)),
                ("flowWithText", bit(a, 13)),
                ("allowOverlap", bit(a, 14)),
                ("holdAnchorAndSO", o.keep_with_anchor),
                ("vertRelTo", pick(VERT_RELS, bits(a, 3, 2))),
                ("horzRelTo", pick(HORZ_RELS, bits(a, 8, 2))),
                ("vertAlign", pick(VERT_ALIGNS, bits(a, 5, 3))),
                ("horzAlign", pick(HORZ_ALIGNS, bits(a, 10, 3))),
                ("vertOffset", u32(o.vert_offset)),
                ("horzOffset", u32(o.horz_offset)),
            ],
        )
        + el("hp:outMargin", [("left", m[0]), ("right", m[1]), ("top", m[2]), ("bottom", m[3])])
    )


# -- list headers -------------------------------------------------------------

TEXT_DIRS = ("HORIZONTAL", "VERTICAL", "VERTICALALL")
LINE_WRAPS = ("BREAK", "SQUEEZE", "KEEP")
LIST_VALIGNS = ("TOP", "CENTER", "BOTTOM")


def sub_list_attrs(data: bytes, extra: dict | None = None) -> list:
    """Common LIST_HEADER attributes → ``hp:subList`` attributes (the bits are in the upper
    16 bits of the DWORD at offset 2)."""
    a = (struct.unpack_from("<I", data, 2)[0] >> 16) if len(data) >= 6 else 0
    out = [
        ("id", ""),
        ("textDirection", pick(TEXT_DIRS, bits(a, 0, 3))),
        ("lineWrap", pick(LINE_WRAPS, bits(a, 3, 2))),
        ("vertAlign", pick(LIST_VALIGNS, bits(a, 5, 2))),
        ("linkListIDRef", 0),
        ("linkListNextIDRef", 0),
        ("textWidth", 0),
        ("textHeight", 0),
        ("hasTextRef", 0),
        ("hasNumRef", 0),
    ]
    if extra:
        out = [(k, extra.get(k, v)) for k, v in out]
    return out


CAPTION_SIDES = ("LEFT", "RIGHT", "TOP", "BOTTOM")


def caption_xml(g: Group, ctx: Context) -> str:
    c = Cur(g.head.payload, 8)
    a, width, gap, last_width = c.u32(), c.u32(), c.i16(), c.u32()
    return el(
        "hp:caption",
        [
            ("side", pick(CAPTION_SIDES, bits(a, 0, 2))),
            ("fullSz", bit(a, 2)),
            ("width", width),
            ("gap", gap),
            ("lastWidth", last_width),
        ],
        el("hp:subList", sub_list_attrs(g.head.payload), paragraphs_xml(g.paras, ctx)),
    )


# -- tables -------------------------------------------------------------------

PAGE_BREAKS = ("NONE", "TABLE", "CELL")


def _label_xml(data: Record | None) -> str:
    s = sub_set(read_param_set(data.payload), 0x242) if data is not None else None
    if not s:
        return ""

    def v(k: int) -> int:
        x = s.get(k)
        return x if isinstance(x, int) else 0

    return el(
        "hp:label",
        [
            ("topmargin", v(0x4000)),
            ("leftmargin", v(0x4001)),
            ("boxwidth", v(0x4002)),
            ("boxlength", v(0x4003)),
            ("boxmarginhor", v(0x4004)),
            ("boxmarginver", v(0x4005)),
            ("labelcols", v(0x4006)),
            ("labelrows", v(0x4007)),
            ("landscape", "NARROWLY" if v(0x4008) else "WIDELY"),
            ("pagewidth", v(0x4009)),
            ("pageheight", v(0x400A)),
        ],
    )


def table_xml(node: Record, ctx: Context) -> str:
    o = ObjCommon(node)
    kids = node.children
    t_idx = next((i for i, k in enumerate(kids) if k.tag == Tag.TABLE), -1)
    t = Cur(kids[t_idx].payload if t_idx >= 0 else b"")
    ta, rows, cols, spacing = t.u32(), t.u16(), t.u16(), t.i16()
    in_margin = [t.i16(), t.i16(), t.i16(), t.i16()]
    t.skip(2 * rows)
    border_fill = t.u16()
    zones = t.u16()
    zone_xml = []
    i = 0
    while i < zones and t.rest >= 10:
        sr, sc, er, ec, bf = t.u16(), t.u16(), t.u16(), t.u16(), t.u16()
        zone_xml.append(
            el(
                "hp:cellzone",
                [
                    ("startRowAddr", sr),
                    ("startColAddr", sc),
                    ("endRowAddr", er),
                    ("endColAddr", ec),
                    ("borderFillIDRef", bf),
                ],
            )
        )
        i += 1
    caption = list_groups(kids[:t_idx]) if t_idx >= 0 else []
    cells = list_groups(kids[t_idx + 1 :] if t_idx >= 0 else kids)
    rows_xml: list[list[str]] = []
    for g in cells:
        d = g.head.payload
        c = Cur(d, 6)
        flags = c.u16()
        col, row, cs, rs, w, hgt = c.u16(), c.u16(), c.u16(), c.u16(), c.u32(), c.u32()
        m = [c.i16(), c.i16(), c.i16(), c.i16()]
        bf = c.u16()
        name = ""
        if len(d) >= 34 + 17:
            (n,) = struct.unpack_from("<H", d, 34 + 15)
            if n and len(d) >= 34 + 17 + n * 2:
                name = d[34 + 17 : 34 + 17 + n * 2].decode("utf-16-le", "replace")
        tc = el(
            "hp:tc",
            [
                ("name", name),
                ("header", bit(flags, 2)),
                ("hasMargin", bit(flags, 0)),
                ("protect", bit(flags, 1)),
                ("editable", bit(flags, 3)),
                ("dirty", 0),
                ("borderFillIDRef", bf),
            ],
            el("hp:subList", sub_list_attrs(d), paragraphs_xml(g.paras, ctx))
            + el("hp:cellAddr", [("colAddr", col), ("rowAddr", row)])
            + el("hp:cellSpan", [("colSpan", cs), ("rowSpan", rs)])
            + el("hp:cellSz", [("width", w), ("height", hgt)])
            + el(
                "hp:cellMargin",
                [
                    ("left", u32(m[0])),
                    ("right", u32(m[1])),
                    ("top", u32(m[2])),
                    ("bottom", u32(m[3])),
                ],
            ),
        )
        while len(rows_xml) <= row:
            rows_xml.append([])
        rows_xml[row].append(tc)
    inner = (
        obj_placement_xml(o)
        + (caption_xml(caption[0], ctx) if caption else "")
        + el(
            "hp:inMargin",
            [
                ("left", in_margin[0]),
                ("right", in_margin[1]),
                ("top", in_margin[2]),
                ("bottom", in_margin[3]),
            ],
        )
        + (f"<hp:cellzoneList>{''.join(zone_xml)}</hp:cellzoneList>" if zone_xml else "")
        + "".join(f"<hp:tr>{''.join(r)}</hp:tr>" for r in rows_xml if r)
        + _label_xml(next((k for k in kids if k.tag == Tag.CTRL_DATA), None))
    )
    return el(
        "hp:tbl",
        [
            *obj_head_attrs(o),
            ("pageBreak", pick(PAGE_BREAKS, bits(ta, 0, 2))),
            ("repeatHeader", bit(ta, 2)),
            ("rowCnt", rows),
            ("colCnt", cols),
            ("cellSpacing", spacing),
            ("borderFillIDRef", border_fill),
            ("noAdjust", bit(ta, 3)),
        ],
        inner,
    )


# -- fields -------------------------------------------------------------------

FIELD_TYPES = {
    "%clk": "CLICK_HERE",
    "%hlk": "HYPERLINK",
    "%usr": "USER_INFO",
    "%fmu": "FORMULA",
    "%bmk": "BOOKMARK",
    "%dte": "DATE",
    "%ddt": "DOC_DATE",
    "%pat": "PATH",
    "%mmg": "MAILMERGE",
    "%xrf": "CROSSREF",
    "%smr": "SUMMERY",
    "%prv": "PRIVATE_INFO",
    "%toc": "TABLEOFCONTENTS",
    "%%me": "MEMO",
    "%cpr": "PRIVATE_INFO",
    "%unk": "UNKNOWN",
}
LINK_CATEGORIES = (
    "HWPHYPERLINK_TYPE_HWP",
    "HWPHYPERLINK_TYPE_URL",
    "HWPHYPERLINK_TYPE_EMAIL",
    "HWPHYPERLINK_TYPE_EX",
)
LINK_TARGETS = (
    "HWPHYPERLINK_TARGET_BOOKMARK",
    "HWPHYPERLINK_TARGET_OUTLINE",
    "HWPHYPERLINK_TARGET_TABLE",
    "HWPHYPERLINK_TARGET_FIGURE",
    "HWPHYPERLINK_TARGET_EQUATION",
    "HWPHYPERLINK_TARGET_HYPERLINK",
)
LINK_OPENS = (
    "HWPHYPERLINK_JUMP_CURRENTTAB",
    "HWPHYPERLINK_JUMP_NEWTAB",
    "HWPHYPERLINK_JUMP_NEWWINDOW",
    "HWPHYPERLINK_JUMP_DONTCARE",
)
_MEMO_FIELD_ID = 0x25256D65


def _ctrl_data_name(node: Record) -> str:
    cd = next((k for k in node.children if k.tag == Tag.CTRL_DATA), None)
    if cd is None or len(cd.payload) < 12:
        return ""
    d = cd.payload
    (n,) = struct.unpack_from("<H", d, 10)
    return d[12 : 12 + n * 2].decode("utf-16-le", "replace") if len(d) >= 12 + n * 2 else ""


def _str_param(name: str, v: str, preserve: bool = False) -> str:
    space = ' xml:space="preserve"' if preserve else ""
    return f'<hp:stringParam name="{name}"{space}>{esc_text(v)}</hp:stringParam>'


def _wstring_value(command: str, key: str) -> str:
    m = re.search(rf"{key}:wstring:(\d+):", command)
    return command[m.end() : m.end() + int(m.group(1))] if m else ""


def _int_param(name: str, v: int) -> str:
    return f'<hp:integerParam name="{name}">{v}</hp:integerParam>'


def _params(typ: str, prop: int, command: str) -> str:
    items = [_int_param("Prop", prop)]
    if typ == "BOOKMARK":
        return f'<hp:parameters cnt="1" name="">{items[0]}</hp:parameters>'
    preserve = bool(re.search(r"^\s|\s$", command))
    items.append(_str_param("Command", command, preserve))
    if typ == "CLICK_HERE":
        if "Direction:wstring:" in command:
            items.append(_str_param("Direction", _wstring_value(command, "Direction")))
        help_text = _wstring_value(command, "HelpState")
        if help_text:
            items.append(_str_param("HelpState", help_text))
    elif typ == "HYPERLINK":
        parts = re.split(r"(?<!\\);", command)

        def part(i: int, names: tuple, default: int) -> str:
            try:
                return names[int(parts[i])]
            except (IndexError, ValueError):
                return names[default]

        if parts[0]:
            items.append(_str_param("Path", re.sub(r"\\(.)", r"\1", parts[0])))
        items.append(_str_param("Category", part(1, LINK_CATEGORIES, 1)))
        items.append(_str_param("TargetType", part(2, LINK_TARGETS, 0)))
        items.append(_str_param("DocOpenType", part(3, LINK_OPENS, 0)))
    elif typ == "USER_INFO":
        items.append(_str_param("Category", command))
    elif typ == "FORMULA":
        formula, _, rest = command.partition("??")
        fmt, _, last = rest.partition(";;")
        items += [
            _str_param("Formula", formula),
            _str_param("ResultFormat", fmt),
            _str_param("LastResult", last),
        ]
    return f'<hp:parameters cnt="{len(items)}" name="">{"".join(items)}</hp:parameters>'


def _memo_field_xml(fid: int, a: int, prop: int, command: str, ctx: Context) -> str:
    parts = [*command.split("/"), "", "", "", "", "", ""]
    shape, num, low, high, author = parts[1], parts[2], parts[3], parts[4], parts[5]

    def to_int(s: str) -> int:
        try:
            return int(s)
        except ValueError:
            return 0

    n = to_int(num)
    items = [
        _int_param("Prop", prop),
        _str_param("Command", command),
        _str_param("ID", f"memo{n}"),
        _int_param("Number", n),
        _str_param("Author", author),
        _str_param("MemoShapeIDRef", shape),
        _str_param("CreateDateTime", file_time_text(u32(to_int(low)), u32(to_int(high)))),
    ]
    g = ctx.memos.get(n)
    fresh = g is not None and not g["expanded"]
    if g is not None:
        g["expanded"] = True
    sub = ""
    if g is not None:
        sub = el(
            "hp:subList",
            sub_list_attrs(g["head"].payload),
            paragraphs_xml(g["paras"], ctx) if fresh else "",
        )
    return el(
        "hp:fieldBegin",
        [
            ("id", fid),
            ("type", "MEMO"),
            ("name", ""),
            ("editable", a & 1),
            ("dirty", (a >> 15) & 1),
            ("zorder", n),
            ("fieldid", _MEMO_FIELD_ID),
        ],
        f'<hp:parameters cnt="{len(items)}" name="">{"".join(items)}</hp:parameters>' + sub,
    )


def field_begin_xml(node: Record, kind: str, ctx: Context) -> str:
    c = Cur(node.payload, 4)
    a, prop, command, fid = c.u32(), c.u8(), c.str(), c.u32()
    if kind == "%unk" and command.startswith("MEMO/"):
        ctx.fields.append((fid, _MEMO_FIELD_ID))
        return "<hp:ctrl>" + _memo_field_xml(fid, a, prop, command, ctx) + "</hp:ctrl>"
    fieldid = struct.unpack_from("<I", node.payload)[0]
    ctx.fields.append((fid, fieldid))
    typ = FIELD_TYPES.get(kind, "UNKNOWN")
    return (
        "<hp:ctrl>"
        + el(
            "hp:fieldBegin",
            [
                ("id", fid),
                ("type", typ),
                ("name", _ctrl_data_name(node)),
                ("editable", a & 1),
                ("dirty", (a >> 15) & 1),
                ("zorder", -1),
                ("fieldid", fieldid),
            ],
            _params(typ, prop, command),
        )
        + "</hp:ctrl>"
    )


def field_end_xml(ctx: Context) -> str:
    """Field end (inline control 4): pairs with the innermost open field."""
    if not ctx.fields:
        return ""
    fid, fieldid = ctx.fields.pop()
    return (
        "<hp:ctrl>" + el("hp:fieldEnd", [("beginIDRef", fid), ("fieldid", fieldid)]) + "</hp:ctrl>"
    )


# -- other controls ---------------------------------------------------------

NUM_TYPES = ("PAGE", "FOOTNOTE", "ENDNOTE", "PICTURE", "TABLE", "EQUATION", "TOTAL_PAGE")
PAGE_APPLY = ("BOTH", "EVEN", "ODD")
PAGE_NUM_POS = (
    "NONE", "TOP_LEFT", "TOP_CENTER", "TOP_RIGHT", "BOTTOM_LEFT", "BOTTOM_CENTER",
    "BOTTOM_RIGHT", "OUTSIDE_TOP", "OUTSIDE_BOTTOM", "INSIDE_TOP", "INSIDE_BOTTOM",
)  # fmt: skip
PAGE_STARTS = ("BOTH", "EVEN", "ODD")
COMPOSE_CIRCLES = (
    "CHAR", "SHAPE_CIRCLE", "SHAPE_REVERSAL_CIRCLE", "SHAPE_RECTANGLE",
    "SHAPE_REVERSAL_RECTANGLE", "SHAPE_TRIANGLE", "SHAPE_REVERSAL_TIRANGLE", "SHAPE_LIGHT",
    "SHAPE_RHOMBUS", "SHAPE_REVERSAL_RHOMBUS", "SHAPE_ROUNDED_RECTANGLE",
    "SHAPE_EMPTY_CIRCULATE_TRIANGLE", "SHAPE_THIN_CIRCULATE_TRIANGLE",
    "SHAPE_THICK_CIRCULATE_TRIANGLE",
)  # fmt: skip
DUTMAL_POS = ("TOP", "BOTTOM", "CENTER")
DUTMAL_ALIGN = ("JUSTIFY", "LEFT", "RIGHT", "CENTER", "DISTRIBUTE", "DISTRIBUTE_SPACE")


def _ch(code: int) -> str:
    return chr(code) if code else ""


def _ctrl(xml: str) -> CtrlXml:
    return f"<hp:ctrl>{xml}</hp:ctrl>", False, False


def _sub_list_xml(node: Record, ctx: Context, sized: bool) -> str:
    gs = list_groups(node.children)
    if not gs:
        return ""
    g = gs[0]
    extra = None
    if sized:
        c = Cur(g.head.payload, 8)
        extra = {
            "textWidth": c.u32(),
            "textHeight": c.u32(),
            "hasTextRef": c.u8(),
            "hasNumRef": c.u8(),
        }
    return el("hp:subList", sub_list_attrs(g.head.payload, extra), paragraphs_xml(g.paras, ctx))


def _compose_digits(text: str) -> str:
    """Circled digits in a shape-enclosed compose are written as plain digits."""
    out = []
    for c in text:
        code = ord(c)
        if 0x2460 <= code <= 0x2473:
            out.append(str(code - 0x245F))
        elif code == 0x24EA:
            out.append("0")
        else:
            return text
    return "".join(out) or text


def _compose_text(text: str, circle: int) -> str:
    """HWP 5 stores the enclosing shape glyph (or a full-width space) as the first letter;
    Hancom leaves it out of ``composeText`` (hwp2hwpx pair ``compose``)."""
    if circle or text.startswith("\u3000"):
        text = text[1:]
    return _compose_digits(text) if circle else text


def other_control_xml(cid: str, node: Record, ctx: Context) -> CtrlXml | None:
    d = node.payload
    if cid in ("head", "foot"):
        c = Cur(d, 4)
        a, serial = c.u32(), c.u32()
        return _ctrl(
            el(
                "hp:header" if cid == "head" else "hp:footer",
                [("id", serial), ("applyPageType", pick(PAGE_APPLY, bits(a, 0, 2)))],
                _sub_list_xml(node, ctx, True),
            )
        )
    if cid in ("fn  ", "en  "):
        c = Cur(d, 4)
        num, prefix, suffix = c.u32(), c.u16(), c.u16()
        flag = c.u32()
        inst = c.u32()
        a: list = [("flag", flag)] if flag else []
        a.append(("number", num & 0xFFFF))
        if num >> 16:
            a.append(("userChar", num >> 16))
        if cid == "en  " or prefix:
            a.append(("prefixChar", prefix))
        a += [("suffixChar", suffix), ("instId", inst)]
        return _ctrl(
            el("hp:footNote" if cid == "fn  " else "hp:endNote", a, _sub_list_xml(node, ctx, False))
        )
    if cid == "atno":
        c = Cur(d, 4)
        a_, num, user, prefix, suffix = c.u32(), c.u16(), c.u16(), c.u16(), c.u16()
        return _ctrl(
            el(
                "hp:autoNum",
                [("num", num), ("numType", pick(NUM_TYPES, bits(a_, 0, 4)))],
                el(
                    "hp:autoNumFormat",
                    [
                        ("type", pick(NUM_FORMATS, bits(a_, 4, 8))),
                        ("userChar", _ch(user)),
                        ("prefixChar", _ch(prefix)),
                        ("suffixChar", _ch(suffix)),
                        ("supscript", bit(a_, 12)),
                    ],
                ),
            )
        )
    if cid == "nwno":
        c = Cur(d, 4)
        a_, num = c.u32(), c.u16()
        return _ctrl(el("hp:newNum", [("num", num), ("numType", pick(NUM_TYPES, bits(a_, 0, 4)))]))
    if cid == "pgnp":
        c = Cur(d, 4)
        a_ = c.u32()
        c.skip(6)
        side = c.u16()
        return _ctrl(
            el(
                "hp:pageNum",
                [
                    ("pos", pick(PAGE_NUM_POS, bits(a_, 8, 4))),
                    ("formatType", pick(NUM_FORMATS, bits(a_, 0, 8))),
                    ("sideChar", _ch(side)),
                ],
            )
        )
    if cid == "pghd":
        a_ = Cur(d, 4).u32()
        return _ctrl(
            el(
                "hp:pageHiding",
                [
                    ("hideHeader", bit(a_, 0)),
                    ("hideFooter", bit(a_, 1)),
                    ("hideMasterPage", bit(a_, 2)),
                    ("hideBorder", bit(a_, 3)),
                    ("hideFill", bit(a_, 4)),
                    ("hidePageNum", bit(a_, 5)),
                ],
            )
        )
    if cid == "pgct":
        a_ = Cur(d, 4).u32()
        return _ctrl(el("hp:pageNumCtrl", [("pageStartsOn", pick(PAGE_STARTS, bits(a_, 0, 2)))]))
    if cid == "bokm":
        cd = next((k for k in node.children if k.tag == Tag.CTRL_DATA), None)
        name = read_param_set(cd.payload).get(0x4000) if cd is not None else None
        return _ctrl(el("hp:bookmark", [("name", name if isinstance(name, str) else "")]))
    if cid == "idxm":
        c = Cur(d, 4)
        first = c.str()
        second = c.str() if c.rest >= 2 else ""
        inner = f"<hp:firstKey>{esc_text(first)}</hp:firstKey>"
        if second:
            inner += f"<hp:secondKey>{esc_text(second)}</hp:secondKey>"
        return _ctrl(el("hp:indexmark", [], inner))
    if cid == "tcps":
        c = Cur(d, 4)
        text = c.str()
        circle, size, expansion, n = c.u8(), c.i8(), c.u8(), c.u8()
        ids = []
        i = 0
        while i < n and c.rest >= 4:
            ids.append(c.u32())
            i += 1
        return (
            el(
                "hp:compose",
                [
                    ("circleType", pick(COMPOSE_CIRCLES, circle)),
                    ("charSz", size),
                    ("composeType", "OVERLAP" if expansion else "SPREAD"),
                    ("charPrCnt", len(ids)),
                    ("composeText", _compose_text(text, circle)),
                ],
                "".join(el("hp:charPr", [("prIDRef", x)]) for x in ids),
            ),
            False,
            False,
        )
    if cid == "tdut":
        c = Cur(d, 4)
        main, sub = c.str(), c.str()
        pos, ratio, option, style, align = c.u32(), c.u32(), c.u32(), c.u32(), c.u32()
        return (
            el(
                "hp:dutmal",
                [
                    ("posType", pick(DUTMAL_POS, pos)),
                    ("szRatio", ratio),
                    ("option", option),
                    ("styleIDRef", style),
                    ("align", pick(DUTMAL_ALIGN, align)),
                ],
                f"<hp:mainText>{esc_text(main)}</hp:mainText>"
                f"<hp:subText>{esc_text(sub)}</hp:subText>",
            ),
            False,
            False,
        )
    if cid == "eqed":
        return _equation_xml(node, ctx), True, False
    if cid == "form":
        return _form_xml(node)
    if cid == "tcmt":
        return _ctrl(el("hp:hiddenComment", [], _sub_list_xml(node, ctx, False)))
    return None


FORM_KINDS = {
    "tbp+": "hp:btn",
    "tbc+": "hp:checkBtn",
    "tbr+": "hp:radioBtn",
    "boc+": "hp:comboBox",
    "tde+": "hp:edit",
}
BUTTON_VALUES = ("UNCHECKED", "CHECKED", "INDETERMINATE")
SCROLL_BARS = ("NONE", "HORIZONTAL", "VERTICAL", "BOTH")
TAB_KEYS = ("NEXT_OBJECT", "INSERT_TAB")
TEXT_ALIGNS = ("LEFT", "CENTER", "RIGHT")


def _form_props(s: str) -> dict[str, str]:
    """Form object properties: ``key:type:value`` items separated by spaces; ``wstring``
    is ``key:wstring:N:value`` and ``set`` is ``key:set:N:`` followed by its items."""
    out: dict[str, str] = {}
    i = 0
    n = len(s)

    def word() -> str:
        nonlocal i
        j = s.find(":", i)
        w = s[i:] if j < 0 else s[i:j]
        i = n if j < 0 else j + 1
        return w

    while i < n:
        while i < n and s[i] == " ":
            i += 1
        if i >= n:
            break
        key, typ = word(), word()
        if typ == "set":
            word()
            continue
        if typ == "wstring":
            try:
                k = int(word())
            except ValueError:
                break
            out[key] = s[i : i + k]
            i += k
            continue
        j = s.find(" ", i)
        j = n if j < 0 else j
        out[key] = s[i:j]
        i = j
    return out


def _form_xml(node: Record) -> CtrlXml | None:
    rec = next((k.payload for k in node.children if k.tag == Tag.FORM_OBJECT), None)
    tag = FORM_KINDS.get(rec[:4].decode("latin-1")) if rec and len(rec) >= 14 else None
    if rec is None or tag is None:
        return None
    (k,) = struct.unpack_from("<H", rec, 12)
    p = _form_props(rec[14 : 14 + k * 2].decode("utf-16-le", "replace"))

    def s(key: str) -> str:
        return p.get(key, "")

    def n(key: str) -> int:
        try:
            return int(p.get(key, "0") or 0)
        except ValueError:
            return 0

    inner = ""
    if tag == "hp:comboBox":
        own = [
            ("listBoxRows", n("ListBoxRows")),
            ("listBoxWidth", n("ListBoxWidth")),
            ("editEnable", n("EditEnable")),
            ("selectedValue", ""),
        ]
        inner = el("hp:listItem", [("displayText", ""), ("value", s("Text"))])
    elif tag == "hp:edit":
        own = [
            ("multiLine", n("MultiLine")),
            ("passwordChar", s("PasswordChar")),
            ("maxLength", n("MaxLength")),
            ("scrollBars", pick(SCROLL_BARS, n("ScrollBars"))),
            ("tabKeyBehavior", pick(TAB_KEYS, n("TabKeyBehavior"))),
            ("numOnly", n("Number")),
            ("readOnly", n("ReadOnly")),
            ("alignText", pick(TEXT_ALIGNS, n("AlignText"))),
        ]
        inner = f"<hp:text>{esc_text(s('Text'))}</hp:text>" if s("Text") else "<hp:text/>"
    elif tag == "hp:btn":  # a push button has no value or back style (hwp2hwpx pair)
        own = [
            ("caption", s("Caption")),
            ("radioGroupName", s("RadioGroupName")),
            ("triState", n("TriState")),
        ]
    else:
        own = [
            ("caption", s("Caption")),
            ("value", pick(BUTTON_VALUES, n("Value"))),
            ("radioGroupName", s("RadioGroupName")),
            ("triState", n("TriState")),
            ("backStyle", "OPAQUE" if n("BackStyle") else "TRANSPARENT"),
        ]
    xml = el(
        tag,
        [
            *own,
            ("name", s("Name")),
            ("foreColor", color(n("ForeColor"))),
            ("backColor", color(n("BackColor"))),
            ("groupName", s("GroupName")),
            ("tabStop", n("TabStop")),
            ("editable", n("Editable")),
            ("tabOrder", n("TabOrder")),
            ("enabled", n("Enabled")),
            ("borderTypeIDRef", n("BorderType")),
            ("drawFrame", n("DrawFrame")),
            ("printable", n("Printable")),
            ("command", s("Command")),
        ],
        el(
            "hp:formCharPr",
            [
                ("charPrIDRef", n("CharShapeID")),
                ("followContext", n("FollowContext")),
                ("autoSz", n("AutoSize")),
                ("wordWrap", n("WordWrap")),
            ],
        )
        + inner
        + obj_placement_xml(ObjCommon(node)),
    )
    return xml, True, False


def _equation_xml(node: Record, ctx: Context) -> str:
    o = ObjCommon(node)
    desc = Cur(node.payload, 44)
    description = desc.str() if desc.rest >= 2 else ""
    kids = node.children
    eq_idx = next((i for i, k in enumerate(kids) if k.tag == Tag.EQEDIT), -1)
    c = Cur(kids[eq_idx].payload if eq_idx >= 0 else b"")
    a, script, base_unit, text_color, base_line = c.u32(), c.str(), c.u32(), c.u32(), c.i16()
    c.u16()
    version = c.str() if c.rest >= 2 else ""
    font = c.str() if c.rest >= 2 else ""
    cap = list_groups(kids[:eq_idx]) if eq_idx >= 0 else []
    preserve = ' xml:space="preserve"' if re.search(r"^\s|\s$", script) else ""
    return el(
        "hp:equation",
        [
            *obj_head_attrs(o),
            ("version", version),
            ("baseLine", base_line),
            ("textColor", color(text_color)),
            ("baseUnit", base_unit),
            ("lineMode", "LINE" if bit(a, 0) else "CHAR"),
            ("font", font),
        ],
        obj_placement_xml(o)
        + (caption_xml(cap[0], ctx) if cap else "")
        + (f"<hp:shapeComment>{esc_text(description)}</hp:shapeComment>" if description else "")
        + f"<hp:script{preserve}>{esc_text(script)}</hp:script>",
    )
