# 웹 자료 모음

## 공식 / 표준
- 한컴 다운로드센터 – HWP/OWPML 문서 형식: <https://www.hancom.com/support/downloadCenter/hwpOwpml>
  (명세 파일: `https://cdn.hancom.com/link/docs/한글문서파일형식_5.0_revision1.3.pdf` 등, [`specs/README.md`](specs/README.md))
- 한컴 GitHub (hwpx-owpml-model, dvc, metatag-ex): <https://github.com/hancom-io>
- KS X 6101 (OWPML) – e나라표준인증: <https://standard.go.kr> (유료)
- MS-CFB (Compound File Binary) 명세: <https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-cfb/53989ce4-7b05-4f8d-829b-d08d6148375b>
- MS-OLEPS (Property Set, `\x05HwpSummaryInformation`용): <https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-oleps/>
- OCF/OPF (HWPX의 container.xml, content.hpf가 따르는 EPUB 규격): <https://www.w3.org/TR/epub-33/>

## HWP 5.0 해설
- fileformats.org – HWP 5.0 명세를 영어로 정리하고 pyhwp와 달라지는 지점을 표시한 페이지 묶음:
  - 개요 <https://fileformats.org/document/word-processing/hwp/>
  - 스트림/헤더/레코드 <https://fileformats.org/document/word-processing/hwp/stream/>
  - DocInfo 레코드 <https://fileformats.org/document/word-processing/hwp/docinfo/>
  - 문단과 컨트롤 <https://fileformats.org/document/word-processing/hwp/paragraph/>
  - 표/그림/그리기 개체 <https://fileformats.org/document/word-processing/hwp/object/>
  - 기타 스트림/배포용 문서 <https://fileformats.org/document/word-processing/hwp/storage/>
- pyhwp 문서: <https://pyhwp.readthedocs.io>
- kordoc 저자 글 “Parsing Korea's HWP government documents into Markdown for LLMs”: <https://dev.to/chrisryugj/parsing-koreas-hwp-government-documents-into-markdown-for-llms-1g8k>

## HWPX 해설
- 한컴 블로그 – HWP·HWPX 데이터 추출: 포맷 구조와 오픈소스 라이브러리: <https://blog.hancom.com/en/hwp-hwpx-data-extraction-format-library/>
- 한컴 블로그 – RAG 전처리를 위한 HWP/HWPX 파싱(표 구조): <https://blog.hancom.com/en/hwp-hwpx-data-extraction-table-parsing/>
- rhwp Discussions (lineseg 비표준 등 포맷 관련 발견): <https://github.com/edwardkim/rhwp/discussions>
- FireEye HWPX 제로데이 분석 (`hp:lineseg` 파싱 구조를 엿볼 수 있음, 보안 관점): <https://media.kasperskycontenthub.com/wp-content/uploads/sites/43/2016/02/20081603/FireEye_HWP_ZeroDay.pdf>
- python-hwpx 문서 사이트(context7 색인): <https://context7.com/airmang/python-hwpx>

## 배경 / 동향
- 행정안전부: 2026-05-18부터 온나라 시스템에서 HWP 첨부를 제한하고 HWPX를 의무화 (위 한컴 블로그 표 파싱 글에서 언급)
- HWPX는 한컴오피스 2021년부터 기본 저장 형식
- Wikipedia – Hangul (word processor): <https://en.wikipedia.org/wiki/Hangul_(word_processor)>
