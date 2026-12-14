"""보도자료 예제: pyhangeul의 공개 API만으로 만든다(XML·레코드를 직접 고치지 않는다).

    uv run python scripts/examples/press_release.py [출력 폴더]

보도일시 표, 제목·부제, 핵심 요약 글상자, □ ○ - 개조식 본문, 자료 표(병합·제목 행·배경색),
담당 부서 표, 쪽 번호를 두 포맷(.hwp, .hwpx)으로 만든다. 내용은 예시다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pyhangeul
from pyhangeul import Border, Borders, PageNumber, gongmun
from pyhangeul.units import mm, pt

NAVY = "#1F4E79"


def build(fmt: str):
    d = pyhangeul.new(fmt)
    s = d.sections[0]
    s.margins = pyhangeul.PageMargins(
        left=mm(20), right=mm(20), top=mm(15), bottom=mm(15), header=mm(10), footer=mm(10)
    )
    s.page_number = PageNumber("bottom-center", "digit", "-")

    head = d.paragraphs[0]
    head.text = "보도자료"
    head.set_para_format(align="center")
    head.runs[0].set_format(size=pt(26), bold=True, color=NAVY)

    t = d.add_table(2, 4, col_widths=[mm(25), mm(59), mm(25), mm(59)])
    rows = [
        ("보도일시", "2026. 12. 15.(화) 조간", "배포일시", "2026. 12. 14.(월) 14:00"),
        ("엠바고", "12. 14.(월) 12:00 이후 보도 가능", "매수", "3쪽"),
    ]
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            cell = t.cell(r, c)
            cell.text = v
            if c % 2 == 0:
                cell.fill = "#DEEAF6"
                cell.paragraphs[0].align = "center"

    d.add_paragraph("")
    d.add_paragraph("디지털 문서 전환, 내년부터 30개 기관으로 넓힌다", align="center",
                    size=pt(20), bold=True)  # fmt: skip
    d.add_paragraph("- 시범 운영 기관 만족도 4.5점, 처리 시간 32% 줄어 -", align="center",
                    size=pt(15))  # fmt: skip
    d.add_line(border=Border("solid", mm(0.4), NAVY))

    box = d.add_textbox(
        "핵심 요약\n"
        "□ 12개 기관 시범 운영 결과, 문서 처리 시간이 평균 32% 줄었다.\n"
        "□ 2027년에는 30개 기관으로 넓히고 운영 지침을 고쳐 배포한다.",
        fill="#F2F2F2", border=Border("solid", mm(0.12), NAVY), vertical_align="center",
    )  # fmt: skip
    box.paragraphs[0].runs[0].set_format(bold=True, color=NAVY)
    box.fit_height()

    d.add_paragraph("")
    gongmun.items(
        d,
        [
            ("행정안전부(장관 ○○○)는 디지털 문서 전환 시범 사업의 결과를 발표했다.", [
                ("시범 기관 12곳에서 6개월 동안 전자 서식과 자동 변환을 운영했다.", [
                    "처리 시간: 건당 평균 25분 → 17분",
                    "재작성 요청: 월 140건 → 38건",
                ]),
                "이용자 설문(1,204명)에서 만족도는 5점 만점에 4.5점이었다.",
            ]),
            ("내년에는 대상 기관을 30곳으로 넓힌다.", [
                "운영 지침을 고쳐 서식 작성 규칙과 변환 확인 절차를 담는다.",
            ]),
        ],
        symbols="report",
        mark_single=True,
        size=pt(15),
    )  # fmt: skip

    d.add_paragraph("", style="바탕글")  # back to the plain style (no item margins)
    d.add_paragraph("< 시범 운영 결과 >", align="center", bold=True)
    data = d.add_table(4, 4, col_widths=[mm(50), mm(39), mm(39), mm(40)])
    for r, row in enumerate([
        ("구분", "운영 전", "운영 후", "변화"),
        ("처리 시간(분/건)", "25", "17", "−32%"),
        ("재작성 요청(건/월)", "140", "38", "−73%"),
        ("만족도(5점)", "3.1", "4.5", "+1.4"),
    ]):  # fmt: skip
        for c, v in enumerate(row):
            cell = data.cell(r, c)
            cell.text = v
            cell.paragraphs[0].align = "center" if c else "left"
    for c in range(4):
        data.cell(0, c).fill = "#DEEAF6"
        data.cell(0, c).header = True
        data.cell(0, c).paragraphs[0].runs[0].set_format(bold=True)
    data.repeat_header = True
    data.cell(3, 0).borders = Borders(bottom=Border("double", mm(0.5)))

    d.add_paragraph("")
    contact = d.add_table(3, 4, col_widths=[mm(30), mm(38), mm(30), mm(70)])
    for r, row in enumerate([
        ("담당 부서", "디지털정부과", "책임자", "과장 김○○ (044-000-0000)"),
        ("", "", "담당자", "사무관 이○○ (044-000-0001)"),
        ("", "", "", "주무관 박○○ (044-000-0002)"),
    ]):  # fmt: skip
        for c, v in enumerate(row):
            if v:
                contact.cell(r, c).text = v
    contact.merge(0, 0, 2, 0)
    contact.merge(0, 1, 2, 1)
    contact.merge(1, 2, 2, 2)
    for cell in contact.cells:
        cell.vertical_align = "center"
    return d


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "examples-out")
    out.mkdir(parents=True, exist_ok=True)
    for fmt in ("hwp", "hwpx"):
        path = out / f"press_release.{fmt}"
        build(fmt).save(path)
        print(path)


if __name__ == "__main__":
    main()
