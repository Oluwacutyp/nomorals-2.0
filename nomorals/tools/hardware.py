"""Hardware: the whole box, as one brain tool.

Slice 5 (census #4): Kinect had a first-class probe and the robot
daemon had its own tool, but Devon had no single answer to "what
hardware do I have?" — and no surface that says, in one place, what
is present vs missing on the box she is running on. This tool is
that surface: it aggregates the Kinect probe, the robot daemons and
the host's serial ports, and reports each half honestly. Nothing
here is simulated and nothing is faked: a missing SDK, an empty
robot list and an un-enumerable serial bus are all reports, with
the install/enablement step named where one exists.

Read-only: status/probe never start a motor or open a camera beyond
what the Kinect probe itself does with ``frames=0`` (status) — pass
``params.frames`` to ``probe`` for a real capture probe. Driving
stays on the ``robot`` tool; recording/playback stays on
``nm mocap kinect``.
"""

from __future__ import annotations

import platform
from typing import Any

from ..core.policy import Capability

__all__ = ["register", "hardware", "hardware_sync"]

_ACTIONS = ("status", "probe", "kinect", "robot")


def _serial_ports() -> dict[str, Any]:
    """Enumerate serial ports, or say honestly why that is impossible."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return {"available": False, "ports": [],
                "note": "pyserial is not installed — serial ports "
                        "cannot be enumerated on this box "
                        "(pip install pyserial)."}
    try:
        ports = [{"device": p.device,
                  "description": p.description}
                 for p in list_ports.comports()]
    except Exception as exc:  # noqa: BLE001 — enumeration is best-effort
        return {"available": False, "ports": [],
                "note": f"serial enumeration failed: {exc}"}
    return {"available": True, "ports": ports,
            "note": "" if ports else "no serial ports found"}


def hardware(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The hardware family, as a plain function (sync)."""
    from .kinect import kinect_sync
    from .robot import robot_sync

    action = (action or "status").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown hardware action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    params = dict(kwargs.get("params") or {})
    frames = int(params.get("frames") or 0) if action == "probe" else 0
    out: dict[str, Any] = {
        "ok": True,
        "host": {"system": platform.system(),
                 "release": platform.release(),
                 "machine": platform.machine(),
                 "node": platform.node()},
    }
    if action in ("status", "probe", "kinect"):
        kinect = kinect_sync(
            "probe" if action == "probe" else "status",
            params={"frames": frames} if action == "probe" else None)
        out["kinect"] = kinect
    if action in ("status", "probe", "robot"):
        robots = robot_sync(action="list")
        out["robots"] = robots
    if action in ("status", "probe"):
        out["serial"] = _serial_ports()
        kinect = out.get("kinect") or {}
        robot_list = (out.get("robots") or {}).get("robots", [])
        present: list[str] = []
        missing: list[str] = []
        if kinect.get("sdk_present") and kinect.get("device_count"):
            present.append(
                f"Kinect: {kinect['device_count']} device(s)")
        else:
            missing.append("Kinect SDK/device"
                           + (" — " + str(kinect.get("sdk_error") or "")
                              if kinect.get("sdk_error") else ""))
        if robot_list:
            attached = [r for r in robot_list
                        if not r.get("simulated", True)]
            present.append(f"robots: {len(robot_list)} daemon(s)"
                           + (f" ({len(attached)} attached)"
                              if attached else " (all simulated)"))
        else:
            missing.append("robot daemons (none created yet)")
        serial = out["serial"]
        if serial.get("ports"):
            present.append(
                f"serial: {len(serial['ports'])} port(s)")
        else:
            missing.append("serial ports ("
                           + (serial.get("note") or "none found") + ")")
        out["present"] = present
        out["missing"] = missing
        out["summary"] = (
            ("present: " + "; ".join(present) + ". " if present else "")
            + ("missing: " + "; ".join(missing) + "." if missing else ""))
    return out


def hardware_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return hardware(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the hardware family to a registry."""
    @registry.register(
        "hardware",
        description=(
            "The box Devon is running on — what hardware is present "
            "vs missing, in one call. Actions: status=<Kinect probe "
            "(no cameras) + robot daemons + serial ports + host>; "
            "probe=<same, with a real Kinect capture probe, "
            "params=<{frames}>>; kinect=<Kinect probe only>; "
            "robot=<robot daemons only>. A missing SDK, device or "
            "bus is a report (present/missing lists), never a fake "
            "reading. (The /hardware chat command and `nm hardware` "
            "CLI drive the same probe.)"
        ),
        capability=Capability.SYS_CONFIG,
        result_protocol="dict_ok",
    )
    def hardware_tool(action: str = "status",
                      params: dict | None = None) -> dict[str, Any]:
        return hardware_sync(action, params=params)
