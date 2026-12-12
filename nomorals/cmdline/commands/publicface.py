"""``nm publicface`` — the publishing gate from the console.

The console twin of chat ``/publicface`` over the same brain tool
(``tools/publicface.py`` — ``run_publicface``). Same store
(``<home>/data/publicface.json``), same gate: a page publishes
only with ``--approve`` (the owner's explicit approval in that
call) and no private-data markers.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_publicface"]


def _cmd_publicface(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm publicface <action> <target> [--title T] [--text T]``."""
    from ...tools.publicface import run_publicface

    action = str(getattr(args, "publicface_action", "") or "list"
                 ).strip().lower()
    target = str(getattr(args, "publicface_target", "") or "").strip()
    title = str(getattr(args, "title", "") or "")
    text = str(getattr(args, "text", "") or "")
    approve = bool(getattr(args, "approve", False))
    try:
        result = run_publicface(context, action=action, target=target,
                                title=title, text=text, approve=approve)
    except Exception as exc:  # noqa: BLE001 - a failed action is a CLI error, not a crash
        print(f"publicface {action} failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps({"action": action, "target": target,
                          "result": result}, indent=2, default=str))
    else:
        print(result)
    return 0
