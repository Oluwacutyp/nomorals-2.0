"""``nm iddocs`` — identity document expiry tracker from the console.

The console twin of chat ``/iddocs`` and the brain ``iddocs`` tool:
same verbs over the same store (``<home>/data/
identity_documents.sqlite``) through
``nomorals.identity.service.IdentityService``. Vault references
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
    "       nm iddocs status · nm iddocs remind [days]"
)


def _emit(payload: dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(payload.get("reply") or payload.get("message")
              or json.dumps(payload, indent=2, default=str))
    return 0 if payload.get("ok", True) else 1


def _cmd_iddocs(args: argparse.Namespace, context: Any) -> int:
    """``nm iddocs [list|add|expiring|overdue|renew|show|status|remind]``."""
    from ...identity.service import IdentityService
    from ...tools.identity_standalone import handle_iddocs

    action = (getattr(args, "iddocs_action", None) or "list").lower()
    rest = list(getattr(args, "iddocs_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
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
    elif action in ("renew", "show"):
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["id"] = rest[0]
    elif action == "list" and rest and rest[0].isdigit():
        kwargs["limit"] = int(rest[0])
    try:
        with IdentityService.from_context(context) as service:
            payload = handle_iddocs(context, service=service, **kwargs)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"iddocs unavailable: {exc}", file=sys.stderr)
        return 1
    if not payload.get("ok", True) and not as_json:
        print(payload.get("error", "iddocs failed"), file=sys.stderr)
        return 1
    return _emit(payload, as_json)
