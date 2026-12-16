import pytest

import pyhangeul
from pyhangeul.forms import normalize, parse_guide

from .corpus import REFERENCES
from .independent import independent_open
from .oracles import java_available, java_read_results

FORMATS = ["hwp", "hwpx"]
FIELD_PAIR = REFERENCES / "hwp2hwpx" / "test" / "field"
CLICK_HERE = REFERENCES / "hwplib" / "sample_hwp" / "getting_clickhere_text.hwp"


def reopen(doc):
    data = doc.to_bytes()
    return pyhangeul.open(data)


def draft_form(fmt):
    """A small form shaped like 기안문 (별지 제1호서식): a head cell with label paragraphs,
    label cells with value cells, a merged label, check boxes."""
    doc = pyhangeul.new(fmt)
    doc.paragraphs[0].text = "행정기관명"
    t = doc.add_table(4, 4)
    head = t.merge(0, 0, 0, 3)
    head.text = "수신  ○○○"
    head.add_paragraph("(경유)")
    head.add_paragraph("제목")
    t.cell(1, 0).text = "기 안 자"
    t.cell(1, 2).text = "검토자:"
    t.cell(1, 3).text = "결재"
    label = t.merge(2, 0, 2, 1)
    label.text = "시행"
    t.cell(3, 0).text = "□ 개인정보 수집에 동의함"
    t.cell(3, 1).text = "동의 안 함 [ ]"
    run = t.cell(3, 2).paragraphs[0].add_run("서식 ")
    t.cell(3, 2).paragraphs[0].add_run("굵게", bold=True)
    assert run is not None
    return doc, t


def test_normalize_and_guide():
    assert normalize("성  명 :") == "성명" and normalize("기 안 자") == "기안자"
    cmd = "Clickhere:set:48:Direction:wstring:6:필드_out HelpState:wstring:0:  "
    assert parse_guide(cmd) == "필드_out" and parse_guide("") == ""


@pytest.mark.parametrize("fmt", FORMATS)
def test_replace_across_runs(fmt):
    doc = pyhangeul.new(fmt)
    p = doc.paragraphs[0]
    p.text = "수신  "
    p.add_run("○○기관", bold=True)
    p.add_run("(과장)", italic=True)
    assert p.replace("기관(과", "부(팀") == 1
    assert [(r.text, r.bold, r.italic) for r in p.runs] == [
        ("수신  ", False, False), ("○○부(팀", True, False), ("장)", False, True),
    ]  # fmt: skip
    assert doc.replace("팀장", "\t담당\n자") == 1
    assert p.text == "수신  ○○부(\t담당\n자)"
    assert p.replace("\t", "") == 1 and p.text == "수신  ○○부(담당\n자)"
    back = reopen(doc)
    assert back.paragraphs[0].text == "수신  ○○부(담당\n자)"
    assert back.paragraphs[0].runs[1].bold


