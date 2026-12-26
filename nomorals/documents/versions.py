"""Document versioning — snapshot, list, diff, restore, prune.

A document gains a history the moment it is snapshotted: each version
keeps the raw bytes (content-addressed by SHA-256) plus the parsed
:class:`~nomorals.documents.model.Document` dict, so two versions can
be diffed with :func:`nomorals.documents.compare.compare_documents`
without re-parsing, and any version can be restored byte-for-byte.

Concurrency: snapshots/prunes of one source serialise on a
per-source lane lock (different sources proceed in parallel), tmp
writes are unique per writer, version ids are monotonic and never
reused after prune, and a corrupt manifest is quarantined to
``manifest.json.corrupt`` with the error named — never a silent
empty history.

Layout (mirrors the requirements store's ``<home>/data`` habit)::

    <home>/data/document-versions/<key>/manifest.json
    <home>/data/document-versions/<key>/<sha256>.bin    # raw bytes
    <home>/data/document-versions/<key>/<sha256>.json   # parsed Document

``<key>`` is the SHA-256 of the canonical source string (absolute path
when the input came from a file, else the caller-supplied source
label), so the same document snapshotted from different spellings of
its path lands in one history. Writes are atomic (temp file +
``os.replace``); a store that fails to load reports the error instead
of silently starting empty.

Stdlib only, no network. Pruning keeps everything by default
(``keep=0`` = keep all); pass ``keep=N`` to retain only the N newest
versions.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .compare import DocumentComparison, compare_documents
from .errors import DocumentError
from .model import Document, full_text
from .parsers import parse_bytes, parse_path

__all__ = [
    "DocumentVersion",
    "VersionStore",
    "open_version_store",
    "snapshot_document",
    "list_versions",
    "get_version",
    "diff_versions",
    "restore_version",
    "prune_versions",
    "format_versions_reply",
]

_log = get_logger(__name__)

STORE_DIRNAME = "document-versions"

#: Per-source lane locks, shared across VersionStore instances in
#: this process: same source serialises, different sources parallel.
_SOURCE_LOCKS: dict[str, threading.Lock] = {}
_SOURCE_LOCKS_GUARD = threading.Lock()


def _source_lock(root: Path, source: str) -> threading.Lock:
    key = f"{root}:{_source_key(source)}"
    with _SOURCE_LOCKS_GUARD:
        return _SOURCE_LOCKS.setdefault(key, threading.Lock())


def _default_home(home: str | Path | None) -> Path:
    if home:
        return Path(home)
    return Path("~/.nomorals").expanduser()


def _source_key(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(
        f".{path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


@dataclass
class DocumentVersion:
    """One snapshotted version of a document."""

    id: str = ""
    source: str = ""
    label: str = ""
    created_at: float = 0.0
    sha256: str = ""
    size: int = 0
    format: str = ""
    title: str = ""
    #: Relative blob/doc filenames inside the version directory.
    blob_file: str = ""
    doc_file: str = ""
    #: Populated by :meth:`VersionStore.get` / :func:`get_version` only.
    raw: bytes | None = field(default=None, repr=False)
    document: Document | None = field(default=None, repr=False)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("raw", None)
        data.pop("document", None)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DocumentVersion":
        return cls(
            id=str(data.get("id", "")),
            source=str(data.get("source", "")),
            label=str(data.get("label", "")),
            created_at=float(data.get("created_at", 0.0) or 0.0),
            sha256=str(data.get("sha256", "")),
            size=int(data.get("size", 0) or 0),
            format=str(data.get("format", "")),
            title=str(data.get("title", "")),
            blob_file=str(data.get("blob_file", "")),
            doc_file=str(data.get("doc_file", "")),
        )


class VersionStore:
    """Durable version histories under ``<home>/data/document-versions``."""

    def __init__(self, home: str | Path | None = None) -> None:
        self.home = _default_home(home)
        self.root = self.home / "data" / STORE_DIRNAME
        self.root.mkdir(parents=True, exist_ok=True)

    # ── paths ────────────────────────────────────────────────────────
    def _dir(self, source: str) -> Path:
        return self.root / _source_key(source)

    def _manifest_path(self, source: str) -> Path:
        return self._dir(source) / "manifest.json"

    def _load_manifest(self, source: str) -> dict[str, Any]:
        path = self._manifest_path(source)
        if not path.exists():
            return {"source": source, "versions": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self._quarantine_manifest(path)
            raise DocumentError(
                f"version manifest for {source!r} is unreadable: {exc}",
                kind="parse") from exc
        if not isinstance(data, dict) or not isinstance(
                data.get("versions"), list) or not all(
                isinstance(v, dict) for v in data["versions"]):
            self._quarantine_manifest(path)
            raise DocumentError(
                f"version manifest for {source!r} is malformed",
                kind="parse")
        return data

    @staticmethod
    def _quarantine_manifest(path: Path) -> None:
        """Keep a corrupt manifest copy for audit/recovery."""
        try:
            shutil.copyfile(path, str(path) + ".corrupt")
        except OSError:
            _log.warning("could not quarantine corrupt version "
                         "manifest %s", path, exc_info=True)

    def _save_manifest(self, source: str, data: dict[str, Any]) -> None:
        _atomic_write(self._manifest_path(source),
                      json.dumps(data, indent=2).encode("utf-8"))

    # ── snapshot ─────────────────────────────────────────────────────
    def snapshot(self, data: Document | bytes | str | Path, *,
                 source: str = "", label: str = "",
                 filename: str = "") -> DocumentVersion:
        """Snapshot a document (parsed :class:`Document`, raw bytes, or
        a file path) as a new version. Identical bytes re-snapshot as a
        new version entry pointing at the same blob — history records
        *when* a version was seen, not just *what* it contained.
        """
        if isinstance(data, Document):
            doc = data
            raw: bytes | None = None
            src = source or doc.source or doc.title or "document"
            blob = json.dumps(doc.to_dict(), indent=2).encode("utf-8")
            blob_is_doc_json = True
        elif isinstance(data, (str, Path)) and not isinstance(data, bytes):
            path = Path(data)
            raw = path.read_bytes()
            doc = parse_path(path)
            src = source or str(path.expanduser().resolve())
            blob = raw
            blob_is_doc_json = False
        else:
            raw = bytes(data)
            doc = parse_bytes(raw, filename=filename or src_name(source))
            src = source or doc.source or "document"
            blob = raw
            blob_is_doc_json = False
        sha = hashlib.sha256(blob).hexdigest()
        # Per-source lane: parsing above ran in parallel; the
        # manifest read-modify-write serialises per source so
        # concurrent snapshots never lose each other's versions.
        with _source_lock(self.root, src):
            directory = self._dir(src)
            directory.mkdir(parents=True, exist_ok=True)
            blob_file = f"{sha}.bin"
            blob_path = directory / blob_file
            if not blob_path.exists():
                _atomic_write(blob_path, blob)
            doc_file = f"{sha}.json"
            doc_path = directory / doc_file
            if not doc_path.exists():
                _atomic_write(
                    doc_path,
                    json.dumps(doc.to_dict(), indent=2).encode("utf-8"))
            manifest = self._load_manifest(src)
            versions = manifest["versions"]
            # Monotonic sequence, never reused after prune (a
            # reused id would silently alias a different version).
            seq = int(manifest.get("seq") or 0)
            for entry in versions:
                head = str(entry.get("id") or "").split("-", 1)[0]
                if head.startswith("v") and head[1:].isdigit():
                    seq = max(seq, int(head[1:]))
            seq += 1
            manifest["seq"] = seq
            version = DocumentVersion(
                id=f"v{seq}-{sha[:8]}", source=src, label=label,
                created_at=time.time(), sha256=sha,
                size=len(blob), format=doc.format, title=doc.title,
                blob_file=blob_file, doc_file=doc_file,
                raw=None if blob_is_doc_json else raw, document=doc)
            versions.append(version.to_dict())
            manifest["source"] = src
            self._save_manifest(src, manifest)
            return version

    def stats(self, source: str = "") -> dict[str, Any]:
        """Metrics/status: version counts + stored bytes."""
        if source:
            versions = self.list(source)
            return {"source": source, "versions": len(versions),
                    "bytes": sum(v.size for v in versions)}
        sources = 0
        total = 0
        if self.root.is_dir():
            for child in self.root.iterdir():
                if (child / "manifest.json").is_file():
                    sources += 1
                    try:
                        data = json.loads(
                            (child / "manifest.json").read_text(
                                encoding="utf-8"))
                        total += len(data.get("versions") or [])
                    except (OSError, ValueError):
                        continue
        return {"sources": sources, "versions": total,
                "root": str(self.root)}

    # ── read ─────────────────────────────────────────────────────────
    def list(self, source: str) -> list[DocumentVersion]:
        """All versions of ``source``, oldest first."""
        manifest = self._load_manifest(source)
        return [DocumentVersion.from_dict(v)
                for v in manifest["versions"]]

    def get(self, source: str, version_id: str) -> DocumentVersion:
        """One version, with its raw bytes and parsed document loaded.

        ``version_id`` is an exact id or an unambiguous sha prefix;
        an empty or ambiguous prefix is an error, never a silent
        first-match.  Blob/doc filenames from the manifest are
        confined to the version directory."""
        needle = str(version_id or "").strip()
        if not needle:
            raise DocumentError("version id must not be empty",
                                kind="invalid_argument")
        versions = self.list(source)
        exact = [v for v in versions if v.id == needle]
        matches = exact or [v for v in versions
                            if v.sha256.startswith(needle)]
        if not matches:
            raise DocumentError(
                f"no version {version_id!r} for {source!r}",
                kind="invalid_argument")
        if len(matches) > 1 and len({v.sha256 for v in matches}) > 1:
            raise DocumentError(
                f"version prefix {version_id!r} is ambiguous for "
                f"{source!r} ({len(matches)} matches)",
                kind="invalid_argument")
        version = matches[-1] if not exact else matches[0]
        directory = self._dir(source)
        for name in (version.blob_file, version.doc_file):
            if not name or Path(name).name != name:
                raise DocumentError(
                    f"version {version_id} has an unsafe stored "
                    f"filename {name!r}", kind="parse")
        try:
            version.raw = (directory / version.blob_file).read_bytes()
        except OSError as exc:
            raise DocumentError(
                f"version {version_id} blob is missing: {exc}",
                kind="parse") from exc
        try:
            payload = json.loads(
                (directory / version.doc_file).read_text(
                    encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DocumentError(
                f"version {version_id} document is unreadable: {exc}",
                kind="parse") from exc
        version.document = Document.from_dict(payload)
        return version

    def diff(self, source: str, old_id: str,
             new_id: str) -> DocumentComparison:
        """Diff two versions with :func:`compare_documents`."""
        old = self.get(source, old_id)
        new = self.get(source, new_id)
        if old.document is None or new.document is None:  # pragma: no cover
            raise DocumentError("version document failed to load",
                                kind="parse")
        return compare_documents(old.document, new.document)

    def restore(self, source: str, version_id: str) -> bytes:
        """Raw bytes of a version (byte-for-byte for file snapshots;
        the parsed-document JSON for Document snapshots)."""
        version = self.get(source, version_id)
        if version.raw is None:  # pragma: no cover - defensive
            raise DocumentError(f"version {version_id} has no bytes",
                                kind="parse")
        return version.raw

    def prune(self, source: str, *, keep: int = 0) -> int:
        """Drop all but the ``keep`` newest versions.

        ``keep=0`` (the default) keeps everything. Returns how many
        versions were removed; blobs shared with a kept version are
        never deleted.
        """
        if keep < 0:
            raise DocumentError(f"keep must be >= 0, got {keep}",
                                kind="invalid_argument")
        with _source_lock(self.root, source):
            return self._prune_locked(source, keep=keep)

    def _prune_locked(self, source: str, *, keep: int) -> int:
        manifest = self._load_manifest(source)
        versions = manifest["versions"]
        if keep == 0 or len(versions) <= keep:
            return 0
        doomed = versions[:-keep]
        kept = versions[-keep:]
        kept_blobs = {v.get("blob_file") for v in kept}
        kept_docs = {v.get("doc_file") for v in kept}
        directory = self._dir(source)
        # Manifest first: a crash then leaves orphan blobs
        # (recoverable), never dangling manifest references.
        manifest["versions"] = kept
        self._save_manifest(source, manifest)
        removed = 0
        for entry in doomed:
            for key in ("blob_file", "doc_file"):
                name = entry.get(key)
                if not name or Path(str(name)).name != name:
                    continue
                if key == "blob_file" and name in kept_blobs:
                    continue
                if key == "doc_file" and name in kept_docs:
                    continue
                try:
                    (directory / name).unlink(missing_ok=True)
                except OSError:
                    _log.warning("could not unlink pruned version "
                                 "file %s", directory / name,
                                 exc_info=True)
            removed += 1
        return removed


def src_name(source: str) -> str:
    """Best filename hint for a source label (used for format sniffing)."""
    return source.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def open_version_store(home: str | Path | None = None) -> VersionStore:
    """Open (creating if needed) the durable version store."""
    return VersionStore(home)


def snapshot_document(data: Document | bytes | str | Path, *,
                      home: str | Path | None = None,
                      source: str = "", label: str = "",
                      filename: str = "") -> DocumentVersion:
    """Snapshot ``data`` into the store at ``home``; see
    :meth:`VersionStore.snapshot`."""
    return open_version_store(home).snapshot(
        data, source=source, label=label, filename=filename)


def list_versions(source: str, *,
                  home: str | Path | None = None) -> list[DocumentVersion]:
    """All versions of ``source``, oldest first."""
    return open_version_store(home).list(source)


def get_version(source: str, version_id: str, *,
                home: str | Path | None = None) -> DocumentVersion:
    """One version, with raw bytes and parsed document loaded."""
    return open_version_store(home).get(source, version_id)


def diff_versions(source: str, old_id: str, new_id: str, *,
                  home: str | Path | None = None) -> DocumentComparison:
    """Diff two versions of ``source``."""
    return open_version_store(home).diff(source, old_id, new_id)


def restore_version(source: str, version_id: str, *,
                    home: str | Path | None = None) -> bytes:
    """Raw bytes of one version."""
    return open_version_store(home).restore(source, version_id)


def prune_versions(source: str, *, keep: int = 0,
                   home: str | Path | None = None) -> int:
    """Drop all but the ``keep`` newest versions (``0`` = keep all)."""
    return open_version_store(home).prune(source, keep=keep)


def format_versions_reply(source: str,
                          versions: list[DocumentVersion]) -> str:
    """Plain-language reply for a version list."""
    if not versions:
        return f"No versions stored for {source!r} yet."
    lines = [f"{len(versions)} version(s) of {source!r}:"]
    for version in versions:
        when = time.strftime("%Y-%m-%d %H:%M",
                             time.localtime(version.created_at))
        label = f" — {version.label}" if version.label else ""
        lines.append(f"  {version.id}  {when}  "
                     f"{version.size} bytes  "
                     f"{version.format or '?'}  "
                     f"{version.title or ''}{label}".rstrip())
    return "\n".join(lines)
