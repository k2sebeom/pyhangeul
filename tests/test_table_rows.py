"""Inserting and deleting table rows and columns (#30): rows and columns Hancom inserted
(tests/fixtures/hancom/table_insert_*), merged cells, both formats, Hancom's reading, and
the 기안문 form's 규격/비고 rows."""

import pytest

import pyhangeul

from .corpus import skip_read_only
from .draft_form import NOTE
from .draft_form import build as draft_form
from .fixtures import fixture
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]
# (base, Hancom's result, operation, cursor cell): Hancom inserted ``count`` rows above or
# below (columns left or right of) the cursor cell; for pyhangeul that is ``at`` and
# ``copy_from`` (the cursor's row or column). scripts/make-fixtures.py builds the bases
# (BASES there) and has Hancom do these.
PAIRS = [
    ("row_base", "row_above_count1", ("rows", 1, 1, 1), (1, 0)),
    ("row_base", "row_below_count1", ("rows", 2, 1, 1), (1, 0)),
    ("row_base", "row_below_count3", ("rows", 2, 3, 1), (1, 0)),
    ("row_formats_row1_base", "row_formats_row1_above", ("rows", 1, 1, 1), (1, 1)),
    ("row_formats_row1_base", "row_formats_row1_below", ("rows", 2, 1, 1), (1, 1)),
    ("row_tall_row1_base", "row_tall_row1_above", ("rows", 1, 1, 1), (1, 0)),
    ("row_tall_row1_base", "row_tall_row1_below", ("rows", 2, 1, 1), (1, 0)),
    ("row_tall_row1_base", "row_tall_row1_from21_above", ("rows", 2, 1, 2), (2, 1)),
    ("row_vmerge_c1r01_base", "row_vmerge_c1r01_from00_above", ("rows", 0, 1, 0), (0, 0)),
    ("row_vmerge_c1r01_base", "row_vmerge_c1r01_from00_below", ("rows", 1, 1, 0), (0, 0)),
    ("row_vmerge_c1r01_base", "row_vmerge_c1r01_from10_above", ("rows", 1, 1, 1), (1, 0)),
    ("row_vmerge_c1r01_base", "row_vmerge_c1r01_from10_below", ("rows", 2, 1, 1), (1, 0)),
    ("row_vmerge_c1r01_base", "row_vmerge_c1r01_from20_above", ("rows", 2, 1, 2), (2, 0)),
    ("row_hmerge_r1c01_base", "row_hmerge_r1c01_from12_above", ("rows", 1, 1, 1), (1, 2)),
    ("row_hmerge_r1c01_base", "row_hmerge_r1c01_from12_below", ("rows", 2, 1, 1), (1, 2)),
    ("column_base", "column_left_count1", ("cols", 1, 1, 1), (2, 1)),
    ("column_base", "column_right_count1", ("cols", 2, 1, 1), (2, 1)),
    ("column_base", "column_right_count3", ("cols", 2, 3, 1), (2, 1)),
    ("column_merge_r0c01_base", "column_merge_r0c01_right", ("cols", 2, 1, 1), (2, 1)),
    ("column_merge_r0c12_base", "column_merge_r0c12_right", ("cols", 2, 1, 1), (2, 1)),
    ("column_vmerge_c1r01_base", "column_vmerge_c1r01_right", ("cols", 2, 1, 1), (2, 1)),
    ("column_wide_col1_base", "column_wide_col1_right", ("cols", 2, 1, 1), (2, 1)),
    ("column_formats_base", "column_formats_right", ("cols", 2, 1, 1), (2, 1)),
    ("column_formats2_base", "column_formats2_right", ("cols", 2, 1, 1), (0, 1)),
]
# Hancom lays the merged cell's two lines out over three rows here; we add one row's height
HEIGHT_DIFFERS = {"row_vmerge_c1r01_from00_below", "row_vmerge_c1r01_from10_above"}


def _cells(t):
    return [
        (c.row, c.col, c.row_span, c.col_span, c.width, c.height, c.borders, c.fill, c.text,
         c.margin, c.header, [r.char_format for p in c.paragraphs for r in p.runs][:1] or None)
        for c in t.cells
    ]  # fmt: skip


def _new_cell_shape(c):
    """Paragraph and character shape of a cell's first paragraph (what a new cell copies)."""
    p = c.paragraphs[0]
    return p.para_format, (p.runs[0].char_format.size if p.runs else None)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize(("base", "want", "op", "cursor"), PAIRS, ids=[p[1] for p in PAIRS])
