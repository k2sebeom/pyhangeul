"""Markdown and HTML views (#35): the same for both formats, kept through HWP 5 → HWPX
conversion, and no exception on any corpus file."""

import base64
import struct
import zlib

import lxml.html
import pytest

import pyhangeul
from pyhangeul.render import to_html, to_markdown
from pyhangeul.units import mm, pt

from .corpus import hwp_files, hwpx_files, params
from .fixtures import fixture, pairs
from .parts import replace_in

FORMATS = ("hwp", "hwpx")


def png(w: int = 4, h: int = 2) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    rows = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )  # fmt: skip


def sample(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "제목 문단"
    d.paragraphs[0].style = "개요 1"
    p = d.add_paragraph("보통 ", style="바탕글")
    p.add_run("굵게", bold=True)
    p.add_run(" 그리고 ")
    p.add_run("기울임", italic=True)
    d.add_paragraph("* 별표로 시작하는 글과 <꺾쇠>")
    d.add_paragraph("첫 항목", bullet="-")
    d.add_paragraph("둘째 항목", bullet="-")
    d.add_paragraph("번호 하나", numbering=0)
    d.add_paragraph("번호 둘")
    t = d.add_table(2, 2)
    t.cell(0, 0).text = "가"
    t.cell(0, 1).text = "나|다"
    t.cell(1, 0).text = "라"
    m = d.add_table(2, 2)
    m.cell(0, 0).text = "병합"
    m.merge(0, 0, 1, 0)
    d.add_picture(png())
    d.add_textbox("글상자 글", width=mm(50))
    d.add_paragraph("둘째 쪽", page_break=True)
    d.add_header("머리말 글")
    d.add_footer("꼬리말 글")
    return d


@pytest.mark.parametrize("fmt", FORMATS)
def test_markdown(fmt):
    md = sample(fmt).to_markdown()
    assert md.startswith("# 1. 제목 문단\n")  # the outline number Hancom shows
    assert "보통 **굵게** 그리고 *기울임*" in md
    assert "- 첫 항목\n\n- 둘째 항목" in md
    assert "1. 번호 하나\n\n2. 번호 둘" in md
    assert r"\* 별표로 시작하는 글과 \<꺾쇠\>" in md
    assert "| 가 | 나\\|다 |\n|---|---|\n| 라 |  |" in md
    assert '<td rowspan="2">병합</td>' in md
    assert "![그림 1]()" in md
    assert "> 글상자 글" in md
    assert "머리말" not in md and "꼬리말" not in md
    assert md.rstrip().endswith("둘째 쪽")


def test_both_formats_render_the_same():
    assert sample("hwp").to_markdown() == sample("hwpx").to_markdown()


def test_markdown_images(tmp_path):
    d = sample("hwpx")
    data = base64.b64encode(png()).decode()
    assert f"![그림 1](data:image/png;base64,{data})" in to_markdown(d, images="inline")
    md = to_markdown(d, images=tmp_path / "img")
    assert f"![그림 1]({(tmp_path / 'img' / 'image1.png').as_posix()})" in md
    assert (tmp_path / "img" / "image1.png").read_bytes() == png()


@pytest.mark.parametrize("fmt", FORMATS)
def test_html(fmt):
    d = sample(fmt)
    out = to_html(d, title="확인")
    tree = lxml.html.fromstring(out)
    pages = tree.find_class("page")
    assert len(pages) == 2  # the hard page break starts a new sheet
    assert "width:595.28pt" in pages[0].get("style")  # A4
    assert pages[0].find_class("hf")[0].text_content() == "머리말 글"
    assert tree.xpath("//td[@rowspan='2']")[0].text_content() == "병합"
    (pic,) = tree.xpath("//span[@role='img']")
    css = tree.xpath("//style")[0].text
    assert f".{pic.get('class').split()[1]}{{background:url(data:image/png;base64," in css
    assert tree.xpath("//span[contains(@style,'font-weight:bold')]")[0].text == "굵게"
    assert tree.xpath("//title")[0].text == "확인"
    assert "글상자 글" in out
    assert d.to_html() == to_html(d)


def test_html_embeds_an_image_once():
    d = pyhangeul.new("hwpx")
    for _ in range(3):
        d.add_picture(png())
    out = d.to_html()
    assert out.count("data:image/png") == 1 and out.count('role="img"') == 3


def test_html_formats():
    d = pyhangeul.new("hwpx")
    d.add_paragraph("가운데", align="center", indent=-pt(10), left=pt(20), space_before=pt(5))
    d.add_paragraph("작은 빨간 글", size=pt(8), color="#FF0000", underline=True)
    style = lxml.html.fromstring(d.to_html()).find_class("p")
    centered, small = style[1], style[2]
    css = centered.get("style")
    assert "text-align:center" in css and "margin-left:30pt" in css and "text-indent:-10pt" in css
    assert "margin-top:5pt" in css
    span = small.xpath(".//span")[0].get("style")
    assert "font-size:8pt" in span and "color:#FF0000" in span and "underline" in span


def _files():
    return hwp_files() + hwpx_files()


@pytest.mark.parametrize("path", params(_files()))
def test_corpus_renders(path):
    try:
        d = pyhangeul.open(path)
        md = d.to_markdown()
    except pyhangeul.UnsupportedFileError:
        pytest.skip("unsupported")
    assert isinstance(md, str)
    lxml.html.fromstring(d.to_html())


@pytest.mark.parametrize("path", params(hwp_files()))
def test_conversion_keeps_the_markdown(path):
    try:
        d = pyhangeul.open(path)
        md = d.to_markdown()
        converted = pyhangeul.open(d.to_hwpx().to_bytes())
    except pyhangeul.UnsupportedFileError:
        pytest.skip("unsupported")
    assert converted.to_markdown() == md


# -- captions and notes (#46) -----------------------------------------------------------------

_FOOTNOTE = (
    '<hp:ctrl><hp:footNote number="1" suffixChar="41" instId="7"><hp:subList id="" '
    'textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="TOP" linkListIDRef="0" '
    'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">'
    '<hp:p id="0" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
    '<hp:run charPrIDRef="0"><hp:t> 각주 글</hp:t></hp:run></hp:p></hp:subList></hp:footNote>'
    "</hp:ctrl>"
)


def _with_footnote():
    """A footnote reference between "앞" and "뒤", the way Hancom writes it."""
    d = pyhangeul.new("hwpx")
    d.add_paragraph("앞뒤")
    data = replace_in(
        d.to_bytes(), "Contents/section0.xml", b"<hp:t>\xec\x95\x9e\xeb\x92\xa4</hp:t>",
        f"<hp:t>앞</hp:t>{_FOOTNOTE}<hp:t>뒤</hp:t>".encode(),
    )  # fmt: skip
    return pyhangeul.open(data)


def test_footnote_reference_sits_in_the_text():
    d = _with_footnote()
    p = d.paragraphs[-1]
    (note,) = p.notes
    assert (note.kind, note.number, note.offset, note.text) == ("footnote", 1, 1, " 각주 글")
    assert p.text == "앞뒤"
    md = d.to_markdown()
    assert "앞[^1]뒤" in md and md.rstrip().endswith("[^1]: 각주 글")
    tree = lxml.html.fromstring(d.to_html())
    assert tree.xpath("//sup[@class='ref']")[0].text == "1)"
    assert "각주 글" in tree.find_class("notes")[0].text_content()


def test_notes_and_captions_read_alike_in_both_formats():
    def view(d):
        notes = [(n.kind, n.number, n.offset, n.text) for p in d.iter_paragraphs() for n in p.notes]
        caps = [(t.caption.side, t.caption.text) for t in d.iter_tables() if t.caption]
        return notes, caps

    seen = 0
    for name, hwp, hwpx in pairs():
        a, b = view(pyhangeul.open(hwp)), view(pyhangeul.open(hwpx))
        assert a == b, name
        seen += bool(a[0] or a[1])
    assert seen >= 2  # notes, captions


@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_notes_and_captions_render(fmt):
    md = pyhangeul.open(fixture("notes", fmt)).to_markdown()
    assert "문단[^1][^e1]" in md and "[^1]: 각주 하나" in md and "[^e1]: 미주 하나" in md
    d = pyhangeul.open(fixture("captions", fmt))
    md = d.to_markdown()
    assert md.index("| 칸 글 |") < md.index("표 캡션")  # a bottom caption follows its table
    assert "표 캡션" in lxml.html.fromstring(d.to_html()).xpath("//caption")[0].text_content()


@pytest.mark.parametrize("fmt", FORMATS)
def test_table_in_a_caption_without_text_is_drawn(fmt):
    """A caption holding only a table (a legend) is drawn with it (#83)."""
    d = pyhangeul.open(fixture("caption_table", fmt))
    outer = d.tables[0]
    assert not outer.caption.text.strip()
    assert [t.cols for p in outer.caption.paragraphs for t in p.tables] == [2]
    page = lxml.html.fromstring(d.to_html())
    caption = page.xpath("//table[@class='t']/caption")[0]
    assert [td.text_content() for td in caption.xpath(".//td")] == ["범례 가", "범례 나"]
    md = d.to_markdown()
    assert md.index("| 가 | 나 |") < md.index("| 범례 가 | 범례 나 |")  # below its table


@pytest.mark.parametrize("fmt", FORMATS)
def test_objects_in_merged_table_cells_are_kept(fmt):
    """A merged table is HTML in Markdown; text boxes and pictures in its cells stay (#46)."""
    d = pyhangeul.new(fmt)
    t = d.add_table(2, 2)
    t.merge(0, 0, 1, 0)
    t.cell(0, 1).paragraphs[0].add_textbox("상자 안 글", width=mm(30))
    t.cell(1, 1).paragraphs[0].add_picture(png())
    md = d.to_markdown()
    table = md[md.index("<table>") : md.index("</table>")]
    assert "상자 안 글" in table and '<img alt="그림 1" src="">' in table  # #65


_EQUATION = (
    '<hp:equation id="1700000001" zOrder="0" numberingType="EQUATION" textWrap="TOP_AND_BOTTOM"'
    ' textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" version="Equation Version 60"'
    ' baseLine="85" textColor="#000000" baseUnit="1100" lineMode="CHAR" font="HYhwpEQ">'
    '<hp:sz width="2400" widthRelTo="ABSOLUTE" height="1500" heightRelTo="ABSOLUTE" protect="0"/>'
    '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0"'
    ' holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT"'
    ' vertOffset="0" horzOffset="0"/><hp:outMargin left="56" right="56" top="0" bottom="0"/>'
    "<hp:script>{a`b} over c</hp:script></hp:equation>"
)


def test_inline_equation_sits_in_the_text():
    d = pyhangeul.new("hwpx")
    d.add_paragraph("앞뒤")
    data = replace_in(
        d.to_bytes(), "Contents/section0.xml", b"<hp:t>\xec\x95\x9e\xeb\x92\xa4</hp:t>",
        f"<hp:t>앞</hp:t>{_EQUATION}<hp:t>뒤</hp:t>".encode(),
    )  # fmt: skip
    d = pyhangeul.open(data)
    assert d.validate() == []
    (eq,) = d.paragraphs[-1].objects
    assert (eq.script, eq.offset, eq.base_size, eq.width, eq.height) == (
        "{a`b} over c", 1, 1100, 2400, 1500,
    )  # fmt: skip
    assert eq.placement.treat_as_char and eq.caption is None
    assert "앞``{a`b} over c``뒤" in d.to_markdown()
    tree = lxml.html.fromstring(d.to_html())
    (box,) = tree.find_class("eq")
    assert box.text == "{a`b} over c" and "width:24pt" in box.get("style")


def test_many_inline_equations_keep_their_places():
    """Offsets were keyed by the id of lxml proxies that were freed and reused (#60)."""
    d = pyhangeul.new("hwpx")
    d.add_paragraph("XQ")
    eq = lambda s: _EQUATION.replace("{a`b} over c", s)  # noqa: E731
    body = "<hp:t>A </hp:t>" + "".join(
        eq(s) + f"<hp:t>{t}</hp:t>"
        for s, t in zip("hmxt", (" : 상태 ", ", 연령 ", ", 연도 ", "의 비율"), strict=True)
    )
    d = pyhangeul.open(
        replace_in(d.to_bytes(), "Contents/section0.xml", b"<hp:t>XQ</hp:t>", body.encode())
    )
    assert [(o.script, o.offset) for o in d.paragraphs[-1].objects] == [
        ("h", 2), ("m", 8), ("x", 13), ("t", 18),
    ]  # fmt: skip
    assert "A `h` : 상태 `m`, 연령 `x`, 연도 `t`의 비율" in d.to_markdown()


def test_hancom_equation_with_its_caption():
    path = fixture("captions", "hwp")
    for d in (pyhangeul.open(path), pyhangeul.open(pyhangeul.convert(path).data)):
        (eq,) = [o for p in d.paragraphs for o in p.objects if hasattr(o, "script")]
        assert eq.script == "(a+b) ^{2} =a ^{2} +2ab+b ^{2}"
        assert (eq.width, eq.height, eq.base_size) == (10105, 1163, 1000)
        assert (eq.caption.side, eq.caption.text) == ("bottom", "수식  A")
        assert d.to_markdown().endswith("`(a+b) ^{2} =a ^{2} +2ab+b ^{2}`\n\n수식  A\n")
        assert (
            "수식  A"
            in lxml.html.fromstring(d.to_html()).find_class("eq")[0].getparent().text_content()
        )


@pytest.mark.parametrize("tag", ["hypen", "hyphen"])
def test_hwpx_hyphen_is_a_soft_hyphen(tag):
    """Hancom writes ``<hp:hypen/>`` (sic) and prints "Word<hypen/>processor" as
    "Wordprocessor"; the schema spells it "hyphen". Both read as U+00AD (#63)."""
    d = pyhangeul.new("hwpx")
    d.add_paragraph("XQ")
    body = f"<hp:t>Word<hp:{tag}/>processor</hp:t>".encode()
    d = pyhangeul.open(replace_in(d.to_bytes(), "Contents/section0.xml", b"<hp:t>XQ</hp:t>", body))
    assert d.paragraphs[-1].text == "Word\u00adprocessor"
    assert "Word\u00adprocessor" in d.to_markdown()


def test_pipe_in_an_equation_keeps_the_gfm_table():
    """GFM splits a row at every unescaped "|", in a code span too (#64)."""
    from .textcheck import rendered

    d = pyhangeul.new("hwpx")
    t = d.add_table(1, 2)
    t.cell(0, 0).text = "XQ"
    t.cell(0, 1).text = "오른쪽 | 글"
    script = _EQUATION.replace("{a`b} over c", "LEFT | x RIGHT | = 1")
    data = replace_in(
        d.to_bytes(), "Contents/section0.xml", b"<hp:t>XQ</hp:t>",
        f"<hp:t>절댓값</hp:t>{script}".encode(),
    )  # fmt: skip
    md = pyhangeul.open(data).to_markdown()
    (row,) = rendered(md).xpath("//table//tr")
    assert [c.text_content() for c in row] == ["절댓값LEFT | x RIGHT | = 1", "오른쪽 | 글"]


def test_html_table_cells_keep_markers_and_notes():
    """A merged-cell table is HTML in Markdown: cell paragraphs keep their list numbers,
    and a note referenced there gets an HTML link and a definition that shows (#65)."""
    from .textcheck import rendered

    d = pyhangeul.new("hwpx")
    t = d.add_table(2, 2)
    t.merge(0, 0, 1, 0)
    t.cell(0, 1).text = "XQ"
    t.cell(1, 1).add_paragraph("셀 번호", numbering=0)
    data = replace_in(
        d.to_bytes(), "Contents/section0.xml", b"<hp:t>XQ</hp:t>",
        f"<hp:t>앞</hp:t>{_FOOTNOTE}<hp:t>뒤</hp:t>".encode(),
    )  # fmt: skip
    md = pyhangeul.open(data).to_markdown()
    tree = rendered(md)
    cells = [c.text_content() for c in tree.xpath("//td")]
    assert "앞1)뒤" in cells and any(c.endswith("1. 셀 번호") for c in cells)
    (ref,) = tree.xpath("//td//a")
    (target,) = tree.xpath(f"//a[@id='{ref.get('href')[1:]}']")
    assert "각주" in target.getparent().text_content()


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_html_page_numbers(fmt):
    """Page numbers as the Hancom viewer prints them (#67): "- 1 -" centred at the bottom
    margin's edge; outside numbers go right on odd pages, left on even ones; formats and
    the section's start page apply."""
    from pyhangeul import PageNumber

    d = pyhangeul.new(fmt)
    d.add_paragraph("첫 쪽")
    d.add_paragraph("둘째 쪽", page_break=True)
    s = d.sections[0]
    s.page_number = PageNumber("bottom-center", "digit", "-")
    nums = lxml.html.fromstring(d.to_html()).find_class("pagenum")
    assert [n.text for n in nums] == ["- 1 -", "- 2 -"]
    assert "text-align:center" in nums[0].get("style")
    assert f"bottom:{s.margins.bottom / 100:g}pt" in nums[0].get("style")
    s.page_number = PageNumber("outside-top", "roman_small", "")
    s.start_page = 4
    nums = lxml.html.fromstring(d.to_html()).find_class("pagenum")
    assert [n.text for n in nums] == ["iv", "v"]
    assert ["text-align:left" in n.get("style") for n in nums] == [True, False]  # 4 even
    assert "top:" in nums[0].get("style")
    s.page_number = None
    assert not lxml.html.fromstring(d.to_html()).find_class("pagenum")


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_page_number_is_read_once_a_section(fmt, monkeypatch):
    """HWP 5 finds the page number by walking the section's paragraphs: read once a page,
    it made big_file.hwp (16 383 pages) take 80 minutes to render (#67)."""
    d = pyhangeul.new(fmt)
    for i in range(5):
        d.add_paragraph(f"{i}쪽", page_break=i > 0)
    cls = type(d.sections[0])
    reads = []
    prop = cls.page_number
    monkeypatch.setattr(cls, "page_number", property(lambda s: reads.append(1) or prop.fget(s)))
    d.to_html()
    assert len(reads) == 1
