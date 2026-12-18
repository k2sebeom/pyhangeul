<p align="center">
  <img src="docs/_static/logo.svg" alt="pyhangeul" width="112">
</p>

<h1 align="center">pyhangeul</h1>

<p align="center">
  <b>HWP 5.0 · HWPX 문서를 읽고 쓰는 순수 Python 라이브러리</b><br>
  Read, edit and write Hancom Office documents in pure Python
</p>

<p align="center">
  <a href="https://github.com/k2sebeom/pyhangeul/actions/workflows/ci.yml"><img src="https://github.com/k2sebeom/pyhangeul/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/k2sebeom/pyhangeul/actions/workflows/docs.yml"><img src="https://github.com/k2sebeom/pyhangeul/actions/workflows/docs.yml/badge.svg" alt="Docs"></a>
  <a href="https://pypi.org/project/pyhangeul/"><img src="https://img.shields.io/pypi/v/pyhangeul?logo=pypi&logoColor=white" alt="PyPI"></a>
  <img src="https://img.shields.io/pypi/pyversions/pyhangeul?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="License: Apache-2.0">
  <img src="https://img.shields.io/badge/format-HWP%205.0%20%7C%20HWPX-1A4E9E" alt="HWP 5.0 | HWPX">
  <img src="https://img.shields.io/badge/status-alpha-orange" alt="Status: alpha">
</p>

<p align="center">
  <a href="https://k2sebeom.github.io/pyhangeul/">문서</a> ·
  <a href="https://k2sebeom.github.io/pyhangeul/guide.html">사용 안내</a> ·
  <a href="https://k2sebeom.github.io/pyhangeul/api/pyhangeul.html">API</a> ·
  <a href="https://github.com/k2sebeom/pyhangeul/tree/main/scripts/examples">예제</a> ·
  <a href="https://github.com/k2sebeom/pyhangeul/blob/main/CONTRIBUTING.md">기여하기</a>
</p>

<!-- docs-start -->

## 특징

- **두 포맷, 한 API** — `.hwp`(HWP 5.0 바이너리)와 `.hwpx`(OWPML)를 같은 객체 모델로 다룬다. 포맷은 확장자가 아니라 내용으로 판별한다.
- **한컴 오피스가 여는 파일** — 저장할 때마다 한글이 의존하는 불변식을 검사하고, 한컴 오피스 2024가 만든 fixture 88쌍으로 규칙을 보정했다.
- **편집해도 서식 유지** — 런 경계를 넘는 바꾸기, 서식 칸 채우기, 표 병합·행 넣기가 원래 글자·문단 모양을 지킨다.
- **공문서 도우미** — 항목 기호(1. 가. 1) 가) …), 붙임, 끝. 표시를 「행정업무의 운영 및 혁신에 관한 규정 시행규칙」대로 넣는다.
- **변환·내보내기** — HWP 5 → HWPX 변환, Markdown·HTML 내보내기.
- **가벼운 의존성** — 런타임 의존성은 `lxml` 하나. 한컴 오피스나 Windows가 필요 없다.

## 설치

```sh
pip install pyhangeul
# 또는
uv add pyhangeul
```

Python 3.11 이상이 필요하다. 개발 중인 main은 `pip install git+https://github.com/k2sebeom/pyhangeul.git`로 설치한다.

## 빠른 시작

```python
import pyhangeul
from pyhangeul.units import pt

# 읽기: .hwp / .hwpx 모두 같은 API
doc = pyhangeul.open("보고서.hwp")
print(pyhangeul.extract_text("보고서.hwp"))
for t in doc.tables:
    print(t.rows, t.cols, t.cell(0, 0).text)

# 편집
doc.replace("초안", "최종")
p = doc.add_paragraph("추진 배경", style="개요 1")
p.add_run(" (중요)", bold=True, size=pt(14), color="#C00000")
doc.form()["기안자"] = "주무관 ○○○"  # '기안자' 칸 옆 칸이나 누름틀을 채운다

# 저장·변환·내보내기
doc.save("보고서-최종.hwp")  # 저장 전에 검증한다(위반하면 ValidationError)
doc.save_as("보고서-최종.hwpx")  # HWP 5 → HWPX, 옮기지 못한 개체는 경고로 돌려준다
markdown = doc.to_markdown()
```

