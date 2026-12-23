"""``nm webgame`` — autonomous web-game farming (Lagos Life default).

Same verbs as chat ``/webgame`` and the ``webgame`` brain tool, over
the same runner state:

* ``nm webgame status`` — running/idle, target, slots, counters
* ``nm webgame start | stop | provision``
* ``nm webgame target <handle> | amount <n> | slots <n>``
* ``nm webgame maxslots <n>`` — slot ceiling, 0 = unlimited
* ``nm webgame cap <n>`` — daily gift ceiling, 0 = unlimited
"""
from __future__ import annotations

__all__ = [
    "_cmd_webgame",
]

import argparse
from pathlib import Path
from typing import Any

from ..emit import _emit


def _home(context: Any) -> Path:
    settings = getattr(context, "settings", None) if context else None
    home = getattr(settings, "home", None) if settings is not None else None
    if not home:
        home = getattr(context, "home", None) if context else None
    return Path(str(home)) if home else Path(".")


def _cmd_webgame(args: argparse.Namespace, context: Any) -> int:
    """``nm webgame`` — drive the web-game runner from a console."""
    from ...webgames import get_runner

    action = (getattr(args, "webgame_action", "") or "status").lower()
    value = (getattr(args, "value", "") or "").strip()
    runner = get_runner(_home(context))

    if action == "status":
        s = runner.status()
        ceiling = ("unlimited" if not s["max_slots"]
                   else str(s["max_slots"]))
        cap = ("unlimited" if not s["daily_cap"]
               else f"{s['daily_cap']:,}")
        _emit(args, s,
              f"{'running' if s['running'] else 'idle'} · target "
              f"@{s['target']} · {s['amount']:,} each · slots {s['slots']} "
              f"(ceiling {ceiling}) · daily cap {cap}\n"
              f"created {s['created']} · gifted {s['gifted']} · "
              f"failed {s['failed']} · walls {s['walls']} · "
              f"moved {s['value']:,}")
        return 0
    if action == "start":
        result = runner.start()
        _emit(args, result,
              f"already running ({result['slots']} slots)"
              if result.get("already")
              else f"started {result['slots']} slot(s) → "
                   f"@{result['target']}")
        return 0
    if action == "stop":
        result = runner.stop()
        _emit(args, result, f"stopped {result['slots']} slot(s)")
        return 0
    if action == "provision":
        from ...webgames.driver import ensure_browser
        try:
            ensure_browser()
        except Exception as exc:  # noqa: BLE001 - CLI reports, never traces
            _emit(args, {"error": str(exc)}, f"provision failed: {exc}")
            return 1
        _emit(args, {"provisioned": True}, "browser provisioned")
        return 0
    if action == "target":
        if not value:
            _emit(args, {"target": runner.config.target},
                  f"target is @{runner.config.target}")
            return 0
        runner.config.target = value.lstrip("@")
        runner._stats["target_id"] = ""
        _emit(args, {"target": runner.config.target},
              f"target set to @{runner.config.target}")
        return 0
    if action == "amount":
        try:
            runner.config.amount = max(1, int(value))
        except ValueError:
            _emit(args, {"error": "amount needs a number"},
                  "amount needs a number")
            return 2
        _emit(args, {"amount": runner.config.amount},
              f"amount set to {runner.config.amount:,}")
        return 0
    if action == "slots":
        try:
            wanted = max(1, int(value))
        except ValueError:
            _emit(args, {"error": "slots needs a number 1+"},
                  "slots needs a number 1+")
            return 2
        runner.config.slots = runner.config.slots_allowed(wanted)
        _emit(args, {"slots": runner.config.slots,
                     "max_slots": runner.config.max_slots},
              f"slots set to {runner.config.slots}")
        return 0
    if action == "maxslots":
        try:
            runner.config.max_slots = max(0, int(value))
        except ValueError:
            _emit(args, {"error": "maxslots needs a number, 0 = unlimited"},
                  "maxslots needs a number, 0 = unlimited")
            return 2
        if (runner.config.max_slots
                and runner.config.slots > runner.config.max_slots):
            runner.config.slots = runner.config.max_slots
        ceiling = ("unlimited" if not runner.config.max_slots
                   else runner.config.max_slots)
        _emit(args, {"max_slots": runner.config.max_slots},
              f"slot ceiling set to {ceiling}")
        return 0
    if action == "cap":
        try:
            runner.config.daily_cap = max(0, int(value))
        except ValueError:
            _emit(args, {"error": "cap needs a number, 0 = unlimited"},
                  "cap needs a number, 0 = unlimited")
            return 2
        cap = ("unlimited" if not runner.config.daily_cap
               else f"{runner.config.daily_cap:,}")
        _emit(args, {"daily_cap": runner.config.daily_cap},
              f"daily cap set to {cap}")
        return 0
    _emit(args, {"error": f"unknown action {action!r}"},
          "usage: nm webgame status|start|stop|provision|target|amount|"
          "slots|maxslots|cap [value]")
    return 2
