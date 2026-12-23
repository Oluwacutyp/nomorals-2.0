"""Failure ledger for the Museum census — a complete department.

The Museum degrades instead of raising: an unreadable directory still
yields a partial size, an unreadable book still yields a card, one bad
learn doc still yields a census without that character — all by design,
so one broken exhibit never kills the whole census.  That contract is
sound for a user-facing flow, but the caught failures must never vanish
without a trace: a size reported complete when the walk died halfway, a
card with an empty digest, a character silently missing from the census
must not look identical to healthy behavior.  This ledger is that half
of the contract, run as a whole department:

- **Ledger specialist** — :func:`record_failure` (never raises, not
  even on a pathological ``__str__``), :func:`recent_failures`
  (O(limit), newest first), :func:`query` (site / type / time /
  text), :func:`groups` (fingerprint aggregation: the same failure
  10,000 times is one group with a count, first/last seen), and
  :func:`format_failures` (sanitized, truncated human block).
- **Durable store / writer lane** — persisted ring via
  ``core.failure_store`` (owner cap ``NM_CORE_FAILURES_MAX_ENTRIES``,
  0 = unlimited, read live).  Persistence runs on a dedicated
  coalescing writer lane: recording never waits on disk, a burst of
  failures collapses into the fewest snapshot saves, and
  :func:`flush` is the explicit durability barrier (also run at
  exit).  ``NM_MUSEUM_FAILURES_SYNC=1`` restores synchronous
  write-through for owners who prefer it.  The old design rewrote
  and fsynced the *entire* ledger under the lock on every record —
  quadratic I/O that serialized every Museum caller behind disk.
- **Retention / recovery** — :func:`prune` (keep-last / older-than)
  is epoch-guarded so neither a pending writer snapshot nor the
  store's cross-process merge can resurrect pruned entries;
  ``failure_count`` (ever recorded) survives pruning.  Corrupt or
  malformed persisted rows are skipped on load, never fatal.
- **Metrics** — honest census over *all* kept entries (the old
  metrics silently sampled the newest 10,000), by site/type,
  top fingerprints, failure rates, writer-lane health.  Aggregation
  fans out on parallel lanes for large ledgers
  (``NM_MUSEUM_FAILURES_WORKERS``, 0 = unlimited; capability is
  invariant, only width adapts).
- **Learning** — every recorded failure teaches the shared
  department-learning contract under its true label
  (``museum_failure``, failure, ``errored``), and prune/flush/QA
  record their own success/failure.  Fail-open: learning never
  breaks the ledger, and the ledger never breaks its callers.
- **QA / standalone** — :func:`qa_self_check` is non-destructive
  (the owner's ledger and count are untouched);
  :func:`self_proof` / ``python -m nomorals.museum_failures``
  run a real record → flush → query → group → prune round-trip
  with net-zero ledger change, plus a burst-recording speed proof.

Truly free: the ledger records, it never gates, filters or
moralises; caps and retention are the owner's to set or lift.
"""

from __future__ import annotations

import atexit
import contextlib
import contextvars
import hashlib
import os
import threading
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import islice
from typing import Any, Callable, Iterable, Iterator, Optional, Sequence

from nomorals.core import failure_store as _failure_store
from nomorals.core.limits import env_limit, tail

__all__ = [
    "SPECIALISTS",
    "Failure",
    "clear_failures",
    "export_failures",
    "failure_count",
    "flush",
    "format_failures",
    "groups",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "prune",
    "qa_self_check",
    "query",
    "recent_failures",
    "record_failure",
    "record_outcome",
    "resolve_workers",
    "self_proof",
]

DEPARTMENT = "museum_failures"

