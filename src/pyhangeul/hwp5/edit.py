"""Paragraph rewriting for HWP 5.

A paragraph is converted into a flat list of :class:`Token` (text pieces and
control characters, each tagged with its CharShape id), edited, and written
back. Writing recomputes everything Hancom checks or relies on:

* ``PARA_TEXT`` (omitted for an empty paragraph, as Hancom does)
* ``PARA_CHAR_SHAPE`` positions, merged where neighbours share a shape
* ``PARA_LINE_SEG``: one segment per line, cloned from the first original
  segment. Hancom renders this cache as-is in some files (kordoc measured that a
  single segment collapses line breaks, #43), so with a ``Wrap`` the lines are
  broken where Hancom probably would (``pyhangeul._linebreak``, an estimate);
  without one, one segment per hard line.
* ``PARA_RANGE_TAG`` is dropped when the text changes (positions would be stale)
* ``PARA_HEADER``: nchars, control mask, child counts; lastInList is preserved
* ``CTRL_HEADER`` children follow the extended controls that remain
"""

from __future__ import annotations

import itertools
import struct
from collections.abc import Callable
from dataclasses import dataclass, replace

from .._linebreak import Metrics, Unit, soft_breaks
from .records import Record
from .structs import (
    LineSeg,
    ParaHeader,
    parse_char_shape_runs,
    parse_line_segs,
    serialize_char_shape_runs,
    serialize_line_segs,
)
from .tags import Tag
from .text import LINE_BREAK, PARA_BREAK, TAB, Kind, Segment, decode_para_text

# Data bytes of a tab as Hancom writes it (width 4000 HWPUNIT; recomputed on layout).
DEFAULT_TAB_DATA = bytes.fromhex("a00f00000001000000000000")
OBJECT = 11  # control code of tables / drawing objects anchored in the text
FIRST_LINE_FLAGS = 0b11  # LineSeg tag bits: first line of the page / of the column
_PARA_CHILD_TAGS = (Tag.PARA_TEXT, Tag.PARA_CHAR_SHAPE, Tag.PARA_LINE_SEG, Tag.PARA_RANGE_TAG)


@dataclass
class Token:
    cs: int
    text: str = ""  # for text tokens
    seg: Segment | None = None  # for control tokens
    ctrl: Record | None = None  # CTRL_HEADER for extended controls

    @property
    def is_text(self) -> bool:
        return self.seg is None

    @property
    def width(self) -> int:
        if self.seg is None:
            return len(self.text.encode("utf-16-le", "surrogatepass")) // 2
        return self.seg.width

    @property
    def code(self) -> int:
        return self.seg.code if self.seg else -1

    @property
    def visible_text(self) -> str:
        if self.seg is None:
            return self.text
        return {9: "\t", 10: "\n", 24: "-", 30: " ", 31: " "}.get(self.seg.code, "")


def char_token(code: int, cs: int) -> Token:
    return Token(cs, seg=Segment(Kind.CHAR, 0, code=code))


def tab_token(cs: int, data: bytes = DEFAULT_TAB_DATA) -> Token:
    return Token(cs, seg=Segment(Kind.INLINE, 0, code=TAB, data=data))


def text_tokens(text: str, cs: int, tab_data: bytes = DEFAULT_TAB_DATA) -> list[Token]:
    """Plain text → tokens. ``\\t`` becomes a tab, ``\\n`` (or ``\\r\\n``) a line break."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out: list[Token] = []
    buf = []
    for ch in text:
        if ch in "\t\n":
            if buf:
                out.append(Token(cs, text="".join(buf)))
                buf = []
            out.append(tab_token(cs, tab_data) if ch == "\t" else char_token(LINE_BREAK, cs))
        elif ord(ch) < 32:
            continue  # other control characters cannot appear as text
        else:
            buf.append(ch)
    if buf:
        out.append(Token(cs, text="".join(buf)))
    return out


def read_tokens(para: Record) -> list[Token]:
    t = para.child(Tag.PARA_TEXT)
    segs = decode_para_text(t.payload) if t else [Segment(Kind.CHAR, 0, code=PARA_BREAK)]
    cs_rec = para.child(Tag.PARA_CHAR_SHAPE)
    runs = parse_char_shape_runs(cs_rec.payload) if cs_rec else [(0, 0)]
    if not runs:
        runs = [(0, 0)]
    starts = [p for p, _ in runs]
    ctrls = iter(para.children_of(Tag.CTRL_HEADER))

    def cs_at(pos: int) -> int:
        cs = runs[0][1]
        for p, c in runs:
            if p > pos:
                break
            cs = c
        return cs

    tokens: list[Token] = []
    for s in segs:
        if s.kind is Kind.TEXT:
            units = s.text.encode("utf-16-le", "surrogatepass")
            cuts = [0, *(p - s.pos for p in starts if s.pos < p < s.pos + s.width), s.width]
            for a, b in itertools.pairwise(cuts):
                piece = units[a * 2 : b * 2].decode("utf-16-le", "surrogatepass")
                tokens.append(Token(cs_at(s.pos + a), text=piece))
        else:
            ctrl = next(ctrls, None) if s.kind is Kind.EXTENDED else None
            tokens.append(Token(cs_at(s.pos), seg=s, ctrl=ctrl))
    return tokens


def run_groups(tokens: list[Token]) -> list[tuple[int, int]]:
    """Token index ranges [a, b) of consecutive tokens sharing a CharShape."""
    groups = []
    start = 0
    for i in range(1, len(tokens) + 1):
        if i == len(tokens) or tokens[i].cs != tokens[start].cs:
            groups.append((start, i))
            start = i
    return groups


def _encode(tok: Token) -> bytes:
    if tok.seg is None:
        return tok.text.encode("utf-16-le", "surrogatepass")
    s = tok.seg
    if s.kind is Kind.CHAR:
        return struct.pack("<H", s.code)
    data = s.data.ljust(12, b"\0")[:12]
    return struct.pack("<H", s.code) + data + struct.pack("<H", s.code)


@dataclass(frozen=True)
class Wrap:
    """How to break a paragraph's lines: the metrics of each CharShape id and the paragraph
    format's indent (> 0 first line, < 0 hanging) and line-break rules."""

    metrics_of: Callable[[int], Metrics]
    indent: int = 0
    word_break: str = "word"
    latin_break: str = "word"


