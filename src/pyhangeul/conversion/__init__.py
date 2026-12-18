"""HWP 5 → HWPX conversion that keeps the formatting.

Both formats serialize the same document model (binary records vs. OWPML XML), so values
are carried over one to one: DocInfo → ``Contents/header.xml``, each BodyText section →
``Contents/sectionN.xml`` (plus master pages), BinData storages → ``BinData/…``, the text
preview → ``Preview/PrvText.txt``. Output is written in the form Hancom 2022+ saves
(xml 1.5).

This is a port of kordoc's ``src/hwp5/to-hwpx`` (chrisryugj, MIT; see NOTICE), whose
mapping was matched attribute by attribute against documents Hancom saved as both .hwp and
.hwpx, cross-checked with hwp2hwpx (neolord0, Apache-2.0).

Controls that cannot be converted are not dropped silently: :class:`Conversion.warnings`
lists them, and says when text went with them.
"""

from __future__ import annotations

import io
import re
import struct
import zipfile
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path

from .._paths import refuse_same_file, target_suffix
from ..errors import UnsupportedFileError
from ..hwp5.file import Hwp5File, inflate
from ..hwp5.records import Record
from ..hwp5.tags import Tag
from ..image import sniff_ext
from ..shapes import hwp_ole_chart
from ._util import NS, XML_DECL, Cur, el, esc
from .header import doc_props, flat_docinfo, header_xml, para_shape_ids
from .section import Context, section_xml

__all__ = ["Conversion", "convert", "hwp5_to_hwpx"]


@dataclass
class Conversion:
    """Result of a conversion: the HWPX bytes and what could not be carried over."""

    data: bytes
    warnings: list[str] = field(default_factory=list)

    @property
    def lossless(self) -> bool:
        return not self.warnings


_SAFE_EXT = re.compile(r"^[A-Za-z0-9]{1,8}$")
_STORED = re.compile(r"\.(png|jpe?g|gif)$", re.IGNORECASE)
_EPOCH = (1980, 1, 1, 0, 0, 0)
_DEFAULT_SCRIPT = "function OnDocument_New()\r\n{\r\n\t//todo : \r\n}\r\n\r\n"


@dataclass
class _Bin:
    index: int  # BIN_DATA position, 1-based (what records refer to)
    storage_id: int
    ext: str
    ole: bool
    link: str = ""
    attr: int = 0  # absolute path of a linked (not embedded) file


def _bin_items(docinfo: list[Record]) -> list[_Bin]:
    out = []
    for i, r in enumerate(x for x in docinfo if x.tag == Tag.BIN_DATA):
        d = r.payload
        if len(d) < 4:
            continue
        attr, storage = struct.unpack_from("<HH", d)
        kind = attr & 0x0F
        if kind == 0:  # linked file outside the document: absolute path, relative path
            path = Cur(d, 2).str()
            m = re.search(r"\.([^.\\/]+)$", path)
            out.append(_Bin(i + 1, 0, m.group(1) if m else "", False, path or " "))
            continue
        ext = "OLE"
        if kind == 1 and len(d) >= 6:
            (n,) = struct.unpack_from("<H", d, 4)
            ext = d[6 : 6 + n * 2].decode("utf-16-le", "replace")
        out.append(_Bin(i + 1, storage, ext, kind == 2, attr=attr))
    return out


def _bin_stream(f: Hwp5File, b: _Bin) -> tuple[str, bytes] | None:
    """The BinData stream of an item: ``BinData/BIN%04X.<ext>`` (a document can also carry
    stale streams with the same number and another extension), decompressed as its
    attribute says (bits 4-5: 0 follow the document, 1 compressed, 2 stored)."""
    prefix = f"BinData/BIN{b.storage_id:04X}"
    names = [
        n
        for n in f.streams()
        if n.upper().startswith(prefix.upper()) and (len(n) == len(prefix) or n[len(prefix)] == ".")
    ]
    exact = [n for n in names if n.lower() == f"{prefix}.{b.ext}".lower()]
    if not names:
        return None
    name = (exact or names)[0]
    raw = f.raw_stream(name)
    mode = (b.attr >> 4) & 3
    if mode == 1 or (mode == 0 and f.header.compressed):
        try:
            return name, inflate(raw)
        except Exception:
            return name, raw
    return name, raw


