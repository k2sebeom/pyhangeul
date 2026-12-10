"""Structural invariant checks for compound files.

Used as a tier-1 safety net: every file pyhangeul writes must pass, and the
checks are also run against Hancom-written files to make sure the rules match
what Hancom produces.
"""

from __future__ import annotations

import itertools

from .cfb import (
    DIFSECT,
    ENDOFCHAIN,
    FATSECT,
    MAXREGSECT,
    NOSTREAM,
    TYPE_EMPTY,
    TYPE_ROOT,
    TYPE_STORAGE,
    TYPE_STREAM,
    CompoundFile,
)
from .cfb_writer import BLACK, RED, name_key


def check_compound_file(data: bytes, *, strict_rb: bool = True) -> list[str]:
    """Return a list of problems (empty when the file is well-formed)."""
    problems: list[str] = []
    try:
        cf = CompoundFile(data)
    except Exception as e:  # reader already rejects most structural damage
        return [f"unreadable: {e}"]
    fat, ss = cf._fat, cf.sector_size
    owner: dict[int, str] = {}

    def claim(chain: list[int], what: str) -> None:
        for s in chain:
            if s in owner:
                problems.append(f"sector {s} used by both {owner[s]} and {what}")
            owner[s] = what

    # FAT / DIFAT sectors must be marked as such.
    fat_sids = [s for s in cf._header_difat if s <= MAXREGSECT]
    sid = cf._first_difat
    difat: list[int] = []
    while sid <= MAXREGSECT and sid not in difat:
        difat.append(sid)
        if sid < len(fat) and fat[sid] != DIFSECT:
            problems.append(f"DIFAT sector {sid} is not marked DIFSECT")
        raw = cf._sector(sid)
        vals = [int.from_bytes(raw[i : i + 4], "little") for i in range(0, ss, 4)]
        fat_sids.extend(v for v in vals[:-1] if v <= MAXREGSECT)
        sid = vals[-1]
    claim(difat, "DIFAT")
    for s in fat_sids:
        if s < len(fat) and fat[s] != FATSECT:
            problems.append(f"FAT sector {s} is not marked FATSECT")
    claim(fat_sids, "FAT")
    if cf._num_fat_sectors != len(fat) * 4 // ss:
        problems.append("header FAT sector count does not match DIFAT")

    claim(cf._chain(cf._first_dir, fat), "directory")
    if cf._first_minifat <= MAXREGSECT:
        mf_chain = cf._chain(cf._first_minifat, fat)
        claim(mf_chain, "MiniFAT")
        if len(mf_chain) != cf._num_minifat:
            problems.append("header MiniFAT sector count does not match its chain")

    root = cf.root
    if root.size:
        chain = cf._chain(root.start, fat)
        claim(chain, "mini stream")
        if len(chain) != -(-root.size // ss):
            problems.append("mini stream chain length does not match root size")

    mini_owner: dict[int, str] = {}
    entries = cf._entries
    for e in entries:
        if e.type != TYPE_STREAM:
            continue
        label = "/".join(e.path) or e.name
        if e.size == 0:
            continue
        if e.size < cf.mini_cutoff:
            chain = cf._chain(e.start, cf._minifat)
            want = -(-e.size // cf.mini_sector_size)
            for s in chain:
                if s in mini_owner:
                    problems.append(f"mini sector {s} used by {mini_owner[s]} and {label}")
                mini_owner[s] = label
                if (s + 1) * cf.mini_sector_size > root.size:
                    problems.append(f"{label}: mini sector {s} beyond mini stream")
        else:
            chain = cf._chain(e.start, fat)
            want = -(-e.size // ss)
            claim(chain, label)
        if len(chain) != want:
            problems.append(f"{label}: chain has {len(chain)} sectors, size needs {want}")

    for s, v in enumerate(fat):
        if s not in owner and v not in (0xFFFFFFFF,) and s < cf._num_sectors:
            problems.append(f"sector {s} is allocated ({v:#x}) but not owned by anything")
            break

    # Directory: every live entry reachable once; sibling trees ordered and red-black.
    reached = {0}
    for e in entries:
        if e.type not in (TYPE_STORAGE, TYPE_ROOT) or e.child == NOSTREAM:
            continue
        problems.extend(_check_siblings(entries, e.child, e.name, reached, strict_rb))
    for e in entries:
        if e.type != TYPE_EMPTY and e.sid not in reached:
            problems.append(f"directory entry {e.name!r} is not reachable")
        if e.type == TYPE_ROOT and e.sid != 0:
            problems.append("root entry is not entry 0")
    return problems


def _check_siblings(entries, top, parent, reached, strict_rb) -> list[str]:
    problems: list[str] = []
    order: list[str] = []

    def walk(sid: int, parent_red: bool) -> int:
        if sid == NOSTREAM:
            return 1
        e = entries[sid]
        reached.add(sid)
        red = e.color == RED
        if e.color not in (RED, BLACK):
            problems.append(f"{e.name!r}: invalid colour {e.color}")
        if red and parent_red and strict_rb:
            problems.append(f"{e.name!r}: red node with red parent")
        lh = walk(e.left, red)
        order.append(e.name)
        rh = walk(e.right, red)
        if lh != rh and strict_rb:
            problems.append(f"{e.name!r}: unequal black height ({lh} vs {rh})")
        return max(lh, rh) + (0 if red else 1)

    walk(top, False)
    keys = [name_key(n) for n in order]
    if any(a >= b for a, b in itertools.pairwise(keys)):
        problems.append(f"children of {parent!r} are not in CFB name order: {order}")
    return problems


__all__ = ["ENDOFCHAIN", "check_compound_file"]
