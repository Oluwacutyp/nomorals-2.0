"""``webgame`` brain tool: autonomous web-game farming for Devon herself.

Same verbs as chat ``/webgame`` and CLI ``nm webgame`` over the same
:class:`~nomorals.webgames.runner.Runner` state — target, amount,
slots, maxslots, cap, start, stop, status, provision, plus the
composed reads home, actions and counters.

Wave 221 parity composition: ``webgame_query`` /
``format_webgame_query`` (in :mod:`nomorals.webgames.query`, so
chat can delegate without a layering cycle) compose the organ
exactly — paged reads creating nothing, setters/start/stop/
provision POST-only at the endpoint, validation before the
runner/store/browser is touched, corrupt state quarantined by
name, symlinked state refused, no path echoed.  This tool
delegates to the same query, legacy dict shapes kept; setters
now persist durably like chat always did (the old tool mutated
config in memory only, so a restart silently reverted it).
"""
from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..webgames.query import (
    WEBGAME_QUERY_ACTIONS, format_webgame_query, run_webgame,
    webgame_is_write, webgame_query)

__all__ = ["WEBGAME_QUERY_ACTIONS", "format_webgame_query",
           "register", "run_webgame", "webgame_is_write",
           "webgame_query"]


def register(registry: Any) -> None:
    """Attach the ``webgame`` tool to a registry."""
    from ..webgames.chat import USAGE

    context = registry.context

    @registry.register(
        "webgame",
        description=(
            "Autonomous web-game farming (Life Sim default): mint "
            "accounts through a browser, qualify them, and gift the "
            "bonus to a target handle. action=status (default) | start "
            "| stop | provision | target | amount | slots | maxslots | "
            "cap | home | actions | counters. slots sets parallel "
            "slots (no hard cap); maxslots sets the slot ceiling, "
            "0 = unlimited; cap sets the daily gift ceiling, "
            "0 = unlimited. value carries the new "
            "target/amount/slots/maxslots/cap; an empty value reads "
            "the target. Setters persist durably; amount/slots 0 "
            "and negative ceilings refuse instead of laundering."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "action": "str — status | start | stop | provision | "
                      "target | amount | slots | maxslots | cap | "
                      "home | actions | counters",
            "value": "str — new target handle, amount, slot count, "
                     "ceiling, or daily cap, depending on action",
        },
    )
    def webgame(*, action: str = "status",
                value: str = "") -> dict[str, Any]:
        out = run_webgame(context, action=action, value=value)
        if str(out.get("error") or "").startswith(
                "unknown webgame action"):
            out = {"error": out.get("error"), "usage": USAGE}
        return out
