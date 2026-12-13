"""Building headers and footers (머리말/꼬리말) in HWP 5 documents.

Field values follow the Hancom-saved corpus (hwp2hwpx ``header_footer``, hwplib
``머리글꼬리글.hwp``, pyhwp ``headerfooter.hwp``, hwp.js ``basicsReport.hwp``):

* extended control character 16 with data ``ctrl id + 8 zero bytes``, placed in the
  section's first paragraph after the section/column definitions
* CTRL_HEADER 'head' / 'foot' — ctrl id, page type (0 both, 1 even, 2 odd) and,
  from 5.0.3.x on, a creation number (12 bytes; older files write 8)
* LIST_HEADER — paragraph count, list attributes (vertical alignment: header top,
  footer bottom = 0x40), text width = body width, text height = the page's
  header/footer margin, 18 zero bytes (34 bytes; 5.0.1.x writes 26)
* the paragraphs sit at the LIST_HEADER's level, in the "머리말" style, with a line
  cache starting at vpos 0 and as wide as the text
"""

from __future__ import annotations

import struct

from ..model import PAGE_TYPE_CODES, PageType
from .fileheader import Version
from .records import Record
from .structs import LineSeg
from .tags import Tag, make_ctrl_id

CTRL_HEAD = make_ctrl_id("head")
CTRL_FOOT = make_ctrl_id("foot")
CODE = 16  # control character of headers and footers
VALIGN_BOTTOM = 0x40  # list attribute bits 5–6 = 2
HEADER_STYLE_NAMES = ("머리말", "Header")
_PAGE_FROM_CODE = {v: k for k, v in PAGE_TYPE_CODES.items()}


def ctrl_header(level: int, footer: bool, page: PageType, index: int, version: Version) -> Record:
    payload = struct.pack("<II", CTRL_FOOT if footer else CTRL_HEAD, PAGE_TYPE_CODES[page])
    if version >= Version(5, 0, 3, 0):
        payload += struct.pack("<i", index)
    return Record(Tag.CTRL_HEADER, level, payload)


def list_header(level: int, footer: bool, width: int, height: int, version: Version) -> Record:
    attr = VALIGN_BOTTOM if footer else 0
    payload = struct.pack("<iIII", 1, attr, width, height)
    payload += bytes(18 if version >= Version(5, 0, 2, 0) else 10)
    return Record(Tag.LIST_HEADER, level, payload)


def page_type(ctrl: Record) -> PageType:
    code = struct.unpack_from("<I", ctrl.payload, 4)[0] & 3 if len(ctrl.payload) >= 8 else 0
    return _PAGE_FROM_CODE.get(code, PageType.BOTH)


def set_page_type(ctrl: Record, page: PageType) -> None:
    attr = struct.unpack_from("<I", ctrl.payload, 4)[0]
    attr = (attr & ~3) | PAGE_TYPE_CODES[page]
    ctrl.payload = ctrl.payload[:4] + struct.pack("<I", attr) + ctrl.payload[8:]


def create_index(ctrl: Record) -> int:
    return struct.unpack_from("<i", ctrl.payload, 8)[0] if len(ctrl.payload) >= 12 else 0


def line_spacing(para_shape: bytes) -> tuple[int, int]:
    """(kind, value) of a PARA_SHAPE's line spacing; kind 0 is a percentage."""
    if len(para_shape) >= 54:  # 5.0.2.5+: attr3 bits 0–4 and a 32-bit value
        return struct.unpack_from("<I", para_shape, 46)[0] & 0x1F, struct.unpack_from(
            "<I", para_shape, 50
        )[0]
    if len(para_shape) >= 28:
        return struct.unpack_from("<I", para_shape)[0] & 3, struct.unpack_from(
            "<i", para_shape, 24
        )[0]
    return 0, 160


def line_seg(size: int, width: int, spacing: tuple[int, int]) -> LineSeg:
    """One cached line of ``size``-high text, Hancom's proportions (baseline 85 %)."""
    kind, value = spacing
    gap = round(size * (value - 100) / 100) if kind == 0 else round(size * 0.6)
    return LineSeg(0, 0, size, size, round(size * 0.85), max(gap, 0), 0, width, 0x60000)
