"""Chat surface for autonomous web-game farming (Lagos Life default).

Verbs: target | amount | slots | maxslots | cap | start | stop |
status | provision.  Nothing else is configurable by design.

The slot count is no longer hard-clamped: ``maxslots`` sets the
ceiling (0 = unlimited, the default) and ``slots`` clamps to it when
one is set.  ``cap`` sets the daily gift ceiling (0 = unlimited).

NOTE: this is ``/webgame``.  ``/game`` is the social games engine and
shadows nothing here — the two verbs were sharing one name, which is
why this organ was unreachable in chat.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .runner import RunConfig, get_runner

_log = get_logger(__name__)
USAGE = """/webgame — autonomous web-game farming (Lagos Life default)

  /webgame target <handle>   who the bonus goes to (default death4all)
  /webgame amount <n>        bonus size (default 1,050,000)
  /webgame slots <n>         parallel slots (default 2; no hard cap)
  /webgame maxslots <n>      slot ceiling, 0 = unlimited (default 0)
  /webgame cap <n>           daily gift ceiling, 0 = unlimited (default 0)
  /webgame start | stop | status | provision
"""


def handle_game(args: str, context: Any) -> str:
    home = Path(getattr(context, "home", ".") or ".")
    runner = get_runner(home)
    parts = (args or "").split()
    verb = parts[0].lower() if parts else "status"
    rest = parts[1:]

    if verb in ("help", "?"):
        return USAGE
    if verb == "target":
        if not rest:
            return f"target is {runner.config.target}"
        handle = rest[0].lstrip("@").strip()
        if not handle:
            return "target needs a handle"
        runner.configure(target=handle)
        return f"target set to @{runner.config.target}"
    if verb == "amount":
        try:
            runner.configure(amount=int(rest[0].replace(",", "")))
        except (IndexError, ValueError):
            return "amount needs a number"
        return f"amount set to {runner.config.amount:,}"
    if verb == "slots":
        try:
            wanted = max(1, int(rest[0]))
        except (IndexError, ValueError):
            return "slots needs a number 1+"
        allowed = runner.config.slots_allowed(wanted)
        runner.configure(slots=allowed)
        if allowed != wanted:
            return (f"slots set to {allowed} (ceiling maxslots="
                    f"{runner.config.max_slots}; /webgame maxslots 0 "
                    f"removes it)")
        return f"slots set to {allowed}"
    if verb == "maxslots":
        try:
            ceiling = max(0, int(rest[0]))
        except (IndexError, ValueError):
            return "maxslots needs a number, 0 = unlimited"
        runner.configure(max_slots=ceiling)
        return ("slot ceiling set to "
                f"{'unlimited' if not ceiling else ceiling}")
    if verb == "cap":
        try:
            runner.configure(daily_cap=int(rest[0].replace(",", "")))
        except (IndexError, ValueError):
            return "cap needs a number, 0 = unlimited"
        return ("daily cap set to "
                f"{'unlimited' if not runner.config.daily_cap
                   else f'{runner.config.daily_cap:,}'}")
    if verb == "provision":
        from .driver import ensure_browser
        try:
            ensure_browser()
        except Exception as exc:  # noqa: BLE001 - report, never crash chat
            return f"provision failed: {type(exc).__name__}: {exc}"
        return "browser provisioned"
    if verb == "start":
        result = runner.start()
        return (f"already running ({result['slots']} slots)"
                if result.get("already") else
                f"started {result['slots']} slot(s) → @{result['target']}")
    if verb == "stop":
        return f"stopped {runner.stop()['slots']} slot(s)"
    if verb == "status":
        s = runner.status()
        ceiling = ("unlimited" if not s["max_slots"]
                   else str(s["max_slots"]))
        cap = ("unlimited" if not s["daily_cap"]
               else f"{s['daily_cap']:,}")
        return (f"{'running' if s['running'] else 'idle'} · target "
                f"@{s['target']} · {s['amount']:,} each · slots {s['slots']} "
                f"(ceiling {ceiling}) · daily cap {cap}\n"
                f"created {s['created']} · gifted {s['gifted']} · "
                f"failed {s['failed']} · walls {s['walls']} · "
                f"moved {s['value']:,}")
    return USAGE
