"""Terms a form replaces by their content (#31): form.put, near=/tail=, quoted terms left
alone, find_cell(partial=True) and the 기안문 rules of doc.form(style="gongmun"), on a form
built like 별지 제1호서식, in both formats."""

import pytest

import pyhangeul
from pyhangeul import gongmun

from .draft_form import NOTE, build
from .independent import independent_open
from .oracles import java_available, java_read_results

FORMATS = ["hwp", "hwpx"]
SIGNS = (3, 0), (3, 1), (3, 2)


def _texts(doc, cells):
    t = doc.tables[0]
    return [t.cell(r, c).text for r, c in cells]


@pytest.mark.parametrize("fmt", FORMATS)
def test_find_cell_partial(fmt):
    doc = build(fmt)
    assert doc.find_cell("기안자") is None  # the cell reads "기안자  직위(직급) 서명"
    c = doc.find_cell("기안자", partial=True)
    assert (c.row, c.col) == (3, 0)
    assert doc.find_cell("기 안 자", partial=True) == c  # white space may differ
    # quoted in the 비고 row only: not a match
    assert doc.find_cell("홈페이지 주소", partial=True) is None
    assert len(doc.find_cells("직위(직급) 서명", partial=True)) == 3
    assert doc.find_cell("수신") is not None  # exact matching as before


@pytest.mark.parametrize("fmt", FORMATS)
def test_put(fmt, tmp_path):
    doc = build(fmt)
    form = doc.form()
    cell = form.put("공개 구분", "대국민공개")
    assert (cell.row, cell.col, cell.text) == (6, 2, "대국민공개")
    form.put("직위(직급) 서명", "사무관 이○○", near="검토자")
    form.put("직위(직급) 서명", "과장 김○○", near="결재권자")
    assert _texts(doc, SIGNS) == [
        "기안자  직위(직급) 서명", "검토자  사무관 이○○", "결재권자  과장 김○○",
    ]  # fmt: skip
    form.put("기안자", "주무관 박○○", tail="직위(직급) 서명")
    assert _texts(doc, SIGNS)[0] == "주무관 박○○"
    assert doc.tables[0].cell(8, 0).text == NOTE  # the note's quoted terms are untouched
    with pytest.raises(KeyError):
        form.put("없는 용어", "x")
    with pytest.raises(KeyError):
        form.put("직위(직급) 서명", "x", near="없는 라벨")
    assert doc.validate() == []
    path = tmp_path / f"terms.{fmt}"
    doc.save(path)
    independent_open(fmt, path.read_bytes())
    assert _texts(pyhangeul.open(path), SIGNS) == _texts(doc, SIGNS)


@pytest.mark.parametrize("fmt", FORMATS)
def test_put_keeps_the_term_format(fmt):
    doc = pyhangeul.new(fmt)
    t = doc.add_table(1, 2)
    p = t.cell(0, 1).paragraphs[0]
    p.add_run("공개 구분", bold=True)
    p.add_run(" (기관 기재)")
    doc.form().put("공개 구분", "대국민공개")
    runs = [(r.text, r.bold) for r in p.runs if r.text]
    assert runs == [("대국민공개", True), (" (기관 기재)", False)]


@pytest.mark.parametrize("fmt", FORMATS)
def test_gongmun_form(fmt, tmp_path):
    doc = build(fmt)
    form = doc.form(style="gongmun")
    form["행정기관명"] = "행정안전부"
    form["수신"] = "수신자 참조"  # a label: the cell after it
    form["기안자"] = "주무관 박○○"
    form["검토자"] = "사무관 이○○"
    form["결재권자"] = "과장 김○○"
    form["시행"] = "디지털정부과-130(2026. 12. 15.)"
    form["도로명주소"] = "30128 세종특별자치시 도움6로 42"
    form["전화번호"] = "044-000-0002"
    form["전송"] = "0440000009"  # no area code to split off: after the parentheses
    form["공개 구분"] = "대국민공개"
    t = doc.tables[0]
    assert t.cell(0, 0).text == "행정안전부"
    assert t.cell(1, 1).text == "수신자 참조"
    assert _texts(doc, SIGNS) == ["주무관 박○○", "사무관 이○○", "과장 김○○"]
    assert t.cell(4, 1).text == "디지털정부과-130(2026. 12. 15.)"
    assert t.cell(5, 1).text == "30128 세종특별자치시 도움6로 42"
    assert [t.cell(6, c).text for c in range(3)] == [
        "전화번호(044) 000-0002", "전송(   ) 0440000009", "대국민공개",
    ]  # fmt: skip
    assert t.cell(8, 0).text == NOTE
    assert doc.validate() == []
    path = tmp_path / f"gongmun.{fmt}"
    doc.save(path)
    independent_open(fmt, path.read_bytes())
    back = pyhangeul.open(path).tables[0]
    assert [c.text for c in back.cells] == [c.text for c in t.cells]


@pytest.mark.parametrize("fmt", FORMATS)
def test_plain_form_still_appends(fmt):
    doc = build(fmt)
    doc.form()["공개 구분"] = "대국민공개"  # a label without the gongmun rules
    assert doc.tables[0].cell(6, 2).text == "공개 구분 대국민공개"
    with pytest.raises(ValueError):
        doc.form(style="report")


def test_draft_terms_listed():
    assert gongmun.DRAFT_TERMS[-1] == "공개 구분" and len(gongmun.DRAFT_TERMS) == 11
    for term in gongmun.DRAFT_TERMS:
        assert f'"{term}"' in NOTE  # the 비고 row of the form names every term


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_the_filled_terms(tmp_path):
    paths = []
    for fmt in FORMATS:
        doc = build(fmt)
        form = doc.form(style="gongmun")
        form["기안자"] = "주무관 박○○"
        form["공개 구분"] = "대국민공개"
        path = tmp_path / f"terms.{fmt}"
        doc.save(path)
        paths.append(path)
    res = java_read_results(paths)
    for path in paths:
        r = res[str(path)]
        assert r.ok, (path.name, r.text)
        assert "주무관 박○○" in r.text and "대국민공개" in r.text
