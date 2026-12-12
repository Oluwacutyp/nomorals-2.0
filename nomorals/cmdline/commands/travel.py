"""``nm travel`` — the whole travel organ from the console.

The console twin of the ``travel`` brain tool (chat keeps
``/flight``, ``/trip``, ``/gtrip`` and ``/travelclient`` over the
same stores):

* ``nm travel`` / ``nm travel status`` — watchers, trips, clients,
  airports
* ``nm travel watch add <ORIGIN> <DEST> <YYYY-MM-DD> [target <kobo>]
  [threshold <pct>] [notify <drop|rise|any>]``
* ``nm travel watches`` · ``nm travel unwatch <id>``
  · ``nm travel check [id]`` · ``nm travel history <id> [days]``
  · ``nm travel forecast <id>`` · ``nm travel grid <ORIGIN> <DEST>
  <date> [days]``
* ``nm travel trip list`` · ``nm travel trip <id>``
  · ``nm travel trip add <text>`` · ``nm travel trip
  status|timeline|conflicts|packing|ics|docs|delete <id>``
* ``nm travel visa <ORIGIN> <DEST> <PASSPORT>``
  · ``nm travel visa <trip_id> <passport>``
* ``nm travel airports`` · ``nm travel airports <IATA>``
  · ``nm travel airports refresh``
* ``nm travel client list`` · ``nm travel client create <name>``
  · ``nm travel client ask <id> <q>`` · ``nm travel client
  knowledge <id> <title> | <text>`` · ``nm travel client spend
  <id>`` · ``nm travel client onboard <id>`` · ``nm travel client
  templates`` · ``nm travel client template <kind> [name]``
  · ``nm travel client escalate <text>``
* ``nm travel gtrip <…> --group <platform:chat_id>`` — group trips
  need a group key on the console (``/gtrip`` in the group itself
  needs none)

Prices are advisory — a fare check that finds no provider says so
instead of inventing a price.  Visa answers come from the curated
table only; an unknown route stays unknown, never guessed.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_travel"]


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _cmd_travel(args: argparse.Namespace, context: Any) -> int:
    """``nm travel [verb …]``."""
    from ...travel.control import control_travel

    action = (getattr(args, "travel_action", None) or "status").strip()
    rest = list(getattr(args, "travel_rest", None) or [])
    group = (getattr(args, "group", None) or "").strip() or None
    as_json = bool(getattr(args, "json", False))
    tail = " ".join([action] + rest) if action != "status" else ""
    try:
        text = control_travel(tail, context=context, group=group)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"travel failed: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps({"travel": text}, indent=1, default=str))
        return 0
    print(text)
    return 0
