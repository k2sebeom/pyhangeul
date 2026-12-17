"""to_markdown leaves nothing out (#49): every paragraph read straight from the file
(``tests/textcheck.py``, independent of pyhangeul's model) is in the Markdown, and body
paragraphs come in order; every table and picture is there. Headers, footers, master
pages, hidden comments and memos are left out on purpose."""

import pytest

import pyhangeul

from .corpus import hwp_files, hwpx_files, params
from .fixtures import fixture
from .test_examples import NAMES, _load
from .test_render import _with_footnote, png, sample
from .textcheck import (
    SourceParagraph,
    Unreadable,
    markdown_objects,
    missing,
    rendered,
    source_objects,
    source_paragraphs,
)

FORMATS = ("hwp", "hwpx")

KNOWN: dict[str, str] = {}  # fixture name: why its Markdown misses text


def check(data: bytes, md: str) -> None:
    report = missing(source_paragraphs(data), md)
    assert report.missing == [], f"not in the Markdown: {report.missing[:5]}"
    assert report.out_of_order == [], f"out of order: {report.out_of_order[:5]}"
    assert markdown_objects(md) == source_objects(data)  # every table and picture


def test_missing_reports_what_is_left_out():
    paras = [SourceParagraph("첫 문단", True), SourceParagraph("둘째", True)]
    assert missing(paras, "첫 문단\n\n둘째\n").missing == []
    assert missing(paras, "첫 문단\n").missing == ["둘째"]
    assert missing(paras, "둘째\n\n첫 문단\n").out_of_order == ["둘째"]
    # Markdown escapes, emphasis and note references do not count
    plain = [SourceParagraph("~~~ a*b [1]", True)]
    assert missing(plain, r"\~\~\~ **a\*b** \[1\][^1]").missing == []


def test_missing_reads_html_tables_as_a_reader_does():
    """In an HTML table "~~" is text, not strike out, and a backtick after a nested table is
    no code span (backticks there are text): neither may report a paragraph missing (#69)."""
    paras = [SourceParagraph("(‘09.4~~12)", False), SourceParagraph("뒤 `가` 끝", False)]
    md = (
        "<table><tr><td>(‘09.4~~12)</td><td><table><tr><td>안</td></tr></table>"
        "뒤 `가` 끝</td></tr></table>\n\n`x`\n"
    )
    assert missing(paras, md).missing == []
    assert markdown_objects(md).equations == 1  # only the code span outside the table


@pytest.mark.parametrize("fmt", FORMATS)
def test_html_table_text_with_markdown_signs_is_complete(fmt):
    """A merged table (written as HTML) holding "~~", a nested table and a backtick (#69)."""
    d = pyhangeul.new(fmt)
    t = d.add_table(2, 2)
    t.merge(0, 0, 1, 0)
    t.cell(0, 0).paragraphs[0].text = "(‘09.4~~12)"
    outer = t.cell(0, 1)
    outer.add_table(1, 1).cell(0, 0).paragraphs[0].text = "안"
    outer.add_paragraph("뒤 `가` 끝")
    md = d.to_markdown()
    assert "<table" in md
    check(d.to_bytes(), md)


@pytest.mark.parametrize("fmt", FORMATS)
def test_text_markdown_would_swallow(fmt):
    """Text that reads as Markdown syntax is escaped so a reader shows it (#64): a lone "-"
    is an empty list item, "---" a rule, "&amp;" shows as "&", "a" over "===" a heading."""
    d = pyhangeul.new(fmt)
    texts = ["---", "-", "+", "1.", "1)", "a &amp; b", "a\n===", "a\n---", "# 아님", "*별*"]
    for t in texts:
        d.add_paragraph(t)
    check(d.to_bytes(), d.to_markdown())
    tree = rendered(d.to_markdown())
    assert not tree.xpath("//hr | //li | //h1 | //h2 | //em")
    assert "a &amp; b" in tree.text_content()


@pytest.mark.parametrize("fmt", FORMATS)
def test_nested_numbered_lists_stay_lists(fmt):
    """Three levels (1. 가. 1)): no indented code block that swallows a third level (#64);
    items of one level are siblings, also under a parent that is no list item (#77)."""
    md = pyhangeul.open(fixture("lists_numbered", fmt)).to_markdown()
    tree = rendered(md)
    assert not tree.xpath("//pre")
    assert "1. 3-2-1\n\n2. 3-2-2\n\n3. 3-2-3" in md
    d = pyhangeul.new(fmt)
    for level, text in ((0, "하나"), (1, "둘"), (2, "셋"), (2, "넷")):
        d.add_paragraph(text, numbering=level)
    d.paragraphs[2].numbering = None  # a plain paragraph ends the list: 셋 and 넷 are siblings
    assert "1. 셋\n\n2. 넷" in d.to_markdown()


@pytest.mark.parametrize("fmt", FORMATS)
def test_written_documents_are_complete(fmt):
    for d in (sample(fmt), *(_load(name).build(fmt) for name in NAMES)):
        check(d.to_bytes(), d.to_markdown())


def test_notes_are_complete():
    d = _with_footnote()
    check(d.to_bytes(), d.to_markdown())


@pytest.mark.parametrize("fmt", FORMATS)
def test_cell_objects_are_complete(fmt):
    d = pyhangeul.new(fmt)
    t = d.add_table(2, 2)
    t.merge(0, 0, 1, 0)
    t.cell(0, 0).text = "병합 칸"
    t.cell(0, 1).paragraphs[0].add_textbox("칸 속 상자", width=pyhangeul.units.mm(30))
    t.cell(1, 1).paragraphs[0].add_picture(png())
    check(d.to_bytes(), d.to_markdown())


@pytest.mark.parametrize("path", params(hwp_files() + hwpx_files()))
def test_corpus_markdown_is_complete(path):
    if path.name in KNOWN:
        pytest.xfail(KNOWN[path.name])
    data = path.read_bytes()
    try:
        md = pyhangeul.open(data).to_markdown()
        source_paragraphs(data)
    except (pyhangeul.UnsupportedFileError, Unreadable):
        pytest.skip("unsupported")
    check(data, md)


def test_pdf_letter_gap_ignores_order_page_furniture_and_repeated_text():
    from collections import Counter

    from .textcheck import pdf_letter_gap

    md = "보도자료\n\n| 구분 | 값 |\n|---|---|\n| 가나 | 1 |\n"
    pages = [["보도자료", "값 구분", "1", "가나"], ["구분 값", "2"], ["다", "3"]]
    assert pdf_letter_gap(pages, md) == Counter("구분값다")  # the repeated header row, 다
    assert pdf_letter_gap(pages, md, each_page="구분 값") == Counter("다")
