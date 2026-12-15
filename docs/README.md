# pyhangeul 개발 자료

순수 Python으로 HWP 5.0과 HWPX를 **읽고 쓰는** 라이브러리를 만들기 위해 모은 자료다.

| 문서 | 내용 |
|---|---|
| [specs/README.md](specs/README.md) | 한컴 공식 명세 PDF(`specs/hancom/`), 사용 조건(고지 문구 의무), OWPML 스키마 위치 |
| [hwp5/overview.md](hwp5/overview.md) | HWP 5.0 바이너리: CFB, FileHeader, 압축, 레코드, 태그/제어문자/컨트롤 ID 표, 쓰기 주의점 |
| [hwp5/hancom-verified-rules.md](hwp5/hancom-verified-rules.md) | 명세 밖에서 한글이 실제로 검사하는 규칙(빈 문단, lastInList, 표 구조, 메모 꼬리 등)과 근거 |
| [hwpx/overview.md](hwpx/overview.md) | HWPX: 패키지 구조, 네임스페이스, header/section 구조, 쓰기 체크리스트 |
| [hwp5-hwpx-mapping.md](hwp5-hwpx-mapping.md) | 두 포맷의 개념 대응표와 hwp2hwpx 변환 코드 위치 |
| [render-check.md](render-check.md) | 한컴 뷰어로 PDF를 찍어 정답으로 비교하기: 설정, 샘플·변환 비교, 정부 문서 정답 PDF, 한계 |
| [references.md](references.md) | `references/` 서브모듈 프로젝트 조사: 라이선스, 기능, 봐야 할 파일 |
| [bibliography.md](bibliography.md) | 웹 자료 링크 |

## 추천 읽기 순서

1. `hwp5/overview.md`를 읽은 뒤 명세 PDF 1~4장을 본다. 이어서 `references/hwp.js/packages/parser`로 읽기 흐름을 익힌다.
2. `hwpx/overview.md`를 읽고, 샘플 `.hwpx`를 직접 풀어 보면서 OWPML XSD를 대조한다.
3. `hwp5-hwpx-mapping.md`를 읽은 뒤 hwp2hwpx 코드를 보며 공통 IR을 설계한다.
4. 쓰기를 구현할 때는 hwplib `writer/autosetter`, hwpxlib `writer`, python-hwpx `docs/known-traps.md`를 본다.
5. 편집 API를 설계할 때는 kordoc `src/roundtrip`과 python-hwpx의 mutation 문서를 참고한다.

## 테스트 코퍼스 (서브모듈 안의 샘플 파일)

| 위치 | .hwp | .hwpx |
|---|---|---|
| `references/python-hwpx` | 18 | ~1,360 |
| `references/hwp2hwpx/test/<기능>/` | 49 | 41 (기능별 쌍) |
| `references/hwplib` | 44 | – |
| `references/hwpxlib/testFile` | – | 49 |
| `references/pyhwp` | 36 | – |
| `references/kordoc` | 2 | 10 |

> 각 저장소의 라이선스가 샘플 파일에도 적용될 수 있다. 픽스처를 이 저장소로 복사하기 전에 확인할 것.
