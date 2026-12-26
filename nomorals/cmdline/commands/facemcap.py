"""``nm facemcap`` — ARKit LiveLink CSV facial capture, as face
takes, live from the terminal.

Thin CLI over the composed facemcap query (wave 213): the same
takes the ``facemcap`` brain tool and ``/facemcap`` chat verb
drive, from the terminal, legacy shapes and return codes kept.
A take is loaded from a ``.morph_anim.json`` manifest, a
face-take ``.json`` or a ``.csv``; driving it steps it through
a rig session frame by frame.
"""

from __future__ import annotations

__all__ = [
    "_cmd_facemcap",
]

import argparse
import json
import sys
from typing import Any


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


def _cmd_facemcap(args: argparse.Namespace, context: Any) -> int:
    """Route `nm facemcap` subcommands through facemcap_query."""
    from ...tools.facemcap import facemcap_query

    action = args.facemcap_action
    name = (getattr(args, "session", "") or "").strip() or "default"
    kwargs: dict[str, Any] = {
        "name": "" if action == "list" else name,
        "context": context, "limit": 1_000_000}
    if action == "load":
        if not args.path:
            print("facemcap load needs --path "
                  "<path.morph_anim.json|path.json|path.csv>",
                  file=sys.stderr)
            return 2
        kwargs.update(
            path=args.path, mapping=args.mapping or "",
            root=args.root or "", fps=args.fps)
    if action in ("drive", "render"):
        kwargs["rig"] = args.rig or "default"
    if action == "drive":
        kwargs.update(
            render_dir=getattr(args, "render_dir", "") or "",
            export=getattr(args, "export", "") or "")
    if action in ("frame", "render"):
        kwargs["index"] = args.index
    if action in ("export", "render"):
        if not args.out:
            need = "path.json" if action == "export" else "path.png"
            print(f"facemcap {action} needs --out <{need}>",
                  file=sys.stderr)
            return 2
        kwargs["output"] = args.out
    if action == "attach":
        kwargs["show"] = args.show
    result = facemcap_query(action, **kwargs)
    if not result.get("ok"):
        error = str(result.get("error") or "facemcap failed")
        print(f"facemcap: {error}", file=sys.stderr)
        # Legacy return code: an out-of-range frame is a
        # usage error (2), every other refusal is 1.
        if action == "frame" \
                and result.get("error_kind") == "not_found" \
                and "has frames" in error:
            return 2
        return 1
    if action == "list":
        return _out(args, {"takes": result["takes"]})
    if action == "load":
        return _out(args, dict(result["take"], ok=True))
    if action == "status":
        return _out(args, dict(result["take"]))
    if action == "frame":
        return _out(args, dict(result["frame"],
                               take=result["name"],
                               index=result["index"],
                               total=result["total"]))
    if action == "drive":
        return _out(args, dict(result["drive"]))
    if action == "export":
        return _out(args, dict(result["export"]))
    if action == "render":
        return _out(args, dict(result["render"]))
    if action == "drop":
        return _out(args, {"ok": True,
                           "take": result["dropped"],
                           "frames": result["frames"]})
    if action == "attach":
        return _out(args, dict(result["attach"]))
    print(f"unknown facemcap action: {action}", file=sys.stderr)
    return 2
