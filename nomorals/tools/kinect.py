"""Kinect: the Azure Kinect depth sensor, as a brain tool.

A thin surface over :mod:`nomorals.hardware.kinect` — the organ
owns the bindings, the probe and the record/playback paths; the
tool only routes arguments and shapes the reply. Every answer is
honest about hardware: a missing SDK or a missing device is a
report (``ok`` stays meaningful, ``sdk_present``/``device_count``
say it plainly), never a fake reading and never a silent skip.

Actions: probe=<full end-to-end probe, params=<{frames,
timeout_ms}>>; status=<probe without starting the cameras>;
info=<SDK paths, enums, record/playback availability, without
touching a device>; parity=<the binding parity check over the
vendored headers>.

Wave 214 parity composition: ``kinect_query`` composes the same
organ exactly — no second probe, binding table or parity runner
— behind status/home/actions/info/devices/device/enums/enum/
config/libraries/parity/attribution reads (paged, creating
nothing) and probe (POST-only, so a frame count and a capture
timeout never ride a query string and cameras never start from
a GET). A missing SDK/device is a successful report
(``sdk_present``/``device_count`` say it plainly), never a fake
reading; the brain tool, ``nm kinect`` CLI and ``/kinect`` chat
verb delegate to the same query, legacy shapes kept (their
``ok`` still means the SDK loaded / parity passed).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..hardware.kinect import probe as _probe
from ..hardware.kinect import run_parity, verify_attribution
from ..hardware.kinect.bindings import SONAMES
from ..hardware.kinect.device import DeviceConfig
from ..hardware.kinect.enums import (
    COLOR_RESOLUTION_DIMS,
    DEPTH_MODE_DIMS,
    BufferResult,
    CalibrationModelType,
    CalibrationType,
    ColorControlCommand,
    ColorControlMode,
    ColorResolution,
    DepthMode,
    FirmwareBuild,
    FirmwareSignature,
    Fps,
    ImageFormat,
    InterpolationType,
    LogLevel,
    Result,
    WaitResult,
    WiredSyncMode,
    bytes_per_pixel,
)
from ..hardware.kinect.record import RECORD_SONAMES

__all__ = [
    "KINECT_QUERY_ACTIONS",
    "format_kinect_query",
    "kinect",
    "kinect_is_write",
    "kinect_query",
    "kinect_sync",
    "register",
]

KINECT_QUERY_ACTIONS = (
    "status", "home", "actions", "info", "devices", "device",
    "enums", "enum", "config", "libraries", "parity",
    "attribution", "probe")
_KN_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "devices", "show": "device",
               "libs": "libraries", "settings": "config",
               "check": "parity", "verify": "attribution",
               "capture": "probe"}
_KN_WRITE_ACTIONS = frozenset(("probe",))
_KN_SOURCE = (
    "Devon kinect organ (nomorals.hardware.kinect — ctypes "
    "bindings over libk4a/libk4arecord, the probe, the enum "
    "mirrors pinned to the vendored SDK headers, the parity "
    "runner and the attribution record; provenance the "
    "owner's own sensor and SDK, a missing SDK or device "
    "reported by name, never a fake reading)")
_KN_RELEVANCE = {
    "query": ("actions", "devices", "enums", "enum", "config",
              "libraries", "parity", "attribution"),
    "name": ("enum",),
    "index": ("device",),
    "frames": ("probe",),
    "timeout_ms": ("probe",),
}
_ENUM_FAMILIES = {
    "result": Result,
    "buffer_result": BufferResult,
    "wait_result": WaitResult,
    "log_level": LogLevel,
    "depth_mode": DepthMode,
    "color_resolution": ColorResolution,
    "image_format": ImageFormat,
    "fps": Fps,
    "wired_sync_mode": WiredSyncMode,
    "calibration_type": CalibrationType,
    "calibration_model_type": CalibrationModelType,
    "color_control_command": ColorControlCommand,
    "color_control_mode": ColorControlMode,
    "firmware_build": FirmwareBuild,
    "firmware_signature": FirmwareSignature,
    "interpolation_type": InterpolationType,
}
_ENUM_ALIASES = {"depth": "depth_mode", "color": "color_resolution",
                 "resolution": "color_resolution",
                 "format": "image_format",
                 "sync": "wired_sync_mode",
                 "calibration": "calibration_type"}


def kinect_is_write(action: Any) -> bool:
    """True when the action starts cameras / carries capture
    parameters (POST-only): probe."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _KN_ALIASES.get(act, act) in _KN_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home))
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then ~/.nomorals (via the shared home_dir seam).
    A blank NM_HOME is no home at all, never a relative
    folder named spaces (wave 214 blank-NM_HOME fix)."""
    from ..core.failure_store import home_dir

    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return str(home_dir(os.fspath(home).strip()))
    from_context = _home_from_context(context)
    if from_context:
        return str(home_dir(from_context))
    env = (os.environ.get("NM_HOME") or "").strip()
    if env:
        return str(home_dir(env))
    return str(home_dir("~/.nomorals"))


def _kn_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _KN_SOURCE, **extra}
    out["reply"] = format_kinect_query(out)
    return out


def _kn_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scrub_paths(text: Any) -> str:
    """Organ messages are path-free by construction now; this
    is the belt to that braces for parity/attribution reasons,
    which can carry repo-relative paths — a query reply never
    echoes the owner's home or repo root back."""
    out = str(text or "")
    for prefix in (str(Path.home()), os.getcwd()):
        if prefix and prefix != "/":
            out = out.replace(prefix + "/", "").replace(
                prefix, "that path")
    return out


