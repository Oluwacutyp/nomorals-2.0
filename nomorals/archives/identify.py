"""Archives identify department: magic-byte format detection.

Identification by content, never by extension alone: a renamed
tarball is still a tarball and a renamed zip is still a zip.
Pure magic-byte tables for downloaders, filename-encoding
surfacing for zip members, and tarball sniffing through the
single-file codecs. No archive is opened beyond a bounded head
read, so identification is fast on every lane.
"""

from __future__ import annotations

import bz2
import lzma
import shutil
import zipfile
from pathlib import Path

__all__ = [
    "MAGIC_SIGNATURES", "detect_file_magic", "detect_format",
    "detect_magic_bytes",
]

def _zip_name_encoding(infos: list[zipfile.ZipInfo]) -> str:
    """How the member names were decoded, per the zip spec: the
    UTF-8 flag when set, else the cp437 fallback.  ``"cp437"`` in a
    result means at least one non-ASCII name rode the legacy
    fallback — the mojibake-risk case, surfaced rather than silent.
    ``"ascii"`` means every name is plain ASCII (encoding moot)."""
    fallback = False
    utf8 = False
    for i in infos:
        if i.flag_bits & 0x800:
            utf8 = True
        elif any(ord(c) > 127 for c in i.filename):
            fallback = True
    if fallback:
        return "cp437"
    return "utf-8" if utf8 else "ascii"


def detect_format(path: str | Path) -> str:
    """Identify an archive by magic bytes (extension only as a hint).

    Content wins over the name: a zip renamed ``.tar.gz`` is a zip,
    a tarball renamed ``.zip`` is a tarball. The extension is used
    only when the bytes carry no recognizable magic (or the file is
    unreadable), so identification never lies about renamed files.
    """
    p = Path(path)
    try:
        with open(p, "rb") as fh:
            head = fh.read(262)
    except OSError:
        head = b""
    name = p.name.lower()
    if head:
        if head.startswith((b"PK\x03\x04", b"PK\x05\x06",
                            b"PK\x07\x08")):
            return "zip"
        if len(head) >= 262 and head[257:262] == b"ustar":
            return "tar"
        if head.startswith(b"\x1f\x8b"):
            return _sniff_tarball(p, "gzip")
        if head.startswith(b"BZh"):
            return _sniff_tarball(p, "bzip2")
        if head.startswith(b"\xfd7zXZ\x00"):
            return _sniff_tarball(p, "xz")
        if head.startswith(b"7z\xbc\xaf\x27\x1c"):
            return "7z"
        if head.startswith(b"Rar!\x1a\x07"):
            return "rar"
        if head.startswith(b"\x28\xb5\x2f\xfd"):
            return "zstd"
    # No magic to go on: the extension is the only hint left.
    if name.endswith((".tar.gz", ".tgz")):
        return "tar.gz"
    if name.endswith((".tar.bz2", ".tbz2")):
        return "tar.bz2"
    if name.endswith((".tar.xz", ".txz")):
        return "tar.xz"
    if name.endswith(".tar"):
        return "tar"
    ext = p.suffix.lower()
    return {".gz": "gzip", ".bz2": "bzip2", ".xz": "xz",
            ".7z": "7z", ".zip": "zip", ".rar": "rar",
            ".zst": "zstd"}.get(ext, "unknown")


def _which(names: tuple[str, ...]) -> str:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return ""


def _sniff_tarball(p: Path, fmt: str) -> str:
    """A gzip/bzip2/xz stream may wrap a tarball: peek at the
    decompressed head for tar's ``ustar`` marker and report the tar
    format when it's there.  Identification by content — a tarball
    renamed to ``.zip`` (or anything else) is still a tarball, which
    is what the module docstring has always claimed.  An unreadable
    stream keeps the plain container format."""
    import gzip

    openers = {"gzip": gzip.open, "bzip2": bz2.open, "xz": lzma.open}
    try:
        with openers[fmt](p, "rb") as fh:
            head = fh.read(512)
    except Exception:  # noqa: BLE001 — sniff failure is not a refusal
        return fmt
    if len(head) >= 262 and head[257:262] == b"ustar":
        return {"gzip": "tar.gz", "bzip2": "tar.bz2",
                "xz": "tar.xz"}[fmt]
    return fmt


MAGIC_SIGNATURES: tuple[tuple[bytes, str, int], ...] = (
    (b"PK\x03\x04", "zip", 0),
    (b"PK\x05\x06", "zip", 0),          # empty zip
    (b"PK\x07\x08", "zip", 0),          # spanned zip
    (b"\x1f\x8b", "gzip", 0),
    (b"BZh", "bzip2", 0),
    (b"\xfd7zXZ\x00", "xz", 0),
    (b"7z\xbc\xaf\x27\x1c", "7z", 0),
    (b"Rar!\x1a\x07\x00", "rar", 0),
    (b"Rar!\x1a\x07\x01\x00", "rar", 0),
    (b"\x28\xb5\x2f\xfd", "zstd", 0),
    (b"ustar", "tar", 257),
)


def detect_magic_bytes(data: bytes) -> str:
    """Identify bytes by magic alone — no filename, no extension.

    Returns the format (``"zip"`` / ``"gzip"`` / ``"tar"`` / ...) or
    ``"unknown"``.  A gzip stream is reported as ``"gzip"`` even when
    it wraps a tarball: distinguishing ``.tar.gz`` needs the filename,
    which is :func:`detect_file_magic`'s job.
    """
    head = bytes(data or b"")[:512]
    for magic, fmt, offset in MAGIC_SIGNATURES:
        if len(head) >= offset + len(magic) \
                and head[offset:offset + len(magic)] == magic:
            return fmt
    return "unknown"


def detect_file_magic(path: str | Path) -> str:
    """Identify a file by magic bytes, with the extension only as the
    tarball hint (``.tar.gz`` / ``.tgz`` / ``.tar.bz2`` / ``.tar.xz``).
    Reads at most 512 bytes.  ``"unknown"`` when unreadable."""
    p = Path(path)
    try:
        with open(p, "rb") as fh:
            head = fh.read(512)
    except OSError:
        return "unknown"
    fmt = detect_magic_bytes(head)
    name = p.name.lower()
    if fmt == "gzip" and name.endswith((".tar.gz", ".tgz")):
        return "tar.gz"
    if fmt == "bzip2" and name.endswith((".tar.bz2", ".tbz2")):
        return "tar.bz2"
    if fmt == "xz" and name.endswith((".tar.xz", ".txz")):
        return "tar.xz"
    return fmt
