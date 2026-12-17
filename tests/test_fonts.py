"""Fonts (#51): finding a face's file, measuring characters, substituting missing faces, and
using measured widths for line breaks, text box heights and HTML ``@font-face`` rules.
The fonts are written by the test (``fontfile.make_font``), so this runs anywhere."""

import base64
import itertools
import json
import re

import pytest

import pyhangeul
from pyhangeul import Fonts
from pyhangeul._linebreak import Metrics, Unit, soft_breaks
from pyhangeul.fonts import Face, FontSet, script_slot, use_fonts
from pyhangeul.render import to_html
from pyhangeul.shapes import text_lines
from pyhangeul.units import mm

from .fontfile import make_font
from .test_linebreak import LONG, _segs

WIDE = {"가": 2000, "나": 2000, " ": 500, "a": 300}  # Hangul 2 em: twice the usual


@pytest.fixture
def fonts(tmp_path):
    (tmp_path / "wide.ttf").write_bytes(make_font("넓은글꼴", WIDE))
    (tmp_path / "wide-bold.ttf").write_bytes(make_font("넓은글꼴", WIDE, bold=True))
    (tmp_path / "narrow.ttf").write_bytes(make_font("Narrow", {"가": 500, "a": 250}))
    (tmp_path / "junk.ttf").write_bytes(b"not a font")
    return FontSet([tmp_path], system=False, substitutes={"휴먼명조": ["없는글꼴", "Narrow"]})


@pytest.fixture
def measuring(fonts):
    before = use_fonts(fonts)
    yield fonts
    use_fonts(before)


def test_face_reads_names_weight_and_widths(tmp_path):
    path = tmp_path / "f.ttf"
    path.write_bytes(make_font("시험글꼴", {"가": 900, "a": 450}, bold=True, units_per_em=2048))
    (face,) = Face.read(path)
    assert face.families == ("시험글꼴",) and face.full_name == "시험글꼴 Bold"
    assert face.bold and face.weight == 700 and not face.italic
    assert face.units_per_em == 2048
    assert face.has("가") and not face.has("나")
    assert face.advance("가") == 900 and face.advance("a") == 450
    assert face.advance("나") == 500  # the missing glyph's width


def test_font_set_finds_by_name_and_substitutes(fonts):
    assert sorted(fonts.families()) == ["Narrow", "넓은글꼴"]  # the broken file is skipped
    assert fonts.find("넓은글꼴").path.name == "wide.ttf"
    assert fonts.find("넓은글꼴", bold=True).path.name == "wide-bold.ttf"
    assert fonts.find("narrow").path.name == "narrow.ttf"  # names match case-insensitively
    assert fonts.resolve("휴먼명조").path.name == "narrow.ttf"
    assert fonts.substituted["휴먼명조"] == "Narrow"
    assert fonts.find("없는글꼴") is None


def test_script_slots():
    assert [script_slot(c) for c in "가a漢あ※"] == [
        "hangul", "latin", "hanja", "japanese", "symbol",
    ]  # fmt: skip


def test_widths_are_guessed_unless_fonts_are_in_use(fonts):
    m = Metrics(1000, fonts=Fonts(hangul="넓은글꼴", latin="Narrow"))
    guessed = m.width("가")
    before = use_fonts(fonts)
    try:
        assert m.width("가") == 2000  # 2 em of 10 pt
        assert m.width("a") == 250  # the Latin slot's face
        assert m.width("漢") == Metrics(1000).width("漢")  # no slot face has it: guessed
        assert Metrics(1000, 50, 10, Fonts(hangul="넓은글꼴")).width("가") == 1100
    finally:
        use_fonts(before)
    assert m.width("가") == guessed


def test_measured_widths_break_lines(measuring):
    m = Metrics(1000, fonts=Fonts(hangul="넓은글꼴"))
    text = "가나 가나 가나"
    starts = [0, *soft_breaks([Unit(i, c, m) for i, c in enumerate(text)], 8000), len(text)]
    assert [text[a:b] for a, b in itertools.pairwise(starts)] == ["가나 ", "가나 ", "가나"]


def test_hwp5_line_cache_uses_the_fonts(measuring):
    def cached(text):
        d = pyhangeul.new("hwp")
        d.add_paragraph("").add_run(text, font="넓은글꼴")
        return _segs(d.paragraphs[-1])

    text = "가나 " * 40
    with_fonts = len(cached(text))
    use_fonts(None)
    guessed = len(cached(text))
    assert with_fonts > guessed


