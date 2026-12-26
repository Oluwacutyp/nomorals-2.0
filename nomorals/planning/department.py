"""The planning department: a complete corporation, one system.

Specialists: world graph (``graph.py``), routing (``route.py``),
estimates/PERT/Monte-Carlo (``estimates.py``), congestion
(``congestion.py``), counterfactuals (``counterfactual.py``),
commerce logistics (``commerce_logistics.py``), commitment sync
(``commitment_sync.py``), graph missions (``graph_missions.py``),
caps/config/failures, and the unified service surface
(``service.py`` — chat ``/planning``, ``nm planning`` and the
brain tool all delegate there).

This module is the department around them: specialist registry
covering every module, true-label learning through
``nomorals.core.department_learning`` (wired into
:class:`~nomorals.planning.service.PlanningService` actions —
success, failure and denied access-paths recorded as what they
are), health/QA/speed surfaces, and a standalone proof
(``python -m nomorals.planning.department health|qa|speed|demo|learning``)
that runs pure/hermetic — no network, no credentials, no writes
outside a temp dir.  Truly free: planning advises, never filters
what the owner may plan; caps are 0 = unlimited unless the owner
pins them.
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "capability_matrix",
    "record_planning_outcome", "learning_stats",
    "department_status", "health", "qa_self_check", "speed_proof",
    "demo", "main", "metrics", "doctor", "planning_sizing",
    "run_planning_department",
]

DEPARTMENT = "planning"
SCHEMA = "planning-department/1"
MODULES = ("__init__", "caps", "commerce_logistics",
           "commitment_sync", "config", "congestion",
           "counterfactual", "estimates", "failures", "graph",
           "graph_missions", "route", "service", "verdict", "department",
           "query", "__main__")
CAPABILITIES = (
    "world_graph", "disruption_alerts", "routing", "eta_estimates",
    "pert", "monte_carlo", "calibration", "congestion",
    "counterfactual", "logistics", "commitment_sync",
    "graph_missions", "plan_verdict", "taskgraph_execution",
    "caps", "failures", "service_surface",
    "learning", "health_qa", "speed_proof", "parity_query",
)

SPECIALISTS = (
    {"name": "world-graph", "unit": "graph",
     "capabilities": ("world_graph", "disruption_alerts"),
     "entrypoint": "nomorals.planning.graph.WorldGraph",
     "description": "Owner's world graph, disruption blast radius."},
    {"name": "routing", "unit": "route",
     "capabilities": ("routing",),
     "entrypoint": "nomorals.planning.route.RoutePlanner",
     "description": "Route solving + learned cost model."},
    {"name": "estimates", "unit": "estimates",
     "capabilities": ("eta_estimates", "pert", "monte_carlo",
                      "calibration"),
     "entrypoint": "nomorals.planning.estimates.monte_carlo",
     "description": "Honest bands: PERT, Monte-Carlo critical "
                    "path, calibration against recorded actuals."},
    {"name": "congestion", "unit": "congestion",
     "capabilities": ("congestion",),
     "entrypoint": "nomorals.planning.congestion.ContentionMonitor",
     "description": "Resource contention holds + route-around."},
    {"name": "counterfactual", "unit": "counterfactual",
     "capabilities": ("counterfactual",),
     "entrypoint": "nomorals.planning.counterfactual.compare_options",
     "description": "What-if simulation, least-disruptive option."},
    {"name": "logistics", "unit": "commerce_logistics",
     "capabilities": ("logistics",),
     "entrypoint": "nomorals.planning.commerce_logistics."
                   "plan_logistics_step",
     "description": "Costed shipping step; quote vs labelled "
                    "fallback always distinguished."},
    {"name": "commitment-sync", "unit": "commitment_sync",
     "capabilities": ("commitment_sync",),
     "entrypoint": "nomorals.planning.commitment_sync",
     "description": "Commitments <-> graph/scheduler sync."},
    {"name": "graph-missions", "unit": "graph_missions",
     "capabilities": ("graph_missions",),
     "entrypoint": "nomorals.planning.graph_missions",
     "description": "Missions planned over the world graph."},
    {"name": "plan-verdict", "unit": "verdict",
     "capabilities": ("plan_verdict", "taskgraph_execution"),
     "entrypoint": "nomorals.planning.verdict.PlanVerdict",
     "description": "ONE producer verdict shape (status/steps/deps/"
                    "criteria/evidence/failure labels/owner override) "
                    "compiled to the canonical TaskGraph; ready-set "
                    "parallel execution, owner lane, alternatives."},
    {"name": "caps-config-failures", "unit": "caps",
     "capabilities": ("caps", "failures"),
     "entrypoint": "nomorals.planning.caps",
     "description": "Owner caps (0 = unlimited), config, failure "
                    "ledger (config.py/failures.py units)."},
    {"name": "config", "unit": "config",
     "capabilities": ("caps",),
     "entrypoint": "nomorals.planning.config",
     "description": "Monte-Carlo/list bounds, 0 = unlimited."},
    {"name": "failures", "unit": "failures",
     "capabilities": ("failures",),
     "entrypoint": "nomorals.planning.failures.recent_failures",
     "description": "Planning failure ledger."},
    {"name": "service", "unit": "service",
     "capabilities": ("service_surface",),
     "entrypoint": "nomorals.planning.service.PlanningService",
     "description": "One service for chat/CLI/brain tool."},
    {"name": "parity-query", "unit": "query",
     "capabilities": ("parity_query",),
     "entrypoint": "nomorals.planning.query.planning_query",
     "description": "One validated parity surface: catalog counts create nothing, caller steps tenant+owner scoped, corrupt/symlinked store refused never emptied."},
    {"name": "department", "unit": "department",
     "capabilities": ("learning", "health_qa", "speed_proof"),
     "entrypoint": "nomorals.planning.department.health",
     "description": "Learning ledger, health/QA/speed proof."},
)

TOOL_SPEC = {
    "name": "planning_department",
    "description": "Planning department: status, health, QA, "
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


def record_planning_outcome(action: str, success: bool, *,
                            detail: str = "",
                            latency_ms: float | None = None,
                            status: str | None = None
                            ) -> dict[str, Any]:
    """True-label department learning, fail-open.

    ``denied`` = an access path was blocked (bad input shape, a
    cap the owner set) — never incompetence, never success;
    ``errored`` = the organ failed.  Learning never breaks planning.
    """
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
    """Hermetic proof: PERT math, Monte-Carlo DAG, logistics
    fallback honesty, registry coverage.  Pure computation only."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    from .estimates import monte_carlo, pert
    te, sigma = pert(10, 20, 60)
    check("pert beta mean + sigma",
          abs(te - 25.0) < 0.01 and abs(sigma - 50 / 6) < 0.01,
          f"te={te} sigma={sigma}")
    check("pert bad input is honest zero, never a crash",
          pert("x", None, -1) == (0.0, 0.0))  # type: ignore[arg-type]
    result = monte_carlo("qa", [
        {"id": "a", "label": "a", "optimistic": 5,
         "most_likely": 10, "pessimistic": 20},
        {"id": "b", "label": "b", "optimistic": 5,
         "most_likely": 10, "pessimistic": 20,
         "depends_on": ["a"]},
    ], iterations=400, seed=7)
    check("monte-carlo DAG percentiles ordered",
          bool(result.ok) and 0 < result.p50 <= result.p90,
          f"p50={result.p50} p90={result.p90} mean={result.mean}")
    from .service import PlanningService
    svc = PlanningService()
    out = svc.montecarlo("qa", [
        {"id": "a", "optimistic": 1, "most_likely": 2,
         "pessimistic": 3}], iterations=50, seed=1)
    check("service montecarlo surface", bool(out.get("ok")))
    bad = svc.montecarlo("qa", [], iterations=10)
    check("service montecarlo empty steps fails honestly",
          not bad.get("ok"), str(bad.get("reason")))
    logistics = svc.logistics("qa parcel", origin="Lagos",
                              destination="Abuja", weight_kg=2.0,
                              distance_km=700)
    check("logistics labels quote vs fallback",
          "estimated" in logistics and "quote_source" in logistics,
          str(logistics.get("quote_source")))
    from .verdict import execute_verdict, verdict_from_steps
    verdict = verdict_from_steps("qa", "qa goal", [
        {"id": "a", "name": "a"}, {"id": "b", "name": "b"},
        {"id": "c", "name": "c", "depends_on": ["a", "b"]}])
    out = execute_verdict(verdict, lambda s: s.id, max_parallel=4,
                          learn=False)
    check("plan verdict executes on canonical TaskGraph",
          bool(out["ok"]) and verdict.status == "done"
          and verdict.levels() == [["a", "b"], ["c"]],
          f"status={verdict.status} levels={verdict.levels()}")
    bad_verdict = verdict_from_steps("qa", "qa", [
        {"id": "x", "name": "x", "depends_on": ["y"]},
        {"id": "y", "name": "y", "depends_on": ["x"]}])
    check("cyclic verdict is invalid with true label",
          bad_verdict.status == "invalid" and any(
              f.label == "dependency_cycle"
              for f in bad_verdict.failure_labels),
          str([f.label for f in bad_verdict.failure_labels]))
    matrix = capability_matrix()
    check("every capability owned", not matrix["uncovered"],
          str(matrix["uncovered"]))
    check("every module covered",
          {s["unit"] for s in SPECIALISTS} >= set(MODULES)
          - {"__init__", "__main__"}, "")
    ok_all = all(c["ok"] for c in checks)
    record_planning_outcome(
        "department_qa", ok_all,
        latency_ms=(time.perf_counter() - started) * 1000,
        status=None if ok_all else "errored")
    return {"ok": ok_all, "department": DEPARTMENT,
            "checks": checks, "capability_matrix": matrix}


