"""Write the Hancom-made test fixtures in tests/fixtures/hancom/ (Windows with Hancom Office).

    uv run python scripts/make-fixtures.py            # every fixture
    uv run python scripts/make-fixtures.py table 'table_*'  # only these

Each recipe below builds one document in Hancom Office through COM, the way a person would
(typing, inserting a table, merging cells …), and Hancom saves it as <name>.hwp and
<name>.hwpx from that one document. The files are ours: commit them with manifest.json, which
records what each holds and the Hancom version that wrote it. Tests read them without Hancom
(tests/fixtures.py).
"""

from __future__ import annotations

import copy
import fnmatch
import io
import json
import re
import sys
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import olefile  # noqa: E402

import pyhangeul  # noqa: E402
from tests.hancom import Hancom  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "hancom"


@dataclass
class Recipe:
    about: str
    build: Callable[[Hancom], None]
    # what Hancom starts from: a blank document, another fixture (``base``), or a document
    # pyhangeul builds (``seed``, saved and opened in Hancom; what Hancom does to it is the
    # point, e.g. inserting a row into a table with formatted cells)
    base: str | None = None
    seed: Callable[[], object] | None = None


RECIPES: dict[str, Recipe] = {}


def recipe(name: str, about: str, *, base: str | None = None, seed=None):
    def register(fn):
        RECIPES[name] = Recipe(about, fn, base, seed)
        return fn

    return register


# -- helpers ----------------------------------------------------------------------------------


def table(h: Hancom, rows: int, cols: int, cells: list[str] | None = None) -> None:
    """Insert a rows x cols table at the cursor (Hancom's defaults: column-wide, 0.12 mm
    solid borders), type ``cells`` row by row, and leave the cursor after the table."""
    h.execute("TableCreate", "HTableCreation", Rows=rows, Cols=cols, WidthType=0, HeightType=0)
    for i, text in enumerate(cells or []):
        if i:
            h.run("TableRightCell")
        h.type(text)
    h.run("Cancel", "MoveDocEnd")


def tables(h: Hancom) -> list:
    """The table controls of the document, in order."""
    out, ctrl = [], h.app.HeadCtrl
    while ctrl:
        if ctrl.CtrlID == "tbl":
            out.append(ctrl)
        ctrl = ctrl.Next
    return out


def address(row: int, col: int) -> str:
    """Hancom's cell address: column letter(s), row number (``B3`` = row 2, column 1)."""
    letters = ""
    col += 1
    while col:
        col, rest = divmod(col - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row + 1}"


def cell(h: Hancom, row: int, col: int, *, table: int = 0) -> None:
    """Put the cursor in the cell at (row, col) of the table-th table."""
    ctrl = tables(h)[table]
    h.app.SetPosBySet(ctrl.GetAnchorPos(0))
    h.app.FindCtrl()
    h.run("ShapeObjTableSelCell", "Cancel")  # in cell A1
    want = f"({address(row, col)})"
    for _ in range(1000):
        if h.app.KeyIndicator()[-1].startswith(want):
            return
        h.run("TableRightCell")
    raise RuntimeError(f"no cell {want}")


def block(h: Hancom, top: int, left: int, bottom: int, right: int, *, table: int = 0) -> None:
    """Select the cells from (top, left) to (bottom, right)."""
    cell(h, top, left, table=table)
    h.run("TableCellBlock", "TableCellBlockExtend")
    for _ in range(bottom - top):
        h.run("TableLowerCell")
    for _ in range(right - left):
        h.run("TableRightCell")


# -- recipes ----------------------------------------------------------------------------------


def shape(h: Hancom, kind: str, width: int, height: int, **values) -> None:
    """Draw a shape (``Rectangle``, ``Line``, ``Ellipse``, ``TextBox``) at the cursor, treated
    as a character unless ``TreatAsChar=0``; it stays selected."""
    h.execute(
        f"DrawObjCreator{kind}",
        "HShapeObject",
        **{"Width": width, "Height": height, "TreatAsChar": 1, **values},
    )


def leave_object(h: Hancom) -> None:
    """Back to the body text, at the end of the document (out of a cell or a text box)."""
    a = h.app.HAction
    a.Run("Cancel")
    for _ in range(4):
        if a.Run("MoveDocEnd"):
            return
        a.Run("CloseEx")
    raise RuntimeError("cannot leave the object")


