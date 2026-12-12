"""``nm household`` — shared commitments/calendar/assets from the terminal.

Thin CLI over :class:`nomorals.household.service.HouseholdService`
(the same service the ``/household`` chat handler and the
``household`` brain tool drive). Text mode reuses the designed chat
rendering verbatim; ``--json`` returns the service dicts.

Root resolution: ``--root`` > ``NM_HOUSEHOLD_ROOT`` > context home
``<home>/family`` (where chat keeps it) > family default root.
The CLI runs on the owner's machine, so it speaks as the roster
owner; ``as <person_id> …`` previews a member's view.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

__all__ = ["_cmd_household", "run_household_cli", "resolve_root"]


def resolve_root(args: Any = None, context: Any = None) -> Path | None:
    root = getattr(args, "root", "") or os.environ.get("NM_HOUSEHOLD_ROOT")
    if root:
        return Path(root)
    home = getattr(getattr(context, "settings", None), "home_path", None)
    if home:
        return Path(home) / "family"
    return None  # service falls back to the family default root


def run_household_cli(argv: list[str], root: Any = None) -> tuple[int, Any]:
    """(exit_code, payload) — payload is text, or a dict for --json
    verbs handled by the caller. Kept argv-based for testability."""
    from ...household.service import HouseholdService, handle_household_command

    svc = HouseholdService.at_root(root) if root else HouseholdService()
    try:
        text = handle_household_command(" ".join(argv), svc)
        refused = "— refused" in text.splitlines()[0] if text else False
        return (1 if refused else 0), text
    finally:
        svc.close()


def _cmd_household(args: argparse.Namespace, context: Any) -> int:
    argv = list(getattr(args, "household_args", None)
                or getattr(args, "task", None) or [])
    root = resolve_root(args, context)
    if getattr(args, "json", False):
        from ...tools.household_standalone import household_tool
        verb = argv[0].lower() if argv else "status"
        action = {"commitments": "commitments", "calendar": "calendar",
                  "assets": "assets", "audit": "audit",
                  "members": "members"}.get(verb, "status")
        try:
            obj = household_tool(action, {"root": str(root) if root else None})
        except (ValueError, KeyError, PermissionError, LookupError) as exc:
            print(f"household: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(obj, indent=2, default=str))
        return 0
    code, text = run_household_cli(argv, root)
    print(text)
    return code