SPECIALISTS: dict[str, dict[str, str]] = {
    "failure_ledger": {
        "module": "nomorals.museum_failures",
        "responsibility": "record/recent/query/format museum "
                          "failures, never raises"},
    "fingerprint_groups": {
        "module": "nomorals.museum_failures",
        "responsibility": "aggregate repeats by site+type+message "
                          "fingerprint with first/last seen"},
    "durable_store": {
        "module": "nomorals.museum_failures",
        "responsibility": "persisted ring via core.failure_store, "
                          "owner-tunable cap (0 = unlimited), "
                          "corrupt-row-tolerant load"},
    "writer_lane": {
        "module": "nomorals.museum_failures",
        "responsibility": "coalescing background persistence, "
                          "flush barrier, epoch-guarded prune/clear, "
                          "sync write-through owner override"},
    "metrics_learning": {
        "module": "nomorals.museum_failures",
        "responsibility": "full-ledger census, rates, writer health; "
                          "department_learning true-label wiring on "
                          "every failure and department action"},
    "corporation": {
        "module": "nomorals.museum_failures",
        "responsibility": "health/status, parallel aggregation "
                          "lanes, QA gate, standalone proof, CLI"},
}

#: Ring size. Default 0 = unlimited (no silent dropping);
#: ``NM_CORE_FAILURES_MAX_ENTRIES`` (read at call time) sets a finite
#: ring, oldest dropping off past it.
_MAX_FAILURES = 0


def _max_failures() -> int:
    """Owner ring cap, resolved live (0 = unlimited)."""
    return env_limit("NM_CORE_FAILURES_MAX_ENTRIES", _MAX_FAILURES)


@dataclass(frozen=True)
class Failure:
    """One recorded failure: where, what, and when."""

    ts: float
    site: str
    exc_type: str
    message: str

    @property
    def fingerprint(self) -> str:
        """Stable group key: site + type + message digest."""
        digest = hashlib.sha1(
            self.message.encode("utf-8", "replace")).hexdigest()[:12]
        return f"{self.site}:{self.exc_type}:{digest}"

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready row (the persisted schema plus fingerprint)."""
        return {"ts": self.ts, "site": self.site,
                "exc_type": self.exc_type, "message": self.message,
                "fingerprint": self.fingerprint}

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> Optional["Failure"]:
        """Coerce a persisted row; None when malformed (never raises)."""
        try:
            return cls(ts=float(row["ts"]), site=str(row["site"]),
                       exc_type=str(row["exc_type"]),
                       message=str(row["message"]))
        except (KeyError, TypeError, ValueError):
            return None


# maxlen=None: the finite cap (when configured) is applied by
# trimming at record/load time so env changes take effect live.
_ledger: deque[Failure] = deque(maxlen=None)
_lock = threading.RLock()
_total = 0
_store = _failure_store.Store("museum")
_loaded = False

# Writer-lane state.  ``_generation`` bumps on every mutation;
# ``_saved_generation`` is the newest generation known durable.
# ``_epoch`` bumps on clear/prune so a stale in-flight snapshot can
# never resurrect removed entries.
_generation = 0
_saved_generation = 0
_epoch = 0
_saves = 0
_save_failures = 0
_last_save_ms = 0.0
_last_save_ok = True
_writer: Optional[threading.Thread] = None
_writer_cond = threading.Condition()
_save_lock = threading.Lock()
_counters: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "museum_failures_learning_suppressed", default=0)


@contextlib.contextmanager
def _suppress_learning() -> Iterator[None]:
    """Proof probes don't teach; the proof itself records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _sync_mode() -> bool:
    """Owner override: synchronous write-through instead of the lane."""
    return os.environ.get(
        "NM_MUSEUM_FAILURES_SYNC", "").strip() in ("1", "true", "yes")


def _ensure_loaded() -> None:
    """Load persisted entries once per process. Caller holds ``_lock``.

    Never raises: a broken store yields an empty ledger plus the
    store's own diagnostic, not a crashed Museum caller.
    """
    global _loaded, _total
    if _loaded:
        return
    _loaded = True
    try:
        entries, total = _store.load()
    except Exception:  # noqa: BLE001 - load is best-effort by contract
        entries, total = [], 0
    for row in tail(entries, _max_failures()):
        failure = Failure.from_dict(row) if isinstance(row, dict) else None
        if failure is not None:
            _ledger.append(failure)
    _total = max(_total, total, len(_ledger))


