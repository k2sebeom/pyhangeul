"""Build the bundled blank templates from a blank document Hancom saved in both formats.

The bundled templates come from hwp2hwpx's test/빈파일/from.{hwp,hwpx} (Hancom 2014,
Apache-2.0, see NOTICE), no longer in the repository. tests/fixtures/hancom/blank is Hancom
2024's blank document; switching to it changes every new document (A4 is 84186 high there,
not 84188 …), so it waits for its own change (#73). Personal data is removed:
  * HWP  — \\x05HwpSummaryInformation (author, dates) and DocOptions/_LinkDoc (a user path);
           hwplib's writer omits both as well.
  * HWPX — creator / lastsaveby / dates in Contents/content.hpf.

Run:  uv run python scripts/make_templates.py
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "tests" / "fixtures" / "hancom"
OUT = ROOT / "src" / "pyhangeul" / "templates"


def build_hwp() -> bytes:
    from pyhangeul.hwp5.file import Hwp5File

    f = Hwp5File.open(SRC / "blank.hwp")
    for name in ("\x05HwpSummaryInformation", "DocOptions/_LinkDoc"):
        if f.exists(name):
            f.delete_stream(name)
    return f.to_bytes()


def build_hwpx() -> bytes:
    from pyhangeul.hwpx.package import HwpxPackage

    pkg = HwpxPackage.open(SRC / "blank.hwpx")
    hpf = pkg.read("Contents/content.hpf").decode("utf-8")
    for meta in ("creator", "lastsaveby", "CreatedDate", "ModifiedDate", "date"):
        hpf = re.sub(rf'(<opf:meta name="{meta}" content="text")>[^<]*</opf:meta>', r"\1/>", hpf)
    pkg.set_part("Contents/content.hpf", hpf.encode("utf-8"))
    return pkg.to_bytes()


def main() -> int:
    """Rebuild the templates from SRC (Hancom 2024's blank: see the docstring)."""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "blank.hwp").write_bytes(build_hwp())
    (OUT / "blank.hwpx").write_bytes(build_hwpx())
    print(f"wrote {OUT / 'blank.hwp'} and {OUT / 'blank.hwpx'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
