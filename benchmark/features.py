"""Tag every file in benchmark/gov/manifest.jsonl with the features it uses.

Reads the files with olefile/zipfile/lxml only (not pyhangeul), so a pyhangeul bug cannot hide a
feature. Writes benchmark/gov/features.jsonl (one line per file) and prints a coverage table.

    uv run python -I benchmark/features.py
"""

from __future__ import annotations

import collections
import json
import struct
import sys
import zipfile
import zlib
from pathlib import Path

import olefile
from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "benchmark" / "gov"
MAX_PART = 200 * 1024 * 1024  # refuse zip members that inflate beyond this

# HWP5 tags (HWPTAG_BEGIN = 0x10)
PARA_HEADER, PARA_LINE_SEG, CTRL_HEADER, SHAPE_COMPONENT, TABLE = 0x42, 0x45, 0x47, 0x4C, 0x4D

# HWP5 control ids and HWPX element names that map to one feature name
HWP5_CTRL = {
    "tbl ": "table",
    "eqed": "equation",
    "fn  ": "footnote",
    "en  ": "endnote",
    "head": "header",
    "foot": "footer",
    "cold": "columns",
    "pgnp": "page_number",
    "atno": "auto_number",
    "nwno": "new_number",
    "bokm": "bookmark",
    "tdut": "dutmal",
    "tcps": "compose",
    "form": "form_object",
    "pghd": "page_hide",
    "idxm": "index_mark",
    "tcmt": "hidden_comment",
}
HWP5_SHAPE = {
    "$pic": "picture",
    "$rec": "rectangle",
    "$ell": "ellipse",
    "$lin": "line",
    "$pol": "polygon",
    "$cur": "curve",
    "$arc": "arc",
    "$con": "container",
    "$ole": "ole",
    "$col": "connect_line",
    "$tat": "textart",
    "$vid": "video",
    "$chr": "chart",
}
HWPX_TAG = {
    "tbl": "table",
    "pic": "picture",
    "rect": "rectangle",
    "ellipse": "ellipse",
    "line": "line",
    "polygon": "polygon",
    "curve": "curve",
    "arc": "arc",
    "container": "container",
    "ole": "ole",
    "chart": "chart",
    "equation": "equation",
    "footNote": "footnote",
    "endNote": "endnote",
    "header": "header",
    "footer": "footer",
    "pageNum": "page_number",
    "autoNum": "auto_number",
    "newNum": "new_number",
    "bookmark": "bookmark",
    "dutmal": "dutmal",
    "compose": "compose",
    "btn": "form_object",
    "radioBtn": "form_object",
    "checkBtn": "form_object",
    "comboBox": "form_object",
    "edit": "form_object",
    "listBox": "form_object",
    "scrollBar": "form_object",
    "pageHiddenation": "page_hide",
    "indexmark": "index_mark",
    "hiddenComment": "hidden_comment",
    "textart": "textart",
    "connectLine": "connect_line",
    "video": "video",
    "drawText": "text_box",
    "trackChange": "track_change",
    "memo": "memo",
}


def _records(data: bytes):
    pos = 0
    while pos + 4 <= len(data):
        (head,) = struct.unpack_from("<I", data, pos)
        tag, level, size = head & 0x3FF, (head >> 10) & 0x3FF, head >> 20
        pos += 4
        if size == 0xFFF:
            (size,) = struct.unpack_from("<I", data, pos)
            pos += 4
        yield tag, level, data[pos : pos + size]
        pos += size


def _ctrl_id(payload: bytes) -> str:
    return payload[:4][::-1].decode("latin-1") if len(payload) >= 4 else ""


def hwp5(path: Path) -> dict:
    f: dict = collections.Counter()
    info: dict = {"format": "hwp5"}
    with olefile.OleFileIO(str(path)) as ole:
        header = ole.openstream("FileHeader").read()
        v = header[32:36]
        info["version"] = f"{v[3]}.{v[2]}.{v[1]}.{v[0]}"
        (props,) = struct.unpack_from("<I", header, 36)
        compressed = bool(props & 1)
        if props & 2:
            f["password"] += 1
        if props & 4:
            f["distribution"] += 1
        streams = ["/".join(s) for s in ole.listdir()]
        sections = sorted(s for s in streams if s.startswith("BodyText/Section"))
        info["sections"] = len(sections) or sum(s.startswith("ViewText/") for s in streams)
        bins = [s.rsplit(".", 1)[-1].lower() for s in streams if s.startswith("BinData/")]
        info["bindata"] = dict(collections.Counter(bins))
        f["preview_image"] += "PrvImage" in streams
        f["scripts"] += any(s.startswith("Scripts/") for s in streams)
        f["doc_history"] += any(s.startswith("DocHistory") for s in streams)
        pages = paras = 0
        max_cells = 0
        for name in sections:
            pages, last_vert = pages + 1, 0
            raw = ole.openstream(name).read()
            data = zlib.decompress(raw, -15) if compressed else raw
            for tag, level, payload in _records(data):
                if tag == PARA_HEADER:
                    paras += 1
                elif tag == PARA_LINE_SEG and level == 1:
                    for i in range(0, len(payload) - 35, 36):
                        (vert,) = struct.unpack_from("<i", payload, i + 4)
                        pages += vert < last_vert  # back at the top: a new page or column
                        last_vert = vert
                elif tag == CTRL_HEADER:
                    cid = _ctrl_id(payload)
                    if cid in HWP5_CTRL:
                        f[HWP5_CTRL[cid]] += 1
                        if cid == "tbl " and level > 1:
                            f["nested_table"] += 1
                        if cid == "cold" and len(payload) >= 6:
                            (attr,) = struct.unpack_from("<H", payload, 4)
                            if (attr >> 2) & 0xFF > 1:
                                f["multi_column"] += 1
                    elif cid == "gso ":
                        f["drawing_object"] += 1
                    elif cid.startswith("%"):
                        f["hyperlink" if cid == "%hlk" else "field"] += 1
                elif tag == SHAPE_COMPONENT:
                    cid = _ctrl_id(payload)
                    if cid in HWP5_SHAPE:
                        f[HWP5_SHAPE[cid]] += 1
                elif tag == TABLE and len(payload) >= 8:
                    rows, cols = struct.unpack_from("<HH", payload, 4)
                    max_cells = max(max_cells, rows * cols)
        info |= {"paragraphs": paras, "pages": pages, "max_table_cells": max_cells}
    info["features"] = {k: v for k, v in f.items() if v}
    return info


