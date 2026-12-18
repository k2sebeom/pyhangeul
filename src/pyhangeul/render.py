"""Markdown and HTML views of a document, for both formats.

    pyhangeul.open("보도자료.hwpx").to_markdown()   # content: LLM input, diffs, search
    pyhangeul.open("보도자료.hwp").to_html()        # preview: one self-contained file

Both are built once on the read API the HWP 5 and HWPX documents share (sections,
paragraphs, runs, formats, tables, pictures, shapes, headers/footers, list markers), so both
formats render the same.

What you see is **what pyhangeul read**, not what Hancom draws: if pyhangeul writes
something wrong and reads it back the same way, the rendering looks fine. It comes before
the Hancom check (``scripts/make-hancom-check.py``), it does not replace it. Pages are not
laid out: no line breaking like Hancom's, no page breaks other than hard ones (쪽 나누기),
objects that float on the page are drawn where their paragraph is.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import re
from pathlib import Path

from .anchors import AnchorMixin, Anchors
from .compose import Compose
from .fonts import SLOT_RANGES
from .lists import format_number
from .model import Align, Underline

_HEADING = re.compile(r"^(?:개요|Outline)\s*(\d+)$")
_ORDERED = re.compile(r"^\d+[.)]$")
_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|~])")
_IMAGE_TYPES = {"png": "png", "jpg": "jpeg", "jpeg": "jpeg", "gif": "gif", "bmp": "bmp"}


def _shown(cap) -> bool:
    """A caption with something to draw: text, or an object (a legend table, #83)."""
    return cap is not None and (bool(cap.text.strip()) or any(q.objects for q in cap.paragraphs))


def _inline(o) -> bool:
    """An equation treated as a character and without a caption: drawn in the text, where
    it sits (one with a caption is a block, as other objects)."""
    if not type(o).__name__.endswith("Equation") or o.offset is None:
        return False
    cap = o.caption
    return o.placement.treat_as_char and not _shown(cap)


def _objects(p) -> list:
    return [o for o in p.objects if not _inline(o)]


def _is_compose(x) -> bool:
    return isinstance(x, Compose)


def _pieces(p):
    """``p``'s runs as ``(run, text)``, split where a footnote/endnote reference, an inline
    equation or a 글자 겹치기 sits, with ``(None, it)`` there (one in a paragraph without
    text comes last)."""
    notes = sorted(
        [*p.notes, *(o for o in p.objects if _inline(o)), *p.composes], key=lambda n: n.offset
    )
    i = pos = 0
    for run in p.runs:
        t = run.text
        if not t:
            continue
        start = 0
        while i < len(notes) and notes[i].offset <= pos + len(t):
            cut = max(notes[i].offset - pos, start)
            if cut > start:
                yield run, t[start:cut]
            yield None, notes[i]
            i += 1
            start = cut
        if start < len(t):
            yield run, t[start:]
        pos += len(t)
    for n in notes[i:]:
        yield None, n


def _links(p) -> list[tuple[int, int, str]]:
    """``p``'s hyperlinks with a target, as (start, end, target) offsets in its text."""
    return [
        (f.start, f.end, f.target)
        for f in p.field_spans
        if f.kind == "HYPERLINK" and f.target and f.end > f.start
    ]


def _linked_pieces(p):
    """``_pieces(p)`` as ``(run, text, target)``: text split where a hyperlink starts or
    ends, ``target`` the link's ("" outside links; a note or an equation takes the target of
    where it sits)."""
    links = _links(p)
    if not links:
        for run, t in _pieces(p):
            yield run, t, ""
        return

    def at(pos: int) -> tuple[str, float]:
        """The target at ``pos`` and where it changes next."""
        for start, end, target in links:
            if start <= pos < end:
                return target, end
        return "", min((s for s, _, _ in links if s > pos), default=float("inf"))

    pos = 0
    for run, t in _pieces(p):
        if run is None:
            yield run, t, at(pos)[0]
            continue
        while t:
            target, stop = at(pos)
            n = int(min(len(t), stop - pos))
            yield run, t[:n], target
            t, pos = t[n:], pos + n


def _group_links(parts: list[tuple[str, str]], wrap) -> str:
    """``parts`` (target, rendered text) joined, each run of one target wrapped by ``wrap``
    (target, inner)."""
    out, i = [], 0
    while i < len(parts):
        target = parts[i][0]
        j = i
        while j < len(parts) and parts[j][0] == target:
            j += 1
        inner = "".join(x for _, x in parts[i:j])
        out.append(wrap(target, inner) if target and inner.strip() else inner)
        i = j
    return "".join(out)


def _md_link(target: str, inner: str) -> str:
    """``[inner](target)``, spaces kept inside the brackets' text."""
    dest = target.replace(" ", "%20").replace("(", "%28").replace(")", "%29").replace("<", "%3C")
    lead, trail = inner[: len(inner) - len(inner.lstrip())], inner[len(inner.rstrip()) :]
    return f"{lead}[{inner.strip()}]({dest}){trail}"


def _html_link(target: str, inner: str) -> str:
    return f'<a href="{html.escape(target)}">{inner}</a>'


class _Notes:
    """Labels of the footnotes and endnotes met while rendering, in order."""

    def __init__(self):
        self.found: list[tuple[str, object]] = []
        self.count = {"footnote": 0, "endnote": 0}
        self.in_html: set[str] = set()  # labels referenced from an HTML table cell

    def label(self, note) -> str:
        self.count[note.kind] += 1
        n = self.count[note.kind]
        label = str(n) if note.kind == "footnote" else f"e{n}"
        self.found.append((label, note))
        return label


class RenderMixin(AnchorMixin):
    """``to_markdown`` / ``to_html`` on a document (see the module docstring)."""

    def to_markdown(self, *, images: str | os.PathLike[str] = "omit", anchors: bool = False) -> str:
        return to_markdown(self, images=images, anchors=anchors)

    def to_html(
        self, *, title: str = "", fonts=None, embed_fonts: bool = False, anchors: bool = False
    ) -> str:
        return to_html(self, title=title, fonts=fonts, embed_fonts=embed_fonts, anchors=anchors)


def _code_span(text: str) -> str:
    """``text`` as a Markdown code span (an equation's script: Hancom writes a backtick for
    a thin space, so the fence is longer than any backtick run in it)."""
    text = " ".join(text.split())
    if not text:
        return ""
    fence = "`" * (max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _html_code(text: str) -> str:
    """An equation's script in an HTML table cell (Markdown is not read inside HTML)."""
    return f"<code>{html.escape(' '.join(text.split()))}</code>"


def _heading_level(p) -> int | None:
    style = p.style
    m = _HEADING.match(style.name) if style is not None and style.name else None
    return min(int(m.group(1)), 6) if m else None


# -- Markdown ------------------------------------------------------------------------------


def to_markdown(doc, *, images: str | os.PathLike[str] = "omit", anchors: bool = False) -> str:
    """The document as Markdown (GitHub flavour), content first and lossy.

    Styles "개요 1" … become headings, bullets ``-`` items, numbers ``1.`` items (Hangul and
    other numbers are written as Hancom shows them: "가. …"), bold, italic and strike out
    are kept. A table becomes a GFM table, or an HTML ``<table>`` when it merges cells or
    holds tables. Text boxes become block quotes; other shapes, headers and footers are
    left out. A table caption is a paragraph above or below the table (as it sits);
    footnotes and endnotes are Markdown footnotes (``[^1]``, endnotes ``[^e1]``), defined at
    the end. ``images``: ``"omit"`` writes ``![그림 N]()``, ``"inline"`` embeds data URIs,
    a directory writes the image files there and links them.
    """
    r = _Markdown(doc, images, Anchors(doc) if anchors else None)
    blocks = []
    for section in doc.sections:
        blocks += r.paragraphs(section.paragraphs)
    blocks += r.note_definitions()
    return "\n\n".join(b for b in blocks if b) + "\n"


def _md_escape(text: str) -> str:
    """``text`` that Markdown shows as it is (#64)."""
    text = _MD_SPECIAL.sub(r"\\\1", text)
    # an entity or character reference would be decoded: "&amp;" must stay "&amp;"
    text = re.sub(r"&(?=#?\w+;)", r"\\&", text)
    # what would start a heading, a list item, a thematic break or a setext underline at
    # the start of a line ("-", "---", "==="; * _ > are escaped above)
    text = re.sub(r"^(\s*)([#=+-])", r"\1\\\2", text, flags=re.M)
    return re.sub(r"^(\s*\d+)([.)])(?=\s|$)", r"\1\\\2", text, flags=re.M)


class _Markdown:
    def __init__(self, doc, images, anchors: Anchors | None = None):
        self.doc = doc
        self.anchors = anchors
        self.depth = 0  # > 0 inside an object or a note: blocks there are not marked
        self.markers = doc.list_markers()
        self.images = images
        self.n_images = 0
        self.list_level = -1  # level of the list item just written, -1: not in a list
        # each open level: (Hancom's level of its item, the column its text starts at)
        self.list_columns: tuple[tuple[int, int], ...] = ()
        self.notes = _Notes()

    def note_definitions(self) -> list[str]:
        out, done = [], 0
        while done < len(self.notes.found):  # a note may hold notes (a table in a note …)
            label, note = self.notes.found[done]
            done += 1
            saved, self.list_level = (self.list_level, self.list_columns), -1
            self.depth += 1
            blocks = [b for b in self.paragraphs(note.paragraphs) if b.strip()]
            self.depth -= 1
            self.list_level, self.list_columns = saved
            body = "\n\n".join(blocks).strip() or " "
            if label in self.notes.in_html:
                # Markdown is not read in an HTML block, so "[^1]" there links nowhere and
                # a footnote nothing links to is not shown: an anchored paragraph (#65)
                out.append(f'<a id="note-{label}"></a>{label}) ' + body)
            else:
                out.append(f"[^{label}]: " + body.replace("\n", "\n    "))
        return out

    def paragraphs(self, paras) -> list[str]:
        out = []
        for p in paras:
            out += self.paragraph(p)
        return out

    def mark(self, obj, block: str) -> str:
        """``block`` after an ``<!-- anchor -->`` line (at its indent, inside a list item),
        for blocks of the body text when rendering with anchors."""
        if self.anchors is None or self.depth or not block:
            return block
        a = self.anchors.get(obj)
        if a is None:
            return block
        lead = block[: len(block) - len(block.lstrip(" "))]
        return f"{lead}<!-- {a} -->\n{block}"

    def paragraph(self, p) -> list[str]:
        text = self.runs(p)
        marker = self.markers.get(p._list_key) if p._heading() is not None else None
        level = _heading_level(p)
        blocks = []
        if text.strip() or marker is not None:
            if level is not None:
                # after "# " a number starts no list: only inline signs need escaping
                num = _MD_SPECIAL.sub(r"\\\1", marker.text) + " " if marker else ""
                prefix = "#" * level + " " + num
                blocks.append(prefix + text.strip())
                self.list_level = -1
            elif marker is not None and (marker.kind == "bullet" or _ORDERED.match(marker.text)):
                # nested under the open items of a lower Hancom level; an item of the level
                # of an open one is its sibling, even when their parent is no list item
                open_ = self.list_columns if self.list_level >= 0 else ()
                depth = sum(1 for lv, _ in open_ if lv < marker.level)
                bullet = "-" if marker.kind == "bullet" else marker.text[:-1] + "."
                # a nested item starts where its parent's text does: two spaces a level put
                # a third "1." level 4 columns in, an indented code block (#64)
                col = open_[depth - 1][1] if depth else 0
                blocks.append(" " * col + bullet + " " + text.strip())
                self.list_columns = (*open_[:depth], (marker.level, col + len(bullet) + 1))
                self.list_level = depth
            else:
                lead = _md_escape(marker.text) + " " if marker is not None else ""
                blocks.append(lead + text.strip())
                self.list_level = -1
        if blocks:
            blocks[0] = self.mark(p, blocks[0])
        for o in _objects(p):
            self.depth += 1
            block = self.object(o)
            self.depth -= 1
            if block:
                blocks.append(self.mark(o, block))
                self.list_level = -1
        if len(blocks) > 1 and self.list_level >= 0:
            return ["\n".join(blocks)]
        return blocks

    def runs(self, p) -> str:
        parts = []
        for run, t, target in _linked_pieces(p):
            if run is None and _is_compose(t):
                parts.append((target, _md_escape(t.text)))
                continue
            if run is None:
                is_note = not type(t).__name__.endswith("Equation")
                ref = f"[^{self.notes.label(t)}]" if is_note else _code_span(t.script)
                parts.append(("", ref))  # a footnote reference cannot sit in a link's text
                continue
            f = run.char_format
            t = _md_escape(t).replace("\t", " ")
            core = t.strip()
            if core and (f.bold or f.italic or f.strike):
                mark = ("**" if f.bold else "") + ("*" if f.italic else "")
                core = f"{mark}{core}{mark[::-1]}"
                if f.strike:
                    core = f"~~{core}~~"
                lead, trail = t[: len(t) - len(t.lstrip())], t[len(t.rstrip()) :]
                t = lead + core + trail
            parts.append((target, t))
        return _group_links(parts, _md_link).replace("\n", "  \n")

    def object(self, o) -> str:
        kind = type(o).__name__
        if kind.endswith("Table"):
            body = self.table(o)
        elif kind.endswith("Picture"):
            body = self.picture(o)
        elif kind.endswith("Equation"):
            body = _code_span(o.script)
        else:
            body = self.shape(o)
        cap = o.caption
        if cap is None:
            return body
        saved, self.list_level = (self.list_level, self.list_columns), -1
        text = "\n\n".join(b for b in self.paragraphs(cap.paragraphs) if b.strip())
        self.list_level, self.list_columns = saved
        if not text:
            return body
        parts = [text, body] if cap.side in ("top", "left") else [body, text]
        return "\n\n".join(x for x in parts if x)

    def picture(self, pic) -> str:
        alt, src = self.picture_source(pic)
        return f"![{alt}]({src})"

    def picture_html(self, pic) -> str:
        """A picture in an HTML table cell (Markdown is not read there)."""
        alt, src = self.picture_source(pic)
        return f'<img alt="{html.escape(alt)}" src="{html.escape(src)}">'

    def picture_source(self, pic) -> tuple[str, str]:
        """(alt text, link) of the next picture; writes its file when ``images`` is a folder."""
        self.n_images += 1
        alt = f"그림 {self.n_images}"
        if self.images == "omit" or pic.data is None:  # None: the image is not in the file
            return alt, ""
        ext = (pic.ext or "bin").lower()
        if self.images == "inline":
            mime = _IMAGE_TYPES.get(ext)
            if mime is None:
                return f"{alt} ({ext})", ""
            data = base64.b64encode(pic.data).decode()
            return alt, f"data:image/{mime};base64,{data}"
        folder = Path(self.images)
        folder.mkdir(parents=True, exist_ok=True)
        name = f"image{self.n_images}.{ext}"
        (folder / name).write_bytes(pic.data)
        return alt, (folder / name).as_posix()

    def shape(self, shape) -> str:
        blocks = []
        for s in shape.walk():
            if s.kind == "picture" and s.picture is not None:  # a picture in a group
                blocks.append(self.picture(s.picture))
            elif s.is_text_box:
                inner = "\n\n".join(b for b in self.paragraphs(s.paragraphs) if b)
                if inner.strip():
                    blocks.append(
                        "\n".join("> " + line if line else ">" for line in inner.split("\n"))
                    )
        return "\n\n".join(blocks)

    def table(self, t) -> str:
        cells = t.cells
        simple = all(c.row_span == 1 and c.col_span == 1 and not c.tables for c in cells)
        if not simple or not cells:
            return self.html_table(t, caption=False)  # object() writes the caption
        grid = [[""] * t.cols for _ in range(t.rows)]
        for c in cells:
            grid[c.row][c.col] = self.cell_text(c)  # | is escaped with the text
        lines = ["| " + " | ".join(grid[0]) + " |", "|" + "---|" * t.cols]
        lines += ["| " + " | ".join(row) + " |" for row in grid[1:]]
        return "\n".join(lines)

    def cell_text(self, c) -> str:
        saved, self.list_level = (self.list_level, self.list_columns), -1
        parts = [b.replace("\n", "<br>") for b in self.paragraphs(c.paragraphs) if b.strip()]
        self.list_level, self.list_columns = saved
        # GFM splits cells at every unescaped "|", in code spans (equations) too (#64)
        return re.sub(r"(?<!\\)((?:\\\\)*)\|", r"\1\\|", "<br>".join(parts))

    def html_paragraphs(self, paras) -> str:
        """Paragraphs as HTML for a cell of an HTML table: text with note references, and
        what is anchored in them (tables, pictures, text boxes)."""
        parts = []
        for q in paras:
            text = self.plain(q).replace("\n", "<br>")
            if text.strip():
                parts.append(self.html_marker(q) + text)
            for o in _objects(q):
                kind = type(o).__name__
                if kind.endswith("Table"):
                    parts.append(self.html_table(o))  # with its caption
                    continue
                if kind.endswith("Picture"):
                    parts.append(self.picture_html(o))
                elif kind.endswith("Equation"):
                    parts.append(_html_code(o.script))
                else:
                    for s in o.walk():
                        if s.kind == "picture" and s.picture is not None:
                            parts.append(self.picture_html(s.picture))
                        elif s.is_text_box and (inner := self.html_paragraphs(s.paragraphs)):
                            parts.append(inner)
                cap = o.caption
                if cap is not None and (inner := self.html_paragraphs(cap.paragraphs)):
                    parts.append(inner)
        return "<br>".join(parts)

    def html_table(self, t, *, caption: bool = True) -> str:
        rows: dict[int, list] = {}
        for c in t.cells:
            rows.setdefault(c.row, []).append(c)
        out = ["<table>"]
        cap = t.caption if caption else None
        if cap is not None and (text := self.html_paragraphs(cap.paragraphs)):
            out.append(f"<caption>{text}</caption>")
        for r in sorted(rows):
            out.append("<tr>")
            for c in sorted(rows[r], key=lambda c: c.col):
                span = (f' rowspan="{c.row_span}"' if c.row_span > 1 else "") + (
                    f' colspan="{c.col_span}"' if c.col_span > 1 else ""
                )
                out.append(f"<td{span}>{self.html_paragraphs(c.paragraphs)}</td>")
            out.append("</tr>")
        out.append("</table>")
        return "".join(out)

    def plain(self, p) -> str:
        """``p``'s text, HTML-escaped, with its note references (for an HTML table cell)."""
        parts = [
            (
                target,
                html.escape(t)
                if run is not None
                else html.escape(t.text)
                if _is_compose(t)
                else _html_code(t.script)
                if type(t).__name__.endswith("Equation")
                else self.html_note_ref(t),
            )
            for run, t, target in _linked_pieces(p)
        ]
        return _group_links(parts, _html_link)

    def html_note_ref(self, note) -> str:
        label = self.notes.label(note)
        self.notes.in_html.add(label)
        return f'<sup><a href="#note-{label}">{label})</a></sup>'

    def html_marker(self, p) -> str:
        """``p``'s list marker as HTML (a cell of an HTML table: no Markdown list there)."""
        marker = self.markers.get(p._list_key) if p._heading() is not None else None
        return html.escape(marker.text) + " " if marker is not None else ""


# -- HTML ----------------------------------------------------------------------------------

_CSS = """
body { background: #e8e8e8; margin: 0; padding: 16px; font-family: "함초롬바탕", serif; }
.page { background: #fff; margin: 0 auto 16px; box-shadow: 0 0 4px #888;
  box-sizing: border-box; position: relative; overflow: hidden; }
.p { margin: 0; white-space: pre-wrap; overflow-wrap: break-word; }
.hf { position: absolute; overflow: hidden; }
table.t { border-collapse: collapse; display: inline-table; vertical-align: top; }
table.t td { box-sizing: border-box; overflow: hidden; }
.obj { display: inline-block; vertical-align: baseline; box-sizing: border-box; overflow: hidden; }
.missing { border: 1px dashed #999; color: #666; font-size: 8pt; }
.notes { border-top: 0.5pt solid #000; width: 33%; margin-top: 8pt; padding-top: 2pt; }
.notes .note { width: 300%; }
.note .num { float: left; margin-right: 2pt; }
sup.ref { font-size: 70%; }
@media print {
  body { background: none; padding: 0; }
  .page { margin: 0; box-shadow: none; break-after: page; }
  .page:last-child { break-after: auto; }
}
.eq { overflow: hidden; white-space: nowrap; font-style: italic; text-align: center; }
"""
_LINE_CSS = {
    "solid": "solid", "dot": "dotted", "dash": "dashed", "dash_dot": "dashed",
    "dash_dot_dot": "dashed", "long_dash": "dashed", "circle": "dotted", "double": "double",
    "thin_thick": "double", "thick_thin": "double", "thin_thick_thin": "double",
}  # fmt: skip
_ALIGN_CSS = {
    Align.JUSTIFY: "justify", Align.LEFT: "left", Align.RIGHT: "right",
    Align.CENTER: "center", Align.DISTRIBUTE: "justify", Align.DISTRIBUTE_SPACE: "justify",
}  # fmt: skip
_VALIGN_CSS = {"top": "top", "center": "middle", "bottom": "bottom"}


def _pt(v: int | float) -> str:
    return f"{v / 100:g}pt"


def _border_css(side: str, b) -> str:
    if b is None or b.type == "none":
        return f"border-{side}:none"
    return f"border-{side}:{max(b.width / 100, 0.5):g}pt {_LINE_CSS.get(b.type, 'solid')} {b.color}"


def to_html(
    doc, *, title: str = "", fonts=None, embed_fonts: bool = False, anchors: bool = False
) -> str:
    """The document as one self-contained HTML page for previewing.

    Each section is a sheet of its paper size and margins (a new sheet at each hard page
    break), with its header at the top and footer at the bottom; paragraph and character
    formats become CSS; tables keep merged cells, column widths, borders, fills and cell
    margins; pictures are embedded; text boxes and rectangles are simple boxes. A table's
    caption is drawn on its side; footnotes are listed at the bottom of their sheet,
    endnotes after the last one.

    With ``fonts`` (a ``pyhangeul.fonts.FontSet``), each character format's faces — one
    per script slot, a substitute where a face is not installed, as Hancom substitutes —
    become ``@font-face`` rules pointing at the font files (``file://`` URLs). With
    ``embed_fonts`` the files are put in the page instead, so that it shows the same on
    another machine: each file once, however many faces use it (substituted names, bold
    drawn with the regular file), loaded by a script (``FontFace``), so they show only
    where scripts run. The whole file goes in, not just the characters used: a Korean
    font is 2–30 MB (함초롬돋움 about 30 MB), and the page is about 4/3 of the files it
    uses. A face of a collection (``.ttc``) is named (``local()``), not embedded. Without
    ``fonts``, the face names are given and the browser picks what it has.
    """
    r = _Html(doc, fonts, embed_fonts, Anchors(doc) if anchors else None)
    body = [r.section(s) for s in doc.sections]
    endnotes = r.note_list("endnote")
    if endnotes:
        body.append(f'<div class="page endnotes">{endnotes}</div>')
    head = f"<title>{html.escape(title)}</title>" if title else ""
    if doc.sections:  # printed: sheets of the first section's paper, no printer margins
        s = doc.sections[0]
        w, h = s.page_size.width, s.page_size.height
        w, h = (h, w) if s.landscape else (w, h)
        r.font_css.insert(0, f"@page {{ size: {_pt(w)} {_pt(h)}; margin: 0; }}")
    return (
        '<!DOCTYPE html>\n<html lang="ko">\n<head><meta charset="utf-8">'
        f"{head}<style>{_CSS}\n{chr(10).join(r.font_css + r.image_css)}</style>"
        f"{r.font_script()}</head>\n<body>\n" + "\n".join(body) + "\n</body>\n</html>\n"
    )


# decodes each embedded font file once and adds the faces made of it to the page, in the
# order of their rules (a face from binary data is loaded at once, before the body is laid
# out; a collection's face is named: local())
_FONT_SCRIPT = (
    "(function(){var files=[%s],faces=%s,data=[];"
    "function file(n){if(!data[n]){var s=atob(files[n]),b=new Uint8Array(s.length);"
    "for(var i=0;i<s.length;i++)b[i]=s.charCodeAt(i);data[n]=b.buffer;files[n]=null}"
    "return data[n]}"
    "faces.forEach(function(f){var src=typeof f[1]=='string'?f[1]:file(f[1]);"
    "document.fonts.add(new FontFace(f[0],src,f[2]))})})();"
)


class _Html:
    def __init__(self, doc, fonts=None, embed_fonts=False, anchors: Anchors | None = None):
        self.doc = doc
        self.anchors = anchors
        self.fonts, self.embed_fonts = fonts, embed_fonts
        self.families: dict = {}  # (Fonts, bold) → CSS font-family
        self.font_urls: dict = {}  # Face → src of its @font-face rules
        self.font_css: list[str] = []
        self.font_files: dict = {}  # embedded: Face → number of its file in the script
        # embedded: (family, file number or src of a collection's face, descriptors)
        self.font_faces: list[tuple] = []
        self.markers = doc.list_markers()
        self.images: dict = {}  # binary item → CSS class, for one copy per image
        self.image_css: list[str] = []
        self.pending: dict[str, list] = {"footnote": [], "endnote": []}  # notes to list
        self.page_no = 0  # number of the last sheet drawn (sections continue it)

    def at(self, obj) -> str:
        """``obj``'s anchor attribute (`` data-pyh-anchor="…"``), "" without anchors."""
        a = self.anchors.get(obj) if self.anchors is not None else None
        return f' data-pyh-anchor="{a}"' if a else ""

    def note_list(self, kind: str) -> str:
        """The notes of ``kind`` met since the last list (and the notes inside them)."""
        out = []
        while self.pending[kind]:
            note = self.pending[kind].pop(0)
            body = self.paragraphs(note.paragraphs)
            out.append(f'<div class="note"><span class="num">{note.number})</span>{body}</div>')
        return f'<div class="notes">{"".join(out)}</div>' if out else ""

    def font_family(self, f) -> str:
        """The CSS font-family of char format ``f``."""
        if self.fonts is None or f.fonts is None:
            return f"'{f.font}'" if f.font else ""
        key = (f.fonts, bool(f.bold))
        if key not in self.families:
            family = f"pyhangeul-f{len(self.families)}"
            slots: dict = {}  # face → the slots it draws
            for slot in ("other", "hangul", "latin", "hanja", "japanese", "symbol"):
                name = getattr(f.fonts, slot, None) or f.fonts.hangul
                face = self.fonts.resolve(name, bold=bool(f.bold))
                if face is not None:
                    slots.setdefault(face, []).append(slot)
            # one rule per face: the "other" slot's face first, for everything (a browser
            # tries the faces of a family last rule first), then the others by range
            for face, names in slots.items():
                desc = {"weight": "bold"} if f.bold else {}
                if "other" not in names:
                    desc["unicodeRange"] = ", ".join(SLOT_RANGES[s] for s in names)
                if self.embed_fonts:  # each file once (#99); all faces by script, in order
                    src = self.font_src(face) if face.index else None
                    n = src or self.font_files.setdefault(face, len(self.font_files))
                    self.font_faces.append((family, n, desc))
                    continue
                rule = [f"font-family:'{family}'", f"src:{self.font_src(face)}"]
                if f.bold:
                    rule.append("font-weight:bold")
                if "unicodeRange" in desc:
                    rule.append(f"unicode-range:{desc['unicodeRange']}")
                self.font_css.append(f"@font-face{{{';'.join(rule)}}}")
            fallback = f"'{f.font}'," if f.font else ""
            ours = f"'{family}'," if slots else ""  # no face found: the system's
            self.families[key] = f"{ours}{fallback}serif"
        return self.families[key]

    def baseline_lift(self, f, size: float, line: float, largest: float) -> float:
        """How far (HWPUNIT) to draw a paragraph higher so that its baselines sit where
        Hancom puts them: 0.85 × the line's largest size below the line's top, the line
        spacing all below the text. CSS centres each inline box in its line height by the
        font's ascent and descent, so the largest box sets the baseline."""
        if self.fonts is None or f.fonts is None:
            return 0.0
        face = self.fonts.resolve(f.fonts.hangul, bold=bool(f.bold))
        if face is None:
            return 0.0
        a, d = face.vertical
        line_big = line * largest / size if size else line  # the line height scales
        return (line_big - (a + d) * largest) / 2 + (a - 0.85) * largest

    def space_adjust(self, f) -> float:
        """How much wider than the font's own space (em) Hancom's is: half the size."""
        if self.fonts is None or f.fonts is None:
            return 0.0
        name = f.fonts.latin or f.fonts.hangul  # a space is in the Latin slot
        face = self.fonts.resolve(name, bold=bool(f.bold))
        if face is None or not face.has(" "):
            return 0.0
        return 0.5 - face.advance(" ") / face.units_per_em

    def font_script(self) -> str:
        """The embedded font files, each once, and the faces made of them (``FontFace``,
        the same faces the ``@font-face`` rules would make: a data URL in each rule would
        repeat a file for every family using it, #99)."""
        if not self.font_faces:
            return ""
        files = ",".join(f'"{base64.b64encode(face.path.read_bytes()).decode()}"'
                         for face in self.font_files)  # fmt: skip
        faces = json.dumps(self.font_faces, separators=(",", ":")).replace("<", "\\u003c")
        return f"<script>{_FONT_SCRIPT % (files, faces)}</script>"

    def font_src(self, face) -> str:
        if face not in self.font_urls:
            fmt = "opentype" if face.path.suffix.lower() == ".otf" else "truetype"
            if face.index:  # a face of a collection: a URL cannot pick it, its name can
                src = f"local('{face.full_name or face.families[0]}')"
            else:
                src = f"url('{face.path.resolve().as_uri()}') format('{fmt}')"
            self.font_urls[face] = src
        return self.font_urls[face]

    def image_class(self, pic) -> tuple[str | None, str]:
        """The CSS class that draws ``pic``'s image (each image is embedded once, however
        often it is used: a logo on every page; None when it cannot be shown) and its
        file type. The binary item is read once."""
        key = (getattr(pic, "bin_id", None), getattr(pic, "bin_ref", None))
        if key == (None, None):
            key = pic  # held, so its id is not reused by another picture
        if key not in self.images:
            ext = (pic.ext or "").lower()
            data, mime = pic.data, _IMAGE_TYPES.get(ext)
            cls = None
            if data is not None and mime is not None:
                same = (ext, hashlib.sha1(data).digest())  # the same image stored twice
                if same not in self.images:
                    cls = f"img{len(self.image_css)}"
                    url = f"data:image/{mime};base64,{base64.b64encode(data).decode()}"
                    self.image_css.append(f".{cls}{{background:url({url}) center/100% 100%}}")
                    self.images[same] = (cls, ext)
                cls = self.images[same][0]
            self.images[key] = (cls, ext)
        return self.images[key]

    def section(self, s) -> str:
        w, h = s.page_size.width, s.page_size.height
        if s.landscape:
            w, h = h, w
        m = s.margins
        style = (
            f"width:{_pt(w)};min-height:{_pt(h)};padding:{_pt(m.top + m.header)} {_pt(m.right)} "
            f"{_pt(m.bottom + m.footer)} {_pt(m.left + m.gutter)}"
        )
        header = self.header_footer(s.headers, f"top:{_pt(m.top)}", m)
        footer = self.header_footer(s.footers, f"bottom:{_pt(m.bottom)}", m)
        # each sheet: its HTML, the page number it restarts from (새 번호로 시작) and what it
        # hides (감추기); sheets break only at hard page breaks, so a sheet takes the last
        # new number and every hiding of its paragraphs
        pages, current, restart, hide = [], [], None, set()
        for p in s.paragraphs:
            if p.page_break and current:
                current.append(self.note_list("footnote"))
                pages.append((current, restart, hide))
                current, restart, hide = [], None, set()
            restart = next((n.start for n in reversed(p.new_numbers) if n.kind == "PAGE"), restart)
            if (h := p.page_hiding) is not None:
                hide |= {k for k in ("header", "footer", "page_number") if getattr(h, k)}
            current.append(self.paragraph(p))
        current.append(self.note_list("footnote"))
        pages.append((current, restart, hide))
        if s.start_page:  # 0 continues from the previous section
            self.page_no = s.start_page - 1
        out = []
        pn = s.page_number  # once: HWP 5 finds it by walking the section's paragraphs
        for page, restart, hide in pages:
            self.page_no = restart if restart is not None else self.page_no + 1
            number = "" if "page_number" in hide else self.page_number(pn, self.page_no, m)
            top = "" if "header" in hide else header
            bottom = "" if "footer" in hide else footer
            out.append(
                f'<div class="page" style="{style}">{top}{bottom}{number}\n'
                + "\n".join(page)
                + "\n</div>"
            )
        return "\n".join(out)

    def page_number(self, pn, n: int, m) -> str:
        """Page ``n``'s number as Hancom prints it (#67): in a box as tall as its size at
        the top or bottom margin's edge, the side character and a space on both sides
        ("- 1 -"), aligned with the body's left, centre or right; outside/inside swap
        sides on even pages."""
        if pn is None or pn.pos == "none":
            return ""
        vert, _, horz = pn.pos.partition("-")
        if vert in ("outside", "inside"):
            vert, horz = horz, "right" if (n % 2 == 1) == (vert == "outside") else "left"
        text = format_number(n, pn.format)
        if pn.side_char:
            text = f"{pn.side_char} {text} {pn.side_char}"
        style = self.doc.styles.get("쪽 번호")
        f = style.char_format if style is not None else None
        size = f.size * f.relative_size / 100 if f is not None else 1000
        css = [
            f"{vert}:{_pt(m.top if vert == 'top' else m.bottom)}",
            f"left:{_pt(m.left + m.gutter)}",
            f"right:{_pt(m.right)}",
            f"height:{_pt(size)}",
            f"line-height:{_pt(size)}",
            f"font-size:{_pt(size)}",
            f"text-align:{horz}",
        ]
        if f is not None and (family := self.font_family(f)):
            css.append(f"font-family:{family}")
        return f'<div class="hf pagenum" style="{";".join(css)}">{html.escape(text)}</div>'

    def header_footer(self, items, where: str, m) -> str:
        # the first page is odd: a both-pages or odd-page header shows there
        pick = next((x for x in items if x.page.value in ("BOTH", "ODD")), None)
        if pick is None:
            return ""
        style = f"{where};left:{_pt(m.left + m.gutter)};right:{_pt(m.right)}"
        return f'<div class="hf" style="{style}">' + self.paragraphs(pick.paragraphs) + "</div>"

    def paragraphs(self, paras) -> str:
        """A paragraph list (a cell, a text box, a header …): Hancom leaves the line
        spacing of its last line out of its height."""
        paras = list(paras)
        return "".join(self.paragraph(p, last=i == len(paras) - 1) for i, p in enumerate(paras))

    def paragraph(self, p, last: bool = False) -> str:
        f = p.para_format
        css = [f"text-align:{_ALIGN_CSS.get(f.align, 'justify')}"]
        if f.align in (Align.DISTRIBUTE, Align.DISTRIBUTE_SPACE):
            css.append("text-align-last:justify")
        left = f.left + max(-f.indent, 0)
        if left:
            css.append(f"margin-left:{_pt(left)}")
        if f.right:
            css.append(f"margin-right:{_pt(f.right)}")
        if f.indent:
            css.append(f"text-indent:{_pt(f.indent)}")
        if f.space_before:
            css.append(f"margin-top:{_pt(f.space_before)}")
        after = f.space_after
        # the paragraph mark's font: the strut every line starts from (Hancom sizes a line
        # for its largest character, the mark included)
        base = p.mark_format
        size = base.size * base.relative_size / 100
        largest = max([size, *(r.char_format.size * r.char_format.relative_size / 100
                              for r in p.runs if r.text)])  # fmt: skip
        ls = f.line_spacing
        if ls.kind == "percent":
            css.append(f"line-height:{ls.value / 100:g}")
            line = size * ls.value / 100
        elif ls.kind == "fixed":
            css.append(f"line-height:{_pt(ls.value)}")
            line = ls.value
        elif ls.kind == "between_lines":
            css.append(f"line-height:calc(1em + {_pt(ls.value)})")
            line = size + ls.value
        else:
            css.append(f"line-height:max(1em, {_pt(ls.value)})")
            line = max(size, ls.value)
        if base is not None:
            css.append(f"font-size:{_pt(size)}")
            family = self.font_family(base)
            if family:
                css.append(f"font-family:{family}")
            # one-line paragraphs are the usual mixed-size ones (titles): size their line;
            # a line holding an object is as tall as the object (not lifted)
            lift = 0.0 if p.objects else self.baseline_lift(base, size, line, largest)
            if lift:
                css.append(f"position:relative;top:{-lift / 100:.2f}pt")
        if last and not p.objects:
            after -= max(line - size, 0)  # the last line's spacing is not counted
        if after:
            css.append(f"margin-bottom:{_pt(after)}")
        marker = self.markers.get(p._list_key) if p._heading() is not None else None
        lead = f'<span class="marker">{html.escape(marker.text)} </span>' if marker else ""
        inner = lead + self.runs(p) + "".join(self.object(o) for o in _objects(p))
        return f'<div class="p"{self.at(p)} style="{";".join(css)}">{inner or "<br>"}</div>'

    def runs(self, p) -> str:
        out = []
        for run, text, target in _linked_pieces(p):
            if run is None and _is_compose(text):
                out.append((target, f'<span class="compose">{html.escape(text.text)}</span>'))
                continue
            if run is None and type(text).__name__.endswith("Equation"):
                out.append((target, self.equation(text)))
                continue
            if run is None:
                self.pending[text.kind].append(text)
                out.append((target, f'<sup class="ref">{text.number})</sup>'))
                continue
            f = run.char_format
            size = f.size * f.relative_size / 100
            css = [f"font-size:{_pt(size)}"]
            family = self.font_family(f)
            if family:
                css.append(f"font-family:{family}")
            space = self.space_adjust(f)
            if space:  # Hancom's space is half the font size, whatever the font's
                css.append(f"word-spacing:{space:.3f}em")
            if f.bold:
                css.append("font-weight:bold")
            if f.italic:
                css.append("font-style:italic")
            lines = []
            if f.underline is Underline.BOTTOM:
                lines.append("underline")
            elif f.underline is Underline.TOP:
                lines.append("overline")
            if f.strike or f.underline is Underline.CENTER:
                lines.append("line-through")
            if lines:
                css.append("text-decoration:" + " ".join(lines))
            if f.color and f.color != "#000000":
                css.append(f"color:{f.color}")
            if f.shade_color:
                css.append(f"background:{f.shade_color}")
            if f.spacing:
                css.append(f"letter-spacing:{f.spacing / 100:g}em")
            if f.superscript or f.subscript:
                css.append(f"vertical-align:{'super' if f.superscript else 'sub'};font-size:70%")
            out.append((target, f'<span style="{";".join(css)}">{html.escape(text)}</span>'))
        return _group_links(out, _html_link).replace("\n", "<br>")

    def object(self, o) -> str:
        kind = type(o).__name__
        if kind.endswith("Table"):
            return self.table(o)  # draws its caption
        if kind.endswith("Picture"):
            body = self.picture(o)
        elif kind.endswith("Equation"):
            body = self.equation(o)
        else:
            body = self.shape(o)
        cap = o.caption
        if not _shown(cap):
            return body
        flow = "column-reverse" if cap.side in ("top", "left") else "column"
        inner = self.paragraphs(cap.paragraphs)
        return (
            f'<span class="obj" style="display:inline-flex;flex-direction:{flow}">'
            f'{body}<span class="caption">{inner}</span></span>'
        )

    def equation(self, eq) -> str:
        """The equation's script in a box of its size (the script is not typeset)."""
        css = f"width:{_pt(eq.width)};height:{_pt(eq.height)};font-size:{_pt(eq.base_size)}"
        if eq.color != "#000000":
            css += f";color:{eq.color}"
        script = html.escape(" ".join(eq.script.split()))
        return f'<span class="obj eq"{self.at(eq)} title="{script}" style="{css}">{script}</span>'

    def picture(self, pic, box: str = "") -> str:
        """``box``: the CSS that places a member of a group (its size and position)."""
        size = box or f"width:{_pt(pic.width)};height:{_pt(pic.height)}"
        cls, ext = self.image_class(pic)
        if cls is None:
            return (
                f'<span class="obj missing"{self.at(pic)} style="{size}">'
                f"그림 ({html.escape(ext)})</span>"
            )
        return f'<span class="obj {cls}"{self.at(pic)} role="img" style="{size}"></span>'

    def shape(self, s) -> str:
        width, height, size = s.width, s.height, ""
        box = s.box  # a member of a group: where (and how big) the group draws it
        if box is not None:
            x, y, width, height = box
            size = f"position:absolute;left:{_pt(x)};top:{_pt(y)};"
        size += f"width:{_pt(width)};height:{_pt(height)}"
        if s.kind == "picture" and s.picture is not None:  # a picture in a group
            return self.picture(s.picture, size)
        if s.kind == "group":
            inner = "".join(self.shape(c) for c in s.children)
            if box is None:
                size += ";position:relative"
            return f'<span class="obj"{self.at(s)} style="{size}">{inner}</span>'
        if s.kind == "line":
            border = _border_css("top", s.line)
            size = size.rsplit(";height:", 1)[0]
            return f'<span class="obj"{self.at(s)} style="{size};{border}"></span>'
        css = [size]
        if s.kind in ("rect", "ellipse"):
            css.append(_border_css("left", s.line).replace("border-left", "border"))
            if s.fill:
                css.append(f"background:{s.fill}")
            if s.kind == "ellipse":
                css.append("border-radius:50%")
        else:
            css.append("border:1px dashed #999")
        inner = ""
        if s.is_text_box:
            inner = self.paragraphs(s.paragraphs)
            css.append("padding:2pt;text-indent:0")
        elif s.kind not in ("rect", "ellipse"):
            inner = f'<span class="missing">{html.escape(s.kind)}</span>'
        return f'<span class="obj"{self.at(s)} style="{";".join(css)}">{inner}</span>'

    def table(self, t) -> str:
        widths = t.col_widths
        cols = "".join(f'<col style="width:{_pt(w)}">' for w in widths)
        rows: dict[int, list] = {}
        for c in t.cells:
            rows.setdefault(c.row, []).append(c)
        out = [f'<table class="t"{self.at(t)} style="width:{_pt(sum(widths))}">']
        cap = t.caption
        if _shown(cap):
            side = "top" if cap.side in ("top", "left") else "bottom"
            out.append(
                f'<caption{self.at(cap)} style="caption-side:{side}">'
                f"{self.paragraphs(cap.paragraphs)}</caption>"
            )
        out.append(f"<colgroup>{cols}</colgroup>")
        for r in range(t.rows):
            out.append("<tr>")
            for c in sorted(rows.get(r, []), key=lambda c: c.col):
                span = (f' rowspan="{c.row_span}"' if c.row_span > 1 else "") + (
                    f' colspan="{c.col_span}"' if c.col_span > 1 else ""
                )
                m, b = c.margin, c.borders
                css = [
                    f"height:{_pt(c.height)}",
                    f"padding:{_pt(m.top)} {_pt(m.right)} {_pt(m.bottom)} {_pt(m.left)}",
                    f"vertical-align:{_VALIGN_CSS.get(c.vertical_align, 'middle')}",
                    *(
                        _border_css(side, getattr(b, side))
                        for side in ("left", "right", "top", "bottom")
                    ),
                ]
                if c.fill:
                    css.append(f"background:{c.fill}")
                out.append(
                    f'<td{span}{self.at(c)} style="{";".join(css)}">'
                    f"{self.paragraphs(c.paragraphs)}</td>"
                )
            out.append("</tr>")
        out.append("</table>")
        return "".join(out)
