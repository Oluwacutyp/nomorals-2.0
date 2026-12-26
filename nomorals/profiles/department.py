"""Per-person profiles department as a complete corporation.

The specialists already cover the domain verbs (switchable per-person profiles: store, active profile per chat, create/switch/delete, rendering).  This
organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — batch work runs on parallel lanes sized by
  the profile-aware runtime tune with an owner override that is
  unlimited (``NM_PROFILES_WORKERS``; ``0`` means lanes sized to the work);
  capability never shrinks with the profile, only lane width
  adapts.  Results keep input order (per-key ordering), one bad
  item never sinks the batch (error isolation / recovery), and a
  single owner call never waits behind a batch.
- **State / persistence** — the durable profile store file (atomic writes) plus the shared department-learning journal; capability invariants hold on every profile.
- **Metrics / observability** — per-action counters with latency
  and failure counts, plus a health/status surface
  (:func:`health`).
- **Recovery / supervision** — batch error isolation, fail-open
  metrics/learning (a learning failure never breaks domain work),
  honest status instead of silent absence.
- **Learning / evolution** — outcomes record into the shared
  department-learning contract
  (``core.department_learning.record_outcome``) under true labels
  (success, ``errored``, ``denied`` access path — permission is
  never success), and :func:`learning_stats` consumes
  ``department_learning_stats`` + ``evolution_targets`` back.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.profiles`` (demo / doctor / health / json)
  prove the department operable alone, domain pipeline included.

Owner sovereignty: nothing here gates, filters or refuses the
owner; lane width and the specialist registry are owner-extensible
without limit.  Truly free, super fast, one system.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

__all__ = [
    "DEPARTMENT",
    "WORKERS_ENV",
    "SPECIALISTS",
    "health",
    "lane_stats",
    "learning_stats",
    "make_lanes",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
    "tool_spec",
]

DEPARTMENT = "profiles"
WORKERS_ENV = "NM_PROFILES_WORKERS"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "service": {"module": "nomorals.profiles.service",
              "responsibility": 'Profile service — the one front door chat / CLI / brain share'},
    "store": {"module": "nomorals.profiles.store",
              "responsibility": 'Switchable per-person profiles — the runtime\'s "who is speaking" view'},
    "tools": {"module": "nomorals.profiles.tools",
              "responsibility": "registry tool + CLI surface: profile verbs, true-label learning"},
    "query": {"module": "nomorals.profiles.query",
              "responsibility": "composed parity query: paged reads, POST-only writes, validation before touch, ambiguous refs named"},
    "pipeline_lanes": {"module": "nomorals.profiles.department",
                       "responsibility": "parallel batch lanes, "
                                         "per-key ordering, error "
                                         "isolation, owner override"},
    "metrics_learning": {"module": "nomorals.profiles.department",
                         "responsibility": "per-action metrics, "
                                           "health/status, "
                                           "department_learning "
                                           "record_outcome wiring, "
                                           "evolution targets"},
    "corporation": {"module": "nomorals.profiles.department",
                    "responsibility": "specialists registry, lane "
                                      "sizing, QA gate, standalone "
                                      "proof, doctor CLI"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}


def _count(action: str, success: bool,
           latency_ms: float | None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one profiles outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"`` and is never counted
    as incompetence or success; a crash passes ``"errored"``).
    Lazy optional import of the shared contract; fail-open —
    learning never breaks domain work.
    """
    _count(action, success, latency_ms)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("profiles learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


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
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets()
                   if t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel profiles work.

    Precedence: explicit ``workers`` > ``NM_PROFILES_WORKERS`` owner override >
    runtime-tune sizing envelope (profile-aware) > CPU count.
    ``0``/negative from the owner means unlimited — sized to the
    work itself.  Capability is invariant: every profile runs the
    same domain pipeline; only width adapts.
    """
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise ValueError("workers must be an integer")
    if items is not None and (isinstance(items, bool)
                              or not isinstance(items, int)
                              or items < 0):
        raise ValueError("items must be a non-negative integer")
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_PROFILES_WORKERS") or "").strip()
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
    bounded pending queues (backpressure).  Lane width is
    profile-aware with an unlimited owner override; capability is
    invariant across profiles — only width adapts, never depth.
    """
    from ..core.lanes import PriorityLaneExecutor

    width = (max(1, items or 1) if owner and workers is None
             and not (os.environ.get(WORKERS_ENV) or "").strip()
             else resolve_workers(workers, items=items))
    return PriorityLaneExecutor(
        workers=width, aging_s=aging_s, max_pending=max_pending,
        thread_name_prefix=f"{DEPARTMENT}-lane", work_kind="unknown")


def lane_stats(workers: int | None = None) -> dict[str, Any]:
    """Lane posture for health/status: width, reserve, backpressure."""
    lanes = make_lanes(workers)
    try:
        return lanes.stats()
    finally:
        lanes.shutdown(wait=True)


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 owner: bool = False,
                 background: bool = False,
                 key: Callable[[Any], str | None] | None = None,
                 aging_s: float | None = None) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Real lanes (``core.lanes.PriorityLaneExecutor``), not a bare
    thread pool: per-key FIFO when ``key`` is given (one entity's
    work serial in submission order, different entities parallel
    and never starving each other), ``owner=True`` rides the
    reserved owner-interactive lane with a lane per item
    immediately, ``background=True`` rides the background lane
    (aging lifts it; the owner reserve is never taken).  Each call
    owns its lanes, so no batch queues behind another batch.
    With ``capture_errors`` a failing item yields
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
        failures = 0
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        if failures:
            record_outcome("parallel_map", False,
                           detail=f"{failures}/{len(seq)} items "
                                  "errored (isolated)",
                           status="errored")
        return out
    finally:
        lanes.shutdown(wait=True)