def speed_proof() -> dict[str, Any]:
    from .estimates import monte_carlo
    steps = [{"id": f"s{i}", "optimistic": 5, "most_likely": 10,
              "pessimistic": 30,
              **({"depends_on": [f"s{i-1}"]} if i else {})}
             for i in range(12)]
    started = time.perf_counter()
    result = monte_carlo("speed", steps, iterations=2000, seed=3)
    elapsed = time.perf_counter() - started
    ok = bool(getattr(result, "ok", False))
    record_planning_outcome("speed_proof", ok,
                            latency_ms=elapsed * 1000,
                            status=None if ok else "errored")
    return {"ok": ok, "iterations": 2000, "steps": len(steps),
            "seconds": round(elapsed, 3)}


def demo() -> dict[str, Any]:
    from .service import PlanningService
    svc = PlanningService()
    return {"pert": svc.pert("demo task", 10, 20, 60),
            "montecarlo_ok": svc.montecarlo("demo", [
                {"id": "a", "optimistic": 5, "most_likely": 10,
                 "pessimistic": 20}], iterations=200,
                seed=1).get("ok")}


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


def planning_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins win and
    are unlimited: ``NM_PLANNING_WORKERS`` accepts any width."""
    if profile_kind is not None and not isinstance(profile_kind, str):
        raise ValueError("profile_kind must be a string")
    import os
    raw = (os.environ.get("NM_PLANNING_WORKERS") or "").strip()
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


def run_planning_department(action: str, args: str = "",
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
        from .query import PLANNING_QUERY_ACTIONS, planning_query
        if _act in PLANNING_QUERY_ACTIONS:
            kwargs.setdefault("tenant_id", "local-tool")
            kwargs.setdefault("owner_id", "owner")
            if args and "text" not in kwargs:
                kwargs["text"] = args
            return planning_query(_act, **kwargs)
    if _act in legacy:
        return {"ok": True, **legacy[_act]()}
    return {"department": DEPARTMENT, "ok": False,
            "error_kind": "bad_input",
            "error": "unknown planning action"}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "demo": demo,
             "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix}
    if verb not in verbs:
        print("usage: python -m nomorals.planning.department "
              "[health|qa|speed|demo|learning|status|capabilities]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
