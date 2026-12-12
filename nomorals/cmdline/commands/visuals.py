"""``nm visuals`` — the visuals organ standalone surface.

    nm visuals status|probe|render|codegraph|bridge|profile [--json]

Delegates to ``nomorals.visuals.standalone.run_visuals_command`` —
the same dispatch the ``visuals_action`` brain tool uses. A bridge
started from the CLI dies with the CLI process (the command says so).
"""

from __future__ import annotations

import argparse
from typing import Any

from ...visuals.standalone import run_visuals_command

__all__ = ["_cmd_visuals"]


def _cmd_visuals(args: argparse.Namespace, context: Any) -> int:
    words = list(getattr(args, "visuals_query", None) or [])
    if getattr(args, "json", False):
        words.append("--json")
    settings = getattr(context, "settings", None) if context else None
    home = None
    if settings is not None:
        home = getattr(settings, "home_path", None) or getattr(
            settings, "home", None)
    result = run_visuals_command(words, home=str(home) if home else None)
    print(result.get("text") or "")
    return int(result.get("exit_code") or 0)
