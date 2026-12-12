"""``nm pulses`` — the pulse timezone anchor from the console.

The console twin of the ``pulses`` brain tool (``tools/pulses.py``):
status, confirm, drift, fire, adopt. This is the pulses package's
own verb — ``nm pulse`` drives the morning-pulse pipeline
(``agents.morning_pulse``) and never touches the anchor; ``nm
pulses`` is the surface that does.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_pulses"]


def _cmd_pulses(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm pulses <action> [target]``."""
    from ...tools.pulses import run_pulses

    action = str(getattr(args, "pulses_action", "") or "status"
                 ).strip().lower()
    target = str(getattr(args, "pulses_target", "") or "").strip()
    try:
        result = run_pulses(context, action=action, target=target)
    except Exception as exc:  # noqa: BLE001 - a failed action is a CLI error, not a crash
        print(f"pulses {action} failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps({"action": action, "target": target,
                          "result": result}, indent=2, default=str))
    else:
        print(result)
    return 0
