"""``nm extensions`` — Studio extensions from the console.

The console twin of chat ``/extensions`` over the same brain tool
(``tools/studio_extensions.py`` — ``run_studio_extensions``):
list, install, enable, disable, uninstall, theme, themes, panels.
No second dispatch — the command only parses argv and renders
what the tool returns.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_extensions"]


def _render(value: dict[str, Any], args: argparse.Namespace) -> int:
    if getattr(args, "json", False):
        print(json.dumps(value, indent=2, default=str))
        return 0 if value.get("ok") else 1
    if not value.get("ok"):
        print(f"extensions failed: {value.get('error', '?')}",
              file=sys.stderr)
        return 1
    action = str(getattr(args, "extensions_action", "") or "list")
    if action == "list":
        installed = value.get("installed") or []
        print("studio extensions:")
        if not installed:
            print("  none installed yet — nm extensions install "
                  "<path-or-url> installs one.")
        for row in installed:
            print(f"  {row.get('id')} {row.get('version')} — "
                  f"{row.get('kind')} — {row.get('name')} "
                  f"({row.get('tier')})"
                  + (" — on" if row.get("enabled_for_studio")
                     else " — off"))
        active = value.get("active_theme")
        print("theme: " + (active or "the Studio's own look"))
        return 0
    if action == "themes":
        themes = value.get("themes") or []
        print("installed themes:")
        for row in themes:
            print(f"  {row.get('id')} — {row.get('name')}")
        return 0
    if action == "panels":
        panels = value.get("panels") or []
        print(f"panels for page {value.get('page', '')}:")
        if not panels:
            print("  none.")
        for row in panels:
            print(f"  {row.get('id')} — {row.get('title')} "
                  f"({row.get('slot')}, "
                  f"{len(row.get('blocks') or [])} block(s))")
        return 0
    print(json.dumps(value, indent=2, default=str))
    return 0


def _cmd_extensions(args: argparse.Namespace, context: Any) -> int:
    """Route ``nm extensions <action> <id-or-path>``."""
    from ...tools.studio_extensions import run_studio_extensions

    action = str(getattr(args, "extensions_action", "") or "list"
                 ).strip().lower()
    target = str(getattr(args, "extensions_target", "") or "").strip()
    sha256 = str(getattr(args, "sha256", "") or "").strip()
    size = int(getattr(args, "size", 0) or 0)
    page = str(getattr(args, "page", "") or "").strip()
    kwargs: dict[str, Any] = {"action": action}
    if action == "install":
        kwargs["path"] = target
        kwargs["sha256"] = sha256
        kwargs["size"] = size
    elif action in ("enable", "disable", "uninstall", "theme"):
        kwargs["ext_id"] = target
    elif action == "panels":
        kwargs["page"] = page or target or "photo"
    try:
        value = run_studio_extensions(context, **kwargs)
    except Exception as exc:  # noqa: BLE001 - a failed action is a CLI error, not a crash
        print(f"extensions {action} failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1
    if not isinstance(value, dict):
        value = {"ok": True, "value": value}
    return _render(value, args)
