"""``nm craft`` — the craft cooperative board from a console.

Same organ as chat ``/craft`` and the ``craft`` brain tool, over the
same stores:

* ``nm craft`` / ``nm craft board`` — the board
* ``nm craft coverage`` — the full measured coverage detail
* ``nm craft status <field>`` — one field's capability claim
* ``nm craft intake <goal>`` — read-only plan preview (opens nothing)
* ``nm craft run <goal>`` — compose the plan, create a real mission,
  open the plan's contracts through the delegation seam onto that
  mission; the mission runner then executes it
"""
from __future__ import annotations

__all__ = [
    "_cmd_craft",
]

import argparse
from typing import Any

from ..emit import _emit


def _stores(context: Any) -> tuple[Any, Any]:
    from ...craft.temporary import CompetenceGrantStore
    from ...skills.filebook import FileSkillLibrary

    library = getattr(context, "craft_library", None)
    if library is None:
        library = FileSkillLibrary()
    grants = getattr(context, "craft_grants", None)
    if grants is None:
        grants = CompetenceGrantStore()
    return library, grants


def _cmd_craft(args: argparse.Namespace, context: Any) -> int:
    """``nm craft`` — board/coverage/status/intake/run from a console."""
    from ...craft import (
        capability_status,
        coverage_report,
        render_board,
        render_capability_status,
        render_coverage,
        render_intake,
    )
    from ...craft.run import CraftRunError, compose_for_goal, run_goal

    action = (getattr(args, "craft_action", "") or "board").lower()
    rest = (getattr(args, "rest", "") or "").strip()
    library, grants = _stores(context)
    db = getattr(context, "db", None)

    if action in ("board", ""):
        report = coverage_report(db, library=library, grants=grants)
        _emit(args, {"board": render_board(report)},
              render_board(report))
        return 0
    if action == "coverage":
        report = coverage_report(db, library=library, grants=grants)
        _emit(args, {"coverage": render_coverage(report)},
              render_coverage(report))
        return 0
    if action == "status":
        if not rest:
            _emit(args, {"error": "field required"},
                  "usage: nm craft status <field>")
            return 2
        _emit(args, {"status": render_capability_status(
            capability_status(library, rest, grants=grants))},
            render_capability_status(
                capability_status(library, rest, grants=grants)))
        return 0
    if action == "intake":
        if not rest:
            _emit(args, {"error": "goal required"},
                  "usage: nm craft intake <goal>")
            return 2
        try:
            plan = compose_for_goal(rest, db=db, library=library,
                                    grants=grants)
        except CraftRunError as exc:
            _emit(args, {"error": str(exc)}, str(exc))
            return 1
        report = coverage_report(db, library=library, grants=grants)
        text = render_intake(plan, report.row(plan.domain))
        _emit(args, {"intake": text, "plan": plan.to_dict()}, text)
        return 0
    if action == "run":
        if not rest:
            _emit(args, {"error": "goal required"},
                  "usage: nm craft run <goal>")
            return 2
        try:
            result = run_goal(rest, db=db, library=library, grants=grants)
        except CraftRunError as exc:
            _emit(args, {"error": str(exc)}, str(exc))
            return 1
        opening = result["opening"]
        lines = [f"mission {result['mission_id']} — {result['goal']} "
                 f"(preset {result['preset']})"]
        for row in opening["contracted"]:
            lines.append(f"  contracted: {row['step']} "
                         f"[{row['contract_id']}]")
        for row in opening["skipped"]:
            lines.append(f"  skipped: {row['step']} — {row['reason']}")
        for row in opening["refused"]:
            lines.append(f"  refused: {row['step']} — {row['reason']}")
        lines.append(f"run it: {result['next']}")
        _emit(args, result, "\n".join(lines))
        return 0
    _emit(args, {"error": f"unknown action {action!r}"},
          "usage: nm craft [board|coverage|status <field>|"
          "intake <goal>|run <goal>]")
    return 2