@pytest.mark.parametrize("fmt", FORMATS)
def test_find_cells_and_paragraphs(fmt):
    doc, t = draft_form(fmt)
    c = doc.find_cell("기안자")
    assert (c.row, c.col, c.table) == (1, 0, t)
    assert doc.find_cell("검토자") == t.cell(1, 2)  # trailing colon ignored
    assert doc.find_cell("없음") is None
    assert len(doc.find_cells("시행")) == 1
    assert [p.text for p in doc.find_paragraphs("경유")] == ["(경유)"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_form_fill(fmt):
    doc, t = draft_form(fmt)
    form = doc.form()
    form["수신"] = "수신자 참조"
    form["제목"] = "2027년 표준 보고 서식 정비 협조 요청"
    form["기안자"] = "주무관 ○○○"
    form["시행"] = "기록정책과-123"  # after the merged label cell (2 columns)
    form.cell_after("검토자").text = "사무관 ○○○"
    assert form["수신"] == "수신자 참조" and form["기안자"] == "주무관 ○○○"
    head = t.cell(0, 0)
    assert [p.text for p in head.paragraphs] == [
        "수신  수신자 참조", "(경유)", "제목 2027년 표준 보고 서식 정비 협조 요청",
    ]  # fmt: skip
    assert t.cell(2, 2).text == "기록정책과-123"
    assert form.cell_below("기안자") == t.cell(2, 0)
    with pytest.raises(KeyError):
        form["없는 칸"] = "x"
    with pytest.raises(KeyError):
        form.cell_after("결재")  # nothing right of it
    data = doc.to_bytes()
    independent_open(fmt, data)
    back = pyhangeul.open(data).form()
    assert back["시행"] == "기록정책과-123" and back["제목"].startswith("2027년")


@pytest.mark.parametrize("fmt", FORMATS)
def test_check_boxes(fmt):
    doc, t = draft_form(fmt)
    assert doc.check("개인정보 수집에 동의함") == 1
    assert t.cell(3, 0).text == "■ 개인정보 수집에 동의함"
    assert doc.check("동의 안 함") == 1 and t.cell(3, 1).text == "동의 안 함 [√]"
    assert doc.check("개인정보 수집에 동의함", checked=False) == 1
    assert t.cell(3, 0).text == "□ 개인정보 수집에 동의함"
    assert doc.check("없는 항목") == 0
    assert reopen(doc).tables[0].cell(3, 1).text == "동의 안 함 [√]"


@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_fields_read_alike(fmt):
    if not FIELD_PAIR.is_dir():
        pytest.skip("corpus not fetched")
    doc = pyhangeul.open(FIELD_PAIR / f"from.{fmt}")
    got = [(f.name, f.guide, f.value) for f in doc.fields]
    assert got == [("", "필드_out", "다라마바사아자"), ("", "필드_in", "바사")]  # nested fields


def test_hwp5_field_names_and_multi_paragraph_values():
    if not CLICK_HERE.exists():
        pytest.skip("corpus not fetched")
    fields = pyhangeul.open(CLICK_HERE).fields
    assert fields.names == ["필드1", "필드2", "Table필드1", "멀티라인누름틀", "long"]
    assert fields["필드1"].value == "테스트 누름틀"
    assert fields["Table필드1"].value == "테이블안"  # in a table cell
    assert fields["멀티라인누름틀"].value.startswith("여러줄 문자열1\n여러줄 문자열2\n")
    assert fields["필드1"].guide == "이곳을 마우스로 누르고 내용을 입력하세요."
    with pytest.raises(ValueError):
        fields["멀티라인누름틀"].value = "x"  # spans paragraphs
    with pytest.raises(KeyError):
        fields["없음"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_fill_hancom_fields(fmt, tmp_path):
    if not FIELD_PAIR.is_dir():
        pytest.skip("corpus not fetched")
    doc = pyhangeul.open(FIELD_PAIR / f"from.{fmt}")
    inner = doc.fields[1]
    inner.value = "채움\n둘째 줄"
    assert inner.value == "채움\n둘째 줄"
    assert doc.fields[0].value.startswith("다라마")
    doc.fields[0].value = ""
    data = doc.to_bytes()
    # Hancom shows the emptied inner field's guide, and an HWPX save keeps it as text (#74)
    independent_open(fmt, data, ignore=("text", "paragraphs"))
    back = pyhangeul.open(data)
    # clearing the outer field clears the nested one too, but keeps its marks
    assert [f.value for f in back.fields] == ["", ""]


def test_fill_hwp5_named_field():
    if not CLICK_HERE.exists():
        pytest.skip("corpus not fetched")
    doc = pyhangeul.open(CLICK_HERE)
    doc.form()["필드1"] = "홍길동"
    doc.fields["Table필드1"].value = "셀 안 값"
    back = reopen(doc)
    assert back.fields["필드1"].value == "홍길동"
    assert back.fields["Table필드1"].value == "셀 안 값"
    assert back.fields["필드2"].value == "1234567"


@pytest.mark.parametrize("fmt", FORMATS)
def test_validator_flags_unmatched_field_end(fmt):
    if not FIELD_PAIR.is_dir():
        pytest.skip("corpus not fetched")
    doc = pyhangeul.open(FIELD_PAIR / f"from.{fmt}")
    if fmt == "hwpx":
        end = next(e for e in doc.sections[0].root.iter() if e.tag.endswith("}fieldEnd"))
        end.set("beginIDRef", "1")
    else:
        f = doc.fields[1]
        tokens = f.para._tokens()
        start, _ = f._span(tokens)
        f.para._commit(tokens[:start] + tokens[start + 1 :])  # drop a field start
    assert any("field" in p for p in doc.validate())


@pytest.mark.skipif(not java_available(), reason="needs a JDK and scripts/build-oracles.sh")
def test_java_oracle_reads_filled_forms(tmp_path):
    paths = []
    for fmt in FORMATS:
        doc, _ = draft_form(fmt)
        doc.form()["기안자"] = "주무관 홍길동"
        doc.check("개인정보 수집에 동의함")
        doc.replace("서식 굵게", "바꾼 글")
        path = tmp_path / f"form.{fmt}"
        doc.save(path)
        paths.append(path)
        if FIELD_PAIR.is_dir():
            f = pyhangeul.open(FIELD_PAIR / f"from.{fmt}")
            f.fields[1].value = "오라클값"
            p2 = tmp_path / f"field.{fmt}"
            f.save(p2)
            paths.append(p2)
    res = java_read_results(paths)
    for path in paths:
        r = res[str(path)]
        assert r.ok, r.text
        if path.stem == "form":
            assert "주무관 홍길동" in r.text and "■ 개인정보" in r.text and "바꾼 글" in r.text
        else:
            assert "오라클값" in r.text
