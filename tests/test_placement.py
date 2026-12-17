import itertools
import struct
from dataclasses import replace

import pytest

import pyhangeul
from pyhangeul import Margins, Placement
from pyhangeul.hwp5.document import _below, _line_end, _segs, ctrl_placement, rechain
from pyhangeul.hwp5.file import Hwp5File
from pyhangeul.hwp5.structs import ParaHeader, serialize_line_segs
from pyhangeul.hwp5.tags import Tag, make_ctrl_id
from pyhangeul.units import mm

from .corpus import hwp_files
from .fixtures import all_files, fixture, pairs
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open
from .test_picture import png

FORMATS = ["hwp", "hwpx"]


def reopen(doc):
    return pyhangeul.open(doc.to_bytes())


def test_placement_values():
    p = Placement(wrap="자리 차지", horz_align="RIGHT", vert_offset=mm(2))
    assert (p.wrap, p.horz_align, p.treat_as_char) == ("top_and_bottom", "right", False)
    assert Placement.coerce("square").wrap == "square"
    assert Placement.coerce({"wrap": "in-front-of-text"}).wrap == "in_front_of_text"
    assert Placement.inline().treat_as_char
    assert Placement(margins=mm(1)).margins == Margins(283, 283, 283, 283)
    for bad in ({"wrap": "around"}, {"vert_rel": "column"}, {"horz_align": "top"}):
        with pytest.raises(ValueError):
            Placement(**bad)
    with pytest.raises(ValueError):
        Placement(margins=(-1, 0, 0, 0))
    with pytest.raises(TypeError):
        Placement.coerce(3)


@pytest.mark.parametrize("fmt", FORMATS)
def test_new_objects_are_inline(fmt):
    doc = pyhangeul.new(fmt)
    t = doc.add_table(1, 1)
    pic = doc.add_picture(png(4, 4))
    assert t.placement.treat_as_char and pic.placement.treat_as_char
    assert t.placement.margins == Margins(141, 141, 141, 141)


@pytest.mark.parametrize("fmt", FORMATS)
def test_placement_round_trip(fmt):
    doc = pyhangeul.new(fmt)
    doc.paragraphs[0].text = "위"
    want_t = Placement(horz_rel="para", horz_align="right", vert_offset=mm(2), horz_offset=-mm(3))
    t = doc.add_table(2, 2, placement=want_t)
    want_p = Placement(
        wrap="in_front_of_text", vert_rel="paper", horz_rel="page", vert_align="bottom",
        horz_align="center", allow_overlap=True, flow_with_text=False, margins=Margins(1, 2, 3, 4),
    )  # fmt: skip
    pic = t.cell(0, 0).add_picture(png(10, 10), placement=want_p)
    p2 = doc.add_paragraph("어울림 그림 옆 글")
    sq = p2.add_picture(png(20, 10), placement="square")
    assert t.placement == Placement(**{**want_t.__dict__, "margins": Margins(141, 141, 141, 141)})
    data = doc.to_bytes()
    independent_open(fmt, data)
    back = pyhangeul.open(data)
    tables = list(back.iter_tables())
    pics = list(back.iter_pictures())
    assert tables[0].placement == t.placement
    assert pics[0].placement == want_p
    assert pics[1].placement.wrap == "square" and not pics[1].placement.treat_as_char
    assert sq.placement == pics[1].placement
    assert pic.placement == want_p
    back.tables[0].placement = Placement.inline()
    again = reopen(back)
    assert again.tables[0].placement.treat_as_char
    assert again.tables[0].placement.margins == Margins(141, 141, 141, 141)  # kept


def test_hwp5_attribute_bits():
    doc = pyhangeul.new("hwp")
    t = doc.add_table(1, 1, placement=Placement(wrap="square", text_flow="largest_only"))
    attr = struct.unpack_from("<I", t.ctrl.payload, 4)[0]
    assert attr & 1 == 0
    assert (attr >> 21) & 7 == 0 and (attr >> 24) & 3 == 3
    assert (attr >> 15) & 7 == 4 and (attr >> 18) & 3 == 2  # absolute size kept
    assert (attr >> 26) & 7 == 2  # still numbered as a table
    t.placement = Placement.inline()
    # Hancom's inline table (0x082A2311) with the horizontal base its tables mostly use
    assert struct.unpack_from("<I", t.ctrl.payload, 4)[0] == 0x082A2211


