# 한컴 오피스로 만든 fixture와 한컴 판정

테스트의 정답은 한컴 오피스다. 한컴 오피스 2024가 설치된 Windows에서 COM(`HWPFrame.HwpObject`)으로 한컴을 움직여
두 가지를 한다.

1. **fixture 만들기**: `scripts/make-fixtures.py`가 기능별 문서를 한컴으로 만들어 `tests/fixtures/hancom/<이름>.{hwp,hwpx}`에
   저장한다. 같은 문서를 한컴이 두 형식으로 저장한 쌍이다. 저장소에 커밋하므로 테스트는 어디서나(CI 포함) 한컴 없이 읽는다.
2. **한컴 판정**: `tests/hancom.py`가 pyhangeul이 쓴 파일을 한컴으로 열고 두 형식으로 다시 저장한다. 그다음 pyhangeul이
   다시 읽은 모습(`summary`)이 원래와 같은지 본다(`assert_hancom_keeps`). `independent_open`을 쓰는 테스트는 모두 이 판정을
   받는다. 한컴이 없으면 건너뛴다(`@needs_hancom`, `PYHANGEUL_HANCOM=0`으로 끌 수 있다).

다른 라이브러리의 샘플 파일(옛 `references/` submodule)과 Java 구현(hwplib/hwpxlib)은 더 쓰지 않는다.

## 준비

- 한컴 오피스 2024(한글). 뷰어만으로는 안 된다(COM 서버가 없다).
- `uv sync` (Windows에서는 dev 그룹에 pywin32, comtypes가 들어 있다)
- 대화형 데스크톱 세션에서 실행한다. 한컴 창은 숨겨 둔다.

```sh
uv run python scripts/make-fixtures.py                    # 모든 fixture
uv run python scripts/make-fixtures.py table 'fields_*'   # 일부만 (이름 패턴)
uv run pytest -q -n auto                                  # 한컴 판정 포함
```

## fixture

`manifest.json`에 fixture마다 담은 내용과 만든 한컴 버전을 적는다. 레시피는 셋 중 하나에서 시작한다.

- 빈 문서에서 사람처럼 만든다: 글 입력, 표 만들기, 셀 병합, 행 넣기, 누름틀, 머리말, 각주, 수식, 도형, 차트, 캡션, 문단 번호 …
  `table`, `fields_nested`, `shapes`처럼 "pyhangeul이 한컴처럼 만드는가"를 비교하는 대상이다.
- 다른 fixture(`base=`)를 열고 한컴 동작만 더한다: `table_insert_*`는 기준 표에 한컴이 행·열을 넣은 결과다.
- pyhangeul이 만든 문서(`seed=`)를 한컴이 열어 다시 저장한다: `resaved_*`는 `make-hancom-check.py`의 샘플을 한컴이 저장한
  것이다. 내용은 pyhangeul이 만들었지만 파일은 한컴이 썼으므로 읽기·검증 규칙의 보정에 쓴다.

저장할 때 한컴이 넣는 작성자(한컴 사용자 이름)와 날짜는 지운다(`scrub`). HWPX는 `content.hpf`의 메타데이터만 비우고,
HWP는 요약 정보 스트림 안의 이름을 같은 길이로 덮어써서 나머지는 한컴이 쓴 그대로 둔다. `tests/test_fixtures.py`가 지킨다.

