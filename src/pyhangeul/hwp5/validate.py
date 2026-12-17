"""Tier-1 invariant checks for HWP 5 documents.

These encode what Hancom relies on when it opens a file (see docs/hwp5/overview.md §8).
The rules are calibrated on the corpus: Hancom-written files pass them, and
``Hwp5Document.save`` refuses to write a document that does not.
"""

from __future__ import annotations

import itertools
import struct
from typing import TYPE_CHECKING

from .._tables import grid_problems
from ..model import CHAR_RANGES, LINE_SPACING_PERCENT
from ..placement import hwp5_attr_problems
from . import heads
from .document import CTRL_PAGE_NUMBER, section_tail_start
from .headerfooter import CTRL_FOOT, CTRL_HEAD
from .records import Record
from .structs import (
    LANGS,
    CellListHeader,
    CharShape,
    IdMappings,
    ParaHeader,
    ParaShape,
    parse_char_shape_runs,
    parse_line_segs,
)
from .tags import Tag, make_ctrl_id
from .text import PARA_BREAK, Kind, decode_para_text

if TYPE_CHECKING:
    from .document import Hwp5Document

# Hancom files sometimes carry mask bits for controls that are gone; we only require
# that every control present is announced.
_MASK_IGNORED = 1 << PARA_BREAK


# Controls that start with the common object attributes (tables and drawing objects).
_PLACED = (make_ctrl_id("tbl "), make_ctrl_id("gso "))


def check_document(doc: Hwp5Document) -> list[str]:
    problems: list[str] = []
    info = doc.docinfo
    counts = _docinfo_counts(info.roots)
    idm = info.id_mappings
    if idm is not None:
        for name, actual in counts.items():
            declared = idm.get(name)
            if declared != actual:
                problems.append(f"DocInfo: ID_MAPPINGS {name}={declared} but {actual} records")
        face_counts = {lang: idm.get(f"face_{lang}") for lang in LANGS}
        for i, cs in enumerate(info.char_shapes):
            for lang, fid in zip(LANGS, cs.face_ids, strict=True):
                if face_counts[lang] and fid >= face_counts[lang]:
                    problems.append(f"DocInfo: CHAR_SHAPE {i} {lang} face {fid} out of range")
    limits = {
        "char_shape": len(info.char_shapes),
        "para_shape": counts.get("para_shape", 0),
        "style": counts.get("style", 0),
        "border_fill": counts.get("border_fill", 0),
    }
    for s in doc.sections:
        ctx = f"{s.stream}"
        _check_list(s.roots, None, ctx, limits, problems)
        body = [r for r in s.roots if r.tag == Tag.PARA_HEADER]
        if any(section_tail_start(p) is not None for p in body[:-1]):
            problems.append(f"{ctx}: memo list is not under the section's last paragraph")
    _check_heads(info, counts, problems)
    _check_shape_values(info, problems)
    _check_faces(info, problems)
    _check_styles(info, limits, problems)
    _check_pictures(doc, problems)
    for s in doc.sections:
        _check_page(s, problems)
        _check_fields(s, problems)
    return problems


def _check_page(section, problems: list[str]) -> None:
    """PAGE_DEF leaves room for the body; the page number control is well-formed."""
    pd = section._page_def()
    if pd is not None:
        w, h, left, right, top, bottom, header, footer, gutter, attr = pd
        header, footer = (v - (1 << 32) if v >= 1 << 31 else v for v in (header, footer))
        if attr & 1:
            w, h = h, w
        if left + right + gutter >= w or top + bottom + header + footer >= h:
            problems.append(f"{section.stream}: PAGE_DEF margins leave no room on the page")
    for p in section.paragraphs:
        for c in p.controls:
            if struct.unpack_from("<I", c.payload)[0] != CTRL_PAGE_NUMBER:
                continue
            if len(c.payload) < 16:
                problems.append(f"{section.stream}: page number control too short")
            elif (struct.unpack_from("<I", c.payload, 4)[0] >> 8) & 0xF > 10:
                problems.append(f"{section.stream}: page number position out of range")


def _check_pictures(doc: Hwp5Document, problems: list[str]) -> None:
    from .picture import bin_stream_name

    entries = doc.docinfo.bin_data()
    for i, e in enumerate(entries, 1):
        if e.embedded and not doc.file.exists(bin_stream_name(e.storage_id, e.ext)):
            name = bin_stream_name(e.storage_id, e.ext)
            problems.append(f"DocInfo: BIN_DATA {i} has no stream {name}")
    for p in doc.pictures:
        if not 1 <= p.bin_id <= len(entries):
            problems.append(f"picture refers to BIN_DATA {p.bin_id}, but there are {len(entries)}")


