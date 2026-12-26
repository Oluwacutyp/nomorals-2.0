"""Camwall: constantly refreshing IP cameras, as a brain tool.

A thin surface over :mod:`nomorals.media.camwall` — the organ
owns the cameras, their queues, the wall loop and the web
export; the tool only routes arguments and shapes the reply.

One wall = one named set of cameras, its own loop thread and
its own fetch workers. A slow camera never stalls the rest:
each camera fetches on its own worker while the loop keeps
ticking. Writes output files, so FS_WRITE.

Wave 210 parity composition: ``camwall_query`` composes the
same organ exactly — no second wall/camera/server registry —
behind status/home/actions/walls/cameras/served reads (paged,
creating nothing) and load/start/stop/drop/tick/pause/resume/
focus/wall/server/rows/add/snapshot/export/serve/unserve
(POST-only, so a cameras config — which may carry camera
passwords — a config/output path and a camera entry never ride
a query string). The brain tool, chat and CLI delegate to the
same query, legacy shapes kept. Validation runs before any
wall, camera, file or server is touched — a load naming a
damaged config leaves the old wall running, an add that cannot
write its config back adds nothing. Camera URLs are shown with
userinfo stripped; credentials are never echoed.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.camwall import CamWallError

__all__ = [
    "CAMWALL_QUERY_ACTIONS",
    "camwall",
    "camwall_is_write",
    "camwall_query",
    "camwall_sync",
    "format_camwall_query",
    "register",
]

CAMWALL_QUERY_ACTIONS = (
    "status", "home", "actions", "walls", "cameras", "served",
    "load", "start", "stop", "drop", "tick", "pause", "resume",
    "focus", "wall", "server", "rows", "add", "snapshot",
    "export", "serve", "unserve")
_CW_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "walls", "multiview": "wall"}
_CW_WRITE_ACTIONS = frozenset(
    ("load", "start", "stop", "drop", "tick", "pause", "resume",
     "focus", "wall", "server", "rows", "add", "snapshot",
     "export", "serve", "unserve"))
_CW_SOURCE = (
    "Devon camwall organ (nomorals.media.camwall — a wall of IP "
    "cameras from the owner's cameras config, each with its own "
    "request queue and throttle refreshed on a loop a slow "
    "camera never stalls, multiview/singleview, snapshot frames, "
    "a web export of the wall and a loopback server for it; "
    "walls and servers are the shared process-level registries "
    "chat, CLI and the brain tool already use, provenance the "
    "owner's own cameras config)")
_CW_RELEVANCE = {
    "query": ("actions", "walls", "cameras", "served"),
    "name": ("status", "cameras", "load", "start", "stop",
             "drop", "tick", "pause", "resume", "focus", "wall",
             "server", "rows", "add", "snapshot", "export"),
    "camera": ("pause", "resume", "focus", "snapshot"),
    "path": ("load",),
    "output": ("snapshot", "export", "serve", "unserve"),
    "config": ("load",),
    "camera_entry": ("add",),
    "rows": ("load", "rows"),
    "server": ("load", "server"),
    "host": ("serve",),
    "port": ("serve",),
    "title": ("export",),
    "overwrite": ("export",),
    "wait": ("tick",),
}


def camwall_is_write(action: Any) -> bool:
    """True when the action carries a config/path or writes
    (POST-only): load/add carry camera credentials, snapshot/
    export/serve carry output paths, the rest mutate a wall."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _CW_ALIASES.get(act, act) in _CW_WRITE_ACTIONS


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
    folder. Home names where the default cameras config lives;
    a read never creates it."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home))
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    raw = (os.environ.get("NM_HOME") or "").strip()
    return os.path.expanduser(raw or "~/.nomorals")


def _cw_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _CW_SOURCE, **extra}
    out["reply"] = format_camwall_query(out)
    return out