def _note(report: Any) -> str:
    if report.sdk_present and not report.devices:
        return ("No Azure Kinect device connected — plug one "
                "in and probe again.")
    if not report.sdk_present:
        return ("No Kinect SDK installed — install the Azure "
                "Kinect Sensor SDK to use a device.")
    return ""


def _report_rows(report: Any) -> dict[str, Any]:
    """The probe report as plain data, paths scrubbed of the
    owner's home (an SDK under ~/... is still just named)."""
    out = report.as_dict()
    for key in ("sdk_path", "record_sdk_path"):
        if out.get(key):
            out[key] = _scrub_paths(out[key])
    for key in ("sdk_error", "record_sdk_error", "error"):
        if out.get(key):
            out[key] = _scrub_paths(out[key])
    out["summary"] = _scrub_paths(report.summary())
    out["note"] = _note(report)
    out["simulated"] = False
    out["hardware"] = "kinect"
    return out


def _enum_value_row(family: str, member: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"name": member.name,
                           "value": int(member)}
    if family == "depth_mode":
        row["width"], row["height"] = DEPTH_MODE_DIMS[member]
    elif family == "color_resolution":
        row["width"], row["height"] = (
            COLOR_RESOLUTION_DIMS[member])
    elif family == "fps":
        row["hz"] = member.hz
    elif family == "image_format":
        row["bytes_per_pixel"] = bytes_per_pixel(member)
    return row


def _config_rows() -> list[dict[str, Any]]:
    default, off = DeviceConfig(), DeviceConfig.disable_all()

    def shape(value: Any) -> Any:
        return value.name if hasattr(value, "name") else value

    return [{"field": fname,
             "default": shape(getattr(default, fname)),
             "disable_all": shape(getattr(off, fname))}
            for fname in (
                "color_format", "color_resolution", "depth_mode",
                "camera_fps", "synchronized_images_only",
                "depth_delay_off_color_usec", "wired_sync_mode",
                "subordinate_delay_off_master_usec",
                "disable_streaming_indicator")]


