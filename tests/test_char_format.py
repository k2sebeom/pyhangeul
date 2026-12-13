"""Extended character format (#16): spacing, ratio, per-script fonts, shade, offset, marks."""

import pytest

import pyhangeul
from pyhangeul.model import CharFormat, Emphasis, Fonts

from .independent import independent_open
from .oracles import java_available, java_read_results

FORMATS = ["hwp", "hwpx"]
NEW = dict(
    spacing=-5,
    ratio=95,
    relative_size=90,
    offset=-10,
    shade_color="#FFFF00",
    emphasis=Emphasis.DOT_ABOVE,
)


def _run(d):
    return next(r for r in d.paragraphs[-1].runs if r.text)


@pytest.mark.parametrize("fmt", FORMATS)
def test_new_fields_round_trip(fmt):
    d = pyhangeul.new(fmt)
    d.add_paragraph("양자내성암호", **NEW)
    data = d.to_bytes()
    independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    f = _run(d).char_format
    assert {k: getattr(f, k) for k in NEW} == NEW


def test_defaults_match_across_formats():
    a, b = (pyhangeul.new(f).paragraphs[0] for f in FORMATS)
    fa = a.runs[0].char_format if a.runs else None
    fb = b.runs[0].char_format if b.runs else None
    assert fa == fb
    assert (fa.spacing, fa.ratio, fa.relative_size, fa.offset) == (0, 100, 100, 0)
    assert fa.shade_color is None and fa.emphasis is Emphasis.NONE


@pytest.mark.parametrize("fmt", FORMATS)
def test_per_script_fonts(fmt):
    d = pyhangeul.new(fmt)
    d.add_paragraph("한글 Latin", fonts=Fonts(hangul="함초롬바탕", latin="Times New Roman"))
    d = pyhangeul.open(d.to_bytes())
    f = _run(d).char_format
    assert (f.font, f.fonts.latin) == ("함초롬바탕", "Times New Roman")
    assert f.fonts.hangul == "함초롬바탕"
    r = _run(d)
    r.fonts = {"latin": "Arial"}
    assert (r.font, r.fonts.latin) == ("함초롬바탕", "Arial")
    r.font = "돋움"  # one face for every script, as before
    assert set(vars(r.fonts).values()) == {"돋움"}


@pytest.mark.parametrize("fmt", FORMATS)
def test_setters_ranges_and_coercion(fmt):
    d = pyhangeul.new(fmt)
    r = d.add_paragraph("가").runs[-1]
    r.spacing = -50
    r.ratio = 200
    r.emphasis = "dot"
    r.shade_color = "ff0"
    assert (r.spacing, r.ratio) == (-50, 200)
    assert (r.emphasis, r.shade_color) == (Emphasis.DOT_ABOVE, "#FFFF00")
    r.shade_color = None
    r.emphasis = None
    assert (r.shade_color, r.emphasis) == (None, Emphasis.NONE)
    for key, bad in (("spacing", -51), ("ratio", 49), ("relative_size", 251), ("offset", 101)):
        with pytest.raises(ValueError):
            r.set_format(**{key: bad})
    with pytest.raises(ValueError):
        r.emphasis = "sparkles"
    with pytest.raises(ValueError):
        r.fonts = {"klingon": "x"}


@pytest.mark.parametrize("fmt", FORMATS)
def test_every_mark_round_trips(fmt):
    d = pyhangeul.new(fmt)
    for e in Emphasis:
        d.add_paragraph(e.name, emphasis=e)
    d = pyhangeul.open(d.to_bytes())
    assert [_first(p).char_format.emphasis for p in d.paragraphs[1:]] == list(Emphasis)


def _first(p):
    return next(r for r in p.runs if r.text)


def test_both_formats_agree():
    out = []
    for fmt in FORMATS:
        d = pyhangeul.new(fmt)
        p = d.add_paragraph("기본 ")
        p.add_run("좁게", spacing=-8, ratio=90)
        p.add_run("형광", shade_color="#00FF00", bold=True)
        p.add_run("위", offset=30, relative_size=70)
        d = pyhangeul.open(d.to_bytes())
        out.append([(r.text, r.char_format) for r in d.paragraphs[-1].runs if r.text])
    assert out[0] == out[1]


def test_hwpx_writes_every_script_slot():
    d = pyhangeul.new("hwpx")
    r = d.add_paragraph("가", spacing=-3).runs[-1]
    cp = d.header._char_pr(r.char_pr_id)
    sp = cp.find("{*}spacing")
    langs = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")
    assert {sp.get(k) for k in langs} == {"-3"}
    assert cp.get("shadeColor") == "none"


def test_char_format_is_still_comparable():
    assert CharFormat(spacing=-2) == CharFormat(spacing=-2)
    assert CharFormat(spacing=-2) != CharFormat()


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_char_formats(tmp_path):
    paths = []
    for fmt in FORMATS:
        d = pyhangeul.new(fmt)
        d.paragraphs[0].text = "첫"
        d.paragraphs[0].runs[0].set_format(**NEW)
        d.add_paragraph("둘", fonts=Fonts(hangul="함초롬돋움", latin="Arial"), emphasis="DOT_BELOW")
        path = tmp_path / f"chars.{fmt}"
        d.save(path)
        paths.append(path)
    res = java_read_results(paths)
    for path in paths:
        r = res[str(path)]
        assert r.ok, r.text
        first, second = r.chars[0], r.chars[1]
        assert first[:6] == (-5, 95, 90, -10, "#FFFF00", "DOT_ABOVE")
        assert (second.mark, second.hangul, second.latin) == ("DOT_BELOW", "함초롬돋움", "Arial")
