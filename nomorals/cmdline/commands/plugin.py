"""``nm plugin`` — install, list, enable/disable, remove, run plugins.

Live verbs (health/search/upgrade/config/status/sync/approve) sit on
the same registry; ``status``/``sync`` use the resident bridge when
the context carries one and otherwise report the honest
installed/enabled view (a CLI process is not the resident host).
"""

from __future__ import annotations

__all__ = [
    "_cmd_plugin",
]

import json
import sys
from pathlib import Path
from typing import Any


def _registry(context: Any) -> Any:
    from ...plugins import PluginRegistry
    settings = getattr(context, "settings", None)
    root = getattr(settings, "workspace_dir", None) if settings else None
    base = Path(root) if root else Path.cwd() / "workspace"
    return PluginRegistry(context.db, base / "plugins")


def _marketplace(context: Any) -> Any:
    """The review/rating store over the SAME plugins dir as the registry.

    Reviews live beside the installed plugins
    (``<plugins>/marketplace_reviews.json``) so ``listings`` can join
    installed plugins with their ratings.
    """
    from ...plugins import Marketplace
    settings = getattr(context, "settings", None)
    root = getattr(settings, "workspace_dir", None) if settings else None
    base = Path(root) if root else Path.cwd() / "workspace"
    return Marketplace(plugins_dir=base / "plugins")


def _bridge(context: Any) -> Any:
    """The resident bridge when this process has one, else None."""
    bridge = getattr(context, "plugins_bridge", None)
    if bridge is not None:
        return bridge
    extras = getattr(context, "extras", None) or {}
    return extras.get("plugin_bridge")


def _status_dict(context: Any) -> dict[str, Any]:
    """Bridge status when live; honest registry view otherwise."""
    bridge = _bridge(context)
    if bridge is not None:
        return bridge.status()
    from ...plugins import consent_mode, list_skill_packs
    from ...plugins.shipping import list_plugins as _shipping_list
    reg = _registry(context)
    plugins = []
    for p in reg.list():
        plugins.append({
            "name": p.name, "version": p.version, "enabled": p.enabled,
            "active": False,
            "display_name": p.manifest.display_name,
            "description": p.manifest.description,
            "permissions": list(p.manifest.permissions),
            "consent": reg.consent_status(p),
            "contributes": p.manifest.contribution_summary(),
            "contribution_detail": p.manifest.contribution_detail(),
            "warnings": list(p.manifest.warnings),
            "path": p.path,
        })
    commands: dict[str, Any] = {}
    tools: list[dict[str, Any]] = []
    for p in reg.list(enabled_only=True):
        for cmd in p.manifest.commands:
            commands.setdefault(cmd.name, {
                "name": cmd.name, "plugin": p.name,
                "title": cmd.title or cmd.name,
                "description": cmd.description, "public": cmd.public,
                "min_args": cmd.min_args, "max_args": cmd.max_args,
                "callable": cmd.callable, "live": False})
        for tool in p.manifest.tools:
            tools.append({"name": tool.name, "plugin": p.name,
                          "capability": tool.capability,
                          "kind": tool.kind, "confirm": tool.confirm,
                          "callable": tool.callable, "live": False})
    return {
        "live": False,
        "note": "no resident bridge in this process; "
                "installed/enabled view only",
        "consent_mode": consent_mode(),
        "plugins": plugins,
        "active": [],
        "commands": commands,
        "tools": tools,
        "failures": [],
        "shipping": _shipping_list(reg.home),
        "skill_packs": list_skill_packs(reg.home),
    }


