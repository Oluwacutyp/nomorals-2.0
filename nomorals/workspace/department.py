"""The workspace department: the execution spine, one corporation.

Specialists: the VCPU farm (``workspace.py`` + ``vcpu.py``), spawned
boxes / process pools / conversation lanes (``spawn.py``), the remote
farm (``remote_vcpu.py``), rooms (``rooms.py``), the drop-in inbox
(``inbox.py``) and the profile shim (``profile.py``).

This module is the department around them: a specialist registry
covering every module, true-label learning through
``nomorals.core.department_learning`` (wired into dispatch failures,
inbox processing and this organ's own QA/speed proofs — success,
failure and denied access-paths recorded as what they are),
health/QA/speed surfaces, and a standalone proof
(``python -m nomorals.workspace.department health|qa|speed|demo|learning``)
that runs hermetic — no network, no credentials, writes only inside
a temp dir.

Spine invariants this department owns:

* **No slow queues, no starving groups/commands.** Per-(chat,sender)
  lanes, priority + aging on every queue (VCPU, process pool, inbox
  sweep), per-room fairness, parallel sweeps/ticks/downloads of work.
* **Owner reserve.** Owner-interactive work (priority >= 10) is
  admitted past background backpressure and never waits behind a
  saturated backlog; aged background work is capped below the owner
  band so fairness never inverts into owner starvation.
* **Exactly-once where it matters.** A turn/task that ran and failed
  is never silently re-executed; only provably-not-run admission
  failures retry. Cancelled queued work never runs.
* **Profile capability invariants.** Profiles size scheduling width
  only; capability is identical on a phone and a workstation, and an
  explicit owner request lifts any envelope.
* **Truly free.** Nothing here filters what the owner may run; caps
  are owner knobs, 0 = unlimited where a cap exists.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "capability_matrix",
    "record_workspace_outcome", "learning_stats",
    "department_status", "health", "qa_self_check", "speed_proof",
    "demo", "main", "metrics", "doctor", "workspace_sizing",
    "run_workspace_department",
]

DEPARTMENT = "workspace"
SCHEMA = "workspace-department/1"
MODULES = ("__init__", "department", "inbox", "profile", "remote_vcpu",
           "rooms", "spawn", "tools", "vcpu", "workspace",
           "query", "__main__")
CAPABILITIES = (
    "vcpu_farm", "autoscaling", "priority_aging", "owner_reserve",
    "work_stealing", "conversation_lanes", "bounded_overtake",
    "process_pools", "box_farm", "remote_farm", "rooms",
    "inbox_intake", "parallel_sweep", "crash_recovery",
    "profile_sizing", "learning", "health_qa", "speed_proof",
    "metrics", "parity_query",
)

SPECIALISTS = (
    {"name": "vcpu-farm", "unit": "workspace",
     "capabilities": ("vcpu_farm", "autoscaling", "profile_sizing",
                      "metrics"),
     "entrypoint": "nomorals.workspace.workspace.Workspace",
     "description": "Affinity dispatch with failover + grow-on-"
                    "saturation, parallel retire, owner override."},
    {"name": "vcpu-core", "unit": "vcpu",
     "capabilities": ("priority_aging", "owner_reserve",
                      "work_stealing", "crash_recovery"),
     "entrypoint": "nomorals.workspace.vcpu.VirtualCPU",
     "description": "One core: aging priority queue, owner reserve, "
                    "cancel-before-run, rebirth, steal guards."},
    {"name": "spawn-lanes", "unit": "spawn",
     "capabilities": ("conversation_lanes", "bounded_overtake",
                      "process_pools", "box_farm", "crash_recovery"),
     "entrypoint": "nomorals.workspace.spawn.ConversationRouter",
     "description": "Per-(chat,sender) lanes, bounded overtake, "
                    "priority process pools, boxes, watchdog."},
    {"name": "remote-farm", "unit": "remote_vcpu",
     "capabilities": ("remote_farm", "metrics"),
     "entrypoint": "nomorals.workspace.remote_vcpu.RemoteFarm",
     "description": "Cross-machine routing, reserve-at-pick load "
                    "accounting, bounded runner pools, honest fallback."},
    {"name": "rooms", "unit": "rooms",
     "capabilities": ("rooms", "crash_recovery"),
     "entrypoint": "nomorals.workspace.rooms.RoomManager",
     "description": "Durable rooms, parallel tick, dirty reconcile."},
    {"name": "inbox", "unit": "inbox",
     "capabilities": ("inbox_intake", "parallel_sweep",
                      "crash_recovery", "learning"),
     "entrypoint": "nomorals.workspace.inbox.Inbox",
     "description": "Drop-in intake, fair parallel sweep, directive "
                    "dependencies, true-label outcomes."},
    {"name": "profile", "unit": "profile",
     "capabilities": ("profile_sizing",),
     "entrypoint": "nomorals.workspace.profile",
     "description": "Environment profile re-export (scheduling "
                    "width only, never capability)."},
    {"name": "parity-query", "unit": "query",
     "capabilities": ("parity_query",),
     "entrypoint": "nomorals.workspace.query.workspace_query",
     "description": "One validated parity surface: catalog counts create nothing, caller values tenant+owner scoped, corrupt/symlinked store refused never emptied."},
    {"name": "department", "unit": "department",
     "capabilities": ("learning", "health_qa", "speed_proof"),
     "entrypoint": "nomorals.workspace.department.health",
     "description": "Learning ledger, health/QA/speed proof."},
    {"name": "tools", "unit": "tools",
     "capabilities": ("health_qa", "metrics"),
     "entrypoint": "nomorals.workspace.tools.workspace_department_tool",
     "description": "Brain-tool surface (coordinator registers)."},
    {"name": "package", "unit": "__init__",
     "capabilities": ("vcpu_farm",),
     "entrypoint": "nomorals.workspace",
     "description": "Package exports."},
)

TOOL_SPEC = {
    "name": "workspace_department",
    "description": "Workspace spine department: status, health, QA, "
                   "speed, demo, learning, capabilities.",
    "actions": ["status", "health", "qa", "speed", "demo",
                "learning", "capabilities"],
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    return [dict(s) for s in SPECIALISTS]


def capability_matrix() -> dict[str, Any]:
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES if c not in covered],
            "specialists": specialist_registry()}


def record_workspace_outcome(action: str, success: bool, *,
                             detail: str = "",
                             latency_ms: float | None = None,
                             status: str | None = None
                             ) -> dict[str, Any]:
    """True-label department learning, fail-open, never blocking."""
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
    try:
        from ..core.department_learning import record_outcome
        return record_outcome(DEPARTMENT, action, success,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception:  # noqa: BLE001 - learning is fail-open
        return {"recorded": False, "department": DEPARTMENT,
                "action": action}


def learning_stats() -> dict[str, Any]:
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)
        return {"stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == DEPARTMENT]}
    except Exception as exc:  # noqa: BLE001
        return {"stats": {}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


def qa_self_check() -> dict[str, Any]:
    """Hermetic spine proof: aging, cancel-before-run, owner reserve
    under saturation, router exactly-once + bounded overtake, inbox
    parallel sweep, remote farm, registry coverage."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    from .vcpu import VirtualCPU
    # cancel-before-run + queue_wait accounting
    core = VirtualCPU(0, max_queue=8)
    gate = threading.Event()
    ran: list[int] = []
    blocker = core.submit(lambda: gate.wait(5))
    time.sleep(0.05)
    victim = core.submit(lambda: ran.append(1))
    cancelled = victim.cancel()
    gate.set()
    blocker.result(timeout=5)
    time.sleep(0.1)
    check("cancelled queued task never runs",
          cancelled and not ran and core.stats["tasks_aborted"] >= 1,
          f"ran={ran} aborted={core.stats['tasks_aborted']}")
    check("queue wait is accounted",
          core.stats["queue_wait_seconds"] >= 0)
    # submit_many atomicity
    before = core.queue_depth()
    try:
        core.submit_many([(lambda: 1,), {"fn": "not-callable"}])  # type: ignore
        atomic = False
    except ValueError:
        atomic = core.queue_depth() == before
    check("submit_many validates before queueing any", atomic)
    core.stop()

    # owner reserve: saturated core admits owner work immediately
    core = VirtualCPU(1, max_queue=4)
    gate = threading.Event()
    first = core.submit(lambda: gate.wait(5))
    time.sleep(0.05)
    for _ in range(3):
        core.submit(lambda: None)
    t0 = time.perf_counter()
    owner_fut = core.submit(lambda: "owner", priority=10,
                            admission_timeout=0.5)
    admit_s = time.perf_counter() - t0
    check("owner admitted past saturation without waiting",
          admit_s < 0.4, f"admit={admit_s:.3f}s")
    gate.set()
    check("owner work completes", owner_fut.result(timeout=5) == "owner")
    first.result(timeout=5)
    core.stop()

    # router: executed failure is never re-executed; lanes parallel
    from .spawn import ConversationRouter
    router = ConversationRouter()
    calls: list[int] = []
    def boom() -> None:
        calls.append(1)
        raise RuntimeError("deterministic failure")
    fut = router.submit_turn("chat-a", boom, sender="u1")
    try:
        fut.result(timeout=5)
        raised = False
    except RuntimeError:
        raised = True
    check("executed turn failure runs exactly once",
          raised and len(calls) == 1, f"calls={len(calls)}")
    t0 = time.perf_counter()
    futs = [router.submit_turn(f"chat-{i}",
                               lambda i=i: time.sleep(0.2) or i,
                               sender="u")
            for i in range(10)]
    results = sorted(f.result(timeout=10) for f in futs)
    elapsed = time.perf_counter() - t0
    check("10 lanes run in parallel, no starving",
          results == list(range(10)) and elapsed < 1.0,
          f"elapsed={elapsed:.2f}s")
    router.shutdown()
    try:
        router.submit_turn("late", lambda: 1)
        refused = False
    except RuntimeError:
        refused = True
    check("shutdown router refuses new turns honestly", refused)

    # inbox parallel sweep in a temp home
    with tempfile.TemporaryDirectory() as tmp:
        from .inbox import Inbox
        inbox = Inbox(Path(tmp))
        for i in range(6):
            note = Path(tmp) / f"note{i}.txt"
            note.write_text(f"hello {i}", encoding="utf-8")
            inbox.intake(note)
        report = inbox.sweep(workers=3)
        check("inbox parallel sweep processes backlog",
              report.get("swept") and report.get("pending_found") == 6
              and sum(report.get("counts", {}).values()) == 6,
              str(report.get("counts")))

    # remote farm reserve + honest route
    from .remote_vcpu import RemoteFarm, RemoteWorker
    farm = RemoteFarm()
    farm.register(RemoteWorker(name="w1", max_concurrent=2))
    res = farm.submit(lambda x: x + 1, 41).result(timeout=5)
    check("remote farm routes and accounts",
          res.result == 42 and res.route == "remote"
          and farm.stats["remote_ok"] == 1, str(res.to_dict()))
    farm.shutdown()

    matrix = capability_matrix()
    check("every capability owned", not matrix["uncovered"],
          str(matrix["uncovered"]))
    check("every module covered",
          {s["unit"] for s in SPECIALISTS} >= set(MODULES)
          - {"__main__"}, "")
    ok_all = all(c["ok"] for c in checks)
    record_workspace_outcome(
        "department_qa", ok_all,
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok_all else "errored")
    return {"ok": ok_all, "department": DEPARTMENT, "checks": checks,
            "capability_matrix": matrix}


