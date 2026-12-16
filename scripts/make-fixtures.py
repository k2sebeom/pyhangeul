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
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.hancom import Hancom  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "hancom"
RECIPES: dict[str, tuple[str, Callable[[Hancom], None]]] = {}


def recipe(name: str, about: str):
    def register(fn):
        RECIPES[name] = (about, fn)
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
    try:
        for name in names or RECIPES:
            about, build = RECIPES[name]
            h.new()
            build(h)
            for ext in (".hwp", ".hwpx"):
                if not h.save(OUT / f"{name}{ext}"):
                    sys.exit(f"{name}: Hancom did not save {ext}")
            manifest[name] = {"about": about, "hancom": h.version}
            print(f"{name}: {h.pages} page(s)")
    finally:
        h.quit()
    manifest = dict(sorted(manifest.items()))
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
