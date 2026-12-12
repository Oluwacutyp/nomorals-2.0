"""Brain tool ``plugin``: Devon's hands on the plugin system.

One action-dispatch tool over ``nomorals.plugins.bridge.PluginBridge``
(the bridge worker owns that module; this surface codes defensively
against its contract so either side can land first):

* the live bridge is read from ``context.extras["plugin_bridge"]``
  when the runtime published one;
* otherwise a bridge is constructed on demand from the registry's
  context and cached back into ``extras``;
* when the bridge module does not exist yet (or refuses to build),
  every action answers honestly — ``status`` reports
  ``available: False`` with the reason, the rest fail with that same
  reason instead of pretending a plugin operation happened.

Capability: the tool registers under ``sys.config`` (plugin state is
system configuration). Write actions (enable/disable/install/remove/
run/sync) additionally require ``exec.install`` on the context grant
when a grant is present — installing or activating a plugin is code
entering the system, a higher bar than reading its state. The chat
twin is ``/plugin`` (owner-only); see docs/PLUGINS_SKILLS.md.
"""

from __future__ import annotations

import inspect
from typing import Any

__all__ = [
    "PLUGIN_ACTIONS",
    "WRITE_ACTIONS",
    "bridge_from_context",
    "bridge_from_registry",
    "format_plugin_reply",
    "plugin_action",
    "register",
]

#: Every action the ``plugin`` tool accepts.
PLUGIN_ACTIONS = (
    "list", "status", "info", "enable", "disable", "install",
    "remove", "run", "sync", "commands", "tools", "marketplace",
    "review",
)

#: Actions that change system state / bring code in. These need the
#: higher ``exec.install`` grant on top of the tool's ``sys.config``.
WRITE_ACTIONS = frozenset(
    {"enable", "disable", "install", "remove", "run", "sync"})

_ALIASES = {
    "ls": "list", "show": "info", "get": "info", "describe": "info",
    "activate": "enable", "on": "enable",
    "deactivate": "disable", "off": "disable",
    "uninstall": "remove", "delete": "remove", "rm": "remove",
    "market": "marketplace", "search": "marketplace",
    "reviews": "review", "refresh": "sync", "reload": "sync",
}

_COMMANDS = [
    "/plugin", "/plugin status", "/plugin commands",
    "/plugin marketplace", "/plugin sync",
]


def _context_of(registry: Any) -> Any:
    return getattr(registry, "context", None)


def bridge_from_context(context: Any) -> tuple[Any, str]:
    """(bridge, error) — the published bridge, else one built on
    demand from ``context`` and cached into ``context.extras``.
    ``(None, reason)`` when no bridge can exist yet; never raises."""
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict):
        bridge = extras.get("plugin_bridge")
        if bridge is not None:
            return bridge, ""
    try:
        from ..plugins.bridge import PluginBridge
    except Exception as exc:  # noqa: BLE001 - absent organ, honest word
        return None, (f"plugin bridge unavailable: "
                      f"{type(exc).__name__}: {exc}")
    try:
        bridge = PluginBridge(context)
    except Exception as exc:  # noqa: BLE001
        return None, (f"plugin bridge would not construct: "
                      f"{type(exc).__name__}: {exc}")
    if isinstance(extras, dict):
        try:
            extras["plugin_bridge"] = bridge
        except Exception:  # noqa: BLE001 - caching is a bonus
            pass
    return bridge, ""


def bridge_from_registry(registry: Any) -> tuple[Any, str]:
    return bridge_from_context(_context_of(registry))


