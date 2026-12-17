"""Fields of every kind, as they sit in the text: hyperlinks, formulas, dates, click-here …

    for f in doc.iter_field_spans():           # every field, in reading order
        print(f.kind, f.text, f.command)
    for link in doc.hyperlinks:                # kind "HYPERLINK"
        print(link.text, "->", link.target)    # "누리집 -> https://…"

A field is a start mark and an end mark around text (HWP 5: an extended control, code 3,
with a field CTRL_HEADER, up to the next field end, code 4; HWPX: ``hp:fieldBegin`` …
``hp:fieldEnd``). ``kind`` is the HWPX ``type`` name in both formats (``%hlk`` is
``HYPERLINK``, ``%fmu`` ``FORMULA`` …), ``command`` Hancom's command string (HWP 5
CTRL_HEADER, HWPX ``Command`` parameter: the same string). Click-here fields to fill in are
``doc.fields`` (``pyhangeul.forms``); here they come too, read-only, as kind ``CLICK_HERE``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# HWP 5 control id -> HWPX ``type``
FIELD_KINDS = {
    "%clk": "CLICK_HERE",
    "%hlk": "HYPERLINK",
    "%usr": "USER_INFO",
    "%fmu": "FORMULA",
    "%bmk": "BOOKMARK",
    "%dte": "DATE",
    "%ddt": "DOC_DATE",
    "%pat": "PATH",
    "%mmg": "MAILMERGE",
    "%xrf": "CROSSREF",
    "%smr": "SUMMERY",
    "%prv": "PRIVATE_INFO",
    "%toc": "TABLEOFCONTENTS",
    "%%me": "MEMO",
    "%cpr": "PRIVATE_INFO",
    "%unk": "UNKNOWN",
}
# a hyperlink command's second part: what the target is
LINK_CATEGORIES = ("hwp", "url", "email", "external")


def _link_parts(command: str) -> list[str]:
    """A hyperlink command split at its unescaped ";" ("path;category;target;open;"), each
    part unescaped (``\\;`` is a ";" of the path)."""
    return [re.sub(r"\\(.)", r"\1", p) for p in re.split(r"(?<!\\);", command)]


@dataclass(frozen=True, eq=False)
class FieldSpan:
    """One field where it sits: ``paragraph`` holds its start mark, ``start``/``end`` are
    offsets in that paragraph's ``text`` (``end`` is the paragraph's end when the field
    goes on in later paragraphs, ``ends_here`` then False). ``text`` is what the paragraph
    holds between the marks (an untouched click-here field holds its guide)."""

    kind: str
    name: str
    command: str
    paragraph: object = field(repr=False)
    start: int
    end: int
    ends_here: bool = True

    @property
    def text(self) -> str:
        return self.paragraph.text[self.start : self.end]

    # -- hyperlinks -------------------------------------------------------------------------

    @property
    def target(self) -> str:
        """A hyperlink's target as Hancom stores it: a URL (``https://…``), ``mailto:…``,
        a file, or a place in the document; "" for other kinds."""
        return _link_parts(self.command)[0] if self.kind == "HYPERLINK" else ""

    @property
    def link_category(self) -> str:
        """``"url"``, ``"email"``, ``"hwp"`` (a Hancom document or a place in this one) or
        ``"external"``; "" for other kinds."""
        if self.kind != "HYPERLINK":
            return ""
        parts = _link_parts(self.command)
        try:
            return LINK_CATEGORIES[int(parts[1])]
        except (IndexError, ValueError):
            return "url"

    # -- formulas ---------------------------------------------------------------------------

    def _formula_parts(self) -> tuple[str, str, str]:
        formula, _, rest = self.command.partition("??")
        fmt, _, last = rest.partition(";;")
        return formula, fmt, last

    @property
    def formula(self) -> str:
        """A formula field's formula (``=SUM(A1:B1)``); "" for other kinds."""
        return self._formula_parts()[0] if self.kind == "FORMULA" else ""

    @property
    def result_format(self) -> str:
        """A formula's result format (``%g``, ``%g,`` with thousands separators)."""
        return self._formula_parts()[1] if self.kind == "FORMULA" else ""

    @property
    def last_result(self) -> str:
        """The result Hancom computed when it last saved (the text shows it too)."""
        return self._formula_parts()[2] if self.kind == "FORMULA" else ""

    def __repr__(self) -> str:
        return f"<FieldSpan {self.kind} {self.text!r} command={self.command!r}>"


class FieldDocumentMixin:
    """``iter_field_spans`` / ``hyperlinks`` on a document, from each paragraph's
    ``field_spans``."""

    def iter_field_spans(self, kind: str | None = None):
        """Every field in reading order (body, cells, text boxes, notes …: what
        ``iter_paragraphs`` reaches); ``kind``: only that one (``"FORMULA"``)."""
        for p in self.iter_paragraphs():
            for f in p.field_spans:
                if kind is None or f.kind == kind:
                    yield f

    @property
    def hyperlinks(self) -> list[FieldSpan]:
        return list(self.iter_field_spans("HYPERLINK"))
