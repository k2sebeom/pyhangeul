"""Plain-text extraction from HWP 5 record trees."""

from __future__ import annotations

from collections.abc import Iterator

from .file import Hwp5File
from .records import Record
from .tags import Tag
from .text import decode_para_text, plain_text


def paragraph_lines(records: list[Record]) -> Iterator[str]:
    """Yield the text of every paragraph, depth-first.

    Paragraphs nested inside a control (table cells, text boxes, headers,
    footnotes, …) are yielded right after the paragraph that contains the
    control.
    """
    for r in records:
        if r.tag == Tag.PARA_HEADER:
            t = r.child(Tag.PARA_TEXT)
            yield plain_text(decode_para_text(t.payload)) if t else ""
            for c in r.children:
                if c.tag == Tag.CTRL_HEADER:
                    yield from paragraph_lines(_descendant_lists(c))
        elif r.children:
            yield from paragraph_lines(r.children)


def _descendant_lists(ctrl: Record) -> list[Record]:
    # Sub-paragraphs are siblings of LIST_HEADER (same level) under the control,
    # but some controls (e.g. shapes in a container) nest them deeper.
    return ctrl.children


def extract_text(f: Hwp5File) -> str:
    return "\n".join(line for sec in f.sections() for line in paragraph_lines(sec))