def _call(obj: Any, names: tuple[str, ...], *args: Any,
          **kwargs: Any) -> Any:
    """Call the first existing method in ``names``, passing only the
    kwargs its signature accepts (the bridge contract may grow or
    shrink parameters; this surface must not break either way).
    Raises AttributeError when none of the names exist."""
    for name in names:
        fn = getattr(obj, name, None)
        if not callable(fn):
            continue
        try:
            params = inspect.signature(fn).parameters
        except (TypeError, ValueError):
            return fn(*args, **kwargs)
        if any(p.kind is inspect.Parameter.VAR_KEYWORD
               for p in params.values()):
            return fn(*args, **kwargs)
        accepted = {k: v for k, v in kwargs.items() if k in params}
        # Positional overflow guard: a method taking fewer positionals
        # than we offer gets only what it declares (unless *args).
        positional = [p for p in params.values()
                      if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                                    inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        if not any(p.kind is inspect.Parameter.VAR_POSITIONAL
                   for p in params.values()):
            args = args[:len(positional)]
        return fn(*args, **accepted)
    raise AttributeError(
        f"none of {names} exist on {type(obj).__name__}")


def _registry_of(bridge: Any) -> Any:
    """The bridge's PluginRegistry (install/remove/info live there
    when the bridge itself does not expose them), or None."""
    try:
        return getattr(bridge, "registry", None)
    except Exception:  # noqa: BLE001
        return None


def _marketplace_of(bridge: Any) -> Any:
    """A Marketplace over the bridge's plugin home, or None."""
    try:
        from ..plugins.marketplace import Marketplace

        home = getattr(bridge, "plugin_home", None)
        return Marketplace(home) if home else Marketplace()
    except Exception:  # noqa: BLE001
        return None


def _as_dict(action: str, result: Any) -> dict[str, Any]:
    if isinstance(result, dict):
        data = dict(result)
        data.setdefault("ok", True)
    elif isinstance(result, (list, tuple)):
        data = {"ok": True, "items": list(result)}
    elif result is None:
        data = {"ok": True}
    elif callable(getattr(result, "to_dict", None)):
        data = {"ok": True, "plugin": result.to_dict()}
    elif isinstance(result, bool):
        data = {"ok": result}
    else:
        data = {"ok": True, "result": result}
    data.setdefault("action", action)
    return data


def _plugin_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("plugins", "items", "results", "entries"):
        rows = data.get(key)
        if isinstance(rows, (list, tuple)):
            return [r if isinstance(r, dict) else {"name": str(r)}
                    for r in rows]
    return []


def format_plugin_reply(data: dict[str, Any], *,
                        title: str = "plugins") -> str:
    """Designed system-message rendering: framed, one row per plugin,
    every command individually copyable on its own backticked line."""
    lines = [f"╭─ 🧩 {title} ─────────────────────────"]
    if not data.get("ok", True):
        lines.append(f"│ ✗ {data.get('error', 'unknown error')}")
    rows = _plugin_rows(data)
    if rows:
        for row in rows[:24]:
            name = str(row.get("name") or row.get("id")
                       or row.get("plugin") or "?")
            state = str(row.get("state") or row.get("status")
                        or ("enabled" if row.get("enabled")
                            else "disabled" if "enabled" in row else ""))
            version = str(row.get("version") or "")
            mark = "●" if state in ("enabled", "active", "live",
                                    "loaded", "on") else "○"
            bits = " · ".join(b for b in (state, version) if b)
            lines.append(f"│ {mark} {name}"
                         + (f" — {bits}" if bits else ""))
            desc = str(row.get("description") or row.get("summary")
                       or "")
            if desc:
                lines.append(f"│    {desc[:110]}")
    elif data.get("ok", True):
        shown = 0
        for key, value in data.items():
            if key in ("ok", "action", "commands", "text", "items"):
                continue
            text = str(value)
            if len(text) > 150:
                text = text[:147] + "…"
            lines.append(f"│ {key}: {text}")
            shown += 1
            if shown >= 14:
                break
        if not shown and not rows:
            lines.append("│ (nothing to show yet)")
    commands = data.get("commands") or _COMMANDS
    if isinstance(commands, (list, tuple)) and commands:
        lines.append("├─ copyable commands ─────────────")
        for command in list(commands)[:10]:
            text = str(command)
            if not text.startswith(("/", "nm ")):
                text = "/" + text.lstrip("/")
            lines.append(f"│ `{text}`")
    lines.append("╰─────────────────────────────────")
    return "\n".join(lines)


def _grant_allows(context: Any, capability: str) -> bool:
    """True when no grant is visible (the registry already gated the
    tool itself) or the visible grant covers ``capability``."""
    grant = getattr(context, "capabilities", None)
    if grant is None:
        return True
    grants = getattr(grant, "grants", None)
    if callable(grants):
        try:
            return bool(grants(capability))
        except Exception:  # noqa: BLE001
            return True
    try:
        return capability in grant or "*" in grant
    except Exception:  # noqa: BLE001
        return True


def plugin_action(registry: Any, action: str = "list", name: str = "",
                  source: str = "", query: str = "", tail: str = "",
                  args: Any = None, message: Any = None,
                  **extra: Any) -> dict[str, Any]:
    """Run one plugin action; always a dict, never raises."""
    action = _ALIASES.get(str(action or "list").strip().lower(),
                          str(action or "list").strip().lower())
    if action not in PLUGIN_ACTIONS:
        return {"ok": False, "action": action,
                "error": f"unknown plugin action {action!r}; expected "
                         + " | ".join(PLUGIN_ACTIONS),
                "commands": _COMMANDS}
    context = _context_of(registry)
    if action in WRITE_ACTIONS and not _grant_allows(
            context, "exec.install"):
        return {"ok": False, "action": action,
                "error": f"plugin {action} needs the exec.install "
                         "capability on top of sys.config — the "
                         "current grant does not carry it",
                "commands": _COMMANDS}
    bridge, error = bridge_from_registry(registry)
    if bridge is None:
        if action == "status":
            data = {"ok": True, "action": action, "available": False,
                    "error": error, "plugins": [],
                    "commands": _COMMANDS}
            data["text"] = format_plugin_reply(
                {**data, "ok": False}, title="plugin status")
            return data
        return {"ok": False, "action": action, "available": False,
                "error": error, "commands": _COMMANDS}
    name = str(name or extra.get("plugin") or extra.get("id") or "")
    source = str(source or extra.get("url") or extra.get("path") or "")
    query = str(query or extra.get("q") or "")
    tail = str(tail or extra.get("text") or "")
    try:
        if action == "list":
            result = _call(bridge, ("list_plugins", "list"))
        elif action == "status":
            result = _call(bridge, ("status",))
            result = _as_dict(action, result)
            result.setdefault("available", True)
            result["text"] = format_plugin_reply(
                result, title="plugin status")
            return result
        elif action == "info":
            if not name:
                return {"ok": False, "action": action,
                        "error": "info needs a plugin name",
                        "commands": _COMMANDS}
            try:
                result = _call(bridge, ("info", "get", "describe",
                                        "plugin_info"), name)
            except AttributeError:
                registry = _registry_of(bridge)
                if registry is not None and callable(
                        getattr(registry, "get", None)):
                    result = registry.get(name)
                else:
                    rows = _plugin_rows(_as_dict(
                        "list", _call(bridge,
                                      ("list_plugins", "list"))))
                    match = [r for r in rows
                             if str(r.get("name")
                                    or r.get("id")) == name]
                    if not match:
                        return {"ok": False, "action": action,
                                "error": f"no plugin called {name!r} "
                                         "— /plugin lists them",
                                "commands": _COMMANDS}
                    result = match[0]
        elif action == "enable":
            if not name:
                return {"ok": False, "action": action,
                        "error": "enable needs a plugin name",
                        "commands": _COMMANDS}
            result = _call(bridge, ("activate", "enable"), name)
        elif action == "disable":
            if not name:
                return {"ok": False, "action": action,
                        "error": "disable needs a plugin name",
                        "commands": _COMMANDS}
            result = _call(bridge, ("deactivate", "disable"), name)
        elif action == "install":
            target = source or name
            if not target:
                return {"ok": False, "action": action,
                        "error": "install needs a source (path, url "
                                 "or marketplace name)",
                        "commands": _COMMANDS}
            try:
                result = _call(bridge, ("install",), target,
                               name=name, source=source)
            except AttributeError:
                registry = _registry_of(bridge)
                if registry is None:
                    raise
                result = registry.install(target)
                _call(bridge, ("sync",))
        elif action == "remove":
            if not name:
                return {"ok": False, "action": action,
                        "error": "remove needs a plugin name",
                        "commands": _COMMANDS}
            try:
                result = _call(bridge,
                               ("uninstall", "remove", "delete"), name)
            except AttributeError:
                registry = _registry_of(bridge)
                if registry is None:
                    raise
                try:
                    _call(bridge, ("deactivate", "disable"), name)
                except Exception:  # noqa: BLE001 - remove proceeds
                    pass
                registry.remove(name)
                _call(bridge, ("sync",))
                result = {"ok": True, "removed": name}
        elif action == "run":
            if not name:
                return {"ok": False, "action": action,
                        "error": "run needs a plugin command name",
                        "commands": _COMMANDS}
            try:
                result = _call(bridge, ("run",), name, tail,
                               args=args, message=message)
            except AttributeError:
                arg = tail.split()[0] if tail.split() else ""
                result = _call(bridge, ("dispatch_command",),
                               name, arg, tail, message)
        elif action == "sync":
            result = _call(bridge, ("sync", "refresh", "reload"))
        elif action == "commands":
            result = _call(bridge, ("commands",))
            data = _as_dict(action, result)
            rows = data.get("items") or data.get("commands") or []
            data["commands"] = [
                "/" + str(r.get("kind") or r.get("name") or r)
                .lstrip("/")
                if isinstance(r, dict) else "/" + str(r).lstrip("/")
                for r in rows] or _COMMANDS
            data["text"] = format_plugin_reply(
                data, title="plugin commands")
            return data
        elif action == "tools":
            result = _call(bridge, ("tools",))
        elif action == "marketplace":
            try:
                result = _call(
                    bridge,
                    ("marketplace", "search_marketplace",
                     "list_marketplace", "market"),
                    query, query=query)
            except AttributeError:
                market = _marketplace_of(bridge)
                if market is None:
                    raise
                rows = (market.search(query) if query
                        else market.listings())
                result = {"ok": True, "plugins": rows,
                          "query": query}
        elif action == "review":
            try:
                result = _call(bridge, ("review", "reviews"), name,
                               name=name, query=query)
            except AttributeError:
                market = _marketplace_of(bridge)
                if market is None or not name:
                    raise
                result = {"ok": True, "name": name,
                          "reviews": market.reviews(name),
                          "average_rating":
                              market.average_rating(name)}
        else:  # pragma: no cover - PLUGIN_ACTIONS guard above
            result = None
    except AttributeError as exc:
        return {"ok": False, "action": action,
                "error": f"plugin bridge does not offer {action} "
                         f"yet ({exc})",
                "commands": _COMMANDS}
    except Exception as exc:  # noqa: BLE001 - tool never raises
        return {"ok": False, "action": action,
                "error": f"plugin {action} failed: "
                         f"{type(exc).__name__}: {exc}",
                "commands": _COMMANDS}
    data = _as_dict(action, result)
    data.setdefault("commands", _COMMANDS)
    if "text" not in data:
        data["text"] = format_plugin_reply(
            data, title=f"plugin {action}")
    return data


def register(registry: Any) -> None:
    """Register the ``plugin`` brain tool on the spine."""
    from ..core.policy import Capability

    @registry.register(
        "plugin",
        description=(
            "Devon's plugin system: list/status/info inspect "
            "installed plugins and the bridge; enable/disable "
            "activate or deactivate one; install/remove add or drop "
            "a plugin from a path, url or marketplace name; run "
            "dispatches a plugin-contributed command; sync rescans "
            "the plugin roots and re-registers contributed commands "
            "and tools; commands/tools list what plugins contribute; "
            "marketplace browses/searches installable plugins; "
            "review shows a plugin's review/consent state. Write "
            "actions additionally need exec.install."),
        capability=Capability.SYS_CONFIG,
        parameters={
            "action": "str — list | status | info | enable | "
                      "disable | install | remove | run | sync | "
                      "commands | tools | marketplace | review",
            "name": "str — plugin name (info/enable/disable/remove/"
                    "review) or plugin command kind (run)",
            "source": "str (install) — path, url or marketplace name",
            "query": "str (marketplace) — search words",
            "tail": "str (run) — arguments after the command kind",
            "args": "object (run, optional) — structured arguments",
        },
        result_protocol="dict_ok",
    )
    def _plugin(action: str = "list", name: str = "",
                source: str = "", query: str = "", tail: str = "",
                args: Any = None) -> dict[str, Any]:
        return plugin_action(registry, action, name=name,
                             source=source, query=query, tail=tail,
                             args=args)
