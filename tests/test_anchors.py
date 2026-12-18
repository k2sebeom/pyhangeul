"""Anchors in to_html / to_markdown, anchor_of and resolve (#81)."""

import re

import lxml.html
import pytest

import pyhangeul
from pyhangeul.anchors import Anchors, _wrapped, walk
from pyhangeul.conversion import convert

from .corpus import hwp_files, hwpx_files, params
from .fixtures import fixture, pair_params

FORMATS = ["hwp", "hwpx"]
_ATTR = re.compile(r' data-pyh-anchor="[^"]*"')
_COMMENT = re.compile(r"^ *<!-- [^>]* -->\n", re.M)


def _open(path):
    try:
        return pyhangeul.open(path.read_bytes())
    except pyhangeul.UnsupportedFileError:
        pytest.skip("unsupported")


@pytest.mark.parametrize("fmt", FORMATS)
def test_api(fmt):
    d = pyhangeul.open(fixture("caption_table", fmt))
    t = d.tables[0]
    assert d.anchor_of(d.paragraphs[0]) == "s0/p0"
    assert d.anchor_of(t) == "s0/p0/t0"
    assert d.anchor_of(t.cells[3]) == "s0/p0/t0/r1c1"
    assert d.anchor_of(t.cells[3].paragraphs[0]) == "s0/p0/t0/r1c1/p0"
    assert d.resolve("s0/p0/t0/r1c1/p0").text == "라"
    legend = d.resolve("s0/p0/t0/cap/p0/t0")
    assert [c.text for c in legend.cells] == ["범례 가", "범례 나"]
    assert d.anchor_of(legend.cells[1]) == "s0/p0/t0/cap/p0/t0/r0c1"
    with pytest.raises(KeyError):
        d.resolve("s0/p9")
    with pytest.raises(KeyError):
        d.anchor_of(pyhangeul.new(fmt).paragraphs[0])


@pytest.mark.parametrize("fmt", FORMATS)
def test_headers_and_notes(fmt):
    d = pyhangeul.open(fixture("header_footer", fmt))
    assert d.anchor_of(d.headers[0]) == "h0" and d.anchor_of(d.footers[0]) == "f0"
    assert d.resolve("h0/p0").text == d.headers[0].paragraphs[0].text
    d = pyhangeul.open(fixture("notes", fmt))
    assert (
        d.resolve("n1/p0").text.strip() == "각주 둘"
        and d.resolve("e0/p0").text.strip() == "미주 하나"
    )
    html = d.to_html(anchors=True)
    assert 'data-pyh-anchor="n0/p0"' in html and 'data-pyh-anchor="e0/p0"' in html


@pytest.mark.parametrize("fmt", FORMATS)
def test_markdown_comments_before_blocks(fmt):
    d = pyhangeul.open(fixture("table", fmt))
    md = d.to_markdown(anchors=True)
    blocks = md.split("\n\n")
    assert blocks[1].startswith("<!-- s0/p1/t0 -->\n| 1-1 |") or any(
        b.startswith("<!-- s0/p") and "\n| " in b for b in blocks
    )
    assert _COMMENT.sub("", md) == d.to_markdown()


@pytest.mark.corpus
@pytest.mark.parametrize("path", params(hwp_files() + hwpx_files()))
def test_corpus_anchors(path):
    d = _open(path)
    found = list(walk(d))
    anchors = [a for a, _ in found]
    assert len(anchors) == len(set(anchors)), "an anchor repeats"
    by_anchor = dict(found)
    index = Anchors(d)
    html = d.to_html(anchors=True)
    in_html = re.findall(r'data-pyh-anchor="([^"]*)"', html)
    once = [a for a in in_html if a[0] not in "hf"]  # a header is drawn on every sheet
    assert len(once) == len(set(once)), "an element repeats an anchor"
    for a in in_html:
        assert index.get(by_anchor[a]) == a  # resolves, and back
    _agrees(d, found)
    # off: the same bytes as before; on: only the attributes / comments added
    plain = d.to_html()
    assert "data-pyh-anchor" not in plain and _ATTR.sub("", html) == plain
    md = d.to_markdown(anchors=True)
    assert _COMMENT.sub("", md) == d.to_markdown()


def test_body_paragraphs_and_tables_are_in_the_html():
    d = pyhangeul.open(fixture("table", "hwpx"))
    page = lxml.html.fromstring(d.to_html(anchors=True))
    tags = {e.get("data-pyh-anchor"): e.tag for e in page.xpath("//*[@data-pyh-anchor]")}
    assert tags["s0/p0"] == "div" and tags["s0/p1/t0"] == "table"
    assert tags["s0/p1/t0/r0c0"] == "td"


