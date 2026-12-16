"""Write the Hancom-made test fixtures in tests/fixtures/hancom/ (Windows with Hancom Office).

    uv run python scripts/make-fixtures.py            # every fixture
    uv run python scripts/make-fixtures.py table ...  # only these

Each recipe below builds one document in Hancom Office through COM, the way a person would
(typing, inserting a table, merging cells …), and Hancom saves it as <name>.hwp and
<name>.hwpx from that one document. The files are ours: commit them with manifest.json, which
records what each holds and the Hancom version that wrote it. Tests read them without Hancom
(tests/fixtures.py).
"""

from __future__ import annotations

import json
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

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


@recipe("table", "본문 문단, 3x4 표(셀 글 'r-c'), 본문 문단")
def _table(h: Hancom) -> None:
    h.type("표 앞 문단\n")
    table(h, 3, 4, [f"{r}-{c}" for r in range(3) for c in range(4)])
    h.type("표 뒤 문단")


# -- main -------------------------------------------------------------------------------------


def main(names: list[str]) -> None:
    unknown = set(names) - set(RECIPES)
    if unknown:
        sys.exit(f"unknown fixture(s): {', '.join(sorted(unknown))}")
    OUT.mkdir(parents=True, exist_ok=True)
    manifest_path = OUT / "manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8")) if manifest_path.exists() else {}
    h = Hancom()
    tmp = Path(tempfile.mkdtemp(prefix="pyhangeul-fixtures-"))
    try:
        for name in names or RECIPES:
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
