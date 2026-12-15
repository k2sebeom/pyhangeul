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
