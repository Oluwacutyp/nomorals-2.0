"""CloudCam: streamed point clouds (cloudcamplugin pattern port).

A thin surface over :mod:`nomorals.media.cloudcam` — the organ
owns the wire protocol, the ring buffer, the sources, the
staging and the sessions; the tool only routes arguments and
shapes the reply.

One session = one stream, direct, no hub: a worker thread polls
a source (ZeroMQ CloudCam wire, the mocap store's pointcloud
channel, a JSON/PLY file, or idle) into a ring buffer, and each
tick stages the latest frame into position + colour texture
buffers. Writes output files, so FS_WRITE.

Wave 212 parity composition: ``cloudcam_query`` composes the
same organ exactly — no second registry, ring or renderer —
behind status/home/actions/sources/sessions/session/points/
bounds/latest reads (paged, creating nothing: a read never
materialises the default session) and start/stop/tick/stage/
export/render/drop (POST-only, so a frames-file path, a ZeroMQ
endpoint and an output path never ride a query string). The
brain tool, ``nm cloudcam`` CLI and ``/cloudcam`` chat verb
delegate to the same query, legacy shapes kept (their list/
status still materialise the default, as they always have).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.cloudcam import (
    drop_session,
    get_session,
    peek_session,
    render_projection,
    sessions_snapshot,
    write_ply,
)
from ..media.cloudcam.errors import CloudCamError
from ..media.cloudcam.registry import SOURCE_KINDS, load_session
from ..media.cloudcam.stage import frame_bounds

__all__ = [
    "CLOUDCAM_QUERY_ACTIONS",
    "cloudcam_is_write",
    "cloudcam_query",
    "format_cloudcam_query",
    "register",
]

CLOUDCAM_QUERY_ACTIONS = (
    "status", "home", "actions", "sources", "sessions",
    "session", "points", "bounds", "latest",
    "start", "stop", "tick", "stage", "export", "render",
    "drop")
_CC_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "sessions", "show": "session",
               "load": "start", "remove": "drop",
               "delete": "drop"}
_CC_WRITE_ACTIONS = frozenset(
    ("start", "stop", "tick", "stage", "export", "render",
     "drop"))
_CC_SOURCE = (
    "Devon cloudcam organ (nomorals.media.cloudcam — a worker "
    "thread polls one frame source per session into a locked "
    "ring buffer and each tick stages the latest frame into "
    "position + colour texture buffers; sources zmq (ZeroMQ "
    "CloudCam wire), store (the mocap store's pointcloud "
    "channel, depth-shaded and named as derived), file (JSON "
    "frames or ASCII PLY), idle (placeholder grid); provenance "
    "the owner's own stream, dropped frames counted, never "
    "silently truncated)")
_CC_SOURCE_ROWS = (
    {"name": "idle",
     "note": "nothing arrives; the placeholder grid stages"},
    {"name": "zmq",
     "note": "ZeroMQ PULL, CloudCam wire packets "
             "(default tcp://*:8888)"},
    {"name": "store",
     "note": "the mocap store's pointcloud channel "
             "(Kinect depth, colour derived from depth)"},
    {"name": "file",
     "note": "a JSON frames file or an ASCII PLY file, "
             "one frame per poll"},
)
_CC_RELEVANCE = {
    "query": ("actions", "sources", "sessions"),
    "name": ("status", "session", "points", "bounds", "start",
             "stop", "tick", "stage", "export", "render",
             "drop"),
    "source": ("start",),
    "endpoint": ("start",),
    "path": ("start",),
    "capacity": ("start",),
    "width": ("start", "render"),
    "height": ("start", "render"),
    "output": ("export", "render"),
    "view": ("render",),
}


def cloudcam_is_write(action: Any) -> bool:
    """True when the action mutates a session or carries a
    path/endpoint (POST-only): start/stop/tick/stage/drop
    mutate session state, export/render write files."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _CC_ALIASES.get(act, act) in _CC_WRITE_ACTIONS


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
    A blank NM_HOME is no home at all, never a relative folder
    named spaces (wave 212 blank-NM_HOME sibling fix)."""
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


def _cc_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _CC_SOURCE, **extra}
    out["reply"] = format_cloudcam_query(out)
    return out


def _cc_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _classify(exc: Exception) -> str:
    kind = str(getattr(exc, "kind", "") or "")
    if kind in ("unknown_session", "missing_file"):
        return "not_found"
    if kind in ("bad_input", "bad_session", "bad_source",
                "bad_grid", "bad_capacity", "bad_view",
                "bad_output", "bad_point", "bad_frame",
                "bad_packet"):
        return "bad_input"
    if kind in ("no_frame", "bad_file", "symlink_file",
                "symlink_output", "already_running",
                "stop_timeout", "frame_too_large",
                "packet_too_large"):
        return "refused"
    if kind in ("missing_pyzmq", "missing_pil",
                "unwritable_output", "zmq_bind", "zmq_error"):
        return "unavailable"
    return "upstream"


def _scrub(message: str, secrets: list[str]) -> str:
    """Organ messages are already path/endpoint-free; this is
    the belt to that braces — a query error never echoes the
    caller's path or endpoint back."""
    text = str(message or "cloudcam failed")
    for secret in secrets:
        if secret:
            text = text.replace(secret, "that path").replace(
                os.path.expanduser(secret), "that path")
    return text


