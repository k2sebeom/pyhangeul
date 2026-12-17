"""Fields of every kind (``pyhangeul.fields``): hyperlinks (#82), formulas and others (#86)."""

import lxml.html
import pytest

import pyhangeul
from pyhangeul.conversion import convert

from .fixtures import fixture, pair_params

FORMATS = ["hwp", "hwpx"]


def spans(doc) -> list[tuple]:
    return [(f.kind, f.name, f.command, f.text, f.ends_here) for f in doc.iter_field_spans()]


@pytest.mark.parametrize("fmt", FORMATS)
def test_hyperlinks(fmt):
    d = pyhangeul.open(fixture("hyperlinks", fmt))
    links = d.hyperlinks
    assert [(x.text, x.target, x.link_category) for x in links] == [
        ("누리집", "https://example.com/a", "url"),
        ("메일 주소", "mailto:someone@example.com", "email"),
    ]
    first = links[0]
    assert first.paragraph.text[first.start : first.end] == "누리집" and first.start == 2
    assert first.formula == "" and links[1].ends_here


@pytest.mark.parametrize("fmt", FORMATS)
def test_hyperlinks_render(fmt):
    d = pyhangeul.open(fixture("hyperlinks", fmt))
    md = d.to_markdown()
    assert "앞 [누리집](https://example.com/a) 뒤" in md
    assert "메일 [메일 주소](mailto:someone@example.com)" in md
    page = lxml.html.fromstring(d.to_html())
    assert [(a.get("href"), a.text_content()) for a in page.xpath("//a[@href]")] == [
        ("https://example.com/a", "누리집"),
        ("mailto:someone@example.com", "메일 주소"),
    ]


@pytest.mark.parametrize("fmt", FORMATS)
def test_formula(fmt):
    d = pyhangeul.open(fixture("formula", fmt))
    (f,) = d.iter_field_spans()
    assert (f.kind, f.text, f.formula, f.result_format, f.last_result) == (
        "FORMULA",
        "3",
        "=SUM(A1:B1)",
        "%g",
        "3",
    )
    assert f.target == "" and list(d.iter_field_spans("HYPERLINK")) == []
    assert f.paragraph.text == "3"  # in the third cell


@pytest.mark.parametrize("fmt", FORMATS)
def test_click_here_fields_come_too(fmt):
    d = pyhangeul.open(fixture("fields", fmt))
    found = list(d.iter_field_spans("CLICK_HERE"))
    assert [f.name for f in found] == d.fields.names and found


def test_links_in_html_cells_of_markdown_are_anchors():
    """A merged table is HTML in Markdown (``plain``): its links are ``<a href>`` there."""
    d = pyhangeul.open(fixture("hyperlinks", "hwpx"))
    para = d.paragraphs[0]
    assert "<a " not in d.to_markdown()
    assert d.to_markdown().count("](") == 2
    from pyhangeul.render import _Markdown

    assert _Markdown(d, "omit").plain(para) == '앞 <a href="https://example.com/a">누리집</a> 뒤'


@pytest.mark.corpus
@pytest.mark.parametrize("pair", pair_params())
def test_both_formats_read_the_same_fields(pair):
    _, hwp, hwpx = pair
    assert spans(pyhangeul.open(hwp)) == spans(pyhangeul.open(hwpx))


@pytest.mark.corpus
@pytest.mark.parametrize("pair", pair_params())
def test_conversion_keeps_the_fields(pair):
    _, hwp, _ = pair
    src = pyhangeul.open(hwp)
    if not spans(src):
        pytest.skip("no fields")
    try:
        result = convert(hwp.read_bytes())
    except pyhangeul.UnsupportedFileError:
        pytest.skip("unsupported")
    assert spans(pyhangeul.open(result.data)) == spans(src)
