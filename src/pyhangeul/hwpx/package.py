"""HWPX package (ZIP + OCF container + OPF manifest/spine) reader."""

from __future__ import annotations

import io
import posixpath
import zipfile
import zlib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from .. import _xml
from ..errors import InvalidFileError, UnsupportedFileError

MIMETYPE = "application/hwp+zip"
CONTAINER = "META-INF/container.xml"
DEFAULT_ROOTFILE = "Contents/content.hpf"


@dataclass(frozen=True)
class ManifestItem:
    id: str
    href: str  # path inside the ZIP
    media_type: str


class HwpxPackage:
    def __init__(self, data: bytes):
        self._changes: dict[str, bytes | None] = {}
        self._compress: dict[str, bool] = {}
        self.source = data
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
            self._names = set(self.zip.namelist())
        except (zipfile.BadZipFile, NotImplementedError, ValueError) as e:
            raise InvalidFileError(f"not a ZIP archive: {e}") from e
        mt = self.read("mimetype").strip() if "mimetype" in self._names else b""
        if mt and mt.decode("ascii", "replace") != MIMETYPE:
            raise InvalidFileError(f"unexpected HWPX mimetype {mt!r}")
        if not mt and self.rootfile not in self._names:
            raise InvalidFileError("ZIP archive is not an HWPX package")
        if self.encrypted:
            raise UnsupportedFileError("password-protected HWPX documents are not supported")

    @cached_property
    def encrypted(self) -> bool:
        """ODF-style encryption: META-INF/manifest.xml lists <encryption-data>."""
        name = "META-INF/manifest.xml"
        if name not in self._names:
            return False
        return b"encryption-data" in self.read(name)

    @classmethod
    def open(cls, path: str | Path) -> HwpxPackage:
        return cls(Path(path).read_bytes())

    def names(self) -> list[str]:
        names = [
            n for n in dict.fromkeys(self.zip.namelist()) if self._changes.get(n, b"") is not None
        ]
        names += [n for n, v in self._changes.items() if v is not None and n not in names]
        return names

    def exists(self, name: str) -> bool:
        return name in self._names

    def read(self, name: str) -> bytes:
        if name in self._changes:
            v = self._changes[name]
            if v is None:
                raise KeyError(name)
            return v
        try:
            return self.zip.read(name)
        except KeyError:
            raise
        # zlib errors etc.; a damaged entry header can claim an unknown ZIP version or method
        except (
            zipfile.BadZipFile,
            zlib.error,
            OSError,
            EOFError,
            ValueError,
            NotImplementedError,
        ) as e:
            raise InvalidFileError(f"cannot read {name}: {e}") from e

    def xml(self, name: str) -> _xml.Element:
        try:
            return _xml.fromstring(self.read(name))
        except _xml.ParseError as e:
            raise InvalidFileError(f"{name}: malformed XML: {e}") from e

    # -- mutation & saving ---------------------------------------------------

    def set_part(self, name: str, data: bytes, *, compress: bool | None = None) -> None:
        """Replace or add a part (raw bytes, e.g. serialized XML).

        ``compress`` picks the ZIP method for a new part (default: deflate, except
        mimetype/version.xml); existing parts keep theirs.
        """
        self._changes[name] = data
        if compress is not None:
            self._compress[name] = compress
        self._names.add(name)
        self._invalidate()

    def delete_part(self, name: str) -> None:
        if name not in self._names:
            raise KeyError(name)
        self._changes[name] = None
        self._names.discard(name)
        self._invalidate()

    def _invalidate(self) -> None:
        for attr in ("rootfile", "_opf", "section_names"):
            self.__dict__.pop(attr, None)

    def to_bytes(self) -> bytes:
        """Write the package. Entry order, timestamps and compression are preserved;
        ``mimetype`` is always written first and uncompressed. New entries get the earliest
        timestamp already in the package (Hancom writes 1980-01-01), so the same input
        always gives the same bytes."""
        buf = io.BytesIO()
        infos = {i.filename: i for i in self.zip.infolist()}
        stamp = min((i.date_time for i in infos.values()), default=_EPOCH)
        order = self.names()
        if "mimetype" in order:
            order.remove("mimetype")
            order.insert(0, "mimetype")
        with zipfile.ZipFile(buf, "w") as out:
            for name in order:
                src = infos.get(name)
                if src is not None:
                    info = zipfile.ZipInfo(name, src.date_time)
                    info.compress_type = src.compress_type
                    info.external_attr = src.external_attr
                    info.create_system = src.create_system
                    info.comment = src.comment
                    info.extra = src.extra
                else:
                    info = zipfile.ZipInfo(name, stamp)
                    deflate = self._compress.get(name, name not in _STORED)
                    info.compress_type = zipfile.ZIP_DEFLATED if deflate else zipfile.ZIP_STORED
                if name == "mimetype":
                    info.compress_type = zipfile.ZIP_STORED
                    info.extra = b""  # keep the magic at a fixed offset (EPUB/OCF rule)
                out.writestr(info, self.read(name))
        return buf.getvalue()

    def save(self, path: str | Path) -> None:
        Path(path).write_bytes(self.to_bytes())

    def add_manifest_item(self, item_id: str, href: str, media_type: str) -> None:
        """Declare an embedded part in the OPF manifest (as Hancom does for BinData)."""
        root = self.xml(self.rootfile)
        manifest = next((e for e in root.iter() if _xml.localname(e.tag) == "manifest"), None)
        if manifest is None:
            raise InvalidFileError(f"{self.rootfile} has no manifest")
        ns = manifest.tag[1:].split("}")[0] if manifest.tag.startswith("{") else ""
        item = manifest.makeelement(f"{{{ns}}}item" if ns else "item")
        for k, v in (
            ("id", item_id),
            ("href", href),
            ("media-type", media_type),
            ("isEmbeded", "1"),
        ):
            item.set(k, v)
        manifest.append(item)
        self.set_part(self.rootfile, _xml.tostring(root))

    # -- OCF / OPF ------------------------------------------------------------

    @cached_property
    def rootfile(self) -> str:
        if CONTAINER in self._names:
            for el in self.xml(CONTAINER).iter():
                if _xml.localname(el.tag) == "rootfile":
                    path = el.get("full-path", "")
                    if path.endswith(".hpf") and path in self._names:
                        return path
        return DEFAULT_ROOTFILE

    @cached_property
    def _opf(self) -> tuple[dict[str, ManifestItem], list[str]]:
        if self.rootfile not in self._names:
            return {}, []
        root = self.xml(self.rootfile)
        base = posixpath.dirname(self.rootfile)
        items: dict[str, ManifestItem] = {}
        spine: list[str] = []
        for el in root.iter():
            name = _xml.localname(el.tag)
            if name == "item":
                href = el.get("href", "")
                # hrefs are relative to the package root in practice (Hancom writes
                # "Contents/section0.xml"), but resolve against the .hpf dir as a fallback.
                if href not in self._names:
                    alt = posixpath.normpath(posixpath.join(base, href))
                    href = alt if alt in self._names else href
                items[el.get("id", "")] = ManifestItem(
                    el.get("id", ""), href, el.get("media-type", "")
                )
            elif name == "itemref":
                spine.append(el.get("idref", ""))
        return items, spine

    @property
    def manifest(self) -> dict[str, ManifestItem]:
        return self._opf[0]

    @cached_property
    def section_names(self) -> list[str]:
        """ZIP paths of the body sections, in reading order."""
        items, spine = self._opf
        secs = [
            items[i].href
            for i in spine
            if i in items and _is_section(items[i].href) and items[i].href in self._names
        ]
        if not secs:  # no usable spine: fall back to Contents/sectionN.xml
            secs = sorted(
                (n for n in self._names if _is_section(n)),
                key=lambda n: int("".join(ch for ch in posixpath.basename(n) if ch.isdigit())),
            )
        return secs

    @property
    def header_name(self) -> str:
        for it in self.manifest.values():
            if posixpath.basename(it.href) == "header.xml":
                return it.href
        return "Contents/header.xml"

    @property
    def preview_text(self) -> str | None:
        if PREVIEW_TEXT not in self._names:
            return None
        return self.read(PREVIEW_TEXT).decode("utf-8", "replace")


_STORED = frozenset({"mimetype", "version.xml"})
_EPOCH = (1980, 1, 1, 0, 0, 0)  # earliest ZIP date; what Hancom writes
PREVIEW_TEXT = "Preview/PrvText.txt"
PREVIEW_IMAGE = "Preview/PrvImage.png"


def _is_section(name: str) -> bool:
    base = posixpath.basename(name)
    return base.startswith("section") and base.endswith(".xml") and base[7:-4].isdigit()