def _check_shape_values(info, problems: list[str]) -> None:
    """CHAR_SHAPE sizes are 1–4096 pt and PARA_SHAPE percent line spacings 0–500 % (what
    Hancom's dialogs take); a line spacing length is not negative. True for every corpus
    file."""
    lo, hi = CHAR_RANGES["size"]
    for i, cs in enumerate(info.char_shapes):
        if not lo <= cs.base_size <= hi:
            problems.append(f"DocInfo: CHAR_SHAPE {i} size {cs.base_size} out of range")
    for i, r in enumerate(info._para_shape_records()):
        ps = ParaShape.parse(r.payload)
        kinds = [(ps.field(0, 1), ps.line_space)]
        if ps.has("attr3") and ps.has("line_space2"):
            kinds.append((ps.attr3 & 0x1F, ps.line_space2))
        for kind, value in kinds:
            low, high = LINE_SPACING_PERCENT if kind == 0 else (0, (1 << 31) - 1)
            if not low <= value <= high:
                problems.append(f"DocInfo: PARA_SHAPE {i} line spacing {value} out of range")
                break


def _check_heads(info, counts, problems: list[str]) -> None:
    """A number/bullet head refers to an existing NUMBERING/BULLET (1-based ``head_id``, or
    0 as Hancom keeps on heads without a definition, see the HWPX rule);
    NUMBERING records hold at least 7 levels and BULLETs a character. True for every
    Hancom-written file in the corpus."""
    for i, r in enumerate(info._para_shape_records()):
        ps = ParaShape.parse(r.payload)
        kind = ps.field(23, 24)
        name = {2: "numbering", 3: "bullet"}.get(kind)
        if name and not 0 <= ps.head_id <= counts.get(name, 0):
            problems.append(
                f"DocInfo: PARA_SHAPE {i} refers to {name} {ps.head_id}, but there "
                f"are {counts.get(name, 0)}"
            )
    for i, r in enumerate(info._records(Tag.NUMBERING)):
        if len(heads.NumberingRecord.parse(r.payload).levels) < 7:
            problems.append(f"DocInfo: NUMBERING {i + 1} is truncated")
    for i, r in enumerate(info._records(Tag.BULLET)):
        if len(r.payload) < heads.HEAD.size + 2:
            problems.append(f"DocInfo: BULLET {i + 1} is truncated")


def _docinfo_counts(roots: list[Record]) -> dict[str, int]:
    tags = {
        "bin_data": Tag.BIN_DATA,
        "border_fill": Tag.BORDER_FILL,
        "char_shape": Tag.CHAR_SHAPE,
        "tab_def": Tag.TAB_DEF,
        "numbering": Tag.NUMBERING,
        "bullet": Tag.BULLET,
        "para_shape": Tag.PARA_SHAPE,
        "style": Tag.STYLE,
    }
    flat = [r for root in roots for r in root.walk()]
    out = {name: sum(1 for r in flat if r.tag == tag) for name, tag in tags.items()}
    total_faces = sum(1 for r in flat if r.tag == Tag.FACE_NAME)
    idm_rec = next((r for r in flat if r.tag == Tag.ID_MAPPINGS), None)
    if idm_rec is not None:
        idm = IdMappings.parse(idm_rec.payload)
        declared = sum(idm.get(f"face_{lang}") for lang in LANGS)
        if declared != total_faces:
            out["face_hangul"] = idm.get("face_hangul") + total_faces - declared
    return out


def _lists(records: list[Record]):
    """Split a control's children into paragraph lists (each after a LIST_HEADER)."""
    current: list[Record] | None = None
    header = None
    for r in records:
        if r.tag == Tag.LIST_HEADER:
            if current is not None:
                yield header, current
            header, current = r, []
        elif r.tag == Tag.PARA_HEADER and current is not None:
            current.append(r)
    if current is not None:
        yield header, current


