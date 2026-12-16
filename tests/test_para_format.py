"""Paragraph format (#15): alignment, margins, indent, spacing, line spacing, line breaking."""

import pytest

import pyhangeul
from pyhangeul.hwp5.structs import parse_line_segs
from pyhangeul.hwp5.tags import Tag
from pyhangeul.model import Align, LineSpacing, ParaFormat
from pyhangeul.units import mm, pt

from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]

ALL = dict(
    align=Align.CENTER,
    left=mm(5),
    right=pt(3),
    indent=-pt(14),
    space_before=pt(6),
    space_after=pt(2),
    line_spacing=LineSpacing.fixed(pt(20)),
    word_break="word",
    latin_break="hyphen",
    keep_with_next=True,
    keep_lines=True,
    widow_orphan=True,
    page_break_before=True,
)


def test_new_documents_start_with_the_same_format():
    a, b = (pyhangeul.new(f).paragraphs[0].para_format for f in FORMATS)
    assert a == b
    assert a.line_spacing == LineSpacing.percent(160)


@pytest.mark.parametrize("fmt", FORMATS)
def test_every_field_round_trips(fmt):
    d = pyhangeul.new(fmt)
    p = d.add_paragraph("모든 문단 모양", **ALL)
    assert p.para_format == ParaFormat(**ALL)
    data = d.to_bytes()
    independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    assert d.paragraphs[-1].para_format == ParaFormat(**ALL)
    assert d.paragraphs[-1].text == "모든 문단 모양"


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize(
    "spacing",
    [
        LineSpacing.percent(130),
        LineSpacing.fixed(pt(18)),
        LineSpacing.between_lines(pt(4)),
        LineSpacing.at_least(pt(12)),
    ],
)
def test_line_spacing_kinds(fmt, spacing):
    d = pyhangeul.new(fmt)
    d.add_paragraph("줄 간격", line_spacing=spacing)
    d = pyhangeul.open(d.to_bytes())
    assert d.paragraphs[-1].line_spacing == spacing


@pytest.mark.parametrize("fmt", FORMATS)
def test_property_setters_and_coercion(fmt):
    d = pyhangeul.new(fmt)
    p = d.add_paragraph("속성")
    p.align = "right"
    p.indent = pt(14)
    p.line_spacing = 145
    p.left, p.right = mm(5), 0
    assert (p.align, p.indent, p.line_spacing, p.left) == (
        Align.RIGHT,
        1400,
        LineSpacing.percent(145),
        mm(5),
    )
    with pytest.raises(ValueError):
        p.align = "middle"
    with pytest.raises(ValueError):
        p.word_break = "syllable"
    with pytest.raises(TypeError):
        p.set_para_format(colour="red")


@pytest.mark.parametrize("fmt", FORMATS)
def test_both_formats_agree(fmt):
    d = pyhangeul.new(fmt)
    for a in Align:
        d.add_paragraph(a.name, align=a, indent=pt(10) if a is Align.LEFT else -pt(10))
    d = pyhangeul.open(d.to_bytes())
    got = [(p.text, p.align, p.indent) for p in d.paragraphs[1:]]
    assert got == [(a.name, a, pt(10) if a is Align.LEFT else -pt(10)) for a in Align]


@pytest.mark.parametrize("fmt", FORMATS)
def test_formats_are_interned(fmt):
    d = pyhangeul.new(fmt)

    def count():
        if fmt == "hwpx":
            return len(d.header.para_props)
        return len(d.docinfo._para_shape_records())

    d.add_paragraph("a", align="center", indent=pt(5))
    n = count()
    for _ in range(4):
        d.add_paragraph("b", align="center", indent=pt(5))
    assert count() == n
    d.paragraphs[-1].align = "justify"
    d.paragraphs[-1].align = "center"
    assert count() == n + 1  # the justified variant stays, but center is reused


@pytest.mark.parametrize("fmt", FORMATS)
def test_cell_paragraph_format(fmt):
    d = pyhangeul.new(fmt)
    t = d.add_table(1, 2)
    t.cell(0, 0).paragraphs[0].align = "center"
    t.cell(0, 0).text = "가운데"
    d = pyhangeul.open(d.to_bytes())
    assert d.validate() == []
    assert d.tables[0].cell(0, 0).paragraphs[0].align is Align.CENTER
    assert d.tables[0].cell(0, 1).paragraphs[0].align is not Align.CENTER


def test_hwpx_writes_case_and_doubled_default():
    d = pyhangeul.new("hwpx")
    p = d.add_paragraph("x", indent=-1400, left=500, space_before=2500)
    p.line_spacing = LineSpacing.fixed(2000)
    pp = d.header._para_pr(p.para_pr_id)
    case = pp.find(".//{*}case")
    default = pp.find(".//{*}default")
    for name, v in (("intent", -1400), ("left", 500), ("prev", 2500)):
        assert case.find(f"{{*}}margin/{{*}}{name}").get("value") == str(v)
        assert default.find(f"{{*}}margin/{{*}}{name}").get("value") == str(2 * v)
    assert case.find("{*}lineSpacing").get("value") == "2000"
    assert default.find("{*}lineSpacing").get("value") == "4000"
    p.line_spacing = 150  # percentages are not doubled
    pp = d.header._para_pr(p.para_pr_id)
    assert {e.get("value") for e in pp.iter() if e.tag.endswith("lineSpacing")} == {"150"}