def kinect_query(action: str = "status", *, query: str = "",
                 name: str = "", index: Any = None,
                 frames: Any = None, timeout_ms: Any = None,
                 limit: Any = 20, offset: Any = 0,
                 home: Any = None,
                 context: Any = None) -> dict[str, Any]:
    """Compose the kinect organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat
    or skip. Validation runs before any library, device or
    file is touched; reads create nothing and never start
    the cameras (probe is the one write, POST-only)."""
    if action is not None and not isinstance(action, str):
        return _kn_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _KN_ALIASES.get(raw, raw)
    if action not in KINECT_QUERY_ACTIONS:
        return _kn_err(
            "unknown kinect action — one of "
            f"{', '.join(KINECT_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _kn_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _kn_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _kn_err("home must be a non-blank path",
                       action=action)
    fields = {"query": query, "name": name, "index": index,
              "frames": frames, "timeout_ms": timeout_ms}
    for fname in ("query", "name"):
        value = fields[fname]
        if value is not None and not isinstance(value, str):
            return _kn_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    for fname in ("index", "frames", "timeout_ms"):
        value = fields[fname]
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, int)):
            return _kn_err(f"{fname} must be an integer",
                           action=action)
    # Silent-ignore fix: a field that does not belong to the
    # action refuses instead of being quietly dropped.
    for fname, actions in _KN_RELEVANCE.items():
        value = fields[fname]
        present = value not in (None, "")
        if present and action not in actions:
            return _kn_err(
                f"{fname} does not belong to kinect {action}",
                action=action)
    if action == "device" and index is None:
        return _kn_err("device needs an index (0 is the first "
                       "device)", action=action)
    if index is not None and index < 0:
        return _kn_err("index must be >= 0", action=action)
    if frames is not None and not 0 <= frames <= 100000:
        return _kn_err("frames must be between 0 and 100000",
                       action=action)
    if timeout_ms is not None and not 1 <= timeout_ms <= 3600000:
        # timeout 0 is refused, never widened to the default.
        return _kn_err("timeout_ms must be between 1 and "
                       "3600000", action=action)
    if action == "enum":
        family = _ENUM_ALIASES.get(
            fields["name"].lower().replace("-", "_"),
            fields["name"].lower().replace("-", "_"))
        if family not in _ENUM_FAMILIES:
            return _kn_err(
                "unknown enum family — one of "
                f"{', '.join(_ENUM_FAMILIES)}", action=action)
    resolved_home = _resolve_home(context, home)
    needle = fields["query"].lower()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _KN_SOURCE, **extra}
        out["reply"] = format_kinect_query(out)
        return out

    try:
        if action == "home":
            return base(home=resolved_home,
                        home_exists=Path(resolved_home).is_dir())
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _KN_WRITE_ACTIONS}
                    for act in KINECT_QUERY_ACTIONS
                    if needle in act]
            page, paging = _kn_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _KN_WRITE_ACTIONS), **paging)
        if action == "enums":
            rows = [{"name": fam,
                     "count": len(list(cls)),
                     "values": [m.name for m in cls]}
                    for fam, cls in _ENUM_FAMILIES.items()
                    if needle in fam or any(
                        needle in m.name.lower() for m in cls)]
            page, paging = _kn_page(rows, limit, offset)
            return base(enums=page, **paging)
        if action == "enum":
            cls = _ENUM_FAMILIES[family]
            rows = [_enum_value_row(family, m) for m in cls
                    if needle in m.name.lower()]
            page, paging = _kn_page(rows, limit, offset)
            return base(family=family, values=page, **paging)
        if action == "config":
            rows = [r for r in _config_rows()
                    if needle in r["field"]]
            page, paging = _kn_page(rows, limit, offset)
            return base(config=page, **paging)
        if action == "parity":
            result = run_parity()
            rows = (
                [{"id": cid, "status": "passed", "reason": ""}
                 for cid in result.get("passed_ids", [])]
                + [{"id": e.get("id", ""), "status": "failed",
                    "reason": _scrub_paths(e.get("reason", ""))}
                   for e in result.get("failures", [])]
                + [{"id": e.get("id", ""), "status": "skipped",
                    "reason": _scrub_paths(e.get("reason", ""))}
                   for e in result.get("skipped", [])])
            rows = [r for r in rows
                    if needle in r["id"].lower()
                    or needle in r["status"]]
            page, paging = _kn_page(rows, limit, offset)
            return base(
                parity_ok=not result.get("failures"),
                passed=result.get("passed", 0),
                failed=result.get("failed", []),
                failures=[{"id": e.get("id", ""),
                           "reason": _scrub_paths(
                               e.get("reason", ""))}
                          for e in result.get("failures", [])],
                skipped=[{"id": e.get("id", ""),
                          "reason": _scrub_paths(
                              e.get("reason", ""))}
                         for e in result.get("skipped", [])],
                cases_total=result.get("total", 0),
                cases=page, **paging)
        if action == "attribution":
            result = verify_attribution()
            rows = (
                [{"id": e.get("id", ""), "status": "failed",
                  "reason": _scrub_paths(e.get("reason", ""))}
                 for e in result.get("failed", [])]
                + [{"id": e.get("id", ""), "status": "skipped",
                    "reason": _scrub_paths(e.get("reason", ""))}
                   for e in result.get("skipped", [])])
            rows = [r for r in rows
                    if needle in r["id"].lower()
                    or needle in r["status"]]
            page, paging = _kn_page(rows, limit, offset)
            return base(
                attribution_ok=not result.get("failed"),
                verified=result.get("verified", 0),
                failed=[{"id": e.get("id", ""),
                         "reason": _scrub_paths(
                             e.get("reason", ""))}
                        for e in result.get("failed", [])],
                skipped=[{"id": e.get("id", ""),
                          "reason": _scrub_paths(
                              e.get("reason", ""))}
                         for e in result.get("skipped", [])],
                entries=page, **paging)
        # Everything left reads the hardware report. Reads use
        # frames=0 (enumerate + identify, cameras never start);
        # probe is the write and honours frames/timeout exactly
        # (frames 0 is a real enumeration-only probe).
        if action == "probe":
            report = _probe(
                frames=frames if frames is not None else 0,
                timeout_ms=(timeout_ms if timeout_ms is not None
                            else 1000))
        elif action == "info":
            report = _probe(frames=0, timeout_ms=200)
        else:
            report = _probe(frames=0, timeout_ms=1000)
        rows_report = _report_rows(report)
        if action in ("status", "probe"):
            return base(**rows_report)
        if action == "info":
            return base(
                sdk_present=report.sdk_present,
                sdk_path=rows_report["sdk_path"],
                sdk_error=rows_report["sdk_error"],
                record_sdk_present=report.record_sdk_present,
                record_sdk_path=rows_report["record_sdk_path"],
                record_sdk_error=rows_report["record_sdk_error"],
                device_count=report.device_count,
                devices=report.devices,
                simulated=False, hardware="kinect",
                error=rows_report.get("error"),
                note=rows_report["note"],
                summary=rows_report["summary"])
        if action == "libraries":
            rows = [
                {"library": "libk4a", "env_var": "K4A_LIB",
                 "override_set": bool(
                     (os.environ.get("K4A_LIB") or "").strip()),
                 "sonames": list(SONAMES),
                 "present": report.sdk_present,
                 "path": rows_report["sdk_path"],
                 "error": rows_report["sdk_error"]},
                {"library": "libk4arecord",
                 "env_var": "K4A_RECORD_LIB",
                 "override_set": bool(
                     (os.environ.get("K4A_RECORD_LIB")
                      or "").strip()),
                 "sonames": list(RECORD_SONAMES),
                 "present": report.record_sdk_present,
                 "path": rows_report["record_sdk_path"],
                 "error": rows_report["record_sdk_error"]},
            ]
            rows = [r for r in rows if needle in r["library"]]
            page, paging = _kn_page(rows, limit, offset)
            return base(libraries=page, **paging)
        if action == "devices":
            rows = [d for d in report.devices
                    if needle in str(
                        d.get("serial_number", "")).lower()]
            page, paging = _kn_page(rows, limit, offset)
            return base(devices=page,
                        sdk_present=report.sdk_present,
                        device_count=report.device_count,
                        note=rows_report["note"], **paging)
        if action == "device":
            if not report.sdk_present:
                return _kn_err(
                    "no Kinect SDK installed, so no device can "
                    "be read", kind="unavailable", action=action)
            for entry in report.devices:
                if entry.get("index") == index:
                    return base(device=entry,
                                device_count=report.device_count)
            return _kn_err("no such kinect device",
                           kind="not_found", action=action)
    except FileNotFoundError:
        return _kn_err("a kinect organ file is missing",
                       kind="not_found", action=action)
    except ValueError:
        # Corrupt parity/attribution TOML: refused, not a crash
        # and never the file's contents echoed back.
        return _kn_err("a kinect organ record is damaged",
                       kind="refused", action=action)
    except Exception as exc:  # noqa: BLE001 - honest report
        kind = str(getattr(exc, "kind", "") or "")
        mapped = {"bad_input": "bad_input",
                  "no_sdk": "unavailable",
                  "no_device": "not_found",
                  "symlink_path": "refused"}.get(kind, "upstream")
        return _kn_err(
            _scrub_paths(str(exc) or "kinect failed")[:400],
            kind=mapped, action=action)
    return _kn_err("unknown kinect action", action=action)


