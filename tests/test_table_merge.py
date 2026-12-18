"""Merging and splitting table cells (#18)."""

import struct

import pytest

import pyhangeul
from pyhangeul.hwp5.tags import Tag

from .corpus import params
from .fixtures import all_files, fixture
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]


def _grid(fmt, rows, cols):
    d = pyhangeul.new(fmt)
    t = d.add_table(rows, cols)
    for r in range(rows):
        for c in range(cols):
            t.cell(r, c).text = f"R{r}C{c}"
    return d, t


def _layout(t):
    return [(c.row, c.col, c.row_span, c.col_span, [p.text for p in c.paragraphs]) for c in t.cells]


def _reread(fmt, d):
    data = d.to_bytes()
    independent_open(fmt, data)
    again = pyhangeul.open(data)
    assert again.validate() == []
    return again


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize(
    ("name", "rows", "cols", "area"),
    [("table_merge_3x3_a1c2", 3, 3, (0, 0, 1, 2)), ("table_merge_2x2_whole", 2, 2, (0, 0, 1, 1))],
)
def test_merge_matches_hancom(fmt, name, rows, cols, area):
    """Hancom made, filled, merged and saved these tables (scripts/make-fixtures.py)."""
    hancom = pyhangeul.open(fixture(name, fmt)).tables[0]
    d, t = _grid(fmt, rows, cols)
    h = t.cell(0, 0).height
    t.merge(*area)
    t2 = _reread(fmt, d).tables[0]
    assert (t2.rows, t2.cols) == (hancom.rows, hancom.cols)
    assert _layout(t2) == [(r, c, rs, cs, texts) for r, c, rs, cs, texts in _layout(hancom)]
    # the merged cell is as tall as the rows it covered (564 = 2 x 282 in both Hancom files)
    assert hancom.cell(0, 0).height == 564
    assert t2.cell(0, 0).height == (area[2] - area[0] + 1) * h


@pytest.mark.parametrize("fmt", FORMATS)
def test_vertical_merge_keeps_rows(fmt):
    d, t = _grid(fmt, 3, 3)
    w, h = t.cell(0, 0).width, t.cell(0, 0).height
    m = t.merge(0, 0, 1, 0)
    assert (m.row, m.col, m.row_span, m.col_span) == (0, 0, 2, 1)
    assert t.cell(1, 0) == m
    t2 = _reread(fmt, d).tables[0]
    assert (t2.rows, t2.cols, len(t2.cells)) == (3, 3, 8)
    m2 = t2.cell(1, 0)
    assert (m2.row, m2.row_span, m2.width, m2.height) == (0, 2, w, 2 * h)
    assert [p.text for p in m2.paragraphs] == ["R0C0", "R1C0"]
    assert t2.cell(1, 1).text == "R1C1"


@pytest.mark.parametrize("fmt", FORMATS)
def test_approval_box(fmt):
    """결재란: a title cell spanning both rows, positions above signatures."""
    d = pyhangeul.new(fmt)
    t = d.add_table(2, 4)
    t.merge(0, 0, 1, 0).text = "결재"
    for c, who in enumerate(("담당", "과장", "국장"), start=1):
        t.cell(0, c).text = who
    t2 = _reread(fmt, d).tables[0]
    assert [(c.row, c.col, c.row_span, c.text) for c in t2.cells] == [
        (0, 0, 2, "결재"), (0, 1, 1, "담당"), (0, 2, 1, "과장"), (0, 3, 1, "국장"),
        (1, 1, 1, ""), (1, 2, 1, ""), (1, 3, 1, ""),
    ]  # fmt: skip


@pytest.mark.parametrize("fmt", FORMATS)
def test_blank_cells_add_no_empty_paragraphs(fmt):
    d = pyhangeul.new(fmt)
    t = d.add_table(2, 3)
    t.cell(0, 1).text = "B"  # blank top-left cell, filled covered cell
    t.cell(1, 0).text = "A"  # filled top-left cell, blank covered cells
    assert [p.text for p in t.merge(0, 0, 0, 1).paragraphs] == ["B"]
    assert [p.text for p in t.merge(1, 0, 1, 2).paragraphs] == ["A"]
    assert (t.rows, t.cols) == (2, 2)  # no cell starts in column 1 any more: it folds away
    blank = d.add_table(1, 2)
    assert [p.text for p in blank.merge(0, 0, 0, 1).paragraphs] == [""]
    _reread(fmt, d)


@pytest.mark.parametrize("fmt", FORMATS)
def test_merge_keeps_runs_and_nested_tables(fmt):
    d, t = _grid(fmt, 2, 2)
    t.cell(0, 1).paragraphs[0].add_run("굵게", bold=True)
    t.cell(1, 1).paragraphs[0].insert_table_after(1, 2).cell(0, 1).text = "안쪽"
    t.merge(0, 1, 1, 1)
    t2 = _reread(fmt, d).tables[0]
    m = t2.cell(0, 1)
    assert m.paragraphs[0].runs[-1].char_format.bold
    [inner] = [x for p in m.paragraphs for x in p.tables]
    assert inner.cell(0, 1).text == "안쪽"


