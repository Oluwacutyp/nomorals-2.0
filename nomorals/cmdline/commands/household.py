"""``nm household`` — shared commitments/calendar/assets from the terminal.

Thin CLI over :class:`nomorals.household.service.HouseholdService`
(the same service the ``/household`` chat handler and the
``household`` brain tool drive). Text mode reuses the designed chat
rendering verbatim; ``--json`` returns the composed query dicts.

Root resolution: ``--root`` > ``NM_HOUSEHOLD_ROOT`` > context home
``<home>/family`` (where chat keeps it) > NM_HOME family.  A
missing root reads not-ready and creates nothing (wave 226).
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
    root = getattr(args, "root", None)
    if root is not None and str(root).strip():
        return Path(str(root).strip()).expanduser()
    env = (os.environ.get("NM_HOUSEHOLD_ROOT") or "").strip()
    if env:
        return Path(env).expanduser()
    settings = getattr(context, "settings", None)
    for home in (getattr(settings, "home_path", None),
                 getattr(settings, "home", None),
                 getattr(context, "home", None)):
        if isinstance(home, (str, Path)) and str(home).strip():
            return Path(str(home).strip()).expanduser() / "family"
    return None  # query resolves NM_HOME / ~/.nomorals family


def run_household_cli(argv: list[str], root: Any = None) -> tuple[int, Any]:
    """(exit_code, payload) — payload is text, or a dict for --json
    verbs handled by the caller. Kept argv-based for testability."""
    from ...household.service import HouseholdService, handle_household_command

    if root is not None and not Path(root).is_dir():
        # Reads/writes create nothing on a missing household.
        from ...household.query import household_query

        verb = argv[0].lower() if argv else "status"
        if verb == "status":
            out = household_query("status", root=str(root))
            return 0, out["reply"]
        out = household_query(
            verb if verb in ("commitments", "calendar", "assets",
                             "members", "audit", "visible",
                             "search", "add", "done", "reopen",
                             "cancel", "actions", "home")
            else "status", root=str(root))
        return (0 if out.get("ok") else 1), out["reply"]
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
        params: dict[str, Any] = {}
        if root:
            params["root"] = str(root)
        if verb == "add":
            fields = [f.strip()
                      for f in " ".join(argv[1:]).split("|")]
            head = fields[0].split(None, 1) if fields else []
            if len(head) < 2:
                print("household: add needs kind and text",
                      file=sys.stderr)
                return 1
            params["kind"] = head[0]
            params[{"commitment": "what", "calendar": "title",
                    "asset": "name"}.get(head[0].lower(),
                                         "what")] = head[1]
            if head[0].lower() == "calendar":
                if len(fields) < 2 or not fields[1]:
                    print("household: add calendar needs when",
                          file=sys.stderr)
                    return 1
                params["when"] = fields[1]
                if len(fields) > 2 and fields[2]:
                    params["person_id"] = fields[2]
            else:
                if len(fields) > 1 and fields[1]:
                    params["owner_person"] = fields[1]
                if len(fields) > 2 and fields[2]:
                    params["due"] = fields[2]
        elif verb in ("done", "reopen", "cancel", "complete"):
            params["id"] = argv[1] if len(argv) > 1 else ""
        elif verb == "visible":
            params["person_id"] = argv[1] if len(argv) > 1 else ""
        elif verb == "search":
            params["query"] = " ".join(argv[1:])
        elif verb == "audit" and len(argv) > 1:
            if not argv[1].lstrip("+").isdigit() \
                    or int(argv[1]) < 1:
                print("household: audit count must be a whole "
                      "number >= 1", file=sys.stderr)
                return 1
            params["limit"] = int(argv[1])
        try:
            obj = household_tool(verb, params)
        except (ValueError, KeyError, PermissionError,
                LookupError) as exc:
            print(f"household: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(obj, indent=2, default=str))
        return 0
    code, text = run_household_cli(argv, root)
    print(text)
    return code
