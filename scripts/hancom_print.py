"""Print HWP/HWPX files to PDF with the Hancom Office Viewer (Windows only).

    uv run python scripts/hancom_print.py FILE... --out DIR     # DIR/<file name>.pdf

The viewer has no export switch, but `HwpViewer.exe /p FILE` prints FILE to the default printer
and exits. Setup (once per machine/account):

    Add-PrinterPort -Name C:\\pdfout\\out.pdf
    Add-Printer -Name HncPDF -DriverName "Microsoft Print to PDF" -PortName C:\\pdfout\\out.pdf
    Set-PrintConfiguration -PrinterName HncPDF -PaperSize A4
    (then make HncPDF the default printer of the account that runs this)

It must run in an interactive desktop session (RDP is fine). In session 0 (services, SSM) the
viewer starts without a desktop and never prints.

The viewer's /p honors the print method saved in the document (PrintMethod: 4 = two pages per
sheet, 1/3/6 = scale to the printer's paper; about a third of government files set one), so a
document with one is printed from a temporary copy whose only change is PrintMethod = 0:
settings.xml in HWPX, the PrintInfo item of DocInfo's DOC_DATA record in HWP 5.0.

Dialogs that cannot change the printout (KNOWN_DIALOGS, e.g. "hidden comments are not loaded
at this security level") are answered automatically and noted in the result. When the viewer
does not exit in time for any other reason (e.g. "파일이 손상되었습니다"), it is killed and a
screenshot of the desktop is saved next to the would-be PDF as *.timeout.png.
"""

from __future__ import annotations

import argparse
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from pathlib import Path

import olefile

VIEWER = Path(r"C:\Program Files (x86)\Hnc\Office 2024 Viewer\HOffice130\Bin\HwpViewer.exe")
PRINTER_FILE = Path(r"C:\pdfout\out.pdf")
SPOOL_WAIT = 300  # seconds the spooler may take to finish a job after the viewer exits

_HWPX_METHOD = re.compile(rb'(name="PrintMethod" type="short">)(\d+)(<)')
_HWP5_METHOD = b"\x06\x40\x06\x00"  # PrintInfo item 0x4006, type 6 (UINT): PrintMethod
DOC_DATA = 0x1B
CFB_MAGIC = b"\xd0\xcf\x11\xe0"

_SCREENSHOT = """
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
$b = [System.Windows.Forms.SystemInformation]::VirtualScreen
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
[System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size)
$bmp.Save($args[0])
"""


def _hwp5_doc_data(info: bytes) -> tuple[int, int] | None:
    """Offset and size of the DOC_DATA record payload in a decompressed DocInfo stream."""
    pos = 0
    while pos + 4 <= len(info):
        (head,) = struct.unpack_from("<I", info, pos)
        pos += 4
        tag, size = head & 0x3FF, head >> 20
        if size == 0xFFF:
            (size,) = struct.unpack_from("<I", info, pos)
            pos += 4
        if tag == DOC_DATA:
            return pos, size
        pos += size
    return None


def print_method(path: Path) -> int:
    """The PrintMethod saved in a document (0 when absent)."""
    if path.read_bytes()[:4] == CFB_MAGIC:
        with olefile.OleFileIO(str(path)) as ole:
            compressed = ole.openstream("FileHeader").read()[36] & 1
            info = ole.openstream("DocInfo").read()
        info = zlib.decompress(info, -15) if compressed else info
        found = _hwp5_doc_data(info)
        if found is None:
            return 0
        rec = info[found[0] : found[0] + found[1]]
        i = rec.find(_HWP5_METHOD)
        return struct.unpack_from("<I", rec, i + 4)[0] if i >= 0 else 0
    with zipfile.ZipFile(path) as z:
        if "settings.xml" not in z.namelist():
            return 0
        m = _HWPX_METHOD.search(z.read("settings.xml"))
    return int(m[2]) if m else 0


def _one_page_per_sheet(source: Path, copy: Path) -> None:
    """Write `copy` = `source` with PrintMethod 0 and nothing else changed."""
    if source.read_bytes()[:4] == CFB_MAGIC:
        shutil.copyfile(source, copy)
        with olefile.OleFileIO(str(copy), write_mode=True) as ole:
            compressed = ole.openstream("FileHeader").read()[36] & 1
            raw = ole.openstream("DocInfo").read()
            info = bytearray(zlib.decompress(raw, -15) if compressed else raw)
            start, size = _hwp5_doc_data(info)
            i = info.find(_HWP5_METHOD, start, start + size)
            struct.pack_into("<I", info, i + 4, 0)
            if not compressed:
                ole.write_stream("DocInfo", bytes(info))
                return
            # olefile can only rewrite a stream at its old size; a raw deflate stream ends at
            # its final block, so pad the (as small or smaller) recompressed data with zeros.
            for level in (9, 6, 1):
                c = zlib.compressobj(level, zlib.DEFLATED, -15)
                packed = c.compress(bytes(info)) + c.flush()
                if len(packed) <= len(raw):
                    ole.write_stream("DocInfo", packed.ljust(len(raw), b"\0"))
                    return
            raise ValueError("recompressed DocInfo is larger than the original")
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(copy, "w") as dst:
        for item in src.infolist():
            data = src.read(item)
            if item.filename == "settings.xml":
                data = _HWPX_METHOD.sub(rb"\g<1>0\3", data)
            dst.writestr(item, data, compress_type=item.compress_type)


