"""``Preview/PrvText.txt`` of an HWPX package (UTF-8, no BOM); format in ``_preview``."""

from __future__ import annotations

from .._preview import CLOSE, CRLF, LIMIT, OPEN, finish
from .._xml import Element, children, localname
from .extract import _INLINE_TEXT

_PREVIEW_INLINE = {**_INLINE_TEXT, "tab": " ", "lineBreak": ""}


def _t(el: Element) -> str:
    out = [el.text or ""]
    for c in el:
        out.append(_PREVIEW_INLINE.get(localname(c.tag), ""))
        out.append(c.tail or "")
    return "".join(out)


def _sub_lists(el: Element):
    """Paragraph lists of a drawing object (text box …), groups included; not captions."""
    for c in el:
        name = localname(c.tag)
        if name == "subList":
            yield c
        elif name not in ("p", "tr", "tc", "caption", ""):
            yield from _sub_lists(c)


def _paragraphs(parent: Element, out: list, sep: str = CRLF) -> None:
    for i, p in enumerate(children(parent, "p")):
        if i and sep != CRLF:
            out.append(sep)
        _paragraph(p, out)
        if sep == CRLF:
            out.append(CRLF)


def _cell(sub: Element, out: list) -> None:
    out += [OPEN]
    _paragraphs(sub, out, " ")
    out += [CLOSE]


def _paragraph(p: Element, out: list) -> None:
    for run in children(p, "run"):
        for item in run:
            name = localname(item.tag)
            if name == "t":
                out.append(_t(item))
            elif name == "tbl":
                _table(item, out)
            elif name not in ("", "secPr", "ctrl"):  # ctrl: headers, footnotes …
                for sub in _sub_lists(item):
                    _cell(sub, out)


def _table(tbl: Element, out: list) -> None:
    first = True
    for tr in children(tbl, "tr"):
        for tc in children(tr, "tc"):
            addr = next((c for c in tc if localname(c.tag) == "cellAddr"), None)
            if not first and addr is not None and addr.get("colAddr", "0") == "0":
                out.append(CRLF)
            first = False
            _cell(next((c for c in tc if localname(c.tag) == "subList"), tc), out)


def preview_text(sections: list[Element], limit: int = LIMIT) -> str:
    out: list = []
    for root in sections:
        _paragraphs(root, out)
    return finish(out, limit)