def speed_proof() -> dict[str, Any]:
    """Saturation proof: background backlog on every core, owner work
    still admitted + completed promptly; lane throughput measured."""
    from .workspace import Workspace
    ws = Workspace(vcpus=4, min_vcpus=1, max_vcpus=8, autoscale=False)
    try:
        gate = threading.Event()
        background = [ws.submit(lambda: gate.wait(5))[1]
                      for _ in range(4)]
        time.sleep(0.1)
        for _ in range(40):
            ws.submit(lambda: time.sleep(0.05), priority=0)
        t0 = time.perf_counter()
        _name, owner_fut = ws.submit(lambda: "owner-ok", priority=10)
        admit_s = time.perf_counter() - t0
        gate.set()
        owner_result = owner_fut.result(timeout=10)
        owner_total_s = time.perf_counter() - t0
        for f in background:
            f.result(timeout=10)
        ok = owner_result == "owner-ok" and admit_s < 0.5
        record_workspace_outcome(
            "speed_proof", ok, latency_ms=owner_total_s * 1000,
            status=None if ok else "errored",
            detail=f"owner_admit_s={admit_s:.3f}")
        return {"ok": ok, "owner_admit_s": round(admit_s, 3),
                "owner_total_s": round(owner_total_s, 3),
                "background_queued": 40, "vcpus": 4,
                "status": ws.summary_line()}
    finally:
        ws.shutdown()


