"""Tables and pictures inside table cells (#19)."""

import pytest

import pyhangeul
from pyhangeul import Align
from pyhangeul.hwp5.cfb_check import check_compound_file
from pyhangeul.units import mm

from .independent import independent_open
from .oracles import java_available, java_read_results
from .test_picture import png

FORMATS = ["hwp", "hwpx"]
LOGO = png(40, 10)


def _build(fmt):
    """A press-release head box: logo and title in one cell, a nested approval table."""
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "앞"
    t = d.add_table(2, 2)
    head = t.cell(0, 0)
    head.add_paragraph("머리")
    inner = head.add_table(2, 3)
    inner.cell(1, 2).text = "안"
    inner.cell(0, 0).add_table(1, 1).cell(0, 0).text = "깊이3"
    head.add_picture(LOGO, height=mm(8))
    t.cell(1, 1).add_picture(png(20, 20))
    t.cell(0, 1).text = "옆"
    d.add_paragraph("뒤")
    return d


@pytest.mark.parametrize("fmt", FORMATS)
def test_cell_objects_reread(fmt):
    data = _build(fmt).to_bytes()
    independent_open(fmt, data)
    if fmt == "hwp":
        assert check_compound_file(data) == []
    d = pyhangeul.open(data)
    assert d.validate() == []
    head = d.tables[0].cell(0, 0)
    # the blank cell's empty paragraph became "머리"; the picture took the spare paragraph
    # behind the table
    assert [p.text for p in head.paragraphs] == ["머리", "", ""]
    assert [len(p.tables) for p in head.paragraphs] == [0, 1, 0]
    [inner] = head.tables
    [logo] = head.pictures
    assert (logo.height, logo.data) == (mm(8), LOGO)
    assert inner.cell(1, 2).text == "안"
    assert inner.cell(0, 0).tables[0].cell(0, 0).text == "깊이3"
    corner = d.tables[0].cell(1, 1)
    assert len(corner.paragraphs) == 1 and len(corner.pictures) == 1


@pytest.mark.parametrize("fmt", FORMATS)
def test_widths_follow_the_cell(fmt):
    d = _build(fmt)
    t = d.tables[0]
    inner = t.cell(0, 0).tables[0]
    cell_inner = t.cell(0, 0).width - 1020  # minus the default inner margins
    assert inner.width == cell_inner - 2 * 141  # minus the table's outer margins
    deep = inner.cell(0, 0).tables[0]
    assert deep.width == inner.cell(0, 0).width - 1020 - 2 * 141
    wide = t.cell(0, 1).add_picture(png(2000, 10))
    assert wide.width == t.cell(0, 1).width - 1020
    with pytest.raises(ValueError, match="only"):
        t.cell(0, 1).add_table(1, 2, col_widths=[cell_inner, cell_inner])


def test_both_formats_agree():
    shapes = []
    for fmt in FORMATS:
        d = pyhangeul.open(_build(fmt).to_bytes())
        shapes.append(
            (
                [(t.rows, t.cols, t.width, t.height) for t in d.iter_tables()],
                [(p.width, p.height) for p in d.iter_pictures()],
                d.text,
            )
        )
    assert shapes[0] == shapes[1]


@pytest.mark.parametrize("fmt", FORMATS)
def test_iter_tables_and_pictures(fmt):
    d = pyhangeul.open(_build(fmt).to_bytes())
    assert [(t.rows, t.cols) for t in d.iter_tables()] == [(2, 2), (2, 3), (1, 1)]
    assert [(t.rows, t.cols) for t in d.iter_tables(nested=False)] == [(2, 2)]
    assert d.tables == list(d.iter_tables(nested=False))
    assert next(d.iter_pictures()).data == LOGO
    assert len(list(d.iter_pictures())) == 2 == len(d.pictures)
    assert list(d.iter_pictures(nested=False)) == []


@pytest.mark.parametrize("fmt", FORMATS)
def test_text_order(fmt):
    data = _build(fmt).to_bytes()
    d = pyhangeul.open(data)
    words = [w for w in d.text.split("\n") if w]
    assert words == ["앞", "머리", "깊이3", "안", "옆", "뒤"]
    assert pyhangeul.extract_text(data) == d.text


@pytest.mark.parametrize("fmt", FORMATS)
def test_add_paragraph_keeps_explicit_blank_lines(fmt):
    d = pyhangeul.new(fmt)
    c = d.add_table(1, 1).cell(0, 0)
    c.add_paragraph("가", bold=True)
    c.add_paragraph("")
    c.add_paragraph("나", align="center")
    d2 = pyhangeul.open(d.to_bytes())
    c2 = d2.tables[0].cell(0, 0)
    assert [p.text for p in c2.paragraphs] == ["가", "", "나"]
    assert c2.paragraphs[0].runs[0].char_format.bold
    assert c2.paragraphs[2].align is Align.CENTER


def test_hwp5_levels_and_line_positions():
    from pyhangeul.hwp5.document import _segs
    from pyhangeul.hwp5.tags import Tag

    d = pyhangeul.open(_build("hwp").to_bytes())
    head = d.tables[0].cell(0, 0)
    paras = head._list.paras()
    level = paras[0].level
    holder = paras[1]
    [ctrl] = [c for c in holder.children if c.tag == Tag.CTRL_HEADER]
    assert ctrl.level == level + 1  # a nested table's control sits one level below
    # the cell's paragraphs start at the top and follow each other
    tops = [_segs(p)[0].vert_pos for p in paras]
    assert tops[0] == 0 and tops == sorted(tops) and len(set(tops)) == 3


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_nested_objects(tmp_path):
    paths = []
    for fmt in FORMATS:
        path = tmp_path / f"nested.{fmt}"
        _build(fmt).save(path)
        paths.append(path)
    res = java_read_results(paths)
    ours = pyhangeul.open(paths[0].read_bytes())
    widths = [t.width for t in ours.iter_tables()]
    for path in paths:
        r = res[str(path)]
        assert r.ok, r.text
        assert [(t.depth, t.rows, t.cols, t.width) for t in r.tables] == [
            (0, 2, 2, widths[0]), (1, 2, 3, widths[1]), (2, 1, 1, widths[2]),
        ]  # fmt: skip
        assert r.pictures[0][2:] == (mm(8), len(LOGO))
        assert len(r.pictures) == 2
        for word in ("머리", "깊이3", "안", "옆"):
            assert word in r.text
