"""Build the Hancom check samples, print them with the Hancom viewer and compare the renderings.

    uv run --group render python scripts/render-check.py [out_dir] [--reuse] [--skip-build]

One command for the manual check (docs/render-check.md):

1. `scripts/make-hancom-check.py out_dir` writes the samples, CHECKLIST.md and pairs.json;
2. every sample, and every corpus original a sample is compared with, is printed to
   out_dir/pdf/ with `scripts/hancom_print.py` (Windows, interactive desktop session);
3. each pair of pairs.json is compared with `scripts/pdf_compare.py`; overlays of differing
   pages go to out_dir/pdf/diff/;
4. out_dir/pdf/REPORT.md lists the print results and the worst page score of each pair.

Kinds of pairs and what their score means:
- hwp-hwpx: the same sample written in both formats. pyhangeul builds both with the same
  code, so Hancom should draw them the same; a high score is a bug in one of the writers.
- converted: HWP 5 original vs pyhangeul's HWPX conversion. Should be close to 0.
- edited: Hancom-saved original vs pyhangeul's edit. Differs by design: look at the overlay
  and check that only the edited places changed.

--reuse keeps a PDF that is newer than its source (printing takes 5-20 s per file).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
THRESHOLD = 0.05  # docs/render-check.md: a score above this deserves a look at the overlay


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up there
    spec.loader.exec_module(module)
    return module


def _pdf_name(source: Path, out: Path) -> str:
    """PDF file name of a sample (its own name) or of a corpus original (prefixed)."""
    if source.parent == out:
        return source.name + ".pdf"
    parts = source.parts
    rel = parts[parts.index("references") + 1 :] if "references" in parts else (source.name,)
    return "original_" + "_".join(rel) + ".pdf"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("out", nargs="?", type=Path, default=Path("hancom-check"))
    ap.add_argument("--reuse", action="store_true", help="keep PDFs newer than their source")
    ap.add_argument("--skip-build", action="store_true", help="use the samples already in out")
    ap.add_argument("--timeout", type=int, default=180, help="seconds per file")
    args = ap.parse_args()
    out = args.out.resolve()

    if not args.skip_build:
        build = [sys.executable, str(HERE / "make-hancom-check.py"), str(out)]
        subprocess.run(build, check=True)
    pairs = json.loads((out / "pairs.json").read_text(encoding="utf-8"))

    printer = _load("hancom_print")
    compare = _load("pdf_compare")
    pdf_dir = out / "pdf"
    sources = [p for p in sorted(out.iterdir()) if p.suffix in (".hwp", ".hwpx")]
    for pair in pairs:
        for key in ("a", "b"):
            path = Path(pair[key])
            pair[key] = path if path.is_absolute() else out / path
            if pair[key] not in sources:
                sources.append(pair[key])

    printed: dict[Path, str] = {}
    for source in sources:
        target = pdf_dir / _pdf_name(source, out)
        if args.reuse and target.exists() and target.stat().st_mtime > source.stat().st_mtime:
            printed[source] = "ok (reused)"
        else:
            printed[source] = printer.print_pdf(source, target, args.timeout)
        print(f"{printed[source]:8} {target.name}", flush=True)

    rows = []
    for pair in pairs:
        a, b = pair["a"], pair["b"]
        pdf_a, pdf_b = (pdf_dir / _pdf_name(p, out) for p in (a, b))
        if not (printed[a].startswith("ok") and printed[b].startswith("ok")):
            rows.append((pair["kind"], a, b, None, "not printed"))
            continue
        diffs = compare.compare(pdf_a, pdf_b, pdf_dir / "diff")
        worst = max(diffs, key=lambda d: d.score)
        n_a, n_b = (sum(getattr(d, k) is not None for d in diffs) for k in ("size_a", "size_b"))
        rows.append((pair["kind"], a, b, worst.score, f"pages {n_a}/{n_b}, worst p{worst.page}"))
        print(f"{worst.score:.4f} {pair['kind']:9} {pdf_a.name} / {pdf_b.name}", flush=True)

    lines = ["# 렌더 확인 결과", "", "## 인쇄", "", "| 파일 | 결과 |", "|---|---|"]
    lines += [f"| {_pdf_name(s, out)} | {r} |" for s, r in printed.items()]
    lines += ["", "## 비교", "", f"점수 > {THRESHOLD}이면 겹침 그림(diff/)을 본다. "
              "edited는 편집한 자리만 달라야 한다.", "",
              "| 종류 | A | B | 최대 점수 | 비고 |", "|---|---|---|---|---|"]  # fmt: skip
    for kind, a, b, score, note in rows:
        mark = "" if score is None else f"{score:.4f}" + (" ⚠" if score > THRESHOLD else "")
        lines.append(f"| {kind} | {_pdf_name(a, out)} | {_pdf_name(b, out)} | {mark} | {note} |")
    (pdf_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    failed = sum(not r.startswith("ok") for r in printed.values())
    flagged = sum(score is not None and score > THRESHOLD and kind != "edited"
                  for kind, _, _, score, _ in rows)  # fmt: skip
    print(f"{len(printed)} printed ({failed} failed), {len(rows)} pairs ({flagged} over "
          f"{THRESHOLD}, not counting edits): {pdf_dir / 'REPORT.md'}")  # fmt: skip
    sys.exit(1 if failed or flagged else 0)


if __name__ == "__main__":
    main()
