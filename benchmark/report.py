"""The benchmark report: one HTML page (and its page images) from a ``run.py`` result.

    uv run python -I benchmark/report.py      # again from benchmark/out/results/latest.json

Sections: the run (commit, viewer, fonts), headline numbers against ``baseline.json``,
feature coverage (feature × document: what the independent tagger found and what pyhangeul
shows of it), the render comparison (per document, then per page: Hancom, HTML, overlay)
and the problems of each document.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# status palette (fixed; every use has a symbol and a label too)
STATUS = {
    "ok": ("✓", "shown", "#0aac23", "#ffffff"),
    "partial": ("◐", "partly shown", "#fbb315", "#0b0b0b"),
    "lost": ("✕", "lost", "#dc3c3d", "#ffffff"),
    "not modelled": ("–", "not modelled", "var(--neutral)", "var(--ink-2)"),
    "unread": ("?", "not opened", "var(--neutral)", "var(--ink-2)"),
}

CSS = """
:root { --plane:#f9f9f9; --surface:#ffffff; --ink:#191919; --ink-2:#666666; --grid:#e7e7e7;
  --axis:#c2c2c2; --ring:rgba(11,11,11,0.10); --neutral:#efefef; --good:#006c10; --bad:#dc3c3d;
  --bar:#2370cd; --track:#cce3fd; }
@media (prefers-color-scheme: dark) {
  :root { --plane:#0b0b0b; --surface:#191919; --ink:#efefef; --ink-2:#9c9c9c; --grid:#303030;
    --axis:#474747; --ring:rgba(255,255,255,0.10); --neutral:#383838; --good:#53c556;
    --bad:#dc3c3d; --bar:#338ced; --track:#1757ac; }
}
* { box-sizing:border-box; }
body { margin:0; padding:24px 32px 64px; background:var(--plane); color:var(--ink);
  font:14px/1.5 system-ui, "Malgun Gothic", sans-serif; }
h1 { font-size:22px; margin:0 0 4px; } h2 { font-size:17px; margin:40px 0 4px; }
h3 { font-size:15px; margin:24px 0 8px; }
.sub { color:var(--ink-2); margin:0 0 16px; }
.card { background:var(--surface); border:1px solid var(--ring); border-radius:8px; padding:16px; }
.tiles { display:grid; grid-template-columns:repeat(auto-fill,minmax(170px,1fr)); gap:12px; }
.tile .label { color:var(--ink-2); font-size:13px; }
.tile .value { font-size:26px; font-weight:600; }
.tile .delta { font-size:13px; color:var(--ink-2); }
.delta.good { color:var(--good); } .delta.bad { color:var(--bad); }
table { border-collapse:collapse; font-variant-numeric:tabular-nums; }
th, td { padding:4px 8px; text-align:left; border-bottom:1px solid var(--grid);
  vertical-align:top; }
th { color:var(--ink-2); font-weight:500; font-size:13px; }
.scroll { overflow-x:auto; }
.matrix th.doc { writing-mode:vertical-rl; transform:rotate(180deg); white-space:nowrap;
  max-height:220px; overflow:hidden; text-overflow:ellipsis; font-size:12px; padding:6px 2px; }
.matrix td.cell { width:26px; height:26px; padding:0; text-align:center;
  border:2px solid var(--surface); border-radius:4px; font-size:13px; cursor:default; }
.legend { display:flex; gap:16px; flex-wrap:wrap; margin:0 0 12px; color:var(--ink-2);
  font-size:13px; }
.legend span.sw { display:inline-block; width:18px; height:18px; border-radius:4px;
  text-align:center; line-height:18px; margin-right:6px; vertical-align:-4px; font-size:12px; }
.bar { position:relative; width:160px; height:10px; background:var(--track); border-radius:4px; }
.bar > i { position:absolute; left:0; top:0; bottom:0; background:var(--bar); border-radius:4px; }
.pages { display:grid; grid-template-columns:repeat(auto-fill,minmax(330px,1fr)); gap:16px; }
.page .imgs { display:grid; grid-template-columns:1fr 1fr 1fr; gap:4px; }
.page img { width:100%; border:1px solid var(--ring); background:#fff; }
.page .cap { display:grid; grid-template-columns:1fr 1fr 1fr; gap:4px; color:var(--ink-2);
  font-size:12px; }
.muted { color:var(--ink-2); }
ul.problems { margin:4px 0 0; padding-left:20px; }
details { margin:8px 0; } summary { cursor:pointer; }
#tip { position:fixed; pointer-events:none; background:var(--surface); color:var(--ink);
  border:1px solid var(--ring); border-radius:6px; padding:6px 8px; font-size:12px;
  box-shadow:0 2px 8px rgba(0,0,0,.15); display:none; max-width:320px; z-index:9; }
"""

TIP_JS = """
const tip = document.getElementById('tip');
document.addEventListener('mouseover', e => {
  const t = e.target.closest('[data-tip]');
  if (!t) { tip.style.display = 'none'; return; }
  tip.innerHTML = t.dataset.tip; tip.style.display = 'block';
});
document.addEventListener('mousemove', e => {
  tip.style.left = Math.min(e.clientX + 14, innerWidth - 330) + 'px';
  tip.style.top = (e.clientY + 14) + 'px';
});
"""


def esc(x) -> str:
    return html.escape(str(x), quote=True)


def _delta(now, before, *, lower_is_better: bool, fmt=str) -> str:
    if now is None or before is None or now == before:
        return '<div class="delta">no change</div>' if before is not None else ""
    better = (now < before) == lower_is_better
    arrow = "▲" if now > before else "▼"
    word = "better" if better else "worse"
    cls = "good" if better else "bad"
    return f'<div class="delta {cls}">{arrow} {fmt(abs(now - before))} {word} than baseline</div>'


def tiles(s: dict, base_docs: dict, rows: list[dict]) -> str:
    def tile(label, value, delta=""):
        return (
            f'<div class="card tile"><div class="label">{esc(label)}</div>'
            f'<div class="value">{value}</div>{delta}</div>'
        )

    def base_sum(key):
        vals = [base_docs[r["id"]].get(key) for r in rows if r["id"] in base_docs]
        vals = [v for v in vals if v is not None]
        return sum(vals) if vals and len(vals) == len(rows) else None

    now_ok = s["features_ok"]
    render_now = s["render_mean"]
    base_render = [base_docs.get(r["id"], {}).get("render_mean") for r in rows]
    base_render = [v for v in base_render if v is not None]
    render_before = round(sum(base_render) / len(base_render), 4) if base_render else None
    out = [
        tile("Documents opened", f"{s['open']} / {s['documents']}"),
        tile("Saved and reopened", f"{s['save_ok']} / {s['open']}"),
        tile("HWP 5 → HWPX, same Markdown", f"{s['convert_ok']} / {s['convert_total']}"),
        tile(
            "Features shown",
            f"{now_ok} / {s['features_seen']}",
            _delta(now_ok, base_sum("features_ok"), lower_is_better=False),
        ),
        tile(
            "Hancom PDF letters not in Markdown",
            f"{s['letter_gap']:,}",
            _delta(s["letter_gap"], base_sum("letter_gap"), lower_is_better=True),
        ),
        tile("Page counts that match", f"{s['pages_match']} / {s['rendered']}"),
        tile(
            "Render difference (mean, 0 = same)",
            f"{render_now:.3f}" if render_now is not None else "–",
            _delta(render_now, render_before, lower_is_better=True, fmt=lambda v: f"{v:.3f}"),
        ),
    ]
    return '<div class="tiles">' + "".join(out) + "</div>"


def matrix(rows: list[dict]) -> str:
    features = sorted({f for r in rows for f in r.get("coverage", {})})
    if not features:
        return '<p class="muted">No features found.</p>'
    legend = "".join(
        f'<span><span class="sw" style="background:{bg};color:{fg}">{sym}</span>{esc(label)}</span>'
        for sym, label, bg, fg in STATUS.values()
    )
    legend += (
        '<span><span class="sw" style="border:1px solid var(--grid)"></span>not in the file</span>'
    )
    head = "".join(f'<th class="doc" title="{esc(r["id"])}">{esc(r["id"])}</th>' for r in rows)
    body = []
    for f in features:
        cells, ok, seen = [], 0, 0
        for r in rows:
            c = r.get("coverage", {}).get(f)
            if c is None:
                cells.append('<td class="cell"></td>')
                continue
            sym, label, bg, fg = STATUS[c["status"]]
            seen += 1
            ok += c["status"] == "ok"
            counts = f"in the file: {c['file']}"
            if "model" in c:
                counts += f"<br>in the model: {c['model']}"
            if "html" in c:
                counts += f"<br>in the HTML: {c['html']}"
            tip = f"<b>{esc(f)}</b> · {esc(r['id'])}<br>{esc(label)}<br>{counts}"
            cells.append(
                f'<td class="cell" style="background:{bg};color:{fg}" data-tip="{esc(tip)}">'
                f"{sym}</td>"
            )
        body.append(
            f"<tr><th>{esc(f)}</th>{''.join(cells)}<td class='muted'>{ok} / {seen}</td></tr>"
        )
    return (
        f'<div class="legend">{legend}</div><div class="scroll"><table class="matrix">'
        f"<tr><th>feature</th>{head}<th>shown</th></tr>{''.join(body)}</table></div>"
    )


def render_table(rows: list[dict], base_docs: dict) -> str:
    scored = [r for r in rows if "mean" in r.get("render", {})]
    skipped = [r for r in rows if "mean" not in r.get("render", {})]
    scored.sort(key=lambda r: -r["render"]["mean"])
    out = [
        "<table><tr><th>document</th><th>pages Hancom / HTML</th><th>mean difference</th>"
        "<th></th><th>worst page</th><th>bad tiles</th><th>baseline</th></tr>"
    ]
    for r in scored:
        x = r["render"]
        before = base_docs.get(r["id"], {}).get("render_mean")
        change = "–" if before is None else f"{x['mean'] - before:+.3f}"
        pages = f"{x['pages_hancom']} / {x['pages_html']}"
        if x["pages_hancom"] != x["pages_html"]:
            pages += " ✕"
        tip = f"{esc(r['id'])}<br>mean {x['mean']:.3f}, worst {x['worst']:.3f}"
        out.append(
            f'<tr><td><a href="#{esc(r["id"])}">{esc(r["id"])}</a></td><td>{pages}</td>'
            f"<td>{x['mean']:.3f}</td>"
            f'<td><div class="bar" data-tip="{tip}">'
            f'<i style="width:{min(x["mean"], 1) * 100:.1f}%"></i></div></td>'
            f"<td>{x['worst']:.3f}</td><td>{x['tiles']}</td><td>{change}</td></tr>"
        )
    out.append("</table>")
    if skipped:
        out.append('<p class="muted">Not compared: ')
        out.append("; ".join(f"{esc(r['id'])} ({esc(_why_not(r))})" for r in skipped))
        out.append("</p>")
    return "".join(out)


def _why_not(r: dict) -> str:
    rend = r.get("render", {})
    return rend.get("skipped") or rend.get("error") or f"open: {r.get('open')}"


def doc_section(r: dict, problems) -> str:
    found = problems(r)
    x = r.get("render", {})
    parts = [f'<h3 id="{esc(r["id"])}">{esc(r["id"])}</h3>']
    if r.get("title"):
        parts.append(f'<p class="sub">{esc(r["title"])}</p>')
    meta = [f"open: {esc(r.get('open'))}", f"save: {esc(r.get('save', '–'))}"]
    if "convert" in r:
        meta.append(f"convert: {esc(r['convert'])}")
    if r.get("fonts"):
        # faces not installed: Hancom and the HTML substitute them, which lowers the score
        names = [
            esc(f) + (" (not installed)" if h == "missing" else "") for f, h in r["fonts"].items()
        ]
        meta.append("fonts: " + ", ".join(names))
    parts.append(f'<p class="muted">{" · ".join(meta)}</p>')
    if found:
        parts.append(
            '<ul class="problems">' + "".join(f"<li>{esc(p)}</li>" for p in found) + "</ul>"
        )
    if "pages" in x:
        pages = []
        for p in x["pages"]:
            imgs = "".join(
                f'<a href="{esc(p[k])}"><img loading="lazy" src="{esc(p[k])}" alt="{k}"></a>'
                if k in p
                else '<div class="muted">(none)</div>'
                for k in ("hancom", "html", "diff")
            )
            score = f"{p['score']:.3f}" if "score" in p else "–"
            tiles = f", {p['tiles']} bad tiles" if "tiles" in p else ""
            pages.append(
                f'<div class="page"><div class="muted">page {p["page"]}: {score}{tiles}</div>'
                f'<div class="imgs">{imgs}</div>'
                '<div class="cap"><span>Hancom viewer</span><span>to_html</span>'
                "<span>red: only Hancom, blue: only HTML</span></div></div>"
            )
        parts.append(
            f"<details><summary>{len(x['pages'])} pages</summary>"
            f'<div class="pages">{"".join(pages)}</div></details>'
        )
    return "".join(parts)


def write(payload: dict, baseline: dict, out_dir: Path) -> Path:
    from run import problems

    rows = payload["rows"]
    s = payload["summary"]
    base_docs = baseline.get("docs", {})
    fonts = sorted({f for r in rows for f in r.get("fonts", {})})
    meta = (
        f"commit {esc(payload['commit'])} · pyhangeul {esc(payload['pyhangeul'])} · "
        f"{esc(payload['time'])} · baseline "
        f"{esc(baseline.get('commit', 'none'))} · fonts: {esc(', '.join(fonts) or '–')}"
    )
    docs = "".join(
        f'<div class="card" style="margin-top:12px">{doc_section(r, problems)}</div>' for r in rows
    )
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>pyhangeul benchmark</title><style>{CSS}</style></head><body>
<h1>pyhangeul benchmark</h1><p class="sub">{meta}</p>
{tiles(s, base_docs, rows)}
<h2>Feature coverage</h2>
<p class="sub">What the file holds (read with olefile/zip/lxml, not pyhangeul) against what
the document model and the HTML show. Hover a cell for the counts.</p>
<div class="card">{matrix(rows)}</div>
<h2>Render: to_html against the Hancom viewer</h2>
<p class="sub">Share of ink that differs, per page (0 = the same). Worst documents first.</p>
<div class="card scroll">{render_table(rows, base_docs)}</div>
<h2>Documents</h2>
{docs}
<div id="tip"></div><script>{TIP_JS}</script></body></html>"""
    out_dir.mkdir(parents=True, exist_ok=True)
    index = out_dir / "index.html"
    index.write_text(page, "utf-8")
    return index


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(HERE.parent))
    payload = json.loads((HERE / "out" / "results" / "latest.json").read_text("utf-8"))
    base = HERE / "baseline.json"
    baseline = json.loads(base.read_text("utf-8")) if base.exists() else {}
    print(write(payload, baseline, HERE / "out" / "report"))


if __name__ == "__main__":
    main()
