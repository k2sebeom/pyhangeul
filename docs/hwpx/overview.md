# HWPX (OWPML, KS X 6101) 포맷 요약

HWPX는 ZIP 패키지 안에 XML 파트를 담은 형식이다. 구조는 OOXML보다는 **EPUB/ODF(OCF + OPF)** 쪽에 가깝다.
스키마는 `references/python-hwpx/DevDoc/OWPML SCHEMA/`(OWPML 2024 XSD)에 있고, 공식 객체 모델은 `references/hwpx-owpml-model`에 있다.
아래 예시는 한글이 실제로 저장한 파일(`references/hwpxlib/testFile/reader_writer/SimpleContainer.hwpx`)에서 확인한 것이다.

## 1. 패키지 구조

```
mimetype                  "application/hwp+zip"  ← 첫 엔트리, STORED(무압축)
version.xml               hv:HCFVersion          ← STORED
META-INF/container.xml    OCF rootfiles
META-INF/manifest.xml     ODF manifest (보통 비어 있음)
META-INF/container.rdf    (선택) RDF 메타
Contents/content.hpf      OPF package: metadata / manifest / spine
Contents/header.xml       hh:head  – 글꼴, charPr, paraPr, borderFill, style, numbering …
Contents/section0.xml     hs:sec   – 본문 (구역마다 하나)
Contents/masterpage0.xml  (선택) 바탕쪽
BinData/image1.png …      임베디드 리소스 (그림은 보통 STORED)
Chart/chart1.xml          (선택) OOXML 차트
Preview/PrvText.txt       미리보기 텍스트
Preview/PrvImage.png      미리보기 이미지
settings.xml              ha:HWPApplicationSetting (커서 위치, 인쇄 설정)
```

- `mimetype`은 반드시 **첫 번째 엔트리이고 압축하지 않아야** 한다(EPUB 관례와 같음).
- `container.xml`의 rootfile은 `Contents/content.hpf`이고 media-type은 `application/hwpml-package+xml`이다.
- `content.hpf`의 `<opf:manifest>`에 모든 파트(header, section, BinData …)를 `id`/`href`/`media-type`으로 등록하고,
  `<opf:spine>`에 섹션 순서를 적는다. 그림의 `binaryItemIDRef`는 이 manifest의 `id`를 가리킨다.
- `version.xml` 예시. 속성명 `tagetApplication`의 오타는 **한컴 원본 그대로**이므로 고치면 안 된다.
  ```xml
  <hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version"
    tagetApplication="WORDPROCESSOR" major="5" minor="0" micro="5" buildNumber="0"
    os="1" xmlVersion="1.4" application="Hancom Office Hangul" appVersion="..."/>
  ```

## 2. 네임스페이스

실제 한글 저장본은 **2011 네임스페이스**를 쓴다. XSD(2024)의 `http://www.owpml.org/owpml/2024/*`와 다르므로 매핑해서 다뤄야 한다.

| prefix | URI | 용도 |
|---|---|---|
| `ha` | `http://www.hancom.co.kr/hwpml/2011/app` | settings |
| `hp` | `http://www.hancom.co.kr/hwpml/2011/paragraph` | 문단, run, 표, 개체 |
| `hp10` | `http://www.hancom.co.kr/hwpml/2016/paragraph` | 2016 확장 요소 |
| `hs` | `http://www.hancom.co.kr/hwpml/2011/section` | 구역 루트 `hs:sec` |
| `hc` | `http://www.hancom.co.kr/hwpml/2011/core` | 공통 타입(점, 채우기 등) |
| `hh` | `http://www.hancom.co.kr/hwpml/2011/head` | header.xml |
| `hhs` | `http://www.hancom.co.kr/hwpml/2011/history` | 문서 이력 |
| `hm` | `http://www.hancom.co.kr/hwpml/2011/master-page` | 바탕쪽 |
| `hv` | `http://www.hancom.co.kr/hwpml/2011/version` | version.xml |
| `hpf` | `http://www.hancom.co.kr/schema/2011/hpf` | content.hpf 확장 |
| `opf` | `http://www.idpf.org/2007/opf/` | content.hpf |
| `ooxmlchart` | `http://www.hancom.co.kr/hwpml/2016/ooxmlchart` | 차트 |
| `hwpunitchar` | `http://www.hancom.co.kr/hwpml/2016/HwpUnitChar` | 글자 단위 확장 |

한글은 모든 파트 루트에 위 네임스페이스를 **전부 선언**한다. 쓸 때도 똑같이 하는 편이 안전하다.

## 3. header.xml (= HWP5 DocInfo)

```
hh:head version=… secCnt=…
├─ hh:beginNum         (쪽/각주/미주/그림/표/수식 시작 번호)
├─ hh:refList
│  ├─ hh:fontfaces      (언어별 7종: HANGUL, LATIN, HANJA, JAPANESE, OTHER, SYMBOL, USER)
│  ├─ hh:borderFills    hh:borderFill id=…
│  ├─ hh:charProperties hh:charPr id=…   ← run의 charPrIDRef
│  ├─ hh:tabProperties
│  ├─ hh:numberings / hh:bullets
│  ├─ hh:paraProperties hh:paraPr id=…   ← p의 paraPrIDRef
│  ├─ hh:styles         hh:style id=…    ← p의 styleIDRef
│  └─ hh:memoProperties, hh:trackChanges …
├─ hh:compatibleDocument
└─ hh:docOption, hh:trackchageConfig   ← 'trackchage' 오타가 한컴 원본 그대로임
```

