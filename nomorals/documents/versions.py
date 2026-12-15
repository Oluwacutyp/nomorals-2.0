"""Document versioning — snapshot, list, diff, restore, prune.

A document gains a history the moment it is snapshotted: each version
keeps the raw bytes (content-addressed by SHA-256) plus the parsed
:class:`~nomorals.documents.model.Document` dict, so two versions can
be diffed with :func:`nomorals.documents.compare.compare_documents`
without re-parsing, and any version can be restored byte-for-byte.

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

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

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

STORE_DIRNAME = "document-versions"


def _default_home(home: str | Path | None) -> Path:
    if home:
        return Path(home)
    return Path("~/.nomorals").expanduser()


def _source_key(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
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
            raise DocumentError(
                f"version manifest for {source!r} is unreadable: {exc}",
                kind="parse") from exc
        if not isinstance(data, dict) or not isinstance(
                data.get("versions"), list):
            raise DocumentError(
                f"version manifest for {source!r} is malformed",
                kind="parse")
        return data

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
        directory = self._dir(src)
        directory.mkdir(parents=True, exist_ok=True)
        blob_file = f"{sha}.bin"
        blob_path = directory / blob_file
        if not blob_path.exists():
            _atomic_write(blob_path, blob)
        doc_file = f"{sha}.json"
        doc_path = directory / doc_file
        if not doc_path.exists():
            _atomic_write(doc_path,
                          json.dumps(doc.to_dict(), indent=2).encode("utf-8"))
        manifest = self._load_manifest(src)
        versions = manifest["versions"]
        version_id = f"v{len(versions) + 1}-{sha[:8]}"
        version = DocumentVersion(
            id=version_id, source=src, label=label,
            created_at=time.time(), sha256=sha,
            size=len(blob), format=doc.format, title=doc.title,
            blob_file=blob_file, doc_file=doc_file,
            raw=None if blob_is_doc_json else raw, document=doc)
        versions.append(version.to_dict())
        manifest["source"] = src
        self._save_manifest(src, manifest)
        return version

    # ── read ─────────────────────────────────────────────────────────
    def list(self, source: str) -> list[DocumentVersion]:
        """All versions of ``source``, oldest first."""
        manifest = self._load_manifest(source)
        return [DocumentVersion.from_dict(v)
                for v in manifest["versions"]]

    def get(self, source: str, version_id: str) -> DocumentVersion:
        """One version, with its raw bytes and parsed document loaded."""
        for version in self.list(source):
            if version.id == version_id or version.sha256.startswith(
                    version_id):
                directory = self._dir(source)
                blob_path = directory / version.blob_file
                try:
                    version.raw = blob_path.read_bytes()
                except OSError as exc:
                    raise DocumentError(
                        f"version {version_id} blob is missing: {exc}",
                        kind="parse") from exc
                doc_path = directory / version.doc_file
                try:
                    payload = json.loads(doc_path.read_text(
                        encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    raise DocumentError(
                        f"version {version_id} document is unreadable: "
                        f"{exc}", kind="parse") from exc
                version.document = Document.from_dict(payload)
                return version
        raise DocumentError(
            f"no version {version_id!r} for {source!r}",
            kind="invalid_argument")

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
        manifest = self._load_manifest(source)
        versions = manifest["versions"]
        if keep == 0 or len(versions) <= keep:
            return 0
        doomed = versions[:-keep]
        kept = versions[-keep:]
        kept_blobs = {v.get("blob_file") for v in kept}
        kept_docs = {v.get("doc_file") for v in kept}
        directory = self._dir(source)
        removed = 0
        for entry in doomed:
            for key in ("blob_file", "doc_file"):
                name = entry.get(key)
                if not name:
                    continue
                if key == "blob_file" and name in kept_blobs:
                    continue
                if key == "doc_file" and name in kept_docs:
                    continue
                try:
                    (directory / name).unlink(missing_ok=True)
                except OSError:
                    pass
            removed += 1
        manifest["versions"] = kept
        self._save_manifest(source, manifest)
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
