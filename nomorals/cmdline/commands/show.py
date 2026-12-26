"""``nm show`` — one live run of mocap + rig + cloudcam, through
named states, live from the terminal.

Thin CLI over the composed ``show_query`` (wave 217): the same
shows the ``show`` brain tool and ``/live`` chat verb drive,
from the terminal, legacy shapes and exit codes kept.
Starting a show with no rig attached auto-attaches the default
rig and an idle cloudcam — and says so, by name.
"""

from __future__ import annotations

__all__ = [
    "_cmd_show",
]

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _out(args: argparse.Namespace, obj: Any) -> int:
    if getattr(args, "json", False):
        print(json.dumps(obj, indent=2, default=str))
        return 0
    if isinstance(obj, dict):
        for key, value in obj.items():
            print(f"{key}: {value}")
    else:
        print(obj)
    return 0


def _cmd_show(args: argparse.Namespace, context: Any) -> int:
    """Route `nm show` subcommands through ``show_query``."""
    from ...tools.show import show_query

    action = str(getattr(args, "show_action", "") or "") \
        .strip().lower().replace("-", "_")
    name = (getattr(args, "session", "") or "").strip() \
        or "default"
    out_path = getattr(args, "out", "") or ""
    from ...tools.show import SHOW_QUERY_ACTIONS

    if action not in SHOW_QUERY_ACTIONS and action != "list":
        print(f"unknown show action: {action}", file=sys.stderr)
        return 2

    # Usage errors keep their legacy wording and exit code.
    if action in ("export", "web", "serve", "unserve") \
            and not out_path:
        need = ("<path.bvh>" if action == "export" else "<dir>")
        print(f"show {action} needs --out {need}",
              file=sys.stderr)
        return 2

    fields: dict[str, Any] = {"name": name, "context": context,
                              "limit": 1_000_000}
    if action in ("home", "actions", "states", "phases",
                  "demos", "latest", "list", "shows",
                  "serve", "unserve"):
        fields["name"] = ""
    if action == "create":
        fields.update(
            rig=getattr(args, "rig", "") or "",
            cloudcam=getattr(args, "cloudcam", "") or "",
            cloudcam_source=(
                getattr(args, "cloudcam_source", "") or ""),
            endpoint=getattr(args, "endpoint", "") or "",
            path=getattr(args, "path", "") or "",
            take=getattr(args, "take", "") or "",
            fps=getattr(args, "fps", 15.0),
            render_dir=getattr(args, "render_dir", "") or "",
            export_path=getattr(args, "export_path", "") or "")
    elif action == "run":
        fields.update(ticks=getattr(args, "ticks", 30),
                      interval_s=getattr(args, "interval", 0.0))
    elif action == "web":
        fields.update(
            output=out_path,
            ticks=getattr(args, "ticks", 30),
            max_frames=getattr(args, "max_frames", 450),
            # Parser 0 means "the rig session's size".
            width=getattr(args, "width", 0) or None,
            height=getattr(args, "height", 0) or None,
            title=getattr(args, "title", "") or "",
            overwrite=bool(getattr(args, "overwrite", False)))
    elif action == "export":
        fields["output"] = out_path
    elif action == "serve":
        fields.update(output=out_path,
                      host=getattr(args, "host", "") or "",
                      port=getattr(args, "port", 0))
    elif action == "unserve":
        fields["output"] = out_path
    elif action == "attach_rig":
        fields["rig"] = getattr(args, "value", "") or ""
    elif action == "attach_cloudcam":
        fields["cloudcam"] = getattr(args, "value", "") or ""
    elif action == "load_take":
        fields["take"] = getattr(args, "take", "") or ""

    result = show_query(action, **fields)
    if not result.get("ok"):
        print(f"show: {result.get('error') or 'failed'}",
              file=sys.stderr)
        return 1

    if action in ("list", "shows"):
        return _out(args, {"shows": result["shows"]})
    if action in ("home", "actions", "states", "phases",
                  "demos", "latest"):
        if getattr(args, "json", False):
            return _out(args, {
                key: value for key, value in result.items()
                if key not in ("reply", "actions", "post_only",
                               "source")})
        print(result["reply"])
        return 0
    if action in ("create", "status", "show", "pause",
                  "resume", "stop"):
        return _out(args, dict(result["show"]))
    if action in ("start", "run"):
        payload = dict(result["show"],
                       auto_attached=result["auto_attached"])
        export_path = getattr(args, "export", "") or ""
        if action == "run" and export_path:
            exported = show_query(
                "export", name=name, output=export_path,
                context=context)
            if not exported.get("ok"):
                print(f"show: {exported.get('error')}",
                      file=sys.stderr)
                return 1
            payload["export"] = dict(
                exported["export"],
                path=str(Path(export_path).expanduser()
                         .resolve()))
        return _out(args, payload)
    if action == "tick":
        return _out(args, dict(result["receipt"]))
    if action == "events":
        limit = getattr(args, "limit", 50)
        rows = result["events"]
        return _out(args, {
            "show": result["name"],
            "events": rows[-limit:] if limit else [],
            "events_dropped": result["events_dropped"]})
    if action == "export":
        return _out(args, dict(
            result["export"],
            path=str(Path(out_path).expanduser().resolve()),
            show=result["name"]))
    if action == "web":
        web = dict(result["web"])
        web["dir"] = str(Path(out_path).expanduser())
        web["index"] = str(
            Path(out_path).expanduser() / "index.html")
        return _out(args, dict(
            web, auto_attached=result["auto_attached"]))
    if action == "serve":
        status = dict(result["serve"],
                      dir=str(Path(out_path).expanduser()
                              .resolve()))
        print(f"serving {status['dir']} at {status['url']} "
              f"(Ctrl-C to stop)")
        if status.get("network"):
            print("listening on all interfaces (host 0.0.0.0) — "
                  "the demo is reachable on the network",
                  file=sys.stderr)
        import threading
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            print("stopping the demo server", file=sys.stderr)
        show_query("unserve", output=out_path, context=context)
        return 0
    if action == "unserve":
        return _out(args, {
            "dir": str(Path(out_path).expanduser().resolve()),
            "serving": False,
            **({"stopped": True}
               if result["unserve"]["stopped"] else {})})
    if action in ("attach_rig", "attach_cloudcam"):
        return _out(args, dict(result["attach"]))
    if action == "load_take":
        return _out(args, dict(result["take"],
                               show=result["name"]))
    if action == "drop":
        return _out(args, {"ok": True,
                           "show": result["dropped"],
                           "state": result["state"]})
    print(f"unknown show action: {action}", file=sys.stderr)
    return 2
