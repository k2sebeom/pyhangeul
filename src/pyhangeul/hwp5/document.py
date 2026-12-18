"""High-level model for HWP 5 documents: views over the record trees, with editing."""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import replace
from functools import cached_property
from pathlib import Path

from .. import _textedit as te
from .. import image as img
from .._ids import IdSource
from .._linebreak import Metrics
from .._paths import target_suffix
from .._tables import (
    CellFormatMixin,
    TableFormatMixin,
    check_v_align,
    coerce_margins,
    table_layout,
)
from ..borders import Border, BorderFill, Borders, Margins
from ..compose import SHAPES as COMPOSE_SHAPES
from ..compose import Compose, hwpx_chars
from ..fields import FIELD_KINDS, FieldDocumentMixin, FieldSpan
from ..forms import FieldBase, FormDocumentMixin, parse_guide
from ..lists import (
    KINDS,
    Heading,
    ListDocumentMixin,
    ListParagraphMixin,
    Numbering,
    split_list_keywords,
)
from ..model import (
    ALIGN_CODES,
    CHAR_FORMAT_FIELDS,
    EMPHASIS_CODES,
    LINE_SPACING_CODES,
    CharFormat,
    Emphasis,
    Fonts,
    LineSpacing,
    PageType,
    ParaFormat,
    Underline,
    add_para_props,
    check_char_changes,
    check_char_value,
    check_para_changes,
    color_from_colorref,
    colorref_from_color,
    split_format,
)
from ..page import (
    A4,
    NUMBER_KINDS,
    PAGE_NUMBER_FORMATS,
    PAGE_NUMBER_POSITIONS,
    NewNumber,
    PageHiding,
    PageMargins,
    PageNumber,
    PageSetupMixin,
    PageSize,
    check_page,
    para_room,
)
from ..placement import Placement, to_hwp5_attr
from ..placement import from_hwp5 as placement_from_hwp5
from ..render import RenderMixin
from ..shapes import (
    DEFAULT_OUTLINE,
    DEFAULT_TEXT_MARGIN,
    ChartData,
    ShapeMixin,
    hwp_ole_chart,
    parse_ooxml_chart,
)
from ..styles import StyleDocumentMixin, StyleMixin, StyleParagraphMixin
from . import headerfooter as hf
from . import heads
from . import picture as pic
from . import shape as shp
from . import table as tbl
from .edit import (
    DEFAULT_TAB_DATA,
    FIRST_LINE_FLAGS,
    OBJECT,
    Token,
    Wrap,
    char_token,
    new_paragraph_record,
    read_tokens,
    run_groups,
    set_last_in_list,
    text_tokens,
    write_tokens,
)
from .file import Hwp5File
from .records import Record
from .structs import (
    FACE_TTF,
    LANGS,
    CellListHeader,
    CharShape,
    FaceName,
    IdMappings,
    LineSeg,
    ParaHeader,
    ParaShape,
    Style,
    TableRecord,
    parse_char_shape_runs,
    parse_line_segs,
    serialize_line_segs,
)
from .tags import Tag, make_ctrl_id
from .text import LINE_BREAK, PARA_BREAK, TAB, Kind, Segment, decode_para_text, plain_text

CTRL_TABLE = make_ctrl_id("tbl ")
# Section definitions carry the master pages (바탕쪽) as sub-lists; they are not body text
# (HWPX keeps them in separate masterpageN.xml parts).
CTRL_SECTION = make_ctrl_id("secd")
CTRL_COLUMN = make_ctrl_id("cold")
CTRL_PAGE_NUMBER = make_ctrl_id("pgnp")  # 쪽 번호 위치
CTRL_EQUATION = make_ctrl_id("eqed")
CTRL_FOOTNOTE = make_ctrl_id("fn  ")
CTRL_ENDNOTE = make_ctrl_id("en  ")
CAPTION_SIDES = ("left", "right", "top", "bottom")  # caption LIST_HEADER attr bits 0-1
_PAGE_CTRL_CODE = 21  # extended control char of pgnp / pghd / nwno …
# PARA_HEADER break type bits: 1 section, 2 multi-column, 4 page, 8 column
_PAGE_BREAK, _COLUMN_BREAK = 0x04, 0x08
_PAGE_OR_COLUMN_BREAK = _PAGE_BREAK | _COLUMN_BREAK
# Paragraph format fields that move line breaks: changing one re-wraps the cached lines
_WRAP_FIELDS = ("left", "right", "indent", "word_break", "latin_break")
# Controls Hancom keeps at the start of a section's first paragraph (secd cold, then page
# number, header/footer, 새 번호, 감추기, 홀수쪽 시작): Enter there leaves them in the upper part.
_DEFINITION_CTRLS = frozenset(
    make_ctrl_id(n) for n in ("secd", "cold", "pgnp", "head", "foot", "nwno", "pghd", "pgct")
)
_UNDERLINE = {0: Underline.NONE, 1: Underline.BOTTOM, 2: Underline.CENTER, 3: Underline.TOP}
# CHAR_SHAPE underline kind (attr bits 2-3) 2 is a centre underline, but Hancom also writes it
# with every strikeout (bits 18-20): no underline then; its HWPX says NONE (#75).
_UNDERLINE_KIND, _STRIKE = (2, 3), (18, 20)
_STRUCK = 2
# CHAR_SHAPE strikeout line shape (attr bits 26-29): 0-12 are lines (solid … double wave);
# 13-16 are the 3D shapes, which Hancom keeps on char shapes that have no strikeout (#45).
_STRIKE_SHAPE = (26, 29)
_LAST_STRIKE_LINE = 12


