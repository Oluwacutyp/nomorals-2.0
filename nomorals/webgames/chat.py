"""Chat surface for autonomous web-game farming (Life Sim default).

Verbs: target | amount | slots | maxslots | cap | start | stop |
status | provision, plus the composed reads home | actions |
counters.  Delegates to :func:`nomorals.webgames.query.webgame_query`
(wave 221) — the same query the brain tool, CLI and endpoint use,
legacy plain-words shapes kept.  Extra words after a verb refuse
instead of being silently dropped, and a negative cap no longer
launders into unlimited.

NOTE: this is ``/webgame``.  ``/game`` is the social games engine and
shadows nothing here — the two verbs were sharing one name, which is
why this organ was unreachable in chat.
"""
from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger
from .query import webgame_query

_log = get_logger(__name__)
USAGE = """/webgame — autonomous web-game farming (Life Sim default)

  /webgame target <handle>   who the bonus goes to (default death4all)
  /webgame amount <n>        bonus size (default 1,050,000)
  /webgame slots <n>         parallel slots (default 2; no hard cap)
  /webgame maxslots <n>      slot ceiling, 0 = unlimited (default 0)
  /webgame cap <n>           daily gift ceiling, 0 = unlimited (default 0)
  /webgame start | stop | status | provision
  /webgame home | actions | counters
"""

_SETTERS = ("target", "amount", "slots", "maxslots", "cap")
_READS = ("status", "home", "actions", "counters")
_WRITES = ("start", "stop", "provision")


def handle_game(args: str, context: Any) -> str:
    if args is not None and not isinstance(args, str):
        return USAGE
    parts = (args or "").split()
    verb = parts[0].lower().replace("-", "_") if parts else "status"
    rest = parts[1:]
    if verb in ("help", "?"):
        return USAGE
    if verb in _SETTERS:
        if len(rest) > 1:
            return f"usage: /webgame {verb} <value>"
        if not rest:
            if verb != "target":
                # Legacy: a numeric setter with no number is an
                # error in chat, not a read.
                out = webgame_query(verb, value="", context=context)
                return str(out.get("reply") or out.get("error"))
            out = webgame_query(verb, context=context)
            return str(out.get("reply") or out.get("error"))
        out = webgame_query(verb, value=rest[0], context=context)
        return str(out.get("reply") or out.get("error"))
    if verb in _READS or verb in _WRITES:
        if rest:
            return f"usage: /webgame {verb}"
        out = webgame_query(verb, context=context)
        return str(out.get("reply") or out.get("error"))
    return USAGE
