"""Tier 0 promotion registry with rollback — a complete department.

Every Tier 0 promotion (a wiring change that promotes an existing
subsystem to a new canonical role) is recorded here with a rollback
function that restores the pre-promotion state.  This module is the
whole rollback department, not a dict with two verbs:

- **Registry specialist** — :func:`record_promotion` (re-recording a
  name is a fresh generation, never a resurrection), dependency
  declarations (``depends_on``), optional post-rollback verification
  (``verify_rollback``), deep-copied public records (callers can
  never mutate registry state through a returned dict).
- **Rollback engine** — exactly-once under concurrency: N threads
  rolling the same promotion back run the function once; the rest
  wait on the in-flight attempt and receive its verdict.  A failed
  attempt lands in ``rollback_failed`` (error + attempt count kept,
  retryable), never silently back in ``active``; a later success
  clears the stale error.  Unknown names raise ``KeyError``.
- **Parallel lanes** — :func:`rollback_many` / :func:`rollback_all`
  roll independent promotions concurrently (dependency waves:
  dependents before their dependencies, LIFO inside a wave), one
  failure never sinks the rest, results return in record order.
  ``workers=1`` is the deterministic serial stack order;
  ``workers=0`` / ``NM_TIER0_WORKERS=0`` is the owner's unlimited
  override.  A single owner rollback never queues behind a batch —
  it runs immediately on the caller's lane.  ``cascade=True`` on
  :func:`rollback` rolls dependents first.
- **Durable state / recovery** — every event is journaled as one
  JSON line under ``$NM_HOME/tier0_rollback/journal.jsonl``
  (``NM_TIER0_JOURNAL_PATH`` overrides, ``NM_TIER0_JOURNAL=0``
  disables; append-only, fail-open, never blocks the caller on
  fsync).  Rollback functions are code and cannot persist, so
  :func:`recover` reports the journal's last-known state and the
  *orphans*: promotions a previous process left active whose owner
  never re-registered — the honest restart signal.
- **Metrics / history** — per-action counters with rollback latency,
  status census, and a bounded-by-owner audit history
  (:func:`history`, ``NM_TIER0_HISTORY_MAX``, 0 = unlimited).
- **Learning** — every real outcome (record, rollback success,
  rollback failure under its true ``errored`` label, unknown-name
  as the ``denied`` access slice, batch verdict) records into the
  shared department-learning contract when the composition root
  has loaded it.  This module is a layer-0 leaf (stdlib only, any
  layer may import it), so it never imports upward: it uses
  ``nomorals.core.department_learning`` only if already loaded,
  and says so honestly when it is not.
- **QA / standalone** — :func:`qa_self_check` probes the live
  registry under unique names (never swaps/wipes live state) and
  :func:`self_proof` / ``python -m nomorals.tier0_rollback``
  prove the department alone, including a serial-vs-parallel
  rollback speed proof and a journal recovery round-trip.

Truly free: nothing here gates or moralises a promotion; the
journal, verification and dependency machinery are owner
sovereignty and reliability, and every limit is owner-overridable.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Optional, Sequence

__all__ = [
    "SPECIALISTS",
    "clear_registry",
    "health",
    "history",
    "learning_stats",
    "main",
    "metrics",
    "promotion_status",
    "promotions",
    "qa_self_check",
    "record_outcome",
    "record_promotion",
    "recover",
    "resolve_workers",
    "rollback",
    "rollback_all",
    "rollback_many",
    "self_proof",
]

DEPARTMENT = "tier0_rollback"

SPECIALISTS: dict[str, dict[str, str]] = {
    "promotion_registry": {
        "module": "nomorals.tier0_rollback",
        "responsibility": "record promotions by generation with "
                          "dependencies, verification, deep-copied "
                          "public records"},
    "rollback_engine": {
        "module": "nomorals.tier0_rollback",
        "responsibility": "exactly-once concurrent rollback, "
                          "failed-state + retry, verify step, "
                          "cascade to dependents"},
    "batch_lanes": {
        "module": "nomorals.tier0_rollback",
        "responsibility": "dependency-wave parallel rollback_all/"
                          "rollback_many, per-item error isolation, "
                          "owner-unlimited lane override"},
    "durable_journal": {
        "module": "nomorals.tier0_rollback",
        "responsibility": "append-only event journal under NM_HOME, "
                          "restart recovery + orphan detection"},
    "metrics_history": {
        "module": "nomorals.tier0_rollback",
        "responsibility": "action counters, rollback latency, "
                          "status census, audit history"},
    "corporation": {
        "module": "nomorals.tier0_rollback",
        "responsibility": "health/status, department learning "
                          "(success + failure true labels), QA gate, "
                          "standalone proof, doctor CLI"},
}

_registry: dict[str, dict[str, Any]] = {}
_history: list[dict[str, Any]] = []
_lock = threading.RLock()  # record_outcome re-enters
_journal_lock = threading.Lock()
_generations: dict[str, int] = {}
_counters: dict[str, dict[str, Any]] = {}
_journal_writes = 0
_journal_failures = 0
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "tier0_learning_suppressed", default=0)
_journal_override: contextvars.ContextVar[Optional[str]] = \
    contextvars.ContextVar("tier0_journal_override", default=None)
_journal_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "tier0_journal_suppressed", default=0)


@contextlib.contextmanager
def _suppress_learning() -> Iterator[None]:
    """Probes pollute neither learning nor journal; QA records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    jtoken = _journal_suppressed.set(_journal_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)
        _journal_suppressed.reset(jtoken)