def _cmd_plugin(args: Any, context: Any) -> int:
    """Route ``nm plugin <verb>``."""
    words = list(getattr(args, "task", None) or [])
    if not words:
        print("usage: nm plugin install <path|url|zip>\n"
              "       nm plugin upgrade <path|url|zip>\n"
              "       nm plugin list [--json]\n"
              "       nm plugin listings [--json]\n"
              "       nm plugin search <query> [--json]\n"
              "       nm plugin info <name> [--json]\n"
              "       nm plugin health <name> [--json]\n"
              "       nm plugin status [--json]\n"
              "       nm plugin sync [--json]\n"
              "       nm plugin config get <name> [key] [--json]\n"
              "       nm plugin config set <name> <key> <json-value>\n"
              "       nm plugin approve <name>\n"
              "       nm plugin review <name> <stars 1-5> [text]\n"
              "       nm plugin enable|disable <name>\n"
              "       nm plugin remove <name>\n"
              "       nm plugin run <name> [entry] [--json]",
              file=sys.stderr)
        return 2
    verb, rest = words[0], words[1:]
    if verb == "install":
        return _pl_install(args, context, rest)
    if verb == "upgrade":
        return _pl_upgrade(args, context, rest)
    if verb == "search":
        return _pl_search(args, context, rest)
    if verb == "health":
        return _pl_health(args, context, rest)
    if verb == "status":
        return _pl_status(args, context)
    if verb == "sync":
        return _pl_sync(args, context)
    if verb == "config":
        return _pl_config(args, context, rest)
    if verb == "approve":
        return _pl_approve(args, context, rest)
    if verb == "list":
        return _pl_list(args, context)
    if verb == "listings":
        return _pl_listings(args, context)
    if verb == "info":
        return _pl_info(args, context, rest)
    if verb == "review":
        return _pl_review(args, context, rest)
    if verb == "enable":
        return _pl_enable(args, context, rest)
    if verb == "disable":
        return _pl_disable(args, context, rest)
    if verb == "remove":
        return _pl_remove(args, context, rest)
    if verb == "run":
        return _pl_run(args, context, rest)
    print(f"unknown plugin verb: {verb}", file=sys.stderr)
    return 2


def _as_json(args: Any) -> bool:
    return bool(getattr(args, "json", False))


def _pl_install(args: Any, context: Any, rest: list[str]) -> int:
    from ...plugins import PluginError
    if not rest:
        print("usage: nm plugin install <path|url|zip>", file=sys.stderr)
        return 2
    reg = _registry(context)
    try:
        plugin = reg.install(rest[0])
    except PluginError as exc:
        # PluginTestFailed is a PluginError: a plugin whose own tests
        # fail is refused here, with the failure named, nothing installed.
        print(f"install failed: {exc}", file=sys.stderr)
        return 1
    print(f"installed {plugin.name} {plugin.version}")
    result = getattr(reg, "last_test_result", None) or {}
    found = result.get("tests_found", 0)
    if found:
        print(f"  tests: {found} passed")
    else:
        print("  tests: none found (vacuous pass)")
    if plugin.manifest.permissions:
        print("  permissions: " + ", ".join(plugin.manifest.permissions))
    consent = reg.consent_status(plugin)
    print(f"  consent: mode={consent['mode']} "
          f"approved={consent['approved']} granted={consent['granted']}")
    if not consent["approved"]:
        print(f"  installed disabled — approve with: "
              f"nm plugin approve {plugin.name}")
    for warning in plugin.manifest.warnings:
        print(f"  warning: {warning}")
    print("  entry points: " + ", ".join(
        f"{k}={v}" for k, v in plugin.manifest.entry_points.items()))
    return 0


def _pl_list(args: Any, context: Any) -> int:
    plugins = _registry(context).list()
    if _as_json(args):
        print(json.dumps([p.to_dict() for p in plugins], indent=2))
        return 0
    if not plugins:
        print("no plugins installed. `nm plugin install <path|url|zip>`")
        return 0
    from ...plugins import render_plugin_table
    print(render_plugin_table(plugins))
    return 0


def _pl_listings(args: Any, context: Any) -> int:
    """Marketplace view: installed plugins + their rating summary."""
    reg = _registry(context)
    mp = _marketplace(context)
    rows = []
    for p in reg.list():
        avg = mp.average_rating(p.name)
        rows.append({
            "name": p.name,
            "version": p.version,
            "enabled": p.enabled,
            "description": p.manifest.description,
            "average_rating": avg,
            "review_count": len(mp.reviews(p.name)),
        })
    if _as_json(args):
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("no plugins installed. `nm plugin install <path|url|zip>`")
        return 0
    for r in rows:
        if r["average_rating"] is None:
            rating = "unrated"
        else:
            n = r["review_count"]
            rating = (f"★{r['average_rating']} "
                      f"({n} review{'s' if n != 1 else ''})")
        mark = "on " if r["enabled"] else "off"
        print(f"  [{mark}] {r['name']} {r['version']}  {rating}  "
              f"{r['description'][:60]}")
    return 0


def _pl_review(args: Any, context: Any, rest: list[str]) -> int:
    """Record one review for an installed plugin (owner as reviewer)."""
    from ...plugins import PluginError
    if len(rest) < 2:
        print("usage: nm plugin review <name> <stars 1-5> [text]",
              file=sys.stderr)
        return 2
    name, stars_s = rest[0], rest[1]
    text = " ".join(rest[2:])
    try:
        stars = int(stars_s)
    except ValueError:
        print(f"review failed: stars must be 1-5, got {stars_s!r}",
              file=sys.stderr)
        return 1
    try:
        _registry(context).get(name)
    except PluginError as exc:
        print(f"review failed: {exc}", file=sys.stderr)
        return 1
    try:
        _marketplace(context).add_review(name, "owner", stars, text)
    except ValueError as exc:
        print(f"review failed: {exc}", file=sys.stderr)
        return 1
    print(f"reviewed {name}: {stars}/5")
    return 0


