"""The archives department as a complete corporation.

The archive specialists (``core.py``: the Archivist, magic-byte
identification, traversal-safe extraction, nested/password archives,
the bundle seam) already cover the domain verbs. This organ is the
corporation around them — every department a Hollywood/Google/Apple
grade operation has around its specialists, composed into the one
system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and its
  responsibility, declared in one place (:data:`SPECIALISTS`): format
  identification, container engines (zip / tar family / single-file
  codecs / external 7z+rar), extraction safety, member surgery,
  digest/ingest, the bundle seam, the index, the pipeline lanes.
- **Pipeline lanes** — batch identify/info/list/hash/verify/extract/
  create work runs on bounded thread lanes sized by the profile-aware
  runtime tune (``core.runtune`` sizing envelope) with an owner
  override that is unlimited; capability never shrinks with the
  profile, only lane width adapts (capability invariants). Each batch
  owns its lanes, so no caller — and never the owner-interactive
  lane — waits behind another caller's serial queue. Results keep
  input order (per-key ordering); one bad archive never sinks the
  batch (error isolation / recovery).
- **State / index / cache** — :class:`ArchiveIndex` is the durable
  store: schema-versioned JSON, atomic write, migration from the
  legacy plain shape, corrupt-index quarantine + rebuild, and a
  stat-keyed cache (path + mtime_ns + size) so a re-scan of unchanged
  archives is stat-only while changed bytes always re-inspect.
  Member-name search rides an inverted token index.
- **Metrics / observability** — per-action counters, latencies and
  failure counts, plus a health/status surface (formats, external
  engines, caps, lanes, index, learning).
- **Recovery / supervision** — corrupt index quarantine, per-item
  batch error isolation, retry with backoff for transient IO on the
  index store, fail-open learning/metrics (they never break archive
  work), honest partials from the Archivist itself.
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true label
  (errored = failure, partial extraction = failure slice, a verify
  mismatch = failure, never dressed as success), lazily and
  optionally: if the shared organ is absent the local ledger still
  counts. ``learning_stats`` consumes ``department_learning_stats``
  and ``evolution_targets`` so the department reads what it learns.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.archives`` (demo / doctor / health / json)
  prove the department operable alone, including parallel-vs-serial
  hash timing and cold-vs-cached index timing on the same bytes.

Owner sovereignty: ``NM_ARCHIVES_WORKERS`` (or an explicit
``workers=``) overrides lane width without limit; ``0`` means
unlimited lanes sized to the work; ``owner=True`` batches get a lane
per item immediately. Nothing here gates, filters or refuses the
owner's archives; the Archivist's traversal/bomb guards are safety
against hostile archives, owner-tunable via their registered caps.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import functools
import json
import logging
import os
import shutil
import tarfile
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "INDEX_SCHEMA",
    "ArchiveIndex",
    "archives_health",
    "create_many",
    "detect_many",
    "extract_many",
    "info_many",
    "learned",
    "learning_stats",
    "list_many",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "scan_archives",
    "self_proof",
    "sha256_many",
    "suppress_learning",
    "verify_many",
    "with_retry",
]

DEPARTMENT = "archives"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "identify": {"module": "nomorals.archives.core",
                 "responsibility": "magic-byte format identification, "
                                   "filename-encoding surfacing"},
    "engines": {"module": "nomorals.archives.core",
                "responsibility": "zip / tar family / gzip / bzip2 / xz "
                                  "stdlib engines + external 7z/rar"},
    "extract-safety": {"module": "nomorals.archives.core",
                       "responsibility": "traversal-safe extraction, "
                                         "bomb budgets, nested archives, "
                                         "honest partials, passwords"},
    "member-surgery": {"module": "nomorals.archives.core",
                       "responsibility": "create / append / remove "
                                         "members, single-file compress"},
    "digest": {"module": "nomorals.archives.core",
               "responsibility": "archive + directory digest into "
                                 "knowledge graph and memory"},
    "bundle-seam": {"module": "nomorals.archives.core",
                    "responsibility": "one manifest bundle format for "
                                      "every family: create / open / "
                                      "verify / extract / read"},
    "tool-surface": {"module": "nomorals.archives.core",
                     "responsibility": "the registered `archive` brain "
                                       "tool (register)"},
    "index": {"module": "nomorals.archives.department",
              "responsibility": "durable archive index/store, stat "
                                "cache, member search, migration, "
                                "corrupt-index quarantine + rebuild"},
    "pipeline": {"module": "nomorals.archives.department",
                 "responsibility": "parallel batch lanes, per-key "
                                   "ordering, owner lane, backpressure "
                                   "by lane width, error isolation"},
    "corporation": {"module": "nomorals.archives.department",
                    "responsibility": "metrics, health/status, audit "
                                      "counters, recovery supervision, "
                                      "learning/evolution, QA, "
                                      "standalone proof, docs"},
}

#: Archive-index store schema. v0 was a bare {path: entry} dict.
INDEX_SCHEMA = 1

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "archives_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one archives outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked/unsafe route passes ``status="denied"`` and is never
    counted as incompetence or success). Lazy optional import of the
    shared contract; fail-open — learning never breaks archive work.
    """
    _count(action, success, latency_ms)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared("archives", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("archives learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def learned(action: str, *,
            verdict: Callable[[Any], tuple[bool, str]] | None = None):
    """Decorator: one true-labelled outcome per outermost call.

    Nested department calls are suppressed (the outer surface owns
    the record, so ``create`` → ``info`` teaches once, as create).
    ``verdict`` maps a returned result to ``(success, detail)`` for
    honest-partial surfaces (a partial extraction, a verify
    mismatch, an unreadable info note are failures, not successes).
    Exceptions record failure and re-raise unchanged. Detail never
    carries arguments — passwords and paths stay out of the ledger.
    """

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if _suppressed.get():
                return fn(*args, **kwargs)
            started = time.perf_counter()
            try:
                with suppress_learning():
                    result = fn(*args, **kwargs)
            except Exception as exc:
                record_outcome(
                    action, False,
                    detail=f"errored: {type(exc).__name__}: {exc}"[:300],
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise
            success, detail = (verdict(result) if verdict
                               else (True, ""))
            record_outcome(
                action, success, detail=detail,
                latency_ms=(time.perf_counter() - started) * 1000)
            return result

        return wrapper

    return decorate


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: Any = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats("archives")
        targets = [t for t in evolution_targets()
                   if isinstance(t, dict)
                   and t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel archive work.

    Precedence: explicit ``workers`` > ``NM_ARCHIVES_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized to
    the work itself. Capability is invariant: every profile runs the
    same identify/hash/verify/extract; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_ARCHIVES_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached 30 s."""
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 owner: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the lanes
    finish. Each call owns its pool — backpressure is the lane
    width, and no batch ever queues behind another batch; an
    ``owner=True`` (owner-interactive lane) batch gets a lane per
    item immediately. With ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot instead of sinking
    the batch (recovery); without it the first failure in input
    order raises, deterministically.
    """
    seq = list(items)
    if not seq:
        return []
    width = len(seq) if owner else resolve_workers(workers,
                                                    items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="archives-lane") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out


def with_retry(fn: Callable[[], Any], *, attempts: int = 3,
               backoff_s: float = 0.05,
               retry_on: tuple[type[BaseException], ...] = (OSError,),
               ) -> Any:
    """Retry transient IO with exponential backoff (recovery).

    ``attempts`` is owner-tunable and unlimited in spirit (0/negative
    means keep trying until success — the owner's call, stated, not
    a silent infinite loop: the default is a finite 3).
    """
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn()
        except retry_on:
            if attempts > 0 and attempt >= attempts:
                raise
            time.sleep(backoff_s * (2 ** (attempt - 1)))


# ---------------------------------------------------------------------------
# Durable index / store: schema, migration, cache, quarantine, search
# ---------------------------------------------------------------------------

def _inspect_path(path: Path) -> dict[str, Any]:
    """Format + members for one archive file (index specialist)."""
    from .core import detect_format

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
        self._lock = threading.Lock()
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
            self.entries = {str(k): dict(v) for k, v in entries.items()
                            if isinstance(v, dict)}
        except Exception as exc:  # noqa: BLE001 — quarantine + rebuild
            quarantine = path.with_name(
                f"{path.name}.corrupt-{int(time.time())}")
            try:
                os.replace(path, quarantine)
                note = f"quarantined corrupt index to {quarantine.name}"
            except OSError:
                note = "corrupt index could not be quarantined"
            self.recovery.append(
                f"{note} ({type(exc).__name__}: {exc})"[:300])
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
        payload = {"schema": INDEX_SCHEMA, "department": DEPARTMENT,
                   "saved_at": time.time(), "entries": self.entries}
        text = json.dumps(payload, indent=1, sort_keys=True)

        def _write() -> None:
            assert self.store_path is not None
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.store_path.with_name(
                f"{self.store_path.name}.tmp-{os.getpid()}-"
                f"{threading.get_ident()}")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.store_path)

        with_retry(_write)
        return {"saved": True, "entries": len(self.entries),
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
        from .core import sha256_file

        seq = [Path(p) for p in paths]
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
                return {"path": key, "ok": True, "cache_hit": True}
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
               member: str = "") -> dict[str, Any]:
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
        pool = (self.entries if candidates is None else
                {p: self.entries[p] for p in candidates
                 if p in self.entries})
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
            out.append(entry)
        return {"count": len(out), "entries": out,
                "elapsed_s": round(time.perf_counter() - started, 4)}

    def duplicates(self) -> dict[str, Any]:
        """Same-bytes archive groups by indexed SHA-256."""
        by_hash: dict[str, list[str]] = {}
        for path, entry in self.entries.items():
            digest = entry.get("sha256")
            if digest:
                by_hash.setdefault(str(digest), []).append(path)
        groups = [{"sha256": h, "paths": sorted(ps)}
                  for h, ps in sorted(by_hash.items()) if len(ps) > 1]
        return {"groups": groups, "count": len(groups)}

    def stats(self) -> dict[str, Any]:
        """Index status for health/observability."""
        by_format: dict[str, int] = {}
        total = 0
        for entry in self.entries.values():
            by_format[str(entry.get("format") or "unknown")] = \
                by_format.get(str(entry.get("format") or "unknown"),
                              0) + 1
            total += int(entry.get("size") or 0)
        return {"schema": INDEX_SCHEMA,
                "store": str(self.store_path) if self.store_path
                else None,
                "entries": len(self.entries), "by_format": by_format,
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


# ---------------------------------------------------------------------------
# Batch pipeline surface (parallel, order-preserving, error-isolated)
# ---------------------------------------------------------------------------

def _batch(action: str, results: list[Any], started: float,
           workers: int) -> dict[str, Any]:
    failed = sum(1 for r in results
                 if isinstance(r, dict) and r.get("ok") is False)
    elapsed = time.perf_counter() - started
    record_outcome(action, failed == 0,
                   detail=f"{len(results)} items, {failed} failed",
                   latency_ms=elapsed * 1000)
    return {"action": action, "count": len(results),
            "ok_count": len(results) - failed, "failed": failed,
            "results": results, "workers": workers,
            "elapsed_s": round(elapsed, 4)}


def _run_batch(action: str, fn: Callable[[Any], Any],
               items: Sequence[Any], workers: int | None,
               owner: bool) -> dict[str, Any]:
    seq = list(items)
    started = time.perf_counter()
    width = len(seq) if owner and seq else resolve_workers(
        workers, items=len(seq) or None)
    with suppress_learning():
        results = parallel_map(fn, seq, workers=workers, owner=owner,
                               capture_errors=True)
    return _batch(action, results, started, width)


def detect_many(paths: Iterable[str | Path], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """Identify many files by magic bytes, in parallel."""
    from .core import detect_format

    return _run_batch(
        "detect_many",
        lambda p: {"path": str(p), "format": detect_format(p),
                   "ok": True},
        list(paths), workers, owner)


def info_many(context: Any, paths: Iterable[str], *,
              workers: int | None = None,
              owner: bool = False) -> dict[str, Any]:
    """Archivist.info over many workspace paths, in parallel."""
    from .core import Archivist

    def one(path: str) -> dict[str, Any]:
        info = Archivist(context).info(path)
        return {**info, "ok": not str(
            info.get("note") or "").startswith("unreadable")}

    return _run_batch("info_many", one, list(paths), workers, owner)


def list_many(context: Any, paths: Iterable[str], *,
              workers: int | None = None,
              owner: bool = False) -> dict[str, Any]:
    """Archivist.list over many workspace paths, in parallel."""
    from .core import Archivist

    return _run_batch(
        "list_many",
        lambda p: {**Archivist(context).list(p), "ok": True},
        list(paths), workers, owner)


def sha256_many(paths: Iterable[str | Path], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """Streaming SHA-256 over many files, in parallel lanes."""
    from .core import sha256_file

    return _run_batch(
        "sha256_many",
        lambda p: {"path": str(p), "sha256": sha256_file(p),
                   "ok": True},
        list(paths), workers, owner)


def verify_many(paths: Iterable[str | Path], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """verify_bundle over many bundles, in parallel (member hashing
    inside each bundle is parallel too — see core.verify_bundle)."""
    from .core import verify_bundle

    return _run_batch(
        "verify_many",
        lambda p: {**verify_bundle(p)},
        list(paths), workers, owner)


def extract_many(context: Any,
                 jobs: Iterable[tuple[str, str] | dict[str, Any]], *,
                 workers: int | None = None,
                 owner: bool = False) -> dict[str, Any]:
    """Extract many archives (each to its own dest), in parallel.

    Per-key ordering: each job's dest is its own, so lanes never
    contend on one tree; a partial extraction is a failed item
    under its true label, never a silent success.
    """
    from .core import Archivist

    def one(job: Any) -> dict[str, Any]:
        if isinstance(job, dict):
            path, dest = job["path"], job.get("dest", "")
            password = job.get("password")
        else:
            path, dest = job
            password = None
        out = Archivist(context).extract(path, dest=dest,
                                         password=password)
        return {**out, "ok": not out.get("skipped_count")}

    return _run_batch("extract_many", one, list(jobs), workers, owner)


def create_many(context: Any, jobs: Iterable[dict[str, Any]], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """Create many archives ({paths, dest, fmt}) in parallel."""
    from .core import Archivist

    def one(job: dict[str, Any]) -> dict[str, Any]:
        out = Archivist(context).create(
            list(job["paths"]), job["dest"],
            fmt=job.get("fmt", "zip"),
            arc_base=job.get("arc_base", ""),
            password=job.get("password"))
        return {**out, "ok": True}

    return _run_batch("create_many", one, list(jobs), workers, owner)


_ARCHIVE_SUFFIXES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2",
                     ".tbz2", ".tar.xz", ".txz", ".gz", ".bz2", ".xz",
                     ".7z", ".rar", ".zst")


def scan_archives(root: str | Path, *,
                  index: ArchiveIndex | None = None,
                  workers: int | None = None, owner: bool = False,
                  extensions_only: bool = False) -> dict[str, Any]:
    """Find every archive under ``root`` and (re)index it.

    Default identification is by magic bytes over every file — a
    renamed archive is still an archive (universal, no extension
    gate). ``extensions_only`` is the owner's fast path for huge
    trees. Detection and indexing both run on parallel lanes.
    """
    base = Path(root)
    started = time.perf_counter()
    files = sorted(f for f in base.rglob("*") if f.is_file()) \
        if base.is_dir() else []
    if extensions_only:
        files = [f for f in files
                 if f.name.lower().endswith(_ARCHIVE_SUFFIXES)]
    detected = detect_many(files, workers=workers, owner=owner)
    archives = [Path(r["path"]) for r in detected["results"]
                if r.get("format") not in (None, "unknown")]
    idx = index if index is not None else ArchiveIndex()
    refreshed = idx.refresh(archives, workers=workers, owner=owner)
    return {"root": str(base), "files_seen": len(files),
            "archives_found": len(archives),
            "by_format": idx.stats()["by_format"],
            "index": refreshed,
            "elapsed_s": round(time.perf_counter() - started, 4)}


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def archives_health(index: ArchiveIndex | None = None) -> dict[str, Any]:
    """Department health: specialists, engines, caps, lanes, index,
    metrics, learning. Never raises."""
    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "formats": {
            "stdlib": ["zip", "tar", "tar.gz", "tar.bz2", "tar.xz",
                       "gzip", "bzip2", "xz"],
            "external": {
                "7z": shutil.which("7z") or shutil.which("7za")
                or shutil.which("7zr") or None,
                "rar": shutil.which("unrar") or shutil.which("unar")
                or None,
            },
            "bundle_containers": ["zip", "tar", "tar.gz", "tar.bz2",
                                  "tar.xz"],
        },
        "caps_env": ["NM_ARCHIVE_MAX_LIST",
                     "NM_ARCHIVE_MAX_EXTRACT_FILES",
                     "NM_ARCHIVE_MAX_EXTRACT_MB",
                     "NM_ARCHIVE_MAX_NEST_DEPTH"],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_ARCHIVES_WORKERS",
                  "owner_lane": "per-batch lanes; owner=True gets a "
                                "lane per item, never a serial queue"},
    }
    if index is not None:
        try:
            report["index"] = index.stats()
            if report["index"]["recovery"]:
                report["status"] = "degraded-recovered"
        except Exception as exc:  # noqa: BLE001 — health never raises
            report["status"] = "degraded"
            report["index_error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: identification, safety, bundle seam, lanes, index
    cache + corrupt recovery, retry/backoff, learning wiring."""
    from .core import (create_bundle, detect_magic_bytes,
                       is_safe_member_name, verify_bundle)

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("magic-zip", detect_magic_bytes(b"PK\x03\x04rest") == "zip")
    check("magic-unknown", detect_magic_bytes(b"plain text") == "unknown")
    check("member-traversal-refused",
          not is_safe_member_name("../escape")[0])
    check("member-safe", is_safe_member_name("docs/a.txt")[0])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bundle = root / "qa.tar.gz"
        create_bundle(bundle, [("a.txt", b"alpha"),
                               ("b/c.txt", b"gamma")],
                      created_by="archives-qa", kind="qa")
        verdict = verify_bundle(bundle)
        check("bundle-roundtrip", verdict["ok"]
              and verdict["checked"] == 2, str(verdict["problems"]))
        index = ArchiveIndex(root / "index.json")
        first = index.refresh([bundle])
        second = index.refresh([bundle])
        check("index-cache-hit", first["cache_hits"] == 0
              and second["cache_hits"] == 1)
        check("index-member-search",
              index.search(member="c.txt")["count"] == 1)
        index.save()
        (root / "index.json").write_text("{corrupt", encoding="utf-8")
        recovered = ArchiveIndex(root / "index.json")
        check("index-corrupt-quarantine",
              bool(recovered.recovery)
              and any(p.name.startswith("index.json.corrupt-")
                      for p in root.iterdir()))
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise OSError("transient")
        return "landed"

    check("retry-backoff",
          with_retry(flaky, attempts=3, backoff_s=0.001) == "landed")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof: demo pipeline + parallel/cache speed proof
# ---------------------------------------------------------------------------

class _DemoSettings:
    """Minimal settings seam so the proof runs with no live system."""

    def __init__(self, workspace: Path) -> None:
        self.workspace_dir = str(workspace)


class _DemoContext:
    def __init__(self, workspace: Path) -> None:
        self.settings = _DemoSettings(workspace)
        self.extras: dict[str, Any] = {}


def self_proof(*, archives: int = 16, size_kib: int = 2048,
               ) -> dict[str, Any]:
    """Standalone proof in an isolated temp workspace.

    Create (parallel) → identify → index cold → index cached
    (stat-only) → member search → bundle verify (parallel) →
    extract (parallel) → corrupt-archive honest failure → QA, plus
    serial-vs-parallel SHA-256 timing on the same bytes. Raises on
    any failed step; the caller reports.
    """
    from .core import Archivist, create_bundle, sha256_file

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="nm-archives-proof-") as tmp:
        root = Path(tmp)
        ctx = _DemoContext(root)
        import hashlib as _hashlib

        # Incompressible deterministic payload: archive bytes (and
        # therefore hash work) are real, not deflate-collapsed.
        payload = _hashlib.shake_256(
            b"nomorals-archives-proof").digest(size_kib * 1024)
        jobs = []
        for i in range(archives):
            src = root / f"src-{i:02d}.txt"
            src.write_bytes(payload + f"\n{i}\n".encode())
            fmt = "zip" if i % 2 == 0 else "tar.gz"
            jobs.append({"paths": [src.name],
                         "dest": f"proof-{i:02d}.{fmt}", "fmt": fmt})
        created = create_many(ctx, jobs)
        assert created["failed"] == 0, f"create_many failed: {created}"
        archive_paths = [root / job["dest"] for job in jobs]

        # Speed proof: same bytes, serial hash vs parallel lanes.
        resolve_workers(items=len(archive_paths))  # warm lane sizing
        t0 = time.perf_counter()
        serial = [sha256_file(p) for p in archive_paths]
        serial_s = time.perf_counter() - t0
        hashed = sha256_many(archive_paths)
        parallel = [r["sha256"] for r in hashed["results"]]
        assert serial == parallel, "parallel hashes differ from serial"

        index = ArchiveIndex(root / "archives-index.json")
        cold = index.refresh(archive_paths)
        assert cold["failed"] == 0 and cold["cache_hits"] == 0
        t0 = time.perf_counter()
        cached = index.refresh(archive_paths)
        cached_s = time.perf_counter() - t0
        assert cached["cache_hits"] == archives, \
            "re-scan did not reuse the index cache"
        index.save()
        found = index.search(member="src-01")
        assert found["count"] >= 1, "member search missed"
        scan = scan_archives(root, extensions_only=True)
        assert scan["archives_found"] >= archives

        bundles = []
        for i in range(8):
            dest = root / f"bundle-{i}.tar.gz"
            create_bundle(dest, [(f"m{j}.txt", payload[:4096])
                                 for j in range(6)],
                          created_by="archives-proof", kind="proof")
            bundles.append(dest)
        verified = verify_many(bundles)
        assert verified["failed"] == 0, f"verify failed: {verified}"

        extracted = extract_many(ctx, [
            (job["dest"], f"out-{i:02d}")
            for i, job in enumerate(jobs[:8])])
        assert extracted["failed"] == 0, f"extract failed: {extracted}"

        # Honest failure: a corrupt archive teaches as failure.
        (root / "corrupt.zip").write_bytes(b"PK\x03\x04" + b"\x00" * 64)
        corrupt = Archivist(ctx).info("corrupt.zip")
        assert corrupt.get("note"), "corrupt archive not named"

        qa = qa_self_check()
        assert qa["ok"], f"qa failed: {qa}"
        result = {
            "department": DEPARTMENT, "ok": True,
            "archives_created": created["ok_count"],
            "create_workers": created["workers"],
            "index_entries": index.stats()["entries"],
            "member_search_hits": found["count"],
            "scan_archives_found": scan["archives_found"],
            "bundles_verified": verified["ok_count"],
            "extracted": extracted["ok_count"],
            "corrupt_note": corrupt["note"][:80],
            "speed": {
                "serial_hash_s": round(serial_s, 4),
                "parallel_hash_s": hashed["elapsed_s"],
                "speedup": round(serial_s / hashed["elapsed_s"], 2)
                if hashed["elapsed_s"] else None,
                "workers": hashed["workers"],
                "hashes_equal": serial == parallel,
                "cold_index_s": cold["elapsed_s"],
                "cached_rescan_s": round(cached_s, 4),
                "cache_hits": cached["cache_hits"],
                "note": "hash lanes parallelise IO/latency-bound "
                        "scans; on a CPU-starved box serial hashing "
                        "of cached bytes can win — measured, not "
                        "asserted. Cached re-scan is stat-only.",
            },
            "qa": qa,
            "health_status": archives_health(index)["status"],
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.archives [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.archives",
        description="Archives department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(archives_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": archives_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"archives department standalone proof: ok "
                  f"({proof['archives_created']} created on "
                  f"{proof['create_workers']} lanes, "
                  f"{proof['index_entries']} indexed, "
                  f"serial hash {sp['serial_hash_s']}s vs parallel "
                  f"{sp['parallel_hash_s']}s (hashes equal), "
                  f"cached re-scan {sp['cached_rescan_s']}s "
                  f"({sp['cache_hits']} cache hits), "
                  f"{proof['bundles_verified']} bundles verified, "
                  f"{proof['extracted']} extracted, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"archives department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
