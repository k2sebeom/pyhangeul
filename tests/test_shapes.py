"""Drawing objects: reading shapes, groups and charts; making lines, rectangles, text boxes."""

import io
import struct
import zipfile

import pytest
from lxml import etree

import pyhangeul
from pyhangeul import Border, ChartData, Placement
from pyhangeul.hwp5.tags import Tag
from pyhangeul.shapes import parse_ooxml_chart, text_lines
from pyhangeul.units import mm

from .corpus import REFERENCES, hwp_files, hwpx_files, needs, params
from .independent import independent_open
from .oracles import java_available, java_read_results

FORMATS = ["hwp", "hwpx"]
PAIRS = REFERENCES / "hwp2hwpx" / "test"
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


@needs(PAIRS / "rectangle")
def test_hwp5_records_are_laid_out_as_hancom_writes_them():
    """A text box we build against the one Hancom drew in hwp2hwpx ``rectangle``: same
    record sizes; style bytes equal but for colours, widths and the instance id."""
    hancom = pyhangeul.open(PAIRS / "rectangle" / "from.hwp")
    theirs = next(s for s in hancom.shapes if s.is_text_box)
    d = pyhangeul.new("hwp")
    ours = d.add_textbox("abcdef", width=theirs.width, height=theirs.height, fill="#FFFFFF")
    ours.placement = theirs.placement
    for a, b in ((ours.sc, theirs.sc), (ours.ctrl, theirs.ctrl)):
        assert [c.tag for c in a.children] == [c.tag for c in b.children]
    assert len(ours.ctrl.payload) == 46 and len(theirs.ctrl.payload) == 46 + 14  # description
    o, t = ours.ctrl.payload, theirs.ctrl.payload
    assert (o[4:24], o[28:36]) == (t[4:24], t[28:36])  # placement, size, margins (not z-order)
    assert ours.sc.payload[:52] == theirs.sc.payload[:52]  # kind, sizes, attributes, centre
    assert len(ours.sc.payload) == len(theirs.sc.payload) == 252
    o, t = ours.sc.payload, theirs.sc.payload
    # line colour, (width: 0.12 mm is 34 for us, 33 for Hancom), line attributes, fill, shadow
    assert (o[196:200], o[204:246]) == (t[196:200], t[204:246])
    lh = (ours.sc.child(Tag.LIST_HEADER), theirs.sc.child(Tag.LIST_HEADER))
    assert lh[0].payload == lh[1].payload
    rec = Tag.SHAPE_COMPONENT_RECTANGLE
    assert ours.sc.child(rec).payload == theirs.sc.child(rec).payload


def _children(el):
    return [etree.QName(c).localname for c in el]


@needs(PAIRS / "rectangle", PAIRS / "line")
def test_hwpx_elements_are_laid_out_as_hancom_writes_them():
    hancom = pyhangeul.open(PAIRS / "rectangle" / "from.hwpx")
    theirs = next(s for s in hancom.shapes if s.is_text_box).element
    d = pyhangeul.new("hwpx")
    ours = d.add_textbox("abcdef", width=mm(100), fill="#FFFFFF").element
    assert _children(ours) == [n for n in _children(theirs) if n != "shapeComment"]
    assert list(ours.attrib) == list(theirs.attrib)
    for name in ("lineShape", "shadow", "drawText"):
        a = ours.find(f"{{*}}{name}")
        b = theirs.find(f"{{*}}{name}")
        assert list(a.attrib) == list(b.attrib)
    sub = (ours.find("{*}drawText/{*}subList"), theirs.find("{*}drawText/{*}subList"))
    assert dict(sub[0].attrib) == dict(sub[1].attrib)
    line = pyhangeul.open(PAIRS / "line" / "from.hwpx").shapes[0].element
    ours = d.add_line(mm(50)).element
    assert _children(ours) == [n for n in _children(line) if n != "shapeComment"]
    assert list(ours.attrib) == list(line.attrib)


def _pairs():
    if not PAIRS.is_dir():
        return []
    return sorted(
        p for p in PAIRS.iterdir() if (p / "from.hwp").exists() and (p / "from.hwpx").exists()
    )


@pytest.mark.corpus
@pytest.mark.parametrize("pair", params(_pairs()))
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

    try:
        a, b = pyhangeul.open(pair / "from.hwp"), pyhangeul.open(pair / "from.hwpx")
    except pyhangeul.PyHangeulError:
        pytest.skip("unsupported")
    assert view(a) == view(b)


