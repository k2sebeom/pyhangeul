"""High-level model for HWPX documents: views over lxml elements, with editing."""

from __future__ import annotations

import copy
import posixpath
import random
from collections.abc import Iterator
from functools import cached_property
from pathlib import Path

from lxml import etree

from .. import _xml
from .. import image as img
from .._xml import Element, child, children, localname
from ..errors import UnsupportedFileError
from ..model import CharFormat, Underline, parse_color
from . import picture as hwpx_picture
from . import table as hwpx_table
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
_LANG_ATTRS = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")
_UNDERLINE = {u.value: u for u in Underline}
# OWPML CharShapeType child order.
_CHARPR_ORDER = (
    "fontRef", "ratio", "spacing", "relSz", "offset", "italic", "bold", "underline",
    "strikeout", "outline", "shadow", "emboss", "engrave", "supscript", "subscript",
)  # fmt: skip


def _ns(el: Element) -> str:
    return el.tag[1:].split("}")[0] if el.tag.startswith("{") else ""


def _make(parent: Element, name: str, **attrs) -> Element:
    """A new element in ``parent``'s namespace (not yet attached)."""
    ns = _ns(parent)
    el = etree.Element(f"{{{ns}}}{name}" if ns else name, nsmap=None)
    for k, v in attrs.items():
        el.set(k, v)
    return el


class Header:
    """Typed access to Contents/header.xml, with interning of new charPr / fonts."""

    def __init__(self, root: Element):
        self.root = root
        self.dirty = False
        self.fontfaces: dict[str, Element] = {}
        self.char_properties: Element | None = None
        for el in root.iter():
            name = localname(el.tag)
            if name == "fontface":
                self.fontfaces[_LANG.get(el.get("lang", ""), el.get("lang", "").lower())] = el
            elif name == "charProperties":
                self.char_properties = el

    @property
    def char_props(self) -> list[Element]:
        return children(self.char_properties, "charPr") if self.char_properties is not None else []

    def _char_pr(self, idref: str | None) -> Element | None:
        for el in self.char_props:
            if el.get("id") == idref:
                return el
        return None

    def intern_border_fill(self, template: str) -> str:
        """id (1-based) of an identical borderFill, appending one when none exists."""
        fills = next((e for e in self.root.iter() if localname(e.tag) == "borderFills"), None)
        if fills is None:
            raise UnsupportedFileError("header has no borderFills list")
        items = children(fills, "borderFill")
        new = _xml.fromstring(template.format(hh=_ns(fills)).encode())
        key = _canon(new)
        for b in items:
            if _canon(b) == key:
                return b.get("id")
        new.set("id", str(len(items) + 1))
        (items[-1].addnext(new) if items else fills.append(new))
        fills.set("itemCnt", str(len(items) + 1))
        self.dirty = True
        return new.get("id")

    def style_char_pr(self, style_id: str | None) -> str | None:
        for el in self.root.iter():
            if localname(el.tag) == "style" and el.get("id") == style_id:
                return el.get("charPrIDRef")
        return None

    def face(self, lang: str, idref: str | None) -> str | None:
        ff = self.fontfaces.get(lang)
        if ff is None or idref is None:
            return None
        for f in children(ff, "font"):
            if f.get("id") == idref:
                return f.get("face")
        return None

    def char_format(self, idref: str | None) -> CharFormat:
        el = self._char_pr(idref)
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

    # -- interning ------------------------------------------------------------

    def font_id(self, lang: str, name: str) -> str:
        ff = self.fontfaces.get(lang)
        if ff is None:
            raise ValueError(f"header has no fontface for {lang}")
        fonts = children(ff, "font")
        for f in fonts:
            if f.get("face") == name:
                return f.get("id")
        new = _make(ff, "font", id=str(len(fonts)), face=name, type="TTF", isEmbedded="0")
        (fonts[-1].addnext(new) if fonts else ff.append(new))
        ff.set("fontCnt", str(len(fonts) + 1))
        self.dirty = True
        return new.get("id")

    def intern_char_pr(self, el: Element) -> str:
        key = _canon(el)
        props = self.char_props
        for p in props:
            if _canon(p) == key:
                return p.get("id")
        el.set("id", str(len(props)))  # Hancom resolves IDRefs by position
        props[-1].addnext(el)
        self.char_properties.set("itemCnt", str(len(props) + 1))
        self.dirty = True
        return el.get("id")

    def derive_char_pr(self, base_id: str | None, **changes) -> str:
        base = self._char_pr(base_id)
        if base is None:
            if not self.char_props:
                raise UnsupportedFileError("document has no charPr list to derive formats from")
            base = self.char_props[0]
        el = copy.deepcopy(base)
        for key, value in changes.items():
            if key == "font":
                ref = child(el, "fontRef")
                if ref is None:
                    ref = _make(el, "fontRef")
                    el.insert(0, ref)
                for lang in _LANG_ATTRS:
                    if lang in self.fontfaces:
                        ref.set(lang, self.font_id(lang, value))
            elif key == "size":
                el.set("height", str(int(value)))
            elif key == "color":
                el.set("textColor", parse_color(value))
            elif key in ("bold", "italic", "superscript", "subscript"):
                name = {"superscript": "supscript"}.get(key, key)
                _set_flag(el, name, bool(value))
                if value and key in ("superscript", "subscript"):
                    _set_flag(el, "subscript" if key == "superscript" else "supscript", False)
            elif key == "underline":
                u = value if isinstance(value, Underline) else Underline(value)
                ul = child(el, "underline")
                if ul is None:
                    ul = _make(el, "underline", type="NONE", shape="SOLID", color="#000000")
                    _insert_ordered(el, ul)
                ul.set("type", u.value)
            elif key == "strike":
                st = child(el, "strikeout")
                if st is None:
                    st = _make(el, "strikeout", shape="NONE", color="#000000")
                    _insert_ordered(el, st)
                st.set("shape", "SOLID" if value else "NONE")
            else:
                raise TypeError(f"unknown character format field {key!r}")
        return self.intern_char_pr(el)