def _session_store() -> Any:
    """The shared mocap store — the store source reads the
    pointcloud channel the Kinect bridge publishes there."""
    from .mocap import _STORE
    return _STORE


def cloudcam_query(action: str = "status", *, query: str = "",
                   name: str = "", source: str = "",
                   endpoint: str = "", path: str = "",
                   output: str = "", view: str = "",
                   width: Any = None, height: Any = None,
                   capacity: Any = None,
                   limit: Any = 20, offset: Any = 0,
                   home: Any = None,
                   context: Any = None) -> dict[str, Any]:
    """Compose the cloudcam organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip. Validation runs before any session, socket, file or
    thread is touched; reads create nothing (the default
    session is not materialised by a read)."""
    if action is not None and not isinstance(action, str):
        return _cc_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _CC_ALIASES.get(raw, raw)
    if action not in CLOUDCAM_QUERY_ACTIONS:
        return _cc_err(
            "unknown cloudcam action — one of "
            f"{', '.join(CLOUDCAM_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _cc_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _cc_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "name": name, "source": source,
              "endpoint": endpoint, "path": path,
              "output": output, "view": view}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _cc_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _cc_err("home must be a path string", action=action)
    counts = {"width": width, "height": height,
              "capacity": capacity}
    for fname, value in counts.items():
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int) or value < 1):
            return _cc_err(
                f"{fname} must be an integer >= 1 "
                "(0 is refused, never widened)", action=action)
    given = {fname: bool(fields[fname]) for fname in fields}
    given.update({fname: value is not None
                  for fname, value in counts.items()})
    for fname, actions in _CC_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _cc_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    session_name = fields["name"] or "default"
    if "/" in session_name or "\\" in session_name \
            or "\x00" in session_name \
            or session_name in (".", ".."):
        return _cc_err(
            "name must be a plain session name (no path "
            "separators)", action=action)
    for fname in ("path", "output", "endpoint"):
        if "\x00" in fields[fname]:
            return _cc_err(f"{fname} must be plain text",
                           action=action)
    source_kind = fields["source"].lower() or "idle"
    if action == "start":
        if source_kind not in SOURCE_KINDS:
            return _cc_err(
                "source must be one of "
                f"{'|'.join(SOURCE_KINDS)}", action=action)
        if fields["endpoint"] and source_kind != "zmq":
            return _cc_err(
                "endpoint belongs to the zmq source",
                action=action)
        if fields["path"] and source_kind != "file":
            return _cc_err(
                "path belongs to the file source", action=action)
        if source_kind == "file":
            if not fields["path"]:
                return _cc_err(
                    "the file source needs path=<frames.json "
                    "or cloud.ply>", action=action)
            suffix = Path(fields["path"]).suffix.lower()
            if suffix not in (".json", ".ply"):
                return _cc_err(
                    "the file source takes a .json frames file "
                    "or an ASCII .ply file", action=action)
    if action in ("export", "render"):
        if not fields["output"]:
            need = "path.ply" if action == "export" else "path.png"
            return _cc_err(f"{action} needs output=<{need}>",
                           action=action)
        want = ".ply" if action == "export" else ".png"
        if Path(fields["output"]).suffix.lower() != want:
            return _cc_err(
                f"{action} output must end in {want}",
                action=action)
    view_kind = fields["view"].lower() or "top"
    if action == "render" and view_kind not in ("top", "front"):
        return _cc_err("view must be 'top' or 'front'",
                       action=action)

    home_path = _resolve_home(context, home)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(CLOUDCAM_QUERY_ACTIONS),
        "post_only": [a for a in CLOUDCAM_QUERY_ACTIONS
                      if cloudcam_is_write(a)],
        "source": _CC_SOURCE}
    q = fields["query"].lower()
    secrets = [fields["path"], fields["output"],
               fields["endpoint"]]

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out["reply"] = format_cloudcam_query(out)
        return out

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _cc_page(rows, limit, offset)
        return _finish({**base, key: page, **meta})

    def _missing() -> dict[str, Any]:
        return _cc_err(
            "no cloudcam session by that name — start it first",
            kind="not_found", action=action)

    # Catalogue / registry reads create nothing.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": cloudcam_is_write(a)}
             for a in CLOUDCAM_QUERY_ACTIONS], "catalogue")
    if action == "sources":
        return _catalogue(
            [dict(row) for row in _CC_SOURCE_ROWS], "sources")
    if action == "home":
        return _finish({**base, "home": home_path})
    if action == "sessions":
        return _catalogue(sessions_snapshot(), "sessions")
    if action == "latest":
        rows = sessions_snapshot()
        if not rows:
            return _cc_err(
                "no cloudcam sessions yet — start one first",
                kind="not_found", action=action)
        return _finish({**base, "latest": rows[-1]})
    if action == "status" and not fields["name"]:
        rows = sessions_snapshot()
        return _finish({
            **base, "home": home_path,
            "sessions": len(rows),
            "running": sum(1 for r in rows if r["running"]),
            "frames_received": sum(
                r["ring_frames_received"] for r in rows),
            "frames_dropped": sum(
                r["ring_dropped_frames"] for r in rows),
            "default_loaded": any(
                r["name"] == "default" for r in rows)})
    if action in ("status", "session", "points", "bounds",
                  "stop", "tick", "stage", "export", "render"):
        session = peek_session(session_name)
        if session is None:
            return _missing()
        if action in ("status", "session"):
            return _finish({**base, "session": session.status()})
        if action == "points":
            rows = [{"x": p.x, "y": p.y, "z": p.z, "r": p.r,
                     "g": p.g, "b": p.b, "a": p.a}
                    for p in session.latest_points()]
            page, meta = _cc_page(rows, limit, offset)
            return _finish({**base, "name": session_name,
                            "points": page, **meta})
        if action == "bounds":
            return _finish({
                **base, "name": session_name,
                "bounds": frame_bounds(session.latest_points())})
        try:
            if action == "stop":
                return _finish({**base, "session": session.stop(),
                                "stopped": True})
            if action in ("tick", "stage"):
                return _finish({**base,
                                "receipt": session.tick()})
            points = session.latest_points()
            if not points:
                return _cc_err(
                    "that session has staged no frame yet — "
                    "start a source and tick first",
                    kind="refused", action=action)
            if action == "export":
                result = write_ply(points, fields["output"])
                return _finish({**base, "export": result,
                                "session": session_name,
                                "points": len(points)})
            result = render_projection(
                points, fields["output"],
                width=640 if width is None else width,
                height=360 if height is None else height,
                view=view_kind)
            return _finish({**base, "render": result,
                            "session": session_name})
        except Exception as exc:  # noqa: BLE001 - named
            return _cc_err(_scrub(str(exc), secrets),
                           kind=_classify(exc), action=action)
    if action == "drop":
        try:
            dropped = drop_session(session_name)
        except Exception as exc:  # noqa: BLE001 - named
            return _cc_err(_scrub(str(exc), secrets),
                           kind=_classify(exc), action=action)
        return _finish({**base, "dropped": dropped["name"]})

    # start: build first (a failed load leaves the old stream
    # running), then start the poller.
    try:
        session = load_session(
            session_name, source=source_kind,
            endpoint=fields["endpoint"] or None,
            path=fields["path"] or None,
            store=_session_store() if source_kind == "store"
            else None,
            width=256 if width is None else width,
            height=256 if height is None else height,
            capacity=10 if capacity is None else capacity)
    except Exception as exc:  # noqa: BLE001 - named
        return _cc_err(_scrub(str(exc), secrets),
                       kind=_classify(exc), action=action)
    try:
        started = session.start()
    except Exception as exc:  # noqa: BLE001 - named, rolled back
        try:
            drop_session(session_name)
        except Exception:  # noqa: BLE001 - already named above
            pass
        return _cc_err(_scrub(str(exc), secrets),
                       kind=_classify(exc), action=action)
    return _finish({**base, "session": started, "started": True})


