"""``nm planning`` — the unified planning organ from the console.

Thin CLI over :class:`nomorals.planning.service.PlanningService`
(the same service the ``/planning`` chat handler and the ``planning``
brain tool drive). Text mode reuses the designed chat rendering
verbatim; ``--json`` returns the brain-tool dicts.

Census #20: planning had chat (``/graph`` / ``/route`` / ``/eta`` /
``/congestion``) and ``nm decisions`` what-if, but no dedicated CLI —
``nm graph`` is the code graph and ``nm plan`` is saved
implementation plans (both same-name decoys for this package).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

__all__ = ["_cmd_planning", "run_planning_cli"]


def _home_path(context: Any) -> Path | None:
    settings = getattr(context, "settings", None)
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(settings, "home", None)
    return Path(home) if home else None


def run_planning_cli(argv: list[str], home: Any = None) -> tuple[int, str]:
    """(exit_code, text) — argv-based for testability."""
    from ...planning.service import PlanningService, handle_planning_command

    svc = PlanningService(home=home)
    return 0, handle_planning_command(" ".join(argv), svc)


def _cmd_planning(args: argparse.Namespace, context: Any) -> int:
    argv = list(getattr(args, "planning_rest", None) or [])
    action = (getattr(args, "planning_action", None) or "").lower()
    if action:
        argv = [action] + argv
    home = _home_path(context)
    if getattr(args, "json", False):
        from ...tools.planning_standalone import planning_tool

        verb = argv[0].lower() if argv else "status"
        params: dict[str, Any] = {}
        if home is not None:
            params["home"] = str(home)
        if verb in ("graph", "route", "eta", "congestion"):
            params["tail"] = " ".join(argv[1:])
        elif verb == "whatif":
            fields = " ".join(argv[1:]).split("|")
            params["decision"] = fields[0].strip() if fields else ""
            params["options"] = fields[1] if len(fields) > 1 else ""
        elif verb == "logistics":
            fields = [f.strip() for f in " ".join(argv[1:]).split("|")]
            params["name"] = fields[0] if fields else ""
            if len(fields) > 1:
                params["origin"] = fields[1]
            if len(fields) > 2:
                params["destination"] = fields[2]
            if len(fields) > 3:
                params["weight_kg"] = fields[3]
            if len(fields) > 4:
                params["distance_km"] = fields[4]
            if len(fields) > 5:
                params["carrier"] = fields[5]
        elif verb == "pert":
            bits = " ".join(argv[1:]).split()
            if len(bits) >= 4:
                params.update(task=bits[0], optimistic=bits[1],
                              most_likely=bits[2], pessimistic=bits[3])
        elif verb == "failures" and len(argv) > 1:
            try:
                params["limit"] = int(argv[1])
            except ValueError:
                pass
        try:
            obj = planning_tool(verb, params)
        except (ValueError, KeyError, PermissionError, LookupError) as exc:
            print(f"planning: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(obj, indent=2, default=str))
        return 0
    code, text = run_planning_cli(argv, home)
    print(text)
    return code
