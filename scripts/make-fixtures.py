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

import fnmatch
import json
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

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


def _merge_recipe(name: str, rows: int, cols: int, area: tuple[int, int, int, int]) -> None:
    @recipe(name, f"{rows}x{cols} 표(셀 글 'R0C0' …)의 {area} 칸을 한컴이 병합")
    def build(h: Hancom) -> None:
        table(h, rows, cols, [f"R{r}C{c}" for r in range(rows) for c in range(cols)])
        block(h, *area)
        h.run("TableMergeCell")
        leave_object(h)


_merge_recipe("table_merge_3x3_a1c2", 3, 3, (0, 0, 1, 2))
_merge_recipe("table_merge_2x2_whole", 2, 2, (0, 0, 1, 1))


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


@recipe("equation", "수식 셋: 'a over b', 'sqrt {x^2 + 1}', 'sum from {k=1} to n k'")
def _equation(h: Hancom) -> None:
    h.type("수식 앞 ")
    for i, script in enumerate(("a over b", "sqrt {x^2 + 1}", "sum from {k=1} to n k")):
        if i:
            h.type("\n")
        h.execute("EquationCreate", "HEqEdit", String=script, BaseUnit=1000)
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


@recipe("runs", "한 문단 안의 여러 글자 모양: 보통, 굵게, 기울임, 14 pt 빨강, 밑줄")
def _runs(h: Hancom) -> None:
    h.type("보통 ")
    for values, text in (
        ({"Bold": 1}, "굵게 "),
        ({"Bold": 0, "Italic": 1}, "기울임 "),
        ({"Italic": 0, "Height": 1400, "TextColor": rgb("#FF0000")}, "크고 빨강 "),
        ({"Height": 1000, "TextColor": 0, "UnderlineType": 1}, "밑줄"),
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
)


@recipe("linebreak", "여러 줄로 나뉘는 문단들: 본문 10 pt, 12 pt 굵게, 양쪽/왼쪽 정렬, 들여쓰기")
def _linebreak(h: Hancom) -> None:
    for i in range(8):
        if i:
            h.type("\n")
        if i % 4 == 1:
            char(h, Height=1200, Bold=1)
        elif i % 4 == 2:
            char(h, Height=1000, Bold=0)
            para(h, AlignType=1, Indentation=2000)
        elif i % 4 == 3:
            para(h, AlignType=0, Indentation=0, LeftMargin=4000)
        h.type(LINES[i % 2] * (1 + i % 3))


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
            for ext in (".hwp", ".hwpx"):
                if not h.save(OUT / f"{name}{ext}"):
                    sys.exit(f"{name}: Hancom did not save {ext}")
            manifest[name] = {"about": r.about, "hancom": h.version}
            print(f"{name}: {h.pages} page(s)")
    finally:
        h.quit()
    manifest = dict(sorted(manifest.items()))
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
