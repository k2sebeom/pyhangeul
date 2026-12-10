"""Editing API on both formats: behaviour, invariants, and independent re-reads."""

import io
import sys

import olefile
import pytest

import pyhangeul
from pyhangeul import ValidationError
from pyhangeul.hwp5.cfb_check import check_compound_file
from pyhangeul.hwp5.structs import ParaHeader
from pyhangeul.model import Underline
from pyhangeul.units import pt

from .corpus import REFERENCES

PAIR = REFERENCES / "hwp2hwpx" / "test" / "table_numbering_bits"
FILES = [PAIR / "from.hwp", PAIR / "from.hwpx"]
pytestmark = pytest.mark.skipif(not PAIR.is_dir(), reason="corpus not fetched")


def reopen(doc):
    data = doc.to_bytes()
    if doc.format == "hwp5":
        assert check_compound_file(data) == []
        olefile.OleFileIO(io.BytesIO(data))
    else:
        sys.path.insert(0, str(REFERENCES / "python-hwpx" / "src"))
        from hwpx import HwpxDocument

        HwpxDocument.open(io.BytesIO(data))
    again = pyhangeul.open(data)
    assert again.validate() == []
    return again


@pytest.fixture(params=FILES, ids=["hwp", "hwpx"])
def doc(request):
    return pyhangeul.open(request.param)


def test_set_paragraph_text_keeps_objects(doc):
    first = doc.paragraphs[0]
    tables_before = len(doc.tables)
    first.text = "새 제목\t탭\n줄바꿈"
    d = reopen(doc)
    assert d.paragraphs[0].text == "새 제목\t탭\n줄바꿈"
    assert len(d.tables) == tables_before  # the table anchored in the paragraph survives


def test_add_paragraph_with_formatted_runs(doc):
    p = doc.add_paragraph("보통 ")
    p.add_run("굵고 큰", bold=True, size=pt(16), color="#3366FF")
    p.add_run(" 기울임 밑줄", italic=True, underline=Underline.BOTTOM, font="맑은 고딕")
    d = reopen(doc)
    runs = [(r.text, r.char_format) for r in d.paragraphs[-1].runs]
    assert [t for t, _ in runs] == ["보통 ", "굵고 큰", " 기울임 밑줄"]
    assert runs[1][1].bold and runs[1][1].size == 1600 and runs[1][1].color == "#3366FF"
    assert not runs[1][1].italic
    f = runs[2][1]
    assert f.italic and f.underline is Underline.BOTTOM and f.font == "맑은 고딕"
    assert not f.bold and f.size == runs[0][1].size  # starts from the base, not the last run


def test_run_formatting_is_interned(doc):
    p = doc.add_paragraph("a")
    p.add_run("b", bold=True)
    p.add_run("c", bold=True)
    runs = p.runs
    if doc.format == "hwp5":  # identical shapes merge into one run
        assert [r.text for r in runs] == ["a", "bc"]
    else:
        assert runs[1].char_pr_id == runs[2].char_pr_id


def test_run_property_setters(doc):
    p = doc.add_paragraph("하나")
    r = p.runs[0]
    r.bold = True
    p.runs[0].strike = True
    d = reopen(doc)
    f = d.paragraphs[-1].runs[0].char_format
    assert f.bold and f.strike


def test_cell_text_and_replace(doc):
    t = doc.tables[0]
    t.cell(0, 0).text = "첫 줄\n둘째 줄"
    n = doc.replace("둘째", "두번째")
    assert n == 1
    d = reopen(doc)
    assert d.tables[0].cell(0, 0).text == "첫 줄\n두번째 줄"
    assert len(d.tables[0].cell(0, 0).paragraphs) == 2


def test_insert_and_delete_paragraphs(doc):
    n = len(doc.paragraphs)
    p = doc.paragraphs[0].insert_paragraph_after("끼워 넣기")
    doc.add_paragraph("마지막")
    assert len(doc.paragraphs) == n + 2
    p.delete()
    d = reopen(doc)
    texts = [x.text for x in d.paragraphs]
    assert "끼워 넣기" not in texts and texts[-1] == "마지막"
    with pytest.raises(ValueError):
        d.paragraphs[0].delete()  # holds the section definition


def test_hwp5_last_in_list_follows_appends():
    d = pyhangeul.open(FILES[0])
    d.add_paragraph("x")
    d.add_paragraph("y")
    flags = [ParaHeader.parse(p.record.payload).last_in_list for p in d.paragraphs]
    assert flags[-1] and not any(flags[:-1])


def test_same_edits_give_same_result_in_both_formats():
    docs = [pyhangeul.open(f) for f in FILES]
    for d in docs:
        d.paragraphs[0].text = "공통 편집"
        p = d.add_paragraph("앞 ")
        p.add_run("굵게", bold=True)
        d.tables[0].cell(0, 0).text = "셀"
    a, b = (pyhangeul.open(d.to_bytes()) for d in docs)
    assert a.text == b.text
    fa = [(r.text, r.char_format) for r in a.paragraphs[-1].runs]
    fb = [(r.text, r.char_format) for r in b.paragraphs[-1].runs]
    assert fa == fb


def test_hwp5_validation_blocks_broken_save():
    d = pyhangeul.open(FILES[0])
    p = d.paragraphs[-1]
    h = p.header
    h.nchars = h.nchars + 5
    p.record.payload = h.to_bytes()
    d.sections[0].dirty = True
    with pytest.raises(ValidationError, match="nchars"):
        d.to_bytes()
    d.to_bytes(validate=False)  # escape hatch still works


def test_hwpx_validation_blocks_broken_save():
    d = pyhangeul.open(FILES[1])
    d.paragraphs[-1].runs[0].element.set("charPrIDRef", "999")
    d.sections[0].dirty = True
    with pytest.raises(ValidationError, match="charPrIDRef=999"):
        d.to_bytes()


MEMO_HWP = REFERENCES / "hwp2hwpx" / "test" / "memo" / "from.hwp"


@pytest.mark.skipif(not MEMO_HWP.exists(), reason="corpus not fetched")
def test_memo_list_follows_the_last_paragraph():
    from pyhangeul.hwp5.document import section_tail_start

    d = pyhangeul.open(MEMO_HWP)
    d.add_paragraph("뒤에 추가")
    d.add_table(1, 1)
    d = pyhangeul.open(d.to_bytes())
    body = d.sections[0].paragraphs
    assert section_tail_start(body[-1].record) is not None
    assert all(section_tail_start(p.record) is None for p in body[:-1])
    body[-1].delete()
    body = d.sections[0].paragraphs
    assert section_tail_start(body[-1].record) is not None
    assert d.validate() == []


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_underline_accepts_bool(fmt):
    d = pyhangeul.new(fmt)
    r = d.paragraphs[0].add_run("밑줄", underline=True)
    assert r.char_format.underline == Underline.BOTTOM
    r.underline = False
    d = pyhangeul.open(d.to_bytes())
    assert d.paragraphs[0].runs[-1].char_format.underline == Underline.NONE
