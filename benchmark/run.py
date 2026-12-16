"""Score pyhangeul on the benchmark set and write a report (#50).

    uv run --group render python -I benchmark/run.py            # all of selected.jsonl
    uv run --group render python -I benchmark/run.py --limit 10

For every document of ``benchmark/gov/selected.jsonl`` it records whether pyhangeul opens,
saves (the saved file passes the validator and opens again) and converts it (HWP 5 → HWPX),
and how complete the Markdown is: paragraphs and tables/pictures read straight from the file
(``tests/textcheck.py``), and the letters of the Hancom PDF (``benchmark/gov/pdf``) the
Markdown does not hold.

Results go to ``benchmark/gov/results/<time>.json`` and ``latest.json``; ``REPORT.md`` sums
them up and lists what changed since the previous run. Nothing here is a test: the numbers
are for finding what to fix next. A problem found here becomes a one-page fixture in
``tests/``.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # -I leaves it out; tests.textcheck lives there

import pyhangeul  # noqa: E402
from tests.textcheck import (  # noqa: E402
    Unreadable,
    markdown_objects,
    missing,
    pdf_letter_gap,
    pdf_lines,
    source_objects,
    source_paragraphs,
)

DATA = ROOT / "benchmark" / "gov"
RESULTS = DATA / "results"


def each_page_text(doc) -> str:
    """Text Hancom may draw on every page: headers, footers, repeated table header rows."""
    parts = [x.text for x in [*doc.headers, *doc.footers]]
    for t in doc.iter_tables():
        if t.repeat_header:
            parts += [c.text for c in t.cells if c.header]
    return "\n".join(parts)


def score(entry: dict) -> dict:
    path = DATA / entry["path"]
    pdf = DATA / "pdf" / (Path(entry["path"]).name + ".pdf")
    data = path.read_bytes()
    out: dict = {"path": entry["path"], "traits": entry.get("traits", [])}
    started = time.perf_counter()
    try:
        doc = pyhangeul.open(data)
        md = doc.to_markdown()
        doc.to_html()
    except pyhangeul.UnsupportedFileError as e:
        return out | {"open": f"unsupported: {e}"}
    except Exception as e:  # every failure is a finding
        return out | {"open": f"{type(e).__name__}: {e}", "trace": traceback.format_exc(limit=3)}
    out["open"] = "ok"
    out["seconds"] = round(time.perf_counter() - started, 2)
    try:
        again = pyhangeul.open(doc.to_bytes(validate=False))
        out["save"] = "ok" if not again.validate() else f"invalid: {again.validate()[:3]}"
    except Exception as e:
        out["save"] = f"{type(e).__name__}: {e}"
    if entry["path"].lower().endswith(".hwp"):
        try:
            converted = pyhangeul.open(doc.to_hwpx().to_bytes())
            out["convert"] = "ok" if converted.to_markdown() == md else "markdown differs"
        except Exception as e:
            out["convert"] = f"{type(e).__name__}: {e}"
    try:
        report = missing(source_paragraphs(data), md)
        src, got = source_objects(data), markdown_objects(md)
        out["paragraphs_missing"] = report.missing[:20]
        out["paragraphs_missing_count"] = len(report.missing)
        out["out_of_order_count"] = len(report.out_of_order)
        out["objects"] = {
            "file": [src.tables, src.pictures],
            "markdown": [got.tables, got.pictures],
        }
    except Unreadable:
        pass
    if pdf.exists():
        pages = pdf_lines(pdf)
        gap = pdf_letter_gap(pages, md, each_page=each_page_text(doc))
        out["pdf_pages"] = len(pages)
        out["pdf_letters"] = sum(len(x) for page in pages for x in page)
        out["letter_gap"] = sum(gap.values())
        out["letter_gap_sample"] = "".join(ch for ch, _ in gap.most_common(20))
    return out


def summary(rows: list[dict]) -> dict:
    opened = [r for r in rows if r.get("open") == "ok"]
    return {
        "documents": len(rows),
        "open": len(opened),
        "save_ok": sum(r.get("save") == "ok" for r in opened),
        "convert_ok": sum(r.get("convert") == "ok" for r in opened if "convert" in r),
        "convert_total": sum("convert" in r for r in opened),
        "paragraphs_missing": sum(r.get("paragraphs_missing_count", 0) for r in opened),
        "objects_differ": sum(
            r["objects"]["file"] != r["objects"]["markdown"] for r in opened if "objects" in r
        ),
        "letter_gap": sum(r.get("letter_gap", 0) for r in opened),
        "pdf_letters": sum(r.get("pdf_letters", 0) for r in opened),
    }


def problems(r: dict) -> list[str]:
    out = []
    if r.get("open") != "ok":
        out.append(f"open: {r.get('open')}")
        return out
    for key in ("save", "convert"):
        if r.get(key, "ok") != "ok":
            out.append(f"{key}: {r[key]}")
    if r.get("paragraphs_missing_count"):
        out.append(f"{r['paragraphs_missing_count']} paragraphs not in the Markdown")
    if "objects" in r and r["objects"]["file"] != r["objects"]["markdown"]:
        out.append(f"tables/pictures {r['objects']['file']} → Markdown {r['objects']['markdown']}")
    if r.get("letter_gap", 0) > 20:
        out.append(f"{r['letter_gap']} PDF letters not in the Markdown ({r['letter_gap_sample']})")
    return out


def write_report(rows: list[dict], previous: list[dict] | None) -> str:
    s = summary(rows)
    lines = [
        "# 벤치마크 결과",
        "",
        f"- 문서 {s['documents']}개, 열림 {s['open']}, 저장 후 다시 열림·검사 통과 {s['save_ok']}",
        f"- HWP 5 → HWPX 변환 후 같은 Markdown: {s['convert_ok']}/{s['convert_total']}",
        f"- Markdown에 없는 문단 {s['paragraphs_missing']}, "
        f"표·그림 수가 다른 문서 {s['objects_differ']}",
        f"- 한컴 PDF 글자 중 Markdown에 없는 것 {s['letter_gap']} / {s['pdf_letters']}",
        "",
    ]
    if previous is not None:
        before = {r["path"]: problems(r) for r in previous}
        better = [r["path"] for r in rows if len(problems(r)) < len(before.get(r["path"], []))]
        worse = [r["path"] for r in rows if len(problems(r)) > len(before.get(r["path"], []))]
        lines += ["## 지난 실행과 비교", "", f"- 나아짐 {len(better)}, 나빠짐 {len(worse)}"]
        lines += [f"  - 나빠짐: {p}" for p in worse]
        lines.append("")
    lines += ["## 문제가 있는 문서", ""]
    for r in sorted(rows, key=lambda r: -len(problems(r))):
        found = problems(r)
        if found:
            lines.append(f"- `{r['path']}`")
            lines += [f"  - {x}" for x in found]
    counts = Counter(
        t for r in rows if problems(r) for t in r.get("traits", []) if not t.startswith("year:")
    )
    lines += ["", "## 문제 문서의 특성", ""]
    lines += [f"- {t}: {n}" for t, n in counts.most_common(25)]
    return "\n".join(lines) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Korean paths on a cp1252 console (-I: no env)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, help="score only the first N documents")
    args = ap.parse_args()
    entries = [json.loads(x) for x in (DATA / "selected.jsonl").read_text("utf-8").splitlines()]
    entries = entries[: args.limit] if args.limit else entries
    rows = []
    for i, entry in enumerate(entries, 1):
        rows.append(score(entry))
        print(f"[{i}/{len(entries)}] {entry['path'][:70]}", flush=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    latest = RESULTS / "latest.json"
    previous = json.loads(latest.read_text("utf-8"))["rows"] if latest.exists() else None
    payload = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "summary": summary(rows), "rows": rows}
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    (RESULTS / f"{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(text, "utf-8")
    latest.write_text(text, "utf-8")
    (DATA / "REPORT.md").write_text(write_report(rows, previous), "utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False))
    print(f"report: {(DATA / 'REPORT.md').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
