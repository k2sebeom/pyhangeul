"""Low-level access to an HWP 5.0 file: streams, decompression, record trees."""

from __future__ import annotations

import re
import zlib
from functools import cached_property
from pathlib import Path

from ..errors import InvalidFileError, UnsupportedFileError
from .cfb import CompoundFile
from .cfb_writer import Storage, Stream, from_compound_file, write_compound_file
from .fileheader import FileHeader
from .records import Record, build_tree, flatten, parse_records, serialize_records

_SECTION_RE = re.compile(r"^Section(\d+)$")


def deflate(data: bytes, level: int = 6) -> bytes:
    """Compress to a raw-deflate stream (no zlib header), as HWP 5 expects."""
    c = zlib.compressobj(level, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


def inflate(data: bytes) -> bytes:
    """Decompress a raw-deflate stream (no zlib header)."""
    d = zlib.decompressobj(-15)
    try:
        out = d.decompress(data) + d.flush()
    except zlib.error as e:
        raise InvalidFileError(f"bad deflate stream: {e}") from e
    return out


class Hwp5File:
    def __init__(self, data: bytes):
        self.source = data
        self.cfb = CompoundFile(data)
        if not self.cfb.exists("FileHeader"):
            raise InvalidFileError("compound file has no FileHeader stream (not HWP 5)")
        self.header = FileHeader.parse(self.cfb.read("FileHeader"))
        if self.header.password_protected:
            raise UnsupportedFileError("password-protected HWP documents are not supported")
        # path -> raw (on-disk) bytes, or None for deletion
        self._changes: dict[str, bytes | None] = {}

    @classmethod
    def open(cls, path: str | Path) -> Hwp5File:
        return cls(Path(path).read_bytes())

    # -- streams --------------------------------------------------------------

    def _is_compressed(self, path: str) -> bool:
        return self.header.compressed and path.split("/")[0] in ("DocInfo", "BodyText", "ViewText")

    def streams(self) -> list[str]:
        names = [n for n in self.cfb.streams() if self._changes.get(n, b"") is not None]
        names += [n for n, v in self._changes.items() if v is not None and n not in names]
        return names

    def exists(self, path: str) -> bool:
        if path in self._changes:
            return self._changes[path] is not None
        return self.cfb.exists(path)

    def raw_stream(self, path: str) -> bytes:
        if path in self._changes:
            v = self._changes[path]
            if v is None:
                raise KeyError(path)
            return v
        return self.cfb.read(path)

    def stream(self, path: str, *, decompress: bool | None = None) -> bytes:
        """Read a stream; DocInfo/BodyText/ViewText are decompressed when the file is."""
        raw = self.raw_stream(path)
        if decompress is None:
            decompress = self._is_compressed(path)
        return inflate(raw) if decompress else raw

    def set_stream(self, path: str, data: bytes, *, compress: bool | None = None) -> None:
        """Replace (or add) a stream. ``data`` is the decompressed content."""
        if compress is None:
            compress = self._is_compressed(path)
        self._changes[path] = deflate(data) if compress else data

    def delete_stream(self, path: str) -> None:
        if not self.exists(path):
            raise KeyError(path)
        self._changes[path] = None

    def set_records(self, path: str, roots: list[Record]) -> None:
        """Serialize a record tree back into a (re-compressed) stream."""
        self.set_stream(path, serialize_records(flatten(roots)))

    # -- saving ---------------------------------------------------------------

    def to_bytes(self) -> bytes:
        """Serialize as a compound file. Unchanged streams keep their original bytes."""
        tree = from_compound_file(self.cfb)
        for path, raw in self._changes.items():
            _apply(tree, path, raw)
        return write_compound_file(tree)

    def save(self, path: str | Path) -> None:
        Path(path).write_bytes(self.to_bytes())

    def _section_names(self, storage: str) -> list[str]:
        found = []
        for name in self.streams():
            head, _, base = name.rpartition("/")
            m = _SECTION_RE.match(base)
            if head == storage and m:
                found.append((int(m.group(1)), name))
        return [name for _, name in sorted(found)]

    @property
    def section_streams(self) -> list[str]:
        if self.header.distribution:
            raise UnsupportedFileError("distribution (배포용) documents are not supported yet")
        return self._section_names("BodyText")

    # -- records --------------------------------------------------------------

    @cached_property
    def docinfo(self) -> list[Record]:
        return build_tree(parse_records(self.stream("DocInfo")))

    def section(self, index: int) -> list[Record]:
        return build_tree(parse_records(self.stream(self.section_streams[index])))

    def sections(self) -> list[list[Record]]:
        return [build_tree(parse_records(self.stream(s))) for s in self.section_streams]

    @property
    def preview_text(self) -> str | None:
        if not self.exists("PrvText"):
            return None
        return self.raw_stream("PrvText").decode("utf-16-le", "replace").rstrip("\0")


def _apply(root: Storage, path: str, raw: bytes | None) -> None:
    *dirs, name = [p for p in path.split("/") if p]
    node = root
    for d in dirs:
        nxt = node.get(d)
        if nxt is None:
            if raw is None:
                return
            nxt = Storage(d)
            node.children.append(nxt)
        if not isinstance(nxt, Storage):
            raise ValueError(f"{d!r} in {path!r} is a stream, not a storage")
        node = nxt
    existing = node.get(name)
    if existing is not None:
        node.children.remove(existing)
    if raw is not None:
        node.children.append(Stream(name, raw))
