# 선행 프로젝트 조사

pyhangeul을 만들며 읽은 프로젝트들이다. 별점과 갱신일은 2026-12-10 기준. 예전에는 `references/` 아래 git submodule로 두고
샘플 파일을 테스트 코퍼스로 썼지만, 2026-12-17에 뺐다(#73). 지금 테스트는 한컴 오피스로 만든 fixture를 쓴다
([hancom-fixtures.md](hancom-fixtures.md)). 아래의 `references/…` 경로는 각 저장소 안의 경로로 읽는다.

## 한눈에 보기

| 경로 | 언어 | 라이선스 | HWP5 읽기/쓰기 | HWPX 읽기/쓰기 | ★ | 왜 보나 |
|---|---|---|---|---|---|---|
| `kordoc` (chrisryugj) | TypeScript | MIT | ✅ / 패치 | ✅ / ✅ | 3.3k | HWP3/5·HWPX·HWPML 파서, **무손실 패치(roundtrip)**, HWP5→HWPX 변환, 배포용 복호화 |
| `hwplib` (neolord0) | Java | Apache-2.0 | ✅ / ✅ | – | 590 | **HWP5 쓰기의 사실상 표준 레퍼런스**. 레코드 단위 객체 모델, auto-setter |
| `hwpxlib` (neolord0) | Java | Apache-2.0 | – | ✅ / ✅ | 188 | HWPX 전 요소 객체 모델 + reader/writer. 빈 문서 생성기 |
| `hwp2hwpx` (neolord0) | Java | Apache-2.0 | 변환 | 변환 | 65 | HWP5→HWPX 필드 단위 대응표 ([`hwp5-hwpx-mapping.md`](hwp5-hwpx-mapping.md)) |
| `hwpx-owpml-model` (hancom-io) | C++ | Apache-2.0 | – | ✅ / ✅ | 40 | **한컴 공식** OWPML 객체 모델 |
| `dvc` (hancom-io) | C++ | Apache-2.0 | – | 검증 | 9 | 한컴 공식 HWPX 검증기 |
| `python-hwpx` (airmang) | Python | Apache-2.0 | – | ✅ / ✅ | 129 | 가장 성숙한 Python HWPX 구현. **OWPML 2024 XSD 동봉**, 함정/편차 문서가 풍부. HWPX 샘플 약 1,360개 |
| `pyhwp` (mete0r) | Python | **AGPL-3.0** | ✅ / ✗ | – | 302 | 오래된 Python HWP5 파서. 레코드 모델(`binmodel`)이 명세와 잘 대응됨 |
| `hwp.js` (hahnlee) | TypeScript | Apache-2.0 | ✅ / ✗ | – | 1.3k | 웹 HWP 뷰어. 읽기 파서가 간결해서 구조 파악용으로 좋음 |

### 라이선스 주의

- **pyhwp는 AGPL-3.0이다.** 코드를 복사하거나 포팅하면 pyhangeul 전체가 AGPL이 된다. 구조 이해용으로만 읽고, 구현은 명세와 퍼미시브 라이선스 프로젝트(MIT/Apache)를 기준으로 한다.
- Apache-2.0 코드를 포팅하면 NOTICE 고지가 필요하다. MIT는 저작권 표시가 필요하다.
- 한컴 명세를 참고했다는 고지 문구가 필요하다 ([`specs/README.md`](specs/README.md)).

## 프로젝트별 “어디를 보면 되나”

### kordoc – `references/kordoc`
- `src/hwp5/`: `record.ts`(레코드 헤더), `body.ts`(문단/컨트롤), `cfb-lenient.ts`(손상 CFB 복구), `crypto.ts`·`aes.ts`(배포용), `pw-crypto.ts`(암호 문서), `equation.ts`, `ole-chart.ts`, `to-hwpx/`(HWP5→HWPX)
- `src/hwpx/`: HWPX 파서, 수식 → LaTeX
- `src/roundtrip/`: **서식 보존 부분 수정**. `hwp5-patch.ts`, `zip-patch.ts`, `table-patch.ts`, `inline-edit.ts`, `integrity.ts`. pyhangeul의 “편집” API 설계에 직접 참고할 만하다.
- `src/hwp3/`, `src/hwpml/`: 구형 포맷
- `docs/architecture.md`, `docs/corpus.md`

### hwplib – `references/hwplib`
- `object/`: HWPFile → FileHeader / DocInfo / BodyText / BinData 모델
- `reader/`, `writer/`: 레코드별 `ForXxx.java`. 명세 표와 1:1로 대조하기 좋다.
- `writer/autosetter/`: **저장 전에 파생 값(글자 수, 개수, 컨트롤 마스크, lastInList 등)을 자동으로 맞추는 로직**. 쓰기를 구현할 때 필수로 읽어야 한다.
- `util/compoundFile/`: CFB 읽기/쓰기 래퍼(Apache POI)
- `tool/`: `paragraphadder`(문단 복사), `textextractor`(텍스트 추출), `blankfilemaker`(빈 파일 생성), `objectfinder`(개체 찾기), `TableCellMerger`(셀 병합)
- 이슈 트래커에 실전 함정(인스턴스 ID, 셀 줄바꿈 LineSeg 등)이 많이 쌓여 있다.

### hwpxlib – `references/hwpxlib`
- `object/content/{header_xml,section_xml}`: 요소별 클래스
- `reader/`, `writer/`: 파트별 리더/라이터
- `tool/blankfilemaker`: 한글이 여는 최소 HWPX 문서
- `testFile/`: 실제 한글 저장본 49개(`reader_writer/*.hwpx` 기능별 샘플)

### hwp2hwpx – `references/hwp2hwpx`
- `src/main/java/kr/dogfoot/hwp2hwpx/{header,section}`: 대응 관계와 값 변환(`util/ValueConvertor.java`)
- `test/<기능>/`에 **기능별 hwp/hwpx 쌍**이 있다(표, 그림, 수식, 필드, 각주, 양식 개체 등 약 45종). 같은 문서의 두 포맷이 같은 IR로 읽히는지 확인하는 테스트에 가장 적합하다.

### hwpx-owpml-model / dvc – 한컴 공식
- `OWPML/Class/**`: 요소별 C++ 클래스. 스키마에 없는 기본값이나 직렬화 순서를 확인할 때 쓴다.
- `dvc`: 검증 규칙 (Windows 빌드)

### python-hwpx – `references/python-hwpx`
- `DevDoc/OWPML SCHEMA/*.xml`: **OWPML 2024 XSD** (Core/Header/Body/ParaList/MasterPage/Version/History)
- `DevDoc/hwpml형식문서.txt`: HWPML 명세 텍스트판
- `docs/known-traps.md`: 한글이 실제로 어떻게 동작하는지 관측한 함정들(lineseg 캐시, IDRef가 위치로 해석되는 문제, 고아 BinData 등)
- `docs/owpml-deviations.md`: 스키마와 실제 저장본의 편차(DEV-xxx)
- `docs/schema-overview.md`, `docs/safe-write-contract.md`, `docs/mutation-semantics.md`: API 설계 참고
- `src/hwpx/oxml/`: lxml 기반 모델
- `tests/fixtures/`: HWPX 코퍼스

### pyhwp – `references/pyhwp` (AGPL, 읽기만)
- `src/hwp5/binmodel/`: 레코드 모델 정의. 명세 필드명과 가깝다.
- `src/hwp5/recordstream.py`, `treeop.py`, `dataio.py`, `distdoc.py`
- `src/hwp5/xsl/`, `hwp5odt.py`: HWP → ODT 변환 (XSLT)

### hwp.js – `references/hwp.js`
- `packages/parser/`: 간결한 TS 파서. 처음 구조를 파악할 때 읽기 좋다.

## 서브모듈로 넣지 않은 관련 프로젝트 (필요할 때 참고)

| 프로젝트 | 설명 |
|---|---|
| [edwardkim/rhwp](https://github.com/edwardkim/rhwp) (MIT, Rust/WASM, ★4.2k) | **가장 완성도 높은 구현.** HWP5·HWPX 읽기/쓰기, 렌더링·조판, HML 가져오기, 3,400개 이상의 테스트. 저장소가 너무 커서(`mydocs/`에 png만 3GB 이상) 서브모듈에서 뺐다. 필요하면 GitHub에서 직접 본다. `mydocs/`의 작업 보고서와 [Discussions](https://github.com/edwardkim/rhwp/discussions)에 포맷 관련 발견이 많다 |
| [ohah/hwpjs](https://github.com/ohah/hwpjs) (MIT, JS) | HWP → JSON/Markdown/HTML |
| [iyulab/unhwp](https://github.com/iyulab/unhwp) (MIT, Rust) | HWP/HWPX → Markdown, 스트리밍, Python 바인딩 |
| [ai-screams/HwpForge](https://github.com/ai-screams/HwpForge) (Apache-2.0, Rust) | Markdown → HWPX, JSON 왕복 편집 |
| [Ahnd6474/jakal-hwpx](https://github.com/Ahnd6474/jakal-hwpx) (MIT, Python) | HWP/HWPX 읽기·쓰기 Python 라이브러리. 경쟁 프로젝트로 볼 만함 |
| [psychofict/hwpkit](https://github.com/psychofict/hwpkit) (MIT, Python) | 순수 Python HWP 바이너리 편집(CFB 재작성) |
| [airmang/python-hwpx-automation](https://github.com/airmang/python-hwpx-automation) | python-hwpx 기반 MCP 서버 |
| [kwakseongjae/auto-hwp](https://github.com/kwakseongjae/auto-hwp) | Rust/wasm HWP·HWPX 편집 엔진 |
| [mete0r/hypua2jamo](https://github.com/mete0r/hypua2jamo) | 한양 PUA 옛한글 → 유니코드 자모 |
| [hancom-io/metatag-ex](https://github.com/hancom-io/metatag-ex) | OWPML 모델 기반 메타태그 추출 |
| GitHub topics: [hwp](https://github.com/topics/hwp), [hwpx](https://github.com/topics/hwpx), [owpml](https://github.com/topics/owpml), [hwp5](https://github.com/topics/hwp5) | 새 프로젝트 탐색 |