기능별 예제는 [사용 안내](docs/guide.md)에, 전체 API는 [API 문서](https://k2sebeom.github.io/pyhangeul/api/pyhangeul.html)에 있다.

## 지원 기능

두 포맷 모두 같은 범위를 지원한다(예외는 비고에 적었다).

| 기능 | 읽기 | 쓰기·편집 | 비고 |
|---|:---:|:---:|---|
| 문단·글자 | ✅ | ✅ | 글자·문단 모양, 언어별 글꼴, 자간·장평, 음영, 강조점, 줄 간격 |
| 스타일 | ✅ | ✅ | 적용·편집·추가 |
| 글머리표·문단 번호 | ✅ | ✅ | 한컴과 같은 방식으로 번호를 센다 |
| 표 | ✅ | ✅ | 테두리·배경, 병합·나누기, 행·열 넣기·지우기, 중첩 표 |
| 그림 | ✅ | ✅ | PNG·JPEG·GIF·BMP, 글자처럼 취급 또는 쪽에 배치 |
| 도형 | ✅ | ✅ | 선·사각형·글상자 만들기, 묶음·OLE 읽기 |
| 차트 | ✅ | — | HWPX만 값을 읽는다 |
| 쪽 설정 | ✅ | ✅ | 용지·방향·여백, 쪽 번호, 쪽 나누기 (새 번호로 시작·감추기는 읽기만) |
| 구역 추가 | ✅ | 🚧 | `doc.add_section()` 개발 중 |
| 머리말·꼬리말 | ✅ | ✅ | 양쪽·짝수·홀수 쪽 |
| 누름틀·서식 채우기 | ✅ | ✅ | 라벨로 칸 찾기, 체크박스 |
| 필드·하이퍼링크 | ✅ | — | 모든 종류를 읽고 내보내기에 링크로 |
| 각주·미주 | ✅ | — | |
| 수식 | ✅ | — | 한컴 수식 스크립트 |
| 문서 정보(제목·작성자) | — | 🚧 | 개발 중 |
| 배포용 문서 | ✅ | — | 복사·인쇄 제한을 지키려고 저장·변환을 거부한다 |

| 변환·내보내기 | 상태 |
|---|:---:|
| HWP 5 → HWPX | ✅ |
| HWPX → HWP 5 | 🚧 |
| Markdown (GFM) | ✅ |
| HTML (단일 파일, 글꼴 연결) | ✅ |
| 텍스트 추출 | ✅ |

✅ 지원 · 🚧 개발 중 · — 지원하지 않음

HWP 3.x, HWPML(`.hml`), 암호 문서는 지원하지 않는다(`UnsupportedFileError`).

## 한컴 호환성

pyhangeul이 쓴 파일은 한컴 오피스에서 그대로 열려야 한다. 정답은 한컴 오피스다.

- **검증기** — `save`마다 한글이 실제로 검사하는 규칙을 확인한다. 규칙과 근거는 [한컴 검증 규칙](docs/hwp5/hancom-verified-rules.md)에 있다.
- **한컴이 만든 코퍼스** — 한컴 오피스 2024로 같은 문서를 두 형식으로 저장한 88쌍(`tests/fixtures/hancom/`)과 비교한다.
- **왕복 확인** — 한컴이 pyhangeul의 파일을 열어 두 형식으로 다시 저장한 결과를 다시 읽어, 내용이 그대로인지 본다.
- **렌더 비교** — 한컴 뷰어가 찍은 PDF와 비교한다([렌더 확인](docs/render-check.md)).

자세한 검증 방법은 [사용 안내](docs/guide.md#한글-호환성-검증)에 있다.

## 로드맵

- [ ] 구역 추가: `doc.add_section()`과 구역별 쪽 설정
- [ ] HWPX → HWP 5 변환
- [ ] 문서 정보: 제목·작성자·날짜, 미리보기 텍스트 갱신

## 기여

개발 환경, 커밋 규칙, 한컴 fixture 만드는 법은 [CONTRIBUTING.md](https://github.com/k2sebeom/pyhangeul/blob/main/CONTRIBUTING.md)와
[개발 자료](docs/README.md)에 있다.

```sh
uv sync
uv run pytest -n auto   # 한컴 오피스가 없으면 한컴 테스트는 건너뛴다
```

## 고지

본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
번들 템플릿과 참고 구현의 출처는 [NOTICE](https://github.com/k2sebeom/pyhangeul/blob/main/NOTICE)에 있다.