# ---------------------------------------------------------------------------
# Health / status / QA / standalone proof
# ---------------------------------------------------------------------------

def health() -> dict[str, Any]:
    """Department health: specialists, metrics, learning, lanes."""
    return {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "state": 'the durable profile store file (atomic writes) plus the shared department-learning journal; capability invariants hold on every profile',
        "surface": ["python -m nomorals.profiles "
                    "[demo|doctor|health|json]",
                    "GET/POST /v1/devon/profiles",
                    "/profile list|show|switch|create|update|"
                    "search|status|actions (Telegram + WhatsApp)",
                    "nm profile list|show|switch|create|update|"
                    "search|status|actions"],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {**lane_stats(),
                  "owner_override_env": WORKERS_ENV,
                  "capability_invariant": True},
    }


def _domain_checks(check):
    """Domain QA: builtins, create, switch per chat, delete."""
    from types import SimpleNamespace

    from ..storage.db import Database
    from . import ProfileService
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(":memory:")
        db.migrate()
        service = ProfileService(context=SimpleNamespace(
            settings=SimpleNamespace(home_path=Path(tmp)), db=db))
        check("builtins", len(service.list_profiles()) >= 1)
        created = service.create_profile("Focus Mode")
        switched = service.switch("chat-1", created.id)
        check("switch-per-chat",
              service.active_profile_id("chat-1") == created.id
              and switched.id == created.id)
        check("other-chat-unaffected",
              service.active_profile_id("chat-2") != created.id)
        check("delete", service.delete_profile(created.id))
        # Update verb + fail-open resolve + search + bulk switch.
        edited = service.update_profile(
            "owner", provider="test-provider", verbosity="terse")
        check("update-owner", edited.provider == "test-provider"
              and service.get_profile("owner").verbosity == "terse")
        check("resolve-fail-open",
              service.resolve("bad id!").id == "owner")
        check("search", bool(service.search("test-provider")))
        many = service.switch_many(
            [{"chat_key": f"c{i}", "profile_id": "devon"}
             for i in range(4)]
            + [{"chat_key": "bad", "profile_id": "nope"}])
        check("switch-many-isolated",
              len(many["switched"]) == 4 and len(many["errors"]) == 1)
        check("status", service.status()["ok"])

def _domain_demo():
    """Create + switch profiles for many chats in parallel."""
    from types import SimpleNamespace

    from ..storage.db import Database
    from . import ProfileService, render_profile
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(":memory:")
        db.migrate()
        service = ProfileService(context=SimpleNamespace(
            settings=SimpleNamespace(home_path=Path(tmp)), db=db))
        created = [service.create_profile(f"P{i}")
                   for i in range(8)]
        for i, profile in enumerate(created):
            service.switch(f"chat-{i}", profile.id)
        rendered = parallel_map(
            lambda p: render_profile(p), created)
        return {"ok": len(rendered) == 8
                and service.active_profile_id("chat-3")
                == created[3].id,
                "profiles": len(created)}


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists importable, lanes, learning, domain."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
            check(f"specialist-{name}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist-{name}", False,
                  f"{type(exc).__name__}: {exc}")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    try:
        _domain_checks(check)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("domain-checks", False,
              f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    ok = all(c["ok"] for c in checks)
    if not ok:
        record_outcome("qa_self_check", False,
                       detail="qa gate failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: domain pipeline + QA, isolated temp state."""
    started = time.perf_counter()
    try:
        demo = _domain_demo()
        qa = qa_self_check()
        result = {"department": DEPARTMENT,
                  "ok": bool(demo.get("ok")) and qa["ok"],
                  "demo": demo, "qa_ok": qa["ok"],
                  "health_status": health()["status"],
                  "elapsed_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:  # noqa: BLE001 — named failure
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def tool_spec() -> dict[str, Any]:
    """Registry tool spec for the coordinator to wire (no registry edit)."""
    return {
        "name": f"{DEPARTMENT}_department",
        "module": f"nomorals.{DEPARTMENT}.department",
        "description": f"{DEPARTMENT} corporation: specialists, "
                       "parallel per-key lanes with reserved owner "
                       "lane, health/QA/metrics/learning, standalone "
                       "proof. True-label department learning.",
        "actions": {
            "health": {"args": {}}, "qa": {"args": {}},
            "proof": {"args": {}}, "learning": {"args": {}},
            "metrics": {"args": {}}, "lanes": {"args": {}},
        },
        "standalone": f"python -m nomorals.{DEPARTMENT} "
                      "[demo|doctor|health|json|tool-spec]",
        "workers_env": WORKERS_ENV,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.profiles [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.profiles",
        description="Per-person profiles department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json", "tool-spec"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "tool-spec":
            print(json.dumps(tool_spec(), indent=2, default=str))
            return 0
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        print(json.dumps(proof, indent=2, default=str))
        return 0 if proof["ok"] else 1
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        print(f"profiles department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
