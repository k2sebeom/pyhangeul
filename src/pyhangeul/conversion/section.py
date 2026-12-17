"""BodyText sections → ``Contents/sectionN.xml`` (and master pages).

Each paragraph's text is cut into runs at the char shape boundaries (PARA_CHAR_SHAPE).
An extended control character (8 WCHARs) takes the paragraph's next CTRL_HEADER child and
becomes an element in its place. Inline controls (tab, field end, title mark) and char
controls (line break, non-breaking/fixed-width space, hyphen) live inside ``hp:t``; objects
(tables, pictures, shapes, equations) are siblings of ``hp:t`` in the run. PARA_LINE_SEG
becomes ``hp:linesegarray``.
"""

from __future__ import annotations

import bisect
import datetime as _dt
import struct
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from ..hwp5.records import Record
from ..hwp5.tags import Tag
from ._util import (
    BORDER_TYPES,
    BORDER_WIDTHS,
    NS,
    NUM_FORMATS,
    XML_DECL,
    Cur,
    attrs,
    bit,
    bits,
    color,
    el,
    esc_text,
    pick,
    read_param_set,
    sub_set,
)
from .header import GRADATIONS

CHAR_CTRL = frozenset((0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31))
INLINE_CTRL = frozenset((4, 5, 6, 7, 8, 9, 19, 20))


@dataclass
class Group:
    """A LIST_HEADER and the paragraphs that follow it as its siblings."""

    head: Record
    paras: list[Record]


def list_groups(kids: list[Record]) -> list[Group]:
    out: list[Group] = []
    for k in kids:
        if k.tag == Tag.LIST_HEADER:
            out.append(Group(k, []))
        elif k.tag == Tag.PARA_HEADER and out:
            out[-1].paras.append(k)
    return out


@dataclass
class Context:
    """State shared while one document is converted."""

    memo_shapes: int
    para_ids: list[int]
    bin_ref: Callable[[int], str]
    ole_ref: Callable[[int], str]
    # the OOXML chart part (``Chart/chartN.xml``) of a chart OLE item, or None (#76)
    chart_ref: Callable[[int], str | None] = lambda _bin_id: None
    fields: list[tuple[int, int]] = field(default_factory=list)
    master_pages: list[str] = field(default_factory=list)
    tail_masters: list[Group] = field(default_factory=list)
    linked_paras: dict[int, list[Record]] = field(default_factory=dict)
    memos: dict[int, dict] = field(default_factory=dict)
    track_marks: int = 0
    skipped: Counter = field(default_factory=Counter)
    lost_text: Counter = field(default_factory=Counter)

    def skip(self, what: str, rec: Record | None = None) -> None:
        """Record a control that could not be converted (and whether text went with it)."""
        self.skipped[what] += 1
        if rec is not None and any(r.tag == Tag.PARA_TEXT for r in rec.walk()):
            self.lost_text[what] += 1


def paragraphs_xml(nodes: list[Record], ctx: Context) -> str:
    return "".join(paragraph_xml(n, ctx) for n in nodes if n.tag == Tag.PARA_HEADER)


# -- tokens ------------------------------------------------------------------


class Tok:
    __slots__ = ("cs", "defn", "end", "fresh", "kind", "mark", "obj", "pos", "s", "track")

    def __init__(self, pos: int, kind: str, s: str, **kw):
        self.pos = pos
        self.kind = kind  # "text" | "inline" | "ctrl"
        self.s = s  # text, or the element's XML
        self.cs = None
        self.fresh = kw.get("fresh", False)
        self.mark = kw.get("mark", False)
        self.track = kw.get("track", False)
        self.end = kw.get("end", -1)
        self.obj = kw.get("obj", False)
        self.defn = kw.get("defn", False)


_TRACK_RANGES = {0x10: "insert", 0x11: "delete"}
_TRACK_CHAR_SHAPE, _TRACK_PARA_SHAPE = 0x12, 0x13
MARKPEN_END = "<hp:markpenEnd/>"


