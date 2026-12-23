"""``nm hardware`` — the whole box from the console.

Thin CLI over the ``hardware`` brain tool
(:func:`nomorals.tools.hardware.hardware_sync`): Kinect probe,
robot daemons, serial ports and host, present vs missing. A missing
SDK or device is a report with exit code 0 (the probe ran; the
hardware is what is missing), never a traceback and never a fake
reading.
"""

from __future__ import annotations

__all__ = [
    "_cmd_hardware",
]

import argparse
import json
import sys
from typing import Any


def _cmd_hardware(args: argparse.Namespace, context: Any) -> int:
    """``nm hardware status|probe|kinect|robot [--frames N] [--json]``."""
    from ...tools.hardware import hardware_sync

    action = (getattr(args, "hardware_action", None) or "status").lower()
    as_json = bool(getattr(args, "json", False))
    if action not in ("status", "probe", "kinect", "robot"):
        print("usage: nm hardware status | probe [--frames N] | "
              "kinect | robot [--json]", file=sys.stderr)
        return 2
    result = hardware_sync(
        action,
        params={"frames": int(getattr(args, "frames", 0) or 0)}
        if action == "probe" else None)
    if as_json:
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("ok") else 1
    lines = []
    host = result.get("host") or {}
    lines.append("hardware on "
                 f"{host.get('system', '?')} {host.get('release', '')} "
                 f"({host.get('machine', '?')})"
                 + (f" — {host.get('node', '')}" if host.get("node") else ""))
    if "kinect" in result:
        k = result["kinect"]
        lines.append("  Kinect: "
                     + (f"{k.get('device_count', 0)} device(s)"
                        if k.get("sdk_present") and k.get("device_count")
                        else "not present — "
                        + str(k.get("sdk_error") or "no device")))
    if "robots" in result:
        robots = (result["robots"] or {}).get("robots", [])
        lines.append(f"  robots: {len(robots)} daemon(s)"
                     + (" (all simulated — no hardware attached)"
                        if robots and all(r.get("simulated", True)
                                          for r in robots)
                        else (" (attached hardware)"
                              if any(not r.get("simulated", True)
                                     for r in robots)
                              else " (none created yet)")))
    if "serial" in result:
        serial = result["serial"]
        ports = serial.get("ports") or []
        lines.append("  serial: "
                     + (f"{len(ports)} port(s): "
                        + ", ".join(p["device"] for p in ports)
                        if ports else (serial.get("note") or "none found")))
    summary = result.get("summary") or ""
    if summary:
        lines.append(summary)
    print("\n".join(lines))
    return 0