class DocInfo:
    """Typed access to the DocInfo lists the high-level API needs."""

    def __init__(self, roots: list[Record]):
        self.roots = roots
        flat = [r for root in roots for r in root.walk()]
        self._id_rec = next((r for r in flat if r.tag == Tag.ID_MAPPINGS), None)
        self.id_mappings = IdMappings.parse(self._id_rec.payload) if self._id_rec else None
        self.char_shape_records = [r for r in flat if r.tag == Tag.CHAR_SHAPE]
        self.style_records = [r for r in flat if r.tag == Tag.STYLE]
        self.styles = [Style.parse(r.payload) for r in self.style_records]
        self.char_shapes = [CharShape.parse(r.payload) for r in self.char_shape_records]
        faces = [FaceName.parse(r.payload) for r in flat if r.tag == Tag.FACE_NAME]
        self.face_names: dict[str, list[FaceName]] = {}
        pos = 0
        for lang in LANGS:
            n = self.id_mappings.get(f"face_{lang}") if self.id_mappings else 0
            self.face_names[lang] = faces[pos : pos + n]
            pos += n

    dirty = False

    def _insert_after(self, anchor: Record, rec: Record) -> None:
        self.__dict__.pop("_ps_records", None)
        self.__dict__.pop("_bf_records", None)
        for root in self.roots:
            for r in root.walk():
                if anchor in r.children:
                    r.children.insert(r.children.index(anchor) + 1, rec)
                    return
        if anchor in self.roots:
            self.roots.insert(self.roots.index(anchor) + 1, rec)
            return
        raise ValueError("anchor record not found in DocInfo")

    def _bump(self, name: str, delta: int = 1) -> None:
        self.id_mappings.set(name, self.id_mappings.get(name) + delta)
        self._id_rec.payload = self.id_mappings.to_bytes()

    def face_id(self, lang: str, name: str) -> int:
        """Index of face ``name`` in ``lang``'s list, adding a FACE_NAME if needed."""
        faces = self.face_names[lang]
        for i, f in enumerate(faces):
            if f.name == name:
                return i
        # Insert after the last face of this language (or of an earlier one).
        idx = LANGS.index(lang)
        flat = [r for root in self.roots for r in root.walk() if r.tag == Tag.FACE_NAME]
        before = sum(len(self.face_names[x]) for x in LANGS[: idx + 1])
        bins = [r for root in self.roots for r in root.walk() if r.tag == Tag.BIN_DATA]
        anchor = flat[before - 1] if before else (bins[-1] if bins else None)
        face = FaceName(FACE_TTF, name)  # font type TrueType, as Hancom writes (#58)
        rec = Record(Tag.FACE_NAME, self._id_rec.level + 1, face.to_bytes())
        if anchor is None:
            self._id_rec.children.insert(0, rec)
        else:
            self._insert_after(anchor, rec)
        faces.append(face)
        self._bump(f"face_{lang}")
        self.dirty = True
        return len(faces) - 1

    def intern_char_shape(self, cs: CharShape) -> int:
        """Id of an identical CHAR_SHAPE, appending a new one when none exists."""
        data = cs.to_bytes()
        for i, r in enumerate(self.char_shape_records):
            if r.payload == data:
                return i
        last = self.char_shape_records[-1]
        rec = Record(Tag.CHAR_SHAPE, last.level, data)
        self._insert_after(last, rec)
        self.char_shape_records.append(rec)
        self.char_shapes.append(CharShape.parse(data))
        self._bump("char_shape")
        self.dirty = True
        return len(self.char_shape_records) - 1

    def derive_char_shape(self, base_id: int, **changes) -> int:
        """Copy CHAR_SHAPE ``base_id``, apply CharFormat-style changes, intern it."""
        base = (
            self.char_shapes[base_id]
            if 0 <= base_id < len(self.char_shapes)
            else (self.char_shapes[0])
        )
        changes = check_char_changes(changes)
        cs = base.copy()
        for key, value in changes.items():
            if key == "font":
                cs.face_ids = [self.face_id(lang, value) for lang in LANGS]
            elif key == "size":
                cs.base_size = int(value)
            elif key == "bold":
                cs.set_bit(CharShape.BOLD, bool(value))
            elif key == "italic":
                cs.set_bit(CharShape.ITALIC, bool(value))
            elif key == "underline":
                u = Underline.coerce(value)
                kind = {v: k for k, v in _UNDERLINE.items()}[u]
                if u is Underline.NONE and cs.field(*_STRIKE):
                    kind = _STRUCK  # as Hancom writes a strikeout without underline
                cs.set_field(*_UNDERLINE_KIND, kind)
            elif key == "strike":
                struck = cs.field(*_STRIKE) and cs.field(*_UNDERLINE_KIND) == _STRUCK
                cs.set_field(*_STRIKE, 1 if value else 0)
                if value and cs.field(*_STRIKE_SHAPE) > _LAST_STRIKE_LINE:
                    cs.set_field(*_STRIKE_SHAPE, 0)  # solid
                if value and cs.field(*_UNDERLINE_KIND) == 0:
                    cs.set_field(*_UNDERLINE_KIND, _STRUCK)
                elif not value and struck:
                    cs.set_field(*_UNDERLINE_KIND, 0)
            elif key == "superscript":
                cs.set_bit(CharShape.SUPERSCRIPT, bool(value))
                if value:
                    cs.set_bit(CharShape.SUBSCRIPT, False)
            elif key == "subscript":
                cs.set_bit(CharShape.SUBSCRIPT, bool(value))
                if value:
                    cs.set_bit(CharShape.SUPERSCRIPT, False)
            elif key == "color":
                cs.text_color = colorref_from_color(value)
            elif key in _PER_LANG:
                setattr(cs, _PER_LANG[key], [check_char_value(key, value)] * len(LANGS))
            elif key == "shade_color":
                cs.shade_color = colorref_from_color(check_char_value(key, value))
            elif key == "emphasis":
                cs.set_field(21, 24, EMPHASIS_CODES[check_char_value(key, value)])
            elif key == "fonts":
                ids = list(cs.face_ids)
                for lang, face in check_char_value(key, value).items():
                    ids[LANGS.index(lang)] = self.face_id(lang, face)
                cs.face_ids = ids
            else:
                raise TypeError(f"unknown character format field {key!r}")
        return self.intern_char_shape(cs)

    def border_fill_payload(self, border_fill_id: int) -> bytes | None:
        """Payload of BORDER_FILL ``border_fill_id`` (1-based), or None."""
        flat = self._border_fill_records()
        return flat[border_fill_id - 1].payload if 1 <= border_fill_id <= len(flat) else None

    def intern_border_fill(self, payload: bytes) -> int:
        """1-based id of an identical BORDER_FILL, appending one when none exists."""
        flat = list(self._border_fill_records())
        for i, r in enumerate(flat):
            if r.payload == payload:
                return i + 1
        rec = Record(Tag.BORDER_FILL, flat[-1].level, payload)
        self._insert_after(flat[-1], rec)
        self._bump("border_fill")
        self.dirty = True
        return len(flat) + 1

    def add_bin_data(self, ext: str, *, compress: bool) -> tuple[int, int]:
        """Append an embedded BIN_DATA entry.

        Returns (reference, storage id): pictures refer to BIN_DATA by its 1-based position
        in DocInfo, while the stream name uses the storage id (they differ in old files).
        """
        flat = [r for root in self.roots for r in root.walk() if r.tag == Tag.BIN_DATA]
        storage = max((e.storage_id or 0 for e in self.bin_data()), default=0) + 1
        rec = Record(
            Tag.BIN_DATA,
            self._id_rec.level + 1,
            pic.bin_data_payload(storage, ext, compress=compress),
        )
        if flat:
            self._insert_after(flat[-1], rec)
        else:
            self._id_rec.children.insert(0, rec)
        self._bump("bin_data")
        self.dirty = True
        return len(flat) + 1, storage

    def bin_data(self) -> list[pic.BinEntry]:
        """BIN_DATA entries in DocInfo order (a picture's bin id is a 1-based index here)."""
        return [
            pic.BinEntry.parse(r.payload)
            for root in self.roots
            for r in root.walk()
            if r.tag == Tag.BIN_DATA
        ]

    def style_char_shape(self, style_id: int) -> int:
        """The CharShape a style assigns (what new text in that style uses)."""
        if 0 <= style_id < len(self.styles):
            cs = self.styles[style_id].char_shape_id
            if cs < len(self.char_shapes):
                return cs
        return 0

    def set_style_refs(self, style_id: int, *, para: int | None = None, char: int | None = None):
        """Point STYLE ``style_id`` at another paragraph and/or character shape."""
        rec = self.style_records[style_id]
        st = Style.parse(rec.payload)
        rest = bytearray(st.rest)
        if para is not None:
            struct.pack_into("<H", rest, 4, para)
        if char is not None:
            struct.pack_into("<H", rest, 6, char)
        rec.payload = rec.payload[: len(rec.payload) - len(st.rest)] + bytes(rest)
        self.styles[style_id] = Style.parse(rec.payload)
        self.dirty = True

    def add_style(self, name: str, eng_name: str, base_id: int, para: int, char: int) -> int:
        """Append a paragraph STYLE copied from ``base_id`` (its own next style)."""
        new_id = len(self.style_records)
        if new_id > 0xFF:
            raise ValueError("HWP 5 documents hold at most 256 styles")
        base = self.style_records[base_id]
        rest = bytearray(Style.parse(base.payload).rest)
        rest[0] &= ~0x07  # kind: paragraph style
        rest[1] = new_id  # next style: itself (as Hancom's own paragraph styles)
        struct.pack_into("<HH", rest, 4, para, char)

        def wstr(v: str) -> bytes:
            data = v.encode("utf-16-le")
            return struct.pack("<H", len(data) // 2) + data

        rec = Record(Tag.STYLE, base.level, wstr(name) + wstr(eng_name) + bytes(rest))
        self._insert_after(self.style_records[-1], rec)
        self.style_records.append(rec)
        self.styles.append(Style.parse(rec.payload))
        self._bump("style")
        self.dirty = True
        return new_id

    def find_style(self, *names: str) -> int | None:
        """Id of the first style whose Korean or English name is one of ``names``."""
        for i, s in enumerate(self.styles):
            if s.name in names or s.eng_name in names:
                return i
        return None

    def para_shape_payload(self, para_shape_id: int) -> bytes:
        flat = self._para_shape_records()
        return flat[para_shape_id].payload if 0 <= para_shape_id < len(flat) else b""

    def _border_fill_records(self) -> list[Record]:
        cached = self.__dict__.get("_bf_records")
        if cached is None:
            cached = [r for root in self.roots for r in root.walk() if r.tag == Tag.BORDER_FILL]
            self._bf_records = cached
        return cached

    def _para_shape_records(self) -> list[Record]:
        cached = self.__dict__.get("_ps_records")
        if cached is None:
            cached = [r for root in self.roots for r in root.walk() if r.tag == Tag.PARA_SHAPE]
            self._ps_records = cached
        return cached

    def para_format(self, para_shape_id: int) -> ParaFormat:
        data = self.para_shape_payload(para_shape_id)
        if not data:
            return ParaFormat()
        cache = self.__dict__.setdefault("_pf_cache", {})
        hit = cache.get(data)
        if hit is None:
            hit = cache[data] = self._parse_para_format(data)
        return hit

    def _parse_para_format(self, data: bytes) -> ParaFormat:
        ps = ParaShape.parse(data)
        kind = ps.attr3 & 0x1F if ps.has("attr3") else ps.field(0, 1)
        kind_name = _SPACING_NAMES.get(kind, "percent")
        value = ps.line_space2 if ps.has("line_space2") else ps.line_space
        if kind_name != "percent":
            value //= 2
        return ParaFormat(
            align=_ALIGNS.get(ps.field(2, 4), ParaFormat.align),
            left=_half(ps.left),
            right=_half(ps.right),
            indent=_half(ps.indent),
            space_before=_half(ps.before),
            space_after=_half(ps.after),
            line_spacing=LineSpacing(kind_name, value),
            # bit 7 set: Korean breaks between words (hwp2hwpx maps it to KEEP_WORD)
            word_break="word" if ps.field(7, 7) else "char",
            latin_break=_LATIN.get(ps.field(5, 6), "word"),
            widow_orphan=bool(ps.field(16, 16)),
            keep_with_next=bool(ps.field(17, 17)),
            keep_lines=bool(ps.field(18, 18)),
            page_break_before=bool(ps.field(19, 19)),
        )

    def derive_para_shape(self, base_id: int, **changes) -> int:
        """Copy PARA_SHAPE ``base_id``, apply ParaFormat changes, intern it."""
        changes = check_para_changes(changes)
        flat = self._para_shape_records()
        if not flat:
            raise ValueError("document has no paragraph shapes to derive from")
        ps = ParaShape.parse(flat[base_id if 0 <= base_id < len(flat) else 0].payload)
        for key, value in changes.items():
            if key == "align":
                ps.set_field(2, 4, ALIGN_CODES[value])
            elif key in _LENGTHS:
                setattr(ps, _LENGTHS[key], 2 * value)
            elif key == "line_spacing":
                code = LINE_SPACING_CODES[value.kind]
                raw = value.value if value.kind == "percent" else 2 * value.value
                ps.set_field(0, 1, code)
                ps.line_space = raw
                if ps.has("attr3"):
                    ps.attr3 = (ps.attr3 & ~0x1F) | code
                    ps.line_space2 = raw
            elif key == "word_break":
                ps.set_field(7, 7, 1 if value == "word" else 0)
            elif key == "latin_break":
                ps.set_field(5, 6, {v: k for k, v in _LATIN.items()}[value])
            else:
                ps.set_field(*_FLAG_BITS[key], 1 if value else 0)
        return self.intern_para_shape(ps.to_bytes())

    def intern_para_shape(self, data: bytes) -> int:
        flat = self._para_shape_records()
        for i, r in enumerate(flat):
            if r.payload == data:
                return i
        self._insert_after(flat[-1], Record(Tag.PARA_SHAPE, flat[-1].level, data))
        self._bump("para_shape")
        self.dirty = True
        return len(flat)

    # -- paragraph heads (bullets, numbering) ------------------------------------

    def _records(self, tag: int) -> list[Record]:
        return [r for root in self.roots for r in root.walk() if r.tag == tag]

    def heading(self, para_shape_id: int) -> Heading | None:
        data = self.para_shape_payload(para_shape_id)
        if not data:
            return None
        ps = ParaShape.parse(data)
        kind = ps.field(23, 24)
        return Heading(KINDS[kind], ps.head_id, ps.field(25, 27)) if kind else None

    def derive_heading(self, base_id: int, kind: str, head_id: int, level: int) -> int:
        """Copy PARA_SHAPE ``base_id`` with another head (attr1 bits 23-24 kind, 25-27
        level, ``head_id`` 1-based; Hancom leaves ``head_id`` 0 on outline heads)."""
        flat = self._para_shape_records()
        ps = ParaShape.parse(flat[base_id if 0 <= base_id < len(flat) else 0].payload)
        ps.set_field(23, 24, KINDS.index(kind))
        ps.set_field(25, 27, level)
        ps.head_id = head_id
        return self.intern_para_shape(ps.to_bytes())

    def numbering_def(self, numbering_id: int) -> tuple | None:
        recs = self._records(Tag.NUMBERING)
        if not 1 <= numbering_id <= len(recs):
            return None
        levels = heads.NumberingRecord.parse(recs[numbering_id - 1].payload).levels
        return (
            [lv.format for lv in levels],
            [lv.style for lv in levels],
            [lv.start for lv in levels],
        )

    def bullet_char(self, bullet_id: int) -> str | None:
        recs = self._records(Tag.BULLET)
        return (
            heads.bullet_char(recs[bullet_id - 1].payload) if 1 <= bullet_id <= len(recs) else None
        )

    def _add_head_record(self, tag: int, payload: bytes, name: str) -> int:
        """Append a NUMBERING/BULLET record where Hancom keeps them: after the last one of
        its kind, else before the bullets / paragraph shapes (… TAB_DEF, NUMBERING, BULLET,
        PARA_SHAPE …)."""
        same = self._records(tag)
        if same:
            rec = Record(tag, same[-1].level, payload)
            self._insert_after(same[-1], rec)
        else:
            later = (Tag.BULLET, Tag.PARA_SHAPE) if tag == Tag.NUMBERING else (Tag.PARA_SHAPE,)
            nxt = next(r for t in later for r in self._records(t))
            rec = Record(tag, nxt.level, payload)
            self._insert_before(nxt, rec)
        self._bump(name)
        self.dirty = True
        return len(same) + 1

    def _insert_before(self, anchor: Record, rec: Record) -> None:
        self.__dict__.pop("_ps_records", None)
        self.__dict__.pop("_bf_records", None)
        for root in self.roots:
            for r in root.walk():
                if anchor in r.children:
                    r.children.insert(r.children.index(anchor), rec)
                    return
        self.roots.insert(self.roots.index(anchor), rec)

    def intern_bullet(self, char: str) -> int:
        for i, r in enumerate(self._records(Tag.BULLET)):
            if heads.bullet_char(r.payload) == char:
                return i + 1
        return self._add_head_record(Tag.BULLET, heads.build_bullet(char), "bullet")

    def add_numbering(self, n: Numbering) -> int:
        data = heads.build_numbering(n.formats, n.styles, n.start)
        return self._add_head_record(Tag.NUMBERING, data, "numbering")

    def face(self, lang: str, idx: int) -> str | None:
        names = self.face_names.get(lang, [])
        return names[idx].name if 0 <= idx < len(names) else None

    def char_format(self, char_shape_id: int) -> CharFormat:
        if not 0 <= char_shape_id < len(self.char_shapes):
            return CharFormat()
        cs = self.char_shapes[char_shape_id]
        fonts = Fonts(*(self.face(lang, i) for lang, i in zip(LANGS, cs.face_ids, strict=True)))
        return CharFormat(
            font=fonts.hangul,
            size=cs.base_size,
            bold=cs.bit(CharShape.BOLD),
            italic=cs.bit(CharShape.ITALIC),
            underline=(
                Underline.NONE
                if cs.field(*_UNDERLINE_KIND) == _STRUCK and cs.field(*_STRIKE)
                else _UNDERLINE[cs.field(*_UNDERLINE_KIND)]
            ),
            strike=cs.field(18, 20) != 0 and cs.field(*_STRIKE_SHAPE) <= _LAST_STRIKE_LINE,
            superscript=cs.bit(CharShape.SUPERSCRIPT),
            subscript=cs.bit(CharShape.SUBSCRIPT),
            color=color_from_colorref(cs.text_color) or "#000000",
            spacing=cs.spacings[0],
            ratio=cs.ratios[0],
            relative_size=cs.rel_sizes[0],
            offset=cs.offsets[0],
            shade_color=color_from_colorref(cs.shade_color),
            emphasis=_EMPHASIS.get(cs.field(21, 24), Emphasis.NONE),
            fonts=fonts,
        )


_ALIGNS = {v: k for k, v in ALIGN_CODES.items()}
_EMPHASIS = {v: k for k, v in EMPHASIS_CODES.items()}
_PER_LANG = {
    "spacing": "spacings",
    "ratio": "ratios",
    "relative_size": "rel_sizes",
    "offset": "offsets",
}
_SPACING_NAMES = {v: k for k, v in LINE_SPACING_CODES.items()}
_LATIN = {0: "word", 1: "hyphen", 2: "char"}
_LENGTHS = {
    "left": "left",
    "right": "right",
    "indent": "indent",
    "space_before": "before",
    "space_after": "after",
}
_FLAG_BITS = {
    "widow_orphan": (16, 16),
    "keep_with_next": (17, 17),
    "keep_lines": (18, 18),
    "page_break_before": (19, 19),
}


def _half(raw: int) -> int:
    """A doubled PARA_SHAPE length in HWPUNIT (odd values are character units: the count)."""
    return (raw - 1) // 2 if raw & 1 else raw // 2


class Hwp5Style(StyleMixin):
    """A STYLE record (by its position in DocInfo, which paragraphs refer to)."""

    def __init__(self, doc: Hwp5Document, style_id: int):
        self.doc, self.id = doc, style_id

    @property
    def _record(self) -> Style:
        return self.doc.docinfo.styles[self.id]

    @property
    def name(self) -> str:
        return self._record.name

    @property
    def eng_name(self) -> str:
        return self._record.eng_name

    @property
    def kind(self) -> str:
        """``"para"`` (문단 스타일) or ``"char"`` (글자 스타일)."""
        rest = self._record.rest
        return "char" if rest and rest[0] & 0x07 == 1 else "para"

    def _para_ref(self) -> int:
        return self._record.para_shape_id

    def _char_ref(self) -> int:
        return self._record.char_shape_id

    def _set_refs(self, *, para: int | None = None, char: int | None = None) -> None:
        self.doc.docinfo.set_style_refs(self.id, para=para, char=char)


CTRL_CLICK_HERE = make_ctrl_id("%clk")
CTRL_UNKNOWN_FIELD = make_ctrl_id("%unk")
_FIELD_START, _FIELD_END = 3, 4  # control codes of a field's start (extended) and end (inline)
# field CTRL_HEADER property (UINT32 after the control id) bit 15: the field was filled in;
# Hancom writes an untouched one's guide as its text (HWPX ``dirty``, #74)
_FIELD_DIRTY = 1 << 15


def _param_string(ctrl_data: Record | None, item_id: int = 0x40000000) -> str:
    """A string item of a CTRL_DATA parameter set (id 0x40000000 is a field's name):
    set id UINT16, item count INT16, then items: id UINT32, type UINT16 (1 = string: WORD
    length + WCHAR). E.g. ``1b02 0100 00000040 0100 0300 …`` is one string of 3 characters."""
    if ctrl_data is None or len(ctrl_data.payload) < 4:
        return ""
    data = ctrl_data.payload
    (count,) = struct.unpack_from("<h", data, 2)
    pos = 4
    for _ in range(max(count, 0)):
        if pos + 6 > len(data):
            break
        iid, kind = struct.unpack_from("<IH", data, pos)
        pos += 6
        if kind != 1:
            break
        (n,) = struct.unpack_from("<H", data, pos)
        text = data[pos + 2 : pos + 2 + 2 * n].decode("utf-16-le", "replace")
        pos += 2 + 2 * n
        if iid == item_id:
            return text
    return ""


CTRL_COMPOSE = make_ctrl_id("tcps")
CTRL_NEW_NUMBER, CTRL_PAGE_HIDING = make_ctrl_id("nwno"), make_ctrl_id("pghd")
_FIELD_KINDS = {make_ctrl_id(k): v for k, v in FIELD_KINDS.items()}


def _field_command(ctrl: Record) -> str:
    """A field CTRL_HEADER's command: ctrl id, property UINT32, etc BYTE, HWPString."""
    data = ctrl.payload
    if len(data) < 11:
        return ""
    (n,) = struct.unpack_from("<H", data, 9)
    return data[11 : 11 + 2 * n].decode("utf-16-le", "replace")


def _field_dirty(ctrl: Record) -> bool:
    data = ctrl.payload
    return len(data) < 8 or bool(struct.unpack_from("<I", data, 4)[0] & _FIELD_DIRTY)


def _without_guides(tokens: list[Token]) -> list[Token]:
    """``tokens`` less what untouched click-here fields in them hold: their guide (#74)."""
    out, skip = [], 0
    for t in tokens:
        if skip:
            skip += t.code == _FIELD_START
            skip -= t.code == _FIELD_END
            continue
        if (
            t.code == _FIELD_START
            and t.ctrl is not None
            and _ctrl_id(t.ctrl) == CTRL_CLICK_HERE
            and not _field_dirty(t.ctrl)
        ):
            skip = 1
            continue
        out.append(t)
    return out


class Hwp5Field(FieldBase):
    """A click-here field: an extended control (code 3) with a '%clk' CTRL_HEADER (property
    UINT32, etc BYTE, command HWPString, instance id …) and a CTRL_DATA holding its name,
    up to the next field end (code 4)."""

    def __init__(self, para: Hwp5Paragraph, ctrl: Record):
        self.para, self.ctrl = para, ctrl

    @property
    def name(self) -> str:
        return _param_string(self.ctrl.child(Tag.CTRL_DATA))

    @property
    def guide(self) -> str:
        return parse_guide(_field_command(self.ctrl))

    def _span(self, tokens: list[Token]) -> tuple[int, int | None]:
        """Index of the start token and of its own end (fields nest: hwp2hwpx ``field``)."""
        start = next(i for i, t in enumerate(tokens) if t.ctrl is self.ctrl)
        depth = 0
        for i in range(start + 1, len(tokens)):
            if tokens[i].code == _FIELD_START:
                depth += 1
            elif tokens[i].code == _FIELD_END:
                if depth == 0:
                    return start, i
                depth -= 1
        return start, None

    @property
    def _dirty(self) -> bool:
        return _field_dirty(self.ctrl)

    def _mark_dirty(self) -> None:
        data = bytearray(self.ctrl.payload)
        if len(data) >= 8:
            struct.pack_into("<I", data, 4, struct.unpack_from("<I", data, 4)[0] | _FIELD_DIRTY)
            self.ctrl.payload = bytes(data)

    @property
    def value(self) -> str:
        """The field's text; "" while it is untouched (its text is then the guide Hancom
        shows in its place, #74)."""
        if not self._dirty:
            return ""
        tokens = self.para._tokens()
        start, end = self._span(tokens)
        inside = _without_guides(tokens[start + 1 : end])
        out = [t.visible_text for t in inside if t.code != PARA_BREAK]
        if end is None and self.para.container is not None:  # continues in later paragraphs
            paras = self.para.container.paras()
            i = next(k for k, r in enumerate(paras) if r is self.para.record)
            for rec in paras[i + 1 :]:
                out.append("\n")
                rest = read_tokens(rec)
                stop = next((k for k, t in enumerate(rest) if t.code == _FIELD_END), None)
                out += [t.visible_text for t in rest[:stop] if t.code != PARA_BREAK]
                if stop is not None:
                    break
        return "".join(out)

    @value.setter
    def value(self, text: str) -> None:
        if text:
            te.check_text(str(text), "value")
        tokens = self.para._tokens()
        start, end = self._span(tokens)
        if end is None:
            raise ValueError(f"field {self.name!r} spans paragraphs; only one-paragraph fields "
                             "can be filled")  # fmt: skip
        inside = [t for t in tokens[start + 1 : end] if t.is_text]
        # an untouched field's text is the guide, in Hancom's guide char shape (red)
        cs = inside[0].cs if inside and self._dirty else tokens[start].cs
        self._mark_dirty()  # as Hancom marks a field filled in, or emptied
        new = text_tokens(str(text), cs, self.para._tab_data(tokens)) if text else []
        # the text goes; marks of fields nested inside stay (as in HWPX)
        kept = [t for t in tokens[start + 1 : end] if not t.is_text and t.code not in _TEXTLIKE]
        self.para._commit(tokens[: start + 1] + new + kept + tokens[end:])


class Hwp5Document(
    ListDocumentMixin, StyleDocumentMixin, FormDocumentMixin, FieldDocumentMixin, RenderMixin
):
    format = "hwp5"

    def __init__(self, file: Hwp5File):
        self.file = file
        self.ids = IdSource(file.source)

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
        """Tables in the body text (not those inside cells: see ``iter_tables``)."""
        return [t for p in self.paragraphs for t in p.tables]

    def iter_tables(self, *, nested: bool = True) -> Iterator[Hwp5Table]:
        """Every table in reading order; ``nested``: also those inside cells (and headers,
        footers, text boxes), each right after the paragraph holding it."""
        for p in self.iter_paragraphs(nested=nested):
            yield from p.tables

    def iter_pictures(self, *, nested: bool = True) -> Iterator[Hwp5Picture]:
        for p in self.iter_paragraphs(nested=nested):
            yield from p.pictures

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.iter_paragraphs())

    def _numbering_def(self, numbering_id: int):
        return self.docinfo.numbering_def(numbering_id)

    def _bullet_char(self, bullet_id: int):
        return self.docinfo.bullet_char(bullet_id)

    def _intern_bullet(self, char: str) -> int:
        return self.docinfo.intern_bullet(char)

    def _intern_numbering(self, n: Numbering) -> int:
        count = len(self.docinfo._records(Tag.NUMBERING))
        found = self._matching_numbering(n, count)
        return found if found is not None else self.docinfo.add_numbering(n)

    # -- editing --------------------------------------------------------------

    def add_paragraph(self, text: str = "", **fmt) -> Hwp5Paragraph:
        """Append a paragraph to the end of the last section."""
        return self.sections[-1].add_paragraph(text, **fmt)

    def _click_fields(self) -> list[Hwp5Field]:
        return [
            Hwp5Field(p, c)
            for p in self.iter_paragraphs()
            for c in p.controls
            if _ctrl_id(c) == CTRL_CLICK_HERE
        ]

    # -- style hooks (see styles.py) ------------------------------------------------

    def _style_list(self) -> list[Hwp5Style]:
        return [Hwp5Style(self, i) for i in range(len(self.docinfo.styles))]

    def _create_style(self, name, eng_name, base, para_ref, char_ref) -> Hwp5Style:
        return Hwp5Style(self, self.docinfo.add_style(name, eng_name, base.id, para_ref, char_ref))

    def _derive_para(self, base: int, **changes) -> int:
        return self.docinfo.derive_para_shape(base, **changes)

    def _replace_para_refs(self, paragraphs, new: int) -> None:
        """Many paragraphs at once, re-chaining each paragraph list once (a style edit can
        touch thousands of paragraphs)."""
        for p in paragraphs:
            p._replace_para_ref(new, rechain=False)
        _rechain_all(self, paragraphs)

    def _replace_char_refs(self, paragraphs, mapping: dict[int, int]) -> None:
        changed = [p for p in paragraphs if p._replace_char_refs(mapping, rechain=False)]
        _rechain_all(self, changed)

    def _derive_char(self, base: int, **changes) -> int:
        return self.docinfo.derive_char_shape(base, **changes)

    def _para_format_of(self, ref: int) -> ParaFormat:
        return self.docinfo.para_format(ref)

    def _char_format_of(self, ref: int) -> CharFormat:
        return self.docinfo.char_format(ref)

    def add_table(self, rows: int, cols: int, **kw) -> Hwp5Table:
        """Append a table (rows × cols, as wide as the column) at the end of the document."""
        return self.sections[-1].add_table(rows, cols, **kw)

    def add_picture(self, image, **kw) -> Hwp5Picture:
        """Append a paragraph holding an inline picture (path or bytes of PNG/JPEG/GIF/BMP)."""
        return self.sections[-1].add_picture(image, **kw)

    @property
    def pictures(self) -> list[Hwp5Picture]:
        return [x for p in self.iter_paragraphs() for x in p.pictures]

    @property
    def shapes(self) -> list[Hwp5Shape]:
        """Drawing objects (lines, rectangles, text boxes, groups, pictures, OLE objects,
        charts …) in reading order, those in cells and text boxes included; the members of
        a group are its ``children``."""
        return [x for p in self.iter_paragraphs() for x in p.shapes]

    def iter_shapes(self) -> Iterator[Hwp5Shape]:
        """Every shape, group members right after their group."""
        for s in self.shapes:
            yield from s.walk()

    @property
    def charts(self) -> list[Hwp5Shape]:
        """Chart objects. HWP 5 keeps a chart in Hancom's own format inside an OLE object;
        its ``chart`` (the data) is not read (None)."""
        return [s for s in self.iter_shapes() if s.kind == "chart"]

    def add_textbox(self, text: str = "", **kw) -> Hwp5Shape:
        """Append a paragraph holding a text box (see ``Hwp5Paragraph.add_textbox``)."""
        return self.sections[-1].add_textbox(text, **kw)

    def add_rect(self, width: int, height: int, **kw) -> Hwp5Shape:
        return self.sections[-1].add_rect(width, height, **kw)

    def add_line(self, length: int | None = None, **kw) -> Hwp5Shape:
        return self.sections[-1].add_line(length, **kw)

    @property
    def headers(self) -> list[Hwp5HeaderFooter]:
        """Every header (머리말) in the document, in reading order."""
        return [h for s in self.sections for h in s.headers]

    @property
    def footers(self) -> list[Hwp5HeaderFooter]:
        """Every footer (꼬리말) in the document, in reading order."""
        return [f for s in self.sections for f in s.footers]

    def add_header(self, text: str = "", *, page="both") -> Hwp5HeaderFooter:
        """Add a header from the first page on (``page``: 'both', 'even' or 'odd')."""
        return self.sections[0].add_header(text, page=page)

    def add_footer(self, text: str = "", *, page="both") -> Hwp5HeaderFooter:
        """Add a footer from the first page on (``page``: 'both', 'even' or 'odd')."""
        return self.sections[0].add_footer(text, page=page)

    def _paragraph_holding(self, ctrl: Record) -> Hwp5Paragraph | None:
        """The paragraph whose controls include ``ctrl``, with its paragraph list."""
        for sec in self.sections:
            found = _find_holder(self, sec, sec.roots, sec._list, ctrl)
            if found is not None:
                return found
        return None

    def _header_footer_ctrls(self) -> Iterator[Record]:
        for s in self.sections:
            for root in s.roots:
                for r in root.walk():
                    if r.tag == Tag.CTRL_HEADER and _ctrl_id(r) in (hf.CTRL_HEAD, hf.CTRL_FOOT):
                        yield r

    def _embed(self, data: bytes) -> tuple[int, img.ImageInfo]:
        info = img.probe(data)
        compress = self.file.header.compressed and not info.compressed
        ref, storage = self.docinfo.add_bin_data(info.ext, compress=compress)
        self.file.set_stream(pic.bin_stream_name(storage, info.ext), data, compress=compress)
        return ref, info

    def _bin_bytes(self, ref: int) -> tuple[str, bytes] | None:
        entries = self.docinfo.bin_data()
        if not 1 <= ref <= len(entries) or not entries[ref - 1].embedded:
            return None
        e = entries[ref - 1]
        name = pic.bin_stream_name(e.storage_id, e.ext)
        if not self.file.exists(name):
            return None
        mode = (e.attr >> 4) & 3  # 0: follow the document, 1: compressed, 2: stored
        compressed = mode == 1 or (mode == 0 and self.file.header.compressed)
        data = self.file.stream(name, decompress=compressed)
        return e.ext or img.sniff_ext(data) or "", data

    def _ole_bytes(self, ref: int) -> bytes | None:
        """Contents of an OLE object's BinData stream (BIN_DATA kind 2, ``BINxxxx.OLE``)."""
        entries = self.docinfo.bin_data()
        if not 1 <= ref <= len(entries) or entries[ref - 1].storage_id is None:
            return None
        e = entries[ref - 1]
        prefix = f"bindata/bin{e.storage_id:04x}.ole"
        name = next((n for n in self.file.streams() if n.lower() == prefix), None)
        if name is None:
            return None
        mode = (e.attr >> 4) & 3
        compressed = mode == 1 or (mode == 0 and self.file.header.compressed)
        try:
            return self.file.stream(name, decompress=compressed)
        except Exception:  # stored although the document is compressed
            return self.file.stream(name, decompress=False)

    def replace(self, old: str, new: str) -> int:
        """Replace ``old`` with ``new`` everywhere (within runs); returns the count."""
        te.check_text(new, "new")
        if not old:
            raise ValueError("old must not be empty")
        return sum(p.replace(old, new) for p in list(self.iter_paragraphs()))

    # -- saving ---------------------------------------------------------------

    def validate(self) -> list[str]:
        from .validate import check_document

        return check_document(self)

    def to_bytes(self, *, validate: bool = True) -> bytes:
        """The file. After body edits the text preview (``PrvText``) is rebuilt; the preview
        image is kept (every Hancom-saved HWP 5 file in the corpus has one)."""
        if "sections" in self.__dict__:
            changed = False
            for s in self.sections:
                if s.dirty:
                    self.file.set_records(s.stream, s.roots)
                    s.dirty = False
                    changed = True
            if changed and self.file.exists("PrvText"):
                self.file.set_stream("PrvText", self.preview_text.encode("utf-16-le"))
        if "docinfo" in self.__dict__ and self.docinfo.dirty:
            self.file.set_records("DocInfo", self.docinfo.roots)
            self.docinfo.dirty = False
        if validate:
            problems = self.validate()
            if problems:
                from ..errors import ValidationError

                raise ValidationError(problems)
        return self.file.to_bytes()

    def save(self, path: str | Path, *, validate: bool = True) -> None:
        """Write this HWP 5 document to ``path``, which must end in ``.hwp`` (any case).

        A ``.hwpx`` name raises :class:`ValueError` pointing to ``save_as`` (which converts),
        and so does any other name (``.txt``, ``.pdf``, none): an HWP 5 file under that name
        is not what the name claims. ``to_bytes`` gives the bytes for other targets."""
        if Path(path).suffix.lower() == ".hwpx":  # an HWP 5 file named .hwpx (#68)
            raise ValueError("save writes HWP 5: use save_as to convert to .hwpx")
        target_suffix(path, (".hwp",), "save")  # .txt, .pdf, no extension (#95)
        Path(path).write_bytes(self.to_bytes(validate=validate))

    def to_hwpx(self, *, validate: bool = True):
        """This document converted to HWPX, as an :class:`HwpxDocument` (formatting kept;
        see :mod:`pyhangeul.conversion`). Its ``conversion_warnings`` lists what could not
        be carried over (empty when nothing was lost)."""
        from ..conversion import hwp5_to_hwpx
        from ..hwpx.document import HwpxDocument
        from ..hwpx.package import HwpxPackage

        result = hwp5_to_hwpx(Hwp5File(self.to_bytes(validate=validate)))
        doc = HwpxDocument(HwpxPackage(result.data))
        doc.conversion_warnings = result.warnings
        if validate:
            problems = doc.validate()
            if problems:
                from ..errors import ValidationError

                raise ValidationError(problems)
        return doc

    def save_as(self, path: str | Path, *, validate: bool = True) -> list[str]:
        """Save in the format the file name asks for: ``.hwp`` as is, ``.hwpx`` converted
        (any case); any other name raises :class:`ValueError`. Returns the conversion
        warnings (empty when nothing was lost)."""
        suffix = target_suffix(path, (".hwp", ".hwpx"), "save_as")
        if suffix == ".hwp":
            self.save(path, validate=validate)
            return []
        doc = self.to_hwpx(validate=validate)
        Path(path).write_bytes(doc.pkg.source)
        return list(doc.conversion_warnings)

    @property
    def preview_text(self) -> str:
        """The text preview as Hancom writes it (cells as ``<…>``, CRLF lines, ≤ 1022 chars)."""
        from .preview import preview_text

        return preview_text([s.roots for s in self.sections])


