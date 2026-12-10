"""XML backend.

Benchmarked on the HWPX corpus (1,873 parts, 98 MB): for reading, stdlib
``xml.etree`` (parse 2.8s + walk 0.2s) is on par with lxml (1.9s + 0.8s), so the
reader uses the standard library and has no third-party dependency. All XML
access goes through this module so the backend can be swapped in one place.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

Element = ET.Element
ParseError = ET.ParseError


def fromstring(data: bytes) -> ET.Element:
    return ET.fromstring(data)


def localname(tag: str) -> str:
    """'{ns}name' -> 'name'."""
    return tag.rpartition("}")[2]
