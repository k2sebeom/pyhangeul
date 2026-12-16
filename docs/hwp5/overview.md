# HWP 5.0 (바이너리) 포맷 요약

기준 문서: `docs/specs/hancom/한글문서파일형식_5.0_revision1.3.pdf` (이하 “명세”). 숫자는 모두 **little-endian**.
아래 내용은 빠르게 찾아보기 위한 요약이고, 레코드 필드 단위의 세부는 반드시 명세와 참조 구현(`references/`)을 같이 본다.

## 1. 컨테이너: OLE2 Compound File (CFB)

- 시그니처 `D0 CF 11 E0 A1 B1 1A E1`. MS-CFB 명세는 <https://learn.microsoft.com/openspecs/windows_protocols/ms-cfb/>.
- Python으로 **읽을 때**는 `olefile`을 쓰면 된다. **쓰기**는 olefile이 지원하지 않는다. 기존 스트림을 같은 크기로 덮어쓰는 것만 가능하다.
  → pyhangeul은 CFB writer를 직접 구현해야 한다(섹터/FAT/MiniFAT/디렉터리 레드블랙트리). 참고할 구현:
  - rhwp: [github.com/edwardkim/rhwp](https://github.com/edwardkim/rhwp)의 CFB 모듈(손상 파일 복구용 lenient 파서 포함, 서브모듈 아님)
  - kordoc: `references/kordoc/src/hwp5/cfb-lenient.ts` (rhwp에서 포팅)
  - hwplib: Apache POI의 `POIFS`를 사용(`references/hwplib/.../writer/HWPWriter.java`)

| 스토리지/스트림 | 내용 | 압축 | 암호화(배포용) |
|---|---|---|---|
| `FileHeader` | 시그니처·버전·속성 (256 bytes 고정) | ✗ | ✗ |
| `DocInfo` | 글꼴, 글자/문단 모양, 테두리/배경, 스타일, 번호 등 공통 정의 | ✓ | ✓ |
| `BodyText/Section0..N` | 본문(구역별) | ✓ | ✓ |
| `ViewText/Section0..N` | 배포용 문서일 때 BodyText 대신 사용 | ✓ | ✓ |
| `\x05HwpSummaryInformation` | OLE 표준 Property Set (제목/작성자 등) | ✗ | ✗ |
| `BinData/BIN0001.jpg` … | 그림·OLE 등 임베디드 데이터 | ✓(개별) | ✓ |
| `PrvText` | 미리보기 텍스트 (UTF-16LE) | ✗ | ✗ |
| `PrvImage` | 미리보기 이미지 (BMP/GIF/PNG) | ✗ | ✗ |
| `DocOptions/_LinkDoc`, `DrmLicense`, … | 연결 문서, DRM, 전자 서명 | | |
| `Scripts/DefaultJScript`, `JScriptVersion` | 문서 스크립트 | ✓ | ✓ |
| `XMLTemplate/`, `DocHistory/` | XML 템플릿, 문서 이력 | | |

## 2. FileHeader (256 bytes)

| 오프셋 | 타입 | 내용 |
|---|---|---|
| 0 | BYTE[32] | `"HWP Document File"` + NUL 패딩 |
| 32 | DWORD | 버전 `0xMMnnPPrr` (예: `0x05000300` = 5.0.3.0) |
| 36 | DWORD | 속성 비트 (아래) |
| 40 | DWORD | 라이선스 속성 (CCL/공공누리, 복제 제한) |
| 44 | DWORD | EncryptVersion (0 없음, 1 ≤2.5, 2 3.0 Enhanced, 3 3.0 Old, 4 7.0 이후) |
| 48 | BYTE | 공공누리 라이선스 지원 국가 (6 KOR, 15 US) |
| 49 | BYTE[207] | 예약 |

속성 비트: `0` 압축, `1` 암호, `2` 배포용, `3` 스크립트, `4` DRM, `5` XMLTemplate, `6` 문서 이력, `7` 전자 서명,
`8` 공인인증서 암호화, `9` 전자 서명 예비 저장, `10` 공인인증서 DRM, `11` CCL, `12` 모바일 최적화, `13` 개인정보 보안,
`14` 변경 추적, `15` 공공누리, `16` 비디오 컨트롤, `17` 차례 필드 컨트롤.

버전에 따라 레코드 크기가 달라진다(예: `PARA_HEADER`는 5.0.3.2부터 24바이트, 그 전에는 22바이트). **읽을 때는 레코드 크기를 믿고, 쓸 때는 원본 버전에 맞춰 쓴다.**

## 3. 압축

- 속성 bit 0이 켜져 있으면 DocInfo, BodyText, BinData 등의 스트림이 **raw deflate**(zlib 헤더 없음)로 압축된다.
  - 읽기: `zlib.decompress(data, -15)`
  - 쓰기: `c = zlib.compressobj(level, zlib.DEFLATED, -15)`
- BinData는 DocInfo의 `BIN_DATA` 레코드에 있는 압축 속성(기본값/압축/비압축)을 따로 따른다.

## 4. 레코드 구조 (DocInfo / Section 스트림 공통)

```
header (DWORD) = TagID(bits 0–9) | Level(bits 10–19) | Size(bits 20–31)
Size == 0xFFF 이면 뒤따르는 DWORD가 실제 크기
```

- `Level`은 트리 깊이다. 레코드 목록을 level 기준으로 트리로 다시 묶는 것이 파서의 핵심이다(pyhwp `treeop.py`, hwplib `reader/bodytext/**`).
- 알 수 없는 태그나 남는 꼬리 바이트는 **버리지 말고 보존**해야 무손실 왕복(round-trip)이 된다. 버전이 올라가면서 기존 레코드 뒤에 필드가 붙는 일이 흔하다.

### Tag ID (`HWPTAG_BEGIN = 0x10`)

DocInfo:

| ID | 이름 | ID | 이름 |
|---|---|---|---|
| 0x10 | DOCUMENT_PROPERTIES | 0x19 | PARA_SHAPE |
| 0x11 | ID_MAPPINGS | 0x1A | STYLE |
| 0x12 | BIN_DATA | 0x1B | DOC_DATA |
| 0x13 | FACE_NAME | 0x1C | DISTRIBUTE_DOC_DATA |
| 0x14 | BORDER_FILL | 0x1E | COMPATIBLE_DOCUMENT |
| 0x15 | CHAR_SHAPE | 0x1F | LAYOUT_COMPATIBILITY |
| 0x16 | TAB_DEF | 0x20 | TRACKCHANGE |
| 0x17 | NUMBERING | 0x5C | MEMO_SHAPE |
| 0x18 | BULLET | 0x5E / 0x60 / 0x61 | FORBIDDEN_CHAR / TRACK_CHANGE / TRACK_CHANGE_AUTHOR |

BodyText:

| ID | 이름 | ID | 이름 |
|---|---|---|---|
| 0x42 (66) | PARA_HEADER | 0x4F | SHAPE_COMPONENT_RECTANGLE |
| 0x43 | PARA_TEXT | 0x50 | SHAPE_COMPONENT_ELLIPSE |
| 0x44 | PARA_CHAR_SHAPE | 0x51 | SHAPE_COMPONENT_ARC |
| 0x45 | PARA_LINE_SEG | 0x52 | SHAPE_COMPONENT_POLYGON |
| 0x46 | PARA_RANGE_TAG | 0x53 | SHAPE_COMPONENT_CURVE |
| 0x47 | CTRL_HEADER | 0x54 | SHAPE_COMPONENT_OLE |
| 0x48 | LIST_HEADER | 0x55 | SHAPE_COMPONENT_PICTURE |
| 0x49 | PAGE_DEF | 0x56 | SHAPE_COMPONENT_CONTAINER |
| 0x4A | FOOTNOTE_SHAPE | 0x57 | CTRL_DATA |
| 0x4B | PAGE_BORDER_FILL | 0x58 | EQEDIT |
| 0x4C | SHAPE_COMPONENT | 0x5A | SHAPE_COMPONENT_TEXTART |
| 0x4D | TABLE | 0x5B | FORM_OBJECT |
| 0x4E | SHAPE_COMPONENT_LINE | 0x5D / 0x5F / 0x62 | MEMO_LIST / CHART_DATA / VIDEO_DATA |

`ID_MAPPINGS`는 뒤따르는 각 목록(BinData, 언어별 FaceName 7종, BorderFill, CharShape, …)의 **개수**를 담는다. 쓸 때 이 개수를 반드시 다시 계산해야 한다.

## 5. 본문 트리

```
PARA_HEADER            (level n)
├─ PARA_TEXT           (n+1)  UTF-16LE + 제어 문자
├─ PARA_CHAR_SHAPE     (n+1)  [(글자 위치, CharShape ID)…]
├─ PARA_LINE_SEG       (n+1)  줄 배치 캐시(레이아웃 결과)
├─ PARA_RANGE_TAG      (n+1)  선택적
└─ CTRL_HEADER         (n+1)  확장 제어 문자 하나당 하나
   ├─ (컨트롤별 레코드: TABLE / PAGE_DEF / SHAPE_COMPONENT …)
   └─ LIST_HEADER → PARA_HEADER …   (셀/글상자/머리말 등의 하위 문단 목록)
```

- 구역 정의(`secd`)와 단 정의(`cold`)는 **각 구역 첫 문단의 컨트롤**로 들어간다.
- PARA_HEADER의 글자 수(nchars) 필드에서 bit 31은 **“리스트의 마지막 문단”(lastInList)** 플래그다. 명세는 마스크로 지우라고만 적고 의미는 밝히지 않았는데, hwplib `ForParaHeader.java`가 이렇게 해석한다. 글자 수 = `value & 0x7fffffff`이며, 문단 끝 문자(13)도 글자 수에 포함된다.

### PARA_TEXT 제어 문자 (명세 표 6)

| 코드 | 의미 | 형식 |
|---|---|---|
| 0 | unusable | char |
| 1, 12, 14 | 예약 | extended |
| 2 | 구역/단 정의 | extended |
| 3 | 필드 시작 (누름틀, 하이퍼링크, 날짜 등) | extended |
| 4 | 필드 끝 | inline |
| 5–7, 19–20 | 예약 | inline |
| 8 | title mark | inline |
| 9 | 탭 | inline |
| 10 | 줄 바꿈 | char |
| 11 | 그리기 개체/표 | extended |
| 13 | 문단 끝 | char |
| 15 | 숨은 설명 | extended |
| 16 | 머리말/꼬리말 | extended |
| 17 | 각주/미주 | extended |
| 18 | 자동 번호 | extended |
| 21 | 페이지 컨트롤 (감추기, 새 번호 등) | extended |
| 22 | 책갈피/찾아보기 표식 | extended |
| 23 | 덧말/글자 겹침 | extended |
| 24 | 하이픈 | char |
| 25–29 | 예약 | char |
| 30 / 31 | 묶음 빈칸 / 고정폭 빈칸 | char |

- `char`는 1 WCHAR(2바이트)를 차지한다.
- `inline`과 `extended`는 **8 WCHAR(16바이트)** 를 차지한다: `코드 + 6 WCHAR 데이터 + 코드`.
  - extended의 데이터 앞 4바이트는 ctrl ID이고, 같은 순서로 나오는 `CTRL_HEADER`와 짝을 이룬다.
- 글자 위치(CharShape/LineSeg의 position)는 **WCHAR 단위 인덱스**이고, 컨트롤 하나가 8칸을 차지한다.
- 한자/옛한글 등 PUA 영역 문자가 나올 수 있다(한양 PUA → 유니코드 자모 변환은 `mete0r/hypua2jamo` 참고).
- 서러게이트 쌍(BMP 밖 문자)은 2 WCHAR로 센다. hwplib도 이 부분에서 버그를 고친 이력이 있다(#306).

### Ctrl ID

`MAKE_4CHID(a,b,c,d) = (a<<24)|(b<<16)|(c<<8)|d`를 UINT32 LE로 저장한다. 그래서 **바이트열로 보면 글자 순서가 뒤집혀** 보인다(`secd` → `b"dces"`).

| ID | 의미 | ID | 의미 |
|---|---|---|---|
| `secd` | 구역 정의 | `tbl ` | 표 |
| `cold` | 단 정의 | `gso ` | 그리기 개체 공통. 명세 본문에는 문자열로 나오지 않고 구현체(pyhwp/hwplib) 기준. 하위 `SHAPE_COMPONENT`에 `$lin $rec $ell $arc $pol $cur $pic $ole $con` |
| `head` / `foot` | 머리말 / 꼬리말 | `eqed` | 수식 |
| `fn  ` / `en  ` | 각주 / 미주 | `atno` / `nwno` | 자동 번호 / 새 번호 |
| `pgct` / `pghd` / `pgnp` | 홀짝 조정 / 감추기 / 쪽 번호 위치 | `bokm` / `idxm` | 책갈피 / 찾아보기 |
| `tdut` / `tcps` | 덧말 / 글자 겹침 | `%clk %hlk %bmk %dte …` | 필드 (누름틀, 하이퍼링크 등) |

전체 목록은 명세 4.3.6 ~ 4.3.10을 본다.

## 6. 단위

- `HWPUNIT` = 1/7200 inch → 1pt = 100, 1mm ≈ 283.46. 10pt 글자 = 1000, A4 = 59528 × 84188. HWPX도 같은 단위를 쓴다.
- `COLORREF` = `0x00BBGGRR`.

## 7. 배포용 문서 / 암호

- 배포용 문서는 `ViewText/SectionN`을 쓰고, 각 스트림 맨 앞에 `DISTRIBUTE_DOC_DATA`(256바이트) 레코드가 있다.
  이 레코드에서 MSVC `rand()` LCG로 키를 유도한 뒤 나머지를 **AES-128 ECB**로 복호화하고, 그다음에 압축을 푼다.
  세부는 `docs/specs/hancom/한글문서파일형식_배포용문서_revision1.2.pdf`에 있다.
  구현 예: pyhwp `src/hwp5/distdoc.py`, kordoc `src/hwp5/crypto.ts` / `aes.ts`, hwplib `reader/HWPReader.java` + `util/compoundFile/reader/StreamReader.java`.
- pyhangeul(`hwp5/file.py`, `_aes.py`): 레코드 256바이트의 앞 4바이트가 `srand` 씨앗이고, 그 뒤는 `rand() & 0xFF` 값을
  `(rand() & 0xF) + 1`번씩 되풀이한 바이트와 XOR되어 있다. 키는 `4 + (씨앗 & 0xF)`에서 16바이트. 복호화한 끝에
  PKCS #7 채움이 있다. 정부 문서 37개 모두 읽힌다. 배포용의 복사·인쇄 제한을 지우지 않도록 저장과 HWPX 변환은 거부한다.
  BodyText에는 옛 프로그램을 위한 안내 문단만 있다.
- 암호가 걸린 문서(속성 bit 1)는 공개 명세가 없다. kordoc의 `pw-crypto.ts`를 참고한다.

## 8. 쓰기(저장) 시 주의점

1. **ID_MAPPINGS 개수**와 실제 목록 길이를 일치시킨다.
2. **PARA_HEADER**의 nchars, 컨트롤 마스크(포함된 컨트롤 종류 비트), CharShape 개수, RangeTag 개수, LineSeg 개수를 실제 자식 레코드와 맞춘다.
3. **PARA_LINE_SEG**는 레이아웃 캐시다. 텍스트를 바꾸면 무효가 된다. 한글은 적절한 값이 없을 때 다시 계산하지만, 잘못된 캐시는 글자가 겹쳐 그려지는 원인이 된다. 최소한 1개의 LineSeg를 넣어야 하는 경우가 있다(hwplib issue #26: 셀 줄바꿈).
4. 문단은 항상 문단 끝 문자(13)로 끝나야 한다. 각 문단 리스트(구역, 셀, 글상자 등)의 마지막 문단에는 lastInList 비트(nchars bit 31)를 켠다. hwplib `writer/autosetter/ForParagraph.java`가 이 값들을 자동으로 맞춰 주므로 참고한다.
5. 개체에는 `instance_id` 같은 문서화되지 않은 필드가 있다. hwplib 저자는 실제 파일을 읽어 기본값(`0x5bb840e1` 등)을 찾았다(hwplib issue #21).
6. CFB 디렉터리 엔트리 이름 순서와 레드블랙트리, 미니스트림(4096바이트 미만 스트림) 처리를 정확히 한다.
   - 코퍼스 조사(`hwp5/cfb_check.py`): 한글이 저장한 파일은 v3/512바이트 섹터이고 **이름 순서(길이 → 대문자 코드 단위)는 항상 지키지만**,
     레드블랙 black-height 규칙은 자주 어긴다(약 30개 파일). 즉 한글은 RB 색을 검증하지 않는다. pyhangeul writer는 둘 다 지킨다.
7. `\x05HwpSummaryInformation`, `PrvText`, `PrvImage`는 없어도 열리지만, 기존 파일을 편집할 때는 보존하는 것이 좋다.
8. 검증할 정답(oracle)은 한글 오피스뿐이다(Windows/Mac 한글, 한컴독스, 무료 한글 뷰어). 테스트 픽스처는 `references/*/` 아래의 샘플 hwp 약 150개를 활용한다.