class _ParaList:
    """A paragraph list inside ``records``: a section body, or a cell after its LIST_HEADER."""

    def __init__(self, records: list[Record], header: Record | None = None):
        self.records = records
        self.header = header

    def paras(self) -> list[Record]:
        if self.header is None:
            return [r for r in self.records if r.tag == Tag.PARA_HEADER]
        out = []
        i = _index(self.records, self.header) + 1
        while i < len(self.records) and self.records[i].tag == Tag.PARA_HEADER:
            out.append(self.records[i])
            i += 1
        return out

    def insert_after(self, anchor: Record, rec: Record) -> None:
        self.records.insert(_index(self.records, anchor) + 1, rec)
        self._fix()

    def insert_before(self, anchor: Record, rec: Record) -> None:
        self.records.insert(_index(self.records, anchor), rec)
        self._fix()

    def remove(self, rec: Record) -> None:
        if len(self.paras()) <= 1:
            raise ValueError("a paragraph list must keep at least one paragraph")
        if self.header is None:
            paras = self.paras()
            keep = paras[-2] if rec is paras[-1] else paras[-1]
            i = section_tail_start(rec)
            if i is not None:
                keep.children.extend(rec.children[i:])
                del rec.children[i:]
        self.records.pop(_index(self.records, rec))
        self._fix()

    def _fix(self) -> None:
        paras = self.paras()
        set_last_in_list(paras)
        if self.header is None:
            _move_section_tail(paras)
        if self.header is not None:
            # Every LIST_HEADER (cell, header/footer, note …) starts with the paragraph count.
            self.header.payload = struct.pack("<i", len(paras)) + self.header.payload[4:]


def section_tail_start(para: Record) -> int | None:
    """Index of the memo list hanging under a section's last paragraph (MEMO_LIST or, in old
    files, a bare LIST_HEADER directly under the paragraph), or None."""
    for i, c in enumerate(para.children):
        if c.tag in (Tag.MEMO_LIST, Tag.LIST_HEADER):
            return i
    return None


def _move_section_tail(paras: list[Record]) -> None:
    """Keep the section's memo list (MEMO_LIST and what follows it) under its last paragraph.

    Hancom stores memos as children of the section's final paragraph; readers look for them
    there, so after inserting or deleting at the end the tail has to move along.
    """
    last = paras[-1]
    for p in paras[:-1]:
        i = section_tail_start(p)
        if i is not None:
            last.children.extend(p.children[i:])
            del p.children[i:]
            return


def _index(records: list[Record], rec: Record) -> int:
    for i, r in enumerate(records):
        if r is rec:
            return i
    raise ValueError("record is not in this list")


class Hwp5Section(PageSetupMixin):
    def __init__(self, doc: Hwp5Document, index: int, stream: str, roots: list[Record]):
        self.doc, self.index, self.stream, self.roots = doc, index, stream, roots
        self.dirty = False
        self._list = _ParaList(roots)

    @property
    def paragraphs(self) -> list[Hwp5Paragraph]:
        return [Hwp5Paragraph(self.doc, r, self, self._list) for r in self._list.paras()]

    def add_paragraph(self, text: str = "", **fmt) -> Hwp5Paragraph:
        return self.paragraphs[-1].insert_paragraph_after(text, **fmt)

    def add_table(self, rows: int, cols: int, **kw) -> Hwp5Table:
        return self.paragraphs[-1].insert_table_after(rows, cols, **kw)

    def add_picture(self, image, **kw) -> Hwp5Picture:
        p = self.paragraphs[-1].insert_paragraph_after()
        return p.add_picture(image, **kw)

    def add_textbox(self, text: str = "", **kw) -> Hwp5Shape:
        te.check_text(text)
        return self.paragraphs[-1].insert_paragraph_after().add_textbox(text, **kw)

    def add_rect(self, width: int, height: int, **kw) -> Hwp5Shape:
        return self.paragraphs[-1].insert_paragraph_after().add_rect(width, height, **kw)

    def add_line(self, length: int | None = None, **kw) -> Hwp5Shape:
        return self.paragraphs[-1].insert_paragraph_after().add_line(length, **kw)

    @property
    def headers(self) -> list[Hwp5HeaderFooter]:
        return [x for x in self._headers_footers() if not x.is_footer]

    @property
    def footers(self) -> list[Hwp5HeaderFooter]:
        return [x for x in self._headers_footers() if x.is_footer]

    def _headers_footers(self) -> list[Hwp5HeaderFooter]:
        out = []
        for p in self.paragraphs:
            for q in (p, *p.iter_nested()):
                out += q.headers_footers
        return out

    def add_header(self, text: str = "", *, page="both") -> Hwp5HeaderFooter:
        """Add a header to the section's first paragraph (it applies from the section start)."""
        return self.paragraphs[0].add_header_footer(text, footer=False, page=page)

    def add_footer(self, text: str = "", *, page="both") -> Hwp5HeaderFooter:
        return self.paragraphs[0].add_header_footer(text, footer=True, page=page)

    def _page_def_record(self) -> Record | None:
        for r in self.roots:
            for rec in r.walk():
                if rec.tag == Tag.PAGE_DEF and len(rec.payload) >= 40:
                    return rec
        return None

    def _page_def(self) -> tuple[int, ...] | None:
        """PAGE_DEF: width, height, left, right, top, bottom, header, footer, gutter, attr."""
        rec = self._page_def_record()
        return struct.unpack_from("<10I", rec.payload) if rec is not None else None

    @property
    def text_width(self) -> int:
        """Body width of the section's page (paper width minus left/right margins and gutter)."""
        pd = self._page_def()
        if pd is None:
            return 42520
        w, h, left, right, *_rest, gutter, attr = pd
        if attr & 1:  # landscape: the stored paper size is portrait
            w = h
        return w - left - right - gutter

    def _page(self) -> tuple[PageSize, bool, PageMargins]:
        pd = self._page_def()
        if pd is None:
            return A4, False, PageMargins()
        w, h, left, right, top, bottom, header, footer, gutter, attr = pd
        return (
            PageSize(w, h),
            bool(attr & 1),
            PageMargins(left, right, top, bottom, header, footer, gutter),
        )

    def _set_page(self, size: PageSize, landscape: bool, m: PageMargins) -> None:
        check_page(size, landscape, m)
        rec = self._page_def_record()
        if rec is None:
            raise ValueError("this section has no page definition (PAGE_DEF)")
        old_width = self.text_width
        attr = struct.unpack_from("<I", rec.payload, 36)[0]
        attr = attr | 1 if landscape else attr & ~1
        vals = (size.width, size.height, m.left, m.right, m.top, m.bottom)
        hf_ = (m.header & 0xFFFFFFFF, m.footer & 0xFFFFFFFF)  # may be negative
        rec.payload = struct.pack("<10I", *vals, *hf_, m.gutter, attr) + rec.payload[40:]
        self._page_width_changed(self.text_width - old_width, m)
        self.dirty = True

    def _page_width_changed(self, delta: int, m: PageMargins) -> None:
        """Keep the cached layout in step with a new body width: line widths of the body
        (single-column sections) and the header/footer lists (width, margin height)."""
        width = self.text_width
        for p in self.paragraphs[0].headers_footers:
            lh = p.ctrl.child(Tag.LIST_HEADER)
            if lh is not None and len(lh.payload) >= 16:
                height = max(m.footer if p.is_footer else m.header, 0)
                lh.payload = lh.payload[:8] + struct.pack("<II", width, height) + lh.payload[16:]
            _widen_lines(p._list.paras(), delta)
        if delta and self._columns() == 1:
            _widen_lines(self._list.paras(), delta)

    def _columns(self) -> int:
        for c in self.paragraphs[0].controls:
            if _ctrl_id(c) == CTRL_COLUMN and len(c.payload) >= 6:
                return (struct.unpack_from("<H", c.payload, 4)[0] >> 2) & 0xFF or 1
        return 1

    # -- page numbers ----------------------------------------------------------

    def _page_number_ctrl(self) -> tuple[Hwp5Paragraph, Record] | None:
        # Hancom keeps a pgnp wherever it was put, often in a cell of the heading box:
        # look in every paragraph list of the section, as HWPX finds hp:pageNum (#89)
        for p in (q for b in self.paragraphs for q in (b, *b.iter_nested())):
            for c in p.controls:
                if _ctrl_id(c) == CTRL_PAGE_NUMBER:
                    return p, c
        return None

    @property
    def page_number(self) -> PageNumber | None:
        """쪽 번호 매기기 of this section (the ``pgnp`` control, in the body or in a cell, text
        box …), None when there is none."""
        found = self._page_number_ctrl()
        if found is None or len(found[1].payload) < 16:
            return None
        attr, _num, _user, _before, after = struct.unpack_from("<IHHHH", found[1].payload, 4)
        pos, fmt = (attr >> 8) & 0xF, attr & 0xFF
        return PageNumber(
            PAGE_NUMBER_POSITIONS[pos] if pos < len(PAGE_NUMBER_POSITIONS) else "none",
            PAGE_NUMBER_FORMATS[fmt] if fmt < len(PAGE_NUMBER_FORMATS) else "digit",
            chr(after) if after else "",
        )

    @page_number.setter
    def page_number(self, value: PageNumber | None) -> None:
        found = self._page_number_ctrl()
        if value is None:
            if found is not None:
                owner, ctrl = found
                owner._commit([t for t in owner._tokens() if t.ctrl is not ctrl])
                self.dirty = True
            return
        if not isinstance(value, PageNumber):
            raise TypeError(f"page_number must be PageNumber or None, not {value!r}")
        attr = PAGE_NUMBER_FORMATS.index(value.format) | PAGE_NUMBER_POSITIONS.index(value.pos) << 8
        side = ord(value.side_char) if value.side_char else 0
        # attr, number, user symbol, prefix, suffix: Hancom writes the side char as suffix
        payload = struct.pack("<IIHHHH", CTRL_PAGE_NUMBER, attr, 0, 0, 0, side)
        if found is not None:
            found[1].payload = payload + found[1].payload[16:]
            self.dirty = True
            return
        first = self.paragraphs[0]
        ctrl = Record(Tag.CTRL_HEADER, first.record.level + 1, payload)
        tokens = first._tokens()
        i = 0
        while i < len(tokens) and tokens[i].code == 2:  # after secd/cold, before headers
            i += 1
        cs = tokens[min(i, len(tokens) - 1)].cs if tokens else 0
        data = struct.pack("<I", CTRL_PAGE_NUMBER) + bytes(8)
        seg = Segment(Kind.EXTENDED, 0, code=_PAGE_CTRL_CODE, data=data)
        tokens.insert(i, Token(cs, seg=seg, ctrl=ctrl))
        first._commit(tokens)
        self.dirty = True

    @property
    def start_page(self) -> int:
        """Page number the section starts with; 0 continues from the previous section."""
        sec = self._section_def()
        return struct.unpack_from("<H", sec.payload, 20)[0] if sec is not None else 0

    @start_page.setter
    def start_page(self, value: int) -> None:
        sec = self._section_def()
        if sec is None or len(sec.payload) < 22:
            raise ValueError("this section has no section definition")
        if not 0 <= int(value) < 0x10000:
            raise ValueError(f"start_page must be 0 … 65535, not {value!r}")
        sec.payload = sec.payload[:20] + struct.pack("<H", int(value)) + sec.payload[22:]
        self.dirty = True

    @property
    def _outline_id(self) -> int:
        """1-based NUMBERING id the section's outline heads (개요 번호) count with."""
        sec = self._section_def()
        return struct.unpack_from("<H", sec.payload, 18)[0] if sec is not None else 0

    def _section_def(self) -> Record | None:
        return next((c for c in self.paragraphs[0].controls if _ctrl_id(c) == CTRL_SECTION), None)

    def _margin(self, footer: bool) -> int:
        pd = self._page_def()
        return pd[7 if footer else 6] if pd else 4252