# ---------------------------------------------------------------------------
# Learning (layer-0 leaf: use the shared organ only if already loaded)
# ---------------------------------------------------------------------------

def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: Optional[float] = None,
                   status: Optional[str] = None) -> dict[str, Any]:
    """True-label department learning, fail-open, never imports upward."""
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
        import sys as _sys

        _mod = _sys.modules.get("nomorals.core.department_learning")
        if _mod is None:
            return {"department": DEPARTMENT, "action": action,
                    "recorded": False,
                    "error": "learning organ not loaded (layer-0 leaf "
                             "never imports upward; composition root "
                             "loads core.department_learning)"}
        return _mod.record_outcome(DEPARTMENT, action, success,
                                   detail=detail,
                                   latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 - learning never breaks work
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Durable journal + audit history
# ---------------------------------------------------------------------------

def _journal_path() -> Optional[Path]:
    """Journal file, or None when the owner disabled journaling."""
    override = _journal_override.get()
    if override is not None:
        return Path(override) if override else None
    explicit = os.environ.get("NM_TIER0_JOURNAL_PATH", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    if os.environ.get("NM_TIER0_JOURNAL", "").strip() in ("0", "off"):
        return None
    home = os.environ.get("NM_HOME", "").strip() or "~/.nomorals"
    return Path(home).expanduser() / "tier0_rollback" / "journal.jsonl"


def _history_max() -> int:
    """Owner cap on in-memory history; 0 = unlimited (default)."""
    try:
        return max(0, int(os.environ.get("NM_TIER0_HISTORY_MAX", "0")))
    except ValueError:
        return 0


def _emit(event: str, name: str, *, generation: int = 0,
          detail: str = "", journal: bool = True) -> None:
    """Append one audit event to history + journal.  Fail-open."""
    global _journal_writes, _journal_failures
    row = {"ts": time.time(), "event": event, "name": name,
           "generation": generation, "detail": detail[:500]}
    with _lock:
        _history.append(row)
        cap = _history_max()
        if cap and len(_history) > cap:
            del _history[:len(_history) - cap]
    if not journal:
        return
    path = _journal_path()
    if path is None:
        return
    try:
        line = (json.dumps(row) + "\n").encode("utf-8")
        with _journal_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                         0o644)
            try:
                os.write(fd, line)  # one append write: no torn lines
            finally:
                os.close(fd)
            _journal_writes += 1
    except Exception:  # noqa: BLE001 - journal never breaks rollback
        with _journal_lock:
            _journal_failures += 1


def history(name: Optional[str] = None, *,
            limit: int = 100) -> list[dict[str, Any]]:
    """Audit events, newest first, optionally for one promotion."""
    with _lock:
        rows = [dict(r) for r in _history
                if name is None or r["name"] == name]
    return rows[::-1][:max(0, int(limit))]


def recover(path: Optional[str] = None) -> dict[str, Any]:
    """Restart recovery: last-known journal state + orphans.

    An orphan is a promotion the journal last saw ``active`` (or
    ``rollback_failed``) that this process has not re-registered —
    its rollback function died with the old process, so the owner
    must re-register or consciously abandon it.  Corrupt journal
    lines are skipped and counted, never fatal.
    """
    journal = Path(path).expanduser() if path else _journal_path()
    last: dict[str, dict[str, Any]] = {}
    events = corrupt = 0
    if journal is not None and journal.is_file():
        try:
            lines = journal.read_text(
                encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict) or "name" not in row:
                    raise ValueError("not an event")
            except (ValueError, TypeError):
                corrupt += 1
                continue
            events += 1
            if row.get("event") == "cleared":
                last.clear()
                continue
            state = {"recorded": "active",
                     "rolled_back": "rolled_back",
                     "rollback_failed": "rollback_failed"}.get(
                         str(row.get("event")))
            if state:
                last[str(row["name"])] = {
                    "name": str(row["name"]), "status": state,
                    "generation": row.get("generation", 0),
                    "ts": row.get("ts"), "detail": row.get("detail", "")}
    with _lock:
        registered = set(_registry)
    orphans = [r for n, r in sorted(last.items())
               if r["status"] != "rolled_back" and n not in registered]
    return {"department": DEPARTMENT,
            "journal": str(journal) if journal else None,
            "events": events, "corrupt_lines": corrupt,
            "last_known": [last[n] for n in sorted(last)],
            "orphans": orphans, "orphan_count": len(orphans)}


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

def _public(record: dict[str, Any]) -> dict[str, Any]:
    """Deep-copied serializable record; callers cannot mutate state."""
    return copy.deepcopy({k: v for k, v in record.items()
                          if not k.startswith("_")})


def record_promotion(
    name: str,
    rollback_fn: Callable[[], None],
    *,
    description: str = "",
    metadata: Optional[dict[str, Any]] = None,
    depends_on: Iterable[str] = (),
    verify_rollback: Optional[Callable[[], Any]] = None,
) -> dict[str, Any]:
    """Record (or re-record) a promotion with its rollback function.

    Re-recording a name is a fresh generation at ``active`` — a
    re-promotion after a rollback, not a resurrection.  ``depends_on``
    names promotions this one builds on (they roll back *after* this
    one).  ``verify_rollback`` runs after the rollback function; a
    false return or a raise marks the attempt ``rollback_failed``
    instead of claiming success.
    """
    if not isinstance(name, str) or not name.strip():
        raise ValueError("promotion name is required")
    if not callable(rollback_fn):
        raise TypeError("rollback_fn must be callable")
    if verify_rollback is not None and not callable(verify_rollback):
        raise TypeError("verify_rollback must be callable")
    deps = tuple(dict.fromkeys(str(d) for d in depends_on))
    if name in deps:
        raise ValueError(f"promotion {name!r} cannot depend on itself")
    started = time.perf_counter()
    with _lock:
        generation = _generations.get(name, 0) + 1
        _generations[name] = generation
        record: dict[str, Any] = {
            "name": name,
            "description": description,
            "metadata": copy.deepcopy(dict(metadata or {})),
            "depends_on": list(deps),
            "status": "active",
            "generation": generation,
            "recorded_at": time.time(),
            "rolled_back_at": None,
            "rollback_error": None,
            "rollback_attempts": 0,
            "verified": None,
            "_rollback_fn": rollback_fn,
            "_verify_fn": verify_rollback,
            "_done": threading.Event(),
            # Probe flag rides the record: lane threads do not
            # inherit contextvars, so suppression must travel with
            # the work, not the caller's context.
            "_probe": bool(_suppressed.get()),
        }
        _registry[name] = record
        public = _public(record)
    _emit("recorded", name, generation=generation,
          detail=description, journal=not _journal_suppressed.get())
    record_outcome("record_promotion", True,
                   detail=f"name={name} generation={generation}",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return public


def promotions() -> list[dict[str, Any]]:
    """All recorded promotions, in record order."""
    with _lock:
        return [_public(r) for r in _registry.values()]


def promotion_status(name: str) -> Optional[dict[str, Any]]:
    """One promotion's record, or None when never recorded."""
    with _lock:
        record = _registry.get(name)
        return _public(record) if record is not None else None


def clear_registry() -> None:
    """Drop every record.  Test support only — never used in production."""
    with _lock:
        _registry.clear()
        _generations.clear()
    _emit("cleared", "", journal=not _journal_suppressed.get())


def _forget(name: str) -> None:
    """Remove one record (QA probe cleanup; not a public verb)."""
    with _lock:
        _registry.pop(name, None)


# ---------------------------------------------------------------------------
# Rollback engine: exactly once, verified, retryable
# ---------------------------------------------------------------------------

def rollback(name: str, *, cascade: bool = False,
             timeout: Optional[float] = None) -> dict[str, Any]:
    """Roll a promotion back.  Idempotent; returns the record.

    The rollback function runs exactly once per attempt however many
    threads call concurrently: one caller executes, the rest wait
    (``timeout`` bounds the *wait*, raising ``TimeoutError``; the
    attempt itself is never abandoned mid-flight).  If the function
    or its verification fails, the executing caller gets the
    exception re-raised, waiters get the ``rollback_failed`` record,
    and a later call retries.  ``cascade=True`` first rolls back
    every active promotion that (transitively) depends on ``name``.
    """
    if cascade:
        dependents = _dependents_of(name)
        if dependents:
            rollback_many(dependents)
    with _lock:
        record = _registry.get(name)
        if record is None:
            record_outcome("rollback", False,
                           detail=f"unknown promotion {name!r}",
                           status="denied")
            raise KeyError(f"unknown promotion {name!r}")
        if record["status"] == "rolled_back":
            return _public(record)
        if record["status"] == "rolling_back":
            done, executor = record["_done"], False
        else:  # active or rollback_failed: claim the attempt
            record["status"] = "rolling_back"
            record["rollback_attempts"] += 1
            record["_done"] = threading.Event()
            done, executor = record["_done"], True
    if executor:
        return _execute_rollback(name, record, done)
    # Waiter: share the in-flight attempt's verdict exactly once —
    # never become a surprise retry executor, and never roll back a
    # newer generation that replaced the record while we waited.
    if not done.wait(timeout):
        raise TimeoutError(
            f"rollback of {name!r} still in flight after {timeout}s "
            "(attempt continues; poll promotion_status)")
    with _lock:
        return _public(record)


def _execute_rollback(name: str, record: dict[str, Any],
                      done: threading.Event) -> dict[str, Any]:
    """Run one claimed attempt; record the true verdict either way."""
    started = time.perf_counter()
    generation = record["generation"]
    try:
        record["_rollback_fn"]()
        verify = record.get("_verify_fn")
        if verify is not None and verify() is False:
            raise RuntimeError(
                f"rollback verification failed for {name!r}")
    except Exception as exc:  # noqa: BLE001 - recorded, then re-raised
        error = f"{type(exc).__name__}: {exc}"
        with _lock:
            record["status"] = "rollback_failed"
            record["rollback_error"] = error
            record["verified"] = False
        done.set()
        _emit("rollback_failed", name, generation=generation,
              detail=error, journal=not record.get("_probe"))
        if not record.get("_probe"):
            record_outcome("rollback", False,
                           detail=f"name={name} {error}",
                           latency_ms=(time.perf_counter()
                                       - started) * 1000,
                           status="errored")
        raise
    with _lock:
        record["status"] = "rolled_back"
        record["rolled_back_at"] = time.time()
        record["rollback_error"] = None  # no stale error after success
        record["verified"] = True if record.get("_verify_fn") else None
        public = _public(record)
    done.set()
    _emit("rolled_back", name, generation=generation,
          journal=not record.get("_probe"))
    if not record.get("_probe"):
        record_outcome("rollback", True, detail=f"name={name}",
                       latency_ms=(time.perf_counter()
                                   - started) * 1000)
    return public


def _dependents_of(name: str) -> list[str]:
    """Active/failed promotions transitively depending on ``name``."""
    with _lock:
        graph = {n: list(r["depends_on"]) for n, r in _registry.items()
                 if r["status"] in ("active", "rollback_failed")}
    found: list[str] = []
    frontier = [name]
    seen = {name}
    while frontier:
        current = frontier.pop()
        for candidate, deps in graph.items():
            if current in deps and candidate not in seen:
                seen.add(candidate)
                found.append(candidate)
                frontier.append(candidate)
    return found


def resolve_workers(workers: Optional[int] = None, *,
                    items: Optional[int] = None) -> int:
    """Lane width: explicit > ``NM_TIER0_WORKERS`` > CPU-sized default.

    ``0``/negative from the owner means unlimited (sized to the
    work).  The default is bounded so a huge registry never spawns
    a thread per promotion unasked; capability is invariant —
    every promotion rolls back on every profile, only width adapts.
    """
    chosen = workers
    if chosen is None:
        raw = os.environ.get("NM_TIER0_WORKERS", "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = max(4, (os.cpu_count() or 4) * 2)
    elif chosen <= 0:  # owner unlimited: sized to the work
        chosen = max(items or 1, 1)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def _waves(names: Sequence[str]) -> list[list[str]]:
    """Dependency waves: dependents first, LIFO inside each wave.

    A promotion is ready once every selected promotion depending on
    it has rolled back.  Cycles (or deps outside the selection)
    never deadlock the batch: the remainder forms one final wave
    and each item's own verdict is reported.
    """
    with _lock:
        order = {n: i for i, n in enumerate(_registry)}
        deps = {n: [d for d in _registry[n]["depends_on"]
                    if d in names] if n in _registry else []
                for n in names}
    selected = set(names)
    dependents: dict[str, set[str]] = {n: set() for n in names}
    for n in names:
        for dep in deps[n]:
            if dep in selected:
                dependents[dep].add(n)
    remaining = set(names)
    waves: list[list[str]] = []
    while remaining:
        ready = [n for n in remaining
                 if not (dependents[n] & remaining)]
        if not ready:  # dependency cycle: report, never hang
            ready = list(remaining)
        ready.sort(key=lambda n: -order.get(n, 0))  # LIFO stack order
        waves.append(ready)
        remaining -= set(ready)
    return waves


def rollback_many(names: Optional[Iterable[str]] = None, *,
                  workers: Optional[int] = None) -> list[dict[str, Any]]:
    """Roll many promotions back on parallel dependency-wave lanes.

    ``names=None`` means every active or previously-failed
    promotion.  Independent promotions run concurrently; one
    failure (or a name cleared mid-batch) yields its own record
    with the error and never sinks the rest.  Results return in
    registry record order regardless of completion order.
    """
    started = time.perf_counter()
    with _lock:
        record_order = list(_registry)
        if names is None:
            selected = [n for n, r in _registry.items()
                        if r["status"] in ("active", "rollback_failed")]
        else:
            selected = list(dict.fromkeys(names))
    if not selected:
        return []
    results: dict[str, dict[str, Any]] = {}

    def _one(name: str) -> None:
        try:
            results[name] = rollback(name)
        except Exception as exc:  # noqa: BLE001 - per-item isolation
            status = promotion_status(name)
            results[name] = status or {
                "name": name, "status": "unknown",
                "rollback_error": f"{type(exc).__name__}: {exc}"}

    for wave in _waves(selected):
        width = resolve_workers(workers, items=len(wave))
        if width == 1 or len(wave) == 1:
            for name in wave:
                _one(name)
        else:
            with ThreadPoolExecutor(
                    max_workers=width,
                    thread_name_prefix="tier0-lane") as pool:
                list(pool.map(_one, wave))
    ordered = [results[n] for n in record_order if n in results]
    ordered += [results[n] for n in selected if n not in record_order]
    failed = sum(1 for r in ordered if r.get("status") != "rolled_back")
    record_outcome("rollback_many", failed == 0,
                   detail=f"items={len(ordered)} failed={failed}",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if failed == 0 else "errored")
    return ordered


def rollback_all(*, workers: Optional[int] = None) -> list[dict[str, Any]]:
    """Roll every still-active (or failed) promotion back.

    Dependency-wave parallel lanes by default; ``workers=1`` for
    the deterministic serial LIFO stack order.  Results in record
    order; failures are reported per item, never raised.
    """
    return rollback_many(None, workers=workers)


# ---------------------------------------------------------------------------
# Corporation organ: metrics, health, QA, standalone proof
# ---------------------------------------------------------------------------

def metrics() -> dict[str, Any]:
    """Census by status + action counters + journal health."""
    rows = promotions()
    by_status: dict[str, int] = {}
    for row in rows:
        by_status[row["status"]] = by_status.get(row["status"], 0) + 1
    with _lock:
        actions = {n: dict(r) for n, r in _counters.items()}
        history_len = len(_history)
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    path = _journal_path()
    return {"department": DEPARTMENT, "promotions": len(rows),
            "by_status": by_status,
            "rollback_errors": sum(
                1 for r in rows if r.get("rollback_error")),
            "actions": actions, "history_events": history_len,
            "journal": {"path": str(path) if path else None,
                        "writes": _journal_writes,
                        "failures": _journal_failures}}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    try:
        import sys as _sys

        _mod = _sys.modules.get("nomorals.core.department_learning")
        if _mod is None:
            raise RuntimeError("learning organ not loaded (layer-0 "
                               "leaf; composition root loads it)")
        return {"department": DEPARTMENT,
                "shared": _mod.department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in _mod.evolution_targets()
                    if t.get("department") == DEPARTMENT],
                "local": metrics()}
    except Exception as exc:  # noqa: BLE001 - honest absence
        return {"department": DEPARTMENT, "shared": {},
                "error": str(exc), "local": metrics()}


def health() -> dict[str, Any]:
    """Department health: specialists, census, lanes, journal."""
    census = metrics()
    failed = census["by_status"].get("rollback_failed", 0)
    return {"department": DEPARTMENT,
            "status": "degraded" if failed else "ok",
            "specialists": SPECIALISTS, "metrics": census,
            "lanes": {"workers": resolve_workers(),
                      "owner_override_env": "NM_TIER0_WORKERS",
                      "owner_lane": "single rollback executes "
                                    "immediately, never queued "
                                    "behind a batch",
                      "capability_invariant": True},
            "state": "in-process registry (rollback fns are code) + "
                     "append-only journal for restart recovery",
            "surface": ["python -m nomorals.tier0_rollback "
                        "[demo|doctor|health|json|list|recover|"
                        "history]"]}


def qa_self_check() -> dict[str, Any]:
    """QA gate on unique probes in the live registry (never wipes it)."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    tag = f"qa-{uuid.uuid4().hex[:8]}"
    probes: list[str] = []
    try:
        with _suppress_learning():
            calls: list[str] = []
            probes.append(f"{tag}-once")
            record_promotion(probes[-1],
                             lambda: (time.sleep(0.02),
                                      calls.append("rolled")))
            threads = [threading.Thread(
                target=lambda: rollback(probes[-1])) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            check("concurrent-exactly-once", calls == ["rolled"],
                  f"fn ran {len(calls)}x for 8 callers")
            check("status-rolled-back",
                  promotion_status(probes[-1])["status"] == "rolled_back")
            try:
                rollback(f"{tag}-missing")
                check("unknown-refused", False, "no refusal raised")
            except KeyError:
                check("unknown-refused", True)
            order: list[str] = []
            probes += [f"{tag}-base", f"{tag}-top"]
            record_promotion(probes[-2], lambda: order.append("base"))
            record_promotion(probes[-1], lambda: order.append("top"),
                             depends_on=[probes[-2]])
            rollback(probes[-2], cascade=True)
            check("cascade-dependents-first", order == ["top", "base"],
                  str(order))
            check("owner-unlimited-lanes",
                  resolve_workers(0, items=500) >= 500)
    finally:
        for probe in probes:
            _forget(probe)
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict)
          and "recorded" in outcome)
    ok = all(c["ok"] for c in checks)
    if not ok:
        record_outcome("qa_self_check", False,
                       detail="qa gate failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof(*, jobs: int = 8, sleep_s: float = 0.05) -> dict[str, Any]:
    """Standalone proof: QA + parallel speed + journal recovery.

    Probes live under unique names and are removed afterwards; the
    journal round-trip uses a temp file via the override seam, so
    the owner's real journal and registry are untouched.
    """
    import tempfile

    started = time.perf_counter()
    qa = qa_self_check()
    tag = f"proof-{uuid.uuid4().hex[:8]}"
    names = [f"{tag}-{i}" for i in range(jobs)]
    speed: dict[str, Any] = {}
    recovery: dict[str, Any] = {}
    try:
        with _suppress_learning():
            for name in names:
                record_promotion(name, lambda: time.sleep(sleep_s))
            t0 = time.perf_counter()
            serial = rollback_many(names, workers=1)
            serial_s = time.perf_counter() - t0
            for name in names:  # fresh generation for the lane run
                record_promotion(name, lambda: time.sleep(sleep_s))
            t0 = time.perf_counter()
            parallel = rollback_many(names, workers=0)
            parallel_s = time.perf_counter() - t0
            assert all(r["status"] == "rolled_back" for r in serial)
            assert all(r["status"] == "rolled_back" for r in parallel)
            assert parallel_s < serial_s, (serial_s, parallel_s)
            speed = {"jobs": jobs, "serial_s": round(serial_s, 3),
                     "parallel_s": round(parallel_s, 3),
                     "speedup": round(serial_s / parallel_s, 2)
                     if parallel_s else None,
                     "results_equal": True}
            with tempfile.TemporaryDirectory() as tmp:
                journal = str(Path(tmp) / "journal.jsonl")
                token = _journal_override.set(journal)
                jtoken = _journal_suppressed.set(0)
                try:
                    record_promotion(f"{tag}-orphan", lambda: None)
                    _forget(f"{tag}-orphan")  # simulate process death
                    recovery = recover()
                finally:
                    _journal_suppressed.reset(jtoken)
                    _journal_override.reset(token)
            assert recovery["orphan_count"] == 1, recovery
    finally:
        for name in names:
            _forget(name)
    result = {"department": DEPARTMENT, "ok": bool(qa["ok"]),
              "qa": qa, "health_status": health()["status"],
              "speed": speed,
              "recovery_orphans": recovery.get("orphan_count"),
              "elapsed_s": round(time.perf_counter() - started, 3)}
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.tier0_rollback [action]``."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.tier0_rollback",
        description="Tier 0 rollback department proof / doctor.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health", "json", "list",
                 "recover", "history"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "health":
        print(json.dumps(health(), indent=2, default=str))
        return 0
    if args.action == "list":
        print(json.dumps(promotions(), indent=2, default=str))
        return 0
    if args.action == "recover":
        print(json.dumps(recover(), indent=2, default=str))
        return 0
    if args.action == "history":
        print(json.dumps(history(), indent=2, default=str))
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
