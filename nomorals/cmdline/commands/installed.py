"""``nm installed`` — the installed-apps surface, live from the terminal.

Thin CLI over the ``installed_apps`` brain tool: the same inventory
the tool reads, from the terminal. ``list``/``search`` read the
cached inventory and say how stale it is; ``refresh`` re-scans the
machine now; ``launch``/``focus``/``kill`` act through the computer
organ (a desktop session is opened on demand for a launch).
"""

from __future__ import annotations

__all__ = [
    "_cmd_installed",
]

import argparse
import json
import sys
from typing import Any

from ...tools.installed_apps import installed_apps_sync


def _out(args: argparse.Namespace, obj: Any) -> int:
    if getattr(args, "json", False):
        print(json.dumps(obj, indent=2, default=str))
        return 0
    if isinstance(obj, dict):
        for key, value in obj.items():
            print(f"{key}: {value}")
    elif isinstance(obj, list):
        for item in obj:
            print(item)
    else:
        print(obj)
    return 0


def _cache_line(cache: dict[str, Any]) -> str:
    scanned = cache.get("scanned_at") or "never"
    age = cache.get("age_seconds")
    age_text = f"{age:.0f}s ago" if isinstance(age, (int, float)) else "?"
    stale = " — STALE, run `nm installed refresh`" \
        if cache.get("stale") else ""
    return (f"inventory scanned {scanned} ({age_text}) on "
            f"{cache.get('platform') or '?'}{stale}")


def _apps_text(apps: list[dict[str, Any]]) -> str:
    if not apps:
        return "no installed apps found (run `nm installed refresh`)"
    lines = []
    for app in apps:
        bits = [app.get("name") or "(unnamed)"]
        if app.get("version"):
            bits.append(app["version"])
        if app.get("publisher"):
            bits.append(f"by {app['publisher']}")
        sources = ", ".join(app.get("sources") or [])
        if sources:
            bits.append(f"[{sources}]")
        if not app.get("launchable"):
            bits.append("(not launchable: "
                        f"{app.get('launch_note') or 'no launch command'})")
        elif app.get("executable_path"):
            bits.append(f"— {app['executable_path']}")
        lines.append(" ".join(bits))
    return "\n".join(lines)


def _instances_text(result: dict[str, Any]) -> str:
    instances = result.get("instances") or []
    if not instances:
        name = result.get("app")
        return "no running instances" + (f" of {name}" if name else "")
    lines = []
    for row in instances:
        bits = []
        if row.get("app"):
            bits.append(str(row["app"]))
        if row.get("pid"):
            bits.append(f"pid {row['pid']}")
        if row.get("window_id") is not None:
            bits.append(f"window {row['window_id']}")
        if row.get("title"):
            bits.append(f"“{row['title']}”")
        if row.get("session"):
            bits.append(f"session {row['session']}")
        sources = ", ".join(row.get("sources") or [])
        if sources:
            bits.append(f"({sources})")
        lines.append(" · ".join(bits))
    note = result.get("note") or ""
    if note:
        lines.append(note)
    return "\n".join(lines)


def _cmd_installed(args: argparse.Namespace, context: Any) -> int:
    """Route `nm installed` subcommands."""
    action = args.installed_action
    try:
        if action in ("list", "search"):
            query = ""
            if action == "search":
                query = " ".join(getattr(args, "query", []) or []).strip()
                if not query:
                    print("search needs a query", file=sys.stderr)
                    return 2
            result = installed_apps_sync(
                action, query=query,
                source=getattr(args, "source", "") or "",
                limit=int(getattr(args, "limit", 0) or 0),
                include_hidden=bool(getattr(args, "all", False)),
                force=bool(getattr(args, "refresh", False)))
            if not result.get("ok"):
                print(f"{action} failed: {result.get('error')}",
                      file=sys.stderr)
                return 1
            if getattr(args, "json", False):
                return _out(args, result)
            print(_cache_line(result.get("cache") or {}))
            print(_apps_text(result.get("apps") or []))
            print(f"{result.get('count', 0)} app(s)")
            return 0
        if action == "refresh":
            result = installed_apps_sync("refresh")
            if not result.get("ok"):
                print(f"refresh failed: {result.get('error')}",
                      file=sys.stderr)
                return 1
            if getattr(args, "json", False):
                return _out(args, result)
            print(f"re-scanned {result.get('platform')}: "
                  f"{result.get('count', 0)} app(s)")
            for source, row in (result.get("sources") or {}).items():
                err = row.get("error")
                print(f"  {source}: {row.get('count', 0)}"
                      + (f" — {err}" if err else ""))
            return 0
        if action == "status":
            return _out(args, installed_apps_sync("status"))
        if action == "launch":
            name = " ".join(getattr(args, "name", []) or []).strip()
            if not name:
                print("launch needs an app name", file=sys.stderr)
                return 2
            result = installed_apps_sync(
                "launch", name=name,
                args=list(getattr(args, "args", []) or []),
                session=getattr(args, "session", "") or "")
            if not result.get("ok"):
                print(f"launch failed: {result.get('error')}",
                      file=sys.stderr)
                return 1
            if getattr(args, "json", False):
                return _out(args, result)
            app = result.get("app") or {}
            print(f"launched {app.get('name') or name}"
                  + (f" (pid {result['pid']})"
                     if result.get("pid") else "")
                  + f" on session {result.get('session')}")
            return 0
        if action == "running":
            name = " ".join(getattr(args, "name", []) or []).strip()
            result = installed_apps_sync("running", name=name)
            if not result.get("ok"):
                print(f"running failed: {result.get('error')}",
                      file=sys.stderr)
                return 1
            if getattr(args, "json", False):
                return _out(args, result)
            print(_instances_text(result))
            return 0
        if action in ("focus", "kill"):
            target = " ".join(getattr(args, "target", []) or []).strip()
            if not target:
                print(f"{action} needs a target (name, pid, window)",
                      file=sys.stderr)
                return 2
            result = installed_apps_sync(
                action, target=target,
                session=getattr(args, "session", "") or "")
            if not result.get("ok"):
                print(f"{action} failed: {result.get('error')}",
                      file=sys.stderr)
                return 1
            if getattr(args, "json", False):
                return _out(args, result)
            if action == "focus":
                inst = result.get("instance") or {}
                print(f"focused {inst.get('app') or target}"
                      + (f" (window {inst.get('window_id')})"
                         if inst.get("window_id") is not None else ""))
                return 0
            print(f"{action}: {result.get('killed', 0)} of "
                  f"{result.get('count', 0)} instance(s) ended")
            for outcome in result.get("outcomes") or []:
                if not outcome.get("ok"):
                    inst = outcome.get("instance") or {}
                    print(f"  failed {inst.get('app') or inst.get('pid')}: "
                          f"{outcome.get('error')}", file=sys.stderr)
            return 0
        print(f"unknown installed action {action!r}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 — CLI prints, never traces
        print(f"installed {action} failed: {exc}", file=sys.stderr)
        return 1
