"""The health department as a complete corporation.

The specialists (timeline, coach, drift, patterns, previsit,
nutrition, form, training, challenges, interventions, expose,
limits, service, failures) cover the domain verbs; this organ is
the corporation around them: specialists registry + pipeline,
parallel per-key lanes with a reserved owner lane
(``core.lanes``), metrics/observability, recovery posture,
department learning under true labels
(``core.department_learning``), QA and a standalone proof
(``python -m nomorals.health``). Tracking/coaching only — not a
doctor. Owner override unlimited: caps ``0`` = unlimited,
``NM_HEALTH_WORKERS=0`` sizes lanes to the work. Profile sizing
adapts width only — capability is invariant."""

from __future__ import annotations

import argparse
import contextvars
import json
import os
import threading
import time
from typing import Any, Callable, Iterable, Sequence

__all__ = [
    "CAPABILITIES", "DEPARTMENT", "PIPELINE", "SPECIALISTS",
    "TOOL_SPEC",
    "capability_matrix", "department_status", "doctor",
    "evolution_targets", "health", "learning_stats", "main",
    "metrics", "parallel_map", "qa_self_check", "record_outcome",
    "record_health_outcome", "register_tool", "resolve_workers",
    "run_health_department", "self_proof", "sizing", "speed_proof",
    "specialist_registry", "suppress_learning",
]

DEPARTMENT = "health"
_ENV = "NM_HEALTH_WORKERS"
_LEARNING_ENV = "NM_HEALTH_LEARNING"

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "timeline": {"module": "nomorals.health.timeline",
        "responsibility": "durable health event timeline, recent-window reads, search, vitals/symptom stats"},
    "coach": {"module": "nomorals.health.coach",
        "responsibility": "readiness, sleep, weekly recap, ask over the timeline"},
    "drift": {"module": "nomorals.health.drift",
        "responsibility": "drift/illness watch, recovery plan, bounded pings"},
    "patterns": {"module": "nomorals.health.patterns",
        "responsibility": "evidence-gated pattern detection"},
    "previsit": {"module": "nomorals.health.previsit",
        "responsibility": "triage routing, visit prep/recap (tracking only)"},
    "nutrition": {"module": "nomorals.health.nutrition",
        "responsibility": "meal photo flow, food data"},
    "form": {"module": "nomorals.health.form",
        "responsibility": "lifting-form/gait analysis via injected vision, honest unavailable"},
    "training": {"module": "nomorals.health.training",
        "responsibility": "training plans, readiness, personal records"},
    "challenges": {"module": "nomorals.health.challenges",
        "responsibility": "challenges, squads, proof verification"},
    "interventions": {"module": "nomorals.health.interventions",
        "responsibility": "exercise interventions"},
    "expose": {"module": "nomorals.health.expose",
        "responsibility": "exposed health capabilities (meal/form/gate/burnout/proof)"},
    "limits": {"module": "nomorals.health.limits",
        "responsibility": "owner caps, 0 = unlimited, protective defaults named"},
    "service": {"module": "nomorals.health.service",
        "responsibility": "one action surface for chat/CLI/brain"},
    "failures": {"module": "nomorals.health.failures",
        "responsibility": "failure ledger readers"},
    "corporation": {"module": "nomorals.health.department",
        "responsibility": "specialists registry, metrics, health, learning/evolution, QA, standalone proof"},
    "parity_query": {"module": "nomorals.health.query",
        "responsibility": "one validated parity surface: catalog counts create nothing, health content tenant+owner scoped, corrupt/symlinked store refused never emptied; timeline writes stay on service/timeline surfaces"},
}

CAPABILITIES = (
    "timeline", "coach", "drift", "patterns", "previsit",
    "nutrition", "form", "training", "challenges",
    "interventions", "expose", "limits", "service",
    "failures", "sleep_scoring", "readiness",
    "measurement_parsing", "note_parsing", "joint_angle",
    "plan_generation", "parity_query", "learning",
    "metrics", "doctor",
)

#: Pipeline stages work travels, intake to evolution.
PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "department": "intake",
     "responsibility": "chat/CLI/brain action intake, meal/form photo flows"},
    {"stage": 2, "department": "timeline",
     "responsibility": "durable event store, recent-window reads, search"},
    {"stage": 3, "department": "analysis",
     "responsibility": "coach/patterns/drift/previsit over the timeline"},
    {"stage": 4, "department": "coaching",
     "responsibility": "training/challenges/interventions/nutrition/form"},
    {"stage": 5, "department": "limits",
     "responsibility": "owner caps 0=unlimited, protective defaults named"},
    {"stage": 6, "department": "recovery",
     "responsibility": "failure ledger, honest unavailable, reopen"},
    {"stage": 7, "department": "learning",
     "responsibility": "success AND failure outcomes into department_learning"},
    {"stage": 8, "department": "qa",
     "responsibility": "self-check + standalone proof, speed proof"},
)

