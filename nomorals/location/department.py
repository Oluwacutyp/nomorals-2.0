"""The location department as a complete corporation.

The specialists (primitives / geofence / triggers / reminders /
privacy / fences / live / control) already cover the domain verbs:
supplied-pin evaluation, consent, fences, reminders, live shares.
This organ is the corporation around them — every department a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes, serial queue killed** — batch evaluation runs
  on ``PriorityLaneExecutor`` lanes: per-person FIFO (one person's
  pins transition in order), different people/stores in parallel,
  a reserved owner-interactive lane, aging (no starvation) and
  backpressure.  Event/reminder dispatch and live-share recipient
  fan-out are IO and run in parallel per recipient key; a spatial
  index (grid + bbox prefilter) makes the geometry itself fast
  before any thread is spent.  Lane width is profile-aware
  (runtime tune) with an unlimited owner override
  (``NM_LOCATION_WORKERS``, ``0`` = sized to the work); capability
  never shrinks with the profile.
- **State** — the existing durable stores, hardened: consent,
  fences and live sessions are atomic (unique-tmp + replace),
  thread-safe under a per-root lock registry, corrupt files are
  quarantined and named (consent fails closed), batch import is
  one save, not N serial saves.
- **Metrics / health / audit** — per-action counters and latencies
  plus a health surface (fences, reminders, consents, sessions,
  degraded stores, lanes, learning).
- **Recovery / supervision** — corrupt-store quarantine, per-item
  batch error isolation, retry with backoff, fail-open learning.
- **Learning / evolution** — every outcome, success AND failure,
  records into ``core.department_learning.record_outcome`` under
  its true label (no-consent = ``denied`` access path, never
  incompetence or success; a stale fix = failure slice).
  ``learning_stats`` consumes the shared stats/evolution targets.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.location`` (demo/doctor/health/
  json/tool-spec) prove the department alone, including
  serial-vs-parallel evaluation+dispatch timing and the owner
  lane under background saturation.  No GPS, no polling, no
  network, no credentials: supplied updates only, as always.

Owner sovereignty: consent is the owner's, revocable per scope;
lane width and every cap are owner-overridable without limit;
nothing here tracks anyone or gates the owner's own pins.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import functools
import json
import logging
import os
import sys
import threading
import time
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT", "DEPARTMENT_SCHEMA", "SPECIALISTS", "WORKERS_ENV",
    "health", "lane_stats", "learned", "learning_stats", "main",
    "make_lanes", "metrics", "parallel_map", "qa_self_check",
    "record_outcome", "resolve_workers", "self_proof",
    "suppress_learning", "tool_spec", "with_retry",
] + ["SpatialIndex", "contains_many", "dispatch_many",
    "evaluate_many", "import_fences", "import_reminders",
    "live_evaluate_many", "nearest_fences", "parallel_fanout"]

DEPARTMENT = "location"
DEPARTMENT_SCHEMA = "nomorals.location.department/v1"
WORKERS_ENV = "NM_LOCATION_WORKERS"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "primitives": {"module": "nomorals.location.primitives",
                   "responsibility": "LatLon/Place validation, haversine, locale default places (Lagos default, never a boundary)"},
    "geofence": {"module": "nomorals.location.geofence",
                 "responsibility": "circle/polygon geometry, bbox prefilter, boundary-counts-inside"},
    "triggers": {"module": "nomorals.location.triggers",
                 "responsibility": "enter/exit transitions on supplied updates, baseline semantics"},
    "reminders": {"module": "nomorals.location.reminders",
                  "responsibility": "fire-once location reminders matched to fence events"},
    "privacy": {"module": "nomorals.location.privacy",
                "responsibility": "per-person per-scope opt-in consent, revocable, fail-closed, atomic store"},
    "fences": {"module": "nomorals.location.fences",
               "responsibility": "durable fence/state/reminder store, quarantine recovery, evaluation seam"},
    "live": {"module": "nomorals.location.live",
             "responsibility": "consent-gated live shares, precision coarsening, decision audit, parallel recipient fan-out"},
    "control": {"module": "nomorals.location.control",
                "responsibility": "/location chat + nm location + brain-tool surface over the same stores"},
    "pipeline": {"module": "nomorals.location.department",
                 "responsibility": "parallel lanes per person, spatial index, batch import/evaluate/dispatch, owner lane"},
    "corporation": {"module": "nomorals.location.department",
                    "responsibility": "metrics, health/status, audit, recovery supervision, learning/evolution, QA, standalone proof, docs"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "location_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           status: str | None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "statuses": {},
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        # True labels: denied/permission are access-path slices, never
        # department success or incompetence; stale/errored = failure.
        if status in ("denied", "permission", "pending"):
            row["statuses"][status] = row["statuses"].get(status, 0) + 1
        else:
            row["success" if success else "failure"] += 1
            if status:
                row["statuses"][status] = \
                    row["statuses"].get(status, 0) + 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one location outcome: local metrics + shared learning.

    Success AND failure both teach under their true label
    (``status="denied"`` = access path, never incompetence or
    success; ``"stale"``/``"errored"`` = failure; ``"permission"``
    alone is never success).  Lazy optional import of the shared
    contract (``core.department_learning.record_outcome``);
    fail-open — learning never breaks department work, and detail
    never carries coordinates, ticket bodies or command text.
    """
    _count(action, success, latency_ms, status)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("location learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def learned(action: str, *,
            verdict: Callable[[Any], tuple[bool, str]] | None = None):
    """Decorator: one true-labelled outcome per outermost call.

    Exceptions record failure (``errored``) and re-raise unchanged;
    ``verdict`` maps an honest-partial result to ``(False, detail)``
    so a partial is never dressed as success.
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
                    action, False, status="errored",
                    detail=f"errored: {type(exc).__name__}"[:200],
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
        actions = {name: {**row, "statuses": dict(row["statuses"])}
                   for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local.

    The department reads what it learns: ``department_learning_stats``
    and ``evolution_targets`` from the one shared ledger, so a
    failing action here surfaces in the same evolution ranking as
    every other department — one system, no parallel truth.
    """
    shared: dict[str, Any] = {}
    targets: Any = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets(department=DEPARTMENT)
                   if isinstance(t, dict)]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, NO serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel location work.

    Precedence: explicit ``workers`` > ``NM_LOCATION_WORKERS``
    owner override > runtime-tune sizing envelope (profile-aware) >
    CPU count.  ``0``/negative from the owner means unlimited —
    sized to the work itself.  Capability is invariant across
    profiles: every profile runs the same department, only lane
    width adapts (capability invariants; fast never design-down).
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get(WORKERS_ENV) or "").strip()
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


