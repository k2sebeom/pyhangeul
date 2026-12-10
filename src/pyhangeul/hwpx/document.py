"""High-level read model for HWPX documents (views over lxml elements)."""

from __future__ import annotations

from collections.abc import Iterator
from functools import cached_property
from pathlib import Path

from .. import _xml
from .._xml import Element, child, children, localname
from ..model import CharFormat, Underline, parse_color
from .extract import _t_text
from .package import HwpxPackage

_LANG = {
    "HANGUL": "hangul",
    "LATIN": "latin",
    "HANJA": "hanja",
    "JAPANESE": "japanese",
    "OTHER": "other",
    "SYMBOL": "symbol",
    "USER": "user",
}
_UNDERLINE = {u.value: u for u in Underline}


class Header:
    """Typed access to Contents/header.xml."""

    def __init__(self, root: Element):
        self.root = root
        self.fonts: dict[str, list[Element]] = {}
        self.char_props: dict[str, Element] = {}
        for el in root.iter():
            name = localname(el.tag)
            if name == "fontface":
                lang = _LANG.get(el.get("lang", ""), el.get("lang", "").lower())
                self.fonts[lang] = children(el, "font")
            elif name == "charPr":
                self.char_props[el.get("id", "")] = el

    def face(self, lang: str, idref: str | None) -> str | None:
        if idref is None:
            return None
        for f in self.fonts.get(lang, []):
            if f.get("id") == idref:
                return f.get("face")
        return None

    def char_format(self, idref: str | None) -> CharFormat:
        el = self.char_props.get(idref or "")
        if el is None:
            return CharFormat()
        font_ref = child(el, "fontRef")
        underline = child(el, "underline")
        strike = child(el, "strikeout")
        color = el.get("textColor", "#000000")
        return CharFormat(
            font=self.face("hangul", font_ref.get("hangul") if font_ref is not None else None),
            size=int(el.get("height", "1000")),
            bold=child(el, "bold") is not None,
            italic=child(el, "italic") is not None,
            underline=_UNDERLINE.get(
                underline.get("type", "NONE") if underline is not None else "NONE",
                Underline.NONE,
            ),
            strike=strike is not None and strike.get("shape", "NONE") != "NONE",
            superscript=child(el, "supscript") is not None,
            subscript=child(el, "subscript") is not None,
            color=parse_color(color) if color.startswith("#") else "#000000",
        )


class HwpxDocument:
    format = "hwpx"

    def __init__(self, pkg: HwpxPackage):
        self.pkg = pkg

    @classmethod
    def open(cls, path: str | Path) -> HwpxDocument:
        return cls(HwpxPackage.open(path))

    @cached_property
    def header(self) -> Header:
        name = self.pkg.header_name
        if not self.pkg.exists(name):
            return Header(_xml.fromstring(b"<head/>"))
        return Header(self.pkg.xml(name))

    @cached_property
    def sections(self) -> list[HwpxSection]:
        return [HwpxSection(self, n, self.pkg.xml(n)) for n in self.pkg.section_names]

    @property
    def paragraphs(self) -> list[HwpxParagraph]:
        return [p for s in self.sections for p in s.paragraphs]

    def iter_paragraphs(self, *, nested: bool = True) -> Iterator[HwpxParagraph]:
        for p in self.paragraphs:
            yield p
            if nested:
                yield from p.iter_nested()

    @property
    def tables(self) -> list[HwpxTable]:
        return [t for p in self.paragraphs for t in p.tables]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.iter_paragraphs())

    def to_bytes(self) -> bytes:
        return self.pkg.to_bytes()

    def save(self, path: str | Path) -> None:
        Path(path).write_bytes(self.to_bytes())


class HwpxSection:
    def __init__(self, doc: HwpxDocument, part: str, root: Element):
        self.doc, self.part, self.root = doc, part, root

    @property
    def paragraphs(self) -> list[HwpxParagraph]:
        return [HwpxParagraph(self.doc, p) for p in children(self.root, "p")]


class HwpxRun:
    def __init__(self, para: HwpxParagraph, el: Element):
        self.paragraph, self.element = para, el

    @property
    def char_pr_id(self) -> str | None:
        return self.element.get("charPrIDRef")

    @property
    def text(self) -> str:
        return "".join(_t_text(t) for t in children(self.element, "t"))

    @property
    def char_format(self) -> CharFormat:
        return self.paragraph.doc.header.char_format(self.char_pr_id)

    def __repr__(self) -> str:
        return f"<Run {self.text!r} charPr={self.char_pr_id}>"


class HwpxParagraph:
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    @property
    def runs(self) -> list[HwpxRun]:
        return [HwpxRun(self, r) for r in children(self.element, "run")]

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)

    def _objects(self) -> Iterator[Element]:
        for r in children(self.element, "run"):
            for item in r:
                if localname(item.tag) not in ("t", ""):
                    yield item

    @property
    def tables(self) -> list[HwpxTable]:
        return [HwpxTable(self.doc, o) for o in self._objects() if localname(o.tag) == "tbl"]

    def iter_nested(self) -> Iterator[HwpxParagraph]:
        for o in self._objects():
            yield from _nested_paragraphs(self.doc, o)


def _is_memo(el: Element) -> bool:
    return localname(el.tag) == "fieldBegin" and el.get("type") == "MEMO"

    def __repr__(self) -> str:
        return f"<Paragraph {self.text[:30]!r}>"


def _nested_paragraphs(doc: HwpxDocument, el: Element) -> Iterator[HwpxParagraph]:
    for c in el:
        if localname(c.tag) == "p":
            p = HwpxParagraph(doc, c)
            yield p
            yield from p.iter_nested()
        elif _is_memo(c):  # memo bodies are annotations, not body text (as in HWP 5)
            continue
        else:
            yield from _nested_paragraphs(doc, c)


class HwpxCell:
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el
        addr, span = child(el, "cellAddr"), child(el, "cellSpan")
        self.row = int(addr.get("rowAddr", 0)) if addr is not None else 0
        self.col = int(addr.get("colAddr", 0)) if addr is not None else 0
        self.row_span = int(span.get("rowSpan", 1)) if span is not None else 1
        self.col_span = int(span.get("colSpan", 1)) if span is not None else 1

    @property
    def paragraphs(self) -> list[HwpxParagraph]:
        sub = child(self.element, "subList")
        if sub is None:  # not Hancom-conformant, but seen in third-party files
            sub = self.element
        return [HwpxParagraph(self.doc, p) for p in children(sub, "p")]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs)


class HwpxTable:
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    @property
    def rows(self) -> int:
        return int(self.element.get("rowCnt", 0))

    @property
    def cols(self) -> int:
        return int(self.element.get("colCnt", 0))

    @cached_property
    def cells(self) -> list[HwpxCell]:
        return [
            HwpxCell(self.doc, tc)
            for tr in children(self.element, "tr")
            for tc in children(tr, "tc")
        ]

    def cell(self, row: int, col: int) -> HwpxCell:
        for c in self.cells:
            if c.row <= row < c.row + c.row_span and c.col <= col < c.col + c.col_span:
                return c
        raise IndexError(f"no cell at ({row}, {col})")


__all__ = ["HwpxDocument", "_xml"]
