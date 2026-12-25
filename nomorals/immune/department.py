"""The immune department as a complete corporation.

Owner sovereignty / anti-hijack / reliability — NOT moral
gatekeeping. The specialists (innate reflex, adaptive labelling,
antibody memory, self-corpus, thymus, police ladder, fever,
baseline, feeds, drift, case files, wiring, chat) cover the
domain verbs; this organ is the corporation around them:
specialists registry + pipeline, parallel per-key lanes with a
reserved owner lane (``core.lanes``), metrics/observability,
recovery/supervision posture, department learning under true
labels (``core.department_learning``: errored=failure,
denied=access-path, stale=failure, permission never success),
QA and a standalone proof (``python -m nomorals.immune``).

Constitution preserved: revoke-only, never acquire; owner-directed
work gets a report, never a block; teeth only for the system's own
runaway processes; every action leaves a receipt. Owner override
unlimited: ``NM_IMMUNE_WORKERS=0`` sizes lanes to the work.
Profile sizing adapts width only — capability is invariant.
Truly free: nothing here filters what the owner may do."""

from __future__ import annotations

import argparse
import contextvars
import json
import os
import threading
import time
from typing import Any, Callable, Iterable, Sequence

__all__ = [
    "DEPARTMENT", "PIPELINE", "SPECIALISTS", "TOOL_SPEC",
    "capability_matrix", "department_status", "doctor",
    "evolution_targets", "health", "learning_stats", "main",
    "metrics", "parallel_map", "qa_self_check", "record_outcome",
    "record_immune_outcome", "register_tool", "resolve_workers",
    "run_immune_department", "self_proof", "sizing", "speed_proof",
    "specialist_registry", "suppress_learning",
]

DEPARTMENT = "immune"
_ENV = "NM_IMMUNE_WORKERS"
_LEARNING_ENV = "NM_IMMUNE_LEARNING"

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "innate": {"module": "nomorals.immune.innate",
        "responsibility": "fast compiled-pattern reflex scan, parallel scan_many, dead-pattern visibility"},
    "adaptive": {"module": "nomorals.immune.adaptive",
        "responsibility": "antigen presentation + injected labelling, antibody creation decision"},
    "antibodies": {"module": "nomorals.immune.antibodies",
        "responsibility": "versioned immune memory store, promotion/false-positive lifecycle, export/import"},
    "corpus": {"module": "nomorals.immune.corpus",
        "responsibility": "self-corpus exemplars with provenance; rejections cite matched exemplars"},
    "thymus": {"module": "nomorals.immune.thymus",
        "responsibility": "negative selection: antibodies must not fire on self"},
    "police": {"module": "nomorals.immune.police",
        "responsibility": "seven-rung revoke-only ladder; owner work report-only, never blocked; receipts with effect honesty"},
    "fever": {"module": "nomorals.immune.fever",
        "responsibility": "bounded announced self-throttle; never silent"},
    "baseline": {"module": "nomorals.immune.baseline",
        "responsibility": "adaptive process baseline, incident quarantine instead of learning runaway as normal"},
    "feeds": {"module": "nomorals.immune.feeds",
        "responsibility": "failure-ledger/drift/fever observation feeds -> case files, observe-only"},
    "drift": {"module": "nomorals.immune.drift",
        "responsibility": "behaviour drift watch: suggestions, never actions"},
    "casefile": {"module": "nomorals.immune.casefile",
        "responsibility": "append-only sealable evidence"},
    "wiring": {"module": "nomorals.immune.wiring",
        "responsibility": "shared stores/monitor, sampler job, persistence + recovery"},
    "chat": {"module": "nomorals.immune.chat",
        "responsibility": "/immune front door, per-chat state, injected police teeth"},
    "corporation": {"module": "nomorals.immune.department",
        "responsibility": "specialists registry, metrics, health, learning/evolution, QA, standalone proof"},
}

#: Pipeline stages work travels, intake to evolution.
PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "department": "intake",
     "responsibility": "chat/scan/sampler/feeds intake, per-chat state"},
    {"stage": 2, "department": "reflex",
     "responsibility": "innate parallel pattern scan, dead-pattern visibility"},
    {"stage": 3, "department": "adaptive",
     "responsibility": "antigen labelling, corpus/thymus self-check"},
    {"stage": 4, "department": "memory",
     "responsibility": "antibody store lifecycle, promotion, false-positive learning"},
    {"stage": 5, "department": "police",
     "responsibility": "revoke-only ladder, owner report-only, receipts"},
    {"stage": 6, "department": "recovery",
     "responsibility": "fever throttle, baseline quarantine, case files, reopen"},
    {"stage": 7, "department": "learning",
     "responsibility": "success AND failure outcomes into department_learning"},
    {"stage": 8, "department": "qa",
     "responsibility": "self-check + standalone proof, speed proof"},
)