def _wrapped_starts(tokens: list[Token], hard_starts: list[int], width: int, wrap: Wrap):
    """``hard_starts`` plus the estimated soft line starts, in order."""
    lines: list[list[Unit]] = [[]]
    metrics: dict[int, Metrics] = {}
    pos = 0
    for t in tokens:
        m = metrics.get(t.cs) or metrics.setdefault(t.cs, wrap.metrics_of(t.cs))
        if t.is_text:
            for ch in t.text:
                lines[-1].append(Unit(pos, ch, m))
                pos += 2 if ord(ch) > 0xFFFF else 1
            continue
        if t.code == LINE_BREAK:
            lines.append([])
        elif t.code != PARA_BREAK:
            lines[-1].append(Unit(pos, "\t" if t.code == TAB else "", m))
        pos += t.width
    starts = []
    for hard, units in zip(hard_starts, lines, strict=True):
        starts.append(hard)
        starts += soft_breaks(
            units, width, indent=wrap.indent,
            word_break=wrap.word_break, latin_break=wrap.latin_break,
        )  # fmt: skip
    return starts


def _default_line_seg(size: int, width: int) -> LineSeg:
    # Proportions Hancom uses for a 10pt line at 160% spacing.
    return LineSeg(0, 0, size, size, round(size * 0.85), round(size * 0.6), 0, width, 0x60000)


def write_tokens(
    para: Record,
    tokens: list[Token],
    *,
    base_size: int = 1000,
    line_width: int = 42520,
    size_of: Callable[[int], int] | None = None,
    gap: Callable[[int], int] | None = None,
    wrap: Wrap | None = None,
) -> None:
    """Rewrite ``para``'s records from ``tokens`` and fix every derived field.

    ``gap(line_height)`` gives the space below a line (the paragraph's line spacing); without
    it the gap keeps the original line's proportion. ``wrap`` breaks long lines in the cache
    (needs ``size_of``; not for paragraphs holding objects).
    """
    tokens = [t for t in tokens if t.width > 0]
    if not tokens or tokens[-1].code != PARA_BREAK:
        tokens.append(char_token(PARA_BREAK, tokens[-1].cs if tokens else 0))
    # A paragraph break may only appear at the end.
    tokens = [t for t in tokens[:-1] if t.code != PARA_BREAK] + tokens[-1:]

    payload = b"".join(_encode(t) for t in tokens)
    nchars = len(payload) // 2
    runs: list[tuple[int, int]] = []
    line_starts = [0]
    mask = 0
    pos = 0
    for t in tokens:
        if not runs or runs[-1][1] != t.cs:
            runs.append((pos, t.cs))
        if t.seg is not None and t.code != PARA_BREAK:
            mask |= 1 << t.code
        pos += t.width
        if t.code == LINE_BREAK:
            line_starts.append(pos)

    old_segs_rec = para.child(Tag.PARA_LINE_SEG)
    old_segs = parse_line_segs(old_segs_rec.payload) if old_segs_rec else []
    seg0 = old_segs[0] if old_segs else _default_line_seg(base_size, line_width)
    has_objects = any(t.code == OBJECT for t in tokens)
    if size_of is not None and not has_objects and seg0.text_height > 0:
        # Line metrics follow the largest font on each line, in Hancom's proportions.
        ratio_base = seg0.baseline / seg0.text_height
        ratio_space = seg0.spacing / seg0.text_height
        if wrap is not None:
            line_starts = _wrapped_starts(tokens, line_starts, seg0.horz_size, wrap)
        sizes = _line_sizes(tokens, line_starts, size_of) or [seg0.text_height]
        segs, vpos = [], seg0.vert_pos
        for k, (start, size) in enumerate(zip(line_starts, sizes, strict=True)):
            seg = replace(
                seg0,
                text_pos=start,
                vert_pos=vpos,
                vert_size=size,
                text_height=size,
                baseline=round(size * ratio_base),
                spacing=gap(size) if gap is not None else round(size * ratio_space),
                flags=seg0.flags if k == 0 else seg0.flags & ~FIRST_LINE_FLAGS,
            )
            segs.append(seg)
            vpos += seg.vert_size + seg.spacing
        return _finish(para, tokens, payload, nchars, runs, segs, mask)
    pitch = seg0.vert_size + seg0.spacing
    segs = [
        replace(
            seg0,
            text_pos=start,
            vert_pos=seg0.vert_pos + k * max(pitch, 0),
            # bits 0/1 mark the first line of a page/column; only the original line may.
            flags=seg0.flags if k == 0 else seg0.flags & ~FIRST_LINE_FLAGS,
        )
        for k, start in enumerate(line_starts)
    ]

    return _finish(para, tokens, payload, nchars, runs, segs, mask)