@pytest.mark.corpus
@pytest.mark.parametrize("pair", pair_params())
def test_both_formats_give_the_same_anchors(pair):
    _, hwp, hwpx = pair
    assert [a for a, _ in walk(_open(hwp))] == [a for a, _ in walk(_open(hwpx))]


@pytest.mark.corpus
@pytest.mark.parametrize("pair", pair_params())
def test_conversion_keeps_the_body_anchors(pair):
    _, hwp, _ = pair
    src = _open(hwp)
    try:
        out = pyhangeul.open(convert(hwp.read_bytes()).data)
    except pyhangeul.UnsupportedFileError:
        pytest.skip("unsupported")

    def body(doc):
        return [a for a, _ in walk(doc) if a.startswith("s")]

    assert body(out) == body(src)


def _agrees(d, found=None):
    """``resolve`` (which follows the steps) and ``anchor_of`` (which keeps an index) give
    what a fresh walk of the document gives, for every anchor."""
    found = list(walk(d)) if found is None else found
    for a, obj in found:
        assert _wrapped(d.resolve(a)) is _wrapped(obj), a
        assert d.anchor_of(obj) == a
    return found


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "s",
        "s0",
        "s1/p0",
        "s0/p01",
        "s0/p-1",
        "s0/t0",
        "s0/p0/p0",
        "s0/p1/t0/r9c9",
        "s0/p1/t0/cap",
        "s0/p1/t0/r0c0/t0",
        "s0/p1/s0",
        "h9",
        "n9",
        "s0/p0/",
        "x",
        3,
    ],
)
def test_resolve_refuses_what_walk_does_not_give(bad):
    d = pyhangeul.open(fixture("table", "hwpx"))
    with pytest.raises(KeyError):
        d.resolve(bad)


@pytest.mark.parametrize("fmt", FORMATS)
def test_anchors_follow_edits(fmt):
    # anchor_of keeps an index between calls (#94): every edit must show at once
    d = pyhangeul.open(fixture("table", fmt))
    first, last = d.paragraphs[0], d.paragraphs[2]
    t = d.tables[0]
    corner = t.cells[-1]
    _agrees(d)
    assert d.anchor_of(last) == "s0/p2"
    first.insert_paragraph_after("넣은 문단")
    assert d.anchor_of(last) == "s0/p3" and d.anchor_of(t) == "s0/p2/t0"
    assert d.resolve("s0/p1").text == "넣은 문단"
    _agrees(d)
    t.insert_rows(0)
    assert d.anchor_of(d.tables[0].cells[-1]) == "s0/p2/t0/r3c3"
    _agrees(d)
    t.delete_rows(0)
    _agrees(d)
    d.paragraphs[1].delete()
    assert d.anchor_of(last) == "s0/p2"
    _agrees(d)
    first.text = "고친 문단"
    assert d.anchor_of(first) == "s0/p0" and d.resolve("s0/p0").text == "고친 문단"
    gone = d.paragraphs[2]
    gone.delete()
    with pytest.raises(KeyError):
        d.anchor_of(gone)
    with pytest.raises(KeyError):
        d.resolve("s0/p2")
    d.add_paragraph("끝에 더한 문단")
    assert d.resolve("s0/p2").text == "끝에 더한 문단"
    _agrees(d)
    d.add_header("머리말")
    assert d.anchor_of(d.headers[-1]) == f"h{len(d.headers) - 1}"
    _agrees(d)
    assert corner.text == d.resolve("s0/p1/t0/r2c3").text


@pytest.mark.parametrize("fmt", FORMATS)
def test_note_anchors_follow_edits(fmt):
    d = pyhangeul.open(fixture("notes", fmt))
    found = _agrees(d)
    notes = [obj for a, obj in found if a[0] in "ne" and "/" not in a]
    d.paragraphs[0].insert_paragraph_after("새 문단")
    _agrees(d)
    assert [d.anchor_of(n) for n in notes] == [a for a, _ in found if a[0] in "ne" and "/" not in a]


@pytest.mark.corpus
@pytest.mark.parametrize("path", params(hwp_files()))
def test_hwp5_cell_position_is_the_list_header_one(path):
    # Hwp5Cell.row / col read the payload directly (anchors look cells up by them, #94)
    for t in _open(path).iter_tables():
        for c in t.cells:
            assert (c.row, c.col) == (c.props.row, c.props.col)
