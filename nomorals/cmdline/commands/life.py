"""``nm life`` — the append-only life archive from the console.

The console twin of chat ``/life`` and the brain ``life`` tool:
same verbs over the same store (``<home>/data/life.sqlite``).
Wave 223: delegates to the one composed ``life_query`` through
``handle_life``, legacy JSON/exit shapes kept; extra words after a
verb that takes none refuse instead of being silently ignored, and
a ``0`` list count refuses instead of widening to everything.
Append-only — no delete verb exists by design.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_life"]

_USAGE = (
    "usage: nm life [list [kind] [n]] [--json]\n"
    "       nm life add <kind> | <text> [| source | provenance | "
    "YYYY-MM-DD]\n"
    "       nm life show <id> · nm life search <query> · nm life status\n"
    "       nm life kinds · nm life sources · nm life actions · "
    "nm life home"
)
_ACTIONS = ("status", "home", "actions", "list", "show", "search",
            "kinds", "sources", "add")


def _cmd_life(args: argparse.Namespace, context: Any) -> int:
    """``nm life [list|add|show|search|status|kinds|sources|actions|home]``."""
    from ...tools.life_standalone import handle_life

    action = (getattr(args, "life_action", None) or "list")
    if not isinstance(action, str):
        print(_USAGE, file=sys.stderr)
        return 2
    action = action.strip().lower()
    rest = list(getattr(args, "life_rest", None) or [])
    if not all(isinstance(token, str) for token in rest):
        print(_USAGE, file=sys.stderr)
        return 2
    as_json = bool(getattr(args, "json", False))
    if action not in _ACTIONS:
        print(_USAGE, file=sys.stderr)
        return 2
    kwargs: dict[str, Any] = {"action": action}
    if action == "list":
        for token in rest:
            if token.isdigit():
                if "limit" in kwargs or int(token) < 1:
                    print(_USAGE, file=sys.stderr)
                    return 2
                kwargs["limit"] = int(token)
            elif "kind" not in kwargs:
                kwargs["kind"] = token
            else:
                print(_USAGE, file=sys.stderr)
                return 2
    elif action == "add":
        fields = [f.strip() for f in " ".join(rest).split("|")]
        if len(fields) > 5 or len(fields) < 2 \
                or not fields[0] or not fields[1]:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs.update(kind=fields[0], text=fields[1])
        if len(fields) > 2 and fields[2]:
            kwargs["source"] = fields[2]
        if len(fields) > 3:
            kwargs["provenance"] = fields[3]
        if len(fields) > 4 and fields[4]:
            kwargs["date"] = fields[4]
    elif action == "show":
        if len(rest) != 1:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["id"] = rest[0]
    elif action == "search":
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["query"] = " ".join(rest)
    elif action in ("actions", "kinds", "sources"):
        if rest:
            kwargs["query"] = " ".join(rest)
    elif rest:
        print(_USAGE, file=sys.stderr)
        return 2
    try:
        payload = handle_life(context, **kwargs)
    except Exception:  # noqa: BLE001 - console never tracebacks
        print("life unavailable", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
        return 0 if payload.get("ok", True) else 1
    if not payload.get("ok", True):
        print(payload.get("error", "life failed"), file=sys.stderr)
        return 1
    print(payload.get("reply") or json.dumps(payload, indent=2,
                                              default=str))
    return 0
