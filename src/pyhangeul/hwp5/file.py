"""Low-level access to an HWP 5.0 file: streams, decompression, record trees."""

from __future__ import annotations

import re
import struct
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


def _msvc_rand(seed: int):
    """The C runtime's ``rand()`` after ``srand(seed)`` (what Hancom scrambles with)."""
    while True:
        seed = (seed * 214013 + 2531011) & 0xFFFFFFFF
        yield (seed >> 16) & 0x7FFF


def distribution_key(data: bytes) -> bytes:
    """The AES-128 key of a distribution document's section from its 256-byte
    DISTRIBUTE_DOC_DATA record: XORed past the first four bytes (the seed) with bytes of
    ``rand()``, each repeated ``rand() % 16 + 1`` times; the key is 16 bytes at offset
    4 + (seed & 0xF) (HWP 5.0 spec, 배포용 문서)."""
    if len(data) != 256:
        raise InvalidFileError("distribution document data is not 256 bytes")
    rand = _msvc_rand(int.from_bytes(data[:4], "little"))
    out, value, left = bytearray(data), 0, 0
    for i in range(256):
        if left == 0:
            value, left = next(rand) & 0xFF, (next(rand) & 0xF) + 1
        if i >= 4:
            out[i] ^= value
        left -= 1
    at = 4 + (out[0] & 0xF)
    return bytes(out[at : at + 16])


def decrypt_view_text(raw: bytes) -> bytes:
    """A ``ViewText/Section*`` stream without its encryption: a DISTRIBUTE_DOC_DATA record
    (header + 256 bytes) holding the key, then the section, AES-128-ECB encrypted (still
    compressed if the document is)."""
    from .._aes import decrypt_ecb

    if len(raw) < 260:
        raise InvalidFileError("distribution section is too short")
    (header,) = struct.unpack_from("<I", raw)
    if header & 0x3FF != _DISTRIBUTE_DOC_DATA or header >> 20 != 256:
        raise InvalidFileError("distribution section does not start with its key record")
    body = raw[260:]
    body = body[: len(body) - len(body) % 16]
    plain = decrypt_ecb(distribution_key(raw[4:260]), body)
    pad = plain[-1] if plain else 0
    if 1 <= pad <= 16 and plain.endswith(bytes([pad]) * pad):
        plain = plain[:-pad]  # PKCS #7
    return plain


_DISTRIBUTE_DOC_DATA = 0x10 + 12  # HWPTAG_BEGIN + 12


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
        if self.header.distribution and path.startswith("ViewText/"):
            raw = decrypt_view_text(raw)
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
        if self.header.distribution:
            raise UnsupportedFileError(
                "distribution (배포용) documents are read-only: saving would drop their "
                "copy and print restrictions"
            )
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
        """The body sections: ``BodyText`` (a distribution document keeps its body,
        encrypted, in ``ViewText``; its BodyText holds a note for old readers)."""
        return self._section_names("ViewText" if self.header.distribution else "BodyText")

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