_TEXTLIKE = frozenset({9, 10, 24, 30, 31})


class Hwp5Run:
    """A run of characters sharing one CharShape. Re-fetch ``paragraph.runs`` after edits
    that change run boundaries."""

    def __init__(self, para: Hwp5Paragraph, index: int):
        self.paragraph = para
        self.index = index

    def _range(self, tokens: list[Token]) -> tuple[int, int]:
        groups = _visible_groups(tokens)
        if self.index >= len(groups):
            raise IndexError("run no longer exists (re-fetch paragraph.runs)")
        return groups[self.index]

    @property
    def char_shape_id(self) -> int:
        tokens = self.paragraph._tokens()
        return tokens[self._range(tokens)[0]].cs

    @property
    def text(self) -> str:
        tokens = self.paragraph._tokens()
        a, b = self._range(tokens)
        return "".join(t.visible_text for t in tokens[a:b])

    @text.setter
    def text(self, value: str) -> None:
        te.check_text(value)
        tokens = self.paragraph._tokens()
        a, b = self._range(tokens)
        cs = tokens[a].cs
        # the new text goes where the old text began: marks before it (a hyperlink's start
        # after "앞 ") stay after it, so the text stays on its side of a field mark (#92)
        first = next((i for i in range(a, b) if _is_textlike(tokens[i])), b)
        before = [t for t in tokens[a:first] if not _is_textlike(t)]
        after = [t for t in tokens[first:b] if not _is_textlike(t)]
        new = text_tokens(value, cs, self.paragraph._tab_data(tokens))
        tokens[a:b] = before + new + after
        self.paragraph._commit(tokens)

    @property
    def char_format(self) -> CharFormat:
        return self.paragraph.doc.docinfo.char_format(self.char_shape_id)

    def set_format(self, **changes) -> None:
        """Change formatting, e.g. ``run.set_format(bold=True, size=pt(12))``."""
        tokens = self.paragraph._tokens()
        a, b = self._range(tokens)
        cs = self.paragraph.doc.docinfo.derive_char_shape(tokens[a].cs, **changes)
        for t in tokens[a:b]:
            t.cs = cs
        self.paragraph._commit(tokens)

    def __repr__(self) -> str:
        return f"<Run {self.text!r} cs={self.char_shape_id}>"


def _is_textlike(t: Token) -> bool:
    return t.is_text or t.code in _TEXTLIKE


def _is_memo(ctrl: Record) -> bool:
    """Hancom's HWP 5 memo: an '%unk' field whose command starts with "MEMO/" (its text is
    in a memo list of the section, not in the field)."""
    return _ctrl_id(ctrl) == CTRL_UNKNOWN_FIELD and _field_command(ctrl).startswith("MEMO/")


def _without_fields(tokens: list[Token]) -> list[Token]:
    """``tokens`` less the start and end marks of the fields that start and end in them
    (memos kept): what ``Paragraph.text = …`` drops with the text (#92)."""
    drop, open_ = set(), []
    for i, t in enumerate(tokens):
        if t.code == _FIELD_START:
            open_.append(i)
        elif t.code == _FIELD_END and open_:
            start = open_.pop()
            ctrl = tokens[start].ctrl
            if ctrl is None or not _is_memo(ctrl):
                drop.update((start, i))
    return [t for i, t in enumerate(tokens) if i not in drop]


def _visible_groups(tokens: list[Token]) -> list[tuple[int, int]]:
    """Run groups, excluding a trailing group that holds only the paragraph break."""
    groups = run_groups(tokens)
    if len(groups) > 1:
        a, b = groups[-1]
        if all(t.code == PARA_BREAK for t in tokens[a:b]):
            groups.pop()
    return groups


def _add_run_props(cls):
    for name in CHAR_FORMAT_FIELDS:

        def getter(self, _n=name):
            return getattr(self.char_format, _n)

        def setter(self, value, _n=name):
            self.set_format(**{_n: value})

        setattr(cls, name, property(getter, setter))
    return cls


_add_run_props(Hwp5Run)