def test_insert_like_hancom(base, want, op, cursor, fmt):
    doc = pyhangeul.open(fixture(f"table_insert_{base}", fmt))
    ref = pyhangeul.open(fixture(f"table_insert_{want}", fmt)).tables[0]
    t = doc.tables[0]
    kind, at, count, src = op
    new = getattr(t, f"insert_{kind}")(at, count, copy_from=src)
    assert (t.rows, t.cols, t.width) == (ref.rows, ref.cols, ref.width)
    ours = [x[:8] + x[9:11] for x in _cells(t)]
    theirs = [x[:8] + x[9:11] for x in _cells(ref)]
    assert ours == theirs
    assert [c.text for c in t.cells] == [c.text for c in ref.cells]
    for c in new:  # the new cells copy the paragraph shape and font size
        r = ref.cell(c.row, c.col)
        assert c.text == "" and c.paragraphs[0].para_format == r.paragraphs[0].para_format
        if r.paragraphs[0].runs:
            assert _new_cell_shape(c)[1] == _new_cell_shape(r)[1]
    # Hancom's HWP save of the untouched base keeps the height pyhangeul gave it
    if fmt == "hwpx" and want not in HEIGHT_DIFFERS:
        assert t.height == ref.height
    assert doc.validate() == []
    back = pyhangeul.open(doc.to_bytes())
    assert [x[:9] for x in _cells(back.tables[0])] == [x[:9] for x in _cells(t)]


def _numbered(fmt, rows=4, cols=3):
    doc = pyhangeul.new(fmt)
    t = doc.add_table(rows, cols)
    for c in t.cells:
        c.text = f"{c.row}{c.col}"
    return doc, t


def _grid(t):
    return [(c.row, c.col, c.row_span, c.col_span, c.text) for c in t.cells]


@pytest.mark.parametrize("fmt", FORMATS)
def test_insert_rows_and_cols(fmt):
    doc, t = _numbered(fmt)
    h, w = t.height, t.width
    row_h = t.row_heights[0]
    new = t.insert_rows(4)  # append, copying the last row
    assert [(c.row, c.col, c.text) for c in new] == [(4, 0, ""), (4, 1, ""), (4, 2, "")]
    assert t.rows == 5 and t.height == h + row_h
    t.insert_rows(0, 2)  # at the top, copying row 0
    assert [c.text for c in t.cells][:7] == ["", "", "", "", "", "", "00"]
    t.delete_rows(0, 1)
    t.delete_rows(4)
    assert t.height == h and _grid(t) == _grid(_numbered(fmt)[1])
    cols = t.insert_cols(1, copy_from=0)
    assert [(c.row, c.col) for c in cols] == [(r, 1) for r in range(4)]
    assert t.cols == 4 and t.width == w + t.col_widths[0]
    assert [c.text for c in t.cells][:4] == ["00", "", "01", "02"]
    t.delete_cols(1)
    assert t.width == w and _grid(t) == _grid(_numbered(fmt)[1])
    assert doc.validate() == []
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_delete_through_merged_cells(fmt):
    doc, t = _numbered(fmt, 5, 3)
    t.merge(1, 0, 3, 0)  # rows 1-3 of column 0
    t.merge(0, 1, 0, 2)  # row 0, columns 1-2
    t.delete_rows(2)  # inside the vertical merge: it spans one row fewer, keeps its text
    assert t.cell(1, 0).row_span == 2 and t.cell(1, 0).text == "10\n20\n30"
    t.delete_rows(1)  # where the merged cell starts: it stays in row 1 with all its text
    assert (t.cell(1, 0).row, t.cell(1, 0).row_span, t.cell(1, 0).text) == (1, 1, "10\n20\n30")
    assert t.rows == 3
    t.delete_cols(1)  # under the horizontal merge: one column fewer
    assert (t.cell(0, 1).col_span, t.cell(0, 1).text) == (1, "01\n02")
    assert t.cols == 2 and doc.validate() == []
    back = pyhangeul.open(doc.to_bytes())
    assert _grid(back.tables[0]) == _grid(t)
    assert sum(back.tables[0].col_widths) == back.tables[0].width


@pytest.mark.parametrize("fmt", FORMATS)
def test_merged_cell_started_in_a_deleted_row_keeps_its_text(fmt):
    doc, t = _numbered(fmt, 4, 2)
    t.merge(1, 1, 3, 1)
    heights = t.row_heights
    t.delete_rows(0, 1)
    c = t.cell(0, 1)
    assert (c.row, c.row_span, c.text) == (0, 2, "11\n21\n31")
    assert c.height == heights[2] + heights[3]
    assert doc.validate() == []


@pytest.mark.parametrize("fmt", FORMATS)
def test_delete_folds_rows_no_cell_starts_in(fmt):
    """Deleting the only column with single-row cells leaves row 1 with no cell starting in
    it: it folds into the merged cells, as after a merge (#62)."""
    doc, t = _numbered(fmt, 2, 3)
    t.merge(0, 0, 1, 0)
    t.merge(0, 2, 1, 2)
    t.delete_cols(1)
    assert (t.rows, t.cols) == (1, 2)
    assert [(c.row, c.col, c.row_span, c.col_span) for c in t.cells] == [(0, 0, 1, 1), (0, 1, 1, 1)]
    assert t.cell(0, 0).text == "00\n10" and doc.validate() == []
    back = pyhangeul.open(doc.to_bytes())
    assert _grid(back.tables[0]) == _grid(t)
    assert sum(back.tables[0].row_heights) == back.tables[0].height
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_title_rows(fmt):
    doc, t = _numbered(fmt)
    for c in t.cells:
        c.header = c.row == 0
    t.repeat_header = True
    assert all(c.header for c in t.insert_rows(0))  # inside the title rows
    assert not any(c.header for c in t.insert_rows(3, copy_from=0))
    assert [c.header for c in t.insert_cols(3)][:2] == [True, True]
    assert t.repeat_header and doc.validate() == []


