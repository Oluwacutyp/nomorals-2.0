"""Mocap: cross-engine motion-capture state (artcraftx pattern port).

A thin surface over :mod:`nomorals.media.mocap` — the organ owns the
shared state store, the engine router, the BVH codec, the Kinect
bridge, the ingest pipeline and the MVN wire; the rig organ owns
the VTuber rig sessions. The tool only routes arguments and shapes
the reply.

The store is process-level shared state: every engine in this
process reads and writes the same store, and it lives as long as the
process does. ``save``/``load`` persist it as JSON for durability
across restarts — ``load`` restores into the same store object, so
every holder sees the restored state. Writes output files, so
FS_WRITE.

Wave 211 parity composition: ``mocap_query`` composes the same
organ exactly — no second store, router, rig/ingest/MVN session
registry — behind status/home/actions/channels/engines/categories/
subscribers/route/read/snapshot/rig_list/rig_status/ingest_status/
mvn_status/mvn_names/kinect_status reads (paged, creating nothing)
and register/publish/claim/release/subscribe/poll/unsubscribe/
bvh_write/bvh_read/kinect_fixture/kinect_record/kinect_playback/
save/load/rig_load/rig_pose/rig_render/rig_drive/rig_export/
ingest_start/ingest_stop/ingest_tick/ingest_publish/mvn_listen/
mvn_send/mvn_replay/mvn_stop/mvn_decode (POST-only, so a publish
payload, a subscriber payload, a rig frame/face/text, a path and
recording tags never ride a query string). The brain tool, chat
and CLI delegate to the same query, legacy shapes kept. Validation
runs before any channel, engine, session, file, device or socket
is touched — a duplicate ingest/MVN start opens no device and
binds no socket, a damaged store load leaves the live store
running, a BVH/rig export refused by channel ownership writes no
file. Names and paths are never echoed in errors.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.mocap import (
    BvhExporter,
    KinectProducer,
    MocapStateStore,
    default_router,
    load_bvh_json,
)
from ..media.rig import FaceInput

__all__ = [
    "MOCAP_QUERY_ACTIONS",
    "format_mocap_query",
    "mocap",
    "mocap_is_write",
    "mocap_query",
    "mocap_sync",
    "register",
]

MOCAP_QUERY_ACTIONS = (
    "status", "home", "actions", "channels", "engines",
    "categories", "subscribers", "route", "read", "snapshot",
    "rig_list", "rig_status", "ingest_status", "mvn_status",
    "mvn_names", "kinect_status",
    "register", "publish", "claim", "release", "subscribe",
    "poll", "unsubscribe", "bvh_write", "bvh_read",
    "kinect_fixture", "kinect_record", "kinect_playback",
    "save", "load",
    "rig_load", "rig_pose", "rig_render", "rig_drive",
    "rig_export",
    "ingest_start", "ingest_stop", "ingest_tick",
    "ingest_publish",
    "mvn_listen", "mvn_send", "mvn_replay", "mvn_stop",
    "mvn_decode")
_ACTIONS = MOCAP_QUERY_ACTIONS
_MC_ALIASES = {"catalogue": "actions", "catalog": "actions"}
_MC_WRITE_ACTIONS = frozenset(MOCAP_QUERY_ACTIONS[16:])
_MC_SOURCE = (
    "Devon mocap organ (nomorals.media.mocap + nomorals.media.rig "
    "— one shared cross-engine state store with channel ownership, "
    "staleness flags and subscriber polls, an engine router, BVH "
    "read/write, the Kinect depth/point-cloud bridge and ingest "
    "pipeline, the Xsens MVN wire, and the VTuber rig sessions; "
    "the store, router and session registries are the shared "
    "process-level ones chat, CLI and the brain tool already use, "
    "provenance the owner's own takes, recordings and captures)")
_MC_RELEVANCE = {
    "query": ("actions", "channels", "engines", "categories",
              "subscribers", "snapshot", "rig_list",
              "ingest_status", "mvn_status", "mvn_names"),
    "name": ("register", "publish", "read", "claim", "release",
             "subscribe", "poll", "unsubscribe",
             "rig_load", "rig_pose", "rig_render", "rig_drive",
             "rig_export", "rig_status",
             "ingest_start", "ingest_stop", "ingest_status",
             "ingest_tick",
             "mvn_listen", "mvn_send", "mvn_replay", "mvn_stop",
             "mvn_status"),
    "value": ("route", "publish", "claim", "release"),
    "path": ("bvh_write", "bvh_read", "kinect_fixture",
             "kinect_playback", "load", "rig_drive",
             "rig_export", "ingest_start", "ingest_publish",
             "mvn_replay", "mvn_decode"),
    "output": ("bvh_write", "kinect_record", "save",
               "rig_render", "rig_drive", "rig_export"),
}
_MC_PARAMS: dict[str, frozenset[str]] = {
    "register": frozenset(
        ("produces", "consumes", "configured", "note")),
    "publish": frozenset(("payload", "kind", "max_age_s")),
    "read": frozenset(("since_seq", "require_fresh", "max_age_s")),
    "subscribe": frozenset(("channels", "payload")),
    "kinect_record": frozenset(
        ("frames", "device_index", "timeout_ms", "tags", "imu",
         "color_format", "color_resolution", "depth_mode",
         "camera_fps")),
    "kinect_playback": frozenset(
        ("op", "count", "direction", "origin", "seek_usec",
         "name", "track")),
    "rig_load": frozenset(
        ("rig_path", "remap_dialect", "remap_path", "width",
         "height", "fps", "smooth")),
    "rig_pose": frozenset(
        ("frame", "face", "from_store", "channel",
         "require_fresh")),
    "rig_drive": frozenset(("text",)),
    "rig_export": frozenset(("text",)),
    "ingest_start": frozenset(
        ("source", "source_dir", "fps", "wide", "depth_cull_mm",
         "left_cull_mm", "right_cull_mm", "xoff_mm", "yoff_mm",
         "zoff_mm", "stride", "max_frames", "zmq_endpoint",
         "zmq_mode", "zmq_send_timeout_ms", "publish_store",
         "publish_zmq", "device_index", "timeout_ms")),
    "ingest_publish": frozenset(
        ("source", "source_dir", "fps", "wide", "depth_cull_mm",
         "left_cull_mm", "right_cull_mm", "xoff_mm", "yoff_mm",
         "zoff_mm", "stride", "max_frames", "zmq_endpoint",
         "zmq_mode", "zmq_send_timeout_ms", "publish_store",
         "publish_zmq", "device_index", "timeout_ms")),
    "ingest_tick": frozenset(("frames",)),
    "mvn_listen": frozenset(("host", "port", "legacy")),
    "mvn_send": frozenset(("host", "port", "avatar_id")),
    "mvn_replay": frozenset(
        ("host", "port", "pace_ms", "loop_gap_ms")),
}

_STORE = MocapStateStore()
_ROUTER = default_router()
_EXPORTER = BvhExporter()

_FIXTURES = (Path(__file__).resolve().parents[2]
             / "tests" / "fixtures" / "kinect")


def mocap_is_write(action: Any) -> bool:
    """True when the action carries content/a path or writes
    (POST-only): publish/subscribe carry payloads, rig_pose a
    frame/face, the rest mutate the store, a session, a file, a
    device or a socket. Poll advances a cursor, so it writes."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _MC_ALIASES.get(act, act) in _MC_WRITE_ACTIONS