def format_cloudcam_query(out: dict[str, Any]) -> str:
    """The plain-words reply (TG/WA parity): one honest
    summary, frames and drops counted, placeholder named."""
    if not out.get("ok"):
        return f"cloudcam: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "status" and "sessions" in out:
        return (f"cloudcam: {out.get('sessions', 0)} session(s), "
                f"{out.get('running', 0)} running, "
                f"{out.get('frames_received', 0)} frame(s) "
                f"received, {out.get('frames_dropped', 0)} "
                "dropped")
    if action in ("status", "session", "latest"):
        row = out.get("session") or out.get("latest") or {}
        return (f"cloudcam {row.get('name')}: {row.get('source')} "
                f"{'running' if row.get('running') else 'stopped'} "
                f"({row.get('ring_frames_received', 0)} frames, "
                f"{row.get('ring_dropped_frames', 0)} dropped, "
                f"last frame {row.get('latest_points', 0)} "
                "points)")
    if action == "home":
        return f"cloudcam home is {out.get('home')}"
    if action == "actions":
        names = [r["name"] for r in out.get("catalogue") or []]
        return (f"cloudcam actions ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "sources":
        names = [r["name"] for r in out.get("sources") or []]
        return (f"cloudcam sources ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "sessions":
        rows = out.get("sessions") or []
        if not rows:
            return "no cloudcam sessions yet — start one first"
        lines = [f"{out.get('total', 0)} cloudcam session(s):"]
        for row in rows:
            lines.append(
                f"  {row['name']}: {row['source']} "
                f"{'running' if row['running'] else 'stopped'} "
                f"({row['ring_frames_received']} frames, "
                f"{row['ring_dropped_frames']} dropped, last "
                f"frame {row['latest_points']} points)")
        return "\n".join(lines)
    if action == "points":
        return (f"{out.get('total', 0)} point(s) in the latest "
                f"frame of {out.get('name')}")
    if action == "bounds":
        bounds = out.get("bounds") or {}
        return (f"latest frame of {out.get('name')}: "
                f"{bounds.get('count', 0)} point(s), centroid "
                f"{bounds.get('centroid')}")
    if action == "start":
        row = out.get("session") or {}
        return (f"cloudcam {row.get('name')} streaming from "
                f"{row.get('source')} ({row.get('grid')}, ring "
                f"{row.get('ring_capacity')})")
    if action == "stop":
        row = out.get("session") or {}
        return f"cloudcam {row.get('name')} stopped"
    if action in ("tick", "stage"):
        receipt = out.get("receipt") or {}
        if receipt.get("placeholder"):
            return (f"cloudcam {receipt.get('session')}: no "
                    f"frame yet — placeholder grid "
                    f"({receipt.get('width')}x"
                    f"{receipt.get('height')})")
        return (f"cloudcam {receipt.get('session')}: frame "
                f"{receipt.get('frame_seq')} staged — "
                f"{receipt.get('packed')} points, "
                f"{receipt.get('hidden')} hidden, "
                f"{receipt.get('dropped')} dropped "
                f"({receipt.get('ring_dropped_frames')} dropped "
                "in the ring)")
    if action == "export":
        result = out.get("export") or {}
        return (f"exported {result.get('points')} points to "
                f"{result.get('path')}")
    if action == "render":
        result = out.get("render") or {}
        return (f"rendered {result.get('plotted')} points to "
                f"{result.get('path')} ({result.get('view')} "
                "view)")
    if action == "drop":
        return f"dropped cloudcam session {out.get('dropped')}"
    return "cloudcam: done"


def register(registry: Any) -> None:
    """Attach the cloudcam family to a registry."""
    context = registry.context

    @registry.register(
        "cloudcam",
        description=(
            "Streamed point clouds — a worker thread polls a "
            "frame source into a ring buffer and each tick "
            "stages the latest frame into position + colour "
            "texture buffers (cloudcamplugin pattern, pattern "
            "only). Sources: zmq (ZeroMQ PULL, CloudCam wire, "
            "default tcp://*:8888), store (the mocap store's "
            "pointcloud channel, Kinect depth, no device "
            "needed), file (a JSON frames file or an ASCII PLY "
            "file), idle (placeholder grid until a real source "
            "loads). Cloudcam actions: start=<open a stream, "
            "node=<session>, params=<{source, endpoint, path, "
            "width, height, capacity}>>; stop=<stop a session's "
            "poller, node=<session>>; status=<one session's "
            "state, node=<session>>; list=<loaded sessions>; "
            "tick=<stage the latest frame, node=<session>>; "
            "stage=<stage the latest frame, node=<session>>; "
            "export=<write the latest frame as PLY, node="
            "<session>, output=<path.ply>>; render=<render the "
            "latest frame as a PNG projection, node=<session>, "
            "output=<path.png>, params=<{view: top|front, "
            "width, height}>>; sessions/session/points/bounds/"
            "latest/sources/home/actions=<paged reads over the "
            "registry and catalogues, creating nothing>; "
            "drop=<stop, close and forget a session>. "
            "action=<start|stop|status|list|tick|stage|export|"
            "render|sessions|session|points|bounds|latest|"
            "sources|home|actions|drop>; sources=<list of "
            "paths>; output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
        # Per-action narrowing (show.py pattern): reads are
        # pure reads of session state; start/stop/tick/stage/
        # drop mutate only in-memory session state; export/
        # render write files and keep the fs.write maximum.
        # Unknown actions fall through to the maximum, so a
        # typo is refused by the capability gate before
        # dispatch (never silently run).
        action_capabilities={
            "status": Capability.FS_READ,
            "list": Capability.FS_READ,
            "home": Capability.FS_READ,
            "actions": Capability.FS_READ,
            "sources": Capability.FS_READ,
            "sessions": Capability.FS_READ,
            "session": Capability.FS_READ,
            "points": Capability.FS_READ,
            "bounds": Capability.FS_READ,
            "latest": Capability.FS_READ,
        },
    )
    def cloudcam_tool(action: str = "status",
                      sources: list[str] | None = None,
                      output: str = "", kind: str = "",
                      node: str = "", value: Any = None,
                      command: str = "",
                      params: dict | None = None,
                      title: str = "",
                      ) -> dict[str, Any]:
        # Legacy brain shape over the composed query: garbage
        # types refused by name (a bare-string sources is one
        # path, never char-split; "false"/0 never laundered),
        # errors raised as before.
        if action is not None and not isinstance(action, str):
            raise ValueError("cloudcam action must be a string")
        verb = str(action or "status").strip().lower()
        if params is not None and not isinstance(params, dict):
            raise ValueError("cloudcam params must be an object")
        args = dict(params or {})
        unknown = sorted(set(args) - {
            "source", "endpoint", "path", "width", "height",
            "capacity", "view"})
        if unknown:
            raise ValueError(
                f"unknown cloudcam param(s): {', '.join(unknown)}")
        if isinstance(sources, (str, os.PathLike)):
            source_list = [os.fspath(sources)]
        elif sources is None:
            source_list = []
        elif isinstance(sources, (list, tuple)):
            source_list = list(sources)
        else:
            raise ValueError(
                "cloudcam sources must be a list of paths")
        if len(source_list) > 1:
            raise ValueError(
                "cloudcam takes one frames file at a time — "
                f"got {len(source_list)} sources")
        if source_list and not isinstance(source_list[0], str):
            raise ValueError("cloudcam sources must be paths")
        if node is not None and not isinstance(node, str):
            raise ValueError("cloudcam node must be a string")
        if output is not None and not isinstance(output, str):
            raise ValueError("cloudcam output must be a string")
        # Legacy list/status materialise the default session,
        # as they always have; the composed reads do not.
        if verb in ("list", "sessions") or (
                verb == "status" and not (node or "").strip()):
            get_session("default")
            if verb == "status":
                node = "default"
        # Falsy-but-present params ("false", 0, False) are
        # passed through to be refused by name, never
        # laundered into a default.
        def _param(key):
            value = args.get(key)
            return "" if value is None else value

        path = _param("path") or (
            source_list[0] if source_list else "")
        if source_list and args.get("path") \
                and args["path"] != source_list[0]:
            raise ValueError(
                "cloudcam path given twice (sources and "
                "params.path) — pass one")
        result = cloudcam_query(
            verb, name="" if verb in ("list", "sessions")
            else (node or ""),
            source=_param("source"),
            endpoint=_param("endpoint"),
            path=path, output=output or "",
            view=_param("view"),
            width=args.get("width"), height=args.get("height"),
            capacity=args.get("capacity"),
            limit=1_000_000, context=context)
        if not result.get("ok"):
            if verb not in CLOUDCAM_QUERY_ACTIONS \
                    and verb not in _CC_ALIASES:
                raise ValueError(
                    f"unknown cloudcam action {action!r}; "
                    f"use one of {', '.join(CLOUDCAM_QUERY_ACTIONS)}")
            if result.get("error_kind") == "not_found" \
                    and verb != "latest":
                raise CloudCamError(
                    "no cloudcam session by that name — load it "
                    "first (cloudcam start / nm cloudcam start)",
                    kind="unknown_session")
            if "staged no frame" in str(result.get("error")):
                raise CloudCamError(
                    f"cloudcam session {node or 'default'!r} "
                    "has staged no frame yet — start a source "
                    "and tick first", kind="no_frame")
            raise ValueError(result.get("error")
                             or "cloudcam failed")
        if verb in ("list", "sessions"):
            return {"sessions": result["sessions"]}
        if verb in ("status", "session"):
            return dict(result["session"])
        if verb in ("start", "stop"):
            return dict(result["session"], ok=True)
        if verb in ("tick", "stage"):
            return dict(result["receipt"])
        if verb == "export":
            return dict(result["export"],
                        session=result["session"],
                        points=result["points"])
        if verb == "render":
            return dict(result["render"],
                        session=result["session"])
        return {key: value for key, value in result.items()
                if key not in ("reply", "actions", "post_only",
                               "source")}