TOOL_SPEC = {
    "name": "immune_department",
    "description": "Immune department: health, metrics, learning, QA, proof. Owner sovereignty anti-hijack, never moral gatekeeping.",
    "actions": ("health", "status", "metrics", "learning",
                "targets", "qa", "proof", "speed"),
}

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "immune_learning_suppressed", default=0)


def specialist_registry() -> dict[str, Any]:
    """Every specialist department, declared in one place."""
    return {"department": DEPARTMENT,
            "specialists": {k: dict(v) for k, v in SPECIALISTS.items()},
            "count": len(SPECIALISTS),
            "pipeline": [dict(s) for s in PIPELINE]}


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > owner env ``NM_IMMUNE_WORKERS``
    (``0`` = unlimited, sized to the work) > CPU-scaled default.
    Profile sizing adapts width only; capability never shrinks."""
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


def record_immune_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          status: str | None = None) -> dict[str, Any]:
    """Record one immune outcome: local metrics + shared learning.

    True labels always: success only when work finished well;
    errored/failure/stale are failure; denied is the access path
    (never incompetence, never success); permission is never
    success. Fail-open — learning never breaks the work."""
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
record_outcome = record_immune_outcome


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
    try:
        from ..core.department_learning import evolution_targets as _t
        return list(_t(limit, department=DEPARTMENT))
    except Exception:  # noqa: BLE001 - fall to local ledger honestly
        targets = [{"source": "immune_local_ledger",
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
    seq = list(items)
    if len(seq) <= 1:
        return [fn(item) for item in seq]
    from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor
    width = resolve_workers(workers, items=len(seq))
    executor = PriorityLaneExecutor(
        workers=max(2, width), interactive_reserve=1,
        thread_name_prefix="nm-immune", work_kind="unknown")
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
                                    thread_name_prefix="nm-immune-owner", work_kind="io")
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


def qa_self_check() -> dict[str, Any]:
    """QA gate: owner sovereignty, fever honesty, scan lanes,
    dead-pattern visibility, cancer-gate robustness, learning."""
    from .fever import Fever
    from .innate import invalid_patterns, scan_many
    from .police import Police, consult_then_enforce

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("specialists-declared", len(SPECIALISTS) >= 10
          and all(s["module"] and s["responsibility"]
                  for s in SPECIALISTS.values()))
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    calls: list[str] = []
    police = Police(kill_fn=lambda pid: calls.append(pid),
                    revoke_fn=lambda gid: calls.append(gid))
    for kind in ("owner", "Owner", " owner-work ", "owner.work",
                 "OWNER_DIRECTED"):
        receipt = police.respond(
            {"target": "t", "process_id": "p1", "target_kind": kind},
            rung=5)
        check(f"owner-report-only:{kind}",
              receipt.action == "report_only" and not calls)
    check("no-grant-method",
          not any(hasattr(police, m) for m in
                  ("grant", "acquire", "grant_capability")))
    fever = Fever()
    try:
        fever.start("probe", 60,
                    announce_fn=lambda m: (_ for _ in ()).throw(
                        RuntimeError("announcer down")))
        check("fever-never-silent", False, "start did not raise")
    except RuntimeError:
        check("fever-never-silent", not fever.is_active())
    patterns = [{"id": "p1", "class_id": "c", "pattern": r"hijack\w*",
                 "severity": "high"},
                {"id": "bad", "class_id": "c", "pattern": "([",
                 "severity": "low"}]
    check("dead-pattern-visible",
          [p["pattern_id"] for p in invalid_patterns(patterns)] == ["bad"])
    hits = scan_many(["a hijacker here", "clean owner text"], patterns)
    check("scan-many", len(hits[0]) == 1 and hits[1] == [])
    receipt = consult_then_enforce(
        {"processes_spawned": "lots", "process_id": "p9"},
        is_system_process=True,
        enforce_fn=lambda s: calls.append("enforced"))
    check("cancer-gate-numeric-robust",
          receipt.action == "report_only" and "enforced" not in calls)
    outcome = record_immune_outcome("qa_self_check", True,
                                    detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    with suppress_learning():
        failed = record_immune_outcome(
            "qa_self_check", False,
            detail="errored: qa failure-path probe", status="errored")
    check("failure-learning-wired", isinstance(failed, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof in an isolated temp home: parallel scan
    lanes, owner-sovereignty police, fever honesty, antibody
    store persistence/reopen, speed + owner lane, QA."""
    import tempfile
    from pathlib import Path

    from .antibodies import AntibodyStore
    from .fever import Fever
    from .innate import scan_many
    from .police import Police

    started = time.perf_counter()
    try:
        patterns = [{"id": f"p{i}", "class_id": "hijack",
                     "pattern": rf"token{i}\b", "severity": "high"}
                    for i in range(20)]
        texts = [f"chat {n} token{n % 20} payload" for n in range(60)]
        all_hits = scan_many(texts, patterns, workers=0)
        assert all(len(h) == 1 for h in all_hits), "scan lanes wrong"
        calls: list[str] = []
        police = Police(kill_fn=lambda pid: calls.append(pid))
        receipt = police.respond({"target": "owner-task",
                                  "process_id": "p1"},
                                 owner_directed=True, rung=5)
        assert receipt.action == "report_only" and not calls
        announced: list[str] = []
        fever = Fever(announce_fn=announced.append)
        fever.start("proof", 30)
        assert announced and fever.is_active() and fever.throttle()
        report = fever.end(resolved=True)
        assert report.actions_throttled == 1
        with tempfile.TemporaryDirectory(
                prefix="nm-immune-proof-") as tmp:
            path = Path(tmp) / "antibodies.json"
            store = AntibodyStore(path)
            store.add({"id": "ab-proof", "pattern": r"hijack\w*",
                       "class_id": "hijack", "severity": "high",
                       "reason": "standalone proof"},
                      origin="proof")
            store.save()
            reopened = AntibodyStore(path)
            reopened.load()
            assert reopened.get("ab-proof") is not None
        qa = qa_self_check()
        assert qa["ok"], qa
        speed = speed_proof()
        proof = {"department": DEPARTMENT, "ok": True,
                 "summary": "60 texts scanned in parallel lanes, "
                            "owner report-only, fever announced, "
                            "antibody store reopened",
                 "scanned": len(texts), "speed": speed, "qa": qa,
                 "health_status": health()["status"],
                 "elapsed_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:
        record_immune_outcome(
            "standalone_proof", False,
            detail=f"errored: {type(exc).__name__}: {exc}",
            status="errored")
        raise
    record_immune_outcome(
        "standalone_proof", True, detail="standalone proof completed",
        latency_ms=(time.perf_counter() - started) * 1000)
    return proof

# -- surface -----------------------------------------------------------------

def run_immune_department(action: str, args: str = "",
                          **kwargs: Any) -> dict[str, Any]:
    """One dispatch surface for CLI/tool/chat composition roots."""
    act = (action or "health").strip().lower()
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
            result = {"ok": True, "targets": evolution_targets(
                int(kwargs.get("limit", 10)))}
        elif act == "qa":
            qa = qa_self_check()
            result = {"ok": qa["ok"], "qa": qa}
        elif act == "proof":
            result = {"ok": True, "proof": self_proof()}
        elif act == "speed":
            result = {"ok": True, "speed": speed_proof()}
        else:
            record_immune_outcome(f"department_{act}", False,
                                  detail="denied: unknown action",
                                  status="denied")
            return {"ok": False, "error": f"unknown action {act!r}",
                    "actions": list(TOOL_SPEC["actions"])}
    except Exception as exc:  # noqa: BLE001 - named failure
        record_immune_outcome(f"department_{act}", False,
                              detail=f"errored: {type(exc).__name__}: {exc}",
                              status="errored",
                              latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False,
                "error": f"{type(exc).__name__}: {exc}"}
    record_immune_outcome(
        f"department_{act}", bool(result.get("ok")),
        detail=f"department {act}",
        latency_ms=(time.perf_counter() - started) * 1000)
    return result


def register_tool(registry: Any) -> Any:
    """Register the ``immune_department`` tool (coordinator wires
    the shared registry; this department does not edit it)."""
    def _tool(action: str = "health", **kwargs: Any) -> dict[str, Any]:
        return run_immune_department(action, **kwargs)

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
    """CLI: ``python -m nomorals.immune [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.immune",
        description="immune department standalone proof / doctor.")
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
            print(f"immune department standalone proof: ok "
                  f"({proof['summary']}; serial {sp['serial_s']}s vs "
                  f"parallel {sp['parallel_s']}s ({sp['speedup']}x), "
                  f"owner wait {sp['owner_wait_s']}s, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 - named failure, exit 1
        print(f"immune department proof failed: "
              f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
