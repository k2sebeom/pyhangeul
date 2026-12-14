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

Each backend provides ``_click_fields()``: the document's click-here fields as ``Field``
objects with ``name``, ``guide`` and a ``value`` property.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from ._textedit import OBJECT_MARK

# Unchecked → checked box symbols, as forms write them.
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

    def form(self) -> Form:
        return Form(self)

    def find_cells(self, label: str) -> list:
        """Cells (nested tables included) whose text is ``label``, ignoring white space."""
        want = normalize(label)
        return [c for t in self.iter_tables() for c in t.cells if normalize(c.text) == want]

    def find_cell(self, label: str):
        """The first cell whose text is ``label`` (``cell.table``, ``.row``, ``.col``), or None."""
        found = self.find_cells(label)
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


class Form:
    """Fill a form by its labels (see the module docstring)."""

    def __init__(self, doc):
        self.doc = doc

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
        value = str(value)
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