class Hwp5Paragraph(te.TextEditMixin, ListParagraphMixin, StyleParagraphMixin):
    def __init__(
        self,
        doc: Hwp5Document,
        record: Record,
        section: Hwp5Section | None = None,
        container: _ParaList | None = None,
    ):
        self.doc = doc
        self.record = record
        self.section = section
        self.container = container

    def __eq__(self, other) -> bool:
        return isinstance(other, Hwp5Paragraph) and other.record is self.record

    def __hash__(self) -> int:
        return id(self.record)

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

    @text.setter
    def text(self, value: str) -> None:
        """Replace the text. Objects anchored in the paragraph (tables, pictures, section
        definitions …) are kept, in order, before the new text. A field that starts and
        ends in the paragraph (a hyperlink, a click-here field, a formula …) goes with the
        text it held, as when the paragraph's text is overtyped in Hancom; memos and the
        marks of fields reaching into other paragraphs are kept (#92)."""
        te.check_text(value)
        tokens = _without_fields(self._tokens())
        end_cs = tokens[-1].cs if tokens else 0
        text_cs = next((t.cs for t in tokens if t.is_text), end_cs)
        kept = [t for t in tokens if not _is_textlike(t) and t.code != PARA_BREAK]
        new = kept + text_tokens(value, text_cs, self._tab_data(tokens))
        self._commit([*new, char_token(PARA_BREAK, end_cs)])

    @property
    def para_shape_id(self) -> int:
        return self.header.para_shape_id

    @property
    def para_format(self) -> ParaFormat:
        return self.doc.docinfo.para_format(self.para_shape_id)

    def set_para_format(self, **changes) -> None:
        """Change paragraph formatting, e.g. ``p.set_para_format(align="center", indent=pt(10))``.

        The cached line layout follows: line positions and widths for the new margins, gaps
        for the new line spacing, and the vertical positions of this and later paragraphs.
        """
        changes = check_para_changes(changes, para_room(self.doc))
        if not changes:
            return
        self._replace_para_ref(self.doc.docinfo.derive_para_shape(self.para_shape_id, **changes))

    # -- style hooks (see styles.py) ------------------------------------------------

    @property
    def _style_ref(self) -> int:
        return self.record.payload[10]  # PARA_HEADER: … para shape UINT16 @8, style BYTE @10

    @property
    def _para_ref(self) -> int:
        return struct.unpack_from("<H", self.record.payload, 8)[0]

    def _replace_para_ref(self, new: int, *, rechain: bool = True) -> None:
        info = self.doc.docinfo
        old = info.para_format(self._para_ref)
        payload = bytearray(self.record.payload)
        struct.pack_into("<H", payload, 8, new)
        self.record.payload = bytes(payload)
        fmt = info.para_format(new)
        _relayout(self.record, old, fmt)
        if any(getattr(old, k) != getattr(fmt, k) for k in _WRAP_FIELDS):
            tokens = self._tokens()
            if not any(t.code == OBJECT for t in tokens):  # the lines break elsewhere now
                self._commit(tokens, rechain=False)
        if rechain:
            self._rechain()
        self._mark_dirty()

    def _replace_char_refs(self, mapping: dict[int, int], *, rechain: bool = True) -> bool:
        tokens = self._tokens()
        if not any(t.cs in mapping for t in tokens):
            return False
        for t in tokens:
            t.cs = mapping.get(t.cs, t.cs)
        self._commit(tokens, rechain=rechain)
        return True

    def _apply_style(self, style: Hwp5Style) -> None:
        h = self.header
        h.style_id = style.id
        self.record.payload = h.to_bytes()
        self._replace_para_ref(style._para_ref())
        cs = style._char_ref()
        tokens = self._tokens()
        for t in tokens:
            t.cs = cs
        self._commit(tokens or [char_token(PARA_BREAK, cs)])

    @property
    def _list_key(self) -> Record:
        return self.record

    def _heading(self) -> Heading | None:
        return self.doc.docinfo.heading(self.para_shape_id)

    def _set_heading(self, kind: str, head_id: int, level: int) -> None:
        h = self.header
        h.para_shape_id = self.doc.docinfo.derive_heading(h.para_shape_id, kind, head_id, level)
        self.record.payload = h.to_bytes()
        self._mark_dirty()

    def _rechain(self) -> None:
        if self.container is not None:
            rechain(self.container.paras(), self.record, self.doc.docinfo.para_format)

    @property
    def char_shape_runs(self) -> list[tuple[int, int]]:
        r = self.record.child(Tag.PARA_CHAR_SHAPE)
        return parse_char_shape_runs(r.payload) if r else []

    @property
    def runs(self) -> list[Hwp5Run]:
        return [Hwp5Run(self, i) for i in range(len(_visible_groups(self._tokens())))]

    @property
    def mark_format(self) -> CharFormat:
        """The character format of the paragraph mark: what an empty paragraph shows, and
        the least a line of it is sized for."""
        tokens = self._tokens()
        end = tokens[-1] if tokens and tokens[-1].code == PARA_BREAK else None
        cs = end.cs if end else next((t.cs for t in tokens if t.is_text), 0)
        return self.doc.docinfo.char_format(cs)

    def add_run(self, text: str, **fmt) -> Hwp5Run:
        te.check_text(text)
        fmt = check_char_changes(fmt)
        tokens = self._tokens()
        end = tokens.pop() if tokens and tokens[-1].code == PARA_BREAK else None
        # New runs start from the paragraph's base shape (the one on its paragraph break),
        # not from whatever the previous run happened to use.
        base = end.cs if end else next((t.cs for t in tokens if t.is_text), 0)
        cs = self.doc.docinfo.derive_char_shape(base, **fmt) if fmt else base
        tokens += text_tokens(text, cs, self._tab_data(tokens))
        if end is not None:
            tokens.append(end)
        self._commit(tokens)
        runs = self.runs
        return runs[-1]

    @property
    def controls(self) -> list[Record]:
        return self.record.children_of(Tag.CTRL_HEADER)

    @property
    def is_blank(self) -> bool:
        """No text and no controls (tables, pictures, fields, section definitions …): an
        empty line, such as a form's placeholder paragraph."""
        h = ParaHeader.parse(self.record.payload)
        return (h.nchars_raw & 0x7FFFFFFF) <= 1 and h.ctrl_mask == 0

    @property
    def tables(self) -> list[Hwp5Table]:
        return [
            Hwp5Table(self.doc, c, self.section) for c in self.controls if _ctrl_id(c) == CTRL_TABLE
        ]

    @property
    def pictures(self) -> list[Hwp5Picture]:
        return [
            Hwp5Picture(self.doc, c)
            for c in self.controls
            if _ctrl_id(c) == pic.CTRL_GSO and pic.picture_bin_id(c) is not None
        ]

    def add_picture(
        self,
        image: bytes | str | Path,
        *,
        width: int | None = None,
        height: int | None = None,
        placement: Placement | None = None,
    ) -> Hwp5Picture:
        """Append a picture at the end of this paragraph, treated as a character unless
        ``placement`` says otherwise (see ``Placement``).

        Without a size the picture keeps its 96-dpi size, shrunk to fit the line. Giving only
        ``width`` or ``height`` keeps the aspect ratio. Sizes are HWPUNIT (see ``units``).
        """
        bin_id, info = self.doc._embed(img.load(image))
        w, h = img.fit_size(info, width, height, self.available_width)
        ctrl = pic.build(self.record.level + 1, w, h, info.size, bin_id, self.doc.ids.next())
        self._append_object(ctrl, h)
        picture = Hwp5Picture(self.doc, ctrl)
        if placement is not None:
            picture.placement = placement
        return picture

    def _append_object(self, ctrl: Record, height: int) -> None:
        """Put a 'gso ' control at the end of the paragraph, its line ``height`` high."""
        tokens = self._tokens()
        end = tokens.pop() if tokens and tokens[-1].code == PARA_BREAK else None
        base = end.cs if end else next((t.cs for t in tokens if t.is_text), 0)
        data_ = struct.pack("<I", pic.CTRL_GSO) + bytes(8)
        tokens.append(
            Token(base, seg=Segment(Kind.EXTENDED, 0, code=OBJECT, data=data_), ctrl=ctrl)
        )
        tokens.append(end or char_token(PARA_BREAK, base))
        self._commit(tokens, rechain=False)
        _fit_last_line(self.record, height)
        self._rechain()

    @property
    def shapes(self) -> list[Hwp5Shape]:
        """Drawing objects anchored in this paragraph (pictures included)."""
        out = []
        for c in self.controls:
            sc = c.child(Tag.SHAPE_COMPONENT) if _ctrl_id(c) == pic.CTRL_GSO else None
            if sc is not None:
                out.append(Hwp5Shape(self.doc, sc, self.section, c))
        return out

    @property
    def objects(self) -> list:
        """Tables, pictures and other drawing objects anchored in this paragraph, in text
        order (a picture comes as a picture, not as a shape)."""
        out, offsets = [], None
        for c in self.controls:
            if _ctrl_id(c) == CTRL_TABLE:
                out.append(Hwp5Table(self.doc, c, self.section))
            elif _ctrl_id(c) == pic.CTRL_GSO and pic.picture_bin_id(c) is not None:
                out.append(Hwp5Picture(self.doc, c))
            elif _ctrl_id(c) == pic.CTRL_GSO and c.child(Tag.SHAPE_COMPONENT) is not None:
                out.append(Hwp5Shape(self.doc, c.child(Tag.SHAPE_COMPONENT), self.section, c))
            elif _ctrl_id(c) == CTRL_EQUATION:
                if offsets is None:
                    offsets = self._ctrl_offsets()
                out.append(Hwp5Equation(self.doc, c, offsets.get(id(c))))
        return out

    def _ctrl_offsets(self) -> dict[int, int]:
        """Where each control sits in ``text`` (by ``id`` of its record)."""
        out, pos = {}, 0
        for t in self._tokens():
            if t.ctrl is not None:
                out[id(t.ctrl)] = pos
            pos += len(t.visible_text)
        return out

    def add_textbox(
        self,
        text: str = "",
        *,
        width: int | None = None,
        height: int | None = None,
        border: Border | None = DEFAULT_OUTLINE,
        fill: str | None = None,
        margin: int = DEFAULT_TEXT_MARGIN,
        vertical_align: str = "center",
        placement: Placement | None = None,
    ) -> Hwp5Shape:
        """Append a text box (글상자: a rectangle holding paragraphs), treated as a character
        unless ``placement`` says otherwise.

        ``width`` defaults to the room in the line; without ``height`` the box is made tall
        enough for ``text`` (an estimate: Hancom does not grow a box with its text). Each
        line of ``text`` becomes a paragraph in the "바탕글" style; ``box.paragraphs`` /
        ``box.add_paragraph`` format and add more, ``box.fit_height()`` sizes it again.
        ``border`` is the outline (None: no line), ``fill`` a background colour, ``margin``
        the inner margin on every side, ``vertical_align`` "top", "center" or "bottom".
        """
        te.check_text(text)
        if vertical_align not in shp.VALIGNS:
            raise ValueError(f"vertical_align must be one of {shp.VALIGNS}")
        info = self.doc.docinfo
        w = width or self.available_width
        level = self.record.level
        para = new_paragraph_record(self.record, level + 3)  # ctrl, component, list
        h0 = ParaHeader.parse(para.payload)
        h0.style_id = 0
        h0.para_shape_id = info.styles[0].para_shape_id if info.styles else h0.para_shape_id
        para.payload = h0.to_bytes()
        cs = info.style_char_shape(0)
        write_tokens(para, [char_token(PARA_BREAK, cs)])
        spacing = hf.line_spacing(info.para_shape_payload(h0.para_shape_id))
        size = info.char_format(cs).size
        tbl.set_line_seg(para, hf.line_seg(size, max(w - 2 * margin, 0), spacing))
        set_last_in_list([para])
        ctrl = shp.build_rect(
            level + 1, w, height or size + 2 * margin, line=border, fill=fill,
            inst=self.doc.ids.next(), text=(para, margin, vertical_align),
        )  # fmt: skip
        self._append_object(ctrl, struct.unpack_from("<I", ctrl.payload, 20)[0])
        box = Hwp5Shape(self.doc, ctrl.child(Tag.SHAPE_COMPONENT), self.section, ctrl)
        if text:
            box.text = text
        if height is None:
            box.fit_height()
        if placement is not None:
            box.placement = placement
        return box

    def add_rect(
        self,
        width: int,
        height: int,
        *,
        border: Border | None = DEFAULT_OUTLINE,
        fill: str | None = None,
        placement: Placement | None = None,
    ) -> Hwp5Shape:
        """Append a rectangle (no text; see ``add_textbox``)."""
        ctrl = shp.build_rect(
            self.record.level + 1, width, height, line=border, fill=fill, inst=self.doc.ids.next()
        )
        self._append_object(ctrl, height)
        shape = Hwp5Shape(self.doc, ctrl.child(Tag.SHAPE_COMPONENT), self.section, ctrl)
        if placement is not None:
            shape.placement = placement
        return shape

    def add_line(
        self,
        length: int | None = None,
        *,
        border: Border = DEFAULT_OUTLINE,
        placement: Placement | None = None,
    ) -> Hwp5Shape:
        """Append a horizontal line ``length`` long (default: the room in the line), drawn
        with ``border`` (type, width, colour), e.g. a rule under a title."""
        if border is None or border.type == "none":
            raise ValueError("a line needs a visible border")
        w = length or self.available_width
        ctrl = shp.build_line(self.record.level + 1, w, 0, line=border, inst=self.doc.ids.next())
        seg = tbl.last_line_seg(self.record)
        self._append_object(ctrl, seg.text_height if seg else 1000)
        shape = Hwp5Shape(self.doc, ctrl.child(Tag.SHAPE_COMPONENT), self.section, ctrl)
        if placement is not None:
            shape.placement = placement
        return shape

    @property
    def available_width(self) -> int:
        """Width a line of this paragraph can use: the cell's inner width inside a table
        cell, otherwise the cached line width (or the section's body width), less the
        paragraph's left and right margins (Hancom sizes a new table to it)."""
        c = self.container
        f = self.para_format
        margins = max(f.left, 0) + max(f.right, 0)
        if c is not None and c.header is not None:
            table = next((r for r in c.records if r.tag == Tag.TABLE), None)
            if table is not None:
                return max(tbl.cell_inner_width(table, c.header) - margins, 0)
        seg = tbl.last_line_seg(self.record)
        if seg and seg.horz_size > 0:
            return seg.horz_size  # the cached width already leaves out the margins
        room = self.section.text_width if self.section is not None else 42520
        return max(room - margins, 0)

    @property
    def headers_footers(self) -> list[Hwp5HeaderFooter]:
        """Headers and footers defined in this paragraph (they apply from its page on)."""
        return [
            Hwp5HeaderFooter(self.doc, c, self)
            for c in self.controls
            if _ctrl_id(c) in (hf.CTRL_HEAD, hf.CTRL_FOOT)
        ]

    @property
    def field_spans(self) -> list[FieldSpan]:
        """Fields (of every kind) whose start mark is in this paragraph, in text order
        (``pyhangeul.fields``)."""
        out, open_, pos = [], [], 0
        for t in self._tokens():
            if t.code == _FIELD_START and t.ctrl is not None:
                kind = _FIELD_KINDS.get(_ctrl_id(t.ctrl))
                if kind is not None:
                    open_.append((kind, t.ctrl, pos))
            elif t.code == _FIELD_END and open_:
                kind, ctrl, start = open_.pop()
                out.append((start, kind, ctrl, pos, True))
            pos += len(t.visible_text)
        out += [(start, kind, ctrl, pos, False) for kind, ctrl, start in open_]
        out.sort(key=lambda x: x[0])
        result = []
        for start, kind, ctrl, end, ends_here in out:
            command = _field_command(ctrl)
            if kind == "UNKNOWN" and command.startswith("MEMO/"):
                kind = "MEMO"  # Hancom's HWP 5 memo is an '%unk' field (HWPX type MEMO)
            name = _param_string(ctrl.child(Tag.CTRL_DATA))
            result.append(FieldSpan(kind, name, command, self, start, end, ends_here))
        return result

    @property
    def new_numbers(self) -> list[NewNumber]:
        """새 번호로 시작 in this paragraph (``pyhangeul.page.NewNumber``)."""
        out = []
        for c in self.controls:
            if _ctrl_id(c) == CTRL_NEW_NUMBER and len(c.payload) >= 10:
                attr, start = struct.unpack_from("<IH", c.payload, 4)
                kind = attr & 0xF
                out.append(NewNumber(NUMBER_KINDS[kind] if kind < len(NUMBER_KINDS) else "", start))
        return out

    @property
    def page_hiding(self) -> PageHiding | None:
        """감추기 in this paragraph: what its page does not show (``pyhangeul.page``)."""
        for c in self.controls:
            if _ctrl_id(c) == CTRL_PAGE_HIDING and len(c.payload) >= 8:
                return PageHiding.from_bits(struct.unpack_from("<I", c.payload, 4)[0])
        return None

    @property
    def composes(self) -> list[Compose]:
        """글자 겹치기 in this paragraph, in text order (``pyhangeul.compose``): a 'tcps'
        CTRL_HEADER holds the text (HWPString), the shape BYTE, the size INT8 and the
        overlap BYTE."""
        out, pos = [], 0
        for t in self._tokens():
            if t.ctrl is not None and _ctrl_id(t.ctrl) == CTRL_COMPOSE:
                data = t.ctrl.payload
                if len(data) >= 6:
                    (n,) = struct.unpack_from("<H", data, 4)
                    text = data[6 : 6 + 2 * n].decode("utf-16-le", "surrogatepass")
                    rest = data[6 + 2 * n : 6 + 2 * n + 3]
                    shape = rest[0] if rest else 0
                    out.append(
                        Compose(
                            hwpx_chars(text, shape),
                            COMPOSE_SHAPES[shape] if shape < len(COMPOSE_SHAPES) else "CHAR",
                            len(rest) >= 3 and bool(rest[2]),
                            pos,
                        )
                    )
            pos += len(t.visible_text)
        return out

    @property
    def notes(self) -> list[Hwp5Note]:
        """Footnotes and endnotes whose reference is in this paragraph, in text order; each
        note's ``offset`` is where the reference sits in ``text``."""
        out, pos = [], 0
        for t in self._tokens():
            if t.ctrl is not None and _ctrl_id(t.ctrl) in (CTRL_FOOTNOTE, CTRL_ENDNOTE):
                out.append(Hwp5Note(self.doc, t.ctrl, self, pos))
            pos += len(t.visible_text)
        return out

    def add_header_footer(self, text: str = "", *, footer: bool, page="both") -> Hwp5HeaderFooter:
        """Define a header (or footer) here, after the section/column definitions."""
        te.check_text(text)
        page = PageType.coerce(page)
        kind = "footer" if footer else "header"
        if any(x.is_footer == footer and x.page is page for x in self.headers_footers):
            raise ValueError(f"this paragraph already has a {kind} for {page.name} pages")
        doc, level = self.doc, self.record.level
        version = doc.file.header.version
        width = self.section.text_width if self.section else 42520
        height = self.section._margin(footer) if self.section else 4252
        index = max((hf.create_index(c) for c in doc._header_footer_ctrls()), default=0) + 1
        ctrl = hf.ctrl_header(level + 1, footer, page, index, version)
        ctrl.children = [
            hf.list_header(level + 2, footer, width, height, version),
            self._header_paragraph(level + 2, width),
        ]
        tokens = self._tokens()
        i = 0
        # after secd/cold, the page number (Hancom order) and other headers
        while i < len(tokens) and (
            tokens[i].code in (2, hf.CODE)
            or (tokens[i].ctrl is not None and _ctrl_id(tokens[i].ctrl) == CTRL_PAGE_NUMBER)
        ):
            i += 1
        cs = tokens[min(i, len(tokens) - 1)].cs if tokens else 0
        data = struct.pack("<I", hf.CTRL_FOOT if footer else hf.CTRL_HEAD) + bytes(8)
        seg = Segment(Kind.EXTENDED, 0, code=hf.CODE, data=data)
        tokens.insert(i, Token(cs, seg=seg, ctrl=ctrl))
        self._commit(tokens)
        made = Hwp5HeaderFooter(doc, ctrl, self)
        if text:
            made.text = text
        return made

    def _header_paragraph(self, level: int, width: int) -> Record:
        """An empty paragraph in the "머리말" style, laid out for a ``width``-wide list."""
        info = self.doc.docinfo
        style = info.find_style(*hf.HEADER_STYLE_NAMES)
        rec = new_paragraph_record(self.record, level)
        h = ParaHeader.parse(rec.payload)
        if style is not None:
            h.style_id = style
            h.para_shape_id = info.styles[style].para_shape_id
        rec.payload = h.to_bytes()
        cs = info.style_char_shape(h.style_id)
        write_tokens(rec, [char_token(PARA_BREAK, cs)])
        spacing = hf.line_spacing(info.para_shape_payload(h.para_shape_id))
        tbl.set_line_seg(rec, hf.line_seg(info.char_format(cs).size, width, spacing))
        set_last_in_list([rec])
        return rec

    def iter_nested(self) -> Iterator[Hwp5Paragraph]:
        """Paragraphs inside this paragraph's controls (cells, text boxes, notes …)."""
        for c in self.controls:
            if _ctrl_id(c) != CTRL_SECTION:
                yield from _nested_paragraphs(self.doc, c.children, self.section)

    # -- text pieces (see _textedit.py) ------------------------------------------------

    def _pieces(self):
        tokens = self._tokens()
        pieces = []
        for i, t in enumerate(tokens):
            if t.is_text:
                pieces.append(te.Text(t.text, i))
            elif t.code in (TAB, LINE_BREAK):
                pieces.append(te.Soft("\t" if t.code == TAB else "\n", i))
            elif t.code != PARA_BREAK:
                pieces.append(te.Hard(i))
        return tokens, pieces

    def _write_pieces(self, tokens, pieces) -> None:
        by_index = {p.ref: p for p in pieces}
        tab = self._tab_data(tokens)
        out: list[Token] = []
        for i, t in enumerate(tokens):
            p = by_index.get(i)
            if isinstance(p, te.Text):
                if p.text:  # newlines/tabs in new text become control characters
                    out += text_tokens(p.text, t.cs, tab)
            elif not (isinstance(p, te.Soft) and p.deleted):
                out.append(t)
        self._commit(out)

    # -- structure ------------------------------------------------------------

    def insert_paragraph_after(self, text: str = "", **fmt) -> Hwp5Paragraph:
        """A new paragraph after this one, in its style. ``fmt`` may mix character format
        (``bold=True``) and paragraph format (``align="center"``) keywords;
        ``page_break=True`` starts it on a new page; ``bullet="-"`` / ``numbering=0`` (a level or
        a ``Numbering``) give it a head, ``bullet=None`` drops the one it would inherit.

        Like every method that takes text, it raises TypeError when ``text`` is not a ``str``
        and ValueError when it holds a lone surrogate (``"\\udc80"``), before anything
        changes. Format values Hancom does not take (``size`` outside 1–4096 pt,
        ``line_spacing`` outside 0–500 %, margins wider than the body: see
        ``check_para_changes``) raise ValueError, unknown keywords TypeError, also before
        anything changes."""
        return self._new_paragraph(text, fmt, before=False)

    def insert_paragraph_before(self, text: str = "", **fmt) -> Hwp5Paragraph:
        """A new paragraph before this one, in its style (see ``insert_paragraph_after``).
        A hard page break before this paragraph moves to the new one. Before a section's
        first paragraph, the new one becomes the first: it takes the section and column
        definitions and the page number and header/footer controls that lead this one (as
        Enter at the start of a section in Hancom); tables and text stay here."""
        return self._new_paragraph(text, fmt, before=True)

    def _new_paragraph(self, text: str, fmt: dict, *, before: bool) -> Hwp5Paragraph:
        te.check_text(text)
        if self.container is None:
            raise ValueError("this paragraph is not in an editable list")
        takes_definition = before and any(_ctrl_id(c) == CTRL_SECTION for c in self.controls)
        page_break = fmt.pop("page_break", False)
        style = fmt.pop("style", None)
        if style is not None:
            style = self.doc.styles[style]
            if style.kind != "para":
                raise ValueError(f"{style.name!r} is a character style")
        fmt, bullet, numbering, has_list = split_list_keywords(fmt)
        fmt, para_fmt = split_format(fmt)
        fmt = check_char_changes(fmt)  # before the paragraph goes in
        para_fmt = check_para_changes(para_fmt, para_room(self.doc))
        rec = new_paragraph_record(self.record, self.record.level)
        if style is not None:
            h = ParaHeader.parse(rec.payload)
            old_fmt = self.doc.docinfo.para_format(h.para_shape_id)
            h.style_id, h.para_shape_id = style.id, style._para_ref()
            rec.payload = h.to_bytes()
            _relayout(rec, old_fmt, style.para_format)
        # New text uses the style's character shape (like a fresh "Normal" paragraph),
        # not whatever direct formatting the reference paragraph happens to carry.
        cs = self.doc.docinfo.style_char_shape(ParaHeader.parse(rec.payload).style_id)
        write_tokens(rec, [char_token(PARA_BREAK, cs)])
        if takes_definition:
            self._give_definition(rec, cs)
        moved_break = False
        if before:
            _copy_first_line_pos(self.record, rec)
            self.container.insert_before(self.record, rec)
            moved_break = self.page_break
        else:
            self.container.insert_after(self.record, rec)
        p = Hwp5Paragraph(self.doc, rec, self.section, self.container)
        if moved_break:
            self.page_break = False
            page_break = True
        if text or fmt:
            p.add_run(text, **fmt)
        elif style is not None:
            p._commit(p._tokens())  # line height of the style's font
        p.set_para_format(**para_fmt)
        if has_list:
            p._apply_list(bullet, numbering)
        if page_break:
            p.page_break = True
        p._rechain()
        if before:
            self._rechain()  # this paragraph now starts below the new one
        self._mark_dirty()
        return p

    def _give_definition(self, rec: Record, cs: int) -> None:
        """Move the leading section-definition controls and the section's break bits of this
        (first) paragraph to ``rec``, the new first paragraph."""
        tokens = self._tokens()
        n = 0
        while n < len(tokens) and tokens[n].ctrl is not None:
            if _ctrl_id(tokens[n].ctrl) not in _DEFINITION_CTRLS:
                break
            n += 1
        write_tokens(rec, [*tokens[:n], char_token(PARA_BREAK, cs)])
        self._commit(tokens[n:], rechain=False)
        mine, new = ParaHeader.parse(self.record.payload), ParaHeader.parse(rec.payload)
        new.break_type, mine.break_type = mine.break_type, 0  # 3: section + column definition
        rec.payload, self.record.payload = new.to_bytes(), mine.to_bytes()

    @property
    def page_break(self) -> bool:
        """A hard page break before this paragraph (쪽 나누기, Ctrl+Enter)."""
        return bool(ParaHeader.parse(self.record.payload).break_type & _PAGE_BREAK)

    @page_break.setter
    def page_break(self, value: bool) -> None:
        h = ParaHeader.parse(self.record.payload)
        h.break_type = h.break_type | _PAGE_BREAK if value else h.break_type & ~_PAGE_BREAK
        self.record.payload = h.to_bytes()
        segs = _segs(self.record)
        if value and segs and segs[0].vert_pos:
            # Hancom's cache restarts at the top of the new page (16,439 of 16,452 breaks)
            shift = segs[0].vert_pos
            self.record.child(Tag.PARA_LINE_SEG).payload = serialize_line_segs(
                [replace(sg, vert_pos=max(sg.vert_pos - shift, 0)) for sg in segs]
            )
        if self.container is not None:
            paras = self.container.paras()
            i = next(k for k, r in enumerate(paras) if r is self.record)
            if value and i + 1 < len(paras):
                rechain(paras, paras[i + 1], self.doc.docinfo.para_format)
            elif not value:
                rechain(paras, self.record, self.doc.docinfo.para_format)
        self._mark_dirty()

    def insert_table_after(
        self,
        rows: int,
        cols: int,
        *,
        width: int | None = None,
        row_height: int | None = None,
        col_widths: list[int] | None = None,
        row_heights: list[int] | None = None,
        borders=None,
        placement: Placement | None = None,
    ) -> Hwp5Table:
        """Insert a new paragraph holding a rows × cols table after this one.

        The table is treated as a character and, by default, spans the column with equal
        columns. ``col_widths`` / ``row_heights`` (HWPUNIT) size it; they may not add up to
        more than the room in the column (or cell). ``borders`` (a ``Borders``, one
        ``Border`` or None) replaces the default 0.12 mm solid lines. ``placement`` places it
        on its own instead (see ``Placement``). An empty paragraph follows the table when it
        would otherwise be the last one (Hancom expects it).
        """
        if self.container is None:
            raise ValueError("this paragraph is not in an editable list")
        widths, heights = table_layout(
            rows, cols, self.available_width - 2 * tbl.OUT_MARGIN,
            width, row_height, col_widths, row_heights,
            default_row=tbl.TEXT_LINE + tbl.IN_MARGINS[2] + tbl.IN_MARGINS[3],
        )  # fmt: skip
        width = sum(widths)
        info = self.doc.docinfo
        level = self.record.level
        bf = info.intern_border_fill(tbl.SOLID_BORDER_FILL)
        anchor = new_paragraph_record(self.record, level)
        ah = ParaHeader.parse(anchor.payload)
        if info.heading(ah.para_shape_id) is not None:
            # the table's paragraphs carry no bullet/number of the paragraph before
            ah.para_shape_id = info.derive_heading(ah.para_shape_id, "none", 0, 0)
            anchor.payload = ah.to_bytes()
        style_cs = info.style_char_shape(ah.style_id)
        # cell paragraphs are 바탕글 (style 0) in its shape, whatever the outer paragraph's
        # style, alignment, margins or spacing (#39, #70; fixture table_after_heading)
        cell_shape = info.styles[0].para_shape_id if info.styles else 0
        cell_cs = info.style_char_shape(0)
        cell_spacing = hf.line_spacing(info.para_shape_payload(cell_shape))
        cell_size = info.char_format(cell_cs).size
        seg = tbl.first_line_seg(anchor) or LineSeg(0, 0, 1000, 1000, 850, 600, 0, 42520, 0x60000)
        if seg.horz_size != self.available_width:
            # e.g. the template paragraph anchors a table itself (segment width 0)
            seg = replace(seg, horz_size=self.available_width)
        rh = heights[0]
        ctrl = tbl.ctrl_header(level + 1, width, rh * rows, self.doc.ids.next())
        ctrl.children = [tbl.table_record(level + 2, rows, cols, bf)]
        for r in range(rows):
            for c in range(cols):
                ctrl.children.append(tbl.cell_list_header(level + 2, r, c, widths[c], rh, bf))
                cell_p = new_paragraph_record(self.record, level + 2)
                ch = ParaHeader.parse(cell_p.payload)
                ch.para_shape_id, ch.style_id = cell_shape, 0
                cell_p.payload = ch.to_bytes()
                text_w = widths[c] - tbl.IN_MARGINS[0] - tbl.IN_MARGINS[1]
                write_tokens(cell_p, [char_token(PARA_BREAK, cell_cs)])
                tbl.set_line_seg(cell_p, hf.line_seg(cell_size, text_w, cell_spacing))
                set_last_in_list([cell_p])
                ctrl.children.append(cell_p)
        obj = Token(
            style_cs,
            seg=Segment(
                Kind.EXTENDED, 0, code=11, data=struct.pack("<I", tbl.CTRL_TABLE) + bytes(8)
            ),
            ctrl=ctrl,
        )
        write_tokens(anchor, [obj, char_token(PARA_BREAK, style_cs)])
        tbl.set_line_seg(anchor, tbl.anchor_line_seg(seg, seg.vert_pos, rh * rows))
        self.container.insert_after(self.record, anchor)
        anchor_p = Hwp5Paragraph(self.doc, anchor, self.section, self.container)
        if self.container.paras()[-1] is anchor:
            anchor_p.insert_paragraph_after()
        anchor_p._rechain()  # text below moves down by the table's height
        self._mark_dirty()
        table = Hwp5Table(self.doc, ctrl, self.section)
        if len(set(heights)) > 1:
            table.row_heights = heights
        if borders is not None:
            for c in table.cells:
                c.borders = borders
        if placement is not None:
            table.placement = placement
        return table

    def delete(self) -> None:
        if self.container is None:
            raise ValueError("this paragraph is not in an editable list")
        if any(_ctrl_id(c) == CTRL_SECTION for c in self.controls):
            raise ValueError("cannot delete the paragraph holding the section definition")
        paras = self.container.paras()
        idx = next(i for i, r in enumerate(paras) if r is self.record)
        segs = _segs(self.record)
        self.container.remove(self.record)
        if segs:
            _close_gap(self.container.paras(), idx, segs[0].vert_pos, self.doc.docinfo.para_format)
        self._mark_dirty()

    # -- internals ------------------------------------------------------------

    def _tokens(self) -> list[Token]:
        return read_tokens(self.record)

    def _tab_data(self, tokens: list[Token]) -> bytes:
        return next((t.seg.data for t in tokens if t.code == TAB and t.seg), DEFAULT_TAB_DATA)

    def _commit(self, tokens: list[Token], *, rechain: bool = True) -> None:
        first = next((t.cs for t in tokens if t.is_text), tokens[0].cs if tokens else 0)
        info = self.doc.docinfo
        fmt = self.para_format
        write_tokens(
            self.record,
            tokens,
            base_size=info.char_format(first).size,
            size_of=lambda cs: info.char_format(cs).size,
            gap=fmt.line_spacing.gap,
            wrap=Wrap(_metrics(info), fmt.indent, fmt.word_break, fmt.latin_break),
        )
        if rechain:
            self._rechain()
        self._mark_dirty()

    def _mark_dirty(self) -> None:
        if self.section is not None:
            self.section.dirty = True

    def __repr__(self) -> str:
        return f"<Paragraph {self.text[:30]!r}>"


