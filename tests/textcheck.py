"""Is everything a document holds in its Markdown? (#49)

``source_paragraphs`` reads the text of every paragraph straight from the file, without
pyhangeul's model: HWPX ``<hp:t>`` elements with lxml, HWP 5 ``PARA_TEXT`` records with
olefile and a small record reader written from the HWP 5.0 specification. ``missing``
compares them with a Markdown rendering, so a paragraph pyhangeul does not read (or the
renderer leaves out) shows up, whatever the model says.

Left out on purpose, as in the Markdown: headers, footers and master pages (바탕쪽, on
every page), hidden comments (숨은 설명) and memos (annotations, not body text).
"""

from __future__ import annotations

import collections
import io
import re
import struct
import zipfile
import zlib
from dataclasses import dataclass

import lxml.html
import olefile
from lxml import etree

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"


# where a 글자 겹치기 sits (HWP 5 code 23 is also 덧말): the Markdown writes it as a
# character (㉑ …) or nothing, so it matches up to a few characters there (#84)
OBJECT = "\ufffc"


@dataclass(frozen=True)
class SourceParagraph:
    text: str
    top: bool  # a paragraph of a section body (not in a cell, text box, note, caption …)


class Unreadable(Exception):
    """Encrypted or distribution (배포용) documents: no plain records to read."""


# -- HWPX ---------------------------------------------------------------------------------

_HWPX_SKIP = {"header", "footer", "hiddenComment", "memogroup"}  # whole subtrees left out


def _hwpx_paragraphs(data: bytes) -> list[SourceParagraph]:
    z = zipfile.ZipFile(io.BytesIO(data))
    names = sorted(
        (n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)),
        key=lambda n: int(re.search(r"\d+", n).group()),
    )
    out: list[SourceParagraph] = []
    for name in names:
        root = etree.fromstring(z.read(name))
        _hwpx_walk(root, out, depth=0)
    return out


def _local(tag) -> str:
    return tag.split("}")[-1] if isinstance(tag, str) else ""


def _hwpx_walk(el, out: list[SourceParagraph], depth: int) -> None:
    for c in el:
        name = _local(c.tag)
        if name in _HWPX_SKIP or (name == "fieldBegin" and c.get("type") == "MEMO"):
            continue
        if name == "p":
            _hwpx_paragraph(c, out, depth)
        else:
            _hwpx_walk(c, out, depth)


def _hwpx_paragraph(p, out: list[SourceParagraph], depth: int) -> None:
    parts: list[str] = []
    nested = []
    for run in p:
        if _local(run.tag) != "run":
            continue
        for e in run:
            name = _local(e.tag)
            if name == "t":
                parts.append(_t_text(e))
            elif name == "compose":
                parts.append(OBJECT)
            else:
                nested.append(e)
    out.append(SourceParagraph("".join(parts), depth == 0))
    for e in nested:
        _hwpx_walk(e, out, depth + 1)


def _t_text(t) -> str:
    parts = [t.text or ""]
    for c in t:
        name = _local(c.tag)
        if name == "tab":
            parts.append("\t")
        elif name == "lineBreak":
            parts.append("\n")
        elif name in ("nbSpace", "fwSpace"):
            parts.append(" ")
        elif name in ("hypen", "hyphen"):  # Hancom's spelling, the schema's
            parts.append("\u00ad")
        parts.append(c.tail or "")
    return "".join(parts)


# -- HWP 5 --------------------------------------------------------------------------------

_BEGIN = 0x10
_PARA_HEADER, _PARA_TEXT, _CTRL_HEADER = _BEGIN + 50, _BEGIN + 51, _BEGIN + 55
# controls whose paragraphs are left out: header, footer, hidden comment, and the section
# definition (its paragraphs are master pages, 바탕쪽, drawn on every page like a header)
_HWP5_SKIP = {int.from_bytes(n, "big") for n in (b"head", b"foot", b"tcmt", b"secd")}
# extended and inline control characters take 8 code units; the rest 1 (spec §4.3.1)
_WIDE = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}
_VISIBLE = {9: "\t", 10: "\n", 23: OBJECT, 24: "\u00ad", 30: " ", 31: " "}