# ---------------------------------------------------------------------------
# Writer lane: coalesced persistence, flush barrier, epoch guard
# ---------------------------------------------------------------------------

def _snapshot() -> tuple[list[dict[str, Any]], int, int, int]:
    """(rows, total, generation, epoch) under the ledger lock."""
    with _lock:
        _ensure_loaded()
        rows = [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
                 "message": f.message} for f in _ledger]
        return rows, _total, _generation, _epoch


def _save_snapshot(rows: list[dict[str, Any]], total: int,
                   generation: int, epoch: int) -> bool:
    """Persist one snapshot unless a clear/prune superseded it."""
    global _saved_generation, _saves, _save_failures
    global _last_save_ms, _last_save_ok
    started = time.perf_counter()
    with _save_lock:
        with _lock:
            if epoch != _epoch:
                return True  # superseded; the newer state owns disk
        ok = bool(_store.save(rows, total))
    with _writer_cond:
        _saves += 1
        _last_save_ms = (time.perf_counter() - started) * 1000
        _last_save_ok = ok
        if ok:
            _saved_generation = max(_saved_generation, generation)
        else:
            _save_failures += 1
        _writer_cond.notify_all()
    return ok


def _writer_loop() -> None:
    """Coalesce bursts: save the newest snapshot, repeat if dirtied."""
    while True:
        with _writer_cond:
            while _saved_generation >= _generation:
                _writer_cond.wait()
        rows, total, generation, epoch = _snapshot()
        _save_snapshot(rows, total, generation, epoch)


def _kick_writer() -> None:
    """Ensure the writer lane exists and knows work is pending."""
    global _writer
    with _writer_cond:
        if _writer is None or not _writer.is_alive():
            _writer = threading.Thread(
                target=_writer_loop, name="museum-failures-writer",
                daemon=True)
            _writer.start()
        _writer_cond.notify_all()


def _mark_dirty() -> None:
    """Note a mutation; persist via lane (or sync owner override)."""
    global _generation
    with _lock:
        _generation += 1
    if _sync_mode():
        _save_snapshot(*_snapshot())
    else:
        _kick_writer()


def flush(timeout: Optional[float] = 10.0) -> bool:
    """Durability barrier: wait until every record so far is saved.

    Returns True when durable, False on timeout or a failed save
    (the entries stay in memory and the writer keeps retrying on
    the next mutation — nothing is silently dropped).
    """
    if _sync_mode():
        return _last_save_ok
    _kick_writer()
    deadline = None if timeout is None else time.monotonic() + timeout
    with _writer_cond:
        target = _generation
        while _saved_generation < target:
            remaining = (None if deadline is None
                         else deadline - time.monotonic())
            if remaining is not None and remaining <= 0:
                return False
            _writer_cond.wait(remaining)
    return _last_save_ok


atexit.register(lambda: flush(timeout=2.0))


# ---------------------------------------------------------------------------
# Learning (shared contract, true labels, fail-open)
# ---------------------------------------------------------------------------

def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: Optional[float] = None,
                   status: Optional[str] = None) -> dict[str, Any]:
    """Record one department outcome: local counters + shared learning."""
    with _lock:
        row = _counters.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))
        if not success and detail:
            row["last_error"] = detail[:300]
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from nomorals.core.department_learning import (
            record_outcome as _shared)

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 - learning never breaks work
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Ledger verbs
# ---------------------------------------------------------------------------

