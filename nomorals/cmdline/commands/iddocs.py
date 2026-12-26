"""``nm iddocs`` — identity document expiry tracker from the console.

The console twin of chat ``/iddocs`` and the brain ``iddocs``
tool: every verb delegates to the one composed
``identity_query`` (wave 231) over the same store
(``<home>/data/identity_documents.sqlite``).  Vault references
only — never a raw document number.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_iddocs"]

_USAGE = (
    "usage: nm iddocs [list] [--json]\n"
    "       nm iddocs add <type> <expiry YYYY-MM-DD> <vault:reference> "
    "[country]\n"
    "       nm iddocs expiring [days] · nm iddocs overdue\n"
    "       nm iddocs renew <id> · nm iddocs show <id>\n"
    "       nm iddocs search <words> · nm iddocs update <id> "
    "expiry=YYYY-MM-DD [country=..] [notes=..]\n"
    "       nm iddocs delete <id> · nm iddocs status · "
    "nm iddocs remind [days]\n"
    "       nm iddocs actions · nm iddocs config · "
    "nm iddocs capabilities · nm iddocs doctor"
)
_ACTIONS = (
    "list", "add", "expiring", "overdue", "renew", "show",
    "status", "remind", "search", "update", "delete", "home",
    "actions", "config", "capabilities", "doctor", "health",
    "metrics", "learning", "lanes", "department", "qa")


def _emit(payload: dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(payload.get("reply") or payload.get("message")
              or json.dumps(payload, indent=2, default=str))
    return 0 if payload.get("ok", True) else 1


def _cmd_iddocs(args: argparse.Namespace, context: Any) -> int:
    """``nm iddocs [list|add|expiring|overdue|renew|show|status|
    remind|search|update|delete|actions|...]``."""
    from ...tools.identity_standalone import handle_iddocs

    raw_action = getattr(args, "iddocs_action", None) or "list"
    if not isinstance(raw_action, str):
        print(_USAGE, file=sys.stderr)
        return 2
    action = raw_action.strip().lower().replace("-", "_")
    rest = list(getattr(args, "iddocs_rest", None) or [])
    if any(not isinstance(token, str) for token in rest):
        print(_USAGE, file=sys.stderr)
        return 2
    as_json = bool(getattr(args, "json", False))
    if action not in _ACTIONS:
        print(_USAGE, file=sys.stderr)
        return 2
    kwargs: dict[str, Any] = {"action": action}
    if action == "add":
        if len(rest) < 3:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs.update(doc_type=rest[0], expiry=rest[1],
                      number_ref=rest[2],
                      country=" ".join(rest[3:]))
    elif action in ("expiring", "remind"):
        if rest:
            kwargs["days"] = rest[0]
    elif action in ("renew", "show", "delete"):
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["id"] = rest[0]
        if action == "delete":
            kwargs["confirm"] = True
    elif action == "search":
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["query"] = " ".join(rest)
    elif action == "update":
        if len(rest) < 2:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["id"] = rest[0]
        for token in rest[1:]:
            key, sep, value = token.partition("=")
            key = key.strip().lower()
            if not sep or key not in (
                    "expiry", "issued", "country", "notes",
                    "doc_type", "number_ref"):
                print(_USAGE, file=sys.stderr)
                return 2
            kwargs[key] = value.strip()
    elif action == "list" and rest and rest[0].isdigit():
        kwargs["limit"] = int(rest[0])
    elif rest and action in ("status", "home", "actions",
                             "config", "capabilities", "doctor",
                             "health", "metrics", "learning",
                             "lanes", "department", "qa",
                             "overdue"):
        print(_USAGE, file=sys.stderr)
        return 2
    try:
        payload = handle_iddocs(context, **kwargs)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"iddocs unavailable: {type(exc).__name__}",
              file=sys.stderr)
        return 1
    if not payload.get("ok", True) and not as_json:
        print(payload.get("error", "iddocs failed"), file=sys.stderr)
        return 1
    return _emit(payload, as_json)
