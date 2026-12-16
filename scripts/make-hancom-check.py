"""Write sample documents to open by hand in Hancom Office / the Hancom viewer.

Tier-1 checks run without Hancom; this is the manual final step. Every write
feature gets one file per format, plus edits of Hancom-saved corpus documents
when the reference submodules are present.

    uv run python scripts/make-hancom-check.py [out_dir]   # default: hancom-check/

Open each file and compare with CHECKLIST.md written next to them. A file that
opens with "파일이 손상되었습니다" or looks different from the checklist is a bug.

Each file also gets <name>.html, pyhangeul's own reading of it (`doc.to_html()`), to put next
to Hancom's rendering. pairs.json lists the renderings to compare (HWP vs HWPX of one sample,
converted vs original, edited vs original); `scripts/render-check.py` prints everything with
the Hancom viewer and compares those pairs.
"""

from __future__ import annotations

import json
import struct
import sys
import zlib
from pathlib import Path

import pyhangeul
from pyhangeul.units import mm, pt

ROOT = Path(__file__).resolve().parents[1]
REFERENCES = ROOT / "references"
# id(document) -> the corpus file it was opened from; main() pops each entry as it saves the
# document, so an id reused by a later document cannot match
SOURCES: dict[int, Path] = {}


def open_corpus(path: Path):
    d = pyhangeul.open(path)
    SOURCES[id(d)] = path.resolve()
    return d


def png(w: int, h: int) -> bytes:
    """A w×h gradient PNG (no imaging library needed)."""
    rows = []
    for y in range(h):
        row = bytearray(b"\x00")
        for x in range(w):
            row += bytes((255 * x // max(1, w - 1), 255 * y // max(1, h - 1), 160))
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    body = chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"".join(rows)))
    return b"\x89PNG\r\n\x1a\n" + body + chunk(b"IEND", b"")


