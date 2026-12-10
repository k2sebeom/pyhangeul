"""Pure-Python reader for Microsoft Compound File Binary (OLE2) containers.

Reference: [MS-CFB] https://learn.microsoft.com/openspecs/windows_protocols/ms-cfb/

Only reading is implemented here; the writer lives in a later milestone.
The reader is defensive: every sector chain is bounds- and cycle-checked so a
corrupted file raises :class:`InvalidFileError` instead of looping forever.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import InvalidFileError

SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

MAXREGSECT = 0xFFFFFFFA
DIFSECT = 0xFFFFFFFC
FATSECT = 0xFFFFFFFD
ENDOFCHAIN = 0xFFFFFFFE
FREESECT = 0xFFFFFFFF
NOSTREAM = 0xFFFFFFFF

TYPE_EMPTY = 0
TYPE_STORAGE = 1
TYPE_STREAM = 2
TYPE_ROOT = 5


@dataclass
class DirEntry:
    sid: int
    name: str
    type: int
    color: int
    left: int
    right: int
    child: int
    clsid: bytes
    state: int
    ctime: int
    mtime: int
    start: int
    size: int
    path: tuple[str, ...] = ()
    children: list[DirEntry] = field(default_factory=list, repr=False)

    @property
    def is_stream(self) -> bool:
        return self.type == TYPE_STREAM

    @property
    def is_storage(self) -> bool:
        return self.type in (TYPE_STORAGE, TYPE_ROOT)


class CompoundFile:
    """A read-only view of a compound file held fully in memory."""

    def __init__(self, data: bytes):
        self._data = data
        self._parse_header()
        self._fat = self._load_fat()
        self._entries = self._load_directory()
        self.root = self._entries[0]
        if self.root.type != TYPE_ROOT:
            raise InvalidFileError("CFB: first directory entry is not the root")
        self._minifat = self._load_minifat()
        self._ministream = self._read_chain(self.root.start, self.root.size, self._fat, big=True)
        self._build_tree()

    @classmethod
    def open(cls, path: str | Path) -> CompoundFile:
        return cls(Path(path).read_bytes())

    # -- header ---------------------------------------------------------------

    def _parse_header(self) -> None:
        d = self._data
        if len(d) < 512 or d[:8] != SIGNATURE:
            raise InvalidFileError("not a compound file (bad signature)")
        (
            self.minor_version,
            self.major_version,
            byte_order,
            sector_shift,
            mini_shift,
        ) = struct.unpack_from("<HHHHH", d, 24)
        if byte_order != 0xFFFE:
            raise InvalidFileError("CFB: bad byte order mark")
        if self.major_version not in (3, 4) or sector_shift not in (9, 12):
            raise InvalidFileError(
                f"CFB: unsupported version {self.major_version} / sector shift {sector_shift}"
            )
        self.sector_size = 1 << sector_shift
        self.mini_sector_size = 1 << mini_shift
        (
            self._num_dir_sectors,
            self._num_fat_sectors,
            self._first_dir,
            _transaction,
            self.mini_cutoff,
            self._first_minifat,
            self._num_minifat,
            self._first_difat,
            self._num_difat,
        ) = struct.unpack_from("<9I", d, 40)
        self._header_difat = list(struct.unpack_from("<109I", d, 76))
        # Number of full sectors available after the header.
        self._num_sectors = (len(d) - 1) // self.sector_size

    def _sector(self, sid: int) -> bytes:
        if sid > MAXREGSECT or sid >= self._num_sectors:
            raise InvalidFileError(f"CFB: sector {sid:#x} out of range")
        off = (sid + 1) * self.sector_size
        chunk = self._data[off : off + self.sector_size]
        if len(chunk) < self.sector_size:  # tolerate a truncated last sector
            chunk = chunk + b"\0" * (self.sector_size - len(chunk))
        return chunk

    # -- allocation tables ------------------------------------------------------

    def _load_fat(self) -> list[int]:
        fat_sids = [s for s in self._header_difat if s <= MAXREGSECT]
        sid, seen = self._first_difat, set()
        per = self.sector_size // 4 - 1
        while sid <= MAXREGSECT:
            if sid in seen:
                raise InvalidFileError("CFB: DIFAT chain loops")
            seen.add(sid)
            vals = struct.unpack(f"<{per + 1}I", self._sector(sid))
            fat_sids.extend(v for v in vals[:per] if v <= MAXREGSECT)
            sid = vals[per]
        fat_sids = fat_sids[: self._num_fat_sectors] if self._num_fat_sectors else fat_sids
        n = self.sector_size // 4
        fat: list[int] = []
        for s in fat_sids:
            fat.extend(struct.unpack(f"<{n}I", self._sector(s)))
        return fat

    def _chain(self, start: int, table: list[int]) -> list[int]:
        chain, seen, sid = [], set(), start
        while sid != ENDOFCHAIN:
            if sid > MAXREGSECT or sid >= len(table):
                raise InvalidFileError(f"CFB: broken sector chain at {sid:#x}")
            if sid in seen:
                raise InvalidFileError("CFB: sector chain loops")
            seen.add(sid)
            chain.append(sid)
            sid = table[sid]
        return chain

    def _read_chain(self, start: int, size: int, table: list[int], *, big: bool) -> bytes:
        if size == 0 or start == ENDOFCHAIN:
            return b""
        chain = self._chain(start, table)
        if big:
            buf = b"".join(self._sector(s) for s in chain)
        else:
            ms = self.mini_sector_size
            parts = []
            for s in chain:
                off = s * ms
                if off + ms > len(self._ministream):
                    raise InvalidFileError("CFB: mini sector outside the mini stream")
                parts.append(self._ministream[off : off + ms])
            buf = b"".join(parts)
        if len(buf) < size:
            raise InvalidFileError("CFB: stream is shorter than its declared size")
        return buf[:size]

    def _load_minifat(self) -> list[int]:
        if self._first_minifat > MAXREGSECT:
            return []
        raw = b"".join(self._sector(s) for s in self._chain(self._first_minifat, self._fat))
        return list(struct.unpack(f"<{len(raw) // 4}I", raw))

    # -- directory ------------------------------------------------------------

    def _load_directory(self) -> list[DirEntry]:
        raw = b"".join(self._sector(s) for s in self._chain(self._first_dir, self._fat))
        entries = []
        for i in range(len(raw) // 128):
            e = raw[i * 128 : (i + 1) * 128]
            name_len = struct.unpack_from("<H", e, 64)[0]
            name = e[: max(0, min(name_len, 64) - 2)].decode("utf-16-le", "replace")
            typ, color = e[66], e[67]
            left, right, child = struct.unpack_from("<3I", e, 68)
            clsid = e[80:96]
            state, ctime, mtime, start, size = struct.unpack_from("<IQQIQ", e, 96)
            if self.major_version == 3:
                size &= 0xFFFFFFFF  # high dword is undefined in v3 files
            entries.append(
                DirEntry(
                    i, name, typ, color, left, right, child, clsid, state, ctime, mtime, start, size
                )
            )
        if not entries:
            raise InvalidFileError("CFB: empty directory")
        return entries

    def _build_tree(self) -> None:
        visited: set[int] = set()

        def siblings(sid: int, out: list[DirEntry]) -> None:
            # In-order walk of the red-black tree that holds one storage's children.
            stack, cur = [], sid
            while stack or cur != NOSTREAM:
                while cur != NOSTREAM:
                    if cur >= len(self._entries) or cur in visited:
                        raise InvalidFileError("CFB: corrupt directory tree")
                    visited.add(cur)
                    stack.append(cur)
                    cur = self._entries[cur].left
                cur = stack.pop()
                out.append(self._entries[cur])
                cur = self._entries[cur].right

        def visit(entry: DirEntry) -> None:
            if entry.child == NOSTREAM:
                return
            siblings(entry.child, entry.children)
            for c in entry.children:
                c.path = (*entry.path, c.name)
                if c.is_storage:
                    visit(c)

        visited.add(0)
        visit(self.root)
        self._by_path = {e.path: e for e in self._walk(self.root)}

    def _walk(self, entry: DirEntry):
        for c in entry.children:
            yield c
            if c.is_storage:
                yield from self._walk(c)

    # -- public API -------------------------------------------------------------

    def entries(self) -> list[DirEntry]:
        """All streams and storages below the root, depth-first."""
        return list(self._walk(self.root))

    def streams(self) -> list[str]:
        return ["/".join(e.path) for e in self._walk(self.root) if e.is_stream]

    def find(self, path: str) -> DirEntry | None:
        return self._by_path.get(tuple(p for p in path.split("/") if p))

    def exists(self, path: str) -> bool:
        return self.find(path) is not None

    def read(self, path: str) -> bytes:
        e = self.find(path)
        if e is None or not e.is_stream:
            raise KeyError(path)
        if e.size < self.mini_cutoff:
            return self._read_chain(e.start, e.size, self._minifat, big=False)
        return self._read_chain(e.start, e.size, self._fat, big=True)
