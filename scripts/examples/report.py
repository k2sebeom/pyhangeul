"""개조식 보고서 예제: pyhangeul의 공개 API만으로 만든다(XML·레코드를 직접 고치지 않는다).

    uv run python scripts/examples/report.py [출력 폴더]

제목 상자(1×1 표, 배경색), 날짜·부서, □ ○ - ㆍ 개조식 항목(2타 들여쓰기), ※ 참고, 추진 일정 표,
쪽 나누기 뒤 붙임, 머리말과 쪽 번호를 두 포맷(.hwp, .hwpx)으로 만든다. 내용은 예시다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pyhangeul
from pyhangeul import Border, Borders, PageNumber, gongmun
from pyhangeul.units import mm, pt

FONT = "휴먼명조"


def build(fmt: str):
    d = pyhangeul.new(fmt)
    s = d.sections[0]
    s.margins = pyhangeul.PageMargins(
        left=mm(20), right=mm(20), top=mm(20), bottom=mm(15), header=mm(10), footer=mm(10)
    )
    s.page_number = PageNumber("bottom-center", "digit", "-")
    d.add_header("디지털정부과 보고자료", page="both")

    title = d.add_table(1, 1)  # 제목 상자: 1×1 표(한컴 보고서 서식과 같은 방식)
    cell = title.cell(0, 0)
    cell.text = "디지털 문서 전환 시범 운영 결과 보고"
    cell.fill = "#DEEAF6"
    cell.borders = Borders.all(Border("solid", mm(0.4)))
    cell.vertical_align = "center"
    cell.paragraphs[0].align = "center"
    cell.paragraphs[0].runs[0].set_format(size=pt(20), bold=True)
    title.row_heights = [mm(16)]

    d.add_paragraph("2026. 12. 14.  디지털정부과", style="바탕글", align="right", size=pt(12))
    d.add_paragraph("", style="바탕글")

    body = {"symbols": "report", "mark_single": True, "size": pt(15), "font": FONT}
    gongmun.items(d, [("추진 배경", [
        ("종이 서식과 수작업 재입력으로 문서 처리에 시간이 많이 든다", [
            "기관마다 서식이 달라 변환 오류가 잦음(월 140건 재작성 요청)",
        ]),
        "「디지털 문서 전환 계획」('26. 3.)에 따라 12개 기관 시범 운영",
    ])], **body)  # fmt: skip
    d.add_paragraph("", style="바탕글")
    gongmun.items(d, [("운영 결과", [
        ("처리 시간이 줄고 만족도가 높아짐", [
            ("건당 처리 시간 25분 → 17분(32% 감소)", ["서식 채우기 자동화 효과가 가장 큼"]),
            "재작성 요청 월 140건 → 38건(73% 감소)",
        ]),
        "이용자 설문 만족도 4.5점(5점 만점, 1,204명 응답)",
    ])], **body)  # fmt: skip
    d.add_paragraph(
        "※ 설문은 시범 기관 직원과 민원인을 대상으로 '26. 10. 실시", style="바탕글",
        size=pt(13), left=mm(5),
    )  # fmt: skip
    d.add_paragraph("", style="바탕글")
    gongmun.items(d, [("향후 계획", [
        "'27년 대상 기관을 30곳으로 확대하고 운영 지침 개정",
        "기관별 서식 표준화 지원(서식 점검표 배포, 담당자 교육)",
    ])], **body)  # fmt: skip
    d.add_paragraph("", style="바탕글")
    d.add_paragraph("< 추진 일정 >", style="바탕글", align="center", bold=True)
    plan = d.add_table(4, 3, col_widths=[mm(40), mm(85), mm(40)])
    for r, row in enumerate([
        ("시기", "내용", "담당"),
        ("'27. 1.", "운영 지침 개정·배포", "디지털정부과"),
        ("'27. 2.~3.", "확대 기관 담당자 교육", "교육원"),
        ("'27. 4.", "30개 기관 운영 시작", "각 기관"),
    ]):  # fmt: skip
        for c, v in enumerate(row):
            plan.cell(r, c).text = v
            plan.cell(r, c).paragraphs[0].align = "left" if c == 1 and r else "center"
    for c in range(3):
        plan.cell(0, c).fill = "#F2F2F2"
        plan.cell(0, c).paragraphs[0].runs[0].set_format(bold=True)

    d.add_paragraph("붙임  시범 기관별 결과", style="바탕글", page_break=True, size=pt(15),
                    bold=True)  # fmt: skip
    result = d.add_table(4, 4, col_widths=[mm(50), mm(38), mm(38), mm(40)])
    for r, row in enumerate([
        ("기관", "처리 시간(분)", "재작성(건/월)", "만족도"),
        ("○○시청", "16", "9", "4.6"),
        ("△△구청", "18", "12", "4.4"),
        ("□□청", "17", "17", "4.5"),
    ]):  # fmt: skip
        for c, v in enumerate(row):
            result.cell(r, c).text = v
            result.cell(r, c).paragraphs[0].align = "center"
    gongmun.end_mark(d)
    return d


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "examples-out")
    out.mkdir(parents=True, exist_ok=True)
    for fmt in ("hwp", "hwpx"):
        path = out / f"report.{fmt}"
        build(fmt).save(path)
        print(path)


if __name__ == "__main__":
    main()
