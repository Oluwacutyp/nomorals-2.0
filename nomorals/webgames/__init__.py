"""Autonomous web-game farming (Lagos Life default).

The runner mints accounts through a browser, registers them, captures
the app's own save payload, qualifies the account, and gifts the bonus
to the configured target handle.  Everything after the browser steps
runs over plain HTTP with the harvested cookies.

Surfaces (all three drive the same :func:`get_runner` state):

* chat ``/webgame`` — ``target | amount | slots | maxslots | cap |
  start | stop | status | provision`` (``/game`` stays the social
  games engine; this organ never shared that verb);
* brain tool ``webgame`` — the same verbs for Devon herself;
* CLI ``nm webgame`` — the same verbs from a console.
"""
from __future__ import annotations

from .chat import USAGE, handle_game
from .runner import RunConfig, Runner, get_runner

__all__ = ["USAGE", "RunConfig", "Runner", "get_runner", "handle_game"]