add_para_props(Hwp5Paragraph)


def _nested_paragraphs(
    doc: Hwp5Document, records: list[Record], section: Hwp5Section | None
) -> Iterator[Hwp5Paragraph]:
    # Paragraphs after a LIST_HEADER (cell, header/footer, text box …) belong to that list,
    # so they can be edited like those from ``cell.paragraphs``.
    current = None
    for r in records:
        if r.tag == Tag.LIST_HEADER:
            current = _ParaList(records, r)
        elif r.tag == Tag.PARA_HEADER:
            p = Hwp5Paragraph(doc, r, section, current)
            yield p
            yield from p.iter_nested()
        else:
            current = None
            if r.children:
                yield from _nested_paragraphs(doc, r.children, section)


def _find_holder(doc, section, records, container, ctrl) -> Hwp5Paragraph | None:
    current = container
    for r in records:
        if r.tag == Tag.LIST_HEADER:
            current = _ParaList(records, r)
        elif r.tag == Tag.PARA_HEADER:
            if any(c is ctrl for c in r.children):
                return Hwp5Paragraph(doc, r, section, current)
            found = _find_holder(doc, section, r.children, None, ctrl)
            if found is not None:
                return found
        elif r.children:
            found = _find_holder(doc, section, r.children, None, ctrl)
            if found is not None:
                return found
    return None


def _refit_lines(paras: list[Record], width: int, para_format) -> None:
    """Cached lines of a paragraph list that is now ``width`` wide (a resized cell)."""
    for p in paras:
        rec = p.child(Tag.PARA_LINE_SEG)
        if rec is None:
            continue
        fmt = para_format(ParaHeader.parse(p.payload).para_shape_id)
        segs = [
            replace(s, horz_pos=fmt.left, horz_size=max(width - fmt.left - fmt.right, 0))
            for s in parse_line_segs(rec.payload)
        ]
        rec.payload = serialize_line_segs(segs)


def _widen_lines(paras: list[Record], delta: int) -> None:
    """Cached lines of paragraphs whose list became ``delta`` wider (or narrower)."""
    if not delta:
        return
    for p in paras:
        rec = p.child(Tag.PARA_LINE_SEG)
        if rec is None:
            continue
        segs = [
            replace(s, horz_size=max(s.horz_size + delta, 0)) for s in parse_line_segs(rec.payload)
        ]
        rec.payload = serialize_line_segs(segs)


def _ctrl_id(r: Record) -> int:
    return struct.unpack_from("<I", r.payload)[0] if len(r.payload) >= 4 else 0


class _SubList:
    """A paragraph list owned by a control: a table cell, a header or a footer."""

    doc: Hwp5Document
    section: Hwp5Section | None
    _list: _ParaList

    def _is_blank(self) -> bool:
        """One paragraph holding nothing but its end mark."""
        paras = self._list.paras()
        if len(paras) != 1:
            return False
        h = ParaHeader.parse(paras[0].payload)
        return (h.nchars_raw & 0x7FFFFFFF) <= 1 and h.ctrl_mask == 0

    def _spare(self) -> Hwp5Paragraph | None:
        """The last paragraph if it is empty and only there as a placeholder: the only one
        of a blank list, or the one following a table at the end."""
        paras = self.paragraphs
        h = ParaHeader.parse(paras[-1].record.payload)
        if (h.nchars_raw & 0x7FFFFFFF) > 1 or h.ctrl_mask:
            return None
        return paras[-1] if len(paras) == 1 or paras[-2].tables else None

    def _drop(self, spare: Hwp5Paragraph) -> None:
        """Remove a placeholder paragraph once something follows it."""
        self._list.remove(spare.record)
        _restart(self._list.paras(), self.doc.docinfo.para_format)

    @property
    def tables(self) -> list[Hwp5Table]:
        """Tables directly in this list (not those inside their cells)."""
        return [t for p in self.paragraphs for t in p.tables]

    @property
    def pictures(self) -> list[Hwp5Picture]:
        return [x for p in self.paragraphs for x in p.pictures]

    def add_paragraph(self, text: str = "", **fmt) -> Hwp5Paragraph:
        """Append a paragraph; a placeholder empty paragraph (a blank
        list's, or the one after a final table) is replaced."""
        spare = self._spare()
        p = self.paragraphs[-1].insert_paragraph_after(text, **fmt)
        if spare is not None:
            self._drop(spare)
        return p

    def add_table(self, rows: int, cols: int, **kw) -> Hwp5Table:
        """Append a table sized to the room in the list (a cell: its inner width);
        see ``Hwp5Paragraph.insert_table_after``. A placeholder empty
        paragraph is replaced."""
        spare = self._spare()
        t = self.paragraphs[-1].insert_table_after(rows, cols, **kw)
        if spare is not None:
            self._drop(spare)
        return t

    def add_picture(self, image, **kw) -> Hwp5Picture:
        """Append an inline picture (in a placeholder empty paragraph, else in a new one)."""
        spare = self._spare()
        if spare is not None:
            return spare.add_picture(image, **kw)
        return self.paragraphs[-1].insert_paragraph_after().add_picture(image, **kw)

    @property
    def paragraphs(self) -> list[Hwp5Paragraph]:
        return [Hwp5Paragraph(self.doc, r, self.section, self._list) for r in self._list.paras()]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs)

    @text.setter
    def text(self, value: str) -> None:
        """Set the text; each line becomes a paragraph (the first one's format is kept)."""
        te.check_text(value)
        lines = value.replace("\r\n", "\n").split("\n")
        paras = self.paragraphs
        first = paras[0]
        for p in paras[1:]:
            p.delete()
        first.text = lines[0]
        last = first
        for line in lines[1:]:
            last = last.insert_paragraph_after()
            last.text = line


class Hwp5HeaderFooter(_SubList):
    """A header (머리말) or footer (꼬리말): a 'head'/'foot' control with its paragraphs."""

    def __init__(self, doc: Hwp5Document, ctrl: Record, owner: Hwp5Paragraph):
        self.doc, self.ctrl, self.owner = doc, ctrl, owner
        self.section = owner.section
        self._list = _ParaList(ctrl.children, ctrl.child(Tag.LIST_HEADER))

    def __eq__(self, other) -> bool:
        return isinstance(other, Hwp5HeaderFooter) and other.ctrl is self.ctrl

    def __hash__(self) -> int:
        return id(self.ctrl)

    @property
    def is_footer(self) -> bool:
        return _ctrl_id(self.ctrl) == hf.CTRL_FOOT

    @property
    def kind(self) -> str:
        return "footer" if self.is_footer else "header"

    @property
    def page(self) -> PageType:
        """Pages it applies to: ``PageType.BOTH``, ``EVEN`` or ``ODD``."""
        return hf.page_type(self.ctrl)

    @page.setter
    def page(self, value) -> None:
        page = PageType.coerce(value)
        if page is self.page:
            return
        if any(
            x.is_footer == self.is_footer and x.page is page for x in self.owner.headers_footers
        ):
            raise ValueError(f"this paragraph already has a {self.kind} for {page.name} pages")
        hf.set_page_type(self.ctrl, page)
        self.owner._mark_dirty()

    def delete(self) -> None:
        """Remove this header/footer from the document."""
        tokens = [t for t in self.owner._tokens() if t.ctrl is not self.ctrl]
        self.owner._commit(tokens)

    def __repr__(self) -> str:
        return f"<{self.kind.title()} {self.page.name} {self.text[:30]!r}>"


class Hwp5Note(_SubList):
    """A footnote (각주) or endnote (미주): an 'fn  '/'en  ' control with its paragraphs.
    ``offset`` is where its reference sits in the owning paragraph's ``text``."""

    def __init__(self, doc: Hwp5Document, ctrl: Record, owner: Hwp5Paragraph, offset: int):
        self.doc, self.ctrl, self.owner, self.offset = doc, ctrl, owner, offset
        self.section = owner.section
        self._list = _ParaList(ctrl.children, ctrl.child(Tag.LIST_HEADER))

    def __eq__(self, other) -> bool:
        return isinstance(other, Hwp5Note) and other.ctrl is self.ctrl

    def __hash__(self) -> int:
        return id(self.ctrl)

    @property
    def kind(self) -> str:
        return "endnote" if _ctrl_id(self.ctrl) == CTRL_ENDNOTE else "footnote"

    @property
    def number(self) -> int:
        """The number Hancom shows for it (counted per kind)."""
        p = self.ctrl.payload
        return struct.unpack_from("<I", p, 4)[0] & 0xFFFF if len(p) >= 8 else 0

    def __repr__(self) -> str:
        return f"<{self.kind.title()} {self.number} {self.text.strip()[:30]!r}>"


class Hwp5Caption(_SubList):
    """The caption (캡션) of a table, picture or drawing object: a LIST_HEADER right under
    the object's control and the paragraphs after it."""

    def __init__(self, owner, head: Record):
        self.doc, self.owner, self.head = owner.doc, owner, head
        self.section = getattr(owner, "section", None)
        self._list = _ParaList(owner.ctrl.children, head)

    @property
    def side(self) -> str:
        """Where it sits: ``"top"``, ``"bottom"``, ``"left"`` or ``"right"``."""
        p = self.head.payload
        return CAPTION_SIDES[struct.unpack_from("<I", p, 8)[0] & 3] if len(p) >= 12 else "bottom"

    def __repr__(self) -> str:
        return f"<Caption {self.side} {self.text[:30]!r}>"


