"""Print the render test cases (tests/render/cases.py) with the Hancom viewer: the reference
PDFs the pixel test compares ``to_html`` with (#48).

    uv run --group render python scripts/render-fixtures.py [CASE ...] [--timeout S]

Windows with the Hancom viewer only, in an interactive desktop session (see
scripts/hancom_print.py). Each case is built in both formats, printed to
tests/render/expected/<case>.<fmt>.pdf, and the sha256 of the printed file is recorded in
tests/render/expected/manifest.json: when pyhangeul later writes a case differently the test
reports the reference as stale (run this again) instead of scoring it. Commit the PDFs and
the manifest. The pinned Nanum fonts (tests/render/fonts) must be installed for the viewer.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXPECTED = ROOT / "tests" / "render" / "expected"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("cases", nargs="*", help="case names (default: all)")
    ap.add_argument("--timeout", type=int, default=120, help="seconds per file")
    args = ap.parse_args()
    sys.path.insert(0, str(ROOT))
    import pypdfium2

    from tests.render.cases import CASES, FORMATS, build

    printer = _load("hancom_print")
    names = args.cases or list(CASES)
    EXPECTED.mkdir(parents=True, exist_ok=True)
    manifest_path = EXPECTED / "manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8")) if manifest_path.exists() else {}
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            for fmt in FORMATS:
                key = f"{name}.{fmt}"
                data = build(name, fmt)
                source = Path(tmp) / key
                source.write_bytes(data)
                target = EXPECTED / f"{key}.pdf"
                result = printer.print_pdf(source, target, args.timeout)
                if not result.startswith("ok"):
                    failed += 1
                    print(f"{result:8} {key}", flush=True)
                    continue
                pages = len(pypdfium2.PdfDocument(str(target)))
                manifest[key] = {"sha256": hashlib.sha256(data).hexdigest(), "pages": pages}
                print(f"{result:8} {key} ({pages} p.)", flush=True)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", "utf-8")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
