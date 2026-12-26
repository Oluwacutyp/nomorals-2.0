"""Content-addressed build cache: a native helper is rebuilt iff its
source bytes, build flags, or toolchain version change. Manifest is
written atomically; a cache hit is verified by re-hashing, never trusted
on mtime alone."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


def default_cache_dir() -> Path:
    """Cache dir: cache env > NM_HOME seam > tmp. Blank never cwd."""
    env = (os.environ.get("NOMORALS_POLYGLOT_CACHE") or "").strip()
    if env:
        return Path(env).expanduser()
    home = ((os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip())
    if home:
        return Path(home).expanduser() / "polyglot-cache"
    return Path(tempfile.gettempdir()) / "nomorals-polyglot-cache"


def _plain_name(value: str) -> bool:
    """A cache key/artifact name is one path component, never a
    traversal out of the cache root."""
    return bool(value) and value not in (".", "..") and "/" not in value \
        and "\\" not in value and "\x00" not in value


def content_key(source: bytes, flags: tuple[str, ...], toolchain_version: str) -> str:
    h = hashlib.sha256()
    h.update(source)
    h.update(b"\0" + "\0".join(flags).encode())
    h.update(b"\0" + toolchain_version.encode())
    return h.hexdigest()


@dataclass
class CacheEntry:
    key: str
    artifact: Path
    manifest: dict


class BuildCache:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else default_cache_dir()
        self.root.mkdir(parents=True, exist_ok=True)

    def lookup(self, key: str, artifact_name: str) -> CacheEntry | None:
        if not _plain_name(key) or not _plain_name(artifact_name):
            return None  # traversal is an honest miss, never a read
        d = self.root / key
        artifact, manifest_p = d / artifact_name, d / "manifest.json"
        if not artifact.is_file() or not manifest_p.is_file():
            return None
        try:
            manifest = json.loads(manifest_p.read_text())
        except (ValueError, OSError):
            return None
        if not isinstance(manifest, dict) or manifest.get("key") != key:
            return None  # non-object manifest: corrupt, honest miss
        digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
        if digest != manifest.get("artifact_sha256"):
            return None  # corrupted/tampered: honest miss, caller rebuilds
        return CacheEntry(key, artifact, manifest)

    def store(self, key: str, artifact: Path, meta: dict) -> CacheEntry:
        if not _plain_name(key) or not _plain_name(artifact.name):
            raise ValueError("cache key/artifact must be a plain name")
        d = self.root / key
        d.mkdir(parents=True, exist_ok=True)
        dest = d / artifact.name
        data = artifact.read_bytes()
        tmp = d / (artifact.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
        manifest = {**meta, "key": key,
                    "artifact_sha256": hashlib.sha256(data).hexdigest()}
        mtmp = d / "manifest.json.tmp"
        mtmp.write_text(json.dumps(manifest, indent=1, sort_keys=True))
        os.replace(mtmp, d / "manifest.json")
        return CacheEntry(key, dest, manifest)


# Declared physics: hashing is CPU, cache file IO is io.  The
# lookup/store methods do both; io dominates wall time.
content_key.__nm_work_kind__ = "cpu"  # type: ignore[attr-defined]
BuildCache.lookup.__nm_work_kind__ = "io"  # type: ignore[attr-defined]
BuildCache.store.__nm_work_kind__ = "io"  # type: ignore[attr-defined]