def format_kinect_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI surfaces."""
    if not isinstance(out, dict):
        return "kinect: no result"
    if not out.get("ok"):
        return f"kinect: {out.get('error') or 'failed'}"
    action = out.get("action", "")
    if action in ("status", "probe", "info"):
        return str(out.get("summary") or out.get("note")
                   or "kinect: no SDK and no device")
    if action == "home":
        return f"kinect home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return (f"kinect actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "devices":
        if not out.get("devices"):
            return ("kinect: no devices connected"
                    + (f" — {out['note']}" if out.get("note")
                       else ""))
        lines = [f"  device {d.get('index')}: serial "
                 f"{d.get('serial_number') or '?'}"
                 for d in out["devices"]]
        return "kinect devices:\n" + "\n".join(lines)
    if action == "device":
        device = out.get("device") or {}
        return (f"kinect device {device.get('index')}: serial "
                f"{device.get('serial_number') or '?'}")
    if action == "enums":
        names = ", ".join(r["name"] for r in out.get("enums", []))
        return (f"kinect enums ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "enum":
        rows = ", ".join(f"{r['name']}={r['value']}"
                         for r in out.get("values", []))
        return f"kinect {out.get('family')}: {rows}"
    if action == "config":
        rows = ", ".join(f"{r['field']}={r['default']}"
                         for r in out.get("config", []))
        return f"kinect config defaults: {rows}"
    if action == "libraries":
        rows = ", ".join(
            f"{r['library']} "
            f"{'found' if r['present'] else 'missing'}"
            for r in out.get("libraries", []))
        return f"kinect libraries: {rows}"
    if action == "parity":
        if not out.get("parity_ok"):
            return ("kinect parity: FAILED — "
                    + ", ".join(out.get("failed", [])))
        return (f"kinect parity: OK — {out.get('passed', 0)} "
                f"of {out.get('cases_total', 0)} cases passed"
                + (f", {len(out.get('skipped', []))} skipped"
                   if out.get("skipped") else ""))
    if action == "attribution":
        if not out.get("attribution_ok"):
            return ("kinect attribution: FAILED — "
                    + ", ".join(e.get("id", "")
                                for e in out.get("failed", [])))
        return (f"kinect attribution: OK — "
                f"{out.get('verified', 0)} verified"
                + (f", {len(out.get('skipped', []))} skipped"
                   if out.get("skipped") else ""))
    return "kinect: ok"


def kinect(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The Kinect family, as a plain function (sync — the probe
    is sync). Legacy shape over ``kinect_query``: ``ok`` still
    means the SDK loaded (status/info/probe) or parity passed,
    and a missing SDK/device carries the summary as ``error``
    so the registry's dict_ok boundary keeps the honest report.
    """
    if action is not None and not isinstance(action, str):
        raise ValueError("kinect action must be a string")
    verb = str(action or "status").strip().lower().replace("-", "_")
    if verb not in ("probe", "status", "info", "parity"):
        raise ValueError(
            f"unknown kinect action {verb!r}; use one of "
            "probe, status, info, parity")
    params = kwargs.get("params")
    if params is not None and not isinstance(params, dict):
        raise ValueError("kinect params must be a mapping")
    params = dict(params or {})
    unknown = sorted(set(params) - {"frames", "timeout_ms"})
    if unknown:
        raise ValueError(
            f"unknown kinect param(s): {', '.join(unknown)}")
    if verb != "probe" and params:
        raise ValueError(
            f"kinect {verb} takes no params; frames/timeout_ms "
            "belong to probe")
    out = kinect_query(
        verb, frames=params.get("frames"),
        timeout_ms=params.get("timeout_ms"), limit=1000,
        context=kwargs.get("context"))
    if not out.get("ok"):
        return {"ok": False,
                "error": out.get("error") or "kinect failed",
                "error_kind": out.get("error_kind"),
                "simulated": False, "hardware": "kinect"}
    if verb == "parity":
        legacy = {key: out[key] for key in (
            "passed", "failed", "failures", "skipped")
            if key in out}
        legacy["total"] = out.get("cases_total", 0)
        legacy["passed_ids"] = [
            r["id"] for r in out.get("cases", [])
            if r.get("status") == "passed"]
        legacy["ok"] = bool(out.get("parity_ok"))
        if not legacy["ok"]:
            legacy["error"] = (
                "kinect parity failed: "
                + ", ".join(out.get("failed", [])))
        return legacy
    legacy = {key: value for key, value in out.items()
              if key not in ("action", "source", "reply",
                             "count", "total", "has_more")}
    sdk_ok = bool(out.get("sdk_present")) and not out.get("error")
    legacy["ok"] = sdk_ok
    if not sdk_ok:
        legacy["error"] = out.get("summary") or out.get("note")
    return legacy


def kinect_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI
    call this."""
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
