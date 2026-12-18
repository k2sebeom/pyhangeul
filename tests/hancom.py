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
import contextlib
import dataclasses
import functools
import importlib.util
import os
import shutil
import sys
import tempfile
import threading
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
        import win32com.client.dynamic

        pythoncom.CoInitialize()
        last = None
        for _ in range(10):  # 0x80080005 while Hancom updates itself or a previous one exits
            try:
                # late-bound: no makepy cache for parallel workers to race on
                self.app = win32com.client.dynamic.Dispatch(PROGID)
                break
            except pythoncom.com_error as e:
                last = e
                time.sleep(3)
        else:
            raise RuntimeError(f"cannot start Hancom Office: {last}")
        window = self.app.XHwpWindows.Item(0)
        window.Visible = False
        self.app.SetMessageBoxMode(0x2FFF1)  # answer every message box with its default button
        self.dialogs: list[str] = []
        self._watch = _DialogWatch(window.WindowHandle, self.dialogs)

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
    def _in_temp(path: Path) -> Path | None:
        """``path`` spelled under TEMP as TEMP spells itself, or None outside TEMP.

        Hancom trusts the temp directory only in that spelling: with TEMP in 8.3 form
        (``C:\\Users\\ADMINI~1\\...``), the long form of the same file gets the prompt.
        """
        temp = Path(tempfile.gettempdir())
        resolved = path.resolve()
        if not resolved.is_relative_to(temp.resolve()):
            return None
        return temp / resolved.relative_to(temp.resolve())

    def open(self, path: Path) -> bool:
        path = Path(path)
        name = path.name
        path = self._in_temp(path) or Path(shutil.copy(path, self._staging(path.suffix)))
        with self._no_dialog(f"opening {name}"):
            return bool(self.app.Open(str(path), FORMATS[path.suffix.lower()], ""))

    def save(self, path: Path) -> bool:
        path = Path(path).resolve()
        target = self._in_temp(path)
        if target is not None:
            path = target
        else:
            target = self._staging(path.suffix)
        with self._no_dialog(f"saving {path.name}"):
            if not self.app.SaveAs(str(target), FORMATS[path.suffix.lower()], ""):
                return False
        if target != path:
            shutil.copyfile(target, path)
        return True

    def layout(self, timeout: float = 30.0) -> None:
        """Wait until Hancom has laid the whole document out. The hidden Hancom lays text out
        lazily, in the background, and a save holds what is done: an HWP saved too early
        lacks line segments (PARA_LINE_SEG) and keeps the heights the document came with.
        Throwaway HWP saves show when every body paragraph has its lines."""
        from pyhangeul.hwp5.file import Hwp5File
        from pyhangeul.hwp5.tags import Tag

        end = time.monotonic() + timeout
        while True:
            self.app.PageCount  # noqa: B018 - asks Hancom to paginate
            probe = self._staging(".hwp")
            if not self.save(probe):
                raise RuntimeError("Hancom did not save")
            f = Hwp5File(probe.read_bytes())
            body = [r for roots in f.sections() for r in roots if r.tag == Tag.PARA_HEADER]
            if all(r.child(Tag.PARA_LINE_SEG) is not None for r in body):
                return
            if time.monotonic() > end:
                raise RuntimeError("Hancom did not lay the document out in time")
            time.sleep(0.3)

    def new(self) -> None:
        """Close the current document without saving; start a blank one."""
        self.app.Clear(1)

    def text(self) -> str:
        # "TEXT" is ANSI and writes other characters as &#8722;; an empty document gives None
        return self.app.GetTextFile("UNICODE", "") or ""

    @property
    def pages(self) -> int:
        return self.app.PageCount

    # -- editing (fixture recipes) ----------------------------------------------------------

    def run(self, *actions: str, dialog: bool = False) -> None:
        """Run the actions. ``dialog``: an action that opens a window of its own (InsertChart
        opens the chart data grid), which is closed when it shows."""
        for a in actions:
            with self._no_dialog(a, allowed=dialog):
                ok = self.app.HAction.Run(a)  # app.Run returns None, success or not
            if not ok:
                raise RuntimeError(f"Hancom action {a} failed")

    def execute(self, action: str, pset: str, **values) -> object:
        """Run ``action`` with parameter set ``pset`` (e.g. ``"TableCreate", "HTableCreation"``);
        ``values`` set its items, ``Sub__Item`` an item of a sub-set (``PageDef__Landscape``).
        Returns the parameter set."""
        p = getattr(self.app.HParameterSet, pset)
        self.app.HAction.GetDefault(action, p.HSet)
        for k, v in values.items():
            *subs, item = k.split("__")
            owner = p
            for sub in subs:
                owner = getattr(owner, sub)
            if subs:
                setattr(owner, item, v)  # SetItem on a sub-set's HSet is ignored
            else:
                p.HSet.SetItem(item, v)  # also items the type library does not list
        with self._no_dialog(action):
            ok = self.app.HAction.Execute(action, p.HSet)
        if not ok:
            raise RuntimeError(f"Hancom action {action} failed")
        return p

    def type(self, text: str) -> None:
        """Type ``text``; ``\\n`` ends the paragraph."""
        for i, line in enumerate(text.split("\n")):
            if i:
                self.run("BreakPara")
            if line:
                self.execute("InsertText", "HInsertText", Text=line)

    @contextlib.contextmanager
    def _no_dialog(self, what: str, *, allowed: bool = False):
        """Fail when Hancom showed a dialog meanwhile (``_DialogWatch`` closed it)."""
        self.dialogs.clear()
        yield
        if self.dialogs and not allowed:
            raise RuntimeError(f"Hancom showed a dialog while {what}: " + " | ".join(self.dialogs))

    def quit(self) -> None:
        self._watch.stop()
        try:
            self.app.Clear(1)
            self.app.Quit()
        except Exception:
            pass


