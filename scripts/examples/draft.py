"""기안문 예제(「행정업무의 운영 및 혁신에 관한 규정 시행규칙」 별지 제1호서식): pyhangeul의 공개
API만으로 만든다(XML·레코드를 직접 고치지 않는다).

    uv run python scripts/examples/draft.py [출력 폴더]

행정기관명, 수신·(경유)·제목, 1. 가. 1) 항목(2타 들여쓰기), 붙임과 "끝.", 발신명의, 기안자·검토자·
결재권자 칸, 시행·접수 번호, 주소·연락처·공개 구분을 두 포맷(.hwp, .hwpx)으로 만든다. 내용은 예시다.
규칙: docs/gongmun.md

받은 서식 파일을 채우는 흐름은 ``fill_form``이다. 국가법령정보센터의 별지 제1호서식 파일을
주면 그것을, 없으면 같은 구조로 만든 서식(``form_like``)을 채워 ``draft_form.*``으로 저장한다:

    uv run python scripts/examples/draft.py [출력 폴더] [기안문 서식.hwp]
"""

from __future__ import annotations

import sys
from pathlib import Path

import pyhangeul
from pyhangeul import Border, Borders, Placement, gongmun
from pyhangeul.units import mm, pt

SIZE = pt(15)


def build(fmt: str):
    d = pyhangeul.new(fmt)
    d.sections[0].margins = pyhangeul.PageMargins(
        left=mm(20), right=mm(20), top=mm(15), bottom=mm(15), header=mm(10), footer=mm(10)
    )
    org = d.paragraphs[0]
    org.text = "행 정 안 전 부"
    org.set_para_format(align="center")
    org.runs[0].set_format(size=pt(22), bold=True)
    d.add_paragraph("", style="바탕글")

    d.add_paragraph("수신  수신자 참조", style="바탕글", size=SIZE)
    d.add_paragraph("(경유)", style="바탕글", size=SIZE)
    title = d.add_paragraph("제목  ", style="바탕글", size=SIZE)
    title.add_run("디지털 문서 전환 확대 운영 협조 요청", size=SIZE, bold=True)
    d.add_line(border=Border("solid", mm(0.4)))

    gongmun.items(d, [
        "관련: 디지털정부과-1234(2026. 3. 2.)",
        ("2027년 디지털 문서 전환 확대 운영을 위하여 다음과 같이 협조를 요청합니다.", [
            "대상: 붙임 1의 30개 기관",
            ("요청 사항", [
                "기관별 담당자 지정 및 명단 제출(2027. 1. 15.까지)",
                "현재 쓰는 서식 목록 제출(붙임 2 양식)",
            ]),
            "문의: 디지털정부과 사무관 이○○(044-000-0001)",
        ]),
    ], size=SIZE)  # fmt: skip
    gongmun.attachments(d, ["확대 운영 대상 기관 목록 1부.", "서식 목록 제출 양식 1부."], size=SIZE)

    d.add_paragraph("", style="바탕글")
    sender = d.add_paragraph("행정안전부장관", style="바탕글", align="center", size=pt(22),
                             bold=True)  # fmt: skip
    sender.add_run("  (직인)", size=SIZE)
    d.add_paragraph("", style="바탕글")
    d.add_line(border=Border("solid", mm(0.4)))

    sign = d.add_table(2, 3, col_widths=[mm(55), mm(56), mm(55)], borders=Borders.none())
    for c, (role, name) in enumerate([("기안자", "주무관 박○○"), ("검토자", "사무관 이○○"),
                                      ("결재권자", "과장 김○○")]):  # fmt: skip
        sign.cell(0, c).text = role
        sign.cell(1, c).text = name
        for r in (0, 1):
            sign.cell(r, c).paragraphs[0].align = "center"
    small = {"style": "바탕글", "size": pt(11)}
    d.add_paragraph("협조자  정보공개과장 최○○", **small)
    d.add_paragraph("시행  디지털정부과-5678 (2026. 12. 14.)      접수", **small)
    d.add_paragraph("우 00000  ○○시 ○○로 00 ○○청사      / www.○○○.go.kr", **small)
    d.add_paragraph(
        "전화 044-000-0001   전송 044-000-0009   / ○○○@korea.kr   / 대국민 공개", **small
    )
    d.add_line(border=Border("solid", mm(0.4)))
    return d


