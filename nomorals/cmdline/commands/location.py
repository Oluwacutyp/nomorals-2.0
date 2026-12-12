"""``nm location`` — the location organ from the console.

The console twin of ``/location`` (and the ``location`` brain
tool): the same control, the same stores ``/map fence`` and
``/map share`` use.  Consent-gated primitives, never tracking:
every pin is a location the owner supplied.

* ``nm location`` / ``nm location status`` — consent, fences,
  reminders, live shares
* ``nm location consent [grant|revoke <scope>]``
* ``nm location fence add circle <lat,lon> <radius_m> <label>``
* ``nm location fence add polygon <lat,lon>;<lat,lon>;… <label>``
* ``nm location fence list`` · ``nm location fence remove <id|label>``
* ``nm location remind <fence> <enter|exit> <message>``
* ``nm location reminders`` · ``nm location unremind <id>``
  · ``nm location rearm <id>``
* ``nm location pin <lat,lon>`` — evaluate one supplied update
* ``nm location share start <chat> <minutes> [precision]``
* ``nm location share stop [id]`` · ``nm location share status``
  · ``nm location share decisions [N]``
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_location"]


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _cmd_location(args: argparse.Namespace, context: Any) -> int:
    """``nm location [verb …]``."""
    from ...location.control import control_location

    action = (getattr(args, "location_action", None) or "status").strip()
    rest = list(getattr(args, "location_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    tail = " ".join([action] + rest) if action != "status" else ""
    try:
        text = control_location(tail, context=context)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"location failed: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps({"location": text}, indent=1, default=str))
        return 0
    print(text)
    return 0