@dataclass
class _Range:
    name: str
    tc: int
    paraend: int
    id: int = 0


@dataclass
class _Ranges:
    marks: dict = field(default_factory=dict)
    styles: list = field(default_factory=list)
    char_tc: list = field(default_factory=list)
    para_tc: int = 0


def _range_tags(node: Record | None, cr_pos: int) -> _Ranges:
    """PARA_RANGE_TAG: highlighter (kind 2) → marks before characters, char styles (kind 1)
    → [start, end, style], track changes → begin/end marks, charTcId, paraTcId."""
    out = _Ranges()
    if node is None:
        return out

    def add(pos: int, xml, first: bool) -> None:
        lst = out.marks.setdefault(pos, [])
        if first:
            lst.insert(0, xml)
        else:
            lst.append(xml)

    d = node.payload
    for o in range(0, len(d) - 11, 12):
        start, end, tag = struct.unpack_from("<III", d, o)
        if end <= start:
            continue
        kind, data = tag >> 24, tag & 0xFFFFFF
        if kind == 1:
            out.styles.append((start, end, data))
        if kind == _TRACK_CHAR_SHAPE:
            out.char_tc.append((start, end, data))
        if kind == _TRACK_PARA_SHAPE:
            out.para_tc = data
        if kind in _TRACK_RANGES:
            rng = _Range(_TRACK_RANGES[kind], data, 1 if end > cr_pos else 0)
            add(start, (rng, True), False)
            add(end, (rng, False), True)
        if kind != 2:
            continue
        add(start, el("hp:markpenBegin", [("color", color(data))]), False)
        add(end, MARKPEN_END, True)
    return out


def _first_cover(ranges: list, positions: list[int]) -> list:
    """For each position, the value of the first range (in record order) covering it."""
    if not ranges:
        return [None] * len(positions)
    ps = sorted(set(positions))
    nxt = list(range(len(ps) + 1))

    def free(i: int) -> int:
        while nxt[i] != i:
            nxt[i] = nxt[nxt[i]]
            i = nxt[i]
        return i

    vals: dict[int, int] = {}
    for s, e, v in ranges:
        i = free(bisect.bisect_left(ps, s))
        stop = bisect.bisect_left(ps, e)
        while i < stop:
            vals[ps[i]] = v
            nxt[i] = i + 1
            i = free(i + 1)
    return [vals.get(p) for p in positions]


def _mark_tok(pos: int, m, ctx: Context) -> Tok:
    if isinstance(m, str):
        if m == MARKPEN_END:
            return Tok(pos - 1, "inline", m, mark=True, end=pos)
        return Tok(pos, "inline", m, mark=True)
    rng, begin = m
    if begin:
        ctx.track_marks += 1
        rng.id = ctx.track_marks
        xml = el(f"hp:{rng.name}Begin", [("Id", rng.id), ("TcId", rng.tc)])
        return Tok(pos, "inline", xml, track=True)
    xml = el(f"hp:{rng.name}End", [("Id", rng.id), ("TcId", rng.tc), ("paraend", rng.paraend)])
    return Tok(pos - 1, "inline", xml, track=True, end=pos)