def _app_version(f: Hwp5File) -> str:
    """Hancom version that saved the HWP (summary property 9), as HWPX writes it."""
    try:
        d = f.raw_stream("\x05HwpSummaryInformation")
        if len(d) < 48:
            return ""
        (base,) = struct.unpack_from("<I", d, 44)
        (n,) = struct.unpack_from("<I", d, base + 4)
        for i in range(min(n, 100)):
            pid, off = struct.unpack_from("<II", d, base + 8 + i * 8)
            if pid != 9:
                continue
            at = base + off
            typ, length = struct.unpack_from("<II", d, at)
            if typ != 31:
                return ""
            s = d[at + 8 : at + 8 + length * 2].decode("utf-16-le", "replace").split("\0")[0]
            return s if re.match(r"^\d+, \d+, \d+, \d+", s) else ""
    except (KeyError, struct.error):
        pass
    return ""


def _script_parts(f: Hwp5File) -> tuple[bytes, bytes] | None:
    try:
        raw = f.raw_stream("Scripts/DefaultJScript")
    except KeyError:
        return None
    try:
        data = inflate(raw) if f.header.compressed else raw
    except Exception:
        return None
    parts = []
    o = 0
    for _ in range(2):
        if o + 4 > len(data):
            return None
        n = struct.unpack_from("<I", data, o)[0] * 2
        o += 4
        if o + n > len(data):
            return None
        parts.append(data[o : o + n])
        o += n
    return parts[0], parts[1]


def _link_info(f: Hwp5File) -> tuple[str, int, int]:
    try:
        d = f.raw_stream("DocOptions/_LinkDoc")
    except KeyError:
        return "", 0, 0
    if len(d) < 520:
        return "", 0, 0
    path = d[:520].decode("utf-16-le", "replace").split("\0")[0]
    (flags,) = struct.unpack_from("<I", d, 520) if len(d) >= 524 else (0,)
    return path, flags & 1, (flags >> 1) & 1


def _rdf_part(name: str, typ: str) -> str:
    return (
        '<rdf:Description rdf:about=""><ns0:hasPart '
        'xmlns:ns0="http://www.hancom.co.kr/hwpml/2016/meta/pkg#" '
        f'rdf:resource="{name}"/></rdf:Description><rdf:Description rdf:about="{name}">'
        f'<rdf:type rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#{typ}"/>'
        "</rdf:Description>"
    )


