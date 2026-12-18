"""Drawing objects: reading shapes, groups and charts; making lines, rectangles, text boxes."""

import io
import re
import struct
import zipfile
from pathlib import Path

import pytest
from lxml import etree

import pyhangeul
from pyhangeul import Border, ChartData, Placement
from pyhangeul.hwp5.tags import Tag
from pyhangeul.shapes import parse_ooxml_chart, text_lines
from pyhangeul.units import mm

from .corpus import hwp_files, hwpx_files, params
from .fixtures import fixture, pair_params
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]
SUMMARY = "핵심 요약\n첫째, 시범 운영 결과 만족도가 높았다. 둘째, 다음 해에 대상을 넓힌다."


def _build(fmt: str):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "보도자료 제목"
    d.add_line(border=Border("solid", mm(0.4), "#1F4E79"))
    d.add_textbox(SUMMARY, fill="#F2F2F2")
    d.add_rect(mm(30), mm(10), border=None, fill="#FF0000")
    d.add_textbox(
        "글 앞 상자", width=mm(40), border=Border("dash", mm(0.25)), vertical_align="top",
        placement=Placement(wrap="in_front_of_text", vert_rel="paper", horz_rel="paper",
                            vert_offset=mm(20), horz_offset=mm(150)),
    )  # fmt: skip
    d.add_paragraph("본문")
    return d


def _summary(s):
    return (s.kind, s.width, s.height, s.line, s.fill, s.text, s.is_text_box, s.placement)


@pytest.mark.parametrize("fmt", FORMATS)
def test_shapes_survive_save_and_reopen(fmt, tmp_path):
    d = _build(fmt)
    assert d.validate() == []
    line, box, rect, front = d.shapes
    # A 0-high box is not drawn by Hancom, so a horizontal line gets a 1-unit box (#37).
    assert (line.kind, line.width, line.height) == ("line", d.sections[0].text_width, 1)
    assert line.line == Border("solid", mm(0.4), "#1F4E79")
    assert box.kind == "rect" and box.is_text_box and box.text == SUMMARY
    assert box.fill == "#F2F2F2" and box.line == Border()
    assert box.placement.treat_as_char and box.width == d.sections[0].text_width
    assert (rect.line, rect.fill, rect.text, rect.paragraphs) == (None, "#FF0000", "", [])
    assert front.placement.wrap == "in_front_of_text" and front.placement.horz_offset == mm(150)
    path = tmp_path / f"shapes.{fmt}"
    d.save(path)
    independent_open(fmt, path.read_bytes())
    again = pyhangeul.open(path)
    assert [_summary(s) for s in again.shapes] == [_summary(s) for s in d.shapes]
    assert SUMMARY in pyhangeul.extract_text(path)


@pytest.mark.parametrize("fmt", FORMATS)
def test_text_box_text_is_edited_like_any_paragraph_list(fmt, tmp_path):
    d = _build(fmt)
    box = d.shapes[1]
    h0 = box.height
    box.paragraphs[0].text = "바뀐 요약"
    p = box.add_paragraph("셋째, 예산을 늘린다.", bold=True)
    assert p.runs[0].char_format.bold
    box.fit_height()
    assert box.height > h0  # one more line
    assert all(q.available_width == box.width - 2 * 283 for q in box.paragraphs)
    assert d.replace("예산", "인력") == 1
    path = tmp_path / f"edit.{fmt}"
    d.save(path)
    again = pyhangeul.open(path).shapes[1]
    second = SUMMARY.split("\n")[1]
    assert again.text == f"바뀐 요약\n{second}\n셋째, 인력을 늘린다."
    assert again.height == box.height
    with pytest.raises(ValueError):
        d.shapes[0].text = "선에는 글이 없다"
    with pytest.raises(ValueError):
        d.add_line(border=None)


def test_height_estimate():
    assert text_lines("가" * 10, 1000, 10_000) == 1
    assert text_lines("가" * 11, 1000, 10_000) == 2
    assert text_lines("a" * 20, 1000, 10_000) == 1  # Latin letters are about half as wide
    d = pyhangeul.new("hwpx")
    one = d.add_textbox("한 줄", width=mm(100))
    three = d.add_textbox("가" * 60, width=mm(100))  # 60 000 wide in 27 780: three lines
    assert three.height - one.height == 2 * 1600  # two more lines of 10 pt at 160 %


