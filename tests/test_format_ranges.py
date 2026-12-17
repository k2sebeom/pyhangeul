"""Format values Hancom does not take are refused before anything changes (#91).

Hancom's dialogs give the ranges: 글자 모양 "1.0 ~ 4096.0 pt", 문단 모양 줄 간격
"0 ~ 500 %", margins and indent within the body width, space before/after from 0 to the
paper height. Out of them, ValueError and the document as it was; the bounds themselves go
in, and the validators catch what an earlier version let through."""

import pytest

import pyhangeul
from pyhangeul import LineSpacing
from pyhangeul.hwp5.structs import CharShape, ParaShape
from pyhangeul.hwp5.tags import Tag
from pyhangeul.units import pt

from .fixtures import fixture
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]
BODY = 42520  # A4 with 30 mm margins: 59528 - 2 * 8504
PAPER = 84186  # edit_base's A4 height, as Hancom wrote it


def _state(doc):
    return [(p.text, p.para_format, [r.char_format for r in p.runs]) for p in doc.paragraphs]


BAD_CHAR = [dict(size=0), dict(size=-5), dict(size=99), dict(size=409601), dict(size=10**7)]
BAD_PARA = [
    dict(line_spacing=-10),
    dict(line_spacing=501),
    dict(line_spacing=LineSpacing.fixed(-1)),
    dict(line_spacing=LineSpacing.at_least(-100)),
    dict(left=BODY + 1),
    dict(left=10**9),
    dict(right=-BODY - 1),
    dict(indent=-(10**9)),
    dict(indent=BODY + 1),
    dict(space_before=-100),
    dict(space_after=-1),
    dict(space_before=PAPER + 1),
]


def _ids(kws):
    return ["-".join(f"{k}={v}" for k, v in kw.items()) for kw in kws]


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("kw", BAD_CHAR + BAD_PARA, ids=_ids(BAD_CHAR + BAD_PARA))
def test_add_paragraph_refuses_and_adds_nothing(fmt, kw):
    doc = pyhangeul.open(fixture("edit_base", fmt))
    before = _state(doc)
    with pytest.raises(ValueError, match="must be between"):
        doc.add_paragraph("y", **kw)
    with pytest.raises(ValueError, match="must be between"):
        doc.paragraphs[0].insert_paragraph_before("y", **kw)
    assert _state(doc) == before
    data = doc.to_bytes()
    independent_open(fmt, data)
    assert pyhangeul.open(data).validate() == []


@pytest.mark.parametrize("fmt", FORMATS)
def test_unknown_keyword_adds_nothing(fmt):
    doc = pyhangeul.open(fixture("edit_base", fmt))
    before = _state(doc)
    with pytest.raises(TypeError, match="unknown character format fields"):
        doc.add_paragraph("y", bold=True, colour="#FF0000")
    assert _state(doc) == before


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("kw", BAD_CHAR, ids=_ids(BAD_CHAR))
def test_char_size_refused_everywhere(fmt, kw):
    doc = pyhangeul.open(fixture("edit_base", fmt))
    before = _state(doc)
    p = doc.paragraphs[0]
    with pytest.raises(ValueError, match="size must be between 100 and 409600"):
        p.add_run("보이지 않음", **kw)
    with pytest.raises(ValueError, match="size must be between"):
        p.runs[0].set_format(bold=True, **kw)
    with pytest.raises(ValueError, match="size must be between"):
        p.runs[0].size = kw["size"]
    with pytest.raises(ValueError, match="size must be between"):
        doc.styles["바탕글"].set_format(**kw)
    with pytest.raises(ValueError, match="size must be between"):
        doc.add_style("새 스타일", **kw)
    assert _state(doc) == before
    assert "새 스타일" not in doc.styles


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("kw", BAD_PARA, ids=_ids(BAD_PARA))
def test_para_values_refused_everywhere(fmt, kw):
    doc = pyhangeul.open(fixture("edit_base", fmt))
    before = _state(doc)
    p = doc.paragraphs[0]
    with pytest.raises(ValueError, match="must be between"):
        p.set_para_format(align="center", **kw)
    ((key, value),) = kw.items()
    with pytest.raises(ValueError, match="must be between"):
        setattr(p, key, value)
    with pytest.raises(ValueError, match="must be between"):
        doc.styles["바탕글"].set_para_format(**kw)
    with pytest.raises(ValueError, match="must be between"):
        doc.add_style("새 스타일", **kw)
    assert _state(doc) == before


