"""Tier0 rollback engine department.

Exactly-once concurrent rollback: one caller executes, the rest
wait on the in-flight attempt and share its verdict. A failed
attempt lands in ``rollback_failed`` (error + attempt count kept,
retryable), never silently back in ``active``; verification must
pass before success is claimed. Cascade rolls dependents first
and refuses to roll a base whose dependent failed, unless the
owner forces it. A single owner rollback runs immediately on the
caller's lane — it never waits behind a batch.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from . import state as _s
from .journal import _emit
from .registry import _public
from .state import record_outcome

__all__ = ["rollback"]

def rollback(name: str, *, cascade: bool = False,
             timeout: float | None = None,
             force: bool = False) -> dict[str, Any]:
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
    if not isinstance(name, str) or not name.strip():
        raise TypeError("name must be a non-empty string")
    if not isinstance(cascade, bool) or not isinstance(force, bool):
        raise TypeError("cascade and force must be booleans")
    if timeout is not None and (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or timeout < 0 or timeout != timeout
            or timeout == float("inf")):
        raise ValueError("timeout must be >= 0 seconds or None")
    if cascade:
        with _s._lock:
            known = name in _s._registry
        if not known:
            record_outcome("rollback", False,
                           detail=f"unknown promotion {name!r}",
                           status="denied")
            raise KeyError(f"unknown promotion {name!r}")
        dependents = _dependents_of(name)
        if dependents:
            from .lanes import rollback_many

            results = rollback_many(dependents, force=force)
            failed = [r["name"] for r in results
                      if r.get("status") != "rolled_back"]
            if failed and not force:
                record_outcome(
                    "rollback", False,
                    detail=f"cascade blocked for {name!r}: "
                           f"dependents failed {failed}",
                    status="errored")
                raise RuntimeError(
                    f"cascade rollback of {name!r} blocked: "
                    f"dependents did not roll back {failed} "
                    "(force=True is the owner override)")
    with _s._lock:
        record = _s._registry.get(name)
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
            record["rollback_started_at"] = time.time()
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
    with _s._lock:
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
        with _s._lock:
            record["status"] = "rollback_failed"
            record["rollback_started_at"] = None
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
    with _s._lock:
        record["status"] = "rolled_back"
        record["rollback_started_at"] = None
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
    with _s._lock:
        graph = {n: list(r["depends_on"]) for n, r in _s._registry.items()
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
