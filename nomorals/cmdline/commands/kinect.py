"""``nm kinect`` — the Azure Kinect probe from the console.

First-class Kinect surface: the record/playback half already lives
under ``nm mocap kinect``; this is the probe half — SDK, devices,
calibration, frames. A missing SDK or device is a report with exit
code 0 (the probe ran; the hardware is what is missing), never a
traceback and never a fake reading.

Wave 214: delegates to ``kinect_query`` — the same composed organ
the brain tool, ``/kinect`` chat verb and ``/v1/devon/kinect``
endpoint drive — legacy shapes and exit codes kept, plus the
paged plain-words reads (devices/device/enums/enum/config/
libraries/attribution/home/actions).
"""

from __future__ import annotations

__all__ = [
    "_cmd_kinect",
]

import argparse
import json
import sys
from typing import Any

_ACTIONS = ("status", "home", "actions", "info", "devices",
            "device", "enums", "enum", "config", "libraries",
            "parity", "attribution", "probe")


def _cmd_kinect(args: argparse.Namespace, context: Any) -> int:
    """``nm kinect probe|status|info|parity|... [--json]``."""
    from ...tools.kinect import kinect_query

    action = (getattr(args, "kinect_action", None)
              or "status")
    if not isinstance(action, str):
        print("usage: nm kinect probe [--frames N] | status | "
              "info | parity | devices | device N | enums | "
              "enum NAME | config | libraries | attribution | "
              "home | actions", file=sys.stderr)
        return 2
    action = action.lower()
    if action not in _ACTIONS:
        print("usage: nm kinect probe [--frames N] | status | "
              "info | parity | devices | device N | enums | "
              "enum NAME | config | libraries | attribution | "
              "home | actions", file=sys.stderr)
        return 2
    as_json = bool(getattr(args, "json", False))
    arg = getattr(args, "kinect_arg", None)
    kwargs: dict[str, Any] = {"context": context, "limit": 100}
    if action == "probe":
        frames = getattr(args, "frames", None)
        kwargs["frames"] = frames if frames is not None else 0
        timeout = getattr(args, "timeout_ms", None)
        if timeout is not None:
            kwargs["timeout_ms"] = timeout
    elif getattr(args, "frames", None):
        # --frames on a read refuses instead of being ignored.
        kwargs["frames"] = getattr(args, "frames")
    if action == "enum":
        kwargs["name"] = arg or ""
    elif action == "device":
        try:
            kwargs["index"] = int(arg) if arg is not None else None
        except (TypeError, ValueError):
            print("kinect: the device index must be a whole "
                  "number", file=sys.stderr)
            return 2
    elif arg:
        kwargs["query"] = str(arg)
    result = kinect_query(action, **kwargs)
    if as_json:
        print(json.dumps(result, indent=2, default=str))
        if action in ("status", "info", "probe"):
            # Legacy JSON exit: 0 only when the SDK loaded
            # (the report itself is in the JSON either way).
            return 0 if (result.get("ok")
                         and result.get("sdk_present")
                         and not result.get("error")) else 1
        return 0 if result.get("ok") else (
            2 if result.get("error_kind") == "bad_input" else 1)
    if not result.get("ok"):
        print(result.get("reply") or "kinect: failed",
              file=sys.stderr)
        return 2 if result.get("error_kind") == "bad_input" else 1
    if action == "parity":
        print(result["reply"])
        return 0 if result.get("parity_ok") else 1
    if action == "attribution":
        print(result["reply"])
        return 0 if result.get("attribution_ok") else 1
    if action == "info":
        print(_render_info(result))
        return 0
    print(result.get("reply") or _render_info(result))
    return 0  # a missing SDK/device is a report, not a failure


def _render_info(result: dict[str, Any]) -> str:
    lines = ["kinect:"]
    lines.append(
        "  SDK: " + ("found (" + str(result.get("sdk_path")) + ")"
                     if result.get("sdk_present")
                     else "NOT installed — "
                     + str(result.get("sdk_error"))))
    lines.append(
        "  record library: "
        + ("found" if result.get("record_sdk_present")
           else "not found — recording/playback unavailable"))
    lines.append(f"  devices: {result.get('device_count', 0)} connected")
    note = result.get("note") or ""
    if note:
        lines.append(f"  {note}")
    return "\n".join(lines)