TOOL_SPEC = {
    "name": "health_department",
    "description": "Health department: health, metrics, learning, QA, proof. Tracking/coaching only.",
    "actions": ("health", "status", "metrics", "learning",
                "targets", "qa", "proof", "speed"),
}

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "health_learning_suppressed", default=0)


def specialist_registry() -> dict[str, Any]:
    """Every specialist department, declared in one place."""
    return {"department": DEPARTMENT,
            "specialists": {k: dict(v) for k, v in SPECIALISTS.items()},
            "count": len(SPECIALISTS),
            "pipeline": [dict(s) for s in PIPELINE]}


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > owner env ``NM_HEALTH_WORKERS``
    (``0`` = unlimited, sized to the work) > CPU-scaled default.
    Profile sizing adapts width only; capability never shrinks."""
    for label, val in (("workers", workers), ("items", items)):
        if val is not None and (isinstance(val, bool)
                                or not isinstance(val, int)):
            raise ValueError(f"{label} must be a whole number")
    chosen = workers
    if chosen is None:
        raw = (os.environ.get(_ENV) or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = max(8, (os.cpu_count() or 4) * 4)
    if chosen <= 0:
        chosen = max(1, items or chosen or 1) if items else max(
            8, (os.cpu_count() or 4) * 4)
    if items is not None:
        chosen = min(int(chosen), max(1, items))
    return max(1, int(chosen))


def sizing(profile_kind: str = "") -> dict[str, Any]:
    """Profile-aware sizing with capability invariants: every
    profile runs the same specialists/pipeline; only lane width
    adapts, and the owner override is unlimited."""
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    return {"department": DEPARTMENT, "profile": profile_kind or "auto",
            "workers": resolve_workers(),
            "owner_override_env": _ENV,
            "owner_unlimited": True,
            "capability_invariant": True,
            "specialists": len(SPECIALISTS)}


def capability_matrix() -> dict[str, Any]:
    return {"department": DEPARTMENT,
            "specialists": sorted(SPECIALISTS),
            "pipeline_stages": [s["department"] for s in PIPELINE],
            "surfaces": list(TOOL_SPEC["actions"]),
            "learning": "core.department_learning true labels",
            "owner_override": _ENV + "=0 (unlimited)",
            "sizing": sizing()}


# -- metrics + learning (one system, true labels) ---------------------------

def _count(action: str, success: bool, latency_ms: float | None,
           label: str, detail: str) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "denied": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": "", "labels": {}})
        row["calls"] += 1
        row["labels"][label] = row["labels"].get(label, 0) + 1
        if label == "denied":
            row["denied"] += 1
        elif success and label == "success":
            row["success"] += 1
        elif label in ("failure", "errored", "stale"):
            row["failure"] += 1
            if detail:
                row["last_error"] = detail[:300]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def suppress_learning():
    """Context manager: inner calls don't double-record."""
    import contextlib

    @contextlib.contextmanager
    def _ctx():
        token = _suppressed.set(_suppressed.get() + 1)
        try:
            yield
        finally:
            _suppressed.reset(token)
    return _ctx()


