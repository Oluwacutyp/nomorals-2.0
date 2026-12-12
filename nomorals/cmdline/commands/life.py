"""``nm life`` — the append-only life archive from the console.

The console twin of chat ``/life`` and the brain ``life`` tool:
same verbs over the same store (``<home>/data/life.sqlite``)
through ``nomorals.life.service.LifeService``. Append-only — no
delete verb exists by design.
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
    "       nm life show <id> · nm life search <query> · nm life status"
)


def _cmd_life(args: argparse.Namespace, context: Any) -> int:
    """``nm life [list|add|show|search|status]``."""
    from ...life.service import LifeService
    from ...tools.life_standalone import handle_life

    action = (getattr(args, "life_action", None) or "list").lower()
    rest = list(getattr(args, "life_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    kwargs: dict[str, Any] = {"action": action}
    if action == "list":
        for token in rest:
            if token.isdigit():
                kwargs["limit"] = int(token)
            elif "kind" not in kwargs:
                kwargs["kind"] = token
    elif action == "add":
        fields = [f.strip() for f in " ".join(rest).split("|")]
        if len(fields) < 2 or not fields[0] or not fields[1]:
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
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["id"] = rest[0]
    elif action == "search":
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["query"] = " ".join(rest)
    try:
        with LifeService.from_context(context) as service:
            payload = handle_life(context, service=service, **kwargs)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"life unavailable: {exc}", file=sys.stderr)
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
