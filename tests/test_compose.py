"""글자 겹치기 (``pyhangeul.compose``, #84)."""

import io
import re
import zipfile

import lxml.html
import pytest

import pyhangeul
from pyhangeul.compose import hwpx_chars, unicode_text
from pyhangeul.conversion import convert

from .fixtures import fixture

FORMATS = ["hwp", "hwpx"]
# what Hancom made (fixture recipe ``compose``): chars, shape, overlap, text
EXPECTED = [
    ("21", "SHAPE_CIRCLE", False, "㉑"),
    ("가", "SHAPE_CIRCLE", False, "㉮"),
    ("3", "SHAPE_REVERSAL_CIRCLE", False, "❸"),
    ("가", "SHAPE_TRIANGLE", False, "가"),
    ("\U000f028a\U000f0294", "CHAR", True, "㉒"),
]


@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_composes_read_alike(fmt):
    d = pyhangeul.open(fixture("compose", fmt))
    found = [(c, p) for p in d.paragraphs for c in p.composes]
    assert [(c.chars, c.shape, c.overlap, c.text) for c, _ in found] == EXPECTED
    for c, p in found:  # it sits after the label: "원 21: " …
        assert p.text[: c.offset].endswith(": ") and p.text[c.offset :] == " 뒤"


@pytest.mark.parametrize("fmt", FORMATS)
def test_composes_render(fmt):
    d = pyhangeul.open(fixture("compose", fmt))
    md = d.to_markdown()
    labels = ["원 21", "원 가", "반전 3", "삼각 가", "반원 22"]
    for label, (_, _, _, text) in zip(labels, EXPECTED, strict=True):
        assert f"{label}: {text} 뒤" in md
    page = lxml.html.fromstring(d.to_html())
    assert [s.text for s in page.xpath("//span[@class='compose']")] == [e[3] for e in EXPECTED]


def test_conversion_writes_what_hancom_writes():
    """HWP 5 → HWPX: ``composeText`` as Hancom's own HWPX (half-circle digits become "21",
    the shape glyph goes, "❸" is "3")."""

    def composes(data: bytes) -> list[str]:
        xml = zipfile.ZipFile(io.BytesIO(data)).read("Contents/section0.xml").decode()
        return re.findall(r"<hp:compose [^>]*>", xml)

    ours = composes(convert(fixture("compose", "hwp").read_bytes()).data)
    assert ours == composes(fixture("compose", "hwpx").read_bytes())


@pytest.mark.parametrize(
    ("text", "shape", "want"),
    [
        ("\U000f028a\U000f0293", 1, "21"),  # a circle's digits as halves
        ("◯가", 1, "가"),
        ("△가", 5, "가"),
        ("❸", 2, "3"),
        ("◯①", 1, "1"),
        ("　abc", 0, "abc"),
        ("\U000f028a\U000f0294", 0, "\U000f028a\U000f0294"),  # typed: kept
    ],
)
def test_hwp5_text_as_hwpx(text, shape, want):
    assert hwpx_chars(text, shape) == want


@pytest.mark.parametrize(
    ("chars", "shape", "want"),
    [
        ("0", "SHAPE_CIRCLE", "⓪"),
        ("20", "SHAPE_CIRCLE", "⑳"),
        ("35", "SHAPE_CIRCLE", "㉟"),
        ("50", "SHAPE_CIRCLE", "㊿"),
        ("51", "SHAPE_CIRCLE", "51"),  # no such character: the letters
        ("b", "SHAPE_CIRCLE", "ⓑ"),
        ("ㅎ", "SHAPE_CIRCLE", "㉭"),
        ("하", "SHAPE_CIRCLE", "㉻"),
        ("11", "SHAPE_REVERSAL_CIRCLE", "⓫"),
        ("\U000f029c\U000f02a7", "CHAR", "❶"),  # filled halves 0|1
        ("\U000f0289\U000f0292", "CHAR", "⑩"),
        ("\U000f028a\U000f028b", "CHAR", "23"),  # two left halves: no number
        ("AB", "CHAR", "AB"),
    ],
)
def test_unicode_text(chars, shape, want):
    assert unicode_text(chars, shape) == want
