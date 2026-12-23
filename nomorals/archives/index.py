"""Archives index department: durable store + member search.

:class:`ArchiveIndex` is the department's durable store:
schema-versioned JSON, atomic write with retry/backoff,
migration from the legacy plain shape, corrupt-index quarantine
+ rebuild, and a stat-keyed cache (path + mtime_ns + size) so a
re-scan of unchanged archives is stat-only while changed bytes
always re-inspect. Member-name search rides an inverted token
index; duplicate detection groups by indexed SHA-256.
"""

from __future__ import annotations

import json
import os
import tarfile
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterable, Optional

from .learning import DEPARTMENT, record_outcome, suppress_learning
from .pipeline import parallel_map, resolve_workers, with_retry

__all__ = ["INDEX_SCHEMA", "ArchiveIndex"]

INDEX_SCHEMA = 1


def _inspect_path(path: Path) -> dict[str, Any]:
    """Format + members for one archive file (index specialist)."""
    from .identify import detect_format

    fmt = detect_format(path)
    entry: dict[str, Any] = {"path": str(path), "format": fmt,
                             "entries": 0, "total_bytes": 0,
                             "members": []}
    try:
        if fmt == "zip":
            with zipfile.ZipFile(path) as zf:
                infos = zf.infolist()
                entry["entries"] = len(infos)
                entry["total_bytes"] = sum(i.file_size for i in infos)
                entry["members"] = [i.filename for i in infos]
                entry["encrypted"] = any(i.flag_bits & 0x1
                                          for i in infos)
        elif fmt in ("tar", "tar.gz", "tar.bz2", "tar.xz"):
            with tarfile.open(path) as tf:
                members = tf.getmembers()
                entry["entries"] = len(members)
                entry["total_bytes"] = sum(m.size for m in members)
                entry["members"] = [m.name for m in members]
        elif fmt in ("gzip", "bzip2", "xz"):
            entry["entries"] = 1
            entry["members"] = [path.stem]
        elif fmt in ("7z", "rar"):
            entry["note"] = "external engine lists members on demand"
        else:
            entry["note"] = "not a recognized archive"
    except Exception as exc:  # noqa: BLE001 — named, indexed as such
        entry["error"] = f"{type(exc).__name__}: {exc}"[:300]
    return entry