@pytest.mark.parametrize("fmt", FORMATS)
def test_errors(fmt):
    doc, t = _numbered(fmt, 2, 2)
    with pytest.raises(IndexError):
        t.insert_rows(3)
    with pytest.raises(IndexError):
        t.insert_rows(1, copy_from=2)
    with pytest.raises(ValueError):
        t.insert_cols(1, 0)
    with pytest.raises(IndexError):
        t.delete_cols(2)
    with pytest.raises(ValueError, match="every row"):
        t.delete_rows(0, 1)
    t.merge(0, 0, 1, 0)
    t.merge(0, 1, 1, 1)
    assert t.rows == 1  # Hancom folds a row no cell starts in
    assert doc.validate() == []


@pytest.mark.parametrize("fmt", FORMATS)
def test_draft_form_without_its_notes(fmt, tmp_path):
    """별지 제1호서식: the 규격 and 비고 rows are not part of the finished document."""
    doc = draft_form(fmt)
    t = doc.tables[0]
    before = t.rows
    t.delete_rows(t.rows - 2, t.rows - 1)
    assert t.rows == before - 2
    assert NOTE not in doc.text and "210㎜×297㎜" not in doc.text
    assert doc.find_cell("공개 구분", partial=True) is not None and doc.validate() == []
    path = tmp_path / f"draft.{fmt}"
    doc.save(path)
    independent_open(fmt, path.read_bytes())
    assert pyhangeul.open(path).tables[0].rows == before - 2


@pytest.mark.parametrize("fmt", FORMATS)
def test_contact_table_grows(fmt):
    """보도자료 담당 부서 표: one more 담당자 row like the one above it."""
    doc = pyhangeul.new(fmt)
    t = doc.add_table(3, 4)
    t.merge(1, 0, 2, 0).text = "디지털정부과"
    staff = [("과장 김○○", "044-000-0001"), ("사무관 이○○", "044-000-0002")]
    for r, (who, tel) in enumerate(staff):
        t.cell(r + 1, 1).text, t.cell(r + 1, 2).text = who, tel
    new = t.insert_rows(3, copy_from=2)
    assert t.cell(1, 0).row_span == 2  # touches the insertion line only: not stretched
    assert [c.col for c in new] == [0, 1, 2, 3]
    t.merge(1, 0, 3, 0)
    new[1].text, new[2].text = "주무관 박○○", "044-000-0003"
    assert t.cell(3, 1).text == "주무관 박○○" and doc.validate() == []


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_reads_reshaped_tables(fmt, tmp_path):
    doc, t = _numbered(fmt, 4, 3)
    t.merge(1, 0, 2, 0)
    t.insert_rows(2)
    t.insert_cols(3, 2)
    t.delete_rows(0)
    t.delete_cols(1)
    t.cell(0, 0).text = "첫칸"
    path = tmp_path / f"rows.{fmt}"
    doc.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    assert "첫칸" in got.text
    for back in (got.hwp, got.hwpx):
        assert (back.tables[0].rows, back.tables[0].cols) == (t.rows, t.cols)


def _corpus_with_tables():
    from .corpus import hwp_files, hwpx_files, params

    return params(hwp_files() + hwpx_files())


@pytest.mark.parametrize("path", _corpus_with_tables())
def test_corpus_tables_round_trip(path):
    """Every Hancom-written corpus file: insert a row and a column in its first table and
    delete them again; the grid comes back, and the document still validates and reopens."""
    try:
        doc = pyhangeul.open(path)
        tables = list(doc.iter_tables())
    except Exception:
        pytest.skip("unsupported")
    skip_read_only(doc)
    if not tables or doc.validate():
        pytest.skip("no tables / not valid to begin with")
    t = tables[0]
    before = _grid(t)
    size = (t.width, t.height)
    mid = t.rows // 2
    try:
        t.insert_rows(mid, copy_from=max(mid - 1, 0))
    except ValueError:  # every column covered by a merged cell crossing that line
        pytest.skip("no room for a row")
    assert doc.validate() == []
    t.delete_rows(mid)
    t.insert_cols(t.cols)
    assert doc.validate() == []
    t.delete_cols(t.cols - 1)
    assert _grid(t) == before
    assert t.width == size[0]
    assert doc.validate() == []
    pyhangeul.open(doc.to_bytes())
