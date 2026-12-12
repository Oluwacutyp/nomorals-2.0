"""``nm shows`` — podcast/radio shows from the console.

The console twin of chat ``/show`` over the same brain tool
(``tools/shows.py`` — ``run_shows``). The name is ``shows``
(plural) on purpose: ``nm show`` and the ``show`` brain tool both
already drive the media mocap/rig show, a different organ with
the same name — this verb is the shows organ's own, unambiguous
name. Same store (``<home>/data/shows.json``), same composer,
same scheduler, same publicface gate.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_shows"]


def _cmd_shows(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm shows <action> <target> [--title T] [--text T]``."""
    from ...tools.shows import run_shows

    action = str(getattr(args, "shows_action", "") or "list").strip().lower()
    target = str(getattr(args, "shows_target", "") or "").strip()
    title = str(getattr(args, "title", "") or "")
    text = str(getattr(args, "text", "") or "")
    approve = bool(getattr(args, "approve", False))
    try:
        result = run_shows(context, action=action, target=target,
                           title=title, text=text, approve=approve)
    except Exception as exc:  # noqa: BLE001 - a failed action is a CLI error, not a crash
        print(f"shows {action} failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps({"action": action, "target": target,
                          "result": result}, indent=2, default=str))
    else:
        print(result)
    return 0
