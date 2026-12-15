# 한컴 뷰어 PDF 렌더 확인

한컴은 CI에 없지만, 한컴오피스 뷰어가 설치된 Windows 기계에서는 한컴이 그린 모양을 PDF로 남길 수 있다.
이 PDF를 정답으로 삼아 pyhangeul이 쓴 문서, 변환한 문서를 비교한다.

## 준비 (기계·계정마다 한 번)

- 한컴오피스 2024 뷰어(무료). 경로는 `scripts/hancom_print.py`의 `VIEWER`
- 대화 상자 없이 파일로 인쇄하는 기본 프린터:

  ```powershell
  Add-PrinterPort -Name C:\pdfout\out.pdf
  Add-Printer -Name HncPDF -DriverName "Microsoft Print to PDF" -PortName C:\pdfout\out.pdf
  Set-PrintConfiguration -PrinterName HncPDF -PaperSize A4
  # 그리고 HncPDF를 이 계정의 기본 프린터로 (기본 프린터는 계정마다 따로다)
  ```
- **대화형 데스크톱 세션**(RDP 접속 중)에서 실행한다. 서비스·SSM 세션(세션 0)에서는 뷰어가 문서를 열지 않는다.
  RDP 연결이 끊긴 상태에서도 화면을 그리지 않으므로 연결해 둔다.
- `uv sync --group render` (PDF 래스터화: pypdfium2, Pillow)

## 쓰는 법

한 번에 (샘플 만들기 → 모두 인쇄 → 쌍마다 비교 → 보고서):

```sh
uv run --group render python scripts/render-check.py            # hancom-check/
uv run --group render python scripts/render-check.py --reuse    # 원본보다 새 PDF는 다시 찍지 않는다
```

`make-hancom-check.py`가 쓰는 `pairs.json`의 쌍(같은 샘플의 HWP·HWPX, 변환본과 원본, 편집본과 원본)을
비교해 `hancom-check/pdf/REPORT.md`에 인쇄 결과와 쌍마다 가장 나쁜 쪽의 점수를 적고, 다른 쪽의 겹침 그림을
`hancom-check/pdf/diff/`에 남긴다. 편집본이 아닌 쌍이 0.05를 넘거나 인쇄에 실패하면 끝 상태가 1이다.
편집본은 원래 달라서 점수로 판정하지 않는다: 겹침 그림에서 편집한 자리만 바뀌었는지 본다.
`make-hancom-check.py`는 파일마다 pyhangeul이 다시 읽은 모습(`doc.to_html()`, `<파일>.html`)도 쓴다. 한컴 PDF와
나란히 보면 pyhangeul이 쓴 것과 한컴이 그린 것의 차이를 가를 수 있다(HTML은 줄·쪽을 나누지 않는다).
파일 95개(원본 포함) 인쇄에 7분쯤 걸린다.

따로 돌리기:

```sh
# 한컴 확인 샘플을 만들고 PDF로 찍는다
uv run python scripts/make-hancom-check.py
uv run python scripts/hancom_print.py hancom-check/*.hwp hancom-check/*.hwpx --out hancom-check/pdf

# 두 렌더 비교 (쪽마다 점수, --diff는 차이 겹침 그림)
uv run --group render python scripts/pdf_compare.py a.pdf b.pdf --diff out/
```

비교할 쌍:
- 같은 샘플의 `.hwp`와 `.hwpx`: pyhangeul이 같은 코드로 만들었으니 한컴도 같게 그려야 한다
- 변환본 `converted_*.hwpx`와 원본 `.hwp`: 변환이 모양을 지키는지
- 편집본 `edited_*`와 원본: 바뀐 자리만 달라야 한다

점수는 흰색이 아닌 픽셀 중 상대 쪽 근처(기본 1픽셀)에 같은 색이 없는 비율이다. 0이면 같고,
글자가 적은 쪽에서는 1픽셀 밀림만으로도 0.01~0.03이 나온다. 0.05 이상이면 겹침 그림을 본다.

## 정부 문서 정답 PDF

`golden/gov/`(git 제외, 공공누리 유형이 섞여 있어 배포하지 않는다)에 korea.kr 보도자료 첨부 HWP/HWPX를 모으고,
기능이 고르게 퍼진 100개를 골라 PDF로 찍는다.

```sh
uv run python scripts/fetch-gov-corpus.py korea-kr --years 2010-2026 --months 2,6,10
uv run python scripts/fetch-gov-corpus.py korea-kr --ministry A00038 --years 2015,2021,2026  # 부처 필터
uv run python -I scripts/gov-corpus-features.py           # features.jsonl, 기능별 파일 수
uv run python -I scripts/gov-corpus-golden.py select --size 100
uv run python -I scripts/gov-corpus-golden.py pdf
```

부처 필터(`--ministry`, korea.kr repCode)는 드문 기능을 찾을 때 쓴다: 국가데이터처(A00038)는 차트·배포용,
교육부(A00002)는 수식, 법제처(A00011)는 각주가 많다.

## 뷰어가 하는 일, 알아 둘 점

- `HwpViewer.exe /p 파일`은 기본 프린터로 인쇄하고 끝난다. 문서에 저장된 **인쇄 방식**을 따른다:
  PrintMethod 4는 모아 찍기(한 장에 두 쪽), 1/3/6은 용지에 맞춰 줄이기. 정부 파일의 약 30%가 이 값을 갖고 있어서
  `hancom_print.py`는 PrintMethod만 0으로 바꾼 임시 사본을 인쇄한다(HWPX `settings.xml`, HWP5 DocInfo `DOC_DATA`의
  PrintInfo 항목 0x4006). 원본 파일은 건드리지 않는다.
- 숨은 설명이 있는 문서는 "문서 보안 설정이 [높음]…[숨은 설명]을 제외하고 문서를 열까요?"를 묻는다. 숨은 설명은
  인쇄되지 않으므로 자동으로 "열기"를 누른다(WPF 대화 상자라 UI Automation으로 찾고, 단추는 포커스 + Enter).
  다른 대화 상자(예: "파일이 손상되었습니다")는 시간 초과로 끝나고 화면 캡처 `*.timeout.png`를 남긴다.
- **굵게가 PDF에 나오지 않는다.** 한컴 저장본도 같으니 뷰어/드라이버의 한계다. 굵게는 PDF로 확인할 수 없다.
- 설치되지 않은 글꼴(휴먼명조, HY헤드라인M 등)은 대체된다. PDF는 "이 기계의 뷰어가 그린 모양"이다.
- 클릭해 편집하기, 대화 상자의 값, 저장 후 다시 열기 같은 확인표 항목은 사람이 본다.
- Git Bash에서 뷰어를 직접 부를 때는 `MSYS_NO_PATHCONV=1`을 둔다. 아니면 `/p`가 `P:/`로 바뀌어 빈 문서가 열린다.
