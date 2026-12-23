"""``nm kinect`` — the Azure Kinect probe from the console.

First-class Kinect surface: the record/playback half already lives
under ``nm mocap kinect``; this is the probe half — SDK, devices,
calibration, frames. A missing SDK or device is a report with exit
code 0 (the probe ran; the hardware is what is missing), never a
traceback and never a fake reading.
"""

from __future__ import annotations

__all__ = [
    "_cmd_kinect",
]

import argparse
import json
import sys
from typing import Any


def _cmd_kinect(args: argparse.Namespace, context: Any) -> int:
    """``nm kinect probe|status|info|parity [--json]``."""
    from ...tools.kinect import kinect_sync

    action = (getattr(args, "kinect_action", None) or "status").lower()
    as_json = bool(getattr(args, "json", False))
    if action == "probe":
        result = kinect_sync(
            action="probe",
            params={"frames": int(getattr(args, "frames", 0) or 0)})
    elif action in ("status", "info", "parity"):
        result = kinect_sync(action=action)
    else:
        print("usage: nm kinect probe [--frames N] | status | info | parity",
              file=sys.stderr)
        return 2
    if as_json:
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("ok") else 1
    if action == "parity":
        if not result.get("ok"):
            print("kinect parity: FAILED — "
                  + ", ".join(result.get("failed", [])))
            return 1
        print(f"kinect parity: OK — {result.get('passed', 0)} of "
              f"{result.get('total', 0)} cases passed"
              + (f", {len(result.get('skipped', []))} skipped"
                 if result.get("skipped") else ""))
        return 0
    print(result.get("summary") or _render_info(result))
    return 0  # a missing SDK/device is a report, not a failure


def _render_info(result: dict[str, Any]) -> str:
    lines = ["kinect:"]
    lines.append(
        "  SDK: " + ("found (" + str(result.get("sdk_path")) + ")"
                     if result.get("sdk_present")
                     else "NOT installed — " + str(result.get("sdk_error"))))
    lines.append(
        "  record library: "
        + ("found" if result.get("record_sdk_present")
           else "not found — recording/playback unavailable"))
    lines.append(f"  devices: {result.get('device_count', 0)} connected")
    note = result.get("note") or ""
    if note:
        lines.append(f"  {note}")
    return "\n".join(lines)