def record_failure(site: str, exc: BaseException, *,
                   detail: str = "") -> Failure:
    """Append ``exc`` to the ledger under ``site``.  Never raises.

    Returns the recorded entry.  Persistence is handed to the
    writer lane (see :func:`flush` for the durability barrier) and
    the failure teaches department learning under its true label.
    """
    try:
        message = str(exc)
    except Exception as _err:  # noqa: BLE001 - pathological __str__
        message = f"<unprintable {type(_err).__name__}>"
    if detail:
        message = f"{message} [{detail}]" if message else f"[{detail}]"
    entry = Failure(ts=time.time(), site=str(site or "unknown"),
                    exc_type=type(exc).__name__, message=message)
    global _total
    try:
        with _lock:
            _ensure_loaded()
            _ledger.append(entry)
            cap = _max_failures()
            if cap > 0:
                while len(_ledger) > cap:
                    _ledger.popleft()
            _total += 1
        _mark_dirty()
    except Exception:  # noqa: BLE001 - a ledger must not crash callers
        pass
    record_outcome("museum_failure", False,
                   detail=f"{entry.site}: {entry.exc_type}: "
                          f"{entry.message[:200]}",
                   status="errored")
    return entry


def recent_failures(limit: Optional[int] = 20) -> list[Failure]:
    """Newest-first slice; O(limit), ``limit=None`` means all kept."""
    with _lock:
        _ensure_loaded()
        if limit is None:
            return list(reversed(_ledger))
        return list(islice(reversed(_ledger), max(0, int(limit))))


def failure_count() -> int:
    """Total failures ever recorded (may exceed the kept ledger)."""
    with _lock:
        _ensure_loaded()
        return _total


def query(*, site: Optional[str] = None,
          exc_type: Optional[str] = None,
          since: Optional[float] = None,
          until: Optional[float] = None,
          contains: Optional[str] = None,
          limit: Optional[int] = 100) -> list[Failure]:
    """Filtered ledger read, newest first.  All filters optional."""
    needle = contains.lower() if contains else None
    out: list[Failure] = []
    with _lock:
        _ensure_loaded()
        rows = list(_ledger)
    for failure in reversed(rows):
        if site is not None and failure.site != site:
            continue
        if exc_type is not None and failure.exc_type != exc_type:
            continue
        if since is not None and failure.ts < since:
            continue
        if until is not None and failure.ts > until:
            continue
        if needle and needle not in failure.message.lower() \
                and needle not in failure.site.lower():
            continue
        out.append(failure)
        if limit is not None and len(out) >= max(0, int(limit)):
            break
    return out


def export_failures(limit: Optional[int] = None) -> list[dict[str, Any]]:
    """JSON-ready export, newest first."""
    return [f.to_dict() for f in recent_failures(limit)]


def _aggregate(rows: Sequence[Failure]) -> dict[str, Any]:
    """Counters + fingerprint groups over one chunk of the ledger."""
    by_site: Counter[str] = Counter()
    by_type: Counter[str] = Counter()
    grouped: dict[str, dict[str, Any]] = {}
    for failure in rows:
        by_site[failure.site] += 1
        by_type[failure.exc_type] += 1
        group = grouped.get(failure.fingerprint)
        if group is None:
            grouped[failure.fingerprint] = {
                "fingerprint": failure.fingerprint,
                "site": failure.site, "exc_type": failure.exc_type,
                "message": failure.message[:300], "count": 1,
                "first_seen": failure.ts, "last_seen": failure.ts}
        else:
            group["count"] += 1
            group["first_seen"] = min(group["first_seen"], failure.ts)
            group["last_seen"] = max(group["last_seen"], failure.ts)
    return {"by_site": by_site, "by_type": by_type, "groups": grouped}


def _aggregate_all(rows: list[Failure]) -> dict[str, Any]:
    """Aggregate the whole ledger, parallel lanes when it is large."""
    width = resolve_workers(items=len(rows)) if len(rows) >= 20_000 else 1
    if width == 1:
        return _aggregate(rows)
    chunk = (len(rows) + width - 1) // width
    parts = parallel_map(
        _aggregate,
        [rows[i:i + chunk] for i in range(0, len(rows), chunk)],
        workers=width)
    merged = _aggregate([])
    for part in parts:
        merged["by_site"].update(part["by_site"])
        merged["by_type"].update(part["by_type"])
        for key, group in part["groups"].items():
            current = merged["groups"].get(key)
            if current is None:
                merged["groups"][key] = dict(group)
            else:
                current["count"] += group["count"]
                current["first_seen"] = min(current["first_seen"],
                                            group["first_seen"])
                current["last_seen"] = max(current["last_seen"],
                                           group["last_seen"])
    return merged


