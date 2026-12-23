"""``craft run`` — the execution path the intake preview deliberately lacks.

Intake composes a plan and reads the gate's verdicts; it opens nothing.
This module is the other half: compose the same plan, create a real
mission carrying it, and open the plan's contracts through the
delegation seam onto that mission.  The mission runner then executes
the mission — and a mission carrying open work contracts cannot
complete until every contract is terminal — so the work is genuinely
contracted, not merely previewed.  Handlers run in the runner, never
in this module and never in the chat handler.

One implementation, three surfaces: chat ``/craft run``, the ``craft``
brain tool (``run`` action), and CLI ``nm craft run`` all call
:func:`run_goal` here.
"""
from __future__ import annotations

import re as _re
from typing import Any

from ..agents.delegation import DelegationStore
from ..missions.mission import MissionStore
from .composer import ComposerError, PlanOpening, compose_plan, open_plan
from .coverage import coverage_report

__all__ = ["CraftRunError", "compose_for_goal", "run_goal"]


class CraftRunError(ValueError):
    """A craft run refused before any contract was opened."""


def _slug(value: str) -> str:
    return _re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")


def compose_for_goal(goal_text: str, *, db: Any, library: Any,
                     grants: Any) -> Any:
    """Compose the plan for one goal, governed by the matching pack.

    Same matching as the intake preview: the goal's words against the
    coverage board's domains, the recorded pack for that domain
    governing the composition (and refusing, in the schema's own
    words, when it does not validate).  A leading preset name
    (``pipeline``, ``studio``, …) picks the composition pattern.
    """
    from ..skills.packs import load_pack, pack_docs

    goal = (goal_text or "").strip()
    if not goal:
        raise CraftRunError("a run needs a goal")
    from .composer import preset_names

    preset = "pipeline"
    head, sep, tail = goal.partition(" ")
    if sep and head.rstrip(":").lower() in preset_names():
        preset = head.rstrip(":").lower()
        goal = tail.strip()
    if not goal:
        raise CraftRunError("a run needs a goal after the preset")
    report = coverage_report(db, library=library, grants=grants)
    tokens = set(_re.findall(r"[a-z0-9]+", goal.lower()))
    row = None
    for candidate in report.domains:
        names = set(candidate.domain.split("-"))
        names |= {w for w in _re.findall(r"[a-z0-9]+",
                                         candidate.title.lower())
                  if len(w) >= 4}
        if names & tokens:
            row = candidate
            break
    pack = None
    if row is not None:
        for doc in pack_docs(library):
            if _slug(str(doc.domain or "")) == row.domain:
                pack = load_pack(library, doc.id)
                break
    try:
        return compose_plan(goal, preset=preset, pack=pack,
                            domain=row.domain if row is not None else "")
    except ComposerError as exc:
        raise CraftRunError(str(exc)) from exc


def run_goal(goal_text: str, *, db: Any, library: Any,
             grants: Any) -> dict[str, Any]:
    """Compose a goal's plan, open its contracts onto a real mission.

    Returns the mission id, the plan, and the opening (per-step
    contract ids / skips / refusals in the seam's own words).  Raises
    :class:`CraftRunError` before anything is opened when the goal or
    the governing pack refuses — a run that cannot compose opens no
    mission and no contract.  Requires the context db: without it
    there is nowhere to persist the mission or its contracts.
    """
    if db is None:
        raise CraftRunError("craft run needs the context database — "
                            "no db, no mission, no contracts")
    plan = compose_for_goal(goal_text, db=db, library=library,
                            grants=grants)
    # The runner's plan shape: one entry per step — name, goal, role,
    # kind, depends_on — exactly what /mission templates write.
    mission_plan = [
        {"name": str(step.get("name") or ""),
         "goal": str(step.get("goal") or step.get("name") or ""),
         "role": str(step.get("role") or ""),
         "kind": str(step.get("kind") or "io"),
         "depends_on": list(step.get("depends_on") or [])}
        for step in plan.steps
    ]
    mission = MissionStore(db).create_new(
        plan.goal, name=f"craft — {plan.goal[:48]}",
        state={"plan": mission_plan},
        metadata={"craft_preset": plan.preset,
                  "craft_domain": plan.domain,
                  "craft_pack_id": plan.pack_id})
    opening: PlanOpening = open_plan(
        DelegationStore(db), plan, mission_id=mission.id)
    contracted = [s for s in opening.steps if s.contract_id]
    skipped = [s for s in opening.steps
               if not s.contract_id and not s.refusal]
    refused = [s for s in opening.steps if s.refusal]
    # Honest verdict: a run whose every contract was refused is a
    # denied access-path, not a success — callers must not have to
    # diff the opening lists to learn that.
    ok = bool(contracted)
    try:
        from .department import record_craft_outcome
        record_craft_outcome(
            "run_goal", ok,
            detail=(f"contracted={len(contracted)} "
                    f"refused={len(refused)} skipped={len(skipped)}"),
            status=None if ok else "denied")
    except Exception:  # noqa: BLE001 - learning is fail-open
        pass
    return {
        "ok": ok,
        "mission_id": mission.id,
        "goal": plan.goal,
        "preset": plan.preset,
        "domain": plan.domain,
        "plan": plan.to_dict(),
        "opening": {
            "mission_id": opening.mission_id,
            "contracted": [{"step": s.name,
                            "contract_id": s.contract_id}
                           for s in contracted],
            "skipped": [{"step": s.name, "reason": s.skipped}
                        for s in skipped],
            "refused": [{"step": s.name, "reason": s.refusal}
                        for s in refused],
            "refused_any": opening.refused,
        },
        "next": f"/mission resume {mission.id}",
    }
