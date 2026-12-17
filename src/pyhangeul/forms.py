"""Filling in forms (서식 채우기): finding cells and paragraphs by their text, click-here
fields (누름틀) and check boxes.

Most forms Korean offices exchange are Hancom documents with blanks to fill: a label cell
("성명") with an empty cell beside it, a label at the start of a paragraph ("수신  ○○○"),
or a click-here field (누름틀, ``CLICK_HERE``). Labels are matched ignoring white space and
a trailing colon, because forms space them out ("성  명", "성명:").

    form = doc.form()
    form["수신"] = "수신자 참조"          # field named 수신, else the cell after a 수신 cell,
    form["성명"] = "홍길동"               # else the rest of a paragraph starting with 수신
    doc.fields["본문"].value = "…"        # 누름틀 by name
    doc.check("개인정보 수집에 동의함")     # □ → ■ (☐ → ☑, [ ] → [√])

Some forms name the content to write in its place instead of labelling a blank: the
기안문 (별지 제1호서식) says "공개 구분", "기안자  직위(직급) 서명" … are not shown, their
content is written instead. ``form.put`` replaces such a term inside its cell;
``doc.form(style="gongmun")`` does that for the 기안문 terms when assigning:

    form.put("공개 구분", "대국민공개")
    form.put("직위(직급) 서명", "주무관 ○○○", near="검토자")   # the one by 검토자
    gform = doc.form(style="gongmun")
    gform["기안자"] = "주무관 ○○○"        # "기안자  직위(직급) 서명" → "주무관 ○○○"
    gform["발신명"] = "○○부장관"            # the 발신명의 cell (the 비고 says 발신명)

A term only quoted ("공개 구분"의 …, as the form's own 비고 row lists them) is never taken.

Each backend provides ``_click_fields()``: the document's click-here fields as ``Field``
objects with ``name``, ``guide`` and a ``value`` property.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from ._textedit import OBJECT_MARK, check_text

# Unchecked → checked box symbols, as forms write them.
QUOTES = {'"': '"', "“": "”", "‘": "’", "'": "'", "「": "」", "『": "』"}
CHECK_BOXES = (("□", "■"), ("☐", "☑"), ("[ ]", "[√]"), ("[  ]", "[√]"), ("( )", "(√)"))


def normalize(text: str) -> str:
    """A label without white space and a trailing colon ("성  명:" → "성명")."""
    return re.sub(r"\s+", "", text).rstrip(":：")


def _label_pattern(label: str) -> str:
    chars = normalize(label)
    if not chars:
        raise ValueError("empty label")
    return r"\s*".join(re.escape(c) for c in chars)


class FieldBase:
    """A click-here field (누름틀). ``name`` is its field name (may be empty), ``guide``
    the direction text Hancom shows while it is empty (안내문), ``value`` its text."""

    name: str
    guide: str

    def __repr__(self) -> str:
        return f"<Field {self.name!r} value={self.value!r}>"


def parse_guide(command: str) -> str:
    """The ``Direction`` of a click-here command ("Clickhere:set:N:Direction:wstring:K:…")."""
    m = re.search(r"Direction:wstring:(\d+):", command)
    if not m:
        return ""
    start = m.end()
    return command[start : start + int(m.group(1))]


class Fields:
    """Click-here fields in reading order, by name or position."""

    def __init__(self, items: list):
        self._items = items

    def __iter__(self) -> Iterator:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, name) -> bool:
        return any(f.name == name for f in self._items)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._items[key]
        for f in self._items:
            if f.name == key:
                return f
        raise KeyError(f"no field named {key!r}; fields: {self.names}")

    def all(self, name: str) -> list:
        """Every field with this name (a form may repeat one)."""
        return [f for f in self._items if f.name == name]

    @property
    def names(self) -> list[str]:
        return [f.name for f in self._items]

    def __repr__(self) -> str:
        return f"<Fields {self.names}>"


class FormDocumentMixin:
    """Finding and filling on top of ``iter_paragraphs``, ``iter_tables`` and the backend's
    ``_click_fields``."""

    @property
    def fields(self) -> Fields:
        """The document's click-here fields (누름틀), cells and headers included."""
        return Fields(self._click_fields())

    def form(self, style: str | None = None) -> Form:
        """A ``Form`` to fill this document by its labels. ``style="gongmun"`` also knows
        the terms of the 기안문 (별지 제1호서식) that are replaced by their content."""
        return Form(self, style=style)

    def find_cells(self, label: str, *, partial: bool = False) -> list:
        """Cells (nested tables included) whose text is ``label``, ignoring white space;
        with ``partial``, cells whose text contains it (not only inside quotes)."""
        want = normalize(label)
        cells = [c for t in self.iter_tables() for c in t.cells]
        if not partial:
            return [c for c in cells if normalize(c.text) == want]
        return [c for c in cells if _term_spans(c, label)]

    def find_cell(self, label: str, *, partial: bool = False):
        """The first cell whose text is ``label`` (``cell.table``, ``.row``, ``.col``), or None;
        ``partial=True`` also finds "기안자  직위(직급) 서명" by "기안자"."""
        found = self.find_cells(label, partial=partial)
        return found[0] if found else None

    def find_paragraphs(self, text: str) -> list:
        """Paragraphs (cells included) whose text contains ``text``."""
        return [p for p in self.iter_paragraphs() if text in p.text]

    def check(self, label: str, checked: bool = True) -> int:
        """Tick (or, with ``checked=False``, clear) the box next to ``label``: "□ 동의함" or
        "동의함 □" become "■ 동의함" / "동의함 ■" (☐/☑ and [ ]/[√] likewise). Returns how
        many boxes changed; 0 when none was found."""
        rx = re.compile(_label_pattern(label))
        pairs = [(a, b) if checked else (b, a) for a, b in CHECK_BOXES]
        count = 0
        for p in list(self.iter_paragraphs()):
            text = p.flat_text
            edits = []
            for m in rx.finditer(text):
                span = _box_near(text, m.start(), m.end(), pairs)
                if span and not any(a < span[1] and span[0] < b for a, b, _ in edits):
                    edits.append(span)
            if edits:
                p.edit_text(edits)
                count += len(edits)
        return count