def test_hwpx_attributes():
    doc = pyhangeul.new("hwpx")
    t = doc.add_table(1, 1, placement=Placement(vert_offset=-567, wrap="behind_text"))
    pos = next(e for e in t.element if e.tag.endswith("}pos"))
    assert pos.get("vertOffset") == str(2**32 - 567)  # unsigned, as Hancom writes
    assert pos.get("treatAsChar") == "0" and t.element.get("textWrap") == "BEHIND_TEXT"
    assert t.placement.vert_offset == -567


def test_both_formats_agree_on_hancom_pairs():
    """Fixtures Hancom saved in both formats from one document."""
    compared = 0
    for name, h, x in pairs():
        a, b = pyhangeul.open(h), pyhangeul.open(x)
        for kind in ("iter_tables", "iter_pictures"):
            pa = [o.placement for o in getattr(a, kind)()]
            pb = [o.placement for o in getattr(b, kind)()]
            if len(pa) == len(pb):
                assert pa == pb, (name, kind)
                compared += len(pa)
    assert compared >= 5


@pytest.mark.parametrize("fmt", FORMATS)
def test_corpus_placements_read(fmt):
    """Hancom files with objects placed on their own read as such."""
    found = set()
    for path in all_files():
        if path.suffix == "." + fmt:
            doc = pyhangeul.open(path)
            for o in [*doc.iter_tables(), *doc.iter_pictures()]:
                found.add((o.placement.treat_as_char, o.placement.wrap))
    assert (True, "top_and_bottom") in found and any(not t for t, _ in found)


def test_hwp5_line_cache_below_a_top_and_bottom_table():
    doc = pyhangeul.new("hwp")
    doc.paragraphs[0].text = "위"
    t = doc.add_table(2, 2, placement=Placement(vert_offset=mm(2)))
    below = doc.add_paragraph("아래")
    anchor = next(p for p in doc.paragraphs if p.tables)
    a = _segs(anchor.record)[0]
    assert (a.vert_size, a.baseline, a.spacing) == (1000, 850, 600)  # a text line
    m = t.placement.margins
    spare = doc.paragraphs[doc.paragraphs.index(anchor) + 1]
    assert _segs(spare.record)[0].vert_pos == a.vert_pos + 567 + t.height + m.top + m.bottom
    t.placement = "square"  # beside the text: no longer pushes it
    assert _segs(spare.record)[0].vert_pos == a.vert_pos + 1600
    t.placement = Placement.inline()
    a = _segs(anchor.record)[0]
    assert a.vert_size == t.height + m.top + m.bottom
    assert _segs(spare.record)[0].vert_pos == a.vert_pos + a.vert_size + a.spacing
    assert _segs(below.record)[0].vert_pos > _segs(spare.record)[0].vert_pos


def test_hwp5_line_end_matches_hancom_below_placed_objects():
    """Where Hancom starts the paragraph after a 자리 차지 object anchored by its paragraph:
    the object hangs from the paragraph's top (above its space before), a top or bottom
    caption adds its gap and lines, and the next paragraph starts below the object or below
    the text, its space after and the next one's space before, whichever is lower (#78)."""
    tbl, gso = make_ctrl_id("tbl "), make_ctrl_id("gso ")
    hits = total = 0
    for f in hwp_files():
        try:
            secs = Hwp5File(f.read_bytes()).sections()
        except Exception:
            continue
        info = None
        for sec in secs:
            paras = [r for r in sec if r.tag == Tag.PARA_HEADER]
            for p, nxt in itertools.pairwise(paras):
                objs = [
                    c
                    for c in p.children_of(Tag.CTRL_HEADER)
                    if len(c.payload) >= 46 and struct.unpack_from("<I", c.payload)[0] in (tbl, gso)
                ]
                if len(objs) != 1 or not ctrl_placement(objs[0]).pushes_text:
                    continue
                segs, nsegs = _segs(p), _segs(nxt)
                if not segs or not nsegs or nsegs[0].vert_pos <= segs[0].vert_pos:
                    continue  # on the next page
                if info is None:
                    info = pyhangeul.open(f.read_bytes()).docinfo
                nfmt = info.para_format(ParaHeader.parse(nxt.payload).para_shape_id)
                total += 1
                hits += _below(_line_end(p, segs, info.para_format), nfmt) == nsegs[0].vert_pos
    assert total >= 25 and hits == total, (hits, total)


