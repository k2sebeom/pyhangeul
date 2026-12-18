"""Extended character format (#16): spacing, ratio, per-script fonts, shade, offset, marks."""

import pytest

import pyhangeul
from pyhangeul.model import CharFormat, Emphasis, Fonts, Underline

from .fixtures import fixture, pairs
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open
from .parts import replace_in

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


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_reads_char_formats(fmt, tmp_path):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "첫"
    d.paragraphs[0].runs[0].set_format(**NEW)
    d.add_paragraph("둘", fonts=Fonts(hangul="함초롬돋움", latin="Arial"), emphasis="DOT_BELOW")
    path = tmp_path / f"chars.{fmt}"
    d.save(path)
    got = assert_hancom_keeps(path, tmp_path)
    for doc in (got.hwp, got.hwpx):
        first, second = (p.runs[0].char_format for p in doc.paragraphs[:2])
        assert (first.spacing, first.ratio, first.relative_size, first.offset) == (-5, 95, 90, -10)
        assert (first.shade_color, first.emphasis) == ("#FFFF00", Emphasis.DOT_ABOVE)
        assert second.emphasis == Emphasis.DOT_BELOW
        assert (second.fonts.hangul, second.fonts.latin) == ("함초롬돋움", "Arial")


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_add_run_starts_from_the_paragraph_break_shape(fmt, tmp_path):
    """#28: a run added after a bold start is not bold, in both formats; the paragraph
    break keeps the base shape (HWPX: a trailing empty run, as Hancom writes it)."""
    from pyhangeul.units import pt

    d = pyhangeul.new(fmt)
    d.add_paragraph("이전 문단은 굵게", bold=True)
    p = d.add_paragraph("기관명", bold=True)
    p.add_run("(설명)는 ")
    p.add_run("크게", size=pt(16))
    p.add_run(" 빨강", color="#FF0000")
    p.add_run(" 끝")
    plain = d.add_paragraph("새 문단")  # starts from the style, not the bold paragraph before
    expect = [
        ("기관명", True, 1000, "#000000"),
        ("(설명)는 ", False, 1000, "#000000"),
        ("크게", False, 1600, "#000000"),
        (" 빨강", False, 1000, "#FF0000"),
        (" 끝", False, 1000, "#000000"),
    ]

    def view(par):
        return [
            (r.text, r.char_format.bold, r.char_format.size, r.char_format.color) for r in par.runs
        ]

    assert view(p) == expect
    assert [r.char_format.bold for r in plain.runs] == [False]
    path = tmp_path / f"runs.{fmt}"
    d.save(path)
    again = pyhangeul.open(path)
    assert view(again.paragraphs[-2]) == expect
    if fmt == "hwpx":
        last = again.paragraphs[-2].element.findall("{*}run")[-1]
        assert len(last) == 0  # the break run
        again.paragraphs[-2].text = "글 전체를 바꿔도"
        assert again.validate() == []


def test_add_run_follows_hancom_files_alike_in_both_formats():
    compared = 0
    for _, hwp, hwpx in pairs():
        a, b = pyhangeul.open(hwp), pyhangeul.open(hwpx)
        if len(a.paragraphs) != len(b.paragraphs):
            continue
        for x, y in zip(a.paragraphs, b.paragraphs, strict=True):
            if x.text.strip():
                assert x.add_run("추가").char_format == y.add_run("추가").char_format, hwp.stem
                compared += 1
    assert compared >= 20


def test_hwp5_3d_strike_shape_is_no_strikeout():
    """Hancom keeps strikeout bits 18-20 set with the 3D line shape (15) on char shapes
    that show no strikeout (#45): that reads as no strike; turning strike on makes the line
    solid, so it is drawn."""
    d = pyhangeul.new("hwp")
    d.add_paragraph("자리 표시")
    run = _run(d)
    cs = d.docinfo.char_shapes[run.char_shape_id]
    cs.set_field(18, 20, 1)
    cs.set_field(26, 29, 15)
    assert not run.char_format.strike
    run.strike = True
    back = pyhangeul.open(d.to_bytes())
    run = _run(back)
    assert run.char_format.strike
    assert back.docinfo.char_shapes[run.char_shape_id].field(26, 29) == 0


def test_hwpx_3d_strike_shape_is_no_strikeout():
    """HWPX: Hancom writes <hh:strikeout shape="3D"> on char shapes with no strikeout."""
    d = pyhangeul.new("hwpx")
    d.add_paragraph("자리 표시")
    data = replace_in(
        d.to_bytes(),
        "Contents/header.xml",
        b'<hh:strikeout shape="NONE"',
        b'<hh:strikeout shape="3D"',
    )
    back = pyhangeul.open(data)
    run = _run(back)
    assert not run.char_format.strike
    run.strike = True
    assert _run(pyhangeul.open(back.to_bytes())).char_format.strike


