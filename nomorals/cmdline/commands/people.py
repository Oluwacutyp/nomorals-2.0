"""``nm people`` — the people identity spine from the console.

The console twin of chat ``/people`` and the brain ``people`` tool:
same verbs over the same store (``<home>/data/people.sqlite``)
through ``nomorals.people.service.PeopleService``, plus closeness
ranking / reconnect candidates.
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
    "       nm people closeness [name] · nm people status"
)


def _cmd_people(args: argparse.Namespace, context: Any) -> int:
    """``nm people [list|show|add|note|search|closeness|status]``."""
    from ...people.service import PeopleService
    from ...tools.people_standalone import handle_people

    action = (getattr(args, "people_action", None) or "list").lower()
    rest = list(getattr(args, "people_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    kwargs: dict[str, Any] = {"action": action}
    if action == "list":
        if rest and rest[0].isdigit():
            kwargs["limit"] = int(rest[0])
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
        # Name is the longest prefix that resolves; the handler
        # resolves exact/unique names, so try progressively shorter
        # name prefixes against the service before giving up.
        kwargs["name"] = rest[0]
        kwargs["text"] = " ".join(rest[1:])
        kwargs["_note_rest"] = rest
    elif action == "search":
        if not rest:
            print(_USAGE, file=sys.stderr)
            return 2
        kwargs["query"] = " ".join(rest)
    try:
        with PeopleService.from_context(context) as service:
            if action == "note":
                note_rest = kwargs.pop("_note_rest")
                for cut in range(len(note_rest) - 1, 0, -1):
                    candidate = " ".join(note_rest[:cut])
                    if service.resolve(candidate) is not None:
                        kwargs["name"] = candidate
                        kwargs["text"] = " ".join(note_rest[cut:])
                        break
            payload = handle_people(context, service=service, **kwargs)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"people unavailable: {exc}", file=sys.stderr)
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
