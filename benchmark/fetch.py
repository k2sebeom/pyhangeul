"""Download HWP/HWPX files published by the Korean government into benchmark/gov/.

The files are public documents but their licenses vary (KOGL types), so they stay out of
git: benchmark/gov/ is ignored. benchmark/gov/manifest.jsonl records where every file came from so
the set can be fetched again.

    uv run python benchmark/fetch.py korea-kr --years 2010-2026 --months 3,9 --pages 1

Sources:
  korea-kr  press releases of every ministry on www.korea.kr (정책브리핑); --ministry takes
            the site's repCode (A00038 국가데이터처, A00002 교육부, A00011 법제처, B00005 기상청,
            A00030 인사혁신처, ...) to aim at documents with rarer features
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "benchmark" / "gov"
MANIFEST = OUT / "manifest.jsonl"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) pyhangeul-corpus"
DELAY = 0.5
SUFFIXES = (".hwp", ".hwpx")


def get(url: str, data: dict | None = None) -> bytes:
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                payload = r.read()
            time.sleep(DELAY)
            return payload
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)
    raise AssertionError


def load_manifest() -> dict[str, dict]:
    if not MANIFEST.exists():
        return {}
    entries = (json.loads(line) for line in MANIFEST.read_text("utf-8").splitlines() if line)
    return {e["url"]: e for e in entries}


def safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    stem, dot, ext = name.rpartition(".")
    return (stem[:80] + dot + ext) if dot else name[:90]


def save(entry: dict, payload: bytes, known: dict[str, dict]) -> None:
    if not payload.startswith((b"\xd0\xcf\x11\xe0", b"PK\x03\x04")):
        print(f"  - skipped {entry['name']}: not HWP 5.0/HWPX ({payload[:16]!r})")
        return
    sha = hashlib.sha256(payload).hexdigest()
    if any(e["sha256"] == sha for e in known.values()):
        return
    folder = OUT / entry["source"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{sha[:10]}__{safe_name(entry['name'])}"
    path.write_bytes(payload)
    entry |= {"sha256": sha, "size": len(payload), "path": path.relative_to(OUT).as_posix()}
    known[entry["url"]] = entry
    with MANIFEST.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(f"  + {entry['path']} ({len(payload) // 1024} KB)")


# --- korea.kr -------------------------------------------------------------------------

KR = "https://www.korea.kr"
_ATTACH = re.compile(
    r'href="/common/download\.do\?fileId=(\d+)&amp;tblKey=(\w+)">\s*<img[^>]*>([^<]+?)\s*</a>'
)


def korea_kr(
    years: list[int], months: list[int], pages: int, per_release: int, ministry: str
) -> None:
    known = load_manifest()
    for year in years:
        for month in months:
            start = f"{year}-{month:02d}-01"
            end = f"{year}-{month:02d}-28"
            for page in range(1, pages + 1):
                q = {"pageIndex": page, "startDate": start, "endDate": end, "period": "direct"}
                if ministry:
                    q["repCode"] = ministry
                listing = get(f"{KR}/briefing/pressReleaseList.do?" + urllib.parse.urlencode(q))
                ids = sorted(set(re.findall(rb"pressReleaseView\.do\?newsId=(\d+)", listing)))
                print(f"{start} {ministry} page {page}: {len(ids)} releases")
                for news_id in ids:
                    view_url = f"{KR}/briefing/pressReleaseView.do?newsId={news_id.decode()}"
                    view = get(view_url).decode("utf-8", "replace")
                    title = re.search(r"<title>([^<]*)", view)
                    title = html.unescape(title.group(1)).split(" - 보도자료")[0] if title else ""
                    date = re.search(r"(20\d\d)\.(\d\d)\.(\d\d)", view)
                    taken = 0
                    for file_id, tbl, name in _ATTACH.findall(view):
                        name = html.unescape(name).strip()
                        if not name.lower().endswith(SUFFIXES) or taken >= per_release:
                            continue
                        url = f"{KR}/common/download.do?fileId={file_id}&tblKey={tbl}"
                        taken += 1
                        if url in known:
                            continue
                        entry = {
                            "source": "korea-kr",
                            "url": url,
                            "page": view_url,
                            "title": title,
                            "date": "-".join(date.groups()) if date else start,
                            "ministry": ministry,
                            "name": name,
                        }
                        try:
                            save(entry, get(url), known)
                        except Exception as exc:  # keep crawling past a broken link
                            print(f"  ! {url}: {exc}", file=sys.stderr)


def int_list(text: str) -> list[int]:
    out: list[int] = []
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        out.extend(range(int(lo), int(hi or lo) + 1))
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # before --help: Korean text, cp1252 console
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="source", required=True)
    k = sub.add_parser("korea-kr")
    k.add_argument("--years", type=int_list, default=int_list("2010-2026"))
    k.add_argument("--months", type=int_list, default=[3, 9])
    k.add_argument("--pages", type=int, default=1)
    k.add_argument("--per-release", type=int, default=2)
    k.add_argument("--ministry", default="", help="korea.kr repCode, e.g. A00038 (통계청)")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.source == "korea-kr":
        korea_kr(args.years, args.months, args.pages, args.per_release, args.ministry)


if __name__ == "__main__":
    main()