def test_hwp5_new_face_is_a_truetype_face():
    """Hancom ignores a FACE_NAME without a font type and draws 함초롬바탕 (#58)."""
    from pyhangeul.hwp5.tags import Tag

    d = pyhangeul.new("hwp")
    d.add_paragraph("").add_run("나눔", font="나눔명조")
    d = pyhangeul.open(d.to_bytes())
    faces = [f for fs in d.docinfo.face_names.values() for f in fs if f.name == "나눔명조"]
    assert len(faces) == 7 and all(f.attr & 0x03 == 1 for f in faces)
    rec = next(
        r for root in d.docinfo.roots for r in root.walk()
        if r.tag == Tag.FACE_NAME and r.payload[3:15].decode("utf-16-le") == "나눔명조"
    )  # fmt: skip
    rec.payload = bytes([0]) + rec.payload[1:]
    d.docinfo.face_names = type(d.docinfo)(d.docinfo.roots).face_names
    assert any("has no font type" in p for p in d.validate())


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_underline_takes_any_case(fmt):
    """Like the other options, underline takes its name in lower case (#68)."""
    from pyhangeul.model import Underline

    d = pyhangeul.new(fmt)
    p = d.add_paragraph("")
    for name, want in (
        ("bottom", Underline.BOTTOM),
        ("Center", Underline.CENTER),
        ("TOP", Underline.TOP),
    ):
        assert p.add_run("x", underline=name).char_format.underline is want
    with pytest.raises(ValueError, match="underline must be"):
        p.add_run("x", underline="wavy")


def test_save_refuses_the_other_formats_extension(tmp_path):
    """save writes the document's own format: an HWP 5 file named .hwpx (or a ZIP named
    .hwp) would not open; save_as converts (#68)."""
    with pytest.raises(ValueError, match="save_as"):
        pyhangeul.new("hwp").save(tmp_path / "x.hwpx")
    with pytest.raises(ValueError, match="not supported"):
        pyhangeul.new("hwpx").save(tmp_path / "x.HWP")
    assert not (tmp_path / "x.hwpx").exists()


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("name", ["x.txt", "x.pdf", "x.docx", "x.tmp", "x"])
def test_save_refuses_names_of_no_hangul_format(tmp_path, fmt, name):
    """save, save_as and convert share one rule: only the format's own extension, any
    case, str or Path; other names would leave a file that claims another format (#95)."""
    d = pyhangeul.new(fmt)
    own = ".hwp" if fmt == "hwp" else ".hwpx"
    for save in (d.save, d.save_as):
        with pytest.raises(ValueError, match=f"use a {own}"):
            save(tmp_path / name)
        with pytest.raises(ValueError, match=f"use a {own}"):
            save(str(tmp_path / name))
    assert not (tmp_path / name).exists()
    d.save(tmp_path / f"upper{own.upper()}")
    d.save(str(tmp_path / f"str{own}"))
    for p in (tmp_path / f"upper{own.upper()}", tmp_path / f"str{own}"):
        assert pyhangeul.open(p).format == d.format


@pytest.mark.parametrize("fmt", FORMATS)
def test_strikeout_and_centre_underline_as_hancom_writes_them(fmt):
    """Hancom writes HWP underline kind 2 with every strikeout; alone it is a centre underline
    (tests/fixtures/hancom/runs, both formats read alike) (#75)."""
    d = pyhangeul.open(fixture("runs", fmt))
    runs = {r.text.strip(): r.char_format for r in d.paragraphs[0].runs if r.text.strip()}
    assert (runs["취소선"].strike, runs["취소선"].underline) == (True, Underline.NONE)
    assert (runs["가운데 밑줄"].strike, runs["가운데 밑줄"].underline) == (False, Underline.CENTER)
    assert runs["밑줄"].underline == Underline.BOTTOM


def test_hwp5_strikeout_is_written_as_hancom_writes_it():
    hancom = pyhangeul.open(fixture("runs", "hwp"))
    attr = {
        r.text.strip(): hancom.docinfo.char_shapes[r.char_shape_id].attr
        for r in hancom.paragraphs[0].runs
    }
    d = pyhangeul.new("hwp")
    d.paragraphs[0].add_run("취소선", strike=True)

    def last():
        r = d.paragraphs[0].runs[-1]
        return r, d.docinfo.char_shapes[r.char_shape_id].attr

    assert last()[1] == attr["취소선"]  # 0x40008
    last()[0].strike = False
    assert last()[1] == attr["보통"]
    last()[0].underline = "center"
    assert last()[1] == attr["가운데 밑줄"]
