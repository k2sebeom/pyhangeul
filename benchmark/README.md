# 정부 문서 벤치마크

실제 정부 HWP/HWPX 문서로 pyhangeul을 재 보는 곳이다. 테스트 모음(`tests/`)이 아니다: 통과·실패 대신
점수를 보고서로 남기고, 직접 만든 픽스처가 놓치는 것을 찾는다(#50). 나쁜 점수가 나온 문서는 원인을 한 쪽짜리
픽스처로 줄여 `tests/`에 넣는다.

`tests/`는 한컴 뷰어 없이 어디서나 돈다. 벤치마크는 문서를 내려받고, 정답 PDF를 찍으려면 한컴 뷰어가 있는
Windows 기계가 필요하다(`docs/render-check.md`).

## 구성

| 경로 | git | 내용 |
|---|---|---|
| `fetch.py` | ✅ | korea.kr 보도자료 첨부 HWP/HWPX 내려받기 |
| `features.py` | ✅ | 파일마다 쓰는 기능 태그 |
| `pick.py` | ✅ | 기능이 고르게 퍼진 벤치마크 집합 고르기, 한컴 뷰어로 PDF 찍기 |
| `run.py` | ✅ | 벤치마크 집합 점수 매기기, 보고서 |
| `gov/REPORT.md`, `gov/results/` | ❌ | `run.py` 결과(실행마다 JSON, `latest.json`) |
| `gov/` | ❌ | 내려받은 문서와 결과. 공공누리 유형이 섞여 있어 배포하지 않는다 |
| `gov/manifest.jsonl` | ❌ | 파일마다 출처 URL, 제목, 날짜, sha256 |
| `gov/features.jsonl` | ❌ | 파일마다 형식, 버전, 기능 태그 |
| `gov/selected.jsonl` | ❌ | 고른 벤치마크 집합 |
| `gov/korea-kr/` | ❌ | 문서 |
| `gov/pdf/` | ❌ | 한컴 뷰어 PDF(정답), `status.json` |

## 만들기

```sh
uv run python benchmark/fetch.py korea-kr --years 2010-2026 --months 2,6,10
uv run python benchmark/fetch.py korea-kr --ministry A00038 --years 2015,2021,2026  # 부처 필터
uv run python -I benchmark/features.py          # features.jsonl, 기능별 파일 수
uv run python -I benchmark/pick.py select --size 100
uv run python -I benchmark/pick.py pdf          # 한컴 뷰어 필요
```

부처 필터(`--ministry`, korea.kr repCode)는 드문 기능을 찾을 때 쓴다: 국가데이터처(A00038)는 차트·배포용,
교육부(A00002)는 수식, 법제처(A00011)는 각주가 많다.

## 점수 매기기

```sh
uv run --group render python -I benchmark/run.py   # gov/REPORT.md, gov/results/latest.json
```

문서마다 본다:

- 열기, 저장(저장한 파일이 검사기를 통과하고 다시 열리는지), HWP 5 → HWPX 변환(변환본의 Markdown이 같은지)
- Markdown 완전성: pyhangeul을 거치지 않고 파일에서 바로 읽은 문단·표·그림(`tests/textcheck.py`)이 다 있는지
- 한컴 PDF 글자 중 Markdown에 없는 것(`pdf_letter_gap`). 한컴 PDF의 글 레이어는 일부 글꼴의 글자가 빠지고 표
  행의 낱말 순서가 바뀌어서 줄 단위가 아니라 글자 수로 비교한다. 쪽마다 나오는 머리말·꼬리말·반복되는 표 제목 줄은
  뺀다. 남는 차이는 대개 수식(#52), EMF/WMF 그림·OLE 미리보기 안의 글이다.

`REPORT.md`는 직전 실행과 비교해 나아진·나빠진 문서를 적는다. 픽셀 비교는 렌더 테스트 모음(#48)이 들어오면 더한다.

## 글꼴

정부 문서는 대부분 한컴 오피스와 함께 오는 글꼴을 쓴다(100개 문서의 한글 글자 비율: 휴먼명조 47%,
한양중고딕 17%, 맑은 고딕 10%, 한양신명조 5%; 제목은 HY헤드라인M·HY견고딕). 한컴 뷰어는 설치되지 않은 글꼴을
대체해 찍으므로, PDF를 찍기 전에 문서가 쓰는 글꼴을 설치해야 정답이 문서 작성자가 본 모양이 된다(#51).
