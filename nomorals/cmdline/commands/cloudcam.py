"""``nm cloudcam`` — streamed point clouds, live from the terminal.

Thin CLI over the composed cloudcam query (wave 212): the same
sessions the ``cloudcam`` brain tool and ``/cloudcam`` chat verb
drive, from the terminal, legacy shapes and return codes kept
(list/status still materialise the default session, as they
always have; the composed reads do not).
"""

from __future__ import annotations

__all__ = [
    "_cmd_cloudcam",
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


def _cmd_cloudcam(args: argparse.Namespace, context: Any) -> int:
    """Route `nm cloudcam` subcommands through cloudcam_query."""
    from ...media.cloudcam import get_session
    from ...tools.cloudcam import cloudcam_query

    action = args.cloudcam_action
    name = (getattr(args, "session", "") or "").strip() or "default"
    if action in ("list", "status"):
        # Legacy CLI shape: the default session exists after a
        # bare list/status, as it always has.
        get_session("default")
    kwargs: dict[str, Any] = {
        "name": "" if action == "list" else name,
        "context": context,
                              "limit": 1_000_000}
    if action == "start":
        kwargs.update(
            source=(args.source or "idle").strip().lower(),
            endpoint=args.endpoint or "",
            path=args.path or "",
            width=args.width, height=args.height,
            capacity=args.capacity)
    if action in ("export", "render"):
        if not args.out:
            need = "path.ply" if action == "export" else "path.png"
            print(f"cloudcam {action} needs --out <{need}>",
                  file=sys.stderr)
            return 2
        kwargs["output"] = args.out
    if action == "render":
        kwargs.update(view=args.view, width=args.width_png,
                      height=args.height_png)
    result = cloudcam_query(action, **kwargs)
    if not result.get("ok"):
        error = str(result.get("error") or "cloudcam failed")
        if "staged no frame" in error:
            print(f"cloudcam session {name!r} has staged no "
                  f"frame yet — start a source and tick first",
                  file=sys.stderr)
            return 1
        print(f"cloudcam: {error}", file=sys.stderr)
        return 1
    if action == "list":
        return _out(args, {"sessions": result["sessions"]})
    if action == "status":
        return _out(args, dict(result["session"]))
    if action in ("start", "stop"):
        return _out(args, dict(result["session"], ok=True))
    if action in ("tick", "stage"):
        return _out(args, dict(result["receipt"]))
    if action == "export":
        return _out(args, dict(result["export"], session=name,
                               points=result["points"]))
    if action == "render":
        return _out(args, dict(result["render"], session=name))
    print(f"unknown cloudcam action: {action}", file=sys.stderr)
    return 2