def test_hwpx_validator_catches_inconsistent_branches():
    d = pyhangeul.new("hwpx")
    p = d.add_paragraph("x", left=500)
    pp = d.header._para_pr(p.para_pr_id)
    pp.find(".//{*}default/{*}margin/{*}left").set("value", "500")
    assert any("twice the case value" in x for x in d.validate())


def _segs(p):
    return parse_line_segs(p.record.child(Tag.PARA_LINE_SEG).payload)


def test_hwp5_line_cache_follows_the_format():
    d = pyhangeul.new("hwp")
    first = d.paragraphs[0]
    p = d.add_paragraph("한 줄\n두 줄", left=mm(5), right=pt(10), space_before=pt(10))
    p.line_spacing = 200
    q = d.add_paragraph("다음", space_before=0)
    p.space_after = pt(4)
    width = d.sections[0].text_width
    a, b = _segs(p)
    # margins are in the cache, the indent is not
    assert (a.horz_pos, a.horz_size) == (mm(5), width - mm(5) - pt(10))
    assert (a.spacing, b.spacing) == (1000, 1000)  # 200% of a 10pt line
    f = _segs(first)[-1]
    assert a.vert_pos == f.vert_pos + f.vert_size + f.spacing + pt(10)
    assert b.vert_pos == a.vert_pos + a.vert_size + a.spacing
    (c,) = _segs(q)
    assert c.vert_pos == b.vert_pos + b.vert_size + b.spacing + pt(4)
    data = d.to_bytes()
    independent_open("hwp", data)
    assert pyhangeul.open(data).validate() == []


def test_hwp5_text_edits_keep_the_line_spacing():
    d = pyhangeul.new("hwp")
    p = d.add_paragraph("x", line_spacing=LineSpacing.fixed(pt(20)))
    p.text = "첫 줄\n둘째 줄"
    assert [s.spacing for s in _segs(p)] == [1000, 1000]  # 20pt line − 10pt text


def test_hwp5_shape_lengths_are_doubled():
    from pyhangeul.hwp5.structs import ParaShape

    d = pyhangeul.new("hwp")
    p = d.add_paragraph("x", indent=-1400, line_spacing=LineSpacing.fixed(2000))
    ps = ParaShape.parse(d.docinfo.para_shape_payload(p.para_shape_id))
    assert (ps.indent, ps.line_space, ps.line_space2) == (-2800, 4000, 4000)
    assert ps.field(0, 1) == ps.attr3 & 0x1F == 1


@needs_hancom
@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_hancom_reads_paragraph_formats(fmt, tmp_path):
    want = [
        ("CENTER", 0, 0, 1400, 0, 0, LineSpacing.percent(160)),
        ("RIGHT", mm(5), pt(3), -pt(14), pt(6), pt(2), LineSpacing.fixed(pt(20))),
        ("JUSTIFY", 0, 0, 0, 0, 0, LineSpacing.between_lines(pt(4))),
        ("DISTRIBUTE", 0, 0, 0, 0, 0, LineSpacing.at_least(pt(12))),
    ]
    d = pyhangeul.new(fmt)
    d.paragraphs[0].set_para_format(align="center", indent=1400)
    d.add_paragraph("b", **{**ALL, "align": "right"})
    d.add_paragraph("c", line_spacing=LineSpacing.between_lines(pt(4)), **_plain())
    d.add_paragraph("d", line_spacing=LineSpacing.at_least(pt(12)), **_plain("distribute"))
    path = tmp_path / f"para.{fmt}"
    d.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    for doc in (got.hwp, got.hwpx):
        have = [p.para_format for p in doc.paragraphs]
        assert [
            (
                f.align.value,
                f.left,
                f.right,
                f.indent,
                f.space_before,
                f.space_after,
                f.line_spacing,
            )
            for f in have
        ] == want


def _plain(align="justify"):
    return dict(align=align, left=0, right=0, indent=0, space_before=0, space_after=0)


def test_hwp5_table_pushes_later_paragraphs_down():
    d = pyhangeul.new("hwp")
    d.paragraphs[0].text = "앞"
    after = d.add_paragraph("뒤")
    before = _segs(after)[0].vert_pos
    d.paragraphs[0].insert_table_after(3, 2)
    anchor = d.paragraphs[1]
    a = _segs(anchor)[0]
    assert _segs(after)[0].vert_pos == a.vert_pos + a.vert_size + a.spacing
    assert _segs(after)[0].vert_pos > before