def groups(limit: int = 20) -> list[dict[str, Any]]:
    """Fingerprint groups, most frequent first (then most recent)."""
    with _lock:
        _ensure_loaded()
        rows = list(_ledger)
    grouped = _aggregate_all(rows)["groups"]
    ordered = sorted(grouped.values(),
                     key=lambda g: (-g["count"], -g["last_seen"]))
    return ordered[:max(0, int(limit))]


def prune(*, keep_last: Optional[int] = None,
          older_than: Optional[float] = None) -> dict[str, Any]:
    """Owner retention: drop kept entries, keep the ever-count.

    ``keep_last`` keeps the newest N; ``older_than`` (epoch seconds)
    drops entries before it.  Epoch-guarded and written through
    clear+save so neither a pending writer snapshot nor the store's
    cross-process merge resurrects what was pruned.
    """
    global _epoch, _generation, _saved_generation
    started = time.perf_counter()
    with _lock:
        _ensure_loaded()
        before = len(_ledger)
        kept = list(_ledger)
        if older_than is not None:
            kept = [f for f in kept if f.ts >= older_than]
        if keep_last is not None:
            kept = kept[-max(0, int(keep_last)):] if keep_last else []
        _ledger.clear()
        _ledger.extend(kept)
        _epoch += 1
        _generation += 1
        generation, epoch, total = _generation, _epoch, _total
        rows = [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
                 "message": f.message} for f in kept]
    with _save_lock:
        _store.clear()
        ok = bool(_store.save(rows, total))
    with _writer_cond:
        if ok:
            _saved_generation = max(_saved_generation, generation)
        _writer_cond.notify_all()
    removed = before - len(kept)
    record_outcome("prune", ok,
                   detail=f"removed={removed} kept={len(kept)}",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if ok else "errored")
    return {"department": DEPARTMENT, "removed": removed,
            "kept": len(kept), "total": total, "persisted": ok,
            "epoch": epoch}


def clear_failures() -> None:
    """Empty the ledger and reset the counter.  Tests only."""
    global _total, _loaded, _epoch, _generation, _saved_generation
    with _lock:
        _ledger.clear()
        _total = 0
        _loaded = True
        _epoch += 1
        _generation += 1
        generation = _generation
    with _save_lock:
        _store.clear()
    with _writer_cond:
        _saved_generation = max(_saved_generation, generation)
        _writer_cond.notify_all()