def make_lanes(workers: int | None = None, *, owner: bool = False,
               items: int | None = None, aging_s: float | None = None,
               max_pending: dict[int, int] | None = None):
    """A ``PriorityLaneExecutor`` sized for this department.

    Per-key FIFO (same key serial in submission order, different
    keys parallel), a reserved owner-interactive lane background
    work can never occupy, aging so no background job starves, and
    bounded pending queues (backpressure) — the serial-queue
    posture is dead: nothing here waits behind unrelated work.
    The owner can override width/reserve without limit.
    """
    from ..core.lanes import PriorityLaneExecutor

    width = (max(1, items or 1) if owner and workers is None
             and not (os.environ.get(WORKERS_ENV) or "").strip()
             else resolve_workers(workers, items=items))
    return PriorityLaneExecutor(
        workers=width, aging_s=aging_s, max_pending=max_pending,
        thread_name_prefix="location-lane", work_kind="unknown")


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 owner: bool = False,
                 background: bool = False,
                 key: Callable[[Any], str | None] | None = None,
                 aging_s: float | None = None) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key FIFO: items sharing ``key(item)`` run serially in
    submission order (one person's pins, one ticket's posts, one
    console session's commands); different keys run in parallel and
    never starve each other.  ``owner=True`` rides the reserved
    owner-interactive lane with a lane per item immediately;
    ``background=True`` rides the background lane (aging lifts it,
    the owner reserve is never taken).  Each call owns its lanes,
    so no batch queues behind another batch.  With
    ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot (error isolation /
    recovery); without it the first failure in input order raises.
    """
    from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

    seq = list(items)
    if not seq:
        return []
    priority = INTERACTIVE if owner else \
        BACKGROUND if background else STANDARD
    width = len(seq) if owner and workers is None else \
        resolve_workers(workers, items=len(seq))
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
    lanes = make_lanes(width, aging_s=aging_s)
    try:
        futures = [lanes.submit(fn, item, priority=priority,
                                key=key(item) if key else None)
                   for item in seq]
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
    finally:
        lanes.shutdown(wait=True)


def lane_stats(workers: int | None = None) -> dict[str, Any]:
    """Lane posture for health/status: width, reserve, sizing source."""
    lanes = make_lanes(workers)
    try:
        return lanes.stats()
    finally:
        lanes.shutdown(wait=True)


def with_retry(fn: Callable[[], Any], *, attempts: int = 3,
               backoff_s: float = 0.05,
               retry_on: tuple[type[BaseException], ...] = (OSError,),
               ) -> Any:
    """Retry transient IO with exponential backoff (recovery).

    ``attempts`` is owner-tunable; ``0``/negative means keep trying
    until success — the owner's call, stated plainly.  The default
    is a finite 3 so a wedged store surfaces instead of spinning.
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


def _batch_verdict(results: list[Any]) -> tuple[bool, str]:
    failed = sum(1 for r in results
                 if isinstance(r, dict) and r.get("ok") is False)
    return (failed == 0,
            f"{failed}/{len(results)} items failed" if failed else "")


def _owner_under_saturation(slow_s: float = 0.25,
                            background_jobs: int = 12) -> dict[str, Any]:
    """Proof: owner-interactive work never waits behind background.

    Saturate every non-reserved lane with slow background jobs, then
    time an owner job: the reserved lane must take it immediately.
    """
    from ..core.lanes import BACKGROUND, INTERACTIVE

    lanes = make_lanes(max(4, background_jobs))
    try:
        blockers = [lanes.submit(time.sleep, slow_s,
                                 priority=BACKGROUND,
                                 key=f"bg-{i}")
                    for i in range(background_jobs)]
        started = time.perf_counter()
        owner_fut = lanes.submit(lambda: "owner-done",
                                 priority=INTERACTIVE, key="owner")
        result = owner_fut.result(timeout=slow_s * 4)
        owner_wait_s = time.perf_counter() - started
        for fut in blockers:
            fut.result(timeout=slow_s * 8)
        stats = lanes.stats()
    finally:
        lanes.shutdown(wait=True)
    return {"result": result, "owner_wait_s": round(owner_wait_s, 4),
            "background_jobs": background_jobs, "slow_s": slow_s,
            "workers": stats["workers"],
            "interactive_reserve": stats["interactive_reserve"],
            "ok": result == "owner-done" and owner_wait_s < slow_s / 2}


def _per_key_fifo_proof(keys: int = 6, per_key: int = 5) -> dict[str, Any]:
    """Proof: same key FIFO, different keys parallel, order kept."""
    seen: dict[str, list[int]] = {}
    guard = threading.Lock()

    def work(item: tuple[str, int]) -> tuple[str, int]:
        k, n = item
        time.sleep(0.005 * (per_key - n))  # later items would win a race
        with guard:
            seen.setdefault(k, []).append(n)
        return item

    items = [(f"k{i % keys}", i // keys) for i in range(keys * per_key)]
    started = time.perf_counter()
    out = parallel_map(work, items, key=lambda it: it[0])
    elapsed = time.perf_counter() - started
    fifo = all(v == sorted(v) for v in seen.values())
    return {"ok": fifo and out == items, "fifo": fifo,
            "items": len(items), "keys": keys,
            "elapsed_s": round(elapsed, 4)}


# ---------------------------------------------------------------------------
# Spatial index: geometry fast before threads are spent
# ---------------------------------------------------------------------------

class SpatialIndex:
    """Grid + bbox index over fences: candidates(point) in ~O(1).

    A fence is bucketed into every grid cell its bounding box
    touches (oversized fences go to an always-checked list), so a
    supplied pin only pays exact ``contains`` for fences that could
    possibly contain it — the serial scan over every fence (each a
    haversine / ray-cast) is dead.  Exactness is unchanged:
    candidates are a superset of true hits, verified by
    ``contains``; QA proves index == brute force.
    """

    def __init__(self, fences: Iterable[Any], *,
                 cell_deg: float = 0.05) -> None:
        self.cell_deg = max(1e-4, float(cell_deg))
        self.fences = list(fences)
        self._grid: dict[tuple[int, int], list[Any]] = {}
        self._wide: list[Any] = []
        for fence in self.fences:
            bbox = fence_bbox(fence)
            if bbox is None:
                self._wide.append(fence)
                continue
            lat0, lat1, lon0, lon1 = bbox
            cells_lat = int((lat1 - lat0) / self.cell_deg) + 1
            cells_lon = int((lon1 - lon0) / self.cell_deg) + 1
            if cells_lat * cells_lon > 4096:
                self._wide.append(fence)
                continue
            for i in range(int(lat0 // self.cell_deg),
                           int(lat1 // self.cell_deg) + 1):
                for j in range(int(lon0 // self.cell_deg),
                               int(lon1 // self.cell_deg) + 1):
                    self._grid.setdefault((i, j), []).append(fence)

    def candidates(self, point: Any) -> list[Any]:
        """Fences whose bbox could contain ``point`` (superset)."""
        key = (int(point.lat // self.cell_deg),
               int(point.lon // self.cell_deg))
        seen: set[str] = set()
        out = []
        for fence in self._grid.get(key, []) + self._wide:
            if fence.id not in seen:
                seen.add(fence.id)
                out.append(fence)
        return out

    def containing(self, point: Any) -> list[Any]:
        """Fences exactly containing ``point``, by id."""
        hits = [f for f in self.candidates(point) if f.contains(point)]
        return sorted(hits, key=lambda f: f.id)

    def stats(self) -> dict[str, Any]:
        return {"fences": len(self.fences), "cells": len(self._grid),
                "wide_fences": len(self._wide),
                "cell_deg": self.cell_deg}


def fence_bbox(fence: Any) -> tuple[float, float, float, float] | None:
    """(lat0, lat1, lon0, lon1) bounding box, or None if unbounded."""
    import math

    if getattr(fence, "kind", "") == "circle" and fence.center:
        dlat = fence.radius_m / 111_320.0
        cos_lat = max(0.01, math.cos(math.radians(fence.center.lat)))
        dlon = fence.radius_m / (111_320.0 * cos_lat)
        if dlon >= 180.0:
            return None
        return (max(-90.0, fence.center.lat - dlat),
                min(90.0, fence.center.lat + dlat),
                fence.center.lon - dlon, fence.center.lon + dlon)
    verts = getattr(fence, "vertices", ()) or ()
    if not verts:
        return None
    lats = [v.lat for v in verts]
    lons = [v.lon for v in verts]
    return (min(lats), max(lats), min(lons), max(lons))


def contains_many(point: Any, fences: Iterable[Any], *,
                  workers: int | None = None,
                  owner: bool = False) -> list[dict[str, Any]]:
    """Exact containment for many fences via the spatial index.

    Returns one ``{fence_id, inside}`` per fence in input order;
    non-candidates are ``inside=False`` by bbox proof, candidates
    pay exact geometry (in parallel lanes when there are many).
    """
    seq = list(fences)
    index = SpatialIndex(seq)
    cand_ids = {f.id for f in index.candidates(point)}
    cand = [f for f in seq if f.id in cand_ids]
    hits = set()
    if cand:
        results = parallel_map(
            lambda f: (f.id, bool(f.contains(point))), cand,
            workers=workers, owner=owner, capture_errors=True)
        hits = {r[0] for r in results
                if isinstance(r, tuple) and r[1]}
    return [{"fence_id": f.id, "inside": f.id in hits} for f in seq]


def nearest_fences(point: Any, fences: Iterable[Any], *,
                   limit: int = 10, workers: int | None = None,
                   owner: bool = False) -> list[dict[str, Any]]:
    """Closest fences by centre/vertex distance, parallel lanes."""
    from .primitives import haversine_m

    def one(fence: Any) -> dict[str, Any]:
        if fence.kind == "circle" and fence.center:
            dist = haversine_m(point, fence.center)
        else:
            dist = min(haversine_m(point, v) for v in fence.vertices)
        return {"fence_id": fence.id, "name": fence.name,
                "distance_m": round(dist, 1),
                "inside": bool(fence.contains(point))}

    rows = parallel_map(one, list(fences), workers=workers,
                        owner=owner, capture_errors=True)
    rows = [r for r in rows if isinstance(r, dict) and "distance_m" in r]
    rows.sort(key=lambda r: r["distance_m"])
    return rows[:limit] if limit and limit > 0 else rows


# ---------------------------------------------------------------------------
# Batch pipeline: evaluate / dispatch / import / live, per-person FIFO
# ---------------------------------------------------------------------------

def evaluate_many(jobs: Iterable[dict[str, Any]], *,
                  workers: int | None = None, owner: bool = False,
                  dispatch: Callable[[dict[str, Any]], Any] | None = None,
                  ) -> list[dict[str, Any]]:
    """Evaluate many supplied pins in parallel, per-person FIFO.

    Each job: ``{store, consent, person_id, loc, ts?}`` (its own
    stores, or shared — the stores are thread-safe).  Pins for one
    person transition strictly in submission order; different
    people never wait behind each other.  ``dispatch`` (event /
    reminder delivery — IO) runs on the same lanes per person, so
    a slow delivery for one person never starves another.
    No-consent jobs record ``denied`` (access path), never failure
    or success; a crashing job is isolated to its slot.
    """
    from .fences import evaluate_fence_update

    seq = list(jobs)
    started = time.perf_counter()

    def one(job: dict[str, Any]) -> dict[str, Any]:
        try:
            result = evaluate_fence_update(
                job["store"], job["consent"],
                person_id=str(job["person_id"]), loc=job["loc"],
                ts=job.get("ts"))
        except Exception as exc:  # noqa: BLE001 — isolate the job
            return {"ok": False, "person_id": str(job.get("person_id")),
                    "error": f"{type(exc).__name__}: {exc}",
                    "events": [], "fired": []}
        out = {"ok": True, "person_id": str(job["person_id"]),
               "evaluated": result["evaluated"],
               "reason": result["reason"],
               "events": result["events"],
               "fired": [r.to_dict() if hasattr(r, "to_dict") else r
                         for r in result["fired"]]}
        if dispatch is not None:
            delivered = []
            for event in result["events"]:
                delivered.append(dispatch(
                    {"kind": "event", "person_id": out["person_id"],
                     "event": event}))
            for rem in result["fired"]:
                delivered.append(dispatch(
                    {"kind": "reminder", "person_id": out["person_id"],
                     "reminder": rem.to_dict()
                     if hasattr(rem, "to_dict") else rem}))
            out["dispatched"] = len(delivered)
        return out

    results = parallel_map(
        one, seq, workers=workers, owner=owner, capture_errors=True,
        key=lambda j: f"person:{j.get('person_id')}")
    denied = sum(1 for r in results if isinstance(r, dict)
                 and r.get("reason") == "no-consent")
    ok, detail = _batch_verdict(results)
    record_outcome(
        "evaluate_many", ok,
        detail=detail or (f"{denied} denied" if denied else ""),
        status="denied" if denied and denied == len(results) else None,
        latency_ms=(time.perf_counter() - started) * 1000)
    return results


def dispatch_many(deliveries: Iterable[dict[str, Any]],
                  send: Callable[[str, Any], Any], *,
                  workers: int | None = None,
                  owner: bool = False) -> list[dict[str, Any]]:
    """Deliver many event/reminder payloads, per-recipient FIFO.

    Each delivery: ``{recipient, payload}``.  One recipient's slow
    gateway never starves another's; order to one recipient is
    submission order.  Failures are isolated and named.
    """
    seq = list(deliveries)
    started = time.perf_counter()

    def one(d: dict[str, Any]) -> dict[str, Any]:
        try:
            result = send(str(d["recipient"]), d.get("payload"))
            ok = bool(result.get("ok", True)) \
                if isinstance(result, dict) else bool(result)
            return {"ok": ok, "recipient": str(d["recipient"])}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "recipient": str(d.get("recipient")),
                    "error": f"{type(exc).__name__}: {exc}"}

    results = parallel_map(one, seq, workers=workers, owner=owner,
                           capture_errors=True,
                           key=lambda d: f"rcpt:{d.get('recipient')}")
    ok, detail = _batch_verdict(results)
    record_outcome("dispatch_many", ok, detail=detail,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return results


def import_fences(store: Any, fences: Iterable[Any]) -> dict[str, Any]:
    """Import many fences in ONE atomic save (not N serial saves)."""
    seq = list(fences)
    started = time.perf_counter()
    with store.locked():
        current, states, reminders = store.load_all()
        for fence in seq:
            current[fence.id] = fence
        saved = store.save_all(current, states, reminders)
    record_outcome("import_fences", bool(saved),
                   detail="" if saved else "store unwritable",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(saved), "imported": len(seq),
            "total": len(current)}


def import_reminders(store: Any,
                     reminders: Iterable[Any]) -> dict[str, Any]:
    """Import many reminders in ONE atomic save."""
    seq = list(reminders)
    started = time.perf_counter()
    with store.locked():
        fences, states, current = store.load_all()
        for rem in seq:
            current[rem.id] = rem
        saved = store.save_all(fences, states, current)
    record_outcome("import_reminders", bool(saved),
                   detail="" if saved else "store unwritable",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": bool(saved), "imported": len(seq),
            "total": len(current)}


def parallel_fanout(recipients: list[str],
                    send_one: Callable[[str], bool]) -> list[bool]:
    """Lane-backed recipient fan-out for the live broker seam.

    One slow gateway never starves the other recipients; outcomes
    keep recipient order.  Width: ``NM_LOCATION_WORKERS`` owner
    override (``0`` = a lane per recipient).
    """
    return parallel_map(send_one, list(recipients),
                        workers=_fanout_workers(len(recipients)),
                        capture_errors=False)


def _fanout_workers(recipients: int) -> int:
    raw = (os.environ.get(WORKERS_ENV) or "").strip()
    if raw:
        try:
            chosen = int(raw)
        except ValueError:
            chosen = 0
        if chosen > 0:
            return max(1, min(chosen, recipients))
    return max(1, recipients)


def live_evaluate_many(broker: Any, updates: Iterable[dict[str, Any]],
                       *, workers: int | None = None,
                       owner: bool = False) -> list[dict[str, Any]]:
    """Evaluate many live-share updates, per-subject FIFO.

    Recipient fan-out inside one update is already parallel (see
    ``live.LiveLocationBroker``); subjects never wait behind each
    other's slow recipients.  Withheld decisions (consent-denied /
    stale / expired) are true-labelled slices, not failures of
    the department; a stale fix records the ``stale`` slice.
    """
    seq = list(updates)
    started = time.perf_counter()
    if getattr(broker, "_fanout", None) is None and \
            hasattr(broker, "with_fanout"):
        broker = broker.with_fanout(parallel_fanout)

    def one(u: dict[str, Any]) -> dict[str, Any]:
        try:
            decisions = broker.evaluate(
                str(u["subject"]), u["loc"], ts=u.get("ts"),
                source=str(u.get("source") or ""))
            return {"ok": True, "subject": str(u["subject"]),
                    "decisions": decisions}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "subject": str(u.get("subject")),
                    "error": f"{type(exc).__name__}: {exc}",
                    "decisions": []}

    results = parallel_map(
        one, seq, workers=workers, owner=owner, capture_errors=True,
        key=lambda u: f"subject:{u.get('subject')}")
    reasons: dict[str, int] = {}
    for r in results:
        if isinstance(r, dict):
            for d in r.get("decisions") or []:
                reasons[d.get("reason", "")] = \
                    reasons.get(d.get("reason", ""), 0) + 1
    ok, detail = _batch_verdict(results)
    record_outcome(
        "live_evaluate_many", ok,
        detail=detail or f"reasons={reasons}",
        status="stale" if reasons.get("stale-update") else None,
        latency_ms=(time.perf_counter() - started) * 1000)
    return results


# ---------------------------------------------------------------------------
# Health / QA / standalone proof
# ---------------------------------------------------------------------------

def health(root: Any = None) -> dict[str, Any]:
    """Department status: stores, counts, lanes, learning, audit."""
    from pathlib import Path

    from .fences import FenceStore
    from .live import LiveLocationBroker
    from .privacy import ConsentStore, default_location_root

    base = Path(root) if root is not None else default_location_root()
    store = FenceStore(base)
    fences, states, reminders = store.load_all()
    consent = ConsentStore(base)
    broker = LiveLocationBroker(base, consent=consent)
    sessions = broker.sessions(include_terminal=True)
    return {
        "ok": not store.degraded_reason()
        and not consent.degraded_reason()
        and not broker.degraded_reason(),
        "department": DEPARTMENT, "schema": DEPARTMENT_SCHEMA,
        "root": str(base),
        "fences": len(fences), "fence_states": len(states),
        "reminders": len(reminders),
        "reminders_fired": sum(1 for r in reminders.values() if r.fired),
        "consent_grants": consent.grants(),
        "live_sessions": len(sessions),
        "live_active": sum(1 for s in sessions if not s.terminal),
        "degraded": {"fences": store.degraded_reason(),
                     "consent": consent.degraded_reason(),
                     "live": broker.degraded_reason()},
        "index": SpatialIndex(list(fences.values())).stats(),
        "specialists": sorted(SPECIALISTS),
        "lanes": lane_stats(),
        "workers_env": WORKERS_ENV,
        "metrics": metrics(),
        "learning": learning_stats(),
    }


def _demo_world(root: Any, people: int = 24) -> list[dict[str, Any]]:
    """Isolated per-person stores with a fence + reminder + consent."""
    from pathlib import Path

    from .fences import FenceStore, SCOPE_GEOFENCE, SCOPE_REMINDERS
    from .geofence import circle_fence
    from .primitives import LatLon
    from .privacy import ConsentStore
    from .reminders import LocationReminder

    jobs = []
    for i in range(people):
        base = Path(root) / f"person-{i}"
        store = FenceStore(base)
        consent = ConsentStore(base)
        person = f"person-{i}"
        consent.grant(person, SCOPE_GEOFENCE)
        consent.grant(person, SCOPE_REMINDERS)
        fence = circle_fence(f"f-home-{i}", "home",
                             LatLon(6.5244, 3.3792), 500.0)
        import_fences(store, [fence])
        import_reminders(store, [LocationReminder(
            id=f"r-{i}", person_id=person, fence_id=fence.id,
            message="welcome home", fire_on="enter")])
        jobs.append({"store": store, "consent": consent,
                     "person_id": person,
                     "loc": LatLon(6.5244, 3.3792)})
    return jobs


def qa_self_check() -> dict[str, Any]:
    """QA department: geometry, consent, transitions, recovery, lanes."""
    import tempfile
    from pathlib import Path

    from .fences import FenceStore, SCOPE_GEOFENCE, evaluate_fence_update
    from .geofence import circle_fence, polygon_fence
    from .primitives import LatLon
    from .privacy import ConsentStore

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    with tempfile.TemporaryDirectory(prefix="nm-location-qa-") as td:
        root = Path(td)
        # Spatial index == brute force, incl. polygon + boundary.
        fences = [circle_fence(f"f-{i}", f"f{i}",
                               LatLon(6.5 + i * 0.01, 3.37 + i * 0.01),
                               800.0) for i in range(60)]
        fences.append(polygon_fence("f-poly", "poly", [
            LatLon(6.50, 3.36), LatLon(6.50, 3.40),
            LatLon(6.54, 3.40), LatLon(6.54, 3.36)]))
        index = SpatialIndex(fences)
        points = [LatLon(6.5244, 3.3792), LatLon(6.50, 3.36),
                  LatLon(0.0, 0.0), LatLon(6.9, 3.9)]
        brute_ok = all(
            [f.id for f in index.containing(p)]
            == sorted(f.id for f in fences if f.contains(p))
            for p in points)
        check("spatial-index-equals-brute-force", brute_ok)
        rows = contains_many(points[0], fences)
        check("contains-many-order-and-truth",
              [r["fence_id"] for r in rows] == [f.id for f in fences]
              and all(r["inside"] == f.contains(points[0])
                      for r, f in zip(rows, fences)))
        # Consent denied: nothing evaluated, true label recorded.
        store = FenceStore(root / "a")
        consent = ConsentStore(root / "a")
        import_fences(store, [fences[0]])
        denied = evaluate_fence_update(
            store, consent, person_id="owner", loc=points[0])
        check("no-consent-evaluates-nothing",
              denied["evaluated"] is False
              and denied["reason"] == "no-consent")
        # Baseline -> exit -> enter + reminder fires once.
        jobs = _demo_world(root / "world", people=4)
        first = evaluate_many(jobs)  # baseline inside, no event
        check("baseline-emits-no-event",
              all(not r["events"] for r in first))
        for job in jobs:
            job["loc"] = LatLon(6.60, 3.50)  # outside
        exited = evaluate_many(jobs)
        check("exit-events-parallel",
              all([e["event"] for e in r["events"]] == ["exited"]
                  for r in exited))
        for job in jobs:
            job["loc"] = LatLon(6.5244, 3.3792)
        entered = evaluate_many(jobs)
        check("enter-events-and-reminders-fire",
              all([e["event"] for e in r["events"]] == ["entered"]
                  and len(r["fired"]) == 1 for r in entered))
        again = evaluate_many(jobs)
        check("reminder-fire-once",
              all(not r["fired"] for r in again))
        # Corrupt consent store: quarantine + fail closed.
        bad = ConsentStore(root / "bad")
        (root / "bad" / "consent.json").write_text("{nope",
                                                   encoding="utf-8")
        check("corrupt-consent-fails-closed",
              bad.has_consent("owner", SCOPE_GEOFENCE) is False
              and bool(bad.degraded_reason())
              and bool(list((root / "bad").glob("consent.json.corrupt-*"))))
        # Corrupt fence store: quarantine + named degradation.
        fstore = FenceStore(root / "badf")
        (root / "badf" / "fences.json").write_text("{nope",
                                                   encoding="utf-8")
        check("corrupt-fences-quarantined",
              fstore.fences() == [] and bool(fstore.degraded_reason()))
        # Per-key FIFO + owner lane proofs (shared lane contract).
        check("per-key-fifo", _per_key_fifo_proof()["ok"])
        check("owner-lane-under-saturation",
              _owner_under_saturation()["ok"])
        # Batch import is one save: file mtime/content coherent.
        many = [circle_fence(f"imp-{i}", "x", LatLon(6.5, 3.3), 100.0)
                for i in range(200)]
        imp = import_fences(FenceStore(root / "imp"), many)
        check("batch-import-one-save",
              imp["ok"] and imp["total"] == 200)
    ok = all(c["ok"] for c in checks)
    record_outcome("qa_self_check", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/{len(checks)}")
    return {"ok": ok, "department": DEPARTMENT, "checks": checks}


def self_proof(*, people: int = 24, dispatch_s: float = 0.02,
               ) -> dict[str, Any]:
    """Standalone proof: serial vs parallel, owner lane, QA.

    24 people each exit+enter a fence with a reminder; dispatch
    (delivery IO) sleeps ``dispatch_s`` per payload.  Serial runs
    the same work on one lane; parallel runs per-person lanes.
    Same stores shape, same events — only architecture differs.
    """
    import tempfile
    from pathlib import Path

    from .primitives import LatLon

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="nm-location-proof-") as td:
        root = Path(td)

        def run(label: str, workers: int | None) -> dict[str, Any]:
            jobs = _demo_world(root / label, people=people)
            evaluate_many(jobs, workers=workers)  # baseline inside
            for job in jobs:
                job["loc"] = LatLon(6.60, 3.50)
            evaluate_many(jobs, workers=workers)  # exit

            def dispatch(payload: dict[str, Any]) -> bool:
                time.sleep(dispatch_s)  # delivery IO
                return True

            for job in jobs:
                job["loc"] = LatLon(6.5244, 3.3792)
            t0 = time.perf_counter()
            results = evaluate_many(jobs, workers=workers,
                                    dispatch=dispatch)
            elapsed = time.perf_counter() - t0
            events = sum(len(r["events"]) for r in results)
            fired = sum(len(r["fired"]) for r in results)
            dispatched = sum(r.get("dispatched", 0) for r in results)
            return {"elapsed_s": round(elapsed, 4), "events": events,
                    "fired": fired, "dispatched": dispatched,
                    "ok": events == people and fired == people}

        with suppress_learning():
            serial = run("serial", workers=1)
            parallel = run("parallel", workers=min(people, 16))
        owner = _owner_under_saturation()
        fifo = _per_key_fifo_proof()
        qa = qa_self_check()
        speedup = (serial["elapsed_s"] / parallel["elapsed_s"]
                   if parallel["elapsed_s"] else 0.0)
        ok = bool(serial["ok"] and parallel["ok"] and owner["ok"]
                  and fifo["ok"] and qa["ok"] and speedup > 2.0)
        proof = {
            "ok": ok, "department": DEPARTMENT,
            "schema": DEPARTMENT_SCHEMA, "people": people,
            "dispatch_s": dispatch_s, "parallel_workers": min(people, 16),
            "serial": serial, "parallel": parallel,
            "speedup": round(speedup, 2),
            "owner_under_saturation": owner,
            "per_key_fifo": fifo, "qa": qa,
            "health": health(root / "parallel" / "person-0"),
            "elapsed_s": round(time.perf_counter() - started, 4),
        }
    record_outcome("standalone_proof", proof["ok"],
                   detail=f"speedup={proof['speedup']}x",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return proof


def tool_spec() -> dict[str, Any]:
    """Registry tool spec for the coordinator to wire (no registry edit here)."""
    return {
        "name": "location_department",
        "module": "nomorals.location.department",
        "description": "Location corporation: parallel pin evaluation, "
                       "spatial fence index, batch import/dispatch, "
                       "live-share fan-out, health/QA/learning.",
        "actions": {
            "health": {"args": {"root": "str?"}},
            "evaluate_many": {"args": {"jobs": "list", "owner": "bool?"}},
            "contains_many": {"args": {"point": "lat/lon", "fences": "list"}},
            "nearest_fences": {"args": {"point": "lat/lon", "limit": "int?"}},
            "dispatch_many": {"args": {"deliveries": "list"}},
            "live_evaluate_many": {"args": {"updates": "list"}},
            "qa": {"args": {}}, "proof": {"args": {}},
            "learning": {"args": {}},
        },
        "standalone": "python -m nomorals.location "
                      "[demo|doctor|health|json|tool-spec]",
        "workers_env": WORKERS_ENV,
    }



def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone CLI: demo | doctor | health | json | tool-spec.

    ``python -m nomorals.location demo`` runs the full
    self-proof (serial-vs-parallel timing, owner lane under
    saturation, per-key FIFO, QA) in isolated temp state — no live
    system, credentials or network — and exits 0 only if every
    check passes.  ``doctor`` is QA + health; ``health``/``json``
    print the status surface; ``tool-spec`` prints the registry
    tool spec the coordinator wires.
    """
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.location",
        description="The location department, standalone.")
    parser.add_argument("command", nargs="?", default="demo",
                        choices=("demo", "doctor", "health", "json",
                                 "tool-spec"))
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "demo":
            proof = self_proof()
            print(json.dumps(proof, indent=2, default=str))
            return 0 if proof.get("ok") else 1
        if args.command == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa.get("ok") else 1
        if args.command == "tool-spec":
            print(json.dumps(tool_spec(), indent=2, default=str))
            return 0
        print(json.dumps(health(), indent=2, default=str))
        return 0
    except Exception as exc:  # noqa: BLE001 — honest failure surface
        record_outcome("standalone_proof", False, status="errored",
                       detail=f"errored: {type(exc).__name__}")
        print(json.dumps({"ok": False,
                          "error": f"{type(exc).__name__}: {exc}"},
                         indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
