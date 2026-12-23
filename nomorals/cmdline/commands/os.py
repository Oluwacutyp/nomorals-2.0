"""``nm os`` — Devon's own OS control plane, from the terminal.

Thin CLI over the ``devon_os`` brain tool: the same L6 kernel the
``/devonos`` chat command drives — lifecycle, service registry,
health monitor, snapshots, resources. With no live kernel in this
process it says so instead of inventing one.

This is Devon's *own* OS layer. The host machine's services are
``nm host services`` — a different surface for a different thing.
"""

from __future__ import annotations

__all__ = [
    "_cmd_os",
]

import argparse
import json
import sys
from typing import Any

from ...tools.devon_os import devon_os_sync
from ..emit import _emit


def _cmd_os(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm os`` subcommands."""
    action = getattr(args, "os_action", None) or "status"
    if action == "status":
        result = devon_os_sync(action="status")
        if not result.get("ok"):
            print(f"os: {result.get('error')}", file=sys.stderr)
            if result.get("fix"):
                print(f"  fix: {result['fix']}", file=sys.stderr)
            return 1
        _emit(args, result, json.dumps(result, indent=2, default=str)
              if getattr(args, "json", False) else
              "devon kernel — "
              f"{'READY' if result.get('ready') else 'STOPPED'}"
              f" (uptime {result.get('uptime_s') or '?'}s)\n"
              f"  services: "
              f"{', '.join(result.get('services', []) or ['none'])}\n"
              f"  supervising: {result.get('supervising')} · "
              f"restarts: {result.get('restarts_total', 0)}")
        return 0
    if action == "services":
        result = devon_os_sync(action="services")
        if not result.get("ok"):
            print(f"os: {result.get('error')}", file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, default=str))
            return 0
        lines = ["devon services:"]
        for detail in result.get("details", []):
            mark = ("▶" if detail.get("started") else
                    "✓" if detail.get("constructed") else "·")
            lines.append(f"  {mark} {detail.get('name')}"
                         + (f" — {detail.get('description')}"
                            if detail.get("description") else ""))
        if not result.get("details"):
            lines.append("  (none adopted)")
        _emit(args, result, "\n".join(lines))
        return 0
    if action == "health":
        result = devon_os_sync(action="health")
        if not result.get("ok"):
            print(f"os: {result.get('error')}", file=sys.stderr)
            return 1
        _emit(args, result, json.dumps(result, indent=2, default=str)
              if getattr(args, "json", False) else
              "devon health:\n" + str(result.get("render", "")))
        return 0
    if action == "snapshots":
        result = devon_os_sync(action="snapshots")
        if not result.get("ok"):
            print(f"os: {result.get('error')}", file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2, default=str))
            return 0
        snaps = result.get("snapshots", [])
        if not snaps:
            print("devon os: no snapshots yet")
            return 0
        lines = ["devon snapshots:"]
        for snap in snaps:
            lines.append(f"  {snap.get('id')}: {snap.get('label') or ''} "
                         f"({snap.get('created_at') or '?'})")
        _emit(args, result, "\n".join(lines))
        return 0
    if action == "snapshot":
        result = devon_os_sync(
            action="snapshot",
            params={"label": getattr(args, "label", "") or ""})
        if not result.get("ok"):
            print(f"os: {result.get('error')}", file=sys.stderr)
            return 1
        snap = result.get("snapshot", {})
        print(f"devon os: snapshot {snap.get('id')} created"
              + (f" — {snap.get('label')}" if snap.get("label") else ""))
        return 0
    if action == "resources":
        result = devon_os_sync(action="resources")
        if not result.get("ok"):
            print(f"os: {result.get('error')}", file=sys.stderr)
            return 1
        if result.get("resources") is None:
            print("devon os: "
                  + str(result.get("note") or "no resources"))
            return 0
        _emit(args, result, json.dumps(result.get("resources"), indent=2,
                                       default=str))
        return 0
    print(f"unknown os action: {action}", file=sys.stderr)
    return 2
