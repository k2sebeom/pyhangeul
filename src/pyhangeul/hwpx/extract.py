"""Plain-text extraction from HWPX section XML."""

from __future__ import annotations

from collections.abc import Iterator

from .._xml import Element, localname
from .package import HwpxPackage

# Elements that may appear inside <hp:t> (mixed content) and their text.
# Hancom spells the (soft) hyphen "hypen"; the OWPML schema "hyphen" (#63).
_INLINE_TEXT = {
    "tab": "\t", "lineBreak": "\n", "nbSpace": " ", "fwSpace": " ",
    "hypen": "\u00ad", "hyphen": "\u00ad",
}  # fmt: skip


def _t_text(t: Element) -> str:
    out = [t.text or ""]
    for c in t:
        out.append(_INLINE_TEXT.get(localname(c.tag), ""))
        out.append(c.tail or "")
    return "".join(out)


def paragraph_lines(el: Element) -> Iterator[str]:
    """Yield the text of every <hp:p> below ``el``, depth-first.

    Paragraphs nested in a run's objects (tables, text boxes, …) follow the
    paragraph that contains them, mirroring the HWP 5 extractor. Memo bodies (the
    paragraphs inside a MEMO ``<hp:fieldBegin>``) are annotations and left out, as HWP 5
    keeps them in the section's memo list and Hancom's own text export drops them (#96).
    """
    for c in el:
        if localname(c.tag) == "p":
            nested = []
            parts = []
            for run in c:
                if localname(run.tag) != "run":
                    continue
                for item in run:
                    if localname(item.tag) == "t":
                        parts.append(_t_text(item))
                    else:
                        nested.append(item)
            yield "".join(parts)
            for item in nested:
                yield from paragraph_lines(item)
        elif localname(c.tag) == "fieldBegin" and c.get("type") == "MEMO":
            continue
        else:
            yield from paragraph_lines(c)


def extract_text(pkg: HwpxPackage) -> str:
    return "\n".join(line for name in pkg.section_names for line in paragraph_lines(pkg.xml(name)))