- 목록마다 `itemCnt` 속성이 있으므로 항목을 추가하거나 지울 때 갱신한다.
- **한글은 `*IDRef`를 id 값이 아니라 목록 안의 위치로 해석한다**(python-hwpx `docs/known-traps.md`). 그래서 id는 항상 0부터 연속된 순서로 유지해야 한다.

## 4. section*.xml (= HWP5 BodyText/SectionN)

```text
<hs:sec ...>
  <hp:p id="…" paraPrIDRef="3" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">
    <hp:run charPrIDRef="0">
      <hp:secPr …> <hp:pagePr width="59528" height="84188" …/> … </hp:secPr>   ← 첫 문단 첫 run에 구역 정의
      <hp:ctrl><hp:colPr …/></hp:ctrl>                                        ← 단 정의
    </hp:run>
    <hp:run charPrIDRef="1"><hp:t>안녕하세요</hp:t></hp:run>
    <hp:linesegarray>
      <hp:lineseg textpos="0" vertpos="0" vertsize="1000" textheight="1000"
                  baseline="850" spacing="600" horzpos="0" horzsize="42520" flags="393216"/>
    </hp:linesegarray>
  </hp:p>
</hs:sec>
```

- 텍스트 안의 탭, 줄바꿈 같은 특수 문자는 `<hp:t>` 안의 요소로 들어간다: `<hp:tab/>`, `<hp:lineBreak/>`, `<hp:nbSpace/>`, `<hp:fwSpace/>`, `<hp:hyphen/>`, `<hp:markpenBegin/End>`, `<hp:titleMark/>`. 즉 **mixed content**다.
- 표: `hp:tbl` → `hp:tr` → `hp:tc`(`hp:cellAddr`, `hp:cellSpan`, `hp:cellSz`, `hp:cellMargin`) → `hp:subList` → `hp:p`.
- 개체: `hp:pic`, `hp:rect`, `hp:ellipse`, `hp:line`, `hp:container`, `hp:equation`(수식 스크립트 = 수식 명세 문법), `hp:ole`, `hp:chart`.
- 필드: `hp:fieldBegin` / `hp:fieldEnd` (`hp:ctrl` 안). HWP5의 제어 문자 3/4에 해당한다.
- `hp:linesegarray`는 HWP5의 `PARA_LINE_SEG`와 같은 **레이아웃 캐시**다.
  텍스트를 바꾸면 **지우는 것이 안전하다**. 한글이 다시 배치한다. 잘못된 캐시가 남아 있으면 글자가 겹쳐 그려진다.
  rhwp 토론 “HWPX lineseg 필드의 기묘한 진실”(github.com/edwardkim/rhwp/discussions)도 참고한다.

## 5. 쓰기 체크리스트

1. `mimetype` 첫 엔트리 + STORED, `version.xml` 포함.
2. `content.hpf`의 manifest/spine과 실제 ZIP 엔트리를 일치시킨다(빠진 파트, 고아 BinData가 없어야 함).
3. header의 `itemCnt`, `hh:head/@secCnt` 갱신.
4. IDRef가 가리키는 대상이 존재해야 하고, id는 위치 순서와 같아야 한다.
5. 개체(그림/도형)는 OWPML 필수 하위 요소(`hp:sz`, `hp:pos`, `hp:outMargin`, `hp:shapeComment` 등)를 빠짐없이 넣어야 한다. 하나라도 빠지면 한글이 열기를 거부한다.
6. 텍스트를 편집한 문단의 `hp:linesegarray`는 제거한다.
7. 스키마와 실제 한컴 저장본이 다른 지점은 python-hwpx `docs/owpml-deviations.md`를 따른다. **스키마보다 실제 저장본이 우선이다.**
8. 검증 도구: 한컴 `references/dvc`(Windows C++), python-hwpx validator. 최종 확인은 한글로 직접 열어 본다.

## 6. 참고할 코드

| 주제 | 위치 |
|---|---|
| 전체 객체 모델 (Java, 읽기/쓰기) | `references/hwpxlib/src/main/java/kr/dogfoot/hwpxlib/{object,reader,writer}` |
| 공식 C++ 모델 | `references/hwpx-owpml-model/OWPML/Class/**` |
| Python 구현 / 함정 정리 | `references/python-hwpx/src/hwpx`, `docs/known-traps.md`, `docs/owpml-deviations.md`, `docs/schema-overview.md` |
| 빈 문서 템플릿 | hwpxlib `tool/blankfilemaker`, python-hwpx `HwpxDocument.new()` |
| 무손실 패치(부분 수정) | `references/kordoc/src/roundtrip/` (zip-patch, inline-edit, table-patch) |
