"""Paragraph heads: bullets, paragraph numbers, outline numbers (#25)."""

from dataclasses import replace

import pytest

import pyhangeul
from pyhangeul import ListMarker, Numbering
from pyhangeul.hwp5.heads import NumberingRecord, build_bullet, build_numbering
from pyhangeul.hwp5.structs import ParaShape
from pyhangeul.hwp5.tags import Tag
from pyhangeul.lists import format_number

from .corpus import REFERENCES, hwp_files
from .independent import independent_open
from .oracles import java_available, java_read_results

FORMATS = ["hwp", "hwpx"]
PYHWP = REFERENCES / "pyhwp/tests/hwp5_tests/fixtures"
HANCOM_SAVED = REFERENCES / "python-hwpx/tests/fixtures/hancom_saved"
ROMAN = Numbering(
    formats=("^1.", "^2.", "^3.", "^4)", "(^5)", "(^6)", "^7"),
    styles=("roman_capital", "latin_capital", "digit", "digit", "digit", "digit", "digit"),
)


def _reread(fmt, d):
    data = d.to_bytes()
    independent_open(fmt, data)
    again = pyhangeul.open(data)
    assert again.validate() == []
    return again


def _markers(doc):
    return [(m.text if (m := p.list_marker) else None) for p in doc.paragraphs]


def _outline(doc):
    d = doc
    d.paragraphs[0].text = "제목"
    d.add_paragraph("하나", bullet="-")
    d.add_paragraph("둘")  # follows the bullet paragraph's shape, like Enter in Hancom
    d.add_paragraph("추진 배경", numbering=0)
    d.add_paragraph("현황", numbering=1)
    d.add_paragraph("문제점", numbering=1)
    d.add_paragraph("세부", numbering=2)
    d.add_paragraph("추진 계획", numbering=0)
    d.add_paragraph("일정", numbering=1)
    d.add_paragraph("맺음말", numbering=None)
    return d


EXPECTED = [None, "-", "-", "1.", "가.", "나.", "1)", "2.", "가.", None]


@pytest.mark.parametrize(
    ("n", "style", "text"),
    [
        (3, "digit", "3"),
        (1, "hangul_syllable", "가"),
        (14, "hangul_syllable", "하"),
        (15, "hangul_syllable", "가"),
        (2, "hangul_jamo", "ㄴ"),
        (4, "circled_digit", "④"),
        (21, "circled_digit", "21"),
        (14, "roman_capital", "XIV"),
        (9, "roman_small", "ix"),
        (27, "latin_capital", "AA"),
        (2, "latin_small", "b"),
        (3, "circled_hangul_syllable", "㉰"),
        (12, "hangul_phonetic", "십이"),
        (20, "ideograph", "二十"),
    ],
)
def test_format_number(n, style, text):
    assert format_number(n, style) == text


@pytest.mark.parametrize("fmt", FORMATS)
def test_bullets_and_numbers_round_trip(fmt):
    d = _outline(pyhangeul.new(fmt))
    assert _markers(d) == EXPECTED
    again = _reread(fmt, d)
    assert _markers(again) == EXPECTED
    ps = again.paragraphs
    assert ps[1].list_marker == ListMarker("bullet", "-", 0)
    assert ps[4].list_marker == ListMarker("number", "가.", 1)
    assert ps[1].bullet == "-" and ps[1].numbering is None
    assert ps[4].numbering == Numbering(level=1)
    assert ps[0].list_marker is None and ps[0].bullet is None and ps[0].numbering is None
    assert [p.text for p in ps][:3] == ["제목", "하나", "둘"]  # text stays without markers


