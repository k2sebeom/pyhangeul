import random

import pytest

import pyhangeul

from .independent import independent_open
from .oracles import java_available, java_read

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


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_tables(tmp_path):
    paths = []
    for fmt in FORMATS:
        p = tmp_path / f"table.{fmt}"
        _build(fmt).save(p)
        paths.append(p)
    res = java_read(paths)
    for p in paths:
        ok, text = res[str(p)]
        assert ok, text
        for r in range(3):
            for c in range(4):
                assert f"{r}-{c}" in text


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


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_nested_objects(tmp_path):
    from .oracles import java_read_full
    from .test_picture import png

    paths = []
    for fmt in FORMATS:
        d = pyhangeul.new(fmt)
        t = d.add_table(1, 2)
        t.cell(0, 0).text = "바깥"
        inner = t.cell(0, 0).paragraphs[0].insert_table_after(2, 2)
        inner.cell(1, 1).text = "안쪽"
        inner.cell(0, 0).paragraphs[0].insert_table_after(1, 1).cell(0, 0).text = "더안쪽"
        t.cell(0, 1).paragraphs[0].add_picture(png(800, 200))
        p = tmp_path / f"nested.{fmt}"
        d.save(p)
        paths.append(p)
    res = java_read_full(paths)
    for p in paths:
        ok, text, pics = res[str(p)]
        assert ok, text
        for word in ("바깥", "안쪽", "더안쪽"):
            assert word in text
        assert [(w, h) for _, w, h, _ in pics] == [(20099, 5025)]


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_sees_nested_table_widths(tmp_path):
    from .oracles import java_read_results

    paths = []
    for fmt in FORMATS:
        d = pyhangeul.new(fmt)
        t = d.add_table(2, 2)
        inner = t.cell(0, 0).paragraphs[0].insert_table_after(2, 2)
        inner.cell(0, 0).paragraphs[0].insert_table_after(1, 1)
        p = tmp_path / f"nested.{fmt}"
        d.save(p)
        paths.append(p)
    res = java_read_results(paths)
    for p in paths:
        r = res[str(p)]
        assert r.ok, r.text
        assert [(x.depth, x.rows, x.cols, x.width) for x in r.tables] == [
            (0, 2, 2, 42238),
            (1, 2, 2, 19817),
            (2, 1, 1, 8606),
        ]
        outer, mid, _ = r.tables
        # every nested table fits its cell's inner width (cell width - 510 - 510)
        assert mid.width + 282 <= outer.cells[0][4] - 1020
