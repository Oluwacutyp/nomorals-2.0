"""``nm sceneproject`` — one directory tying scenes, takes, rigs
and assets together, live from the terminal.

Thin CLI over the scene-project query (wave 219): the same
composition the ``scene_project`` brain tool and the
``/v1/devon/scene-project`` endpoint drive, from the terminal.
A project is a sealed manifest (``<name>.dvproject``) plus
``Config/DefaultProject.ini`` plus ``Content/Scenes|Takes|Rigs|
Assets/`` — no hub, no shared queue. Create/import without an
explicit ``--root`` land under ``<NM_HOME>/projects``, never
silently in the process cwd.
"""

from __future__ import annotations

__all__ = [
    "_cmd_sceneproject",
]

import argparse
import json
import sys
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


def _fail(message: str) -> int:
    print(f"sceneproject: {message}", file=sys.stderr)
    return 2


def _cmd_sceneproject(args: argparse.Namespace, context: Any) -> int:
    """Route `nm sceneproject` subcommands through the query."""
    from ...tools.scene_project import scene_project_query

    action = str(getattr(args, "sceneproject_action", "") or "")
    name = (getattr(args, "name", "") or "").strip() or "default"
    root = getattr(args, "root", None)
    # The parser's "." default is the old silent-cwd behaviour;
    # an explicit other root is honoured exactly.
    root = None if root in (None, "", ".") else root
    kwargs: dict[str, Any] = {"context": context, "limit": 100000}
    mapping = {
        "list": "projects", "status": "project",
        "import-uproject": "import_uproject",
        "add-scene": "add_scene", "add-take": "add_take",
        "add-rig": "add_rig", "add-asset": "add_asset",
        "set-default": "set_default",
        "open-scene": "open_scene", "bind-show": "bind_show",
    }
    if action == "take-path":
        out = scene_project_query(
            "entry", name=name, kind="takes",
            entry=(getattr(args, "take", "") or ""), **kwargs)
        if not out["ok"]:
            return _fail(out["error"])
        from ...media.project import get_project

        project = get_project(name)
        return _out(args, {
            "project": name, "take": args.take,
            "path": str(project.take_path(args.take))})
    query_action = mapping.get(action, action)
    if action == "create":
        kwargs.update(name=args.project_name, root=root,
                      description=args.description or "",
                      category=args.category or "")
    elif action in ("open", "import-uproject"):
        kwargs.update(path=args.path, root=root)
    elif action in ("add-scene", "add-take", "add-rig",
                    "add-asset"):
        kwargs.update(
            name=name, path=args.path,
            entry=(getattr(args, "entry", "") or ""),
            copy=not getattr(args, "link", False),
            asset_kind=(getattr(args, "kind", "") or "")
            if action == "add-asset" else "")
    elif action == "remove":
        kwargs.update(name=name, kind=args.kind, entry=args.entry,
                      delete_file=bool(
                          getattr(args, "delete_file", False)))
    elif action in ("set-default", "open-scene"):
        kwargs.update(name=name, scene=args.scene)
    elif action == "export":
        kwargs.update(name=name, output=args.out)
    elif action == "bind-show":
        kwargs.update(name=name, show=args.show or "",
                      take=args.take or "")
    elif action in ("status", "validate", "drop"):
        kwargs.update(name=name)
    elif action != "list":
        return _fail(f"unknown sceneproject action {action!r}")
    out = scene_project_query(query_action, **kwargs)
    if not out["ok"]:
        return _fail(out["error"])
    if action == "list":
        return _out(args, {"projects": out["projects"]})
    if action == "create":
        return _out(args, dict(out["project"], created=True))
    if action == "open":
        return _out(args, out["project"])
    if action == "import-uproject":
        return _out(args, dict(out["project"],
                               import_receipt=out["import_receipt"]))
    if action == "status":
        return _out(args, out["project"])
    if action == "validate":
        return _out(args, {
            "project": out["name"], "valid": out["valid"],
            "problems": [r["problem"] for r in out["problems"]]})
    if action in ("add-scene", "add-take", "add-rig", "add-asset",
                  "remove", "set-default"):
        return _out(args, dict(out["receipt"],
                               project=out["name"]))
    if action == "open-scene":
        return _out(args, {"project": out["name"],
                           "scene": out["scene"],
                           "title": out["title"],
                           "nodes": out["nodes"],
                           "tracks": out["tracks"]})
    if action == "export":
        return _out(args, out["receipt"])
    if action == "bind-show":
        return _out(args, out["show"])
    if action == "drop":
        return _out(args, {"dropped": out["dropped"]})
    return _fail(f"unknown sceneproject action {action!r}")