def _check_list(records, header, ctx, limits, problems) -> None:
    paras = [r for r in records if r.tag == Tag.PARA_HEADER] if header is None else records
    if not paras:
        return
    for i, p in enumerate(paras):
        h = ParaHeader.parse(p.payload)
        if h.last_in_list != (i == len(paras) - 1):
            problems.append(f"{ctx}: paragraph {i}: lastInList flag is wrong")
        _check_paragraph(p, h, f"{ctx}/p{i}", limits, problems)
        for c in p.children_of(Tag.CTRL_HEADER):
            if c.child(Tag.TABLE) is not None:
                _check_table(c, f"{ctx}/p{i}", limits, problems)
            if len(c.payload) >= 36 and struct.unpack_from("<I", c.payload)[0] in _PLACED:
                for bad in hwp5_attr_problems(struct.unpack_from("<I", c.payload, 4)[0]):
                    problems.append(f"{ctx}/p{i}: object placement {bad} out of range")
            if _is_header_footer(c):
                _check_header_footer(c, f"{ctx}/p{i}", problems)
            if len(c.payload) >= 4 and struct.unpack_from("<I", c.payload)[0] == _GSO:
                _check_gso(c, f"{ctx}/p{i}", limits, problems)
            for j, (lh, sub) in enumerate(_lists(c.children)):
                if len(lh.payload) >= 4:
                    declared = struct.unpack_from("<h", lh.payload)[0]
                    if declared != len(sub) and (_is_cell_like(c, lh) or _is_header_footer(c)):
                        problems.append(
                            f"{ctx}/p{i}: list {j} declares {declared} paragraphs, has {len(sub)}"
                        )
                _check_list(sub, lh, f"{ctx}/p{i}/list{j}", limits, problems)


def _check_table(ctrl: Record, ctx: str, limits, problems: list[str]) -> None:
    t = ctrl.child(Tag.TABLE)
    if len(t.payload) < 18:
        problems.append(f"{ctx}: TABLE record too short")
        return
    rows, cols = struct.unpack_from("<HH", t.payload, 4)
    per_row = (
        list(struct.unpack_from(f"<{rows}H", t.payload, 18))
        if len(t.payload) >= 18 + 2 * rows
        else []
    )
    after = False
    cells = []
    for r in ctrl.children:
        if r.tag == Tag.TABLE:
            after = True
        elif r.tag == Tag.LIST_HEADER and after:
            cells.append(CellListHeader.parse(r.payload))
    if per_row and sum(per_row) != len(cells):
        problems.append(f"{ctx}: TABLE declares {sum(per_row)} cells, has {len(cells)}")
    for c in cells:
        if not (
            c.row < rows
            and c.col < cols
            and c.row + c.row_span <= rows
            and c.col + c.col_span <= cols
        ):
            problems.append(f"{ctx}: cell ({c.row},{c.col}) outside the {rows}x{cols} table")
            return
    anchored = [sum(1 for c in cells if c.row == r) for r in range(rows)]
    if per_row and per_row != anchored:
        problems.append(f"{ctx}: TABLE per-row cell counts {per_row} but cells start {anchored}")
    keys = [(c.row, c.col) for c in cells]
    if keys != sorted(keys):
        problems.append(f"{ctx}: cells are not in row-major order")
    spans = [(c.row, c.col, c.row_span, c.col_span) for c in cells]
    problems += [f"{ctx}: {p}" for p in grid_problems(rows, cols, spans)]
    # Border fill ids are 1-based positions in DocInfo's BORDER_FILL list. A cell may have
    # 0, no border fill: Hancom 5.0.1.6 wrote it for whole columns of a government table,
    # and the viewer draws those cells with no border or fill of their own (#66).
    n = limits["border_fill"]
    for c in cells:
        if not 0 <= c.border_fill_id <= n:
            problems.append(
                f"{ctx}: cell ({c.row},{c.col}) border fill {c.border_fill_id} out of range"
            )
            break
    at = 18 + 2 * rows
    tid = struct.unpack_from("<H", t.payload, at)[0] if len(t.payload) >= at + 2 else None
    if tid is not None and not 1 <= tid <= n:
        problems.append(f"{ctx}: table border fill {tid} out of range")


_GSO = make_ctrl_id("gso ")
# The record each kind of SHAPE_COMPONENT holds (hwplib ForControlXxx).
_SHAPE_RECORDS = {
    "$lin": Tag.SHAPE_COMPONENT_LINE, "$rec": Tag.SHAPE_COMPONENT_RECTANGLE,
    "$ell": Tag.SHAPE_COMPONENT_ELLIPSE, "$arc": Tag.SHAPE_COMPONENT_ARC,
    "$pol": Tag.SHAPE_COMPONENT_POLYGON, "$cur": Tag.SHAPE_COMPONENT_CURVE,
    "$ole": Tag.SHAPE_COMPONENT_OLE, "$pic": Tag.SHAPE_COMPONENT_PICTURE,
    "$tat": Tag.SHAPE_COMPONENT_TEXTART,  # a group ($con) has no record of its own
}  # fmt: skip


