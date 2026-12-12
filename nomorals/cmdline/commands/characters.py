"""``nm characters`` — the character bank from the console.

The console twin of chat ``/characters`` over the same brain tool
(``tools/characters.py`` — ``run_characters``): list, cast, talk,
direct, scene, podcast, arc, create, failures, learned. No second
dispatch — the command only parses argv and prints what the tool
returns. The bank lives where the tool keeps it
(``NOMORALS_DATA_DIR`` / ``~/.nomorals/characters``).
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_characters"]


def _cmd_characters(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm characters <action> <target> <text...>``."""
    from ...tools.characters import run_characters

    action = str(getattr(args, "characters_action", "") or "list"
                 ).strip().lower()
    words = [str(w) for w in (getattr(args, "characters_rest", []) or [])]
    n = int(getattr(args, "n", 0) or 0)
    target = words[0] if words else ""
    text = " ".join(words[1:])
    if action in ("scene",):
        # scene takes comma-separated names as the target; the rest
        # is the title/topic.
        target = words[0] if words else ""
        text = " ".join(words[1:])
    if action in ("cast", "podcast"):
        # cast <purpose> [topic...]; podcast <topic> [guest names...]
        target = words[0] if words else ""
        text = " ".join(words[1:])
    try:
        result = run_characters(context, action=action, target=target,
                                text=text, n=n)
    except Exception as exc:  # noqa: BLE001 - a failed action is a CLI error, not a crash
        print(f"characters {action} failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps({"action": action, "target": target,
                          "result": result}, indent=2, default=str))
    else:
        print(result)
    return 0
