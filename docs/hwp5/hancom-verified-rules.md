# 한글이 실제로 검사하는 규칙 (HWP 5.0)

명세에는 없거나 다르게 적혀 있지만, 어기면 한글이 "파일이 손상되었습니다"라고 하거나 화면이 깨지는 규칙을 모았다.
pyhangeul의 쓰기 경로와 `hwp5/validate.py`는 이 규칙을 지킨다.

출처는 두 곳이다.

- [rhwp](https://github.com/edwardkim/rhwp) (MIT): `mydocs/tech/hwp_spec_errata.md`, `hwp_save_guide.md`, `troubleshootings/table_paste_file_corruption.md`. 한컴 오피스로 직접 열어 본 결과라서 "한컴 확인"으로 표시했다. 내용은 우리 말로 다시 정리했다.
- 이 저장소의 코퍼스 실측: `references/` 안의 한컴 저장 파일 약 150개(.hwp)와 1,400개(.hwpx). "코퍼스"로 표시했다.

## 문단

| 규칙 | 근거 | 어기면 | pyhangeul |
|---|---|---|---|
| 빈 문단(nchars = 1, 문단 끝만 있음)에는 `PARA_TEXT` 레코드를 두지 않는다 | 한컴 확인, 코퍼스 546건 | 파일 손상 | `edit.write_tokens`가 생략 |
| 문단 리스트(본문, 셀, 머리말 등)의 마지막 문단은 `nchars` bit 31(lastInList)을 켠다 | 한컴 확인 | 파일 손상 | `set_last_in_list`, 검증기 |
| `control_mask`는 문단에 실제로 있는 제어문자 코드 비트의 OR다. 표·그림은 `0x800`, 구역·단 정의는 `0x04` | 한컴 확인, 코퍼스 99.9% | 마스크만 있고 컨트롤이 없으면 파일 손상 | `write_tokens`가 재계산. 검증기는 "마스크 ⊇ 실제 코드"만 본다(한컴 파일에도 남은 비트가 있다) |
| 확장 제어문자(8 WCHAR)는 `CTRL_HEADER`와 순서대로 짝을 이룬다 | 명세, 코퍼스 | 내용 어긋남 | 컨트롤을 토큰 순서대로 다시 배치 |
| 탭(0x09)의 뒤따르는 7 WCHAR는 탭 너비 정보다. 0으로 채우면 간격이 틀어진다 | 한컴 확인 | 탭 간격 오류 | 기존 탭은 그대로 보존. 새 탭은 한컴 기본값 사용 |

## 문단 모양

| 항목 | 규칙 | 근거 |
|---|---|---|
| HWP5 `PARA_SHAPE` 길이 | 여백·들여쓰기·문단 간격은 **HWPUNIT의 두 배**로 저장한다. 홀수면 글자 단위(값 = (원값 − 1) / 2) | hwp2hwpx(한컴 저장 쌍으로 확인), 아래 줄 캐시 실측 |
| HWP5 줄 간격 | 종류는 속성1 bit 0–1(옛 판)과 속성3 bit 0–4(5.0.2.5+), 값은 `line_space`와 `line_space2` 두 곳. 비율(%)은 그대로, 나머지 종류는 두 배. pyhangeul은 두 곳에 같은 값을 쓴다 | hwplib, 코퍼스(54·58바이트 레코드 1,800개 중 1,796개가 두 값이 같음) |
| HWP5 한글 줄 나눔 | 속성1 bit 7이 1이면 어절(HWPX `breakNonLatinWord="KEEP_WORD"`), 0이면 글자. hwplib의 이름(`ByLetter`)과 반대다 | hwp2hwpx, 두 템플릿의 같은 스타일 비교 |
| HWPX `hh:paraPr` 분기 | 여백과 줄 간격은 `hp:switch` 안에 있다. `hp:case`(HwpUnitChar)가 실제 HWPUNIT, `hp:default`는 HWP5처럼 두 배(글자 단위는 2×값+1). 비율 줄 간격은 두 분기가 같다 | 코퍼스 여백 값 125,837개 모두. 검증기가 검사 |
| HWPX switch 두 개 | `heading`을 담은 switch가 따로 있는 paraPr도 있다(3,639개). 여백은 `margin`을 담은 switch에서 찾는다 | 코퍼스 |
| `intent` | OWPML은 들여쓰기를 `hc:intent`라고 쓴다(오타가 표준) | 스키마, 코퍼스 |

## 글자 모양

| 항목 | HWP5 `CHAR_SHAPE` | HWPX `hh:charPr` |
|---|---|---|
| 자간·장평·상대 크기·글자 위치 | 언어 7개 바이트 배열(`spacings` −50…50, `ratios` 50…200, `rel_sizes` 10…250, `offsets` −100…100) | `hh:spacing`·`hh:ratio`·`hh:relSz`·`hh:offset`의 언어별 속성 |
| 음영 | `shade_color`, 없으면 `0xFFFFFFFF` | `shadeColor`, 없으면 `"none"` |
| 강조점 | 속성 bit 21–24, 0 없음 … 12 아래 점(hwplib `EmphasisSort`) | `symMark` 이름(`DOT_ABOVE` …), 같은 순서 |
| 글꼴 | 언어별 FACE_NAME 순번 7개 | `hh:fontRef`의 언어별 `hh:font` id |

pyhangeul은 비율 값을 쓸 때 일곱 언어에 같은 값을 넣는다(보도자료 세 건이 모두 그렇다). 읽을 때는 한글 값을 돌려준다.
hwp2hwpx 41쌍(한컴이 같은 문서를 두 포맷으로 저장)에서 모든 런의 값이 두 포맷 사이에 같다(테스트).

문단 나눔의 글자 모양: HWP5는 문단 끝 문자(13)에 글자 모양이 따로 붙는다(마지막 글자 모양 구간이 문단 끝에서 시작할 수 있다).
HWPX에서는 마지막 `hp:run`이 그 모양이다. 글 없는 빈 `hp:run`을 끝에 따로 두면 마지막 글과 다른 모양이 된다(코퍼스 761문단, 같은 모양은 10문단).
pyhangeul은 새 런(`add_run`)을 두 포맷 모두 이 문단 나눔 모양에서 시작한다(앞 런의 굵게를 물려받지 않음). 서식을 준 글을 붙이면 문단 나눔은 원래 모양으로 남긴다(HWPX는 끝의 빈 런). `runs`는 그 빈 런을 보여 주지 않는다(HWP5의 문단 끝만 있는 구간과 같음).

## 줄 배치 캐시 (`PARA_LINE_SEG`)

- HWP5는 한글이 열 때 줄 배치를 다시 계산하지 않고 캐시를 그대로 그린다(kordoc 실측). 편집한 문단은 강제 줄마다 세그먼트를 하나씩 만든다.
- 줄 하나가 세그먼트 하나면 `tag = 0x00060000`(첫 세그먼트 + 마지막 세그먼트)이다. bit 0/1(쪽·단의 첫 줄)은 첫 줄에만 둔다.
- 세로 위치는 이어진다: `다음 줄 vpos = 앞 줄 vpos + 줄 높이 + 줄 간격`.
- 표를 담은 문단의 줄: `줄 높이 = 글자 높이 = 표 높이 + 위아래 바깥 여백`, `기준선 ≈ 0.85 × 그 값`(코퍼스 15/15).
- 가로: `horz_pos = 왼쪽 여백`, `horz_size = 쓸 수 있는 너비 − 왼쪽 − 오른쪽 여백`. **들여쓰기·내어쓰기는 캐시에 없다**(한컴이 그릴 때 적용). 코퍼스 문단 131,716/131,866(나머지는 쪽 정의가 1 어긋난 두 파일).
- 줄 사이(`spacing`): 비율이면 `글자 높이 × (비율 − 100) / 100`(10pt 160% → 600, 131,684건), 고정이면 `값 − 줄 높이`, 여백만이면 `값`, 최소이면 `max(값 − 줄 높이, 0)`.
- 문단 사이: `다음 문단 첫 줄 vpos = 앞 줄 vpos + 줄 높이 + spacing + 앞 문단 아래 간격 + 이 문단 위 간격`(간격이 있는 코퍼스 22건 중 20건, 나머지 2건은 개체 옆). 쪽·단의 첫 줄(flags bit 0/1)은 그 쪽 기준이라 이어지지 않는다.
- pyhangeul은 문단 모양을 바꾸거나 글을 고치거나 문단을 넣을 때 그 문단의 캐시를 이 규칙으로 다시 만들고, 뒤 문단의 vpos를 쪽 첫 줄을 만나거나 이미 맞는 문단을 만날 때까지 이어 고친다.
- 문단 **앞에** 넣을 때(`insert_paragraph_before`): 새 문단은 기준 문단의 첫 줄 위치에서 시작하고, 기준 문단부터 다시 잇는다. 기준 문단이 셀 맨 위(vpos 0)나 쪽 첫 줄이어도 그렇다(0 위치에서 멈추는 규칙이 기준 문단에 걸리지 않게 기준 문단부터 따로 잇는다). 쪽 나누기는 새 문단으로 옮긴다(Ctrl+Enter 뒤 쪽 맨 앞에 글을 넣는 것과 같다).
- 문단을 **지울 때**: 그 자리에 온 문단을 지운 문단의 첫 줄 위치로 올리고(쪽 첫 줄, 즉 vpos 0이면 그대로) 그 아래를 다시 잇는다. 서식의 자리 문단을 내용으로 바꿀 때 아래 직인·발신명의 문단의 위치가 이렇게 따라간다.

## 쪽 설정·쪽 번호·쪽 나누기

| 항목 | 값 |
|---|---|
| 용지 방향 | HWP5 `PAGE_DEF` 속성 bit 0, HWPX `hp:pagePr@landscape`(WIDELY 세로, NARROWLY 가로). 가로여도 저장된 용지 크기는 세로 그대로다(코퍼스 가로 5건 모두 너비 < 높이). 본문 너비는 가로일 때 높이 − 왼쪽 − 오른쪽 − 제본 |
| 여백 | 왼쪽/오른쪽/위/아래는 돌린 쪽 기준. 머리말·꼬리말 여백은 음수일 수 있고 한컴은 32비트 부호 없는 수로 쓴다(-4000 → `4294963296`, python-hwpx `hancom_saved/pages_margin_negative_*`). 검증기: 여백이 쪽을 다 덮지 않는다(한컴 코퍼스 1569개 통과) |
| 용지 크기 | 한컴 값: A4 59528×84188(한컴이 84186으로 쓴 파일도 있다), B4 72852×103180(JIS, hwpxlib `PageSize_Margin.hwpx`), A3 84188×119055 |
| 쪽 번호 위치 | HWP5 `pgnp` 컨트롤(확장 제어 문자 21), `CTRL_HEADER` 16바이트: ctrl id, 속성(bit 0-7 번호 모양 = HWPX `NumberType1` 순서, bit 8-11 위치 0 없음 … 10 안쪽 아래 = HWPX `PageNumPosition` 순서), 번호(UINT16), 사용자 기호, 앞 장식, 뒤 장식(WCHAR). 줄표 문자는 뒤 장식 문자 = HWPX `sideChar`(hwp2hwpx `page_num` 쌍). HWPX `hp:ctrl/hp:pageNum pos formatType sideChar` |
| 쪽 번호 자리 | 구역 첫 문단의 `secd`/`cold`(HWPX `secPr`, `colPr`) 바로 뒤, 머리말/꼬리말보다 앞(Hancom 파일 9건 모두 `secPr, colPr, pageNum, header` 순서) |
| 구역 첫 문단 앞에 문단 | 한컴에서 구역 맨 앞 Enter는 첫 문단을 커서에서 나눈다. 커서는 보이지 않는 구역 컨트롤 뒤에 있으므로 `secd`·`cold`와 바로 뒤의 쪽 컨트롤(`pgnp`·`head`·`foot`·`nwno`·`pghd`·`pgct`, HWPX `secPr`·`colPr`·`pageNum`·`header`·`footer`·`newNum`·`pageHiding`·`pageNumCtrl`)은 새 첫 문단에 남고 표·그림·글은 다음 문단으로 간다. 코퍼스 구역 첫 문단: HWP5 148개 모두 `secd cold`(뒤 구역은 `cold secd`)로 시작하고 표·그리기 개체는 그 뒤, 나누기 종류 3(구역 + 다단 정의)은 첫 문단에만 있다(둘째 문단 0 또는 쪽 나누기 4). HWPX 1,441개 중 1,131개가 `run[secPr ctrl:colPr] run[…]`, `pageBreak`는 첫 문단에 둔다. pyhangeul은 이 컨트롤과 나누기 종류(HWPX `pageBreak`)를 새 첫 문단으로 옮긴다. 한컴 저장 전후 쌍은 없다: 한컴 확인 샘플 `section_start` | 코퍼스 1,569개에서 구역마다 넣고 검증·다시 읽기 통과 |
| `CIRCLED_LATIN_CAPITAL` | 한컴이 쓰는 이름. hwpxlib는 `CIRCLED_LATIN_CAPTION`으로 쓴다(읽을 때 둘 다 받는다) |
| 시작 쪽 번호 | HWP5 `SECTION_DEF` payload 오프셋 20(UINT16, ctrl id 포함), HWPX `hp:startNum@page`. 0은 이어서(hwp2hwpx `Multi_Run`, `field` 쌍에서 3 = 3) |
| 쪽 나누기 | HWP5 `PARA_HEADER` 나누기 종류 bit 2(4; bit 0 구역, bit 1 다단, bit 3 단), HWPX `hp:p@pageBreak="1"`. 문단 모양의 "문단 앞에서 항상 쪽 나눔"과는 다르다 |
| 쪽 시작의 줄 캐시 | 한컴은 줄 플래그 bit 0/1(쪽/단의 첫 줄)을 쓰지 않는다(코퍼스 149,780줄 모두 0). 새 쪽에서는 캐시 위치가 되돌아간다: 쪽 나누기 문단 16,452개 중 16,439개가 0, 그 밖의 쪽 시작 27개도 0. pyhangeul은 쪽 나누기 문단의 첫 줄을 0에 두고, 위치를 다시 이을 때 쪽 나누기·0 위치·앞 문단보다 위인 문단에서 멈춘다 |
| 본문 너비가 바뀔 때 | 단이 하나인 구역은 본문 문단 줄 캐시의 너비를 같은 만큼 바꾸고, 머리말/꼬리말 `LIST_HEADER`의 너비·높이(HWPX `subList@textWidth/textHeight`)를 새 값으로 쓴다 |

## 문단 머리(글머리표·문단 번호·개요 번호)

| 항목 | 값 |
|---|---|
| 문단 모양 | HWP5 `PARA_SHAPE` 속성1 bit 23-24 종류(0 없음, 1 개요, 2 번호, 3 글머리표), bit 25-27 수준(0부터), `head_id`는 1부터(hwp2hwpx는 그대로 `idRef`로 옮긴다). 개요 문단은 `head_id` 0(코퍼스 1,129개 모두)이고 구역의 개요 번호(`SECTION_DEF` payload 오프셋 18, HWPX `secPr@outlineShapeIDRef`)로 센다. HWPX `hh:paraPr/hh:heading type idRef level` |
| 정의 없는 머리 | 한컴은 정의가 없는 `idRef="0"` 글머리표를 그대로 저장한다(python-hwpx `hancom_saved/list_bullet_level*`). 검증기는 0을 받고, 0이 아닌 id는 있는 정의를 가리켜야 한다(코퍼스 HWP5 49개 문단 모양, HWPX 전체 통과) |
| 문단 머리 정보 | 12바이트: 속성 UINT32(bit 0-1 정렬, 2 실제 너비 사용, 3 자동 내어쓰기, 4 거리 단위, 5-9 번호 모양 = HWPX `NumberType1` 순서), 너비 보정 UINT16, 본문과의 거리 UINT16(50 %), 글자 모양 UINT32(0xFFFFFFFF = 문단 것) |
| `NUMBERING` | 수준 1-7마다 머리 정보 + WORD 길이 + WCHAR 형식(`^1.`, `^n`은 n수준 번호, `^N`은 자기 수준), 시작 번호 UINT16, (5.0.2.5+) 수준별 시작 번호 7 × UINT32, (최신) 수준 8-10과 시작 번호 3개. 5.0.2.5 이전 파일은 수준별 시작 번호가 없다(코퍼스 3개). 162개 레코드 모두 그대로 다시 써진다 |
| 시작 번호 | 시작 번호를 46으로 하면 한컴은 `NUMBERING` 시작 번호와 1수준 시작 번호가 둘 다 46(`extracting_ParaHead.hwp`). 65536이면 HWPX `numbering@start="0"`, 1수준 `paraHead@start="65536"`(`hancom_saved/list_start_65536`)이고, 0이면 1수준 시작 번호가 1로 저장된다(`list_start_0`). 그래서 pyhangeul은 1-65535만 받는다 |
| `BULLET` | 머리 정보 + WCHAR 기호 + UINT32 그림 여부 + 그림 정보 5바이트 + WCHAR 확인용 기호 = 25바이트(5.0.3.4+, noori.hwp `-`: `0800000000003200ffffffff2d00…`). 옛 파일은 14/23바이트 |
| DocInfo 순서 | … `TAB_DEF`, `NUMBERING`, `BULLET`, `PARA_SHAPE` …, `ID_MAPPINGS`의 numbering/bullet 개수를 함께 올린다. HWPX `hh:refList`는 … `tabProperties`, `numberings`, `bullets`, `paraProperties` … |
| 새 번호 목록 | 한컴은 문단 번호에 개요 번호(서식 파일의 번호 1)가 아닌 자기 번호 정의를 만든다(19개 중 18개). pyhangeul도 서식 파일의 7수준 모양(1. 가. 1) 가) (1) (가) ①)을 새 정의로 만든다 |
| 번호 세기 | 같은 번호 정의를 쓰는 문단은 사이에 다른 문단이 있어도 이어서 센다. 수준 L 문단은 L을 하나 올리고 더 깊은 수준을 처음으로 돌린다. pyhwp `lists.hwp`의 본문 글("문단번호 두 번째 (번호 이어짐)" → 5., "(새 번호)" → 다른 정의로 I.)과 맞는다. hwplib·hwpxlib의 `ParaHeadMaker`는 정의가 바뀌면 처음부터 세고 1수준을 하나 적게 세서(`lists.hwp`에서 ". 1. 2." ) 한컴과 다르다 |
| 줄 캐시 | HWP5 줄 캐시는 번호/기호 너비를 따로 담지 않는다고 보고 머리만 바꿀 때는 캐시를 건드리지 않는다(한컴 확인 필요) |

