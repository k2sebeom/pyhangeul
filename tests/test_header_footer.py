import struct

import pytest

import pyhangeul
from pyhangeul._xml import children, localname
from pyhangeul.errors import ValidationError
from pyhangeul.hwp5.structs import ParaHeader, parse_line_segs
from pyhangeul.hwp5.tags import Tag, ctrl_id_str
from pyhangeul.hwp5.text import Kind, decode_para_text
from pyhangeul.model import PageType

from .corpus import REFERENCES, hwp_files, hwpx_files
from .independent import independent_open
from .oracles import chars, java_available, java_read_results

FORMATS = ["hwp", "hwpx"]
HANCOM = REFERENCES / "hwp2hwpx" / "test" / "header_footer"


def _build(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "본문 첫 문단"
    d.add_header("보고서 제목")
    d.add_header("홀수 쪽 머리말", page="odd")
    d.add_footer("꼬리말 첫 줄\n꼬리말 둘째 줄")
    d.add_footer("짝수 쪽 꼬리말", page=PageType.EVEN)
    d.add_paragraph("본문 둘째 문단")
    return d


def _summary(doc):
    return [(h.kind, h.page, h.text) for h in doc.headers + doc.footers]


EXPECTED = [
    ("header", PageType.BOTH, "보고서 제목"),
    ("header", PageType.ODD, "홀수 쪽 머리말"),
    ("footer", PageType.BOTH, "꼬리말 첫 줄\n꼬리말 둘째 줄"),
    ("footer", PageType.EVEN, "짝수 쪽 꼬리말"),
]


@pytest.mark.parametrize("fmt", FORMATS)
def test_add_reread(fmt):
    data = _build(fmt).to_bytes()
    independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    assert _summary(d) == EXPECTED
    # The body is untouched; header text follows the paragraph that defines it.
    assert [p.text for p in d.paragraphs] == ["본문 첫 문단", "본문 둘째 문단"]
    assert d.text.startswith("본문 첫 문단\n보고서 제목\n")
    assert d.sections[0].headers == d.headers


def test_both_formats_build_the_same_headers():
    a, b = (pyhangeul.open(_build(f).to_bytes()) for f in FORMATS)
    assert _summary(a) == _summary(b)
    # Same creation numbers (CTRL_HEADER create index / hp:header@id).
    a_ids = [struct.unpack_from("<i", h.ctrl.payload, 8)[0] for h in a.headers + a.footers]
    b_ids = [int(h.element.get("id")) for h in b.headers + b.footers]
    assert a_ids == b_ids == [1, 2, 3, 4]


def test_hwp5_records_match_hancom():
    d = pyhangeul.open(_build("hwp").to_bytes())
    sec = d.sections[0]
    first = d.paragraphs[0]
    # Text: secd, cold, then the four header/footer controls, then the body text.
    segs = decode_para_text(first.record.child(Tag.PARA_TEXT).payload)
    ext = [ctrl_id_str(s.ctrl_id) for s in segs if s.kind is Kind.EXTENDED]
    assert ext == ["secd", "cold", "head", "head", "foot", "foot"]
    assert all(s.code == 16 for s in segs if s.kind is Kind.EXTENDED and s.code != 2)
    assert first.header.ctrl_mask & (1 << 16)
    header_style = d.docinfo.find_style("머리말")
    for h in d.headers + d.footers:
        c = h.ctrl
        assert len(c.payload) == 12
        lh = c.children[0]
        assert lh.tag == Tag.LIST_HEADER and len(lh.payload) == 34
        count, attr, width, height = struct.unpack_from("<iIII", lh.payload)
        assert count == len(h.paragraphs)
        assert attr == (0x40 if h.is_footer else 0)
        assert width == sec.text_width == 42520
        assert height == 4252  # the template's header/footer margin
        assert lh.payload[16:] == bytes(18)
        assert c.level == first.record.level + 1 and lh.level == c.level + 1
        vpos = 0  # the list's line cache starts at 0 and chains down
        for p in h.paragraphs:
            ph = ParaHeader.parse(p.record.payload)
            assert p.record.level == lh.level
            assert ph.style_id == header_style
            [seg] = parse_line_segs(p.record.child(Tag.PARA_LINE_SEG).payload)
            assert (seg.vert_pos, seg.horz_size, seg.flags) == (vpos, width, 0x60000)
            assert (seg.text_height, seg.baseline, seg.spacing) == (900, 765, 450)
            vpos += seg.vert_size + seg.spacing


def test_hwpx_elements_match_hancom():
    d = pyhangeul.open(_build("hwpx").to_bytes())
    first = d.paragraphs[0].element
    run = children(first, "run")[0]
    items = [localname(i.tag) for i in run]
    assert items[:2] == ["secPr", "ctrl"]  # colPr, then the headers/footers
    ctrls = [i for i in run if localname(i.tag) == "ctrl"][1:]
    assert [localname(c[0].tag) for c in ctrls] == ["header", "header", "footer", "footer"]
    for h in d.headers + d.footers:
        [sub] = children(h.element, "subList")
        assert list(h.element.attrib) == ["id", "applyPageType"]
        assert sub.get("vertAlign") == ("BOTTOM" if h.is_footer else "TOP")
        assert (sub.get("textWidth"), sub.get("textHeight")) == ("42520", "4252")
        for p in children(sub, "p"):
            assert p.get("styleIDRef") == "10"  # 머리말
            assert children(p, "run")[0].get("charPrIDRef") == "2"


@pytest.mark.parametrize("fmt", FORMATS)
def test_edit_headers(fmt):
    d = pyhangeul.open(_build(fmt).to_bytes())
    head = d.headers[0]
    head.text = "새 제목\n부제"
    head.paragraphs[0].runs[0].bold = True
    head.paragraphs[1].add_run(" (초안)", italic=True)
    d.headers[1].page = "even"
    d.footers[1].delete()
    d.replace("꼬리말", "footer")
    d = pyhangeul.open(d.to_bytes())
    assert d.validate() == []
    assert _summary(d) == [
        ("header", PageType.BOTH, "새 제목\n부제 (초안)"),
        ("header", PageType.EVEN, "홀수 쪽 머리말"),
        ("footer", PageType.BOTH, "footer 첫 줄\nfooter 둘째 줄"),
    ]
    assert d.headers[0].paragraphs[0].runs[0].bold
    assert d.headers[0].paragraphs[1].runs[-1].italic


@pytest.mark.parametrize("fmt", FORMATS)
def test_delete_all_headers(fmt):
    d = _build(fmt)
    for h in d.headers + d.footers:
        h.delete()
    d = pyhangeul.open(d.to_bytes())
    assert d.validate() == []
    assert d.headers == d.footers == []
    assert [p.text for p in d.paragraphs] == ["본문 첫 문단", "본문 둘째 문단"]
    if fmt == "hwp":
        assert not d.paragraphs[0].header.ctrl_mask & (1 << 16)


@pytest.mark.parametrize("fmt", FORMATS)
def test_one_header_per_page_type(fmt):
    d = _build(fmt)
    with pytest.raises(ValueError, match="already has a header for BOTH"):
        d.add_header("again")
    with pytest.raises(ValueError, match="already has a footer for EVEN"):
        d.footers[0].page = "even"
    with pytest.raises(ValueError, match="'both', 'even' or 'odd'"):
        d.add_footer("x", page="first")
    d.add_footer("홀수", page="odd")  # the remaining page type is free


@pytest.mark.parametrize("fmt", FORMATS)
def test_empty_header(fmt):
    d = pyhangeul.new(fmt)
    d.add_header()
    d = pyhangeul.open(d.to_bytes())
    assert d.validate() == []
    assert [(h.text, len(h.paragraphs)) for h in d.headers] == [("", 1)]


def test_hwp5_validator_catches_broken_headers():
    d = _build("hwp")
    h = d.headers[0]
    h.ctrl.payload = h.ctrl.payload[:4] + struct.pack("<I", 3) + h.ctrl.payload[8:]
    lh = d.footers[0].ctrl.children[0]
    lh.payload = struct.pack("<i", 5) + lh.payload[4:]
    d.sections[0].dirty = True
    with pytest.raises(ValidationError) as e:
        d.to_bytes()
    text = str(e.value)
    assert "header applies to an unknown page type" in text
    assert "declares 5 paragraphs, has 2" in text


def test_hwpx_validator_catches_broken_headers():
    d = _build("hwpx")
    d.headers[0].element.set("applyPageType", "FIRST")
    sub = children(d.footers[0].element, "subList")[0]
    for p in children(sub, "p"):
        sub.remove(p)
    d.sections[0].dirty = True
    with pytest.raises(ValidationError) as e:
        d.to_bytes()
    assert "applyPageType='FIRST'" in str(e.value)
    assert "footer has no paragraphs" in str(e.value)


@pytest.mark.skipif(not HANCOM.is_dir(), reason="corpus not fetched")
@pytest.mark.parametrize("fmt", FORMATS)
def test_edit_hancom_headers(fmt):
    d = pyhangeul.open(HANCOM / f"from.{fmt}")
    assert _summary(d) == [
        ("header", PageType.BOTH, "Header"),
        ("header", PageType.ODD, "header2"),
        ("footer", PageType.BOTH, "풋터"),
    ]
    d.headers[0].text = "바꾼 머리말"
    d.add_footer("짝수 쪽 꼬리말", page="even")
    d = pyhangeul.open(d.to_bytes())
    assert d.validate() == []
    assert _summary(d) == [
        ("header", PageType.BOTH, "바꾼 머리말"),
        ("header", PageType.ODD, "header2"),
        ("footer", PageType.BOTH, "풋터"),
        ("footer", PageType.EVEN, "짝수 쪽 꼬리말"),
    ]


def _nested_text(h) -> str:
    return "".join(q.text for p in h.paragraphs for q in (p, *p.iter_nested()))


def _top_level(doc):
    return [
        (h.kind, h.page.value, _nested_text(h)) for p in doc.paragraphs for h in p.headers_footers
    ]


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_sees_our_headers(tmp_path):
    paths = []
    for fmt in FORMATS:
        p = tmp_path / f"hf.{fmt}"
        _build(fmt).save(p)
        paths.append(p)
    res = java_read_results(paths)
    for p in paths:
        r = res[str(p)]
        assert r.ok, r.text
        theirs = [(k, page, chars(t)) for k, page, t in r.headers_footers]
        assert theirs == [(k, page, chars(t)) for k, page, t in _top_level(pyhangeul.open(p))]


@pytest.mark.corpus
@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_agrees_on_corpus_headers():
    ours = {}
    for path in hwp_files() + hwpx_files():
        try:
            ours[str(path)] = _top_level(pyhangeul.open(path))
        except pyhangeul.PyHangeulError:
            continue
    if not ours:
        pytest.skip("corpus not fetched")
    res = java_read_results([REFERENCES.parent / k for k in ours])
    compared, bad = 0, []
    for path, found in ours.items():
        r = res.get(path)
        if r is None or not r.ok:
            continue
        compared += len(found)
        theirs = [(k, page, chars(t)) for k, page, t in r.headers_footers]
        if theirs != [(k, page, chars(t)) for k, page, t in found]:
            bad.append((path, found, r.headers_footers))
    assert compared >= 30
    assert not bad, bad[:5]
