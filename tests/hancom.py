"""Hancom Office as the oracle: open pyhangeul's output in Hancom, save it again, compare.

Runs on Windows with Hancom Office installed (COM ``HWPFrame.HwpObject``, pywin32); tests
marked ``@needs_hancom`` skip everywhere else, so the suite still passes in CI. Set
``PYHANGEUL_HANCOM=0`` to skip them on a machine that has Hancom.

``Hancom.open`` returning True is a weak check: Hancom refuses broken XML or a cut-off file,
but opens a dangling reference (``charPrIDRef="999"``) without a word. So ``resave`` also
saves Hancom's reading in both formats, and ``assert_hancom_keeps`` compares pyhangeul's model
of the original with its model of what Hancom wrote back: what Hancom dropped or changed shows
up there.

``scripts/make-fixtures.py`` uses the same class to write the Hancom-made fixtures in
``tests/fixtures/hancom/``.
"""

from __future__ import annotations

import atexit
import functools
import importlib.util
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

import pyhangeul

PROGID = "HWPFrame.HwpObject"
FORMATS = {".hwp": "HWP", ".hwpx": "HWPX", ".pdf": "PDF"}


def installed() -> bool:
    """Hancom's COM server is registered and pywin32 is there (no Hancom started)."""
    if sys.platform != "win32" or os.environ.get("PYHANGEUL_HANCOM") == "0":
        return False
    if importlib.util.find_spec("win32com") is None:
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, PROGID + r"\CLSID"))
    except OSError:
        return False
    return True


def needs_hancom(test):
    """Mark a test that drives Hancom Office: ``hancom``, and skipped without it."""
    test = pytest.mark.skipif(not installed(), reason="Hancom Office not installed")(test)
    return pytest.mark.hancom(test)


class Hancom:
    """One hidden Hancom Office instance."""

    def __init__(self) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        last = None
        for _ in range(10):  # 0x80080005 while Hancom updates itself or a previous one exits
            try:
                self.app = win32com.client.Dispatch(PROGID)
                break
            except pythoncom.com_error as e:
                last = e
                time.sleep(3)
        else:
            raise RuntimeError(f"cannot start Hancom Office: {last}")
        self.app.XHwpWindows.Item(0).Visible = False
        self.app.SetMessageBoxMode(0x2FFF1)  # answer every dialog with its default button

    @property
    def version(self) -> str:
        return self.app.Version.replace(" ", "").replace(",", ".")

    # -- documents --------------------------------------------------------------------------

    # Hancom asks the user before automation touches a file outside the temp directory
    # ("한글을 이용하여 위 파일에 접근하려는 시도…", not answered by SetMessageBoxMode), so
    # files elsewhere go through a copy in a temp directory of our own.

    def _staging(self, suffix: str) -> Path:
        """A new file name in our temp directory (Hancom keeps the file it saved open)."""
        if not hasattr(self, "_stage"):
            self._stage = Path(tempfile.mkdtemp(prefix="pyhangeul-hancom-"))
            self._n = 0
            atexit.register(shutil.rmtree, self._stage, True)
        self._n += 1
        return self._stage / f"{self._n}{suffix}"

    @staticmethod
    def _in_temp(path: Path) -> bool:
        return path.is_relative_to(Path(tempfile.gettempdir()).resolve())

    def open(self, path: Path) -> bool:
        path = Path(path).resolve()
        if not self._in_temp(path):
            path = Path(shutil.copy(path, self._staging(path.suffix)))
        return bool(self.app.Open(str(path), FORMATS[path.suffix.lower()], ""))

    def save(self, path: Path) -> bool:
        path = Path(path).resolve()
        target = path if self._in_temp(path) else self._staging(path.suffix)
        if not self.app.SaveAs(str(target), FORMATS[path.suffix.lower()], ""):
            return False
        if target != path:
            shutil.copyfile(target, path)
        return True

    def new(self) -> None:
        """Close the current document without saving; start a blank one."""
        self.app.Clear(1)

    def text(self) -> str:
        return self.app.GetTextFile("TEXT", "")

    @property
    def pages(self) -> int:
        return self.app.PageCount

    # -- editing (fixture recipes) ----------------------------------------------------------

    def run(self, *actions: str) -> None:
        for a in actions:
            if not self.app.HAction.Run(a):  # app.Run returns None, success or not
                raise RuntimeError(f"Hancom action {a} failed")

    def execute(self, action: str, pset: str, **values) -> object:
        """Run ``action`` with parameter set ``pset`` (e.g. ``"TableCreate", "HTableCreation"``);
        ``values`` set its items. Returns the parameter set for items set afterwards."""
        p = getattr(self.app.HParameterSet, pset)
        self.app.HAction.GetDefault(action, p.HSet)
        for k, v in values.items():
            setattr(p, k, v)
        if not self.app.HAction.Execute(action, p.HSet):
            raise RuntimeError(f"Hancom action {action} failed")
        return p

    def type(self, text: str) -> None:
        """Type ``text``; ``\\n`` ends the paragraph."""
        for i, line in enumerate(text.split("\n")):
            if i:
                self.run("BreakPara")
            if line:
                self.execute("InsertText", "HInsertText", Text=line)

    def quit(self) -> None:
        try:
            self.app.Clear(1)
            self.app.Quit()
        except Exception:
            pass


