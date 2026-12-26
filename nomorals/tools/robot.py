"""Robot: a robot daemon, as a brain tool.

A thin surface over :mod:`nomorals.hardware.robot` — the organ owns
the state, the drive model, the map and the daemon loop; the tool
only routes arguments and shapes the reply. One robot = one named
daemon with its own pose, map and backend. A slow or missing
device never stalls the rest: with no hardware attached the daemon
drives its own model and says so (``backend: none``,
``simulated: true``).

Scan sources (the ``scan`` action): explicit JSON ranges, a live
cloudcam point-cloud session (points → ground-plane scan), or one
depth row. The organ itself stays stdlib-only — the adapters live
here, at the tool layer.

Wave 215 parity composition: ``robot_query`` composes the same
organ exactly — no second registry, drive model, grid or daemon
— behind status/home/actions/list/served/map/errors reads
(paged, creating nothing: a status read of a missing robot is a
named not-found, never a silently materialised default) and
create/drive/stop/start/tick/scan/localize/plan/serve/unserve/
blink/battery/attach/detach/drop/export writes (POST-only, so
scan ranges, plan steps, a serial device path and an export
directory never ride a query string and motors never move from
a GET). The brain tool, ``nm robot`` CLI and ``/robot`` chat
verb delegate to the same query, legacy shapes kept.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..hardware.robot import (
    CODES,
    LoopbackBackend,
    RobotError,
    Scan,
    create_robot,
    drop_robot,
    get_robot,
    list_robots,
    open_serial,
)

__all__ = [
    "ROBOT_QUERY_ACTIONS",
    "format_robot_query",
    "register",
    "robot",
    "robot_is_write",
    "robot_query",
    "robot_sync",
]

ROBOT_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "served", "map",
    "errors", "create", "drive", "stop", "start", "tick",
    "scan", "localize", "plan", "serve", "unserve", "blink",
    "battery", "attach", "detach", "drop", "export")
_RB_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "robots": "list", "servers": "served",
               "mogo": "drive", "codes": "errors"}
_RB_WRITE_ACTIONS = frozenset(ROBOT_QUERY_ACTIONS[7:])
_RB_SOURCE = (
    "Devon robot organ (nomorals.hardware.robot — per-name "
    "daemon registry, differential-drive pose model, log-odds "
    "occupancy grid, serial/loopback backend seam; provenance "
    "the owner's own robots, simulated drives labelled "
    "simulated, never a fake hardware reading)")
_NAMED = tuple(a for a in ROBOT_QUERY_ACTIONS
               if a not in ("home", "actions", "list", "served",
                            "errors"))
_RB_RELEVANCE = {
    "query": ("actions", "list", "served", "errors"),
    "name": _NAMED,
    "m1": ("drive",), "m2": ("drive",), "seconds": ("drive",),
    "dt": ("tick",),
    "source": ("scan", "localize"),
    "session": ("scan", "localize"),
    "ranges": ("scan", "localize"),
    "depths": ("scan", "localize"),
    "fov": ("scan", "localize"),
    "max_range": ("scan", "localize"),
    "beams": ("scan", "localize"),
    "steps": ("plan",),
    "host": ("serve",), "port": ("serve",),
    "l1": ("blink",), "l2": ("blink",),
    "kind": ("attach",), "device": ("attach",),
    "baud": ("attach",),
    "output": ("export",),
    "width": ("map", "export"),
}
_ERROR_KINDS = {
    "no_robot": "not_found", "no_scan": "not_found",
    "no_depth": "not_found", "no_serial": "unavailable",
    "no_joystick": "unavailable", "bad_drive": "bad_input",
    "bad_scan": "bad_input", "bad_plan": "bad_input",
    "bad_pose": "bad_input", "bad_name": "bad_input",
    "grid_empty": "refused", "pose_unknown": "refused",
    "drive_refused": "refused", "already_serving": "refused",
    "not_serving": "refused",
}


def robot_is_write(action: Any) -> bool:
    """True when the action moves motors, mutates a daemon or
    carries content/paths (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _RB_ALIASES.get(act, act) in _RB_WRITE_ACTIONS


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
    NM_HOME, then ~/.nomorals. A blank NM_HOME is no home at
    all, never a relative folder named spaces."""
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


def _rb_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _RB_SOURCE, **extra}
    out["reply"] = format_robot_query(out)
    return out


def _rb_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scrub(text: Any) -> str:
    out = str(text or "")
    for prefix in (str(Path.home()), os.getcwd()):
        if prefix and prefix != "/":
            out = out.replace(prefix + "/", "").replace(
                prefix, "that path")
    return out


def _finite(value: Any) -> bool:
    return (not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value))


def _build_scan(source: str, session: str, ranges: Any,
                depths: Any, fov: Any, max_range: Any,
                beams: Any) -> Scan:
    """Validate + build a scan (pure for ranges/depth; the
    cloudcam leg reads the named session). Raises RobotError
    with a stable kind; caller maps it. Nothing is mutated."""
    mr = 5.0 if max_range is None else float(max_range)
    if source == "cloudcam":
        from ..media.cloudcam.errors import CloudCamError
        from ..media.cloudcam.registry import get_session

        try:
            sess = get_session(session or "default")
            points = sess.latest_points()
        except CloudCamError as exc:
            raise RobotError(
                "no_depth",
                "no cloudcam depth to scan from") from exc
        if not points:
            raise RobotError(
                "no_depth",
                "that cloudcam session has no frame yet — start "
                "the session and let a frame arrive first")
        converted = [(p.z / 1000.0, -p.x / 1000.0, -p.y / 1000.0)
                     for p in points]
        return Scan.from_points(
            converted, max_range=mr,
            beams=72 if beams is None else beams)
    if source == "depth":
        return Scan.from_depth_row(
            depths, fov_deg=60.0 if fov is None else float(fov),
            max_range=mr)
    if isinstance(ranges, dict):
        angles = [math.radians(float(a)) for a in ranges["angles"]]
        values = [(None if v is None else float(v))
                  for v in ranges["ranges"]]
        return Scan(angles=angles, ranges=values, max_range=mr)
    return Scan.from_depth_row(
        ranges, fov_deg=60.0 if fov is None else float(fov),
        max_range=mr)


def robot_query(action: str = "status", *, query: str = "",
                name: str = "", m1: Any = None, m2: Any = None,
                seconds: Any = None, dt: Any = None,
                source: str = "", session: str = "",
                ranges: Any = None, depths: Any = None,
                fov: Any = None, max_range: Any = None,
                beams: Any = None, steps: Any = None,
                host: str = "", port: Any = None,
                l1: Any = None, l2: Any = None,
                kind: str = "", device: str = "",
                baud: Any = None, output: str = "",
                width: Any = None, limit: Any = 20,
                offset: Any = 0, home: Any = None,
                context: Any = None) -> dict[str, Any]:
    """Compose the robot organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat
    or skip. Validation runs before any daemon, device, file
    or session is touched; reads create nothing."""
    if action is not None and not isinstance(action, str):
        return _rb_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _RB_ALIASES.get(raw, raw)
    if action not in ROBOT_QUERY_ACTIONS:
        return _rb_err(
            "unknown robot action — one of "
            f"{', '.join(ROBOT_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _rb_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _rb_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _rb_err("home must be a non-blank path",
                       action=action)
    fields: dict[str, Any] = {
        "query": query, "name": name, "m1": m1, "m2": m2,
        "seconds": seconds, "dt": dt, "source": source,
        "session": session, "ranges": ranges, "depths": depths,
        "fov": fov, "max_range": max_range, "beams": beams,
        "steps": steps, "host": host, "port": port, "l1": l1,
        "l2": l2, "kind": kind, "device": device, "baud": baud,
        "output": output, "width": width}
    for fname in ("query", "name", "source", "session", "host",
                  "kind", "device", "output"):
        value = fields[fname]
        if value is not None and not isinstance(value, str):
            return _rb_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    # Silent-ignore fix: a field that does not belong to the
    # action refuses instead of being quietly dropped.
    for fname, actions in _RB_RELEVANCE.items():
        value = fields[fname]
        if value not in (None, "") and action not in actions:
            return _rb_err(
                f"{fname} does not belong to robot {action}",
                action=action)
    robot_name = fields["name"] or "default"
    # ── per-action validation, before anything is touched ──
    if action == "drive":
        if m1 is None:
            return _rb_err("drive needs m1 (left motor -100..100)",
                           action=action)
        for fname, value in (("m1", m1), ("m2", m2)):
            if value is not None and (isinstance(value, bool)
                                      or not isinstance(value, int)
                                      or not -100 <= value <= 100):
                return _rb_err(
                    f"{fname} must be an integer -100..100",
                    action=action)
        if seconds is not None and (not _finite(seconds)
                                     or seconds <= 0):
            return _rb_err(
                "seconds must be a positive finite number "
                "(0 is refused, never widened)", action=action)
    if action == "tick" and dt is not None and (
            not _finite(dt) or dt < 0):
        return _rb_err("dt must be a finite number >= 0 "
                       "(0 is a real no-op step)", action=action)
    if action in ("scan", "localize"):
        src = fields["source"].lower()
        if src not in ("", "ranges", "cloudcam", "depth"):
            return _rb_err(
                "source must be ranges, cloudcam or depth",
                action=action)
        fields["source"] = src
        if max_range is not None and (not _finite(max_range)
                                       or max_range <= 0):
            return _rb_err(
                "max_range must be a positive finite number "
                "(0 is refused, never widened to 5)",
                action=action)
        if fov is not None and (not _finite(fov)
                                 or not 0 < fov <= 360):
            return _rb_err("fov must be a finite 0..360 degrees",
                           action=action)
        if beams is not None and (isinstance(beams, bool)
                                   or not isinstance(beams, int)
                                   or beams < 1):
            return _rb_err("beams must be an integer >= 1",
                           action=action)
        if src == "cloudcam":
            if ranges is not None or depths is not None \
                    or fov is not None:
                return _rb_err(
                    "ranges/depths/fov do not belong to a "
                    "cloudcam scan", action=action)
        elif src == "depth":
            if ranges is not None or fields["session"] \
                    or beams is not None:
                return _rb_err(
                    "ranges/session/beams do not belong to a "
                    "depth scan", action=action)
            if not isinstance(depths, list) or not depths:
                return _rb_err(
                    "source=depth needs depths as a non-empty "
                    "list (a bare string never char-splits)",
                    action=action)
        else:
            if depths is not None or fields["session"] \
                    or beams is not None:
                return _rb_err(
                    "depths/session/beams do not belong to a "
                    "ranges scan", action=action)
            if ranges is None:
                return _rb_err(
                    "scan needs ranges, or source=cloudcam|depth",
                    action=action)
            if isinstance(ranges, dict):
                if set(ranges) - {"angles", "ranges"}:
                    return _rb_err(
                        "ranges keys are angles and ranges only",
                        action=action)
                if fov is not None:
                    return _rb_err(
                        "fov belongs to a bare ranges list or a "
                        "depth row, not an angles object",
                        action=action)
                if not isinstance(ranges.get("angles"), list) \
                        or not isinstance(ranges.get("ranges"), list):
                    return _rb_err(
                        "ranges needs angles and ranges lists "
                        "(bare strings never char-split)",
                        action=action)
            elif not isinstance(ranges, list):
                return _rb_err(
                    "ranges must be a list or an angles object",
                    action=action)
        # Build the pure scan now: malformed beams refuse as
        # bad_input before the robot registry is even read.
        if src != "cloudcam":
            try:
                pure_scan = _build_scan(
                    src, "", ranges, depths, fov, max_range, beams)
            except RobotError as exc:
                return _rb_err(_scrub(exc.detail),
                               kind=_ERROR_KINDS.get(
                                   exc.kind, "bad_input"),
                               action=action)
        else:
            pure_scan = None
    if action == "plan":
        if not isinstance(steps, list) or not steps:
            return _rb_err(
                "plan needs steps as a non-empty list",
                action=action)
        for step in steps:
            if not isinstance(step, dict) \
                    or set(step) - {"m1", "m2", "seconds"}:
                return _rb_err(
                    "plan steps are objects with m1, m2, "
                    "seconds only", action=action)
            if any(isinstance(step.get(k), bool)
                   or not isinstance(step.get(k), int)
                   or not -100 <= step[k] <= 100
                   for k in ("m1", "m2")):
                return _rb_err(
                    "plan motor speeds must be integers "
                    "-100..100", action=action)
            if not _finite(step.get("seconds")) \
                    or step["seconds"] <= 0:
                return _rb_err(
                    "plan step seconds must be positive and "
                    "finite", action=action)
    if action == "serve":
        if fields["host"] and fields["host"] not in (
                "127.0.0.1", "localhost", "::1"):
            return _rb_err(
                "robot control serves loopback only "
                "(anti-hijack: unauthenticated drive commands "
                "stay on this machine)", kind="refused",
                action=action)
        if port is not None and (isinstance(port, bool)
                                  or not isinstance(port, int)
                                  or not 0 <= port <= 65535):
            return _rb_err("port must be an integer 0..65535 "
                           "(0 is an ephemeral port)",
                           action=action)
    if action == "blink":
        for fname, value in (("l1", l1), ("l2", l2)):
            if value is not None and (isinstance(value, bool)
                                      or not isinstance(value, int)
                                      or value not in (0, 1)):
                return _rb_err(f"{fname} must be 0 or 1",
                               action=action)
    if action == "attach":
        attach_kind = fields["kind"].lower()
        if attach_kind not in ("loopback", "serial"):
            return _rb_err("attach kind must be loopback or serial",
                           action=action)
        fields["kind"] = attach_kind
        if attach_kind == "loopback" and (
                fields["device"] or baud is not None):
            return _rb_err(
                "device/baud belong to a serial attach only",
                action=action)
        if attach_kind == "serial" and not fields["device"]:
            return _rb_err(
                "attach kind=serial needs a device path",
                action=action)
        if baud is not None and (isinstance(baud, bool)
                                  or not isinstance(baud, int)
                                  or baud <= 0):
            return _rb_err(
                "baud must be a positive integer (0 is refused, "
                "never widened to 9600)", action=action)
    if action in ("map", "export") and width is not None and (
            isinstance(width, bool) or not isinstance(width, int)
            or not 1 <= width <= 10000):
        return _rb_err("width must be an integer 1..10000",
                       action=action)
    if action == "export":
        if not fields["output"]:
            return _rb_err("export needs an output directory",
                           action=action)
        out_dir = Path(fields["output"]).expanduser()
        if out_dir.exists() and not out_dir.is_dir():
            return _rb_err("export output is not a directory",
                           action=action)
        probe = out_dir
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        if probe.is_symlink() or any(
                (out_dir / fname).is_symlink()
                for fname in ("map.pgm", "map.json", "map.txt")):
            return _rb_err(
                "refusing to export through a symlink",
                kind="refused", action=action)
    resolved_home = _resolve_home(context, home)
    needle = fields["query"].lower()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _RB_SOURCE, **extra}
        out["reply"] = format_robot_query(out)
        return out

    try:
        if action == "home":
            return base(home=resolved_home,
                        home_exists=Path(resolved_home).is_dir())
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _RB_WRITE_ACTIONS}
                    for act in ROBOT_QUERY_ACTIONS
                    if needle in act]
            page, paging = _rb_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _RB_WRITE_ACTIONS), **paging)
        if action == "errors":
            rows = [{"code": code,
                     "error_kind": _ERROR_KINDS.get(code, "upstream")}
                    for code in CODES if needle in code]
            page, paging = _rb_page(rows, limit, offset)
            return base(errors=page, **paging)
        if action == "list":
            rows = [r for r in list_robots()
                    if needle in str(r.get("name", "")).lower()]
            page, paging = _rb_page(rows, limit, offset)
            return base(robots=page, **paging)
        if action == "served":
            rows = [{"name": r["name"], "port": r["serving"]}
                    for r in list_robots() if r.get("serving")
                    and needle in str(r["name"]).lower()]
            page, paging = _rb_page(rows, limit, offset)
            return base(robots=page, **paging)
        if action == "create":
            existed = any(r["name"] == robot_name
                          for r in list_robots())
            daemon = create_robot(robot_name)
            return base(**daemon.status(), created=not existed)
        daemon = get_robot(robot_name)
        if action == "status":
            return base(**daemon.status())
        if action == "map":
            grid = daemon.grid
            return base(robot=robot_name,
                        pose=daemon.state.pose.as_dict(),
                        ascii=grid.render_ascii(
                            width=80 if width is None else width),
                        **grid.counts())
        if action == "drive":
            return base(**daemon.drive(
                m1, m1 if m2 is None else m2,
                seconds=(None if seconds is None
                         else float(seconds))))
        if action == "stop":
            return base(**daemon.stop())
        if action == "start":
            return base(**daemon.start())
        if action == "tick":
            return base(**daemon.tick(
                dt=0.05 if dt is None else float(dt)))
        if action in ("scan", "localize"):
            scan = pure_scan if pure_scan is not None else _build_scan(
                fields["source"], fields["session"], ranges,
                depths, fov, max_range, beams)
            result = (daemon.scan(scan) if action == "scan"
                      else daemon.localize(scan))
            return base(**{k: v for k, v in result.items()
                           if k != "ok"})
        if action == "plan":
            return base(**daemon.plan(steps))
        if action == "serve":
            result = daemon.serve(
                host=fields["host"] or "127.0.0.1",
                port=0 if port is None else port)
            return base(robot=robot_name, host=result["host"],
                        port=result["port"])
        if action == "unserve":
            result = daemon.unserve()
            return base(robot=robot_name, port=result["port"])
        if action == "blink":
            return base(**daemon.blink(
                1 if l1 is None else l1,
                0 if l2 is None else l2))
        if action == "battery":
            backend = daemon.backend
            if backend is None:
                raise RobotError(
                    "no_serial",
                    "no hardware attached — nothing to read a "
                    "battery from (status shows the last "
                    "known value)")
            value = backend.battery()
            if not _finite(value):
                raise RobotError(
                    "no_serial", "the backend answered nonsense")
            daemon.state.battery = float(value)
            return base(robot=robot_name, battery=float(value))
        if action == "attach":
            backend = (LoopbackBackend()
                       if fields["kind"] == "loopback"
                       else open_serial(
                           fields["device"],
                           baud=9600 if baud is None else baud))
            return base(**daemon.attach(backend))
        if action == "detach":
            return base(**daemon.detach())
        if action == "drop":
            result = drop_robot(robot_name)
            return base(dropped=result["dropped"])
        if action == "export":
            out_dir = Path(fields["output"]).expanduser()
            grid = daemon.grid
            pgm = grid.to_pgm()
            ascii_text = grid.render_ascii(
                width=80 if width is None else width)
            out_dir.mkdir(parents=True, exist_ok=True)
            # Prepare every file beside its target first, then
            # replace: a failed export never leaves a torn set
            # of half-new map files.
            temps = []
            try:
                for fname, payload in (
                        ("map.pgm", pgm),
                        ("map.txt", ascii_text.encode("utf-8"))):
                    tmp = out_dir / (fname + ".tmp")
                    if tmp.is_symlink():
                        raise RobotError(
                            "bad_scan",
                            "refusing to export through a symlink")
                    tmp.write_bytes(payload)
                    temps.append((tmp, out_dir / fname))
                json_tmp = out_dir / "map.json.tmp"
                if json_tmp.is_symlink():
                    raise RobotError(
                        "bad_scan",
                        "refusing to export through a symlink")
                grid.save(json_tmp)
                temps.append((json_tmp, out_dir / "map.json"))
                sizes = {target.name: tmp.stat().st_size
                         for tmp, target in temps}
                for tmp, target in temps:
                    os.replace(tmp, target)
            except BaseException:
                for tmp, _target in temps:
                    tmp.unlink(missing_ok=True)
                raise
            return base(robot=robot_name,
                        files=["map.pgm", "map.json", "map.txt"],
                        bytes=sizes, **grid.counts())
    except RobotError as exc:
        return _rb_err(_scrub(exc.detail),
                       kind=_ERROR_KINDS.get(exc.kind, "upstream"),
                       action=action, robot_kind=exc.kind)
    except FileNotFoundError:
        return _rb_err("a robot organ file is missing",
                       kind="not_found", action=action)
    except OSError:
        return _rb_err("the robot export could not be written",
                       kind="unavailable", action=action)
    except Exception as exc:  # noqa: BLE001 - honest report
        return _rb_err(_scrub(str(exc) or "robot failed")[:400],
                       kind="upstream", action=action)
    return _rb_err("unknown robot action", action=action)


def _status_line(out: dict[str, Any]) -> str:
    pose = out.get("pose") or {}
    motors = out.get("motors") or {}
    return (
        f"robot {out.get('name')}: "
        f"{'running' if out.get('running') else 'stopped'} — "
        f"backend {out.get('backend')} "
        f"({'simulated' if out.get('simulated') else 'hardware'}) — "
        f"pose x={pose.get('x', 0):.2f} y={pose.get('y', 0):.2f} "
        f"heading={pose.get('heading_deg', 0):.1f}° — "
        f"motors m1={motors.get('m1')} m2={motors.get('m2')} — "
        f"battery {out.get('battery')}")


def format_robot_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI surfaces."""
    if not isinstance(out, dict):
        return "robot: no result"
    if not out.get("ok"):
        return f"robot: {out.get('error') or 'failed'}"
    action = out.get("action", "")
    if action == "home":
        return f"robot home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return (f"robot actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "errors":
        names = ", ".join(r["code"] for r in out.get("errors", []))
        return (f"robot error codes ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "list":
        if not out.get("robots"):
            return ("robot: no robots yet "
                    "(/robot create [name] first)")
        return "robot robots:\n" + "\n".join(
            "  " + _status_line(r) for r in out["robots"])
    if action == "served":
        if not out.get("robots"):
            return "robot: no robots served"
        return "robot served:\n" + "\n".join(
            f"  {r['name']} — port {r['port']}"
            for r in out["robots"])
    if action == "map":
        return (f"robot {out.get('robot')} map — "
                f"{out.get('observed')} observed cells, "
                f"{out.get('occupied')} occupied, "
                f"{out.get('free')} free\n{out.get('ascii', '')}")
    if action == "scan":
        return (f"robot {out.get('robot')}: scan folded in — "
                f"{out.get('hits')} hits, {out.get('free')} free "
                f"cells, {out.get('hit')} occupied")
    if action == "localize":
        pose = out.get("pose") or {}
        return (f"robot {out.get('robot')} localized — "
                f"x={pose.get('x', 0):.2f} y={pose.get('y', 0):.2f} "
                f"heading={pose.get('heading_deg', 0):.1f}° "
                f"(score {out.get('score', 0):.1f})")
    if action == "serve":
        return (f"robot {out.get('robot')} serving control on "
                f"{out.get('host')}:{out.get('port')}")
    if action == "unserve":
        return f"robot {out.get('robot')} stopped serving"
    if action == "battery":
        return f"robot {out.get('robot')} battery {out.get('battery')}%"
    if action == "drop":
        return f"robot {out.get('dropped')} dropped"
    if action == "export":
        return (f"robot {out.get('robot')} map exported — "
                + ", ".join(out.get("files", [])))
    if "name" in out and "pose" in out:
        return _status_line(out)
    return "robot: ok"


_LEGACY_ACTIONS = (
    "status", "list", "create", "drive", "stop", "start",
    "tick", "scan", "map", "localize", "plan", "serve",
    "unserve", "served", "blink", "battery", "attach",
    "detach", "drop", "export")
_LEGACY_PARAMS = {
    "m2", "seconds", "dt", "ranges", "source", "session",
    "depths", "fov", "max_range", "beams", "steps", "host",
    "port", "l1", "l2", "kind", "baud", "width"}


def robot(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The robot family, as a plain function (sync — the organ
    is thread-based, not async). Legacy shape over
    ``robot_query``: status dicts, ``{robots: [...]}`` lists,
    export paths, and RobotError refusals raised as before."""
    if action is not None and not isinstance(action, str):
        raise ValueError("robot action must be a string")
    verb = str(action or "status").strip().lower().replace("-", "_")
    if verb not in _LEGACY_ACTIONS:
        raise ValueError(f"unknown robot action {verb!r}; "
                         f"use one of {', '.join(_LEGACY_ACTIONS)}")
    params = kwargs.get("params")
    if params is not None and not isinstance(params, dict):
        raise ValueError("robot params must be a mapping")
    params = dict(params or {})
    unknown = sorted(set(params) - _LEGACY_PARAMS)
    if unknown:
        raise ValueError(
            f"unknown robot param(s): {', '.join(unknown)}")
    for extra in ("sources", "command"):
        if kwargs.get(extra):
            raise ValueError(
                f"robot {extra} does not belong to {verb}")
    node = kwargs.get("node") or ""
    if not isinstance(node, str):
        raise ValueError("robot node must be a string")
    query_kwargs: dict[str, Any] = {"name": node, "limit": 1000,
                                    "context": kwargs.get("context")}
    if verb == "drive":
        value = kwargs.get("value")
        query_kwargs["m1"] = 0 if value is None else value
        query_kwargs["m2"] = params.get("m2")
        query_kwargs["seconds"] = params.get("seconds")
    elif verb == "tick":
        query_kwargs["dt"] = params.get("dt")
    elif verb in ("scan", "localize"):
        steps = params.get("steps")
        if isinstance(steps, str):
            raise ValueError("robot steps belong to plan")
        for key in ("source", "session", "ranges", "depths",
                    "fov", "max_range", "beams"):
            if key in params:
                query_kwargs[key] = params[key]
    elif verb == "plan":
        steps = params.get("steps")
        if isinstance(steps, str):
            try:
                steps = json.loads(steps)
            except ValueError as exc:
                raise ValueError(
                    "robot plan steps must be JSON") from exc
        query_kwargs["steps"] = steps
    elif verb == "serve":
        query_kwargs["host"] = params.get("host") or ""
        query_kwargs["port"] = params.get("port")
    elif verb == "blink":
        query_kwargs["l1"] = params.get("l1")
        query_kwargs["l2"] = params.get("l2")
    elif verb == "attach":
        query_kwargs["kind"] = params.get("kind") or kwargs.get(
            "kind") or ""
        device = params.get("port") or ""
        if not isinstance(device, str):
            raise ValueError("robot serial port must be a string")
        query_kwargs["device"] = device
        query_kwargs["baud"] = params.get("baud")
    elif verb == "map":
        query_kwargs["width"] = params.get("width")
    elif verb == "export":
        output = kwargs.get("output") or ""
        if not isinstance(output, str):
            raise ValueError("robot export output must be a string")
        query_kwargs["output"] = output
        query_kwargs["width"] = params.get("width")
    leftover = set(params) - {
        "drive": {"m2", "seconds"}, "tick": {"dt"},
        "scan": {"source", "session", "ranges", "depths", "fov",
                 "max_range", "beams"},
        "localize": {"source", "session", "ranges", "depths",
                     "fov", "max_range", "beams"},
        "plan": {"steps"}, "serve": {"host", "port"},
        "blink": {"l1", "l2"},
        "attach": {"kind", "port", "baud"},
        "map": {"width"}, "export": {"width"},
    }.get(verb, set())
    if leftover:
        raise ValueError(
            f"robot param(s) {', '.join(sorted(leftover))} "
            f"do not belong to {verb}")
    out = robot_query(verb, **query_kwargs)
    if not out.get("ok"):
        kind = out.get("robot_kind")
        if not kind:
            # Legacy refusals carried a stable RobotError kind
            # even for validation failures; keep that shape.
            kind = {
                "drive": "bad_drive", "tick": "bad_drive",
                "blink": "bad_drive", "plan": "bad_plan",
                "serve": "drive_refused",
                "attach": "no_serial",
            }.get(verb)
            if verb in ("scan", "localize"):
                kind = ("no_scan" if "needs ranges" in str(
                    out.get("error")) or "needs depths" in str(
                    out.get("error")) else "bad_scan")
        if kind:
            raise RobotError(kind, out.get("error") or kind)
        raise ValueError(out.get("error") or "robot failed")
    if verb in ("list", "served"):
        return {"robots": out.get("robots", [])}
    if verb == "export":
        out_dir = Path(query_kwargs["output"]).expanduser()
        return {"ok": True, "robot": out["robot"],
                "pgm": str(out_dir / "map.pgm"),
                "json": str(out_dir / "map.json"),
                "ascii": str(out_dir / "map.txt"),
                **{k: out[k] for k in
                   ("cells", "observed", "occupied", "free",
                    "scans") if k in out}}
    legacy = {k: v for k, v in out.items()
              if k not in ("action", "source", "reply", "count",
                           "total", "has_more", "created")}
    legacy["ok"] = True
    return legacy


def robot_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI
    call this directly; the organ is thread-based, so there is
    no event loop to bridge."""
    try:
        return robot(action, **kwargs)
    except RobotError as exc:
        return {"ok": False, "error": str(exc), "kind": exc.kind}


def register(registry: Any) -> None:
    """Attach the robot family to a registry."""
    @registry.register(
        "robot",
        description=(
            "A robot daemon — drive a robot, map where it is, find "
            "it again (echelon/robot pattern, AGPL, pattern only): "
            "one named robot holds its pose, its motors and its "
            "occupancy-grid map. Actions: status=<one robot's state, "
            "node=<robot>>; list=<robots now>; create=<make a robot, "
            "node=<robot>>; drive=<mogo, value=<left -100..100>, "
            "params=<{m2, seconds}>>; stop=<stop the motors + plan, "
            "node=<robot>>; start=<start the 20 Hz tick loop, "
            "node=<robot>>; tick=<one manual step, params=<{dt}>>; "
            "scan=<fold a scan into the map, params=<{ranges | "
            "source=cloudcam|depth, session, depths, fov, "
            "max_range}>>; map=<counts + ascii map, node=<robot>>; "
            "localize=<re-find the robot in its map from a scan, "
            "params=<same as scan>>; plan=<scripted drive, params=<"
            "{steps: [{m1, m2, seconds}...]}>> (needs the loop "
            "running); serve=<loopback TCP control, params=<{host, "
            "port}>>; unserve=<stop serving>; served=<servers now>; "
            "blink=<LEDs, params=<{l1, l2}>>; battery=<read the "
            "attached hardware's battery>; attach=<kind=loopback|"
            "serial, params=<{port, baud}>>; detach=<drop the "
            "hardware>; drop=<forget the robot>; export=<write "
            "map.pgm + map.json + map.txt, output=<dir>>. With no "
            "hardware attached the daemon drives its own model and "
            "says so (backend: none, simulated: true) — a simulated "
            "drive is never a real one. action=<status|list|create|"
            "drive|stop|start|tick|scan|map|localize|plan|serve|"
            "unserve|served|blink|battery|attach|detach|drop|export>; "
            "node=<robot name>; value=<left motor -100..100>; output="
            "<dir to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def robot_tool(action: str = "status",
                   sources: list[str] | None = None,
                   output: str = "", kind: str = "",
                   node: str = "", value: Any = None,
                   command: str = "",
                   params: dict | None = None,
                   title: str = "",
                   ) -> dict[str, Any]:
        return robot(action, sources=list(sources or []),
                     output=output, kind=kind, node=node, value=value,
                     command=command, params=params, title=title)