def format_failures(limit: int = 20) -> str:
    """One human-readable block for reading the ledger back.

    Messages are single-lined and truncated so one pathological
    exception cannot forge extra ledger lines or flood the reader.
    """
    items = recent_failures(limit)
    if not items:
        return "no museum failures recorded."
    lines = [f"⚠️ museum failures ({failure_count()} total, "
             f"showing {len(items)} newest):"]
    for failure in items:
        ts = time.strftime("%Y-%m-%d %H:%M",
                           time.localtime(failure.ts))
        message = " ".join(failure.message.split())
        if len(message) > 200:
            message = message[:197] + "..."
        lines.append(f"• {ts} {failure.site}: "
                     f"{failure.exc_type}: {message}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Parallel aggregation lanes (owner-unlimited, capability invariant)
# ---------------------------------------------------------------------------

def resolve_workers(workers: Optional[int] = None, *,
                    items: Optional[int] = None) -> int:
    """Lane width: explicit > ``NM_MUSEUM_FAILURES_WORKERS`` > default.

    ``0``/negative from the owner means unlimited (sized to the
    work); the default is CPU-bounded.  Every entry is aggregated
    on every profile — only width adapts.
    """
    chosen = workers
    if chosen is None:
        raw = os.environ.get("NM_MUSEUM_FAILURES_WORKERS", "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = max(4, (os.cpu_count() or 4) * 2)
    elif chosen <= 0:
        chosen = max(items or 1, 1)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: Optional[int] = None,
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Result *i* answers item *i* however lanes finish; with
    ``capture_errors`` a failing item yields an error slot instead
    of sinking the batch.  Recording itself never queues here —
    it is O(1) on the caller's lane plus the writer lane.
    """
    seq = list(items)
    if not seq:
        return []
    width = resolve_workers(workers, items=len(seq))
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
                            thread_name_prefix="museum-failures-lane") \
            as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        for future in futures:
            try:
                out.append(future.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out


# ---------------------------------------------------------------------------
# Corporation organ: metrics, health, QA, standalone proof
# ---------------------------------------------------------------------------

def metrics() -> dict[str, Any]:
    """Honest census over all kept entries + writer-lane health."""
    with _lock:
        _ensure_loaded()
        rows = list(_ledger)
        total = _total
        actions = {n: dict(r) for n, r in _counters.items()}
    aggregated = _aggregate_all(rows)
    now = time.time()
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    top = sorted(aggregated["groups"].values(),
                 key=lambda g: (-g["count"], -g["last_seen"]))[:10]
    return {"department": DEPARTMENT, "total": total,
            "kept": len(rows), "cap": _max_failures(),
            "by_site": dict(aggregated["by_site"]),
            "by_exc_type": dict(aggregated["by_type"]),
            "distinct_fingerprints": len(aggregated["groups"]),
            "top_groups": top,
            "oldest_ts": rows[0].ts if rows else None,
            "newest_ts": rows[-1].ts if rows else None,
            "last_hour": sum(1 for f in rows if f.ts >= now - 3600),
            "last_day": sum(1 for f in rows if f.ts >= now - 86400),
            "actions": actions,
            "persistence": {
                "mode": "sync" if _sync_mode() else "writer-lane",
                "pending": max(0, _generation - _saved_generation),
                "saves": _saves, "save_failures": _save_failures,
                "last_save_ms": round(_last_save_ms, 3),
                "last_save_ok": _last_save_ok,
                "writer_alive": bool(_writer and _writer.is_alive()),
                "store_write_failures": _failure_store.write_failures(),
                "store_last_error": _failure_store.last_error()}}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    try:
        from nomorals.core.department_learning import (
            department_learning_stats, evolution_targets)

        return {"department": DEPARTMENT,
                "shared": department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == DEPARTMENT],
                "local": metrics()}
    except Exception as exc:  # noqa: BLE001 - honest absence
        return {"department": DEPARTMENT, "shared": {},
                "error": str(exc), "local": metrics()}


def health() -> dict[str, Any]:
    """Department health: specialists, census, lanes, persistence."""
    census = metrics()
    degraded = not census["persistence"]["last_save_ok"]
    return {"department": DEPARTMENT,
            "status": "degraded" if degraded else "ok",
            "specialists": SPECIALISTS, "metrics": census,
            "lanes": {"workers": resolve_workers(),
                      "owner_override_env":
                          "NM_MUSEUM_FAILURES_WORKERS",
                      "writer_lane": "coalescing background "
                                     "persistence; recording never "
                                     "waits on disk",
                      "capability_invariant": True},
            "state": "durable failure ring via core.failure_store "
                     "+ writer lane (flush = durability barrier)",
            "surface": ["python -m nomorals.museum_failures "
                        "[demo|doctor|health|json|recent|groups|"
                        "metrics]"]}


def qa_self_check() -> dict[str, Any]:
    """QA gate, non-destructive to the owner's ledger and count."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    before = failure_count()
    probe = Failure(ts=time.time(), site="qa", exc_type="Probe",
                    message="synthetic, never recorded")
    check("failure-shape", probe.site == "qa"
          and probe.fingerprint.startswith("qa:Probe:"))
    check("round-trip", Failure.from_dict(probe.to_dict()) == probe)
    check("malformed-row-skipped",
          Failure.from_dict({"ts": "x"}) is None)
    synthetic = [Failure(ts=1.0, site="a", exc_type="E", message="m"),
                 Failure(ts=2.0, site="a", exc_type="E", message="m"),
                 Failure(ts=3.0, site="b", exc_type="F", message="n")]
    aggregated = _aggregate(synthetic)
    check("grouping", aggregated["by_site"]["a"] == 2
          and len(aggregated["groups"]) == 2)
    check("format-answers", isinstance(format_failures(5), str))
    check("recent-bounded", len(recent_failures(3)) <= 3)
    check("lanes-ordered",
          parallel_map(lambda n: n * n, range(30), workers=6)
          == [n * n for n in range(30)])
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    check("ledger-untouched", failure_count() == before)
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict)
          and "recorded" in outcome)
    ok = all(c["ok"] for c in checks)
    if not ok:
        record_outcome("qa_self_check", False,
                       detail="qa gate failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof(*, burst: int = 300) -> dict[str, Any]:
    """Standalone proof: real round-trip, net-zero ledger change.

    Records probe failures (learning-suppressed), flushes to disk,
    queries/groups them back, measures burst recording speed on the
    writer lane, then removes exactly the probes and restores the
    ever-count — concurrent real failures are preserved.
    """
    global _total, _epoch, _generation, _saved_generation
    started = time.perf_counter()
    qa = qa_self_check()
    site = f"proof.{int(time.time() * 1000)}"
    before_total = failure_count()
    with _suppress_learning():
        t0 = time.perf_counter()
        for i in range(burst):
            record_failure(site, ValueError(f"probe {i % 3}"))
        record_s = time.perf_counter() - t0
        durable = flush(timeout=10.0)
        found = query(site=site, limit=None)
        grouped = [g for g in groups(limit=1000)
                   if g["site"] == site]
        assert durable, "flush did not reach durability"
        assert len(found) == burst, (len(found), burst)
        assert sum(g["count"] for g in grouped) == burst, grouped
        # Remove exactly the probes; restore the ever-count.
        with _lock:
            kept = [f for f in _ledger if f.site != site]
            removed = len(_ledger) - len(kept)
            _ledger.clear()
            _ledger.extend(kept)
            _total -= removed
            _epoch += 1
            _generation += 1
            generation, total = _generation, _total
            rows = [{"ts": f.ts, "site": f.site,
                     "exc_type": f.exc_type, "message": f.message}
                    for f in kept]
        with _save_lock:
            _store.clear()
            _store.save(rows, total)
        with _writer_cond:
            _saved_generation = max(_saved_generation, generation)
            _writer_cond.notify_all()
    assert failure_count() == before_total, "proof changed the ledger"
    result = {"department": DEPARTMENT, "ok": bool(qa["ok"]),
              "qa": qa, "health_status": health()["status"],
              "failures_total": failure_count(),
              "burst": {"records": burst,
                        "record_s": round(record_s, 3),
                        "records_per_s": round(burst / record_s)
                        if record_s else None,
                        "note": "writer lane: recording never waits "
                                "on disk; flush() is the barrier"},
              "elapsed_s": round(time.perf_counter() - started, 3)}
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.museum_failures [action]``."""
    import argparse
    import json

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.museum_failures",
        description="Museum failure-ledger department proof / doctor.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health", "json", "recent",
                 "groups", "metrics"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "health":
        print(json.dumps(health(), indent=2, default=str))
        return 0
    if args.action == "recent":
        print(format_failures(20))
        return 0
    if args.action == "groups":
        print(json.dumps(groups(), indent=2, default=str))
        return 0
    if args.action == "metrics":
        print(json.dumps(metrics(), indent=2, default=str))
        return 0
    if args.action == "doctor":
        qa = qa_self_check()
        print(json.dumps({"qa": qa, "health": health()},
                         indent=2, default=str))
        return 0 if qa["ok"] else 1
    proof = self_proof()
    print(json.dumps(proof, indent=2, default=str))
    return 0 if proof["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
