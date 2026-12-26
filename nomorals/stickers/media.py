"""Media sniffing: format + animated/lottie metadata from raw bytes.

Dependency-free header parsing only -- bounded reads, no decoding.
Animated detection: WebP ``ANIM`` chunk, APNG ``acTL``, GIF frame
count, Lottie JSON (``v/fr/ip/op/layers``), TGS (gzipped Lottie).
"""
from __future__ import annotations

import gzip
import json
import struct

from .models import MediaMeta

_MIME = {
    "webp": "image/webp", "png": "image/png", "gif": "image/gif",
    "jpeg": "image/jpeg", "lottie": "application/json",
    "tgs": "application/x-tgsticker", "unknown": "application/octet-stream",
}


def _meta(fmt: str, **kw) -> MediaMeta:
    return MediaMeta(format=fmt, mime=_MIME[fmt], **kw)


def _webp(data: bytes) -> MediaMeta:
    animated = b"ANIM" in data[:4096]
    width = height = None
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        animated = animated or bool(data[20] & 0x02)
    elif chunk == b"VP8L" and len(data) >= 25:
        bits = int.from_bytes(data[21:25], "little")
        width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    elif chunk == b"VP8 " and len(data) >= 30:
        width = struct.unpack_from("<H", data, 26)[0] & 0x3FFF
        height = struct.unpack_from("<H", data, 28)[0] & 0x3FFF
    return _meta("webp", animated=animated, width=width, height=height)


def _png(data: bytes) -> MediaMeta:
    width = height = None
    if len(data) >= 24:
        width, height = struct.unpack_from(">II", data, 16)
    frames = None
    idx = data.find(b"acTL")
    if idx != -1 and idx + 8 <= len(data):
        frames = struct.unpack_from(">I", data, idx + 4)[0]
    return _meta("png", animated=frames is not None, width=width,
                 height=height, frame_count=frames)


def _gif(data: bytes) -> MediaMeta:
    width = height = None
    if len(data) >= 10:
        width, height = struct.unpack_from("<HH", data, 6)
    frames = data.count(b"\x21\xf9")  # graphic control extensions
    return _meta("gif", animated=frames > 1, width=width, height=height,
                 frame_count=frames or None)


def _lottie_obj(obj: object) -> MediaMeta | None:
    if not isinstance(obj, dict):
        return None
    if not {"v", "fr", "ip", "op", "layers"} <= obj.keys():
        return None
    try:
        if any(isinstance(obj[k], bool) for k in ("fr", "ip", "op")):
            return None
        fr, ip, op = float(obj["fr"]), float(obj["ip"]), float(obj["op"])
        if fr <= 0 or op < ip:
            return None
    except (TypeError, ValueError):
        return None
    frames = int(op - ip)
    return _meta("lottie", animated=frames > 1,
                 width=obj.get("w") if isinstance(obj.get("w"), int)
                 and not isinstance(obj.get("w"), bool) else None,
                 height=obj.get("h") if isinstance(obj.get("h"), int)
                 and not isinstance(obj.get("h"), bool) else None,
                 frame_rate=fr, frame_count=frames,
                 duration_s=(frames / fr if fr else None))


def sniff(data: bytes) -> MediaMeta:
    """Best-effort metadata; unknown bytes are stored as ``unknown``
    rather than rejected -- the department stores what users save."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("sniff needs bytes")
    data = bytes(data)
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp(data)
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return _png(data)
    if data.startswith((b"GIF87a", b"GIF89a")):
        return _gif(data)
    if data.startswith(b"\xff\xd8\xff"):
        return _meta("jpeg")
    if data.startswith(b"\x1f\x8b"):
        try:
            raw = gzip.decompress(data[: 4 * 1024 * 1024])
            inner = _lottie_obj(json.loads(raw))
            if inner is not None:
                return MediaMeta(
                    format="tgs", animated=inner.animated, width=inner.width,
                    height=inner.height, frame_rate=inner.frame_rate,
                    frame_count=inner.frame_count, duration_s=inner.duration_s,
                    mime=_MIME["tgs"])
        except (OSError, ValueError):
            pass
        return _meta("unknown")
    stripped = data[:64].lstrip()
    if stripped.startswith(b"{"):
        try:
            inner = _lottie_obj(json.loads(data))
            if inner is not None:
                return inner
        except ValueError:
            pass
    return _meta("unknown")
