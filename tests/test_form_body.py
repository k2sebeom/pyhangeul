"""Writing the body of a form at the right place (#29): insert_paragraph_before, items and
attachments before/after a paragraph, and filling a form's placeholder paragraphs, on a
form built like the official 기안문 (별지 제1호서식)."""

import re

import pytest

import pyhangeul
from pyhangeul import gongmun
from pyhangeul.units import pt

from .draft_form import BODY, build
from .independent import independent_open
from .oracles import java_available, java_read_results

FORMATS = ["hwp", "hwpx"]
ENTRIES = [
    "관련: 기록정책과-88(2026. 10. 30.)",
    ("서식 현황을 제출하여 주시기 바랍니다.", ["제출 내용: 서식 목록", "제출 기한: 2027. 1. 15."]),
]
TEXTS = [
    "1. 관련: 기록정책과-88(2026. 10. 30.)",
    "2. 서식 현황을 제출하여 주시기 바랍니다.",
    "가. 제출 내용: 서식 목록",
    "나. 제출 기한: 2027. 1. 15.",
]


def _body(doc):
    return doc.tables[0].cell(*BODY)


def _layout(cell) -> list[str]:
    """The cell's paragraphs: their text, "" for a blank line, "[직인]" / "[발신명의]"."""
    return [f"[{p.tables[0].cell(0, 0).text}]" if p.tables else p.text for p in cell.paragraphs]


@pytest.mark.parametrize("fmt", FORMATS)
def test_insert_paragraph_before(fmt):
    doc = pyhangeul.new(fmt)
    a = doc.add_paragraph("가", align="center", size=pt(15))
    b = doc.add_paragraph("나")
    x = b.insert_paragraph_before("사이", bold=True)
    y = a.insert_paragraph_before("맨 앞")
    assert [p.text for p in doc.paragraphs[1:]] == ["맨 앞", "가", "사이", "나"]
    assert y.align == a.align and x.runs[0].bold
    c = doc.add_paragraph("다", page_break=True)
    z = c.insert_paragraph_before("새 쪽")
    assert z.page_break and not c.page_break  # the page starts with the new paragraph
    with pytest.raises(ValueError, match="section definition"):
        doc.paragraphs[0].insert_paragraph_before("x")
    assert doc.validate() == []
    back = pyhangeul.open(doc.to_bytes())
    assert [p.text for p in back.paragraphs[1:]] == ["맨 앞", "가", "사이", "나", "새 쪽", "다"]
    assert [p.page_break for p in back.paragraphs[-2:]] == [True, False]
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_insert_before_in_a_cell(fmt):
    doc = pyhangeul.new(fmt)
    cell = doc.add_table(1, 1).cell(0, 0)
    cell.text = "둘째\n셋째"
    cell.paragraphs[0].insert_paragraph_before("첫째")
    cell.paragraphs[2].insert_paragraph_before("사이")
    assert cell.text == "첫째\n둘째\n사이\n셋째"
    assert pyhangeul.open(doc.to_bytes()).tables[0].cell(0, 0).text == cell.text


def test_hwp5_line_positions_follow_inserts_and_deletes():
    from pyhangeul.hwp5.document import _segs

    doc = pyhangeul.new("hwp")
    cell = doc.add_table(1, 1).cell(0, 0)
    cell.text = "\n" * 4

    def tops():
        return [_segs(p.record)[0].vert_pos for p in cell.paragraphs]

    step = tops()[1]
    assert step > 0
    cell.paragraphs[0].insert_paragraph_before("첫 줄")
    assert tops() == [i * step for i in range(6)]
    cell.paragraphs[3].insert_paragraph_before("중간")
    assert tops() == [i * step for i in range(7)]
    cell.paragraphs[0].delete()
    cell.paragraphs[2].delete()
    assert tops() == [i * step for i in range(5)]
    # the body: a hard page break moves to the paragraph inserted before
    doc.add_paragraph("앞")
    b = doc.add_paragraph("뒤", page_break=True)
    n = b.insert_paragraph_before("새")
    assert _segs(n.record)[0].vert_pos == 0
    assert _segs(b.record)[0].vert_pos == _segs(n.record)[0].vert_size + _segs(n.record)[0].spacing


@pytest.mark.parametrize("fmt", FORMATS)
def test_form_structure(fmt):
    cell = _body(build(fmt))
    assert gongmun.placeholders(cell) == cell.paragraphs[:20]
    assert _layout(cell)[20:] == ["[직인]", "[발신명의]", "", "", ""]
    assert not cell.paragraphs[20].is_blank  # it anchors the seal: not a placeholder