def char(h: Hancom, **values) -> None:
    """Character shape for what is typed next (``Bold=1``, ``Height=1400``, ``TextColor=…``)."""
    h.execute("CharShape", "HCharShape", **values)


def para(h: Hancom, **values) -> None:
    """Paragraph shape of the current paragraph (``AlignType``, ``LeftMargin`` …)."""
    h.execute("ParagraphShape", "HParaShape", **values)


def rgb(color: str) -> int:
    """Hancom's color value (0x00BBGGRR) of "#RRGGBB"."""
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return b << 16 | g << 8 | r


# -- recipes: what Hancom builds -------------------------------------------------------------


@recipe("blank", "한컴이 새로 만든 빈 문서")
def _blank(h: Hancom) -> None:
    pass


@recipe("table", "본문 문단, 3x4 표(셀 글 'r-c'), 본문 문단")
def _table(h: Hancom) -> None:
    h.type("표 앞 문단\n")
    table(h, 3, 4, [f"{r}-{c}" for r in range(3) for c in range(4)])
    h.type("표 뒤 문단")


@recipe(
    "table_after_heading",
    "오른쪽 정렬·문단 위 7pt·아래 2pt·왼쪽 여백 10pt 문단 '제목' 뒤 2x2 표(셀 글 'r-c'), "
    "'본문' 스타일 문단 뒤 1x1 표('본문 칸'), 끝 문단",
)
def _table_after_heading(h: Hancom) -> None:
    # HParaShape takes twice the HWPUNIT values the file holds (1400 → 700)
    para(h, AlignType=2, PrevSpacing=1400, NextSpacing=400, LeftMargin=2000)
    h.type("제목\n")
    table(h, 2, 2, [f"{r}-{c}" for r in range(2) for c in range(2)])
    h.execute("Style", "HStyle", Apply=1)  # 본문
    h.type("본문 스타일\n")
    table(h, 1, 1, ["본문 칸"])
    h.type("끝 문단")


@recipe("placed_tables", "자리 차지(위아래) 표 18개: 행 수·문단 간격·글자 크기가 다른 문단 사이")
def _placed_tables(h: Hancom) -> None:
    for i in range(18):
        if i % 3 == 1:
            para(h, PrevSpacing=600 * (i % 4))
        if i % 4 == 2:
            char(h, Height=1400)
        elif i % 4 == 3:
            char(h, Height=1000)
        h.type(f"{i + 1}번째 표 위 문단\n")
        table(h, 1 + i % 3, 2 + i % 2, [f"표{i + 1}"])
    h.type("끝 문단")


def _merge_recipe(name: str, rows: int, cols: int, area: tuple[int, int, int, int]) -> None:
    @recipe(name, f"{rows}x{cols} 표(셀 글 'R0C0' …)의 {area} 칸을 한컴이 병합")
    def build(h: Hancom) -> None:
        table(h, rows, cols, [f"R{r}C{c}" for r in range(rows) for c in range(cols)])
        block(h, *area)
        h.run("TableMergeCell")
        leave_object(h)


_merge_recipe("table_merge_3x3_a1c2", 3, 3, (0, 0, 1, 2))
_merge_recipe("table_merge_2x2_whole", 2, 2, (0, 0, 1, 1))


@recipe("edit_base", "첫 문단에 매인 2x2 표, 본문 문단, 번호 문단 둘, 끝 문단: 편집 테스트의 바탕")
def _edit_base(h: Hancom) -> None:
    table(h, 2, 2, ["가", "나", "다", "라"])
    h.type("본문 다음 문단\n")
    h.run("PutParaNumber")
    h.type("번호 하나\n번호 둘\n")
    h.run("PutParaNumber")
    h.type("끝 문단")


@recipe(
    "header_footer", "본문, 머리말(양쪽) 'Header', 머리말(홀수 쪽) 'header2', 꼬리말(양쪽) '풋터'"
)
def _header_footer(h: Hancom) -> None:
    h.type("본문")
    for kind, page, text in ((0, 0, "Header"), (0, 2, "header2"), (1, 0, "풋터")):
        h.execute(
            "HeaderFooter",
            "HHeaderFooter",
            HeaderFooterStyle=0,
            HeaderFooterCtrlType=kind,
            Type=page,
        )
        h.type(text)
        h.run("CloseEx")