@pytest.mark.parametrize("fmt", FORMATS)
def test_inline_shapes_set_the_line_height(fmt):
    d = pyhangeul.new(fmt)
    box = d.add_textbox("상자", height=mm(30))
    if fmt == "hwp":
        from pyhangeul.hwp5.structs import parse_line_segs

        para = d.paragraphs[-1].record
        seg = parse_line_segs(para.child(Tag.PARA_LINE_SEG).payload)[-1]
        assert seg.vert_size == mm(30)
        box.set_size(box.width, mm(20))  # the anchor line follows
        seg = parse_line_segs(para.child(Tag.PARA_LINE_SEG).payload)[-1]
        assert seg.vert_size == mm(20)
    else:
        box.set_size(box.width, mm(20))
        assert box.height == mm(20)


def test_hwp5_records_are_laid_out_as_hancom_writes_them():
    """A text box we build against the one Hancom drew (fixture ``shapes``): same record
    sizes; style bytes equal but for colours, widths and the instance id."""
    hancom = pyhangeul.open(fixture("shapes", "hwp"))
    theirs = next(s for s in hancom.shapes if s.is_text_box)
    d = pyhangeul.new("hwp")
    ours = d.add_textbox("abcdef", width=theirs.width, height=theirs.height)  # no fill, as Hancom
    ours.placement = theirs.placement
    for a, b in ((ours.sc, theirs.sc), (ours.ctrl, theirs.ctrl)):
        assert [c.tag for c in a.children] == [c.tag for c in b.children]
    # Hancom adds the description "사각형입니다." (2 + 14 bytes)
    assert len(ours.ctrl.payload) == 46 and len(theirs.ctrl.payload) == 46 + 16
    o, t = ours.ctrl.payload, theirs.ctrl.payload
    assert (o[4:24], o[28:36]) == (t[4:24], t[28:36])  # placement, size, margins (not z-order)
    # kind, offsets, version, attributes, matrices; Hancom leaves the original and current
    # size and the centre 0 on a shape made through COM (a person drawing it sets them)
    head = struct.Struct("<8siiHHIIIIIhiiH")
    keep = (0, 1, 2, 3, 4, 9, 10, 13)
    o, t = head.unpack_from(ours.sc.payload), head.unpack_from(theirs.sc.payload)
    assert [o[i] for i in keep] == [t[i] for i in keep]
    assert len(ours.sc.payload) == len(theirs.sc.payload) == 239  # no fill
    o, t = ours.sc.payload, theirs.sc.payload
    # fill and shadow (the line block: Hancom leaves it 0 on a box made through COM; the
    # instance id differs)
    assert (o[209:233], o[237:]) == (t[209:233], t[237:])
    lh = (ours.sc.child(Tag.LIST_HEADER), theirs.sc.child(Tag.LIST_HEADER))
    assert lh[0].payload == lh[1].payload
    # roundness and the record size; Hancom leaves the corners of a box made through COM
    # uninitialized (a drawn one has 0,0 w,0 w,h 0,h, as we write: hwp2hwpx rectangle)
    rec = Tag.SHAPE_COMPONENT_RECTANGLE
    a, b = ours.sc.child(rec).payload, theirs.sc.child(rec).payload
    assert (a[0], len(a)) == (b[0], len(b))


def _children(el):
    return [etree.QName(c).localname for c in el]


def test_hwpx_elements_are_laid_out_as_hancom_writes_them():
    hancom = pyhangeul.open(fixture("shapes", "hwpx"))
    theirs = next(s for s in hancom.shapes if s.is_text_box).element
    d = pyhangeul.new("hwpx")
    ours = d.add_textbox("abcdef", width=mm(100)).element
    assert _children(ours) == [n for n in _children(theirs) if n != "shapeComment"]
    assert list(ours.attrib) == list(theirs.attrib)
    for name in ("lineShape", "shadow", "drawText"):
        a = ours.find(f"{{*}}{name}")
        b = theirs.find(f"{{*}}{name}")
        assert list(a.attrib) == list(b.attrib)
    sub = (ours.find("{*}drawText/{*}subList"), theirs.find("{*}drawText/{*}subList"))
    assert dict(sub[0].attrib) == dict(sub[1].attrib)
    line = next(x for x in hancom.shapes if x.kind == "line").element
    ours = d.add_line(mm(50)).element
    assert _children(ours) == [n for n in _children(line) if n != "shapeComment"]
    assert list(ours.attrib) == list(line.attrib)


