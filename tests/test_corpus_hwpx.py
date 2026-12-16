"""Run the HWPX reader over every Hancom-written fixture."""

import contextlib
import re
from collections import Counter

import pytest

import pyhangeul
from pyhangeul.errors import PyHangeulError, UnsupportedFileError
from pyhangeul.hwpx.package import HwpxPackage

from .corpus import hwpx_files, params

pytestmark = pytest.mark.corpus


def _chars(s):
    return Counter(re.findall(r"[가-힣A-Za-z0-9]", s))


@pytest.mark.parametrize("path", params(hwpx_files()))
def test_text_covers_preview(path):
    try:
        pkg = HwpxPackage.open(path)
    except UnsupportedFileError:
        if "password" in str(path):
            pytest.skip("unsupported by design")
        raise
    assert pkg.section_names
    text = pyhangeul.extract_text(path)
    preview = pkg.preview_text
    if not preview or not _chars(preview):
        pytest.skip("no preview text")
    want = _chars(preview)
    covered = sum((want & _chars(text)).values()) / sum(want.values())
    assert covered >= 0.99


def _broken(data: bytes, how: str) -> bytes:
    """A Hancom-written HWPX damaged in one way."""
    import io
    import random
    import zipfile

    if how.startswith("cut"):
        return data[: len(data) * int(how[3:]) // 100]
    if how == "flip":
        rng = random.Random(len(data))
        b = bytearray(data)
        for _ in range(64):
            b[rng.randrange(len(b))] ^= 0xFF
        return bytes(b)
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info)
            if how == "no-section" and info.filename == "Contents/section0.xml":
                continue
            if how == "bad-xml" and info.filename == "Contents/section0.xml":
                part = part[: len(part) // 2]
            if how == "bad-header" and info.filename == "Contents/header.xml":
                part = part.replace(b"<hh:", b"<hh:x", 5)
            z.writestr(info.filename, part)
    return out.getvalue()


BREAKS = ["cut10", "cut50", "cut90", "flip", "no-section", "bad-xml", "bad-header"]


@pytest.mark.parametrize("how", BREAKS)
@pytest.mark.parametrize("path", params(hwpx_files()[::5]))
def test_broken_inputs_fail_cleanly(path, how, tmp_path):
    """Damaged files must either read or raise a pyhangeul error — never crash."""
    bad = tmp_path / f"bad{path.suffix}"
    bad.write_bytes(_broken(path.read_bytes(), how))
    with contextlib.suppress(PyHangeulError):
        pyhangeul.extract_text(bad)