@recipe("notes", "각주 둘('각주 하나', '각주 둘')과 미주 하나('미주 하나')가 달린 본문")
def _notes(h: Hancom) -> None:
    h.type("각주가 달린 문단")
    for action, text in (("InsertFootnote", "각주 하나"), ("InsertEndnote", "미주 하나")):
        h.run(action)
        h.type(text)
        h.run("CloseEx", "MoveDocEnd")
    h.type("\n둘째 문단")
    h.run("InsertFootnote")
    h.type("각주 둘")
    h.run("CloseEx", "MoveDocEnd")


@recipe("memo", "메모가 달린 문단('메모 달 글', 메모 '메모 내용')")
def _memo(h: Hancom) -> None:
    h.type("앞 문단\n메모 달 글")
    h.run("MoveLineBegin", "MoveSelLineEnd", "InsertFieldMemo")
    h.type("메모 내용")
    h.run("CloseEx", "MoveDocEnd")
    h.type("\n뒤 문단")


@recipe(
    "fields", "누름틀: '이름'(안내 '성명', 값 '홍길동'), 표 칸 안의 '칸', 빈 '빈칸'(안내 '안내')"
)
def _fields(h: Hancom) -> None:
    h.type("성명: ")
    h.app.CreateField("성명", "이름 메모", "이름")
    h.app.PutFieldText("이름", "홍길동")
    h.run("MoveDocEnd")
    h.type("\n")
    table(h, 1, 2, ["표 칸"])
    cell(h, 0, 1)
    h.app.CreateField("칸 안내", "", "칸")
    h.app.PutFieldText("칸", "테이블안")
    leave_object(h)
    h.type("빈 누름틀: ")
    h.app.CreateField("안내", "", "빈칸")
    h.run("MoveDocEnd")


@recipe(
    "fields_emptied",
    "누름틀 셋: '채움'(안내 '안내 가', 값 '값'), 채웠다 비운 '비움'(안내 '안내 나'), "
    "글자를 쳐서 채운 '침'(안내 '안내 다', 값 '친 값')",
)
def _fields_emptied(h: Hancom) -> None:
    for name, guide in (("채움", "안내 가"), ("비움", "안내 나")):
        h.type(f"{name}: ")
        h.app.CreateField(guide, "", name)
        h.app.PutFieldText(name, "값")
        h.run("MoveDocEnd")
        h.type("\n")
    h.app.PutFieldText("비움", "")
    h.run("MoveDocEnd")
    h.type("침: ")
    h.app.CreateField("안내 다", "", "침")
    h.type("친 값")
    h.run("MoveDocEnd")


@recipe(
    "fields_nested", "누름틀 안의 누름틀: '가나[다라마[바사]아자]카타', 안내 '필드_out', '필드_in'"
)
def _fields_nested(h: Hancom) -> None:
    h.type("가나")
    h.app.CreateField("필드_out", "", "")
    h.type("다라마")
    h.app.CreateField("필드_in", "", "")
    h.type("바사")
    h.run("MoveRight")  # past the inner field's end
    h.type("아자")
    h.run("MoveRight")  # past the outer one's
    h.type("카타")


@recipe(
    "fields_named",
    "이름 있는 누름틀: 필드1 '테스트 누름틀', 필드2 '1234567', 표 칸의 Table필드1 '테이블안', "
    "여러 문단 값의 멀티라인누름틀, 긴 값의 long",
)
def _fields_named(h: Hancom) -> None:
    guide = "이곳을 마우스로 누르고 내용을 입력하세요."
    for name, value in (("필드1", "테스트 누름틀"), ("필드2", "1234567")):
        h.type(f"{name}: ")
        h.app.CreateField(guide, "", name)
        h.type(value)
        h.run("MoveDocEnd")
        h.type("\n")
    table(h, 1, 2, ["표 안"])
    cell(h, 0, 1)
    h.app.CreateField(guide, "", "Table필드1")
    h.type("테이블안")
    leave_object(h)
    h.type("여러 줄: ")
    h.app.CreateField(guide, "", "멀티라인누름틀")
    h.type("여러줄 문자열1\n여러줄 문자열2\n여러줄 문자열3")
    h.run("MoveDocEnd")
    h.type("\n긴 값: ")
    h.app.CreateField(guide, "", "long")
    h.type("가나다라마바사아자차카타파하 " * 8)
    h.run("MoveDocEnd")


