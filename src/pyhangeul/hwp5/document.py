"""High-level read model for HWP 5 documents (views over the record trees)."""

from __future__ import annotations

import struct
from collections.abc import Iterator
from functools import cached_property
from pathlib import Path

from ..model import CharFormat, Underline, color_from_colorref
from .file import Hwp5File
from .records import Record
from .structs import (
    LANGS,
    CellListHeader,
    CharShape,
    FaceName,
    IdMappings,
    ParaHeader,
    TableRecord,
    parse_char_shape_runs,
)
from .tags import Tag, make_ctrl_id
from .text import PARA_BREAK, Kind, Segment, decode_para_text, plain_text

CTRL_TABLE = make_ctrl_id("tbl ")
# Section definitions carry the master pages (바탕쪽) as sub-lists; they are not body text
# (HWPX keeps them in separate masterpageN.xml parts).
CTRL_SECTION = make_ctrl_id("secd")
_UNDERLINE = {0: Underline.NONE, 1: Underline.BOTTOM, 2: Underline.CENTER, 3: Underline.TOP}


class DocInfo:
    """Typed access to the DocInfo lists the high-level API needs."""

    def __init__(self, roots: list[Record]):
        self.roots = roots
        flat = [r for root in roots for r in root.walk()]
        self._id_rec = next((r for r in flat if r.tag == Tag.ID_MAPPINGS), None)
        self.id_mappings = IdMappings.parse(self._id_rec.payload) if self._id_rec else None
        self.char_shape_records = [r for r in flat if r.tag == Tag.CHAR_SHAPE]
        self.char_shapes = [CharShape.parse(r.payload) for r in self.char_shape_records]
        faces = [FaceName.parse(r.payload) for r in flat if r.tag == Tag.FACE_NAME]
        self.face_names: dict[str, list[FaceName]] = {}
        pos = 0
        for lang in LANGS:
            n = self.id_mappings.get(f"face_{lang}") if self.id_mappings else 0
            self.face_names[lang] = faces[pos : pos + n]
            pos += n

    def face(self, lang: str, idx: int) -> str | None:
        names = self.face_names.get(lang, [])
        return names[idx].name if 0 <= idx < len(names) else None

    def char_format(self, char_shape_id: int) -> CharFormat:
        if not 0 <= char_shape_id < len(self.char_shapes):
            return CharFormat()
        cs = self.char_shapes[char_shape_id]
        return CharFormat(
            font=self.face("hangul", cs.face_ids[0]),
            size=cs.base_size,
            bold=cs.bit(CharShape.BOLD),
            italic=cs.bit(CharShape.ITALIC),
            underline=_UNDERLINE[cs.field(2, 3)],
            strike=cs.field(18, 20) != 0,
            superscript=cs.bit(CharShape.SUPERSCRIPT),
            subscript=cs.bit(CharShape.SUBSCRIPT),
            color=color_from_colorref(cs.text_color) or "#000000",
        )


class Hwp5Document:
    format = "hwp5"

    def __init__(self, file: Hwp5File):
        self.file = file

    @classmethod
    def open(cls, path: str | Path) -> Hwp5Document:
        return cls(Hwp5File.open(path))

    @cached_property
    def docinfo(self) -> DocInfo:
        return DocInfo(self.file.docinfo)

    @cached_property
    def sections(self) -> list[Hwp5Section]:
        return [
            Hwp5Section(self, i, name, self.file.section(i))
            for i, name in enumerate(self.file.section_streams)
        ]

    @property
    def paragraphs(self) -> list[Hwp5Paragraph]:
        return [p for s in self.sections for p in s.paragraphs]

    def iter_paragraphs(self, *, nested: bool = True) -> Iterator[Hwp5Paragraph]:
        for p in self.paragraphs:
            yield p
            if nested:
                yield from p.iter_nested()

    @property
    def tables(self) -> list[Hwp5Table]:
        return [t for p in self.paragraphs for t in p.tables]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.iter_paragraphs())

    def to_bytes(self) -> bytes:
        return self.file.to_bytes()

    def save(self, path: str | Path) -> None:
        Path(path).write_bytes(self.to_bytes())


class Hwp5Section:
    def __init__(self, doc: Hwp5Document, index: int, stream: str, roots: list[Record]):
        self.doc, self.index, self.stream, self.roots = doc, index, stream, roots

    @property
    def paragraphs(self) -> list[Hwp5Paragraph]:
        return [Hwp5Paragraph(self.doc, r) for r in self.roots if r.tag == Tag.PARA_HEADER]


class Hwp5Run:
    def __init__(self, para: Hwp5Paragraph, start: int, end: int, char_shape_id: int, text: str):
        self.paragraph = para
        self.start, self.end = start, end  # WCHAR range [start, end)
        self.char_shape_id = char_shape_id
        self.text = text

    @property
    def char_format(self) -> CharFormat:
        return self.paragraph.doc.docinfo.char_format(self.char_shape_id)

    def __repr__(self) -> str:
        return f"<Run {self.text!r} cs={self.char_shape_id}>"