def _line_sizes(tokens, line_starts, size_of) -> list[int]:
    sizes = [0] * len(line_starts)
    pos, line = 0, 0
    for t in tokens:
        while line + 1 < len(line_starts) and pos >= line_starts[line + 1]:
            line += 1
        if t.is_text or t.code in (9, 24, 30, 31):
            sizes[line] = max(sizes[line], size_of(t.cs))
        pos += t.width
    fallback = max(sizes) or 0
    if not fallback:  # no text at all: the line is as tall as the paragraph end's font
        fallback = max((size_of(t.cs) for t in tokens if t.code in (10, 13)), default=0)
    return [s or fallback for s in sizes] if fallback else []


def _finish(para, tokens, payload, nchars, runs, segs, mask) -> None:
    level = para.level + 1
    new_children: list[Record] = []
    if nchars > 1:
        new_children.append(Record(Tag.PARA_TEXT, level, payload))
    new_children.append(Record(Tag.PARA_CHAR_SHAPE, level, serialize_char_shape_runs(runs)))
    new_children.append(Record(Tag.PARA_LINE_SEG, level, serialize_line_segs(segs)))

    # CTRL_HEADERs follow the extended controls of the text, in the same order.
    ctrls = [t.ctrl for t in tokens if t.ctrl is not None]
    others = [c for c in para.children if c.tag not in (*_PARA_CHILD_TAGS, Tag.CTRL_HEADER)]
    para.children = new_children + ctrls + others

    h = ParaHeader.parse(para.payload)
    h.nchars = nchars
    h.ctrl_mask = mask
    h.n_char_shapes = len(runs)
    h.n_line_segs = len(segs)
    h.n_range_tags = 0
    para.payload = h.to_bytes()


def new_paragraph_record(template: Record, level: int) -> Record:
    """An empty paragraph that copies ``template``'s paragraph shape and style."""
    th = ParaHeader.parse(template.payload)
    h = ParaHeader.parse(template.payload)
    h.nchars_raw = 1
    h.ctrl_mask = 0
    h.break_type = 0
    h.n_char_shapes = 1
    h.n_range_tags = 0
    h.n_line_segs = 1
    h.instance_id = 0
    if h.has("track_merge"):
        h.track_merge = 0
    rec = Record(Tag.PARA_HEADER, level, h.to_bytes())
    cs_rec = template.child(Tag.PARA_CHAR_SHAPE)
    runs = parse_char_shape_runs(cs_rec.payload) if cs_rec else []
    cs = runs[-1][1] if runs else 0
    old = template.child(Tag.PARA_LINE_SEG)
    segs = parse_line_segs(old.payload) if old is not None else []
    if segs:
        last = segs[-1]
        # Flow position right below the template paragraph (rhwp: vpos chaining rule).
        first = segs[0]
        if th.ctrl_mask & (1 << OBJECT) or first.text_height <= 0:
            # The template line is as tall as an object: fall back to one text line.
            first = _default_line_seg(1000, first.horz_size)
        seg = replace(
            first,
            text_pos=0,
            vert_pos=last.vert_pos + last.vert_size + last.spacing,
            flags=first.flags & ~FIRST_LINE_FLAGS,
        )
        rec.children = [Record(Tag.PARA_LINE_SEG, level + 1, serialize_line_segs([seg]))]
    write_tokens(rec, [char_token(PARA_BREAK, cs)])
    return rec


def set_last_in_list(paras: list[Record]) -> None:
    for i, p in enumerate(paras):
        h = ParaHeader.parse(p.payload)
        want = i == len(paras) - 1
        if h.last_in_list != want:
            h.last_in_list = want
            p.payload = h.to_bytes()
