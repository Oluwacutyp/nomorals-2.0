"""Planning brain tool — the unified planning organ for Devon herself.

Census #20: ``nomorals/planning`` was reachable in pieces (chat
``/graph`` / ``/route`` / ``/eta`` / ``/congestion``, ``nm decisions``
what-if, scheduler/agency internals) but Devon had no brain tool to
plan, route or estimate on demand. This registers the ``planning``
tool delegating :class:`~nomorals.planning.service.PlanningService`
(the same service chat ``/planning`` and ``nm planning`` run), over
the same durable stores. It also wires the two pieces that were dead
in production: ``logistics`` (commerce quote adapter, else the
labelled planning fallback) and ``alerts`` (disruption alerts over
the live graph + open commitments).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..planning.service import PlanningService, handle_planning_command

__all__ = ["register", "planning_tool", "ACTIONS"]

ACTIONS = ("status", "alerts", "graph", "route", "eta", "congestion",
           "whatif", "logistics", "montecarlo", "pert", "calibration",
           "failures", "health", "qa", "speed", "demo", "learning",
           "capabilities", "help",
           # Wave 297 parity verbs delegate to planning.query.
           "home", "actions", "specialists", "catalog", "modules",
           "caps", "department", "metrics", "doctor", "sizing",
           "store", "verdict", "outcome_record", "proof",
           "command", "dispatch")
_PARITY = ("home", "actions", "specialists", "catalog", "modules",
           "caps", "department", "metrics", "doctor", "sizing",
           "store", "verdict", "outcome_record", "proof",
           "command", "dispatch")


def _home_of(context: Any, params: dict) -> Path | None:
    if params.get("home"):
        return Path(str(params["home"]))
    if params.get("root"):
        return Path(str(params["root"]))
    settings = getattr(context, "settings", None) if context else None
    home = None
    if settings is not None:
        home = getattr(settings, "home_path", None) or \
            getattr(settings, "home", None)
    if home:
        return Path(str(home))
    # Slice 196: was ``NOMORALS_HOME`` only — NM_HOME was never
    # consulted, so the tool raised "needs a home" with NM_HOME set.
    # Legacy name still wins when set (matching health/form.py); NM_HOME
    # is the fallback. Neither set still returns None (the tool raises).
    env = os.environ.get("NOMORALS_HOME") or os.environ.get("NM_HOME")
    return Path(env) if env else None


def planning_tool(action: str = "status",
                  params: dict | None = None,
                  context: Any = None,
                  **kw: Any) -> dict[str, Any]:
    """Direct-callable handler (the registered tool wraps this).

    params: home/root (state location), tail (graph/route/eta/
    congestion verb text), decision, options (list or "a; b"), name,
    origin, destination, weight_kg, distance_km, carrier, task,
    steps (list of {optimistic, most_likely, pessimistic} dicts),
    iterations, seed, optimistic, most_likely, pessimistic, limit.
    """
    if action is not None and not isinstance(action, str):
        return {"ok": False, "error_kind": "bad_input",
                "error": "action must be a string"}
    p = dict(params or {})
    p.update({k: v for k, v in kw.items() if v not in (None, "")})
    action = (action or "status").strip().lower().replace("-", "_")
    if action in _PARITY:
        from ..planning.query import planning_query
        fields = {k: v for k, v in p.items()
                  if k not in ("root", "tail")}
        fields.setdefault("tenant_id", "local-tool")
        fields.setdefault("owner_id", "owner")
        if "home" not in fields:
            home = _home_of(context, p)
            if home is not None:
                fields["home"] = str(home)
        return planning_query(action, context=context, **fields)
    if action not in ACTIONS:
        raise ValueError(f"unknown planning action {action!r}; "
                         f"use one of {', '.join(ACTIONS)}")
    if action in ("health", "qa", "speed", "demo", "learning",
                  "capabilities"):
        from ..planning import department as _dept
        verbs = {"health": _dept.health, "qa": _dept.qa_self_check,
                 "speed": _dept.speed_proof, "demo": _dept.demo,
                 "learning": _dept.learning_stats,
                 "capabilities": _dept.capability_matrix}
        return {"ok": True, **verbs[action]()}
    svc = PlanningService(home=_home_of(context, p))
    if action == "status":
        return {"ok": True, **svc.status()}
    if action == "alerts":
        alerts = svc.alerts()
        return {"ok": True, "alerts": alerts, "count": len(alerts)}
    if action in ("graph", "route", "eta", "congestion"):
        tail = str(p.get("tail") or p.get("text") or "")
        return {"ok": True,
                "reply": handle_planning_command(f"{action} {tail}".strip(),
                                                 svc)}
    if action == "whatif":
        decision = str(p.get("decision") or "").strip()
        options = p.get("options") or []
        if isinstance(options, str):
            options = [o.strip() for o in options.split(";") if o.strip()]
        if not decision or not options:
            raise ValueError(
                "whatif needs params.decision + params.options")
        return {"ok": True, **svc.whatif(decision, list(options))}
    if action == "logistics":
        name = str(p.get("name") or p.get("what") or "").strip()
        if not name:
            raise ValueError("logistics needs params.name")
        try:
            weight = float(p.get("weight_kg") or 1.0)
            distance = p.get("distance_km")
            distance = float(distance) if distance not in (None, "") else None
        except (TypeError, ValueError):
            raise ValueError("weight_kg / distance_km must be numbers")
        return {"ok": True, **svc.logistics(
            name, origin=str(p.get("origin") or ""),
            destination=str(p.get("destination") or ""),
            weight_kg=weight, distance_km=distance,
            carrier=str(p.get("carrier") or ""))}
    if action == "montecarlo":
        task = str(p.get("task") or p.get("task_type") or "").strip()
        steps = p.get("steps") or []
        if not task or not steps:
            raise ValueError(
                "montecarlo needs params.task + params.steps "
                "(list of {optimistic, most_likely, pessimistic})")
        try:
            iterations = int(p.get("iterations") or 0)
        except (TypeError, ValueError):
            raise ValueError("iterations must be an integer")
        seed = p.get("seed")
        try:
            seed = int(seed) if seed not in (None, "") else None
        except (TypeError, ValueError):
            raise ValueError("seed must be an integer")
        return {"ok": True, **svc.montecarlo(task, list(steps),
                                             iterations=iterations,
                                             seed=seed)}
    if action == "pert":
        task = str(p.get("task") or p.get("task_type") or "").strip()
        try:
            nums = (float(p.get("optimistic")),
                    float(p.get("most_likely")),
                    float(p.get("pessimistic")))
        except (TypeError, ValueError):
            raise ValueError(
                "pert needs params.task + optimistic/most_likely/"
                "pessimistic numbers")
        if not task:
            raise ValueError("pert needs params.task")
        return {"ok": True, **svc.pert(task, nums[0], nums[1], nums[2])}
    if action == "calibration":
        return {"ok": True, "rows": svc.calibration()}
    if action == "failures":
        try:
            limit = int(p.get("limit") or 20)
        except (TypeError, ValueError):
            limit = 20
        return {"ok": True, **svc.failures(limit=limit)}
    return {"ok": True, "reply": handle_planning_command("help", svc)}


def register(registry: Any) -> None:
    """Attach the planning tool to a registry (tools/show.py pattern)."""
    context = registry.context

    @registry.register(
        "planning",
        description=(
            "The unified planning organ: world graph, routing, honest "
            "time estimates, congestion, what-if, logistics. Actions: "
            "status (graph summary + calibration rows + contention "
            "resources + disruption alerts); alerts (disrupted nodes "
            "vs open commitments); graph/route/eta/congestion "
            "(params.tail — the same verbs as /graph, /route, /eta, "
            "/congestion); whatif (params.decision, options list or "
            "'a; b' — read-only simulation, least-disruptive option "
            "named); logistics (params.name, origin, destination, "
            "weight_kg, distance_km, carrier — commerce quote when "
            "available, else the labelled planning fallback, "
            "estimated= flag always reported); montecarlo "
            "(params.task, steps [{optimistic, most_likely, "
            "pessimistic}], iterations, seed); pert (params.task, "
            "optimistic, most_likely, pessimistic); calibration "
            "(estimate history); failures (params.limit). No caps by "
            "default (NM_PLANNING_MAX_LIST / "
            "NM_PLANNING_MAX_MC_ITERATIONS / NM_PLANNING_MAX_MC_STEPS, "
            "0=unlimited)."
        ),
        capability=Capability.DB_WRITE,
        parameters={
            "action": "str — " + " | ".join(ACTIONS),
            "tail": "str — graph/route/eta/congestion verb text",
            "decision": "str — what-if decision",
            "options": "list|str — what-if options",
            "name": "str — logistics step name",
            "origin": "str — place name",
            "destination": "str — place name",
            "weight_kg": "number — parcel weight",
            "distance_km": "number — distance",
            "carrier": "str — carrier (gig, kwik, ...)",
            "task": "str — montecarlo/pert task type",
            "steps": "list — montecarlo step dicts",
            "iterations": "int — montecarlo iterations (0 = default)",
            "seed": "int — montecarlo seed",
            "optimistic": "number — pert minutes",
            "most_likely": "number — pert minutes",
            "pessimistic": "number — pert minutes",
            "limit": "int — failures rows",
            "home": "str — home dir (state location override)",
        },
    )
    def planning(action: Any = 'status', tail: Any = None, decision: Any = None,
            options: Any = None, name: Any = None, origin: Any = None,
            destination: Any = None, weight_kg: Any = None, distance_km: Any = None,
            carrier: Any = None, task: Any = None, steps: Any = None,
            iterations: Any = None, seed: Any = None, optimistic: Any = None,
            most_likely: Any = None, pessimistic: Any = None, limit: Any = None,
            home: Any = None) -> dict[str, Any]:
        _params = {k: v for k, v in {"tail": tail, "decision": decision, "options": options, "name": name, "origin": origin, "destination": destination, "weight_kg": weight_kg, "distance_km": distance_km, "carrier": carrier, "task": task, "steps": steps, "iterations": iterations, "seed": seed, "optimistic": optimistic, "most_likely": most_likely, "pessimistic": pessimistic, "limit": limit, "home": home}.items()
                   if v is not None}
        return planning_tool(action, _params, context)
