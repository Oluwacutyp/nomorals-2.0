"""``webgame`` brain tool: autonomous web-game farming for Devon herself.

Same verbs as chat ``/webgame`` and CLI ``nm webgame`` over the same
:class:`~nomorals.webgames.runner.Runner` state — target, amount,
slots, maxslots, cap, start, stop, status, provision.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def _home_of(context: Any) -> str:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = getattr(settings, "home", None) if settings is not None else None
    if not home:
        home = getattr(context, "home", None) if context is not None else None
    return str(home) if home else "."


def register(registry: Any) -> None:
    """Attach the ``webgame`` tool to a registry."""
    from ..webgames import get_runner
    from ..webgames.chat import USAGE

    context = registry.context

    @registry.register(
        "webgame",
        description=(
            "Autonomous web-game farming (Lagos Life default): mint "
            "accounts through a browser, qualify them, and gift the "
            "bonus to a target handle. action=status (default) | start "
            "| stop | provision | target | amount | slots | maxslots | "
            "cap. slots sets parallel slots (no hard cap); maxslots "
            "sets the slot ceiling, 0 = unlimited; cap sets the daily "
            "gift ceiling, 0 = unlimited. value carries the new "
            "target/amount/slots/maxslots/cap."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "action": "str — status | start | stop | provision | target | "
                      "amount | slots | maxslots | cap",
            "value": "str — new target handle, amount, slot count, "
                     "ceiling, or daily cap, depending on action",
        },
    )
    def webgame(*, action: str = "status", value: str = "") -> dict[str, Any]:
        runner = get_runner(Path(_home_of(context)))
        act = (action or "status").strip().lower()
        val = (value or "").strip()
        if act == "status":
            return runner.status()
        if act == "start":
            return runner.start()
        if act == "stop":
            return runner.stop()
        if act == "provision":
            from ..webgames.driver import ensure_browser
            ensure_browser()
            return {"provisioned": True}
        if act == "target":
            if not val:
                return {"target": runner.config.target}
            runner.config.target = val.lstrip("@")
            runner._stats["target_id"] = ""
            return {"target": runner.config.target}
        if act == "amount":
            try:
                runner.config.amount = max(1, int(val))
            except ValueError:
                return {"error": "amount needs a number"}
            return {"amount": runner.config.amount}
        if act == "slots":
            try:
                wanted = max(1, int(val))
            except ValueError:
                return {"error": "slots needs a number 1+"}
            runner.config.slots = runner.config.slots_allowed(wanted)
            return {"slots": runner.config.slots,
                    "max_slots": runner.config.max_slots}
        if act == "maxslots":
            try:
                runner.config.max_slots = max(0, int(val))
            except ValueError:
                return {"error": "maxslots needs a number, 0 = unlimited"}
            if (runner.config.max_slots
                    and runner.config.slots > runner.config.max_slots):
                runner.config.slots = runner.config.max_slots
            return {"max_slots": runner.config.max_slots,
                    "slots": runner.config.slots}
        if act == "cap":
            try:
                runner.config.daily_cap = max(0, int(val))
            except ValueError:
                return {"error": "cap needs a number, 0 = unlimited"}
            return {"daily_cap": runner.config.daily_cap}
        return {"error": f"unknown action {act!r}", "usage": USAGE}
