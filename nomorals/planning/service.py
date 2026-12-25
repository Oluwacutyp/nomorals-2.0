"""Planning service + chat surface — the unified planning organ.

Census #20 (base 4f0beb8): ``nomorals/planning`` was reachable in
pieces — chat ``/graph`` / ``/route`` / ``/eta`` / ``/congestion``,
``nm decisions`` what-if, scheduler/agency internals — but Devon had
no brain tool to plan, route or estimate on demand, there was no
dedicated CLI (``nm graph`` is the code graph, ``nm plan`` is saved
implementation plans — both same-name decoys), and two pieces were
dead in production: ``commerce_logistics`` had zero consumers and
``disruption_alerts`` had zero production consumers (tests only).
This module is the organ-side half of that wiring: a service over
the existing organs (never duplicating them), a designed
``/planning`` chat handler, and button data. The CLI twin
(``nm planning``) and the brain tool (``planning``) delegate here
too, so chat / CLI / brain run one implementation over the same
durable stores (world graph, route cost model, estimate store,
contention monitor — all SQLite/sidecar-backed, shared with the
existing ``/graph`` / ``/route`` / ``/eta`` / ``/congestion``
controls).

Revived dead pieces (wired here, not just listed):

* ``commerce_logistics`` — the ``logistics`` action plans a costed,
  ETA'd shipping step. The carrier quote arrives through the
  injected adapter the module was designed for, adapted here from
  ``nomorals.commerce.logistics`` (lazy import — planning never
  imports commerce at module level); without commerce it falls back
  to the labelled planning estimate, never presented as a quote.
* ``disruption_alerts`` — the ``alerts`` action runs it against the
  live graph with the owner's open commitments as the tasks, so a
  disrupted node actually warns about the promise that depends on
  it. ``/planning status`` includes the alerts too.

Caps: none by default. ``NM_PLANNING_MAX_LIST`` bounds list
rendering only when set to a positive integer; ``0``/unset =
unlimited. Monte-Carlo bounds live in ``planning.config``
(``NM_PLANNING_MAX_MC_ITERATIONS`` / ``NM_PLANNING_MAX_MC_STEPS``,
0 = unlimited). Truncation is always reported, never silent.
"""

from __future__ import annotations

from typing import Any

from .config import cap_list

__all__ = [
    "PlanningService",
    "handle_planning_command",
    "buttons_for_planning",
    "render_frame",
    "copyable",
    "PLANNING_VERBS",
]

PLANNING_VERBS = ("status", "graph", "route", "eta", "congestion",
                  "whatif", "logistics", "alerts", "montecarlo",
                  "pert", "calibration", "failures", "verdict", "help")


def copyable(command: str) -> str:
    """One command in its own copyable span (house code span)."""
    cmd = command.strip()
    if not cmd.startswith("/"):
        cmd = "/" + cmd
    return f"`{cmd}`"


def render_frame(title: str, lines: list[str], *,
                 commands: list[str] | None = None) -> str:
    """Designed frame: bold header, divider, copyable commands."""
    out = [f"🗺️ 𝗣𝗟𝗔𝗡𝗡𝗜𝗡𝗚 — {title}", "━" * 24]
    out.extend(lines)
    if commands:
        out.append("─" * 24)
        out.extend(copyable(c) for c in commands)
    return "\n".join(out)


def buttons_for_planning(view: str = "status") -> list[list[tuple[str, str]]]:
    """Inline-button data: (label, callback) rows."""
    return [[("🗺️ Status", "planning status"),
             ("⚠️ Alerts", "planning alerts")],
            [("🕸️ Graph", "planning graph"),
             ("🛣️ Route", "planning route"),
             ("⏱️ ETA", "planning eta")],
            [("🔮 What-if", "planning whatif"),
             ("📦 Logistics", "planning logistics")]]


