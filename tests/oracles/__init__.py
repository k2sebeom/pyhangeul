"""Independent implementations used as tier-1 oracles (built by scripts/build-oracles.sh)."""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLASSES = ROOT / ".oracles" / "classes"


def java_available() -> bool:
    return (CLASSES / "Oracle.class").exists() and shutil.which("java") is not None


def java_read(paths: list[Path]) -> dict[str, tuple[bool, str]]:
    """Read files with hwplib / hwpxlib. Returns {path: (ok, text or error)}."""
    out: dict[str, tuple[bool, str]] = {}
    for i in range(0, len(paths), 200):
        chunk = [str(p) for p in paths[i : i + 200]]
        res = subprocess.run(
            ["java", "-Xss8m", "-cp", str(CLASSES), "Oracle", *chunk],
            capture_output=True,
            text=True,
            timeout=900,
        )
        for line in res.stdout.splitlines():
            status, path, payload = [*line.split("\t", 2), ""][:3]
            if status == "OK":
                out[path] = (True, base64.b64decode(payload).decode("utf-8", "replace"))
            elif status == "FAIL":
                out[path] = (False, payload)
    return out


def chars(s: str) -> Counter:
    return Counter(re.findall(r"[가-힣A-Za-z0-9]", s))


def coverage(ours: str, theirs: str) -> float:
    """Share of our letters/digits that the other implementation also extracted."""
    want = chars(ours)
    total = sum(want.values())
    return 1.0 if total == 0 else sum((want & chars(theirs)).values()) / total