def _cw_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _classify(exc: Exception) -> str:
    kind = str(getattr(exc, "kind", "") or "")
    if kind in ("no_wall", "unknown_camera", "no_frame",
                "not_serving"):
        return "not_found"
    if kind in ("bad_config", "bad_url", "bad_run", "bad_port",
                "no_cameras", "bad_demo"):
        return "bad_input"
    if kind in ("out_not_empty",):
        return "refused"
    if kind in ("camera_unreachable", "fetch_timeout",
                "bad_status", "frame_too_large", "bad_image"):
        return "upstream"
    if isinstance(exc, CamWallError):
        return "refused"
    return "upstream"


def _secrets_of(value: Any) -> list[str]:
    """Credential-bearing strings inside a config/camera entry,
    so an error can scrub them wherever they surface."""
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("password", "username", "full-url",
                       "mjpeg-full-url") and isinstance(item, str) \
                    and item:
                found.append(item)
            else:
                found += _secrets_of(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            found += _secrets_of(item)
    return found


def _scrub(message: str, *secrets: str) -> str:
    text = str(message or "camwall failed")
    for secret in secrets:
        if secret:
            text = text.replace(secret, "that name").replace(
                os.path.expanduser(secret), "that name")
    return text


def camwall_query(action: str = "status", *, query: str = "",
                  name: str = "", camera: str = "",
                  path: str = "", output: str = "",
                  config: Any = None, camera_entry: Any = None,
                  rows: Any = None, server: str = "",
                  host: str = "", port: Any = None,
                  title: str = "", overwrite: Any = None,
                  wait: Any = None,
                  limit: Any = 20, offset: Any = 0,
                  home: Any = None,
                  context: Any = None) -> dict[str, Any]:
    """Compose the camwall organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip. ``rows=0`` is refused, never silently 2; ``port=0``
    is a real value (a free port); ``wait``/``overwrite`` must
    be real booleans. Validation runs before any wall, camera,
    file or server is touched; reads create nothing."""
    if action is not None and not isinstance(action, str):
        return _cw_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _CW_ALIASES.get(raw, raw)
    if action not in CAMWALL_QUERY_ACTIONS:
        return _cw_err(
            "unknown camwall action — one of "
            f"{', '.join(CAMWALL_QUERY_ACTIONS)}", action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _cw_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _cw_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "name": name, "camera": camera,
              "path": path, "output": output, "server": server,
              "host": host, "title": title}
    for fname, val in fields.items():
        if val is not None and not isinstance(val, str):
            return _cw_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (val or "").strip()
        if "\x00" in fields[fname]:
            return _cw_err(f"{fname} must be plain text",
                           action=action)
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _cw_err("home must be a path string", action=action)
    if rows is not None and (isinstance(rows, bool)
                             or not isinstance(rows, int)
                             or rows < 1):
        return _cw_err(
            "rows must be an integer >= 1 — 0 is refused, "
            "never silently the default", action=action)
    if port is not None and (isinstance(port, bool)
                             or not isinstance(port, int)
                             or port < 0 or port > 65535):
        return _cw_err(
            "port must be an integer 0..65535 (0 picks a "
            "free port)", action=action)
    for fname, val in (("overwrite", overwrite), ("wait", wait)):
        if val is not None and not isinstance(val, bool):
            return _cw_err(
                f"{fname} must be true or false — the word "
                "\"false\" never counts as true", action=action)
    if config is not None and not isinstance(
            config, (dict, list, str)):
        return _cw_err(
            "config must be a cameras object, a list, or a "
            "JSON string", action=action)
    if isinstance(config, str) and not config.strip():
        return _cw_err("config must not be blank", action=action)
    if camera_entry is not None \
            and not isinstance(camera_entry, dict):
        return _cw_err("camera_entry must be a camera object",
                       action=action)
    if fields["server"] and fields["server"] not in (
            "local", "remote"):
        return _cw_err("server must be local or remote",
                       action=action)
    given = {fname: bool(fields[fname]) for fname in fields}
    given["config"] = config is not None
    given["camera_entry"] = camera_entry is not None
    given["rows"] = rows is not None
    given["port"] = port is not None
    given["overwrite"] = overwrite is not None
    given["wait"] = wait is not None
    for fname, actions in _CW_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _cw_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    if action == "load" and fields["path"] and config is not None:
        return _cw_err(
            "load takes path=<config file> or config=<cameras "
            "object>, not both", action=action)
    if action in ("pause", "resume", "focus", "snapshot") \
            and not fields["camera"]:
        return _cw_err(f"{action} needs a camera name or id",
                       action=action)
    if action in ("snapshot", "export", "serve", "unserve") \
            and not fields["output"]:
        return _cw_err(f"{action} needs an output path",
                       action=action)
    if action == "add" and camera_entry is None:
        return _cw_err(
            "add needs camera_entry=<camera object> (name + "
            "full-url, or remote-host + image)", action=action)
    if action == "rows" and rows is None:
        return _cw_err("rows needs rows=<images per row>",
                       action=action)
    if action == "server" and not fields["server"]:
        return _cw_err("server needs server=local|remote",
                       action=action)

    from ..media.camwall import (
        default_config_path,
        drop_wall,
        export_web,
        get_wall,
        list_served,
        list_walls,
        load_wall,
        serve_wall,
        stop_wall,
    )
    from ..media.camwall.config import camera_from_dict

    home_path = _resolve_home(context, home)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(CAMWALL_QUERY_ACTIONS),
        "post_only": [a for a in CAMWALL_QUERY_ACTIONS
                      if camwall_is_write(a)],
        "source": _CW_SOURCE}
    q = fields["query"].lower()
    wall_name = fields["name"] or "default"
    secrets = tuple(
        [fields["path"], fields["output"], fields["name"],
         fields["camera"], fields["host"]]
        + _secrets_of(config) + _secrets_of(camera_entry))

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out["reply"] = format_camwall_query(out)
        return out

    def _catalogue(rows_: list[dict[str, Any]], key: str):
        rows_ = [r for r in rows_ if not q or q in " ".join(
            str(r.get(k, "")) for k in r
            if k != "camera_list").lower()]
        page, meta = _cw_page(rows_, limit, offset)
        return _finish({**base, key: page, **meta})

    def _fail(exc: Exception) -> dict[str, Any]:
        return _cw_err(
            _scrub(str(exc), *secrets), kind=_classify(exc),
            action=action,
            organ_kind=str(getattr(exc, "kind", "") or ""))

    # Catalogue / registry reads create nothing.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": camwall_is_write(a)}
             for a in CAMWALL_QUERY_ACTIONS], "catalogue")
    if action == "home":
        return _finish({**base, "home": home_path,
                        "default_config": str(
                            default_config_path(home_path)),
                        "walls": len(list_walls()),
                        "served": len(list_served()),
                        "note": ("walls and servers are "
                                 "process-level registries; "
                                 "home is never created by a "
                                 "read")})
    if action == "walls":
        return _catalogue(list_walls(), "walls")
    if action == "served":
        return _catalogue(list_served(), "servers")
    if action == "cameras":
        if fields["name"]:
            try:
                wall = get_wall(wall_name)
            except Exception as exc:  # noqa: BLE001 - named
                return _fail(exc)
            return _catalogue(
                [{**cam, "wall": wall.name}
                 for cam in wall.status()["camera_list"]],
                "cameras")
        rows_all: list[dict[str, Any]] = []
        for entry in list_walls():
            rows_all += [{**cam, "wall": entry["wall"]}
                         for cam in entry["camera_list"]]
        return _catalogue(rows_all, "cameras")
    if action == "status" and not fields["name"]:
        walls = list_walls()
        return _finish({**base,
                        "walls": len(walls),
                        "running": [w["wall"] for w in walls
                                    if w["running"]],
                        "cameras": sum(w["cameras"]
                                       for w in walls),
                        "served": len(list_served()),
                        "home": home_path})

    if action == "load":
        if config is not None:
            source: Any = config
        elif fields["path"]:
            target = Path(os.path.expanduser(fields["path"]))
            if target.is_dir():
                return _cw_err("that config path is a directory",
                               kind="refused", action=action)
            if not target.is_file():
                return _cw_err("no such cameras config file",
                               kind="not_found", action=action)
            source = str(target)
        else:
            target = default_config_path(home_path)
            if not target.is_file():
                return _cw_err(
                    "no default cameras config yet — pass "
                    "path=<config file> or config=<cameras "
                    "object>", kind="not_found", action=action)
            source = str(target)
        try:
            wall = load_wall(
                wall_name, source,
                rows=rows if rows is not None else 2,
                server=fields["server"] or "remote")
        except Exception as exc:  # noqa: BLE001 - named
            # A damaged config file is refused (preserved
            # untouched); a damaged inline config is bad input.
            kind = _classify(exc)
            if kind == "bad_input" and config is None:
                kind = "refused"
            return _cw_err(
                _scrub(str(exc), *secrets), kind=kind,
                action=action,
                organ_kind=str(getattr(exc, "kind", "") or ""))
        return _finish({**base, **wall.status()})

    if action in ("serve", "unserve"):
        target = Path(os.path.expanduser(fields["output"]))
        if action == "serve":
            if not (target / "index.html").is_file():
                return _cw_err(
                    "serve needs an exported wall directory "
                    "with an index.html", kind="not_found",
                    action=action)
            try:
                served = serve_wall(
                    str(target),
                    host=fields["host"] or "127.0.0.1",
                    port=port if port is not None else 0)
            except Exception as exc:  # noqa: BLE001 - named
                return _fail(exc)
            return _finish({**base, **served})
        try:
            stopped = stop_wall(str(target))
        except Exception as exc:  # noqa: BLE001 - named
            return _fail(exc)
        return _finish({**base, **stopped})

    # Every remaining action drives one existing wall.
    try:
        wall = get_wall(wall_name)
    except Exception as exc:  # noqa: BLE001 - named
        return _fail(exc)
    try:
        if action == "status":
            return _finish({**base, **wall.status()})
        if action == "start":
            return _finish({**base, **wall.start()})
        if action == "stop":
            return _finish({**base, **wall.stop()})
        if action == "drop":
            return _finish({**base, **drop_wall(wall_name)})
        if action == "tick":
            dispatched = wall.tick(
                wait=True if wait is None else wait)
            return _finish({**base, **wall.status(),
                            "ticked": dispatched})
        if action in ("pause", "resume"):
            result = (wall.pause(fields["camera"])
                      if action == "pause"
                      else wall.resume(fields["camera"]))
            return _finish({**base, **result, "wall": wall.name})
        if action == "focus":
            return _finish({**base,
                            **wall.focus(fields["camera"])})
        if action == "wall":
            return _finish({**base, **wall.multiview()})
        if action == "server":
            return _finish({**base,
                            **wall.set_server(fields["server"])})
        if action == "rows":
            return _finish({**base, **wall.set_rows(rows)})
        if action == "add":
            # Validate the entry (and the duplicate) before the
            # wall changes; the organ rolls back on write-back
            # failure.
            parsed = camera_from_dict(
                camera_entry, index=len(wall.cameras))
            if any(cam.name.strip().lower()
                   == parsed.name.strip().lower()
                   for cam in wall.cameras):
                return _cw_err(
                    "that wall already has a camera with "
                    "that name", kind="refused", action=action)
            added = wall.add_camera(camera_entry)
            return _finish({**base, **added.status(),
                            "wall": wall.name})
        if action == "snapshot":
            # Frame first, file second: a camera with no frame
            # creates no parent directory and no empty file.
            frame = wall.snapshot(fields["camera"])
            target = Path(os.path.expanduser(fields["output"]))
            if target.is_symlink() or target.is_dir():
                return _cw_err(
                    "refusing to write a snapshot through a "
                    "symlink or onto a directory",
                    kind="refused", action=action)
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                dir=str(target.parent), prefix=".snap-",
                suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(frame)
                os.replace(tmp_name, target)
            except OSError as exc:
                Path(tmp_name).unlink(missing_ok=True)
                return _cw_err(
                    "cannot write the snapshot file",
                    kind="unavailable", action=action)
            return _finish({**base, "wall": wall.name,
                            "camera": fields["camera"],
                            "output": str(target),
                            "bytes": len(frame)})
        if action == "export":
            exported = export_web(
                wall, fields["output"],
                title=fields["title"] or None,
                overwrite=bool(overwrite))
            return _finish({**base, **exported})
    except Exception as exc:  # noqa: BLE001 - named, not raised
        return _fail(exc)
    return _cw_err(f"unhandled camwall action {action!r}",
                   kind="upstream", action=action)


