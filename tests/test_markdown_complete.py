"""to_markdown leaves nothing out (#49): every paragraph read straight from the file
(``tests/textcheck.py``, independent of pyhangeul's model) is in the Markdown, and body
paragraphs come in order; every table and picture is there. Headers, footers, master
pages, hidden comments and memos are left out on purpose."""

import pytest

import pyhangeul

from .corpus import REFERENCES, hwp_files, hwpx_files, needs, params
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

# Known gaps, by corpus path: each names its issue (or why the file is not a real document).
KNOWN = {
    # hand-written XML with a <hp:tbl> straight under the section, outside any paragraph
    "kordoc/tests/fixtures/dummy.hwpx": "table outside a paragraph (not OWPML)",
    **{
        f"python-hwpx/tests/fixtures/reader_robustness/irb_form_{x}.hwpx": "table outside a para"
        for x in ("blank", "filled")
    },
}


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


LEVEL3 = REFERENCES / "python-hwpx/tests/fixtures/hancom_saved/list_number_level3.hwpx"


@needs(LEVEL3)
def test_nested_numbered_lists_stay_lists():
    """Three "1." levels: two spaces a level put the third 4 columns in, an indented code
    block that swallowed its text (#64). A nested item starts under its parent's text."""
    md = pyhangeul.open(LEVEL3).to_markdown()
    tree = rendered(md)
    assert not tree.xpath("//pre") and len(tree.xpath("//ol//ol//ol/li")) == 1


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
    rel = path.relative_to(REFERENCES).as_posix()
    if rel in KNOWN:
        pytest.xfail(KNOWN[rel])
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