def _tokenize(text: bytes, ctrls: list[Record], ctx: Context, cuts: set, marks: dict) -> list[Tok]:
    from .controls import control_xml, field_end_xml

    toks: list[Tok] = []
    n = len(text) // 2
    units = struct.unpack(f"<{n}H", text[: n * 2])
    ci = 0
    buf_start = -1

    def flush(i: int) -> None:
        nonlocal buf_start
        if buf_start >= 0:
            s = text[buf_start * 2 : i * 2].decode("utf-16-le", "surrogatepass")
            toks.append(Tok(buf_start, "text", s))
            buf_start = -1

    i = 0
    while i < n:
        c = units[i]
        if i in cuts:
            flush(i)
        mk = marks.get(i)
        if mk:
            flush(i)
            for m in mk:
                toks.append(_mark_tok(i, m, ctx))
        if c >= 32:
            if buf_start < 0:
                buf_start = i
            i += 1
            continue
        flush(i)
        if c in CHAR_CTRL:
            if c == 10:
                toks.append(Tok(i, "inline", "<hp:lineBreak/>"))
            elif c == 24:
                toks.append(Tok(i, "inline", "<hp:hypen/>"))  # Hancom's spelling
            elif c == 30:
                toks.append(Tok(i, "inline", "<hp:nbSpace/>"))
            elif c == 31:
                toks.append(Tok(i, "inline", "<hp:fwSpace/>"))
            i += 1
            continue
        data = text[i * 2 + 2 : i * 2 + 14]
        if c in INLINE_CTRL:
            if c == 9:
                d = Cur(data)
                width, leader, typ = d.u32(), d.u8(), d.u8()
                toks.append(
                    Tok(
                        i,
                        "inline",
                        el("hp:tab", [("width", width), ("leader", leader), ("type", typ)]),
                    )
                )
            elif c == 4:
                toks.append(Tok(i, "ctrl", field_end_xml(ctx)))
            elif c == 8:
                toks.append(Tok(i, "inline", el("hp:titleMark", [("ignore", 1)])))
            i += 8
            continue
        node = ctrls[ci] if ci < len(ctrls) else None
        ci += 1
        if node is not None:
            r = control_xml(node, ctx)
            if r is not None:
                xml, obj, defn = r
                toks.append(Tok(i, "ctrl", xml, obj=obj, defn=defn))
        else:
            ctx.skip(f"control character {c} without a control record")
        i += 8
    flush(n)

    def opens(m) -> bool:
        return m != MARKPEN_END if isinstance(m, str) else m[1]

    for pos, lst in marks.items():
        if pos >= n:
            for m in lst:
                toks.append(_mark_tok(n if n > 0 or opens(m) else 1, m, ctx))
    # An empty text slot after each control (Hancom writes <hp:t/> there), unless
    # something follows right after it.
    fill: dict[int, Tok] = {}
    for k, o in enumerate(toks):
        if o.kind != "ctrl":
            continue
        j = k + 1
        while (
            j < len(toks)
            and toks[j].kind == "inline"
            and toks[j].track
            and toks[j].pos <= o.pos + 8
        ):
            j += 1
        if j >= len(toks) or toks[j].pos != o.pos + 8:
            fill[j] = Tok(o.pos + 8, "text", "", fresh=j > k + 1)
    if not fill:
        return toks
    out: list[Tok] = []
    for k in range(len(toks) + 1):
        f = fill.get(k)
        if f is not None:
            out.append(f)
        if k < len(toks):
            out.append(toks[k])
    return out


def _run_xml(char_shape: int, toks: list[Tok], tc_id) -> str:
    run_attrs = [("charPrIDRef", char_shape)]
    if tc_id:
        run_attrs.append(("charTcId", tc_id))
    empty = el("hp:run", run_attrs)
    if not toks:
        return empty
    opening = f"<hp:run{attrs(run_attrs)}>"
    out: list[str] = []
    t: list[str] | None = None
    tcs = None

    def close_t() -> None:
        nonlocal t
        if t is not None:
            a = "" if tcs is None else f' charStyleIDRef="{tcs}"'
            body = "".join(t)
            out.append(f"<hp:t{a}>{body}</hp:t>" if body else f"<hp:t{a}/>")
        t = None

    for i, k in enumerate(toks):
        if k.kind == "text" and k.fresh:
            close_t()
        if k.kind != "ctrl" and t is not None and k.cs != tcs:
            close_t()
        if k.kind != "ctrl" and t is None:
            tcs = k.cs
        if k.kind == "text":
            if t is None:
                t = []
            t.append(esc_text(k.s))
        elif k.kind == "inline" and k.mark and i + 1 < len(toks) and toks[i + 1].kind == "ctrl":
            close_t()
            out.append(k.s)
        elif k.kind == "inline":
            if t is None:
                t = []
            t.append(k.s)
        else:
            close_t()
            out.append(k.s)
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            if k.defn and not (nxt is not None and nxt.kind == "ctrl" and nxt.defn):
                out.append("</hp:run>" + opening)
    close_t()
    return (opening + "".join(out) + "</hp:run>").replace(f"{opening}</hp:run>", empty)