def test_text_box_height_uses_the_fonts(measuring):
    fonts = Fonts(hangul="넓은글꼴")
    assert text_lines("가" * 10, 1000, 10_000, fonts) == 2
    use_fonts(None)
    assert text_lines("가" * 10, 1000, 10_000, fonts) == 1


def test_html_font_faces(fonts):
    d = pyhangeul.new("hwpx")
    p = d.add_paragraph("")
    p.add_run("가a", font="휴먼명조")
    p.add_run("나", font="넓은글꼴", bold=True)
    plain = to_html(d)
    assert "@font-face" not in plain and "'휴먼명조'" in plain
    wide = dict.fromkeys(("hangul", "hanja", "japanese", "other", "symbol", "user"), "넓은글꼴")
    p.add_run("다b", fonts=Fonts(**wide, latin="Narrow"))
    page = to_html(d, fonts=fonts)
    rules = re.findall(r"@font-face\{([^}]*)\}", page)
    assert len(rules) == 4  # one family per char format, one rule per face in it
    f0, f1, f2a, f2b = rules
    assert "narrow.ttf" in f0 and "unicode-range" not in f0  # every slot the same face
    assert "wide-bold.ttf" in f1 and "font-weight:bold" in f1
    assert "wide.ttf" in f2a and "unicode-range" not in f2a  # the other slots: first
    assert "narrow.ttf" in f2b and f2b.endswith("unicode-range:U+0000-024F, U+1E00-1EFF")
    assert "font-family:'pyhangeul-f1','휴먼명조',serif" in page
    assert "font-family:'함초롬바탕',serif" in page  # no face for it: no family of ours
    assert "@page { size: 595.28pt 841.88pt; margin: 0; }" in page  # A4, for printing
    embedded = to_html(d, fonts=fonts, embed_fonts=True)
    assert "@font-face" not in embedded and "file:" not in embedded  # faces by script


def test_html_embeds_each_font_file_once(fonts, tmp_path):
    """Substituted names, bold drawn with the regular file and a file in several families
    all share one copy of it (#99: a page held a 30 MB font four times)."""
    d = pyhangeul.new("hwpx")
    p = d.add_paragraph("")
    p.add_run("가a", font="휴먼명조")  # → Narrow
    p.add_run("가a", font="Narrow")
    p.add_run("가a", font="휴먼명조", bold=True)  # no bold Narrow: the regular file
    p.add_run("나", font="넓은글꼴", bold=True)
    wide = dict.fromkeys(("hangul", "hanja", "japanese", "other", "symbol", "user"), "넓은글꼴")
    p.add_run("다b", fonts=Fonts(**wide, latin="Narrow"))
    page = to_html(d, fonts=fonts, embed_fonts=True)
    script = re.search(r"<script>\(function\(\)\{var files=\[(.*?)\],faces=(.*?),data=", page)
    files = script[1].split(",")
    assert sorted(len(f) for f in files) == sorted(
        len(base64.b64encode((tmp_path / n).read_bytes())) + 2
        for n in ("narrow.ttf", "wide.ttf", "wide-bold.ttf")
    )
    faces = json.loads(script[2])
    # the faces of the @font-face rules without embedding, Narrow's file four times
    assert len(re.findall(r"@font-face\{", to_html(d, fonts=fonts))) == len(faces) == 6
    assert [f[1] for f in faces] == [0, 0, 0, 1, 2, 0]
    assert faces[2] == ["pyhangeul-f3", 0, {"weight": "bold"}]  # not drawn bolder
    assert faces[5] == ["pyhangeul-f5", 0, {"unicodeRange": "U+0000-024F, U+1E00-1EFF"}]
    assert len(page) < sum(len(f) for f in files) + len(to_html(d, fonts=fonts))


def test_saves_do_not_depend_on_installed_fonts_by_default():
    assert pyhangeul.use_fonts(None) is None  # measuring is opt-in
    d = pyhangeul.new("hwp")
    d.add_textbox("상자 안의 글", width=mm(50))
    d.add_paragraph(LONG)
    assert d.to_bytes() == d.to_bytes()
