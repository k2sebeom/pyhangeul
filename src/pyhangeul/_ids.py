"""Instance ids for new objects: random-looking (as Hancom's), but reproducible.

Each document draws from its own generator seeded with the bytes it was opened from, so
the same script on the same input always writes the same file.
"""

from __future__ import annotations

import random
import zlib


class IdSource:
    def __init__(self, data: bytes):
        self._rng = random.Random(zlib.crc32(data))

    def next(self) -> int:
        """A non-zero 31-bit id (Hancom's are in this range)."""
        return self._rng.randint(0x10000000, 0x7FFFFFFF)
