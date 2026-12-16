# 공식 명세 / 스키마

## 1. 한컴 공개 문서 (`hancom/`)

출처: 한컴 다운로드센터 – <https://www.hancom.com/support/downloadCenter/hwpOwpml>
실제 파일 CDN: `https://cdn.hancom.com/link/docs/<파일명>` (같은 이름의 `.hwp` 판도 있음)

| 파일 | 내용 | 쪽수 | 비고 |
|---|---|---|---|
| `한글문서파일형식_5.0_revision1.3.pdf` | **HWP 5.0 바이너리 포맷 본 명세** (2018-11-08) | 95 | 1순위 문서. FileHeader, DocInfo, BodyText 레코드 전부 |
| `한글문서파일형식_수식_revision1.3.pdf` | 수식(EQEDIT) 스크립트 문법 | 33 | HWP/HWPX 공통 (수식은 스크립트 문자열로 저장됨) |
| `한글문서파일형식_차트_revision1.2.pdf` | 차트 개체(HWP 내 OLE 차트) 포맷 | 47 | |
| `한글문서파일형식_배포용문서_revision1.2.pdf` | 배포용 문서(`ViewText/`) 암호화 방식 | 11 | 읽기 전용 문서 복호화에 필요 |
| `한글문서파일형식3.0_HWPML_revision1.2.pdf` | HWP 3.0 바이너리 + **HWPML 2.x(XML, .hml)** | 153 | HWPML은 OWPML(HWPX)의 직계 조상 → 요소/속성 의미 해석에 매우 유용 |

### 사용 조건 (요약 – 원문은 다운로드 페이지)

- 열람은 자유. 복사·배포·게재는 **원본 그대로(수정 금지)** 만 허용되고, 최신판을 포함해야 함.
- 명세를 참고해 개발한 결과물의 저작권은 개발자에게 있음.
- 단, **결과물의 UI·매뉴얼·도움말·소스에 다음 문구를 반드시 기재**해야 함 (없는 구성물은 생략):
  > 본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
- 한컴은 명세의 정확성을 보증하지 않음 → 실제 파일/한컴 오피스 동작이 진짜 정답(“oracle”).

> pyhangeul README와 소스 헤더에 위 문구를 넣어야 한다.

## 2. HWPX / OWPML

- **국가표준 KS X 6101** (개방형 워드프로세서 마크업 언어, OWPML). 최신 개정은 2024년판으로 추정되며,
  원문은 유료로 [e나라표준인증](https://standard.go.kr) / 한국표준협회(KSA)에서 구매해야 함. 무료 공개본 없음.
- 무료로 구할 수 있는 대체 자료:
  - **OWPML 2024 XSD** – [python-hwpx](https://github.com/airmang/python-hwpx)의 `DevDoc/OWPML SCHEMA/*.xml`
    (Core / Header / Body / ParaList / MasterPage / Version / Document History). 요소·속성·열거값과 한국어 `xs:documentation` 주석이 들어 있다.
    네임스페이스가 `http://www.owpml.org/owpml/2024/...`로 되어 있지만, **실제 한컴 저장본은 `http://www.hancom.co.kr/hwpml/2011/...`를 쓴다** ([`../hwpx/overview.md`](../hwpx/overview.md) 참고).
  - **한컴 공식 OWPML C++ 모델** – [hancom-io/hwpx-owpml-model](https://github.com/hancom-io/hwpx-owpml-model) (Apache-2.0). 모든 요소가 클래스(`OWPML/Class/**`)로 구현되어 있어 스키마 대용으로 쓸 수 있음.
  - **한컴 DVC (HWPX validation checker)** – [hancom-io/dvc](https://github.com/hancom-io/dvc).
  - python-hwpx의 [`docs/owpml-deviations.md`](https://github.com/airmang/python-hwpx/blob/main/docs/owpml-deviations.md): 스키마와 실제 한컴 저장본이 다른 지점 모음.
- HWPML 2.x 명세(위 3.0 문서 후반부)는 OWPML 요소 대부분과 1:1로 대응하므로 속성 의미를 찾을 때 함께 본다.

## 3. 텍스트 추출본

명세 PDF는 `pdftotext -layout`으로 바로 grep할 수 있다:

```bash
pdftotext -layout "docs/specs/hancom/한글문서파일형식_5.0_revision1.3.pdf" /tmp/hwp5.txt
grep -n "HWPTAG_" /tmp/hwp5.txt
```
