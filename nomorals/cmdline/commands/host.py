"""``nm host`` — the host OS, live from the terminal.

Thin CLI over the ``host_access`` brain tool: the same processes,
host services, clipboard, notifications, volume, brightness,
display, settings, camera and mic the tool reaches, from the
terminal. Every capability reports available/unavailable with the
reason — never a fake value.

Host services here are the *operating system's* services (systemd /
Windows SCM / launchd). Devon's own in-process services are
``nm os`` — a different surface for a different thing.
"""

from __future__ import annotations

__all__ = [
    "_cmd_host",
]

import argparse
import json
import sys
from typing import Any

from ...tools.host_access import host_access_sync
from ..emit import _emit


def _print_processes(args: argparse.Namespace, result: dict) -> int:
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, default=str))
        return 0
    rows = result.get("processes") or []
    if not rows:
        print(result.get("reason") or "no processes matched")
        return 0 if result.get("ok") else 1
    lines = []
    for row in rows:
        cpu = row.get("cpu_percent")
        mem = row.get("mem_percent")
        lines.append(
            f"{row.get('pid'):>7}  {(row.get('name') or '')[:28]:<28}  "
            f"cpu {cpu if cpu is not None else '?':>5}%  "
            f"mem {mem if mem is not None else '?':>5}%  "
            f"{row.get('user') or ''}  {row.get('started') or ''}")
    _emit(args, result, "\n".join(lines)
          + f"\n{result.get('count')} shown of {result.get('total')} "
          f"(backend: {result.get('backend')})")
    return 0


def _print_services(args: argparse.Namespace, result: dict) -> int:
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, default=str))
        return 0
    rows = result.get("services") or []
    if not rows:
        print(result.get("reason") or "no host services matched")
        return 0 if result.get("ok") else 1
    lines = []
    for row in rows:
        lines.append(
            f"  {(row.get('name') or '')[:40]:<40}  "
            f"{row.get('state') or row.get('active') or ''}"
            + (f" — {row.get('description')}"
               if row.get("description") else ""))
    _emit(args, result, "\n".join(lines)
          + f"\n{result.get('count')} host services "
          f"(backend: {result.get('backend')})")
    return 0