class _DialogWatch(threading.Thread):
    """Close any dialog the hidden Hancom shows, and note its text.

    A dialog waits for a click forever and blocks the COM call that raised it. Message boxes
    are answered by ``SetMessageBoxMode``; this catches the rest: the security prompt before
    automation touches a file outside the temp directory, "문서 보안 설정이 [높음]…" for a
    document with hidden comments, … Hancom's own window stays hidden, so any visible
    top-level window of its process is a dialog. Most are WPF windows without child controls:
    UI Automation reads their text, and WM_CLOSE (its X button) dismisses them: the file is
    not opened, access is denied. (Invoking their buttons through UI Automation does
    nothing.)"""

    def __init__(self, hwnd: int, seen: list[str]) -> None:
        import win32process

        super().__init__(daemon=True)
        self.pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        self.seen = seen
        self.done = threading.Event()
        self.start()

    def stop(self) -> None:
        self.done.set()

    def run(self) -> None:
        # UI Automation finds nothing from an STA thread without a message loop: this thread
        # joins the MTA. comtypes initializes COM in the thread that first imports it, with
        # sys.coinit_flags; later threads initialize themselves.
        sys.coinit_flags = 0  # COINIT_MULTITHREADED
        try:
            import comtypes
            import comtypes.client
        finally:
            del sys.coinit_flags
        with contextlib.suppress(OSError):  # this thread imported comtypes: already done
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as uia

        self.uia = uia
        self.auto = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        while not self.done.wait(0.5):
            with contextlib.suppress(Exception):  # the window went away meanwhile
                self._close_dialogs()

    def _close_dialogs(self) -> None:
        import win32con
        import win32gui
        import win32process

        def found(hwnd, out):
            if (
                win32gui.IsWindowVisible(hwnd)
                and win32process.GetWindowThreadProcessId(hwnd)[1] == self.pid
            ):
                out.append(hwnd)

        dialogs: list[int] = []
        win32gui.EnumWindows(found, dialogs)
        uia = self.uia
        for hwnd in dialogs:
            el = self.auto.ElementFromHandle(hwnd)
            items = el.FindAll(uia.TreeScope_Descendants, self.auto.CreateTrueCondition())
            texts = []
            for i in range(items.Length):
                item = items.GetElement(i)
                name = " ".join((item.CurrentName or "").split())
                if (
                    name
                    and name not in texts
                    and item.CurrentControlType != uia.UIA_ButtonControlTypeId
                ):
                    texts.append(name)
            self.seen.append(" ".join(texts) or win32gui.GetWindowText(hwnd))
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)  # the X: cancel, deny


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
        h.layout()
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