def _canon(el: Element) -> bytes:
    c = copy.deepcopy(el)
    c.attrib.pop("id", None)
    return etree.tostring(c, method="c14n")


def _insert_ordered(parent: Element, el: Element) -> None:
    rank = _CHARPR_ORDER.index(localname(el.tag))
    for i, c in enumerate(parent):
        name = localname(c.tag)
        if name in _CHARPR_ORDER and _CHARPR_ORDER.index(name) > rank:
            parent.insert(i, el)
            return
    parent.append(el)


def _set_flag(el: Element, name: str, on: bool) -> None:
    cur = child(el, name)
    if on and cur is None:
        _insert_ordered(el, _make(el, name))
    elif not on and cur is not None:
        el.remove(cur)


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

    # -- editing --------------------------------------------------------------

    def add_paragraph(self, text: str = "", **fmt) -> HwpxParagraph:
        return self.sections[-1].add_paragraph(text, **fmt)

    def add_table(self, rows: int, cols: int, **kw) -> HwpxTable:
        """Append a table (rows × cols, as wide as the column) at the end of the document."""
        return self.sections[-1].add_table(rows, cols, **kw)

    def add_picture(self, image, **kw) -> HwpxPicture:
        """Append a paragraph holding an inline picture (path or bytes of PNG/JPEG/GIF/BMP)."""
        return self.sections[-1].add_picture(image, **kw)

    @property
    def pictures(self) -> list[HwpxPicture]:
        return [x for p in self.iter_paragraphs() for x in p.pictures]

    def _embed(self, data: bytes) -> tuple[str, img.ImageInfo]:
        info = img.probe(data)
        taken = set(self.pkg.manifest) | {
            posixpath.splitext(posixpath.basename(n))[0] for n in self.pkg.names()
        }
        n = 1
        while f"image{n}" in taken:
            n += 1
        ref, href = f"image{n}", f"BinData/image{n}.{info.ext}"
        self.pkg.set_part(href, data, compress=not info.compressed)
        self.pkg.add_manifest_item(ref, href, info.media_type)
        return ref, info

    def _bin_bytes(self, ref: str) -> tuple[str, bytes] | None:
        item = self.pkg.manifest.get(ref)
        if item is None or not self.pkg.exists(item.href):
            return None
        return posixpath.splitext(item.href)[1].lstrip("."), self.pkg.read(item.href)

    def replace(self, old: str, new: str) -> int:
        if not old:
            raise ValueError("old must not be empty")
        return sum(p.replace(old, new) for p in list(self.iter_paragraphs()))

    def _section_of(self, el: Element) -> HwpxSection | None:
        root = el.getroottree().getroot()
        return next((s for s in self.sections if s.root is root), None)

    # -- saving ---------------------------------------------------------------

    def validate(self) -> list[str]:
        from .validate import check_document

        return check_document(self)

    def to_bytes(self, *, validate: bool = True) -> bytes:
        if "sections" in self.__dict__:
            for s in self.sections:
                if s.dirty:
                    self.pkg.set_part(s.part, _xml.tostring(s.root))
                    s.dirty = False
        if "header" in self.__dict__ and self.header.dirty:
            self.pkg.set_part(self.pkg.header_name, _xml.tostring(self.header.root))
            self.header.dirty = False
        if validate:
            problems = self.validate()
            if problems:
                from ..errors import ValidationError

                raise ValidationError(problems)
        return self.pkg.to_bytes()

    def save(self, path: str | Path, *, validate: bool = True) -> None:
        Path(path).write_bytes(self.to_bytes(validate=validate))


