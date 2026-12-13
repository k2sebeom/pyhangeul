"""``PrvText`` stream of an HWP 5 file (UTF-16LE, no BOM); format in ``_preview``."""

from __future__ import annotations

import struct

from .._preview import CLOSE, CRLF, LIMIT, OPEN, finish
from .edit import read_tokens
from .records import Record
from .structs import CellListHeader
from .tags import Tag, make_ctrl_id
from .text import LINE_BREAK, PARA_BREAK, TAB

_TABLE = make_ctrl_id("tbl ")
_GSO = make_ctrl_id("gso ")
_SPACES = {TAB: " ", 24: "-", 30: " ", 31: " "}


def _paragraphs(records: list[Record], out: list, sep: str = CRLF) -> None:
    for i, p in enumerate(r for r in records if r.tag == Tag.PARA_HEADER):
        if i and sep != CRLF:
            out.append(sep)
        _paragraph(p, out)
        if sep == CRLF:
            out.append(CRLF)


def _sub_list(records: list[Record], header: Record) -> list[Record]:
    """The paragraphs right after a LIST_HEADER among its siblings."""
    i = next(k for k, r in enumerate(records) if r is header) + 1
    out = []
    while i < len(records) and records[i].tag == Tag.PARA_HEADER:
        out.append(records[i])
        i += 1
    return out


def _cell(paras: list[Record], out: list) -> None:
    out += [OPEN]
    _paragraphs(paras, out, " ")
    out += [CLOSE]


def _paragraph(p: Record, out: list) -> None:
    for t in read_tokens(p):
        if t.is_text:
            out.append(t.text)
        elif t.code in (LINE_BREAK, PARA_BREAK):
            continue
        elif t.code in _SPACES:
            out.append(_SPACES[t.code])
        elif t.ctrl is not None:
            kind = struct.unpack_from("<I", t.ctrl.payload)[0] if len(t.ctrl.payload) >= 4 else 0
            if kind == _TABLE:
                _table(t.ctrl, out)
            elif kind == _GSO:  # a LIST_HEADER right under the control is its caption
                for r in t.ctrl.children:
                    if r.tag != Tag.LIST_HEADER:
                        _drawing(r, out)


def _table(ctrl: Record, out: list) -> None:
    seen_table = False  # a caption's LIST_HEADER comes before the TABLE record
    first = True
    for r in ctrl.children:
        if r.tag == Tag.TABLE:
            seen_table = True
        elif r.tag == Tag.LIST_HEADER and seen_table:
            if not first and CellListHeader.parse(r.payload).col == 0:
                out.append(CRLF)
            first = False
            _cell(_sub_list(ctrl.children, r), out)


def _drawing(rec: Record, out: list) -> None:
    """Text boxes of a drawing object's shape components, groups included."""
    for r in rec.children:
        if r.tag == Tag.LIST_HEADER:
            _cell(_sub_list(rec.children, r), out)
        elif r.tag != Tag.PARA_HEADER and r.children:
            _drawing(r, out)


def preview_text(sections: list[list[Record]], limit: int = LIMIT) -> str:
    out: list = []
    for roots in sections:
        _paragraphs(roots, out)
    return finish(out, limit)