@recipe("equation", "수식 셋: 'a over b', 'sqrt {x^2 + 1}', 'sum from {k=1} to n k'")
def _equation(h: Hancom) -> None:
    h.type("수식 앞 ")
    for i, script in enumerate(("a over b", "sqrt {x^2 + 1}", "sum from {k=1} to n k")):
        if i:
            h.type("\n")
        h.execute("EquationCreate", "HEqEdit", String=script, BaseUnit=1000)
        leave_object(h)


@recipe("captions", "아래 캡션('표 캡션')이 달린 1x2 표, 아래 캡션('A')이 달린 수식")
def _captions(h: Hancom) -> None:
    table(h, 1, 2, ["칸 글"])
    h.app.SetPosBySet(tables(h)[0].GetAnchorPos(0))
    h.app.FindCtrl()
    h.run("ShapeObjAttachCaption")  # "표 1" and the cursor after it
    h.type("표 캡션")
    leave_object(h)
    h.type("\n")
    h.execute("EquationCreate", "HEqEdit", String="(a+b) ^{2} =a ^{2} +2ab+b ^{2}", BaseUnit=1000)
    h.run("ShapeObjAttachCaption")
    h.type("A")
    leave_object(h)


@recipe(
    "hyperlinks",
    "하이퍼링크 둘: '앞 [누리집] 뒤'(https://example.com/a), '메일 [메일 주소]'(mailto:)",
)
def _hyperlinks(h: Hancom) -> None:
    for lead, text, command, tail in (
        ("앞 ", "누리집", "https://example.com/a;1;0;0;", " 뒤\n"),
        ("메일 ", "메일 주소", "mailto:someone@example.com;2;0;0;", ""),
    ):
        h.type(lead)
        h.execute("InsertHyperlink", "HHyperLink", Text=text, Command=command, NoLInk=0)
        h.type(tail)


@recipe("formula", "1x3 표: '1', '2', 계산식 '=SUM(A1:B1)'(결과 3)")
def _formula(h: Hancom) -> None:
    h.execute("TableCreate", "HTableCreation", Rows=1, Cols=3, WidthType=0, HeightType=0)
    h.type("1")
    h.run("TableRightCell")
    h.type("2")
    h.run("TableRightCell")
    h.execute("TableFormula", "HFieldCtrl", Command="=SUM(A1:B1)??%g;;", Editable=0)
    leave_object(h)


@recipe(
    "compose",
    "글자 겹치기 다섯: 원 '21', 원 '가', 반전 원 '3', 삼각형 '가', 모양 없이 겹친"
    " 한컴 반원 숫자 U+F028A U+F0294(㉒로 보인다)",
)
def _compose(h: Hancom) -> None:
    # CircleType: 0 none (letters overlapped), 1 circle, 2 reversed circle, 5 triangle
    for label, chars, circle, overlap in (
        ("원 21: ", "21", 1, 0),
        ("원 가: ", "가", 1, 0),
        ("반전 3: ", "3", 2, 0),
        ("삼각 가: ", "가", 5, 0),
        ("반원 22: ", "\U000f028a\U000f0294", 0, 1),
    ):
        h.type(label)
        h.execute(
            "ComposeChars", "HChCompose", Chars=chars, CircleType=circle, CharSize=-3,
            CheckCompose=overlap,
        )  # fmt: skip
        h.type(" 뒤\n")


@recipe("caption_table", "아래 캡션에 글 없이 범례 1x2 표('범례 가', '범례 나')만 든 2x2 표")
def _caption_table(h: Hancom) -> None:
    table(h, 2, 2, ["가", "나", "다", "라"])
    h.app.SetPosBySet(tables(h)[0].GetAnchorPos(0))
    h.app.FindCtrl()
    h.run("ShapeObjAttachCaption")
    h.run("MoveListBegin", "MoveSelListEnd", "Delete")  # no "표 1": the table alone (#83)
    h.execute("TableCreate", "HTableCreation", Rows=1, Cols=2, WidthType=0, HeightType=0)
    h.type("범례 가")
    h.run("TableRightCell")
    h.type("범례 나")
    leave_object(h)


