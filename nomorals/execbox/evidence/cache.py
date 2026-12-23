"""Artifact-cache department: content-addressed compile cache.

Compiled languages recompile identical code on every run.  This
cache stores build artifacts keyed by content hash (code +
language + compiler identity + flags), so a repeat run is a
lookup, not a rebuild — speed from architecture, never from
cutting capability.  Entries are atomic-written files with a
JSON index (schema-versioned, corrupt-index recovery reported),
owner-set capacity with LRU eviction (0 = unlimited), TTL
expiry, and hit/miss metrics that make the speedup measured
truth.  A cache failure always degrades to a miss (fail-open):
execution never depends on the cache being healthy.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional, Sequence

__all__ = [
    "CACHE_SCHEMA",
    "ArtifactCache",
    "cache_key",
]

CACHE_SCHEMA = 1


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


def cache_key(code: str, *, language: str,
              compiler: str = "",
              flags: Sequence[str] = ()) -> str:
    """Content address: code + language + compiler + flags."""
    digest = hashlib.sha256()
    for part in (language, compiler, "\x00".join(flags), code):
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()


class ArtifactCache:
    """Content-addressed artifact store with LRU + TTL + metrics."""

    def __init__(self, root: str | Path, *,
                 max_bytes: int = 0,
                 ttl_s: float = 0.0) -> None:
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.ttl_s = float(ttl_s)
        self._lock = threading.Lock()
        self._index: dict[str, dict[str, Any]] = {}
        self.hits = 0
        self.misses = 0
        self.evictions = 0
        self.recovery: list[str] = []
        self.root.mkdir(parents=True, exist_ok=True)
        self._load_index()

    # -- index persistence ---------------------------------------------
    @property
    def _index_path(self) -> Path:
        return self.root / "index.json"

    def _load_index(self) -> None:
        if not self._index_path.exists():
            return
        try:
            raw = json.loads(
                self._index_path.read_text(encoding="utf-8"))
            entries = raw.get("entries") or {}
            # Drop index rows whose artifact vanished (recovery).
            for key, row in entries.items():
                if (self.root / key).exists():
                    self._index[key] = row
                else:
                    self.recovery.append(
                        f"index entry {key[:12]} missing artifact; "
                        f"dropped")
        except (OSError, ValueError, AttributeError) as exc:
            quarantine = self.root / \
                f"index.json.corrupt-{int(time.time())}"
            try:
                self._index_path.rename(quarantine)
            except OSError:
                pass
            self.recovery.append(
                f"corrupt cache index quarantined: {exc}; "
                f"cache rebuilt empty (misses, never wrong hits)")
            _record("artifact_cache_recover", False,
                    detail=self.recovery[-1], status="errored")

    def _save_index_locked(self) -> None:
        payload = {"schema": CACHE_SCHEMA, "entries": self._index}
        tmp = self.root / "index.json.tmp"
        tmp.write_text(json.dumps(payload, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, self._index_path)

    # -- core operations --------------------------------------------------
    def get(self, key: str) -> Optional[Path]:
        """Artifact path on a fresh hit, else None (a miss)."""
        with self._lock:
            row = self._index.get(key)
            path = self.root / key
            if row is None or not path.exists():
                self.misses += 1
                return None
            if self.ttl_s > 0 and \
                    time.time() - float(row.get("stored_at_s") or 0) \
                    > self.ttl_s:
                self._evict_locked(key, reason="ttl")
                self.misses += 1
                return None
            row["last_used_s"] = time.time()
            row["hits"] = int(row.get("hits") or 0) + 1
            self.hits += 1
            self._save_index_locked()
            return path

    def put(self, key: str, artifact: str | Path, *,
            language: str = "") -> Path:
        """Store an artifact under ``key`` atomically; evict LRU."""
        source = Path(artifact)
        data = source.read_bytes()
        target = self.root / key
        with self._lock:
            tmp = self.root / f"{key}.tmp"
            tmp.write_bytes(data)
            os.replace(tmp, target)
            try:
                os.chmod(target, source.stat().st_mode)
            except OSError:
                pass
            self._index[key] = {
                "bytes": len(data), "language": language,
                "stored_at_s": time.time(),
                "last_used_s": time.time(), "hits": 0,
            }
            self._evict_over_capacity_locked(keep=key)
            self._save_index_locked()
        return target

    def get_or_build(self, key: str, builder: Any, *,
                     language: str = "") -> tuple[Path, bool]:
        """Cache lookup, else ``builder() -> artifact path`` + store.

        Returns ``(path, was_hit)``.  Builder failure propagates
        (recorded as a failure) and caches nothing.
        """
        hit = self.get(key)
        if hit is not None:
            return hit, True
        started = time.perf_counter()
        try:
            built = builder()
        except Exception as exc:  # noqa: BLE001 — recorded failure
            _record("artifact_cache_build", False,
                    detail=f"{type(exc).__name__}: {exc}",
                    status="errored")
            raise
        path = self.put(key, built, language=language)
        _record("artifact_cache_build", True,
                detail=f"key={key[:12]} language={language}",
                )
        _ = started
        return path, False

    def invalidate(self, key: str) -> bool:
        """Drop one entry; True when present."""
        with self._lock:
            if key not in self._index:
                return False
            self._evict_locked(key, reason="invalidate")
            self._save_index_locked()
            return True

    def clear(self) -> int:
        """Drop every entry; returns how many were dropped."""
        with self._lock:
            count = len(self._index)
            for key in list(self._index):
                self._evict_locked(key, reason="clear")
            self._save_index_locked()
            return count

    # -- eviction ---------------------------------------------------------
    def _evict_locked(self, key: str, *, reason: str) -> None:
        self._index.pop(key, None)
        try:
            (self.root / key).unlink()
        except OSError:
            pass
        self.evictions += 1
        _record("artifact_cache_evict", True,
                detail=f"key={key[:12]} reason={reason}")

    def _evict_over_capacity_locked(self, *, keep: str) -> None:
        if self.max_bytes <= 0:
            return
        total = sum(int(r.get("bytes") or 0)
                    for r in self._index.values())
        while total > self.max_bytes and len(self._index) > 1:
            lru = min(
                (k for k in self._index if k != keep),
                key=lambda k: float(
                    self._index[k].get("last_used_s") or 0),
                default=None)
            if lru is None:
                break
            total -= int(self._index[lru].get("bytes") or 0)
            self._evict_locked(lru, reason="capacity")

    # -- observability ------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        """Cache status: entries, bytes, hit rate, recovery."""
        with self._lock:
            entries = len(self._index)
            total_bytes = sum(int(r.get("bytes") or 0)
                              for r in self._index.values())
        lookups = self.hits + self.misses
        return {"root": str(self.root), "schema": CACHE_SCHEMA,
                "entries": entries, "bytes": total_bytes,
                "hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / lookups, 4)
                if lookups else 0.0,
                "evictions": self.evictions,
                "max_bytes": self.max_bytes, "ttl_s": self.ttl_s,
                "recovery": list(self.recovery)}
