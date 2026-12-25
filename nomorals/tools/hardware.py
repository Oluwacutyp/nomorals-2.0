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

__all__ = ["register", "hardware", "hardware_sync",
           "hardware_query", "format_hardware_query",
           "HARDWARE_QUERY_ACTIONS"]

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

# --- Wave 141: composed parity query ---
HARDWARE_QUERY_ACTIONS = (
    "status", "home", "subsystems", "probe", "kinect", "robot",
    "robots", "serial", "present", "missing")
_HQ_SOURCE = ("hardware organ exactly (hardware/kinect_sync/"
              "robot_sync/_serial_ports); real box state, "
              "missing hardware reported, never faked")
_HQ_SUBSYSTEMS = (
    {"name": "host", "action": "status",
     "does": "OS/release/machine/node of the box Devon runs on"},
    {"name": "kinect", "action": "kinect",
     "does": "Azure Kinect SDK/device probe, no camera start"},
    {"name": "robot", "action": "robots",
     "does": "robot daemons, attached vs simulated, paged"},
    {"name": "serial", "action": "serial",
     "does": "serial ports enumerated, or why they cannot be"},
    {"name": "present", "action": "present",
     "does": "what hardware is present, paged"},
    {"name": "missing", "action": "missing",
     "does": "what hardware is missing + enablement step, paged"},
)


def _hq_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _HQ_SOURCE}


def _hq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def hardware_query(action="status", *, frames=0, limit=20, offset=0,
                   organ=None):
    """Composed surface over the hardware organ exactly; validation
    before any probe/enumeration touch, no second hardware layer.
    Missing SDK/device/bus stays an honest report, never a fake
    reading; driving/recording stay on their own organs."""
    action = str(action or "status").strip().lower()
    if action not in HARDWARE_QUERY_ACTIONS:
        return _hq_err(
            f"unknown hardware action {action!r} — one of "
            f"{', '.join(HARDWARE_QUERY_ACTIONS)}", action=action)
    for n, v in (("limit", limit), ("offset", offset),
                 ("frames", frames)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _hq_err(f"{n} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _hq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if frames < 0:
        return _hq_err("frames must be >= 0", action=action)
    if frames and action != "probe":
        return _hq_err("frames only applies to probe", action=action)
    if organ is not None and not callable(organ):
        return _hq_err("organ must be callable", action=action)
    run = organ or (lambda a, params=None: hardware(a, params=params))
    base = {"ok": True, "action": action,
            "actions": list(HARDWARE_QUERY_ACTIONS),
            "source": _HQ_SOURCE, "write": False}
    try:
        if action in ("home", "subsystems"):
            page, meta = _hq_page([dict(s) for s in _HQ_SUBSYSTEMS],
                                  limit, offset)
            return {**base, "subsystems": page, **meta,
                    "note": "status/probe read the whole box; "
                            "probe frames>0 starts a real capture "
                            "probe; driving stays on robot"}
        if action == "serial":
            serial = _serial_ports()
            page, meta = _hq_page(list(serial.get("ports") or []),
                                  limit, offset)
            return {**base, "available": bool(serial.get("available")),
                    "note": serial.get("note") or "",
                    "ports": page, **meta}
        if action in ("robot", "robots"):
            out = run("robot")
            if not out.get("ok", True):
                return _hq_err(str(out.get("error") or "robot failed"),
                               kind="upstream", action=action)
            robots = list((out.get("robots") or {}).get("robots")
                          or [])
            page, meta = _hq_page(robots, limit, offset)
            return {**base, "host": out.get("host"),
                    "robots": page, **meta}
        if action == "kinect":
            out = run("kinect")
            if not out.get("ok", True):
                return _hq_err(str(out.get("error") or "kinect failed"),
                               kind="upstream", action=action)
            return {**base, "host": out.get("host"),
                    "kinect": out.get("kinect")}
        out = run("probe" if action == "probe" else "status",
                  params={"frames": frames} if action == "probe"
                  else None)
        if not out.get("ok", True):
            return _hq_err(str(out.get("error") or "hardware failed"),
                           kind="upstream", action=action)
        if action in ("present", "missing"):
            rows = list(out.get(action) or [])
            page, meta = _hq_page(rows, limit, offset)
            return {**base, "host": out.get("host"),
                    action: page, "summary": out.get("summary", ""),
                    **meta}
        robots = list((out.get("robots") or {}).get("robots") or [])
        page, meta = _hq_page(robots, limit, offset)
        return {**base, "host": out.get("host"),
                "kinect": out.get("kinect"), "robots": page,
                "serial": out.get("serial"),
                "present": out.get("present") or [],
                "missing": out.get("missing") or [],
                "summary": out.get("summary", ""), **meta}
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _hq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action)


def format_hardware_query(out):
    if not out.get("ok"):
        return f"Hardware: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("home", "subsystems"):
        return "\n".join(f"{s['name']} — {s['does']}"
                         for s in out["subsystems"])
    if a == "serial":
        if not out["ports"]:
            return out.get("note") or "No serial ports found."
        return "\n".join(
            f"{p.get('device')}: {p.get('description') or ''}".rstrip()
            for p in out["ports"])
    if a in ("robot", "robots"):
        if not out["robots"]:
            return "No robot daemons yet."
        return "\n".join(
            f"{r.get('name') or r.get('node') or 'robot'}"
            f"{' (simulated)' if r.get('simulated', True) else ''}"
            for r in out["robots"])
    if a == "kinect":
        k = out.get("kinect") or {}
        if k.get("sdk_present") and k.get("device_count"):
            return f"Kinect: {k['device_count']} device(s)."
        return "Kinect missing" + (
            f" — {k['sdk_error']}" if k.get("sdk_error") else ".")
    if a in ("present", "missing"):
        rows = out.get(a) or []
        return "\n".join(rows) or f"Nothing {a}."
    return out.get("summary") or "Hardware status read."