def _pl_info(args: Any, context: Any, rest: list[str]) -> int:
    from ...plugins import PluginError
    if not rest:
        print("usage: nm plugin info <name>", file=sys.stderr)
        return 2
    try:
        plugin = _registry(context).get(rest[0])
    except PluginError as exc:
        print(f"info failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(plugin.to_dict(), indent=2))
    return 0


def _pl_enable(args: Any, context: Any, rest: list[str]) -> int:
    from ...plugins import PluginError
    if not rest:
        print("usage: nm plugin enable <name>", file=sys.stderr)
        return 2
    bridge = _bridge(context)
    if bridge is not None:
        outcome = bridge.activate(rest[0])
        if not outcome.get("ok"):
            print(f"enable failed: {outcome.get('error')}",
                  file=sys.stderr)
            return 1
        print(f"enabled {rest[0]} {outcome.get('version', '')} (live)")
        return 0
    try:
        plugin = _registry(context).enable(rest[0])
    except PluginError as exc:
        print(f"enable failed: {exc}", file=sys.stderr)
        return 1
    print(f"enabled {plugin.name} {plugin.version}")
    return 0


def _pl_disable(args: Any, context: Any, rest: list[str]) -> int:
    from ...plugins import PluginError
    if not rest:
        print("usage: nm plugin disable <name>", file=sys.stderr)
        return 2
    bridge = _bridge(context)
    if bridge is not None:
        outcome = bridge.deactivate(rest[0])
        if not outcome.get("ok"):
            print(f"disable failed: {outcome.get('error')}",
                  file=sys.stderr)
            return 1
        print(f"disabled {rest[0]} {outcome.get('version', '')}")
        return 0
    try:
        plugin = _registry(context).disable(rest[0])
    except PluginError as exc:
        print(f"disable failed: {exc}", file=sys.stderr)
        return 1
    print(f"disabled {plugin.name} {plugin.version}")
    return 0


def _pl_remove(args: Any, context: Any, rest: list[str]) -> int:
    from ...plugins import PluginError
    if not rest:
        print("usage: nm plugin remove <name>", file=sys.stderr)
        return 2
    try:
        _registry(context).remove(rest[0])
    except PluginError as exc:
        print(f"remove failed: {exc}", file=sys.stderr)
        return 1
    print(f"removed {rest[0]}")
    return 0


def _pl_run(args: Any, context: Any, rest: list[str]) -> int:
    """Run a plugin entry point with gated capabilities."""
    from ...plugins import (
        PluginError,
        load_plugin,
        unload_plugin,
        wire_capabilities,
    )
    if not rest:
        print("usage: nm plugin run <name> [entry]", file=sys.stderr)
        return 2
    name = rest[0]
    entry = rest[1] if len(rest) > 1 else "main"
    try:
        reg = _registry(context)
        plugin = reg.get(name)
        if not plugin.enabled:
            print(f"plugin {name!r} is disabled; enable it first.",
                  file=sys.stderr)
            return 1
        consent = reg.consent_status(plugin)
        if not consent["approved"]:
            print(f"plugin {name!r} needs consent approval first: "
                  f"nm plugin approve {name}", file=sys.stderr)
            return 1
        from ...plugins import call_entry, effective_limits
        loaded = load_plugin(plugin.manifest, plugin.path)
        try:
            caps = wire_capabilities(context, plugin,
                                     granted=consent["granted"])
            result = call_entry(
                loaded, entry, caps,
                timeout=effective_limits(
                    plugin.manifest)["entry_timeout_s"])
        finally:
            unload_plugin(loaded)
    except PluginError as exc:
        print(f"run failed: {exc}", file=sys.stderr)
        return 1
    if _as_json(args):
        print(json.dumps(result, indent=2, default=str))
    elif result is not None:
        print(result)
    return 0


def _pl_upgrade(args: Any, context: Any, rest: list[str]) -> int:
    from ...plugins import PluginError
    if not rest:
        print("usage: nm plugin upgrade <path|url|zip>", file=sys.stderr)
        return 2
    reg = _registry(context)
    try:
        plugin = reg.upgrade(rest[0])
    except PluginError as exc:
        print(f"upgrade failed: {exc}", file=sys.stderr)
        return 1
    print(f"upgraded {plugin.name} to {plugin.version}")
    for warning in plugin.manifest.warnings:
        print(f"  warning: {warning}")
    bridge = _bridge(context)
    if bridge is not None:
        outcome = bridge.sync()
        print(f"  sync: activated={outcome.get('activated')} "
              f"failed={outcome.get('failed')}")
    return 0


def _pl_search(args: Any, context: Any, rest: list[str]) -> int:
    if not rest:
        print("usage: nm plugin search <query>", file=sys.stderr)
        return 2
    query = " ".join(rest)
    hits = _registry(context).search(query)
    listings = _marketplace(context).search(query)
    if _as_json(args):
        print(json.dumps({
            "installed": [p.to_dict() for p in hits],
            "marketplace": listings}, indent=2, default=str))
        return 0
    if not hits and not listings:
        print(f"no plugins match {query!r}")
        return 0
    from ...plugins import render_plugin_table
    if hits:
        print(render_plugin_table(hits))
    for row in listings:
        print(f"  [marketplace] {row.get('name')} {row.get('version')} "
              f"rating={row.get('average_rating')}")
    return 0


def _pl_health(args: Any, context: Any, rest: list[str]) -> int:
    from ...plugins import PluginError, render_health
    if not rest:
        print("usage: nm plugin health <name>", file=sys.stderr)
        return 2
    try:
        report = _registry(context).health(rest[0])
    except PluginError as exc:
        print(f"health failed: {exc}", file=sys.stderr)
        return 1
    if _as_json(args):
        print(json.dumps(report, indent=2, default=str))
    else:
        print(render_health(report))
    ok = report.get("loadable") and not report.get("load_error")
    return 0 if ok else 1


def _pl_status(args: Any, context: Any) -> int:
    status = _status_dict(context)
    if _as_json(args):
        print(json.dumps(status, indent=2, default=str))
        return 0
    from ...plugins import render_status
    print(render_status(status))
    return 0


def _pl_sync(args: Any, context: Any) -> int:
    bridge = _bridge(context)
    if bridge is None:
        # Honest: a CLI process without the resident bridge cannot
        # make plugins live in the running agent; report the view.
        status = _status_dict(context)
        payload = {"live": False, "synced": False,
                   "note": status["note"],
                   "enabled": [p["name"] for p in status["plugins"]
                               if p["enabled"]]}
        if _as_json(args):
            print(json.dumps(payload, indent=2))
        else:
            print("no resident bridge in this process — nothing synced; "
                  f"enabled plugins: {payload['enabled']}")
        return 0
    outcome = bridge.sync()
    if _as_json(args):
        print(json.dumps(outcome, indent=2, default=str))
    else:
        print(f"sync: activated={outcome.get('activated')} "
              f"deactivated={outcome.get('deactivated')} "
              f"unchanged={outcome.get('unchanged')} "
              f"failed={outcome.get('failed')}")
    return 0 if outcome.get("ok") else 1


def _pl_config(args: Any, context: Any, rest: list[str]) -> int:
    from ...plugins import PluginError
    if len(rest) < 2 or rest[0] not in ("get", "set"):
        print("usage: nm plugin config get <name> [key]\n"
              "       nm plugin config set <name> <key> <json-value>",
              file=sys.stderr)
        return 2
    verb, name = rest[0], rest[1]
    reg = _registry(context)
    try:
        if verb == "get":
            value = reg.config_get(name, rest[2] if len(rest) > 2 else "")
            print(json.dumps(value, indent=2, default=str))
            return 0
        if len(rest) < 4:
            print("usage: nm plugin config set <name> <key> <json-value>",
                  file=sys.stderr)
            return 2
        raw = " ".join(rest[3:])
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw  # plain string value
        updated = reg.config_set(name, rest[2], value)
    except PluginError as exc:
        print(f"config failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(updated, indent=2, default=str))
    return 0


def _pl_approve(args: Any, context: Any, rest: list[str]) -> int:
    from ...plugins import PluginError
    if not rest:
        print("usage: nm plugin approve <name>", file=sys.stderr)
        return 2
    try:
        consent = _registry(context).approve(rest[0])
    except PluginError as exc:
        print(f"approve failed: {exc}", file=sys.stderr)
        return 1
    print(f"approved {rest[0]}: granted={consent['granted']}")
    bridge = _bridge(context)
    if bridge is not None:
        outcome = bridge.activate(rest[0])
        print(f"  live: {outcome.get('ok')} {outcome.get('error', '')}")
    return 0