def hwp5_to_hwpx(f: Hwp5File) -> Conversion:
    """Convert an HWP 5 file (as read from disk) to HWPX bytes."""
    if f.header.distribution:
        raise UnsupportedFileError(
            "distribution (배포용) documents are not converted: HWPX would drop their "
            "copy and print restrictions"
        )
    docinfo = flat_docinfo(f.docinfo)
    section_roots = f.sections()
    items = _bin_items(docinfo)
    refs: dict[int, tuple[str, str]] = {}

    def refer(bin_id: int, kind: str) -> str:
        r = refs.get(bin_id)
        if r is None:
            r = refs[bin_id] = (f"{kind}{len(refs) + 1}", kind)
        return r[0]

    by_index = {b.index: b for b in items}
    parts: dict[str, bytes] = {}
    charts: dict[int, str | None] = {}

    def chart_ref(bin_id: int) -> str | None:
        """Hancom 2024 keeps a chart's OOXML in its OLE storage; HWPX has it as a part."""
        if bin_id not in charts:
            b = by_index.get(bin_id)
            found = _bin_stream(f, b) if b is not None and b.ole else None
            xml = hwp_ole_chart(found[1])[1] if found is not None else None
            name = None
            if xml is not None:
                name = f"Chart/chart{sum(1 for v in charts.values() if v) + 1}.xml"
                parts[name] = xml
            charts[bin_id] = name
        return charts[bin_id]

    ctx = Context(
        memo_shapes=sum(1 for r in docinfo if r.tag == Tag.MEMO_SHAPE),
        para_ids=para_shape_ids(docinfo),
        bin_ref=lambda i: refer(i, "image"),
        ole_ref=lambda i: refer(i, "ole"),
        chart_ref=chart_ref,
    )
    parts["Contents/header.xml"] = header_xml(
        docinfo, _link_info(f), ctx.bin_ref, len(section_roots)
    ).encode()
    section_names: list[str] = []
    section_items: list[str] = []
    for i, roots in enumerate(section_roots):
        name = f"Contents/section{i}.xml"
        mp0 = len(ctx.master_pages)
        xml = section_xml(roots, ctx)
        for k in range(mp0, len(ctx.master_pages)):
            parts[f"Contents/masterpage{k}.xml"] = ctx.master_pages[k].encode()
            section_items.append(
                el(
                    "opf:item",
                    [
                        ("id", f"masterpage{k}"),
                        ("href", f"Contents/masterpage{k}.xml"),
                        ("media-type", "application/xml"),
                    ],
                )
            )
        parts[name] = xml.encode()
        section_names.append(name)
        section_items.append(
            el(
                "opf:item",
                [("id", f"section{i}"), ("href", name), ("media-type", "application/xml")],
            )
        )
    _shift_zero_border_fill(parts)

    warnings: list[str] = []
    for b in items:
        if b.index not in refs:
            refer(b.index, "ole" if b.ole else "image")
    manifest = [
        el(
            "opf:item",
            [("id", "header"), ("href", "Contents/header.xml"), ("media-type", "application/xml")],
        )
    ]
    bins: list[tuple[str, bytes]] = []
    for bin_id, (rid, kind) in refs.items():
        b = by_index.get(bin_id)
        if b is not None and b.link:
            ext = b.ext.lower() if _SAFE_EXT.match(b.ext) else "bin"
            manifest.append(
                el(
                    "opf:item",
                    [
                        ("id", rid),
                        ("href", b.link),
                        ("media-type", f"image/{ext}"),
                        ("isEmbeded", 0),
                    ],
                )
            )
            continue
        found = _bin_stream(f, b) if b is not None else None
        if b is None or found is None:
            warnings.append(f"BinData {bin_id} is referenced but missing; not carried over")
            continue
        stream_name, data = found
        m = re.search(r"\.([^./]+)$", stream_name)
        ext = "ole" if kind == "ole" else (m.group(1) if m else b.ext) or sniff_ext(data) or ""
        if not _SAFE_EXT.match(ext):
            ext = "bin"
        href = f"BinData/{rid}.{ext}"
        bins.append((href, data))
        manifest.append(
            el(
                "opf:item",
                [
                    ("id", rid),
                    ("href", href),
                    ("media-type", "application/ole" if kind == "ole" else f"image/{ext.lower()}"),
                    ("isEmbeded", 0 if kind == "ole" else 1),
                ],
            )
        )
    manifest.extend(section_items)

    scripts = _script_parts(f)
    js_parts: list[tuple[str, bytes]] = []
    js = "application/x-javascript ;charset=utf-16"
    if scripts and scripts[1] and scripts[1].decode("utf-16-le", "replace") != _DEFAULT_SCRIPT:
        js_parts = [
            ("Scripts/headerScripts.js", scripts[0]),
            ("Scripts/sourceScripts.js", scripts[1]),
        ]
        manifest.append(
            el("opf:item", [("id", "headersc"), ("href", js_parts[0][0]), ("media-type", js)])
        )
        manifest.append(
            el("opf:item", [("id", "sourcesc"), ("href", js_parts[1][0]), ("media-type", js)])
        )
    manifest.append(
        el(
            "opf:item",
            [("id", "settings"), ("href", "settings.xml"), ("media-type", "application/xml")],
        )
    )

    for what, n in sorted(ctx.skipped.items()):
        lost = ctx.lost_text.get(what, 0)
        note = f", {lost} with text that is lost" if lost else ""
        warnings.append(f"{what}: {n} not converted{note}")

    caret = doc_props(docinfo).caret
    app_version = _app_version(f) or "pyhangeul"
    prv = f.preview_text or ""
    prv_image = None
    if f.exists("PrvImage"):
        img = f.raw_stream("PrvImage")
        if img[:4] == b"\x89PNG":
            prv_image = img

    out: list[tuple[str, bytes]] = [
        ("mimetype", b"application/hwp+zip"),
        (
            "version.xml",
            (
                XML_DECL
                + el(
                    "hv:HCFVersion",
                    [
                        ("xmlns:hv", "http://www.hancom.co.kr/hwpml/2011/version"),
                        ("tagetApplication", "WORDPROCESSOR"),
                        ("major", 5),
                        ("minor", 1),
                        ("micro", 1),
                        ("buildNumber", 0),
                        ("os", 1),
                        ("xmlVersion", "1.5"),
                        ("application", "pyhangeul"),
                        ("appVersion", app_version),
                    ],
                )
            ).encode(),
        ),
        ("Contents/header.xml", parts.pop("Contents/header.xml")),
        *bins,
        *((n, parts[n]) for n in parts),
        *js_parts,
        ("Preview/PrvText.txt", prv.encode("utf-8")),
        (
            "settings.xml",
            (
                XML_DECL
                + '<ha:HWPApplicationSetting xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
                'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0">'
                + el(
                    "ha:CaretPosition",
                    [("listIDRef", caret[0]), ("paraIDRef", caret[1]), ("pos", caret[2])],
                )
                + "</ha:HWPApplicationSetting>"
            ).encode(),
        ),
    ]
    if prv_image is not None:
        out.append(("Preview/PrvImage.png", prv_image))
    out += [
        (
            "META-INF/container.xml",
            (
                XML_DECL
                + '<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container" '
                'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf"><ocf:rootfiles>'
                '<ocf:rootfile full-path="Contents/content.hpf" '
                'media-type="application/hwpml-package+xml"/>'
                '<ocf:rootfile full-path="Preview/PrvText.txt" media-type="text/plain"/>'
                '<ocf:rootfile full-path="META-INF/container.rdf" '
                'media-type="application/rdf+xml"/></ocf:rootfiles></ocf:container>'
            ).encode(),
        ),
        (
            "Contents/content.hpf",
            (
                XML_DECL
                + f'<opf:package {NS} version="" unique-identifier="" id="">'
                + f"<opf:metadata><opf:title>{esc('')}</opf:title>"
                + "<opf:language>ko</opf:language></opf:metadata>"
                + f"<opf:manifest>{''.join(manifest)}</opf:manifest><opf:spine>"
                + el("opf:itemref", [("idref", "header"), ("linear", "yes")])
                + "".join(
                    el("opf:itemref", [("idref", f"section{i}"), ("linear", "yes")])
                    for i in range(len(section_names))
                )
                + "</opf:spine></opf:package>"
            ).encode(),
        ),
        (
            "META-INF/container.rdf",
            (
                XML_DECL
                + '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                + _rdf_part("Contents/header.xml", "HeaderFile")
                + "".join(_rdf_part(n, "SectionFile") for n in section_names)
                + '<rdf:Description rdf:about=""><rdf:type '
                'rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#Document"/>'
                "</rdf:Description></rdf:RDF>"
            ).encode(),
        ),
        (
            "META-INF/manifest.xml",
            (
                XML_DECL
                + '<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>'
            ).encode(),
        ),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in out:
            info = zipfile.ZipInfo(name, _EPOCH)
            stored = name in ("mimetype", "version.xml", "Preview/PrvImage.png") or _STORED.search(
                name
            )
            info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return Conversion(buf.getvalue(), warnings)


_EMPTY_BORDER_FILL = (
    '<hh:borderFill id="1" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">'
    '<hh:slash type="NONE" Crooked="0" isCounter="0"/>'
    '<hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
    + "".join(
        f'<hh:{s}Border type="NONE" width="0.1 mm" color="#000000"/>'
        for s in ("left", "right", "top", "bottom")
    )
    + '<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/></hh:borderFill>'
)
_ZERO_BORDER_REF = re.compile(rb'<[^<>]*\sborderFillIDRef="0"')
_TAG_WITH_BORDER_REF = re.compile(rb'<[^<>]*\sborderFillIDRef="\d+"[^<>]*>')
_REF = re.compile(rb'(\s)borderFillIDRef="(\d+)"')


def _shift_zero_border_fill(parts: dict[str, bytes]) -> None:
    """Some documents refer to border fill 0, none (ids start at 1): non-Hancom tools, and
    Hancom 5.0.1.6 for table cells (#66). Like Hancom, put an empty border fill at 1 and
    shift every id and reference by one."""
    if not any(_ZERO_BORDER_REF.search(x) for x in parts.values()):
        return

    def bump_tag(m: re.Match) -> bytes:
        return _REF.sub(
            lambda r: r.group(1) + b'borderFillIDRef="%d"' % (int(r.group(2)) + 1), m.group(0)
        )

    for name, xml in list(parts.items()):
        x = _TAG_WITH_BORDER_REF.sub(bump_tag, xml)
        if name == "Contents/header.xml":
            x = re.sub(
                rb'<hh:borderFill id="(\d+)"',
                lambda m: b'<hh:borderFill id="%d"' % (int(m.group(1)) + 1),
                x,
            )
            if b"<hh:borderFills " in x:
                x = re.sub(
                    rb'<hh:borderFills itemCnt="(\d+)">',
                    lambda m: (
                        b'<hh:borderFills itemCnt="%d">' % (int(m.group(1)) + 1)
                        + _EMPTY_BORDER_FILL.encode()
                    ),
                    x,
                    count=1,
                )
            else:
                x = x.replace(
                    b"</hh:fontfaces>",
                    b'</hh:fontfaces><hh:borderFills itemCnt="1">'
                    + _EMPTY_BORDER_FILL.encode()
                    + b"</hh:borderFills>",
                    1,
                )
        parts[name] = x


def convert(
    source: str | PathLike[str] | bytes,
    target: str | PathLike[str] | None = None,
    *,
    validate: bool = True,
) -> Conversion:
    """Convert an HWP 5 document (path or bytes) to HWPX; write it to ``target`` if given.

    ``target`` must end in ``.hwpx`` (any case) and must not be the source file; otherwise
    :class:`ValueError` is raised before anything is converted or written, as ``save_as``
    does. With ``validate`` (the default) the result is checked by the HWPX validator and a
    :class:`~pyhangeul.ValidationError` is raised instead of writing a bad file."""
    if target is not None:
        target_suffix(target, (".hwpx",), "convert")  # not a ZIP named .hwp or .txt (#95)
        refuse_same_file(source, target, "convert")
    data = bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    result = hwp5_to_hwpx(Hwp5File(data))
    if validate:
        from ..hwpx.document import HwpxDocument
        from ..hwpx.package import HwpxPackage

        problems = HwpxDocument(HwpxPackage(result.data)).validate()
        if problems:
            from ..errors import ValidationError

            raise ValidationError(problems)
    if target is not None:
        Path(target).write_bytes(result.data)
    return result
