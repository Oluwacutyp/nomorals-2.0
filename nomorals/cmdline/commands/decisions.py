"""``nm decisions`` — the decision journal from the console.

The top-level twin of chat /decisions: same verbs, same parsing,
same rendering — list/add/resolve/review/calibration/whatif — over
the same journal at ``<home>/data/decisions.json``.  Wave 224:
delegates to the one composed ``decisions_query`` through
``decisions_tool``, legacy JSON/exit shapes kept; extra words
after a verb that takes none refuse instead of being silently
ignored.  The what-if comparison renders through the shared
``planning.counterfactual`` seam inside the query, never a second
copy, and a what-if read creates no graph file.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_decisions"]

_USAGE = (
    "usage: nm decisions status · list [tag] · search <text> · "
    "tags · home · actions\n"
    "       nm decisions add <decision> [| chosen | prediction | "
    "conf% | opt1; opt2; ...]\n"
    "       nm decisions resolve <id> [good|bad] <outcome> · "
    "show <id> · review [weekly|monthly]\n"
    "       nm decisions calibration · whatif <id> · rfc list · "
    "show <n> · open <title> | <kind> | <modules>\n"
    "       nm decisions rfc period/comment/approve/object/"
    "resolve/accept/close/supersede/maintainers/module ...")
_ACTIONS = ("status", "home", "actions", "list", "search", "add",
            "resolve", "show", "tags", "review", "calibration",
            "whatif", "rfc", "help")


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _cmd_decisions(args: argparse.Namespace, context: Any) -> int:
    """``nm decisions [status|list|add|resolve|show|review|calibration|whatif|rfc]``."""
    from ...tools.decisions_standalone import decisions_tool

    raw_action = getattr(args, "decisions_action", None) or "list"
    if not isinstance(raw_action, str):
        return _usage_error(_USAGE)
    action = raw_action.strip().lower()
    rest = list(getattr(args, "decisions_rest", None) or [])
    if not all(isinstance(token, str) for token in rest):
        return _usage_error(_USAGE)
    as_json = bool(getattr(args, "json", False))
    if action not in _ACTIONS:
        return _usage_error(_USAGE)
    params: dict[str, Any] = {}
    if action == "list":
        if len(rest) > 1:
            return _usage_error(_USAGE)
        if rest:
            params["tag"] = rest[0]
    elif action == "search":
        if not rest:
            return _usage_error(_USAGE)
        params["query"] = " ".join(rest)
    elif action in ("tags", "actions", "help"):
        if rest:
            params["query"] = " ".join(rest)
    elif action in ("status", "home", "calibration"):
        if rest:
            return _usage_error(_USAGE)
    elif action == "add":
        text = " ".join(rest).strip()
        fields = [f.strip() for f in text.split("|")]
        if len(fields) > 5 or not fields or not fields[0]:
            return _usage_error(_USAGE)
        params["decision"] = fields[0]
        if len(fields) > 1 and fields[1]:
            params["chosen"] = fields[1]
        if len(fields) > 2 and fields[2]:
            params["prediction"] = fields[2]
        if len(fields) > 3 and fields[3]:
            raw_conf = fields[3].rstrip("%").strip()
            try:
                params["confidence"] = float(raw_conf)
            except ValueError:
                return _usage_error(
                    "confidence is not a number — use a percent "
                    "like 70 or a fraction like 0.7")
        if len(fields) > 4 and fields[4]:
            params["options"] = fields[4]
    elif action == "resolve":
        if not rest:
            return _usage_error(_USAGE)
        params["id"] = rest[0]
        tail_text = " ".join(rest[1:]).strip()
        lowered = tail_text.lower()
        for word in ("good", "bad"):
            if lowered == word or lowered.startswith(word + " "):
                params["success"] = word
                tail_text = tail_text[len(word):].strip()
                break
        params["outcome"] = tail_text
    elif action in ("show", "whatif"):
        if len(rest) != 1:
            return _usage_error(_USAGE)
        params["id"] = rest[0]
    elif action == "review":
        if len(rest) > 1:
            return _usage_error(_USAGE)
        period = rest[0].lower() if rest else "weekly"
        if period not in ("weekly", "monthly"):
            return _usage_error(
                "usage: nm decisions review [weekly|monthly]")
        params["period"] = period
    elif action == "rfc":
        params["text"] = " ".join(rest)
    try:
        payload = decisions_tool(action, params, context)
    except Exception:  # noqa: BLE001 - console never tracebacks
        print("decisions unavailable", file=sys.stderr)
        return 1
    if not payload.get("ok"):
        message = str(payload.get("error") or "decisions failed")
        if payload.get("error_kind") == "bad_input":
            return _usage_error(message)
        print(message, file=sys.stderr)
        return 1
    if as_json:
        # Legacy JSON shapes for the original verbs.
        if action == "list":
            legacy = {"open": payload.get("decisions", []),
                      "calibration": payload.get("calibration"),
                      "count": payload.get("count"),
                      "total": payload.get("total"),
                      "has_more": payload.get("has_more")}
        elif action == "review":
            legacy = payload.get("review") or {}
        elif action == "calibration":
            legacy = {"calibration": payload.get("sentence"),
                      "buckets": (payload.get("calibration")
                                  or {}).get("buckets", [])}
        else:
            legacy = payload
        print(json.dumps(legacy, indent=2, default=str))
        return 0
    if action == "add":
        entry = payload["decision"]
        reply = (f"recorded: {entry['id']}: {entry['decision']}"
                 + (f" → {entry['chosen']}"
                    if entry.get("chosen") else "")
                 + " — resolve it when the outcome lands: "
                   f"nm decisions resolve {entry['id']} "
                   "[good|bad] <outcome>")
        if payload.get("whatif"):
            reply += "\n" + str(payload["whatif"])
        print(reply)
        return 0
    if action == "resolve":
        print(str(payload.get("reply") or "resolved"))
        if payload.get("calibration"):
            print(f"🧭 {payload['calibration']}")
        return 0
    if action == "list" and not payload.get("decisions"):
        print("no open decisions — nm decisions add <decision> "
              "[| chosen | prediction | conf%] records one with "
              "its prediction, before the outcome.")
        return 0
    print(str(payload.get("reply") or "decisions: done"))
    return 0