@pytest.mark.corpus
@pytest.mark.parametrize("pair", pair_params())
def test_both_formats_read_hancom_shapes_alike(pair):
    """Kind, size, outline, fill, text, members and placement read from Hancom's .hwp and
    .hwpx of the same document agree (outer margins aside: a shear shadow is part of the
    HWP 5 margin but not of the HWPX one)."""

    def view(doc):
        out = []
        for s in doc.iter_shapes():
            pl = s.placement
            pl = pl and Placement(**{**pl.__dict__, "margins": None})
            out.append((s.kind, s.width, s.height, s.line, s.fill, s.text, len(s.children), pl))
        return out

    _name, hwp, hwpx = pair
    assert view(pyhangeul.open(hwp)) == view(pyhangeul.open(hwpx))


def test_hwpx_charts_are_read_from_their_ooxml_part():
    """Hancom's default chart (InsertChart, fixture ``chart``)."""
    d = pyhangeul.open(fixture("chart", "hwpx"))
    (chart,) = d.charts
    assert (chart.kind, chart.width, chart.height) == ("chart", 32250, 18750)
    data = chart.chart
    assert isinstance(data, ChartData) and data.type == "bar"
    assert [s.name for s in data.series] == ["계열 1", "계열 2", "계열 3"]
    assert data.series[0].categories == ("항목 1", "항목 2", "항목 3", "항목 4")
    assert data.series[0].values == (4.3, 2.5, 3.5, 4.5)


def test_hwp5_charts_are_read_from_their_ole_storage():
    """Hancom 2024 stores a chart in HWP 5 as an OLE object whose storage also holds the
    chart as OOXML (the HWPX part of the same document): read as the chart it is (#76)."""
    hwp, hwpx = (pyhangeul.open(fixture("chart", f)) for f in ("hwp", "hwpx"))
    (chart,) = hwp.charts
    assert (chart.kind, chart.width, chart.height) == ("chart", 32250, 18750)
    assert chart.chart == hwpx.charts[0].chart
    assert chart.chart.series[1].values == (2.4, 4.4, 1.8, 2.8)


def test_hwp5_old_chart_storage_is_a_chart_without_data():
    """Older Hancom versions keep only their own chart format (one Contents stream)."""
    from pyhangeul.hwp5.cfb_writer import Storage, Stream, write_compound_file
    from pyhangeul.shapes import hwp_ole_chart

    old = write_compound_file(Storage("Root Entry", [Stream("Contents", b"\0" * 64)]))
    assert hwp_ole_chart(len(old).to_bytes(4, "little") + old) == (True, None)
    other = write_compound_file(Storage("Root Entry", [Stream("Ole10Native", b"\0" * 64)]))
    assert hwp_ole_chart(len(other).to_bytes(4, "little") + other) == (False, None)
    assert hwp_ole_chart(b"not a compound file") == (False, None)


def test_hwp5_chart_converts_to_hp_chart_as_hancom_writes_it():
    """HWP→HWPX: the chart is an hp:switch with hp:chart on a Chart/ part (the OOXML from
    the OLE storage) and the OLE object as its default, as in Hancom's HWPX (#76)."""
    import io
    import zipfile

    from lxml import etree

    from pyhangeul.conversion import convert

    result = convert(fixture("chart", "hwp").read_bytes())
    ours, hancom = (
        zipfile.ZipFile(io.BytesIO(result.data)),
        zipfile.ZipFile(fixture("chart", "hwpx")),
    )
    assert ours.read("Chart/chart1.xml") == hancom.read("Chart/chart1.xml")

    def switch(z):
        root = etree.fromstring(z.read("Contents/section0.xml"))
        (sw,) = root.iter("{*}switch")
        return [
            (etree.QName(e).localname, {k: v for k, v in e.attrib.items() if k != "id"})
            for e in sw.iter()
            if etree.QName(e).localname in ("case", "default", "chart", "ole", "sz", "pos")
        ]

    assert switch(ours) == switch(hancom)
    doc = pyhangeul.open(result.data)
    assert doc.validate() == []
    assert doc.charts[0].chart == pyhangeul.open(fixture("chart", "hwpx")).charts[0].chart


