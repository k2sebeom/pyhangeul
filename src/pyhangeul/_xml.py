"""XML backend (lxml).

Benchmarked on the HWPX corpus (1,873 parts, 98 MB):

=============  =========  ======
step           xml.etree  lxml
=============  =========  ======
parse          2.8 s      1.9 s
walk           0.2 s      0.8 s
serialize      6.3 s      0.8 s
=============  =========  ======

lxml wins for the read-modify-write cycle and, unlike ``xml.etree``, keeps the
original namespace prefixes and declarations (Hancom declares every namespace
on every part root). All XML access goes through this module.
"""

from __future__ import annotations

from lxml import etree

Element = etree._Element
ParseError = etree.XMLSyntaxError

# No DTDs, no entity expansion, no network: HWPX input is untrusted.
_PARSER = etree.XMLParser(
    resolve_entities=False, no_network=True, huge_tree=True, remove_blank_text=False
)

# Hancom writes exactly this declaration (note the space before '?>').
DECLARATION = b'<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'


def fromstring(data: bytes) -> Element:
    return etree.fromstring(data, _PARSER)


def tostring(root: Element) -> bytes:
    return DECLARATION + etree.tostring(root, encoding="UTF-8")


def localname(tag) -> str:
    """'{ns}name' -> 'name'; comments / processing instructions -> ''."""
    return tag.rpartition("}")[2] if isinstance(tag, str) else ""


def children(el: Element, name: str) -> list[Element]:
    return [c for c in el if localname(c.tag) == name]


def child(el: Element, name: str) -> Element | None:
    return next((c for c in el if localname(c.tag) == name), None)
