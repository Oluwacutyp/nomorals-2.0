"""``nm people`` — the people identity spine from the console.

The console twin of chat ``/people`` and the brain ``people``
tool: every verb delegates to the one composed
``people_query`` (wave 232) over the same store
(``<home>/data/people.sqlite``), plus closeness ranking /
reconnect candidates and the parity verbs.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_people"]

_USAGE = (
    "usage: nm people [list [n]] [--json]\n"
    "       nm people show <name> · nm people add <name>\n"
    "       nm people note <name> <text> · nm people search <query>\n"
    "       nm people closeness [name] · nm people status\n"
    "       nm people reconnect · nm people duplicates · "
    "nm people actions"
)
_ACTIONS = (
    "list", "show", "add", "note", "search", "closeness",
    "status", "home", "actions", "distribution", "reconnect",
    "graph", "duplicates", "config", "capabilities", "doctor",
    "health", "metrics", "learning", "lanes", "department",
    "qa")


def _cmd_people(args: argparse.Namespace, context: Any) -> int:
    """``nm people [list|show|add|note|search|closeness|status|
    reconnect|duplicates|actions|...]``."""
    from ...people.query import people_query
    from ...tools.people_standalone import handle_people

    raw_action = getattr(args, "people_action", None) or "list"
    if not isinstance(raw_action, str):
        print(_USAGE, file=sys.stderr)
        return 2
    action = raw_action.strip().lower().replace("-", "_")
    rest = list(getattr(args, "people_rest", None) or [])
    if any(not isinstance(token, str) for token in rest):
        print(_USAGE, file=sys.stderr)
        return 2
    as_json = bool(getattr(args, "json", False))
    if action not in _ACTIONS:
        print(_USAGE, file=sys.stderr)
        return 2
    kwargs: dict[str, Any] = {"action": action}
    if action == "list":
        if rest and rest[0].isdigit():
            kwargs["limit"] = int(rest[0])
        elif rest:
            print(_USAGE, file=sys.stderr)
            return 2
    elif action in ("show", "add", "closeness"):
        if rest:
            kwargs["name"] = " ".join(rest)
        elif action != "closeness":
            print(_USAGE, file=sys.stderr)
            return 2
    elif action == "note":
        if len(rest) < 2:
            print(_USAGE, file=sys.stderr)
            return 2
        # Name is the longest prefix that resolves; try
        # progressively shorter name prefixes against the query
        # (read-only) before giving up.
        kwargs["name"] = rest[0]
        kwargs["text"] = " ".join(rest[1:])
        for cut in range(len(rest) - 1, 0, -1):
            candidate = " ".join(rest[:cut])
            probe = people_query("show", context=context,
                                 ref=candidate, limit=1)
            if probe.get("ok"):
                kwargs["name"] = candidate
                kwargs["text"] = " ".join(rest[cut:])
                break
    elif action == "search":
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["query"] = " ".join(rest)
    elif rest:
        print(_USAGE, file=sys.stderr)
        return 2
    try:
        payload = handle_people(context, **kwargs)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"people unavailable: {type(exc).__name__}",
              file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
        return 0 if payload.get("ok", True) else 1
    if not payload.get("ok", True):
        print(payload.get("reply") or payload.get("error",
                                                   "people failed"),
              file=sys.stderr)
        return 1
    print(payload.get("reply") or json.dumps(payload, indent=2,
                                              default=str))
    return 0
