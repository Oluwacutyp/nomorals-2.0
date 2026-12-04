"""Ed25519 signatures, pure stdlib (RFC 8032).

No new dependency: the repo has no asymmetric signing primitive
(``cryptography`` is an optional lazy import elsewhere and is not
installed in the test venv), and identity signing must work wherever
Devon runs. Extended twisted-Edwards coordinates, so signing and
verification need one modular inverse each instead of one per point
addition. Verified against the RFC 8032 section 7.1 test vectors in
tests/test_agent_identity_trust.py — if those vectors pass, the math
is right; no other proof is offered or needed.
"""

from __future__ import annotations

import hashlib
import secrets

__all__ = [
    "generate_seed",
    "public_key_from_seed",
    "sign",
    "verify",
]

_Q = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _Q - 2, _Q)) % _Q
_I = pow(2, (_Q - 1) // 4, _Q)


def _xrecover(y: int) -> int:
    """Recover the x-coordinate for a given y on the curve."""
    xx = (y * y - 1) * pow(_D * y * y + 1, _Q - 2, _Q) % _Q
    x = pow(xx, (_Q + 3) // 8, _Q)
    if (x * x - xx) % _Q != 0:
        x = x * _I % _Q
    if (x * x - xx) % _Q != 0:
        raise ValueError("not a curve point")
    if x % 2 != 0:
        x = _Q - x
    return x


# Base point, extended coordinates (X, Y, T, Z) with x = X/Z, y = Y/Z.
_BY = 4 * pow(5, _Q - 2, _Q) % _Q
_BX = _xrecover(_BY)
_BASE = (_BX, _BY, _BX * _BY % _Q, 1)


def _point_add(p: tuple[int, int, int, int],
               q: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, t1, z1 = p
    x2, y2, t2, z2 = q
    a = (y1 - x1) * (y2 - x2) % _Q
    b = (y1 + x1) * (y2 + x2) % _Q
    c = 2 * _D * t1 * t2 % _Q
    d = 2 * z1 * z2 % _Q
    e = (b - a) % _Q
    f = (d - c) % _Q
    g = (d + c) % _Q
    h = (b + a) % _Q
    return (e * f % _Q, g * h % _Q, e * h % _Q, f * g % _Q)


def _point_double(p: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, _, z1 = p
    a = x1 * x1 % _Q
    b = y1 * y1 % _Q
    c = 2 * z1 * z1 % _Q
    d = (-a) % _Q  # curve parameter a = -1
    e = ((x1 + y1) * (x1 + y1) - a - b) % _Q
    g = (d + b) % _Q
    f = (g - c) % _Q
    h = (d - b) % _Q
    return (e * f % _Q, g * h % _Q, e * h % _Q, f * g % _Q)


def _scalarmult(p: tuple[int, int, int, int],
                e: int) -> tuple[int, int, int, int]:
    if e == 0:
        return (0, 1, 0, 1)
    bits = bin(e)[3:]  # skip "0b" and the top bit
    result = p
    for bit in bits:
        result = _point_double(result)
        if bit == "1":
            result = _point_add(result, p)
    return result


def _encode_point(p: tuple[int, int, int, int]) -> bytes:
    x, y, _, z = p
    inv_z = pow(z, _Q - 2, _Q)
    x_affine = x * inv_z % _Q
    y_affine = y * inv_z % _Q
    bits = y_affine | ((x_affine & 1) << 255)
    return bits.to_bytes(32, "little")


def _decode_point(data: bytes) -> tuple[int, int, int, int]:
    if len(data) != 32:
        raise ValueError("point must be 32 bytes")
    y = int.from_bytes(data, "little") & ((1 << 255) - 1)
    if y >= _Q:
        raise ValueError("non-canonical y")
    x = _xrecover(y)
    if (int.from_bytes(data, "little") >> 255) & 1:
        x = _Q - x
    return (x, y, x * y % _Q, 1)


def _clamp(digest: bytes) -> int:
    h = bytearray(digest[:32])
    h[0] &= 248
    h[31] &= 127
    h[31] |= 64
    return int.from_bytes(h, "little")


def generate_seed() -> bytes:
    """A fresh 32-byte Ed25519 seed."""
    return secrets.token_bytes(32)


def public_key_from_seed(seed: bytes) -> bytes:
    """The 32-byte public key for a 32-byte seed."""
    if len(seed) != 32:
        raise ValueError("seed must be 32 bytes")
    digest = hashlib.sha512(seed).digest()
    a = _clamp(digest)
    return _encode_point(_scalarmult(_BASE, a))


def sign(seed: bytes, message: bytes) -> bytes:
    """Deterministic Ed25519 signature (64 bytes) for a message."""
    if len(seed) != 32:
        raise ValueError("seed must be 32 bytes")
    digest = hashlib.sha512(seed).digest()
    a = _clamp(digest)
    prefix = digest[32:]
    r = int.from_bytes(
        hashlib.sha512(prefix + message).digest(), "little") % _L
    big_r = _scalarmult(_BASE, r)
    encoded_r = _encode_point(big_r)
    big_a = _encode_point(_scalarmult(_BASE, a))
    k = int.from_bytes(
        hashlib.sha512(encoded_r + big_a + message).digest(),
        "little") % _L
    s = (r + k * a) % _L
    return encoded_r + s.to_bytes(32, "little")


def verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """True when the signature is valid for the key and message."""
    try:
        if len(public_key) != 32 or len(signature) != 64:
            return False
        s = int.from_bytes(signature[32:], "little")
        if s >= _L:
            return False
        big_a = _decode_point(public_key)
        big_r = _decode_point(signature[:32])
        k = int.from_bytes(
            hashlib.sha512(signature[:32] + public_key + message).digest(),
            "little") % _L
        left = _scalarmult(_BASE, s)
        right = _point_add(big_r, _scalarmult(big_a, k))
        lx, ly, _, lz = left
        rx, ry, _, rz = right
        return (lx * rz - rx * lz) % _Q == 0 and (ly * rz - ry * lz) % _Q == 0
    except ValueError:
        return False
