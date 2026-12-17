"""새 번호로 시작 and 감추기 (``NewNumber``, ``PageHiding``, #85)."""

import lxml.html
import pytest

import pyhangeul
from pyhangeul import NewNumber, PageHiding
from pyhangeul.conversion import convert

from .fixtures import fixture, pair_params

FORMATS = ["hwp", "hwpx"]


def controls(doc) -> list[tuple]:
    return [(p.new_numbers, p.page_hiding) for p in doc.iter_paragraphs()]


@pytest.mark.parametrize("fmt", FORMATS)
def test_read(fmt):
    d = pyhangeul.open(fixture("page_controls", fmt))
    paras = d.sections[0].paragraphs
    assert [p.new_numbers for p in paras] == [[], [NewNumber("PAGE", 5)], []]
    assert [p.page_hiding for p in paras] == [None, None, PageHiding(header=True, page_number=True)]


@pytest.mark.parametrize("fmt", FORMATS)
def test_html_pages_as_hancom_prints_them(fmt):
    """Hancom's PDF of the fixture: "머리 - 1 - 첫 쪽", "머리 - 5 - 둘째 쪽", "셋째 쪽"."""
    page = lxml.html.fromstring(pyhangeul.open(fixture("page_controls", fmt)).to_html())
    sheets = page.xpath("//div[@class='page']")
    margins = [
        [x.text_content() for x in s.xpath(".//div[contains(@class, 'hf')]")] for s in sheets
    ]
    assert margins == [["머리", "- 1 -"], ["머리", "- 5 -"], []]


def test_from_bits():
    assert PageHiding.from_bits(0b100001) == PageHiding(header=True, page_number=True)
    assert PageHiding.from_bits(0b011110) == PageHiding(
        footer=True, master_page=True, border=True, fill=True
    )


@pytest.mark.corpus
@pytest.mark.parametrize("pair", pair_params())
def test_both_formats_read_the_same(pair):
    _, hwp, hwpx = pair
    assert controls(pyhangeul.open(hwp)) == controls(pyhangeul.open(hwpx))


def test_conversion_keeps_them():
    src = pyhangeul.open(fixture("page_controls", "hwp"))
    out = pyhangeul.open(convert(fixture("page_controls", "hwp").read_bytes()).data)
    assert controls(out) == controls(src)