@recipe("shapes", "글상자('상자 글'), 사각형, 선, 타원: 모두 글자처럼 취급, 80 x 40 mm 안팎")
def _shapes(h: Hancom) -> None:
    h.type("도형 앞\n")
    shape(h, "TextBox", 22677, 11339)
    h.run("ShapeObjTextBoxEdit")
    h.type("상자 글")
    leave_object(h)
    for kind in ("Rectangle", "Line", "Ellipse"):
        h.type("\n")
        shape(h, kind, 14173, 5669)
        leave_object(h)


@recipe("chart", "한컴 기본 차트 하나")
def _chart(h: Hancom) -> None:
    h.type("차트 앞\n")
    h.run("InsertChart", dialog=True)  # its data grid is closed: the default data
    leave_object(h)


@recipe(
    "runs", "한 문단 안의 여러 글자 모양: 보통, 굵게, 기울임, 14 pt 빨강, 밑줄, 취소선, 가운데 밑줄"
)
def _runs(h: Hancom) -> None:
    h.type("보통 ")
    for values, text in (
        ({"Bold": 1}, "굵게 "),
        ({"Bold": 0, "Italic": 1}, "기울임 "),
        ({"Italic": 0, "Height": 1400, "TextColor": rgb("#FF0000")}, "크고 빨강 "),
        ({"Height": 1000, "TextColor": 0, "UnderlineType": 1}, "밑줄 "),
        ({"UnderlineType": 0, "StrikeOutType": 1}, "취소선 "),
        ({"StrikeOutType": 0, "UnderlineType": 2}, "가운데 밑줄"),
    ):
        char(h, **values)
        h.type(text)


@recipe("lists", "글머리표 문단 둘, 문단 번호 1. 2.(둘째 아래 수준 한 단계), 개요 번호 문단")
def _lists(h: Hancom) -> None:
    h.type("제목\n")
    h.run("PutBullet")
    h.type("글머리 하나\n글머리 둘\n")
    h.run("PutBullet")  # off again
    h.run("PutParaNumber")
    h.type("번호 하나\n")
    h.run("ParaNumberBulletLevelDown")
    h.type("아래 수준\n")
    h.run("ParaNumberBulletLevelUp")
    h.type("번호 둘\n")
    h.run("PutParaNumber")  # off
    h.run("PutOutlineNumber")
    h.type("개요 문단")


@recipe(
    "lists_numbered",
    "문단 번호 세 수준: 각 문단의 글이 한컴이 그리는 번호(1, 2, 2-1, 3-2-1 …), 보통 문단 뒤 "
    "이어지는 5, 글머리표 셋",
)
def _lists_numbered(h: Hancom) -> None:
    h.type("번호 목록\n")
    h.run("PutParaNumber")
    level = 0
    for text in ("1", "2", "2-1", "3", "3-1", "3-2", "3-2-1", "3-2-2", "3-2-3", "4"):
        want = text.count("-")
        while level < want:
            h.run("ParaNumberBulletLevelDown")
            level += 1
        while level > want:
            h.run("ParaNumberBulletLevelUp")
            level -= 1
        h.type(text + "\n")
    while level:
        h.run("ParaNumberBulletLevelUp")
        level -= 1
    h.run("PutParaNumber")  # off
    h.type("사이 문단\n")
    h.run("PutParaNumber")
    h.type("5\n")
    h.run("PutParaNumber")
    h.run("PutBullet")
    h.type("글머리 1\n글머리 2\n글머리 3")


@recipe("page_setup", "B4 가로, 여백 20/20/15/15/10/10 mm, 쪽 번호 아래 가운데, 2쪽")
def _page_setup(h: Hancom) -> None:
    mm = 283.465
    h.execute(
        "PageSetup",
        "HSecDef",
        PageDef__PaperWidth=72852,
        PageDef__PaperHeight=103180,
        PageDef__Landscape=1,
        PageDef__LeftMargin=round(20 * mm),
        PageDef__RightMargin=round(20 * mm),
        PageDef__TopMargin=round(15 * mm),
        PageDef__BottomMargin=round(15 * mm),
        PageDef__HeaderLen=round(10 * mm),
        PageDef__FooterLen=round(10 * mm),
        ApplyClass=24,
        ApplyTo=3,
    )
    h.execute("PageNumPos", "HPageNumPos", DrawPos=5, NumberFormat=0)
    h.type("1쪽")
    h.run("BreakPage")
    h.type("2쪽")


