"""Make a downloaded document fit to commit to the benchmark set (#79): personal data and
third-party images out, everything else as the author's Hancom wrote it.

    uv run --group render python -I benchmark/clean.py scan FILE     # personal data found
    uv run --group render python -I benchmark/clean.py FILE OUT [--redact 홍길동,…]

- Text: every phone number, e-mail address and ``--redact`` string becomes a placeholder of
  the same length (Hangul ○, digits 0, Latin letters x), in the body, fields (``mailto:``
  links), headers, notes and the preview text. Same length in characters (HWP 5 is UTF-16)
  and in UTF-8 bytes (HWPX), so character positions and Hancom's line cache stay valid.
- Pictures: the image data (and the preview image) becomes a grey placeholder of the same
  pixel size and format. The picture objects, their size, crop and border are untouched.
  korea.kr licenses the text only (공공누리 1유형, "텍스트에 한하여").
- Metadata: author, last author, keywords, comments and dates emptied (HWP 5 summary
  information, HWPX content.hpf).

The file is changed in place: in HWP 5 only the changed streams are written again (the
compound file around them is rebuilt), in HWPX only the changed parts. The version, the line
cache and whatever else Hancom wrote stay as they were.

``check`` (run after cleaning) searches every stream or part, decoded both ways, for what
must be gone; it does not trust pyhangeul's reading of the text.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import io
import itertools
import re
import struct
import sys
import zipfile
import zlib
from pathlib import Path

PLACEHOLDER_FORMATS = {"jpg", "jpeg", "png", "bmp", "gif", "tif", "tiff"}
_PIL_FORMAT = {
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "png": "PNG",
    "bmp": "BMP",
    "gif": "GIF",
    "tif": "TIFF",
    "tiff": "TIFF",
}

# personal data that can be found without knowing the document
PATTERNS = {
    "phone": re.compile(
        r"(?<![\d.])(?:\(0\d{1,2}\)\s?|0\d{1,2}[-.)\s])\d{3,4}[-.\s]\d{4}(?![\d])"
        r"|(?<![\d.])(?:15|16|18)\d{2}-\d{4}(?!\d)"
    ),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"),
    "path": re.compile(r"[A-Za-z]:\\(?:Users|Documents and Settings)\\[^\\\s\x00]+"),
}
# a name next to an official title: suggestions for --redact, not replaced on their own
TITLES = (
    "장관|차관|청장|차장|처장|실장|국장|단장|본부장|정책관|심의관|기획관|과장|팀장|계장|"
    "사무관|서기관|주무관|연구관|연구사|주사|담당자|담당관|대변인|위원장|부위원장|원장|소장"
)
_TITLE = re.compile(rf"(?:{TITLES})")
_SURNAMES = set(
    "김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진나지엄"
    "채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용예경봉"
)
_WORD3 = re.compile(r"(?<![가-힣])([가-힣]{3})(?![가-힣])")


def names(text: str) -> set[str]:
    """Words that look like a person's name: a table cell of 2-4 syllables after a cell
    holding a title (담당자 tables), or a three-syllable word starting with a common surname
    with a title less than 40 characters after it on the same line. Suggestions only."""
    found = set()
    for line in text.splitlines():
        if line.startswith("|"):
            cells = [re.sub(r"\s+", "", c) for c in line.strip("|").split("|")]
            for title, name in itertools.pairwise(cells):
                if (
                    _TITLE.fullmatch(title)
                    and re.fullmatch(r"[가-힣]{2,4}", name)
                    and not _TITLE.fullmatch(name)
                ):
                    found.add(name)
        for m in _WORD3.finditer(line):
            word = m.group(1)
            if word[0] in _SURNAMES and _TITLE.search(line, m.end(), m.end() + 40):
                found.add(word)
    return found


def personal_data(text: str) -> dict[str, list[str]]:
    """What ``PATTERNS`` finds in ``text``, and words that look like names (to review)."""
    found = {k: sorted(set(p.findall(text))) for k, p in PATTERNS.items()}
    found["names?"] = sorted(names(text))
    return found


def mask(s: str) -> str:
    """A placeholder of the same length in characters and in UTF-8 bytes."""
    out = []
    for c in s:
        if "가" <= c <= "힣":
            out.append("○")  # 3 UTF-8 bytes, as a syllable
        elif c.isascii() and c.isdigit():
            out.append("0")
        elif c.isascii() and c.isalpha():
            out.append("x")
        else:
            out.append(c)
    return "".join(out)


def _secrets(text: str, redact: list[str]) -> list[str]:
    found = {s for k, v in personal_data(text).items() if k != "names?" for s in v}
    return sorted(found | {s for s in redact if s}, key=len, reverse=True)


# -- images ---------------------------------------------------------------------------------


def placeholder(data: bytes, ext: str) -> bytes:
    """A grey image with a cross, of the size and format of ``data``."""
    from PIL import Image, ImageDraw

    with Image.open(io.BytesIO(data)) as im:
        size, fmt = im.size, im.format
    fmt = _PIL_FORMAT.get(ext.lower(), fmt)
    out = Image.new("RGB", size, (217, 217, 217))
    d = ImageDraw.Draw(out)
    w, h = size
    d.rectangle([0, 0, w - 1, h - 1], outline=(128, 128, 128))
    d.line([0, 0, w - 1, h - 1], fill=(128, 128, 128))
    d.line([0, h - 1, w - 1, 0], fill=(128, 128, 128))
    buf = io.BytesIO()
    out.save(buf, fmt)
    return buf.getvalue()


def _image_ext(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "png"
    if data.startswith(b"BM"):
        return "bmp"
    if data.startswith(b"GIF8"):
        return "gif"
    if data.startswith(b"\xff\xd8"):
        return "jpg"
    raise ValueError(f"unknown image {data[:8]!r}")


# -- HWP 5 ----------------------------------------------------------------------------------


def _replace_utf16(data: bytes, pairs: list[tuple[str, str]], *, even: bool) -> tuple[bytes, int]:
    n = 0
    for old, new in pairs:
        a, b = old.encode("utf-16-le"), new.encode("utf-16-le")
        pos = data.find(a)
        while pos >= 0:
            if not even or pos % 2 == 0:
                data = data[:pos] + b + data[pos + len(a) :]
                n += 1
            pos = data.find(a, pos + len(b) if (not even or pos % 2 == 0) else pos + 1)
    return data, n


# HWP summary information (an OLE property set): strings to empty, dates to zero
_SUMMARY_STRINGS = {4, 5, 6, 8, 20}  # author, keywords, comments, last author, date (text)
_SUMMARY_TIMES = {10, 11, 12, 13}  # edit time, last printed, created, last saved
_VT_LPSTR, _VT_LPWSTR, _VT_FILETIME = 30, 31, 64


def _clean_summary(data: bytes) -> bytes:
    out = bytearray(data)
    (sections,) = struct.unpack_from("<I", data, 24)
    for i in range(sections):
        (start,) = struct.unpack_from("<I", data, 28 + 20 * i + 16)
        _, count = struct.unpack_from("<II", data, start)
        for j in range(count):
            pid, off = struct.unpack_from("<II", data, start + 8 + 8 * j)
            at = start + off
            (vt,) = struct.unpack_from("<I", data, at)
            if pid in _SUMMARY_STRINGS and vt in (_VT_LPSTR, _VT_LPWSTR):
                (n,) = struct.unpack_from("<I", data, at + 4)
                width = 2 if vt == _VT_LPWSTR else 1
                body = at + 8
                chars = max(n - 1, 0)  # keep the terminating null
                out[body : body + width * chars] = b"\x00" * (width * chars)
            elif pid in _SUMMARY_TIMES and vt == _VT_FILETIME:
                out[at + 4 : at + 12] = b"\x00" * 8
    return bytes(out)


def clean_hwp5(data: bytes, redact: list[str]) -> tuple[bytes, list[str]]:
    import pyhangeul
    from pyhangeul.hwp5.records import parse_records, serialize_records
    from pyhangeul.hwp5.tags import Tag

    doc = pyhangeul.open(data)
    f = doc.file
    log: list[str] = []
    pairs = [(s, mask(s)) for s in _secrets(_all_text(doc), redact)]
    for s, m in pairs:
        log.append(f"text {s!r} -> {m!r}")
    for name in ["DocInfo", *f.section_streams]:
        records = parse_records(f.stream(name))
        hits = 0
        for r in records:
            r.payload, n = _replace_utf16(r.payload, pairs, even=r.tag == Tag.PARA_TEXT)
            hits += n
        if hits:
            f.set_stream(name, serialize_records(records))
            log.append(f"{name}: {hits} replaced")
    if f.exists("PrvText"):
        raw, n = _replace_utf16(f.raw_stream("PrvText"), pairs, even=True)
        f.set_stream("PrvText", raw, compress=False)
        log.append(f"PrvText: {n} replaced")
    # every other stream that may hold text (DocOptions/_LinkDoc keeps a copy of body text,
    # Scripts, …): the same replacements, raw or inside its deflate stream
    handled = {"FileHeader", "DocInfo", "PrvText", "PrvImage", "\x05HwpSummaryInformation"}
    for name in f.streams():
        if name in handled or name in f.section_streams or name.startswith("BinData/"):
            continue
        raw = f.raw_stream(name)
        try:
            inner, packed = zlib.decompress(raw, -15), True
        except zlib.error:
            inner, packed = raw, False
        replaced, n = _replace_utf16(inner, pairs, even=False)
        if n:
            f.set_stream(name, replaced, compress=packed)
            log.append(f"{name}: {n} replaced")
    summary = "\x05HwpSummaryInformation"
    if f.exists(summary):
        f.set_stream(summary, _clean_summary(f.raw_stream(summary)), compress=False)
        log.append("summary information: author, comments, dates emptied")
    if f.exists("PrvImage"):
        raw = f.raw_stream("PrvImage")
        f.set_stream("PrvImage", placeholder(raw, _image_ext(raw)), compress=False)
        log.append("PrvImage: placeholder")
    for e in doc.docinfo.bin_data():
        if not e.embedded or not e.ext:
            continue
        name = next(
            (
                n
                for n in f.streams()
                if n.lower() == f"bindata/bin{e.storage_id:04x}.{e.ext.lower()}"
            ),
            None,
        )
        if name is None or e.ext.lower() not in PLACEHOLDER_FORMATS:
            raise ValueError(f"BinData {e.storage_id} ({e.ext}): cannot replace it")
        mode = (e.attr >> 4) & 3  # 0: follow the document, 1: compressed, 2: stored
        compressed = mode == 1 or (mode == 0 and f.header.compressed)
        image = f.stream(name, decompress=compressed)
        f.set_stream(name, placeholder(image, e.ext), compress=compressed)
        log.append(f"{name}: placeholder")
    return f.to_bytes(), log


# -- HWPX -----------------------------------------------------------------------------------

_META = re.compile(
    r'(<opf:meta name="(?:creator|lastsaveby|subject|description|keyword|CreatedDate|'
    r'ModifiedDate|date)" content="text")>[^<]*</opf:meta>'
)
_TEXT_PARTS = (".xml", ".txt", ".hpf", ".rdf")


def clean_hwpx(data: bytes, redact: list[str]) -> tuple[bytes, list[str]]:
    import pyhangeul

    doc = pyhangeul.open(data)
    pairs = [(s, mask(s)) for s in _secrets(_all_text(doc), redact)]
    log = [f"text {s!r} -> {m!r}" for s, m in pairs]
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info)
            name = info.filename
            if name.lower().endswith(_TEXT_PARTS):
                before = part
                for old, new in pairs:
                    part = part.replace(old.encode(), new.encode())
                if name == "Contents/content.hpf":
                    part = _META.sub(r"\1/>", part.decode("utf-8")).encode("utf-8")
                if part != before:
                    log.append(f"{name}: cleaned")
            elif name.startswith(("BinData/", "Preview/PrvImage")):
                ext = name.rsplit(".", 1)[-1].lower()
                if ext not in PLACEHOLDER_FORMATS:
                    raise ValueError(f"{name}: cannot replace it")
                part = placeholder(part, ext)
                log.append(f"{name}: placeholder")
            z.writestr(copy.copy(info), part)
    return out.getvalue(), log


# -- both -----------------------------------------------------------------------------------


def _all_text(doc) -> str:
    """Body, cells, text boxes, notes, headers and footers, and hyperlink targets."""
    parts = [doc.to_markdown()]
    parts += [x.text for x in [*doc.headers, *doc.footers]]
    parts += [p.text for p in doc.iter_paragraphs()]
    return "\n".join(parts)


def clean(data: bytes, redact: list[str]) -> tuple[bytes, list[str]]:
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        return clean_hwp5(data, redact)
    return clean_hwpx(data, redact)


def _decoded_parts(data: bytes) -> list[tuple[str, str]]:
    """Every stream or part, decoded every way text may be stored in it."""
    out = []
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        from pyhangeul.hwp5.file import Hwp5File

        f = Hwp5File(data)
        for name in f.streams():
            if name.startswith("BinData/") or name == "PrvImage":
                continue
            raw = f.raw_stream(name)
            with contextlib.suppress(zlib.error):
                raw = zlib.decompress(raw, -15)
            for skip in (0, 1):
                out.append((name, raw[skip:].decode("utf-16-le", "ignore")))
            out.append((name, raw.decode("utf-8", "ignore")))
    else:
        import html

        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                if info.filename.lower().endswith(_TEXT_PARTS):
                    out.append((info.filename, html.unescape(z.read(info).decode("utf-8"))))
    return out


def check(data: bytes, redact: list[str]) -> list[str]:
    """What is still in the file: ``redact`` strings, phone numbers, e-mail addresses, paths."""
    import pyhangeul

    problems = []
    for name, text in _decoded_parts(data):
        for kind, p in PATTERNS.items():
            problems += [f"{name}: {kind} {m!r}" for m in set(p.findall(text)) if mask(m) != m]
        problems += [f"{name}: {s!r}" for s in redact if s and s in text]
    text = _all_text(pyhangeul.open(data))
    problems += [f"text: {s!r}" for s in redact if s and s in text]
    return sorted(set(problems))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) > 2 and sys.argv[1] == "scan":
        import pyhangeul

        text = _all_text(pyhangeul.open(Path(sys.argv[2])))
        for kind, found in personal_data(text).items():
            print(f"{kind}: {', '.join(found) or '-'}")
        return
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("file", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--redact", default="", help="comma-separated strings to take out")
    args = ap.parse_args()
    redact = [s.strip() for s in args.redact.split(",") if s.strip()]
    cleaned, log = clean(args.file.read_bytes(), redact)
    print("\n".join(log))
    left = check(cleaned, redact)
    if left:
        sys.exit("still in the file:\n  " + "\n  ".join(left))
    args.out.write_bytes(cleaned)
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