BODY_CELL = (2, 0)
FORM_NOTE = (
    '비고(이 난은 서식에 포함하지 아니한다) - 문서를 작성할 때 "행정기관명", "발신명", "기안자", '
    '"검토자", "결재권자", "직위(직급) 서명", "처리과명-연도별 일련번호(시행일)", "도로명주소", '
    '"홈페이지 주소", "공무원의 전자우편주소", "공개 구분"의 용어는 표시하지 아니하고 '
    "그 내용을 적는다."
)
FORM_ROWS = [
    ["행정기관명", None, None],
    ["수신", "", None],
    ["", None, None],  # 본문 칸
    ["기안자  직위(직급) 서명", "검토자  직위(직급) 서명", "결재권자  직위(직급) 서명"],
    ["시행", " 처리과명-연도별 일련번호(시행일)", None],
    ["우", "도로명주소", None],
    # one line across the form, as in the Hancom-saved 기안문 template (kordoc 일반기안문_서식)
    ["전화번호(   )  전송(   )  /  공무원의 전자우편주소  /  공개 구분", None, None],
    ["210㎜×297㎜(백상지 80g/㎡)", None, None],
    [FORM_NOTE, None, None],
]


def form_like(fmt: str):
    """별지 제1호서식과 같은 구조의 빈 서식: 표 하나, 본문 칸에 빈 자리 문단 20개, 글 앞으로
    놓인 직인 1×1 표, 글자처럼 취급한 발신명의 1×1 표, 빈 문단 3개. 용어 칸과 서식에 포함하지
    않는 규격·비고 행."""
    d = pyhangeul.new(fmt)
    t = d.add_table(len(FORM_ROWS), 3, col_widths=[mm(40), mm(55), mm(53)])
    for r in (0, 2, 6, 7, 8):
        t.merge(r, 0, r, 2)
    for r in (1, 4, 5):
        t.merge(r, 1, r, 2)
    for r, row in enumerate(FORM_ROWS):
        for c, text in enumerate(row):
            if text:
                t.cell(r, c).text = text
    body = t.cell(*BODY_CELL)
    body.text = "\n" * 19  # 빈 자리 문단 20개
    seal = body.paragraphs[-1].insert_table_after(
        1, 1, width=mm(20), row_height=mm(20),
        placement=Placement(wrap="in_front_of_text", horz_offset=24802, vert_offset=1124),
    )  # fmt: skip
    seal.cell(0, 0).text = "직인"
    sender = body.paragraphs[20].insert_table_after(1, 1, width=mm(100))
    sender.cell(0, 0).text = "발신명의"
    for _ in range(2):
        body.paragraphs[-1].insert_paragraph_after()
    return d


def fill_form(d):
    """별지 제1호서식(또는 같은 구조의 서식)을 채운다: 본문은 본문 칸의 빈 자리 문단에,
    직인·발신명의 위에. 용어 칸("기안자  직위(직급) 서명", "공개 구분" …)은 그 내용으로 바꾸고
    마지막 두 행(규격, 비고)은 지운다."""
    cell = d.tables[0].cell(*BODY_CELL)
    body = gongmun.items(cell, [
        "관련: 디지털정부과-1234(2026. 3. 2.)",
        ("서식 현황을 다음과 같이 제출하여 주시기 바랍니다.", [
            "제출 내용: 기관에서 쓰는 서식 목록",
            "제출 기한: 2027. 1. 15.",
        ]),
    ], fill_placeholders=True)  # fmt: skip
    gongmun.attachments(cell, ["서식 현황 제출 양식 1부."], fill_placeholders=True)
    form = d.form(style="gongmun")  # 비고: 용어는 표시하지 않고 그 자리에 내용을 적는다
    form["행정기관명"] = "행정안전부"
    form["발신명의"] = "행정안전부장관"
    form["수신"] = "수신자 참조"
    form["기안자"] = "주무관 박○○"
    form["검토자"] = "사무관 이○○"
    form["결재권자"] = "과장 김○○"
    form["시행"] = "디지털정부과-5678(2026. 12. 14.)"
    form["도로명주소"] = "30128 세종특별자치시 도움6로 42"
    form["전화번호"] = "044-000-0001"
    form["전송"] = "044-000-0009"
    form["공무원의 전자우편주소"] = "○○○@korea.kr"
    form["공개 구분"] = "대국민공개"
    t = d.tables[0]
    t.delete_rows(t.rows - 2, t.rows - 1)  # 규격·비고 행은 서식에 포함하지 않는다
    return body


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "examples-out")
    out.mkdir(parents=True, exist_ok=True)
    for fmt in ("hwp", "hwpx"):
        path = out / f"draft.{fmt}"
        build(fmt).save(path)
        print(path)
    if len(sys.argv) > 2:
        forms = [pyhangeul.open(sys.argv[2])]
    else:
        forms = [form_like("hwp"), form_like("hwpx")]
    for d in forms:
        fill_form(d)
        path = out / f"draft_form.{'hwpx' if d.format == 'hwpx' else 'hwp'}"
        d.save(path)
        print(path)


if __name__ == "__main__":
    main()