@recipe(
    "page_controls",
    "머리말('머리'), 쪽 번호 아래 가운데, 3쪽: 2쪽에 새 쪽 번호 5, 3쪽에 머리말·쪽 번호 감추기",
)
def _page_controls(h: Hancom) -> None:
    h.execute("HeaderFooter", "HHeaderFooter", HeaderFooterStyle=0, HeaderFooterCtrlType=0, Type=0)
    h.type("머리")
    h.run("CloseEx")
    h.execute("PageNumPos", "HPageNumPos", DrawPos=5, NumberFormat=0)
    h.type("첫 쪽")
    h.run("BreakPage")
    h.type("둘째 쪽")
    h.execute("NewNumber", "HAutoNum", NumType=0, NewNumber=5)
    h.run("BreakPage")
    h.type("셋째 쪽")
    h.execute("PageHiding", "HPageHiding", Fields=0b100001)  # header, page number


def _page_number_in_cell_seed():
    """A 1x1 table whose cell holds the 쪽 번호 control (pyhangeul): Hancom's 쪽 번호 매기기
    puts it at the section start, but keeps one found in a cell (공문서 머리 상자, #89)."""
    d = pyhangeul.new("hwpx")
    d.paragraphs[0].text = "본문"
    t = d.add_table(1, 1)
    t.cell(0, 0).text = "머리 상자"
    s = d.sections[0]
    s.page_number = pyhangeul.PageNumber()
    ctrl = next(e for e in s.root.iter() if e.tag.endswith("}pageNum")).getparent()
    run = ctrl.getparent()
    run.remove(ctrl)
    cell_run = next(e for e in t.cell(0, 0).paragraphs[0].element if e.tag.endswith("}run"))
    cell_run.insert(0, ctrl)
    return d


@recipe(
    "page_number_in_cell",
    "쪽 번호(아래 가운데, '- 1 -') 컨트롤이 1x1 표('머리 상자') 셀 문단에 있는 문서(pyhangeul)를 "
    "한컴이 저장",
    seed=_page_number_in_cell_seed,
)
def _page_number_in_cell(h: Hancom) -> None:
    pass


@recipe("sections", "구역 둘: 첫 구역 A4 세로, 둘째 구역 가로")
def _sections(h: Hancom) -> None:
    h.type("첫 구역")
    h.run("BreakSection")
    h.type("둘째 구역")
    h.execute("PageSetup", "HSecDef", PageDef__Landscape=1, ApplyClass=24, ApplyTo=2)


LINES = (
    "정부는 내년부터 모든 공공 문서를 개방형 문서 형식으로 작성하고, 기존 문서도 단계적으로 "
    "바꾸어 국민 누구나 무료 프로그램으로 열람할 수 있도록 할 계획이다. ",
    "이번 조치는 특정 소프트웨어에 대한 의존을 줄이고 문서의 장기 보존성을 높이기 위한 것으로, "
    "Open Document Format and HWPX 2024 standards will apply to 1,234 agencies. ",
    "□ 추진 배경: 「전자정부법」 제18조에 따라 행정기관은 전자문서를 표준 형식으로 작성·보관해야 "
    "하며(2025. 3. 1. 시행), 위반 시 개선을 권고한다. ",
    "○ 점검 대상은 중앙행정기관 45곳과 지방자치단체 243곳(광역 17, 기초 226)이며 점검 기간은 "
    "2026년 1월부터 6월까지이다. ",
    "The quick brown fox jumps over the lazy dog; 1234567890 — a short Latin paragraph with "
    "punctuation, numbers (12.5%) and e-mail addresses like office@example.go.kr. ",
)


@recipe("linebreak", "여러 줄로 나뉘는 문단 40개: 글자 크기 9-14 pt, 굵게, 정렬·들여쓰기·왼쪽 여백")
def _linebreak(h: Hancom) -> None:
    sizes = (1000, 1200, 900, 1400, 1100)
    for i in range(40):
        if i:
            h.type("\n")
        char(h, Height=sizes[i % 5], Bold=int(i % 7 == 3))
        para(
            h,
            AlignType=(1, 0, 1, 3)[i % 4],  # Hancom's codes: 0 justify, 1 left, 3 centre
            Indentation=(0, 2000, -2000, 0, 1000)[i % 5],
            LeftMargin=(0, 0, 4000, 0, 8000, 0)[i % 6],
        )
        h.type(LINES[i % 5] * (1 + i % 3))


