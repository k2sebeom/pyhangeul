"""Independent implementations used as tier-1 oracles (built by scripts/build-oracles.sh)."""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
CLASSES = ROOT / ".oracles" / "classes"


def java_available() -> bool:
    return (CLASSES / "Oracle.class").exists() and shutil.which("java") is not None


def java_read(paths: list[Path]) -> dict[str, tuple[bool, str]]:
    """Read files with hwplib / hwpxlib. Returns {path: (ok, text or error)}."""
    return {k: (ok, text) for k, (ok, text, _) in java_read_full(paths).items()}


Picture = tuple[str, int, int, int]  # bin ref, width, height, embedded bytes (-1: none)
HeaderFooter = tuple[str, str, str]  # "header" | "footer", "BOTH" | "EVEN" | "ODD", text


class Result(NamedTuple):
    ok: bool
    text: str  # extracted text, or the error message
    pictures: list[Picture]
    headers_footers: list[HeaderFooter]


def java_read_full(paths: list[Path]) -> dict[str, tuple[bool, str, list[Picture]]]:
    """Like java_read, plus the pictures each library found: (bin ref, width, height, bytes)."""
    return {k: (r.ok, r.text, r.pictures) for k, r in java_read_results(paths).items()}


def java_read_results(paths: list[Path]) -> dict[str, Result]:
    """Everything the oracle reports per file (text, pictures, top-level headers/footers)."""
    out: dict[str, Result] = {}
    for i in range(0, len(paths), 200):
        chunk = [str(p) for p in paths[i : i + 200]]
        res = subprocess.run(
            ["java", "-Xss8m", "-cp", str(CLASSES), "Oracle", *chunk],
            capture_output=True,
            text=True,
            timeout=900,
        )
        for line in res.stdout.splitlines():
            status, path, payload, pics, hfs = [*line.split("\t", 4), "", "", ""][:5]
            if status == "OK":
                found = []
                for item in filter(None, pics.split(";")):
                    ref, w, h, n = item.rsplit(":", 3)
                    found.append((ref, int(w), int(h), int(n)))
                heads = []
                for item in filter(None, hfs.split(";")):
                    kind, page, text = item.split(":", 2)
                    heads.append(
                        (
                            "footer" if kind == "F" else "header",
                            page,
                            base64.b64decode(text).decode("utf-8", "replace"),
                        )
                    )
                text = base64.b64decode(payload).decode("utf-8", "replace")
                out[path] = Result(True, text, found, heads)
            elif status == "FAIL":
                out[path] = Result(False, payload, [], [])
    return out


def chars(s: str) -> Counter:
    return Counter(re.findall(r"[가-힣A-Za-z0-9]", s))


def coverage(ours: str, theirs: str) -> float:
    """Share of our letters/digits that the other implementation also extracted."""
    want = chars(ours)
    total = sum(want.values())
    return 1.0 if total == 0 else sum((want & chars(theirs)).values()) / total
