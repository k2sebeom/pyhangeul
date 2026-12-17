"""Score pyhangeul on the benchmark set and write the HTML report (#50, #79).

    uv run --group render python -I benchmark/run.py                 # the committed set
    uv run --group render python -I benchmark/run.py --no-render     # without Chromium
    uv run --group render python -I benchmark/run.py --update-baseline

For every document of ``benchmark/set.toml``:

- stages: it opens, saves (the saved file passes the validator and opens again), and an
  HWP 5 converts to HWPX with the same Markdown;
- text: paragraphs, tables and pictures read straight from the file (``tests/textcheck.py``)
  are all in the Markdown; the letters of the Hancom PDF the Markdown lacks;
- coverage: for each feature ``features.py`` finds in the file (olefile/zip/lxml, not
  pyhangeul), how many the document model and the HTML show;
- render: ``to_html`` with the installed fonts, printed by Chromium, against the Hancom
  viewer's PDF page by page (``tests/render/pixels.py`` scores: share of differing ink, bad
  tiles), with page images and overlays for the report. A reference printed from other
  bytes or with other font files is stale and is not scored.

Results: ``benchmark/out/results/<time>.json`` and ``latest.json``, the report
``benchmark/out/report/index.html``. ``baseline.json`` (committed) holds the accepted
scores the report compares with; ``--update-baseline`` replaces it with this run.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))  # tests.textcheck, tests.render.pixels
sys.path.insert(0, str(HERE))

import features as tagger  # noqa: E402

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

SET = HERE / "set"
OUT = HERE / "out"
RESULTS = OUT / "results"
REPORT = OUT / "report"
BASELINE = HERE / "baseline.json"
THUMB_DPI = 50

# features.py name -> shape kind in the model (pyhangeul.shapes.KINDS)
SHAPE_KINDS = {
    "rectangle": "rect",
    "ellipse": "ellipse",
    "line": "line",
    "polygon": "polygon",
    "curve": "curve",
    "arc": "arc",
    "container": "group",
    "connect_line": "connector",
    "textart": "textart",
}
# features the model does not show (yet): listed in the report as "not modelled"
NOT_MODELLED = {
    "auto_number",
    "bookmark",
    "dutmal",
    "index_mark",
    "hidden_comment",
    "form_object",
    "memo",
    "multi_column",
    "vertical_text",
}
# not features of the content
IGNORED = {"preview_image", "scripts", "columns", "drawing_object", "doc_history"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# -- what to score --------------------------------------------------------------------------


def set_docs() -> list[dict]:
    import tomllib

    docs = tomllib.loads((HERE / "set.toml").read_text("utf-8"))["doc"]
    made = json.loads((SET / "manifest.json").read_text("utf-8"))
    out = []
    for d in docs:
        path = SET / d["id"]
        info = made.get(d["id"], {})
        ref = info.get("pdf", {})
        stale = None
        if not ref:
            stale = "no reference PDF: run set.py pdf"
        elif ref["sha256"] != sha256(path.read_bytes()):
            stale = "the file changed after its PDF was printed: run set.py pdf"
        out.append(
            {
                "id": d["id"],
                "path": path,
                "pdf": SET / "pdf" / f"{d['id']}.pdf",
                "stale": stale,
                "ref_fonts": ref.get("fonts", {}),
                "title": d.get("title", ""),
                "pair": d.get("pair"),
            }
        )
    return out


# -- scoring --------------------------------------------------------------------------------


def each_page_text(doc) -> str:
    """Text Hancom may draw on every page: headers, footers, repeated table header rows."""
    parts = [x.text for x in [*doc.headers, *doc.footers]]
    for t in doc.iter_tables():
        if t.repeat_header:
            parts += [c.text for c in t.cells if c.header]
    return "\n".join(parts)


def model_counts(doc, md: str, page_html: str) -> dict[str, dict[str, int]]:
    """For each feature: how many the document model shows, and the HTML where it can tell."""
    tables = list(doc.iter_tables())
    top = list(doc.iter_tables(nested=False))
    # pictures in paragraphs, and pictures that are members of a group (shape.children)
    pictures = list(doc.iter_pictures())
    members = [m.picture for s in doc.iter_shapes() for m in s.walk() if s.kind == "group"]
    pictures += [m for m in members if m is not None and m not in pictures]
    shapes = collections.Counter(s.kind for s in doc.iter_shapes())
    text_boxes = sum(1 for s in doc.iter_shapes() if s.is_text_box)
    notes = collections.Counter(n.kind for p in doc.iter_paragraphs() for n in p.notes)
    out = {
        "table": {"model": len(tables), "html": page_html.count("<table")},
        "nested_table": {"model": len(tables) - len(top)},
        # to_html draws a picture as an element with an image class (.imgN, a data URL)
        # the HTML can only draw pictures that have image data (a file may lack the stream)
        "picture": {"model": len(pictures)},
        "picture_drawn": {
            "with data": sum(1 for p in pictures if p.data),
            "html": len(re.findall(r'class="[^"]*\bimg\d+\b', page_html)),
        },
        "header": {"model": len(doc.headers)},
        "footer": {"model": len(doc.footers)},
        "footnote": {"model": notes["footnote"]},
        "endnote": {"model": notes["endnote"]},
        "chart": {"model": len(doc.charts)},
        "text_box": {"model": text_boxes},
        "click_here": {"model": len(doc.fields)},
        "hyperlink": {
            "model": len(doc.hyperlinks),
            "markdown": len(re.findall(r"\]\((?:https?|mailto):", md)),
        },
        # fields other than click-here and hyperlinks (formula, date, memo …), as the tagger
        "field": {
            "model": sum(
                1 for f in doc.iter_field_spans() if f.kind not in ("CLICK_HERE", "HYPERLINK")
            )
        },
        "new_number": {"model": sum(len(p.new_numbers) for p in doc.iter_paragraphs())},
        "page_hide": {"model": sum(p.page_hiding is not None for p in doc.iter_paragraphs())},
        "compose": {"model": sum(len(p.composes) for p in doc.iter_paragraphs())},
        "equation": {"model": len(re.findall(r"(?<!`)`[^`\n]+`(?!`)", md))},
        "page_number": {"model": sum(1 for s in doc.sections if s.page_number)},
    }
    for feature, kind in SHAPE_KINDS.items():
        out[feature] = {"model": shapes[kind]}
    return out


def coverage(path: Path, counts: dict | None) -> dict[str, dict]:
    """Every feature in the file (independent tagger) with what pyhangeul shows of it."""
    tags = tagger.analyze(path)
    found = {k: v for k, v in tags.get("features", {}).items() if k not in IGNORED}
    if tags.get("sections", 1) > 1:
        found["multi_section"] = tags["sections"]
    if tags.get("max_table_cells", 0) >= 200:
        found["big_table"] = 1
    out = {}
    for feature, n in sorted(found.items()):
        cell: dict = {"file": n}
        if counts is None:
            cell["status"] = "unread"
        elif feature in NOT_MODELLED:
            cell["status"] = "not modelled"
        elif feature in ("multi_section", "big_table"):
            cell["status"] = "ok"
        elif feature in counts:
            cell |= counts[feature]
            got = min(v for k, v in counts[feature].items())
            cell["status"] = "ok" if got >= n else "partial" if got else "lost"
            if feature == "picture" and "picture_drawn" in counts:
                drawn = counts["picture_drawn"]
                cell |= {"with data": drawn["with data"], "html": drawn["html"]}
                if cell["status"] == "ok" and drawn["html"] < drawn["with data"]:
                    cell["status"] = "partial"
        else:
            cell["status"] = "not modelled"
        out[feature] = cell
    return out


def text_checks(data: bytes, md: str, doc, pdf: Path) -> dict:
    out: dict = {}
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
        out["pdf_letters"] = sum(len(x) for page in pages for x in page)
        out["letter_gap"] = sum(gap.values())
        out["letter_gap_sample"] = "".join(ch for ch, _ in gap.most_common(20))
    return out


def render(doc_id: str, page_html: str, pdf: Path, chromium) -> dict:
    """Chromium's print of ``page_html`` against the Hancom PDF, page by page."""
    from PIL import ImageChops

    from tests.render import pixels

    pc = pixels._compare_module()
    slug = re.sub(r"[^\w.-]", "_", doc_id)
    img = REPORT / "img"
    img.mkdir(parents=True, exist_ok=True)
    actual = chromium.pdf(page_html, OUT / "html" / f"{slug}.pdf")
    pa, pb = pc.pages(pdf, pixels.DPI), pc.pages(actual, pixels.DPI)
    pages = []
    for i in range(max(len(pa), len(pb))):
        page: dict = {"page": i + 1}
        a = pa[i] if i < len(pa) else None
        b = pb[i] if i < len(pb) else None
        for name, im in (("hancom", a), ("html", b)):
            if im is not None:
                thumb = im.resize(
                    (im.width * THUMB_DPI // pixels.DPI, im.height * THUMB_DPI // pixels.DPI)
                )
                thumb.save(img / f"{slug}.p{i + 1}.{name}.png")
                page[name] = f"img/{slug}.p{i + 1}.{name}.png"
        if a is not None and b is not None:
            if a.size != b.size:
                b = b.resize(a.size)
            score, overlay = pc.compare_images(a, b)
            only_a, only_b = pc._outside(a, b, 1), pc._outside(b, a, 1)
            ink = ImageChops.lighter(pc._not_white(a), pc._not_white(b))
            overlay.save(img / f"{slug}.p{i + 1}.diff.png")
            page |= {
                "score": round(score, 4),
                "tiles": pixels._bad_tiles(only_a, only_b, ink),
                "diff": f"img/{slug}.p{i + 1}.diff.png",
            }
        else:
            page["score"] = 1.0
        pages.append(page)
    scored = [p["score"] for p in pages]
    return {
        "pages_hancom": len(pa),
        "pages_html": len(pb),
        "worst": max(scored, default=0.0),
        "mean": round(sum(scored) / len(scored), 4) if scored else 0.0,
        "tiles": sum(p.get("tiles", 0) for p in pages),
        "pages": pages,
    }


def score(entry: dict, chromium, fonts) -> dict:
    path, pdf = entry["path"], entry["pdf"]
    data = path.read_bytes()
    out: dict = {"id": entry["id"], "title": entry["title"], "pair": entry["pair"]}
    out["format"] = "hwp" if data.startswith(b"\xd0\xcf\x11\xe0") else "hwpx"
    started = time.perf_counter()
    try:
        doc = pyhangeul.open(data)
        md = doc.to_markdown()
        page_html = doc.to_html(fonts=fonts)
    except Exception as e:  # every failure is a finding
        out["open"] = f"{type(e).__name__}: {e}"
        out["trace"] = traceback.format_exc(limit=3)
        out["coverage"] = coverage(path, None)
        return out
    out["open"] = "ok"
    out["seconds"] = round(time.perf_counter() - started, 2)
    try:
        again = pyhangeul.open(doc.to_bytes(validate=False))
        problems = again.validate()
        out["save"] = "ok" if not problems else f"invalid: {problems[:3]}"
    except Exception as e:
        out["save"] = f"{type(e).__name__}: {e}"
    if out["format"] == "hwp":
        try:
            converted = pyhangeul.open(doc.to_hwpx().to_bytes())
            out["convert"] = "ok" if converted.to_markdown() == md else "markdown differs"
        except Exception as e:
            out["convert"] = f"{type(e).__name__}: {e}"
    out |= text_checks(data, md, doc, pdf)
    out["coverage"] = coverage(path, model_counts(doc, md, page_html))
    out["fonts"] = entry["ref_fonts"]
    if entry["stale"]:
        out["render"] = {"skipped": entry["stale"]}
    elif chromium is None:
        out["render"] = {"skipped": "--no-render"}
    elif not pdf.exists():
        out["render"] = {"skipped": "no reference PDF"}
    else:
        try:
            out["render"] = render(entry["id"], page_html, pdf, chromium)
        except Exception as e:
            out["render"] = {"error": f"{type(e).__name__}: {e}"}
    return out


# -- summary --------------------------------------------------------------------------------


def problems(r: dict) -> list[str]:
    if r.get("open") != "ok":
        return [f"open: {r.get('open')}"]
    out = [f"{k}: {r[k]}" for k in ("save", "convert") if r.get(k, "ok") != "ok"]
    if r.get("paragraphs_missing_count"):
        out.append(f"{r['paragraphs_missing_count']} paragraphs not in the Markdown")
    if "objects" in r and r["objects"]["file"] != r["objects"]["markdown"]:
        out.append(f"tables/pictures {r['objects']['file']} → Markdown {r['objects']['markdown']}")
    if r.get("letter_gap", 0) > 20:
        out.append(f"{r['letter_gap']} PDF letters not in the Markdown ({r['letter_gap_sample']})")
    lost = [f for f, c in r.get("coverage", {}).items() if c["status"] in ("lost", "partial")]
    if lost:
        out.append("features lost or partly lost: " + ", ".join(lost))
    rend = r.get("render", {})
    if "pages_hancom" in rend and rend["pages_hancom"] != rend["pages_html"]:
        out.append(f"{rend['pages_html']} pages in HTML, Hancom has {rend['pages_hancom']}")
    return out


def summary(rows: list[dict]) -> dict:
    opened = [r for r in rows if r.get("open") == "ok"]
    rendered = [r["render"] for r in rows if "worst" in r.get("render", {})]
    cells = [c for r in rows for c in r.get("coverage", {}).values()]
    return {
        "documents": len(rows),
        "open": len(opened),
        "save_ok": sum(r.get("save") == "ok" for r in opened),
        "convert_ok": sum(r.get("convert") == "ok" for r in opened if "convert" in r),
        "convert_total": sum("convert" in r for r in opened),
        "paragraphs_missing": sum(r.get("paragraphs_missing_count", 0) for r in opened),
        "letter_gap": sum(r.get("letter_gap", 0) for r in opened),
        "pdf_letters": sum(r.get("pdf_letters", 0) for r in opened),
        "features_ok": sum(c["status"] == "ok" for c in cells),
        "features_seen": sum(c["status"] in ("ok", "partial", "lost") for c in cells),
        "rendered": len(rendered),
        "pages_match": sum(x["pages_hancom"] == x["pages_html"] for x in rendered),
        "render_mean": round(sum(x["mean"] for x in rendered) / len(rendered), 4)
        if rendered
        else None,
    }


def baseline_of(rows: list[dict]) -> dict:
    out = {}
    for r in rows:
        rend = r.get("render", {})
        out[r["id"]] = {
            "problems": len(problems(r)),
            "letter_gap": r.get("letter_gap"),
            "features_ok": sum(c["status"] == "ok" for c in r.get("coverage", {}).values()),
            "render_mean": rend.get("mean"),
            "render_tiles": rend.get("tiles"),
        }
    return out


def git_commit() -> str:
    got = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, cwd=ROOT)
    dirty = subprocess.run(["git", "status", "--porcelain", "src"], capture_output=True, cwd=ROOT)
    return got.stdout.decode().strip() + ("+dirty" if dirty.stdout.strip() else "")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Korean paths on a cp1252 console (-I: no env)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--no-render", action="store_true", help="skip the Chromium comparison")
    ap.add_argument("--only", nargs="*", help="score only these ids")
    ap.add_argument("--update-baseline", action="store_true")
    args = ap.parse_args()
    entries = set_docs()
    if args.only:
        entries = [e for e in entries if e["id"] in args.only]
    from pyhangeul.fonts import FontSet

    fonts = FontSet()
    chromium = None
    if not args.no_render:
        from tests.render.pixels import Chromium

        chromium = Chromium()
    rows = []
    try:
        for i, entry in enumerate(entries, 1):
            rows.append(score(entry, chromium, fonts))
            print(f"[{i}/{len(entries)}] {entry['id'][:70]}", flush=True)
    finally:
        if chromium is not None:
            chromium.close()
    RESULTS.mkdir(parents=True, exist_ok=True)
    payload = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "commit": git_commit(),
        "pyhangeul": pyhangeul.__version__,
        "summary": summary(rows),
        "rows": rows,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    (RESULTS / f"{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(text, "utf-8")
    (RESULTS / "latest.json").write_text(text, "utf-8")
    baseline = json.loads(BASELINE.read_text("utf-8")) if BASELINE.exists() else {}
    if args.update_baseline:
        baseline = {"commit": payload["commit"], "docs": baseline_of(rows)}
        BASELINE.write_text(json.dumps(baseline, ensure_ascii=False, indent=1) + "\n", "utf-8")
    import report

    index = report.write(payload, baseline, REPORT)
    print(json.dumps(payload["summary"], ensure_ascii=False))
    print(f"report: {index}")


if __name__ == "__main__":
    main()
