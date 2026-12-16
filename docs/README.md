# pyhangeul 개발 자료

순수 Python으로 HWP 5.0과 HWPX를 **읽고 쓰는** 라이브러리를 만들기 위해 모은 자료다.

| 문서 | 내용 |
|---|---|
| [specs/README.md](specs/README.md) | 한컴 공식 명세 PDF(`specs/hancom/`), 사용 조건(고지 문구 의무), OWPML 스키마 위치 |
| [hwp5/overview.md](hwp5/overview.md) | HWP 5.0 바이너리: CFB, FileHeader, 압축, 레코드, 태그/제어문자/컨트롤 ID 표, 쓰기 주의점 |
| [hwp5/hancom-verified-rules.md](hwp5/hancom-verified-rules.md) | 명세 밖에서 한글이 실제로 검사하는 규칙(빈 문단, lastInList, 표 구조, 메모 꼬리 등)과 근거 |
| [hwpx/overview.md](hwpx/overview.md) | HWPX: 패키지 구조, 네임스페이스, header/section 구조, 쓰기 체크리스트 |
| [hwp5-hwpx-mapping.md](hwp5-hwpx-mapping.md) | 두 포맷의 개념 대응표와 hwp2hwpx 변환 코드 위치 |
| [hancom-fixtures.md](hancom-fixtures.md) | 한컴 오피스(COM)로 만든 테스트 fixture와 한컴 판정: 만드는 법, 자동화에서 알게 된 것 |
| [render-check.md](render-check.md) | 한컴 뷰어로 PDF를 찍어 정답으로 비교하기: 설정, 샘플·변환 비교, 정부 문서 정답 PDF, 한계 |
| [references.md](references.md) | 선행 프로젝트 조사: 라이선스, 기능, 봐야 할 파일(저장소에는 넣지 않는다) |
| [bibliography.md](bibliography.md) | 웹 자료 링크 |

## 추천 읽기 순서

1. `hwp5/overview.md`를 읽은 뒤 명세 PDF 1~4장을 본다. 이어서 [hwp.js](https://github.com/hahnlee/hwp.js)의 `packages/parser`로 읽기 흐름을 익힌다.
2. `hwpx/overview.md`를 읽고, 샘플 `.hwpx`를 직접 풀어 보면서 OWPML XSD를 대조한다.
3. `hwp5-hwpx-mapping.md`를 읽은 뒤 hwp2hwpx 코드를 보며 공통 IR을 설계한다.
4. 쓰기를 구현할 때는 hwplib `writer/autosetter`, hwpxlib `writer`, python-hwpx `docs/known-traps.md`를 본다.
5. 편집 API를 설계할 때는 kordoc `src/roundtrip`과 python-hwpx의 mutation 문서를 참고한다.

## 테스트 코퍼스

한컴 오피스 2024가 만든 `tests/fixtures/hancom/`(82쌍, 같은 문서를 HWP와 HWPX로 저장)이 코퍼스다.
만드는 법과 한계는 [hancom-fixtures.md](hancom-fixtures.md)에 있다. 다른 라이브러리의 샘플 파일은 쓰지 않는다.
