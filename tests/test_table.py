import random

import pytest

import pyhangeul

from .fixtures import fixture
from .hancom import assert_hancom_keeps, needs_hancom, summary
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]


def _build(fmt, rows=3, cols=4):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "표 앞 문단"
    t = d.add_table(rows, cols)
    for r in range(rows):
        for c in range(cols):
            t.cell(r, c).text = f"{r}-{c}"
    d.add_paragraph("표 뒤 문단")
    return d


@pytest.mark.parametrize("fmt", FORMATS)
def test_add_table_reread(fmt):
    data = _build(fmt).to_bytes()
    independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    [t] = d.tables
    assert (t.rows, t.cols) == (3, 4)
    assert [[t.cell(r, c).text for c in range(4)] for r in range(3)] == [
        [f"{r}-{c}" for c in range(4)] for r in range(3)
    ]
    assert d.paragraphs[0].text == "표 앞 문단"
    assert d.paragraphs[-1].text == "표 뒤 문단"


def test_both_formats_build_the_same_table():
    a, b = (pyhangeul.open(_build(f).to_bytes()) for f in FORMATS)
    assert a.text == b.text
    ta, tb = a.tables[0], b.tables[0]
    assert (ta.rows, ta.cols) == (tb.rows, tb.cols)
    assert [c.text for c in ta.cells] == [c.text for c in tb.cells]


