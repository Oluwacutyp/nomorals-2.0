"""``nm computer`` — Devon's own desktop, from the terminal.

Thin CLI over the ``computer`` brain tool: the same persistent
desktop sessions the ``/computer`` chat command drives — status,
open/close/sessions, perceive (screenshot + windows), one gated
``act``, the verified ``run`` loop, takeover/handback, and the
owner's sticky stop/resume.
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


def _cmd_computer(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm computer`` subcommands."""
    action = getattr(args, "computer_action", None) or "status"
    kwargs: dict[str, Any] = {}
    if action == "act":
        kwargs["kind"] = getattr(args, "kind", "") or ""
        kwargs["args"] = getattr(args, "args", "") or ""
    if action == "run":
        kwargs["goal"] = getattr(args, "goal", "") or ""
        kwargs["max_steps"] = int(getattr(args, "max_steps", 25) or 25)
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