class HwpxSection:
    def __init__(self, doc: HwpxDocument, part: str, root: Element):
        self.doc, self.part, self.root = doc, part, root
        self.dirty = False

    @property
    def paragraphs(self) -> list[HwpxParagraph]:
        return [HwpxParagraph(self.doc, p) for p in children(self.root, "p")]

    def add_paragraph(self, text: str = "", **fmt) -> HwpxParagraph:
        return self.paragraphs[-1].insert_paragraph_after(text, **fmt)

    def add_table(self, rows: int, cols: int, **kw) -> HwpxTable:
        return self.paragraphs[-1].insert_table_after(rows, cols, **kw)

    def add_picture(self, image, **kw) -> HwpxPicture:
        return self.paragraphs[-1].insert_paragraph_after().add_picture(image, **kw)

    @property
    def text_width(self) -> int:
        """Body width of the section's page (paper width minus left/right margins)."""
        for el in self.root.iter():
            if localname(el.tag) == "pagePr":
                m = child(el, "margin")
                w = int(el.get("width", "59528"))
                if el.get("landscape") == "NARROWLY":
                    w = int(el.get("height", "84188"))
                if m is not None:
                    w -= int(m.get("left", "0")) + int(m.get("right", "0"))
                    w -= int(m.get("gutter", "0"))
                return w
        return 42520


def _make_t(run: Element, text: str) -> Element:
    """<hp:t> with mixed content: tabs and line breaks become child elements."""
    t = _make(run, "t")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    last: Element | None = None
    buf: list[str] = []

    def flush() -> None:
        s = "".join(buf)
        buf.clear()
        if not s:
            return
        if last is None:
            t.text = (t.text or "") + s
        else:
            last.tail = (last.tail or "") + s

    for ch in text:
        if ch in "\t\n":
            flush()
            el = (
                _make(run, "tab", width="4000", leader="0", type="1")
                if ch == "\t"
                else _make(run, "lineBreak")
            )
            t.append(el)
            last = el
        elif ord(ch) >= 32:
            buf.append(ch)
    flush()
    return t


class HwpxRun:
    def __init__(self, para: HwpxParagraph, el: Element):
        self.paragraph, self.element = para, el

    @property
    def char_pr_id(self) -> str | None:
        return self.element.get("charPrIDRef")

    @property
    def text(self) -> str:
        return "".join(_t_text(t) for t in children(self.element, "t"))

    @text.setter
    def text(self, value: str) -> None:
        for t in children(self.element, "t"):
            self.element.remove(t)
        if value:
            self.element.append(_make_t(self.element, value))
        self.paragraph._touched()

    @property
    def char_format(self) -> CharFormat:
        return self.paragraph.doc.header.char_format(self.char_pr_id)

    def set_format(self, **changes) -> None:
        new = self.paragraph.doc.header.derive_char_pr(self.char_pr_id, **changes)
        self.element.set("charPrIDRef", new)
        self.paragraph._touched()

    def __repr__(self) -> str:
        return f"<Run {self.text!r} charPr={self.char_pr_id}>"


def _add_run_props(cls):
    for name in (
        "bold",
        "italic",
        "underline",
        "strike",
        "superscript",
        "subscript",
        "size",
        "color",
        "font",
    ):

        def getter(self, _n=name):
            return getattr(self.char_format, _n)

        def setter(self, value, _n=name):
            self.set_format(**{_n: value})

        setattr(cls, name, property(getter, setter))
    return cls