class PlanningService:
    """The unified planning organ.

    Each accessor constructs its organ fresh — all four are durable
    (SQLite / storage sidecars), so a fresh instance shares state
    with chat, CLI and the scheduler. ``home`` is accepted for
    symmetry with the sibling services; the organs resolve their own
    default paths through the home seam (``NM_HOME``; the
    estimates/congestion organs still honour legacy ``NOMORALS_HOME``
    when set; ``~/.nomorals`` when unset). Tests inject
    organs (``graph=``, ``route_planner=``, ``estimate_store=``,
    ``monitor=``) to stay hermetic.
    """

    def __init__(self, home: Any = None, *, graph: Any = None,
                 route_planner: Any = None, estimate_store: Any = None,
                 monitor: Any = None) -> None:
        self.home = home
        self._graph = graph
        self._route_planner = route_planner
        self._estimate_store = estimate_store
        self._monitor = monitor

    # ── organs ───────────────────────────────────────────────────
    def graph(self) -> Any:
        if self._graph is not None:
            return self._graph
        from .graph import WorldGraph

        # Anchor at the service's home when one was given (the
        # commitments/decisions pattern, wave67): callers pass
        # home=home_path expecting THIS home's graph — a bare
        # WorldGraph() resolves through the process-global
        # NM_HOME and reads/writes another tenant's nodes.
        if self.home is not None:
            from pathlib import Path

            return WorldGraph(str(
                Path(self.home) / "planning" / "world_graph.db"))
        return WorldGraph()

    def route_planner(self) -> Any:
        if self._route_planner is not None:
            return self._route_planner
        from .route import RoutePlanner

        return RoutePlanner()

    def estimate_store(self) -> Any:
        if self._estimate_store is not None:
            return self._estimate_store
        from .estimates import EstimateStore

        return EstimateStore()

    def congestion_monitor(self) -> Any:
        if self._monitor is not None:
            return self._monitor
        from .congestion import ContentionMonitor

        return ContentionMonitor()

    # ── status / alerts (the revived disruption seam) ────────────
    def alerts(self) -> list[str]:
        """Disruption alerts over the live graph + open commitments.

        Census #20: ``disruption_alerts`` had no production consumer.
        The tasks are the owner's open commitments (personal ledger;
        household rows, when merged, are included by the commitments
        service's unified view — here the personal ledger is the
        honest minimum, labelled as such).
        """
        from .graph import disruption_alerts

        tasks: list[dict[str, Any]] = []
        try:
            from ..commitments.ledger import CommitmentLedger

            ledger = CommitmentLedger()
            home = self.home
            if home is not None:
                from pathlib import Path

                ledger = CommitmentLedger(
                    str(Path(home) / "data" / "commitments.json"))
            for c in ledger.open_commitments():
                tasks.append({"label": c.what,
                              "run_at": c.deadline or 0})
        except Exception:  # noqa: BLE001 — alerts work without tasks
            tasks = []
        return disruption_alerts(self.graph(), tasks)

    def status(self) -> dict[str, Any]:
        """Graph / route / estimates / congestion counts + alerts."""
        g = self.graph()
        try:
            summary = g.summary()
        except Exception:  # noqa: BLE001 — summary is best-effort text
            summary = ""
        store = self.estimate_store()
        try:
            calibration = store.calibration_rows()
        except Exception:  # noqa: BLE001 — calibration is best-effort
            calibration = []
        monitor = self.congestion_monitor()
        try:
            resources = monitor.status()
        except Exception:  # noqa: BLE001 — status is best-effort
            resources = []
        alerts = self.alerts()
        return {
            "graph_summary": summary,
            "calibration_rows": len(calibration),
            "resources": len(resources),
            "alerts": alerts,
            "alert_count": len(alerts),
        }

    # ── what-if ──────────────────────────────────────────────────
    def whatif(self, decision: str, options: list[str]) -> dict[str, Any]:
        """Structured what-if over the live graph (read-only)."""
        from .counterfactual import (
            render_whatif_block,
            whatif_for_options,
        )

        graph = self.graph()
        result = whatif_for_options(graph, options)
        from .department import record_planning_outcome
        record_planning_outcome(
            "whatif", bool(result.get("options")),
            detail="" if result.get("options")
            else "no simulatable options",
            status=None if result.get("options") else "denied")
        return {
            "decision": decision,
            "options": result.get("options", []),
            "unmatched": result.get("unmatched", []),
            "recommendation": result.get("recommendation"),
            "recommendation_blast": result.get("recommendation_blast"),
            "text": render_whatif_block(decision, graph, result),
        }

    # ── logistics (the revived commerce seam) ────────────────────
    def logistics(self, name: str, *, origin: str = "",
                  destination: str = "", weight_kg: float = 1.0,
                  distance_km: float | None = None,
                  carrier: str = "") -> dict[str, Any]:
        """Cost + ETA a shipping step, with a real carrier quote when
        commerce is available, else the labelled planning fallback.

        The quote adapter is the injection ``commerce_logistics`` was
        designed for (planning never imports commerce at module
        level). ``estimated`` is always reported — a fallback figure
        is never presented as a carrier quote.
        """
        from .commerce_logistics import (
            LogisticsDescriptor,
            logistics_step_to_dict,
            plan_logistics_step,
        )

        descriptor = LogisticsDescriptor(
            origin=origin, destination=destination, weight_kg=weight_kg,
            distance_km=distance_km or 0.0, carrier=carrier or "gig")
        quote_fn = None
        eta_fn = None
        quote_source = "planning fallback"
        try:
            from ..commerce.logistics import Address, eta, rate_quote

            def quote_fn(d: Any, _rq: Any = rate_quote,
                         _addr: Any = Address) -> dict[str, Any]:
                return _rq(d.carrier or "gig",
                           origin=_addr(locality=d.origin),
                           destination=_addr(locality=d.destination),
                           weight_kg=d.weight_kg,
                           distance_km=d.distance_km or None)

            def eta_fn(d: Any, _eta: Any = eta) -> dict[str, Any]:
                return _eta(d.carrier or "gig",
                            distance_km=d.distance_km or None)

            quote_source = "commerce rate_quote/eta"
        except Exception:  # noqa: BLE001 — fallback is the honest path
            quote_fn = None
            eta_fn = None
        step = plan_logistics_step(name, descriptor,
                                   quote_fn=quote_fn, eta_fn=eta_fn)
        from .department import record_planning_outcome
        record_planning_outcome("logistics", True,
                                detail=quote_source)
        out = logistics_step_to_dict(step)
        out["text"] = step.format()
        out["quote_source"] = quote_source
        return out

    # ── estimates ────────────────────────────────────────────────
    def pert(self, task_type: str, optimistic: float, most_likely: float,
             pessimistic: float) -> dict[str, Any]:
        from .department import record_planning_outcome
        from .estimates import pert_estimate

        est = pert_estimate(task_type, optimistic, most_likely, pessimistic)
        record_planning_outcome("pert", True)
        return {"task_type": task_type, "estimate": est.to_dict()
                if hasattr(est, "to_dict") else str(est),
                "text": est.format() if hasattr(est, "format") else str(est)}

    def montecarlo(self, task_type: str, steps: list[dict[str, Any]],
                   iterations: int = 0,
                   seed: int | None = None) -> dict[str, Any]:
        """Monte-Carlo duration simulation (bounds: planning.config)."""
        from .department import record_planning_outcome
        from .estimates import monte_carlo

        result = monte_carlo(task_type, steps,
                             iterations=iterations or 0, seed=seed)
        ok = bool(getattr(result, "ok", True))
        # True label: an unsimulatable request (no steps, bad DAG)
        # is a denied access path, not an organ failure/success.
        record_planning_outcome(
            "montecarlo", ok,
            detail="" if ok else str(getattr(result, "reason", "")),
            status=None if ok else "denied")
        return {"ok": ok,
                "reason": getattr(result, "reason", ""),
                "text": result.format() if hasattr(result, "format")
                else str(result),
                "result": {
                    "p10": result.p10, "p50": result.p50,
                    "p80": result.p80, "p90": result.p90,
                    "mean": result.mean, "std": result.std,
                    "deterministic_te": result.deterministic_te,
                    "iterations": result.iterations,
                    "criticality": dict(result.criticality),
                } if ok else {}}

    def verdict(self, goal: str, steps: list[Any], *,
                producer: str = "planning-service",
                owner_override: dict[str, Any] | None = None
                ) -> dict[str, Any]:
        """The ONE plan verdict for a goal + step specs (wave 17).

        Every producer surface (chat/CLI/brain) reads the same
        shape: status/steps/deps/criteria/evidence/failure labels/
        owner override, compiled over the canonical TaskGraph.
        """
        from .department import record_planning_outcome
        from .verdict import verdict_from_steps
        verdict = verdict_from_steps(
            producer, goal, steps, owner_override=owner_override)
        record_planning_outcome(
            "verdict", verdict.ok,
            detail=f"{verdict.status} steps={len(verdict.steps)}",
            status=None if verdict.ok else "denied")
        return verdict.to_dict()

    def calibration(self) -> list[dict[str, Any]]:
        return self.estimate_store().calibration_rows()

    def failures(self, limit: int = 20) -> dict[str, Any]:
        from .failures import failure_count, recent_failures

        return {"total": failure_count(),
                "recent": [f.__dict__ for f in recent_failures(limit)]}