def _table_layout_width_seed():
    """Three tables (pyhangeul) whose stored widths are the plain sums of their cells, which
    Hancom does not keep: it lays the columns out again (#98)."""
    from pyhangeul.borders import Margins

    d = pyhangeul.new("hwpx")
    d.paragraphs[0].text = "표 너비"
    # a 40 wide column only merged cells span
    a = d.add_table(2, 4)
    a.col_widths = [10000, 3000, 40, 20000]
    a.merge(0, 2, 0, 3)
    a.merge(1, 1, 1, 2)
    # single cells narrower than their inner margins + 1 mm
    b = d.add_table(1, 4)
    b.col_widths = [10000, 60, 60, 10000]
    b.cell(0, 1).margin = Margins(0, 141, 141, 141)
    b.cell(0, 2).margin = Margins(510, 0, 141, 141)
    # rows that disagree: the second row's middle cell is stored 500 wider
    c = d.add_table(2, 3)
    c.col_widths = [10000, 10000, 10000]
    c.cell(1, 1)._set_size(10500, c.cell(1, 1).height)
    for t in (a, b, c):
        t._set_size(sum(x.width for x in t.cells if x.row == 0), t.height)
    return d


@recipe(
    "table_layout_width",
    "표 셋(pyhangeul, 표 너비는 0행 셀 너비의 합)을 한컴이 저장: 병합 셀만 걸친 40 너비 열(2x4), "
    "안 여백 + 1 mm보다 좁은 60 너비 셀 둘(1x4, 여백 0/141, 510/0), 둘째 행 가운데 셀만 500 넓은 "
    "2x3 표",
    seed=_table_layout_width_seed,
)
def _table_layout_width(h: Hancom) -> None:
    pass


# -- recipes: rows and columns Hancom inserts (tests/test_table_rows.py) --------------------


def _base(fill=None, size=None, heights=None, merge=None, widths=None):
    """A 3x3 table built by pyhangeul (cells 'r0c0' …), saved by Hancom as a base."""

    def seed():
        d = pyhangeul.new("hwpx")
        t = d.add_table(3, 3)
        for c in t.cells:
            c.text = f"r{c.row}c{c.col}"
        for (r, c), color in (fill or {}).items():
            t.cell(r, c).fill = color
        for (r, c), pt in (size or {}).items():
            for run in t.cell(r, c).paragraphs[0].runs:
                run.set_format(size=pt * 100)
        for r, h in (heights or {}).items():
            t.set_row_height(r, h)
        if widths:
            t.col_widths = widths
        if merge:
            t.merge(*merge)
        return d

    return seed


FILLS = ("#80E080", "#FFB040", "#60A0FF")
BASES = {
    "row_base": _base(),
    "row_formats_row1_base": _base(fill={(1, c): FILLS[c] for c in range(3)}, size={(1, 1): 15}),
    "row_tall_row1_base": _base(heights={1: 3282}),
    "row_vmerge_c1r01_base": _base(merge=(0, 1, 1, 1)),
    "row_hmerge_r1c01_base": _base(merge=(1, 0, 1, 1)),
    "column_base": _base(),
    "column_merge_r0c01_base": _base(merge=(0, 0, 0, 1)),
    "column_merge_r0c12_base": _base(merge=(0, 1, 0, 2)),
    "column_vmerge_c1r01_base": _base(merge=(0, 1, 1, 1)),
    "column_wide_col1_base": _base(widths=[13984, 16814, 11154]),
    "column_formats_base": _base(fill={(r, 1): FILLS[r] for r in range(3)}, size={(1, 1): 15}),
    "column_formats2_base": _base(size={(0, 1): 15}),
}


def _insert_recipes() -> None:
    from tests.test_table_rows import PAIRS

    for name, seed in BASES.items():
        recipe(
            f"table_insert_{name}", "3x3 표(pyhangeul)를 한컴이 저장: 행·열 넣기의 기준", seed=seed
        )(lambda h: None)
    for base, want, (kind, at, count, src), (row, col) in PAIRS:
        side = {("rows", True): 2, ("rows", False): 3, ("cols", True): 0, ("cols", False): 1}[
            kind, at == src
        ]
        what = {0: "왼쪽", 1: "오른쪽", 2: "위", 3: "아래"}[side]

        def build(h: Hancom, row=row, col=col, side=side, count=count) -> None:
            cell(h, row, col)
            h.execute("TableInsertRowColumn", "HTableInsertLine", Side=side, Count=count)
            leave_object(h)

        recipe(
            f"table_insert_{want}",
            f"table_insert_{base}의 ({row}, {col}) 칸에서 한컴이 {what}에 {count}개 넣음",
            base=f"table_insert_{base}",
        )(build)


