import pytest

import pyhangeul
from pyhangeul.forms import normalize, parse_guide

from .fixtures import fixture
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]
# Hancom built them (scripts/make-fixtures.py): fields in a field, and named fields
NESTED = "fields_nested"
CLICK_HERE = fixture("fields_named", "hwp")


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
    doc = pyhangeul.open(fixture(NESTED, fmt))
    got = [(f.name, f.guide, f.value) for f in doc.fields]
    assert got == [("", "필드_out", "다라마바사아자"), ("", "필드_in", "바사")]  # nested fields


def test_hwp5_field_names_and_multi_paragraph_values():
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
    doc = pyhangeul.open(fixture(NESTED, fmt))
    inner = doc.fields[1]
    inner.value = "채움\n둘째 줄"
    assert inner.value == "채움\n둘째 줄"
    assert doc.fields[0].value.startswith("다라마")
    doc.fields[0].value = ""
    data = doc.to_bytes()
    # Hancom shows the emptied inner field's guide and saves it as the text of an untouched
    # field, which reads as no value (#74): only the text differs
    independent_open(fmt, data, ignore=("text", "paragraphs"))
    back = pyhangeul.open(data)
    # clearing the outer field clears the nested one too, but keeps its marks
    assert [f.value for f in back.fields] == ["", ""]


def test_fill_hwp5_named_field():
    doc = pyhangeul.open(CLICK_HERE)
    doc.form()["필드1"] = "홍길동"
    doc.fields["Table필드1"].value = "셀 안 값"
    back = reopen(doc)
    assert back.fields["필드1"].value == "홍길동"
    assert back.fields["Table필드1"].value == "셀 안 값"
    assert back.fields["필드2"].value == "1234567"


@pytest.mark.parametrize("fmt", FORMATS)
def test_validator_flags_unmatched_field_end(fmt):
    doc = pyhangeul.open(fixture(NESTED, fmt))
    if fmt == "hwpx":
        end = next(e for e in doc.sections[0].root.iter() if e.tag.endswith("}fieldEnd"))
        end.set("beginIDRef", "1")
    else:
        f = doc.fields[1]
        tokens = f.para._tokens()
        start, _ = f._span(tokens)
        f.para._commit(tokens[:start] + tokens[start + 1 :])  # drop a field start
    assert any("field" in p for p in doc.validate())


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_reads_filled_forms(fmt, tmp_path):
    doc, _ = draft_form(fmt)
    doc.form()["기안자"] = "주무관 홍길동"
    doc.check("개인정보 수집에 동의함")
    doc.replace("서식 굵게", "바꾼 글")
    path = tmp_path / f"form.{fmt}"
    doc.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    assert "주무관 홍길동" in got.text and "■ 개인정보" in got.text and "바꾼 글" in got.text


def _field_runs(doc, lead):
    """(text, colour) of the runs of the paragraph that starts with ``lead``."""
    p = next(q for q in doc.iter_paragraphs() if q.text.startswith(lead))
    return [(r.text, r.char_format.color) for r in p.runs if r.text]


@pytest.mark.parametrize("fmt", FORMATS)
def test_untouched_field_has_no_value(fmt):
    """Hancom writes an untouched field's guide as its text (in red, its guide char shape)
    and marks it so (HWPX dirty="0", HWP 5 property bit 15 clear): no value (#74)."""
    fields = pyhangeul.open(fixture("fields", fmt)).fields
    assert [(f.name, f.guide, f.value) for f in fields] == [
        ("이름", "성명", "홍길동"), ("칸", "칸 안내", "테이블안"), ("빈칸", "안내", ""),
    ]  # fmt: skip
    # a field Hancom filled and emptied is touched and empty
    fields = pyhangeul.open(fixture("fields_emptied", fmt)).fields
    assert [(f.name, f.value) for f in fields] == [("채움", "값"), ("비움", ""), ("침", "친 값")]


@pytest.mark.parametrize("fmt", FORMATS)
def test_fill_untouched_field(fmt):
    """Filling an untouched field replaces its guide text and marks it filled; the value
    takes the field's char shape, not the red one of the guide (#74)."""
    doc = pyhangeul.open(fixture("fields", fmt))
    assert ("안내", "#FF0000") in _field_runs(doc, "빈 누름틀")
    doc.fields["빈칸"].value = "새 값"
    back = reopen(doc)
    assert back.fields["빈칸"].value == "새 값"
    # the guide (and its red char shape) is gone: the value is in the text's char shape
    assert _field_runs(back, "빈 누름틀") == [("빈 누름틀: 새 값", "#000000")]
    assert back.validate() == []
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_empty_field_as_hancom_does(fmt):
    """Emptied, a field stays marked filled with no text, as Hancom's PutFieldText("")
    leaves it (fixture fields_emptied, '비움'); Hancom shows its guide again."""
    hancom = pyhangeul.open(fixture("fields_emptied", fmt))
    doc = pyhangeul.open(fixture("fields_emptied", fmt))
    doc.fields["채움"].value = ""
    back = reopen(doc)
    assert back.fields["채움"].value == ""
    assert _field_runs(back, "채움") == [("채움: ", "#000000")]
    assert _field_runs(hancom, "비움") == [("비움: ", "#000000")]
    if fmt == "hwpx":
        assert back.fields["채움"].begin.get("dirty") == hancom.fields["비움"].begin.get("dirty")
    else:
        assert back.fields["채움"]._dirty and hancom.fields["비움"]._dirty


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_keeps_filled_and_emptied_fields(fmt, tmp_path):
    doc = pyhangeul.open(fixture("fields", fmt))
    doc.fields["빈칸"].value = "새 값"
    doc.fields["이름"].value = ""
    p = tmp_path / f"fields.{fmt}"
    doc.save(p)
    # Hancom writes the emptied field's guide back as its text: the text differs, the values
    # (summary "fields") do not
    got = assert_hancom_keeps(p, tmp_path, ignore=("text", "paragraphs"))
    for saved in (got.hwp, got.hwpx):
        assert [(f.name, f.value) for f in saved.fields] == [
            ("이름", ""), ("칸", "테이블안"), ("빈칸", "새 값"),
        ]  # fmt: skip