def _check_gso(ctrl: Record, ctx: str, limits, problems: list[str]) -> None:
    """A drawing object: one SHAPE_COMPONENT; paragraphs directly under the control only
    in a caption (after its LIST_HEADER); each component holds its kind's record and a
    text box's paragraphs follow its LIST_HEADER (true for every corpus file)."""
    comps = ctrl.children_of(Tag.SHAPE_COMPONENT)
    if len(comps) != 1:
        problems.append(f"{ctx}: drawing object has {len(comps)} SHAPE_COMPONENTs")
    caption = False
    for r in ctrl.children:
        if r.tag == Tag.LIST_HEADER:
            caption = True
        elif r.tag == Tag.PARA_HEADER and not caption:
            problems.append(f"{ctx}: paragraph under a drawing object outside its caption")
            break
    for sc in comps:
        _check_component(sc, ctx, limits, problems)


def _check_component(sc: Record, ctx: str, limits, problems: list[str]) -> None:
    kind = sc.payload[3::-1].decode("latin-1") if len(sc.payload) >= 4 else ""
    want = _SHAPE_RECORDS.get(kind)
    if want is not None and sc.child(want) is None:
        problems.append(f"{ctx}: {kind} shape has no {Tag(want).name} record")
    for j, (lh, sub) in enumerate(_lists(sc.children)):
        declared = struct.unpack_from("<h", lh.payload)[0] if len(lh.payload) >= 4 else -1
        if declared != len(sub) or not sub:
            problems.append(f"{ctx}: text box declares {declared} paragraphs, has {len(sub)}")
        _check_list(sub, lh, f"{ctx}/box{j}", limits, problems)
    for c in sc.children_of(Tag.SHAPE_COMPONENT):  # members of a group
        _check_component(c, ctx, limits, problems)


def _is_header_footer(ctrl: Record) -> bool:
    return len(ctrl.payload) >= 4 and struct.unpack_from("<I", ctrl.payload)[0] in (
        CTRL_HEAD,
        CTRL_FOOT,
    )


def _check_header_footer(ctrl: Record, ctx: str, problems: list[str]) -> None:
    kind = "footer" if struct.unpack_from("<I", ctrl.payload)[0] == CTRL_FOOT else "header"
    if len(ctrl.payload) < 8:
        problems.append(f"{ctx}: {kind} CTRL_HEADER too short")
    elif struct.unpack_from("<I", ctrl.payload, 4)[0] & 3 == 3:
        problems.append(f"{ctx}: {kind} applies to an unknown page type")
    if not ctrl.children or ctrl.children[0].tag != Tag.LIST_HEADER:
        problems.append(f"{ctx}: {kind} does not start with a LIST_HEADER")
    elif len(ctrl.children[0].payload) < 16:
        problems.append(f"{ctx}: {kind} LIST_HEADER too short")
    elif not any(r.tag == Tag.PARA_HEADER for r in ctrl.children):
        problems.append(f"{ctx}: {kind} has no paragraphs")


def _is_cell_like(ctrl: Record, lh: Record) -> bool:
    return ctrl.child(Tag.TABLE) is not None and len(lh.payload) >= 34