@functools.cache
def hancom() -> Hancom:
    """The Hancom instance of this process (pytest-xdist: one per worker), quit at exit."""
    h = Hancom()
    atexit.register(h.quit)
    return h


# -- the oracle -----------------------------------------------------------------------------


@dataclass
class Resaved:
    """What Hancom made of a file."""

    text: str  # Hancom's own text extraction
    pages: int
    hwp: object  # pyhangeul's reading of Hancom's HWP save
    hwpx: object  # … and of its HWPX save
    hwp_path: Path
    hwpx_path: Path


def resave(path: Path, out_dir: Path) -> Resaved:
    """Open ``path`` in Hancom and save it in both formats into ``out_dir``."""
    path = Path(path)
    h = hancom()
    try:
        assert h.open(path), f"Hancom does not open {path.name}"
        text, pages = h.text(), h.pages
        out = {}
        for ext in (".hwp", ".hwpx"):
            out[ext] = Path(out_dir) / f"{path.stem}.hancom{ext}"
            assert h.save(out[ext]), f"Hancom does not save {path.name} as {ext}"
    finally:
        h.new()
    return Resaved(
        text,
        pages,
        pyhangeul.open(out[".hwp"]),
        pyhangeul.open(out[".hwpx"]),
        out[".hwp"],
        out[".hwpx"],
    )


def summary(doc) -> dict:
    """What a document holds, as pyhangeul reads it, in a form two documents compare by."""

    def runs(p):
        merged = []
        for r in p.runs:
            if not r.text:
                continue
            f = r.char_format
            if merged and merged[-1][1] == f:
                merged[-1] = (merged[-1][0] + r.text, f)
            else:
                merged.append((r.text, f))
        return merged

    def para(p):
        return {"text": p.text, "format": p.para_format, "runs": runs(p), "break": p.page_break}

    def placed(o):
        return o.placement

    def cell(c):
        return {
            "at": (c.row, c.col, c.row_span, c.col_span),
            "size": (c.width, c.height),
            "text": c.text,
            "margin": c.margin,
            "v_align": c.vertical_align,
            "header": c.header,
            "borders": c.borders,
            "fill": c.fill,
        }

    def table(t):
        return {
            "shape": (t.rows, t.cols),
            "width": t.width,
            "col_widths": t.col_widths,
            "cells": [cell(c) for c in sorted(t.cells, key=lambda c: (c.row, c.col))],
            "placement": placed(t),
            "repeat_header": t.repeat_header,
        }

    def picture(p):
        ext = (p.ext or "").lower()  # Hancom writes PNG where an HWPX said png
        return {"size": (p.width, p.height), "ext": ext, "data": len(p.data or b"")}

    def section(s):
        return {
            "page_size": s.page_size,
            "landscape": s.landscape,
            "margins": s.margins,
            "page_number": s.page_number,
            "start_page": s.start_page,
        }

    return {
        "text": doc.text,
        "paragraphs": [para(p) for p in doc.iter_paragraphs()],
        "tables": [table(t) for t in doc.iter_tables()],
        "pictures": [picture(p) for p in doc.iter_pictures()],
        "sections": [section(s) for s in doc.sections],
        "headers": [(h.page, h.text) for h in doc.headers],
        "footers": [(f.page, f.text) for f in doc.footers],
    }


def assert_hancom_keeps(path: Path, out_dir: Path, *, ignore: tuple[str, ...] = ()) -> Resaved:
    """Hancom opens ``path`` and, saved again in either format, it still holds what pyhangeul
    wrote: same text (Hancom's own extraction too) and the same ``summary``, but for the keys
    in ``ignore``."""
    ours = pyhangeul.open(path)
    got = resave(path, out_dir)
    want = summary(ours)
    assert _norm(got.text) == _norm(ours.text), "Hancom reads other text"
    for name, doc in (("HWP", got.hwp), ("HWPX", got.hwpx)):
        have = summary(doc)
        for key in want:
            if key not in ignore:
                assert have[key] == want[key], f"Hancom's {name} save changes {key}"
    return got


def _norm(text: str) -> str:
    """Text without line-break differences (GetTextFile ends paragraphs with CR LF)."""
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())