def _box_near(text: str, start: int, end: int, pairs) -> tuple[int, int, str] | None:
    """The box right before ``text[start:end]`` (or else right after it), with its
    replacement: (box start, box end, new box)."""
    before = text[:start].rstrip(" \t")
    for old, new in pairs:
        if before.endswith(old):
            return len(before) - len(old), len(before), new
    rest = text[end:]
    at = end + len(rest) - len(rest.lstrip(" \t"))
    for old, new in pairs:
        if text.startswith(old, at):
            return at, at + len(old), new
    return None


def _quoted(text: str, start: int, end: int) -> bool:
    """``text[start:end]`` is in quotes: "공개 구분"의 …"""
    before = text[:start].rstrip()
    after = text[end:].lstrip()
    if not before or not after:
        return False
    return QUOTES.get(before[-1]) == after[0]


def _term_spans(cell, term: str, tail: str | None = None, *, whole: bool = False) -> list[tuple]:
    """(paragraph, start, end) of each unquoted ``term`` in the cell's own paragraphs
    (white space between its characters may vary). With ``tail``, a following ``tail``
    (after white space) is taken in too. ``whole``: not where a letter goes on right after
    it ("발신명" is not taken out of "발신명의")."""
    rx = _label_pattern(term)
    if tail:
        rx += r"(?:[ \t]*" + _label_pattern(tail) + ")?"
    if whole:
        rx += _NO_LETTER_AFTER
    pattern = re.compile(rx)
    out = []
    for p in cell.paragraphs:
        text = p.flat_text
        for m in pattern.finditer(text):
            if not _quoted(text, m.start(), m.end()):
                out.append((p, m.start(), m.end()))
    return out


_NO_LETTER_AFTER = r"(?![0-9A-Za-z\u3131-\u318e\uac00-\ud7a3])"


def _blank_edges(text: str, start: int, end: int, value: str) -> tuple[int, int]:
    """Widen ``text[start:end]`` over the white space a form put before it at the start of
    the paragraph (" 처리과명-…" → the content alone) and after it at the end; with an empty
    value, also over the white space before it at the end ("접수  " + term → "접수")."""
    head = text[:start]
    if not head.strip(" \t"):
        start = 0
    if not text[end:].strip(" \t"):
        end = len(text)
        if not value:
            start = len(head.rstrip(" \t"))
    return start, end


def _distance(a, b) -> float:
    """How far cell ``b`` is from cell ``a``: 0 for the same cell, rows + columns apart in
    the same table, infinite in different tables."""
    if a == b:
        return 0
    if a.table != b.table:
        return float("inf")
    return abs(a.row - b.row) + abs(a.col - b.col)