def test_chart_parser_handles_titles_literals_and_gaps():
    c = "http://schemas.openxmlformats.org/drawingml/2006/chart"
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    xml = f"""<c:chartSpace xmlns:c="{c}" xmlns:a="{a}"><c:chart>
      <c:title><c:tx><c:rich><a:p><a:r><a:t>예산</a:t></a:r></a:p></c:rich></c:tx></c:title>
      <c:plotArea><c:lineChart><c:ser><c:tx><c:v>2025</c:v></c:tx>
        <c:cat><c:strLit><c:ptCount val="3"/><c:pt idx="0"><c:v>A</c:v></c:pt>
          <c:pt idx="2"><c:v>C</c:v></c:pt></c:strLit></c:cat>
        <c:val><c:numLit><c:ptCount val="3"/><c:pt idx="0"><c:v>1</c:v></c:pt>
          <c:pt idx="2"><c:v>x</c:v></c:pt></c:numLit></c:val>
      </c:ser></c:lineChart><c:barChart/></c:plotArea></c:chart></c:chartSpace>"""
    data = parse_ooxml_chart(xml.encode())
    assert (data.type, data.title) == ("line+bar", "예산")
    (s,) = data.series
    assert (s.name, s.categories, s.values) == ("2025", ("A", "", "C"), (1.0, None, None))


def test_validators_catch_broken_shapes():
    d = pyhangeul.new("hwp")
    box = d.add_textbox("상자")
    para = box.sc.children[1]
    para.level -= 1  # what a wrong level turns into once written and read back
    box.sc.children.remove(para)
    box.ctrl.children.append(para)
    assert any("outside its caption" in p for p in d.validate())
    d = pyhangeul.new("hwp")
    box = d.add_textbox("상자")
    box.sc.children = [c for c in box.sc.children if c.tag != Tag.SHAPE_COMPONENT_RECTANGLE]
    assert any("no SHAPE_COMPONENT_RECTANGLE" in p for p in d.validate())
    d = pyhangeul.new("hwp")
    box = d.add_textbox("상자")
    lh = box.sc.child(Tag.LIST_HEADER)
    lh.payload = struct.pack("<i", 2) + lh.payload[4:]
    assert any("declares 2 paragraphs" in p for p in d.validate())

    x = pyhangeul.new("hwpx")
    el = x.add_textbox("상자").element
    sub = el.find("{*}drawText/{*}subList")
    for p in list(sub):
        sub.remove(p)
    el.remove(el.find("{*}pt2"))
    el.find("{*}lineShape").set("style", "ZIGZAG")
    problems = x.validate()
    assert any("text box has no paragraphs" in p for p in problems)
    assert any("rect has no pt2" in p for p in problems)
    assert any("style='ZIGZAG'" in p for p in problems)


def test_converted_shapes_match_the_ones_built_in_hwpx():
    built = _build("hwpx")
    converted = _build("hwp").to_hwpx()
    assert converted.conversion_warnings == []
    assert [_summary(s) for s in converted.shapes] == [_summary(s) for s in built.shapes]


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_reads_the_shapes(fmt, tmp_path):
    p = tmp_path / f"shapes.{fmt}"
    _build(fmt).save(p)
    got = assert_hancom_keeps(p, tmp_path)
    ours = [(s.kind, s.width, s.height, s.text, s.fill, s.line) for s in pyhangeul.open(p).shapes]
    assert ours
    for back in (got.hwp, got.hwpx):
        assert [(s.kind, s.width, s.height, s.text, s.fill, s.line) for s in back.shapes] == ours


# -- corpus: edit the text boxes Hancom made -----------------------------------------


SMALL = [p for p in hwp_files() + hwpx_files() if p.stat().st_size <= 3_000_000]


