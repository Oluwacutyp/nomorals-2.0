"""Craft department: a complete corporation, one system.

Specialists (every module in ``nomorals.craft``, including
subpackages) are registered below with the capability each owns.
This module is the department around them: specialist registry,
capability matrix, honest backend/state report, true-label learning
through ``nomorals.core.department_learning`` (success, failure,
denied access-paths and stale work recorded as what they are —
wired into the department's real surfaces, see README), health /
QA / speed / parallel-lane proofs, and a standalone CLI
(``python -m nomorals.craft.department
health|qa|speed|parallel|demo|learning|status|capabilities``)
that is hermetic: no network, no credentials, no downloads, no
real traffic.  Truly free: nothing here filters what the owner may
do; caps are owner-configurable and default unlimited, sizing
adapts to the machine while capability never designs down, and
the owner-interactive lane never waits behind background work.
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "capability_matrix",
    "record_craft_outcome", "learning_stats", "backend_status",
    "department_status", "health", "qa_self_check", "speed_proof",
    "parallel_proof", "demo", "run_craft_department", "main",
]

DEPARTMENT = "craft"
SCHEMA = "craft-department/1"
MODULES = ('__init__', 'composer', 'coverage', 'graph', 'levels', 'pilots', 'receipts', 'run', 'seed', 'temporary', 'query', 'department')
CAPABILITIES = ('graph', 'receipts', 'levels', 'seed', 'pilots', 'composer', 'temporary', 'coverage', 'run', 'parity_query', 'learning', 'health_qa', 'speed_proof', 'parallel_lanes', 'backend_honesty')


def _spec(name: str, unit: str, caps: tuple[str, ...],
          entrypoint: str, description: str) -> dict[str, Any]:
    return {"name": name, "unit": unit, "capabilities": caps,
            "entrypoint": entrypoint, "description": description}


SPECIALISTS = (
    _spec('composer', 'composer', ('composer',),
          'nomorals.craft.composer', 'The team composer (L5) — docs 22+23, Stage C P8.'),
    _spec('coverage', 'coverage', ('coverage',),
          'nomorals.craft.coverage', 'Intake & coverage (L5) — docs 22+23, Stage C P10.'),
    _spec('graph', 'graph', ('graph',),
          'nomorals.craft.graph', 'CraftGraph — a read-computed projection (L5), docs 22+23 P1.'),
    _spec('levels', 'levels', ('levels',),
          'nomorals.craft.levels', 'Capability levels L0–L5 as labels over the ONE proof ladder'),
    _spec('pilots', 'pilots', ('pilots',),
          'nomorals.craft.pilots', 'Stage B pilots (L5) — docs 22+23 P5/P6/P7.'),
    _spec('receipts', 'receipts', ('receipts',),
          'nomorals.craft.receipts', 'The universal receipt schema (L5) — docs 22+23, Stage A P4.'),
    _spec('run', 'run', ('run',),
          'nomorals.craft.run', 'craft run — the execution path the intake preview deliberately lacks.'),
    _spec('seed', 'seed', ('seed',),
          'nomorals.craft.seed', 'Taxonomy seed data for the CraftGraph (L5) — docs 22+23, P1.'),
    _spec('temporary', 'temporary', ('temporary',),
          'nomorals.craft.temporary', 'Temporary competence machinery (L5) — docs 22+23, Stage C P9.'),
    _spec('parity_query', 'query', ('parity_query',),
          'nomorals.craft.query',
          'One validated parity surface: catalog counts create '
          'nothing, goals/writes tenant+owner scoped, corrupt/'
          'symlinked ledger refused, never emptied.'),
    _spec("department", "department",
          ("learning", "health_qa", "speed_proof", "parallel_lanes",
           "backend_honesty"),
          "nomorals.craft.department.health",
          "Learning ledger, health/QA/speed/parallel proof, "
          "honest backend report."),
)

TOOL_SPEC = {
    "name": "craft_department",
    "description": "Craft department: status, health, QA, speed, "
                   "parallel lanes, demo, learning, capabilities, "
                   "backends.",
    "actions": ["status", "health", "qa", "speed", "parallel",
                "demo", "learning", "capabilities", "backends"],
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    return [dict(s) for s in SPECIALISTS]


def capability_matrix() -> dict[str, Any]:
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    units = {s["unit"] for s in SPECIALISTS}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES
                          if c not in covered],
            "modules_uncovered": [m for m in MODULES
                                  if m not in units
                                  and m != "__init__"],
            "specialists": specialist_registry()}


def record_craft_outcome(action: str, success: bool, *,
                         detail: str = "",
                         latency_ms: float | None = None,
                         status: str | None = None
                         ) -> dict[str, Any]:
    """True-label department learning, fail-open.

    ``status`` carries the honest label when it is not plain
    success/failure: ``errored`` (ran and failed), ``denied``
    (access-path blocked, department untested), ``stale``
    (abandoned/cancelled — silence is failure), ``permission``
    (allowed, no work yet — never success)."""
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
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



def backend_status() -> dict[str, Any]:
    """Craft has no external backend to invent: its state is the
    seed taxonomy, presets and proof ladder, reported as-is.
    Live coverage needs the context db/library and is reported
    unprobed here rather than guessed."""
    from .composer import preset_names
    from .levels import LEVELS
    from .seed import SEED_DOMAINS
    return {
        "ok": True,
        "core_ready": True,
        "seed_domains": len(SEED_DOMAINS),
        "presets": list(preset_names()),
        "levels": list(LEVELS),
        "coverage": {"available": False,
                     "reason": "needs context db + library + grants; "
                               "use coverage_report(db, ...)"},
        "missing": [],
        "note": ("no external service is claimed; composition, "
                 "levels, receipts and seed run hermetically"),
    }


def _dept_checks(check: Any) -> None:
    from .composer import ComposerError, compose_plan, preset_names
    from .levels import (LevelError, LevelFacts, cap_claim,
                         derive_level, parse_level)
    from .seed import SEED_DOMAINS, seed_domain

    check("seed taxonomy present", len(SEED_DOMAINS) >= 5,
          str(len(SEED_DOMAINS)))
    first = SEED_DOMAINS[0]["id"]
    check("seed lookup honest",
          seed_domain(first) is not None
          and seed_domain("no-such-domain-xyz") is None)
    check("presets present", len(preset_names()) >= 3,
          str(preset_names()))
    plan = compose_plan("build a small website",
                        preset=preset_names()[0])
    check("plan composes with steps", bool(plan.steps),
          str(len(plan.steps)))
    try:
        compose_plan("")
        check("empty goal refused", False)
    except ComposerError:
        check("empty goal refused", True)
    check("level parse + claim cap honesty",
          parse_level("l3") == "L3" and cap_claim("L5", []) == 0)
    try:
        parse_level("L9")
        check("unknown level refused", False)
    except LevelError:
        check("unknown level refused", True)
    derived = derive_level(LevelFacts())
    check("no records earn no level (never invented)",
          derived.level is None, str(derived.notes))


def _dept_workload(i: int) -> int:
    from .composer import compose_plan, preset_names
    total = 0
    for j in range(60):
        plan = compose_plan(f"goal {i}-{j} build a thing",
                            preset=preset_names()[j % len(preset_names())])
        total += len(plan.steps)
    import hashlib
    blob = (f"craft-{i}-{total}".encode()) * 4096
    for _ in range(60):
        blob = hashlib.sha256(blob).digest() * 4096
    return total + len(blob)


def demo() -> dict[str, Any]:
    from .composer import compose_plan, preset_names
    from .seed import SEED_DOMAINS
    plan = compose_plan("build a small website",
                        preset=preset_names()[0])
    return {"ok": bool(plan.steps), "preset": plan.preset,
            "steps": len(plan.steps),
            "seed_domains": len(SEED_DOMAINS),
            "presets": list(preset_names())}


def qa_self_check() -> dict[str, Any]:
    """Hermetic department proof.  No network, no credentials."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": str(detail)[:300]})

    try:
        _dept_checks(check)
    except Exception as exc:  # noqa: BLE001 - QA failure is data
        check("department checks completed", False,
              f"{type(exc).__name__}: {exc}")
    matrix = capability_matrix()
    check("every capability owned", not matrix["uncovered"],
          str(matrix["uncovered"]))
    check("every module covered", not matrix["modules_uncovered"],
          str(matrix["modules_uncovered"]))
    backends = backend_status()
    check("backend report honest (present/missing named)",
          isinstance(backends, dict) and "ok" in backends
          and "missing" in backends, str(backends.get("missing")))
    ok_all = all(c["ok"] for c in checks)
    record_craft_outcome(
        "department_qa", ok_all,
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok_all else "errored")
    return {"ok": ok_all, "department": DEPARTMENT,
            "checks": checks, "capability_matrix": matrix,
            "backends": backends}


