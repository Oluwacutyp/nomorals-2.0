"""``nm computer`` — Devon's own desktop, from the terminal.

Thin CLI over the ``computer`` brain tool: the same persistent
desktop sessions the ``/computer`` chat command drives — status,
open/close/sessions, perceive (screenshot + windows), one gated
``act``, the verified ``run`` loop, takeover/handback, and the
owner's sticky stop/resume. Wave 288: parity verbs / parity
fields delegate to nomorals.computer.query (redacted, local
owner scope); legacy verbs keep their exact shapes. Adding
parity subparsers to cmdline/parser.py is a separate
dispatch-lane change — this handler already routes them.
"""

from __future__ import annotations

__all__ = [
    "_cmd_computer",
]

import argparse
import json
import sys
from typing import Any

from ..emit import _emit


_LEGACY = {"status", "open", "close", "sessions", "perceive",
           "act", "run", "takeover", "handback", "stop", "resume"}
_PARITY_ATTRS = ("text", "contains", "name", "detail", "state",
                 "mode", "event", "site", "profile_kind", "home",
                 "tenant_id", "owner_id", "limit", "offset",
                 "workers", "items", "success", "latency_ms")


def _cmd_computer(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm computer`` subcommands."""
    action = getattr(args, "computer_action", None) or "status"
    if not isinstance(action, str):
        print("computer: action must be a string", file=sys.stderr)
        return 2
    parity = {name: getattr(args, name) for name in _PARITY_ATTRS
              if getattr(args, name, None) not in (None, "")}
    if action not in _LEGACY or parity:
        from ...computer.query import (
            COMPUTER_QUERY_ACTIONS, computer_query,
            format_computer_query)
        act = action.strip().lower().replace("-", "_")
        act = {"demo": "proof", "fairness": "speed_proof",
               "view": "perceive", "list": "sessions"}.get(act, act)
        if act not in COMPUTER_QUERY_ACTIONS:
            print("computer: unknown computer action",
                  file=sys.stderr)
            return 2
        fields = dict(parity)
        fields.setdefault("tenant_id", "local-cli")
        fields.setdefault("owner_id", "owner")
        for name in ("session", "kind", "goal", "mission"):
            value = getattr(args, name, "") or ""
            if value:
                fields.setdefault(name, value)
        if act == "run":
            steps = getattr(args, "max_steps", None)
            if steps is not None:
                fields.setdefault("max_steps", steps)
        raw_args = getattr(args, "args", "") or ""
        if raw_args:
            if isinstance(raw_args, dict):
                fields.setdefault("args", raw_args)
            else:
                try:
                    fields.setdefault("args", json.loads(raw_args))
                except (TypeError, ValueError):
                    print("computer: --args must be a JSON object",
                          file=sys.stderr)
                    return 2
        result = computer_query(act, context=context, **fields)
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, default=str))
        else:
            _emit(args, result, format_computer_query(result))
        return 0 if result.get("ok") else 1
    kwargs: dict[str, Any] = {}
    if action == "act":
        kwargs["kind"] = getattr(args, "kind", "") or ""
        kwargs["args"] = getattr(args, "args", "") or ""
    if action == "run":
        kwargs["goal"] = getattr(args, "goal", "") or ""
        steps = getattr(args, "max_steps", 25)
        kwargs["max_steps"] = 25 if steps is None else steps
    if action in ("close", "perceive", "takeover", "handback", "stop",
                  "resume"):
        kwargs["session"] = getattr(args, "session", "") or ""
    if action == "open":
        kwargs["mission"] = getattr(args, "mission", "") or ""
    out = context.tools.call("computer", action=action, **kwargs)
    if not out.ok:
        print(f"computer: {out.error}", file=sys.stderr)
        return 1
    result = out.value
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, default=str))
        return 0
    if action == "status":
        text = result.get("text") or ""
        _emit(args, result, text or json.dumps(result, indent=2,
                                               default=str))
        return 0
    if action == "sessions":
        rows = result.get("sessions") or []
        _emit(args, result, "\n".join(str(r) for r in rows)
              if rows else "no desktop sessions")
        return 0
    if action == "perceive":
        frame = result.get("frame") or result.get("frame_path") or ""
        windows = result.get("windows") or []
        lines = []
        if frame:
            lines.append(f"frame: {frame}")
        for win in windows:
            lines.append(f"  window: {win}")
        _emit(args, result, "\n".join(lines)
              if lines else json.dumps(result, indent=2, default=str))
        return 0
    _emit(args, result, json.dumps(result, indent=2, default=str))
    return 0
