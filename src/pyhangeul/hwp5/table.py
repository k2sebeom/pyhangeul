"""Building new tables in HWP 5 documents.

Field values follow a Hancom-saved 1×1 table (hwp2hwpx ``table_numbering_bits``,
the same table as its HWPX twin) and rhwp's Hancom-verified table notes:

* CTRL_HEADER 'tbl ' — 46 bytes of common object attributes; treat-as-char,
  outer margins 141, a non-zero instance id
* TABLE — 24 bytes + 2 per extra row; inner margins 510/510/141/141, cells per
  row, border fill id (1-based), zone count 0
* cell LIST_HEADER — 47 bytes; one paragraph each
* the anchor paragraph's line seg is as tall as the table plus outer margins
  (true for all 15 table-only paragraphs in the corpus)
"""

from __future__ import annotations

import random
import struct

from .records import Record
from .structs import (
    CellListHeader,
    LineSeg,
    ParaHeader,
    TableRecord,
    parse_line_segs,
    serialize_line_segs,
)
from .tags import Tag, make_ctrl_id

CTRL_TABLE = make_ctrl_id("tbl ")
TABLE_ATTR = 0x082A2311  # treat as char, Hancom's default for a fresh table
TABLE_RECORD_ATTR = 6  # split by cell, repeat header (as Hancom writes)
OUT_MARGIN = 141
IN_MARGINS = (510, 510, 141, 141)  # left, right, top, bottom
CELL_LIST_ATTR = 0x20  # vertical alignment: center
# Solid 0.12 mm black lines on all four sides (Hancom's table border fill).
SOLID_BORDER_FILL = bytes.fromhex(
    "00000101000000000101000000000101000000000101000000000100000000000000000000000000"
)
TEXT_LINE = 1000  # one 10pt line, used for the default row height


def instance_id() -> int:
    return random.randint(0x10000000, 0x7FFFFFFF)


def ctrl_header(level: int, width: int, height: int, inst: int) -> Record:
    payload = struct.pack(
        "<IIiiIIi4HIIH",
        CTRL_TABLE,
        TABLE_ATTR,
        0,  # vertical offset
        0,  # horizontal offset
        width,
        height,
        0,  # z-order
        OUT_MARGIN,
        OUT_MARGIN,
        OUT_MARGIN,
        OUT_MARGIN,
        inst,
        0,  # page-split prevention
        0,  # description length
    )
    assert len(payload) == 46
    return Record(Tag.CTRL_HEADER, level, payload)


def table_record(level: int, rows: int, cols: int, border_fill: int) -> Record:
    payload = struct.pack("<IHHH4H", TABLE_RECORD_ATTR, rows, cols, 0, *IN_MARGINS)
    payload += struct.pack(f"<{rows}H", *([cols] * rows))
    payload += struct.pack("<HH", border_fill, 0)  # border fill id, zone count
    return Record(Tag.TABLE, level, payload)


def cell_list_header(
    level: int, row: int, col: int, width: int, height: int, border_fill: int
) -> Record:
    payload = struct.pack(
        "<iIHHHHII4HHI",
        1,  # paragraph count
        CELL_LIST_ATTR,
        col,
        row,
        1,  # col span
        1,  # row span
        width,
        height,
        *IN_MARGINS,
        border_fill,
        width,  # text width as Hancom writes it
    ) + bytes(9)
    assert len(payload) == 47
    return Record(Tag.LIST_HEADER, level, payload)


# LIST_HEADER attribute bit: the cell uses its own inner margins, not the table's.
CELL_OWN_MARGINS = 1 << 16


def cell_inner_width(table: Record, cell: Record) -> int:
    """Cell width minus its left/right inner margins (hwplib ``isApplyInnerMagin``)."""
    props = CellListHeader.parse(cell.payload)
    margins = props.margins
    if not props.list_attr & CELL_OWN_MARGINS:
        margins = TableRecord.parse(table.payload).margins
    return max(props.width - margins[0] - margins[1], 0)


def anchor_line_seg(
    template: LineSeg, vert_pos: int, height: int, margins: int = 2 * OUT_MARGIN
) -> LineSeg:
    """Line of a paragraph holding only an inline object: object height + top/bottom margins."""
    total = height + margins
    return LineSeg(
        0, vert_pos, total, total, round(total * 0.85), template.spacing,
        template.horz_pos, template.horz_size, template.flags & ~0b11,
    )  # fmt: skip


def set_line_seg(para: Record, seg: LineSeg) -> None:
    rec = para.child(Tag.PARA_LINE_SEG)
    rec.payload = serialize_line_segs([seg])
    h = ParaHeader.parse(para.payload)
    h.n_line_segs = 1
    para.payload = h.to_bytes()


def first_line_seg(para: Record) -> LineSeg | None:
    rec = para.child(Tag.PARA_LINE_SEG)
    segs = parse_line_segs(rec.payload) if rec else []
    return segs[0] if segs else None


def last_line_seg(para: Record) -> LineSeg | None:
    rec = para.child(Tag.PARA_LINE_SEG)
    segs = parse_line_segs(rec.payload) if rec else []
    return segs[-1] if segs else None
