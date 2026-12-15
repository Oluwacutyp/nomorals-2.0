"""Kinect: the Azure Kinect depth sensor, as a brain tool.

A thin surface over :mod:`nomorals.hardware.kinect` — the organ owns
the bindings, the probe and the record/playback paths; the tool only
routes arguments and shapes the reply. Every answer is honest about
hardware: a missing SDK or a missing device is a report (``ok`` stays
meaningful, ``sdk_present``/``device_count`` say it plainly), never a
fake reading and never a silent skip.

Actions: probe=<full end-to-end probe, params=<{frames, timeout_ms}>>;
status=<probe without starting the cameras>; info=<SDK paths, enums,
record/playback availability, without touching a device>; parity=<the
binding parity check over the vendored headers>.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..hardware.kinect import probe as _probe
from ..hardware.kinect import run_parity

__all__ = ["register", "kinect", "kinect_sync"]

_ACTIONS = ("probe", "status", "info", "parity")


def _params(params: dict | None) -> dict:
    return dict(params or {})


def kinect(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The Kinect family, as a plain function (sync — the probe is sync)."""
    action = (action or "status").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown kinect action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    args = _params(kwargs.get("params"))
    if action in ("probe", "status"):
        frames = int(args.get("frames") or 0) if action == "probe" else 0
        timeout_ms = int(args.get("timeout_ms") or 1000)
        report = _probe(frames=frames, timeout_ms=timeout_ms)
        out = report.as_dict()
        out["ok"] = report.ok
        out["summary"] = report.summary()
        out["simulated"] = False
        out["hardware"] = "kinect"
        if not report.ok:
            # The dict_ok translation at the registry boundary turns
            # {"ok": False} into an Err carrying the dict's "error"
            # — without it Devon only ever sees the generic "the
            # tool reported failure" and the honest report is lost.
            # The summary IS the report (SDK missing / no device).
            out["error"] = report.summary()
        return out
    if action == "info":
        report = _probe(frames=0, timeout_ms=200)
        note = ("No Azure Kinect device connected — plug one in "
                "and probe again." if report.sdk_present
                and not report.devices else
                ("No Kinect SDK installed — install the Azure "
                 "Kinect Sensor SDK to use a device."
                 if not report.sdk_present else ""))
        out = {
            "ok": report.ok,
            "sdk_present": report.sdk_present,
            "sdk_path": report.sdk_path,
            "sdk_error": report.sdk_error,
            "record_sdk_present": report.record_sdk_present,
            "record_sdk_path": report.record_sdk_path,
            "record_sdk_error": report.record_sdk_error,
            "device_count": report.device_count,
            "devices": report.devices,
            "simulated": False,
            "hardware": "kinect",
            "note": note,
        }
        if not report.ok:
            out["error"] = report.summary()
        return out
    # parity: binding parity over the vendored headers (no device needed).
    result = run_parity()
    if isinstance(result, dict):
        out = dict(result)
        out["ok"] = not result.get("failures")
        return out
    return {"ok": True, "parity": result}


def kinect_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return kinect(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the Kinect family to a registry."""
    @registry.register(
        "kinect",
        description=(
            "The Azure Kinect depth sensor — probe it, read its "
            "calibration and capture frames. Actions: probe=<full "
            "end-to-end probe, params=<{frames, timeout_ms}>>; "
            "status=<probe without starting the cameras>; info=<SDK "
            "paths, record/playback availability and device count, "
            "no camera start>; parity=<binding parity check, no "
            "device needed>. A missing SDK or device is reported "
            "honestly (sdk_present/device_count) — never a fake "
            "reading. (The /kinect chat command and `nm kinect` CLI "
            "drive the same probe.)"
        ),
        capability=Capability.SYS_CONFIG,
        # Slice 5: dict_ok so a missing SDK/device reaches Devon as
        # the honest report (sdk_present/device_count/error), not the
        # registry's generic "the tool reported failure".
        result_protocol="dict_ok",
    )
    def kinect_tool(action: str = "status",
                    params: dict | None = None) -> dict[str, Any]:
        return kinect_sync(action, params=params)
