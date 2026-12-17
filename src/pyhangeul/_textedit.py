"""Editing a paragraph's text across run boundaries, keeping each run's format.

A backend describes its paragraph as *pieces*, in reading order:

* ``Text(s)`` — characters of one run (an HWP 5 text token, an HWPX ``hp:t`` text or tail);
* ``Soft(ch)`` — a tab or line break (``"\\t"``/``"\\n"``), which an edit may remove;
* ``Hard()`` — anything else (an object, a field mark, a section definition …); edits
  never touch or cross it.

``flat(pieces)`` is the text an edit is located in (``Hard`` reads as U+FFFC).
``apply(pieces, edits)`` replaces flat ranges: the new text goes into the run the range
starts in (or the one before it), later characters of the range are taken out of their
runs, and soft breaks inside it disappear. The backend then writes the pieces back.
"""

from __future__ import annotations

from dataclasses import dataclass

OBJECT_MARK = "\ufffc"


def check_text(value, name: str = "text"):
    """``value`` if it is text a document can hold, checked before anything is changed.

    TypeError when it is not a ``str`` (``None`` passes: no text); ValueError when it holds a
    surrogate code point (``"\\udc80"``, as ``errors="surrogateescape"`` decodes a stray byte),
    which neither UTF-16 (HWP 5) nor UTF-8 (HWPX) can store."""
    if value is None:
        return value
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a str, not {type(value).__name__}")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as e:
        raise ValueError(
            f"{name} contains a lone surrogate U+{ord(value[e.start]):04X} at {e.start}"
        ) from None
    return value


@dataclass
class Text:
    text: str
    ref: object = None  # backend handle


@dataclass
class Soft:
    char: str
    ref: object = None
    deleted: bool = False


@dataclass
class Hard:
    ref: object = None


Piece = Text | Soft | Hard


def flat(pieces: list[Piece]) -> str:
    out = []
    for p in pieces:
        out.append(
            p.text if isinstance(p, Text) else p.char if isinstance(p, Soft) else OBJECT_MARK
        )
    return "".join(out)


def _spans(pieces: list[Piece]) -> list[tuple[int, int]]:
    """Flat [start, end) of each piece."""
    out, pos = [], 0
    for p in pieces:
        n = len(p.text) if isinstance(p, Text) else 1
        out.append((pos, pos + n))
        pos += n
    return out


def apply(pieces: list[Piece], edits: list[tuple[int, int, str]]) -> None:
    """Apply non-overlapping ``(start, end, new)`` edits of the flat text, in place."""
    for start, end, new in sorted(edits, reverse=True):
        _apply_one(pieces, start, end, new)


def _home(pieces: list[Piece], spans, start: int, end: int) -> int:
    """The text piece that receives an edit's new text: the one ``start`` is in, else the
    one ending at ``start`` (the run before), else the first one inside the range."""
    texts = [i for i, p in enumerate(pieces) if isinstance(p, Text)]
    if start == end:  # an insertion takes the format of the text before it
        before = [i for i in texts if spans[i][0] < start <= spans[i][1]]
        if before:
            return before[-1]
    for i in texts:
        a, b = spans[i]
        if a <= start < b:
            return i
    before = [i for i in texts if spans[i][1] == start]
    if before:
        return before[-1]
    inside = [i for i in texts if start <= spans[i][0] <= end]
    if inside:
        return inside[0]
    raise ValueError("no text run next to the edited range to hold the new text")


def _apply_one(pieces: list[Piece], start: int, end: int, new: str) -> None:
    if OBJECT_MARK in flat(pieces)[start:end]:
        raise ValueError("an edit cannot cross an object or field mark")
    spans = _spans(pieces)
    home = _home(pieces, spans, start, end)
    for i, (a, b) in enumerate(spans):
        p = pieces[i]
        if isinstance(p, Text):
            lo = min(max(start - a, 0), len(p.text))
            hi = min(max(end - a, lo), len(p.text))
            if i == home:
                p.text = p.text[:lo] + new + p.text[hi:]
            elif hi > lo:
                p.text = p.text[:lo] + p.text[hi:]
        elif isinstance(p, Soft) and start <= a and b <= end:
            p.deleted = True


def find_all(text: str, old: str) -> list[tuple[int, int]]:
    """Non-overlapping occurrences of ``old`` that don't contain an object mark."""
    out, i = [], 0
    while old:
        i = text.find(old, i)
        if i < 0:
            break
        out.append((i, i + len(old)))
        i += len(old)
    return out


class TextEditMixin:
    """``replace`` and ranged edits on a paragraph, on top of the backend's ``_pieces()``
    (returns an opaque state and the pieces) and ``_write_pieces(state, pieces)``."""

    @property
    def flat_text(self) -> str:
        """The paragraph's text with each object or field mark as U+FFFC."""
        return flat(self._pieces()[1])

    def edit_text(self, edits: list[tuple[int, int, str]]) -> None:
        """Replace ``(start, end, new)`` ranges of ``flat_text`` keeping each run's format
        (new text takes the format of the run where its range starts)."""
        if not edits:
            return
        for _, _, new in edits:
            check_text(new, "new")
        state, pieces = self._pieces()
        apply(pieces, edits)
        self._write_pieces(state, pieces)

    def replace(self, old: str, new: str) -> int:
        """Replace ``old`` with ``new``, also where ``old`` spans runs with different formats
        (the new text takes the format of the first run). Returns the count."""
        check_text(new, "new")
        if not old:
            raise ValueError("old must not be empty")
        state, pieces = self._pieces()
        found = find_all(flat(pieces), old)
        if found:
            apply(pieces, [(a, b, new) for a, b in found])
            self._write_pieces(state, pieces)
        return len(found)
