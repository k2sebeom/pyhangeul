"""Render test cases (#48): small documents pyhangeul writes, each about one feature, kept to
one or two A4 pages. Hancom's PDF of each (printed once with the Hancom viewer,
``scripts/render-fixtures.py``) is committed next to them; the test compares ``to_html``
printed by Chromium with it.

Only the pinned Nanum fonts are used (나눔명조, 나눔고딕, every script slot), so that the
Hancom print and the HTML use the same font files. No bold: the viewer's PDFs show none.
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Callable

import pyhangeul
from pyhangeul import Align, Border, LineSpacing, PageNumber, Underline
from pyhangeul.units import mm, pt

SERIF, SANS = "나눔명조", "나눔고딕"
FORMATS = ("hwp", "hwpx")

TEXT = (
    "공공기관은 국민이 쉽게 알 수 있도록 정책 정보를 공개하여야 한다. 이 문서는 pyhangeul이 "
    "만든 문서가 한컴오피스에서 어떻게 보이는지 확인하기 위한 시험 문서이며, 2026년 12월 16일에 "
    "작성되었다. 숫자 0123456789와 영문 ABCDEFG abcdefg, 기호 ○□△※·「」(괄호)도 섞어 둔다."
)


def _new(fmt: str):
    """A new A4 document whose every style uses the serif Nanum font."""
    d = pyhangeul.new(fmt)
    for s in d.styles:
        s.font = SERIF
    d.sections[0].page_size = "A4"
    return d


def text(fmt):
    d = _new(fmt)
    d.paragraphs[0].text = "본문 글과 줄 나눔"
    for _ in range(3):
        d.add_paragraph(TEXT)
    d.add_paragraph("짧은 문단")
    d.add_paragraph(TEXT.replace(" ", "")[:60])  # one long word: broken by character
    return d


def paragraphs(fmt):
    d = _new(fmt)
    d.paragraphs[0].text = "문단 모양"
    for align in (Align.LEFT, Align.CENTER, Align.RIGHT, Align.JUSTIFY, Align.DISTRIBUTE):
        d.add_paragraph(TEXT[:90], align=align)
    d.add_paragraph(TEXT, indent=pt(20))
    d.add_paragraph(TEXT, indent=-pt(20), left=pt(20))
    d.add_paragraph(TEXT, left=mm(20), right=mm(20), space_before=pt(12), space_after=pt(12))
    d.add_paragraph(TEXT, line_spacing=200)
    d.add_paragraph(TEXT, line_spacing=LineSpacing.fixed(pt(14)))
    return d


def characters(fmt):
    d = _new(fmt)
    d.paragraphs[0].text = "글자 모양"
    for size in (8, 10, 14, 20):
        d.add_paragraph("").add_run(f"{size}포인트 글자 Size {size}", size=pt(size))
    p = d.add_paragraph("보통 ")
    p.add_run("기울임 ", italic=True)
    p.add_run("밑줄 ", underline=Underline.BOTTOM)
    p.add_run("취소선 ", strike=True)
    p.add_run("빨강 ", color="#FF0000")
    p.add_run("음영", shade_color="#FFFF00")
    p = d.add_paragraph("위 첨자 x")
    p.add_run("2", superscript=True)
    p.add_run(" 아래 첨자 H")
    p.add_run("2", subscript=True)
    p.add_run("O")
    d.add_paragraph("").add_run("자간 넓게 " * 3, spacing=20)
    d.add_paragraph("").add_run("자간 좁게 " * 3, spacing=-10)
    d.add_paragraph("").add_run("고딕 글꼴 Gothic 0123", font=SANS)
    return d


def table(fmt):
    d = _new(fmt)
    d.paragraphs[0].text = "표"
    t = d.add_table(4, 4, col_widths=[mm(25), mm(55), mm(40), mm(28)])
    for r in range(4):
        for c in range(4):
            t.cell(r, c).text = f"{r + 1}행 {c + 1}열"
    t.set_fill("#E7E6E6", rows=[0])
    t.set_borders(outer=Border("solid", mm(0.4)), inner=Border("solid", mm(0.12)))
    t.merge(1, 0, 2, 0)
    t.merge(3, 1, 3, 2)
    t.set_row_height(0, mm(12))
    d.add_paragraph("표 아래 문단")
    t = d.add_table(2, 2)
    t.cell(0, 0).text = "가운데"
    t.cell(0, 0).vertical_align = "center"
    t.set_row_height(0, mm(20))
    t.cell(1, 1).text = TEXT
    return d


def png(w: int, h: int) -> bytes:
    """A w × h PNG: a blue square on white with a red frame (made here, no file)."""
    rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            if x < 3 or y < 3 or x >= w - 3 or y >= h - 3:
                row += b"\xff\x00\x00"
            elif w // 4 < x < 3 * w // 4 and h // 4 < y < 3 * h // 4:
                row += b"\x1f\x4e\x79"
            else:
                row += b"\xff\xff\xff"
        rows.append(b"\x00" + bytes(row))

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")
    )  # fmt: skip


def picture(fmt):
    d = _new(fmt)
    d.paragraphs[0].text = "그림"
    d.add_paragraph("").add_picture(png(120, 80), width=mm(60))
    d.add_paragraph("그림 아래 문단")
    p = d.add_paragraph("글 사이 ")
    p.add_picture(png(40, 40), width=mm(10))
    return d


def shapes(fmt):
    d = _new(fmt)
    d.paragraphs[0].text = "도형과 글상자"
    d.add_line(border=Border("solid", mm(0.4), "#1F4E79"))
    box = d.add_textbox("글상자 안의 글\n둘째 줄", width=mm(80), fill="#F2F2F2")
    box.fit_height()
    d.add_rect(mm(30), mm(10), border=Border("solid", mm(0.3)), fill="#FFC000")
    d.add_paragraph("도형 아래 문단")
    return d


def lists(fmt):
    d = _new(fmt)
    d.paragraphs[0].text = "목록"
    d.add_paragraph("첫째 항목", numbering=0)
    d.add_paragraph("하위 항목", numbering=1)
    d.add_paragraph("또 하위 항목", numbering=1)
    d.add_paragraph("둘째 항목", numbering=0)
    d.add_paragraph("글머리표 항목", bullet="-")
    d.add_paragraph("글머리표 항목 둘", bullet="-")
    d.add_paragraph("머리 없음", bullet=None)
    return d


def pages(fmt):
    d = _new(fmt)
    s = d.sections[0]
    s.page_number = PageNumber("bottom-center", "digit", "-")
    d.add_header("머리말 글")
    d.paragraphs[-1].text = "첫 쪽"
    d.add_paragraph(TEXT)
    d.add_paragraph("둘째 쪽", page_break=True)
    d.add_paragraph(TEXT)
    for s in d.styles:
        s.font = SERIF  # the header and page number styles too
    return d


CASES: dict[str, Callable] = {
    f.__name__: f for f in (text, paragraphs, characters, table, picture, shapes, lists, pages)
}


def build(name: str, fmt: str) -> bytes:
    return CASES[name](fmt).to_bytes()