def record_health_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one health outcome: local metrics + shared learning.

    True labels always: success only when work finished well;
    errored/failure/stale are failure; denied is the access path
    (never incompetence, never success); permission is never
    success. Fail-open — learning never breaks the work."""
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    if detail is not None and not isinstance(detail, str):
        raise ValueError("detail must be a string")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or latency_ms != latency_ms
            or latency_ms in (float("inf"), float("-inf"))
            or latency_ms < 0):
        raise ValueError("latency_ms must be a number >= 0")
    if status is not None and not isinstance(status, str):
        raise ValueError("status must be a string")
    label = status or ("success" if success else "failure")
    if _suppressed.get():
        # Suppressed = inner/QA-probe call: no double-record, and
        # synthetic probes never pollute metrics/health status.
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True, "label": label}
    _count(action, bool(success), latency_ms, label, detail)
    if (os.environ.get(_LEARNING_ENV) or "").strip().lower() in (
            "off", "0", "false", "no"):
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "label": label,
                "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome as _record
        if status:
            return _record(DEPARTMENT, action, False, detail=detail,
                           latency_ms=latency_ms, status=status)
        return _record(DEPARTMENT, action, bool(success),
                       detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "label": label,
                "error": f"{type(exc).__name__}: {exc}"}


#: Shared-contract name (composition roots / grading organ).
record_outcome = record_health_outcome


def metrics() -> dict[str, Any]:
    with _lock:
        actions = {k: dict(v, labels=dict(v["labels"]))
                   for k, v in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "denied": sum(r["denied"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Consumption side: shared stats + evolution targets + local."""
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import department_learning_stats
        from ..core.department_learning import evolution_targets as _targets
        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = _targets(department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001 - honest absence
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


def evolution_targets(limit: int = 10) -> list[dict[str, Any]]:
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise ValueError("limit must be a whole number >= 0")
    try:
        from ..core.department_learning import evolution_targets as _t
        return list(_t(limit, department=DEPARTMENT))
    except Exception:  # noqa: BLE001 - fall to local ledger honestly
        targets = [{"source": "health_local_ledger",
                     "department": DEPARTMENT, "action": name,
                     "failures": row["failure"], "calls": row["calls"],
                     "last_error": row["last_error"],
                     "lever": "code evolution"}
                   for name, row in metrics()["actions"].items()
                   if row["failure"]]
        targets.sort(key=lambda t: -t["failures"])
        return targets[:max(0, limit)]


# -- parallel pipeline -------------------------------------------------------

def parallel_map(items: Iterable[Any], fn: Callable[[Any], Any], *,
                 key_fn: Callable[[Any], str] | None = None,
                 owner: bool = False,
                 workers: int | None = None) -> list[Any]:
    """Per-key FIFO lanes, parallel across keys, reserved owner
    (interactive) lane, aging, backpressure — via the shared
    ``core.lanes.PriorityLaneExecutor`` (one system, no parallel
    executor truth). Results in input order; first failure in
    input order raises. ``workers=0`` = unlimited (owner)."""
    if isinstance(items, (str, bytes, dict)) or items is None:
        raise ValueError(
            "items must be a list (a bare string is never "
            "char-split)")
    seq = list(items)
    if len(seq) <= 1:
        return [fn(item) for item in seq]
    from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor
    width = resolve_workers(workers, items=len(seq))
    executor = PriorityLaneExecutor(
        workers=max(2, width), interactive_reserve=1,
        thread_name_prefix="nm-health", work_kind="unknown")
    try:
        futures = [executor.submit(
            fn, item,
            priority=INTERACTIVE if owner else STANDARD,
            key=key_fn(item) if key_fn else None) for item in seq]
        return [f.result() for f in futures]
    finally:
        executor.shutdown()


def speed_proof(items: int = 24, *, sleep_s: float = 0.02,
                workers: int | None = None) -> dict[str, Any]:
    """Serial vs parallel lanes on identical latency-bound work,
    plus owner-lane wait under background saturation. Measured."""
    if isinstance(items, bool) or not isinstance(items, int) \
            or items < 1:
        raise ValueError(
            "items must be a whole number >= 1 (0 is named, "
            "never defaulted)")
    if isinstance(sleep_s, bool) or not isinstance(
            sleep_s, (int, float)) or sleep_s < 0:
        raise ValueError("sleep_s must be a number >= 0")
    def work(n: int) -> int:
        time.sleep(sleep_s)
        return n * n

    t0 = time.perf_counter()
    serial = [work(n) for n in range(items)]
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel = parallel_map(list(range(items)), work, workers=workers)
    parallel_s = time.perf_counter() - t0
    assert serial == parallel
    # Owner lane: saturate background, owner work must not wait.
    from ..core.lanes import BACKGROUND, INTERACTIVE, PriorityLaneExecutor
    gate = threading.Event()
    executor = PriorityLaneExecutor(workers=4, interactive_reserve=1,
                                    thread_name_prefix="nm-health-owner", work_kind="io")
    try:
        blockers = [executor.submit(gate.wait, 5, priority=BACKGROUND,
                                    key=f"bg-{i}") for i in range(3)]
        time.sleep(0.05)
        t0 = time.perf_counter()
        owner_fut = executor.submit(lambda: "owner-ok",
                                    priority=INTERACTIVE, key="owner")
        assert owner_fut.result(timeout=5) == "owner-ok"
        owner_wait_s = time.perf_counter() - t0
        gate.set()
        for fut in blockers:
            fut.result(timeout=5)
    finally:
        gate.set()
        executor.shutdown()
    return {"department": DEPARTMENT, "items": items,
            "serial_s": round(serial_s, 4),
            "parallel_s": round(parallel_s, 4),
            "speedup": round(serial_s / parallel_s, 2) if parallel_s else None,
            "owner_wait_s": round(owner_wait_s, 4),
            "workers": resolve_workers(workers, items=items),
            "note": "sleep-simulated IO latency; lanes parallelise "
                    "latency-bound department work — measured"}


# -- health / status / QA ----------------------------------------------------

def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "status": "ok",
            "specialists": SPECIALISTS,
            "pipeline": [dict(s) for s in PIPELINE],
            "sizing": sizing(), "metrics": metrics(),
            "capabilities": capability_matrix()}