class ArchiveIndex:
    """Durable archive index: the department's store.

    Entries are keyed by absolute path and validated by
    ``(mtime_ns, size)`` — unchanged bytes are a cache hit (stat
    only), changed bytes always re-inspect, so the index can never
    silently describe a different archive. Persistence is schema-
    versioned JSON written atomically (tmp + replace, retry with
    backoff); a corrupt store is quarantined beside itself and the
    index rebuilds empty (recovery), never a crash and never a
    silent overwrite of the evidence. The legacy v0 plain
    ``{path: entry}`` shape migrates on load.
    """

    def __init__(self, store_path: str | Path | None = None) -> None:
        self.store_path = Path(store_path) if store_path else None
        self.entries: dict[str, dict[str, Any]] = {}
        self.recovery: list[str] = []
        self._lock = threading.RLock()
        self._member_tokens: dict[str, set[str]] = {}
        if self.store_path is not None:
            self.load()

    # -- persistence --------------------------------------------------
    def load(self) -> dict[str, Any]:
        """Load (and migrate/quarantine) the store. Never raises."""
        path = self.store_path
        if path is None or not path.is_file():
            return {"loaded": 0, "recovery": list(self.recovery)}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "entries" in data:
                schema = int(data.get("schema", 0))
                if schema > INDEX_SCHEMA:
                    raise ValueError(
                        f"index schema {schema} newer than "
                        f"{INDEX_SCHEMA}")
                entries = data.get("entries") or {}
            elif isinstance(data, dict):
                entries = data  # v0 legacy plain mapping: migrate
                self.recovery.append("migrated v0 index store")
            else:
                raise ValueError("index store is not an object")
            if not isinstance(entries, dict):
                raise ValueError("index entries are not an object")
            with self._lock:
                self.entries = {str(k): dict(v)
                                for k, v in entries.items()
                                if isinstance(v, dict)}
        except Exception as exc:  # noqa: BLE001 — quarantine + rebuild
            quarantine = path.with_name(
                f"{path.name}.corrupt-{int(time.time())}-"
                f"{uuid.uuid4().hex[:8]}")
            try:
                os.replace(path, quarantine)
                note = f"quarantined corrupt index to {quarantine.name}"
            except OSError:
                note = "corrupt index could not be quarantined"
            self.recovery.append(
                f"{note} ({type(exc).__name__}: {exc})"[:300])
            with self._lock:
                self.entries = {}
            record_outcome("index_load", False,
                           detail=f"corrupt index recovered: {exc}"[:300])
        self._rebuild_tokens()
        return {"loaded": len(self.entries),
                "recovery": list(self.recovery)}

    def save(self) -> dict[str, Any]:
        """Atomically persist the index (retry with backoff)."""
        if self.store_path is None:
            return {"saved": False, "reason": "in-memory index"}
        with self._lock:
            snapshot = {k: dict(v) for k, v in self.entries.items()}
        payload = {"schema": INDEX_SCHEMA, "department": DEPARTMENT,
                   "saved_at": time.time(), "entries": snapshot}
        text = json.dumps(payload, indent=1, sort_keys=True)

        def _write() -> None:
            assert self.store_path is not None
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.store_path.with_name(
                f"{self.store_path.name}.tmp-{os.getpid()}-"
                f"{uuid.uuid4().hex[:12]}")
            try:
                with open(tmp, "w", encoding="utf-8") as fh:
                    fh.write(text)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, self.store_path)
            finally:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

        with_retry(_write)
        return {"saved": True, "entries": len(snapshot),
                "path": str(self.store_path)}

    def _rebuild_tokens(self) -> None:
        tokens: dict[str, set[str]] = {}
        for path, entry in self.entries.items():
            for member in entry.get("members") or []:
                for token in _tokens(str(member)):
                    tokens.setdefault(token, set()).add(path)
            for token in _tokens(Path(path).name):
                tokens.setdefault(token, set()).add(path)
        self._member_tokens = tokens

    # -- pipeline ------------------------------------------------------
    def refresh(self, paths: Iterable[str | Path], *,
                workers: int | None = None, owner: bool = False,
                include_hash: bool = True) -> dict[str, Any]:
        """Index ``paths`` in parallel; unchanged bytes hit the cache."""
        from .digest import sha256_file

        seen: set[str] = set()
        seq = []
        for raw in paths:
            path = Path(raw)
            key = str(path.resolve()) if path.exists() else str(path)
            if key not in seen:
                seen.add(key)
                seq.append(path)
        started = time.perf_counter()

        def one(path: Path) -> dict[str, Any]:
            key = str(path.resolve()) if path.exists() else str(path)
            try:
                stat = path.stat()
            except OSError as exc:
                return {"path": key, "ok": False,
                        "error": f"{type(exc).__name__}: {exc}"}
            with self._lock:
                cached = self.entries.get(key)
            if cached is not None \
                    and cached.get("mtime_ns") == stat.st_mtime_ns \
                    and cached.get("size") == stat.st_size \
                    and (cached.get("sha256") or not include_hash):
                # A cached error is still an error under its true
                # label — a cache hit never launders a failure.
                return {"path": key,
                        "ok": "error" not in cached,
                        "cache_hit": True,
                        **({"error": cached["error"]}
                           if "error" in cached else {})}
            entry = _inspect_path(path)
            entry.update(path=key, mtime_ns=stat.st_mtime_ns,
                         size=stat.st_size, indexed_at=time.time())
            if include_hash:
                try:
                    entry["sha256"] = sha256_file(path)
                except OSError as exc:
                    entry["error"] = (entry.get("error")
                                      or f"{type(exc).__name__}: {exc}")
            with self._lock:
                self.entries[key] = entry
            return {"path": key, "ok": "error" not in entry,
                    "cache_hit": False,
                    **({"error": entry["error"]}
                       if "error" in entry else {})}

        with suppress_learning():
            results = parallel_map(one, seq, workers=workers,
                                   owner=owner, capture_errors=True)
        self._rebuild_tokens()
        hits = sum(1 for r in results if r.get("cache_hit"))
        failed = sum(1 for r in results if not r.get("ok"))
        elapsed = time.perf_counter() - started
        record_outcome(
            "index_refresh", failed == 0,
            detail=(f"{len(seq)} paths, {hits} cache hits, "
                    f"{failed} failed"),
            latency_ms=elapsed * 1000)
        return {"indexed": len(seq) - failed, "cache_hits": hits,
                "refreshed": len(seq) - hits - failed,
                "failed": failed, "results": results,
                "workers": len(seq) if owner else resolve_workers(
                    workers, items=len(seq) or None),
                "elapsed_s": round(elapsed, 4)}

    def prune(self) -> dict[str, Any]:
        """Drop entries whose file is gone (index hygiene)."""
        with self._lock:
            gone = [p for p in self.entries if not Path(p).exists()]
            for p in gone:
                del self.entries[p]
        if gone:
            self._rebuild_tokens()
        return {"pruned": len(gone), "entries": len(self.entries)}

    def search(self, query: str = "", *, format: str = "",
               member: str = "",
               limit: int | None = None) -> dict[str, Any]:
        """Search the index by words / format / member substring.

        Word candidates come from the inverted token index (member
        names + file names); every candidate is then verified against
        the full entry text, so semantics stay exact substring match.
        """
        started = time.perf_counter()
        words = (query or "").strip().lower().split()
        want_format = (format or "").strip().lower()
        want_member = (member or "").strip().lower()
        candidates: set[str] | None = None
        for word in words:
            # A hyphenated word ("proof-01") is several index
            # tokens; candidates intersect per subtoken, then the
            # full word is verified as an exact substring below.
            for sub in _tokens(word) or {word}:
                hits: set[str] = set()
                for token, paths in self._member_tokens.items():
                    if sub in token:
                        hits |= paths
                candidates = hits if candidates is None \
                    else candidates & hits
        with self._lock:
            snapshot = {p: dict(e) for p, e in self.entries.items()}
        pool = (snapshot if candidates is None else
                {p: snapshot[p] for p in candidates
                 if p in snapshot})
        out = []
        for path in sorted(pool):
            entry = pool[path]
            if want_format and entry.get("format") != want_format:
                continue
            members = entry.get("members") or []
            if want_member and not any(
                    want_member in str(m).lower() for m in members):
                continue
            if words:
                hay = " ".join([path, str(entry.get("format") or "")]
                               + [str(m) for m in members]).lower()
                if not all(w in hay for w in words):
                    continue
            out.append(dict(entry))
        total = len(out)
        if limit is not None:
            if isinstance(limit, bool) or not isinstance(limit, int) \
                    or limit < 0:
                raise ValueError(
                    f"limit must be a non-negative int or None, "
                    f"got {limit!r}")
            out = out[:limit]
        return {"count": len(out), "total": total, "entries": out,
                "elapsed_s": round(time.perf_counter() - started, 4)}

    def duplicates(self) -> dict[str, Any]:
        """Same-bytes archive groups by indexed SHA-256."""
        with self._lock:
            snapshot = dict(self.entries)
        by_hash: dict[str, list[str]] = {}
        for path, entry in snapshot.items():
            digest = entry.get("sha256")
            if digest:
                by_hash.setdefault(str(digest), []).append(path)
        groups = [{"sha256": h, "paths": sorted(ps)}
                  for h, ps in sorted(by_hash.items()) if len(ps) > 1]
        return {"groups": groups, "count": len(groups)}

    def stats(self) -> dict[str, Any]:
        """Index status for health/observability."""
        with self._lock:
            snapshot = list(self.entries.values())
            entry_count = len(self.entries)
        by_format: dict[str, int] = {}
        total = 0
        for entry in snapshot:
            by_format[str(entry.get("format") or "unknown")] = \
                by_format.get(str(entry.get("format") or "unknown"),
                              0) + 1
            try:
                total += int(entry.get("size") or 0)
            except (TypeError, ValueError):
                pass  # a corrupt size never crashes health
        return {"schema": INDEX_SCHEMA,
                "store": str(self.store_path) if self.store_path
                else None,
                "entries": entry_count, "by_format": by_format,
                "indexed_bytes": total,
                "member_tokens": len(self._member_tokens),
                "recovery": list(self.recovery)}


def _tokens(text: str) -> set[str]:
    out, current = set(), []
    for ch in text.lower():
        if ch.isalnum():
            current.append(ch)
        elif current:
            out.add("".join(current))
            current = []
    if current:
        out.add("".join(current))
    return out
