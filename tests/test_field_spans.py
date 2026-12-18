"""Fields of every kind (``pyhangeul.fields``): hyperlinks (#82), formulas and others (#86)."""

import lxml.html
import pytest

import pyhangeul
from pyhangeul.conversion import convert

from .fixtures import fixture, pair_params
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open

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


# -- editing text around fields (#92) ---------------------------------------------------------


def reopen(doc):
    data = doc.to_bytes()
    independent_open("hwp" if doc.format == "hwp5" else "hwpx", data)
    again = pyhangeul.open(data)
    assert again.validate() == []
    return again


def link_spans(doc) -> list[tuple]:
    return [(f.paragraph.text, f.text, f.target) for f in doc.hyperlinks]


MAIL = ("메일 메일 주소", "메일 주소", "mailto:someone@example.com")


@pytest.mark.parametrize("fmt", FORMATS)
def test_paragraph_text_drops_the_link_it_overwrites(fmt):
    """As when the paragraph is overtyped in Hancom: the link goes with its text, in both
    formats (HWPX made the whole paragraph the link, HWP 5 left an empty one)."""
    d = pyhangeul.open(fixture("hyperlinks", fmt))
    d.paragraphs[0].text = "앞 누리집 뒤끝"
    d = reopen(d)
    assert d.paragraphs[0].text == "앞 누리집 뒤끝"
    assert d.paragraphs[0].field_spans == []
    assert link_spans(d) == [MAIL]
    assert d.to_markdown().splitlines()[0] == "앞 누리집 뒤끝"


@pytest.mark.parametrize("fmt", FORMATS)
def test_paragraph_text_drops_click_here_fields(fmt):
    d = pyhangeul.open(fixture("fields", fmt))
    d.paragraphs[0].text = "성명 없음"
    d = reopen(d)
    assert d.paragraphs[0].text == "성명 없음"
    assert "이름" not in d.fields.names and "빈칸" in d.fields.names


@pytest.mark.parametrize("fmt", FORMATS)
def test_paragraph_text_keeps_a_memo(fmt):
    d = pyhangeul.open(fixture("memo", fmt))
    p = next(q for q in d.paragraphs if q.text == "메모 달 글")
    p.text = "새 글"
    d = reopen(d)
    p = next(q for q in d.paragraphs if q.text == "새 글")
    assert [(f.kind, f.text) for f in p.field_spans] == [("MEMO", "")]


@pytest.mark.parametrize("fmt", FORMATS)
def test_extract_text_leaves_memo_contents_out(fmt):
    # Hancom's own text export (GetTextFile) leaves the memo out of both saves too (#96)
    expected = "앞 문단\n메모 달 글\n뒤 문단"
    path = fixture("memo", fmt)
    assert pyhangeul.extract_text(path) == expected
    assert pyhangeul.extract_text(path, markers=True) == expected
    assert pyhangeul.open(path).text == expected


@pytest.mark.parametrize("fmt", FORMATS)
def test_run_text_stays_on_its_side_of_the_link(fmt):
    d = pyhangeul.open(fixture("hyperlinks", fmt))
    p = d.paragraphs[0]
    by_text = {r.text: r for r in p.runs}
    by_text["앞 "].text = "앞앞 "
    by_text = {r.text: r for r in p.runs}
    by_text["누리집"].text = "링크"
    by_text = {r.text: r for r in p.runs}
    by_text[" 뒤"].text = " 뒤뒤"
    d = reopen(d)
    assert link_spans(d) == [("앞앞 링크 뒤뒤", "링크", "https://example.com/a"), MAIL]


def test_both_formats_edit_links_alike():
    got = []
    for fmt in FORMATS:
        d = pyhangeul.open(fixture("hyperlinks", fmt))
        d.paragraphs[0].text = "새 글"
        d.paragraphs[1].runs[0].text = "전자"
        got.append((d.text, spans(d)))
    assert got[0] == got[1]


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_reads_links_after_text_edits(fmt, tmp_path):
    d = pyhangeul.open(fixture("hyperlinks", fmt))
    d.paragraphs[0].text = "앞 누리집 뒤끝"
    d.paragraphs[1].runs[0].text = "전자메일 "
    path = tmp_path / f"links.{fmt}"
    d.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    for saved in (got.hwp, got.hwpx):
        assert link_spans(saved) == [
            ("전자메일 메일 주소", "메일 주소", "mailto:someone@example.com")
        ]


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_keeps_the_memo_of_an_overwritten_paragraph(fmt, tmp_path):
    d = pyhangeul.open(fixture("memo", fmt))
    next(q for q in d.paragraphs if q.text == "메모 달 글").text = "새 글"
    path = tmp_path / f"memo.{fmt}"
    d.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    for saved in (got.hwp, got.hwpx):
        p = next(q for q in saved.paragraphs if q.text == "새 글")
        assert [f.kind for f in p.field_spans] == ["MEMO"]
