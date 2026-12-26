"""Tier0 batch lanes department: parallel dependency waves.

Independent promotions roll back concurrently on bounded lanes
sized by the owner (``workers=0`` / ``NM_TIER0_WORKERS=0`` is the
unlimited override; capability is invariant, only width adapts).
Dependents roll before their dependencies; when a dependent
fails, its dependencies are blocked (named, not silently rolled)
unless the owner forces the batch. One failure never sinks the
rest; results return in record order (per-key ordering).
"""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable, Sequence

from . import state as _s
from .engine import rollback
from .registry import promotion_status
from .state import record_outcome

__all__ = ["resolve_workers", "rollback_all", "rollback_many"]

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > ``NM_TIER0_WORKERS`` > CPU-sized default.

    ``0``/negative from the owner means unlimited (sized to the
    work).  The default is bounded so a huge registry never spawns
    a thread per promotion unasked; capability is invariant —
    every promotion rolls back on every profile, only width adapts.
    """
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an int or None "
                        "(0 = owner unlimited)")
    if items is not None and (isinstance(items, bool)
                              or not isinstance(items, int)
                              or items < 0):
        raise TypeError("items must be a non-negative int or None")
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
    with _s._lock:
        order = {n: i for i, n in enumerate(_s._registry)}
        deps = {n: [d for d in _s._registry[n]["depends_on"]
                    if d in names] if n in _s._registry else []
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


def rollback_many(names: Iterable[str] | None = None, *,
                  workers: int | None = None,
                  force: bool = False) -> list[dict[str, Any]]:
    """Roll many promotions back on parallel dependency-wave lanes.

    ``names=None`` means every active or previously-failed
    promotion.  Independent promotions run concurrently; one
    failure (or a name cleared mid-batch) yields its own record
    with the error and never sinks the rest.  Results return in
    registry record order regardless of completion order.
    """
    if isinstance(names, (str, bytes)):
        raise TypeError("names must be an iterable of promotion "
                        "names, not one string")
    if not isinstance(force, bool):
        raise TypeError("force must be a boolean")
    if names is not None:
        names = list(names)
        if any(not isinstance(n, str) or not n.strip()
               for n in names):
            raise TypeError("names must be non-empty strings")
    started = time.perf_counter()
    with _s._lock:
        record_order = list(_s._registry)
        if names is None:
            selected = [n for n, r in _s._registry.items()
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

    # Dependency gating: a promotion whose selected dependent
    # failed (or was itself blocked) does not roll back under it —
    # that would strand the dependent on a vanished base. The
    # blocked verdict is named per item; force=True overrides.
    with _s._lock:
        deps_of = {n: list(_s._registry[n]["depends_on"])
                   if n in _s._registry else [] for n in selected}
    dependents_of: dict[str, list[str]] = {n: [] for n in selected}
    for n in selected:
        for dep in deps_of[n]:
            if dep in dependents_of:
                dependents_of[dep].append(n)
    blocked: set[str] = set()
    for wave in _waves(selected):
        runnable = []
        for name in wave:
            failed_dependents = [
                d for d in dependents_of.get(name, [])
                if d in blocked or (d in results
                                    and results[d].get("status")
                                    != "rolled_back")]
            if failed_dependents and not force:
                blocked.add(name)
                results[name] = {
                    "name": name, "status": "blocked",
                    "rollback_error": "dependent(s) did not roll "
                                      f"back: {failed_dependents}"}
            else:
                runnable.append(name)
        if not runnable:
            continue
        width = resolve_workers(workers, items=len(runnable))
        if width == 1 or len(runnable) == 1:
            for name in runnable:
                _one(name)
        else:
            with ThreadPoolExecutor(
                    max_workers=width,
                    thread_name_prefix="tier0-lane") as pool:
                # Arbitrary promotion rollback; layer-0 leaf pool
                # cannot route, label is census truth only.
                pool.work_kind = "unknown"  # type: ignore[attr-defined]
                list(pool.map(_one, runnable))
    ordered = [results[n] for n in record_order if n in results]
    ordered += [results[n] for n in selected if n not in record_order]
    failed = sum(1 for r in ordered if r.get("status") != "rolled_back")
    record_outcome("rollback_many", failed == 0,
                   detail=f"items={len(ordered)} failed={failed}",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if failed == 0 else "errored")
    return ordered


def rollback_all(*, workers: int | None = None,
                 force: bool = False) -> list[dict[str, Any]]:
    """Roll every still-active (or failed) promotion back.

    Dependency-wave parallel lanes by default; ``workers=1`` for
    the deterministic serial LIFO stack order.  Results in record
    order; failures are reported per item, never raised.
    """
    return rollback_many(None, workers=workers, force=force)
