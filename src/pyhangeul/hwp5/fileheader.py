"""The 256-byte ``FileHeader`` stream."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntFlag

from ..errors import InvalidFileError

SIGNATURE = b"HWP Document File"
SIZE = 256


class Flags(IntFlag):
    COMPRESSED = 1 << 0
    PASSWORD = 1 << 1
    DISTRIBUTION = 1 << 2
    SCRIPT = 1 << 3
    DRM = 1 << 4
    XML_TEMPLATE = 1 << 5
    HISTORY = 1 << 6
    SIGNATURE = 1 << 7
    CERT_ENCRYPTED = 1 << 8
    SIGNATURE_SPARE = 1 << 9
    CERT_DRM = 1 << 10
    CCL = 1 << 11
    MOBILE = 1 << 12
    PRIVACY = 1 << 13
    TRACK_CHANGES = 1 << 14
    KOGL = 1 << 15
    VIDEO = 1 << 16
    TOC_FIELD = 1 << 17


@dataclass(frozen=True, order=True)
class Version:
    major: int
    minor: int
    micro: int
    build: int

    @classmethod
    def from_int(cls, v: int) -> Version:
        return cls((v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)

    def to_int(self) -> int:
        return (self.major << 24) | (self.minor << 16) | (self.micro << 8) | self.build

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.micro}.{self.build}"


@dataclass
class FileHeader:
    version: Version
    flags: Flags
    license_flags: int
    encrypt_version: int
    kogl_country: int
    raw: bytes  # the full 256 bytes, kept for lossless rewrite

    @classmethod
    def parse(cls, data: bytes) -> FileHeader:
        if len(data) < 40 or not data.startswith(SIGNATURE):
            raise InvalidFileError("not an HWP 5 document (bad FileHeader signature)")
        data = data[:SIZE].ljust(SIZE, b"\0")
        ver, flags, lic, enc = struct.unpack_from("<4I", data, 32)
        return cls(Version.from_int(ver), Flags(flags), lic, enc, data[48], data)

    @property
    def compressed(self) -> bool:
        return Flags.COMPRESSED in self.flags

    @property
    def password_protected(self) -> bool:
        return Flags.PASSWORD in self.flags

    @property
    def distribution(self) -> bool:
        return Flags.DISTRIBUTION in self.flags
