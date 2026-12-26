"""Custom-wallpaper media preparation (wave 25).

WhatsApp media encryption derives per-file keys from a random 32-byte
mediaKey with HKDF-SHA256, using a per-media-type info string, then
AES-256-CBC + truncated HMAC.  For chat wallpapers the task spec
gives the info string as ``Chat Wallpaper`` and the upload as
``mms/image`` (fork helpers name the media type
``chat-wallpaper-image``).  Both are constants here, labelled
unverified-live: if a capture shows the fuller
``WhatsApp Chat Wallpaper Keys`` form, one constant changes.

Stdlib only: HKDF is implemented over hmac/hashlib (RFC 5869).
AES is *not* in the stdlib, so real encryption belongs to the bridge
route that uploads; this module provides key derivation, descriptor
assembly and a clearly-labelled fake upload transport for tests.
The fake's "ciphertext" is a keystream XOR -- it proves plumbing,
hashes and descriptor shape, and must never be sent to WhatsApp.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass
from typing import Protocol

from .models import CustomImage, TransportError, ValidationError, validate_dim

# Media-type constants (provenance: task spec; fork READMEs agree on
# the chat-wallpaper-image media type name).  UNVERIFIED live.
HKDF_INFO_CHAT_WALLPAPER = b"Chat Wallpaper"
HKDF_INFO_CHAT_WALLPAPER_ALT = b"WhatsApp Chat Wallpaper Keys"
MEDIA_TYPE_CHAT_WALLPAPER = "chat-wallpaper-image"
MMS_TYPE_IMAGE = "image"          # mms/image upload class
MEDIA_KEY_BYTES = 32
# WhatsApp media key expansion layout: iv | cipher key | mac key | ref key
EXPANDED_KEY_BYTES = 112
_IV, _CIPHER, _MAC, _REF = 16, 32, 32, 32

MAX_WALLPAPER_BYTES = 16 * 1024 * 1024  # sanity cap, not a WA limit claim


def hkdf_sha256(ikm: bytes, *, info: bytes = b"", salt: bytes | None = None,
                length: int = 32) -> bytes:
    """RFC 5869 HKDF over SHA-256 (extract + expand)."""
    if length <= 0 or length > 255 * 32:
        raise ValidationError(f"HKDF length out of range: {length}")
    if salt is None:
        salt = bytes(32)
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    out, block, counter = bytearray(), b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([counter]),
                         hashlib.sha256).digest()
        out += block
        counter += 1
    return bytes(out[:length])


@dataclass(frozen=True)
class WallpaperKeys:
    iv: bytes
    cipher_key: bytes
    mac_key: bytes
    ref_key: bytes

    def __repr__(self) -> str:
        return "WallpaperKeys(<redacted>)"


def derive_wallpaper_keys(media_key: bytes,
                          info: bytes = HKDF_INFO_CHAT_WALLPAPER
                          ) -> WallpaperKeys:
    """Expand a 32-byte mediaKey into iv/cipher/mac/ref keys."""
    if len(media_key) != MEDIA_KEY_BYTES:
        raise ValidationError(
            f"mediaKey must be {MEDIA_KEY_BYTES} bytes, got {len(media_key)}")
    expanded = hkdf_sha256(media_key, info=info, length=EXPANDED_KEY_BYTES)
    pos = 0
    parts = []
    for size in (_IV, _CIPHER, _MAC, _REF):
        parts.append(expanded[pos:pos + size])
        pos += size
    return WallpaperKeys(*parts)


class UploadTransport(Protocol):
    """Injected media upload: returns the CDN directPath."""

    def upload(self, ciphertext: bytes, *, media_type: str,
               mms_type: str) -> str:
        ...


class FakeUploadTransport:
    """Deterministic in-memory upload for tests.  No network, ever."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.uploads: list[dict] = []

    def upload(self, ciphertext: bytes, *, media_type: str,
               mms_type: str) -> str:
        if self.fail:
            raise TransportError("fake upload failed", retryable=True)
        digest = hashlib.sha256(ciphertext).hexdigest()
        self.uploads.append({"bytes": len(ciphertext),
                             "media_type": media_type,
                             "mms_type": mms_type,
                             "sha256": digest})
        return f"/v/t62.7118-24/{digest[:24]}_n.enc"


def _fake_encrypt(plaintext: bytes, keys: WallpaperKeys) -> bytes:
    """TEST-ONLY stand-in for AES-CBC+HMAC: keystream XOR + MAC tail.

    Shape-compatible (ciphertext || 10-byte truncated MAC, matching
    WhatsApp's media framing) but cryptographically not WhatsApp's
    scheme.  The real bridge route encrypts; see docs."""
    stream = hkdf_sha256(keys.cipher_key, info=b"nomorals-fake-wallpaper",
                         salt=keys.iv, length=max(32, len(plaintext)))
    cipher = bytes(p ^ stream[i] for i, p in enumerate(plaintext))
    mac = hmac.new(keys.mac_key, keys.iv + cipher,
                   hashlib.sha256).digest()[:10]
    return cipher + mac


def prepare_custom_image(plaintext: bytes, transport: UploadTransport, *,
                         media_key: bytes | None = None,
                         dim: float | None = None,
                         encrypt=None) -> CustomImage:
    """Hash, (fake-)encrypt, upload and build the descriptor.

    ``encrypt(plaintext, keys) -> bytes`` lets the real bridge inject
    AES-CBC+HMAC; the default is the labelled fake.  A transport
    failure raises TransportError and no descriptor is produced."""
    if not isinstance(plaintext, (bytes, bytearray)):
        raise ValidationError("wallpaper image must be bytes")
    if media_key is not None and not isinstance(
            media_key, (bytes, bytearray)):
        raise ValidationError("media key must be bytes")
    if not plaintext:
        raise ValidationError("wallpaper image is empty")
    if len(plaintext) > MAX_WALLPAPER_BYTES:
        raise ValidationError(
            f"wallpaper image {len(plaintext)}B exceeds sanity cap "
            f"{MAX_WALLPAPER_BYTES}B")
    if dim is not None:
        dim = validate_dim(dim)
    key = media_key if media_key is not None else os.urandom(MEDIA_KEY_BYTES)
    keys = derive_wallpaper_keys(key)
    ciphertext = (encrypt or _fake_encrypt)(plaintext, keys)
    direct_path = transport.upload(
        ciphertext, media_type=MEDIA_TYPE_CHAT_WALLPAPER,
        mms_type=MMS_TYPE_IMAGE)
    return CustomImage(
        direct_path=direct_path,
        media_key=key,
        file_enc_sha256=hashlib.sha256(ciphertext).digest(),
        file_sha256=hashlib.sha256(plaintext).digest(),
        dim_level=dim)