def paragraph_xml(p: Record, ctx: Context) -> str:
    h = Cur(p.payload)
    n_chars = h.u32() & 0x7FFFFFFF
    h.u32()
    para_shape, style_id, breaks = h.u16(), h.u8(), h.u8()
    h.skip(6)
    instance_id = h.u32() if len(p.payload) >= 22 else 0
    merged = h.u16() if len(p.payload) >= 24 else 0

    text = b"".join(k.payload for k in p.children if k.tag == Tag.PARA_TEXT)
    cr_pos = len(text) // 2 - 1
    runs: list[list[int]] = []
    cs_node = next((k for k in p.children if k.tag == Tag.PARA_CHAR_SHAPE), None)
    if cs_node is not None:
        d = cs_node.payload
        for o in range(0, len(d) - 7, 8):
            pos, cid = struct.unpack_from("<II", d, o)
            if not runs or runs[-1][1] != cid or pos >= cr_pos:
                runs.append([pos, cid])
    if not runs:
        runs.append([0, 0])
    ctrls = [k for k in p.children if k.tag == Tag.CTRL_HEADER]
    ranges = _range_tags(next((k for k in p.children if k.tag == Tag.PARA_RANGE_TAG), None), cr_pos)
    cuts = {r[0] for r in runs}
    for s, e, _ in ranges.styles:
        cuts.add(s)
        cuts.add(e)
    toks = _tokenize(text, ctrls, ctx, cuts, ranges.marks)
    styled = [k for k in toks if k.kind != "ctrl"]
    if ranges.styles:
        for k, v in zip(styled, _first_cover(ranges.styles, [k.pos for k in styled]), strict=True):
            k.cs = v

    end = max(len(text) // 2, n_chars)
    has_ctrl = any(t.kind == "ctrl" for t in toks)
    last_end = -1
    for k in toks:
        if k.kind == "inline" and k.end > last_end:
            last_end = k.end
    starts = [r[0] for r in runs]
    for i in range(1, len(starts)):
        starts[i] = max(starts[i], starts[i - 1])
    segs: list[list[Tok]] = [[] for _ in runs]
    for k in toks:
        lo = bisect.bisect_right(starts, k.pos)
        if lo > 0 and (lo < len(starts) or k.pos < end):
            segs[lo - 1].append(k)
    char_tc = _first_cover(ranges.char_tc, starts)
    style_to_cr = cr_pos > 0 and any(r[1] == cr_pos for r in ranges.styles)
    body = []
    for i, run in enumerate(runs):
        frm = starts[i]
        seg = segs[i]
        if not seg and i > 0 and frm >= cr_pos and (has_ctrl or last_end >= frm):
            seg = [Tok(frm, "text", "")]
        last = seg[-1] if seg else None
        if (
            style_to_cr
            and frm <= cr_pos
            and (i + 1 >= len(runs) or starts[i + 1] > cr_pos)
            and last is not None
            and last.kind != "ctrl"
            and last.cs is not None
        ):
            seg = [*seg, Tok(cr_pos, "text", "")]
        body.append(_run_xml(run[1], seg, char_tc[i]))

    ls = next((k for k in p.children if k.tag == Tag.PARA_LINE_SEG), None)
    if ls is not None:
        d = ls.payload
        segs_xml = []
        for o in range(0, len(d) - 35, 36):
            v = struct.unpack_from("<IiiiiiiiI", d, o)
            segs_xml.append(
                f'<hp:lineseg textpos="{v[0]}" vertpos="{v[1]}" vertsize="{v[2]}" '
                f'textheight="{v[3]}" baseline="{v[4]}" spacing="{v[5]}" horzpos="{v[6]}" '
                f'horzsize="{v[7]}" flags="{v[8]}"/>'
            )
        body.append(f"<hp:linesegarray>{''.join(segs_xml)}</hp:linesegarray>")
    pa = [
        ("id", instance_id),
        ("paraPrIDRef", ctx.para_ids[para_shape] if para_shape < len(ctx.para_ids) else para_shape),
        ("styleIDRef", style_id),
        ("pageBreak", bit(breaks, 2)),
        ("columnBreak", bit(breaks, 3)),
        ("merged", merged),
    ]
    if ranges.para_tc:
        pa.append(("paraTcId", ranges.para_tc))
    return el("hp:p", pa, "".join(body))


def section_xml(top: list[Record], ctx: Context) -> str:
    paras = [n for n in top if n.tag == Tag.PARA_HEADER]
    last = paras[-1] if paras else None
    # Extended master pages (last page, chosen page) close the section: LIST_HEADERs under
    # the last paragraph with a non-zero text width or height.
    ctx.tail_masters = []
    if last is not None:
        for g in list_groups(last.children):
            d = g.head.payload
            if len(d) >= 20 and (
                struct.unpack_from("<I", d, 8)[0] or struct.unpack_from("<I", d, 12)[0]
            ):
                ctx.tail_masters.append(g)
    ctx.linked_paras = _split_linked_boxes(top)
    ctx.memos = {}
    memo = -1
    for k in last.children if last is not None else []:
        if k.tag == Tag.MEMO_LIST:
            memo = struct.unpack_from("<I", k.payload)[0] if len(k.payload) >= 4 else -1
        elif k.tag == Tag.LIST_HEADER:
            if memo >= 0 and len(k.payload) < 20:
                ctx.memos[memo] = {"head": k, "paras": [], "expanded": False}
            else:
                memo = -1
        elif k.tag == Tag.PARA_HEADER and memo >= 0 and memo in ctx.memos:
            ctx.memos[memo]["paras"].append(k)
    return XML_DECL + f"<hs:sec {NS}>" + paragraphs_xml(top, ctx) + "</hs:sec>"


# -- section and column definitions -------------------------------------------

NOTE_PLACES = ("EACH_COLUMN", "MERGED_COLUMN", "RIGHT_MOST_COLUMN")
END_PLACES = ("END_OF_DOCUMENT", "END_OF_SECTION")
NOTE_NUMBERING = ("CONTINUOUS", "ON_SECTION", "ON_PAGE")
PAGE_STARTS = ("BOTH", "EVEN", "ODD")
GUTTERS = ("LEFT_ONLY", "LEFT_RIGHT", "TOP_BOTTOM")
FILL_AREAS = ("PAPER", "PAGE", "BORDER")
PAGE_BORDER_TYPES = ("BOTH", "EVEN", "ODD")
COL_TYPES = ("NEWSPAPER", "BALANCED_NEWSPAPER", "PARALLEL")
COL_LAYOUTS = ("LEFT", "RIGHT", "MIRROR")
MASTER_KINDS = ("BOTH", "EVEN", "ODD")


def ch(code: int) -> str:
    return chr(code) if code else ""


def _note_pr_xml(name: str, data: bytes, end_note: bool) -> str:
    c = Cur(data)
    a = c.u32()
    user, prefix, suffix, start = c.u16(), c.u16(), c.u16(), c.u16()
    length = c.i32()
    above, below, between = c.i16(), c.i16(), c.i16()
    line_type, line_width, line_color = c.u8(), c.u8(), c.u32()
    return el(
        name,
        [],
        el(
            "hp:autoNumFormat",
            [
                ("type", pick(NUM_FORMATS, bits(a, 0, 8))),
                ("userChar", ch(user)),
                ("prefixChar", ch(prefix)),
                ("suffixChar", ch(suffix)),
                ("supscript", bit(a, 12)),
            ],
        )
        + el(
            "hp:noteLine",
            [
                ("length", length),
                ("type", pick(BORDER_TYPES, line_type)),
                ("width", pick(BORDER_WIDTHS, line_width)),
                ("color", color(line_color)),
            ],
        )
        + el(
            "hp:noteSpacing",
            [("betweenNotes", between), ("belowLine", below), ("aboveLine", above)],
        )
        + el("hp:numbering", [("type", pick(NOTE_NUMBERING, bits(a, 10, 2))), ("newNum", start)])
        + el(
            "hp:placement",
            [
                (
                    "place",
                    pick(END_PLACES, bits(a, 8, 2))
                    if end_note
                    else pick(NOTE_PLACES, bits(a, 8, 2)),
                ),
                ("beneathText", bit(a, 13)),
            ],
        ),
    )


def sec_pr_xml(node: Record, ctx: Context) -> str:
    c = Cur(node.payload, 4)
    a = c.u32()
    space_columns, line_grid, char_grid = c.i16(), c.i16(), c.i16()
    tab_stop = c.u32()
    outline, page, pic, tbl, eq = c.u16(), c.u16(), c.u16(), c.u16(), c.u16()
    vis_border = "HIDE_FIRST" if bit(a, 3) else "SHOW_FIRST" if bit(a, 8) else "SHOW_ALL"
    vis_fill = "HIDE_FIRST" if bit(a, 4) else "SHOW_FIRST" if bit(a, 9) else "SHOW_ALL"
    inner = [
        el(
            "hp:grid",
            [("lineGrid", line_grid), ("charGrid", char_grid), ("wonggojiFormat", bit(a, 22))],
        ),
        el(
            "hp:startNum",
            [
                ("pageStartsOn", pick(PAGE_STARTS, bits(a, 20, 2))),
                ("page", page),
                ("pic", pic),
                ("tbl", tbl),
                ("equation", eq),
            ],
        ),
        el(
            "hp:visibility",
            [
                ("hideFirstHeader", bit(a, 0)),
                ("hideFirstFooter", bit(a, 1)),
                ("hideFirstMasterPage", bit(a, 2)),
                ("border", vis_border),
                ("fill", vis_fill),
                ("hideFirstPageNum", bit(a, 5)),
                ("hideFirstEmptyLine", bit(a, 19)),
                ("showLineNumber", bit(a, 6)),
            ],
        ),
        el(
            "hp:lineNumberShape",
            [("restartType", 0), ("countBy", 0), ("distance", 0), ("startNumber", 0)],
        ),
    ]
    kinds = [k for i, k in enumerate(MASTER_KINDS) if bit(a, 29 + i)]
    masters = [
        _master_page_ref(g, kinds[i] if i < len(kinds) else "BOTH", 0, ctx)
        for i, g in enumerate(list_groups(node.children))
    ]
    for g in ctx.tail_masters:
        ext = struct.unpack_from("<H", g.head.payload, 18)[0]
        if ext > 3:
            masters.append(_master_page_ref(g, "OPTIONAL_PAGE", ext - 3, ctx))
        else:
            masters.append(_master_page_ref(g, "LAST_PAGE", 0, ctx))
    ctx.tail_masters = []
    notes = borders = 0
    for k in node.children:
        d = k.payload
        if k.tag == Tag.PAGE_DEF:
            p = Cur(d)
            w, hgt, lft, rgt, top, bot, hd, ft, gut, pa = (p.u32() for _ in range(10))
            inner.append(
                el(
                    "hp:pagePr",
                    [
                        ("landscape", "NARROWLY" if bit(pa, 0) else "WIDELY"),
                        ("width", w),
                        ("height", hgt),
                        ("gutterType", pick(GUTTERS, bits(pa, 1, 2))),
                    ],
                    el(
                        "hp:margin",
                        [
                            ("header", hd),
                            ("footer", ft),
                            ("gutter", gut),
                            ("left", lft),
                            ("right", rgt),
                            ("top", top),
                            ("bottom", bot),
                        ],
                    ),
                )
            )
        elif k.tag == Tag.FOOTNOTE_SHAPE:
            inner.append(_note_pr_xml("hp:endNotePr" if notes else "hp:footNotePr", d, notes > 0))
            notes += 1
        elif k.tag == Tag.PAGE_BORDER_FILL:
            p = Cur(d)
            pa, lft, rgt, top, bot, bf = p.u32(), p.i16(), p.i16(), p.i16(), p.i16(), p.u16()
            inner.append(
                el(
                    "hp:pageBorderFill",
                    [
                        ("type", pick(PAGE_BORDER_TYPES, borders)),
                        ("borderFillIDRef", bf),
                        ("textBorder", "PAPER" if bit(pa, 0) else "CONTENT"),
                        ("headerInside", bit(pa, 1)),
                        ("footerInside", bit(pa, 2)),
                        ("fillArea", pick(FILL_AREAS, bits(pa, 3, 2))),
                    ],
                    el("hp:offset", [("left", lft), ("right", rgt), ("top", top), ("bottom", bot)]),
                )
            )
            borders += 1
    data = next((k for k in node.children if k.tag == Tag.CTRL_DATA), None)
    if len(node.payload) >= 38:
        memo_shape = struct.unpack_from("<I", node.payload, 34)[0]
    else:
        memo_shape = 1 if ctx.memo_shapes else 0
    return el(
        "hp:secPr",
        [
            ("id", ""),
            ("textDirection", "VERTICAL" if bits(a, 16, 3) else "HORIZONTAL"),
            ("spaceColumns", space_columns),
            ("tabStop", tab_stop),
            ("tabStopVal", int(tab_stop / 2)),
            ("tabStopUnit", "CHAR" if tab_stop % 2 else "HWPUNIT"),
            ("outlineShapeIDRef", outline),
            ("memoShapeIDRef", memo_shape),
            ("textVerticalWidthHead", 0),
            ("masterPageCnt", len(masters)),
        ],
        "".join(inner) + "".join(masters) + (_presentation_xml(data.payload) if data else ""),
    )


def _presentation_xml(data: bytes) -> str:
    """Presentation settings of the section parameter set; only the default form."""
    p = sub_set(read_param_set(data), 0x219)
    fill = sub_set(p, 0x266)
    if not p or not fill or p.get(0x4000) or p.get(0x4005) or fill.get(0x4001) != 4:
        return ""

    def num(v) -> int:
        return v if isinstance(v, int) else 0

    arr = fill.get(0x4008)
    colors = arr[: num(fill.get(0x4007))] if isinstance(arr, list) else []
    return el(
        "hp:presentation",
        [
            ("effect", "none"),
            ("soundIDRef", ""),
            ("invertText", num(p.get(0x4002))),
            ("autoshow", num(p.get(0x4003))),
            ("showtime", num(p.get(0x4004))),
            ("applyto", "WholeDoc"),
        ],
        "<hc:fillBrush>"
        + el(
            "hc:gradation",
            [
                ("type", pick(GRADATIONS, num(fill.get(0x4002)))),
                ("angle", num(fill.get(0x4003))),
                ("centerX", num(fill.get(0x4004))),
                ("centerY", num(fill.get(0x4005))),
                ("step", num(fill.get(0x4006))),
                ("colorNum", len(colors)),
                ("stepCenter", num(fill.get(0x400A))),
                ("alpha", 0),
            ],
            "".join(el("hc:color", [("value", color(v))]) for v in colors),
        )
        + "</hc:fillBrush>",
    )


def _split_linked_boxes(top: list[Record]) -> dict[int, list[Record]]:
    """Linked text boxes: HWP keeps the whole chain's text in the first box and lets the line
    cache flow it on; Hancom does not reflow HWPX chains, so the paragraphs are split where
    the vertical position jumps back, one part per box in chain order."""
    boxes: dict[int, tuple[int, list[Record]]] = {}

    def walk(nodes: list[Record]) -> None:
        for n in nodes:
            if n.tag == Tag.SHAPE_COMPONENT:
                gs = list_groups(n.children)
                if gs:
                    d = gs[0].head.payload
                    if len(d) >= 28:
                        lid, nxt = struct.unpack_from("<II", d, 20)
                        if lid:
                            boxes[lid] = (nxt, gs[0].paras)
            walk(n.children)

    walk(top)
    out: dict[int, list[Record]] = {}
    if not boxes:
        return out
    nexts = {b[0] for b in boxes.values()}

    def vpos(p: Record, last: bool) -> int:
        ls = next((k for k in p.children if k.tag == Tag.PARA_LINE_SEG), None)
        if ls is None or len(ls.payload) < 36:
            return -1
        idx = (len(ls.payload) // 36 - 1) if last else 0
        return struct.unpack_from("<i", ls.payload, idx * 36 + 4)[0]

    for lid, (nxt, paras) in boxes.items():
        if lid in nexts or not nxt:
            continue
        chain = [lid]
        seen = {lid}
        n = nxt
        while n and n in boxes and n not in seen:
            chain.append(n)
            seen.add(n)
            n = boxes[n][0]
        k = 0
        parts: list[list[Record]] = [[]]
        for i, p in enumerate(paras):
            if i > 0 and k + 1 < len(chain) and 0 <= vpos(p, False) < vpos(paras[i - 1], True):
                k += 1
                parts.append([])
            parts[k].append(p)
        if len(parts) < 2:
            continue
        for i, cid in enumerate(chain):
            if i < len(parts) and parts[i]:
                out[cid] = parts[i]
    return out


def _master_page_ref(g: Group, kind: str, page_number: int, ctx: Context) -> str:
    from .controls import sub_list_attrs

    d = g.head.payload
    c = Cur(d, 8)
    size = {
        "textWidth": c.u32(),
        "textHeight": c.u32(),
        "hasTextRef": c.u8(),
        "hasNumRef": c.u8(),
    }
    mid = f"masterpage{len(ctx.master_pages)}"
    sub = [(k, size.get(k, v)) for k, v in sub_list_attrs(d)]
    ctx.master_pages.append(
        XML_DECL
        + f'<masterPage {NS} id="{mid}" type="{kind}" pageNumber="{page_number}" '
        + 'pageDuplicate="0" pageFront="0">'
        + el("hp:subList", sub, paragraphs_xml(g.paras, ctx))
        + "</masterPage>"
    )
    return el("hp:masterPage", [("idRef", mid)])


def col_pr_xml(node: Record) -> str:
    c = Cur(node.payload, 4)
    a = c.u16()
    count, same = bits(a, 2, 8), bit(a, 12)
    gap = 0
    sizes = []
    if not same and count > 1:
        c.u16()
        sizes = [(c.i16(), c.i16()) for _ in range(count)]
    else:
        gap = c.i16()
        c.u16()
    line_type, line_width, line_color = c.u8(), c.u8(), c.u32()
    inner = ""
    if line_type:
        inner += el(
            "hp:colLine",
            [
                ("type", pick(BORDER_TYPES, line_type)),
                ("width", pick(BORDER_WIDTHS, line_width)),
                ("color", color(line_color)),
            ],
        )
    for w, g in sizes:
        inner += el("hp:colSz", [("width", w), ("gap", g)])
    return (
        "<hp:ctrl>"
        + el(
            "hp:colPr",
            [
                ("id", ""),
                ("type", pick(COL_TYPES, bits(a, 0, 2))),
                ("layout", pick(COL_LAYOUTS, bits(a, 10, 2))),
                ("colCount", count),
                ("sameSz", same),
                ("sameGap", gap),
            ],
            inner or None,
        )
        + "</hp:ctrl>"
    )


def file_time_text(low: int, high: int) -> str:
    """FILETIME (100 ns since 1601) as Hancom writes it in HWPX (local time, 'Z' suffix)."""
    ms = ((high << 32) + low) // 10000 - 11644473600000
    try:
        d = _dt.datetime.fromtimestamp(ms / 1000)
    except (OverflowError, OSError, ValueError):
        return ""
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")
