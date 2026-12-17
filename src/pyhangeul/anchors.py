"""Anchors: a path to each paragraph, table, cell, picture and drawing object (#81).

    html = doc.to_html(anchors=True)      # <div class="p" data-pyh-anchor="s0/p12"> …
    doc.anchor_of(doc.paragraphs[12])     # "s0/p12"
    doc.resolve("s0/p14/t0/r1c2/p0")      # the first paragraph of that cell

Grammar: a root, then steps.

- roots: ``s{i}`` section i (body text), ``h{i}`` / ``f{i}`` the i-th header / footer of the
  document (``doc.headers``, ``doc.footers``), ``n{i}`` / ``e{i}`` the i-th footnote /
  endnote in reading order (body, cells, text boxes, headers …, a note in a note after it)
- ``p{j}``: the j-th paragraph of the list above (a section, a cell, a text box, a caption,
  a header, a note)
- in a paragraph, its objects by kind, each counted on its own: ``t{k}`` table, ``g{k}``
  picture, ``q{k}`` equation, ``x{k}`` drawing object (text box, rectangle, chart, group …;
  a group's members are ``x{m}`` under it)
- ``r{row}c{col}``: a table's cell (a merged cell by its top left grid position), ``cap``:
  an object's caption

So ``s0/p14/t0/r1c2/p0`` is the first paragraph of cell (1, 2) of the first table in
paragraph 14 of the first section. HWP 5 and HWPX give the same anchors for the same
document (both are built on the read API they share).

``to_html(anchors=True)`` puts each anchor in a ``data-pyh-anchor`` attribute: paragraphs
(``div.p``), tables, cells, captions, pictures, equations and drawing objects; a header or
footer, drawn on every sheet, carries its anchors on each. ``to_markdown(anchors=True)``
writes ``<!-- anchor -->`` before each block of the body text (paragraphs and the tables,
pictures and text boxes they hold; not inside table cells or notes, where a comment would
break the Markdown). Without ``anchors`` both are as they were.

An anchor is a position in the document as it is now: inserting or deleting a paragraph
changes the anchors after it. ``to_html``, ``to_markdown``, ``anchor_of`` and ``resolve``
agree for one state of the document.
"""

from __future__ import annotations

from collections.abc import Iterator

# what an object wraps (the same Python object while the document is unchanged), in the
# order to look for it: HWP 5 records and HWPX lxml elements
_WRAPS = ("record", "list_header", "sc", "element", "ctrl", "head")


def _wrapped(obj):
    attrs = vars(obj) if hasattr(obj, "__dict__") else {}
    for name in _WRAPS:
        v = attrs.get(name)
        if v is not None:
            return v
    return obj


def _letter(obj) -> str:
    kind = type(obj).__name__
    if kind.endswith("Table"):
        return "t"
    if kind.endswith("Picture"):
        return "g"
    if kind.endswith("Equation"):
        return "q"
    return "x"


def walk(doc) -> Iterator[tuple[str, object]]:
    """Every anchored object of ``doc`` with its anchor, in reading order."""
    notes: list = []
    for i, s in enumerate(doc.sections):
        yield from _paragraphs(s.paragraphs, f"s{i}", notes)
    for root, items in (("h", doc.headers), ("f", doc.footers)):
        for i, x in enumerate(items):
            yield f"{root}{i}", x
            yield from _paragraphs(x.paragraphs, f"{root}{i}", notes)
    count = {"footnote": 0, "endnote": 0}
    done = 0
    while done < len(notes):  # a note may hold notes
        note = notes[done]
        done += 1
        root = "n" if note.kind == "footnote" else "e"
        anchor = f"{root}{count[note.kind]}"
        count[note.kind] += 1
        yield anchor, note
        yield from _paragraphs(note.paragraphs, anchor, notes)


def _paragraphs(paras, base: str, notes: list) -> Iterator[tuple[str, object]]:
    for j, p in enumerate(paras):
        here = f"{base}/p{j}"
        yield here, p
        notes += p.notes
        counts: dict[str, int] = {}
        for o in p.objects:
            letter = _letter(o)
            k = counts.get(letter, 0)
            counts[letter] = k + 1
            yield from _object(o, f"{here}/{letter}{k}", notes)


def _object(o, here: str, notes: list) -> Iterator[tuple[str, object]]:
    yield here, o
    letter = _letter(o)
    if letter == "t":
        for c in o.cells:
            at = f"{here}/r{c.row}c{c.col}"
            yield at, c
            yield from _paragraphs(c.paragraphs, at, notes)
    elif letter == "x":
        if o.is_text_box:
            yield from _paragraphs(o.paragraphs, here, notes)
        for m, child in enumerate(getattr(o, "children", None) or []):
            yield from _object(child, f"{here}/x{m}", notes)
    cap = getattr(o, "caption", None)
    if cap is not None:
        yield f"{here}/cap", cap
        yield from _paragraphs(cap.paragraphs, f"{here}/cap", notes)


class Anchors:
    """The anchors of one document state: object → anchor (by what it wraps)."""

    def __init__(self, doc):
        self._by_id: dict[int, str] = {}
        self._keep: list = []  # the wrapped objects, alive so their ids stay theirs
        for anchor, obj in walk(doc):
            w = _wrapped(obj)
            self._keep.append(w)
            self._by_id.setdefault(id(w), anchor)

    def get(self, obj) -> str | None:
        return self._by_id.get(id(_wrapped(obj)))


class AnchorMixin:
    """``anchor_of`` / ``resolve`` on a document."""

    def anchor_of(self, obj) -> str:
        """``obj``'s anchor (a paragraph, table, cell, picture, shape, caption, header,
        footer or note of this document); ``KeyError`` if it is not in it."""
        found = Anchors(self).get(obj)
        if found is None:
            raise KeyError(f"{obj!r} is not in this document")
        return found

    def resolve(self, anchor: str):
        """The object at ``anchor`` (see ``pyhangeul.anchors``); ``KeyError`` if none."""
        for a, obj in walk(self):
            if a == anchor:
                return obj
        raise KeyError(f"no object at anchor {anchor!r}")
