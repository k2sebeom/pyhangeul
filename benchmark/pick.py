"""Pick a feature-diverse benchmark set from benchmark/gov/ and print it with the Hancom viewer.

    uv run python -I benchmark/pick.py select --size 80  # benchmark/gov/selected.jsonl
    uv run python -I benchmark/pick.py pdf               # benchmark/gov/pdf/*.pdf

`pdf` prints with the Hancom viewer; see scripts/hancom_print.py for the setup it needs.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))  # hancom_print
from hancom_print import print_pdf

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "benchmark" / "gov"
SELECTED = OUT / "selected.jsonl"

# present in (nearly) every Hancom file, so they say nothing about diversity
COMMON = {"preview_image", "scripts", "columns", "drawing_object"}
PER_FEATURE = 3


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x]


def buckets(r: dict) -> set[str]:
    """Traits besides features that the benchmark set should spread over."""
    version = r.get("version", "")
    if r["format"] == "hwpx":
        major = re.match(r"\d+", version)
        ver = f"hwpx-{major.group() if major else '?'}"
    else:
        ver = "hwp-" + ".".join(version.split(".")[:3])
    pages = r.get("pages", 0)
    size = "p1" if pages <= 1 else "p2-5" if pages <= 5 else "p6-15" if pages <= 15 else "p16+"
    out = {f"fmt:{r['format']}", f"ver:{ver}", f"year:{r['date'][:4]}", f"pages:{size}"}
    if r.get("sections", 1) > 1:
        out.add("multi_section")
    if r.get("max_table_cells", 0) >= 200:
        out.add("big_table")
    for ext in r.get("bindata", {}):
        out.add(f"bin:{ext}")
    return out


def traits(r: dict) -> set[str]:
    return {f for f in r.get("features", {}) if f not in COMMON} | buckets(r)


def select(size: int) -> None:
    rows = [r for r in read_jsonl(OUT / "features.jsonl") if r["format"] in ("hwp5", "hwpx")]
    rows = [r for r in rows if not {"password", "distribution"} & set(r.get("features", {}))] + [
        r for r in rows if {"password", "distribution"} & set(r.get("features", {}))
    ]
    have: collections.Counter = collections.Counter()
    chosen: list[dict] = []
    pool = list(rows)
    while pool and len(chosen) < size:

        def gain(r: dict) -> float:
            # rarer traits are worth more; a trait stops counting once it is covered
            return sum(1 / (1 + have[t]) for t in traits(r) if have[t] < PER_FEATURE)

        best = max(pool, key=lambda r: (gain(r), r.get("pages", 0) > 0, r["path"]))
        if gain(best) == 0:
            # everything covered: spread the rest over years and versions
            best = min(pool, key=lambda r: (sum(have[t] for t in buckets(r)), r["path"]))
        pool.remove(best)
        chosen.append(best)
        have.update(traits(best))
    with SELECTED.open("w", encoding="utf-8") as fh:
        for r in chosen:
            fh.write(
                json.dumps({"path": r["path"], "traits": sorted(traits(r))}, ensure_ascii=False)
            )
            fh.write("\n")
    everything = collections.Counter(t for r in rows for t in traits(r))
    print(f"chose {len(chosen)} of {len(rows)} files -> {SELECTED.relative_to(ROOT)}")
    for t in sorted(everything, key=lambda t: (t.split(":")[0], -everything[t])):
        print(f"  {t:22} {have[t]:3} / {everything[t]}")


def pdf(timeout: int, force: bool) -> None:
    status_path = OUT / "pdf" / "status.json"
    status = json.loads(status_path.read_text("utf-8")) if status_path.exists() else {}
    for entry in read_jsonl(SELECTED):
        source = OUT / entry["path"]
        target = OUT / "pdf" / (Path(entry["path"]).name + ".pdf")
        if target.exists() and not force:
            continue
        result = print_pdf(source, target, timeout)
        status[entry["path"]] = result
        print(f"{result:8} {entry['path']}")
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(json.dumps(status, ensure_ascii=False, indent=1), "utf-8")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--size", type=int, default=80)
    p = sub.add_parser("pdf")
    p.add_argument("--timeout", type=int, default=180, help="seconds per file")
    p.add_argument("--force", action="store_true", help="convert files that already have a PDF")
    args = ap.parse_args()
    if args.cmd == "select":
        select(args.size)
    else:
        pdf(args.timeout, args.force)


if __name__ == "__main__":
    main()