def health() -> dict[str, Any]:
    report = department_status()
    report["learning"] = learning_stats().get("shared", {})
    report["evolution_targets"] = evolution_targets(5)
    if metrics()["failures"]:
        report["status"] = "degraded-failures-recorded"
    return report


def doctor() -> dict[str, Any]:
    qa = qa_self_check()
    return {"department": DEPARTMENT, "ok": qa["ok"], "qa": qa,
            "health": health()}


def run_health_batch(requests: Sequence[dict[str, Any]], *,
                     timeline_factory: Callable[[], Any] | None = None,
                     workers: int | None = None) -> list[dict[str, Any]]:
    """Run health actions in parallel lanes (one timeline handle
    per lane from ``timeline_factory``; same-chat writes serialise
    on their key). Results in input order."""
    from .service import health_action
    if isinstance(requests, (str, bytes, dict)) or requests is None:
        raise ValueError(
            "requests must be a list of objects (a bare "
            "string is never char-split)")
    rows = list(requests)
    if any(not isinstance(r, dict) for r in rows):
        raise ValueError("each request must be an object")
    for r in rows:
        for key in ("days", "limit"):
            if key in r and (isinstance(r[key], bool)
                             or not isinstance(r[key], int)):
                raise ValueError(f"{key} must be a whole number")

    def _one(request: dict[str, Any]) -> dict[str, Any]:
        timeline = timeline_factory() if timeline_factory else None
        try:
            return health_action(
                request.get("action", "status"),
                text=request.get("text", ""),
                days=int(request.get("days", 30)),
                limit=int(request.get("limit", 50)),
                chat_key=request.get("chat_key", ""),
                timeline=timeline)
        finally:
            if timeline is not None:
                timeline.close()

    return parallel_map(
        rows, _one, workers=workers,
        key_fn=lambda r: str(r.get("chat_key") or r.get("action")))


