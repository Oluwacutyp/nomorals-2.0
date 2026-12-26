"""``nm mocap`` — motion-capture state and the VTuber rig.

Thin CLI over the mocap organ and the rig organ: the same
sessions the ``mocap`` brain tool drives, from the terminal.
"""

from __future__ import annotations

__all__ = [
    "_cmd_mocap",
    "_cmd_mocap_ingest",
    "_cmd_mocap_rig",
    "_cmd_mocap_mvn",
    "_cmd_mocap_kinect",
]

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from ...media.rig import FaceInput


def _out(args: argparse.Namespace, obj: Any) -> int:
    if getattr(args, "json", False):
        print(json.dumps(obj, indent=2))
        return 0
    if isinstance(obj, dict):
        for key, value in obj.items():
            print(f"{key}: {value}")
    else:
        print(obj)
    return 0


def _cmd_mocap(args: argparse.Namespace, context: Any) -> int:
    """Route `nm mocap` subcommands."""
    action = args.mocap_action
    if action == "rig":
        return _cmd_mocap_rig(args, context)
    if action == "ingest":
        return _cmd_mocap_ingest(args, context)
    if action == "mvn":
        return _cmd_mocap_mvn(args, context)
    if action == "kinect":
        return _cmd_mocap_kinect(args, context)
    if action == "status":
        from ...tools.mocap import mocap_query
        result = mocap_query("status", context=context)
        if not result.get("ok"):
            print(f"status failed: {result.get('error')}",
                  file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            return _out(args, {
                "channels": result["channels"],
                "engines": [e["name"]
                            for e in result["engines"]],
            })
        print(result["reply"])
        return 0
    print(f"unknown mocap action: {action}", file=sys.stderr)
    return 2


def _ingest_options(args: argparse.Namespace):
    """CLI flags -> IngestOptions (same defaults as the tool)."""
    from ...media.mocap.ingest import IngestOptions

    options = IngestOptions(
        fps=args.fps, wide=args.wide,
        depth_cull_mm=args.depth_cull, left_cull_mm=args.left_cull,
        right_cull_mm=args.right_cull, xoff_mm=args.xoff,
        yoff_mm=args.yoff, zoff_mm=args.zoff, stride=args.stride,
        max_frames=args.max_frames, zmq_endpoint=args.zmq_endpoint,
        zmq_mode=args.zmq_mode,
        zmq_send_timeout_ms=args.zmq_send_timeout,
        publish_store=not args.no_store,
        publish_zmq=not args.no_zmq, device_index=args.device,
        timeout_ms=args.timeout)
    options.validate()
    return options


def _cmd_mocap_ingest(args: argparse.Namespace, context: Any) -> int:
    """Route `nm mocap ingest` verbs — the same sessions the
    ``mocap`` brain tool drives, from the terminal."""
    from ...media.mocap.errors import MocapError
    from ...media.mocap.ingest import (
        drop_session,
        get_session,
        has_session,
        list_sessions,
        open_session,
        open_source,
        publish_one_frame,
    )
    from ...tools.mocap import _STORE

    verb = args.mocap_ingest_verb
    name = (getattr(args, "session", "") or "").strip() or "default"
    try:
        if verb == "status":
            if (getattr(args, "session", "") or "").strip():
                return _out(args, dict({"name": name},
                                       **get_session(name).status()))
            return _out(args, {"sessions": list_sessions()})
        if verb == "publish":
            receipt = publish_one_frame(
                _STORE, args.source, _ingest_options(args),
                source_dir=(args.dir or ""))
            return _out(args, receipt)
        if verb == "stop":
            return _out(args, drop_session(name))
        if verb == "tick":
            session = get_session(name)
            return _out(args, {"session": name,
                               "receipts": session.run(args.frames)})
        if verb == "start":
            if has_session(name):
                print(f"ingest session {name!r} already exists "
                      "— stop and drop it first", file=sys.stderr)
                return 1
            options = _ingest_options(args)
            src = open_source(args.source, options,
                              source_dir=(args.dir or ""))
            try:
                session = open_session(name, src, options,
                                       store=_STORE)
            except Exception:
                src.close()
                raise
            try:
                started = session.start()
            except Exception:
                drop_session(name)
                raise
            return _out(args, dict({"name": name, "ok": True},
                                   **started))
    except MocapError as exc:
        print(f"ingest: {exc}", file=sys.stderr)
        return 1
    except (ValueError, TypeError) as exc:
        print(f"ingest: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI reports, never dies
        print(f"ingest failed: {exc}", file=sys.stderr)
        return 1
    print(f"unknown mocap ingest verb: {verb}", file=sys.stderr)
    return 2


def _cmd_mocap_rig(args: argparse.Namespace, context: Any) -> int:
    """Route `nm mocap rig` verbs."""
    from ...media.mocap.bvh import SkeletonFrame
    from ...media.rig import (
        get_session,
        list_sessions,
        load_session,
        load_take_bvh,
    )
    from ...media.rig.errors import RigError

    verb = args.mocap_rig_verb
    name = (getattr(args, "session", "") or "").strip() or "default"
    try:
        if verb == "list":
            return _out(args, {"sessions": list_sessions()})
        if verb == "load":
            session = load_session(
                name, rig_path=(args.rig or None),
                remap_dialect=args.dialect,
                remap_path=(args.remap or None),
                width=args.width, height=args.height,
                fps=args.fps, smooth=args.smooth)
            return _out(args, dict({"name": name, "ok": True},
                                   **session.to_dict()))
        if verb == "status":
            session = get_session(name)
            return _out(args, dict({"name": name},
                                   **session.to_dict()))
        session = get_session(name)
        if verb == "pose":
            face = _face_arg(args)
            if args.from_store:
                from ...tools.mocap import _STORE
                pose = session.drive_from_store(
                    _STORE, require_fresh=args.require_fresh,
                    face=face)
            else:
                frame = None
                if args.frame:
                    try:
                        raw = json.loads(args.frame)
                    except ValueError as exc:
                        print(f"--frame is not valid JSON: {exc}",
                              file=sys.stderr)
                        return 2
                    if not isinstance(raw, dict):
                        print("--frame must be {joint: [values]}",
                              file=sys.stderr)
                        return 2
                    values = {}
                    for k, vals in raw.items():
                        if isinstance(vals, (str, bytes)) or not \
                                isinstance(vals, (list, tuple)) \
                                or any(isinstance(v, bool)
                                       or not isinstance(
                                           v, (int, float))
                                       for v in vals):
                            print("--frame values must be "
                                  "numbers per joint",
                                  file=sys.stderr)
                            return 2
                        values[str(k)] = tuple(
                            float(v) for v in vals)
                    frame = SkeletonFrame(values=values)
                pose = session.drive_frame(frame, face)
            return _out(args, dict({"session": name},
                                   **pose.to_dict()))
        if verb == "render":
            if not args.out:
                print("rig render needs --out <path.png>",
                      file=sys.stderr)
                return 2
            target = Path(args.out).expanduser()
            if target.is_symlink() or target.is_dir():
                print("refusing to render through a symlink or "
                      "onto a directory", file=sys.stderr)
                return 2
            try:
                from PIL import Image
            except ImportError as exc:
                print(f"rig rendering needs Pillow: {exc}",
                      file=sys.stderr)
                return 1
            pose = session.drive_frame(None)
            rgb = session.render_frame(pose)
            target = target.resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            Image.frombytes("RGB", (session.width, session.height),
                            rgb).save(target)
            return _out(args, {"path": str(target),
                               "session": name,
                               "viseme": pose.viseme})
        if verb in ("drive", "export"):
            if not args.bvh:
                print(f"rig {verb} needs --bvh <path>",
                      file=sys.stderr)
                return 2
            take = load_take_bvh(args.bvh)
            posed = session.drive_take(
                take["skeleton"], take["frames"],
                text=(args.text or "") or None)
            if verb == "export":
                if not args.out:
                    print("rig export needs --out <path.bvh>",
                          file=sys.stderr)
                    return 2
                from ...tools.mocap import _STORE
                result = session.export_bvh(posed, args.out,
                                            store=_STORE)
                return _out(args, dict(result, session=name))
            if not args.out:
                return _out(args, {"session": name,
                                   "frames": len(posed),
                                   "visemes": [p.viseme
                                               for p in posed]})
            paths = session.render_take(posed, out_dir=args.out)
            return _out(args, {"session": name,
                               "frames": len(posed),
                               "visemes": [p.viseme for p in posed],
                               "rendered": paths})
    except RigError as exc:
        print(f"rig: {exc}", file=sys.stderr)
        return 1
    except (ValueError, TypeError) as exc:
        print(f"rig: {exc}", file=sys.stderr)
        return 2
    print(f"unknown mocap rig verb: {verb}", file=sys.stderr)
    return 2


def _cmd_mocap_mvn(args: argparse.Namespace, context: Any) -> int:
    """Route `nm mocap mvn` verbs."""
    from ...media.mocap.errors import MocapError
    from ...media.mocap.mvn import MVN_DEFAULT_PORT

    verb = args.mocap_mvn_verb
    name = (getattr(args, "session", "") or "").strip() or "default"
    host = (getattr(args, "host", "") or "").strip()
    port = getattr(args, "port", None)
    if port is None:
        port = MVN_DEFAULT_PORT
    try:
        from ...tools.mocap import _mvn_action
        params: dict[str, Any] = {}
        if verb == "listen":
            params = {"host": host or "0.0.0.0", "port": port,
                      "legacy": bool(args.legacy)}
            return _out(args, _mvn_action(
                "mvn_listen", name, params, []))
        if verb == "send":
            params = {"host": host or "127.0.0.1", "port": port,
                      "avatar_id": int(args.avatar)
                      if args.avatar is not None else 0}
            return _out(args, _mvn_action(
                "mvn_send", name, params, []))
        if verb == "replay":
            if not args.pcap:
                print("mvn replay needs --pcap <path>",
                      file=sys.stderr)
                return 2
            params = {"host": host or "127.0.0.1", "port": port,
                      "pace_ms": float(args.pace)
                      if args.pace is not None else 5.0,
                      "loop_gap_ms": float(args.loop_gap)
                      if args.loop_gap is not None else 500.0}
            return _out(args, _mvn_action(
                "mvn_replay", name, params, [args.pcap]))
        if verb == "stop":
            return _out(args, _mvn_action("mvn_stop", name, {}, []))
        if verb == "status":
            node = name if args.session else ""
            return _out(args, _mvn_action("mvn_status", node, {}, []))
        if verb == "decode":
            if not args.pcap:
                print("mvn decode needs --pcap <path>",
                      file=sys.stderr)
                return 2
            return _out(args, _mvn_action(
                "mvn_decode", "", {}, [args.pcap]))
        if verb == "names":
            return _out(args, _mvn_action("mvn_names", "", {}, []))
    except MocapError as exc:
        print(f"mvn: {exc}", file=sys.stderr)
        return 1
    except (ValueError, TypeError) as exc:
        print(f"mvn: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"mvn: {exc}", file=sys.stderr)
        return 1
    print(f"unknown mocap mvn verb: {verb}", file=sys.stderr)
    return 2


def _cmd_mocap_kinect(args: argparse.Namespace, context: Any) -> int:
    """Route `nm mocap kinect` verbs — the same sessions the
    ``mocap`` brain tool drives, from the terminal."""
    from ...hardware.kinect.errors import KinectError
    from ...tools.mocap import _kinect_action

    verb = args.mocap_kinect_verb
    try:
        if verb == "record":
            tags: dict[str, str] = {}
            for raw in (args.tags or []):
                if "=" not in raw:
                    print("kinect record --tag needs KEY=VALUE, "
                          f"got {raw!r}", file=sys.stderr)
                    return 2
                key, value = raw.split("=", 1)
                tags[key.strip()] = value
            params = {"frames": int(args.frames)
                      if args.frames is not None else 30,
                      "device_index": int(args.device)
                      if args.device is not None else 0,
                      "timeout_ms": int(args.timeout_ms)
                      if args.timeout_ms is not None else 1000,
                      "imu": not args.no_imu, "tags": tags,
                      "color_format": args.color_format,
                      "color_resolution": args.color_resolution,
                      "depth_mode": args.depth_mode,
                      "camera_fps": args.camera_fps}
            return _out(args, _kinect_action(
                "kinect_record", "", params, [], args.out))
        if verb == "playback":
            params = {"op": args.op,
                      "count": int(args.count)
                      if args.count is not None else 5,
                      "direction": args.direction,
                      "origin": args.origin,
                      "name": args.name, "track": args.track}
            if args.seek_usec is not None:
                params["seek_usec"] = int(args.seek_usec)
            return _out(args, _kinect_action(
                "kinect_playback", "", params, [args.file], ""))
        if verb == "status":
            from ...hardware.kinect import probe
            report = probe()
            return _out(args, {
                "sdk_present": report.sdk_present,
                "record_sdk_present": report.record_sdk_present,
                "record_sdk_path": report.record_sdk_path,
                "device_count": report.device_count,
                "summary": report.summary(),
            })
    except KinectError as exc:
        print(f"kinect: {exc}", file=sys.stderr)
        # Wave 214: a bad_input refusal (unknown color_format
        # and friends) is a usage error, exit 2 like ValueError.
        return 2 if getattr(exc, "kind", "") == "bad_input" else 1
    except ValueError as exc:
        print(f"kinect: {exc}", file=sys.stderr)
        return 2
    print(f"unknown mocap kinect verb: {verb}", file=sys.stderr)
    return 2


def _face_arg(args: argparse.Namespace) -> FaceInput | None:
    """--face JSON -> FaceInput. Unknown keys are refused."""
    if not (args.face or "").strip():
        if (args.text or "").strip():
            return FaceInput(text=args.text)
        return None
    try:
        raw = json.loads(args.face)
    except ValueError as exc:
        print(f"--face is not valid JSON: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    if not isinstance(raw, dict):
        print("--face must be an object", file=sys.stderr)
        raise SystemExit(2)
    known = {"blendshapes", "viseme", "text", "openness",
             "centroid", "laughter"}
    unknown = sorted(set(raw) - known)
    if unknown:
        print(f"--face has unknown keys: {', '.join(unknown)}",
              file=sys.stderr)
        raise SystemExit(2)
    for key in ("openness", "centroid", "laughter"):
        value = raw.get(key)
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(
                                      value, (int, float))):
            print(f"--face {key} must be a number",
                  file=sys.stderr)
            raise SystemExit(2)
    blend = raw.get("blendshapes")
    if blend is not None and (not isinstance(blend, dict)
                              or not all(
            isinstance(v, (int, float))
            and not isinstance(v, bool)
            for v in blend.values())):
        print("--face blendshapes must map names to numbers",
              file=sys.stderr)
        raise SystemExit(2)
    return FaceInput(
        blendshapes=blend,
        viseme=raw.get("viseme"),
        text=raw.get("text"),
        openness=raw.get("openness"),
        centroid=raw.get("centroid"),
        laughter=float(raw.get("laughter") or 0.0))