def print_pdf(source: Path, target: Path, timeout: int = 180) -> str:
    """Print `source` to `target`; returns "ok…" or the reason it failed."""
    # the viewer runs in its own directory: a relative path makes it say "file not found"
    source, target = Path(source).resolve(), Path(target).resolve()
    if not VIEWER.exists():
        raise FileNotFoundError(f"Hancom viewer not found at {VIEWER}")
    method = print_method(source)
    if method == 0:
        return _print(source, target, timeout)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / f"print{source.suffix}"
        _one_page_per_sheet(source, copy)
        if print_method(copy) != 0:
            return f"could not reset PrintMethod {method}"
        result = _print(copy, target, timeout)
    return f"{result} (PrintMethod {method} -> 0)"


# Dialogs that do not change what is printed, matched by a phrase of their message, with the
# button to press. Anything else is left alone and ends in a timeout with a screenshot.
KNOWN_DIALOGS = {
    # "문서 보안 설정이 [높음]으로 되어 있어 [숨은 설명]을 불러오지 않습니다. ... 열까요?"
    # Hidden comments never print, and the document is not saved.
    "[숨은 설명]을 불러오지 않습니다": ("열기", "hidden comments not loaded"),
}


# The viewer's dialogs are WPF windows (no child HWNDs), so they are read through UI Automation.
_ANSWER = """
param($procId)
$phrase = '{phrase}'
$button = '{button}'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$A = [System.Windows.Automation.AutomationElement]
$T = [System.Windows.Automation.TreeScope]
$byPid = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, [int]$procId)
foreach ($w in $A::RootElement.FindAll($T::Children, $byPid)) {
  $all = $w.FindAll($T::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
  if (-not ($all | Where-Object { $_.Current.Name.Contains($phrase) })) { continue }
  foreach ($e in $all) {
    if ($e.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button -and
        $e.Current.Name.StartsWith($button)) {
      # Invoke() is accepted but ignored by the viewer's buttons; focus + Enter works.
      Add-Type -AssemblyName System.Windows.Forms
      $e.SetFocus()
      [System.Windows.Forms.SendKeys]::SendWait("{ENTER}")
      "clicked"; return
    }
  }
}
"""


def _answer_known_dialogs(pid: int) -> list[str]:
    """Press the button of any KNOWN_DIALOGS window the viewer process shows."""
    done = []
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "answer.ps1"
        for phrase, (button, note) in KNOWN_DIALOGS.items():
            # Korean arguments do not survive the command line of Windows PowerShell, so the
            # phrase goes into the script (UTF-8 with BOM, or PowerShell misreads it).
            quote = lambda t: t.replace("'", "''")  # noqa: E731
            body = _ANSWER.replace("{phrase}", quote(phrase)).replace("{button}", quote(button))
            script.write_text(body, "utf-8-sig")
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
            run = subprocess.run([*cmd, str(pid)], capture_output=True, text=True, check=False)
            if "clicked" in run.stdout:
                done.append(note)
    return done


def _print(source: Path, target: Path, timeout: int) -> str:
    PRINTER_FILE.unlink(missing_ok=True)
    proc = subprocess.Popen([str(VIEWER), "/p", str(source)])
    answered: list[str] = []
    deadline = time.monotonic() + timeout
    try:
        while proc.poll() is None:
            if time.monotonic() > deadline:
                raise subprocess.TimeoutExpired(proc.args, timeout)
            time.sleep(2)
            if proc.poll() is None:
                answered += _answer_known_dialogs(proc.pid)
    except subprocess.TimeoutExpired:
        shot = target.with_name(target.name.removesuffix(".pdf") + ".timeout.png")
        shot.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "shot.ps1"
            script.write_text(_SCREENSHOT, "utf-8")
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
            subprocess.run([*cmd, str(shot.resolve())], check=False)
        proc.kill()
        return f"timeout (viewer killed; screen in {shot.name})"
    # The spooler keeps writing after the viewer exits and holds the file open until the job
    # is done, so wait until the file can be moved.
    target.parent.mkdir(parents=True, exist_ok=True)
    for second in range(SPOOL_WAIT):
        if PRINTER_FILE.exists() and PRINTER_FILE.stat().st_size > 0:
            try:
                PRINTER_FILE.replace(target)
                return "ok" + "".join(f" ({a})" for a in dict.fromkeys(answered))
            except PermissionError:
                pass
        elif second > 60:
            return "no PDF produced"
        time.sleep(1)
    return "spooler did not release the PDF"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--timeout", type=int, default=180, help="seconds per file")
    args = ap.parse_args()
    failed = 0
    for source in args.files:
        result = print_pdf(source.resolve(), args.out / (source.name + ".pdf"), args.timeout)
        failed += not result.startswith("ok")
        print(f"{result:8} {source}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
