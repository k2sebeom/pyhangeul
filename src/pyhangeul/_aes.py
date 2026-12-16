"""AES-128 in ECB mode (FIPS-197), standard library only: HWP 5 distribution documents
(배포용 문서) encrypt their ``ViewText`` sections with it. Table-driven; decryption is what
pyhangeul needs, encryption is here for tests."""

from __future__ import annotations

import struct


def _xtime(a: int) -> int:
    a <<= 1
    return (a ^ 0x11B) if a & 0x100 else a


def _mul(a: int, b: int) -> int:
    out = 0
    while b:
        if b & 1:
            out ^= a
        a, b = _xtime(a), b >> 1
    return out


def _sbox() -> tuple[list[int], list[int]]:
    sbox, inv = [0] * 256, [0] * 256
    for x in range(256):
        # multiplicative inverse in GF(2^8), then the affine transform
        y = next((c for c in range(1, 256) if _mul(x, c) == 1), 0) if x else 0
        s = y
        for _ in range(4):
            y = ((y << 1) | (y >> 7)) & 0xFF
            s ^= y
        s ^= 0x63
        sbox[x], inv[s] = s, x
    return sbox, inv


_S, _SI = _sbox()
_RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36]


def _tables(box: list[int], coeffs: tuple[int, int, int, int]) -> list[list[int]]:
    t0 = [
        (_mul(box[x], coeffs[0]) << 24)
        | (_mul(box[x], coeffs[1]) << 16)
        | (_mul(box[x], coeffs[2]) << 8)
        | _mul(box[x], coeffs[3])
        for x in range(256)
    ]
    out = [t0]
    for _ in range(3):
        prev = out[-1]
        out.append([((v >> 8) | (v << 24)) & 0xFFFFFFFF for v in prev])
    return out


_TE = _tables(_S, (2, 1, 1, 3))
_TD = _tables(_SI, (14, 9, 13, 11))


def _expand(key: bytes) -> list[int]:
    if len(key) != 16:
        raise ValueError("AES-128 needs a 16-byte key")
    w = list(struct.unpack(">4I", key))
    for i in range(4, 44):
        t = w[i - 1]
        if i % 4 == 0:
            t = ((t << 8) | (t >> 24)) & 0xFFFFFFFF
            t = (
                (_S[t >> 24] << 24)
                | (_S[(t >> 16) & 0xFF] << 16)
                | (_S[(t >> 8) & 0xFF] << 8)
                | _S[t & 0xFF]
            )
            t ^= _RCON[i // 4 - 1] << 24
        w.append(w[i - 4] ^ t)
    return w


def _inv_mix(v: int) -> int:
    t0, t1, t2, t3 = _TD
    return t0[_S[v >> 24]] ^ t1[_S[(v >> 16) & 0xFF]] ^ t2[_S[(v >> 8) & 0xFF]] ^ t3[_S[v & 0xFF]]


class _Key:
    def __init__(self, key: bytes):
        w = _expand(key)
        self.enc = [w[4 * r : 4 * r + 4] for r in range(11)]
        # equivalent inverse cipher: middle round keys go through InvMixColumns
        middle = [[_inv_mix(v) for v in self.enc[r]] for r in range(9, 0, -1)]
        self.dec = [self.enc[10], *middle, self.enc[0]]


def _round(a, b, c, d, k, t, inverse):
    t0, t1, t2, t3 = t
    if inverse:  # InvShiftRows takes the bytes from the columns to the left
        a, b, c, d = (
            t0[a >> 24] ^ t1[(d >> 16) & 0xFF] ^ t2[(c >> 8) & 0xFF] ^ t3[b & 0xFF] ^ k[0],
            t0[b >> 24] ^ t1[(a >> 16) & 0xFF] ^ t2[(d >> 8) & 0xFF] ^ t3[c & 0xFF] ^ k[1],
            t0[c >> 24] ^ t1[(b >> 16) & 0xFF] ^ t2[(a >> 8) & 0xFF] ^ t3[d & 0xFF] ^ k[2],
            t0[d >> 24] ^ t1[(c >> 16) & 0xFF] ^ t2[(b >> 8) & 0xFF] ^ t3[a & 0xFF] ^ k[3],
        )
        return a, b, c, d
    return (
        t0[a >> 24] ^ t1[(b >> 16) & 0xFF] ^ t2[(c >> 8) & 0xFF] ^ t3[d & 0xFF] ^ k[0],
        t0[b >> 24] ^ t1[(c >> 16) & 0xFF] ^ t2[(d >> 8) & 0xFF] ^ t3[a & 0xFF] ^ k[1],
        t0[c >> 24] ^ t1[(d >> 16) & 0xFF] ^ t2[(a >> 8) & 0xFF] ^ t3[b & 0xFF] ^ k[2],
        t0[d >> 24] ^ t1[(a >> 16) & 0xFF] ^ t2[(b >> 8) & 0xFF] ^ t3[c & 0xFF] ^ k[3],
    )


def _last(a, b, c, d, k, box, inverse):
    order = ((a, d, c, b), (b, a, d, c), (c, b, a, d), (d, c, b, a)) if inverse else (
        (a, b, c, d), (b, c, d, a), (c, d, a, b), (d, a, b, c)
    )  # fmt: skip
    words = [
        ((box[w >> 24] << 24) | (box[(x >> 16) & 0xFF] << 16) | (box[(y >> 8) & 0xFF] << 8)
         | box[z & 0xFF]) ^ k[i]
        for i, (w, x, y, z) in enumerate(order)
    ]  # fmt: skip
    return struct.pack(">4I", *words)


def _crypt(data: bytes, keys, t, box, inverse: bool) -> bytes:
    if len(data) % 16:
        raise ValueError("AES-ECB data must be a multiple of 16 bytes")
    out = []
    first, last = keys[0], keys[10]
    for a, b, c, d in struct.iter_unpack(">4I", data):
        a, b, c, d = a ^ first[0], b ^ first[1], c ^ first[2], d ^ first[3]
        for r in range(1, 10):
            a, b, c, d = _round(a, b, c, d, keys[r], t, inverse)
        out.append(_last(a, b, c, d, last, box, inverse))
    return b"".join(out)


def decrypt_ecb(key: bytes, data: bytes) -> bytes:
    """``data`` (a multiple of 16 bytes) decrypted with AES-128 ``key``, no padding removed."""
    return _crypt(data, _Key(key).dec, _TD, _SI, True)


def encrypt_ecb(key: bytes, data: bytes) -> bytes:
    """``data`` (a multiple of 16 bytes) encrypted with AES-128 ``key``."""
    return _crypt(data, _Key(key).enc, _TE, _S, False)
