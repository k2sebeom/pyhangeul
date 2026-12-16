# HWP 5.0 ↔ HWPX 개념 대응

pyhangeul은 두 포맷을 **하나의 문서 모델(IR)** 로 다루는 것을 목표로 하므로, 두 포맷 사이의 대응 관계가 설계의 중심이 된다.
가장 정확한 자료는 `references/hwp2hwpx`(neolord0, Apache-2.0)다. hwplib 객체를 hwpxlib 객체로 필드 단위로 옮기는 코드라서,
사실상 **실행 가능한 대응표**다. 반대 방향(HWPX→HWP)은 [rhwp](https://github.com/edwardkim/rhwp)(서브모듈 아님)와 kordoc(`src/hwp5/to-hwpx`는 HWP→HWPX 방향)을 참고한다.

HWP→HWPX 변환은 `src/pyhangeul/conversion/`에 있다(kordoc `src/hwp5/to-hwpx`의 Python 이식, 규칙은
[hancom-verified-rules.md](hwp5/hancom-verified-rules.md#hwp-5--hwpx-변환)). HWPX→HWP는 아직 없다.

| HWP 5.0 | HWPX | hwp2hwpx 변환 코드 |
|---|---|---|
| `FileHeader` 버전 | `version.xml` | `Converter.java` |
| `\x05HwpSummaryInformation` | `content.hpf` `<opf:metadata>` | `ForContentHPFFile.java` |
| `DocInfo` 전체 | `Contents/header.xml` | `header/ForHeaderXMLFile.java` |
| `DOCUMENT_PROPERTIES` (시작 번호) | `hh:beginNum` | 〃 |
| `FACE_NAME` ×7 언어 | `hh:fontfaces/hh:fontface[@lang]` | `header/ForFontfaces.java`, `header/inner/ForFont.java` |
| `BORDER_FILL` | `hh:borderFill` | `header/ForBorderFills.java`, `inner/ForFillBrush.java` |
| `CHAR_SHAPE` | `hh:charPr` | `header/ForCharProperties.java` |
| `TAB_DEF` | `hh:tabPr` | `header/ForTabProperties.java` |
| `NUMBERING` / `BULLET` | `hh:numbering` / `hh:bullet` | `header/ForNumberings.java`, `ForBullets.java` |
| `PARA_SHAPE` | `hh:paraPr` | `header/ForParaProperties.java` |
| `STYLE` | `hh:style` | `header/ForStyles.java` |
| `MEMO_SHAPE`, `TRACK_CHANGE*` | `hh:memoPr`, `hh:trackChange*` | `header/ForMemoProperties.java`, `ForTrackChanges.java`, `ForTrackChangeAuthors.java` |
| `BIN_DATA` + `BinData/*` 스트림 | `content.hpf` manifest item + `BinData/*` | `ForContentHPFFile.java` |
| `BodyText/SectionN` | `Contents/sectionN.xml` | `section/ForSectionXMLFileList.java` |
| `PARA_HEADER` | `hp:p` (`paraPrIDRef`, `styleIDRef`, `pageBreak`, …) | `section/ForPara.java` |
| `PARA_TEXT` + `PARA_CHAR_SHAPE` | `hp:run[@charPrIDRef]` / `hp:t` (CharShape 경계에서 run을 나눔) | `section/ForChars.java` |
| 제어 문자 9/10/24/30/31 | `hp:tab` / `hp:lineBreak` / `hp:hyphen` / `hp:nbSpace` / `hp:fwSpace` | `section/ForChars.java` |
| `PARA_LINE_SEG` | `hp:linesegarray/hp:lineseg` | `section/ForPara.java` |
| `secd` + `PAGE_DEF`, `FOOTNOTE_SHAPE`, `PAGE_BORDER_FILL` | `hp:secPr` (`hp:pagePr`, `hp:footNotePr`, `hp:pageBorderFill`) | `section/ForSecPr.java`, `ForFootNoteEndNotePr.java` |
| `cold` | `hp:ctrl/hp:colPr` | `section/ForColPr.java` |
| `LIST_HEADER` + 하위 문단 | `hp:subList` | `section/ForSubList.java` |
| `tbl ` + `TABLE` + 셀 `LIST_HEADER` | `hp:tbl/hp:tr/hp:tc` | `section/object/ForTable.java`, `ForCell.java` |
| `gso ` + `SHAPE_COMPONENT_*` | `hp:pic`, `hp:rect`, `hp:line`, `hp:ellipse`, `hp:arc`, `hp:polygon`, `hp:curve`, `hp:container`, `hp:ole`, `hp:textart`, `hp:connectLine` | `section/object/gso/*.java`, `comm/ForShapeObject.java`, `ForShapeComponent.java` |
| `eqed` + `EQEDIT` | `hp:equation/hp:script` | `section/object/ForEquation.java` |
| `head` / `foot` | `hp:ctrl/hp:header` / `hp:footer` | `ForHeader.java`, `ForFooter.java` |
| `fn  ` / `en  ` | `hp:footNote` / `hp:endNote` | `ForFootnote.java`, `ForEndnote.java` |
| `atno` / `nwno` / `pghd` / `pgnp` | `hp:autoNum` / `hp:newNum` / `hp:pageHiding` / `hp:pageNum` | `ForAutoNum.java`, `ForNewNum.java`, `ForPageHiding.java`, `ForPageNum.java` |
| `bokm` | `hp:bookmark` | `ForBookmark.java` |
| `tdut` / `tcps` | `hp:dutmal` / `hp:compose` | `ForDutmal.java`, `ForCompose.java` |
| 필드 (`%clk`, `%hlk`, …) 제어 문자 3/4 | `hp:fieldBegin` / `hp:fieldEnd` | `section/ForFieldBegin.java` |
| 양식 개체 `FORM_OBJECT` | `hp:btn`, `hp:edit`, `hp:comboBox` … | `section/object/gso/form/*.java` |
| 바탕쪽 | `Contents/masterpageN.xml` | `section/ForMasterPageXMLFileList.java` |

## 값 변환에서 주의할 점

- 열거값: HWP5는 비트필드 정수를 쓰고 HWPX는 문자열 열거(`"BOTH"`, `"HWPUNIT"` 등)를 쓴다 → `util/ValueConvertor.java`.
- 색: HWP5의 `COLORREF(0x00BBGGRR)`가 HWPX에서는 `"#RRGGBB"`가 되고, 없음은 `"none"`이다. 알파 바이트가 0이 아니면
  한컴은 그것을 0 채움 없이 앞에 붙여 쓴다(`#FF000000`, `#A10FCA0`). pyhangeul은 두 포맷 모두 이런 값을 색 없음으로
  읽는다(글자색·선 색은 검정).
- 길이 단위는 둘 다 HWPUNIT이다. 일부 HWPX 속성은 `hwpunitchar` 확장을 쓴다.
- ID 참조: HWP5 CharShape ID는 0부터 시작하는 인덱스이고, HWPX `charPrIDRef`도 사실상 위치 인덱스다(hwpx/overview.md §3).
  단, HWP5 BinData ID는 **1부터 시작**하고 HWPX에서는 manifest item id(문자열)다.
- 일부 정보는 한쪽 포맷에만 있다(HWPX 전용 `hp10:` 확장 요소, HWP5 전용 스크립트/DRM 스트림). IR에 “원본 보존용 opaque 슬롯”을 두는 것을 고려한다.