class Hwp5Paragraph:
    def __init__(self, doc: Hwp5Document, record: Record):
        self.doc = doc
        self.record = record

    @property
    def header(self) -> ParaHeader:
        return ParaHeader.parse(self.record.payload)

    @property
    def segments(self) -> list[Segment]:
        t = self.record.child(Tag.PARA_TEXT)
        return decode_para_text(t.payload) if t else []

    @property
    def text(self) -> str:
        return plain_text(self.segments)

    @property
    def char_shape_runs(self) -> list[tuple[int, int]]:
        r = self.record.child(Tag.PARA_CHAR_SHAPE)
        return parse_char_shape_runs(r.payload) if r else []

    @property
    def runs(self) -> list[Hwp5Run]:
        segs = self.segments
        total = sum(s.width for s in segs) if segs else self.header.nchars
        bounds = self.char_shape_runs or [(0, 0)]
        runs = []
        for i, (start, cs) in enumerate(bounds):
            end = bounds[i + 1][0] if i + 1 < len(bounds) else max(total, start)
            runs.append(Hwp5Run(self, start, end, cs, _text_in(segs, start, end)))
        # A trailing run holding only the paragraph break is not user-visible.
        if len(runs) > 1 and not runs[-1].text and _only_break(segs, runs[-1].start):
            runs.pop()
        return runs

    @property
    def controls(self) -> list[Record]:
        return self.record.children_of(Tag.CTRL_HEADER)

    @property
    def tables(self) -> list[Hwp5Table]:
        return [Hwp5Table(self.doc, c) for c in self.controls if _ctrl_id(c) == CTRL_TABLE]

    def iter_nested(self) -> Iterator[Hwp5Paragraph]:
        """Paragraphs inside this paragraph's controls (cells, text boxes, notes …)."""
        for c in self.controls:
            if _ctrl_id(c) != CTRL_SECTION:
                yield from _nested_paragraphs(self.doc, c.children)

    def __repr__(self) -> str:
        return f"<Paragraph {self.text[:30]!r}>"


def _nested_paragraphs(doc: Hwp5Document, records: list[Record]) -> Iterator[Hwp5Paragraph]:
    for r in records:
        if r.tag == Tag.PARA_HEADER:
            p = Hwp5Paragraph(doc, r)
            yield p
            yield from p.iter_nested()
        elif r.children:
            yield from _nested_paragraphs(doc, r.children)


def _ctrl_id(r: Record) -> int:
    return struct.unpack_from("<I", r.payload)[0] if len(r.payload) >= 4 else 0


_CHAR_TEXT = {9: "\t", 10: "\n", 24: "-", 30: " ", 31: " "}


def _text_in(segs: list[Segment], start: int, end: int) -> str:
    out = []
    for s in segs:
        s_end = s.pos + s.width
        if s_end <= start or s.pos >= end:
            continue
        if s.kind is Kind.TEXT:
            units = s.text.encode("utf-16-le", "surrogatepass")
            a, b = max(start, s.pos) - s.pos, min(end, s_end) - s.pos
            out.append(units[a * 2 : b * 2].decode("utf-16-le", "replace"))
        elif s.code in _CHAR_TEXT:
            out.append(_CHAR_TEXT[s.code])
    return "".join(out)


def _only_break(segs: list[Segment], start: int) -> bool:
    rest = [s for s in segs if s.pos + s.width > start]
    return all(s.kind is Kind.CHAR and s.code == PARA_BREAK for s in rest)


class Hwp5Cell:
    def __init__(self, doc: Hwp5Document, list_header: Record, paras: list[Record]):
        self.doc = doc
        self.list_header = list_header
        self._paras = paras
        self.props = CellListHeader.parse(list_header.payload)

    @property
    def row(self) -> int:
        return self.props.row

    @property
    def col(self) -> int:
        return self.props.col

    @property
    def row_span(self) -> int:
        return self.props.row_span

    @property
    def col_span(self) -> int:
        return self.props.col_span

    @property
    def paragraphs(self) -> list[Hwp5Paragraph]:
        return [Hwp5Paragraph(self.doc, r) for r in self._paras]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs)


class Hwp5Table:
    def __init__(self, doc: Hwp5Document, ctrl: Record):
        self.doc = doc
        self.ctrl = ctrl
        t = ctrl.child(Tag.TABLE)
        self.props = TableRecord.parse(t.payload) if t else TableRecord()

    @property
    def rows(self) -> int:
        return self.props.rows

    @property
    def cols(self) -> int:
        return self.props.cols

    @cached_property
    def cells(self) -> list[Hwp5Cell]:
        cells, cur, paras = [], None, []
        seen_table = False  # a caption's LIST_HEADER precedes the TABLE record
        for r in self.ctrl.children:
            if r.tag == Tag.TABLE:
                seen_table = True
            elif r.tag == Tag.LIST_HEADER and seen_table:
                if cur is not None:
                    cells.append(Hwp5Cell(self.doc, cur, paras))
                cur, paras = r, []
            elif r.tag == Tag.PARA_HEADER and cur is not None:
                paras.append(r)
        if cur is not None:
            cells.append(Hwp5Cell(self.doc, cur, paras))
        return cells

    def cell(self, row: int, col: int) -> Hwp5Cell:
        """The cell covering (row, col); merged cells are returned for every covered slot."""
        for c in self.cells:
            if c.row <= row < c.row + c.row_span and c.col <= col < c.col + c.col_span:
                return c
        raise IndexError(f"no cell at ({row}, {col})")
