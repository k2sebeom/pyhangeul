"""Print the Hancom viewer references of the benchmark set (benchmark/set.toml, #79).

    uv run python -I benchmark/set.py pdf [ID ...] [--force]

The documents in ``benchmark/set/`` were cleaned once with ``clean.py`` (personal data and
images out) and are committed as they are: there is nothing to build. ``pdf`` prints every
file with the Hancom viewer to ``benchmark/set/pdf/<id>.pdf`` (Windows, interactive desktop
session: ``scripts/hancom_print.py``). For each it records in ``benchmark/set/manifest.json``
the sha256 of the file printed, the viewer version and the font files the document's faces
resolved to: a reference made from other bytes or other fonts is stale (``run.py`` says so
instead of scoring it).
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))  # hancom_print

SET = HERE / "set"
PDF = SET / "pdf"
MANIFEST = SET / "manifest.json"


def entries(ids: list[str] | None = None) -> list[dict]:
    docs = tomllib.loads((HERE / "set.toml").read_text("utf-8"))["doc"]
    if ids:
        unknown = set(ids) - {d["id"] for d in docs}
        if unknown:
            sys.exit(f"not in set.toml: {', '.join(sorted(unknown))}")
        docs = [d for d in docs if d["id"] in ids]
    return docs


def manifest() -> dict:
    return json.loads(MANIFEST.read_text("utf-8")) if MANIFEST.exists() else {}


def save_manifest(data: dict) -> None:
    text = json.dumps(dict(sorted(data.items())), ensure_ascii=False, indent=1)
    MANIFEST.write_text(text + "\n", "utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def font_use(doc, fonts) -> tuple[dict[str, int], float]:
    """Characters per face (every script slot) and the share drawn in faces not installed."""
    from pyhangeul.fonts import script_slot

    use: collections.Counter = collections.Counter()
    for p in doc.iter_paragraphs():
        for run in p.runs:
            faces = run.char_format.fonts
            for ch in run.text:
                if ch.isspace():
                    continue
                face = getattr(faces, script_slot(ch), None) or run.char_format.font
                use[face or "?"] += 1
    total = sum(use.values()) or 1
    missing = sum(n for face, n in use.items() if not fonts.find(face))
    return dict(use.most_common()), missing / total


def fonts_of(data: bytes) -> dict[str, str]:
    """Face name -> sha256 of the font file it resolves to here, for every face the text uses."""
    import pyhangeul
    from pyhangeul.fonts import FontSet

    fonts = FontSet()
    use, _ = font_use(pyhangeul.open(data), fonts)
    out = {}
    for face in sorted(use):
        found = fonts.find(face)
        out[face] = sha256(found.data)[:16] if found else "missing"
    return out


def viewer_version() -> str:
    from hancom_print import VIEWER

    ps = f"(Get-Item '{VIEWER}').VersionInfo.FileVersion"
    got = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True)
    return got.stdout.decode(errors="replace").strip()


def pdf(ids: list[str] | None, force: bool, timeout: int) -> None:
    from hancom_print import print_pdf

    data = manifest()
    version = viewer_version()
    PDF.mkdir(parents=True, exist_ok=True)
    for d in entries(ids):
        path = SET / d["id"]
        raw = path.read_bytes()
        entry = data.setdefault(d["id"], {"sha256": sha256(raw)})
        fonts = fonts_of(raw)
        ref = entry.get("pdf", {})
        fresh = ref.get("sha256") == sha256(raw) and ref.get("fonts") == fonts
        target = PDF / f"{d['id']}.pdf"
        if fresh and target.exists() and not force:
            continue
        status = print_pdf(path, target, timeout)
        print(f"{status:8} {d['id']}")
        if status.startswith("ok"):
            entry["pdf"] = {
                "sha256": sha256(raw),
                "viewer": version,
                "fonts": fonts,
                "status": status,
            }
        save_manifest(data)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pdf")
    p.add_argument("ids", nargs="*")
    p.add_argument("--force", action="store_true")
    p.add_argument("--timeout", type=int, default=180, help="seconds per file")
    args = ap.parse_args()
    pdf(args.ids, args.force, args.timeout)


if __name__ == "__main__":
    main()
