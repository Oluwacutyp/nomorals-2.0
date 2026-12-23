"""The archives department — one complete corporation.

``core`` is the specialist bench (the Archivist, magic-byte
identification, traversal-safe extraction, nested/password
archives, member surgery, digest, the bundle seam, the registered
``archive`` tool). ``department`` is the corporation around it:
specialists registry, parallel pipeline lanes, the durable
:class:`ArchiveIndex` store/cache, metrics/health, recovery,
department learning/evolution, QA and the standalone proof
(``python -m nomorals.archives``).

Every name the old single module ``nomorals/archives.py`` exported
is re-exported here unchanged — ``from nomorals.archives import
Archivist`` (and the bundle seam, and the private names other
organs already reach for) keep working exactly as before.
"""

from __future__ import annotations

from .core import (
    BUNDLE_FORMAT,
    BUNDLE_FORMAT_VERSION,
    BUNDLE_MANIFEST_NAME,
    MAGIC_SIGNATURES,
    Archivist,
    ToolError,
    _BundleArchive,
    _MAX_EXTRACT_BYTES,
    _MAX_EXTRACT_FILES,
    _MAX_LIST,
    _MAX_NEST_DEPTH,
    bundle_manifest,
    create_bundle,
    detect_file_magic,
    detect_format,
    detect_magic_bytes,
    extract_bundle,
    extract_for_downloader,
    is_safe_member_name,
    list_bundle,
    open_bundle,
    read_bundle_members,
    register,
    sha256_file,
    validate_archive_members,
    verify_bundle,
)
from .department import (
    SPECIALISTS,
    ArchiveIndex,
    archives_health,
    create_many,
    detect_many,
    extract_many,
    info_many,
    learning_stats,
    list_many,
    metrics,
    parallel_map,
    qa_self_check,
    record_outcome,
    resolve_workers,
    scan_archives,
    self_proof,
    sha256_many,
    verify_many,
)

__all__ = [
    "Archivist",
    "ArchiveIndex",
    "BUNDLE_FORMAT",
    "BUNDLE_FORMAT_VERSION",
    "BUNDLE_MANIFEST_NAME",
    "MAGIC_SIGNATURES",
    "SPECIALISTS",
    "ToolError",
    "archives_health",
    "bundle_manifest",
    "create_bundle",
    "create_many",
    "detect_file_magic",
    "detect_format",
    "detect_magic_bytes",
    "detect_many",
    "extract_bundle",
    "extract_for_downloader",
    "extract_many",
    "info_many",
    "is_safe_member_name",
    "learning_stats",
    "list_bundle",
    "list_many",
    "metrics",
    "open_bundle",
    "parallel_map",
    "qa_self_check",
    "read_bundle_members",
    "record_outcome",
    "register",
    "resolve_workers",
    "scan_archives",
    "self_proof",
    "sha256_file",
    "sha256_many",
    "validate_archive_members",
    "verify_bundle",
    "verify_many",
]
