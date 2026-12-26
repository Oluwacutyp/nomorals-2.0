"""``nm vtuber`` — a scripted character performance on a stage,
live from the terminal.

Thin CLI over the composed vtuber query (wave 209): the same
characters, acts and performances the ``vtuber`` brain tool,
chat and /v1/devon/vtuber drive, from the terminal.
Performing an act on a show with no rig attached auto-attaches
the default rig and an idle cloudcam — and says so, by name.
"""

from __future__ import annotations

__all__ = [
    "_cmd_vtuber",
]

import argparse
import json
import sys
from typing import Any

_STRIP = {"reply", "actions", "post_only", "source", "action"}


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


def _cmd_vtuber(args: argparse.Namespace, context: Any) -> int:
    """Route `nm vtuber` subcommands through vtuber_query."""
    from ...tools.vtuber import vtuber_query

    action = args.vtuber_action
    name = (getattr(args, "session", "") or "").strip() or "default"
    if action == "character":
        path = getattr(args, "path", "") or ""
        if not path:
            out = vtuber_query("characters", limit=1_000_000)
            return _out(args, {"characters": [
                r["name"] for r in out["characters"]]})
        load_name = (getattr(args, "name", "") or "").strip()
        out = vtuber_query("load_character", path=path,
                           name=load_name)
        if out.get("ok"):
            return _out(args, out["character"])
    elif action == "act":
        path = getattr(args, "path", "") or ""
        if not path:
            out = vtuber_query("acts", limit=1_000_000)
            return _out(args, {"acts": [
                r["name"] for r in out["acts"]]})
        load_name = (getattr(args, "name", "") or "").strip()
        out = vtuber_query("load_act", path=path, name=load_name)
        if out.get("ok"):
            return _out(args, out["act"])
    elif action == "list":
        characters = vtuber_query("characters", limit=1_000_000)
        acts = vtuber_query("acts", limit=1_000_000)
        shows = vtuber_query("shows", limit=1_000_000)
        return _out(args, {
            "characters": [r["name"] for r in
                           characters["characters"]],
            "acts": [r["name"] for r in acts["acts"]],
            "shows": shows["shows"]})
    elif action == "perform":
        act_name = (getattr(args, "act", "") or "").strip()
        char_name = (getattr(args, "character", "") or "").strip()
        if not act_name or not char_name:
            print("vtuber perform needs --act NAME --character "
                  "NAME", file=sys.stderr)
            return 2
        out = vtuber_query("perform", name=name, act=act_name,
                           character=char_name)
        if out.get("ok"):
            return _out(args, {k: v for k, v in out.items()
                               if k not in _STRIP | {"ok", "show"}})
    elif action == "status":
        out = vtuber_query("status", name=name)
        if out.get("ok"):
            return _out(args, out["show"])
    elif action == "tick":
        out = vtuber_query("tick", name=name)
        if out.get("ok"):
            return _out(args, out["receipt"])
    elif action == "cue":
        duration = getattr(args, "duration", 0.0) or None
        out = vtuber_query(
            "cue", name=name,
            kind=getattr(args, "kind", "") or "",
            value=getattr(args, "value", "") or "",
            duration_s=float(duration) if duration else None)
        if out.get("ok"):
            return _out(args, {k: v for k, v in out.items()
                               if k not in _STRIP | {"ok"}})
    elif action == "live":
        if getattr(args, "detach", False):
            out = vtuber_query("live_detach", name=name)
        else:
            receiver_name = (getattr(args, "receiver", "")
                             or "").strip()
            if not receiver_name:
                print("vtuber live needs --receiver NAME",
                      file=sys.stderr)
                return 2
            out = vtuber_query("live", name=name,
                               receiver=receiver_name)
        if out.get("ok"):
            return _out(args, {k: v for k, v in out.items()
                               if k not in _STRIP})
    elif action == "stop":
        out = vtuber_query("stop", name=name)
        if out.get("ok"):
            return _out(args, {k: v for k, v in out.items()
                               if k not in _STRIP | {"show"}})
    elif action == "drop":
        out = vtuber_query("drop", name=name)
        if out.get("ok"):
            return _out(args, {k: v for k, v in out.items()
                               if k not in _STRIP})
    else:
        print(f"unknown vtuber action: {action}",
              file=sys.stderr)
        return 2
    print(f"vtuber: {out.get('error') or 'failed'}",
          file=sys.stderr)
    return 1