def demo() -> dict[str, Any]:
    from .workspace import Workspace
    ws = Workspace(vcpus=2, min_vcpus=1, max_vcpus=4, autoscale=False)
    try:
        futs = ws.map(lambda x: x * x, range(8))
        return {"squares": [f.result(timeout=5) for f in futs],
                "summary": ws.summary_line()}
    finally:
        ws.shutdown()


def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "learning": learning_stats()}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]]}


def metrics() -> dict[str, Any]:
    stats = learning_stats()
    return {"department": DEPARTMENT, "learning": stats.get("stats", {}),
            "evolution_targets": len(stats.get("evolution_targets", []))}


def workspace_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins win and
    are unlimited: ``NM_WORKSPACE_WORKERS`` accepts any width."""
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    import os
    raw = (os.environ.get("NM_WORKSPACE_WORKERS") or "").strip()
    workers = None
    if raw:
        try:
            workers = int(raw)
        except ValueError:
            workers = None
    if workers is None or workers < 1:
        workers = max(1, (os.cpu_count() or 2))
    return {"workers": workers, "owner_reserve": 1,
            "capability_invariant": True}


def doctor() -> dict[str, Any]:
    matrix = capability_matrix()
    ok = not matrix["uncovered"]
    return {"ok": ok, "department": DEPARTMENT,
            "uncovered_capabilities": matrix["uncovered"],
            "specialists": len(SPECIALISTS),
            "modules": len(MODULES)}


def run_workspace_department(action: str, args: str = "",
                             **kwargs: Any) -> dict[str, Any]:
    """Dispatch one department action (tool/CLI surface)."""
    if action is not None and not isinstance(action, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "action must be a string"}
    if args is not None and not isinstance(args, str):
        return {"department": DEPARTMENT, "ok": False,
                "error_kind": "bad_input",
                "error": "args must be a string"}
    _act = (action or "health").strip().lower().replace("-", "_")
    legacy = {"health": health, "qa": qa_self_check,
              "speed": speed_proof, "speed_proof": speed_proof,
              "demo": demo, "learning": learning_stats,
              "status": department_status,
              "capabilities": capability_matrix,
              "metrics": metrics, "doctor": doctor}
    if _act not in legacy or kwargs:
        from .query import WORKSPACE_QUERY_ACTIONS, workspace_query
        if _act in WORKSPACE_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return workspace_query(_act, **kwargs)
    if _act in legacy:
        return {"ok": True, **legacy[_act]()}
    return {"department": DEPARTMENT, "ok": False,
            "error_kind": "bad_input",
            "error": "unknown workspace action"}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "demo": demo,
             "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix}
    if verb not in verbs:
        print("usage: python -m nomorals.workspace.department "
              "[health|qa|speed|demo|learning|status|capabilities]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