def _cmd_host(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm host`` subcommands."""
    action = getattr(args, "host_action", None) or "status"
    if action == "status":
        result = host_access_sync(action="status")
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, default=str))
            return 0
        lines = [f"host: {result.get('platform')}"]
        for name, cap in (result.get("capabilities") or {}).items():
            if cap.get("available"):
                lines.append(f"  {name}: available "
                             f"({cap.get('backend')})")
            else:
                lines.append(f"  {name}: unavailable — "
                             f"{cap.get('reason')}")
        _emit(args, result, "\n".join(lines))
        return 0
    if action == "processes":
        result = host_access_sync(
            action="processes",
            name=getattr(args, "name", "") or None,
            limit=int(getattr(args, "limit", 0) or 0),
            sort=getattr(args, "sort", "cpu") or "cpu")
        if not result.get("ok"):
            print(f"processes: {result.get('reason') or result.get('error')}",
                  file=sys.stderr)
            return 1
        return _print_processes(args, result)
    if action == "services":
        result = host_access_sync(
            action="services",
            name=getattr(args, "name", "") or None)
        if not result.get("ok"):
            print(f"services: {result.get('reason') or result.get('error')}",
                  file=sys.stderr)
            return 1
        return _print_services(args, result)
    if action == "service":
        verb = getattr(args, "service_verb", "status") or "status"
        result = host_access_sync(
            action="service",
            name=getattr(args, "name", "") or "",
            verb=verb)
        if not result.get("ok"):
            print(f"service: {result.get('error') or result.get('reason')}",
                  file=sys.stderr)
            return 1
        _emit(args, result, json.dumps(result, indent=2, default=str)
              if getattr(args, "json", False) else
              (f"{result.get('name')}: {verb} OK"
               if verb != "status" else
               f"{result.get('name')}: "
               f"{(result.get('service') or {}).get('state', '?')}"))
        return 0
    if action == "clipboard":
        verb = getattr(args, "clipboard_verb", "read") or "read"
        if verb == "write":
            text = getattr(args, "text", "") or ""
            result = host_access_sync(action="clipboard", verb="write",
                                      text=text)
            if not result.get("ok"):
                why = result.get("error") or result.get("reason")
                print(f"clipboard: {why}", file=sys.stderr)
                return 1
            print(f"clipboard: wrote {result.get('chars')} chars "
                  f"({result.get('backend')})")
            return 0
        result = host_access_sync(action="clipboard", verb="read")
        if not result.get("ok"):
            why = result.get("error") or result.get("reason")
            print(f"clipboard: {why}", file=sys.stderr)
            return 1
        _emit(args, result, result.get("text") or "")
        return 0
    if action == "notify":
        result = host_access_sync(
            action="notify",
            title=getattr(args, "title", "") or "Devon",
            body=getattr(args, "body", "") or "")
        if not result.get("ok"):
            print(f"notify: {result.get('error') or result.get('reason')}",
                  file=sys.stderr)
            return 1
        print(f"notified via {result.get('backend')}")
        return 0
    if action == "volume":
        verb = getattr(args, "volume_verb", "get") or "get"
        kwargs: dict[str, Any] = {"verb": verb}
        if verb == "set":
            kwargs["level"] = int(getattr(args, "level", 50) or 50)
        result = host_access_sync(action="volume", **kwargs)
        if not result.get("ok"):
            print(f"volume: {result.get('error') or result.get('reason')}",
                  file=sys.stderr)
            return 1
        _emit(args, result, json.dumps(result, indent=2, default=str)
              if getattr(args, "json", False) else
              f"volume: {result.get('level')}%"
              + (" (muted)" if result.get("muted") else ""))
        return 0
    if action == "brightness":
        verb = getattr(args, "brightness_verb", "get") or "get"
        kwargs = {"verb": verb}
        if verb == "set":
            kwargs["level"] = int(getattr(args, "level", 50) or 50)
        result = host_access_sync(action="brightness", **kwargs)
        if not result.get("ok"):
            why = result.get("error") or result.get("reason")
            print(f"brightness: {why}", file=sys.stderr)
            return 1
        _emit(args, result, json.dumps(result, indent=2, default=str)
              if getattr(args, "json", False) else
              f"brightness: {result.get('level')}%")
        return 0
    if action == "display":
        result = host_access_sync(action="display")
        if not result.get("ok"):
            print(f"display: {result.get('error') or result.get('reason')}",
                  file=sys.stderr)
            return 1
        _emit(args, result, json.dumps(result, indent=2, default=str)
              if getattr(args, "json", False) else
              "\n".join(f"  {d.get('name')}: {d.get('resolution')}"
                        for d in result.get("displays") or [])
              or "no displays reported")
        return 0
    if action == "settings":
        result = host_access_sync(
            action="settings",
            target=getattr(args, "target", "") or "")
        if not result.get("ok"):
            print(f"settings: {result.get('error') or result.get('reason')}",
                  file=sys.stderr)
            return 1
        _emit(args, result, json.dumps(result, indent=2, default=str)
              if getattr(args, "json", False) else
              f"opened settings ({result.get('backend')})")
        return 0
    if action == "camera":
        result = host_access_sync(
            action="camera",
            path=getattr(args, "out", "") or "",
            device=int(getattr(args, "device", 0) or 0))
        if not result.get("ok"):
            print(f"camera: {result.get('error') or result.get('reason')}",
                  file=sys.stderr)
            return 1
        print(f"frame saved to {result.get('path')} "
              f"({result.get('backend')})")
        return 0
    if action == "mic":
        result = host_access_sync(
            action="mic",
            path=getattr(args, "out", "") or "",
            seconds=float(getattr(args, "seconds", 5) or 5))
        if not result.get("ok"):
            print(f"mic: {result.get('error') or result.get('reason')}",
                  file=sys.stderr)
            return 1
        print(f"recorded {result.get('seconds')}s to {result.get('path')} "
              f"({result.get('backend')})")
        return 0
    print(f"unknown host action: {action}", file=sys.stderr)
    return 2