class Hwp5Cell(_SubList, CellFormatMixin):
    def __init__(self, table: Hwp5Table, list_header: Record):
        self.table = table
        self.doc = table.doc
        self.section = table.section
        self.list_header = list_header
        self._list = _ParaList(table.ctrl.children, list_header)

    def __eq__(self, other) -> bool:
        return isinstance(other, Hwp5Cell) and other.list_header is self.list_header

    def __hash__(self) -> int:
        return id(self.list_header)

    @property
    def props(self) -> CellListHeader:
        return CellListHeader.parse(self.list_header.payload)

    def _write(self, props: CellListHeader) -> None:
        self.list_header.payload = props.to_bytes()
        self.table._mark_dirty()

    # row and col read straight from the payload (CellListHeader's offsets 8 and 10):
    # anchors look a cell up by them, over every cell of a table (#94)
    @property
    def row(self) -> int:
        p = self.list_header.payload
        return struct.unpack_from("<H", p, 10)[0] if len(p) >= 12 else 0

    @property
    def col(self) -> int:
        p = self.list_header.payload
        return struct.unpack_from("<H", p, 8)[0] if len(p) >= 10 else 0

    @property
    def row_span(self) -> int:
        return self.props.row_span

    @property
    def col_span(self) -> int:
        return self.props.col_span

    @property
    def width(self) -> int:
        return self.props.width

    @property
    def height(self) -> int:
        return self.props.height

    def _set_size(self, width: int, height: int) -> None:
        props = self.props
        props.width, props.height = width, height
        if len(props.tail) >= 4:  # the text width Hancom writes after the border fill id
            props.tail = struct.pack("<I", width) + props.tail[4:]
        self._write(props)
        self._refit()

    def _set_addr(self, row: int, col: int) -> None:
        props = self.props
        props.row, props.col = row, col
        self._write(props)

    def _set_span(self, rows: int, cols: int) -> None:
        props = self.props
        props.row_span, props.col_span = rows, cols
        self._write(props)

    def _absorb(self, cells: list[Hwp5Cell]) -> None:
        """Move the paragraphs of ``cells`` (in order) to the end of this cell."""
        records = self.table.ctrl.children
        moved = [p for c in cells for p in c._list.paras()]
        if not moved:
            return
        blank = self._is_blank()
        for p in moved:
            records.pop(_index(records, p))
        last = self._list.paras()[-1]
        at = _index(records, last) + 1
        records[at:at] = moved
        if blank:
            records.pop(_index(records, last))
        self._list._fix()  # the emptied cells are removed right after (merge)
        if blank:
            _restart(self._list.paras(), self.doc.docinfo.para_format)
        else:
            rechain(self._list.paras(), moved[0], self.doc.docinfo.para_format)
        self.table._mark_dirty()

    def _clone_blank(self, row: int, col: int, rows: int, cols: int, w: int, h: int) -> None:
        """Insert an empty cell with this one's properties at (row, col), row-major."""
        props = self.props
        props.para_count = 1
        props.row, props.col, props.row_span, props.col_span = row, col, rows, cols
        props.width, props.height = w, h
        if len(props.tail) >= 4:
            props.tail = struct.pack("<I", w) + props.tail[4:]
        header = Record(Tag.LIST_HEADER, self.list_header.level, props.to_bytes())
        first = self._list.paras()[0]
        para = new_paragraph_record(first, first.level)
        runs = parse_char_shape_runs(first.child(Tag.PARA_CHAR_SHAPE).payload)
        write_tokens(para, [char_token(PARA_BREAK, runs[0][1] if runs else 0)])
        seg = tbl.first_line_seg(first)
        if seg is not None:
            tbl.set_line_seg(para, replace(seg, vert_pos=0))
        set_last_in_list([para])
        records = self.table.ctrl.children
        later = next((c for c in self.table.cells if (c.row, c.col) > (row, col)), None)
        at = _index(records, later.list_header) if later is not None else len(records)
        records[at:at] = [header, para]
        Hwp5Cell(self.table, header)._refit()
        self.table._mark_dirty()

    def _remove(self) -> None:
        records = self.table.ctrl.children
        for p in self._list.paras():
            records.pop(_index(records, p))
        records.pop(_index(records, self.list_header))
        self.table._mark_dirty()

    def _content_height(self) -> int | None:
        """Height of the cached lines plus the top/bottom inner margins (None: no cache)."""
        bottoms = []
        for p in self._list.paras():
            segs = _segs(p)
            if not segs:
                return None
            bottoms.append(max(sg.vert_pos + sg.vert_size for sg in segs))
        m = self.margin
        return max(bottoms) + m.top + m.bottom if bottoms else None

    def _refit(self) -> None:
        width = tbl.cell_inner_width(self.table.ctrl.child(Tag.TABLE), self.list_header)
        _refit_lines(self._list.paras(), width, self.doc.docinfo.para_format)

    def _border_fill(self) -> BorderFill:
        data = self.doc.docinfo.border_fill_payload(self.props.border_fill_id)
        return BorderFill.from_hwp5(data) if data else BorderFill(Borders.none())

    def _set_border_fill(self, bf: BorderFill) -> None:
        props = self.props
        props.border_fill_id = self.doc.docinfo.intern_border_fill(bf.to_hwp5())
        self._write(props)

    @property
    def margin(self) -> Margins:
        """Inner margins: the cell's own (attribute bit 16) or the table's."""
        props = self.props
        m = props.margins
        if not props.list_attr & tbl.CELL_OWN_MARGINS:
            m = TableRecord.parse(self.table.ctrl.child(Tag.TABLE).payload).margins
        return Margins(*m)

    @margin.setter
    def margin(self, value) -> None:
        value = coerce_margins(value)
        props = self.props
        props.margins = [value.left, value.right, value.top, value.bottom]
        props.list_attr |= tbl.CELL_OWN_MARGINS
        self._write(props)
        self._refit()

    @property
    def vertical_align(self) -> str:
        code = (self.props.list_attr >> 5) & 3
        return _V_ALIGNS[code] if code < 3 else "center"

    @vertical_align.setter
    def vertical_align(self, value: str) -> None:
        props = self.props
        code = _V_ALIGNS.index(check_v_align(value))
        props.list_attr = (props.list_attr & ~(3 << 5)) | (code << 5)
        self._write(props)

    @property
    def header(self) -> bool:
        """A title cell (제목 셀): repeated on every page when the table repeats its header."""
        return bool(self.props.list_attr & _TITLE_CELL)

    @header.setter
    def header(self, value: bool) -> None:
        props = self.props
        props.list_attr = props.list_attr | _TITLE_CELL if value else props.list_attr & ~_TITLE_CELL
        self._write(props)


_V_ALIGNS = ("top", "center", "bottom")
_TITLE_CELL = 1 << 18  # hwplib isTitleCell
_REPEAT_HEADER = 1 << 2  # TABLE attribute: repeat title rows on each page


class _Placed:
    """``placement`` and ``caption`` of a table, picture or drawing object."""

    @property
    def caption(self) -> Hwp5Caption | None:
        """The object's caption (캡션), or None: the LIST_HEADER right under its control
        (a table's comes before its TABLE record, the cells after it)."""
        ctrl = getattr(self, "ctrl", None)
        for r in ctrl.children if ctrl is not None else ():
            if r.tag == Tag.TABLE:
                return None
            if r.tag == Tag.LIST_HEADER:
                return Hwp5Caption(self, r)
        return None

    @property
    def placement(self) -> Placement:
        """Where the object sits and how text flows around it (see ``Placement``)."""
        return ctrl_placement(self.ctrl)

    @placement.setter
    def placement(self, value) -> None:
        set_ctrl_placement(self.ctrl, Placement.coerce(value))
        anchor = self.doc._paragraph_holding(self.ctrl)
        if anchor is not None:
            _refit_object_lines(anchor.record, self.doc.docinfo)
            anchor._rechain()
            anchor._mark_dirty()
        else:
            for s in self.doc.sections:
                s.dirty = True


class Hwp5Table(TableFormatMixin, _Placed):
    def __init__(self, doc: Hwp5Document, ctrl: Record, section: Hwp5Section | None = None):
        self.doc = doc
        self.ctrl = ctrl
        self.section = section
        t = ctrl.child(Tag.TABLE)
        self.props = TableRecord.parse(t.payload) if t else TableRecord()

    def __eq__(self, other) -> bool:
        return isinstance(other, Hwp5Table) and other.ctrl is self.ctrl

    def __hash__(self) -> int:
        return id(self.ctrl)

    @property
    def rows(self) -> int:
        return self.props.rows

    @property
    def cols(self) -> int:
        return self.props.cols

    @property
    def cells(self) -> list[Hwp5Cell]:
        cells = []
        seen_table = False  # a caption's LIST_HEADER precedes the TABLE record
        for r in self.ctrl.children:
            if r.tag == Tag.TABLE:
                seen_table = True
            elif r.tag == Tag.LIST_HEADER and seen_table:
                cells.append(Hwp5Cell(self, r))
        return cells

    def cell(self, row: int, col: int) -> Hwp5Cell:
        """The cell covering (row, col); merged cells are returned for every covered slot."""
        for c in self.cells:
            if c.row <= row < c.row + c.row_span and c.col <= col < c.col + c.col_span:
                return c
        raise IndexError(f"no cell at ({row}, {col})")

    @property
    def width(self) -> int:
        return struct.unpack_from("<I", self.ctrl.payload, 16)[0]

    @property
    def height(self) -> int:
        return struct.unpack_from("<I", self.ctrl.payload, 20)[0]

    def _set_size(self, width: int, height: int) -> None:
        payload = bytearray(self.ctrl.payload)
        struct.pack_into("<II", payload, 16, width, height)
        self.ctrl.payload = bytes(payload)
        anchor = self._anchor()
        if anchor is not None:  # an inline table's line is as tall as it + outer margins
            _refit_object_lines(anchor.record, self.doc.docinfo)
            anchor._rechain()
        self._mark_dirty()

    def _anchor(self) -> Hwp5Paragraph | None:
        return self.doc._paragraph_holding(self.ctrl)

    def _mark_dirty(self) -> None:
        sec = self.section
        if sec is None:
            anchor = self._anchor()
            sec = anchor.section if anchor is not None else None
        if sec is not None:
            sec.dirty = True
        else:
            for s in self.doc.sections:
                s.dirty = True

    def _grid_changed(self, rows_out: list[int], cols_out: list[int]) -> None:
        """Rewrite the TABLE record after cells were removed and rows ``rows_out`` / columns
        ``cols_out`` (old indices) dropped: counts, per-row cell counts, cell zones."""
        rec = self.ctrl.child(Tag.TABLE)
        data = rec.payload
        rows, cols = struct.unpack_from("<HH", data, 4)
        new_rows = rows - len(rows_out)
        counts = [0] * new_rows
        for c in self.cells:
            counts[c.row] += 1
        tail = bytearray(data[18 + 2 * rows :])  # border fill id, zone count, zones
        if len(tail) >= 4:
            (n_zones,) = struct.unpack_from("<H", tail, 2)
            for z in range(n_zones):
                at = 4 + 10 * z
                if len(tail) < at + 10:
                    break
                sc, sr, ec, er, bf = struct.unpack_from("<5H", tail, at)
                sr, er = _shrink_range(sr, er, rows_out)
                sc, ec = _shrink_range(sc, ec, cols_out)
                struct.pack_into("<5H", tail, at, sc, sr, ec, er, bf)
        head = bytearray(data[:18])
        struct.pack_into("<HH", head, 4, new_rows, cols - len(cols_out))
        rec.payload = bytes(head) + struct.pack(f"<{new_rows}H", *counts) + bytes(tail)
        self.props = TableRecord.parse(rec.payload)
        self._mark_dirty()

    def _reshape(self, rows: int, cols: int, row_range, col_range) -> None:
        """After cells were added, removed or moved: put the cell lists back in (row, col)
        order and rewrite the TABLE record for a ``rows`` × ``cols`` grid (per-row cell
        counts; cell zones through ``row_range``/``col_range``: (start, end) → (start, end))."""
        children = self.ctrl.children
        at = next(i for i, r in enumerate(children) if r.tag == Tag.TABLE) + 1
        blocks: list[list[Record]] = []
        for r in children[at:]:
            if r.tag == Tag.LIST_HEADER or not blocks:
                blocks.append([r])
            else:
                blocks[-1].append(r)

        def key(block):
            h = block[0]
            if h.tag != Tag.LIST_HEADER:
                return (-1, -1)
            props = CellListHeader.parse(h.payload)
            return (props.row, props.col)

        blocks.sort(key=key)
        children[at:] = [r for b in blocks for r in b]
        rec = self.ctrl.child(Tag.TABLE)
        data = rec.payload
        old_rows = struct.unpack_from("<H", data, 4)[0]
        counts = [0] * rows
        for c in self.cells:
            counts[c.row] += 1
        tail = bytearray(data[18 + 2 * old_rows :])
        if len(tail) >= 4:
            (n_zones,) = struct.unpack_from("<H", tail, 2)
            for z in range(n_zones):
                pos = 4 + 10 * z
                if len(tail) < pos + 10:
                    break
                sc, sr, ec, er, bf = struct.unpack_from("<5H", tail, pos)
                sr, er = row_range(sr, er)
                sc, ec = col_range(sc, ec)
                struct.pack_into("<5H", tail, pos, sc, sr, ec, er, bf)
        head = bytearray(data[:18])
        struct.pack_into("<HH", head, 4, rows, cols)
        rec.payload = bytes(head) + struct.pack(f"<{rows}H", *counts) + bytes(tail)
        self.props = TableRecord.parse(rec.payload)
        self._mark_dirty()

    @property
    def align(self):
        """Horizontal position of a table treated as a character: its paragraph's alignment."""
        return self._anchor().align

    @align.setter
    def align(self, value) -> None:
        self._anchor().align = value

    @property
    def repeat_header(self) -> bool:
        """Repeat the title cells (``cell.header``) on every page the table spans."""
        return bool(self.props.attr & _REPEAT_HEADER)

    @repeat_header.setter
    def repeat_header(self, value: bool) -> None:
        rec = self.ctrl.child(Tag.TABLE)
        props = TableRecord.parse(rec.payload)
        props.attr = props.attr | _REPEAT_HEADER if value else props.attr & ~_REPEAT_HEADER
        rec.payload = props.to_bytes()
        self.props = props
        self._mark_dirty()


def _copy_first_line_pos(src: Record, dst: Record) -> None:
    """Put ``dst``'s cached lines where ``src``'s first line starts (``dst`` takes its place)."""
    segs, own = _segs(src), _segs(dst)
    if not segs or not own:
        return
    shift = segs[0].vert_pos - own[0].vert_pos
    dst.child(Tag.PARA_LINE_SEG).payload = serialize_line_segs(
        [replace(sg, vert_pos=sg.vert_pos + shift) for sg in own]
    )


def _close_gap(paras: list[Record], idx: int, top: int, para_format) -> None:
    """Re-chain after the paragraph at ``idx`` (first line at ``top``) was removed: the one
    that took its place moves up to ``top`` (unless it starts a page) and the rest follow."""
    if idx >= len(paras):
        return
    segs = _segs(paras[idx])
    if segs and segs[0].vert_pos != 0 and segs[0].vert_pos != top:
        shift = top - segs[0].vert_pos
        paras[idx].child(Tag.PARA_LINE_SEG).payload = serialize_line_segs(
            [replace(sg, vert_pos=max(sg.vert_pos + shift, 0)) for sg in segs]
        )
    if idx + 1 < len(paras):
        rechain(paras, paras[idx + 1], para_format, index=idx + 1)


def _restart(paras: list[Record], para_format) -> None:
    """Re-chain a cell/header list whose first paragraph changed: it starts at the top."""
    first = _segs(paras[0]) if paras else []
    if first and first[0].vert_pos != 0:
        shift = first[0].vert_pos
        paras[0].child(Tag.PARA_LINE_SEG).payload = serialize_line_segs(
            [replace(sg, vert_pos=sg.vert_pos - shift) for sg in first]
        )
    if len(paras) > 1:
        rechain(paras, paras[1], para_format)


def _shrink_range(start: int, end: int, dropped: list[int]) -> tuple[int, int]:
    """Inclusive index range ``start``–``end`` after removing the indices ``dropped``."""
    start -= sum(1 for i in dropped if i < start)
    end -= sum(1 for i in dropped if i <= end)
    return start, max(start, end)


def _relayout(para: Record, old: ParaFormat, new: ParaFormat) -> None:
    """Refit the cached lines of ``para`` from paragraph format ``old`` to ``new``.

    Hancom's cache (corpus): ``horz_pos`` = left margin, ``horz_size`` = available width −
    left − right (the indent is not in the cache); the gap below a text line follows the line
    spacing (``LineSpacing.gap``).
    """
    rec = para.child(Tag.PARA_LINE_SEG)
    segs = parse_line_segs(rec.payload) if rec else []
    if not segs:
        return
    has_objects = bool(struct.unpack_from("<I", para.payload, 4)[0] & (1 << OBJECT))
    out = []
    for seg in segs:
        width = seg.horz_pos + seg.horz_size + old.right
        spacing = seg.spacing if has_objects else new.line_spacing.gap(seg.text_height)
        out.append(
            replace(
                seg,
                horz_pos=new.left,
                horz_size=max(width - new.left - new.right, 0),
                spacing=spacing,
            )
        )
    rec.payload = serialize_line_segs(out)