@pytest.mark.parametrize("fmt", FORMATS)
def test_definitions_are_shared(fmt):
    d = _outline(pyhangeul.new(fmt))
    d.add_paragraph("셋", bullet="-")
    d.add_paragraph("넷", bullet="○")
    if fmt == "hwp":
        info = d.docinfo
        assert len(info._records(Tag.BULLET)) == 2
        # the template's numbering 1 stays the outline numbering; lists get their own
        assert len(info._records(Tag.NUMBERING)) == 2
        assert info.id_mappings.get("bullet") == 2
    else:
        header = d.header
        assert header._ref_list_child("bullets").get("itemCnt") == "2"
        assert header._ref_list_child("numberings").get("itemCnt") == "2"
    assert _markers(_reread(fmt, d))[-2:] == ["-", "○"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_separate_definitions_count_separately(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "본문"
    for text in ("하나", "둘"):
        d.add_paragraph(text, numbering=0)
    d.add_paragraph("로마", numbering=ROMAN)
    d.add_paragraph("이어서", numbering=0)  # the first list carries on
    d.add_paragraph("로마 둘", numbering=replace(ROMAN, level=1))
    start = Numbering(start=5)
    d.add_paragraph("다섯", numbering=start)
    d.add_paragraph("여섯", numbering=start)
    assert _markers(_reread(fmt, d)) == [None, "1.", "2.", "I.", "3.", "A.", "5.", "6."]


@pytest.mark.parametrize("fmt", FORMATS)
def test_changing_and_clearing_heads(fmt):
    d = _outline(pyhangeul.new(fmt))
    ps = d.paragraphs
    ps[2].bullet = None
    ps[1].bullet = "•"
    ps[0].numbering = 0
    ps[-1].bullet = None  # no head: nothing to clear
    again = _reread(fmt, d)
    assert _markers(again) == ["1.", "•", None, "2.", "가.", "나.", "1)", "3.", "가.", None]
    again.paragraphs[3].numbering = None
    assert again.paragraphs[3].list_marker is None
    assert again.paragraphs[4].list_marker.text == "가."


@pytest.mark.parametrize("fmt", FORMATS)
def test_heads_in_cells_and_extract_text(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "표 앞"
    t = d.add_table(1, 1)
    t.cell(0, 0).add_paragraph("칸 안", bullet="-")
    d.add_paragraph("뒤", numbering=0)
    data = _reread(fmt, d).to_bytes()
    text = pyhangeul.extract_text(data, markers=True)
    assert "- 칸 안" in text.splitlines()
    assert "1. 뒤" in text.splitlines()
    assert "- 칸 안" not in pyhangeul.extract_text(data)


@pytest.mark.parametrize("fmt", FORMATS)
def test_bad_values(fmt):
    p = pyhangeul.new(fmt).paragraphs[0]
    with pytest.raises(ValueError):
        p.bullet = "--"
    with pytest.raises(ValueError):
        Numbering(level=7)
    with pytest.raises(ValueError):
        Numbering(styles=("digit",) * 6 + ("bogus",))
    for start in (0, 65536):
        with pytest.raises(ValueError):
            Numbering(start=start)
    with pytest.raises(TypeError):
        p.numbering = "1."
    with pytest.raises(ValueError):
        p.insert_paragraph_after("x", bullet="-", numbering=0)


def test_both_formats_agree():
    out = []
    for fmt in FORMATS:
        d = _outline(pyhangeul.new(fmt))
        d.add_paragraph("로마", numbering=ROMAN)
        again = pyhangeul.open(d.to_bytes())
        out.append([(p.list_marker, p.bullet, p.numbering) for p in again.paragraphs])
    assert out[0] == out[1]


def test_pyhwp_lists_fixture():
    """The paragraph texts of pyhwp's lists.hwp say which number Hancom draws."""
    path = PYHWP / "lists.hwp"
    if not path.exists():
        pytest.skip("pyhwp submodule not checked out")
    d = pyhangeul.open(path)
    rows = [(p.list_marker, p.text) for p in d.paragraphs]
    numbered = [(m.text, t) for m, t in rows if m is not None and m.kind != "bullet"]
    assert numbered[:10] == [
        ("1.", "1"),
        ("2.", "2"),
        ("가.", "2-1"),
        ("3.", "3"),
        ("가.", "3-1"),
        ("나.", "3-2"),
        ("1)", "3-2-1"),
        ("2)", "3-2-2"),
        ("3)", "3-2-3"),
        ("4.", "4"),
    ]
    # "문단번호 두 번째 (번호 이어짐)": the list carries on; "(새 번호)": its own definition
    assert ("5.", "5") in numbered and ("I.", "1") in numbered and ("IV.", "4") in numbered
    bullets = [m.text for m, _ in rows if m is not None and m.kind == "bullet"]
    assert bullets[:3] == ["\uf06c"] * 3  # a Wingdings bullet


def test_hancom_keeps_heads_without_definitions():
    path = HANCOM_SAVED / "list_bullet_level1.hwpx"
    if not path.exists():
        pytest.skip("python-hwpx submodule not checked out")
    d = pyhangeul.open(path)
    assert d.validate() == []
    assert all(p.list_marker is None for p in d.paragraphs)  # idRef 0: nothing defined


def test_hwp5_records_round_trip_on_the_corpus():
    seen = 0
    for path in hwp_files():
        try:
            d = pyhangeul.open(path)
            recs = d.docinfo._records(Tag.NUMBERING)
        except pyhangeul.PyHangeulError:
            continue
        for r in recs:
            assert NumberingRecord.parse(r.payload).to_bytes() == r.payload
            seen += 1
    if not seen:
        pytest.skip("corpus not checked out")


def test_hwp5_records_are_laid_out_like_hancom():
    # the template's numbering 1 (Hancom 5.0.5.0, 172 bytes) differs only in its start
    # UINT16 (0 there; Hancom writes 1 for lists it makes, see the verified rules)
    blank = pyhangeul.new("hwp").docinfo._records(Tag.NUMBERING)[0].payload
    n = Numbering()
    ours = build_numbering(n.formats, n.styles, 1)
    assert len(ours) == len(blank) == 172
    assert ours == blank[:142] + b"\x01\x00" + blank[144:]
    assert NumberingRecord.parse(ours).start == 1
    # noori.hwp's bullet "-"
    assert build_bullet("-").hex() == "0800000000003200ffffffff2d000000000000000000000000"


def test_hwp5_para_shape_bits():
    d = pyhangeul.new("hwp")
    p = d.add_paragraph("x", numbering=Numbering(level=3))
    ps = ParaShape.parse(d.docinfo.para_shape_payload(p.para_shape_id))
    assert (ps.field(23, 24), ps.field(25, 27), ps.head_id) == (2, 3, 2)
    p.bullet = "-"
    ps = ParaShape.parse(d.docinfo.para_shape_payload(p.para_shape_id))
    assert (ps.field(23, 24), ps.field(25, 27), ps.head_id) == (3, 0, 1)


def test_validators_flag_missing_definitions():
    d = pyhangeul.new("hwpx")
    p = d.add_paragraph("x", bullet="-")
    pr = d.header._para_pr(p.para_pr_id)
    next(e for e in pr if e.tag.endswith("heading")).set("idRef", "9")
    assert any("missing bullet" in x for x in d.validate())
    h = pyhangeul.new("hwp")
    q = h.add_paragraph("x", bullet="-")
    rec = h.docinfo._para_shape_records()[q.para_shape_id]
    ps = ParaShape.parse(rec.payload)
    ps.head_id = 9
    rec.payload = ps.to_bytes()
    assert any("refers to bullet 9" in x for x in h.validate())


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_heads(tmp_path):
    paths = []
    for fmt in FORMATS:
        path = tmp_path / f"lists.{fmt}"
        _outline(pyhangeul.new(fmt)).save(path)
        paths.append(path)
    res = java_read_results(paths)
    for path in paths:
        r = res[str(path)]
        assert r.ok, r.text
        heads = r.heads
        assert [h.kind for h in heads] == ["NONE", "BULLET", "BULLET"] + ["NUMBER"] * 6 + ["NONE"]
        assert [h.level for h in heads[3:9]] == [0, 1, 1, 2, 0, 1]
        assert heads[1].definition == "-"
        assert heads[3].definition == "^1.|DIGIT"
        assert heads[4].definition == "^2.|HANGUL_SYLLABLE"
        # both libraries count simple lists the way we do
        assert [h.marker or None for h in heads] == EXPECTED


@pytest.mark.parametrize("fmt", FORMATS)
def test_tables_do_not_inherit_heads(fmt):
    d = pyhangeul.new(fmt)
    d.add_paragraph("번호", numbering=0)
    t = d.add_table(1, 2)
    assert [p.list_marker for p in d.iter_paragraphs()][1:] == [ListMarker("number", "1.", 0)] + [
        None
    ] * 4
    t.cell(0, 1).add_paragraph("칸", numbering=0)
    assert _markers(_reread(fmt, d))[1] == "1."
    assert [m.text for m in d.list_markers().values()] == ["1.", "2."]