def format_camwall_query(out: dict[str, Any]) -> str:
    """The plain-words reply (TG/WA parity): one honest
    summary, the wall named, nothing invented."""
    if not out.get("ok"):
        return f"camwall: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "status" and "camera_list" not in out:
        return (f"camwall: {out.get('walls', 0)} wall(s), "
                f"{out.get('cameras', 0)} camera(s), "
                f"{out.get('served', 0)} served"
                + (f"; running: {', '.join(out['running'])}"
                   if out.get("running") else ""))
    if action == "home":
        return (f"camwall home {out.get('home')} — default "
                f"config {out.get('default_config')}")
    if action == "actions":
        names = [r["name"] for r in out.get("catalogue") or []]
        return (f"camwall actions ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "walls":
        rows = out.get("walls") or []
        if not rows:
            return ("no camwalls loaded yet — load a cameras "
                    "config first")
        return (f"{out.get('total', 0)} wall(s): " + ", ".join(
            f"{r['wall']} ({r['cameras']} cameras, "
            f"{'running' if r['running'] else 'stopped'})"
            for r in rows))
    if action == "cameras":
        rows = out.get("cameras") or []
        if not rows:
            return "no cameras on any wall yet"
        return (f"{out.get('total', 0)} camera(s): " + ", ".join(
            f"{r['name']} ({'paused' if r['paused'] else 'live'}"
            f"{', frame' if r['has_frame'] else ', no frame'})"
            for r in rows))
    if action == "served":
        rows = out.get("servers") or []
        if not rows:
            return "no camwalls served"
        return (f"{out.get('total', 0)} served: " + ", ".join(
            r["url"] for r in rows))
    if action in ("load", "status", "start", "stop", "focus",
                  "wall", "server", "rows", "tick"):
        cams = out.get("camera_list") or []
        framed = sum(1 for c in cams if c.get("has_frame"))
        extra = (f", ticked {len(out['ticked'])}"
                 if action == "tick" else "")
        return (f"wall {out.get('wall')}: "
                f"{'running' if out.get('running') else 'stopped'}"
                f" ({out.get('server')} server, "
                f"{out.get('rows')} per row), "
                f"{out.get('cameras', 0)} camera(s), "
                f"{framed} with a frame{extra}")
    if action == "drop":
        return f"wall {out.get('wall')} dropped"
    if action in ("pause", "resume"):
        return (f"camera {out.get('name')} "
                f"{'paused' if out.get('paused') else 'live'}")
    if action == "add":
        return (f"added camera {out.get('name')} "
                f"(id {out.get('id')}) to wall {out.get('wall')}")
    if action == "snapshot":
        return (f"saved {out.get('bytes')} bytes to "
                f"{out.get('output')}")
    if action == "export":
        return (f"wall {out.get('wall')} exported to "
                f"{out.get('dir')} ({out.get('cameras')} "
                f"cameras, {out.get('frames')} frames)")
    if action == "serve":
        note = (" — exposed on the network"
                if out.get("network") else "")
        return f"serving {out.get('dir')} at {out.get('url')}{note}"
    if action == "unserve":
        return f"stopped serving {out.get('dir')}"
    return "camwall: done"


# -- legacy brain / chat / CLI shape over the composed query ------

_LEGACY_ACTIONS = (
    "load", "list", "start", "stop", "drop", "status", "tick",
    "pause", "resume", "focus", "wall", "server", "rows",
    "add", "snapshot", "export", "serve", "unserve", "served")


def camwall(action: str = "status", *, context: Any = None,
            **kwargs: Any) -> dict[str, Any]:
    """The camwall family, as a plain function (sync — the organ
    is thread-based, not async). Legacy shape over
    :func:`camwall_query`: garbage types refused by name (a
    bare-string sources is one config path, never char-split;
    rows=0 refused, wait/overwrite "false" never true), organ
    errors raised as CamWallError as before."""
    if action is not None and not isinstance(action, str):
        raise ValueError("camwall action must be a string")
    verb = str(action or "status").strip().lower().replace("-", "_")
    verb = _CW_ALIASES.get(verb, verb)
    if verb not in CAMWALL_QUERY_ACTIONS:
        raise ValueError(
            f"unknown camwall action {action!r}; "
            f"use one of {', '.join(_LEGACY_ACTIONS)}")
    params = kwargs.get("params")
    if params is not None and not isinstance(params, dict):
        raise ValueError("camwall params must be an object")
    args = _params(params)
    unknown = sorted(set(args) - {
        "config", "rows", "server", "wait", "camera", "title",
        "overwrite", "host", "port", "query", "limit", "offset"})
    if unknown:
        raise ValueError(
            f"unknown camwall param(s): {', '.join(unknown)}")
    sources = kwargs.get("sources")
    if isinstance(sources, (str, os.PathLike)):
        source_list = [os.fspath(sources)]
    elif sources is None:
        source_list = []
    elif isinstance(sources, (list, tuple)):
        source_list = list(sources)
    else:
        raise ValueError("camwall sources must be a list of paths")
    if len(source_list) > 1:
        raise ValueError(
            "camwall loads one config at a time — "
            f"got {len(source_list)} sources")
    if source_list and not isinstance(source_list[0], str):
        raise ValueError("camwall sources must be paths")
    node = kwargs.get("node")
    if node is not None and not isinstance(node, str):
        raise ValueError("camwall node must be a string")
    name = (node or "").strip()
    value = kwargs.get("value")
    output = kwargs.get("output")
    if output is not None and not isinstance(output, str):
        raise ValueError("camwall output must be a string")
    title = kwargs.get("title")
    if title is not None and not isinstance(title, str):
        raise ValueError("camwall title must be a string")

    query_kwargs: dict[str, Any] = {
        "query": args.get("query", ""),
        "limit": args["limit"] if "limit" in args else 1_000_000,
        "offset": args.get("offset", 0),
        "context": context}
    wall_actions = ("load", "start", "stop", "drop", "tick",
                    "pause", "resume", "focus", "wall", "server",
                    "rows", "add", "snapshot", "export", "status")
    if verb in wall_actions:
        query_kwargs["name"] = name or "default"
    if verb == "cameras" and name:
        query_kwargs["name"] = name
    if verb == "load":
        config = args.get("config")
        if config is not None:
            query_kwargs["config"] = config
        elif source_list:
            query_kwargs["path"] = source_list[0]
        if "rows" in args and args["rows"] is not None:
            query_kwargs["rows"] = args["rows"]
        if args.get("server"):
            query_kwargs["server"] = args["server"]
    elif verb == "tick":
        if "wait" in args:
            query_kwargs["wait"] = args["wait"]
    elif verb in ("pause", "resume", "focus", "snapshot"):
        if value is not None and not isinstance(value, (str, int)):
            raise ValueError("camwall camera must be a name or id")
        query_kwargs["camera"] = (
            "" if value is None else str(value))
        if verb == "snapshot":
            query_kwargs["output"] = output or ""
    elif verb == "server":
        if value is not None and not isinstance(value, str):
            raise ValueError("camwall server must be local|remote")
        query_kwargs["server"] = value or ""
    elif verb == "rows":
        query_kwargs["rows"] = value
    elif verb == "add":
        query_kwargs["camera_entry"] = args.get("camera")
    elif verb == "export":
        query_kwargs["output"] = output or ""
        query_kwargs["title"] = title or args.get("title") or ""
        if "overwrite" in args:
            query_kwargs["overwrite"] = args["overwrite"]
    elif verb == "serve":
        query_kwargs["output"] = output or ""
        if args.get("host"):
            query_kwargs["host"] = args["host"]
        if "port" in args and args["port"] is not None:
            query_kwargs["port"] = args["port"]
    elif verb == "unserve":
        query_kwargs["output"] = output or ""
    result = camwall_query(verb, **query_kwargs)
    if not result.get("ok"):
        organ_kind = result.get("organ_kind")
        if organ_kind:
            raise CamWallError(result.get("error")
                               or "camwall failed",
                               kind=organ_kind)
        raise ValueError(result.get("error") or "camwall failed")
    strip = {"reply", "actions", "post_only", "source", "action",
             "organ_kind"}
    if verb == "walls":
        return {"walls": result["walls"]}
    if verb == "served":
        return {"servers": result["servers"]}
    out = {key: val for key, val in result.items()
           if key not in strip}
    if verb in ("status", "pause", "resume", "add"):
        # Legacy status/camera rows carried no ok; keep it so
        # callers reading exact rows are unchanged. (tick/drop
        # keep ok — CLI/chat check it and the old shape broke
        # both, wave 210 root-fix.)
        out.pop("ok", None)
        if verb in ("pause", "resume", "add"):
            out["ok"] = True
            out.pop("wall", None)
    return out


def camwall_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call
    this directly; the organ is thread-based, so there is no event
    loop to bridge."""
    try:
        return camwall(action, **kwargs)
    except CamWallError as exc:
        return {"ok": False, "error": str(exc), "kind": exc.kind}


def register(registry: Any) -> None:
    """Attach the camwall family to a registry."""
    context = registry.context

    @registry.register(
        "camwall",
        description=(
            "IP cameras wall — constantly refreshing IP camera feeds "
            "(ip-security-camera-viewer port, MIT): a wall of cameras "
            "from a JSON config (full-url, or remote/local host + "
            "image path, optional MJPEG + basic auth), each with its "
            "own request queue and throttle, refreshed on a loop a "
            "slow camera never stalls; a web export is the wall as a "
            "page (multiview grid, click for singleview, right-click "
            "to pause). Camwall actions: load=<load cameras, node="
            "<wall>, params=<{config, rows, server}>>; list=<loaded "
            "walls>; start=<start a wall's loop, node=<wall>>; stop=<"
            "stop a wall's loop, node=<wall>>; drop=<forget a wall, "
            "node=<wall>>; status=<one wall's state, node=<wall>>; "
            "tick=<one loop pass, node=<wall>>; pause=<pause a camera, "
            "node=<wall>, value=<camera>>; resume=<resume a camera, "
            "node=<wall>, value=<camera>>; focus=<singleview one "
            "camera, node=<wall>, value=<camera>>; wall=<back to the "
            "wall, node=<wall>>; server=<local|remote hosts, node="
            "<wall>, value=<local|remote>>; rows=<images per row, "
            "node=<wall>, value=<n>>; add=<add a camera, node=<wall>, "
            "params=<{camera: {...}}>>; snapshot=<save a camera's "
            "latest frame, node=<wall>, value=<camera>, output=<"
            "path.jpg>>; export=<export the wall as a page, node="
            "<wall>, output=<dir>>; serve=<serve an exported wall, "
            "output=<dir>>; unserve=<stop serving, output=<dir>>; "
            "served=<servers running>; walls/cameras/home/actions="
            "<paged reads over the registries and catalogues, "
            "creating nothing>. action=<load|list|start|stop|"
            "drop|status|tick|pause|resume|focus|wall|server|rows|add|"
            "snapshot|export|serve|unserve|served|walls|cameras|"
            "home|actions>; node=<wall name>; "
            "value=<camera name/id, or local|remote, or rows>; output="
            "<path to write>."
        ),
        capability=Capability.FS_WRITE,
        # Per-action narrowing: reads only report the registries
        # (no wall created, no frame fetched); the rest mutate a
        # wall, a file or a server.
        action_capabilities={
            "status": Capability.FS_READ,
            "home": Capability.FS_READ,
            "actions": Capability.FS_READ,
            "walls": Capability.FS_READ,
            "list": Capability.FS_READ,
            "cameras": Capability.FS_READ,
            "served": Capability.FS_READ,
        },
    )
    def camwall_tool(action: str = "status",
                     sources: list[str] | None = None,
                     output: str = "", kind: str = "",
                     node: str = "", value: Any = None,
                     command: str = "",
                     params: dict | None = None,
                     title: str = "",
                     ) -> dict[str, Any]:
        return camwall(action, sources=sources,
                       output=output, kind=kind, node=node, value=value,
                       command=command, params=params, title=title,
                       context=context)