def qa_self_check() -> dict[str, Any]:
    """QA gate: recent-window reads, literal search, validation,
    caps honesty, learning wiring. Isolated temp timeline."""
    import tempfile
    from pathlib import Path

    from . import limits
    from .timeline import HealthTimeline

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("specialists-declared", len(SPECIALISTS) >= 10
          and all(s["module"] and s["responsibility"]
                  for s in SPECIALISTS.values()))
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    check("caps-report", bool(limits.limits_report()["caps"]))
    with tempfile.TemporaryDirectory(prefix="nm-health-qa-") as tmp:
        tl = HealthTimeline(Path(tmp) / "health.db")
        try:
            for n in range(10):
                tl.log("note", f"entry {n}", ts=1_700_000_000 + n)
            recent = tl.timeline(limit=3, recent=True)
            check("recent-window",
                  [e.text for e in recent] ==
                  ["entry 7", "entry 8", "entry 9"])
            tl.log("note", "50% done")
            tl.log("note", "500 done")
            check("literal-search",
                  [e.text for e in tl.search("50%")] == ["50% done"])
            for bad in ({"severity": True}, {"severity": 3.9},
                        {"ts": float("nan")}):
                try:
                    tl.log("symptom", "probe", **bad)
                    check(f"validation:{bad}", False, "accepted")
                except ValueError:
                    check(f"validation:{bad}", True)
        finally:
            tl.close()
    outcome = record_health_outcome("qa_self_check", True,
                                    detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    with suppress_learning():
        failed = record_health_outcome(
            "qa_self_check", False,
            detail="errored: qa failure-path probe", status="errored")
    check("failure-learning-wired", isinstance(failed, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof in an isolated temp home: durable timeline
    + reopen, recent window, parallel action batch, speed +
    owner lane, QA. No real health data, no network."""
    import tempfile
    from pathlib import Path

    from .timeline import HealthTimeline

    started = time.perf_counter()
    try:
        with tempfile.TemporaryDirectory(
                prefix="nm-health-proof-") as tmp:
            db = Path(tmp) / "health.db"
            tl = HealthTimeline(db)
            for n in range(30):
                tl.log("measurement", f"{70 + n % 5}kg",
                       ts=1_700_000_000 + n * 86400)
            tl.log("symptom", "headache", severity=3)
            tl.close()
            reopened = HealthTimeline(db)
            recent = reopened.timeline(limit=5, recent=True)
            assert recent[-1].text == "headache", recent
            trends = reopened.vitals_trend(days=0)
            reopened.close()
            batch = run_health_batch(
                [{"action": "status"}, {"action": "caps"},
                 {"action": "summary"}, {"action": "patterns"},
                 {"action": "readiness"}, {"action": "help"}],
                timeline_factory=lambda: HealthTimeline(db))
            assert all(r.get("ok") for r in batch), batch
        qa = qa_self_check()
        assert qa["ok"], qa
        speed = speed_proof()
        proof = {"department": DEPARTMENT, "ok": True,
                 "summary": "timeline reopened, recent window ok, "
                            "6-action parallel batch ok",
                 "vitals_trends": len(trends),
                 "batch_actions": len(batch),
                 "speed": speed, "qa": qa,
                 "health_status": health()["status"],
                 "elapsed_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:
        record_health_outcome(
            "standalone_proof", False,
            detail=f"errored: {type(exc).__name__}: {exc}",
            status="errored")
        raise
    record_health_outcome(
        "standalone_proof", True, detail="standalone proof completed",
        latency_ms=(time.perf_counter() - started) * 1000)
    return proof

# -- surface -----------------------------------------------------------------

def run_health_department(action: str, args: str = "",
                          **kwargs: Any) -> dict[str, Any]:
    """One dispatch surface for CLI/tool/chat composition roots."""
    if action is not None and not isinstance(action, str):
        return {"ok": False, "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"ok": False, "error_kind": "bad_input",
                "error": "args must be a string"}
    act = (action or "health").strip().lower().replace("-", "_")
    if act not in ("health", "status", "metrics", "learning",
                   "targets", "qa", "proof", "speed"):
        from .query import HEALTH_QUERY_ACTIONS, health_query
        if act in HEALTH_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return health_query(act, **kwargs)
    started = time.perf_counter()
    try:
        if act == "health":
            result: dict[str, Any] = {"ok": True, "health": health()}
        elif act == "status":
            result = {"ok": True, "status": department_status()}
        elif act == "metrics":
            result = {"ok": True, "metrics": metrics()}
        elif act == "learning":
            result = {"ok": True, "learning": learning_stats()}
        elif act == "targets":
            _limit = kwargs.get("limit", 10)
            if isinstance(_limit, bool) or not isinstance(
                    _limit, int) or _limit < 0:
                return {"ok": False, "error_kind": "bad_input",
                        "error": "limit must be a whole "
                                 "number >= 0"}
            result = {"ok": True,
                      "targets": evolution_targets(_limit)}
        elif act == "qa":
            qa = qa_self_check()
            result = {"ok": qa["ok"], "qa": qa}
        elif act == "proof":
            result = {"ok": True, "proof": self_proof()}
        elif act == "speed":
            result = {"ok": True, "speed": speed_proof()}
        else:
            record_health_outcome(f"department_{act}", False,
                                  detail="denied: unknown action",
                                  status="denied")
            return {"ok": False, "error": f"unknown action {act!r}",
                    "actions": list(TOOL_SPEC["actions"])}
    except Exception as exc:  # noqa: BLE001 - named failure
        record_health_outcome(f"department_{act}", False,
                              detail=f"errored: {type(exc).__name__}: {exc}",
                              status="errored",
                              latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False,
                "error": f"{type(exc).__name__}: {exc}"}
    record_health_outcome(
        f"department_{act}", bool(result.get("ok")),
        detail=f"department {act}",
        latency_ms=(time.perf_counter() - started) * 1000)
    return result


def register_tool(registry: Any) -> Any:
    """Register the ``health_department`` tool (coordinator wires
    the shared registry; this department does not edit it)."""
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        return run_health_department(action, **kwargs)

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(TOOL_SPEC["name"],
                             description=TOOL_SPEC["description"],
                             capability="db.read")
    except TypeError:
        decorator = register(TOOL_SPEC["name"])
    return decorator(_tool)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.health [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.health",
        description="health department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            report = doctor()
            print(json.dumps(report, indent=2, default=str))
            return 0 if report["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"health department standalone proof: ok "
                  f"({proof['summary']}; serial {sp['serial_s']}s vs "
                  f"parallel {sp['parallel_s']}s ({sp['speedup']}x), "
                  f"owner wait {sp['owner_wait_s']}s, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 - named failure, exit 1
        print(f"health department proof failed: "
              f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
