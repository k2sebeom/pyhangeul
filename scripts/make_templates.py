"""Build the bundled blank templates from the Hancom-saved blank pair in hwp2hwpx.

Source: references/hwp2hwpx/test/빈파일/from.{hwp,hwpx} (Apache-2.0, see NOTICE).
Personal data is removed:
  * HWP  — \\x05HwpSummaryInformation (author, dates) and DocOptions/_LinkDoc (a user path);
           hwplib's writer omits both as well.
  * HWPX — creator / lastsaveby / dates in Contents/content.hpf.

Run:  uv run python scripts/make_templates.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "references" / "hwp2hwpx" / "test" / "빈파일"
OUT = ROOT / "src" / "pyhangeul" / "templates"


def build_hwp() -> bytes:
    from pyhangeul.hwp5.file import Hwp5File

    f = Hwp5File.open(SRC / "from.hwp")
    for name in ("\x05HwpSummaryInformation", "DocOptions/_LinkDoc"):
        if f.exists(name):
            f.delete_stream(name)
    return f.to_bytes()


def build_hwpx() -> bytes:
    from pyhangeul.hwpx.package import HwpxPackage

    pkg = HwpxPackage.open(SRC / "from.hwpx")
    hpf = pkg.read("Contents/content.hpf").decode("utf-8")
    for meta in ("creator", "lastsaveby", "CreatedDate", "ModifiedDate", "date"):
        hpf = re.sub(rf'(<opf:meta name="{meta}" content="text")>[^<]*</opf:meta>', r"\1/>", hpf)
    pkg.set_part("Contents/content.hpf", hpf.encode("utf-8"))
    return pkg.to_bytes()


def main() -> int:
    if not SRC.is_dir():
        print("fetch submodules first: git submodule update --init --depth 1", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "blank.hwp").write_bytes(build_hwp())
    (OUT / "blank.hwpx").write_bytes(build_hwpx())
    print(f"wrote {OUT / 'blank.hwp'} and {OUT / 'blank.hwpx'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
