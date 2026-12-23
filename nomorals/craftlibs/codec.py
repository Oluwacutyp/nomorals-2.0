"""The shared ZIP package codec (Craft-Libs port, census 3A.20).

One home for the deterministic package shape the craft organs share:
``document.json`` + ``meta.json`` (+ ``assets/*``), canonical JSON,
fixed zip timestamps, deterministic bytes, so an unedited document
writes back byte-identical. The cad organ (``.cadcraft``) and the
layout organ (``.designcraft``) both used this shape with their own
copies; this module is the single implementation now, and both
organs delegate to it, translating only the error type.

Ported from the cad + layout organs (Devon lineage); the shape
itself follows the layout organ's zip shape (lane 104).
"""

from __future__ import annotations

import io
import json
import zipfile

__all__ = [
    "CodecError",
    "MAX_JSON_DEPTH",
    "MAX_JSON_ELEMENTS",
    "MAX_PACKAGE_BYTES",
    "MAX_PART_BYTES",
    "bounded_json_loads",
    "canonical_json",
    "read_document_package",
    "read_package",
    "write_package",
    "write_package_ordered",
]

#: Legacy defaults for the package-format bounds (see
#: :mod:`nomorals.craftlibs.limits` for the live, env-driven values:
#: ``NM_CRAFTLIBS_MAX_PACKAGE_BYTES`` etc., 0 = unlimited). These
#: bounds guard the parser against hostile files, so they keep finite
#: defaults — still configurable, still settable to 0 = unlimited.
MAX_PACKAGE_BYTES = 64 * 1024 * 1024
MAX_PART_BYTES = 32 * 1024 * 1024
MAX_JSON_DEPTH = 100
MAX_JSON_ELEMENTS = 500_000

_DATE = (1980, 1, 1, 0, 0, 0)


class CodecError(Exception):
    """A package that cannot be read or written. Organs translate
    this into their own error type (``CadError`` / ``LayoutError``)
    with their own kind; the message is kept verbatim."""


def canonical_json(obj) -> bytes:
    """Deterministic JSON: sorted keys, tight separators, UTF-8.

    NaN/Infinity are not JSON: emitting them would write a package
    no strict reader (including this codec's own round trip on
    another implementation) can read back, so they are a named
    CodecError, never silent invalid bytes."""
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False,
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise CodecError(f"not canonical-JSON encodable: {exc}") from exc


def bounded_json_loads(data: bytes):
    """Parse JSON with a depth/element budget so a hostile file
    cannot blow up the parser (same habit as the word organ's
    bounded XML). Raises :class:`CodecError`."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CodecError(f"document.json is not UTF-8: {exc}") from exc
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CodecError(f"document.json is not valid JSON: {exc}") from exc
    except RecursionError as exc:
        # Hostile nesting past the interpreter's own limit (the
        # owner may set the depth cap to 0 = unlimited): still a
        # named CodecError, never a bare RecursionError crash.
        raise CodecError("document.json nests too deep") from exc
    from .limits import max_json_depth as _max_json_depth
    from .limits import max_json_elements as _max_json_elements

    _depth_cap = _max_json_depth()
    _elements_cap = _max_json_elements()
    # Iterative walk: a recursive one would blow the stack on
    # exactly the hostile nesting this budget exists to refuse
    # (and on legitimate deep documents when the owner lifts
    # the caps to unlimited).
    count = 0
    stack = [(obj, 1)]
    while stack:
        node, depth = stack.pop()
        if _depth_cap and depth > _depth_cap:
            raise CodecError("document.json nests too deep")
        count += 1
        if _elements_cap and count > _elements_cap:
            raise CodecError("document.json has too many elements")
        if isinstance(node, dict):
            stack.extend((value, depth + 1)
                         for value in node.values())
        elif isinstance(node, list):
            stack.extend((value, depth + 1) for value in node)
    return obj


def read_package(data: bytes) -> dict[str, bytes]:
    """Read a package zip into {part name: bytes}."""
    from .limits import max_package_bytes as _max_package_bytes
    from .limits import max_part_bytes as _max_part_bytes

    _package_cap = _max_package_bytes()
    _part_cap = _max_part_bytes()
    if _package_cap and len(data) > _package_cap:
        raise CodecError(
            f"package is {len(data)} bytes (max {_package_cap})")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise CodecError(f"not a package: {exc}") from exc
    # Total decompressed bound, derived from the owner's own
    # caps (no new knob): per-part caps alone let a small
    # compressed package expand without limit across many parts
    # (a zip bomb). 4x the package cap is generous headroom for
    # compressible assets; setting the package cap to 0
    # (unlimited) lifts this too — owner override, unlimited.
    _total_cap = 4 * _package_cap if _package_cap else 0
    parts: dict[str, bytes] = {}
    total = 0
    try:
        for info in archive.infolist():
            if info.is_dir():
                continue
            if info.filename in parts:
                # Duplicate part names are ambiguous (which copy
                # is the document?): refuse, never silently keep
                # whichever copy the reader happened to return.
                raise CodecError(
                    f"duplicate part {info.filename} in package")
            if _part_cap and info.file_size > _part_cap:
                raise CodecError(f"part {info.filename} is too large")
            # Stream the part and enforce caps on ACTUAL bytes,
            # not the header's claim.
            chunks: list[bytes] = []
            size = 0
            with archive.open(info) as handle:
                while True:
                    chunk = handle.read(1 << 20)
                    if not chunk:
                        break
                    size += len(chunk)
                    if _part_cap and size > _part_cap:
                        raise CodecError(
                            f"part {info.filename} is too large")
                    if _total_cap and total + size > _total_cap:
                        raise CodecError(
                            "package expands past its total bound "
                            f"({_total_cap} bytes decompressed)")
                    chunks.append(chunk)
            total += size
            parts[info.filename] = b"".join(chunks)
    except CodecError:
        raise
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise CodecError(f"cannot read package: {exc}") from exc
    return parts


def write_package(parts: dict[str, bytes]) -> bytes:
    """Write parts deterministically (fixed timestamps, sorted)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(parts):
            info = zipfile.ZipInfo(name, date_time=_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, parts[name])
    return buf.getvalue()


def write_package_ordered(entries) -> bytes:
    """Write parts deterministically in the given order (the layout
    organ's ``document.json``, ``meta.json``, ``assets/*`` order,
    which differs from sorted order)."""
    buf = io.BytesIO()
    seen: set[str] = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            if name in seen:
                raise CodecError(f"duplicate part {name} in package")
            seen.add(name)
            info = zipfile.ZipInfo(name, date_time=_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, data)
    return buf.getvalue()


def read_document_package(data: bytes) -> tuple[dict, dict[str, bytes], dict]:
    """Read a ``document.json`` + ``meta.json`` + ``assets/*``
    package into (document dict, assets, meta dict)."""
    parts = read_package(data)
    raw = parts.get("document.json")
    if raw is None:
        raise CodecError("package has no document.json")
    doc = bounded_json_loads(raw)
    if not isinstance(doc, dict):
        raise CodecError("document.json is not a JSON object")
    meta: dict = {}
    raw_meta = parts.get("meta.json")
    if raw_meta is not None:
        meta = bounded_json_loads(raw_meta)
        if not isinstance(meta, dict):
            raise CodecError("meta.json is not a JSON object")
    assets = {name: blob for name, blob in parts.items()
              if name.startswith("assets/")}
    return doc, assets, meta
