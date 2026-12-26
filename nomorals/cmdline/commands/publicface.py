"""``nm publicface`` — the publishing gate from the console.

The console twin of chat ``/publicface`` over the same composed
query (``tools/publicface.py`` — ``publicface_query``). Same store
(``<home>/data/publicface.json``), same gate: a page publishes
only with ``--approve`` (the owner's explicit approval in that
call) and no private-data markers.

Wave 220: delegates to ``publicface_query`` — the same organ the
brain tool, chat verb and ``/v1/devon/publicface`` endpoint
drive — with the legacy ``{action, target, result}`` JSON shape
kept. Garbage argument types refuse with exit 2 instead of being
laundered through ``str()``/``bool()`` (``bool("false")`` used to
read as approval), and a refused/not-found action exits 2
instead of a silent 0.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_publicface"]


def _cmd_publicface(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm publicface <action> <target> [--title T] [--text T]``."""
    from ...tools.publicface import publicface_query

    action = getattr(args, "publicface_action", None)
    target = getattr(args, "publicface_target", "")
    title = getattr(args, "title", "")
    text = getattr(args, "text", "")
    approve = getattr(args, "approve", False)
    as_json = getattr(args, "json", False)
    limit = getattr(args, "publicface_limit", None)
    offset = getattr(args, "publicface_offset", None)
    if action is None:
        action = "list"
    for name, value in (("action", action), ("target", target),
                        ("title", title), ("text", text)):
        if not isinstance(value, str):
            print(f"publicface: {name} must be a string",
                  file=sys.stderr)
            return 2
    for name, value in (("approve", approve), ("json", as_json)):
        if not isinstance(value, bool):
            print(f"publicface: {name} must be a boolean",
                  file=sys.stderr)
            return 2
    for name, value in (("limit", limit), ("offset", offset)):
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int)):
            print(f"publicface: {name} must be an integer",
                  file=sys.stderr)
            return 2
    action = action.strip().lower() or "list"
    target = target.strip()
    canonical = {"list": "pages", "show": "page"}.get(action, action)
    kwargs: dict[str, Any] = {
        "context": context, "title": title, "text": text,
        # No --limit keeps the legacy whole-list console shape;
        # an explicit --limit 0 reaches the query and refuses
        # there instead of widening to "all".
        "limit": 100000 if limit is None else limit,
        "offset": 0 if offset is None else offset}
    if canonical == "draft":
        kwargs["pack"] = target
    elif canonical == "scan":
        kwargs["text"] = text or target
    elif canonical in ("pages", "public", "packs", "actions"):
        kwargs["query"] = target
    else:
        kwargs["target"] = target
    if canonical in ("approve", "publish") or approve:
        kwargs["approve"] = approve
    try:
        out = publicface_query(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - a failed action is a CLI error, not a crash
        print(f"publicface {action} failed: {type(exc).__name__}",
              file=sys.stderr)
        return 1
    result = str(out.get("reply") or out.get("error")
                 or "publicface failed")
    if as_json:
        print(json.dumps({"action": action, "target": target,
                          "result": result}, indent=2, default=str))
    else:
        print(result)
    return 0 if out.get("ok") else 2