@pytest.mark.parametrize("fmt", FORMATS)
def test_merging_merged_cells(fmt):
    d, t = _grid(fmt, 4, 4)
    t.merge(0, 0, 0, 1)
    t.merge(1, 0, 1, 1)
    with pytest.raises(ValueError, match="crosses"):
        t.merge(0, 1, 1, 2)
    m = t.merge(0, 0, 1, 1)  # both merged cells lie inside
    assert (m.row_span, m.col_span) == (2, 2)
    assert [p.text for p in m.paragraphs] == ["R0C0", "R0C1", "R1C0", "R1C1"]
    with pytest.raises(IndexError):
        t.merge(3, 3, 4, 4)
    assert t.merge(2, 2, 2, 2) == t.cell(2, 2)  # one cell: nothing to do
    _reread(fmt, d)


@pytest.mark.parametrize("fmt", FORMATS)
def test_whole_rows_fold_into_one(fmt):
    d, t = _grid(fmt, 4, 3)
    h = t.cell(0, 0).height
    t.merge(0, 2, 3, 2)  # a column of four
    t.merge(1, 0, 2, 1)  # row 2 is left with no cell starting in it: it folds away
    assert (t.rows, t.cols) == (3, 3)
    assert (t.cell(0, 2).row_span, t.cell(0, 2).height) == (3, 4 * h)
    assert (t.cell(1, 0).row_span, t.cell(1, 0).height) == (1, 2 * h)
    t.merge(0, 0, 2, 1)
    t2 = _reread(fmt, d).tables[0]
    # every row of the area lost its own cells: one row remains
    assert (t2.rows, t2.cols) == (1, 2)
    spans = [(c.row, c.col, c.row_span, c.col_span) for c in t2.cells]
    assert spans == [(0, 0, 1, 1), (0, 1, 1, 1)]
    assert t2.cell(0, 1).height == 4 * h


def test_both_formats_agree():
    out = []
    for fmt in FORMATS:
        d, t = _grid(fmt, 4, 5)
        t.merge(0, 0, 1, 1)
        t.merge(2, 2, 3, 4)
        t.merge(0, 4, 1, 4)
        t2 = pyhangeul.open(d.to_bytes()).tables[0]
        out.append([(*x, c.width, c.height) for x, c in zip(_layout(t2), t2.cells, strict=True)])
    assert out[0] == out[1]


def test_hwp5_table_record_counts():
    d, t = _grid("hwp", 3, 3)
    t.merge(0, 0, 0, 2)
    t.merge(1, 0, 2, 0)
    rec = pyhangeul.open(d.to_bytes()).tables[0].ctrl.child(Tag.TABLE)
    rows, cols = struct.unpack_from("<HH", rec.payload, 4)
    assert (rows, cols) == (3, 3)
    assert struct.unpack_from("<3H", rec.payload, 18) == (1, 3, 2)


@pytest.mark.parametrize("fmt", FORMATS)
def test_split_back(fmt):
    d, t = _grid(fmt, 3, 4)
    t.cell(0, 0).fill = "#FFFF00"
    widths = t.col_widths
    t.merge(0, 0, 1, 1)
    pieces = t.cell(1, 1).split()
    assert [(c.row, c.col) for c in pieces] == [(0, 0), (0, 1), (1, 0), (1, 1)]
    t2 = _reread(fmt, d).tables[0]
    assert len(t2.cells) == 12 and t2.col_widths == widths
    assert [p.text for p in t2.cell(0, 0).paragraphs] == ["R0C0", "R0C1", "R1C0", "R1C1"]
    assert [t2.cell(r, c).text for r, c in ((0, 1), (1, 0), (1, 1))] == ["", "", ""]
    assert all(t2.cell(r, c).fill == "#FFFF00" for r in range(2) for c in range(2))
    assert t2.cell(1, 2).text == "R1C2"


def _sliver(fmt):
    """A 2x4 table whose third column (40 wide) only merged cells span: two near column
    edges, as under the '지점' header of 2018-11-weather-october.hwp (#98)."""
    d = pyhangeul.new(fmt)
    t = d.add_table(2, 4)
    t.col_widths = [10000, 3000, 40, 20000]
    t.merge(0, 2, 0, 3)
    t.merge(1, 1, 1, 2)
    t.cell(0, 2).text = "지점"
    return d, t