@pytest.mark.parametrize("name", ["placed_tables", "table_after_heading", "captions"])
def test_hwp5_rechain_puts_paragraphs_where_hancom_does(name):
    """Re-chained from the top, the paragraphs around 자리 차지 tables (with space before
    and after, and a caption) get the positions Hancom cached (#78)."""
    doc = pyhangeul.open(fixture(name, "hwp"))
    paras = [p.record for p in doc.sections[0].paragraphs]
    want = [[g.vert_pos for g in _segs(r)] for r in paras]
    for r in paras[1:]:  # all off by one
        segs = _segs(r)
        r.child(Tag.PARA_LINE_SEG).payload = serialize_line_segs(
            [replace(g, vert_pos=g.vert_pos + 1) for g in segs]
        )
    stop = rechain(paras, paras[0], doc.docinfo.para_format)
    page = next((i for i in range(1, len(want)) if want[i][0] <= want[i - 1][0]), len(want))
    assert stop >= page  # the re-chain reached the first page's end
    got = [[g.vert_pos for g in _segs(r)] for r in paras[:page]]
    assert got == want[:page]


@pytest.mark.parametrize("fmt", FORMATS)
def test_validator_flags_bad_placement(fmt):
    doc = pyhangeul.new(fmt)
    t = doc.add_table(1, 1)
    if fmt == "hwp":
        payload = bytearray(t.ctrl.payload)
        struct.pack_into("<I", payload, 4, 0x082A2311 | (7 << 21))
        t.ctrl.payload = bytes(payload)
        doc.sections[0].dirty = True
    else:
        t.element.set("textWrap", "AROUND")
    assert any("wrap" in p.lower() for p in doc.validate())


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_reads_placements(fmt, tmp_path):
    want = Placement(
        wrap="square", horz_rel="para", vert_rel="paper", vert_align="center",
        horz_align="right", vert_offset=mm(5), horz_offset=mm(7),
    )  # fmt: skip
    doc = pyhangeul.new(fmt)
    doc.paragraphs[0].text = "본문"
    doc.add_table(1, 2, placement=want)
    doc.add_picture(png(8, 8), placement=Placement(wrap="behind_text"))
    doc.add_table(1, 1)
    path = tmp_path / f"placed.{fmt}"
    doc.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    for back in (got.hwp, got.hwpx):
        square, inline = (t.placement for t in back.tables)
        [behind] = (p.placement for p in back.pictures)
        assert (square.treat_as_char, square.wrap) == (False, "square")
        assert (square.vert_rel, square.horz_rel, square.vert_align, square.horz_align) == (
            "paper", "para", "center", "right",
        )  # fmt: skip
        assert (square.vert_offset, square.horz_offset) == (mm(5), mm(7))
        assert (behind.treat_as_char, behind.wrap) == (False, "behind_text")
        assert inline.treat_as_char


def test_placement_exported():
    assert pyhangeul.Placement is Placement


@pytest.mark.parametrize("wrap", ["TIGHT", "THROUGH"])
def test_hwpx_tight_and_through_wraps_are_valid(wrap):
    """Hancom writes TIGHT (seen in a government HWPX, #54); both read as 어울림."""
    doc = pyhangeul.new("hwpx")
    t = doc.add_table(1, 1, placement=Placement(wrap="square"))
    t.element.set("textWrap", wrap)
    again = reopen(doc)
    assert again.validate() == []
    assert again.tables[0].placement.wrap == "square"
    assert again.tables[0].element.get("textWrap") == wrap  # kept while not edited
