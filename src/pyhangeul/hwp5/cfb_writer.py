"""Compound File Binary (OLE2) writer — version 3, 512-byte sectors.

This is the layout Hancom Office itself writes. Streams smaller than 4096
bytes go to the mini stream (64-byte sectors) as the spec requires.

Each storage's children form a red-black tree ordered by CFB name order
(UTF-16 length first, then case-insensitive code units). We build a balanced
tree from the sorted names and colour it so the red-black invariants hold.
"""

from __future__ import annotations

import itertools
import struct
from dataclasses import dataclass, field

from .cfb import (
    DIFSECT,
    ENDOFCHAIN,
    FATSECT,
    FREESECT,
    NOSTREAM,
    SIGNATURE,
    TYPE_ROOT,
    TYPE_STORAGE,
    TYPE_STREAM,
    CompoundFile,
    DirEntry,
)

SECTOR = 512
MINI_SECTOR = 64
MINI_CUTOFF = 4096
RED, BLACK = 0, 1
_PER_FAT = SECTOR // 4  # 128 entries per FAT sector
_HEADER_DIFAT = 109


@dataclass
class Stream:
    name: str
    data: bytes


@dataclass
class Storage:
    name: str
    children: list[Stream | Storage] = field(default_factory=list)
    clsid: bytes = b"\0" * 16
    state: int = 0
    ctime: int = 0
    mtime: int = 0

    def get(self, name: str) -> Stream | Storage | None:
        return next((c for c in self.children if c.name == name), None)


def name_key(name: str) -> tuple[int, bytes]:
    """CFB directory ordering: shorter names first, then upper-cased code units."""
    u = name.upper().encode("utf-16-be")
    return (len(u), u)


def _check_name(name: str) -> None:
    if not name or len(name.encode("utf-16-le")) > 62:
        raise ValueError(f"CFB entry name must be 1-31 UTF-16 units: {name!r}")
    if any(c in name for c in "/\\:!"):
        raise ValueError(f"CFB entry name contains an illegal character: {name!r}")


def from_compound_file(cf: CompoundFile) -> Storage:
    """Snapshot a parsed compound file as a writable tree (stream data included)."""

    def conv(e: DirEntry) -> Stream | Storage:
        if e.is_stream:
            return Stream(e.name, cf.read("/".join(e.path)))
        return Storage(e.name, [conv(c) for c in e.children], e.clsid, e.state, e.ctime, e.mtime)

    r = cf.root
    return Storage(r.name, [conv(c) for c in r.children], r.clsid, r.state, r.ctime, r.mtime)


@dataclass
class _Node:
    name: str
    type: int
    obj: Stream | Storage
    left: int = NOSTREAM
    right: int = NOSTREAM
    child: int = NOSTREAM
    color: int = BLACK
    start: int = ENDOFCHAIN
    size: int = 0


def _build_directory(root: Storage) -> list[_Node]:
    nodes = [_Node(root.name or "Root Entry", TYPE_ROOT, root)]

    def add_children(parent: _Node, storage: Storage) -> None:
        kids = sorted(storage.children, key=lambda c: name_key(c.name))
        for a, b in itertools.pairwise(kids):
            if name_key(a.name) == name_key(b.name):
                raise ValueError(f"duplicate CFB entry name {b.name!r} in {storage.name!r}")
        ids = []
        for k in kids:
            _check_name(k.name)
            ids.append(len(nodes))
            nodes.append(_Node(k.name, TYPE_STREAM if isinstance(k, Stream) else TYPE_STORAGE, k))
        if ids:
            parent.child = _balanced(nodes, ids)
        for i in ids:
            if isinstance(nodes[i].obj, Storage):
                add_children(nodes[i], nodes[i].obj)

    add_children(nodes[0], root)
    return nodes


def _balanced(nodes: list[_Node], ids: list[int]) -> int:
    """Link ``ids`` (sorted) as a balanced BST; colour the deepest partial level red."""
    height = len(ids).bit_length()  # levels in a middle-split tree
    perfect = len(ids) == (1 << height) - 1

    def build(lo: int, hi: int, depth: int) -> int:
        if lo >= hi:
            return NOSTREAM
        mid = (lo + hi) // 2
        n = nodes[ids[mid]]
        n.left = build(lo, mid, depth + 1)
        n.right = build(mid + 1, hi, depth + 1)
        n.color = RED if (not perfect and depth == height - 1) else BLACK
        return ids[mid]

    return build(0, len(ids), 0)


def _sectors(n_bytes: int, size: int) -> int:
    return (n_bytes + size - 1) // size