def rechain(paras: list[Record], start: Record, para_format, *, index: int | None = None) -> int:
    """Recompute cached vertical positions from paragraph ``start`` on.

    Each line starts below the previous one (``vpos + height + gap``); a paragraph's first
    line also skips the previous paragraph's space after and its own space before (all 20
    corpus samples with paragraph spacing). Stops at the first later paragraph whose
    positions are already right, and where a new page or column starts: Hancom never sets
    the line flags for that (bits 0/1 are clear in all 149,780 corpus lines); its cached
    position goes back instead, to 0 in 16,466 of 16,482 cases, and the paragraph header
    carries the page/column break of a hard break (Ctrl+Enter). Returns the index of the
    paragraph it stopped before.
    """
    idx = index if index is not None else next((i for i, p in enumerate(paras) if p is start), None)
    if idx is None:
        return -1
    prev_end = None  # (where the previous paragraph's text ends, its objects' bottom)
    if idx > 0:
        prev_segs = _segs(paras[idx - 1])
        if prev_segs:
            prev_end = _line_end(paras[idx - 1], prev_segs, para_format)
    # The previous paragraph's first line as cached before this re-chain. Unknown for the
    # one right after ``start``: an edited or inserted ``start`` has a copied position.
    prev_top = None
    for i, p in enumerate(paras[idx:]):
        segs = _segs(p)
        if not segs:
            return idx + i
        # PARA_HEADER: para shape UINT16 @8, break type BYTE @11 (no full parse: hot loop)
        shape_id, break_type = struct.unpack_from("<H", p.payload, 8)[0], p.payload[11]
        fmt = para_format(shape_id)
        new_page = bool(break_type & _PAGE_OR_COLUMN_BREAK) or bool(
            segs[0].flags & FIRST_LINE_FLAGS
        )
        top = segs[0].vert_pos
        if i > 0 and (top == 0 or (prev_top is not None and top <= prev_top)):
            new_page = True  # at the top, or not below its predecessor: on the next page
        if new_page and i > 0:
            return idx + i
        if i > 0:
            prev_top = top
        vpos = segs[0].vert_pos if new_page or prev_end is None else _below(prev_end, fmt)
        changed = page_start = False
        out = []
        for k, seg in enumerate(segs):
            if k > 0 and (seg.flags & FIRST_LINE_FLAGS or seg.vert_pos < segs[k - 1].vert_pos):
                out += segs[k:]  # the rest is on the next page
                page_start = True
                break
            changed |= seg.vert_pos != vpos
            out.append(replace(seg, vert_pos=vpos))
            vpos += seg.vert_size + seg.spacing
        if i > 0 and not changed:
            return idx + i
        p.child(Tag.PARA_LINE_SEG).payload = serialize_line_segs(out)
        if page_start:
            return idx + i + 1
        prev_end = (vpos + fmt.space_after, _object_bottom(p, out[0].vert_pos - fmt.space_before))
    return len(paras)


def _rechain_all(doc, paragraphs) -> None:
    """Re-chain the lists holding ``paragraphs`` (Hwp5Paragraph), once per list."""
    groups: dict[int, tuple] = {}
    for p in paragraphs:
        if p.container is not None:
            key = (id(p.container.records), id(p.container.header))
            groups.setdefault(key, (p.container, []))[1].append(p.record)
    for container, records in groups.values():
        rechain_many(container.paras(), records, doc.docinfo.para_format)


def rechain_many(paras: list[Record], starts: list[Record], para_format) -> None:
    """``rechain`` from each of ``starts`` (paragraphs of ``paras`` whose lines changed),
    walking each stretch once: a start already passed by an earlier re-chain is done."""
    index = {id(p): i for i, p in enumerate(paras)}
    reached = -1
    for i in sorted(index[id(r)] for r in starts if id(r) in index):
        if i < reached:
            continue
        reached = rechain(paras, paras[i], para_format, index=i)


def _line_end(p: Record, segs: list, para_format) -> tuple[int, int]:
    """What the next paragraph starts below, by ``p``'s cached lines: the end of its text
    and its space after, and the bottom of its 자리 차지 objects (see ``_below``)."""
    last = segs[-1]
    fmt = para_format(struct.unpack_from("<H", p.payload, 8)[0])
    end = last.vert_pos + last.vert_size + last.spacing
    return end + fmt.space_after, _object_bottom(p, segs[0].vert_pos - fmt.space_before)


def _below(prev_end: tuple[int, int], fmt) -> int:
    """First line of a paragraph (format ``fmt``) after one that ends at ``prev_end``
    (``_line_end``): below the text, its space after and this one's space before, and at
    least below the objects; the spacing does not add to those (Hancom 2024, fixtures
    placed_tables, table_after_heading, captions: #78)."""
    text_end, object_bottom = prev_end
    return max(text_end + fmt.space_before, object_bottom)


def ctrl_placement(ctrl: Record) -> Placement:
    """Placement from the common object attributes of a 'tbl '/'gso ' CTRL_HEADER."""
    attr, vo, ho = struct.unpack_from("<Iii", ctrl.payload, 4)
    return placement_from_hwp5(attr, vo, ho, struct.unpack_from("<4H", ctrl.payload, 28))


def set_ctrl_placement(ctrl: Record, p: Placement) -> None:
    p = p.merged(ctrl_placement(ctrl))
    payload = bytearray(ctrl.payload)
    attr = struct.unpack_from("<I", payload, 4)[0]
    struct.pack_into("<Iii", payload, 4, to_hwp5_attr(p, attr), p.vert_offset, p.horz_offset)
    m = p.margins
    struct.pack_into("<4H", payload, 28, m.left, m.right, m.top, m.bottom)
    ctrl.payload = bytes(payload)


def _is_object(ctrl: Record) -> bool:
    return len(ctrl.payload) >= 36 and _ctrl_id(ctrl) in (CTRL_TABLE, pic.CTRL_GSO)


def _object_bottom(p: Record, top: int) -> int:
    """Lowest edge of the objects that take room in the flow (자리 차지 placed by the
    paragraph), from the paragraph's top at ``top`` (its first line less its space before):
    offset + height + outer top and bottom margins + a top or bottom caption. Hancom starts
    the next paragraph there, or below the paragraph's own lines when those end lower."""
    bottom = top
    for c in p.children_of(Tag.CTRL_HEADER):
        if not _is_object(c):
            continue
        pl = ctrl_placement(c)
        if pl.pushes_text:
            h = struct.unpack_from("<I", c.payload, 20)[0] + _caption_height(c)
            bottom = max(bottom, top + pl.vert_offset + h + pl.margins.top + pl.margins.bottom)
    return bottom


def _caption_height(ctrl: Record) -> int:
    """What a caption above or below an object adds to its height: the gap between them
    (caption LIST_HEADER UINT16 @16) and the caption's lines (fixture captions: #78)."""
    children = ctrl.children
    for i, r in enumerate(children):
        if r.tag == Tag.TABLE:
            return 0
        if r.tag != Tag.LIST_HEADER:
            continue
        data = r.payload
        if len(data) < 18 or CAPTION_SIDES[struct.unpack_from("<I", data, 8)[0] & 3] not in (
            "top",
            "bottom",
        ):
            return 0
        segs = []
        for q in children[i + 1 :]:
            if q.tag != Tag.PARA_HEADER:
                break
            segs += _segs(q)
        text = segs[-1].vert_pos + segs[-1].vert_size if segs else 0
        return struct.unpack_from("<H", data, 16)[0] + text
    return 0


def _refit_object_lines(para: Record, info: DocInfo) -> None:
    """Line heights of a paragraph from what is on each line: inline objects (height +
    outer top/bottom margins, baseline 0.85 of that) and text. Objects not treated as
    characters don't make a line taller; a line left with text only gets a text line."""
    rec = para.child(Tag.PARA_LINE_SEG)
    segs = parse_line_segs(rec.payload) if rec else []
    if not segs:
        return
    fmt = info.para_format(ParaHeader.parse(para.payload).para_shape_id)
    n = len(segs)
    objects, texts, breaks, has_inline = [0] * n, [0] * n, [0] * n, [False] * n
    pos = 0
    for t in read_tokens(para):
        k = max((i for i, sg in enumerate(segs) if sg.text_pos <= pos), default=0)
        if t.ctrl is not None and _is_object(t.ctrl):
            pl = ctrl_placement(t.ctrl)
            if pl.treat_as_char:
                h = struct.unpack_from("<I", t.ctrl.payload, 20)[0]
                objects[k] = max(objects[k], h + pl.margins.top + pl.margins.bottom)
                has_inline[k] = True
        elif t.is_text and t.text:
            texts[k] = max(texts[k], info.char_format(t.cs).size)
        elif t.code in (PARA_BREAK, LINE_BREAK):
            breaks[k] = max(breaks[k], info.char_format(t.cs).size)
        pos += t.width
    out = []
    for k, seg in enumerate(segs):
        if has_inline[k]:
            total = max(objects[k], texts[k])
            seg = replace(seg, vert_size=total, text_height=total, baseline=round(total * 0.85))
        else:
            size = texts[k] or breaks[k] or seg.text_height
            seg = replace(
                seg, vert_size=size, text_height=size, baseline=round(size * 0.85),
                spacing=fmt.line_spacing.gap(size),
            )  # fmt: skip
        out.append(seg)
    rec.payload = serialize_line_segs(out)


def _metrics(info: DocInfo):
    """CharShape id → the character metrics line breaking needs."""

    def of(cs: int) -> Metrics:
        f = info.char_format(cs)
        return Metrics(f.size * f.relative_size // 100, f.ratio, f.spacing, f.fonts, f.bold)

    return of


def _segs(para: Record) -> list[LineSeg]:
    rec = para.child(Tag.PARA_LINE_SEG)
    return parse_line_segs(rec.payload) if rec else []


def _fit_last_line(para: Record, height: int) -> None:
    """Make the paragraph's last line tall enough for an inline object of ``height``."""
    rec = para.child(Tag.PARA_LINE_SEG)
    segs = parse_line_segs(rec.payload)
    last = segs[-1]
    total = max(height, last.text_height if _line_has_text(para, len(segs) - 1) else 0)
    segs[-1] = replace(last, vert_size=total, text_height=total, baseline=round(total * 0.85))
    rec.payload = serialize_line_segs(segs)


def _line_has_text(para: Record, line: int) -> bool:
    tokens = read_tokens(para)
    k = 0
    for t in tokens:
        if t.code == LINE_BREAK:
            k += 1
        elif k == line and t.is_text:
            return True
    return False


class Hwp5Equation(_Placed):
    """An equation (수식, 'eqed' control): its script in Hancom's equation language
    (``{a} over {b}``), the base character size and colour, its size and caption."""

    def __init__(self, doc: Hwp5Document, ctrl: Record, offset: int | None = None):
        self.doc, self.ctrl = doc, ctrl
        self.offset = offset  # where it sits in its paragraph's text

    @property
    def width(self) -> int:
        return struct.unpack_from("<I", self.ctrl.payload, 16)[0]

    @property
    def height(self) -> int:
        return struct.unpack_from("<I", self.ctrl.payload, 20)[0]

    def _eqedit(self) -> tuple[str, int, int]:
        rec = self.ctrl.child(Tag.EQEDIT)
        d = rec.payload if rec is not None else b""
        if len(d) < 6:
            return "", 1000, 0
        (n,) = struct.unpack_from("<H", d, 4)
        script = d[6 : 6 + 2 * n].decode("utf-16-le", "replace")
        at = 6 + 2 * n
        size, colour = struct.unpack_from("<II", d, at) if len(d) >= at + 8 else (1000, 0)
        return script, size, colour

    @property
    def script(self) -> str:
        return self._eqedit()[0]

    @property
    def base_size(self) -> int:
        """Base character size (HWPUNIT, 1000 = 10 pt)."""
        return self._eqedit()[1]

    @property
    def color(self) -> str:
        c = self._eqedit()[2]
        return f"#{c & 0xFF:02X}{c >> 8 & 0xFF:02X}{c >> 16 & 0xFF:02X}"

    def __repr__(self) -> str:
        return f"<Equation {self.script!r}>"


class Hwp5Picture(_Placed):
    """An embedded picture ('gso ' control with a picture component), or a picture member
    of a group (``member``: its shape, which has no control of its own)."""

    def __init__(self, doc: Hwp5Document, ctrl: Record | None, member: Hwp5Shape | None = None):
        self.doc, self.ctrl, self.member = doc, ctrl, member

    @property
    def width(self) -> int:
        if self.member is not None:
            return self.member.width
        return struct.unpack_from("<I", self.ctrl.payload, 16)[0]

    @property
    def height(self) -> int:
        if self.member is not None:
            return self.member.height
        return struct.unpack_from("<I", self.ctrl.payload, 20)[0]

    @property
    def bin_id(self) -> int | None:
        if self.member is not None:
            found = self.member.sc.child(Tag.SHAPE_COMPONENT_PICTURE)
            if found is None or len(found.payload) < 73:
                return None
            return struct.unpack_from("<H", found.payload, 71)[0]
        return pic.picture_bin_id(self.ctrl)

    @property
    def ext(self) -> str | None:
        found = self.doc._bin_bytes(self.bin_id)
        return found[0] if found else None

    @property
    def data(self) -> bytes | None:
        """The embedded image bytes (None for linked pictures)."""
        found = self.doc._bin_bytes(self.bin_id)
        return found[1] if found else None

    def __repr__(self) -> str:
        return f"<Picture {self.width}x{self.height} bin={self.bin_id}>"


class Hwp5Shape(ShapeMixin, _SubList, _Placed):
    """A drawing object ('gso ' control, or a member of a group): its kind, size,
    placement, outline and fill and, for a text box, its paragraphs."""

    def __init__(
        self, doc: Hwp5Document, sc: Record, section: Hwp5Section | None, ctrl: Record | None
    ):
        self.doc, self.sc, self.section, self.ctrl = doc, sc, section, ctrl
        lh = sc.child(Tag.LIST_HEADER)
        self._list = _ParaList(sc.children, lh) if lh is not None else None

    def __eq__(self, other) -> bool:
        return isinstance(other, Hwp5Shape) and other.sc is self.sc

    @property
    def picture(self) -> Hwp5Picture | None:
        """For a picture (a member of a group), the picture with its image; else None."""
        if self.kind != "picture":
            return None
        return (
            Hwp5Picture(self.doc, self.ctrl)
            if self.ctrl is not None
            else Hwp5Picture(self.doc, None, self)
        )

    def __hash__(self) -> int:
        return id(self.sc)

    @property
    def kind(self) -> str:
        """ "line", "rect", "ellipse", "arc", "polygon", "curve", "connector", "group",
        "picture", "ole", "chart", "textart" … (see ``shapes.KINDS``)."""
        k = shp.kind(self.sc)
        if k == "ole" and self._is_chart():
            return "chart"
        return k

    def _ole_chart(self) -> tuple[bool, bytes | None]:
        rec = self.sc.child(Tag.SHAPE_COMPONENT_OLE)
        if rec is None or len(rec.payload) < 14:
            return False, None
        return hwp_ole_chart(self.doc._ole_bytes(struct.unpack_from("<H", rec.payload, 12)[0]))

    def _is_chart(self) -> bool:
        return self._ole_chart()[0]

    @property
    def chart(self) -> ChartData | None:
        """Data of a chart, from the OOXML copy Hancom 2024 keeps in its OLE storage (#76);
        None for older ones (only Hancom's own chart format)."""
        if self.kind != "chart":
            return None
        xml = self._ole_chart()[1]
        return parse_ooxml_chart(xml) if xml is not None else None

    @property
    def width(self) -> int:
        if self.ctrl is not None:
            return struct.unpack_from("<I", self.ctrl.payload, 16)[0]
        return shp.current_size(self.sc)[0]

    @property
    def height(self) -> int:
        if self.ctrl is not None:
            return struct.unpack_from("<I", self.ctrl.payload, 20)[0]
        return shp.current_size(self.sc)[1]

    @property
    def box(self) -> tuple[int, int, int, int] | None:
        """For a member of a group, where its group draws it: (x, y, width, height) in
        HWPUNIT from the group's top-left corner, after the scaling the group gives its
        members (``width``/``height`` are the member's own size); None for other shapes."""
        return shp.group_box(self.sc) if self.ctrl is None else None

    @property
    def placement(self) -> Placement | None:
        """Where the shape sits (None for a member of a group: the group places it)."""
        return ctrl_placement(self.ctrl) if self.ctrl is not None else None

    @placement.setter
    def placement(self, value) -> None:
        if self.ctrl is None:
            raise ValueError("a member of a group is placed by its group")
        _Placed.placement.fset(self, value)

    @property
    def line(self) -> Border | None:
        """The outline (None: no line, or not a drawing)."""
        return shp.outline(self.sc)

    @property
    def fill(self) -> str | None:
        """Background colour (None: no colour fill)."""
        return shp.fill_color(self.sc)

    @property
    def children(self) -> list[Hwp5Shape]:
        """Members of a group (empty for other shapes)."""
        return [
            Hwp5Shape(self.doc, c, self.section, None)
            for c in self.sc.children
            if c.tag == Tag.SHAPE_COMPONENT
        ]

    # -- text box --------------------------------------------------------------

    @property
    def is_text_box(self) -> bool:
        return self._list is not None

    @property
    def paragraphs(self) -> list[Hwp5Paragraph]:
        return super().paragraphs if self._list is not None else []

    @property
    def text(self) -> str:
        """Text of a text box ("" for other shapes)."""
        return super().text if self._list is not None else ""

    @text.setter
    def text(self, value: str) -> None:
        if self._list is None:
            raise ValueError(f"a {self.kind} has no text")
        _SubList.text.fset(self, value)

    def _text_room(self) -> tuple[int, int]:
        """Inner width and top + bottom margins of a text box."""
        m = shp.text_margins(self._list.header)
        return max(self.width - m[0] - m[1], 0), m[2] + m[3]

    def set_size(self, width: int, height: int) -> None:
        """Resize a line, rectangle or text box that is not scaled or rotated."""
        if self.ctrl is None or shp.kind_id(self.sc) not in ("$rec", "$lin"):
            raise ValueError("only top-level lines, rectangles and text boxes can be resized")
        old = self.width
        shp.set_size(self.ctrl, width, height)
        if self._list is not None and width != old:
            _widen_lines(self._list.paras(), width - old)
        anchor = self.doc._paragraph_holding(self.ctrl)
        if anchor is not None:
            _refit_object_lines(anchor.record, self.doc.docinfo)
            anchor._rechain()
            anchor._mark_dirty()
