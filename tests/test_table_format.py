"""Table and cell formats (#17): sizes, borders, fills, margins, alignment."""

import pytest

import pyhangeul
from pyhangeul import Align
from pyhangeul.borders import LINE_TYPES, Border, Borders, Margins
from pyhangeul.units import mm

from .independent import independent_open
from .oracles import java_available, java_read_results

FORMATS = ["hwp", "hwpx"]
WIDTHS = [mm(20), mm(43), mm(21), mm(20), mm(20), mm(24)]


def _formatted(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "표 앞"
    t = d.add_table(4, 6, col_widths=WIDTHS)
    for r in range(4):
        for c in range(6):
            t.cell(r, c).text = f"{r}{c}"
    t.set_borders(outer=Border("solid", mm(0.4)), inner=Border("dot", mm(0.12), "#808080"))
    t.set_fill("#E7E6E6", rows=[0])
    t.set_row_height(0, mm(8))
    t.align = "center"
    t.repeat_header = True
    head = t.cell(0, 0)
    head.header = True
    head.vertical_align = "top"
    head.margin = Margins(mm(2.5), mm(2.5), mm(0.5), mm(0.5))
    d.add_paragraph("표 뒤")
    return d


@pytest.mark.parametrize("fmt", FORMATS)
def test_col_widths_and_row_heights(fmt):
    d = pyhangeul.new(fmt)
    t = d.add_table(3, 6, col_widths=WIDTHS, row_heights=[mm(10), mm(6), mm(6)])
    assert t.col_widths == WIDTHS
    assert t.width == sum(WIDTHS)
    assert t.row_heights == [mm(10), mm(6), mm(6)]
    t.set_col_width(1, mm(30))
    t.set_row_height(2, mm(12))
    d2 = pyhangeul.open(d.to_bytes())
    assert d2.validate() == []
    t2 = d2.tables[0]
    assert t2.col_widths == [WIDTHS[0], mm(30), *WIDTHS[2:]]
    assert t2.width == sum(t2.col_widths)
    assert t2.row_heights == [mm(10), mm(6), mm(12)]
    assert t2.height == sum(t2.row_heights)
    assert [c.width for c in t2.cells[:6]] == t2.col_widths


@pytest.mark.parametrize("fmt", FORMATS)
def test_too_wide_table_is_rejected(fmt):
    d = pyhangeul.new(fmt)
    with pytest.raises(ValueError, match="only"):
        d.add_table(1, 2, col_widths=[mm(100), mm(100)])
    with pytest.raises(ValueError):
        d.add_table(1, 2, col_widths=[mm(10)])


@pytest.mark.parametrize("fmt", FORMATS)
def test_cell_and_table_formats_round_trip(fmt):
    data = _formatted(fmt).to_bytes()
    independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    t = d.tables[0]
    assert (t.align, t.repeat_header) == (Align.CENTER, True)
    head = t.cell(0, 0)
    assert head.header and head.vertical_align == "top"
    assert head.margin == Margins(mm(2.5), mm(2.5), mm(0.5), mm(0.5))
    assert head.fill == "#E7E6E6" and t.cell(1, 0).fill is None
    thick, thin = Border("solid", mm(0.4)), Border("dot", mm(0.12), "#808080")
    assert head.borders == Borders(left=thick, right=thin, top=thick, bottom=thin)
    assert t.cell(3, 5).borders == Borders(left=thin, right=thick, top=thin, bottom=thick)
    assert t.cell(1, 1).borders == Borders.all(thin)
    assert t.cell(1, 1).vertical_align == "center"
    assert t.row_heights[0] == mm(8)
    assert [[t.cell(r, c).text for c in range(6)] for r in range(4)] == [
        [f"{r}{c}" for c in range(6)] for r in range(4)
    ]
    assert d.paragraphs[-1].text == "표 뒤"


def test_both_formats_agree():
    a, b = (pyhangeul.open(_formatted(f).to_bytes()).tables[0] for f in FORMATS)
    for ca, cb in zip(a.cells, b.cells, strict=True):
        assert (ca.borders, ca.fill, ca.margin, ca.vertical_align, ca.header) == (
            cb.borders,
            cb.fill,
            cb.margin,
            cb.vertical_align,
            cb.header,
        )
    assert (a.col_widths, a.row_heights) == (b.col_widths, b.row_heights)


@pytest.mark.parametrize("fmt", FORMATS)
def test_set_border_one_side_and_no_line(fmt):
    d = pyhangeul.new(fmt)
    c = d.add_table(1, 1).cell(0, 0)
    c.set_border("bottom", Border("double", mm(0.5), "#FF0000"))
    c.set_border("left", None)
    c.fill = "#FFFF00"
    c.fill = None
    d2 = pyhangeul.open(d.to_bytes())
    assert d2.validate() == []
    c2 = d2.tables[0].cell(0, 0)
    assert c2.borders.bottom == Border("double", mm(0.5), "#FF0000")
    assert c2.borders.left is None
    assert c2.borders.top == Border()
    assert c2.fill is None


@pytest.mark.parametrize("fmt", FORMATS)
def test_border_fills_are_interned(fmt):
    d = pyhangeul.new(fmt)
    t = d.add_table(5, 5)
    t.set_borders(outer=Border("solid", mm(0.4)), inner=Border())
    first = d.to_bytes()
    t.set_borders(outer=Border("solid", mm(0.4)), inner=Border())
    assert d.to_bytes() == first
    # 3×3 border combinations on a 5×5 grid (corner/edge/inner sides)
    d2 = pyhangeul.open(first)
    keys = {c._border_fill() for c in d2.tables[0].cells}
    assert len(keys) == 9


def test_border_values():
    assert Border(width=mm(0.37)).width == mm(0.4)
    assert Border(width=mm(0.37)).width_mm == 0.4
    with pytest.raises(ValueError):
        Border("wavy")
    assert Borders.coerce("none") == Borders.none()
    assert Borders.coerce(None) == Borders.none()
    assert Borders.coerce("dot") == Borders.all(Border("dot"))
    assert "thin_thick_thin" in LINE_TYPES


@pytest.mark.parametrize("fmt", FORMATS)
def test_bad_cell_values(fmt):
    c = pyhangeul.new(fmt).add_table(1, 1).cell(0, 0)
    with pytest.raises(ValueError):
        c.vertical_align = "middle"
    with pytest.raises(TypeError):
        c.margin = "wide"
    with pytest.raises(ValueError):
        c.fill = "not a color"


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_table_formats(tmp_path):
    paths = []
    for fmt in FORMATS:
        path = tmp_path / f"table_format.{fmt}"
        _formatted(fmt).save(path)
        paths.append(path)
    res = java_read_results(paths)
    thick, thin = (1, 6, 0x000000), (2, 1, 0x808080)
    for path in paths:
        r = res[str(path)]
        assert r.ok, r.text
        [t] = r.tables
        assert t.width == sum(WIDTHS)
        cells = {(c[0], c[1]): (c, f) for c, f in zip(t.cells, t.formats, strict=True)}
        assert [cells[(0, i)][0][4] for i in range(6)] == WIDTHS
        assert cells[(0, 0)][0][5] == mm(8)
        head = cells[(0, 0)][1]
        assert head.v_align == 0 and head.header
        assert head.margins == (mm(2.5), mm(2.5), mm(0.5), mm(0.5))
        assert head.borders == (thick, thin, thick, thin)
        assert head.fill == 0xE7E6E6
        inner = cells[(1, 1)][1]
        assert inner.v_align == 1 and not inner.header and inner.margins is None
        assert inner.borders == (thin, thin, thin, thin)
        assert inner.fill == -1
        assert cells[(3, 5)][1].borders == (thin, thick, thin, thick)


@pytest.mark.parametrize("fmt", FORMATS)
def test_validator_flags_missing_border_fill(fmt):
    d = pyhangeul.new(fmt)
    c = d.add_table(1, 1).cell(0, 0)
    if fmt == "hwp":
        props = c.props
        props.border_fill_id = 999
        c._write(props)
    else:
        c.element.set("borderFillIDRef", "999")
    assert any("999" in p for p in d.validate())


def _rewrite_hwpx(data: bytes, name: str, edit) -> bytes:
    import io
    import zipfile

    src, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            body = src.read(info)
            z.writestr(info, edit(body) if info.filename == name else body)
    return out.getvalue()


@pytest.mark.parametrize("alpha", ["#FF000000", "#A10FCA0"])
def test_hwpx_colours_with_an_alpha_byte_read_as_none(alpha):
    """Hancom puts a non-zero alpha byte in front of a COLORREF (#44): such a colour reads
    as 'none' (black for text and lines), as the same COLORREF does in HWP 5."""
    d = pyhangeul.new("hwpx")
    t = d.add_table(1, 1)
    t.cell(0, 0).text = "칸"
    t.set_borders(outer=Border("solid", mm(0.4), "#123456"))
    t.set_fill("#ABCDEF")
    p = d.add_paragraph("")
    p.add_run("글자", color="#654321", shade_color="#FEDCBA")
    data = d.to_bytes()

    def edit(xml: bytes) -> bytes:
        for c in (b"#123456", b"#ABCDEF", b"#654321", b"#FEDCBA"):
            assert c in xml
            xml = xml.replace(c, alpha.encode())
        return xml

    back = pyhangeul.open(_rewrite_hwpx(data, "Contents/header.xml", edit))
    cell = back.tables[0].cell(0, 0)
    assert cell.fill is None
    assert cell.borders.top.color == "#000000"
    fmt = back.paragraphs[-1].runs[-1].char_format
    assert (fmt.color, fmt.shade_color) == ("#000000", None)
