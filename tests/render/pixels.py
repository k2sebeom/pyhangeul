"""Print ``to_html`` with headless Chromium and compare it with Hancom's PDF of the same
document, pixel by pixel (#48). Needs the ``render`` dependency group and Chromium
(``uv run playwright install chromium``); callers skip without them.

Scores (both PDFs rasterized at ``DPI``, ``scripts/pdf_compare.py``):
- ``score``: the worst page's share of differing ink pixels (0 = the same);
- ``tiles``: square tiles of ``TILE`` px where most of the ink differs (a missing word is
  a bad tile even when the page score hardly moves).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FONTS = HERE / "fonts"
EXPECTED = HERE / "expected"
BASELINES = HERE / "baselines.json"
OUT = ROOT / ".render-test"  # rendered PDFs and diff overlays (git-ignored)

# google/fonts 99c71a05dd6b9e1224bd42d3ecef52ad91f72f65, ofl/nanum*: the files the Hancom
# viewer printed the references with
PINNED = {
    "NanumGothic-Regular.ttf": "76f45ef4a6bcff344c837c95a7dcc26e017e38b5846d5ae0cdcb5b86be2e2d31",
    "NanumMyeongjo-Regular.ttf": "7ed9e8653a8ed04285d51dc343ffea6eb3d9c73afc27383ea8929ee4ffd03205",
}
DPI = 100
TILE = 32
BAD_TILE = 0.5  # share of a tile's ink pixels that differ
MIN_INK = 40  # ink pixels a tile needs before it counts


def _compare_module():
    name = "pdf_compare"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def font_set():
    """The pinned Nanum fonts, checked, and nothing else (no system fonts)."""
    from pyhangeul.fonts import FontSet

    for name, digest in PINNED.items():
        got = hashlib.sha256((FONTS / name).read_bytes()).hexdigest()
        if got != digest:
            raise AssertionError(f"{name} is not the pinned file (sha256 {got})")
    return FontSet([FONTS], system=False)


def manifest() -> dict:
    path = EXPECTED / "manifest.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def baselines() -> dict:
    return json.loads(BASELINES.read_text("utf-8")) if BASELINES.exists() else {}


def save_baselines(data: dict) -> None:
    BASELINES.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", "utf-8")


class Chromium:
    """One headless Chromium for many pages."""

    def __init__(self):
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        # the page and its fonts are local files
        self.browser = self._pw.chromium.launch(
            # unhinted: FreeType (Linux) would round every advance to whole pixels
            args=["--allow-file-access-from-files", "--font-render-hinting=none"]
        )

    def pdf(self, html: str, out: Path) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        page_file = out.with_suffix(".html")
        page_file.write_text(html, "utf-8")
        page = self.browser.new_page()
        try:
            page.goto(page_file.as_uri())
            page.evaluate("document.fonts.ready")
            failed = page.evaluate(
                "[...document.fonts].filter(f => f.status == 'error').map(f => f.family)"
            )
            if failed:  # Chromium would draw a system font: the scores mean nothing
                raise RuntimeError(f"fonts did not load: {sorted(set(failed))}")
            page.pdf(path=str(out), prefer_css_page_size=True, print_background=True)
        finally:
            page.close()
        return out

    def close(self) -> None:
        self.browser.close()
        self._pw.stop()


@dataclass
class Result:
    pages_expected: int
    pages_actual: int
    score: float  # worst page
    tiles: int  # bad tiles, all pages

    def as_dict(self) -> dict:
        return asdict(self)


def _bad_tiles(only_a, only_b, ink) -> int:
    from PIL import ImageChops

    differ = ImageChops.lighter(only_a, only_b)
    bad = 0
    for y in range(0, ink.height, TILE):
        for x in range(0, ink.width, TILE):
            box = (x, y, x + TILE, y + TILE)
            n_ink = ink.crop(box).histogram()[255]
            if n_ink >= MIN_INK and differ.crop(box).histogram()[255] > BAD_TILE * n_ink:
                bad += 1
    return bad


def compare(expected: Path, actual: Path, diff_dir: Path | None = None) -> Result:
    from PIL import ImageChops

    pc = _compare_module()
    pa, pb = pc.pages(expected, DPI), pc.pages(actual, DPI)
    worst, tiles = 0.0, 0
    for i in range(min(len(pa), len(pb))):
        a, b = pa[i], pb[i]
        if a.size != b.size:
            b = b.resize(a.size)
        score, overlay = pc.compare_images(a, b)
        only_a, only_b = pc._outside(a, b, 1), pc._outside(b, a, 1)
        ink = ImageChops.lighter(pc._not_white(a), pc._not_white(b))
        tiles += _bad_tiles(only_a, only_b, ink)
        worst = max(worst, score)
        if diff_dir is not None:
            diff_dir.mkdir(parents=True, exist_ok=True)
            overlay.save(diff_dir / f"{actual.stem}.p{i + 1}.png")
    return Result(len(pa), len(pb), round(worst, 4), tiles)