def parallel_proof() -> dict[str, Any]:
    """Owner lane never waits behind background; per-key FIFO;
    failure isolation — on the one shared lane executor."""
    from ..core.lanes import (BACKGROUND, INTERACTIVE,
                              PriorityLaneExecutor)
    started = time.perf_counter()
    executor = PriorityLaneExecutor(workers=4, interactive_reserve=1, work_kind="io")
    try:
        slow = [executor.submit(time.sleep, 0.3,
                                priority=BACKGROUND)
                for _ in range(3)]
        t0 = time.perf_counter()
        owner = executor.submit(lambda: "owner",
                                priority=INTERACTIVE)
        owner_wait = time.perf_counter() - t0
        owner_result = owner.result(timeout=5)
        order: list[int] = []
        futs = [executor.submit(order.append, i, key="same-key")
                for i in range(20)]
        for fut in futs:
            fut.result(timeout=5)
        bad = executor.submit(
            lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        isolated = False
        try:
            bad.result(timeout=5)
        except RuntimeError:
            isolated = True
        for fut in slow:
            fut.result(timeout=5)
        ok = (owner_result == "owner" and owner_wait < 0.25
              and order == list(range(20)) and isolated)
    finally:
        executor.shutdown(wait=True)
    elapsed = time.perf_counter() - started
    record_craft_outcome("parallel_proof", ok,
                         latency_ms=elapsed * 1000,
                         status=None if ok else "errored")
    return {"ok": ok, "owner_wait_s": round(owner_wait, 4),
            "per_key_fifo": order == list(range(20)),
            "failure_isolated": isolated,
            "seconds": round(elapsed, 4)}


def speed_proof() -> dict[str, Any]:
    """Department workload: serial vs parallel lanes, measured."""
    from ..core.lanes import PriorityLaneExecutor
    items = list(range(24))
    t0 = time.perf_counter()
    serial = [_dept_workload(i) for i in items]
    serial_s = time.perf_counter() - t0
    executor = PriorityLaneExecutor(workers=8, interactive_reserve=1, work_kind="cpu")
    try:
        t0 = time.perf_counter()
        futs = [executor.submit(_dept_workload, i) for i in items]
        parallel = [f.result(timeout=30) for f in futs]
        parallel_s = time.perf_counter() - t0
    finally:
        executor.shutdown(wait=True)
    ok = serial == parallel and len(serial) == len(items)
    record_craft_outcome("speed_proof", ok,
                         latency_ms=parallel_s * 1000,
                         status=None if ok else "errored")
    return {"ok": ok, "items": len(items),
            "serial_s": round(serial_s, 4),
            "parallel_s": round(parallel_s, 4),
            "speedup": round(serial_s / parallel_s, 2)
            if parallel_s > 0 else None}


def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "backends": backend_status(),
            "learning": learning_stats()}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]],
            "backends_missing": qa["backends"].get("missing")}


def run_craft_department(action: str = "health") -> dict[str, Any]:
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "parallel": parallel_proof,
             "demo": demo, "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix,
             "backends": backend_status}
    fn = verbs.get((action or "health").strip().lower())
    if fn is None:
        return {"ok": False, "department": DEPARTMENT,
                "error": f"unknown action {action!r}",
                "actions": sorted(verbs)}
    return fn()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    data = run_craft_department(verb)
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