def text_doc(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "pyhangeul 확인 문서"
    d.paragraphs[0].runs[0].set_format(bold=True, size=pt(18))
    p = d.add_paragraph("보통 글자, ")
    p.add_run("굵게", bold=True)
    p.add_run(", ")
    p.add_run("기울임", italic=True)
    p.add_run(", ")
    p.add_run("빨간 밑줄", underline=True, color="#FF0000")
    p.add_run(", ")
    p.add_run("14pt 돋움", size=pt(14), font="돋움")
    d.add_paragraph("탭 앞\t탭 뒤\n강제 줄바꿈 뒤")
    for i in range(1, 4):
        d.add_paragraph(f"{i}. 목록처럼 쓴 문단")
    return d, (
        "제목이 18pt 굵게. 둘째 줄에 굵게/기울임/빨간 밑줄/14pt 돋움이 차례로 보인다. "
        "탭 뒤 글자가 띄어져 있고 '강제 줄바꿈 뒤'가 다음 줄에 있다. 마지막에 문단 3개."
    )


def table_doc(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "표 앞 문단"
    t = d.add_table(3, 4)
    for r in range(3):
        for c in range(4):
            t.cell(r, c).text = f"{r + 1}행 {c + 1}열"
    t.cell(2, 3).text = "여러 줄\n셀"
    d.add_paragraph("두 표 사이")
    d.add_table(1, 1).cell(0, 0).text = "1×1 표"
    d.add_paragraph("표 뒤 문단")
    return d, (
        "실선 테두리의 3×4 표(셀마다 'N행 M열', 오른쪽 아래 셀은 두 줄), 그 아래 1×1 표. "
        "표 앞·사이·뒤 문단이 겹치지 않는다. 표 안을 클릭해 글자를 입력할 수 있다."
    )


def picture_doc(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "그림 앞 글자 "
    d.paragraphs[0].add_picture(png(64, 32))
    d.add_paragraph("가로 50mm 그림:")
    d.add_picture(png(120, 80), width=mm(50))
    d.add_paragraph("단보다 넓은 그림(단 너비로 줄어듦):")
    d.add_picture(png(1600, 200))
    d.add_paragraph("그림 뒤 문단")
    return d, (
        "첫 줄 글자 뒤에 작은 그라데이션 그림(글자처럼 취급). 가로 50mm 그림, "
        "단 너비에 맞춘 넓은 그림. 그림이 글자와 겹치지 않고, 그림을 클릭하면 '글자처럼 취급'."
    )


def header_footer_doc(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "머리말/꼬리말 확인 문서 (1쪽)"
    d.add_header("모든 쪽 머리말")
    d.add_header("홀수 쪽 머리말", page="odd")
    h = d.add_header("짝수 쪽 머리말\n둘째 줄", page="even")
    h.paragraphs[0].runs[0].bold = True
    d.add_footer("모든 쪽 꼬리말")
    d.add_footer("짝수 쪽 꼬리말", page="even")
    for n in range(2, 101):  # about 41 lines fit on an A4 page: three pages
        d.add_paragraph(f"본문 {n}번째 문단")
    return d, (
        "3쪽 문서. 1·3쪽 위에 '홀수 쪽 머리말', 2쪽 위에 굵은 '짝수 쪽 머리말'과 '둘째 줄'. "
        "1·3쪽 아래 '모든 쪽 꼬리말', 2쪽 아래 '짝수 쪽 꼬리말'. 머리말이 본문과 겹치지 않는다. "
        "머리말을 두 번 눌러 고칠 수 있다(쪽 > 머리말/꼬리말)."
    )


def nested_doc(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "셀 안 표·그림 확인 문서"
    t = d.add_table(2, 2)
    t.cell(0, 0).text = "왼쪽 위 셀: 아래에 2×2 표"
    inner = t.cell(0, 0).paragraphs[0].insert_table_after(2, 2)
    inner.cell(0, 0).text = "안쪽 표"
    inner.cell(1, 1).paragraphs[0].insert_table_after(1, 1).cell(0, 0).text = "2단 중첩"
    t.cell(0, 1).text = "오른쪽 위 셀: 넓은 그림"
    t.cell(0, 1).paragraphs[0].add_picture(png(1600, 200))
    t.cell(1, 0).text = "왼쪽 아래 셀: 작은 그림 "
    t.cell(1, 0).paragraphs[0].add_picture(png(64, 32))
    d.add_paragraph("표 뒤 문단")
    return d, (
        "2×2 표. 왼쪽 위 셀 안에 2×2 표가 있고 그 오른쪽 아래 셀에 또 1×1 표('2단 중첩'). "
        "오른쪽 위 셀의 넓은 그림은 셀 너비로 줄어 있다. 안쪽 표와 그림이 셀 밖으로 넘치지 않는다."
    )


def cell_objects_doc(fmt):
    from pyhangeul import Border

    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "셀 안 개체 API 확인 문서 (보도자료 머리 상자)"
    box = d.add_table(1, 2, col_widths=[mm(40), mm(105)])
    box.set_borders(outer=Border("solid", mm(0.4)), inner=None)
    box.cell(0, 0).add_picture(png(160, 42), height=mm(8))
    title = box.cell(0, 1)
    title.add_paragraph("보 도 자 료", bold=True, size=pt(20), align="center")
    title.add_paragraph("배포 즉시 보도해 주시기 바랍니다", align="center")
    d.add_paragraph("별지 서식: 셀 안 결재란")
    form = d.add_table(2, 1)
    top = form.cell(0, 0)
    top.add_paragraph("신청서", bold=True, align="center")
    approval = top.add_table(2, 3, col_widths=[mm(20)] * 3)
    approval.align = "right"
    for c, who in enumerate(("담당", "팀장", "국장")):
        approval.cell(0, c).text = who
    approval.set_row_height(1, mm(12))
    form.cell(1, 0).add_paragraph("내용")
    d.add_paragraph("표 뒤 문단")
    return d, (
        "머리 상자: 왼쪽 칸에 높이 8mm 그라데이션 그림(로고 자리), "
        "오른쪽 칸에 가운데 정렬 '보 도 자 료'(20pt 굵게)와 안내 문장. "
        "상자 바깥선만 0.4mm, 가운데 선 없음. 별지 서식: 첫 칸에 '신청서', "
        "그 아래 오른쪽에 3칸 결재란 표(담당·팀장·국장, 서명 칸 12mm). "
        "셀 첫 줄에 빈 줄이 없고 안쪽 표가 칸을 넘지 않는다"
    )


def page_setup_doc(fmt):
    from pyhangeul import PageMargins, PageNumber

    d = pyhangeul.new(fmt)
    s = d.sections[0]
    s.margins = PageMargins(left=mm(20), right=mm(20), top=mm(15), bottom=mm(15),
                            header=mm(10), footer=mm(10))  # fmt: skip
    s.page_number = PageNumber("bottom-center", "digit", "-")
    s.start_page = 3
    d.paragraphs[0].text = "쪽 설정 확인 문서: 1쪽(번호 3)"
    d.add_header("머리말: 여백 10mm")
    for i in range(3):
        d.add_paragraph(f"첫 쪽 본문 {i + 1}. 좌우 여백 20mm라 줄이 템플릿(30mm)보다 길다. " * 3)
    d.add_table(2, 3).cell(0, 0).text = "본문 너비 표"
    d.add_paragraph("둘째 쪽: 쪽 나누기로 시작", page_break=True)
    d.add_paragraph("둘째 쪽 둘째 문단")
    d.add_paragraph("셋째 쪽: 쪽 나누기로 시작", page_break=True)
    return d, (
        "A4 세로, 쪽 여백 왼쪽·오른쪽 20mm, 위·아래 15mm, 머리말·꼬리말 10mm(쪽 > 편집 용지). "
        "세 쪽: 둘째·셋째 쪽은 쪽 나누기로 시작한다. 쪽 아래 가운데에 '- 3 -', '- 4 -', '- 5 -'. "
        "표는 본문 너비에 꽉 찬다. 첫 쪽 글이 둘째 쪽 글과 겹치지 않는다"
    )


def landscape_doc(fmt):
    from pyhangeul import PageNumber

    d = pyhangeul.new(fmt)
    s = d.sections[0]
    s.set_page(size="A4", landscape=True)
    s.page_number = PageNumber("top-right", "roman_small", "")
    d.paragraphs[0].text = "가로 A4 문서: 오른쪽 위에 쪽 번호 i"
    d.add_table(3, 8).cell(0, 0).text = "가로 너비 표"
    return d, (
        "A4 가로(쪽 > 편집 용지 > 용지 방향 가로). 표가 가로 본문 너비(297-60mm)에 꽉 찬다. "
        "오른쪽 위에 로마 소문자 쪽 번호 'i', 줄표 없음"
    )


def para_format_doc(fmt):
    from pyhangeul import LineSpacing

    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "문단 모양 확인 문서"
    long = "가나다라마바사 아자차카타파하 " * 6
    for align, name in (("left", "왼쪽"), ("center", "가운데"), ("right", "오른쪽")):
        d.add_paragraph(f"{name} 정렬", align=align)
    d.add_paragraph(f"양쪽 정렬: {long}", align="justify")
    d.add_paragraph(f"첫 줄 들여쓰기 14pt: {long}", indent=pt(14))
    d.add_paragraph(f"내어쓰기 14pt: {long}", indent=-pt(14))
    d.add_paragraph(f"왼쪽 여백 20mm, 오른쪽 10mm: {long}", left=mm(20), right=mm(10))
    d.add_paragraph("위 간격 12pt, 아래 간격 12pt", space_before=pt(12), space_after=pt(12))
    d.add_paragraph(f"줄 간격 200%: {long}", line_spacing=200)
    d.add_paragraph(f"줄 간격 고정 30pt: {long}", line_spacing=LineSpacing.fixed(pt(30)))
    d.add_paragraph("마지막 문단(보통)", line_spacing=160)
    t = d.add_table(1, 2)
    t.cell(0, 0).text = "셀 가운데"
    t.cell(0, 0).paragraphs[0].align = "center"
    t.cell(0, 1).text = "셀 오른쪽"
    t.cell(0, 1).paragraphs[0].align = "right"
    return d, (
        "정렬 3줄이 왼쪽/가운데/오른쪽. 양쪽 정렬 문단의 줄 끝이 맞다. 들여쓰기 문단은 첫 줄만, "
        "내어쓰기 문단은 둘째 줄부터 14pt 안으로. 여백 문단은 좌 20mm·우 10mm 안쪽. 간격 문단 "
        "위아래가 띄어져 있다. 200%·고정 30pt 문단의 줄 사이가 넓다. 문단끼리 겹치지 않는다. "
        "표는 들여 쓴 문단 여백 안에 들어가고, 왼쪽 셀은 가운데, 오른쪽 셀은 셀 끝까지 "
        "오른쪽 정렬. 문단을 클릭해 서식 > 문단 모양 값이 같다."
    )


def char_format_doc(fmt):
    from pyhangeul.model import Fonts

    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "글자 모양 확인 문서"
    line = "공문서는 자간으로 줄을 맞춘다"
    for sp in (0, -10, -25, 20):
        d.add_paragraph(f"자간 {sp}%: {line}", spacing=sp)
    for ra in (100, 80, 120):
        d.add_paragraph(f"장평 {ra}%: {line}", ratio=ra)
    p = d.add_paragraph("상대 크기·위치: 기준 ")
    p.add_run("작게(70%)", relative_size=70)
    p.add_run(" 위로(30%)", offset=-30)
    p.add_run(" 아래로(30%)", offset=30)
    p = d.add_paragraph("음영: ")
    p.add_run("노란 형광펜", shade_color="#FFFF00")
    p.add_run(" 보통 ")
    p.add_run("하늘색 음영", shade_color="#BDD7EE")
    p = d.add_paragraph("강조점: ")
    p.add_run("위 점", emphasis="DOT_ABOVE")
    p.add_run(" 아래 점", emphasis="DOT_BELOW")
    p.add_run(" 동그라미", emphasis="RING_ABOVE")
    d.add_paragraph(
        "언어별 글꼴: 한글은 함초롬돋움, Latin is Times New Roman 123",
        fonts=Fonts(hangul="함초롬돋움", latin="Times New Roman"),
    )
    return d, (
        "자간 문단: 0%보다 -10%·-25%는 글자 사이가 좁고 20%는 넓다. 장평 80%는 홀쭉, 120%는 넓적. "
        "상대 크기 70%는 작고, 위로/아래로는 기준선에서 올라가고 내려간다. "
        "음영은 글자 뒤 노란색·하늘색. "
        "강조점이 글자 위/아래에 찍힌다. 마지막 문단 한글은 돋움, 영문·숫자는 Times New Roman. "
        "서식 > 글자 모양에서 값이 같다."
    )


def strike_3d_doc(fmt):
    """Hancom keeps the 3D strikeout shape on char shapes that show no strikeout (#45)."""
    from pyhangeul._xml import child

    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "취소선 3D 자리 표시 확인 문서"
    d.add_paragraph("이 문단의 글자 모양은 취소선 모양이 3D(자리 표시)다: 선이 없어야 한다")
    run = d.paragraphs[-1].runs[0]
    if fmt == "hwp":
        cs = d.docinfo.char_shapes[run.char_shape_id]
        cs.set_field(18, 20, 1)
        cs.set_field(26, 29, 15)
    else:
        el = d.header._char_pr(run.element.get("charPrIDRef"))
        child(el, "strikeout").set("shape", "3D")
    p = d.add_paragraph("같은 모양에서 ")
    p.add_run("취소선을 켠 글", strike=True)
    p.add_run("과 켜지 않은 글")
    return d, (
        "둘째 문단에는 취소선이 없다. 셋째 문단은 '취소선을 켠 글'에만 실선 취소선이 있다. "
        "pyhangeul은 둘째 문단을 취소선 없음으로 읽는다."
    )


def table_format_doc(fmt):
    from pyhangeul import Border, Margins

    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "표 모양 확인 문서"
    t = d.add_table(5, 4, col_widths=[mm(20), mm(50), mm(30), mm(40)])
    for c, head in enumerate(("번호", "항목", "금액", "비고")):
        t.cell(0, c).text = head
    for r in range(1, 5):
        for c in range(4):
            t.cell(r, c).text = f"{r}행 {c + 1}열"
    t.set_borders(outer=Border("solid", mm(0.4)), inner=Border("dot", mm(0.12), "#808080"))
    t.set_fill("#E7E6E6", rows=[0])
    t.set_row_height(0, mm(10))
    t.repeat_header = True
    t.align = "center"
    for c in range(4):
        t.cell(0, c).header = True
    t.cell(1, 0).vertical_align = "top"
    t.cell(1, 1).margin = Margins(mm(5), mm(5), mm(2), mm(2))
    t.cell(2, 3).set_border("bottom", Border("double", mm(0.5), "#FF0000"))
    t.cell(3, 2).fill = "#FFFF00"
    d.add_paragraph("표 아래 문단")
    return d, (
        "4열 표가 쪽 가운데. 열 너비 20/50/30/40mm(표/셀 속성 > 셀 크기), "
        "첫 행 높이 10mm·회색 배경·제목 셀. 바깥 테두리 0.4mm 실선, 안쪽은 회색 점선. "
        "(1,0) 셀 글자가 위쪽 정렬, (1,1) 셀 안 여백이 넓다(왼쪽·오른쪽 5mm). "
        "(2,3) 셀 아래에 빨간 이중선, (3,2) 셀이 노란색. "
        "표 속성에 '제목 줄 자동 반복' 체크"
    )


def table_merge_doc(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "셀 병합 확인 문서"
    t = d.add_table(2, 4, col_widths=[mm(12), mm(25), mm(25), mm(25)])
    t.set_row_height(1, mm(15))
    t.merge(0, 0, 1, 0).text = "결재"
    for c, who in enumerate(("담당", "과장", "국장"), start=1):
        t.cell(0, c).text = who
    t.align = "right"
    d.add_paragraph("두 단 머리행 표")
    t = d.add_table(4, 5)
    t.merge(0, 0, 1, 0).text = "구분"
    t.merge(0, 1, 0, 2).text = "2025년"
    t.merge(0, 3, 0, 4).text = "2026년"
    for c, head in enumerate(("상반기", "하반기", "상반기", "하반기"), start=1):
        t.cell(1, c).text = head
    for r in (2, 3):
        t.cell(r, 0).text = f"항목 {r - 1}"
        for c in range(1, 5):
            t.cell(r, c).text = str(r * 10 + c)
    t.set_fill("#E7E6E6", rows=[0, 1])
    d.add_paragraph("나눈 표")
    t = d.add_table(3, 3)
    for r in range(3):
        for c in range(3):
            t.cell(r, c).text = f"{r}{c}"
    t.merge(0, 0, 1, 1)
    t.cell(0, 0).split()
    t.merge(1, 2, 2, 2)
    d.add_paragraph("표 아래 문단")
    return d, (
        "오른쪽에 결재란: '결재' 칸이 두 줄 높이, 담당·과장·국장 아래 서명 칸(15mm). "
        "두 단 머리행 표: '구분'이 두 줄, '2025년'·'2026년'이 각각 두 칸을 덮고 "
        "아래에 상반기/하반기. "
        "나눈 표: (0,0) 칸에 00·01·10·11 네 줄, 그 옆 세 칸은 비어 있고, 오른쪽 열의 아래 두 칸이 "
        "합쳐져 '12'·'22' 두 줄. 표/셀 속성에서 칸 수와 너비가 맞고, 셀을 클릭해 편집할 수 있다"
    )


def table_rows_doc(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "행·열 넣기/지우기 확인 문서"
    t = d.add_table(3, 4)
    t.set_fill("#DDEBF7", rows=[0])
    for c, head in enumerate(("부서", "직위", "성명", "전화")):
        t.cell(0, c).text = head
    t.merge(1, 0, 2, 0).text = "디지털정부과"
    for r, (who, name) in enumerate([("과장", "김○○"), ("사무관", "이○○")], start=1):
        t.cell(r, 1).text, t.cell(r, 2).text = who, name
        t.cell(r, 3).text = f"044-000-000{r}"
    t.insert_rows(2)  # 병합된 '디지털정부과'를 가로지른다: 세 줄 높이가 된다
    t.cell(2, 1).text, t.cell(2, 2).text, t.cell(2, 3).text = "주무관", "박○○", "044-000-0003"
    t.insert_cols(4)
    t.cell(0, 4).text = "비고"
    d.add_paragraph("서식 비고 행 지우기")
    form = d.add_table(4, 2)
    rows = ("수신", "제목", "210㎜×297㎜(백상지 80g/㎡)", "비고(이 난은 서식에 …)")
    for r, text in enumerate(rows):
        form.cell(r, 0).text = text
    form.merge(2, 0, 2, 1)
    form.merge(3, 0, 3, 1)
    form.delete_rows(2, 3)
    d.add_paragraph("표 아래 문단")
    return d, (
        "담당 부서 표: 머리행(하늘색) 부서·직위·성명·전화·비고, '디지털정부과' 칸이 세 줄을 덮고 "
        "과장 김○○ / 주무관 박○○ / 사무관 이○○, 셋째 줄도 테두리가 같다. 표가 쪽보다 "
        "넓어질 수 있다(한컴도 그렇게 넣는다). 둘째 표는 수신·제목 두 줄만, 규격·비고 줄이 없다. "
        "'표 아래 문단'이 표와 겹치지 않는다"
    )


def lists_doc(fmt):
    from pyhangeul import Numbering

    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "문단 머리 확인 문서"
    d.add_paragraph("글머리표 줄표 하나", bullet="-")
    d.add_paragraph("글머리표 줄표 둘")
    d.add_paragraph("글머리표 동그라미", bullet="○")
    d.add_paragraph("머리 없는 문단", bullet=None)
    d.add_paragraph("추진 배경", numbering=0)
    d.add_paragraph("현황", numbering=1)
    d.add_paragraph("문제점", numbering=1)
    d.add_paragraph("세부 문제", numbering=2)
    d.add_paragraph("추진 계획", numbering=0)
    d.add_paragraph("다시 머리 없는 문단", numbering=None)
    d.add_paragraph("기대 효과 (이어지는 번호)", numbering=0)
    roman = Numbering(
        formats=("^1.", "^2.", "^3.", "^4)", "(^5)", "(^6)", "^7"),
        styles=("roman_capital", "latin_capital", "digit", "digit", "digit", "digit", "digit"),
        start=4,
    )
    d.add_paragraph("새 목록, 4부터", numbering=roman)
    d.add_paragraph("둘째 수준", numbering=Numbering(1, roman.formats, roman.styles, 4))
    cell = d.add_table(1, 1).cell(0, 0)
    cell.add_paragraph("표 안 글머리표", bullet="-")
    return d, (
        "줄표(-) 글머리표 두 줄, 동그라미(○) 한 줄, 머리 없는 문단. 번호: 1. 가. 나. 1) 2. / "
        "머리 없는 문단 / 3.(이어짐) / IV. A. (4부터 시작하는 새 목록). 표 칸 안에 줄표 글머리표. "
        "번호와 기호가 글자로 들어가지 않았는지(서식 > 문단 번호 모양에 나타나는지) 확인"
    )


def placement_doc(fmt):
    from pyhangeul import Placement

    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "개체 배치 확인 문서. 아래 표는 자리 차지, 오른쪽 정렬, 2 mm 아래."
    t = d.add_table(2, 2, col_widths=[mm(30), mm(30)],
                    placement=Placement(horz_align="right", vert_offset=mm(2)))  # fmt: skip
    t.cell(0, 0).text = "자리 차지 표"
    d.add_paragraph("이 문단은 표 아래에서 시작한다(표와 겹치지 않는다).")
    p = d.add_paragraph("어울림 그림: 이 글은 왼쪽 그림의 오른쪽으로 흐른다. " * 4)
    p.add_picture(png(40, 40), width=mm(25), placement=Placement(wrap="square"))
    front = d.add_paragraph("글 앞 그림: 쪽 오른쪽 위(종이 기준 20 mm, 20 mm 안쪽)에 겹쳐 놓인다.")
    front.add_picture(
        png(30, 30), width=mm(20),
        placement=Placement(wrap="in_front_of_text", vert_rel="paper", horz_rel="paper",
                            horz_align="right", vert_offset=mm(20), horz_offset=mm(20),
                            allow_overlap=True, flow_with_text=False),
    )  # fmt: skip
    d.add_paragraph("마지막 문단")
    return d, (
        "첫 표가 글자처럼 취급되지 않음(표 속성 > 위치: 자리 차지, 단 오른쪽, 문단 기준 2 mm). "
        "다음 문단이 표 아래에서 시작. 25 mm 그림 오른쪽으로 글이 흐름(어울림). 20 mm 그림이 "
        "쪽 오른쪽 위에 글 앞으로 겹침. 본문 글이 겹치거나 사라지지 않는지(HWP 줄 캐시) 확인"
    )


def shapes_doc(fmt):
    from pyhangeul import Border, Placement

    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "도형 확인 문서: 제목 아래 0.4 mm 남색 선"
    d.add_line(border=Border("solid", mm(0.4), "#1F4E79"))
    d.add_textbox(
        "핵심 요약\n□ 시범 운영 결과 만족도가 높았다(4.5점/5점).\n"
        "□ 다음 해에는 대상 기관을 12곳에서 30곳으로 넓히고, 운영 지침을 고쳐 배포한다.",
        fill="#F2F2F2",
    )
    box = d.shapes[-1]
    box.add_paragraph("※ 굵은 글: 상자 안 문단도 서식이 있다", bold=True)
    box.fit_height()
    d.add_paragraph("빨간 사각형(선 없음, 30 × 10 mm):")
    d.add_rect(mm(30), mm(10), border=None, fill="#FF0000")
    d.add_textbox(
        "글 앞 상자", width=mm(40), border=Border("dash", mm(0.25)), vertical_align="top",
        placement=Placement(wrap="in_front_of_text", vert_rel="paper", horz_rel="paper",
                            horz_align="right", vert_offset=mm(20), horz_offset=mm(20),
                            allow_overlap=True, flow_with_text=False),
    )  # fmt: skip
    d.add_paragraph("마지막 문단: 위 상자들과 겹치지 않는다")
    return d, (
        "제목 아래 본문 폭의 0.4 mm 남색 가로선. 회색 바탕 글상자(0.12 mm 테두리, 세로 가운데)에 "
        "4문단이 다 보이고(마지막은 굵게) 잘리지 않음. 선 없는 빨간 30×10 mm 사각형. 쪽 오른쪽 위 "
        "(종이 기준 20 mm 안쪽)에 점선 글상자가 글 앞으로 겹침. 글상자 글을 고칠 수 있음"
    )


def styles_doc(fmt):
    from pyhangeul import gongmun

    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "스타일·공문서 도우미 확인 문서"
    d.add_paragraph("개요 1 스타일 문단", style="개요 1")
    d.add_paragraph("개요 2 스타일 문단", style="개요 2")
    d.add_paragraph("본문 스타일 문단(줄 간격 200 %로 고친 본문)", style="본문")
    d.styles["본문"].line_spacing = 200
    d.add_style("보도자료 본문", base="바탕글", size=pt(14), indent=pt(14))
    press = "보도자료 본문 스타일: 14 pt, 첫 줄 들여쓰기 14 pt. " * 3
    d.add_paragraph(press, style="보도자료 본문")
    p = d.add_paragraph("제목  표준 보고 서식 정비 협조 요청", style="바탕글", size=pt(15))
    p.runs[0].bold = True
    gongmun.items(d, [
        "관련: 기록정책과-88(2026. 10. 30.)",
        ("점검 내용", [
            "점검 기간: 2027. 1. 4.~1. 29. 이 항목은 일부러 길게 써서 둘째 줄이 생기게 한다. "
            "둘째 줄은 항목 내용의 첫 글자에 맞춰 시작해야 한다.",
            ("점검 대상", ["전자기록물", "비전자기록물"]),
        ]),
    ], size=pt(15))  # fmt: skip
    report = [("추진 배경", ["현황", "문제점"]), "추진 계획"]
    gongmun.items(d, report, symbols="report", size=pt(15))
    gongmun.attachments(d, ["시범 운영 세부 결과 1부.", "설문 결과 1부."], size=pt(15))
    return d, (
        "스타일 목록(F6)에 '보도자료 본문'이 있고 각 문단의 스타일 이름이 문단 글과 같음. 본문 "
        "스타일 줄 간격 200 %. 항목: 1. / 2. / 가.(2타 오른쪽) / 나. / 1) 2)(다시 2타), 긴 가. "
        "항목의 둘째 줄이 '점검'의 '점' 아래에서 시작. □ ○ ○ □. 마지막에 '붙임  1. …' 다음 줄 "
        "'2. …  끝.'의 2.가 1. 아래에 맞음"
    )


def form_doc(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "서식 채우기 확인 문서(기안문 모양)"
    t = d.add_table(4, 4)
    head = t.merge(0, 0, 0, 3)
    head.text = "수신  ○○○"
    head.add_paragraph("(경유)")
    head.add_paragraph("제목")
    t.cell(1, 0).text = "기 안 자"
    t.cell(1, 2).text = "검토자:"
    t.merge(2, 0, 2, 1).text = "시행"
    t.cell(3, 0).text = "□ 개인정보 수집에 동의함"
    t.cell(3, 1).text = "동의 안 함 [ ]"
    p = t.cell(3, 2).paragraphs[0]
    p.add_run("○○")
    p.add_run("기관", bold=True)
    form = d.form()
    form["수신"] = "수신자 참조"
    form["제목"] = "2027년 표준 보고 서식 정비 협조 요청"
    form["기안자"] = "주무관 홍길동"
    form["시행"] = "기록정책과-123"
    form.cell_after("검토자").text = "사무관 김철수"
    d.check("개인정보 수집에 동의함")
    d.replace("○○기관", "기록정책과")  # across two runs
    return d, (
        "표 첫 칸: '수신  수신자 참조', '(경유)', '제목 2027년 …'. 기 안 자 옆 '주무관 홍길동', "
        "검토자 옆 '사무관 김철수', 병합된 '시행' 옆 '기록정책과-123'. '■ 개인정보 수집에 동의함', "
        "'동의 안 함 [ ]'은 그대로. 셋째 칸 '기록정책과'(앞 런 서식, 굵게 아님)"
    )


def field_edits():
    picks = [
        ("hwp2hwpx/test/field/from.hwp", "안쪽 누름틀(필드_in) 값이 '채운 값'"),
        ("hwp2hwpx/test/field/from.hwpx", "HWPX 안쪽 누름틀 값이 '채운 값'"),
        ("hwplib/sample_hwp/getting_clickhere_text.hwp",
         "누름틀 '필드1'이 '홍길동', 표 안 누름틀이 '셀 안 값', 나머지 누름틀 그대로"),
    ]  # fmt: skip
    for rel, what in picks:
        src = REFERENCES / rel
        if not src.exists():
            continue
        d = open_corpus(src)
        if "필드1" in d.fields:
            d.fields["필드1"].value = "홍길동"
            d.fields["Table필드1"].value = "셀 안 값"
        else:
            d.fields[1].value = "채운 값"
        yield "fields_" + rel.replace("/", "_"), d, what


def section_start_doc(fmt):
    """Paragraphs before a section's first paragraph (#34): a slogan picture and an embargo
    line above the head line, the page number and footer kept."""
    from pyhangeul import PageNumber

    d = pyhangeul.new(fmt)
    head = d.paragraphs[0]
    head.text = "보도자료"
    head.set_para_format(align="center")
    head.runs[0].set_format(size=pt(24), bold=True)
    d.add_footer("- 꼬리말: 모든 쪽에 -")
    d.sections[0].page_number = PageNumber()
    d.add_paragraph("본문 첫 문단")
    slogan = head.insert_paragraph_before(align="center")
    slogan.add_picture(png(160, 24))
    head.insert_paragraph_before("엠바고: 2026. 12. 15.(화) 12:00 이후 보도", bold=True)
    return d, (
        "맨 위에 가로로 긴 그라데이션 띠 그림(가운데), 그 아래 굵은 '엠바고: …' 줄, "
        "그 아래 24pt '보도자료', 본문 첫 문단. 쪽 아래 가운데 쪽 번호와 꼬리말. "
        "용지·여백은 새 문서 그대로"
    )


def section_start_edits():
    for fmt in ("hwp",):  # Hancom files whose first paragraph holds a table
        for name in ("table", "table_line"):
            rel = f"hwp2hwpx/test/{name}/from.{fmt}"
            if not (REFERENCES / rel).exists():
                continue
            d = open_corpus(REFERENCES / rel)
            d.paragraphs[0].insert_paragraph_before("pyhangeul이 표 위에 넣은 문단", bold=True)
            what = "표 문서: 첫 표 위에 굵은 'pyhangeul이 표 위에 넣은 문단', 표와 쪽 설정은 그대로"
            yield "section_start_" + rel.replace("/", "_"), d, what


LONG_PARAGRAPH = (
    "pyhangeul이 넣은 긴 문단입니다. 한컴 뷰어가 줄 캐시를 그대로 그리는 파일에서도 이 문단은 "
    "여러 줄로 나뉘어 읽을 수 있어야 합니다. 줄 나눔은 글꼴 없이 글자 폭을 어림해 정하므로 "
    "한컴이 직접 나눈 자리와 한두 어절 다를 수 있지만 글자가 겹치거나 뭉개지면 안 됩니다. "
) * 2


def corpus_edits():
    added = "끝에 문단·표·그림 추가"
    headers = (
        "첫 머리말이 바뀌고 짝수 쪽 꼬리말 추가. 쪽 나누기로 3쪽: 2쪽에 바뀐 머리말과 "
        "'pyhangeul이 추가한 짝수 쪽 꼬리말', 1·3쪽은 홀수 쪽 머리말·꼬리말"
    )
    picks = [
        ("hwp2hwpx/test/memo/from.hwp", f"메모 문서: 메모가 그대로 있고 {added}"),
        ("hwp2hwpx/test/table/from.hwp", f"표 문서: 첫 셀 글자 변경, {added}"),
        ("hwp2hwpx/test/header_footer/from.hwp", f"머리말/꼬리말 문서: {headers}, {added}"),
        ("hwp2hwpx/test/header_footer/from.hwpx", f"HWPX 머리말/꼬리말 문서: {headers}, {added}"),
        ("hwp2hwpx/test/memo/from.hwpx", f"HWPX 메모 문서: 메모가 그대로 있고 {added}"),
        ("hwp2hwpx/test/table/from.hwpx", f"HWPX 표 문서: 첫 셀 글자 변경, {added}"),
    ]
    for rel, what in picks:
        src = REFERENCES / rel
        if not src.exists():
            continue
        d = open_corpus(src)
        if d.tables:
            d.tables[0].cells[0].text = "pyhangeul이 바꾼 셀"
        d.add_paragraph("pyhangeul이 추가한 문단 ").add_run("굵게", bold=True)
        d.add_table(2, 2).cell(0, 0).text = "추가한 표"
        d.add_picture(png(48, 48))
        if d.headers:
            d.headers[0].text = "pyhangeul이 바꾼 머리말"
            d.add_footer("pyhangeul이 추가한 짝수 쪽 꼬리말", page="even")
            d.add_paragraph("둘째 쪽: 짝수 쪽 머리말·꼬리말 확인", page_break=True)
            d.add_paragraph("셋째 쪽: 홀수 쪽 머리말·꼬리말 확인", page_break=True)
        yield rel.replace("/", "_"), d, what
    # A Hancom 5.0.2.4 file whose cached lines the viewer draws as they are (#43)
    rel = "hwp.js/packages/parser/src/__tests__/data/basicsReport.hwp"
    if (REFERENCES / rel).exists():
        d = open_corpus(REFERENCES / rel)
        d.paragraphs[0].insert_paragraph_after(LONG_PARAGRAPH)
        yield (
            "line_cache_" + rel.replace("/", "_"),
            d,
            (
                "한컴이 줄 캐시를 그대로 그리는 옛 파일(5.0.2.4): 첫 문단('리포트의 제목') 아래 "
                "넣은 긴 문단이 한 줄에 뭉개지지 않고 여러 줄로 읽힌다(줄 나눔 자리는 한컴과 "
                "한두 어절 다를 수 있다). 그 아래 문단과 겹치지 않는다"
            ),
        )
    for fmt in ("hwp", "hwpx"):  # text boxes Hancom drew
        rel = f"hwp2hwpx/test/rectangle/from.{fmt}"
        if not (REFERENCES / rel).exists():
            continue
        d = open_corpus(REFERENCES / rel)
        box = next(s for s in d.shapes if s.is_text_box)
        box.text = "pyhangeul이 바꾼\n글상자 글"
        yield (
            rel.replace("/", "_"),
            d,
            (
                "사각형 문서: 맨 아래 글상자의 글이 두 줄(pyhangeul이 바꾼 / 글상자 글)로 바뀌고 "
                "다른 사각형은 그대로"
            ),
        )


def press_release_hwp5():
    """A 보도자료 laid out in HWP 5, to be converted (title, contact table, items, picture)."""
    from pyhangeul import PageNumber, Placement, gongmun

    d = pyhangeul.new("hwp")
    d.paragraphs[0].text = "보도자료"
    d.paragraphs[0].set_para_format(align="center")
    d.paragraphs[0].runs[0].set_format(size=pt(24), bold=True)
    t = d.add_table(3, 4)
    for r, (k1, v1, k2, v2) in enumerate([
        ("보도일시", "2026. 12. 15.(화) 조간", "배포일시", "2026. 12. 14.(월) 14:00"),
        ("담당부서", "디지털정부과", "책임자", "과장 김민수 (044-000-0000)"),
        ("", "", "담당자", "사무관 이영희 (044-000-0001)"),
    ]):  # fmt: skip
        for c, v in enumerate((k1, v1, k2, v2)):
            t.cell(r, c).text = v
    t.merge(1, 0, 2, 0)
    t.merge(1, 1, 2, 1)
    p = d.add_paragraph("HWP 문서를 서식 그대로 HWPX로 바꾼다", style="바탕글", size=pt(18))
    p.runs[0].bold = True
    d.add_paragraph("- 표·그림·머리말·쪽 번호가 그대로 옮겨져야 -", style="바탕글", size=pt(14))
    gongmun.items(d, [("변환 대상", ["본문 문단과 글자 모양", "표(셀 병합 포함)"]), "확인 방법"],
                  symbols="report", size=pt(15))  # fmt: skip
    d.add_picture(png(160, 90), placement=Placement(wrap="square"))
    d.add_paragraph("그림 오른쪽으로 글이 흐르는지 본다. " * 6, style="바탕글")
    d.add_header("디지털정부과 보도자료")
    d.add_footer("- 이 자료는 확인용입니다 -")
    d.sections[0].page_number = PageNumber()
    return d


def conversions():
    """HWP 5 → HWPX: documents built here, then Hancom-saved corpus documents."""
    yield (
        "press_release",
        press_release_hwp5(),
        (
            "HWP에서 만든 보도자료를 HWPX로 변환: 가운데 24 pt '보도자료', 3×4 담당 표(담당부서·"
            "디지털정부과 칸 세로 병합), 굵은 18 pt 제목, □ ○ 항목, 글이 오른쪽으로 흐르는 그림, "
            "머리말·꼬리말, 아래 가운데 '- 1 -' 쪽 번호. press_release.hwp와 나란히 열어 비교"
        ),
    )
    yield "form", form_doc("hwp")[0], "서식 채우기 문서(form.hwp)를 변환. form.hwp와 똑같아야 함"
    picks = [
        ("hwp.js/website/static/files/noori.hwp", "실제 보도자료(누리호): 원본 .hwp와 같은 모양"),
        (
            "hwp.js/packages/parser/src/__tests__/data/basicsReport.hwp",
            "리포트 양식: 표지 그림·차례·각주",
        ),
        ("hwp2hwpx/test/table/from.hwp", "표: 병합 셀·테두리"),
        ("hwp2hwpx/test/picture/from.hwp", "그림: 그림자·네온·반사 효과"),
        ("hwp2hwpx/test/header_footer/from.hwp", "머리말/꼬리말"),
        ("hwp2hwpx/test/footnote_endnote/from.hwp", "각주·미주"),
        ("hwp2hwpx/test/여러섹션/from.hwp", "구역 다섯 개, 구역마다 바탕쪽"),
        ("hwp2hwpx/test/page_num/from.hwp", "쪽 번호"),
        ("hwp2hwpx/test/field/from.hwp", "누름틀(안쪽 누름틀 포함)"),
        ("hwp2hwpx/test/equation/from.hwp", "수식"),
        ("hwp2hwpx/test/rectangle/from.hwp", "사각형·글상자"),
        ("hwp2hwpx/test/textart/from.hwp", "글맵시"),
        ("hwp2hwpx/test/memo/from.hwp", "메모"),
        ("hwp2hwpx/test/compose/from.hwp", "글자 겹치기"),
    ]
    for rel, what in picks:
        src = REFERENCES / rel
        if src.exists():
            yield (
                rel.replace("/", "_").removesuffix(".hwp"),
                open_corpus(src),
                (f"{what}. 원본 {rel}와 나란히 열어 비교"),
            )


EXAMPLES = {
    "press_release": (
        "보도자료 예제: 보도일시 표(왼쪽 칸 하늘색), 가운데 제목·부제, 남색 선, 회색 핵심 요약 "
        "글상자(글이 다 보임), □ ○ - 항목이 2타씩 들여 쓰이고 둘째 줄이 내용 첫 글자에 맞음, "
        '제목 행이 하늘색인 자료 표, 담당 부서 표(세로 병합), 아래 가운데 쪽 번호 "- 1 -"'
    ),
    "report": (
        "개조식 보고서 예제: 하늘색 제목 상자(1×1 표, 0.4 mm 테두리), 오른쪽 날짜·부서, "
        "□ ○ - ㆍ 항목(휴먼명조 15 pt), ※ 참고, 추진 일정 표, 2쪽에 붙임 표와 그 아래 "
        '"  끝.", 머리말, 쪽 번호'
    ),
    "draft": (
        "기안문 예제(별지 제1호서식): 가운데 행정기관명, 수신·(경유)·제목, 선, 1. 가. 1) 항목, "
        '붙임 1. 2.(2.가 1. 아래에 맞음)와 "  끝.", 발신명의, 선, 테두리 없는 '
        "기안자·검토자·결재권자 칸, 협조자·시행·주소·연락처 줄"
    ),
}


DRAFT_FORM = (
    "별지 제1호서식 모양의 서식을 채운 기안문: 본문 칸 맨 위에 1. 2. 가. 나. 항목과 "
    '"붙임  서식 현황 제출 양식 1부.  끝.", 그 아래 빈 줄 15개, 직인(글 앞, 오른쪽)과 '
    "발신명의가 본문 아래에 그대로. 본문 글이 서로 겹치지 않음. 표 끝에 규격·비고 행이 없다. "
    "맨 위 '행정안전부', 결재 줄 '주무관 박○○ / 사무관 이○○ / 과장 김○○'(용어 없이), "
    "맨 아래 한 줄 '전화번호(044) 000-0001  전송(044) 000-0009  /  ○○○@korea.kr  /  대국민공개'"
)


def _example(name: str):
    import importlib.util

    path = Path(__file__).parent / "examples" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"example_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def examples():
    for name, what in EXAMPLES.items():
        module = _example(name)
        for fmt in ("hwp", "hwpx"):
            yield f"{name}.{fmt}", module.build(fmt), what
    draft = _example("draft")
    for fmt in ("hwp", "hwpx"):
        d = draft.form_like(fmt)
        draft.fill_form(d)
        yield f"draft_form.{fmt}", d, DRAFT_FORM


# (name, build): build(fmt) -> (document, what to check); make-fixtures.py also uses them
BUILDS = (
    ("text", text_doc),
    ("table", table_doc),
    ("picture", picture_doc),
    ("header_footer", header_footer_doc),
    ("nested", nested_doc),
    ("cell_objects", cell_objects_doc),
    ("para_format", para_format_doc),
    ("page_setup", page_setup_doc),
    ("landscape", landscape_doc),
    ("char_format", char_format_doc),
    ("strike_3d", strike_3d_doc),
    ("table_format", table_format_doc),
    ("table_merge", table_merge_doc),
    ("table_rows", table_rows_doc),
    ("lists", lists_doc),
    ("placement", placement_doc),
    ("shapes", shapes_doc),
    ("styles", styles_doc),
    ("form", form_doc),
    ("section_start", section_start_doc),
)


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "hancom-check")
    out.mkdir(parents=True, exist_ok=True)
    lines = ["# 한컴 뷰어 확인표", "", "| 파일 | 확인할 것 |", "|---|---|"]
    # (kind, a, b): file names in `out`, or absolute paths of corpus originals
    pairs: list[tuple[str, str, str]] = []
    for name, build in BUILDS:
        for fmt in ("hwp", "hwpx"):
            d, what = build(fmt)
            path = out / f"{name}.{fmt}"
            d.save(path)
            lines.append(f"| {path.name} | {what} |")
        pairs.append(("hwp-hwpx", f"{name}.hwp", f"{name}.hwpx"))
    for file_name, d, what in examples():
        path = out / f"example_{file_name}"
        d.save(path)
        lines.append(f"| {path.name} | {what} |")
        if path.suffix == ".hwpx":
            pairs.append(("hwp-hwpx", path.with_suffix(".hwp").name, path.name))
    for name, d, what in [*corpus_edits(), *field_edits(), *section_start_edits()]:
        path = out / f"edited_{name}"
        d.save(path)
        lines.append(f"| {path.name} | {what} |")
        if source := SOURCES.pop(id(d), None):  # only the edited places should differ
            pairs.append(("edited", str(source), path.name))
    for name, d, what in conversions():
        if name == "press_release":
            d.save(out / "press_release.hwp")
            lines.append("| press_release.hwp | 변환 전 보도자료(HWP 5): 아래 변환본과 비교 |")
        path = out / f"converted_{name}.hwpx"
        original = SOURCES.pop(id(d), None) or f"{name}.hwp"  # press_release, form
        pairs.append(("converted", str(original), path.name))
        warnings = d.save_as(path)
        note = f" (변환 경고: {'; '.join(warnings)})" if warnings else ""
        lines.append(f"| {path.name} | {what}{note} |")
    lines += [
        "",
        "모든 파일이 손상 경고 없이 열리고, 저장(Ctrl+S) 후 다시 열어도 같아야 한다.",
        "탐색기 미리보기(또는 파일 > 문서 정보)의 글이 본문 앞부분과 같다(표 셀은 <…>).",
    ]
    (out / "CHECKLIST.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    # What pyhangeul reads back from each file, to look at next to the Hancom rendering
    for path in sorted(out.iterdir()):
        if path.suffix in (".hwp", ".hwpx"):
            html = pyhangeul.open(path).to_html(title=path.name)
            path.with_name(path.name + ".html").write_text(html, encoding="utf-8")
    pairs_json = json.dumps([{"kind": k, "a": a, "b": b} for k, a, b in pairs], ensure_ascii=False)
    (out / "pairs.json").write_text(pairs_json, encoding="utf-8")
    print(f"wrote {len(lines) - 7} files to {out}/ (see CHECKLIST.md)")


if __name__ == "__main__":
    main()
