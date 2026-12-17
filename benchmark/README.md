# 벤치마크

실제 정부 HWP/HWPX 문서로 pyhangeul을 재 보는 곳이다. 테스트 모음(`tests/`)이 아니다: 통과·실패 대신
점수를 HTML 보고서로 남기고, 직접 만든 픽스처가 놓치는 것을 찾는다(#50, #79). 나쁜 점수가 나온 문서는 원인을
한 쪽짜리 픽스처로 줄여 `tests/`에 넣고, 문서 모델이 다루지 못하는 기능은 GitHub 이슈로 연다.

## 구성

| 경로 | 내용 |
|---|---|
| `set.toml` | 문서마다 출처(정책브리핑 내려받기 주소·보도자료 쪽), 원본 sha256, 라이선스와 그 근거 |
| `set/<id>` | 정리한 문서 20개(HWP 5 9개, HWPX 11개; 같은 보도자료의 HWP·HWPX 쌍 4개) |
| `set/pdf/<id>.pdf` | 한컴 뷰어 PDF(정답) |
| `set/manifest.json` | 파일마다 sha256, 바꾼 문자열·이미지 수, PDF를 찍은 파일·뷰어 버전·글꼴 파일 |
| `baseline.json` | 받아들인 점수. 보고서는 이것과 비교한다 |
| `features.py` | 파일이 쓰는 기능 태그(olefile/zip/lxml, pyhangeul을 쓰지 않는다) |
| `clean.py` | 개인정보·이미지·메타데이터 정리, 남은 것 검사 |
| `set.py` | 한컴 뷰어로 정답 PDF 찍기 |
| `run.py`, `report.py` | 점수 매기기, HTML 보고서(`out/`, git 제외) |

## 문서

korea.kr(정책브리핑) 보도자료 첨부 문서 2천여 개에서 골랐다. 조건:

- **라이선스**: 출처 쪽에 "이 자료는 텍스트에 한하여 공공누리 제1유형(출처표시)의 조건에 따라 이용할 수
  있습니다"가 있다. 사진·이미지는 이용 허락에 들지 않으므로, 그림 개체(크기·자르기·테두리)는 그대로 두고 이미지
  데이터만 같은 픽셀 크기의 회색 자리표시로 바꿨다. 출처: 정책브리핑(www.korea.kr), 문서마다 `set.toml`.
- **개인정보**: 사람 이름(담당자, 공무원, 연구자, 강사, 외국 인사), 전화번호, 전자우편, 생년월일을 같은 글자
  수의 자리표시(한글 ○, 숫자 0, 영문 x)로 바꿨다. 본문·표·머리말·필드·미리보기 글·`DocOptions/_LinkDoc` 같은
  숨은 스트림, 요약 정보·메타데이터의 작성자와 날짜까지. 지운 문자열 목록은 커밋하지 않는다(그 자체가
  개인정보다). 제목에 든 이름도 같은 자리표시다.
- **보안**: 배포용·암호·OLE·동영상·문서 이력·변경 추적이 없다.
- **글꼴**: 글자의 95% 이상이 이 기계에 설치된 글꼴이다(휴먼명조, 맑은 고딕, 함초롬, 굴림, 돋움 …). 나머지(대개
  제목의 HY헤드라인M·한양중고딕)는 한컴 뷰어와 `to_html`이 서로 다른 글꼴로 바꿔 그리므로 그만큼 렌더 점수가
  낮게 나온다. 보고서에 문서마다 설치되지 않은 글꼴을 적는다.
- **다양성**: 기능이 넓게 퍼지게 골랐다. 표(겹친 표, 200칸 넘는 표), 그림(JPEG/PNG/BMP), 머리말·꼬리말, 각주,
  쪽 번호, 감추기, 구역 여러 개, 누름틀, 하이퍼링크, 글자 겹치기, 자동·새 번호, 글상자, 사각형·선·묶음;
  HWP 5.0.2–5.1.1, HWPX 8.5–13. 수식·차트·미주·다단·책갈피·타원·다각형은 조건에 맞는 문서가 없어 빠졌다.

정리는 원본 바이트를 그대로 두고 바뀐 스트림·부분만 다시 썼다. 문서 버전, 줄 캐시처럼 한컴이 쓴 것이 남는다.
`clean.check`가 모든 스트림·부분을 두 가지로 풀어 남은 것이 없는지 보고, 이름처럼 보이는 낱말과 담당자 표를
사람이 다시 읽었다. 문서를 더할 때도 같은 절차를 따른다:

```sh
uv run --group render python -I benchmark/clean.py scan FILE                       # 개인정보 후보
uv run --group render python -I benchmark/clean.py FILE benchmark/set/<id> --redact 이름,…
uv run python -I benchmark/set.py pdf <id>            # 한컴 뷰어, 대화형 데스크톱 세션
```

## 점수 매기기

```sh
uv run --group render python -I benchmark/run.py                    # out/report/index.html
uv run --group render python -I benchmark/run.py --no-render        # Chromium 없이
uv run --group render python -I benchmark/run.py --update-baseline  # 이 실행을 기준으로
```

문서마다 본다:

- 열기, 저장(저장한 파일이 검사기를 통과하고 다시 열리는지), HWP 5 → HWPX 변환(변환본의 Markdown이 같은지)
- 글 완전성: 파일에서 바로 읽은 문단·표·그림(`tests/textcheck.py`)이 Markdown에 다 있는지, 한컴 PDF 글자 중
  Markdown에 없는 것
- 기능 범위: `features.py`가 파일에서 찾은 기능마다 문서 모델과 HTML이 보여 주는 수. 모델이 아직 다루지 않는
  기능(새 번호, 글자 겹치기, 감추기 …)은 "not modelled"로 센다
- 렌더: `to_html`(설치된 글꼴)을 Chromium으로 찍어 한컴 PDF와 쪽마다 비교한다(`tests/render/pixels.py`의
  점수: 다른 잉크 비율, 나쁜 타일). 보고서에 쪽마다 한컴·HTML·겹침 그림을 둔다. PDF를 찍은 뒤 파일이
  바뀌었으면 비교하지 않고 다시 찍으라고 적는다

보고서는 `baseline.json`과 비교해 나아진·나빠진 것을 보여 준다.
