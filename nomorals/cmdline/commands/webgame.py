"""``nm webgame`` — autonomous web-game farming (Life Sim default).

Same verbs as chat ``/webgame`` and the ``webgame`` brain tool, over
the same runner state, delegating to the composed ``webgame_query``
(wave 221) with legacy JSON shapes and exit codes kept:

* ``nm webgame status`` — running/idle, target, slots, counters
* ``nm webgame start | stop | provision``
* ``nm webgame target <handle> | amount <n> | slots <n>``
* ``nm webgame maxslots <n>`` — slot ceiling, 0 = unlimited
* ``nm webgame cap <n>`` — daily gift ceiling, 0 = unlimited
* ``nm webgame home | actions | counters [--limit N --offset N]``

Setters persist durably (the old CLI mutated config in memory
only); amount/slots 0 and negative ceilings refuse instead of
laundering to 1/unlimited.
"""
from __future__ import annotations

__all__ = [
    "_cmd_webgame",
]

import argparse
from typing import Any

from ..emit import _emit


def _cmd_webgame(args: argparse.Namespace, context: Any) -> int:
    """``nm webgame`` — drive the web-game runner from a console."""
    from ...tools.webgames import run_webgame

    action = getattr(args, "webgame_action", "") or "status"
    value = getattr(args, "value", "")
    if value is None:
        value = ""
    limit = getattr(args, "webgame_limit", None)
    offset = getattr(args, "webgame_offset", None)
    out = run_webgame(
        context, action=action, value=value,
        limit=100000 if limit is None else limit,
        offset=0 if offset is None else offset)
    reply = str(out.get("reply") or out.get("error")
                or "webgame failed")
    if out.get("error"):
        if str(out["error"]).startswith("unknown webgame action"):
            reply = ("usage: nm webgame status|start|stop|provision|"
                     "target|amount|slots|maxslots|cap|home|actions|"
                     "counters [value]")
        _emit(args, {"error": out["error"]}, reply)
        return 2 if out.get("error_kind") in (
            "bad_input", "not_found") else 1
    legacy = {k: v for k, v in out.items() if k != "reply"}
    _emit(args, legacy, reply)
    return 0
