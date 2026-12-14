"""기안문 예제(「행정업무의 운영 및 혁신에 관한 규정 시행규칙」 별지 제1호서식): pyhangeul의 공개
API만으로 만든다(XML·레코드를 직접 고치지 않는다).

    uv run python scripts/examples/draft.py [출력 폴더]

행정기관명, 수신·(경유)·제목, 1. 가. 1) 항목(2타 들여쓰기), 붙임과 "끝.", 발신명의, 기안자·검토자·
결재권자 칸, 시행·접수 번호, 주소·연락처·공개 구분을 두 포맷(.hwp, .hwpx)으로 만든다. 내용은 예시다.
규칙: docs/gongmun.md
"""

from __future__ import annotations

import sys
from pathlib import Path

import pyhangeul
from pyhangeul import Border, Borders, gongmun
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


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "examples-out")
    out.mkdir(parents=True, exist_ok=True)
    for fmt in ("hwp", "hwpx"):
        path = out / f"draft.{fmt}"
        build(fmt).save(path)
        print(path)


if __name__ == "__main__":
    main()
