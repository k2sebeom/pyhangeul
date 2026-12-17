"""Page setup, page numbers and page breaks (#20)."""

import pytest

import pyhangeul
from pyhangeul import PageMargins, PageNumber, PageSize
from pyhangeul.hwp5.document import _segs
from pyhangeul.hwp5.structs import ParaHeader
from pyhangeul.page import A3, A4, B4
from pyhangeul.units import mm

from .corpus import hwp_files
from .fixtures import fixture
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]
# korea.kr press releases: A4, 20 mm left/right, 15 mm top/bottom, 10 mm header/footer
PRESS = PageMargins(left=5669, right=5669, top=4251, bottom=4251, header=2834, footer=2834)


def _reread(fmt, d):
    data = d.to_bytes()
    independent_open(fmt, data)
    again = pyhangeul.open(data)
    assert again.validate() == []
    return again


@pytest.mark.parametrize("fmt", FORMATS)
def test_template_page(fmt):
    s = pyhangeul.new(fmt).sections[0]
    assert (s.page_size, s.landscape, s.margins) == (A4, False, PageMargins())
    assert s.text_width == A4.width - 2 * 8504
    assert (s.page_number, s.start_page) == (None, 0)


@pytest.mark.parametrize("fmt", FORMATS)
def test_page_setup_round_trip(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "본문"
    d.add_header("머리말")
    s = d.sections[0]
    s.margins = PRESS
    assert s.text_width == A4.width - 2 * 5669
    t = d.add_table(1, 2)  # new objects use the new body width
    assert t.width == s.text_width - 2 * 141
    s2 = _reread(fmt, d).sections[0]
    assert (s2.page_size, s2.landscape, s2.margins) == (A4, False, PRESS)
    s2.set_page(size="B4", landscape=True, left=mm(25))
    s3 = _reread(fmt, s2.doc).sections[0]
    assert (s3.page_size, s3.landscape) == (B4, True)
    assert s3.margins == PRESS.replace(left=mm(25))
    assert s3.text_width == B4.height - mm(25) - 5669
    s3.page_size = (mm(200), mm(300))
    assert s3.page_size == PageSize(mm(200), mm(300))


def test_both_formats_agree():
    out = []
    for fmt in FORMATS:
        d = pyhangeul.new(fmt)
        s = d.sections[0]
        s.set_page(size=A3, landscape=True, margins=PRESS, gutter=mm(5))
        s.page_number = PageNumber("outside-bottom", "roman_capital", "")
        s.start_page = 7
        s2 = pyhangeul.open(d.to_bytes()).sections[0]
        out.append(
            (s2.page_size, s2.landscape, s2.margins, s2.text_width, s2.page_number, s2.start_page)
        )
    assert out[0] == out[1]


def test_hwp5_cached_widths_follow_the_body():
    d = pyhangeul.new("hwp")
    d.paragraphs[0].text = "첫 문단"
    p = d.add_paragraph("둘째", left=mm(5))
    h = d.add_header("머리말")
    before = _segs(p.record)[0].horz_size
    s = d.sections[0]
    s.margins = PRESS
    delta = 2 * (8504 - 5669)
    assert _segs(p.record)[0].horz_size == before + delta
    import struct

    from pyhangeul.hwp5.tags import Tag

    lh = h.ctrl.child(Tag.LIST_HEADER)
    assert struct.unpack_from("<II", lh.payload, 8) == (s.text_width, PRESS.header)
    assert _segs(h._list.paras()[0])[0].horz_size == s.text_width


def test_hwpx_header_list_follows_the_body():
    d = pyhangeul.new("hwpx")
    h = d.add_header("머리말")
    d.sections[0].margins = PRESS
    sub = h.element.find("{*}subList")
    assert (sub.get("textWidth"), sub.get("textHeight")) == (str(A4.width - 2 * 5669), "2834")


@pytest.mark.parametrize("fmt", FORMATS)
def test_page_number(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "본문"
    d.add_footer("꼬리말")
    s = d.sections[0]
    s.page_number = PageNumber()  # "- 1 -" at the bottom centre
    d.add_header("머리말")  # goes after the page number, as Hancom orders them
    s2 = _reread(fmt, d).sections[0]
    assert s2.page_number == PageNumber("bottom-center", "digit", "-")
    assert [x.text for x in s2.paragraphs[0].headers_footers] == ["꼬리말", "머리말"]
    assert _control_order(fmt, s2) == ["secd", "cold", "pgnp", "foot", "head"]
    s2.page_number = PageNumber("top-right", "hangul_syllable", "")
    s3 = _reread(fmt, s2.doc).sections[0]
    assert s3.page_number == PageNumber("top-right", "hangul_syllable", "")
    s3.page_number = None
    s4 = _reread(fmt, s3.doc).sections[0]
    assert s4.page_number is None
    assert s4.paragraphs[0].text == "본문"


def _control_order(fmt, section) -> list[str]:
    first = section.paragraphs[0]
    if fmt == "hwp":
        import struct

        return [
            struct.pack("<I", struct.unpack_from("<I", c.payload)[0])[::-1].decode()
            for c in first.controls
        ]
    names = {
        "secPr": "secd",
        "colPr": "cold",
        "pageNum": "pgnp",
        "header": "head",
        "footer": "foot",
    }
    out = []
    for e in first.element.iter():
        name = e.tag.rsplit("}", 1)[-1]
        if name in names and (name == "secPr" or e.getparent().tag.endswith("}ctrl")):
            out.append(names[name])
    return out


def _page_number_places(fmt, section) -> list[str]:
    """Text of every paragraph holding a 쪽 번호 control, body and nested, in order."""
    from pyhangeul.hwp5.document import CTRL_PAGE_NUMBER, _ctrl_id

    places = []
    for b in section.paragraphs:
        for p in (b, *b.iter_nested()):
            if fmt == "hwp":
                n = sum(_ctrl_id(c) == CTRL_PAGE_NUMBER for c in p.controls)
            else:
                n = sum(e.tag.endswith("}pageNum") for e in p.element.iterfind("{*}run/{*}ctrl/*"))
            places += [p.text] * n
    return places


@pytest.mark.parametrize("fmt", FORMATS)
def test_page_number_in_cell(fmt):
    # 공문서 put the page number in a cell of the heading box; Hancom keeps it there (#89)
    d = pyhangeul.open(fixture("page_number_in_cell", fmt))
    s = d.sections[0]
    assert s.page_number == PageNumber("bottom-center", "digit", "-")
    assert d.to_html().count("- 1 -") == 1
    assert _page_number_places(fmt, s) == ["머리 상자"]
    s.page_number = PageNumber("top-right", "roman_small", "")  # changes the one in the cell
    s2 = _reread(fmt, d).sections[0]
    assert s2.page_number == PageNumber("top-right", "roman_small", "")
    assert _page_number_places(fmt, s2) == ["머리 상자"]
    s2.page_number = None
    s3 = _reread(fmt, s2.doc).sections[0]
    assert (s3.page_number, _page_number_places(fmt, s3)) == (None, [])
    assert s3.doc.tables[0].cell(0, 0).text == "머리 상자"


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_reads_page_number_in_cell(fmt, tmp_path):
    d = pyhangeul.open(fixture("page_number_in_cell", fmt))
    d.sections[0].page_number = PageNumber("top-right", "roman_small", "")
    path = tmp_path / f"cell.{fmt}"
    d.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    for saved, doc in (("hwp", got.hwp), ("hwpx", got.hwpx)):
        assert doc.sections[0].page_number == PageNumber("top-right", "roman_small", "")
        assert _page_number_places(saved, doc.sections[0]) == ["머리 상자"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_start_page(fmt):
    d = pyhangeul.new(fmt)
    d.sections[0].start_page = 3
    assert _reread(fmt, d).sections[0].start_page == 3
    with pytest.raises(ValueError):
        d.sections[0].start_page = -1


@pytest.mark.parametrize("fmt", FORMATS)
def test_page_break(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "1쪽"
    d.add_paragraph("1쪽 둘째")
    d.add_paragraph("2쪽", page_break=True)
    d.add_paragraph("2쪽 둘째")
    d2 = _reread(fmt, d)
    assert [p.page_break for p in d2.paragraphs] == [False, False, True, False]
    d2.paragraphs[3].page_break = True
    d2.paragraphs[2].page_break = False
    d3 = _reread(fmt, d2)
    assert [p.page_break for p in d3.paragraphs] == [False, False, False, True]


def test_hwp5_page_break_cache():
    d = pyhangeul.new("hwp")
    d.paragraphs[0].text = "1쪽"
    d.add_paragraph("1쪽 둘째")
    d.add_paragraph("2쪽", page_break=True)
    d.add_paragraph("2쪽 둘째")
    tops = lambda: [_segs(p.record)[0].vert_pos for p in d.paragraphs]  # noqa: E731
    assert tops() == [0, 1600, 0, 1600]  # Hancom's cache restarts on the new page
    d.paragraphs[1].text = "1쪽 둘째\n셋째 줄"  # grows: the next page stays where it is
    assert tops() == [0, 1600, 0, 1600]
    d.paragraphs[2].page_break = False
    assert tops() == [0, 1600, 4800, 6400]
    assert not ParaHeader.parse(d.paragraphs[2].record.payload).break_type & 4


def test_hwp5_rechain_stops_at_hancom_page_starts():
    """Hancom files mark page starts only by the cached position going back (to 0)."""
    checked = 0
    for path in hwp_files():
        try:
            d = pyhangeul.open(path)
            paras = d.sections[0].paragraphs
        except pyhangeul.PyHangeulError:
            continue
        for i in range(1, len(paras) - 1):
            nxt = _segs(paras[i + 1].record)
            here = _segs(paras[i].record)
            if not (nxt and here and nxt[0].vert_pos == 0 and here[0].vert_pos > 0):
                continue
            if paras[i].controls or paras[i + 1].controls:
                continue
            after = [_segs(p.record) for p in paras[i + 1 : i + 4]]
            paras[i].text = paras[i].text + "\n덧붙인 줄"
            assert [_segs(p.record) for p in paras[i + 1 : i + 4]] == after, path.name
            checked += 1
            break
        if checked >= 10:
            break
    if not checked:
        pytest.skip("corpus not fetched")


@pytest.mark.parametrize("fmt", FORMATS)
def test_bad_page_values(fmt):
    s = pyhangeul.new(fmt).sections[0]
    with pytest.raises(ValueError, match="no room"):
        s.margins = PageMargins(left=mm(150), right=mm(100))
    with pytest.raises(ValueError):
        PageMargins(left=-1)
    with pytest.raises(ValueError):
        s.page_size = "A0"
    with pytest.raises(TypeError):
        s.margins = (1, 2, 3)
    with pytest.raises(ValueError):
        PageNumber("middle")
    with pytest.raises(ValueError):
        PageNumber(format="emoji")


def test_negative_header_margins_from_hancom():
    """Hancom writes a negative header/footer margin (set past the paper edge) unsigned:
    4294963296 is -4000."""
    d = pyhangeul.open(fixture("page_setup", "hwpx"))
    margin = d.sections[0]._page_pr().find("{*}margin")
    margin.set("header", "4294963296")
    margin.set("footer", "4294963696")
    d.sections[0].dirty = True
    d = pyhangeul.open(d.to_bytes(validate=False))
    m = d.sections[0].margins
    assert (m.header, m.footer) == (-4000, -3600)
    d.sections[0].margins = m.replace(left=mm(20))
    again = pyhangeul.open(d.to_bytes())
    assert again.sections[0].margins.header == -4000
    # written back in Hancom's unsigned form
    assert again.sections[0]._page_pr().find("{*}margin").get("header") == "4294963296"


def test_validator_flags_impossible_pages():
    d = pyhangeul.new("hwpx")
    d.sections[0]._page_pr().find("{*}margin").set("left", "59000")
    assert any("no room" in p for p in d.validate())
    d = pyhangeul.new("hwp")
    import struct

    rec = d.sections[0]._page_def_record()
    rec.payload = rec.payload[:8] + struct.pack("<I", 59000) + rec.payload[12:]
    assert any("no room" in p for p in d.validate())


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_reads_page_setup(fmt, tmp_path):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "1쪽"
    s = d.sections[0]
    s.set_page(size="B4", landscape=True, margins=PRESS)
    s.page_number = PageNumber("bottom-center", "roman_small", "-")
    s.start_page = 5
    d.add_paragraph("2쪽", page_break=True)
    path = tmp_path / f"page.{fmt}"
    d.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    assert got.pages == 2
    for doc in (got.hwp, got.hwpx):
        [sec] = doc.sections
        assert (sec.page_size, sec.landscape, sec.margins) == (B4, True, PRESS)
        assert (sec.start_page, sec.page_number) == (5, s.page_number)
        assert [p.page_break for p in doc.paragraphs] == [False, True]