_insert_recipes()


# -- recipes: Hancom's saves of pyhangeul's samples ------------------------------------------


def _hancom_check():
    import importlib.util

    path = ROOT / "scripts" / "make-hancom-check.py"
    spec = importlib.util.spec_from_file_location("make_hancom_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _resaved_recipes() -> None:
    check = _hancom_check()
    seeds = [(name, lambda b=build: b("hwpx")[0]) for name, build in check.BUILDS]
    seeds += [(f"example_{n}", lambda n=n: check._example(n).build("hwpx")) for n in check.EXAMPLES]
    for name, seed in seeds:
        recipe(
            f"resaved_{name}", f"pyhangeul의 확인 샘플 '{name}'을 한컴이 열어 다시 저장", seed=seed
        )(lambda h: None)


_resaved_recipes()


# -- personal data --------------------------------------------------------------------------

_META = re.compile(
    r'(<opf:meta name="(?:creator|lastsaveby|CreatedDate|ModifiedDate|date)" content="text")'
    r">([^<]*)</opf:meta>"
)


def scrub(hwpx: Path, hwp: Path) -> None:
    """Take the author (Hancom's user name) and the dates out of a saved pair, leaving the
    rest as Hancom wrote it: HWPX content.hpf metadata emptied (other parts byte for byte),
    the name overwritten in place in the HWP summary stream (same length, the compound file
    is not rewritten)."""
    src = zipfile.ZipFile(hwpx)
    hpf = src.read("Contents/content.hpf").decode("utf-8")
    names = {v for k, v in re.findall(r'name="(creator|lastsaveby)" content="text">([^<]*)<', hpf)}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "Contents/content.hpf":
                data = _META.sub(r"\1/>", hpf).encode("utf-8")
            z.writestr(copy.copy(info), data)
    src.close()
    hwpx.write_bytes(out.getvalue())
    ole = olefile.OleFileIO(str(hwp), write_mode=True)
    stream = "\x05HwpSummaryInformation"
    if ole.exists(stream):
        data = ole.openstream(stream).read()
        for name in filter(None, names):
            raw = name.encode("utf-16-le")
            data = data.replace(raw, ("x" * len(name)).encode("utf-16-le"))
        ole.write_stream(stream, data)
    ole.close()


# -- main -------------------------------------------------------------------------------------


def main(patterns: list[str]) -> None:
    names = [n for n in RECIPES if any(fnmatch.fnmatchcase(n, p) for p in patterns or ["*"])]
    unknown = [p for p in patterns if not any(fnmatch.fnmatchcase(n, p) for n in RECIPES)]
    if unknown:
        sys.exit(f"unknown fixture(s): {', '.join(unknown)}")
    OUT.mkdir(parents=True, exist_ok=True)
    manifest_path = OUT / "manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8")) if manifest_path.exists() else {}
    h = Hancom()
    tmp = Path(tempfile.mkdtemp(prefix="pyhangeul-fixtures-"))
    try:
        for name in names:
            r = RECIPES[name]
            h.new()
            if r.base:
                if not h.open(OUT / f"{r.base}.hwpx"):
                    sys.exit(f"{name}: Hancom did not open {r.base}")
            elif r.seed:
                seed = tmp / f"{name}.seed.hwpx"
                r.seed().save(seed)
                if not h.open(seed):
                    sys.exit(f"{name}: Hancom did not open its seed")
            r.build(h)
            h.layout()
            for ext in (".hwp", ".hwpx"):
                if not h.save(OUT / f"{name}{ext}"):
                    sys.exit(f"{name}: Hancom did not save {ext}")
            scrub(OUT / f"{name}.hwpx", OUT / f"{name}.hwp")
            manifest[name] = {"about": r.about, "hancom": h.version}
            print(f"{name}: {h.pages} page(s)")
    finally:
        h.quit()
    manifest = dict(sorted(manifest.items()))
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