@pytest.mark.parametrize("fmt", FORMATS)
def test_fill_placeholders(fmt, tmp_path):
    doc = build(fmt)
    cell = _body(doc)
    body = gongmun.items(cell, ENTRIES, fill_placeholders=True, size=pt(15))
    att = gongmun.attachments(cell, ["서식 현황 제출 양식 1부."], fill_placeholders=True)
    assert [p.text for p in body] == TEXTS
    assert [p.text for p in att] == ["붙임  서식 현황 제출 양식 1부.  끝."]
    layout = _layout(cell)
    # the body takes the place of the first placeholders; the rest keep the form's height
    assert layout[:5] == [*TEXTS, "붙임  서식 현황 제출 양식 1부.  끝."]
    assert layout[5:] == [""] * 15 + ["[직인]", "[발신명의]", "", "", ""]
    assert [p.left for p in body] == [0, 0, 1500, 1500]  # 2타 at 15 pt
    assert doc.validate() == []
    path = tmp_path / f"form.{fmt}"
    doc.save(path)
    independent_open(fmt, path.read_bytes())
    back = pyhangeul.open(path)
    assert _layout(_body(back)) == layout
    assert back.tables[0].cell(*BODY).tables[0].placement.wrap == "in_front_of_text"


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize(("leftover", "blanks"), [("delete", 0), (3, 3), ("keep", 16)])
def test_leftover_placeholders(fmt, leftover, blanks):
    doc = build(fmt)
    cell = _body(doc)
    gongmun.items(cell, ENTRIES, fill_placeholders=True, leftover=leftover)
    assert _layout(cell) == [*TEXTS, *[""] * blanks, "[직인]", "[발신명의]", "", "", ""]
    assert doc.validate() == []


@pytest.mark.parametrize("fmt", FORMATS)
def test_more_items_than_placeholders(fmt):
    doc = build(fmt)
    cell = _body(doc)
    many = [f"항목 {i}" for i in range(1, 24)]
    ps = gongmun.items(cell, many, fill_placeholders=True)
    layout = _layout(cell)
    assert layout[:23] == [p.text for p in ps] and layout[22] == "23. 항목 23"
    assert layout[23:] == ["[직인]", "[발신명의]", "", "", ""]  # still above the seal
    assert doc.validate() == []
    assert _layout(_body(pyhangeul.open(doc.to_bytes()))) == layout


@pytest.mark.parametrize("fmt", FORMATS)
def test_items_before_and_after_a_paragraph(fmt):
    doc = build(fmt)
    cell = _body(doc)
    first = cell.paragraphs[0]
    body = gongmun.items(first, ENTRIES, where="before")
    att = gongmun.attachments(body[-1], ["양식 1부.", "목록 1부."])
    assert _layout(cell)[:6] == [*TEXTS, "붙임  1. 양식 1부.", "2. 목록 1부.  끝."]
    assert [p.text for p in att] == ["붙임  1. 양식 1부.", "2. 목록 1부.  끝."]
    assert _layout(cell)[6:] == [""] * 20 + ["[직인]", "[발신명의]", "", "", ""]
    # end_mark on a paragraph: the mark goes there, not after 발신명의 at the cell's end
    doc2 = build(fmt)
    ps = gongmun.items(_body(doc2), ENTRIES, fill_placeholders=True)
    assert gongmun.end_mark(ps[-1]) == ps[-1]
    assert ps[-1].text == "나. 제출 기한: 2027. 1. 15.  끝."
    assert doc.validate() == [] and doc2.validate() == []


@pytest.mark.parametrize("fmt", FORMATS)
def test_bad_targets(fmt):
    doc = build(fmt)
    cell = _body(doc)
    with pytest.raises(ValueError, match="paragraph"):
        gongmun.items(cell, ["x"], where="before")
    with pytest.raises(ValueError, match="fill_placeholders"):
        gongmun.items(cell.paragraphs[0], ["x"], fill_placeholders=True)
    with pytest.raises(ValueError, match="where"):
        gongmun.items(cell.paragraphs[0], ["x"], where="above")
    with pytest.raises(ValueError, match="leftover"):
        gongmun.items(cell, ["x"], fill_placeholders=True, leftover="drop")
    with pytest.raises(ValueError, match="placeholder"):
        gongmun.items(doc.tables[0].cell(0, 0), ["x"], fill_placeholders=True)


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_the_filled_form(tmp_path):
    paths = []
    for fmt in FORMATS:
        doc = build(fmt)
        gongmun.items(_body(doc), ENTRIES, fill_placeholders=True)
        path = tmp_path / f"form.{fmt}"
        doc.save(path)
        paths.append(path)
    res = java_read_results(paths)
    for path in paths:
        r = res[str(path)]
        assert r.ok, (path.name, r.text)
        flat = re.sub(r"\s", "", r.text)
        at = [flat.find(re.sub(r"\s", "", t)) for t in [*TEXTS, "직인", "발신명의"]]
        assert -1 not in at and at == sorted(at), (path.name, at)  # body above the seal
