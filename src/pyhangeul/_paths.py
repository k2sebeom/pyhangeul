"""Checks on the file names pyhangeul writes to."""

from __future__ import annotations

import os
from os import PathLike
from pathlib import Path


def target_suffix(path: str | PathLike[str], allowed: tuple[str, ...], caller: str) -> str:
    """The extension of ``path`` (lower case) if it is one of ``allowed``, else ValueError.

    Explorer, mail clients and Hancom judge a file by its extension, so a name without one
    of the allowed extensions (``.txt``, ``.pdf``, no extension at all) is refused rather
    than written with the wrong content (#68, #95). Case does not matter (``.HWP``)."""
    suffix = Path(path).suffix.lower()
    if suffix not in allowed:
        names = " or ".join(allowed)
        raise ValueError(f"{caller}: use a {names} file name, not {suffix or os.fspath(path)!r}")
    return suffix


def refuse_same_file(source: object, target: str | PathLike[str], caller: str) -> None:
    """ValueError if ``source`` is a path naming the existing file ``target``: writing
    there would replace the original with the result."""
    if not isinstance(source, (str, PathLike)):
        return
    try:
        same = os.path.samefile(source, target)
    except OSError:  # either does not exist
        return
    if same:
        raise ValueError(f"{caller}: the target is the source file {os.fspath(target)!r}")
