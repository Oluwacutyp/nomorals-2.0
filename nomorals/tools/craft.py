"""``craft`` brain tool: the craft cooperative board for Devon herself.

Same organ as chat ``/craft`` and CLI ``nm craft``, over the same
stores — board, coverage, per-field status, intake preview, and
``run``: compose a goal's plan and open its contracts through the
delegation seam onto a real mission (the mission runner then
executes it; contracts opened here are the work, not a preview).
"""
from __future__ import annotations

from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def _stores(context: Any) -> tuple[Any, Any]:
    from ..craft.temporary import CompetenceGrantStore
    from ..skills.filebook import FileSkillLibrary

    library = getattr(context, "craft_library", None)
    if library is None:
        library = FileSkillLibrary()
    grants = getattr(context, "craft_grants", None)
    if grants is None:
        grants = CompetenceGrantStore()
    return library, grants


def register(registry: Any) -> None:
    """Attach the ``craft`` tool to a registry."""
    from ..craft import (
        capability_status,
        coverage_report,
        render_board,
        render_capability_status,
        render_coverage,
        render_intake,
    )
    from ..craft.run import CraftRunError, compose_for_goal, run_goal

    context = registry.context

    @registry.register(
        "craft",
        description=(
            "The craft cooperative board: capability levels derived "
            "from records at read, pack states, open items. "
            "action=board (default) | coverage | status | intake | "
            "run. status takes field=<field> (one capability claim: "
            "live pack, temporary grant with expiry + benchmark, or "
            "unmade with the reason). intake takes goal=<goal> and "
            "returns the read-only plan preview — it opens nothing. "
            "run takes goal=<goal> (optional preset=<preset>) and "
            "composes the plan, creates a real mission, and opens "
            "the plan's contracts through the delegation seam onto "
            "that mission; the mission runner then executes it. "
            "Returns the mission id and the per-step openings."
        ),
        capability=Capability.DB_WRITE,  # run creates a mission + opens
        # contracts; board/coverage/status/intake only read
        parameters={
            "action": "str — board | coverage | status | intake | run",
            "field": "str — capability field for status",
            "goal": "str — goal text for intake/run",
            "preset": "str — composition preset for run "
                      "(pipeline, studio, …)",
        },
    )
    def craft(*, action: str = "board", field: str = "",
              goal: str = "", preset: str = "") -> dict[str, Any]:
        library, grants = _stores(context)
        db = getattr(context, "db", None)
        act = (action or "board").strip().lower()
        if act == "board":
            from dataclasses import asdict as _asdict

            report = coverage_report(db, library=library, grants=grants)
            return {"board": render_board(report),
                    "domains": [_asdict(d) for d in report.domains]}
        if act == "coverage":
            report = coverage_report(db, library=library, grants=grants)
            return {"coverage": render_coverage(report)}
        if act == "status":
            if not (field or "").strip():
                return {"error": "status needs field=<field>"}
            return {"status": render_capability_status(
                capability_status(library, field.strip(), grants=grants))}
        if act == "intake":
            if not (goal or "").strip():
                return {"error": "intake needs goal=<goal>"}
            goal_text = goal.strip()
            if preset.strip():
                goal_text = f"{preset.strip()}: {goal_text}"
            try:
                plan = compose_for_goal(goal_text, db=db,
                                        library=library, grants=grants)
            except CraftRunError as exc:
                return {"error": str(exc)}
            from ..craft.coverage import coverage_report as _cr
            report = _cr(db, library=library, grants=grants)
            return {"intake": render_intake(plan, None), "plan": plan.to_dict(),
                    "domains": len(report.domains)}
        if act == "run":
            if not (goal or "").strip():
                return {"error": "run needs goal=<goal>"}
            goal_text = goal.strip()
            if preset.strip():
                goal_text = f"{preset.strip()}: {goal_text}"
            try:
                return run_goal(goal_text, db=db, library=library,
                                grants=grants)
            except CraftRunError as exc:
                return {"error": str(exc)}
        return {"error": f"unknown action {act!r} — "
                         "board|coverage|status|intake|run"}