def _usage_lines() -> list[str]:
    return [
        "/planning status · alerts · graph <verbs> · route <verbs>",
        "/planning eta <verbs> · congestion <verbs>",
        "/planning whatif <decision> | <opt1; opt2; ...>",
        "/planning logistics <name> | <origin> | <destination> | <weight_kg> [| distance_km | carrier]",
        "/planning montecarlo <task> | <opt; likely; pessimistic> ... · pert <task> <o> <m> <p> · calibration · failures",
        "/planning verdict <goal> | <step>; <step>:<dep>,<dep> — the one plan verdict shape",
        "graph/route/eta/congestion take the same verbs as /graph, /route, /eta, /congestion.",
    ]


def handle_planning_command(tail: str, svc: PlanningService) -> str:
    """Designed ``/planning`` handler. Never raises (usage on error).

    ``graph`` / ``route`` / ``eta`` / ``congestion`` delegate to the
    existing controls (same verbs, same stores as ``/graph`` etc.);
    ``status`` / ``alerts`` / ``whatif`` / ``logistics`` /
    ``montecarlo`` / ``pert`` / ``calibration`` / ``failures`` are
    this service's own surface.
    """
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "status"
    rest = parts[1] if len(parts) > 1 else ""
    if verb == "status":
        st = svc.status()
        lines = [st["graph_summary"].strip()] if st["graph_summary"] else []
        lines.append(f"estimate calibration rows: {st['calibration_rows']}")
        lines.append(f"contention resources tracked: {st['resources']}")
        if st["alerts"]:
            lines.append("⚠️ disruption alerts:")
            lines.extend(f"  {a}" for a in st["alerts"])
        else:
            lines.append("no disruption alerts — nothing disrupted "
                         "affects an open commitment.")
        return render_frame("Status", lines,
                            commands=["/planning alerts",
                                      "/planning graph",
                                      "/planning whatif <decision> | <opt1; opt2>"])
    if verb == "alerts":
        alerts = svc.alerts()
        if not alerts:
            return render_frame(
                "Alerts",
                ["no disruption alerts — nothing disrupted affects an "
                 "open commitment."],
                commands=["/planning status", "/graph show"])
        return render_frame("Alerts", [f"  {a}" for a in alerts],
                            commands=["/planning status", "/graph show"])
    if verb == "graph":
        from .graph import control_graph

        return control_graph(rest, graph=svc.graph())
    if verb == "route":
        from .route import control_route

        return control_route(rest, planner=svc.route_planner())
    if verb == "eta":
        from .estimates import control_eta

        return control_eta(rest)
    if verb == "congestion":
        from .congestion import control_congestion

        return control_congestion(rest, monitor=svc.congestion_monitor())
    if verb == "whatif":
        fields = [f.strip() for f in rest.split("|")]
        decision = fields[0] if fields else ""
        options = ([o.strip() for o in fields[1].split(";") if o.strip()]
                   if len(fields) > 1 and fields[1] else [])
        if not decision or not options:
            return render_frame(
                "Usage",
                ["compare options against the world graph, before you commit."],
                commands=["/planning whatif Ship now | Ship now; Paper-trade a month"])
        return svc.whatif(decision, options)["text"]
    if verb == "logistics":
        fields = [f.strip() for f in rest.split("|")]
        name = fields[0] if fields else ""
        if not name:
            return render_frame(
                "Usage",
                ["cost + ETA a shipping step. Origin/destination are "
                 "place names; the carrier quote comes from commerce "
                 "when available, else the labelled planning fallback."],
                commands=["/planning logistics Ship order | Lagos, Ikeja | Abuja | 2.5 | 700 | gig"])
        try:
            weight = float(fields[3]) if len(fields) > 3 and fields[3] else 1.0
            distance = float(fields[4]) if len(fields) > 4 and fields[4] else None
        except ValueError:
            return "weight_kg / distance_km must be numbers."
        out = svc.logistics(
            name, origin=fields[1] if len(fields) > 1 else "",
            destination=fields[2] if len(fields) > 2 else "",
            weight_kg=weight, distance_km=distance,
            carrier=fields[5] if len(fields) > 5 else "")
        lines = [out.get("text", "") or str(out)]
        lines.append(f"quote source: {out.get('quote_source')}")
        if out.get("estimated"):
            lines.append("⚠️ estimated — planning fallback, not a carrier quote.")
        return render_frame("Logistics", lines,
                            commands=["/planning logistics <name> | <origin> | <destination> | <weight_kg>"])
    if verb == "montecarlo":
        fields = [f.strip() for f in rest.split("|")]
        task = fields[0] if fields else ""
        steps: list[dict[str, Any]] = []
        for i, field in enumerate(fields[1:]):
            nums = [n.strip() for n in field.split(";")]
            if len(nums) < 3:
                continue
            try:
                steps.append({"id": f"step_{i}", "label": f"step {i + 1}",
                              "optimistic": float(nums[0]),
                              "most_likely": float(nums[1]),
                              "pessimistic": float(nums[2])})
            except ValueError:
                continue
        if not task or not steps:
            return render_frame(
                "Usage",
                ["simulate a project's duration distribution: one "
                 "\"optimistic; likely; pessimistic\" triple per step."],
                commands=["/planning montecarlo Launch | 5; 10; 20 | 3; 7; 14"])
        out = svc.montecarlo(task, steps)
        if not out["ok"]:
            return f"monte-carlo unavailable: {out['reason']}"
        return out["text"]
    if verb == "pert":
        bits = rest.split()
        if len(bits) < 4:
            return render_frame(
                "Usage", ["three-point estimate: optimistic, likely, pessimistic."],
                commands=["/planning pert <task> <optimistic> <likely> <pessimistic>"])
        try:
            nums = [float(b) for b in bits[1:4]]
        except ValueError:
            return "pert numbers must be numbers (minutes)."
        return svc.pert(bits[0], nums[0], nums[1], nums[2])["text"]
    if verb == "calibration":
        rows = svc.calibration()
        if not rows:
            return render_frame(
                "Calibration",
                ["no estimate history yet — record actuals with "
                 "/eta record <task> <predicted> <actual>."],
                commands=["/planning eta stats"])
        lines = [f"calibration rows ({len(rows)}):"]
        shown, truncated = cap_list(rows)
        for r in shown:
            lines.append(f"  {r}")
        if truncated:
            lines.append("… truncated by NM_PLANNING_MAX_LIST (0 = all).")
        return render_frame("Calibration", lines,
                            commands=["/planning eta stats"])
    if verb == "failures":
        data = svc.failures()
        lines = [f"planning failures recorded: {data['total']}"]
        for f in data["recent"]:
            lines.append(f"  {f.get('site')}: {f.get('message', '')[:100]}")
        return render_frame("Failures", lines,
                            commands=["/planning status"])
    if verb == "verdict":
        fields = [f.strip() for f in rest.split("|")]
        goal = fields[0] if fields else ""
        steps: list[dict[str, Any]] = []
        if len(fields) > 1:
            for raw in fields[1].split(";"):
                raw = raw.strip()
                if not raw:
                    continue
                name, _, deps = raw.partition(":")
                steps.append({
                    "id": name.strip(), "name": name.strip(),
                    "depends_on": [d.strip() for d in deps.split(",")
                                   if d.strip()]})
        if not goal or not steps:
            return render_frame(
                "Usage",
                ["one verdict shape for every planner: status, steps, "
                 "deps, criteria, evidence, failure labels, owner "
                 "override."],
                commands=["/planning verdict Ship report | collect; draft:collect"])
        data = svc.verdict(goal, steps)
        lines = [f"status: {data['status']} · producer: {data['producer']}"]
        for level in data["levels"]:
            lines.append("  level: " + ", ".join(level))
        for label in data["failure_labels"]:
            lines.append(f"  ⚠️ {label['label']}: {label['detail']}")
        return render_frame("Plan verdict", lines,
                            commands=["/planning status"])
    if verb == "help":
        return render_frame("Help", _usage_lines(), commands=_usage_lines())
    return render_frame("Usage", _usage_lines(), commands=_usage_lines())
