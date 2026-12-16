"""A paragraph before a section's first paragraph (#34): the new one becomes the first and
takes the section/column definitions and the page controls leading the old one, as Enter
at the start of a section in Hancom; tables, pictures and text stay where they were."""

from dataclasses import replace

import pytest

import pyhangeul
from pyhangeul import PageNumber
from pyhangeul.units import mm

from .corpus import hwp_files, hwpx_files, params, skip_read_only
from .independent import independent_open
from .oracles import java_available, java_read_results
from .test_picture import png

FORMATS = ["hwp", "hwpx"]
SLOGAN = png(60, 8)


def _head_box(fmt):
    """A press release with a page number, a footer and a wider top margin; its first
    paragraph holds the head line."""
    doc = pyhangeul.new(fmt)
    sec = doc.sections[0]
    sec.page_number = PageNumber("bottom-center")
    doc.add_footer("꼬리말")
    sec.margins = replace(sec.margins, top=mm(15))
    doc.paragraphs[0].text = "보도자료"
    doc.add_paragraph("본문")
    return doc


@pytest.mark.parametrize("fmt", FORMATS)
def test_insert_before_the_first_paragraph(fmt, tmp_path):
    doc = _head_box(fmt)
    sec = doc.sections[0]
    setup = sec.page_size, sec.margins, sec.page_number
    old = doc.paragraphs[0]
    new = old.insert_paragraph_before("엠바고: 12. 15.(화) 12:00 이후 보도", bold=True)
    assert doc.paragraphs[0] == new and doc.paragraphs[1] == old
    assert [p.text for p in doc.paragraphs] == [
        "엠바고: 12. 15.(화) 12:00 이후 보도", "보도자료", "본문",
    ]  # fmt: skip
    assert new.runs[-1].bold
    assert len(new.headers_footers) == 1 and old.headers_footers == []
    assert (sec.page_size, sec.margins, sec.page_number) == setup
    with pytest.raises(ValueError, match="section definition"):
        new.delete()  # the definition moved with it
    old.delete()  # the old first paragraph is an ordinary one now
    assert doc.validate() == []
    path = tmp_path / f"start.{fmt}"
    doc.save(path)
    independent_open(fmt, path.read_bytes())
    back = pyhangeul.open(path)
    assert [p.text for p in back.paragraphs] == ["엠바고: 12. 15.(화) 12:00 이후 보도", "본문"]
    s = back.sections[0]
    assert (s.page_size, s.margins, s.page_number) == setup
    assert [f.text for f in back.paragraphs[0].headers_footers] == ["꼬리말"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_slogan_picture_above_the_head_box(fmt):
    doc = pyhangeul.new(fmt)
    head = doc.paragraphs[0]
    box = head.insert_table_after(1, 3)
    box.cell(0, 1).text = "보도자료"
    slogan = head.insert_paragraph_before(align="center")
    slogan.add_picture(SLOGAN, width=mm(60))
    assert [len(p.pictures) for p in doc.paragraphs[:2]] == [1, 0]
    assert doc.paragraphs[1] == head
    assert doc.validate() == []
    back = pyhangeul.open(doc.to_bytes())
    assert len(back.paragraphs[0].pictures) == 1 and back.tables[0].cell(0, 1).text == "보도자료"
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_twice(fmt):
    doc = pyhangeul.new(fmt)
    doc.paragraphs[0].text = "셋"
    doc.paragraphs[0].insert_paragraph_before("둘")
    doc.paragraphs[0].insert_paragraph_before("하나")
    assert [p.text for p in doc.paragraphs] == ["하나", "둘", "셋"]
    assert doc.validate() == []
    assert [p.text for p in pyhangeul.open(doc.to_bytes()).paragraphs] == ["하나", "둘", "셋"]


def _corpus_case(path):
    try:
        doc = pyhangeul.open(path)
        sections = doc.sections
        firsts = [s.paragraphs[0] for s in sections]
        before = [p.text for p in doc.paragraphs]
    except pyhangeul.PyHangeulError:
        pytest.skip("not readable")
    skip_read_only(doc)
    if doc.validate():
        pytest.skip("not valid to begin with")
    setups = [(s.page_size, s.margins) for s in sections]
    tables = [len(p.tables) for p in firsts]
    for k, p in enumerate(firsts):
        p.insert_paragraph_before(f"맨 앞 {k}")
    assert doc.validate() == []
    back = pyhangeul.open(doc.to_bytes())
    want = []
    for k, s in enumerate(back.sections):
        want.append(f"맨 앞 {k}")
        assert s.paragraphs[0].text == f"맨 앞 {k}"
        assert len(s.paragraphs[1].tables) == tables[k]
        assert (s.page_size, s.margins) == setups[k]
    assert [p.text for p in back.paragraphs if not p.text.startswith("맨 앞 ")] == before
    return doc


@pytest.mark.corpus
@pytest.mark.parametrize("path", params(hwp_files()))
def test_corpus_hwp5(path):
    _corpus_case(path)


@pytest.mark.corpus
@pytest.mark.parametrize("path", params(hwpx_files()))
def test_corpus_hwpx(path):
    _corpus_case(path)


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_the_new_first_paragraph(tmp_path):
    paths = []
    for fmt in FORMATS:
        doc = _head_box(fmt)
        doc.paragraphs[0].insert_paragraph_before("엠바고 줄")
        path = tmp_path / f"start.{fmt}"
        doc.save(path)
        paths.append(path)
    res = java_read_results(paths)
    for path in paths:
        r = res[str(path)]
        assert r.ok, (path.name, r.text)
        assert r.text.index("엠바고 줄") < r.text.index("보도자료")
