"""Paragraphs found by iter_paragraphs/find_paragraphs/find_cell are as editable as those
from cell.paragraphs (#32): insert before/after and delete, in both formats."""

import pytest

import pyhangeul
from pyhangeul import gongmun

from .corpus import hwp_files, params, skip_read_only
from .draft_form import build
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]
PATHS = {
    "cell": lambda d: next(p for p in d.tables[0].cell(1, 0).paragraphs if p.text == "수신"),
    "iter": lambda d: next(p for p in d.iter_paragraphs() if p.text == "수신"),
    "find": lambda d: d.find_paragraphs("수신")[0],
    "find_cell": lambda d: next(
        p for p in d.find_cell("수신", partial=True).paragraphs if p.text == "수신"
    ),
}


def _form(fmt):
    doc = pyhangeul.new(fmt)
    t = doc.add_table(2, 2)
    t.cell(0, 0).text = "제목"
    t.cell(1, 0).text = "수신"
    t.cell(1, 1).text = "내부결재"
    return doc


def _check(doc, fmt, tmp_path, want):
    assert doc.validate() == []
    path = tmp_path / f"found.{fmt}"
    doc.save(path)
    independent_open(fmt, path.read_bytes())
    back = pyhangeul.open(path)
    assert [p.text for p in back.tables[0].cell(1, 0).paragraphs] == want


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("path", PATHS)
def test_insert_and_delete(fmt, path, tmp_path):
    doc = _form(fmt)
    p = PATHS[path](doc)
    assert p.text == "수신"
    p.insert_paragraph_before("앞")
    p.insert_paragraph_after("뒤")
    assert [q.text for q in doc.tables[0].cell(1, 0).paragraphs] == ["앞", "수신", "뒤"]
    PATHS[path](doc).delete()
    _check(doc, fmt, tmp_path, ["앞", "뒤"])


@pytest.mark.parametrize("fmt", FORMATS)
def test_header_and_text_box_paragraphs(fmt):
    doc = pyhangeul.new(fmt)
    doc.add_header("머리말")
    doc.add_textbox("글상자")
    for text in ("머리말", "글상자"):
        p = doc.find_paragraphs(text)[0]
        p.insert_paragraph_after(f"{text} 둘째")
        assert doc.find_paragraphs(f"{text} 둘째")
    assert doc.validate() == []
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_gongmun_items_after_found_paragraph(fmt, tmp_path):
    doc = build(fmt)
    p = doc.find_paragraphs("수신")[0]  # the label cell of a HWP5-like form
    gongmun.items(p, ["가 항목", "나 항목"])
    texts = [q.text for q in doc.find_cell("수신", partial=True).paragraphs]
    assert texts == ["수신", "1. 가 항목", "2. 나 항목"]
    assert doc.validate() == []
    independent_open(fmt, doc.to_bytes())


@pytest.mark.corpus
@pytest.mark.parametrize("path", params(hwp_files()))
def test_corpus_nested_paragraphs_editable(path):
    try:
        doc = pyhangeul.open(path)
        top = {id(p.record) for p in doc.paragraphs}
        nested = [p for p in doc.iter_paragraphs() if id(p.record) not in top]
    except pyhangeul.PyHangeulError:
        pytest.skip("not readable")
    skip_read_only(doc)
    if not nested:
        pytest.skip("no nested paragraphs")
    assert all(p.container is not None for p in nested)
    seen = set()
    for p in nested:  # one insertion per list
        if id(p.container.header) not in seen:
            seen.add(id(p.container.header))
            p.insert_paragraph_after("삽입")
    assert doc.validate() == []
    back = pyhangeul.open(doc.to_bytes())
    assert sum(q.text == "삽입" for q in back.iter_paragraphs()) == len(seen)