def _params(params: dict | None) -> dict:
    return dict(params or {})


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
    """Explicit home, then the context's, then NM_HOME, then
    ~/.nomorals. A blank NM_HOME is unset, never a relative
    folder. Home names where Devon's files live; a read never
    creates it."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home))
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    raw = (os.environ.get("NM_HOME") or "").strip()
    return os.path.expanduser(raw or "~/.nomorals")


def _mc_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _MC_SOURCE, **extra}
    out["reply"] = format_mocap_query(out)
    return out


def _mc_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _classify(exc: Exception) -> str:
    kind = str(getattr(exc, "kind", "") or "")
    if kind in ("unknown_channel", "unknown_engine",
                "unknown_subscriber", "unknown_session",
                "unknown_category", "empty_channel", "no_take",
                "missing_bvh", "missing_take", "missing_store",
                "missing_fixture", "missing_pcap",
                "missing_source_dir", "no_depth",
                "engine_not_configured", "no_device"):
        return "not_found"
    if kind in ("channel_ownership", "duplicate_engine",
                "duplicate_session", "duplicate_subscriber",
                "corrupt_store", "bad_store_path",
                "bad_output_path", "already_running", "running",
                "not_a_sender", "not_a_replayer",
                "target_mismatch", "empty_pcap"):
        return "refused"
    if kind in ("missing_pil", "missing_pyzmq", "no_sdk",
                "sdk_mismatch", "udp_unavailable", "no_store",
                "save_failed", "write_failed", "record_failed",
                "device_failed", "capture_failed",
                "calibration_failed"):
        return "unavailable"
    if kind.startswith("bad_") or kind in (
            "unknown_source", "source_closed"):
        return "bad_input"
    if isinstance(exc, ValueError) and not kind:
        # Wave 214: a plain ValueError from organ validation
        # (unknown color_format and friends) is the caller's
        # bad input, not an upstream failure.
        return "bad_input"
    if kind in ("stale_channel",):
        return "refused"
    return "upstream"


def _scrub(message: str, *secrets: str) -> str:
    text = str(message or "mocap failed")
    for secret in secrets:
        if secret:
            text = text.replace(secret, "that name").replace(
                os.path.expanduser(secret), "that name")
    return text


# -- strict argument validation (before anything is touched) ------

def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) \
        and not isinstance(value, bool) and math.isfinite(value)


def _check_params(action: str, args: dict) -> str | None:
    """Type-check every params value for the action. Returns an
    error message or None. Falsy-but-real values (0, False, "",
    []) are honoured; garbage types and the word "false" are
    refused by name."""
    def int_range(key: str, low: int,
                  high: int | None = None) -> str | None:
        if key not in args or args[key] is None:
            return None
        value = args[key]
        if not _is_int(value) or value < low or (
                high is not None and value > high):
            bound = f"{low}..{high}" if high is not None \
                else f">= {low}"
            return f"{key} must be an integer {bound}"
        return None

    def number(key: str, *, positive: bool = False,
               low: float | None = None,
               high: float | None = None) -> str | None:
        if key not in args or args[key] is None:
            return None
        value = args[key]
        if not _is_number(value) or (positive and value <= 0) \
                or (low is not None and value < low) \
                or (high is not None and value > high):
            return f"{key} must be a number" + (
                " > 0" if positive else "")
        return None

    def boolean(key: str) -> str | None:
        if key in args and args[key] is not None and not isinstance(
                args[key], bool):
            return (f"{key} must be true or false — the word "
                    "\"false\" never counts as true")
        return None

    def string(key: str) -> str | None:
        if key in args and args[key] is not None and (
                not isinstance(args[key], str)
                or "\x00" in args[key]):
            return f"{key} must be a string"
        return None

    def name_list(key: str) -> str | None:
        if key not in args or args[key] is None:
            return None
        value = args[key]
        if isinstance(value, (str, bytes)) or not isinstance(
                value, (list, tuple)) or any(
                not isinstance(v, str) or not v.strip()
                for v in value):
            return (f"{key} must be a list of names — a bare "
                    "string is never char-split")
        return None

    checks: list[str | None] = []
    if action == "register":
        checks += [name_list("produces"), name_list("consumes"),
                   boolean("configured"), string("note")]
    elif action == "publish":
        if "payload" not in args or args["payload"] is None:
            return ("publish needs params.payload (0, false, \"\" "
                    "and [] are real payloads)")
        try:
            json.dumps(args["payload"])
        except (TypeError, ValueError):
            return "payload must be JSON-serialisable"
        if args.get("kind", "snapshot") not in ("snapshot",
                                                "delta"):
            return "kind must be snapshot or delta"
        checks += [number("max_age_s", positive=True)]
    elif action == "read":
        checks += [int_range("since_seq", 0),
                   boolean("require_fresh"),
                   number("max_age_s", positive=True)]
    elif action == "subscribe":
        err = name_list("channels")
        if err:
            return err
        if not args.get("channels"):
            return "subscribe needs params.channels"
        if "payload" in args:
            try:
                json.dumps(args["payload"])
            except (TypeError, ValueError):
                return "payload must be JSON-serialisable"
    elif action == "kinect_record":
        checks += [int_range("frames", 0),
                   int_range("device_index", 0),
                   int_range("timeout_ms", 1), boolean("imu"),
                   string("color_format"),
                   string("color_resolution"),
                   string("depth_mode"), string("camera_fps")]
        tags = args.get("tags")
        if tags is not None and (not isinstance(tags, dict)
                                 or not all(
                    isinstance(k, str) and isinstance(v, str)
                    for k, v in tags.items())):
            return "tags must be an object of strings"
    elif action == "kinect_playback":
        if args.get("op", "info") not in (
                "info", "read", "imu", "tag", "attachment",
                "tracks", "data"):
            return ("op must be info|read|imu|tag|attachment|"
                    "tracks|data")
        if args.get("direction", "next") not in ("next",
                                                 "previous"):
            return "direction must be next|previous"
        if str(args.get("origin") or "begin").lower() not in (
                "begin", "end", "device-time"):
            return "origin must be begin|end|device-time"
        checks += [int_range("count", 0),
                   int_range("seek_usec", 0),
                   string("name"), string("track"),
                   string("op"), string("direction"),
                   string("origin")]
        if args.get("op") in ("tag", "attachment") \
                and not str(args.get("name") or "").strip():
            return f"op={args['op']} needs params.name"
        if args.get("op") == "data" \
                and not str(args.get("track") or "").strip():
            return "op=data needs params.track"
    elif action == "rig_load":
        checks += [string("rig_path"), string("remap_path"),
                   string("remap_dialect"),
                   int_range("width", 64), int_range("height", 64),
                   number("fps", positive=True),
                   number("smooth", low=0.0, high=1.0)]
    elif action == "rig_pose":
        checks += [boolean("from_store"), boolean("require_fresh"),
                   string("channel")]
        frame = args.get("frame")
        if frame is not None:
            if not isinstance(frame, dict):
                return "frame must be {joint: [values]}"
            for joint, values in frame.items():
                if not isinstance(joint, str) or isinstance(
                        values, (str, bytes)) or not isinstance(
                        values, (list, tuple)) or any(
                        not _is_number(v) for v in values):
                    return ("frame values must be finite numbers "
                            "per joint — a bare string is never "
                            "char-split")
        face = args.get("face")
        if face is not None:
            err = _check_face(face)
            if err:
                return err
    elif action in ("rig_drive", "rig_export"):
        checks += [string("text")]
    elif action in ("ingest_start", "ingest_publish"):
        if args.get("source", "fixture") not in (
                "live", "fixture", "file"):
            return "source must be live|fixture|file"
        if args.get("zmq_mode", "bind") not in ("bind",
                                                "connect"):
            return "zmq_mode must be bind|connect"
        checks += [
            string("source"), string("source_dir"),
            string("zmq_endpoint"), string("zmq_mode"),
            number("fps", positive=True),
            boolean("wide"), boolean("publish_store"),
            boolean("publish_zmq"),
            int_range("depth_cull_mm", -10**9),
            int_range("left_cull_mm", -10**9),
            int_range("right_cull_mm", -10**9),
            int_range("xoff_mm", -10**9),
            int_range("yoff_mm", -10**9),
            int_range("zoff_mm", -10**9),
            int_range("stride", 1), int_range("max_frames", 0),
            int_range("zmq_send_timeout_ms", 0),
            int_range("device_index", 0),
            int_range("timeout_ms", 1)]
    elif action == "ingest_tick":
        checks += [int_range("frames", 1)]
    elif action == "mvn_listen":
        checks += [string("host"), int_range("port", 1, 65535),
                   boolean("legacy")]
    elif action == "mvn_send":
        checks += [string("host"), int_range("port", 1, 65535),
                   int_range("avatar_id", 0, 255)]
    elif action == "mvn_replay":
        checks += [string("host"), int_range("port", 1, 65535),
                   number("pace_ms", low=0.0),
                   number("loop_gap_ms", low=0.0)]
    for err in checks:
        if err:
            return err
    return None


def _check_face(face: Any) -> str | None:
    if not isinstance(face, dict):
        return "face must be an object"
    known = {"blendshapes", "viseme", "text", "openness",
             "centroid", "laughter"}
    unknown = sorted(set(face) - known)
    if unknown:
        return f"face has unknown keys: {', '.join(unknown)}"
    blend = face.get("blendshapes")
    if blend is not None and (not isinstance(blend, dict)
                              or not all(
            isinstance(k, str) and _is_number(v)
            for k, v in blend.items())):
        return "face.blendshapes must map names to numbers"
    for key in ("viseme", "text"):
        if face.get(key) is not None and not isinstance(
                face[key], str):
            return f"face.{key} must be a string"
    for key in ("openness", "centroid", "laughter"):
        if face.get(key) is not None and not _is_number(face[key]):
            return f"face.{key} must be a number"
    return None


def _rig_face(raw: Any) -> FaceInput | None:
    """params.face dict -> FaceInput (already validated)."""
    if raw is None:
        return None
    blend = raw.get("blendshapes")
    return FaceInput(
        blendshapes=(dict(blend) if blend is not None else None),
        viseme=(raw["viseme"] if raw.get("viseme") else None),
        text=(raw["text"] if raw.get("text") else None),
        openness=(float(raw["openness"])
                  if raw.get("openness") is not None else None),
        centroid=(float(raw["centroid"])
                  if raw.get("centroid") is not None else None),
        laughter=float(raw.get("laughter") or 0.0))


def _ingest_options(args: dict) -> tuple[str, str, Any]:
    """Validated params -> (source, source_dir, IngestOptions).
    Falsy-but-real values are honoured: fps=0 was already refused,
    max_frames=0 runs until stopped, zmq_send_timeout_ms=0 is a
    real no-wait, device_index=0 is the first device."""
    from ..media.mocap.ingest import IngestOptions

    source = args.get("source") or "fixture"
    source_dir = args.get("source_dir") or ""
    options = IngestOptions(
        fps=float(args["fps"]) if args.get("fps") is not None
        else 30.0,
        wide=bool(args.get("wide", False)),
        depth_cull_mm=int(args.get("depth_cull_mm") or 0),
        left_cull_mm=int(args.get("left_cull_mm") or 0),
        right_cull_mm=int(args.get("right_cull_mm") or 0),
        xoff_mm=int(args.get("xoff_mm") or 0),
        yoff_mm=int(args.get("yoff_mm") or 0),
        zoff_mm=int(args.get("zoff_mm") or 0),
        stride=int(args["stride"]) if args.get("stride")
        is not None else 16,
        max_frames=int(args.get("max_frames") or 0),
        zmq_endpoint=args.get("zmq_endpoint") or "tcp://*:8888",
        zmq_mode=args.get("zmq_mode") or "bind",
        zmq_send_timeout_ms=int(args["zmq_send_timeout_ms"])
        if args.get("zmq_send_timeout_ms") is not None else 1000,
        publish_store=bool(args.get("publish_store", True)),
        publish_zmq=bool(args.get("publish_zmq", True)),
        device_index=int(args.get("device_index") or 0),
        timeout_ms=int(args["timeout_ms"])
        if args.get("timeout_ms") is not None else 1000)
    options.validate()
    return source, source_dir, options


def _kinect_config(args: dict) -> Any:
    """Validated params -> DeviceConfig."""
    from ..hardware.kinect.device import DeviceConfig
    from ..hardware.kinect.enums import (
        ColorResolution,
        DepthMode,
        Fps,
        ImageFormat,
    )

    formats = {"MJPG": ImageFormat.COLOR_MJPG,
               "NV12": ImageFormat.COLOR_NV12,
               "YUY2": ImageFormat.COLOR_YUY2,
               "BGRA32": ImageFormat.COLOR_BGRA32}
    resolutions = {"OFF": ColorResolution.OFF,
                   "720P": ColorResolution.RES_720P,
                   "1080P": ColorResolution.RES_1080P,
                   "1440P": ColorResolution.RES_1440P,
                   "1536P": ColorResolution.RES_1536P,
                   "2160P": ColorResolution.RES_2160P,
                   "3072P": ColorResolution.RES_3072P}
    modes = {"OFF": DepthMode.OFF,
             "NFOV_2X2BINNED": DepthMode.NFOV_2X2BINNED,
             "NFOV_UNBINNED": DepthMode.NFOV_UNBINNED,
             "WFOV_2X2BINNED": DepthMode.WFOV_2X2BINNED,
             "WFOV_UNBINNED": DepthMode.WFOV_UNBINNED,
             "PASSIVE_IR": DepthMode.PASSIVE_IR}
    rates = {"5": Fps.FPS_5, "15": Fps.FPS_15, "30": Fps.FPS_30}
    fmt = str(args.get("color_format") or "MJPG").upper()
    res = str(args.get("color_resolution") or "720P").upper()
    mode = str(args.get("depth_mode") or "WFOV_2X2BINNED").upper()
    rate = str(args.get("camera_fps") or "30")
    if fmt not in formats:
        raise ValueError(f"unknown color_format {fmt!r}; use one of "
                         f"{', '.join(sorted(formats))}")
    if res not in resolutions:
        raise ValueError(f"unknown color_resolution {res!r}; use one "
                         f"of {', '.join(sorted(resolutions))}")
    if mode not in modes:
        raise ValueError(f"unknown depth_mode {mode!r}; use one of "
                         f"{', '.join(sorted(modes))}")
    if rate not in rates:
        raise ValueError(f"unknown camera_fps {rate!r}; use one of "
                         f"{', '.join(sorted(rates))}")
    return DeviceConfig(color_format=formats[fmt],
                        color_resolution=resolutions[res],
                        depth_mode=modes[mode],
                        camera_fps=rates[rate])


def _frame_summary(frame: Any) -> dict[str, Any] | None:
    if frame is None:
        return None
    return {"format": frame.fmt.name, "width": frame.width,
            "height": frame.height, "stride": frame.stride,
            "bytes": len(frame.data),
            "device_timestamp_usec": frame.device_timestamp_usec,
            "system_timestamp_nsec": frame.system_timestamp_nsec}


def _capture_summary(capture: Any) -> dict[str, Any]:
    return {"color": _frame_summary(capture.color),
            "depth": _frame_summary(capture.depth),
            "ir": _frame_summary(capture.ir),
            "temperature_c": capture.temperature_c}


def _mvn_name_map() -> dict[str, str]:
    """Take joint names to Xsens names, through the shared rig
    bone: BVH joint -> rig bone (bvh dialect), rig bone ->
    Xsens name (inverse xsens dialect)."""
    from ..media.rig import default_remap
    bvh = default_remap("bvh").mapping
    xsens = default_remap("xsens").mapping
    bone_to_xsens = {bone: name for name, bone in xsens.items()}
    return {joint: bone_to_xsens[bone]
            for joint, bone in bvh.items()
            if bone in bone_to_xsens}


def mocap_query(action: str = "status", *, query: str = "",
                name: str = "", value: str = "",
                path: str = "", output: str = "",
                params: dict | None = None,
                limit: Any = 20, offset: Any = 0,
                home: Any = None,
                context: Any = None) -> dict[str, Any]:
    """Compose the mocap organ exactly. ``name`` is the primary
    named thing (engine/channel/subscriber/session), ``value``
    the secondary (engine for publish/claim/release, category for
    route), ``path`` a source file/dir, ``output`` a target,
    ``params`` the organ options for the action. ``limit``/
    ``offset`` page every list with count/total/has_more and no
    repeat or skip. Validation runs before any channel, engine,
    session, file, device or socket is touched; reads create
    nothing (the rig default session is not materialised by a
    read)."""
    if action is not None and not isinstance(action, str):
        return _mc_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _MC_ALIASES.get(raw, raw)
    if action not in MOCAP_QUERY_ACTIONS:
        return _mc_err(
            "unknown mocap action — one of "
            f"{', '.join(MOCAP_QUERY_ACTIONS)}", action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if not _is_int(val):
            return _mc_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _mc_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "name": name, "value": value,
              "path": path, "output": output}
    for fname, val in fields.items():
        if val is not None and not isinstance(val, str):
            return _mc_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (val or "").strip()
        if "\x00" in fields[fname]:
            return _mc_err(f"{fname} must be plain text",
                           action=action)
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _mc_err("home must be a path string", action=action)
    if params is not None and not isinstance(params, dict):
        return _mc_err("params must be an object", action=action)
    args = _params(params)
    if not all(isinstance(k, str) for k in args):
        return _mc_err("params keys must be strings",
                       action=action)
    allowed_params = _MC_PARAMS.get(action, frozenset())
    unknown = sorted(set(args) - allowed_params)
    if unknown:
        return _mc_err(
            f"{action} does not take params (unknown keys): "
            f"{', '.join(unknown)}", action=action)
    err = _check_params(action, args)
    if err:
        return _mc_err(err, action=action)
    for fname, actions in _MC_RELEVANCE.items():
        if fields[fname] and action not in actions:
            return _mc_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    # Required fields, still before anything is touched.
    session_name = fields["name"] or "default"
    if action in ("register", "publish", "read", "claim",
                  "release", "subscribe", "poll", "unsubscribe") \
            and not fields["name"]:
        return _mc_err(f"{action} needs a name", action=action)
    if action in ("publish", "claim", "release") \
            and not fields["value"]:
        return _mc_err(f"{action} needs value=<engine>",
                       action=action)
    if action == "route" and not fields["value"]:
        return _mc_err("route needs value=<category>",
                       action=action)
    if action in ("bvh_write", "bvh_read", "kinect_playback",
                  "load", "rig_drive", "rig_export",
                  "mvn_replay", "mvn_decode") \
            and not fields["path"]:
        return _mc_err(f"{action} needs a path", action=action)
    if action in ("bvh_write", "kinect_record", "save",
                  "rig_render", "rig_export") \
            and not fields["output"]:
        return _mc_err(f"{action} needs an output path",
                       action=action)
    if action in ("ingest_start", "ingest_publish") \
            and fields["path"] and args.get("source_dir"):
        return _mc_err(
            f"{action} takes path=<frames dir> or "
            "params.source_dir, not both", action=action)

    home_path = _resolve_home(context, home)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(MOCAP_QUERY_ACTIONS),
        "post_only": [a for a in MOCAP_QUERY_ACTIONS
                      if mocap_is_write(a)],
        "source": _MC_SOURCE}
    q = fields["query"].lower()
    secrets = tuple(
        [fields["name"], fields["value"], fields["path"],
         fields["output"]]
        + [str(args[k]) for k in
           ("rig_path", "remap_path", "source_dir", "host")
           if args.get(k)])

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out["reply"] = format_mocap_query(out)
        return out

    def _catalogue(rows: list[dict[str, Any]], key: str,
                   **extra: Any):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _mc_page(rows, limit, offset)
        return _finish({**base, key: page, **meta, **extra})

    def _fail(exc: Exception) -> dict[str, Any]:
        return _mc_err(
            _scrub(str(exc), *secrets), kind=_classify(exc),
            action=action,
            organ_kind=str(getattr(exc, "kind", "") or ""))

    def _file_precheck(raw_path: str, what: str):
        target = Path(os.path.expanduser(raw_path))
        if target.is_dir():
            return _mc_err(f"that {what} path is a directory",
                           kind="refused", action=action)
        if not target.is_file():
            return _mc_err(f"no such {what} file",
                           kind="not_found", action=action)
        return None

    def _output_precheck(raw_path: str):
        target = Path(os.path.expanduser(raw_path))
        if target.is_symlink() or target.is_dir():
            return _mc_err(
                "refusing to write through a symlink or onto "
                "a directory", kind="refused", action=action)
        return None

    try:
        return _mocap_dispatch(
            action, fields, args, base, q, session_name,
            home_path, limit, offset, _finish, _catalogue,
            _fail, _file_precheck, _output_precheck)
    except Exception as exc:  # noqa: BLE001 - named, not raised
        return _fail(exc)


def _mocap_dispatch(action, fields, args, base, q, session_name,
                    home_path, limit, offset, _finish,
                    _catalogue, _fail, _file_precheck,
                    _output_precheck) -> dict[str, Any]:
    # -- catalogue / registry reads create nothing ----------------
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": mocap_is_write(a)}
             for a in MOCAP_QUERY_ACTIONS], "catalogue")
    if action == "home":
        from ..media.rig import list_sessions as rig_sessions
        return _finish({**base, "home": home_path,
                        "channels": len(_STORE.channels()),
                        "engines": len(_STORE.engines()),
                        "subscribers": len(_STORE.subscribers()),
                        "rig_sessions": len(rig_sessions(
                            create_default=False)),
                        "note": ("the store, router and session "
                                 "registries are process-level; "
                                 "home is never created by a "
                                 "read")})
    if action == "status":
        from ..media.mocap.ingest import list_sessions as ingest_list
        from ..media.mocap.mvn import list_sessions as mvn_list
        from ..media.rig import list_sessions as rig_list
        summaries = _STORE.channel_summaries()
        return _finish({**base,
                        "channels": [r["name"] for r in summaries],
                        "channel_rows": summaries,
                        "engines": _STORE.engines(),
                        "router_engines": _ROUTER.engines(),
                        "router_categories": _ROUTER.categories(),
                        "subscribers": _STORE.subscribers(),
                        "rig_sessions": len(rig_list(
                            create_default=False)),
                        "ingest_sessions": len(ingest_list()),
                        "mvn_sessions": len(mvn_list()),
                        "home": home_path})
    if action == "channels":
        return _catalogue(_STORE.channel_summaries(), "channels")
    if action == "engines":
        return _catalogue(_ROUTER.engines(), "engines",
                          store_engines=_STORE.engines())
    if action == "categories":
        return _catalogue(
            [{"name": c} for c in _ROUTER.categories()],
            "categories")
    if action == "subscribers":
        return _catalogue(_STORE.subscriber_summaries(),
                          "subscribers")
    if action == "route":
        return _finish({**base, **_ROUTER.route(fields["value"]),
                        "category": fields["value"]})
    if action == "read":
        view = _STORE.read(
            fields["name"],
            since_seq=args.get("since_seq"),
            require_fresh=bool(args.get("require_fresh", False)),
            max_age_s=args.get("max_age_s"))
        if "changes" in view:
            page, meta = _mc_page(view["changes"], limit, offset)
            view = {**view, "changes": page, **meta}
        return _finish({**base, **view})
    if action == "snapshot":
        snap = _STORE.snapshot()
        rows = [snap["channels"][name]
                for name in sorted(snap["channels"])]
        return _catalogue(rows, "channels",
                          engines=snap["engines"], at=snap["at"])
    if action == "kinect_status":
        from ..hardware.kinect import probe
        report = probe()
        return _finish({**base,
                        "sdk_present": report.sdk_present,
                        "record_sdk_present":
                            report.record_sdk_present,
                        "record_sdk_path": report.record_sdk_path,
                        "device_count": report.device_count,
                        "summary": report.summary()})

    # -- store writes ---------------------------------------------
    if action == "register":
        record = _STORE.register_engine(
            fields["name"],
            produces=tuple(args.get("produces") or ()),
            consumes=tuple(args.get("consumes") or ()),
            configured=bool(args.get("configured", True)),
            note=args.get("note") or "")
        return _finish({**base, **record})
    if action == "publish":
        receipt = _STORE.write(
            fields["name"], fields["value"], args["payload"],
            kind=args.get("kind") or "snapshot",
            max_age_s=args.get("max_age_s"))
        return _finish({**base, **receipt})
    if action == "claim":
        return _finish({**base, **_STORE.claim(
            fields["name"], fields["value"])})
    if action == "release":
        return _finish({**base, **_STORE.release(
            fields["name"], fields["value"])})
    if action == "subscribe":
        return _finish({**base, **_STORE.subscribe(
            fields["name"], list(args["channels"]),
            payload=args.get("payload"))})
    if action == "poll":
        result = _STORE.poll(fields["name"])
        updates = result["updates"]
        keys = sorted(updates)
        page_keys, meta = _mc_page(keys, limit, offset)
        return _finish({**base, **result,
                        "updates": {k: updates[k]
                                    for k in page_keys},
                        **meta})
    if action == "unsubscribe":
        _STORE.unsubscribe(fields["name"])
        return _finish({**base, "subscriber": fields["name"]})
    if action == "save":
        bad = _output_precheck(fields["output"])
        if bad:
            return bad
        return _finish({**base, **_STORE.save(fields["output"])})
    if action == "load":
        bad = _file_precheck(fields["path"], "store")
        if bad:
            return bad
        # load_into validates the whole document before swapping
        # and keeps the shared store's identity.
        return _finish({**base, **_STORE.load_into(fields["path"])})

    # -- BVH / Kinect bridge --------------------------------------
    if action == "bvh_write":
        bad = _file_precheck(fields["path"], "take") \
            or _output_precheck(fields["output"])
        if bad:
            return bad
        owner = _STORE.peek_owner("bvh")
        if owner is not None and owner != "bvh":
            return _mc_err(
                "cannot write channel 'bvh': owned by another "
                "engine", kind="refused", action=action)
        take = load_bvh_json(fields["path"])
        return _finish({**base, **_EXPORTER.export_frames(
            take["skeleton"], take["frames"], fields["output"],
            store=_STORE)})
    if action == "bvh_read":
        bad = _file_precheck(fields["path"], "BVH")
        if bad:
            return bad
        result = _EXPORTER.read_bvh(fields["path"])
        joints = [{"name": j} for j in result["joints"]]
        page, meta = _mc_page(joints, limit, offset)
        return _finish({**base, **result,
                        "joint_rows": page, **meta})
    if action == "kinect_fixture":
        fixtures = fields["path"] or str(_FIXTURES)
        target = Path(os.path.expanduser(fixtures))
        if target.exists() and not target.is_dir():
            return _mc_err("fixtures path is not a directory",
                           kind="refused", action=action)
        if not target.is_dir():
            return _mc_err("no such fixtures directory",
                           kind="not_found", action=action)
        for channel in ("depth", "pointcloud"):
            owner = _STORE.peek_owner(channel)
            if owner is not None and owner != "kinect":
                return _mc_err(
                    f"cannot write channel '{channel}': owned "
                    "by another engine", kind="refused",
                    action=action)
        producer = KinectProducer(_STORE)
        return _finish({**base,
                        **producer.publish_fixture(fixtures)})
    if action in ("kinect_record", "kinect_playback"):
        return _finish({**base, **_kinect_dispatch(
            action, fields, args, _file_precheck,
            _output_precheck)})

    # -- rig -------------------------------------------------------
    if action.startswith("rig_"):
        return _rig_dispatch(
            action, fields, args, base, session_name, limit,
            offset, _finish, _catalogue, _file_precheck,
            _output_precheck)

    # -- ingest ----------------------------------------------------
    if action.startswith("ingest_"):
        return _ingest_dispatch(
            action, fields, args, base, session_name, limit,
            offset, _finish, _catalogue)

    # -- MVN -------------------------------------------------------
    if action.startswith("mvn_"):
        return _mvn_dispatch(
            action, fields, args, base, session_name, limit,
            offset, _finish, _catalogue, _file_precheck)

    return _mc_err(f"unhandled mocap action {action!r}",
                   kind="upstream", action=action)


def _kinect_dispatch(action, fields, args, _file_precheck,
                     _output_precheck) -> dict[str, Any]:
    import base64
    import contextlib
    import hashlib

    from ..hardware.kinect import record as krec
    from ..hardware.kinect.errors import PlaybackError
    from ..media.mocap.errors import MocapError

    if action == "kinect_record":
        bad = _output_precheck(fields["output"])
        if bad:
            raise MocapError(bad["error"], kind="bad_output_path")
        config = _kinect_config(args)
        return krec.record_live(
            fields["output"],
            int(args["frames"]) if args.get("frames") is not None
            else 30,
            device_index=int(args.get("device_index") or 0),
            config=config,
            tags=dict(args.get("tags") or {}),
            imu=bool(args.get("imu", True)),
            timeout_ms=int(args["timeout_ms"])
            if args.get("timeout_ms") is not None else 1000)
    bad = _file_precheck(fields["path"], "recording")
    if bad:
        raise MocapError(
            bad["error"],
            kind="missing_recording"
            if bad["error_kind"] == "not_found" else "bad_recording")
    op = args.get("op") or "info"
    count = int(args["count"]) if args.get("count") is not None \
        else 5
    direction = args.get("direction") or "next"
    origin_name = str(args.get("origin") or "begin").lower()
    origins = {"begin": krec.PlaybackSeekOrigin.BEGIN,
               "end": krec.PlaybackSeekOrigin.END,
               "device-time": krec.PlaybackSeekOrigin.DEVICE_TIME}
    with krec.Playback.open(fields["path"]) as playback:
        if op == "info":
            return playback.info()
        if op == "tracks":
            tracks = []
            for track_name in playback.track_names():
                entry: dict[str, Any] = {
                    "name": track_name,
                    "builtin": playback.track_is_builtin(
                        track_name)}
                with contextlib.suppress(PlaybackError):
                    entry["video_settings"] = (
                        playback.track_video_settings(track_name))
                codec = playback.track_codec_id(track_name)
                if codec is not None:
                    entry["codec_id"] = codec
                tracks.append(entry)
            return {"path": playback.path,
                    "track_count": len(tracks), "tracks": tracks}
        if op in ("read", "imu", "data") \
                and args.get("seek_usec") is not None:
            playback.seek(int(args["seek_usec"]),
                          origins[origin_name])
        if op == "read":
            read = (playback.previous_capture
                    if direction == "previous"
                    else playback.next_capture)
            captures = []
            eof = False
            for _ in range(count):
                capture = read()
                if capture is None:
                    eof = True
                    break
                captures.append(_capture_summary(capture))
            return {"path": playback.path,
                    "captures_returned": len(captures),
                    "eof": eof, "captures": captures}
        if op == "imu":
            read = (playback.previous_imu_sample
                    if direction == "previous"
                    else playback.next_imu_sample)
            samples = []
            eof = False
            for _ in range(count):
                sample = read()
                if sample is None:
                    eof = True
                    break
                samples.append(sample)
            return {"path": playback.path,
                    "samples_returned": len(samples),
                    "eof": eof, "samples": samples}
        if op == "data":
            track = str(args.get("track") or "").strip()
            read = (playback.previous_data_block
                    if direction == "previous"
                    else playback.next_data_block)
            blocks = []
            eof = False
            for _ in range(count):
                block = read(track)
                if block is None:
                    eof = True
                    break
                entry = {
                    "device_timestamp_usec":
                        block.device_timestamp_usec,
                    "size_bytes": len(block.data),
                    "sha256": hashlib.sha256(
                        block.data).hexdigest(),
                }
                if len(block.data) <= 1 << 20:
                    entry["data_base64"] = base64.b64encode(
                        block.data).decode("ascii")
                blocks.append(entry)
            return {"path": playback.path, "track": track,
                    "blocks_returned": len(blocks),
                    "eof": eof, "blocks": blocks}
        if op == "tag":
            tag_name = str(args.get("name") or "").strip()
            return {"path": playback.path, "name": tag_name,
                    "value": playback.get_tag(tag_name)}
        if op == "attachment":
            att_name = str(args.get("name") or "").strip()
            data = playback.get_attachment(att_name)
            if data is None:
                return {"path": playback.path, "name": att_name,
                        "value": None}
            entry = {"path": playback.path, "name": att_name,
                     "size_bytes": len(data),
                     "sha256": hashlib.sha256(data).hexdigest()}
            if len(data) <= 8 << 20:
                entry["data_base64"] = base64.b64encode(
                    data).decode("ascii")
            else:
                entry["note"] = ("attachment is larger than 8MB "
                                 "— not inlined")
            return entry
    raise ValueError(f"unknown kinect_playback op {op!r}")


def _rig_dispatch(action, fields, args, base, session_name,
                  limit, offset, _finish, _catalogue,
                  _file_precheck, _output_precheck):
    from ..media.mocap.bvh import SkeletonFrame
    from ..media.rig import (
        list_sessions,
        load_session,
        load_take_bvh,
        peek_session,
    )
    from ..media.rig.errors import RigError

    if action == "rig_list":
        return _catalogue(
            list_sessions(create_default=False), "sessions")
    if action == "rig_load":
        for key in ("rig_path", "remap_path"):
            if args.get(key):
                bad = _file_precheck(str(args[key]), key)
                if bad:
                    return bad
        session = load_session(
            session_name,
            rig_path=args.get("rig_path"),
            remap_dialect=args.get("remap_dialect") or "bvh",
            remap_path=args.get("remap_path"),
            width=int(args["width"])
            if args.get("width") is not None else 640,
            height=int(args["height"])
            if args.get("height") is not None else 360,
            fps=float(args["fps"])
            if args.get("fps") is not None else 15.0,
            smooth=float(args["smooth"])
            if args.get("smooth") is not None else 0.35)
        return _finish({**base, "name": session_name,
                        **session.to_dict()})
    session = peek_session(session_name)
    if session is None:
        return _mc_err(
            "no such rig session — load it first",
            kind="not_found", action=action,
            organ_kind="unknown_session")
    if action == "rig_status":
        return _finish({**base, "name": session_name,
                        **session.to_dict()})
    if action == "rig_pose":
        face = _rig_face(args.get("face"))
        if args.get("from_store"):
            pose = session.drive_from_store(
                _STORE,
                channel=args.get("channel") or "skeleton",
                require_fresh=bool(args.get("require_fresh",
                                            False)),
                face=face)
        else:
            raw = args.get("frame")
            frame = None
            if raw is not None:
                frame = SkeletonFrame(values={
                    str(joint): tuple(float(v) for v in values)
                    for joint, values in raw.items()})
            pose = session.drive_frame(frame, face)
        return _finish({**base, "session": session_name,
                        **pose.to_dict()})
    if action == "rig_render":
        bad = _output_precheck(fields["output"])
        if bad:
            return bad
        try:
            from PIL import Image
        except ImportError as exc:
            raise RigError(
                "rig rendering needs Pillow — it is not installed "
                "on this machine (pip install Pillow)",
                kind="missing_pil") from exc
        pose = session.drive_frame(None)
        rgb = session.render_frame(pose)
        target = Path(os.path.expanduser(fields["output"]))
        import io
        buffer = io.BytesIO()
        Image.frombytes("RGB", (session.width, session.height),
                        rgb).save(buffer, format="PNG")
        data = buffer.getvalue()
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=".rig-",
            suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp_name, target)
        except OSError as exc:
            Path(tmp_name).unlink(missing_ok=True)
            raise RigError(
                "cannot write the rendered PNG",
                kind="write_failed") from exc
        return _finish({**base, "path": str(target.resolve()),
                        "pose": pose.to_dict(),
                        "session": session_name})
    if action in ("rig_drive", "rig_export"):
        bad = _file_precheck(fields["path"], "BVH")
        if bad:
            return bad
        if action == "rig_export":
            bad = _output_precheck(fields["output"])
            if bad:
                return bad
            owner = _STORE.peek_owner("bvh")
            if owner is not None and owner != "bvh":
                return _mc_err(
                    "cannot write channel 'bvh': owned by "
                    "another engine", kind="refused",
                    action=action)
        elif fields["output"]:
            target = Path(os.path.expanduser(fields["output"]))
            if target.is_symlink() or (target.exists()
                                       and not target.is_dir()):
                return _mc_err(
                    "refusing to render through a symlink or "
                    "onto a file", kind="refused", action=action)
            try:
                import PIL  # noqa: F401
            except ImportError as exc:
                raise RigError(
                    "rig rendering needs Pillow — it is not "
                    "installed on this machine "
                    "(pip install Pillow)",
                    kind="missing_pil") from exc
        take = load_take_bvh(fields["path"])
        posed = session.drive_take(
            take["skeleton"], take["frames"],
            text=(args.get("text") or None))
        if action == "rig_export":
            return _finish({**base, **session.export_bvh(
                posed, fields["output"], store=_STORE),
                "session": session_name})
        if not fields["output"]:
            return _finish({**base, "session": session_name,
                            "frames": len(posed),
                            "visemes": [p.viseme for p in posed],
                            "rendered": "in-memory only — pass "
                                        "output=<dir> for PNG "
                                        "files"})
        return _finish({**base, "session": session_name,
                        "frames": len(posed),
                        "visemes": [p.viseme for p in posed],
                        "rendered": session.render_take(
                            posed, out_dir=fields["output"])})
    return _mc_err(f"unhandled mocap action {action!r}",
                   kind="upstream", action=action)


def _ingest_dispatch(action, fields, args, base, session_name,
                     limit, offset, _finish, _catalogue):
    from ..media.mocap.ingest import (
        drop_session,
        get_session,
        has_session,
        list_sessions,
        open_session,
        open_source,
        publish_one_frame,
    )

    if action == "ingest_status":
        if fields["name"]:
            if not has_session(session_name):
                return _mc_err(
                    "no such ingest session", kind="not_found",
                    action=action, organ_kind="unknown_session")
            return _finish({**base, "name": session_name,
                            **get_session(session_name).status()})
        return _catalogue(list_sessions(), "sessions")
    if action == "ingest_stop":
        if not has_session(session_name):
            return _mc_err(
                "no such ingest session", kind="not_found",
                action=action, organ_kind="unknown_session")
        return _finish({**base, **drop_session(session_name)})
    if action == "ingest_tick":
        if not has_session(session_name):
            return _mc_err(
                "no such ingest session", kind="not_found",
                action=action, organ_kind="unknown_session")
        session = get_session(session_name)
        frames = int(args["frames"]) \
            if args.get("frames") is not None else 1
        receipts = session.run(frames)
        page, meta = _mc_page(receipts, limit, offset)
        return _finish({**base, "session": session_name,
                        "receipts": page, **meta})
    # ingest_start / ingest_publish
    source, source_dir, options = _ingest_options(args)
    if fields["path"]:
        source_dir = fields["path"]
    if source == "file" and not source_dir:
        return _mc_err(
            "the file source needs a directory of recorded "
            "frames (path=<dir>)", kind="not_found",
            action=action, organ_kind="missing_source_dir")
    if source in ("file", "fixture") and source_dir:
        target = Path(os.path.expanduser(source_dir))
        if target.exists() and not target.is_dir():
            return _mc_err(
                "recorded-frames path is not a directory",
                kind="refused", action=action)
        if not target.is_dir():
            return _mc_err(
                "no such recorded-frames directory",
                kind="not_found", action=action)
    if options.publish_store:
        for channel in ("depth", "pointcloud"):
            owner = _STORE.peek_owner(channel)
            if owner is not None and owner != "kinect":
                return _mc_err(
                    f"cannot write channel '{channel}': owned "
                    "by another engine", kind="refused",
                    action=action)
    if action == "ingest_publish":
        return _finish({**base, **publish_one_frame(
            _STORE, source, options, source_dir=source_dir)})
    if has_session(session_name):
        return _mc_err(
            "ingest session already exists — stop and drop it "
            "first", kind="refused", action=action,
            organ_kind="duplicate_session")
    src = open_source(source, options, source_dir=source_dir)
    try:
        session = open_session(session_name, src, options,
                               store=_STORE)
    except Exception:
        src.close()
        raise
    try:
        started = session.start()
    except Exception:
        drop_session(session_name)
        raise
    return _finish({**base, "name": session_name, **started})


def _mvn_dispatch(action, fields, args, base, session_name,
                  limit, offset, _finish, _catalogue,
                  _file_precheck):
    from ..media.mocap.errors import MocapError
    from ..media.mocap.mvn import (
        MVN_DEFAULT_PORT,
        MVN_NAMES,
        MVN_SEGMENT_IDS,
        MvnReceiver,
        get_sender,
        get_session,
        has_session,
        list_sessions,
        read_pcap,
        start_receiver,
        start_replayer,
        start_sender,
        stop_session,
    )

    if action == "mvn_status":
        if fields["name"]:
            if not has_session(session_name):
                return _mc_err(
                    "no such MVN session", kind="not_found",
                    action=action, organ_kind="unknown_session")
            return _finish({**base, "name": session_name,
                            **get_session(session_name).to_dict()})
        return _catalogue(list_sessions(), "sessions")
    if action == "mvn_stop":
        if not has_session(session_name):
            return _mc_err(
                "no such MVN session", kind="not_found",
                action=action, organ_kind="unknown_session")
        return _finish({**base, **stop_session(session_name)})
    if action == "mvn_names":
        wire = [{"id": i + 1, "name": joint}
                for i, joint in enumerate(MVN_NAMES)]
        spec = [{"id": seg_id, "name": seg_name}
                for seg_id, seg_name in sorted(
                    MVN_SEGMENT_IDS.items())]
        q = fields["query"].lower()
        if q:
            wire = [r for r in wire if q in r["name"].lower()]
            spec = [r for r in spec if q in r["name"].lower()]
        page, meta = _mc_page(wire, limit, offset)
        return _finish({**base, "wire_2022": page,
                        "spec_23_segment": spec, **meta,
                        "note": ("wire_2022 is the 63-segment "
                                 "order a live 13 table reports; "
                                 "spec_23_segment is the spec "
                                 "§3.1 table (LeftFoot 23, "
                                 "LeftToe 24, no ID 22) for old "
                                 "captures")})
    if action == "mvn_listen":
        if has_session(session_name):
            return _mc_err(
                "MVN session already exists", kind="refused",
                action=action, organ_kind="duplicate_session")
        return _finish({**base, **start_receiver(
            session_name, _STORE,
            host=args.get("host") or "0.0.0.0",
            port=int(args["port"]) if args.get("port")
            is not None else MVN_DEFAULT_PORT,
            legacy=bool(args.get("legacy", False)))})
    if action == "mvn_send":
        host = args.get("host") or "127.0.0.1"
        port = int(args["port"]) if args.get("port") is not None \
            else MVN_DEFAULT_PORT
        avatar = int(args["avatar_id"]) \
            if args.get("avatar_id") is not None else 0
        if has_session(session_name):
            sender = get_sender(session_name)
            if sender.avatar_id != avatar:
                return _mc_err(
                    "MVN sender already runs with a different "
                    "avatar_id — stop it and start a new sender",
                    kind="refused", action=action,
                    organ_kind="target_mismatch")
        else:
            # Validate the take before creating the sender: a
            # no-take send leaves no session behind.
            try:
                view = _STORE.read("skeleton")
                payload = view["payload"]
                if not isinstance(payload, dict) \
                        or "skeleton" not in payload \
                        or not payload.get("frames"):
                    raise ValueError("no take")
            except Exception:
                return _mc_err(
                    "channel 'skeleton' holds no skeleton take",
                    kind="not_found", action=action,
                    organ_kind="no_take")
            start_sender(
                session_name, _STORE, host=host, port=port,
                name_map=_mvn_name_map(), avatar_id=avatar)
            sender = get_sender(session_name)
        return _finish({**base, "session": session_name,
                        **sender.send_frame(host, port)})
    if action == "mvn_replay":
        bad = _file_precheck(fields["path"], "pcap")
        if bad:
            return bad
        if has_session(session_name):
            return _mc_err(
                "MVN session already exists", kind="refused",
                action=action, organ_kind="duplicate_session")
        return _finish({**base, **start_replayer(
            session_name, fields["path"],
            host=args.get("host") or "127.0.0.1",
            port=int(args["port"]) if args.get("port")
            is not None else MVN_DEFAULT_PORT,
            pace_ms=float(args["pace_ms"])
            if args.get("pace_ms") is not None else 5.0,
            loop_gap_ms=float(args["loop_gap_ms"])
            if args.get("loop_gap_ms") is not None else 500.0)})
    if action == "mvn_decode":
        bad = _file_precheck(fields["path"], "pcap")
        if bad:
            return bad
        packets, pcap_counts = read_pcap(fields["path"])
        scratch = MocapStateStore()
        receiver = MvnReceiver(scratch)
        for packet in packets:
            receiver.feed(packet.payload)
        tables = {
            avatar: list(table.names)
            for avatar, table in receiver._tables.items()}
        last_frame = None
        try:
            view = scratch.read("skeleton")
            frames = view["payload"].get("frames") or []
            if frames:
                last_frame = frames[-1].get("Pelvis")
        except MocapError:
            pass
        return _finish({**base,
                        "pcap": str(Path(fields["path"])
                                    .expanduser().resolve()),
                        "pcap_counts": pcap_counts,
                        "datagrams": receiver.counts["datagrams"],
                        "frames": receiver.counts["frames"],
                        "tables": receiver.counts["tables"],
                        "dropped": receiver.counts["dropped"],
                        "dropped_by_reason":
                            dict(receiver.dropped_by_reason),
                        "table_names": tables,
                        "last_pelvis": last_frame})
    return _mc_err(f"unhandled mocap action {action!r}",
                   kind="upstream", action=action)


def format_mocap_query(out: dict[str, Any]) -> str:
    """The plain-words reply (TG/WA parity): one honest summary,
    the channel/session named, nothing invented."""
    if not out.get("ok"):
        return f"mocap: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "status":
        channels = out.get("channels") or []
        engines = [e["name"] for e in out.get("engines") or []]
        return ("mocap channels: "
                + (", ".join(channels) or "(none)")
                + " | engines: "
                + (", ".join(engines) or "(none)")
                + f" | rig {out.get('rig_sessions', 0)}, "
                f"ingest {out.get('ingest_sessions', 0)}, "
                f"mvn {out.get('mvn_sessions', 0)} session(s)")
    if action == "home":
        return (f"mocap home {out.get('home')} — "
                f"{out.get('channels', 0)} channel(s), "
                f"{out.get('engines', 0)} engine(s)")
    if action == "actions":
        names = [r["name"] for r in out.get("catalogue") or []]
        return (f"mocap actions ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "channels" and "engines" not in out:
        rows = out.get("channels") or []
        if not rows:
            return "no mocap channels yet — publish or claim one"
        return (f"{out.get('total', 0)} channel(s): " + ", ".join(
            f"{r['name']} (seq {r['seq']}"
            f"{', stale' if r['stale'] else ''}"
            f"{', empty' if r['empty'] else ''})" for r in rows))
    if action == "snapshot":
        rows = out.get("channels") or []
        return (f"mocap snapshot: {out.get('total', 0)} "
                "channel(s): " + (", ".join(
                    f"{r['channel']} seq {r.get('seq', 0)}"
                    for r in rows) or "(none)"))
    if action == "engines":
        rows = out.get("engines") or []
        return (f"{out.get('total', 0)} router engine(s): "
                + ", ".join(
                    f"{r['name']} "
                    f"({'configured' if r['configured'] else 'not configured'})"
                    for r in rows))
    if action == "categories":
        rows = out.get("categories") or []
        return ("mocap categories: "
                + ", ".join(r["name"] for r in rows))
    if action == "subscribers":
        rows = out.get("subscribers") or []
        if not rows:
            return "no mocap subscribers"
        return (f"{out.get('total', 0)} subscriber(s): "
                + ", ".join(
                    f"{r['name']} watching "
                    f"{', '.join(r['channels'])}" for r in rows))
    if action == "route":
        return (f"category {out.get('category')} routes to "
                f"engine {out.get('name')}")
    if action == "read":
        return (f"channel {out.get('channel')} seq "
                f"{out.get('seq')} by {out.get('writer')}"
                f"{' (stale)' if out.get('stale') else ''}")
    if action == "register":
        return f"engine {out.get('name')} registered"
    if action == "publish":
        return (f"published {out.get('kind')} to channel "
                f"{out.get('channel')} seq {out.get('seq')}")
    if action == "claim":
        return (f"channel {out.get('channel')} claimed by "
                f"{out.get('owner')}")
    if action == "release":
        return f"channel {out.get('channel')} released"
    if action == "subscribe":
        return (f"subscriber {out.get('subscriber')} watching "
                + ", ".join(out.get("channels") or []))
    if action == "poll":
        updates = out.get("updates") or {}
        changed = [name for name, view in updates.items()
                   if view.get("changes")]
        return (f"poll {out.get('subscriber')}: "
                + (f"changes on {', '.join(changed)}"
                   if changed else "no changes"))
    if action == "unsubscribe":
        return f"subscriber {out.get('subscriber')} unsubscribed"
    if action == "bvh_write":
        return (f"wrote {out.get('frames')} frames to "
                f"{out.get('path')}")
    if action == "bvh_read":
        return (f"BVH: {out.get('frames')} frames, "
                f"{len(out.get('joints') or [])} joints")
    if action == "kinect_fixture":
        return (f"kinect fixture published: "
                f"{out.get('points_sampled')} sampled points "
                f"of {out.get('points_total')}")
    if action == "kinect_status":
        return f"kinect: {out.get('summary')}"
    if action == "kinect_record":
        return (f"recorded {out.get('frames_written')} frames "
                f"to {out.get('path')}")
    if action == "kinect_playback":
        return f"kinect playback: {out.get('path')}"
    if action == "save":
        return (f"store saved to {out.get('path')} "
                f"({out.get('channels')} channels)")
    if action == "load":
        return ("store loaded: channels "
                + (", ".join(out.get("channels") or [])
                   or "(none)"))
    if action == "rig_list":
        rows = out.get("sessions") or []
        if not rows:
            return "no rig sessions loaded yet — rig_load first"
        return (f"{out.get('total', 0)} rig session(s): "
                + ", ".join(
                    f"{r['name']} ({r['rig']}, {r['bones']} bones)"
                    for r in rows))
    if action in ("rig_load", "rig_status"):
        return (f"rig {out.get('rig')} as {out.get('name')} "
                f"({out.get('bones')} bones, remap "
                f"{out.get('remap_dialect')}, "
                f"{out.get('width')}x{out.get('height')} "
                f"@{out.get('fps')}fps)")
    if action == "rig_pose":
        return (f"pose f:{out.get('seq')} viseme "
                f"{out.get('viseme')}"
                + (" STALE" if out.get("stale") else ""))
    if action == "rig_render":
        return f"rig pose rendered to {out.get('path')}"
    if action == "rig_drive":
        return (f"drove {out.get('frames')} frames through rig "
                f"{out.get('session')}")
    if action == "rig_export":
        return (f"exported {out.get('frames')} frames to "
                f"{out.get('path')}")
    if action == "ingest_status" and "sessions" in out:
        rows = out.get("sessions") or []
        if not rows:
            return "no ingest sessions running"
        return (f"{out.get('total', 0)} ingest session(s): "
                + ", ".join(
                    f"{r['name']} {r['state']} "
                    f"({r['frames']} frames)" for r in rows))
    if action in ("ingest_start", "ingest_status"):
        return (f"ingest {out.get('name')}: {out.get('state')} "
                f"({out.get('source')}) "
                f"frames={out.get('frames')} "
                f"points={out.get('points_total')}")
    if action == "ingest_stop":
        return f"ingest session {out.get('name')} stopped"
    if action == "ingest_tick":
        receipts = out.get("receipts") or []
        done = [r for r in receipts if r.get("frame") is not None]
        return (f"ingest {out.get('session')}: "
                f"{len(done)}/{out.get('total', 0)} frames")
    if action == "ingest_publish":
        if out.get("frame") is None:
            return (f"ingest publish dropped: "
                    f"{out.get('reason', 'unknown')}")
        return (f"ingest publish: frame {out.get('frame')} "
                f"{out.get('points')} points "
                f"({out.get('color')})")
    if action == "mvn_status" and "sessions" in out:
        rows = out.get("sessions") or []
        if not rows:
            return "mvn sessions: none"
        return (f"{out.get('total', 0)} mvn session(s): "
                + ", ".join(
                    f"{r['name']} {r['kind']} {r['target']}"
                    for r in rows))
    if action in ("mvn_listen", "mvn_replay", "mvn_status"):
        return (f"mvn {out.get('name')} {out.get('kind')} "
                f"{out.get('target')}")
    if action == "mvn_send":
        return (f"mvn {out.get('session')} sent sample "
                f"{out.get('sample')} "
                f"({out.get('segments')} segments, "
                f"{out.get('sent')} bytes)")
    if action == "mvn_stop":
        return f"mvn {out.get('name')} stopped"
    if action == "mvn_decode":
        counts = out.get("pcap_counts") or {}
        return (f"mvn decode: {counts.get('packets')} packets, "
                f"{out.get('frames')} frames, "
                f"{out.get('tables')} name tables, "
                f"{out.get('dropped')} dropped")
    if action == "mvn_names":
        return (f"mvn wire table: {out.get('total', 0)} segments; "
                f"spec table: "
                f"{len(out.get('spec_23_segment') or [])} segments")
    return "mocap: done"


# -- legacy brain / chat / CLI shape over the composed query ------

def _legacy_delegate(action: str, node: str, args: dict,
                     sources: list, output: str = "",
                     value: Any = None,
                     context: Any = None) -> dict[str, Any]:
    """One legacy call -> the composed query, organ errors
    raised as before (MocapError/RigError/KinectError kinds
    preserved through ``organ_kind``)."""
    from ..media.mocap.errors import MocapError

    query_kwargs: dict[str, Any] = {
        "name": node or "", "params": args or None,
        "limit": 1_000_000, "offset": 0, "context": context}
    if value is not None:
        query_kwargs["value"] = value
    if sources:
        query_kwargs["path"] = sources[0]
    if output:
        query_kwargs["output"] = output
    result = mocap_query(action, **query_kwargs)
    if not result.get("ok"):
        organ_kind = result.get("organ_kind") or ""
        message = result.get("error") or "mocap failed"
        if action.startswith("rig_"):
            from ..media.rig.errors import RigError
            raise RigError(message,
                           kind=organ_kind or "rig_error")
        if action.startswith("kinect_"):
            from ..hardware.kinect.errors import KinectError
            # Wave 214: a bad_input refusal keeps its kind
            # through the legacy delegate (CLI exit 2), instead
            # of flattening to "failed" (exit 1).
            raise KinectError(
                message,
                kind=organ_kind or (
                    "bad_input" if result.get("error_kind")
                    == "bad_input" else "failed"))
        if organ_kind:
            raise MocapError(message, kind=organ_kind)
        raise ValueError(message)
    strip = {"reply", "actions", "post_only", "source",
             "organ_kind", "count", "total", "has_more",
             "action"}
    out = {key: val for key, val in result.items()
           if key not in strip}
    if action not in ("unsubscribe", "load", "rig_load",
                      "ingest_start", "ingest_stop"):
        out.pop("ok", None)
    if action == "snapshot":
        out["channels"] = {row["channel"]: row
                           for row in result["channels"]}
    if action == "status":
        out.pop("channel_rows", None)
        out.pop("router_engines", None)
        out.pop("rig_sessions", None)
        out.pop("ingest_sessions", None)
        out.pop("mvn_sessions", None)
        out.pop("home", None)
    return out


def _ingest_action(action: str, node: str, args: dict,
                   sources: list[str]) -> dict[str, Any]:
    return _legacy_delegate(action, node, args, sources)


def _rig_action(action: str, node: str, args: dict,
                sources: list[str], output: str) -> dict[str, Any]:
    _ensure_legacy_rig(action, node)
    return _legacy_delegate(action, node, args, sources,
                            output=output)


def _ensure_legacy_rig(action: str, node: str) -> None:
    """Legacy rig shapes materialise the default session on
    first use (the organ's long-standing lazy default); the
    composed query's reads create nothing."""
    if action in ("rig_list", "rig_status", "rig_pose",
                  "rig_render", "rig_drive", "rig_export"):
        from ..media.rig import get_session, peek_session
        name = (node or "").strip() or "default"
        if name == "default" and peek_session(name) is None:
            get_session(name)


def _mvn_action(action: str, node: str, args: dict,
                sources: list[str]) -> dict[str, Any]:
    return _legacy_delegate(action, node, args, sources)


def _kinect_action(action: str, node: str, args: dict,
                   sources: list[str], output: str) -> dict[str, Any]:
    return _legacy_delegate(action, node, args, sources,
                            output=output)


def mocap(action: str = "status", *, context: Any = None,
          **kwargs: Any) -> dict[str, Any]:
    """The mocap family, as a plain function. Legacy shape over
    :func:`mocap_query`: garbage types refused by name (a
    bare-string sources is one path, never char-split; fps=0 /
    width=0 refused, "false" never true), organ errors raised
    as before."""
    if action is not None and not isinstance(action, str):
        raise ValueError("mocap action must be a string")
    verb = str(action or "status").strip().lower().replace("-", "_")
    verb = _MC_ALIASES.get(verb, verb)
    if verb not in MOCAP_QUERY_ACTIONS:
        raise ValueError(
            f"unknown mocap action {action!r}; "
            f"use one of {', '.join(MOCAP_QUERY_ACTIONS)}")
    params = kwargs.get("params")
    if params is not None and not isinstance(params, dict):
        raise ValueError("mocap params must be an object")
    args = _params(params)
    sources = kwargs.get("sources")
    if isinstance(sources, (str, os.PathLike)):
        source_list = [os.fspath(sources)]
    elif sources is None:
        source_list = []
    elif isinstance(sources, (list, tuple)):
        source_list = list(sources)
    else:
        raise ValueError("mocap sources must be a list of paths")
    if len(source_list) > 1:
        raise ValueError(
            "mocap takes one source path at a time — "
            f"got {len(source_list)} sources")
    if source_list and not isinstance(source_list[0], str):
        raise ValueError("mocap sources must be paths")
    node = kwargs.get("node")
    if node is not None and not isinstance(node, str):
        raise ValueError("mocap node must be a string")
    value = kwargs.get("value")
    if value is not None and not isinstance(value, str):
        raise ValueError("mocap value must be a string")
    output = kwargs.get("output")
    if output is not None and not isinstance(output, str):
        raise ValueError("mocap output must be a string")
    # Legacy param spellings that lived outside params: rig_drive
    # output_dir, ingest source_dir via sources (handled by the
    # query path), kinect fixture dir via sources.
    if verb in ("rig_drive",) and args.get("output_dir") \
            and not output:
        output = str(args.pop("output_dir"))
    _ensure_legacy_rig(verb, node or "")
    result = _legacy_delegate(
        verb, (node or "").strip(), args, source_list,
        output=output or "", value=value, context=context)
    if verb == "engines":
        result.pop("store_engines", None)
    return result


def mocap_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — errors as data, organ kind preserved."""
    from ..media.mocap.errors import MocapError
    try:
        return mocap(action, **kwargs)
    except MocapError as exc:
        return {"ok": False, "error": str(exc), "kind": exc.kind}
    except Exception as exc:  # noqa: BLE001 - named
        return {"ok": False, "error": str(exc),
                "kind": str(getattr(exc, "kind", "") or "failed")}


def register(registry: Any) -> None:
    """Attach the mocap family to a registry."""
    context = registry.context

    @registry.register(
        "mocap",
        description=(
            "Cross-engine motion-capture state — one shared store "
            "every engine reads and writes, with ownership, "
            "staleness flags and subscriber polls (artcraftx "
            "cross-engine pattern, pattern only). Publish Kinect "
            "depth/point-cloud frames or BVH skeleton takes, read "
            "channels fresh or stale-flagged, route a category to "
            "its engine, export a skeleton take as BVH for game "
            "engines. Mocap actions: status=<store + router "
            "state>; home/actions/channels/categories/subscribers="
            "<paged reads, creating nothing>; engines=<list the "
            "router's engines>; route=<pick the engine for a "
            "category, value=<category>>; register=<an engine "
            "joins the store, node=<engine>, params=<{produces, "
            "consumes, configured, note}>>; publish=<write a "
            "channel, node=<channel>, value=<engine>, params="
            "<{payload, kind, max_age_s}>>; read=<read a channel, "
            "node=<channel>, params=<{since_seq, require_fresh, "
            "max_age_s}>>; snapshot=<late-joiner view of every "
            "channel>; claim=<take write ownership, node=<channel>, "
            "value=<engine>>; release=<give it up, node=<channel>, "
            "value=<engine>>; subscribe=<watch channels, node="
            "<subscriber id>, params=<{channels, payload}>>; poll=<"
            "changes since last poll, node=<subscriber id>>; "
            "unsubscribe=<stop watching, node=<subscriber id>>; "
            "bvh_write=<write a BVH file from a take, sources=[take "
            "JSON], output=<path.bvh>>; bvh_read=<parse a BVH file, "
            "sources=[path.bvh]>; kinect_fixture=<publish the "
            "vendored Kinect fixture as depth + pointcloud, sources="
            "[fixtures dir]>; kinect_status=<probe the SDK/device, "
            "including the record library>; kinect_record=<record N "
            "frames from a live device into a .mkv, output=<path.mkv>, "
            "params=<{frames, device_index, timeout_ms, tags, imu, "
            "color_format, color_resolution, depth_mode, camera_fps}>>; "
            "kinect_playback=<read a .mkv recording back, "
            "sources=[path.mkv], params=<{op: info|read|imu|tag|"
            "attachment|tracks|data, count, direction: next|previous, "
            "seek_usec, origin: begin|end|device-time, name, track}>>; "
            "save=<persist the store, output=<path>>; load=<restore "
            "a saved store into the same shared store, sources="
            "[path]>. Rig actions (VTuber rig, HyperJail pattern): "
            "rig_list=<loaded rig sessions>; rig_load=<load a rig, "
            "node=<session>, params=<{rig_path, remap_dialect, "
            "remap_path, width, height, fps, smooth}>>; rig_pose=<"
            "drive one frame, node=<session>, params=<{frame: "
            "{joint: [values]}, face: {blendshapes|viseme|text|"
            "openness|centroid|laughter}, from_store: bool, "
            "channel, require_fresh: bool}>>; rig_render=<render "
            "the current pose to a PNG, node=<session>, output="
            "<path.png>>; rig_drive=<drive a BVH take and render "
            "it, node=<session>, sources=[path.bvh], output="
            "<dir>, params=<{text}>>; rig_export=<drive a BVH take "
            "and write it back as BVH, node=<session>, sources="
            "[path.bvh], output=<path.bvh>, params=<{text}>>; "
            "rig_status=<a session's rig + remap + frame size, node="
            "<session>>. Ingest actions (Kinect → point cloud → "
            "ZeroMQ, storytold/cloudcam pattern): ingest_start=<"
            "start a polling session, node=<session>, sources=["
            "recorded-frames dir for the file source], params=<{"
            "source: live|fixture|file, source_dir, fps, wide, "
            "depth_cull_mm, left_cull_mm, right_cull_mm, xoff_mm, "
            "yoff_mm, zoff_mm, stride, max_frames, zmq_endpoint, "
            "zmq_mode: bind|connect, zmq_send_timeout_ms, "
            "publish_store, publish_zmq, device_index, "
            "timeout_ms}>>; ingest_stop=<stop and drop a session, "
            "node=<session>>; ingest_status=<a session's "
            "frames/points/drops, node=<session> or empty for "
            "all>; ingest_tick=<poll N frames by hand on a stopped "
            "session, node=<session>, params=<{frames}>>; "
            "ingest_publish=<one frame, no session, params=<same "
            "as ingest_start>>. MVN actions (Xsens MVN wire, "
            "xsens-packet-send pattern): mvn_listen=<listen for "
            "MVN datagrams on UDP, node=<session>, params=<{host, "
            "port, legacy}>>; mvn_send=<send the latest store frame "
            "as one 02 datagram, node=<session>, params=<{host, "
            "port, avatar_id}>>; mvn_replay=<replay a pcap of MVN "
            "packets to a host, node=<session>, sources=[path.pcap], "
            "params=<{host, port, pace_ms, loop_gap_ms}>>; "
            "mvn_stop=<stop a session, node=<session>>; mvn_status="
            "<sessions, or one session with node=<session>>; "
            "mvn_decode=<decode a pcap through the receiver, no "
            "UDP, sources=[path.pcap]>; mvn_names=<the 2022 wire "
            "table + the spec 23-segment table>. action=<status|"
            "home|actions|channels|engines|categories|subscribers|"
            "route|read|snapshot|rig_list|rig_status|"
            "ingest_status|mvn_status|mvn_names|kinect_status|"
            "register|publish|claim|release|subscribe|poll|"
            "unsubscribe|bvh_write|bvh_read|kinect_fixture|"
            "kinect_record|kinect_playback|save|load|rig_load|"
            "rig_pose|rig_render|rig_drive|rig_export|"
            "ingest_start|ingest_stop|ingest_tick|ingest_publish|"
            "mvn_listen|mvn_send|mvn_replay|mvn_stop|mvn_decode>; "
            "sources=<list of paths>; output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
        action_capabilities={
            "status": Capability.FS_READ,
            "home": Capability.FS_READ,
            "actions": Capability.FS_READ,
            "channels": Capability.FS_READ,
            "engines": Capability.FS_READ,
            "categories": Capability.FS_READ,
            "subscribers": Capability.FS_READ,
            "route": Capability.FS_READ,
            "read": Capability.FS_READ,
            "snapshot": Capability.FS_READ,
            "rig_list": Capability.FS_READ,
            "rig_status": Capability.FS_READ,
            "ingest_status": Capability.FS_READ,
            "mvn_status": Capability.FS_READ,
            "mvn_names": Capability.FS_READ,
            "kinect_status": Capability.FS_READ,
        },
    )
    def mocap_tool(action: str = "status",
                   sources: list[str] | None = None,
                   output: str = "", kind: str = "",
                   node: str = "", value: Any = None,
                   command: str = "",
                   params: dict | None = None,
                   title: str = "",
                   ) -> dict[str, Any]:
        return mocap(action, sources=sources,
                     output=output, kind=kind, node=node,
                     value=value, command=command, params=params,
                     title=title, context=context)