@pytest.mark.parametrize("fmt", FORMATS)
def test_table_after_an_indented_paragraph(fmt):
    # Hancom sizes the table to the body width less the paragraph's margins, and the
    # cell paragraphs do not take those margins (#39)
    from pyhangeul.units import mm

    d = pyhangeul.new(fmt)
    p = d.add_paragraph("들여 쓴 문단")
    p.set_para_format(left=mm(20), right=mm(10), indent=mm(5), align="center")
    t = p.insert_table_after(1, 2)
    room = d.sections[0].text_width - mm(30)
    assert abs(t.width - room) <= 2 * 283  # outer margins of the table
    back = pyhangeul.open(d.to_bytes())
    bt = back.tables[0]
    assert bt.width == t.width
    for cell in bt.cells:
        q = cell.paragraphs[0]
        assert (q.left, q.right, q.indent) == (0, 0, 0)
    assert back.validate() == []
    independent_open(fmt, d.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_table_as_last_paragraph_gets_trailing_paragraph(fmt):
    d = pyhangeul.new(fmt)
    n = len(d.paragraphs)
    d.add_table(1, 1)
    d = pyhangeul.open(d.to_bytes())
    # anchor paragraph + the empty paragraph Hancom expects below a table
    assert len(d.paragraphs) == n + 2
    assert d.paragraphs[-1].text == ""


@pytest.mark.parametrize("fmt", FORMATS)
def test_table_rejects_empty_shape(fmt):
    d = pyhangeul.new(fmt)
    with pytest.raises(ValueError):
        d.add_table(0, 2)


@pytest.mark.parametrize("fmt", FORMATS)
def test_random_tables(fmt):
    rng = random.Random(7)
    d = pyhangeul.new(fmt)
    shapes = []
    for _ in range(6):
        rows, cols = rng.randint(1, 6), rng.randint(1, 8)
        t = d.add_table(rows, cols)
        for c in t.cells:
            if rng.random() < 0.6:
                c.text = "\n".join("셀" * rng.randint(1, 5) for _ in range(rng.randint(1, 3)))
        shapes.append((rows, cols, [c.text for c in t.cells]))
        if rng.random() < 0.5:
            d.add_paragraph("사이 문단")
    data = d.to_bytes()
    independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    assert [(t.rows, t.cols, [c.text for c in t.cells]) for t in d.tables] == shapes


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_keeps_tables(fmt, tmp_path):
    p = tmp_path / f"table.{fmt}"
    _build(fmt).save(p)
    got = assert_hancom_keeps(p, tmp_path)
    assert got.pages == 1
    for r in range(3):
        for c in range(4):
            assert f"{r}-{c}" in got.text


@pytest.mark.parametrize("fmt", FORMATS)
def test_table_like_hancom_builds_it(fmt):
    """A table Hancom inserted (tests/fixtures/hancom/table) and the same one from add_table:
    the same cells, cell margins, borders and alignment. Left apart on purpose: add_table
    makes a table treated as a character, as wide as the column with its outer margins
    (Hancom: floating, top and bottom, 0.1 mm narrower per side), sizes cell heights for one
    line (Hancom: 282 and lays them out) and keeps the empty paragraph below the table."""
    hancom = summary(pyhangeul.open(fixture("table", fmt)))["tables"][0]
    ours = summary(pyhangeul.open(_build(fmt).to_bytes()))["tables"][0]
    assert hancom["shape"] == ours["shape"]
    assert hancom["repeat_header"] == ours["repeat_header"]
    keys = ("at", "text", "margin", "v_align", "header", "borders", "fill")
    assert [{k: c[k] for k in keys} for c in hancom["cells"]] == [
        {k: c[k] for k in keys} for c in ours["cells"]
    ]


def _after_heading(fmt):
    """What tests/fixtures/hancom/table_after_heading holds, built by pyhangeul."""
    d = pyhangeul.new(fmt)
    p = d.paragraphs[0]
    p.text = "제목"
    p.set_para_format(align="right", space_before=700, space_after=200, left=1000)
    t = p.insert_table_after(2, 2)
    for c in t.cells:
        c.text = f"{c.row}-{c.col}"
    q = d.add_paragraph("본문 스타일")
    q.style = "본문"
    q.insert_table_after(1, 1).cell(0, 0).text = "본문 칸"
    return d


def _hancom_after_heading(fmt):
    return pyhangeul.open(fixture("table_after_heading", fmt))


def _cell_paragraphs(doc):
    return [
        [(q.para_format, q.style.name) for c in t.cells for q in c.paragraphs] for t in doc.tables
    ]


@pytest.mark.parametrize("fmt", FORMATS)
def test_cell_paragraphs_start_as_hancom_makes_them(fmt):
    """Hancom gives a new table's cell paragraphs 바탕글 in its shape, not the alignment,
    spacing, margins or style of the paragraph before (#70)."""
    hancom = _hancom_after_heading(fmt)
    assert hancom.paragraphs[0].para_format.align.name == "RIGHT"  # what the cells do not take
    d = _after_heading(fmt)
    back = pyhangeul.open(d.to_bytes())
    assert _cell_paragraphs(back) == _cell_paragraphs(hancom)
    assert back.tables[0].cells[0].paragraphs[0].para_format.align.name == "JUSTIFY"
    assert back.validate() == []
    independent_open(fmt, d.to_bytes())


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_keeps_cell_paragraphs_after_a_heading(fmt, tmp_path):
    p = tmp_path / f"after_heading.{fmt}"
    _after_heading(fmt).save(p)
    got = assert_hancom_keeps(p, tmp_path)  # cell paragraphs' format and style kept
    for name in ("hwp", "hwpx"):
        hancom = _hancom_after_heading(name)
        assert _cell_paragraphs(getattr(got, name)) == _cell_paragraphs(hancom)


def _width(fmt, obj):
    if fmt == "hwpx":
        return int(obj.element.find("{*}sz").get("width"))
    import struct

    return struct.unpack_from("<I", obj.ctrl.payload, 16)[0]


@pytest.mark.parametrize("fmt", FORMATS)
def test_objects_in_cells_fit_the_cell(fmt):
    """#12: a table or picture inside a cell is as wide as the cell's inner width."""
    from .test_picture import png

    d = pyhangeul.new(fmt)
    t = d.add_table(2, 2)
    cell_w = 42520 - 2 * 141
    inner = t.cell(0, 0).paragraphs[0].insert_table_after(2, 2)
    assert _width(fmt, inner) == cell_w // 2 - 1020 - 282
    deeper = inner.cell(0, 0).paragraphs[0].insert_table_after(1, 1)
    assert _width(fmt, deeper) == _width(fmt, inner) // 2 - 1020 - 282
    p = t.cell(1, 1).paragraphs[0].add_picture(png(800, 200))
    assert p.width == cell_w // 2 - 1020
    data = d.to_bytes()
    independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    assert _width(fmt, d.tables[0].cell(0, 0).paragraphs[1].tables[0]) == _width(fmt, inner)


def test_both_formats_size_nested_objects_alike():
    from .test_picture import png

    out = []
    for fmt in FORMATS:
        d = pyhangeul.new(fmt)
        t = d.add_table(1, 3)
        a = t.cell(0, 0).paragraphs[0].insert_table_after(3, 2)
        b = a.cell(1, 1).paragraphs[0].insert_table_after(1, 1)
        c = t.cell(0, 2).paragraphs[0].add_picture(png(400, 400))
        out.append((_width(fmt, a), _width(fmt, b), c.width, c.height))
    assert out[0] == out[1]


def test_hwpx_cell_with_own_margins():
    from pyhangeul.hwpx.document import cell_inner_width

    d = pyhangeul.new("hwpx")
    tc = d.add_table(1, 1).cells[0].element
    assert cell_inner_width(tc) == 42238 - 1020
    tc.set("hasMargin", "1")
    m = tc.find("{*}cellMargin")
    m.set("left", "100")
    m.set("right", "200")
    assert cell_inner_width(tc) == 42238 - 300


def _nested(fmt):
    from .test_picture import png

    d = pyhangeul.new(fmt)
    t = d.add_table(1, 2)
    t.cell(0, 0).text = "바깥"
    inner = t.cell(0, 0).paragraphs[0].insert_table_after(2, 2)
    inner.cell(1, 1).text = "안쪽"
    inner.cell(0, 0).paragraphs[0].insert_table_after(1, 1).cell(0, 0).text = "더안쪽"
    t.cell(0, 1).paragraphs[0].add_picture(png(800, 200))
    return d


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_keeps_nested_objects(fmt, tmp_path):
    p = tmp_path / f"nested.{fmt}"
    _nested(fmt).save(p)
    got = assert_hancom_keeps(p, tmp_path)
    for word in ("바깥", "안쪽", "더안쪽"):
        assert word in got.text
    for doc in (got.hwp, got.hwpx):
        assert [(x.width, x.height) for x in doc.iter_pictures()] == [(20099, 5025)]
        # every nested table fits its cell's inner width (cell width - 510 - 510)
        outer, mid, deeper = doc.iter_tables()
        assert [(t.rows, t.cols, t.width) for t in (outer, mid, deeper)] == [
            (1, 2, 42238),
            (2, 2, 19817),
            (1, 1, 8606),
        ]
        assert mid.width + 282 <= outer.cell(0, 0).width - 1020
