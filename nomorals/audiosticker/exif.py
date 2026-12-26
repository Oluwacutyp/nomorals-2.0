"""WebP RIFF handling + WhatsApp sticker-pack EXIF metadata (pure Python).

WhatsApp sticker packs carry pack identity inside the WebP EXIF chunk: a
minimal little-endian TIFF header whose single IFD entry (tag 0x5741, "WA",
type UNDEFINED=7) points at a JSON object such as
``{"sticker-pack-id": ..., "sticker-pack-name": ...,
"sticker-pack-publisher": ..., "emojis": [...]}``.
That layout is the de-facto format used by sticker tooling; it is labelled
ASSUMED_UNVERIFIED here in the same spirit as protocol.py -- round-trip is
proven by tests, live-client acceptance is not.

RIFF rules honoured: chunk size excludes the 8-byte chunk header, odd-sized
chunks are padded to even, RIFF size = file size - 8.  Simple (VP8/VP8L)
files get a synthesized VP8X chunk with the EXIF flag so the EXIF chunk is
legal in the extended container; canvas size is parsed from the VP8/VP8L
header when possible.
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass

EXIF_TAG_WA = 0x5741
VP8X_FLAG_EXIF = 0x08
VP8X_FLAG_ANIMATION = 0x02
VP8X_FLAG_ALPHA = 0x10


class WebPError(ValueError):
    pass


@dataclass(frozen=True)
class PackMetadata:
    pack_id: str
    pack_name: str
    publisher: str
    emojis: tuple[str, ...] = ()
    android_app_link: str = ""
    ios_app_link: str = ""

    def __post_init__(self) -> None:
        for name in ("pack_id", "pack_name", "publisher",
                     "android_app_link", "ios_app_link"):
            if not isinstance(getattr(self, name), str):
                raise WebPError(f"{name} must be a string")
        if isinstance(self.emojis, (str, bytes)) \
                or not isinstance(self.emojis, (list, tuple)) \
                or any(not isinstance(e, str) for e in self.emojis):
            raise WebPError("emojis must be a list of strings")

    def to_json_bytes(self) -> bytes:
        obj = {
            "sticker-pack-id": self.pack_id,
            "sticker-pack-name": self.pack_name,
            "sticker-pack-publisher": self.publisher,
            "emojis": list(self.emojis),
        }
        if self.android_app_link:
            obj["android-app-store-link"] = self.android_app_link
        if self.ios_app_link:
            obj["ios-app-store-link"] = self.ios_app_link
        return json.dumps(obj, ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8")

    @classmethod
    def from_json_bytes(cls, data: bytes) -> "PackMetadata":
        if not isinstance(data, (bytes, bytearray)):
            raise WebPError("pack metadata must be bytes")
        try:
            obj = json.loads(bytes(data).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise WebPError("pack metadata is damaged") from None
        if not isinstance(obj, dict):
            raise WebPError("pack metadata is damaged")
        for key in ("sticker-pack-id", "sticker-pack-name",
                    "sticker-pack-publisher", "android-app-store-link",
                    "ios-app-store-link"):
            if obj.get(key) is not None \
                    and not isinstance(obj.get(key), str):
                raise WebPError("pack metadata is damaged")
        emojis = obj.get("emojis") or ()
        if isinstance(emojis, (str, bytes)) \
                or not isinstance(emojis, (list, tuple)) \
                or any(not isinstance(e, str) for e in emojis):
            raise WebPError("pack metadata is damaged")
        return cls(
            pack_id=obj.get("sticker-pack-id") or "",
            pack_name=obj.get("sticker-pack-name") or "",
            publisher=obj.get("sticker-pack-publisher") or "",
            emojis=tuple(emojis),
            android_app_link=obj.get("android-app-store-link") or "",
            ios_app_link=obj.get("ios-app-store-link") or "")


def build_exif_payload(meta: PackMetadata) -> bytes:
    """TIFF header + one IFD entry (0x5741) + JSON, per de-facto layout."""
    payload = meta.to_json_bytes()
    header = bytearray([
        0x49, 0x49, 0x2A, 0x00,              # "II", TIFF magic 42
        0x08, 0x00, 0x00, 0x00,              # IFD offset = 8
        0x01, 0x00,                          # 1 IFD entry
        0x41, 0x57,                          # tag 0x5741 ("WA")
        0x07, 0x00,                          # type UNDEFINED
        0x00, 0x00, 0x00, 0x00,              # count = len(json)  (patched)
        0x16, 0x00, 0x00, 0x00,              # value offset = 22 (JSON follows)
    ])  # 22-byte header total, matching de-facto sticker-tooling layout
    struct.pack_into("<I", header, 14, len(payload))
    return bytes(header) + payload


def parse_exif_payload(data: bytes) -> PackMetadata:
    if not isinstance(data, (bytes, bytearray)):
        raise WebPError("EXIF payload must be bytes")
    data = bytes(data)
    """Parse our TIFF layout; fall back to locating a bare JSON object."""
    # tag 0x5741 little-endian on disk is bytes 41 57 ("AW" in file order)
    if len(data) >= 22 and data[:2] == b"II" and data[10:12] in (b"AW", b"WA"):
        count = struct.unpack_from("<I", data, 14)[0]
        offset = struct.unpack_from("<I", data, 18)[0]
        if offset > len(data) or count > len(data):
            raise WebPError("EXIF payload is damaged")
        blob = data[offset:offset + count]
        if blob:
            return PackMetadata.from_json_bytes(blob)
    start = data.find(b"{")
    if start >= 0:
        return PackMetadata.from_json_bytes(data[start:])
    raise WebPError("no sticker-pack JSON found in EXIF payload")


@dataclass
class Chunk:
    fourcc: bytes
    payload: bytes

    def encode(self) -> bytes:
        pad = b"\x00" if len(self.payload) % 2 else b""
        return self.fourcc + struct.pack("<I", len(self.payload)) + self.payload + pad


def parse_webp(data: bytes) -> list[Chunk]:
    if not isinstance(data, (bytes, bytearray)):
        raise WebPError("WebP data must be bytes")
    data = bytes(data)
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise WebPError("not a WebP (RIFF/WEBP) file")
    chunks, pos = [], 12
    while pos + 8 <= len(data):
        fourcc = data[pos:pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        start = pos + 8
        if start + size > len(data):
            raise WebPError("truncated WebP chunk")
        chunks.append(Chunk(fourcc, data[start:start + size]))
        pos = start + size + (size % 2)
    return chunks


def build_webp(chunks: list[Chunk]) -> bytes:
    body = b"WEBP" + b"".join(c.encode() for c in chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def canvas_size(chunks: list[Chunk]) -> tuple[int, int] | None:
    for c in chunks:
        if c.fourcc == b"VP8X" and len(c.payload) >= 10:
            w = int.from_bytes(c.payload[4:7], "little") + 1
            h = int.from_bytes(c.payload[7:10], "little") + 1
            return w, h
        if c.fourcc == b"VP8L" and len(c.payload) >= 5 and c.payload[0] == 0x2F:
            bits = int.from_bytes(c.payload[1:5], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if c.fourcc == b"VP8 " and len(c.payload) >= 10 \
                and c.payload[3:6] == b"\x9d\x01\x2a":
            w = struct.unpack_from("<H", c.payload, 6)[0] & 0x3FFF
            h = struct.unpack_from("<H", c.payload, 8)[0] & 0x3FFF
            return w, h
    return None


def is_animated(chunks: list[Chunk]) -> bool:
    return any(c.fourcc in (b"ANIM", b"ANMF") for c in chunks) or any(
        c.fourcc == b"VP8X" and c.payload and c.payload[0] & VP8X_FLAG_ANIMATION
        for c in chunks)


def write_pack_metadata(webp: bytes, meta: PackMetadata,
                        fallback_canvas: tuple[int, int] = (512, 512)) -> bytes:
    """Return new WebP bytes with EXIF pack metadata (insert or replace)."""
    if not isinstance(meta, PackMetadata):
        raise WebPError("pack metadata is required")
    if not isinstance(fallback_canvas, (list, tuple)) \
            or len(fallback_canvas) != 2 or any(
                isinstance(v, bool) or not isinstance(v, int)
                or v < 1 or v > 16384 for v in fallback_canvas):
        raise WebPError("fallback canvas is not valid")
    chunks = [c for c in parse_webp(webp) if c.fourcc != b"EXIF"]
    exif = Chunk(b"EXIF", build_exif_payload(meta))
    vp8x = next((c for c in chunks if c.fourcc == b"VP8X"), None)
    if vp8x is not None:
        payload = bytearray(vp8x.payload.ljust(10, b"\x00"))
        payload[0] |= VP8X_FLAG_EXIF
        if is_animated(chunks):
            payload[0] |= VP8X_FLAG_ANIMATION
        vp8x.payload = bytes(payload[:10])
    else:
        w, h = canvas_size(chunks) or fallback_canvas
        flags = VP8X_FLAG_EXIF | (VP8X_FLAG_ANIMATION if is_animated(chunks) else 0)
        payload = bytes([flags, 0, 0, 0]) + (w - 1).to_bytes(3, "little") \
            + (h - 1).to_bytes(3, "little")
        chunks.insert(0, Chunk(b"VP8X", payload))
    chunks.append(exif)
    return build_webp(chunks)


def read_pack_metadata(webp: bytes) -> PackMetadata | None:
    for c in parse_webp(webp):
        if c.fourcc == b"EXIF":
            return parse_exif_payload(c.payload)
    return None


def strip_pack_metadata(webp: bytes) -> bytes:
    chunks = [c for c in parse_webp(webp) if c.fourcc != b"EXIF"]
    for c in chunks:
        if c.fourcc == b"VP8X" and c.payload:
            payload = bytearray(c.payload)
            payload[0] &= ~VP8X_FLAG_EXIF
            c.payload = bytes(payload)
    return build_webp(chunks)
