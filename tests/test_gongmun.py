import pytest

import pyhangeul
from pyhangeul import Align, gongmun
from pyhangeul.gongmun import item_symbol, text_width
from pyhangeul.units import pt

from .independent import independent_open

FORMATS = ["hwp", "hwpx"]


def test_item_symbols_follow_the_regulation():
    # 시행규칙 제2조①: 1., 가., 1), 가), (1), (가), ①, ㉮
    assert [item_symbol(level, 1) for level in range(8)] == [
        "1.", "가.", "1)", "가)", "(1)", "(가)", "①", "㉮",
    ]  # fmt: skip
    assert [item_symbol(1, n) for n in (2, 3, 14, 15, 16)] == ["나.", "다.", "하.", "거.", "너."]
    assert item_symbol(6, 21) == "㉑" and item_symbol(6, 50) == "㊿"
    assert item_symbol(7, 14) == "㉻"
    assert [item_symbol(level, 3, "report") for level in range(4)] == ["□", "○", "-", "ㆍ"]
    assert item_symbol(1, 1, ("◆", "▷")) == "▷"
    for bad in ((8, 1), (0, 0), (7, 15), (6, 51)):
        with pytest.raises(ValueError):
            item_symbol(*bad)


def test_text_width():
    assert text_width("가", 1000) == 1000
    assert text_width("1. ", 1000) == 1500
    assert text_width("(가) ", 1500) == round(2.5 * 1500)
    assert text_width("① ", 1000) == 1500  # circled numbers are full width in Korean fonts


@pytest.mark.parametrize("fmt", FORMATS)
def test_items(fmt):
    doc = pyhangeul.new(fmt)
    ps = gongmun.items(doc, [
        "관련: 기록정책과-88(2026. 10. 30.)",
        ("점검 내용", ["점검 기간: 2027. 1. 4.~1. 29.", ("점검 대상", ["전자기록물", "비전자"])]),
    ], size=pt(15))  # fmt: skip
    assert [p.text for p in ps] == [
        "1. 관련: 기록정책과-88(2026. 10. 30.)",
        "2. 점검 내용",
        "가. 점검 기간: 2027. 1. 4.~1. 29.",
        "나. 점검 대상",
        "1) 전자기록물",
        "2) 비전자",
    ]
    # each level 2타 (one Hangul character at 15 pt) right of the one above it;
    # wrapped lines start under the text (hanging indent = symbol + 1타)
    assert [p.left for p in ps] == [0, 0, 1500, 1500, 3000, 3000]
    assert [p.indent for p in ps] == [-2250, -2250, -3000, -3000, -2250, -2250]
    assert all(p.runs[0].size == 1500 for p in ps)
    back = pyhangeul.open(doc.to_bytes())
    assert [p.text for p in back.paragraphs[-6:]] == [p.text for p in ps]


@pytest.mark.parametrize("fmt", FORMATS)
def test_single_item_and_report_symbols(fmt):
    doc = pyhangeul.new(fmt)
    (only,) = gongmun.items(doc, ["하나뿐인 항목"])
    assert only.text == "하나뿐인 항목" and only.indent == 0  # 편람: no symbol
    (marked,) = gongmun.items(doc, ["하나"], mark_single=True)
    assert marked.text == "1. 하나"
    rep = gongmun.items(doc, [("추진 배경", ["현황", "문제"]), "추진 계획"], symbols="report",
                        left=pt(5))  # fmt: skip
    assert [p.text for p in rep] == ["□ 추진 배경", "○ 현황", "○ 문제", "□ 추진 계획"]
    assert [p.left for p in rep] == [500, 1500, 1500, 500]


@pytest.mark.parametrize("fmt", FORMATS)
def test_items_after_a_centred_title_are_justified(fmt):
    # a new paragraph keeps the previous one's alignment; items must not stay centred (#38)
    doc = pyhangeul.new(fmt)
    doc.add_paragraph("- 부제 -", align="center")
    ps = gongmun.items(doc, [("추진 배경", ["현황"])], symbols="report")
    ps += gongmun.attachments(doc, ["서식 1부."], end=False)
    assert [p.align for p in ps] == [Align.JUSTIFY] * 3
    (right,) = gongmun.items(doc, ["오른쪽"], align="right")
    assert right.align == Align.RIGHT
    back = pyhangeul.open(doc.to_bytes())
    assert [p.align for p in back.paragraphs[-4:]] == [Align.JUSTIFY] * 3 + [Align.RIGHT]
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_attachments_and_end(fmt):
    doc = pyhangeul.new(fmt)
    doc.paragraphs[0].text = "협조하여 주시기 바랍니다."
    two = gongmun.attachments(doc, ["시범 운영 세부 결과 1부.", "설문 결과 1부."])
    assert [p.text for p in two] == ["붙임  1. 시범 운영 세부 결과 1부.", "2. 설문 결과 1부.  끝."]
    lead = text_width("붙임  ", 1000)
    assert (two[0].left, two[0].indent) == (0, -(lead + 1500))
    assert (two[1].left, two[1].indent) == (lead, -1500)  # 2. under 1.
    (one,) = gongmun.attachments(pyhangeul.new(fmt), ["서식 1부."], end=False)
    assert one.text == "붙임  서식 1부."
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_end_mark_after_attachments_keeps_their_size(fmt):
    (p,) = gongmun.attachments(pyhangeul.new(fmt), ["서식 1부."], size=pt(15), bold=True)
    assert p.text == "붙임  서식 1부.  끝."
    assert {(r.size, r.bold) for r in p.runs} == {(pt(15), True)}  # not the paragraph end's 10 pt


@pytest.mark.parametrize("fmt", FORMATS)
def test_end_mark(fmt):
    doc = pyhangeul.new(fmt)
    doc.paragraphs[0].text = "본문 내용입니다."
    doc.add_paragraph("")  # trailing empty paragraphs are skipped
    assert gongmun.end_mark(doc).text == "본문 내용입니다.  끝."
    own = gongmun.end_mark(pyhangeul.new(fmt), new_line=True)
    assert own.text == "  끝."
    tdoc = pyhangeul.new(fmt)
    tdoc.add_table(2, 2)
    p = gongmun.end_mark(tdoc)  # below the table, at the left edge
    assert p.text == "  끝." and not p.tables
    assert tdoc.paragraphs[-1] == p
    cell = tdoc.tables[0].cell(0, 0)
    cell.text = "칸"
    assert gongmun.end_mark(cell).text == "칸  끝."
    assert tdoc.validate() == []