@dataclass
class _Rec:
    tag: int
    level: int
    payload: bytes
    children: list


def _records(data: bytes) -> list[_Rec]:
    roots: list[_Rec] = []
    stack: list[_Rec] = []
    i = 0
    while i + 4 <= len(data):
        (h,) = struct.unpack_from("<I", data, i)
        i += 4
        tag, level, size = h & 0x3FF, (h >> 10) & 0x3FF, h >> 20
        if size == 0xFFF:
            (size,) = struct.unpack_from("<I", data, i)
            i += 4
        rec = _Rec(tag, level, data[i : i + size], [])
        i += size
        while stack and stack[-1].level >= level:
            stack.pop()
        (stack[-1].children if stack else roots).append(rec)
        stack.append(rec)
    return roots


def _para_text(payload: bytes) -> str:
    units = struct.unpack(f"<{len(payload) // 2}H", payload[: len(payload) // 2 * 2])
    out, i = [], 0
    while i < len(units):
        u = units[i]
        if u < 32:
            out.append(_VISIBLE.get(u, ""))
            i += 8 if u in _WIDE else 1
        else:
            out.append(chr(u))
            i += 1
    text = "".join(out)
    # surrogate pairs come as two units
    return text.encode("utf-16", "surrogatepass").decode("utf-16")


def _hwp5_paragraphs(data: bytes) -> list[SourceParagraph]:
    ole = olefile.OleFileIO(io.BytesIO(data))
    header = ole.openstream("FileHeader").read()
    (flags,) = struct.unpack_from("<I", header, 36)
    if flags & 0b110:  # password or distribution
        raise Unreadable("encrypted or distribution document")
    compressed = bool(flags & 1)
    out: list[SourceParagraph] = []
    sections = sorted(
        (e for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText"),
        key=lambda e: int(re.sub(r"\D", "", e[1]) or 0),
    )
    for entry in sections:
        raw = ole.openstream(entry).read()
        body = zlib.decompress(raw, -15) if compressed else raw
        _hwp5_walk(_records(body), out, depth=0)
    return out


def _hwp5_walk(records: list[_Rec], out: list[SourceParagraph], depth: int) -> None:
    for r in records:
        if r.tag == _PARA_HEADER:
            text = next((c for c in r.children if c.tag == _PARA_TEXT), None)
            out.append(SourceParagraph(_para_text(text.payload) if text else "", depth == 0))
            for c in r.children:
                if c.tag == _CTRL_HEADER:
                    cid = struct.unpack_from("<I", c.payload)[0] if len(c.payload) >= 4 else 0
                    if cid not in _HWP5_SKIP:
                        _hwp5_walk(c.children, out, depth + 1)
        elif r.children:
            _hwp5_walk(r.children, out, depth)


def source_paragraphs(data: bytes) -> list[SourceParagraph]:
    """Every paragraph's text, read straight from an HWP 5 or HWPX file."""
    if data[:4] == b"PK\x03\x04":
        return _hwpx_paragraphs(data)
    return _hwp5_paragraphs(data)


# -- comparing ----------------------------------------------------------------------------


def normalize(text: str) -> str:
    """Text without white space and quote/emphasis signs, for comparing content."""
    return re.sub(r"[\s*>]+", "", text)


_MD = None


def rendered(md: str):
    """``md`` as a Markdown reader shows it (CommonMark with GFM tables and strike out, and
    footnotes): an lxml tree. Reading the rendering, not the source, catches what Markdown
    would swallow (a lone "-" is an empty list item, "&amp;" shows as "&", #64)."""
    global _MD
    if _MD is None:
        from markdown_it import MarkdownIt
        from mdit_py_plugins.footnote import footnote_plugin

        _MD = MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
        _MD.use(footnote_plugin)
    return lxml.html.fragment_fromstring(_MD.render(md) or "<p></p>", create_parent="div")


def _drop(tree, xpath: str) -> int:
    found = tree.xpath(xpath)
    for e in found:
        e.drop_tree()  # keeps its tail
    return len(found)


def normalize_markdown(md: str) -> str:
    """The text a reader sees in ``md``: no equations (code, counted as objects), note
    references or their back links."""
    tree = rendered(md)
    _drop(tree, "//code")
    _drop(
        tree, "//sup[contains(@class, 'footnote-ref')] | //a[contains(@class, 'footnote-backref')]"
    )
    return normalize(tree.text_content())


@dataclass(frozen=True)
class Report:
    missing: list[str]  # source paragraphs whose text is not in the Markdown
    out_of_order: list[str]  # body paragraphs found, but before the previous one


def missing(paragraphs: list[SourceParagraph], md: str, *, min_len: int = 1) -> Report:
    """Which paragraphs of ``paragraphs`` the Markdown ``md`` does not hold; body paragraphs
    must also come in order."""
    flat = normalize_markdown(md)
    lost, order = [], []
    pos = 0
    for p in paragraphs:
        n = normalize(p.text)
        if len(n.replace(OBJECT, "")) < min_len:
            continue
        if p.top:
            end = _find(flat, n, pos)
            if end is not None:
                pos = end
                continue
            if _find(flat, n, 0) is not None:
                order.append(p.text)
            else:
                lost.append(p.text)
        elif _find(flat, n, 0) is None:
            lost.append(p.text)
    return Report(lost, order)


def _find(flat: str, n: str, pos: int) -> int | None:
    """Where ``n`` ends in ``flat`` from ``pos`` (``OBJECT`` matching 0-4 characters)."""
    if OBJECT not in n:
        at = flat.find(n, pos)
        return at + len(n) if at >= 0 else None
    m = re.compile(".{0,4}?".join(map(re.escape, n.split(OBJECT))), re.S).search(flat, pos)
    return m.end() if m else None


# -- objects ------------------------------------------------------------------------------

_TBL = int.from_bytes(b"tbl ", "big")
_PICTURE = _BEGIN + 69  # SHAPE_COMPONENT_PICTURE
_EQUATION = int.from_bytes(b"eqed", "big")
_EQEDIT = _BEGIN + 72  # attr UINT32, then the script (WCHAR count + UTF-16)


def _hwp5_script(ctrl: _Rec) -> str:
    for r in ctrl.children:
        if r.tag == _EQEDIT and len(r.payload) >= 6:
            (n,) = struct.unpack_from("<H", r.payload, 4)
            return r.payload[6 : 6 + 2 * n].decode("utf-16-le", "replace")
    return ""


@dataclass(frozen=True)
class Objects:
    tables: int
    pictures: int
    equations: int = 0


def source_objects(data: bytes) -> Objects:
    """Tables and pictures in the file (headers, footers, memos … left out, as above)."""
    if data[:4] == b"PK\x03\x04":
        z = zipfile.ZipFile(io.BytesIO(data))
        total = [0, 0, 0]
        for name in z.namelist():
            if re.fullmatch(r"Contents/section\d+\.xml", name):
                found = _hwpx_count(etree.fromstring(z.read(name)))
                total = [a + b for a, b in zip(total, found, strict=True)]
        return Objects(*total)
    ole = olefile.OleFileIO(io.BytesIO(data))
    (flags,) = struct.unpack_from("<I", ole.openstream("FileHeader").read(), 36)
    if flags & 0b110:
        raise Unreadable("encrypted or distribution document")
    total = [0, 0, 0]
    for entry in ole.listdir():
        if len(entry) == 2 and entry[0] == "BodyText":
            raw = ole.openstream(entry).read()
            found = _hwp5_count(_records(zlib.decompress(raw, -15) if flags & 1 else raw))
            total = [a + b for a, b in zip(total, found, strict=True)]
    return Objects(*total)


def _equation_script(el) -> str:
    return "".join(c.text or "" for c in el if _local(c.tag) == "script")


def _hwpx_count(el) -> tuple[int, int, int]:
    tables = pictures = equations = 0
    for c in el:
        name = _local(c.tag)
        if name in _HWPX_SKIP or (name == "fieldBegin" and c.get("type") == "MEMO"):
            continue
        tables += name == "tbl"
        pictures += name == "pic"
        equations += name == "equation" and _equation_script(c).strip() != ""
        t, p, e = _hwpx_count(c)
        tables, pictures, equations = tables + t, pictures + p, equations + e
    return tables, pictures, equations


def _hwp5_count(records: list[_Rec]) -> tuple[int, int, int]:
    tables = pictures = equations = 0
    for r in records:
        if r.tag == _CTRL_HEADER:
            cid = struct.unpack_from("<I", r.payload)[0] if len(r.payload) >= 4 else 0
            if cid in _HWP5_SKIP:
                continue
            tables += cid == _TBL
            equations += cid == _EQUATION and _hwp5_script(r).strip() != ""
        pictures += r.tag == _PICTURE
        t, p, e = _hwp5_count(r.children)
        tables, pictures, equations = tables + t, pictures + p, equations + e
    return tables, pictures, equations


def markdown_objects(md: str) -> Objects:
    """Tables (GFM and HTML), pictures and equations (code) as a reader sees the Markdown."""
    tree = rendered(md)
    return Objects(len(tree.xpath("//table")), len(tree.xpath("//img")), len(tree.xpath("//code")))


# -- a Hancom PDF's text layer ------------------------------------------------------------

_PAGE_NUMBER = re.compile(r"^[-–—\s]*\d+[-–—\s]*$|^\d+\s*/\s*\d+$")


def pdf_lines(path) -> list[list[str]]:
    """The text lines of every page of a PDF (needs the ``render`` dependency group)."""
    import pypdfium2

    doc = pypdfium2.PdfDocument(str(path))
    pages = []
    for i in range(len(doc)):
        text = doc[i].get_textpage().get_text_range()
        pages.append([x for x in text.replace("\r", "").split("\n") if x.strip()])
    return pages


def page_furniture(pages: list[list[str]]) -> set[str]:
    """Lines that are page numbers or repeat on most pages (headers, footers)."""
    if len(pages) < 3:
        return {x for page in pages for x in page if _PAGE_NUMBER.match(x)}
    count: dict[str, int] = {}
    for page in pages:
        for x in set(page):
            count[x] = count.get(x, 0) + 1
    repeated = {x for x, n in count.items() if n >= max(3, len(pages) // 2)}
    return repeated | {x for page in pages for x in page if _PAGE_NUMBER.match(x)}


def _letters(text: str) -> collections.Counter:
    """Hangul syllables and letters (numbers and signs left out: Hancom draws numbers that
    are not in the text, such as list and caption numbers)."""
    return collections.Counter(ch for ch in text if ch.isalpha())


def pdf_letter_gap(pages: list[list[str]], md: str, *, each_page: str = "") -> collections.Counter:
    """Letters Hancom's PDF shows more often than the Markdown holds them.

    Compares letters, not lines: text extraction from Hancom PDFs drops glyphs of some fonts
    and puts the words of a line (a table row) out of order, which a line comparison takes
    for missing text. Page numbers and lines repeated on most pages are left out, and
    ``each_page`` is text Hancom may draw once per page (headers, footers, the header rows
    a table repeats on every page). What else Hancom draws as text but no document text
    holds: equations, text inside EMF/WMF pictures and OLE previews."""
    skip = page_furniture(pages)
    shown = _letters("".join(x for page in pages for x in page if x not in skip))
    allowed = _letters(normalize_markdown(md))
    for ch, n in _letters(each_page).items():
        allowed[ch] += n * len(pages)
    return shown - allowed