class Form:
    """Fill a form by its labels (see the module docstring)."""

    def __init__(self, doc, style: str | None = None):
        if style not in (None, "gongmun"):
            raise ValueError(f"style must be None or 'gongmun', not {style!r}")
        self.doc = doc
        self.style = style

    def put(self, term: str, value: str, *, near: str | None = None, tail: str | None = None):
        """Write ``value`` in place of ``term`` inside the cell holding it (white space in
        the term may differ; the term's run format is kept) and return the cell. White
        space before the term at the start of its paragraph and after it at the end goes
        too, so an empty ``value`` leaves the paragraph empty. A term is not taken out of a
        longer word ("발신명" out of "발신명의").

        Occurrences in quotes are skipped (a form's note listing its terms). When several
        cells hold the term, ``near`` picks the one holding (or else closest to a cell
        holding) that text, e.g. ``near="검토자"``. ``tail`` also replaces a text following
        the term (``tail="직위(직급) 서명"``). KeyError when no cell holds it."""
        value = check_text(str(value), "value")
        found = [
            (c, spans) for c in self._cells() if (spans := _term_spans(c, term, tail, whole=True))
        ]
        if not found:
            raise KeyError(f"no cell holds {term!r}")
        if near is not None:
            anchors = self.doc.find_cells(near, partial=True)
            if not anchors:
                raise KeyError(f"no cell holds {near!r}")
            found.sort(key=lambda f: min(_distance(a, f[0]) for a in anchors))
        cell, spans = found[0]
        p, a, b = spans[0]
        a, b = _blank_edges(p.flat_text, a, b, value)
        if a < b or value:
            p.edit_text([(a, b, value)])
        return cell

    def _cells(self) -> list:
        return [c for t in self.doc.iter_tables() for c in t.cells]

    def cell_after(self, label: str):
        """The cell right of the cell labelled ``label`` (after its merged columns)."""
        c = self.doc.find_cell(label)
        if c is None:
            raise KeyError(f"no cell labelled {label!r}")
        t = c.table
        col = c.col + c.col_span
        if col >= t.cols:
            raise KeyError(f"nothing right of the cell labelled {label!r}")
        return t.cell(c.row, col)

    def cell_below(self, label: str):
        """The cell under the cell labelled ``label`` (after its merged rows)."""
        c = self.doc.find_cell(label)
        if c is None:
            raise KeyError(f"no cell labelled {label!r}")
        t = c.table
        row = c.row + c.row_span
        if row >= t.rows:
            raise KeyError(f"nothing below the cell labelled {label!r}")
        return t.cell(row, c.col)

    def _value_cell(self, label: str):
        try:
            return self.cell_after(label)
        except KeyError:
            return None

    def label_paragraph(self, label: str):
        """(paragraph, start, end) of the text after ``label`` in the first paragraph that
        starts with it (white space and a colon after the label are skipped)."""
        rx = re.compile(r"^\s*" + _label_pattern(label) + r"[ \t]*[:：]?[ \t]*")
        for p in self.doc.iter_paragraphs():
            text = p.flat_text
            m = rx.match(text)
            if not m:
                continue
            end = text.find(OBJECT_MARK, m.end())
            end = len(text) if end < 0 else end
            while end > m.end() and text[end - 1] in "\r\n":
                end -= 1
            return p, m.end(), end
        return None

    def __getitem__(self, label: str) -> str:
        if label in self.doc.fields:
            return self.doc.fields[label].value
        cell = self._value_cell(label)
        if cell is not None:
            return cell.text
        found = self.label_paragraph(label)
        if found is None:
            raise KeyError(f"no field, cell or paragraph labelled {label!r}")
        p, a, b = found
        return p.flat_text[a:b]

    def __setitem__(self, label: str, value: str) -> None:
        value = check_text(str(value), "value")
        if self.style == "gongmun" and self._put_gongmun(label, value):
            return
        if label in self.doc.fields:
            for f in self.doc.fields.all(label):
                f.value = value
            return
        cell = self._value_cell(label)
        if cell is not None:
            cell.text = value
            return
        found = self.label_paragraph(label)
        if found is None:
            raise KeyError(f"no field, cell or paragraph labelled {label!r}")
        p, a, b = found
        text = p.flat_text
        if a > 0 and not text[a - 1].isspace():
            value = " " + value  # "수신" alone: keep a space between label and value
        p.edit_text([(a, b, value)])

    def _put_gongmun(self, label: str, value: str) -> bool:
        """The 기안문 rules (see ``gongmun.DRAFT_TERMS``); False when ``label`` is not one
        of its terms or no cell holds it."""
        from .gongmun import DRAFT_LABELS, DRAFT_ROLES, DRAFT_TERMS, PHONES, SIGN, phone_in_form

        key = normalize(label)
        if key in PHONES:
            return any(phone_in_form(self, name, value) for name in PHONES[key])
        tail = SIGN if key in {normalize(t) for t in DRAFT_ROLES} else None
        if key in DRAFT_LABELS:
            terms = DRAFT_LABELS[key]
        elif key in {normalize(t) for t in DRAFT_TERMS}:
            terms = (label,)
        else:
            return False
        for term in terms:
            try:
                self.put(term, value, tail=tail)
            except KeyError:
                continue
            return True
        return False