@functools.cache
def _font_set():
    from pyhangeul.fonts import FontSet

    return FontSet()


@functools.cache
def _face_name(name: str | None) -> str | None:
    """One name for every family name of an installed font, ``name`` itself for the rest.

    Hancom saves a face it uses under the installed font's family name in the Windows
    display language: under en-US, 함초롬돋움 comes back as HCR Dotum, 맑은 고딕 as Malgun
    Gothic, 돋움 as Dotum (a face no run uses keeps its name, with the English one as
    ``hh:substFont``). Both names are in the same font file's name table, so it is one font;
    a face that is not installed is compared as written (#93)."""
    face = _font_set().find(name) if name else None
    return min(face.families) if face is not None and face.families else name


def _char_format(f):
    """``f`` with face names as ``_face_name`` spells them."""
    fonts = {k.name: _face_name(getattr(f.fonts, k.name)) for k in dataclasses.fields(f.fonts)}
    return dataclasses.replace(
        f, font=_face_name(f.font), fonts=dataclasses.replace(f.fonts, **fonts)
    )


def summary(doc) -> dict:
    """What a document holds, as pyhangeul reads it, in a form two documents compare by."""

    def runs(p):
        merged = []
        for r in p.runs:
            if not r.text:
                continue
            f = _char_format(r.char_format)
            if merged and merged[-1][1] == f:
                merged[-1] = (merged[-1][0] + r.text, f)
            else:
                merged.append((r.text, f))
        return merged

    def para(p):
        style = p.style
        return {
            "text": p.text,
            "format": p.para_format,
            "runs": runs(p),
            "break": p.page_break,
            "style": style.name if style else None,
            "marker": p.list_marker,
            "notes": [(n.kind, n.text) for n in p.notes],
        }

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
            "paragraphs": [
                (q.para_format, q.style.name if q.style else None) for q in c.paragraphs
            ],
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
        return {
            "size": (p.width, p.height),
            "ext": ext,
            "data": len(p.data or b""),
            "placement": placed(p),
        }

    def shape(s):
        return {
            "kind": s.kind,
            "size": (s.width, s.height),
            "line": s.line,
            "fill": s.fill,
            "text": s.text,
            "members": len(s.children),
            "placement": s.placement,
        }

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
        "shapes": [shape(s) for s in doc.iter_shapes()],
        "headers": [(h.page, h.text) for h in doc.headers],
        "footers": [(f.page, f.text) for f in doc.footers],
        "fields": [(f.name, f.guide, f.value) for f in doc.fields],
        "links": [(f.paragraph.text, f.text, f.command) for f in doc.hyperlinks],
    }


def assert_hancom_keeps(path: Path, out_dir: Path, *, ignore: tuple[str, ...] = ()) -> Resaved:
    """Hancom opens ``path`` and, saved again in either format, it still holds what pyhangeul
    wrote: its text (Hancom's own extraction has every line of it) and the same ``summary``,
    but for the keys in ``ignore`` (``"text"`` for the text check)."""
    ours = pyhangeul.open(path)
    got = resave(path, out_dir)
    want = summary(ours)
    # Hancom's text adds list heads (1. ) and leaves out headers and footers (``summary``
    # compares those): the rest of ours must be in it
    theirs = _norm(got.text)
    margins = {x for h in (*ours.headers, *ours.footers) for x in _norm(h.text).splitlines()}
    missing = [x for x in _norm(ours.text).splitlines() if x not in theirs and x not in margins]
    assert "text" in ignore or not missing, f"Hancom's text lacks {missing[:5]}"
    for name, doc in (("HWP", got.hwp), ("HWPX", got.hwpx)):
        have = summary(doc)
        for key in want:
            if key not in ignore:
                assert have[key] == want[key], f"Hancom's {name} save changes {key}"
    return got


def _norm(text: str) -> str:
    """Text without line-break differences (GetTextFile ends paragraphs with CR LF)."""
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())