def hwpx(path: Path) -> dict:
    f: dict = collections.Counter()
    info: dict = {"format": "hwpx"}
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()

        def part(name: str) -> bytes:
            if z.getinfo(name).file_size > MAX_PART:
                raise ValueError(f"{name} too large")
            return z.read(name)

        if "version.xml" in names:
            root = etree.fromstring(part("version.xml"), parser)
            info["version"] = root.get("appVersion") or ""
        sections = sorted(n for n in names if n.startswith("Contents/section"))
        info["sections"] = len(sections)
        bins = [n.rsplit(".", 1)[-1].lower() for n in names if n.startswith("BinData/")]
        info["bindata"] = dict(collections.Counter(bins))
        f["preview_image"] += any(n.startswith("Preview/PrvImage") for n in names)
        f["scripts"] += any(n.startswith("Scripts/") for n in names)
        f["doc_history"] += any("history" in n.lower() for n in names)
        pages = paras = max_cells = 0
        manifest = part("META-INF/manifest.xml") if "META-INF/manifest.xml" in names else b""
        if b"encryption-data" in manifest:
            f["encrypted"] += 1  # 배포용/password: parts are AES-encrypted, nothing to parse
            sections = []
        for name in sections:
            pages, last_vert = pages + 1, 0
            root = etree.fromstring(part(name), parser)
            for el in root.iter():
                if not isinstance(el.tag, str):
                    continue
                tag = etree.QName(el).localname
                if tag == "p":
                    paras += 1
                elif tag == "lineseg" and el.getparent().getparent().getparent() is root:
                    vert = int(el.get("vertpos", "0"))
                    pages += vert < last_vert  # back at the top: a new page or column
                    last_vert = vert
                elif tag == "colPr" and int(el.get("colCount", "1")) > 1:
                    f["multi_column"] += 1
                elif tag == "fieldBegin":
                    f["hyperlink" if el.get("type") == "HYPERLINK" else "field"] += 1
                elif tag == "textDirection" or el.get("textDirection") == "VERTICAL":
                    f["vertical_text"] += 1
                if tag in HWPX_TAG:
                    f[HWPX_TAG[tag]] += 1
                    if tag == "tbl":
                        max_cells = max(
                            max_cells, int(el.get("rowCnt", 0)) * int(el.get("colCnt", 0))
                        )
                        if any(etree.QName(a).localname == "tbl" for a in el.iterancestors()):
                            f["nested_table"] += 1
        info |= {"paragraphs": paras, "pages": pages, "max_table_cells": max_cells}
    info["features"] = {k: v for k, v in f.items() if v}
    return info


def analyze(path: Path) -> dict:
    head = path.read_bytes()[:8]
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return hwp5(path)
    if head.startswith(b"PK"):
        return hwpx(path)
    return {"format": "unknown", "magic": head.hex()}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    entries = [json.loads(x) for x in (OUT / "manifest.jsonl").read_text("utf-8").splitlines() if x]
    results = []
    for e in entries:
        try:
            info = analyze(OUT / e["path"])
        except Exception as exc:
            info = {"format": "error", "error": f"{type(exc).__name__}: {exc}"}
        results.append({"path": e["path"], "date": e["date"], **info})
    with (OUT / "features.jsonl").open("w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    fmt = collections.Counter(r["format"] for r in results)
    files_with = collections.Counter(k for r in results for k in r.get("features", {}))
    print(f"{len(results)} files: {dict(fmt)}")
    for feature, n in sorted(files_with.items(), key=lambda kv: -kv[1]):
        print(f"  {feature:16} {n}")


if __name__ == "__main__":
    main()