def _check_paragraph(p: Record, h: ParaHeader, ctx: str, limits, problems) -> None:
    t = p.child(Tag.PARA_TEXT)
    segs = decode_para_text(t.payload) if t else []
    width = sum(s.width for s in segs) if t else 1
    if h.nchars != width:
        problems.append(f"{ctx}: nchars={h.nchars} but text is {width} WCHARs")
    if t and not (segs and segs[-1].kind is Kind.CHAR and segs[-1].code == PARA_BREAK):
        problems.append(f"{ctx}: text does not end with a paragraph break")
    if t and any(s.kind is Kind.CHAR and s.code == PARA_BREAK for s in segs[:-1]):
        problems.append(f"{ctx}: paragraph break in the middle of the text")
    mask = 0
    for s in segs:
        if s.kind is not Kind.TEXT:
            mask |= 1 << s.code
    if mask & ~_MASK_IGNORED & ~h.ctrl_mask:
        problems.append(f"{ctx}: control mask {h.ctrl_mask:#x} misses {mask:#x}")

    cs = p.child(Tag.PARA_CHAR_SHAPE)
    runs = parse_char_shape_runs(cs.payload) if cs else []
    if h.n_char_shapes != len(runs):
        problems.append(f"{ctx}: header says {h.n_char_shapes} char shapes, record has {len(runs)}")
    if runs:
        if runs[0][0] != 0:
            problems.append(f"{ctx}: first char shape does not start at 0")
        if any(a[0] >= b[0] for a, b in itertools.pairwise(runs)):
            problems.append(f"{ctx}: char shape positions are not increasing")
        if runs[-1][0] >= max(width, 1):
            problems.append(f"{ctx}: char shape starts beyond the text")
        bad = [c for _, c in runs if c >= limits["char_shape"]]
        if bad:
            problems.append(f"{ctx}: char shape id {bad[0]} out of range")
    if h.para_shape_id >= limits["para_shape"] > 0:
        problems.append(f"{ctx}: para shape id {h.para_shape_id} out of range")
    if h.style_id >= limits["style"] > 0:
        problems.append(f"{ctx}: style id {h.style_id} out of range")

    ls = p.child(Tag.PARA_LINE_SEG)
    segs_ls = parse_line_segs(ls.payload) if ls else []
    if h.n_line_segs != len(segs_ls):
        problems.append(f"{ctx}: header says {h.n_line_segs} line segs, record has {len(segs_ls)}")
    pos = [s.text_pos for s in segs_ls]
    if pos and pos[0] != 0:
        problems.append(f"{ctx}: first line seg does not start at 0")
    # Hancom itself writes empty trailing lines at the text end (e.g. below an object).
    if any(a > b for a, b in itertools.pairwise(pos)):
        problems.append(f"{ctx}: line seg positions decrease")
    if pos and pos[-1] > max(width, 1):
        problems.append(f"{ctx}: line seg starts beyond the text")

    ext = [s for s in segs if s.kind is Kind.EXTENDED]
    ctrls = p.children_of(Tag.CTRL_HEADER)
    if len(ext) != len(ctrls):
        problems.append(f"{ctx}: {len(ext)} extended controls but {len(ctrls)} CTRL_HEADERs")
    else:
        for s, c in zip(ext, ctrls, strict=True):
            cid = struct.unpack_from("<I", c.payload)[0] if len(c.payload) >= 4 else 0
            # Field controls ('%…') may carry a different id in the text than in the header.
            if cid != s.ctrl_id and (cid >> 24) != ord("%"):
                problems.append(f"{ctx}: control id mismatch between text and CTRL_HEADER")
                break


__all__ = ["CellListHeader", "CharShape", "check_document"]


def _check_faces(info, problems: list[str]) -> None:
    """Every FACE_NAME says its font type, TrueType (1) or HFT (2), in the low bits of its
    attribute (true for every Hancom-written file in the corpus). With 0 the Hancom viewer
    does not look the face up and draws 함초롬바탕 instead (#58)."""
    for lang, faces in info.face_names.items():
        for i, face in enumerate(faces):
            if face.attr & 0x03 not in (1, 2):
                problems.append(f"DocInfo: FACE_NAME {lang} {i} ({face.name!r}) has no font type")


def _check_styles(info, limits, problems: list[str]) -> None:
    """STYLE records point at existing shapes and next styles. Names may repeat: Hancom
    writes several unnamed styles, and two named "Title" in a government file (#53);
    ``add_style`` keeps the names it adds unique."""
    n = len(info.styles)
    for i, st in enumerate(info.styles):
        if len(st.rest) < 8:
            continue
        kind, nxt = st.rest[0] & 0x07, st.rest[1]
        if kind == 0 and not 0 <= st.para_shape_id < limits["para_shape"]:
            problems.append(f"DocInfo: STYLE {i} para shape {st.para_shape_id} out of range")
        if not 0 <= st.char_shape_id < limits["char_shape"]:
            problems.append(f"DocInfo: STYLE {i} char shape {st.char_shape_id} out of range")
        if nxt >= n:
            problems.append(f"DocInfo: STYLE {i} next style {nxt} out of range")


def _check_fields(section, problems: list[str]) -> None:
    """Field ends (control 4) never outnumber the field starts (control 3) before them
    (true for every Hancom-written file in the corpus)."""
    from .document import _FIELD_END, _FIELD_START

    depth = 0
    for r in (x for top in section.roots for x in top.walk()):
        if r.tag != Tag.PARA_TEXT:
            continue
        for seg in decode_para_text(r.payload):
            if seg.kind is Kind.TEXT:
                continue
            if seg.code == _FIELD_START:
                depth += 1
            elif seg.code == _FIELD_END:
                depth -= 1
                if depth < 0:
                    problems.append(f"{section.stream}: a field end has no field start")
                    return