@pytest.mark.parametrize("fmt", FORMATS)
def test_table_width_as_hancom_lays_it_out(fmt):
    """Hancom saves the width it lays the cells out to (``table_layout_width``): a column at
    least 100 wide, a cell at least its inner margins + 283, the wider of rows that
    disagree. pyhangeul stores the same (#98)."""
    hancom = pyhangeul.open(fixture("table_layout_width", fmt)).tables
    assert [t.width for t in hancom] == [33100, 21217, 30500]
    assert [t._layout_edges()[-1] for t in hancom] == [33100, 21217, 30500]
    d, t = _sliver(fmt)
    assert t.width == 33100  # the sliver column is drawn 100 wide
    b = d.add_table(1, 4)
    b.cell(0, 1).margin = pyhangeul.Margins(0, 141, 141, 141)
    b.cell(0, 2).margin = pyhangeul.Margins(510, 0, 141, 141)
    b.col_widths = [10000, 60, 60, 10000]
    assert b.width == 21217  # 10000 + (141 + 283) + (510 + 283) + 10000
    _reread(fmt, d)


@pytest.mark.parametrize("path", params(all_files()))
def test_hancom_tables_are_as_wide_as_their_layout(path):
    """The layout rule holds for every table Hancom saved (calibration of ``layout_edges``;
    the 20 benchmark documents agree too: 380 tables)."""
    doc = pyhangeul.open(path)
    for t in doc.iter_tables():
        assert t.width == t._layout_edges()[-1]


@pytest.mark.parametrize("fmt", FORMATS)
def test_split_across_a_sliver_column(fmt):
    """Splitting the cell over the sliver column makes a 100 wide cell, narrower than its
    margins + 283: Hancom draws its column wider and saves a wider table, so pyhangeul
    stores that width and the other cells keep theirs (#98)."""
    d, t = _sliver(fmt)
    m = t.cell(0, 2).margin
    pieces = t.cell(0, 2).split()
    assert [(c.col, c.width) for c in pieces] == [(2, 100), (3, 19940)]
    assert [(c.col, c.width) for c in t.cells if c.row == 1] == [(0, 10000), (1, 3040), (3, 20000)]
    assert t.width == 13000 + m.left + m.right + 283 + 20000
    again = _reread(fmt, d).tables[0]
    assert again.width == t.width


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_keeps_split_sliver_and_inserted_columns(fmt, tmp_path):
    d, t = _sliver(fmt)
    t.cell(0, 2).split()
    t2 = d.add_table(2, 4)
    t2.col_widths = [10000, 3000, 40, 20000]
    t2.merge(0, 2, 0, 3)
    t2.merge(1, 1, 1, 2)
    t2.insert_rows(1, copy_from=0)  # the copied row has a single cell over the sliver
    t2.insert_cols(3)
    t2.delete_cols(1)
    widths = [x.width for x in d.tables]
    path = tmp_path / f"sliver.{fmt}"
    d.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    for back in (got.hwp, got.hwpx):
        assert [x.width for x in back.tables] == widths
        assert [x._layout_edges()[-1] for x in back.tables] == widths


@pytest.mark.parametrize("fmt", FORMATS)
def test_split_into_bands(fmt):
    d, t = _grid(fmt, 2, 4)
    t.merge(0, 0, 1, 3)  # whole table: folds into one 1x1 cell …
    assert (t.rows, t.cols) == (1, 1)
    d, t = _grid(fmt, 3, 4)
    t.merge(0, 0, 1, 3)  # … here the third row keeps the columns, rows fold into one
    assert (t.rows, t.cols) == (2, 4)
    pieces = t.cell(0, 0).split(rows=1, cols=2)
    assert [(c.col, c.col_span) for c in pieces] == [(0, 2), (2, 2)]
    with pytest.raises(ValueError, match="divide"):
        t.cell(0, 0).split(cols=3)
    assert t.cell(1, 0).split() == [t.cell(1, 0)]  # already single
    _reread(fmt, d)


@pytest.mark.parametrize("fmt", FORMATS)
def test_validator_flags_broken_grids(fmt):
    d, t = _grid(fmt, 2, 2)
    c = t.cell(0, 0)
    c._set_span(1, 2)  # now overlaps (0,1)
    assert any("overlap" in p for p in d.validate())
    c._set_span(1, 1)
    t.cell(0, 1)._remove()  # a hole
    assert any("no cell covers (0,1)" in p for p in d.validate())


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_reads_merged_tables(fmt, tmp_path):
    d, t = _grid(fmt, 4, 4)
    t.merge(0, 0, 1, 1)
    t.merge(2, 3, 3, 3)
    t.merge(3, 0, 3, 2)
    path = tmp_path / f"merged.{fmt}"
    d.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    for back in (got.hwp, got.hwpx):
        [t] = back.tables
        assert (t.rows, t.cols) == (4, 4)
        assert sorted((c.row, c.col, c.row_span, c.col_span) for c in t.cells) == [
            (0, 0, 2, 2), (0, 2, 1, 1), (0, 3, 1, 1), (1, 2, 1, 1), (1, 3, 1, 1),
            (2, 0, 1, 1), (2, 1, 1, 1), (2, 2, 1, 1), (2, 3, 2, 1), (3, 0, 1, 3),
        ]  # fmt: skip
    assert "R0C0R0C1R1C0R1C1" in "".join(got.text.split())