@pytest.mark.corpus
@pytest.mark.parametrize("path", params(SMALL))
def test_corpus_text_boxes_can_be_rewritten(path, tmp_path):
    try:
        d = pyhangeul.open(path)
        boxes = [s for s in d.iter_shapes() if s.is_text_box]
    except pyhangeul.PyHangeulError:
        pytest.skip("unsupported")
    if not boxes:
        pytest.skip("no text boxes")
    for i, b in enumerate(boxes):
        b.text = f"상자 {i}\n둘째 줄"
    assert d.validate() == []
    out = tmp_path / f"out{path.suffix}"
    d.save(out)
    data = out.read_bytes()
    independent_open("hwp" if path.suffix.lower() == ".hwp" else "hwpx", data)
    again = [s for s in pyhangeul.open(out).iter_shapes() if s.is_text_box]
    assert [s.text for s in again] == [f"상자 {i}\n둘째 줄" for i in range(len(boxes))]
    if path.suffix.lower() == ".hwpx":
        assert zipfile.ZipFile(io.BytesIO(data)).testzip() is None


# Fixtures cannot hold groups (COM cannot make them): the benchmark's Hancom-saved press
# releases have a logo group (three pictures scaled into a 47509 × 3721 group) in a text box.
BENCH = Path(__file__).parents[1] / "benchmark" / "set"
# benchmark/ holds documents by other people: the repository has it, the sdist does not
needs_bench = pytest.mark.skipif(not BENCH.is_dir(), reason="no benchmark/ (not in the sdist)")
LOGO_BOXES = [(0, 1133, 6860, 2388), (9360, 0, 27779, 3721), (38559, 474, 8950, 3163)]


def _logo_group(path: Path):
    return next(s for s in pyhangeul.open(path).iter_shapes() if s.kind == "group")


@needs_bench
@pytest.mark.parametrize("fmt", FORMATS)
def test_group_members_are_read_with_their_size_and_place_in_the_group(fmt):
    """#97: the pictures of an HWPX group have no ``hp:sz`` (``curSz`` 0 × 0): their size is
    ``orgSz``, as in HWP 5; ``box`` is where the group draws them, after its matrices."""
    g = _logo_group(BENCH / f"2025-02-kasa-personnel.{fmt}")
    assert g.box is None and (g.width, g.height) == (47509, 3721)
    sizes = [(9480, 3300), (53640, 8340), (6082, 2457)]
    assert [(c.width, c.height) for c in g.children] == sizes
    assert [(c.picture.width, c.picture.height) for c in g.children] == sizes
    assert [c.box for c in g.children] == LOGO_BOXES


@needs_bench
def test_a_scaled_group_maps_its_members_into_its_current_size():
    """A group Hancom shrank (its ``curSz`` height 3635): each member's first scale pair is
    the group's, applied after its own; the boxes land in the group's current size."""
    g = _logo_group(BENCH / "2024-11-research-awards.hwpx")
    assert (g.width, g.height) == (47509, 3635)
    boxes = [c.box for c in g.children]
    assert boxes == [(0, 1107, 6860, 2333), (9360, 0, 27779, 3635), (38559, 463, 8950, 3090)]
    assert all(x >= 0 and y >= 0 and x + w <= g.width and y + h <= g.height
               for x, y, w, h in boxes)  # fmt: skip


def test_group_box_composes_matrices_in_stored_order():
    from pyhangeul.shapes import group_box

    t, s1, s2 = (1, 0, 100, 0, 1, 50), (1, 0, 0, 0, 0.5, 0), (2, 0, 10, 0, 1, 0)
    ident = (1, 0, 0, 0, 1, 0)
    # x: 2·x + 10 then + 100; y: (0.5·y) + 50
    assert group_box(10, 20, [t, s1, ident, s2, ident]) == (110, 50, 20, 10)
    assert group_box(10, 20, []) is None
    assert group_box(10, 20, [(float("nan"),) * 6]) is None


@needs_bench
@pytest.mark.parametrize("name", ["2025-02-kasa-personnel", "2024-04-kostat-ai-lecture"])
def test_to_html_draws_group_members_where_the_group_puts_them(name):
    """Both formats draw the logos of the group alike, scaled into it (#97)."""
    hwp, hwpx = (pyhangeul.open(BENCH / f"{name}.{f}").to_html() for f in FORMATS)
    assert hwp == hwpx
    assert "width:0pt" not in hwpx
    middle = "position:absolute;left:93.6pt;top:0pt;width:277.79pt;height:37.21pt"
    assert re.search(rf'<span class="obj img\d+" role="img" style="{middle}">', hwpx)