@pytest.mark.parametrize("fmt", FORMATS)
def test_room_follows_the_widest_page(fmt):
    """A landscape section widens the body (and shortens the paper) the limits use."""
    doc = pyhangeul.open(fixture("edit_base", fmt))
    with pytest.raises(ValueError, match="left must be between"):
        doc.add_paragraph("y", left=BODY + 1000)
    doc.sections[0].landscape = True
    p = doc.add_paragraph("y", left=BODY + 1000, space_before=59528)
    assert p.para_format.left == BODY + 1000
    with pytest.raises(ValueError, match="space_before must be between 0 and 59528"):
        doc.add_paragraph("y", space_before=59529)


def _bounds(doc):
    doc.add_paragraph("작은 글자", size=100)
    doc.add_paragraph("큰 글자", size=409600)
    doc.add_paragraph("줄 간격 0", line_spacing=0)
    doc.add_paragraph("줄 간격 500", line_spacing=500)
    doc.add_paragraph("여백 끝", left=BODY, right=-BODY, indent=-BODY)
    doc.add_paragraph("간격 끝", space_before=0, space_after=PAPER)
    doc.add_paragraph("고정 줄 간격", line_spacing=LineSpacing.fixed(0))


@pytest.mark.parametrize("fmt", FORMATS)
def test_bounds_go_in(fmt):
    doc = pyhangeul.open(fixture("edit_base", fmt))
    _bounds(doc)
    data = doc.to_bytes()
    independent_open(fmt, data)
    back = pyhangeul.open(data)
    assert back.validate() == []
    ps = back.paragraphs[-7:]
    assert [p.runs[0].size for p in ps[:2]] == [100, 409600]
    assert [p.para_format.line_spacing.value for p in ps[2:4]] == [0, 500]
    f = ps[4].para_format
    assert (f.left, f.right, f.indent) == (BODY, -BODY, -BODY)
    assert ps[5].para_format.space_after == PAPER


def test_validators_catch_bad_values_hwp5():
    """What an earlier pyhangeul (or a COM script: Hancom's automation takes anything)
    wrote: a 0 or negative size, a negative line spacing."""
    doc = pyhangeul.open(fixture("blank", "hwp"))
    info = doc.docinfo
    cs = CharShape.parse(info.char_shape_records[0].payload)
    cs.base_size = -5
    info.char_shape_records[0].payload = cs.to_bytes()
    rec = next(r for root in info.roots for r in root.walk() if r.tag == Tag.PARA_SHAPE)
    ps = ParaShape.parse(rec.payload)
    ps.set_field(0, 1, 0)
    ps.line_space = -10
    if ps.has("attr3"):
        ps.attr3 &= ~0x1F
        ps.line_space2 = 4294967286
    rec.payload = ps.to_bytes()
    info.dirty = True
    problems = pyhangeul.open(doc.to_bytes(validate=False)).validate()
    assert any("CHAR_SHAPE 0 size -5 out of range" in p for p in problems), problems
    assert any("PARA_SHAPE 0 line spacing" in p for p in problems), problems


def test_validators_catch_bad_values_hwpx():
    doc = pyhangeul.open(fixture("blank", "hwpx"))
    header = doc.header.root
    char_pr = next(e for e in header.iter() if e.tag.endswith("}charPr"))
    char_pr.set("height", "0")
    spacing = next(e for e in header.iter() if e.tag.endswith("}lineSpacing"))
    spacing.set("type", "PERCENT")
    spacing.set("value", "-10")
    doc.header.dirty = True
    problems = pyhangeul.open(doc.to_bytes(validate=False)).validate()
    assert any("charPr 0 height '0' out of range" in p for p in problems), problems
    assert any("line spacing '-10' out of range" in p for p in problems), problems


def test_hwp5_negative_line_spacing_no_longer_breaks_saving():
    """Before #91: struct.error, with the paragraph already in."""
    doc = pyhangeul.open(fixture("blank", "hwp"))
    n = len(doc.paragraphs)
    with pytest.raises(ValueError):
        doc.add_paragraph("y", line_spacing=-10)
    assert len(doc.paragraphs) == n
    doc.to_bytes()


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_keeps_the_bounds(fmt, tmp_path):
    doc = pyhangeul.open(fixture("edit_base", fmt))
    _bounds(doc)
    doc.add_paragraph("보통", size=pt(10))
    path = tmp_path / f"bounds.{fmt}"
    doc.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    for back in (got.hwp, got.hwpx):
        assert back.validate() == []
        ps = back.paragraphs[-8:]
        assert [p.runs[0].size for p in ps[:2]] == [100, 409600]
        assert [p.para_format.line_spacing.value for p in ps[2:4]] == [0, 500]
