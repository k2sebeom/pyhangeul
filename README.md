# pyhangeul

[![CI](https://github.com/k2sebeom/pyhangeul/actions/workflows/ci.yml/badge.svg)](https://github.com/k2sebeom/pyhangeul/actions/workflows/ci.yml)

HWP 5.0 / HWPX 문서를 읽고 쓰는 순수 Python 라이브러리 (개발 중).

```python
import pyhangeul

pyhangeul.detect_format("보고서.hwp")  # Format.HWP5 — 확장자가 아니라 내용으로 판별
print(pyhangeul.extract_text("보고서.hwpx"))

doc = pyhangeul.open("보고서.hwp")  # .hwp / .hwpx 모두 같은 API
for p in doc.paragraphs:
    for r in p.runs:
        print(r.text, r.char_format.bold, r.char_format.size_pt, r.char_format.font)
for t in doc.tables:
    print(t.rows, t.cols, t.cell(0, 0).text)

# 새 문서
new = pyhangeul.new("hwpx")  # 또는 "hwp"
new.paragraphs[0].text = "첫 문단"
new.save("새문서.hwpx")  # save는 제 형식으로 쓴다(다른 확장자는 오류). 변환은 save_as

# 편집
from pyhangeul.units import mm, pt

doc.paragraphs[0].text = "제목\t탭\n줄바꿈"
p = doc.add_paragraph("보통 ")
p.add_run("굵게", bold=True, size=pt(14), color="#FF0000")
# 글자 모양: 자간·장평·상대 크기·글자 위치(%), 음영, 강조점, 언어별 글꼴
from pyhangeul import Fonts

r = p.add_run("양자내성암호", spacing=-5, ratio=95)
r.shade_color = "#FFFF00"  # 형광펜, None이면 없음
r.offset, r.relative_size = -10, 90
r.emphasis = "dot"  # Emphasis.DOT_ABOVE 등 13가지
r.fonts = Fonts(hangul="함초롬바탕", latin="Times New Roman")  # r.font = "돋움"은 모든 언어
# 문단 모양: 정렬, 여백, 들여쓰기(+)/내어쓰기(−), 문단 간격, 줄 간격, 줄 나눔
from pyhangeul import Align, LineSpacing

p = doc.add_paragraph("본문", align="justify", line_spacing=160, indent=pt(14))
p.align = Align.CENTER
p.left, p.space_before = mm(5), pt(6)
p.line_spacing = LineSpacing.fixed(pt(20))  # percent / fixed / between_lines / at_least
p.word_break = "word"  # 한글 줄 나눔: "word"(어절) | "char"(글자)
print(p.para_format)  # ParaFormat(align=…, left=…, indent=…, …)
doc.tables[0].cell(0, 0).text = "첫 줄\n둘째 줄"
t = doc.add_table(3, 4)  # 문서 끝에 3행 4열 표(단 너비, 실선 테두리)
t.cell(0, 0).text = "머리"
# 표·셀 모양: 열 너비/행 높이, 테두리, 배경색, 안 여백, 세로 정렬, 제목 행
from pyhangeul import Border, Borders, Margins

t = doc.add_table(4, 3, col_widths=[mm(20), mm(80), mm(40)])  # 단보다 넓으면 ValueError
t.set_row_height(0, mm(10))  # t.col_widths / t.row_heights로 읽고 쓰기
t.set_borders(outer=Border("solid", mm(0.4)), inner=Border("dot"))  # None이면 선 없음
t.set_fill("#E7E6E6", rows=[0])
t.repeat_header, t.align = True, "center"  # 제목 줄 자동 반복, 쪽에서 가운데
c = t.cell(0, 0)
c.header, c.vertical_align = True, "top"  # "top" | "center" | "bottom"
c.margin = Margins(mm(2), mm(2), mm(1), mm(1))
c.borders = Borders(top=Border("double", mm(0.5), "#FF0000"), bottom=None)
c.set_border("left", "dash")
c.fill = None
# 셀 병합/나누기: 덮인 셀 내용은 남는 셀 끝으로, 셀이 남지 않은 행·열은 한컴처럼 사라진다
t.merge(1, 0, 2, 0).text = "구분"  # (1,0)–(2,0), 왼쪽 위 셀을 돌려준다
t.cell(2, 0)  # → 병합된 셀(row=1, row_span=2)
t.cell(1, 0).split()  # 다시 한 칸씩(내용은 첫 칸에). split(rows=, cols=)는 격자를 따라
# 행·열 넣기/지우기: 새 행은 copy_from 행(기본: 바로 위 행)의 칸 구조·테두리·높이·글자 모양을 본뜬 빈 행
t.insert_rows(at=2, count=1, copy_from=1)  # 걸친 병합 셀은 길어지고, 표는 새 행만큼 높아진다
t.delete_rows(9, 10)  # 9–10행(서식의 규격·비고 행). 걸친 병합 셀은 내용을 지닌 채 짧아진다
t.insert_cols(1)
t.delete_cols(1)
# 셀 안 개체: 셀 안 너비에 맞춘다. 빈 셀의 빈 문단은 새 내용으로 바뀐다
cell = t.cell(0, 0)
cell.add_paragraph("머리", bold=True)
inner = cell.add_table(2, 3)  # 표 안의 표
cell.add_picture("로고.png", height=mm(8))
print(cell.tables, cell.pictures)
for tbl in doc.iter_tables():  # 중첩 표 포함(doc.tables는 본문의 표만)
    print(tbl.rows, tbl.cols)
# 글자처럼 취급하는 그림(PNG/JPEG/GIF/BMP), 높이는 비율대로
doc.add_picture("로고.png", width=mm(30))
# 문단 끝에 붙이기. 크기를 안 주면 96 dpi, 단보다 넓으면 줄임
doc.paragraphs[0].add_picture(png_bytes)
for pic in doc.pictures:
    print(pic.width, pic.height, pic.ext, len(pic.data))
# 서식 채우기: 라벨로 칸 찾기, 누름틀, 체크박스(런 서식 유지)
form = doc.form()
form["수신"] = "수신자 참조"  # 이름이 '수신'인 누름틀 → '수신' 칸의 오른쪽 칸 → '수신 …' 문단 뒤
form["기안자"] = "주무관 ○○○"  # 라벨의 공백·콜론은 무시("기 안 자", "성명:")
form.cell_after("검토자").text = "사무관 ○○○"  # 병합된 라벨이면 병합 끝 다음 칸
print(doc.find_cell("성명"))  # cell.table, cell.row, cell.col / doc.find_paragraphs("경유")
for f in doc.fields:  # 누름틀: 이름, 안내문, 값
    print(f.name, f.guide, f.value)
doc.fields["본문"].value = "…"
doc.check("개인정보 수집에 동의함")  # □ → ■, ☐ → ☑, [ ] → [√] (checked=False로 되돌림)
# 용어 자리 바꾸기: 칸 안에서만, 따옴표 안(서식 비고)은 건너뛴다
form.put("공개 구분", "대국민공개")
form.put("직위(직급) 서명", "사무관 ○○○", near="검토자")
gform = doc.form(style="gongmun")  # 기안문 비고 규칙: 용어는 표시하지 않고 내용을 적는다
gform["기안자"] = "주무관 ○○○"  # "기안자  직위(직급) 서명" → "주무관 ○○○"
doc.find_cell("기안자", partial=True)  # 칸 글 일부로 찾기
p.replace("○○기관(과장)", "기록정책과")  # 런 경계를 넘는 글도 바꾼다(첫 런의 서식)
# 스타일: 읽기·적용·편집·추가(두 포맷)
p = doc.add_paragraph("관련 문서", style="개요 1")  # p.style = "본문", p.style.name
doc.styles["본문"].line_spacing = 160  # 스타일을 그대로 쓰는 문단도 바뀐다
doc.add_style("보도자료 본문", base="바탕글", font="함초롬바탕", size=pt(14), indent=pt(14))
# 공문서 도우미: 항목 기호(1. 가. 1) 가) (1) (가) ① ㉮)와 2타 들여쓰기, 붙임, 끝.
from pyhangeul import gongmun

gongmun.items(doc, ["관련: 기록정책과-88", ("점검 내용", ["점검 기간: …", "점검 대상: …"])])
gongmun.items(doc, [("추진 배경", ["현황"])], symbols="report")  # □ ○ - ㆍ
gongmun.attachments(doc, ["시범 운영 결과 1부.", "설문 결과 1부."])  # 붙임  1. …  끝.
gongmun.end_mark(doc)  # 붙임이 없을 때: 마지막 글 뒤에 "  끝." (규칙: docs/gongmun.md)
# 받은 서식(기안문 별지 제1호서식)의 본문 칸: 빈 자리 문단을 채운다(직인·발신명의 위)
body = gongmun.items(cell, [...], fill_placeholders=True)  # leftover="keep" | "delete" | 개수
gongmun.attachments(body[-1], ["… 1부."])  # 문단 뒤에 / where="before"면 앞에
p.insert_paragraph_before("…")  # p.insert_paragraph_after와 짝
doc.paragraphs[0].insert_paragraph_before(
    "엠바고: …"
)  # 문서 맨 앞(머리 상자 위)에도: 구역 정의는 새 첫 문단으로
# 개체 배치: 글자처럼 취급하지 않는 표·그림(자리 차지·어울림·글 앞/뒤, 기준·정렬·오프셋)
from pyhangeul import Placement

t = doc.add_table(1, 1, placement=Placement(horz_align="right", vert_offset=mm(2)))  # 자리 차지
cell.add_picture("직인.png", placement=Placement(wrap="in_front_of_text", allow_overlap=True))
doc.paragraphs[0].add_picture("사진.png", placement="square")  # 어울림
t.placement = Placement.inline()  # 다시 글자처럼 취급. t.placement로 읽기(vert_rel, horz_rel …)
# 도형: 선·사각형·글상자 만들기(글자처럼 취급, placement로 따로 놓기), 읽기, 차트 값
from pyhangeul import Border

doc.add_line(border=Border("solid", mm(0.4), "#1F4E79"))  # 제목 아래 구분선(본문 폭)
box = doc.add_textbox("핵심 요약\n□ …", fill="#F2F2F2")  # 높이는 글에 맞춰 어림한다
box.add_paragraph("※ 굵게", bold=True)
box.fit_height()  # 상자 안 문단도 보통 문단처럼
doc.add_rect(mm(30), mm(10), border=None, fill="#FF0000")
for s in doc.shapes:  # 그림·묶음·OLE·차트 포함, s.children(묶음 구성원), s.line, s.fill
    print(s.kind, s.width, s.height, s.text, s.placement)
for c in doc.charts:  # HWPX: c.chart.type, c.chart.series[0].values (HWP 5 차트는 None)
    print(c.chart)
# 쪽 설정: 용지·방향·여백, 쪽 번호, 쪽 나누기
from pyhangeul import PageMargins, PageNumber

s = doc.sections[0]
s.page_size, s.landscape = "A4", False  # A3 A4 A5 B4 B5 LETTER LEGAL 또는 (너비, 높이)
s.margins = PageMargins(
    left=mm(20), right=mm(20), top=mm(15), bottom=mm(15), header=mm(10), footer=mm(10)
)  # 이후 표/그림은 새 본문 너비에 맞춘다
s.set_page(landscape=True, gutter=mm(5))  # 몇 가지만 바꾸기
s.page_number = PageNumber("bottom-center", "digit", "-")  # "- 1 -", None이면 지움
s.start_page = 3  # 0이면 앞 구역에 이어서
doc.add_paragraph("새 쪽", page_break=True)  # 쪽 나누기(Ctrl+Enter); p.page_break로 읽고 쓰기
# 문단 머리: 글머리표·문단 번호(기호를 글자로 넣지 않고 문단 모양으로)
from pyhangeul import Numbering

doc.add_paragraph("세부 내용", bullet="-")  # 글머리표
doc.add_paragraph("추진 배경", numbering=0)  # 문단 번호 수준 0: "1." (1. 가. 1) 가) (1) (가) ①)
doc.add_paragraph("현황", numbering=1)  # "가."
doc.add_paragraph("새 목록", numbering=Numbering(start=5))  # 정의가 다르면 따로 센다
doc.add_paragraph("머리 없음", bullet=None)  # 안 주면 앞 문단의 머리를 이어받는다(한컴의 Enter)
print(doc.paragraphs[2].list_marker)  # ListMarker(kind='number', text='1.', level=0)
print(pyhangeul.extract_text("보고서.hwp", markers=True))  # 기호·번호를 붙여 추출
doc.add_header("보고서 제목")  # 머리말(구역 첫 문단에 정의, 첫 쪽부터 적용)
doc.add_footer("짝수 쪽 꼬리말", page="even")  # page: "both"(기본) | "even" | "odd"
for h in doc.headers + doc.footers:
    print(h.kind, h.page.name, h.text)
doc.headers[0].text = "바뀐 제목\n부제"  # 줄마다 문단 하나. h.paragraphs로 run 서식도 편집
doc.footers[0].delete()
doc.replace("초안", "최종")
# 한글이 의존하는 불변식을 검사하고, 위반하면 ValidationError로 저장하지 않는다
doc.save("결과.hwp")
# HWP 5 → HWPX 변환(한컴 2022 이후 형식). 옮기지 못한 개체는 경고로 알린다
warnings = doc.save_as("결과.hwpx")  # [] 이면 손실 없음
pyhangeul.convert("보고서.hwp", "보고서.hwpx")  # Conversion(data, warnings, lossless)
hx = doc.to_hwpx()  # 메모리에서 HwpxDocument로, hx.conversion_warnings
```

## Markdown·HTML로 내보내기

```python
doc = pyhangeul.open("보도자료.hwp")
md = doc.to_markdown()  # 내용 중심: 개요 → #, 글머리표 → -, 1. 번호, 굵게·기울임, 표 → GFM
md = doc.to_markdown(images="out/img")  # 그림을 파일로 빼고 링크("inline": data URI)
# 단일 파일: 구역마다 용지, 문단·글자 서식 CSS, 병합 셀·테두리, 그림 내장
html = doc.to_html(title="미리보기")
```

글꼴: `pyhangeul.FontSet(["fonts/"])`은 시스템 글꼴 폴더와 준 폴더의 TrueType/OpenType 파일을 한글·영문 이름으로
찾고, 없는 글꼴은 대체 글꼴로 바꾼다(휴먼명조 → 함초롬바탕·나눔명조 …, `fonts.substituted`에 기록).
`doc.to_html(fonts=fonts)`는 글자 모양마다 언어별 글꼴 파일을 `@font-face`(`unicode-range`)로 건다
(`embed_fonts=True`: 파일을 페이지에 넣는다). `pyhangeul.use_fonts(fonts)`를 켜면 편집한 HWP 5 문단의 줄 캐시와
글상자 높이를 글꼴에서 잰 글자 너비로 계산한다(한컴 줄 나눔과 맞는 줄 90% → 98%). 저장 결과가 그 컴퓨터의
글꼴에 따라 달라지므로 기본은 꺼져 있다.

병합 셀이나 중첩 표가 있는 표는 Markdown에서도 HTML `<table>`로 쓴다(셀 안의 글상자·그림도 들어간다).
글상자는 인용(`>`)이 되고, 표·그림·도형의 캡션은 놓인 쪽(위/아래)에 따라 앞이나 뒤 문단이 된다. 각주·미주는
Markdown 각주(`[^1]`, 미주 `[^e1]`)로 글 속 자리에 표시하고 정의는 끝에 모은다. HTML은 캡션을 개체 옆에, 각주를
그 용지 아래에, 미주를 마지막에 그린다. 다른 도형과 머리말·꼬리말은 Markdown에서 빠진다(HTML에는 첫 쪽
머리말·꼬리말이 나온다). 수식은 한컴 수식 스크립트를 코드(`` `{a} over {b}` ``)로 쓰고, 글자처럼 취급한 수식은 글 속 자리에 넣는다(HTML은 수식 크기의 상자에 스크립트를 쓴다, 조판하지 않음). 읽기 API: `table.caption`(그림·도형·수식도), `paragraph.notes`, `paragraph.objects`의 수식(`script`, `base_size`, `offset`). 두 포맷이 같은 결과를 내고,
HWP 5 → HWPX로 바꿔도 Markdown이 같다(코퍼스 테스트). Markdown이 빠뜨리는 것이 없는지는 pyhangeul을 거치지 않고
파일에서 바로 읽은 문단 글·표·그림 수와 비교해 확인한다(`tests/textcheck.py`, 머리말·꼬리말·바탕쪽·숨은 설명·메모 제외).

**보이는 것은 pyhangeul이 읽은 내용이지 한컴이 그리는 모습이 아니다.** pyhangeul이 잘못 쓰고 똑같이 잘못 읽으면
멀쩡해 보인다. 한컴 확인(아래)의 앞 단계다. 쪽 나눔(쪽 나누기 말고)과 한컴과 같은 줄 나눔은 계산하지 않고, 쪽에
떠 있는 개체는 그 문단 자리에 그린다. 장평·글자 위치는 반영하지 않는다.

## 예제: 보도자료·개조식 보고서·기안문

`scripts/examples/`에 공무원 문서 세 가지를 공개 API만으로 만드는 예제가 있다(XML·레코드를 직접 고치지 않는다).
두 포맷 모두 검증기와 한컴 판정을 통과하는지 `tests/test_examples.py`가 확인한다.

```sh
uv run python scripts/examples/press_release.py out/  # 보도자료: 보도일시 표, 핵심 요약 글상자, □ ○ - 본문, 자료·담당 부서 표
uv run python scripts/examples/report.py out/         # 개조식 보고서: 제목 상자, □ ○ - ㆍ 항목, 일정 표, 붙임, 끝.
uv run python scripts/examples/draft.py out/          # 기안문(별지 제1호서식): 수신·제목, 1. 가. 1) 항목, 붙임, 발신명의, 결재 칸
```

## 한글 호환성 검증

정답은 한컴 오피스다. 한컴 오피스 2024가 있는 Windows에서 COM으로 한컴을 움직인다([docs/hancom-fixtures.md](docs/hancom-fixtures.md)).

- 저장할 때마다 `doc.validate()`를 실행한다. 규칙은 한컴이 만든 fixture(`tests/fixtures/hancom/`, 82쌍)로 보정했다(모두 통과).
- 테스트는 한컴이 직접 만든 문서(표, 병합, 행 넣기, 누름틀, 머리말, 각주, 수식, 도형, 차트 …)와 pyhangeul이 만든 문서를 비교한다. 한컴이 같은 문서를 두 형식으로 저장한 쌍으로 변환도 확인한다.
- 한컴이 있으면 pyhangeul이 쓴 파일을 한컴이 열고 두 형식으로 다시 저장한 결과를 다시 읽어, 쓴 내용이 그대로인지 확인한다. 한컴은 틀린 참조도 말없이 열 때가 있어서 여는 것만으로는 판정하지 않는다. 한컴이 없는 곳(CI)에서는 이 검사를 건너뛴다.
- 한컴 뷰어로 보는 확인도 있다: `uv run python scripts/make-hancom-check.py`가 기능별 샘플(두 포맷)과 fixture 편집본을 `hancom-check/`에 만들고, 파일마다 볼 것을 `CHECKLIST.md`에 적는다. `scripts/render-check.py`가 PDF로 찍어 비교한다([docs/render-check.md](docs/render-check.md)).
- 한글이 실제로 검사하는 규칙과 근거는 [docs/hwp5/hancom-verified-rules.md](docs/hwp5/hancom-verified-rules.md)에 정리했다.
- 줄 배치 캐시: HWPX는 편집한 문단의 `linesegarray`를 지운다(한글이 다시 배치함). HWP5는 한컴이 캐시를 그대로 그리는 파일이 있어서, 글자 폭을 어림해 줄을 나눠 `PARA_LINE_SEG`에 쓴다(#43).

- 지원 포맷: HWP 5.0, HWPX. 배포용 HWP 문서는 읽기만 한다(저장·변환하면 복사·인쇄 제한이 사라지므로 거부).
  HWP 3.x, HWPML(.hml), 암호 문서는 지원하지 않는다(`UnsupportedFileError`).
- 의존성: lxml (Python ≥ 3.13).

개발 자료는 [docs/](docs/README.md), 기여 방법은 [CONTRIBUTING.md](https://github.com/k2sebeom/pyhangeul/blob/main/CONTRIBUTING.md)에 있다.

## 고지

본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
번들 템플릿과 참고 구현의 출처는 [NOTICE](https://github.com/k2sebeom/pyhangeul/blob/main/NOTICE)에 있다.