_add_run_props(HwpxRun)


class HwpxParagraph:
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    def __eq__(self, other) -> bool:
        return isinstance(other, HwpxParagraph) and other.element is self.element

    def __hash__(self) -> int:
        return hash(self.element)

    @property
    def runs(self) -> list[HwpxRun]:
        return [HwpxRun(self, r) for r in children(self.element, "run")]

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)

    @text.setter
    def text(self, value: str) -> None:
        """Replace the text. Objects in the runs (section definition, tables, pictures,
        controls …) are kept; the text goes into the first run that held text."""
        runs = children(self.element, "run")
        if not runs:
            runs = [self._new_run(self._base_char_pr())]
        target = next((r for r in runs if child(r, "t") is not None), runs[-1])
        for r in runs:
            for t in children(r, "t"):
                r.remove(t)
            if r is not target and len(r) == 0 and len(runs) > 1:
                self.element.remove(r)
        if value:
            target.append(_make_t(target, value))
        self._touched()

    def add_run(self, text: str, **fmt) -> HwpxRun:
        base = self._base_char_pr()
        cs = self.doc.header.derive_char_pr(base, **fmt) if fmt else base
        run = self._new_run(cs)
        if text:
            run.append(_make_t(run, text))
        self._touched()
        return HwpxRun(self, run)

    def _base_char_pr(self) -> str:
        runs = children(self.element, "run")
        with_text = next((r for r in runs if child(r, "t") is not None), None)
        src = with_text if with_text is not None else (runs[-1] if runs else None)
        return src.get("charPrIDRef", "0") if src is not None else "0"

    def _new_run(self, char_pr: str) -> Element:
        run = _make(self.element, "run", charPrIDRef=char_pr)
        runs = children(self.element, "run")
        if runs:
            runs[-1].addnext(run)
        else:
            self.element.insert(0, run)
        return run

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

    def replace(self, old: str, new: str) -> int:
        count = 0
        own_ts = [t for r in children(self.element, "run") for t in children(r, "t")]
        for t in own_ts:
            here = 0
            for n in [t, *t]:
                attr = "text" if n is t else "tail"
                s = getattr(n, attr)
                if s and old in s:
                    here += s.count(old)
                    setattr(n, attr, s.replace(old, new))
            if here and ("\n" in new or "\t" in new):
                run = t.getparent()
                run.replace(t, _make_t(run, _t_text(t)))
            count += here
        if count:
            self._touched()
        return count

    # -- structure ------------------------------------------------------------

    def insert_paragraph_after(self, text: str = "", **fmt) -> HwpxParagraph:
        el = _make(self.element, "p", id="0")  # Hancom's attribute order: id first
        for k in ("paraPrIDRef", "styleIDRef"):
            if self.element.get(k) is not None:
                el.set(k, self.element.get(k))
        for k in ("pageBreak", "columnBreak", "merged"):
            el.set(k, "0")
        self.element.addnext(el)
        p = HwpxParagraph(self.doc, el)
        # New text uses the style's character shape (as in the HWP 5 backend).
        base = self.doc.header.style_char_pr(el.get("styleIDRef")) or self._base_char_pr()
        cs = self.doc.header.derive_char_pr(base, **fmt) if fmt else base
        run = p._new_run(cs)
        if text:
            run.append(_make_t(run, text))
        p._touched()
        return p

    def insert_table_after(
        self,
        rows: int,
        cols: int,
        *,
        width: int | None = None,
        row_height: int | None = None,
    ) -> HwpxTable:
        """Insert a new paragraph holding a rows × cols table after this one (see HWP 5)."""
        if rows < 1 or cols < 1:
            raise ValueError("a table needs at least one row and one column")
        header = self.doc.header
        bf = header.intern_border_fill(hwpx_table.SOLID_BORDER_FILL)
        anchor = self.insert_paragraph_after()
        run = children(anchor.element, "run")[0]
        sec = self.doc._section_of(self.element)
        width = width or (sec.text_width if sec else 42520) - 2 * hwpx_table.OUT_MARGIN
        if width < cols:
            raise ValueError(f"a {width}-unit wide table cannot hold {cols} columns")
        rh = row_height or 1000 + 141 + 141
        widths = [width // cols] * cols
        widths[-1] += width - sum(widths)
        el = hwpx_table.build_table(
            _ns(anchor.element),
            rows=rows,
            cols=cols,
            widths=widths,
            row_height=rh,
            border_fill=bf,
            para_pr=anchor.element.get("paraPrIDRef", "0"),
            style=anchor.element.get("styleIDRef", "0"),
            char_pr=run.get("charPrIDRef", "0"),
            inst=random.randint(0x10000000, 0x7FFFFFFF),
        )
        for t in children(run, "t"):
            run.remove(t)
        run.append(el)
        run.append(_make(run, "t"))  # Hancom writes <hp:tbl>…</hp:tbl><hp:t/>
        if children(anchor.element.getparent(), "p")[-1] is anchor.element:
            anchor.insert_paragraph_after()
        anchor._touched()
        return HwpxTable(self.doc, el)

    @property
    def pictures(self) -> list[HwpxPicture]:
        return [HwpxPicture(self.doc, o) for o in self._objects() if localname(o.tag) == "pic"]

    def add_picture(
        self, image: bytes | str | Path, *, width: int | None = None, height: int | None = None
    ) -> HwpxPicture:
        """Append an inline picture at the end of this paragraph (see the HWP 5 version)."""
        ref, info = self.doc._embed(img.load(image))
        sec = self.doc._section_of(self.element)
        w, h = img.fit_size(info, width, height, sec.text_width if sec else 42520)
        run = self._new_run(self._base_char_pr())
        el = hwpx_picture.build_pic(
            _ns(self.element),
            bin_ref=ref,
            width=w,
            height=h,
            dim=info.size,
            inst=random.randint(0x10000000, 0x7FFFFFFF),
            pic_id=random.randint(0x10000000, 0x7FFFFFFF),
        )
        run.append(el)
        run.append(_make(run, "t"))  # Hancom writes <hp:pic>…</hp:pic><hp:t/>
        self._touched()
        return HwpxPicture(self.doc, el)

    def delete(self) -> None:
        parent = self.element.getparent()
        if any(localname(e.tag) == "secPr" for e in self.element.iter()):
            raise ValueError("cannot delete the paragraph holding the section definition")
        if len(children(parent, "p")) <= 1:
            raise ValueError("a paragraph list must keep at least one paragraph")
        self._touched()
        parent.remove(self.element)

    def _touched(self) -> None:
        """Text changed: drop the stale layout cache and mark the section dirty."""
        for ls in children(self.element, "linesegarray"):
            self.element.remove(ls)
        sec = self.doc._section_of(self.element)
        if sec is not None:
            sec.dirty = True

    def __repr__(self) -> str:
        return f"<Paragraph {self.text[:30]!r}>"


def _is_memo(el: Element) -> bool:
    return localname(el.tag) == "fieldBegin" and el.get("type") == "MEMO"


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

    @text.setter
    def text(self, value: str) -> None:
        lines = value.replace("\r\n", "\n").split("\n")
        paras = self.paragraphs
        for p in paras[1:]:
            p.delete()
        first = paras[0]
        first.text = lines[0]
        last = first
        for line in lines[1:]:
            last = last.insert_paragraph_after(line)


class HwpxTable:
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    @property
    def rows(self) -> int:
        return int(self.element.get("rowCnt", 0))

    @property
    def cols(self) -> int:
        return int(self.element.get("colCnt", 0))

    @property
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


class HwpxPicture:
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    def _size(self, attr: str) -> int:
        sz = child(self.element, "sz")
        return int(sz.get(attr, "0")) if sz is not None else 0

    @property
    def width(self) -> int:
        return self._size("width")

    @property
    def height(self) -> int:
        return self._size("height")

    @property
    def bin_ref(self) -> str | None:
        im = next((e for e in self.element if localname(e.tag) == "img"), None)
        return im.get("binaryItemIDRef") if im is not None else None

    @property
    def ext(self) -> str | None:
        found = self.doc._bin_bytes(self.bin_ref or "")
        return found[0] if found else None

    @property
    def data(self) -> bytes | None:
        found = self.doc._bin_bytes(self.bin_ref or "")
        return found[1] if found else None

    def __repr__(self) -> str:
        return f"<Picture {self.width}x{self.height} bin={self.bin_ref}>"
