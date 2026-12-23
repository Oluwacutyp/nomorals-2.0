"""``nm agency`` — agency systems status / initiatives / shift."""

from __future__ import annotations

__all__ = [
    "_cmd_agency",
]

import argparse
import sys
from typing import Any

from ..emit import _emit


def _cmd_agency(args: argparse.Namespace, context: Any) -> int:
    """``nm agency [status|initiatives|views|readiness|run-shift]``.

    Delegates to the ``agency`` brain tool implementation so CLI and
    brain see one surface (separate core/expansion allowances,
    real expansion organs, readiness map).
    """
    from ...tools.autonomy import register as _register_autonomy

    action = (getattr(args, "action", None) or "status").replace(
        "-", "_")
    if action not in ("status", "initiatives", "views", "readiness",
                      "run_shift"):
        print(f"agency: unknown action {action!r} "
              "(status|initiatives|views|readiness|run-shift)",
              file=sys.stderr)
        return 2

    class _Registry:
        def __init__(self, ctx: Any) -> None:
            self.context = ctx
            self.fns: dict[str, Any] = {}

        def register(self, name: str, fn: Any = None, **_kw: Any):
            if fn is not None:
                self.fns[name] = fn
                return fn

            def _wrap(func: Any) -> Any:
                self.fns[name] = func
                return func

            return _wrap

    registry = _Registry(context)
    _register_autonomy(registry)
    result = registry.fns["agency"](action=action)
    if action == "status":
        text = (
            f"agency: {len(result.get('core_systems') or [])} core + "
            f"{len(result.get('expansion_systems') or [])} expansion "
            f"systems, {result.get('active_initiatives')} active "
            f"initiatives; allowances core="
            f"{result.get('core_allowance')} expansion="
            f"{result.get('expansion_allowance')} (0 = unlimited)")
    elif action == "run_shift":
        shift = result.get("shift") or {}
        expansion = result.get("expansion") or {}
        text = (
            f"agency shift: core turns="
            f"{(shift.get('cycle') or {}).get('turns')} "
            f"expansion turns={expansion.get('turns')} "
            f"expansion ran={expansion.get('ran')}")
    elif action == "initiatives":
        lines = [f"initiatives: {len(result.get('initiatives') or [])}"]
        for item in result.get("initiatives") or []:
            lines.append(
                f"  [{item.get('objective')}] {item.get('outcome')}"
                + (f" — blocked: {item['blocker']}"
                   if item.get("blocker") else ""))
        text = "\n".join(lines)
    elif action == "readiness":
        lines = ["agency readiness:"]
        for name, state in sorted(
                (result.get("readiness") or {}).items()):
            lines.append(f"  {name}: {state}")
        text = "\n".join(lines)
    else:
        text = f"agency {action}: {result}"
    _emit(args, result, text)
    return 0 if result.get("ok", True) else 1