## 표

한글로 만든 1×1 표와 같은 구조로 만들어야 한다(한컴 확인).

| 항목 | 값 |
|---|---|
| 표 `CTRL_HEADER` | 46바이트. 공통 객체 속성(오프셋, 크기, z-order, 바깥 여백 4개, instance id, 쪽 나눔 방지, 설명 길이) 포함. 빠뜨리면 파일 손상 |
| 크기 기준 비트 | 공통 객체 속성 bit 15~19가 0이면 너비·높이를 종이 대비 퍼센트로 해석한다. 절대값으로 지정한다 |
| instance id | 0이 아닌 값 |
| `TABLE` 레코드 | 24바이트(1행 기준). 행별 셀 수 배열 합 = 셀 수(검증기) |
| 셀 `LIST_HEADER` | 47바이트. 셀 주소 + 병합 범위가 표 안에 있어야 한다(검증기) |
| 테두리 | DocInfo에 실선 `BORDER_FILL`이 있어야 선이 보인다. 테두리 4개는 (종류, 굵기, 색) 순서로 인터리브되어 있다(명세의 순차 배열이 아님) |
| 뒤따르는 문단 | 표 문단이 리스트의 마지막이면 그 뒤에 빈 문단을 하나 둔다 |
| 여백 있는 문단의 표 | 글자처럼 취급한 표의 너비 = 본문(또는 셀) 너비 − 문단 왼쪽·오른쪽 여백(정부 HWPX 323개 중 287개, 본문 너비 그대로는 7개). 셀 문단은 바깥 문단 모양을 이어받지 않는다(셀 문단 24 600개 중 1개만 같은 paraPr). `insert_table_after`는 바깥 문단 모양에서 여백·들여쓰기를 0으로 한 모양을 셀 문단에 쓴다. 한컴 뷰어 PDF에서 HWP·HWPX가 같다(#39, 정부 코퍼스) |
| 셀 문단 레벨 | `LIST_HEADER`와 같은 레벨 |
| 셀 안 개체 너비 | 셀 안 문단이 쓸 수 있는 너비 = 셀 너비 − 셀 안 왼쪽·오른쪽 여백. 셀 `LIST_HEADER` 속성 bit 16(hwplib `isApplyInnerMagin`, HWPX `tc@hasMargin="1"`)이 켜져 있으면 셀 자신의 여백, 아니면 `TABLE` 레코드(HWPX `hp:inMargin`)의 여백. 셀 안에 새로 만드는 표는 이 너비 − 바깥 여백 2×141, 그림은 이 너비 이하로 만든다 |

셀보다 넓은 글자처럼 취급 개체는 한컴 파일에도 있다(HWPX 코퍼스 350개 중 4개, 예: 29795 너비 셀에 63212 너비 표).
그래서 검증기는 넘치는 개체를 오류로 보지 않는다. pyhangeul이 만드는 개체만 셀에 맞춘다.

## 표·셀 모양

| 항목 | 값 |
|---|---|
| 선 종류 | HWP5 `BORDER_FILL` 종류 코드 0~11은 HWPX `LineType2`(NONE, SOLID, DOT, DASH, DASH_DOT, DASH_DOT_DOT, LONG_DASH, CIRCLE, DOUBLE_SLIM, SLIM_THICK, THICK_SLIM, SLIM_THICK_SLIM)와 순서가 같다. hwplib은 2/3의 이름을 반대로 붙였다(2가 점선) |
| 선 굵기 | 16단계 0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0 mm. HWP5는 0~15 코드, HWPX는 `"0.12 mm"` 같은 문자열. 그 사이 값은 가장 가까운 단계로 맞춘다 |
| 선(가로·세로) | 높이(또는 너비) 0인 개체 상자는 한컴이 그리지 않는다. HWPX: 한컴은 가로선의 `hp:sz` 높이를 1로 쓴다(curSz 높이 0, orgSz 100 × 100). HWP5: 정부 문서의 가로선은 CTRL_HEADER 높이 0, 원래 크기 100 × 100, 현재 크기 (w, 0)이지만, pyhangeul처럼 CTRL_HEADER·원래·현재 높이가 모두 0이면 그리지 않는다. CTRL_HEADER 높이 1 또는 원래·현재 높이 1 중 하나면 그린다. `add_line`은 HWPX `hp:sz`, HWP5 CTRL_HEADER의 크기를 최소 1로 쓴다 | 정부 코퍼스, 한컴 뷰어 PDF(#37) |
| 선 없음 | HWP5 (종류 0, 굵기 0, 색 0). HWPX `type="NONE" width="0.1 mm" color="#000000"` (한컴이 쓰는 그대로) |
| 단색 채우기 (HWP5) | 채우기 종류 1(bit 0) + 배경색 colorref + 무늬색 0 + 무늬 종류 −1 + 추가 크기 0 + 1바이트. 전체 53바이트 |
| 단색 채우기 (HWPX) | `hc:fillBrush/hc:winBrush faceColor=… hatchColor="#000000" alpha="0"`, `hh:diagonal` 뒤 |
| 셀 속성 비트 (HWP5 셀 `LIST_HEADER`) | bit 5~6 세로 정렬(0 위, 1 가운데, 2 아래), bit 16 셀 자체 안 여백, bit 18 제목 셀. HWPX는 `hp:subList@vertAlign`, `tc@hasMargin`+`hp:cellMargin`, `tc@header` |
| 셀 크기 | 셀 `LIST_HEADER` 꼬리의 첫 4바이트는 글 너비 = 셀 너비. 셀 너비를 바꾸면 같이 바꾼다. 행 높이를 바꾸면 표 `CTRL_HEADER` 높이(오프셋 20)와 표 문단의 줄 높이(표 높이 + 바깥 위·아래 여백)도 바꾸고 아래 문단을 다시 잇는다 |
| 제목 줄 반복 | `TABLE` 속성 bit 2 (HWPX `tbl@repeatHeader`) |
| 테두리 참조 | 셀·표의 `BORDER_FILL` id는 1부터 DocInfo 개수까지(HWPX `borderFillIDRef`는 있는 id). 한컴이 쓴 코퍼스 1569개 모두 지킨다(검증기) |
| 인터닝 | 같은 테두리/채우기는 기존 `BORDER_FILL`을 재사용한다(HWP5는 payload 바이트, HWPX는 구조 비교) |

## 셀 안 개체

| 항목 | 값 |
|---|---|
| 레벨 | HWP5 셀 안 표의 `CTRL_HEADER`는 그 표를 가진 셀 문단의 레벨 + 1, 그 안 `TABLE`/셀 `LIST_HEADER`는 + 2 (본문 표와 같은 규칙) |
| 셀 안 마지막 개체 | 셀은 표로 끝나도 된다(HWPX 코퍼스: 표 문단이 셀의 마지막인 경우 213, 표 하나뿐인 셀 89). pyhangeul은 본문과 같이 표 뒤에 빈 문단을 두고, 다음에 넣는 문단/그림이 그 자리를 쓴다 |
| 셀 높이 | HWP5 셀 `LIST_HEADER` 높이는 내용 높이를 따라가지 않는다(코퍼스 470셀 중 278셀이 캐시된 줄보다 낮다, 예: 높이 282에 1000 높이 줄). 한컴은 열 때 표를 다시 배치하므로, 셀에 개체를 넣어도 셀/행 높이는 바꾸지 않는다 |

## 셀 병합

한컴이 병합해 저장한 파일 두 개(python-hwpx `tests/fixtures/hancom_saved/merge_3x3_a1c2.hwpx`,
`merge_2x2_whole.hwpx`)와 병합 셀이 있는 코퍼스 표 644개에서 확인했다.

| 항목 | 값 |
|---|---|
| 덮인 셀의 내용 | 남는(왼쪽 위) 셀 끝에 읽는 순서(행 우선)대로 모든 문단이 붙는다. 빈 셀은 빈 문단을 보태지 않는다(pyhangeul의 선택, 한컴 미확인) |
| 크기 | 병합 셀 너비 = 덮은 열 너비의 합(883/900), 높이 = 덮은 행 높이의 합(내용이 많아 행이 늘어난 경우 빼고). HWP5 셀 `LIST_HEADER` 꼬리의 글 너비 = 셀 너비(1457/1457) |
| 빈 행 | 셀이 하나도 시작하지 않는 행은 없다(644개 모두). 한컴은 병합 뒤 그런 행을 지운다: 3×3의 A1:C2 병합은 2행, 2×2 전체 병합은 1×1. 걸쳐 있던 셀은 행 수(span)만 줄고 높이는 그대로 |
| 빈 열 | 병합 영역 안에서 셀이 시작하지 않게 된 열도 지운다(2×2 전체 병합 → 1열). 그런 열이 있는 한컴 파일도 57개 있으므로 영역 밖의 열은 건드리지 않는다 |
| 셀 순서 | HWP5 셀 `LIST_HEADER`는 (행, 열) 순서, HWPX `hp:tr` i에는 rowAddr = i인 셀만 있다. 빈 `hp:tr`는 없다(검증기) |
| 행별 셀 수 | HWP5 `TABLE` 레코드의 행별 셀 수 = 그 행에서 시작하는 셀 수(검증기) |
| 격자 | 셀끼리 겹치지 않고 모든 칸을 덮는다(검증기). 코퍼스에서 어긋나는 것은 python-hwpx의 fuzz 회귀 파일 하나뿐 |
| 셀 나누기 | 한컴은 내용을 첫 셀에 두고 새 셀은 빈 문단, 같은 테두리/배경으로 만든다(`table_split_cell_*` 파일). 크기는 열 너비/행 높이에서 |

## 행·열 넣기/지우기

한컴이 행·열을 넣고 저장한 python-hwpx `hancom_saved/table_insert_row_*`(15쌍)·`table_insert_column_*`(10쌍)과
pyhangeul 결과를 칸마다 비교한다(`tests/test_table_rows.py`). 지우기는 한컴 저장본이 없다.

| 항목 | 값 |
|---|---|
| 새 칸 | 기준 행(위/아래에 넣을 때 커서가 있던 행)의 칸을 본뜬다: 열 병합(col span), 테두리/배경, 안 여백, 셀 높이(너비), 첫 문단의 문단·글자 모양. 글은 없다. 기준 행 칸이 위에서 내려온 병합 셀이면 그 셀을 본뜬 한 행짜리 칸 |
| 병합 셀 | 넣는 선을 **가로지르는** 병합 셀은 행(열) 수만 늘고 저장된 높이(너비)는 그대로다(`vmerge_c1r01_from00_below`: 2행 → 3행, 높이 564 그대로). 넣는 선에 닿기만 하는 병합 셀은 그대로이고 새 행에 칸이 생긴다(`from00_above`, `from10_below`) |
| 표 크기 | 행: 표 높이 + 새 행의 그려진 높이 = max(셀 높이, 첫 문단 글자 크기 + 위아래 안 여백)(셀 높이 282인 표에 1282, 3282인 행에 3282, 15 pt 칸에 1782). 열: 표 너비 + 기준 열 너비. 한컴은 쪽보다 넓어져도 그대로 둔다(3×4 표 55936) |
| 지우기(한컴 미확인) | 지운 행 안에만 있는 칸은 내용과 함께 지운다. 바깥으로 걸친 병합 셀은 내용을 지닌 채 행 수가 줄고 지운 행 높이만큼 낮아진다. 지운 행에서 시작했으면 첫 남은 행으로 옮긴다. 표 높이는 지운 행의 그려진 높이(셀 높이와 캐시된 줄 높이 중 큰 것)만큼 줄인다 |
| 제목 행 | 맨 위 제목 행(모든 칸이 `header`) 안에 넣은 행은 제목 행, 그 아래는 아니다. 열은 본뜬 칸의 표시를 따른다 |
| 다시 쓰는 것 | HWP5: 셀 `LIST_HEADER`를 (행, 열) 순서로 다시 놓고 `TABLE` 레코드의 행 수·열 수·행별 셀 수·셀 영역을 고친다. HWPX: 행마다 `hp:tr` 하나에 그 행에서 시작하는 `hp:tc`를 열 순서로, `rowCnt`/`colCnt`, `hp:cellzoneList`의 영역 |

## 그림

| 항목 | 규칙 | 근거 |
|---|---|---|
| 그림의 bin id | DocInfo `BIN_DATA` 목록의 **1부터 세는 순번**이다. 스트림 이름(`BinData/BIN%04X.ext`)은 그 레코드 안의 저장 id를 쓴다. 옛 파일은 둘이 다르다(예: 순번 1·2, 저장 id 2·3) | rhwp 정오표 §16, 코퍼스: 순번으로 찾은 이미지의 가로세로 비율이 그림 상자와 일치(저장 id로 찾으면 어긋남) |
| `SHAPE_COMPONENT` ctrl id | 최상위 그림은 `$pic`을 두 번 쓴다 | 한컴 확인 |
| 크기 기준 비트 | 그림도 공통 객체 속성 bit 15~19를 절대값으로 둔다(`0x040A6311`) | 한컴 확인 |
| 원본 크기 | `crop`과 이미지 크기 필드는 96 dpi 기준(픽셀 × 75 HWPUNIT) | 코퍼스(`big_file.hwp`, HWPX `imgDim`) |
| 압축 | JPEG·PNG는 `BIN_DATA` 속성을 "압축 안 함"(0x20)으로 두고 그대로 저장한다. BMP처럼 압축되지 않은 형식은 문서 압축을 따른다. HWPX도 PNG는 STORED, BMP는 DEFLATED | 코퍼스 |
| 줄 높이 | 그림만 있는 줄: `줄 높이 = 글자 높이 = 그림 높이 + 위아래 바깥 여백`, `기준선 ≈ 0.85 × 그 값` | 코퍼스 16,393건 중 16,393건 |
| HWPX 자식 순서 | `offset orgSz curSz flip rotationInfo renderingInfo img imgRect imgClip inMargin imgDim effects sz pos outMargin` (OWPML 스키마 순서와 다름) | 코퍼스 ≈700개 |

pyhangeul은 원본 크기 = 현재 크기로 만들어 변환 행렬을 모두 단위 행렬로 둔다.
코퍼스에서 그림이 있는 186개 파일 모두, 우리가 읽은 그림(크기, 임베드 바이트 수)이 hwplib/hwpxlib가 읽은 것과 같다.

## 누름틀(필드)

| 항목 | 값 |
|---|---|
| HWP5 | 필드 시작은 확장 제어 문자 3(`CTRL_HEADER` `%clk`: ctrl id, 속성 UINT32, 기타 BYTE, 명령 HWPString, instance id …), 끝은 인라인 제어 문자 4. 필드 이름은 `CTRL_DATA`의 매개변수 묶음: 묶음 id UINT16(0x021b), 개수 INT16, 항목 id UINT32(0x40000000 = 이름), 종류 UINT16(1 = 문자열), WORD 길이 + WCHAR |
| HWPX | `hp:ctrl/hp:fieldBegin type="CLICK_HERE" id name …` … `hp:ctrl/hp:fieldEnd beginIDRef`. 안내문은 `hp:stringParam name="Command"`의 `Direction:wstring:길이:글` |
| 겹친 필드 | 필드 안에 필드가 있을 수 있다(hwp2hwpx `field`: 바깥 `다라마바사아자`, 안 `바사`). HWP5의 끝 문자에는 짝 정보가 없어서 시작·끝을 깊이로 짝짓는다 |
| 여러 문단 | 필드가 여러 문단에 걸칠 수 있다(코퍼스 HWPX 153개 중 9개 이하, HWP5 `멀티라인누름틀`). pyhangeul은 읽기만 하고, 값을 쓰면 `ValueError` |
| 값 쓰기 | 시작과 끝 사이의 글을 지우고 새 글을 시작 표시 바로 뒤에 넣는다. 사이에 있던 다른 필드 표시는 남긴다. 새 글은 필드 안 첫 글의 글자 모양(없으면 시작 표시의 것) |
| 검증기 | HWPX `fieldEnd`는 앞서 시작한 `fieldBegin`을 가리키고, HWP5 끝 문자는 앞선 시작보다 많지 않다(코퍼스 1569개 통과) |

## 스타일

| 항목 | 값 |
|---|---|
| HWP5 `STYLE` | 이름(WORD 길이 + WCHAR), 영문 이름, 속성 BYTE(bit 0-2 종류: 0 문단, 1 글자), 다음 스타일 BYTE, 언어 INT16, 문단 모양 UINT16, 글자 모양 UINT16, (새 판) 양식 잠금 UINT16. 문단의 `style_id`는 DocInfo에서의 순번이다. 다음 스타일이 BYTE라서 스타일은 256개까지 |
| HWPX `hh:style` | `id type name engName paraPrIDRef charPrIDRef nextStyleIDRef langID lockForm`, id는 0..n-1(검증기). 글자 스타일(`type="CHAR"`)의 `paraPrIDRef`는 문단 모양 id가 아니다(템플릿 `쪽 번호`: 7340151) |
| 모양 공유 | 한컴 서식 파일에서 바탕글·본문·개요 1-7은 글자 모양 하나를 함께 쓴다. 그래서 스타일을 고치면 새 모양을 만들고, 그 스타일을 쓰면서 스타일 모양을 그대로 쓰던 문단·글만 옮긴다 |
| 적용 | 스타일을 적용하면 문단 모양과 모든 글자(문단 끝 포함)의 글자 모양이 스타일 것이 된다. 그 뒤 직접 준 서식은 다른 모양을 가리킨다 |
| 검증기 | 스타일이 가리키는 모양과 다음 스타일이 있고, 이름이 겹치지 않는다(코퍼스 1569개 통과) |
| 빈 문단 줄 높이 | 글이 없는 문단의 줄 높이는 문단 끝 글자의 크기다(코퍼스 99/99). 다른 스타일로 만든 빈 문단도 그렇게 캐시한다 |

## 개체 배치

표·그림·도형은 글자처럼 취급(글 줄 안에 놓임)하거나 따로 놓는다. 두 포맷이 같은 값을 담는다(hwp2hwpx 쌍에서 612개 값 중 610개가 같고, 다른 2개는 사각형 하나의 바깥 여백).

| 항목 | 값 |
|---|---|
| HWP5 | 개체 `CTRL_HEADER`의 공통 속성 UINT32(hwplib `GsoHeaderProperty`): bit 0 글자처럼 취급, 2 줄 간격에 영향, 3-4 세로 기준(0 종이, 1 쪽, 2 문단), 5-7 세로 정렬(위, 가운데, 아래, 안쪽, 바깥쪽), 8-9 가로 기준(0 종이, 1 쪽, 2 단, 3 문단), 10-12 가로 정렬(왼쪽, 가운데, 오른쪽, 안쪽, 바깥쪽), 13 본문 영역으로 제한, 14 겹침 허용, 15-17 너비 기준(4 절대), 18-19 높이 기준(2 절대), 21-23 본문 배치(0 어울림, 1 자리 차지, 2 글 뒤로, 3 글 앞으로), 24-25 글 흐름 방향(양쪽, 왼쪽, 오른쪽, 큰 쪽). 그다음 세로·가로 오프셋 INT32, …, 바깥 여백 4 × UINT16(오프셋 28) |
| HWPX | 개체의 `textWrap`(`SQUARE`, `TOP_AND_BOTTOM`, `BEHIND_TEXT`, `IN_FRONT_OF_TEXT`)·`textFlow`, `hp:pos`(`treatAsChar`, `vertRelTo`, `horzRelTo`, `vertAlign`, `horzAlign`, `vertOffset`, `horzOffset`, `flowWithText`, `allowOverlap`), `hp:outMargin` |
| 음수 오프셋 | HWPX는 32비트 부호 없는 수로 쓴다(코퍼스 52개). pyhangeul도 그렇게 쓰고, 읽을 때 부호를 되살린다 |
| 한컴이 쓰는 조합 | 따로 놓인 표는 대부분 자리 차지·문단/단 기준(코퍼스 1,051 + 218), 글 앞 사각형은 종이 기준·본문 제한 없음·겹침 허용. 글자처럼 취급하는 표는 가로 기준이 단(3,362)이나 문단(182) |
| 바뀌지 않는 비트 | 배치를 바꿔도 크기 기준(절대), 번호 범주(표/그림), 캡션 비트는 그대로 둔다 |
| HWP5 줄 캐시 | 자리 차지·문단 기준 개체가 있는 문단의 줄은 보통 글 줄이다(높이 = 글자 크기, 개체 높이가 아님). 다음 문단 첫 줄 위치 = 이 문단 첫 줄 위치 + 세로 오프셋 + 개체 높이 + 바깥 위·아래 여백(코퍼스 19개 중 18개), 문단 자신의 줄이 더 아래에서 끝나면 그 아래. 어울림·글 앞/뒤 개체는 줄 높이와 다음 문단 위치에 영향을 주지 않는다고 본다(어울림 옆 글의 줄 너비는 계산하지 않는다, 한컴 확인 필요) |
| 검증기 | HWP5 세로 기준·정렬·본문 배치 코드가 범위 안, HWPX 이름이 위 목록 안, 오프셋이 32비트 수(코퍼스 1569개 통과) |

## 도형·글상자·묶음·차트

`doc.shapes`(종류·크기·배치·선·채우기·글), `doc.charts`, `add_line` / `add_rect` / `add_textbox`. hwp2hwpx 쌍 12개에서 두 포맷으로 읽은 값(종류, 크기, 선, 채우기, 글, 묶음 구성, 배치)이 모두 같다(바깥 여백만 다름: 기울인 그림자는 HWP5 바깥 여백에 들어가고 HWPX에는 없다).

| 항목 | 규칙 | 근거 |
|---|---|---|
| HWP5 구조 | `CTRL_HEADER 'gso '` 아래 `SHAPE_COMPONENT` 하나. 그 아래 종류 레코드(`$rec` → `SHAPE_COMPONENT_RECTANGLE`, `$lin` → `_LINE` …, 묶음 `$con`은 자기 레코드 없이 구성원의 `SHAPE_COMPONENT`들). 글상자는 `LIST_HEADER` + 문단이 종류 레코드 앞. 문단은 `LIST_HEADER`와 같은 레벨(컨트롤 + 3) | 코퍼스 전부(검증기 규칙) |
| `SHAPE_COMPONENT` | 최상위 개체는 종류 id 두 번, 묶음 구성원은 한 번. 오프셋·묶음 수준 0, 버전 1, 원래 크기 = 현재 크기, 속성 0x00080000(글상자는 bit 24도: 0x01080000), 회전 중심 = 가운데, 행렬 한 벌(단위 행렬). 이어서 선 색·굵기·속성(bit 0-5 선 종류, 6-9 끝 모양 1 = 평면, 22-29 화살표 크기 중간, 30-31 화살표 채움; 0xD1000040 + 종류), 외곽선 0, 채우기(종류 0 = 없음: 종류 + 추가 길이 8바이트, 1 = 색: 면 색·무늬 색·무늬 −1·추가 길이 0·투명도 21바이트), 그림자 없음(색 #B2B2B2), 인스턴스 id(= CTRL_HEADER의 것 + 1, 하위 30비트), 선·그림자 투명도. 채운 사각형 252바이트, 선·채움 없는 사각형 239바이트 | hwp2hwpx `rectangle`·`line`(5.1.1.0) |
| 공통 속성 | 글자처럼 취급하는 글상자는 0x042A2311(글자처럼, 자리 차지, 문단 기준, 크기 절대, 그림 번호). 설명 글(`사각형입니다.`)은 없어도 된다 | kordoc `textbox-nested.hwp` |
| 글상자 `LIST_HEADER` | 33바이트: 문단 수, 속성(bit 5-6 세로 정렬: 0 위, 1 가운데, 2 아래), 안 여백 4 × UINT16(한컴 기본 283 = 1 mm), 마지막 너비 = 상자 너비, 0 13바이트. 줄 캐시는 vpos 0부터, 너비 = 상자 너비 − 좌우 여백(한컴은 2-3 작게 쓴다) | 코퍼스 5.0.3+ |
| 선 없음 | 한컴은 선 종류 0(HWPX `NONE`)에 굵기 33을 그대로 둔다(HWPX 64개) | 코퍼스 |
| HWPX | `hp:rect` / `hp:line` 자식 순서: offset orgSz curSz flip rotationInfo renderingInfo lineShape [hc:fillBrush] shadow [drawText] hc:pt0-3 (선: hc:startPt hc:endPt) sz pos outMargin [shapeComment]. 크기를 바꾸지 않은 도형의 `curSz`는 0 × 0. 글상자 `hp:drawText lastWidth name="" editable="0"` > `hp:subList`(vertAlign, textWidth/Height 0) + `hp:textMargin` | 코퍼스 700여 개 |
| 차트 | HWPX: `hp:switch/hp:case`(ooxmlchart 이름공간) 안의 `hp:chart chartIDRef="Chart/chart1.xml"`(OOXML 차트 파트, 계열·항목·값), `hp:default`에는 OLE 대체본. HWP5: OLE 개체 안에 `Contents` 스트림 하나(한컴 고유 `VtChart` 형식) — 알아보기만 하고 값은 읽지 않는다 | python-hwpx 픽스처, hwplib `차트.hwp` |
| 글상자 높이 | 한컴은 글상자를 글에 맞게 늘리지 않는다(넘친 글은 가려진다). `add_textbox`는 높이를 안 주면 글 폭을 어림해(한글·한자 = 글자 크기, 그 밖 = 절반) 줄 수 × 줄 간격 + 여백 + 1 mm로 정한다. `fit_height()`로 다시 맞춘다 | 한컴 확인 필요 |
| 검증기 | HWP5: `SHAPE_COMPONENT`가 하나, 캡션 밖에 문단 없음, 종류 레코드가 있음, 글상자 문단 수 = 선언. HWPX: 사각형 꼭짓점 4개, 선 끝점, 타원 중심·축, 알려진 선 종류, 글상자 `subList`에 문단(코퍼스 1569개 통과) | 코퍼스 |

## 머리말/꼬리말

한컴이 저장한 코퍼스(HWP5 4개 파일 9개, HWPX 32개 파일 45개)에서 확인했다. HWPX는 같은 구조를 XML로 적는다.

| 항목 | 규칙 | 근거 |
|---|---|---|
| 위치 | 구역 첫 문단에서 구역·단 정의(`secd`, `cold`) 바로 뒤, 본문 글자 앞. 머리말이 정의된 쪽부터 적용된다 | 코퍼스: 첫 문단에 있는 것이 HWP5 9개 중 5개, HWPX 45개 중 25개. 나머지는 문서 중간에서 바꾼 경우이거나 표 셀 안 |
| 제어문자 | 확장 제어문자 코드 16, 데이터는 ctrl id + 0 8바이트. `control_mask` bit 16 | 코퍼스 |
| `CTRL_HEADER` | 12바이트: ctrl id(`head`/`foot`), 적용 쪽(0 양쪽, 1 짝수, 2 홀수), 생성 번호. 5.0.2.x 이전 파일은 생성 번호 없이 8바이트 | 코퍼스, hwplib |
| `LIST_HEADER` | 34바이트: 문단 수(INT32), 속성(머리말 0 = 위 정렬, 꼬리말 0x40 = 아래 정렬), 글 너비 = 본문 너비, 글 높이 = `PAGE_DEF` 머리말/꼬리말 여백, 0 18바이트. 5.0.1.x는 26바이트 | 코퍼스 9/9 |
| 문단 | `LIST_HEADER`와 같은 레벨. "머리말" 스타일과 그 문단·글자 모양(꼬리말도 같은 스타일). 줄 캐시는 vpos 0부터, 너비 = 글 너비 | 코퍼스 |
| 같은 쪽 종류 | 한 문단에 같은 종류(머리말/꼬리말) + 같은 적용 쪽은 하나만 둔다. 양쪽과 홀수/짝수는 함께 둘 수 있다. 어느 쪽에 무엇이 보이는지는 아직 한글로 확인하지 않았다(`make-hancom-check.py`의 `header_footer` 샘플) | 코퍼스(`header_footer`: 양쪽 + 홀수 머리말) |
| HWPX | `<hp:ctrl><hp:header id applyPageType="BOTH\|EVEN\|ODD"><hp:subList … vertAlign="TOP\|BOTTOM" textWidth textHeight>`. `hp:ctrl`은 `secPr` run 안이나 바로 다음 run에 둔다(둘 다 한컴 저장본에 있음) | 코퍼스 45/45 |

한컴 줄 캐시의 줄 간격은 150 % 문단에서 글자 높이 900에 452로, 계산값(450)과 2만큼 다르다. pyhangeul은 계산값을 쓴다.
코퍼스에서 hwplib/hwpxlib가 읽은 최상위 머리말·꼬리말(종류, 적용 쪽, 글자)은 우리가 읽은 것과 모두 같다.

## 구역 끝의 메모 목록

메모는 구역의 **마지막 본문 문단** 자식으로 붙는다: `MEMO_LIST` → `LIST_HEADER` → 메모 문단들(오래된 파일은 `MEMO_LIST` 없이 `LIST_HEADER`부터).
문단을 끝에 추가하거나 마지막 문단을 지울 때 이 꼬리를 새 마지막 문단으로 옮겨야 한다.
옮기지 않으면 hwplib이 `This is not paragraph.`로 읽기를 거부한다(코퍼스 + 오라클로 발견, 검증기 규칙).

## DocInfo

rhwp는 DocInfo를 모델에서 다시 직렬화했을 때 파일이 손상되는 경우를 보고했다(일부 레코드를 완전히 재현하지 못함).
pyhangeul은 바꾸지 않은 레코드의 바이트를 그대로 유지하고, 새 글자 모양·글꼴·테두리는 목록 끝에 추가한 뒤 `ID_MAPPINGS` 개수를 맞춘다.
코퍼스 전체에서 레코드를 읽고 다시 쓰면 바이트까지 같다.

## CFB 컨테이너

한글은 디렉터리 이름 순서(길이, 대문자 코드 단위)는 지키지만 레드-블랙 트리의 검은 높이 규칙은 자주 어긴다.
우리 writer는 균형 잡힌 트리를 쓰고, 검사기는 한컴 파일을 위해 `strict_rb=False` 옵션을 둔다.

## 미리보기 글 (`PrvText`)

HWPX `Preview/PrvText.txt`(UTF-8, BOM 없음)와 HWP5 `PrvText` 스트림(UTF-16LE, 끝 NUL 없음, 압축 안 함)은 같은 형식이다.
코퍼스의 한컴 저장본과 비교해 HWPX 1,423개 중 1,296개, HWP5 113개 중 104개가 글자 하나까지 같다
(나머지는 한컴이 빈 문단 일부를 빼는 경우. 규칙을 찾지 못했다).

| 항목 | 규칙 |
|---|---|
| 문단 | 문단마다 끝에 CRLF |
| 표 | 표가 놓인 자리에 셀을 차례로 `<글>`로 쓴다. 셀 안 문단은 공백 하나로 잇는다. **첫 열(`colAddr=0`) 셀 앞에서 줄을 바꾼다**(`hp:tr` 경계가 아님. 나뉜 셀이 따로 `tr`에 있어도 같은 줄) |
| 표 안 표, 글상자, 묶음 안 글상자 | 같은 방식으로 `<…>` 안에 이어 쓴다. 캡션은 쓰지 않는다 |
| 탭 / 강제 줄바꿈 | 탭은 공백, 강제 줄바꿈은 아무것도 쓰지 않는다 |
| 머리말·꼬리말·각주·구역 정의 | 쓰지 않는다 |
| 길이 | 1022자에서 자른다(잘린 HWPX 225개 중 206개). 셀 안에서 잘리면 닫는 `>`까지 1022자 |

pyhangeul은 본문을 고친 뒤 저장할 때 미리보기 글을 다시 만든다. HWPX는 옛 내용을 보여 줄 `Preview/PrvImage.png`를 지운다.
한컴 저장본 HWPX 1,424개 중 1,056개에 이 파일이 없고, 어디에서도 참조하지 않는다(manifest, container, rdf).
HWP5 `PrvImage`는 그대로 둔다: 코퍼스의 한컴 저장본은 `PrvText`가 있으면 모두 `PrvImage`도 있다.

## HWP 5 → HWPX 변환

`pyhangeul.convert()` / `doc.save_as("x.hwpx")`. hwp2hwpx 코퍼스 쌍(한컴이 같은 문서를 두 포맷으로 저장한 39쌍)을 기대 출력으로 삼았다:
구역·바탕쪽마다 글이 한컴 HWPX와 같고, 속성 값은 98.5 %가 같다. 코퍼스 HWP5 142개가 모두 검증기를 통과하고 글자 손실이 없다(hwplib으로 읽은 원본과 hwpxlib으로 읽은 변환본의 표·그림·쪽 설정·머리말도 비교).

| 항목 | 규칙 | 근거 |
|---|---|---|
| 형식 | 한컴 2022 이후의 xml 1.5: 길이 값은 `hp:switch`(`HwpUnitChar` case에 절반 값, default에 레코드 값), `secPr`·`colPr`는 따로 run 하나, 문단 번호 수준 10개, `textDir` | 코퍼스 1.5 파일 1,300개 이상 |
| 문단 모양 | 바이트가 같은 `PARA_SHAPE`는 하나로 합친다 | 한컴 HWPX |
| 제어문자 | 0·10·13·24-31은 1 코드 단위, 4-9·19·20은 8 코드 단위(`CTRL_HEADER` 없음), 나머지는 다음 `CTRL_HEADER`를 쓴다. 제어 뒤에는 빈 `<hp:t/>`. 하이픈은 한컴 철자 `hp:hypen` | 한컴 HWPX |
| 선 종류 | 12번부터 `WAVE`, `DOUBLEWAVE`, `THICK3D`, `THICKREV3D`, `3D`, `REV3D` | OWPML XSD(앞 둘), 한컴 HWPX(나머지) |
| BinData | 스트림 `BinData/BIN%04X.<ext>`를 확장자까지 맞춰 찾는다(번호가 같은 낡은 스트림이 있음). 압축 여부는 속성 bit 4-5. 연결 파일(종류 0)은 href = 절대 경로, `isEmbeded="0"`인 manifest 항목. 이름은 처음 참조된 순서로 image1…, ole1… | 코퍼스(basicsReport, etc) |
| 그림 효과 | 플래그 bit 0 그림자, 1 네온, 2 부드러운 가장자리, 3 반사. 블록 길이가 바뀌므로 다 읽어야 `imgDim`이 맞는다. 실수는 float32의 가장 짧은 표기 | hwplib, 한컴 HWPX와 바이트 동일 |
| 그림 | `hp:pic` 자식 순서: … renderingInfo [lineShape] imgRect imgClip inMargin imgDim img effects. 색 반전 `reverse` = `SHAPE_COMPONENT` 속성 bit 24(그림만; 글상자는 같은 비트를 다른 뜻으로 쓴다). 테두리 `lineShape`는 늘 `outlineStyle="OUTER"`, `alpha` = 그림 정보 뒤 1바이트(테두리 투명도) | 한컴 HWPX(`picture` 쌍), 한컴 뷰어 PDF가 원본과 같다(#41) |
| 그림자와 바깥 여백 | HWP5 바깥 여백에는 그림자 폭이 들어가고 HWPX에는 없다. 평행 그림자(1-4): 그림자 쪽 여백에서 오프셋 ± 600을 뺀다. 기울인 그림자(5-10): 왼쪽·오른쪽 여백을 0으로(쌍 하나뿐: `rectangle`, HWP 2749/1133 → HWPX 0/0) | 한컴 HWPX, 한컴 뷰어 PDF(#41) |
| 글맵시 | `$tat` → `hp:textart`(모양·정렬·글꼴 종류 이름표) | 한컴 HWPX와 바이트 동일 |
| 글자 겹치기 | 원 모양(circleType≠0)이거나 U+3000으로 시작하면 첫 글자를 뺀다 | 한컴 HWPX, hwp2hwpx |
| 양식 단추 | `hp:btn`에는 value·backStyle이 없다 | 한컴 HWPX |
| 테두리 0 | 한컴이 아닌 HWP의 borderFill 0 참조는 빈 채우기를 1에 넣고 번호를 하나씩 민다 | 코퍼스 |
| 손실 | 옮기지 못한 개체는 `"control 'xxxx': n not converted, m with text that is lost"` 같은 경고로 돌려준다(`Conversion.lossless`) | — |

## 저장 결과의 재현성

같은 입력과 같은 스크립트는 같은 바이트를 낸다. HWPX의 새 zip 항목은 패키지 안의 가장 이른 시각(한컴은 1980-01-01)을 쓰고,
새 표·그림의 instance id는 문서마다 입력 바이트로 시드한 난수로 만든다(0x10000000 이상, 0이 아님).