만들 수 없는 것: 묶음 개체(COM으로 개체 여러 개를 선택할 수 없다), OLE 개체(삽입 대화상자가 필요하다), 옛 한컴 버전이
저장한 파일(#43의 5.0.0.6·5.0.2.4 줄 캐시 문제처럼 옛 파일에만 있는 경우는 더 확인할 수 없다).

## 한컴 자동화에서 알게 된 것

| 무엇 | 내용 |
|---|---|
| 파일 접근 보안 | 자동화가 TEMP 밖의 파일을 열거나 저장하면 한컴이 사용자에게 허락을 묻는다("한글을 이용하여 위 파일에 접근하려는 시도…"). `SetMessageBoxMode`로 답할 수 없다. `Hancom.open/save`는 TEMP 안의 사본을 거친다 |
| 대화상자 | 숨긴 한컴이 띄운 대화상자는 COM 호출을 영원히 막는다. 감시 스레드가 0.5초마다 한컴 프로세스의 보이는 최상위 창을 찾는다. 찾으면 UI Automation(MTA 스레드여야 결과가 나온다)으로 글을 읽고 `WM_CLOSE`로 닫는다. 대부분 WPF 창이고, 버튼 Invoke는 듣지 않는다. 호출은 대화상자 글과 함께 실패한다 |
| 숨은 설명 | 문서 보안 수준이 [높음]이면 숨은 설명이 든 문서를 열 때 대화상자가 뜬다(위의 감시 스레드가 닫는다) |
| `Run` | `app.Run`은 성공하든 실패하든 None을 돌려준다. `HAction.Run`을 쓴다 |
| 매개변수 | 타입 라이브러리에 없는 항목도 있다. `HSet.SetItem`으로 넣는다. 하위 세트(`PageDef` 등)는 속성으로 넣어야 한다(`SetItem`은 무시된다) |
| 배치 | 숨긴 한컴은 글을 뒤에서 조금씩 배치하고, 저장은 그때까지 된 것만 담는다. 너무 일찍 저장한 HWP에는 `PARA_LINE_SEG`가 없고 표 높이도 처음 값 그대로다. `Hancom.layout`이 버리는 HWP 저장으로 본문 문단에 줄이 다 생길 때까지 기다린다 |
| 글 추출 | `GetTextFile("TEXT")`는 ANSI라서 U+2212 같은 글자를 `&#8722;`로 쓴다. `"UNICODE"`를 쓴다. 목록 머리(1.)와 비어 있는 누름틀의 안내문을 넣고, 머리말·꼬리말은 넣지 않는다. 빈 문서에는 None을 돌려준다 |
| `Open()` | XML이 깨졌거나 잘린 파일에는 False를 돌려준다. 없는 ID를 가리키는 참조(`charPrIDRef="999"`)는 아무 말 없이 연다. 그래서 다시 저장한 결과를 비교한다 |
| 차트 | `InsertChart`는 데이터 편집 창을 띄운다(닫으면 기본 데이터의 차트가 남는다). 한컴 2024는 HWP에 차트를 OLE 개체로 저장하고, 그 안에 HWPX의 차트 파트와 같은 OOXML을 둔다(#76) |
| COM으로 그린 도형 | `DrawObjCreator*`를 `HShapeObject`(너비·높이·글자처럼 취급)로 Execute하면 도형이 생긴다(글상자는 이어서 `ShapeObjTextBoxEdit`). 원래 크기·현재 크기·회전 중심은 0이고, 사각형 꼭짓점 좌표는 초기화되지 않은 값이며, 글상자의 선 블록은 0이다. 사람이 그리거나 크기를 바꾸면 채워지는 값이라 비교에서 뺀다 |
| 셀 이동 | 표 컨트롤 위치로 가서(`SetPosBySet`, `FindCtrl`) `ShapeObjTableSelCell`로 A1에 들어간 뒤, `KeyIndicator()`의 셀 주소("(B3)")가 맞을 때까지 `TableRightCell`을 한다 |
| 시작 실패 | 한컴이 업데이트 중이거나 앞 인스턴스가 끝나는 중이면 `0x80080005`(서버 실행 실패)가 난다. 다시 시도한다 |
| 프로세스 | pytest-xdist 워커마다 한컴이 하나씩 뜬다. xdist 워커에서는 `atexit`가 돌지 않으니 `pytest_sessionfinish`(tests/conftest.py)에서 끝낸다 |

## 한컴 2014와 2024의 차이 (옛 corpus와 다른 점)

옛 corpus의 hwp2hwpx 쌍은 한컴 2014(xml 1.4)가 저장했다. 지금 정답은 한컴 2024다.

- 그림 `hp:pic` 자식 순서: 2024는 `hc:img`를 `renderingInfo` 바로 뒤에, 테두리 `lineShape`를 그다음에 쓴다
- 새로 그린 도형의 캡션 번호 종류가 `NONE`이다(2014 쌍은 `PICTURE`)
- 새 문서의 A4 높이가 84186이다(2014 빈 문서와 pyhangeul 템플릿은 84188). 템플릿 교체는 따로 결정한다(#73)
- 기본 글상자에 채우기가 없다