@needs(PAIRS / "container")
def test_groups_list_their_members():
    for fmt in ("hwp", "hwpx"):
        d = pyhangeul.open(PAIRS / "container" / f"from.{fmt}")
        group = next(s for s in d.shapes if s.kind == "group")
        assert group.children and all(c.placement is None for c in group.children)
        assert {c.kind for c in group.walk()} >= {"group", "line"}
        with pytest.raises(ValueError):
            group.children[0].placement = Placement.inline()


CHART_FIXTURES = REFERENCES / "python-hwpx" / "tests" / "fixtures" / "hancom_saved"


@needs(CHART_FIXTURES)
def test_hwpx_charts_are_read_from_their_ooxml_part():
    d = pyhangeul.open(CHART_FIXTURES / "pages_chart_case_wider_than_its_default.hwpx")
    (chart,) = d.charts
    assert (chart.kind, chart.width, chart.height) == ("chart", 20000, 9000)
    data = chart.chart
    assert isinstance(data, ChartData) and data.type == "bar3D"
    assert [s.name for s in data.series] == ["계열 1", "계열 2", "계열 3"]
    assert data.series[0].categories == ("항목 1", "항목 2", "항목 3", "항목 4")
    assert data.series[0].values == (4.3, 2.5, 3.5, 4.5)
    pie = pyhangeul.open(CHART_FIXTURES / "unused_chart_saved.hwpx").charts[0].chart
    assert pie.type == "pie" and pie.series[0].values == (60.0, 40.0)


@needs(REFERENCES / "hwplib", PAIRS / "ole")
def test_hwp5_charts_are_recognised():
    d = pyhangeul.open(REFERENCES / "hwplib" / "sample_hwp" / "basic" / "차트.hwp")
    (chart,) = d.charts
    assert chart.kind == "chart" and chart.chart is None
    ole = pyhangeul.open(PAIRS / "ole" / "from.hwp")
    assert [s.kind for s in ole.shapes] == ["ole"] and ole.charts == []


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


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_the_shapes(tmp_path):
    paths = []
    for fmt in FORMATS:
        p = tmp_path / f"shapes.{fmt}"
        _build(fmt).save(p)
        paths.append(p)
    res = java_read_results(paths)
    for p in paths:
        r = res[str(p)]
        assert r.ok, r.text
        ours = pyhangeul.open(p).shapes
        assert [(s.kind, s.width, s.height) for s in r.shapes] == [
            (s.kind.upper(), s.width, s.height) for s in ours
        ]
        assert [s.text.replace("\n", "") for s in r.shapes] == [
            s.text.replace("\n", "") for s in ours
        ]
        assert [s.fill_rgb for s in r.shapes] == [
            int(s.fill[1:], 16) if s.fill else -1 for s in ours
        ]
        # a shape without an outline keeps Hancom's width 33 with line type NONE / 0
        assert [s.line_width for s in r.shapes] == [s.line.width if s.line else 33 for s in ours]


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


@pytest.mark.corpus
@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_rewritten_corpus_text_boxes(tmp_path):
    """hwplib/hwpxlib read the rewritten files when they read the originals, and see the
    same top-level shapes (kind, size, text) as we do."""
    originals, outputs = [], []
    for i, path in enumerate(SMALL):
        try:
            d = pyhangeul.open(path)
            boxes = [s for s in d.iter_shapes() if s.is_text_box]
        except pyhangeul.PyHangeulError:
            continue
        if not boxes:
            continue
        for j, b in enumerate(boxes):
            b.text = f"상자 {j}\n둘째 줄"
        out = tmp_path / f"{i}{path.suffix}"
        d.save(out)
        originals.append(path)
        outputs.append(out)
    before = java_read_results(originals)
    after = java_read_results(outputs)
    compared = 0
    for src, out in zip(originals, outputs, strict=True):
        if not before[str(src)].ok:
            continue
        r = after[str(out)]
        assert r.ok, (src, r.text)
        kinds = {"rect": "RECT", "line": "LINE", "ellipse": "ELLIPSE", "group": "GROUP"}
        ours = [
            (kinds[s.kind], s.width, s.height, s.text.replace("\n", ""))
            for p in pyhangeul.open(out).paragraphs
            for s in p.shapes
            if s.kind in kinds
        ]
        theirs = [(s.kind, s.width, s.height, s.text.replace("\n", "")) for s in r.shapes]
        assert [t[:3] for t in theirs] == [o[:3] for o in ours], src
        # their text of a box includes the boxes nested in it
        assert all(o[3] in t[3] for o, t in zip(ours, theirs, strict=True)), src
        compared += 1
    assert compared >= 50
