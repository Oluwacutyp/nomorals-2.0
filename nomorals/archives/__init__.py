"""The archives department — one complete corporation.

Specialist bench, one module per sub-department: ``identify``
(magic-byte identification), ``safety`` (traversal gate + audit),
``digest`` (hashing + manifest verification), ``bundle`` (the
manifest bundle seam), ``core`` (the Archivist engines, nested /
password archives, member surgery, the registered ``archive``
tool), ``pipeline`` (parallel batch lanes), ``index`` (the
durable :class:`ArchiveIndex` store/cache), ``learning``
(metrics + true-label department learning). ``department`` is the
corporation around them: specialists registry, health, recovery,
QA and the standalone proof (``python -m nomorals.archives``).

Every name the old single module ``nomorals/archives.py`` exported
is re-exported here unchanged — ``from nomorals.archives import
Archivist`` (and the bundle seam, and the private names other
organs already reach for) keep working exactly as before.
"""

from __future__ import annotations

from .bundle import (
    BUNDLE_FORMAT,
    BUNDLE_FORMAT_VERSION,
    BUNDLE_MANIFEST_NAME,
    _BundleArchive,
    bundle_manifest,
    create_bundle,
    extract_bundle,
    list_bundle,
    open_bundle,
    read_bundle_members,
    verify_bundle,
)
from .core import (
    Archivist,
    ToolError,
    _MAX_EXTRACT_BYTES,
    _MAX_EXTRACT_FILES,
    _MAX_LIST,
    _MAX_NEST_DEPTH,
    extract_for_downloader,
    register,
)
from .digest import (
    compare_manifests,
    hash_files,
    sha256_bytes,
    sha256_file,
    verify_manifest_files,
)
from .identify import (
    MAGIC_SIGNATURES,
    detect_file_magic,
    detect_format,
    detect_magic_bytes,
)
from .safety import (
    audit_members,
    is_safe_member_name,
    validate_archive_members,
    within_root,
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
    "audit_members",
]
