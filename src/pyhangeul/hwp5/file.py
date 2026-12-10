"""Low-level access to an HWP 5.0 file: streams, decompression, record trees."""

from __future__ import annotations

import re
import zlib
from functools import cached_property
from pathlib import Path

from ..errors import InvalidFileError, UnsupportedFileError
from .cfb import CompoundFile
from .fileheader import FileHeader
from .records import Record, build_tree, parse_records

_SECTION_RE = re.compile(r"^Section(\d+)$")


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
        self.cfb = CompoundFile(data)
        if not self.cfb.exists("FileHeader"):
            raise InvalidFileError("compound file has no FileHeader stream (not HWP 5)")
        self.header = FileHeader.parse(self.cfb.read("FileHeader"))
        if self.header.password_protected:
            raise UnsupportedFileError("password-protected HWP documents are not supported")

    @classmethod
    def open(cls, path: str | Path) -> Hwp5File:
        return cls(Path(path).read_bytes())

    # -- streams --------------------------------------------------------------

    def stream(self, path: str, *, decompress: bool | None = None) -> bytes:
        """Read a stream; DocInfo/BodyText/ViewText are decompressed when the file is."""
        raw = self.cfb.read(path)
        if decompress is None:
            decompress = self.header.compressed and path.split("/")[0] in (
                "DocInfo",
                "BodyText",
                "ViewText",
            )
        return inflate(raw) if decompress else raw

    def _section_names(self, storage: str) -> list[str]:
        e = self.cfb.find(storage)
        if e is None:
            return []
        found = []
        for c in e.children:
            m = _SECTION_RE.match(c.name)
            if m and c.is_stream:
                found.append((int(m.group(1)), c.name))
        return [f"{storage}/{name}" for _, name in sorted(found)]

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
        if not self.cfb.exists("PrvText"):
            return None
        return self.cfb.read("PrvText").decode("utf-16-le", "replace").rstrip("\0")