def write_compound_file(root: Storage) -> bytes:
    nodes = _build_directory(root)

    # 1. mini stream
    mini_parts: list[bytes] = []
    minifat: list[int] = []
    big: list[_Node] = []
    for n in nodes:
        if n.type != TYPE_STREAM:
            continue
        data = n.obj.data
        n.size = len(data)
        if n.size == 0:
            n.start = ENDOFCHAIN
        elif n.size < MINI_CUTOFF:
            count = _sectors(n.size, MINI_SECTOR)
            n.start = len(minifat)
            minifat.extend(range(n.start + 1, n.start + count))
            minifat.append(ENDOFCHAIN)
            mini_parts.append(data.ljust(count * MINI_SECTOR, b"\0"))
        else:
            big.append(n)
    ministream = b"".join(mini_parts)

    # 2. sector budget
    big_counts = [_sectors(n.size, SECTOR) for n in big]
    mini_count = _sectors(len(ministream), SECTOR)
    minifat_count = _sectors(len(minifat) * 4, SECTOR)
    dir_count = _sectors(len(nodes) * 128, SECTOR)
    data_count = sum(big_counts) + mini_count + minifat_count + dir_count
    fat_count = difat_count = 0
    while True:
        need_fat = _sectors((data_count + fat_count + difat_count) * 4, SECTOR)
        need_difat = max(0, _sectors((need_fat - _HEADER_DIFAT) * 4, SECTOR - 4))
        if (need_fat, need_difat) == (fat_count, difat_count):
            break
        fat_count, difat_count = need_fat, need_difat

    fat: list[int] = []
    body: list[bytes] = []

    def alloc(data: bytes, count: int) -> int:
        start = len(fat)
        fat.extend(range(start + 1, start + count))
        fat.append(ENDOFCHAIN)
        body.append(data.ljust(count * SECTOR, b"\0"))
        return start

    for n, cnt in zip(big, big_counts, strict=True):
        n.start = alloc(n.obj.data, cnt)
    root_node = nodes[0]
    if ministream:
        root_node.start = alloc(ministream, mini_count)
        root_node.size = len(ministream)
    first_minifat = ENDOFCHAIN
    if minifat:
        raw = struct.pack(f"<{len(minifat)}I", *minifat)
        raw += struct.pack("<I", FREESECT) * (minifat_count * _PER_FAT - len(minifat))
        first_minifat = alloc(raw, minifat_count)
    first_dir = alloc(_dir_bytes(nodes, dir_count), dir_count)

    fat_sids = list(range(len(fat), len(fat) + fat_count))
    fat.extend([FATSECT] * fat_count)
    difat_sids = list(range(len(fat), len(fat) + difat_count))
    fat.extend([DIFSECT] * difat_count)
    fat.extend([FREESECT] * (fat_count * _PER_FAT - len(fat)))
    body.append(struct.pack(f"<{len(fat)}I", *fat))

    # DIFAT sectors: 127 FAT sector ids + pointer to the next DIFAT sector.
    rest = fat_sids[_HEADER_DIFAT:]
    for i, sid in enumerate(difat_sids):
        chunk = rest[i * 127 : (i + 1) * 127]
        chunk += [FREESECT] * (127 - len(chunk))
        nxt = difat_sids[i + 1] if i + 1 < len(difat_sids) else ENDOFCHAIN
        body.append(struct.pack("<128I", *chunk, nxt))
        del sid

    header_difat = fat_sids[:_HEADER_DIFAT]
    header_difat += [FREESECT] * (_HEADER_DIFAT - len(header_difat))
    header = SIGNATURE + b"\0" * 16
    header += struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 6
    header += struct.pack(
        "<9I",
        0,  # number of directory sectors (must be 0 in v3)
        fat_count,
        first_dir,
        0,
        MINI_CUTOFF,
        first_minifat,
        minifat_count,
        difat_sids[0] if difat_sids else ENDOFCHAIN,
        difat_count,
    )
    header += struct.pack(f"<{_HEADER_DIFAT}I", *header_difat)
    assert len(header) == SECTOR
    return header + b"".join(body)


def _dir_bytes(nodes: list[_Node], dir_count: int) -> bytes:
    out = []
    for n in nodes:
        name = n.name.encode("utf-16-le") + b"\0\0"
        if isinstance(n.obj, Storage):
            clsid, state, ctime, mtime = n.obj.clsid, n.obj.state, n.obj.ctime, n.obj.mtime
        else:
            clsid, state, ctime, mtime = b"\0" * 16, 0, 0, 0
        start = n.start
        if n.type == TYPE_STORAGE:
            start = 0
        out.append(
            name.ljust(64, b"\0")
            + struct.pack("<HBB3I", len(name), n.type, n.color, n.left, n.right, n.child)
            + clsid.ljust(16, b"\0")[:16]
            + struct.pack("<IQQIQ", state, ctime, mtime, start, n.size)
        )
    empty = b"\0" * 64 + struct.pack("<HBB3I", 0, 0, 0, NOSTREAM, NOSTREAM, NOSTREAM)
    empty += b"\0" * 16 + struct.pack("<IQQIQ", 0, 0, 0, 0, 0)
    out.extend([empty] * (dir_count * SECTOR // 128 - len(nodes)))
    return b"".join(out)
