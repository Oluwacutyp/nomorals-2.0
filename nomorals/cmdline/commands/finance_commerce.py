"""CLI parity for census #14: ``nm ledger|commerce|marketing|property``.

Each verb delegates to the same package surface chat/brain use, so the
three doors cannot drift:

- ``nm ledger ...``    — finance ledger (NOT ``nm finance``, which is
  Mono/Plaid bank linking; the decoy stays labelled as such there).
- ``nm commerce ...``  — commerce status / cart / dunning actions.
- ``nm marketing ...`` — marketing action dispatch (status/aeo/send/…).
- ``nm property ...``  — property scamcheck/passport/truecost/value/….

Exit code is non-zero when the underlying action reports ``ok: False``
— an unconfigured backend refuses honestly instead of fake-succeeding.
"""

from __future__ import annotations

__all__ = [
    "_cmd_ledger",
    "_cmd_commerce",
    "_cmd_marketing",
    "_cmd_property",
]

import json
import sys
from typing import Any


def _words(args: Any) -> list[str]:
    return list(getattr(args, "task", None) or [])


def _emit_result(args: Any, result: dict[str, Any]) -> int:
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, default=str))
    else:
        text = (result.get("reply") or result.get("text")
                or result.get("report") or "")
        if text:
            print(text)
        else:
            print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


def _cmd_ledger(args: Any, context: Any) -> int:
    from ...finance.standalone import run_ledger_cli

    settings = getattr(context, "settings", None)
    code, text = run_ledger_cli(_words(args), context, settings=settings)
    print(text)
    return int(code)


def _cmd_commerce(args: Any, context: Any) -> int:
    from ...commerce.standalone import format_status, run_tool_action, status

    words = _words(args)
    action = (words[0] if words else "status").strip().lower()
    if action == "status" and not getattr(args, "json", False):
        print(format_status(status()))
        return 0
    return _emit_result(args, run_tool_action(action))


def _cmd_marketing(args: Any, context: Any) -> int:
    from ...marketing.standalone import format_status, marketing_status
    from ...marketing.tools import marketing_action

    words = _words(args)
    action = (words[0] if words else "status").strip().lower()
    if action == "status" and not getattr(args, "json", False):
        print(format_status(marketing_status()))
        return 0
    from ...marketing.query import (MARKETING_QUERY_ACTIONS,
                                    marketing_query)
    if action.replace("-", "_") in MARKETING_QUERY_ACTIONS and \
            action not in ("status", "help"):
        # Parity actions delegate to the query; the local CLI is
        # the owner-sovereign surface (like the operator-gated
        # chat verbs), so scope is the local owner.
        result = marketing_query(
            action, text=" ".join(words[1:]), context=context,
            tenant_id="local-cli", owner_id="owner")
        if not result.get("ok"):
            print(str(result.get("error")), file=sys.stderr)
            return 2
        return _emit_result(args, result)
    try:
        result = marketing_action(action, " ".join(words[1:]),
                                  context=context)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return _emit_result(args, result)


def _cmd_property(args: Any, context: Any) -> int:
    from ...property.standalone import render_status, status
    from ...property.tools import run_property

    words = _words(args)
    action = (words[0] if words else "status").strip().lower()
    if action == "status" and not getattr(args, "json", False):
        print(render_status(status()))
        return 0
    from ...property.query import PROPERTY_QUERY_ACTIONS, property_query
    if action.replace("-", "_") in PROPERTY_QUERY_ACTIONS and action not in (
            "scamcheck", "passport", "truecost", "value", "valuepick", "help"):
        result = property_query(action, text=" ".join(words[1:]),
                                context=context)
        if not result.get("ok"):
            print(str(result.get("error")), file=sys.stderr)
            return 2
        return _emit_result(args, result)
    try:
        result = run_property(action, " ".join(words[1:]), context=context)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return _emit_result(args, result)
