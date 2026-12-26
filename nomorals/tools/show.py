"""Show: one live run of mocap + rig + cloudcam, through named
states (storyteller-bevy patterns, pattern only, no upstream
code).

A thin surface over :mod:`nomorals.media.show` — the organ owns
the state machine, the schedule of phases, the plugins, the
take player and the event journal; the tool only routes
arguments and shapes the reply.

One show is one run, direct, no hub: it holds its own rig
session, its own cloudcam session, its own take player and its
own journal. Starting a show with no rig attached auto-attaches
the default rig and an idle cloudcam — and says so, by name, in
the receipt. Writes output files, so FS_WRITE.

Wave 217 parity composition: ``show_query`` composes the same
organ exactly — no second registry, state machine or journal —
behind status/home/actions/states/phases/shows/show/events/
demos/latest reads (paged, creating nothing: a read never
materialises a show, rig or cloudcam) and create/start/pause/
resume/stop/tick/run/export/web/serve/unserve/attach_rig/
attach_cloudcam/load_take/drop (POST-only, so a take path, a
frames-file path, an endpoint and an output path never ride a
query string). The brain tool, ``nm show`` CLI and ``/live``
chat verb delegate to the same query, legacy shapes kept.
``/v1/devon/show`` is this live organ; ``/v1/devon/shows`` is
the podcast organ — different departments, both kept.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.show import (
    PHASES,
    TRANSITIONS,
    ShowError,
    drop_show,
    load_show,
    peek_show,
    shows_snapshot,
)
from ..media.show.show import Show

__all__ = [
    "SHOW_QUERY_ACTIONS",
    "ensure_defaults",
    "format_show_query",
    "register",
    "show_is_write",
    "show_query",
]

SHOW_QUERY_ACTIONS = (
    "status", "home", "actions", "states", "phases", "shows",
    "show", "events", "demos", "latest",
    "create", "start", "pause", "resume", "stop", "tick",
    "run", "export", "web", "serve", "unserve", "attach_rig",
    "attach_cloudcam", "load_take", "drop")
_SHOW_ALIASES = {"list": "shows", "catalogue": "actions",
                 "catalog": "actions", "remove": "drop",
                 "delete": "drop"}
_SHOW_WRITE_ACTIONS = frozenset(
    ("create", "start", "pause", "resume", "stop", "tick",
     "run", "export", "web", "serve", "unserve", "attach_rig",
     "attach_cloudcam", "load_take", "drop"))
_SHOW_SOURCE = (
    "Devon live show organ (nomorals.media.show — one run of "
    "mocap + rig + cloudcam through named states "
    "idle/arming/live/paused/stopping/done/failed, phases "
    "capture/drive/render/publish, a bounded event journal "
    "with drops counted; shows are the shared process "
    "registry over the shared mocap store, provenance the "
    "owner's own takes, rig and stream)")
_SHOW_RELEVANCE = {
    "query": ("actions", "states", "phases", "shows", "demos"),
    "name": ("status", "show", "events", "create", "start",
             "pause", "resume", "stop", "tick", "run", "export",
             "web", "attach_rig", "attach_cloudcam",
             "load_take", "drop"),
    "rig": ("create", "attach_rig"),
    "cloudcam": ("create", "attach_cloudcam"),
    "cloudcam_source": ("create",),
    "endpoint": ("create",),
    "path": ("create",),
    "take": ("create", "load_take"),
    "fps": ("create",),
    "render_dir": ("create",),
    "export_path": ("create",),
    "output": ("export", "web", "serve", "unserve"),
    "title": ("web",),
    "host": ("serve",),
    "port": ("serve",),
    "ticks": ("run", "web"),
    "interval_s": ("run",),
    "max_frames": ("web",),
    "width": ("web",),
    "height": ("web",),
    "overwrite": ("web",),
}
_PATH_KEYS = frozenset(
    ("path", "dir", "index", "destination", "render_dir",
     "export_path"))


def show_is_write(action: Any) -> bool:
    """True when the action mutates a show or carries a
    path/endpoint (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _SHOW_ALIASES.get(act, act) in _SHOW_WRITE_ACTIONS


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
    NM_HOME, then ~/.nomorals (wave 217 blank-NM_HOME sibling
    fix: a blank NM_HOME is no home at all)."""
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


def _show_err(message: str, kind: str = "bad_input",
              action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _SHOW_SOURCE, **extra}
    out["reply"] = format_show_query(out)
    return out


def _show_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _classify(exc: Exception) -> str:
    kind = str(getattr(exc, "kind", "") or "")
    if kind in ("unknown_show", "unknown_session",
                "missing_take", "missing_file"):
        return "not_found"
    if kind in ("bad_transition", "no_rig", "no_poses",
                "missing_resource", "duplicate_resource",
                "out_not_empty", "already_serving",
                "symlink_take", "symlink_output",
                "symlink_file", "channel_ownership",
                "no_frame"):
        return "refused"
    if kind in ("missing_pil", "unwritable_output",
                "bind_failed", "missing_pyzmq"):
        return "unavailable"
    if kind.startswith("bad_"):
        return "bad_input"
    return "upstream"


def _scrub(message: str, secrets: list[str]) -> str:
    text = str(message or "show failed")
    for secret in secrets:
        if secret:
            text = text.replace(secret, "that path").replace(
                os.path.expanduser(secret), "that path")
    return text


def _scrub_obj(obj: Any, secrets: list[str]) -> Any:
    """A receipt copy with filesystem paths reduced to their
    file name — the query never echoes the owner's paths
    (legacy brain/CLI/chat wrappers re-add the path they were
    handed, preserving their shapes)."""
    if isinstance(obj, dict):
        return {key: (Path(str(value)).name
                      if key in _PATH_KEYS
                      and isinstance(value, str) and value
                      else _scrub_obj(value, secrets))
                for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_scrub_obj(value, secrets) for value in obj]
    if isinstance(obj, str):
        return _scrub(obj, secrets)
    return obj


def _session_store() -> Any:
    """The shared mocap store — the show coordinates the organs
    that already read and write it."""
    from .mocap import _STORE
    return _STORE


def ensure_defaults(show: Show) -> list[str]:
    """Attach the default rig and an idle cloudcam when the show
    has none, naming each one. A show with no rig has nothing to
    drive — the default is attached, never silently assumed."""
    from ..media.cloudcam import get_session as get_cc_session
    from ..media.rig import get_session as get_rig_session

    attached: list[str] = []
    try:
        show.resource("rig")
    except ShowError:
        show.attach_rig(get_rig_session("default"))
        attached.append("rig:default")
    try:
        show.resource("cloudcam")
    except ShowError:
        show.attach_cloudcam(get_cc_session("default"))
        attached.append("cloudcam:idle")
    return attached


def _plain_name(value: str, label: str) -> str | None:
    """An error message, or None when the name is plain."""
    if "/" in value or "\\" in value or "\x00" in value \
            or value in (".", ".."):
        return (f"{label} must be a plain name (no path "
                "separators)")
    return None


def show_query(action: str = "status", *, query: str = "",
               name: str = "", rig: str = "", cloudcam: str = "",
               cloudcam_source: str = "", endpoint: str = "",
               path: str = "", take: str = "", fps: Any = None,
               render_dir: str = "", export_path: str = "",
               output: str = "", title: str = "",
               host: str = "", port: Any = None,
               ticks: Any = None, interval_s: Any = None,
               max_frames: Any = None, width: Any = None,
               height: Any = None, overwrite: Any = None,
               limit: Any = 20, offset: Any = 0,
               home: Any = None,
               context: Any = None) -> dict[str, Any]:
    """Compose the live show organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip. Validation runs before any show, session, socket,
    file or thread is touched; reads create nothing."""
    if action is not None and not isinstance(action, str):
        return _show_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _SHOW_ALIASES.get(raw, raw)
    if action not in SHOW_QUERY_ACTIONS:
        return _show_err(
            "unknown show action — one of "
            f"{', '.join(SHOW_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _show_err(f"{fname} must be an integer",
                             action=action)
    if limit < 1 or offset < 0:
        return _show_err("limit must be >= 1 and offset >= 0",
                         action=action)
    fields = {"query": query, "name": name, "rig": rig,
              "cloudcam": cloudcam,
              "cloudcam_source": cloudcam_source,
              "endpoint": endpoint, "path": path, "take": take,
              "render_dir": render_dir,
              "export_path": export_path, "output": output,
              "title": title, "host": host}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _show_err(f"{fname} must be a string",
                             action=action)
        fields[fname] = (value or "").strip()
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _show_err("home must be a path string",
                         action=action)
    numbers = {"fps": fps, "interval_s": interval_s}
    for fname, value in numbers.items():
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))):
            return _show_err(
                f"{fname} must be a finite number",
                action=action)
    if fps is not None and float(fps) <= 0:
        return _show_err(
            "fps must be > 0 (0 is refused, never widened)",
            action=action)
    if interval_s is not None and float(interval_s) < 0:
        return _show_err(
            "interval_s must be >= 0 (0 is real: no pacing)",
            action=action)
    counts = {"port": port, "ticks": ticks,
              "max_frames": max_frames, "width": width,
              "height": height}
    for fname, value in counts.items():
        if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int)):
            return _show_err(f"{fname} must be an integer",
                             action=action)
    if port is not None and not 0 <= port <= 65535:
        return _show_err(
            "port must be 0..65535 (0 is real: an ephemeral "
            "port)", action=action)
    if ticks is not None and not 1 <= ticks <= 3600:
        return _show_err(
            "ticks must be 1..3600 (0 is refused, never "
            "widened)", action=action)
    if max_frames is not None and not 1 <= max_frames <= 900:
        return _show_err(
            "max_frames must be 1..900 (0 is refused, never "
            "widened)", action=action)
    for fname in ("width", "height"):
        if counts[fname] is not None and counts[fname] < 1:
            return _show_err(
                f"{fname} must be an integer >= 1 (0 is "
                "refused, never widened)", action=action)
    if overwrite is not None and not isinstance(overwrite, bool):
        return _show_err(
            'overwrite must be true or false ("false" is not '
            "a boolean)", action=action)
    given = {fname: bool(fields[fname]) for fname in fields}
    given.update({fname: value is not None
                  for fname, value in
                  {**numbers, **counts,
                   "overwrite": overwrite}.items()})
    for fname, actions in _SHOW_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _show_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    show_name = fields["name"] or "default"
    for label, value in (("name", show_name),
                         ("rig", fields["rig"]),
                         ("cloudcam", fields["cloudcam"])):
        if value:
            problem = _plain_name(value, label)
            if problem:
                return _show_err(problem, action=action)
    for fname in ("endpoint", "path", "take", "render_dir",
                  "export_path", "output", "host"):
        if "\x00" in fields[fname]:
            return _show_err(f"{fname} must be plain text",
                             action=action)
    source_kind = fields["cloudcam_source"].lower()
    if action == "create":
        if source_kind and source_kind not in (
                "idle", "zmq", "store", "file"):
            return _show_err(
                "cloudcam_source must be one of "
                "idle|zmq|store|file", action=action)
        if fields["cloudcam"] and (
                source_kind or fields["endpoint"]
                or fields["path"]):
            return _show_err(
                "cloudcam names an existing session; "
                "cloudcam_source/endpoint/path build a new "
                "one — pass one route, not both",
                action=action)
        if fields["endpoint"] and source_kind != "zmq":
            return _show_err(
                "endpoint belongs to the zmq cloudcam source",
                action=action)
        if fields["path"] and source_kind != "file":
            return _show_err(
                "path belongs to the file cloudcam source",
                action=action)
        if source_kind == "file" and not fields["path"]:
            return _show_err(
                "the file cloudcam source needs path=<frames."
                "json or cloud.ply>", action=action)
    if action in ("create", "load_take") and fields["take"]:
        if Path(fields["take"]).suffix.lower() not in (
                ".bvh", ".json"):
            return _show_err(
                "take must be a .bvh or .json file",
                action=action)
    if action == "load_take" and not fields["take"]:
        return _show_err(
            "load_take needs take=<path.bvh|path.json>",
            action=action)
    if action in ("export", "web", "serve", "unserve") \
            and not fields["output"]:
        need = {"export": "path.bvh", "web": "dir",
                "serve": "dir", "unserve": "dir"}[action]
        return _show_err(f"{action} needs output=<{need}>",
                         action=action)
    if action == "export" and Path(
            fields["output"]).suffix.lower() != ".bvh":
        return _show_err("export output must end in .bvh",
                         action=action)
    if action in ("attach_rig", "attach_cloudcam"):
        need = "rig" if action == "attach_rig" else "cloudcam"
        if not fields[need]:
            return _show_err(
                f"{action} needs {need}=<session>",
                action=action)

    home_path = _resolve_home(context, home)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(SHOW_QUERY_ACTIONS),
        "post_only": [a for a in SHOW_QUERY_ACTIONS
                      if show_is_write(a)],
        "source": _SHOW_SOURCE}
    q = fields["query"].lower()
    secrets = [fields["endpoint"], fields["path"],
               fields["take"], fields["render_dir"],
               fields["export_path"], fields["output"]]

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out["reply"] = format_show_query(out)
        return out

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _show_page(rows, limit, offset)
        return _finish({**base, key: page, **meta})

    def _missing() -> dict[str, Any]:
        return _show_err(
            "no show by that name — create it first",
            kind="not_found", action=action)

    def _status_of(show: Show) -> dict[str, Any]:
        return _scrub_obj(show.status(), secrets)

    # Catalogue / registry reads create nothing.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": show_is_write(a)}
             for a in SHOW_QUERY_ACTIONS], "catalogue")
    if action == "states":
        return _catalogue(
            [{"state": state.value,
              "exits": sorted(s.value for s in exits)}
             for state, exits in TRANSITIONS.items()], "states")
    if action == "phases":
        return _catalogue(
            [{"phase": phase, "order": index + 1}
             for index, phase in enumerate(PHASES)], "phases")
    if action == "home":
        return _finish({**base, "home": home_path})
    if action == "shows":
        return _catalogue(
            [_scrub_obj(row, secrets)
             for row in shows_snapshot()], "shows")
    if action == "demos":
        from ..media.show.web import list_demos

        rows = [{"demo": Path(row["dir"]).name,
                 "host": row["host"], "port": row["port"],
                 "url": row["url"], "network": row["network"],
                 "serving": True}
                for row in list_demos()]
        return _catalogue(rows, "demos")
    if action == "latest":
        rows = shows_snapshot()
        if not rows:
            return _show_err(
                "no shows yet — create one first",
                kind="not_found", action=action)
        return _finish({**base,
                        "latest": _scrub_obj(rows[-1], secrets)})
    if action == "status" and not fields["name"]:
        rows = shows_snapshot()
        from ..media.show.web import list_demos

        return _finish({
            **base, "home": home_path, "shows": len(rows),
            "live": sum(1 for r in rows
                        if r["state"] == "live"),
            "paused": sum(1 for r in rows
                          if r["state"] == "paused"),
            "posed": sum(r["posed"] for r in rows),
            "events": sum(r["events"] for r in rows),
            "demos": len(list_demos()),
            "default_loaded": any(
                r["name"] == "default" for r in rows)})
    if action in ("serve", "unserve"):
        from ..media.show.web import serve_demo, stop_demo

        try:
            if action == "serve":
                result = serve_demo(
                    fields["output"],
                    host=fields["host"] or "127.0.0.1",
                    port=0 if port is None else port)
                return _finish({**base, "serve": {
                    "demo": Path(result["dir"]).name,
                    "host": result["host"],
                    "port": result["port"],
                    "url": result["url"],
                    "network": result["network"],
                    "serving": True}})
            result = stop_demo(fields["output"])
            return _finish({**base, "unserve": {
                "demo": Path(result["dir"]).name,
                "serving": False,
                "stopped": bool(result.get("stopped"))}})
        except Exception as exc:  # noqa: BLE001 - named
            return _show_err(_scrub(str(exc), secrets),
                             kind=_classify(exc), action=action)
    if action == "create":
        return _finish(_create_show(
            base, show_name, fields, source_kind, fps, secrets,
            action))
    # Every remaining action drives one loaded show.
    show = peek_show(show_name)
    if show is None:
        return _missing()
    try:
        if action in ("status", "show"):
            return _finish({**base, "show": _status_of(show)})
        if action == "events":
            rows = [_scrub_obj(row, secrets)
                    for row in show.events()]
            page, meta = _show_page(rows, limit, offset)
            return _finish({**base, "name": show_name,
                            "events": page,
                            "events_dropped":
                                show.events_dropped, **meta})
        if action == "start":
            attached = ensure_defaults(show)
            show.start()
            return _finish({**base, "show": _status_of(show),
                            "auto_attached": attached})
        if action == "pause":
            show.pause()
            return _finish({**base, "show": _status_of(show)})
        if action == "resume":
            show.resume()
            return _finish({**base, "show": _status_of(show)})
        if action == "stop":
            show.stop()
            return _finish({**base, "show": _status_of(show)})
        if action == "tick":
            return _finish({**base, "receipt": _scrub_obj(
                show.step(), secrets)})
        if action == "run":
            attached = ensure_defaults(show)
            show.run(30 if ticks is None else ticks,
                     0.0 if interval_s is None
                     else float(interval_s))
            return _finish({**base, "show": _status_of(show),
                            "auto_attached": attached})
        if action == "export":
            result = show.export(fields["output"])
            return _finish({**base, "name": show_name,
                            "export": _scrub_obj(result,
                                                 secrets)})
        if action == "web":
            from ..media.show.web import export_web

            attached = ensure_defaults(show)
            result = export_web(
                show, fields["output"],
                ticks=30 if ticks is None else ticks,
                max_frames=max_frames,
                width=width, height=height,
                title=fields["title"] or None,
                overwrite=bool(overwrite))
            return _finish({**base, "name": show_name,
                            "web": _scrub_obj(result, secrets),
                            "auto_attached": attached})
        if action in ("attach_rig", "attach_cloudcam"):
            return _finish(_attach(base, show, action, fields,
                                   secrets))
        if action == "load_take":
            info = show.load_take(fields["take"])
            return _finish({**base, "name": show_name,
                            "take": _scrub_obj(info, secrets)})
        if action == "drop":
            dropped = drop_show(show_name)
            return _finish({**base, "dropped": dropped["show"],
                            "state": dropped["state"]})
    except Exception as exc:  # noqa: BLE001 - named
        return _show_err(_scrub(str(exc), secrets),
                         kind=_classify(exc), action=action)
    return _show_err("unhandled show action", action=action)


def _create_show(base: dict[str, Any], show_name: str,
                 fields: dict[str, str], source_kind: str,
                 fps: Any, secrets: list[str],
                 action: str) -> dict[str, Any]:
    """Create, whole or not at all: the take is parsed and the
    rig/cloudcam sessions resolved before the show is loaded,
    so a bad take or unknown session never replaces a live
    show (wave 217 partial-replace fix)."""
    from ..media.cloudcam import peek_session as peek_cc
    from ..media.rig import peek_session as peek_rig
    from ..media.show.player import TakePlayer

    try:
        player = None
        if fields["take"]:
            target = Path(fields["take"]).expanduser()
            player = (TakePlayer.from_bvh(target)
                      if target.suffix.lower() == ".bvh"
                      else TakePlayer.from_json(target))
        rig_session = None
        if fields["rig"]:
            rig_session = peek_rig(fields["rig"])
            if rig_session is None:
                if fields["rig"] != "default":
                    return _show_err(
                        "no rig session by that name — load "
                        "it first", kind="not_found",
                        action=action)
                from ..media.rig import (
                    get_session as get_rig_session)
                rig_session = get_rig_session("default")
        cam_session = None
        if fields["cloudcam"]:
            cam_session = peek_cc(fields["cloudcam"])
            if cam_session is None:
                if fields["cloudcam"] != "default":
                    return _show_err(
                        "no cloudcam session by that name — "
                        "start it first", kind="not_found",
                        action=action)
                from ..media.cloudcam import (
                    get_session as get_cc_session)
                cam_session = get_cc_session("default")
        elif source_kind:
            from ..media.cloudcam import load_session

            cam_session = load_session(
                f"{show_name}-cam", source=source_kind,
                endpoint=fields["endpoint"] or None,
                path=fields["path"] or None,
                store=(_session_store()
                       if source_kind == "store" else None))
        show = load_show(
            show_name, _session_store(), rig=rig_session,
            cloudcam=cam_session,
            fps=15.0 if fps is None else float(fps),
            render_dir=fields["render_dir"] or None,
            export_path=fields["export_path"] or None)
        if player is not None:
            show.attach_take_player(player)
    except Exception as exc:  # noqa: BLE001 - named
        return _show_err(_scrub(str(exc), secrets),
                         kind=_classify(exc), action=action)
    out = {**base, "show": _scrub_obj(show.status(), secrets),
           "created": True}
    out["reply"] = format_show_query(out)
    return out


def _attach(base: dict[str, Any], show: Show, action: str,
            fields: dict[str, str],
            secrets: list[str]) -> dict[str, Any]:
    """Attach an existing rig/cloudcam session; an unknown
    non-default name is not_found, never silently created
    (the default materialises, as it always has, and is
    named in the receipt)."""
    try:
        if action == "attach_rig":
            from ..media.rig import peek_session as peek_rig

            session = peek_rig(fields["rig"])
            if session is None:
                if fields["rig"] != "default":
                    return _show_err(
                        "no rig session by that name — load "
                        "it first", kind="not_found",
                        action=action)
                from ..media.rig import (
                    get_session as get_rig_session)
                session = get_rig_session("default")
            result = show.attach_rig(session)
        else:
            from ..media.cloudcam import peek_session as peek_cc

            session = peek_cc(fields["cloudcam"])
            if session is None:
                if fields["cloudcam"] != "default":
                    return _show_err(
                        "no cloudcam session by that name — "
                        "start it first", kind="not_found",
                        action=action)
                from ..media.cloudcam import (
                    get_session as get_cc_session)
                session = get_cc_session("default")
            result = show.attach_cloudcam(session)
    except Exception as exc:  # noqa: BLE001 - named
        return _show_err(_scrub(str(exc), secrets),
                         kind=_classify(exc), action=action)
    out = {**base, "attach": result}
    out["reply"] = format_show_query(out)
    return out


def format_show_query(out: dict[str, Any]) -> str:
    """The plain-words reply (TG/WA parity): one honest
    summary, state and drops counted, auto-attach named."""
    if not out.get("ok"):
        return f"show: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "status" and "shows" in out \
            and isinstance(out.get("shows"), int):
        return (f"show: {out.get('shows', 0)} show(s) loaded, "
                f"{out.get('live', 0)} live, "
                f"{out.get('paused', 0)} paused, "
                f"{out.get('posed', 0)} pose(s) buffered, "
                f"{out.get('demos', 0)} demo(s) serving")
    if action in ("status", "show", "create", "start", "pause",
                  "resume", "stop", "run", "latest"):
        row = out.get("show") or out.get("latest") or {}
        extra = ""
        attached = out.get("auto_attached") or []
        if attached:
            extra = f" (auto-attached {', '.join(attached)})"
        return (f"show {row.get('name')}: {row.get('state')} "
                f"(tick {row.get('tick', 0)}, "
                f"{row.get('posed', 0)} poses, rig "
                f"{row.get('rig') or 'none'}){extra}")
    if action == "home":
        return f"show home is {out.get('home')}"
    if action == "actions":
        names = [r["name"] for r in out.get("catalogue") or []]
        return (f"show actions ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "states":
        names = [r["state"] for r in out.get("states") or []]
        return (f"show states ({out.get('total', 0)}): "
                + " → ".join(names))
    if action == "phases":
        names = [r["phase"] for r in out.get("phases") or []]
        return (f"show phases ({out.get('total', 0)}): "
                + " → ".join(names))
    if action == "shows":
        rows = out.get("shows") or []
        if not rows:
            return "no shows loaded yet — create one first"
        lines = [f"{out.get('total', 0)} show(s):"]
        for row in rows:
            lines.append(
                f"  {row['name']}: {row['state']} "
                f"(tick {row['tick']}, {row['posed']} poses, "
                f"rig {row['rig'] or 'none'})")
        return "\n".join(lines)
    if action == "events":
        return (f"show {out.get('name')}: "
                f"{out.get('total', 0)} event(s) in the "
                f"journal ({out.get('events_dropped', 0)} "
                "dropped past the cap)")
    if action == "demos":
        rows = out.get("demos") or []
        if not rows:
            return "no show demos serving"
        lines = [f"{out.get('total', 0)} demo(s) serving:"]
        for row in rows:
            lines.append(f"  {row['demo']} at {row['url']}")
        return "\n".join(lines)
    if action == "tick":
        receipt = out.get("receipt") or {}
        return (f"show {receipt.get('show')}: tick "
                f"{receipt.get('tick')} ({receipt.get('state')})")
    if action == "export":
        result = out.get("export") or {}
        return (f"exported {result.get('frames')} frames to "
                f"{result.get('path')}")
    if action == "web":
        result = out.get("web") or {}
        attached = out.get("auto_attached") or []
        extra = (f" (auto-attached {', '.join(attached)})"
                 if attached else "")
        return (f"show {out.get('name')} as a hosted demo: "
                f"{result.get('frames')} frames, "
                f"{result.get('duration_s')}s{extra}")
    if action == "serve":
        result = out.get("serve") or {}
        return f"serving {result.get('demo')} at {result.get('url')}"
    if action == "unserve":
        result = out.get("unserve") or {}
        return (f"stopped serving {result.get('demo')}"
                if result.get("stopped")
                else f"{result.get('demo')} was not serving")
    if action in ("attach_rig", "attach_cloudcam"):
        result = out.get("attach") or {}
        key = "rig" if action == "attach_rig" else "cloudcam"
        return f"show {result.get('show')} {key}: {result.get(key)}"
    if action == "load_take":
        info = out.get("take") or {}
        return (f"show {out.get('name')} take loaded: "
                f"{info.get('total')} frames from "
                f"{info.get('name')}")
    if action == "drop":
        return f"show {out.get('dropped')} dropped"
    return "show: done"


def register(registry: Any) -> None:
    """Attach the show family to a registry."""
    context = registry.context

    @registry.register(
        "show",
        description=(
            "A live show — one run of mocap + rig + cloudcam "
            "through named states (storyteller-bevy Bevy "
            "patterns, pattern only). States: idle → arming → "
            "live → paused → live → stopping → done (or failed); "
            "a transition is requested and applied at the next "
            "schedule boundary, never mid-tick. Every live tick "
            "runs capture → drive → render → publish in that "
            "order: the take player steps a BVH take into the "
            "store's skeleton channel, the rig drives the newest "
            "frame (holding the last pose when nothing new "
            "arrived), the posed frame renders, the cloudcam "
            "stages the latest point-cloud frame. Starting with "
            "no rig auto-attaches the default rig and an idle "
            "cloudcam, named in the receipt. Show actions: "
            "create=<load a show, node=<name>, params=<{rig, "
            "cloudcam, cloudcam_source, endpoint, path, take, "
            "fps, render_dir, export_path}>>; list=<loaded "
            "shows>; status=<one show's state, node=<name>>; "
            "start=<arm then go live, node=<name>>; pause=<hold "
            "the show, node=<name>>; resume=<resume a paused "
            "show, node=<name>>; stop=<export when configured, "
            "release the claim, stop the show-owned cloudcam, "
            "node=<name>>; tick=<one schedule step, node=<name>>; "
            "run=<run a bounded number of ticks, node=<name>, "
            "params=<{ticks, interval_s}>>; events=<the show's "
            "journal, node=<name>, params=<{limit}>>; export=<"
            "write the driven poses as BVH, node=<name>, output="
            "<path.bvh>>; web=<export the show as a hosted demo — "
            "a static site (Start button + canvas) that plays the "
            "show's rendered frames in a browser, node=<name>, "
            "output=<dir>, params=<{ticks, max_frames, width, "
            "height, title, overwrite}>>; serve=<serve an exported "
            "demo directory on loopback, output=<dir>, params=<{"
            "host, port}>>; unserve=<stop serving a demo, output="
            "<dir>>; attach_rig=<attach a rig session, node=<show>, value=<"
            "rig session>>; attach_cloudcam=<"
            "attach a cloudcam session, node=<show>, value=<"
            "cloudcam session>>; load_take=<load a BVH/JSON take, "
            "node=<show>, sources=[path.bvh|path.json]>; drop=<"
            "stop and drop a show, node=<name>>; "
            "shows/show/events/demos/latest/states/phases/home/"
            "actions=<paged reads over the registry and "
            "catalogues, creating nothing>. action=<create|"
            "list|status|start|pause|resume|stop|tick|run|events|"
            "export|web|serve|unserve|attach_rig|attach_cloudcam|"
            "load_take|drop|shows|show|demos|latest|states|"
            "phases|home|actions>; "
            "sources=<list of paths>; output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
        # Per-action narrowing (wave-23 contract): the read-shaped
        # actions need only fs.read; serve binds a loopback HTTP
        # listener (net.out); everything that mutates a show or
        # writes files keeps the declared fs.write maximum.
        action_capabilities={
            "list": Capability.FS_READ,
            "status": Capability.FS_READ,
            "events": Capability.FS_READ,
            "shows": Capability.FS_READ,
            "show": Capability.FS_READ,
            "demos": Capability.FS_READ,
            "latest": Capability.FS_READ,
            "states": Capability.FS_READ,
            "phases": Capability.FS_READ,
            "home": Capability.FS_READ,
            "actions": Capability.FS_READ,
            "serve": Capability.NET_OUT,
        },
    )
    def show_tool(action: str = "status",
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
            raise ValueError("show action must be a string")
        verb = str(action or "status").strip().lower() \
            .replace("-", "_")
        if params is not None and not isinstance(params, dict):
            raise ValueError("show params must be an object")
        args = dict(params or {})
        unknown = sorted(set(args) - {
            "rig", "cloudcam", "cloudcam_source", "endpoint",
            "path", "take", "fps", "render_dir", "export_path",
            "ticks", "interval_s", "limit", "max_frames",
            "width", "height", "title", "overwrite", "host",
            "port"})
        if unknown:
            raise ValueError(
                f"unknown show param(s): {', '.join(unknown)}")
        if isinstance(sources, (str, os.PathLike)):
            source_list = [os.fspath(sources)]
        elif sources is None:
            source_list = []
        elif isinstance(sources, (list, tuple)):
            source_list = list(sources)
        else:
            raise ValueError("show sources must be a list of paths")
        if len(source_list) > 1:
            raise ValueError(
                "show takes one take file at a time — "
                f"got {len(source_list)} sources")
        if source_list and not isinstance(source_list[0], str):
            raise ValueError("show sources must be paths")
        if node is not None and not isinstance(node, str):
            raise ValueError("show node must be a string")
        if output is not None and not isinstance(output, str):
            raise ValueError("show output must be a string")
        if value is not None and not isinstance(value, str):
            raise ValueError("show value must be a string")
        name = (node or "").strip()
        # Legacy status with no node meant the default show
        # (refused by name when absent), never an overview.
        if verb == "status" and not name:
            name = "default"

        def _param(key: str) -> Any:
            val = args.get(key)
            return "" if val is None else val

        take = _param("take") or (
            source_list[0] if source_list else "")
        if source_list and args.get("take") \
                and args["take"] != source_list[0]:
            raise ValueError(
                "show take given twice (sources and "
                "params.take) — pass one")
        # Legacy web defaulted max_frames to 450 explicitly.
        max_frames = args.get("max_frames")
        if verb == "web" and max_frames is None:
            max_frames = 450
        result = show_query(
            verb, name=name,
            rig=_param("rig") or (
                value if verb == "attach_rig" else ""),
            cloudcam=_param("cloudcam") or (
                value if verb == "attach_cloudcam" else ""),
            cloudcam_source=_param("cloudcam_source"),
            endpoint=_param("endpoint"), path=_param("path"),
            take=take if verb in ("create", "load_take") else "",
            fps=args.get("fps"),
            render_dir=_param("render_dir"),
            export_path=_param("export_path"),
            output=output or "",
            title=(_param("title") or title or "")
            if verb == "web" else "",
            host=_param("host"), port=args.get("port"),
            ticks=args.get("ticks"),
            interval_s=args.get("interval_s"),
            max_frames=max_frames,
            width=args.get("width"), height=args.get("height"),
            overwrite=args.get("overwrite"),
            limit=1_000_000, context=context)
        if not result.get("ok"):
            if verb not in SHOW_QUERY_ACTIONS \
                    and verb not in _SHOW_ALIASES:
                raise ValueError(
                    f"unknown show action {action!r}; "
                    f"use one of {', '.join(SHOW_QUERY_ACTIONS)}")
            if result.get("error_kind") == "not_found" \
                    and "no show by that name" in str(
                        result.get("error")):
                raise ShowError(
                    f"no show {name or 'default'!r} — create it "
                    "first (show create / nm show create)",
                    kind="unknown_show")
            raise ValueError(result.get("error")
                             or "show failed")
        if verb in ("list", "shows"):
            return {"shows": result["shows"]}
        if verb in ("status", "show", "create", "pause",
                    "resume", "stop"):
            return dict(result["show"])
        if verb in ("start", "run"):
            return dict(result["show"],
                        auto_attached=result["auto_attached"])
        if verb == "tick":
            return dict(result["receipt"])
        if verb == "events":
            limit = args.get("limit")
            if limit is None:
                limit = 50
            if isinstance(limit, bool) \
                    or not isinstance(limit, int) or limit < 0:
                raise ValueError(
                    "events limit must be an integer >= 0")
            rows = result["events"]
            return {"show": result["name"],
                    "events": rows[-limit:] if limit else [],
                    "events_dropped": result["events_dropped"]}
        if verb == "export":
            return dict(result["export"],
                        path=str(Path(output).expanduser()
                                 .resolve()),
                        show=result["name"])
        if verb == "web":
            web = dict(result["web"])
            web["dir"] = str(Path(output).expanduser())
            web["index"] = str(
                Path(output).expanduser() / "index.html")
            return dict(web,
                        auto_attached=result["auto_attached"])
        if verb == "serve":
            return dict(result["serve"],
                        dir=str(Path(output).expanduser()
                                .resolve()))
        if verb == "unserve":
            return {"dir": str(Path(output).expanduser()
                               .resolve()),
                    "serving": False,
                    **({"stopped": True}
                       if result["unserve"]["stopped"] else {})}
        if verb in ("attach_rig", "attach_cloudcam"):
            return dict(result["attach"])
        if verb == "load_take":
            return dict(result["take"], show=result["name"])
        if verb == "drop":
            return {"ok": True, "show": result["dropped"],
                    "state": result["state"]}
        return {key: val for key, val in result.items()
                if key not in ("reply", "actions", "post_only",
                               "source")}
