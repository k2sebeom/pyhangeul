"""Compare two renderings of a document page by page.

    uv run --group render python scripts/pdf_compare.py A.pdf B.pdf [--diff DIR]

Both PDFs are rasterized at the same resolution in colour. A pixel of A differs when, in some
channel, its value lies more than TOLERANCE outside the range B takes within `--slack` pixels
(and the other way round), so a 1-pixel shift from anti-aliasing or rounding does not count but
a changed colour does. The score of a page is the share of differing pixels among the pixels
that are not white in A or B: 0.0 = the same, 1.0 = nothing in common.

With --diff, an overlay per differing page is written: the page faintly in gray, red where
only A differs, blue where only B differs.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import pypdfium2
from PIL import Image, ImageChops, ImageFilter

DPI = 100
TOLERANCE = 48  # per channel, out of 255
WHITE = 245  # a pixel brighter than this in every channel is paper


@dataclass
class PageDiff:
    page: int
    score: float
    size_a: tuple[int, int] | None
    size_b: tuple[int, int] | None


def pages(pdf: Path, dpi: int = DPI) -> list[Image.Image]:
    doc = pypdfium2.PdfDocument(str(pdf))
    return [doc[i].render(scale=dpi / 72).to_pil().convert("RGB") for i in range(len(doc))]


def _outside(a: Image.Image, b: Image.Image, slack: int) -> Image.Image:
    """Mask (L, 255 = yes) of pixels of `a` no colour of `b` nearby comes close to."""
    size = 2 * slack + 1
    lo = b.filter(ImageFilter.MinFilter(size))
    hi = b.filter(ImageFilter.MaxFilter(size))
    below = ImageChops.subtract(lo, a)  # how far a is under the darkest nearby b
    above = ImageChops.subtract(a, hi)  # how far a is over the lightest nearby b
    worst = ImageChops.lighter(below, above)
    r, g, bl = worst.split()
    return ImageChops.lighter(ImageChops.lighter(r, g), bl).point(
        lambda v: 255 if v > TOLERANCE else 0
    )


def _not_white(img: Image.Image) -> Image.Image:
    return img.convert("L").point(lambda v: 255 if v < WHITE else 0)


def compare_images(a: Image.Image, b: Image.Image, slack: int = 1) -> tuple[float, Image.Image]:
    if a.size != b.size:
        size = (max(a.width, b.width), max(a.height, b.height))
        a2, b2 = Image.new("RGB", size, "white"), Image.new("RGB", size, "white")
        a2.paste(a)
        b2.paste(b)
        a, b = a2, b2
    only_a, only_b = _outside(a, b, slack), _outside(b, a, slack)
    content = ImageChops.lighter(_not_white(a), _not_white(b)).histogram()[255]
    differ = ImageChops.lighter(only_a, only_b).histogram()[255]
    score = differ / content if content else 0.0
    gray = ImageChops.darker(a, b).convert("L").point(lambda v: 255 - (255 - v) // 3)
    overlay = Image.merge("RGB", (gray, gray, gray))
    overlay.paste((220, 0, 0), mask=only_a)
    overlay.paste((0, 0, 220), mask=only_b)
    return score, overlay


def compare(a: Path, b: Path, diff_dir: Path | None = None, slack: int = 1) -> list[PageDiff]:
    pa, pb = pages(a), pages(b)
    out = []
    for i in range(max(len(pa), len(pb))):
        size_a = pa[i].size if i < len(pa) else None
        size_b = pb[i].size if i < len(pb) else None
        if size_a is None or size_b is None:
            out.append(PageDiff(i + 1, 1.0, size_a, size_b))
            continue
        score, overlay = compare_images(pa[i], pb[i], slack)
        out.append(PageDiff(i + 1, score, size_a, size_b))
        if diff_dir and score > 0:
            diff_dir.mkdir(parents=True, exist_ok=True)
            overlay.save(diff_dir / f"{a.stem}__vs__{b.stem}.p{i + 1}.png")
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    ap.add_argument("--diff", type=Path, help="write overlays of differing pages here")
    ap.add_argument("--slack", type=int, default=1, help="pixels a mark may move (default 1)")
    args = ap.parse_args()
    worst = 0.0
    for d in compare(args.a, args.b, args.diff, args.slack):
        worst = max(worst, d.score)
        print(f"page {d.page}: {d.score:.4f}  {d.size_a} {d.size_b}")
    sys.exit(1 if worst > 0 else 0)


if __name__ == "__main__":
    main()
