"""Resident plugin host: installed plugins, live in the running agent.

The registry installs packages; this bridge is what makes them *live*:

* :meth:`PluginBridge.sync` loads every enabled plugin (latest version
  per name), registers its contributed tools into ``context.tools``,
  attaches its hooks to a :class:`PluginHookBus`, and publishes its
  contributed commands for chat surfaces to dispatch. Per-plugin
  atomicity: a plugin whose code fails to load/resolve registers
  nothing (rollback), the failure is recorded in ``failures`` and in
  :meth:`status`, and every other plugin still goes live.
* Tool wrappers forward ``fn(**kwargs)`` to the plugin entry as
  ``entry(caps, **kwargs)`` (``entry(caps)``, ``entry(kwargs_dict)``
  and ``entry()`` signatures are accepted gracefully), bounded by the
  manifest ``entry_timeout_s`` limit (``0`` = unlimited, owner env
  ``NM_PLUGIN_ENTRY_TIMEOUT_S`` wins).
* Commands dispatch as ``fn(caps, arg, tail, message)`` (shorter
  signatures accepted) via :meth:`dispatch_command`.
* Name conflicts are never silent: ``NM_PLUGIN_CONFLICT`` selects
  ``refuse`` (default — the contribution is refused and recorded, the
  rest of the plugin lives), ``namespace`` (register as
  ``<plugin>_<tool>`` / ``<plugin>-<command>``), or ``plugin_wins``
  (displace the incumbent, restore it on deactivate when possible).
* Capability mapping: a tool's declared ``capability`` wins; else it
  is derived from the plugin's permissions (``network.fetch`` →
  ``net.out``, ``llm.chat`` → ``model.call``, ``artifacts.write`` →
  ``fs.write``, ``artifacts.read`` → ``fs.read``, ``storage.kv`` →
  ``db.write``); else the extension capability ``plugin.<name>`` is
  registered via ``register_capability_extension``. Grant path: the
  Devon brain calls tools with ``CapabilitySet.all()`` so every
  plugin tool is reachable there; the scheduler's minimal grant only
  covers ``Capability.ALL`` members, so extension-capability tools
  are denied on scheduled calls until granted ``plugin.*`` — declared
  or derived real capabilities work everywhere.
* Consent: ``NM_PLUGIN_CONSENT`` (see registry) — unapproved plugins
  in prompt/deny_new mode are not activated; the refusal is recorded.
* Notify: ``caps.notify`` delivers through the context notifier when
  one is wired (``context.notifier`` / ``context.notify`` /
  ``context.extras['notifier']``), else queues in status — honest,
  never dropped. The bridge also subscribes to ``plugin.notify`` on
  the context bus and the global bus so CLI-run plugins reach the
  same delivery path.
* Shipping data plugins: ``skill_packs`` artifacts from shipping
  installs are resolved to ``.md`` paths in status for the
  skills/filebook layer to consume.

Boot: ``agents/context.py`` constructs the bridge after
``register_builtins`` when ``NM_PLUGINS_LIVE`` is on (default) and
publishes it as ``context.extras['plugin_bridge']`` /
``context.plugins_bridge``. Best-effort — never sinks boot.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.logging_setup import get_logger
from .errors import PluginError
from .loader import (
    LoadedPlugin,
    PluginCapabilities,
    PluginHookBus,
    call_with_timeout,
    load_plugin,
    unload_plugin,
)
from .manifest import ContributedCommand, ContributedTool, effective_limits
from .registry import InstalledPlugin, PluginRegistry, consent_mode
from .shipping import list_plugins as _shipping_list
from .shipping import list_skill_packs

__all__ = ["PluginBridge", "conflict_policy", "derive_capability",
           "PERMISSION_CAPABILITIES"]

_log = get_logger(__name__)

CONFLICT_POLICIES = ("refuse", "namespace", "plugin_wins")

#: Plugin permission → policy capability (core.policy.Capability names).
PERMISSION_CAPABILITIES: dict[str, str] = {
    "network.fetch": "net.out",
    "llm.chat": "model.call",
    "artifacts.write": "fs.write",
    "artifacts.read": "fs.read",
    "storage.kv": "db.write",
    # notify.send has no Capability.ALL equivalent; falls through to
    # the plugin.<name> extension capability.
}

_CAPS_PARAM_NAMES = {"caps", "capabilities", "capability", "context",
                     "ctx", "plugin"}
_DICT_PARAM_NAMES = {"args", "kwargs", "params", "parameters", "input",
                     "data", "payload", "arguments"}


def conflict_policy() -> str:
    """NM_PLUGIN_CONFLICT: refuse (default) | namespace | plugin_wins."""
    mode = str(os.environ.get("NM_PLUGIN_CONFLICT", "refuse")
               or "refuse").strip().lower()
    return mode if mode in CONFLICT_POLICIES else "refuse"


def derive_capability(tool: ContributedTool,
                      plugin: InstalledPlugin) -> str:
    """Declared capability, else permission-derived, else extension."""
    if tool.capability:
        return tool.capability
    for perm in plugin.manifest.permissions:
        cap = PERMISSION_CAPABILITIES.get(perm)
        if cap:
            return cap
    return f"plugin.{plugin.name}"


@dataclass
class _Active:
    plugin: InstalledPlugin
    loaded: LoadedPlugin
    caps: PluginCapabilities
    tool_names: list[str] = field(default_factory=list)      # registered
    command_kinds: list[str] = field(default_factory=list)   # incl aliases
    displaced_tools: dict[str, Any] = field(default_factory=dict)
    displaced_commands: dict[str, dict[str, Any]] = field(default_factory=dict)
    hooks_attached: int = 0
    fingerprint: str = ""
    tool_fns: list = field(default_factory=list)
    cmd_fns: list = field(default_factory=list)


class PluginBridge:
    """Resident host binding installed plugins into a live context."""

    def __init__(self, context: Any, *, registry: PluginRegistry | None = None,
                 plugin_home: str | Path | None = None) -> None:
        self.context = context
        self._registry = registry
        self._plugin_home = Path(plugin_home) if plugin_home else None
        self.hook_bus = PluginHookBus()
        # Bounded rings: a long-lived bridge must not grow without
        # limit on failures/conflicts/notifications/notify dedup.
        ring = 512
        try:
            ring = max(16, int(os.environ.get(
                "NM_PLUGIN_BRIDGE_RING") or ring))
        except ValueError:
            pass
        self.failures: deque = deque(maxlen=ring)
        self.conflicts: deque = deque(maxlen=ring)
        self._active: dict[str, _Active] = {}
        self._commands: dict[str, dict[str, Any]] = {}
        self._tools_meta: list[dict[str, Any]] = []
        self._notifications: deque = deque(maxlen=ring)
        self._delivered = 0
        self._last_sync: dict[str, Any] | None = None
        self._synced_at: float | None = None
        self._lock = threading.RLock()
        # Serializes sync/activate/deactivate against each other;
        # dispatch/status never take it, so staging a slow plugin
        # cannot starve owner commands.
        self._sync_lock = threading.Lock()
        self._notify_seen: OrderedDict[str, None] = OrderedDict()
        self._subscribe_notify()

    # ── plumbing ────────────────────────────────────────────────────
    @property
    def registry(self) -> PluginRegistry | None:
        if self._registry is not None:
            return self._registry
        db = getattr(self.context, "db", None)
        if db is None:
            return None
        try:
            self._registry = PluginRegistry(db, self.plugin_home)
        except Exception as exc:  # noqa: BLE001 - bridge must not sink boot
            self._record_failure("", "registry", exc)
            return None
        return self._registry

    @property
    def plugin_home(self) -> Path:
        if self._plugin_home is not None:
            return self._plugin_home
        extras = getattr(self.context, "extras", None) or {}
        if extras.get("plugin_home"):
            return Path(str(extras["plugin_home"]))
        settings = getattr(self.context, "settings", None)
        root = getattr(settings, "workspace_dir", None) if settings else None
        base = Path(root) if root else Path.cwd() / "workspace"
        return base / "plugins"

    def _record_failure(self, plugin: str, stage: str, exc: Any) -> dict[str, Any]:
        entry = {"plugin": plugin, "stage": stage,
                 "error": f"{type(exc).__name__}: {exc}"
                 if isinstance(exc, BaseException) else str(exc),
                 "at": time.time()}
        with self._lock:
            self.failures.append(entry)
        _log.warning("plugin bridge: %s %s failed: %s",
                     plugin or "-", stage, entry["error"])
        return entry

    @staticmethod
    def _fingerprint(plugin: InstalledPlugin) -> str:
        """Content fingerprint: manifest + module file stats.

        Same version + same path but edited code on disk is a hot
        reload, not "unchanged" — the fingerprint is how sync sees it.
        """
        h = hashlib.sha256()
        try:
            h.update(json.dumps(plugin.manifest.to_dict(),
                                sort_keys=True, default=str).encode())
        except Exception:  # noqa: BLE001
            h.update(plugin.version.encode())
        root = Path(plugin.path)
        try:
            for py in sorted(root.rglob("*.py")):
                try:
                    st = py.stat()
                    h.update(f"{py.relative_to(root)}:{st.st_size}:"
                             f"{st.st_mtime_ns}".encode())
                except OSError:
                    continue
        except OSError:
            pass
        return h.hexdigest()

    @staticmethod
    def _learn(action: str, success: bool, detail: str = "",
               started: float | None = None,
               status: str | None = None) -> None:
        try:
            from .department import record_plugins_outcome
            record_plugins_outcome(
                action, success, detail=detail,
                latency_ms=((time.perf_counter() - started) * 1000
                            if started is not None else None),
                status=status)
        except Exception:  # noqa: BLE001 - learning fail-open
            pass

    # ── notify ──────────────────────────────────────────────────────
    def _subscribe_notify(self) -> None:
        buses: list[Any] = []
        bus = getattr(self.context, "bus", None)
        if bus is not None and hasattr(bus, "subscribe"):
            buses.append(bus)
        try:
            from ..core.events import global_bus
            if all(global_bus is not b for b in buses):
                buses.append(global_bus)
        except Exception:  # noqa: BLE001
            pass
        for b in buses:
            try:
                b.subscribe("plugin.notify", self._on_notify_event,
                            sync=True)
            except Exception:  # noqa: BLE001 - notify is best-effort
                _log.debug("plugin.notify subscribe failed", exc_info=True)

    def _on_notify_event(self, event: Any) -> None:
        data = getattr(event, "data", None) or {}
        event_id = str(getattr(event, "event_id", "") or "")
        if event_id:
            with self._lock:
                if event_id in self._notify_seen:
                    return
                self._notify_seen[event_id] = None
                while len(self._notify_seen) > 4096:
                    self._notify_seen.popitem(last=False)
        self.deliver_notify(str(data.get("plugin", "")),
                            str(data.get("text", "")),
                            title=str(data.get("title", "")))

    def _notifier(self) -> Callable[..., Any] | None:
        extras = getattr(self.context, "extras", None) or {}
        for cand in (getattr(self.context, "notifier", None),
                     getattr(self.context, "notify", None),
                     extras.get("notifier")):
            if callable(cand):
                return cand
        return None

    def deliver_notify(self, plugin: str, text: str, *,
                       title: str = "") -> dict[str, Any]:
        """Deliver a plugin notification, or queue it honestly."""
        record = {"plugin": plugin, "title": title, "text": text,
                  "at": time.time(), "delivered": False}
        notifier = self._notifier()
        if notifier is not None:
            body = f"[{plugin}] {title}: {text}" if title else \
                f"[{plugin}] {text}"
            try:
                try:
                    notifier(body, title=title or f"plugin {plugin}")
                except TypeError:
                    notifier(body)
                record["delivered"] = True
                with self._lock:
                    self._delivered += 1
                return record
            except Exception as exc:  # noqa: BLE001 - queue, never drop
                record["error"] = f"{type(exc).__name__}: {exc}"
        with self._lock:
            self._notifications.append(record)
        return record

    # ── sync / activation ───────────────────────────────────────────
    def _ensure_synced(self) -> None:
        """First read on an on-demand bridge syncs once (boot already
        syncs; surfaces constructing a bridge lazily still get live
        plugins). NM_PLUGINS_LIVE=off keeps it dormant."""
        if self._last_sync is not None:
            return
        if str(os.environ.get("NM_PLUGINS_LIVE", "on") or "on") \
                .strip().lower() in ("off", "0", "false", "no"):
            return
        try:
            self.sync()
        except Exception as exc:  # noqa: BLE001 - reads stay honest
            self._record_failure("", "sync", exc)

    def sync(self) -> dict[str, Any]:
        """Reconcile live state with the registry (enabled, latest/name).

        Staging (import + resolve) runs in parallel lanes outside
        the state lock — one slow or broken plugin never wedges the
        others or starves owner dispatch; registration then happens
        serially in sorted name order so conflict resolution is
        deterministic. A failed hot reload leaves the previous
        generation live (rollback).
        """
        with self._sync_lock:
            return self._sync_locked()

    def _sync_locked(self) -> dict[str, Any]:
        started = time.perf_counter()
        result: dict[str, Any] = {
            "ok": True, "activated": [], "deactivated": [],
            "unchanged": [], "failed": [], "at": time.time(),
        }
        reg = self.registry
        if reg is None:
            result["ok"] = False
            result["error"] = "no database on context; plugins not live"
            with self._lock:
                self._last_sync = result
            return result
        desired: dict[str, InstalledPlugin] = {}
        from .manifest import version_key
        for plugin in reg.list(enabled_only=True):
            cur = desired.get(plugin.name)
            if cur is None or version_key(plugin.version) > \
                    version_key(cur.version):
                desired[plugin.name] = plugin
        fingerprints = {name: self._fingerprint(plugin)
                        for name, plugin in desired.items()}
        to_stage: list[InstalledPlugin] = []
        with self._lock:
            for name in sorted(set(self._active) - set(desired)):
                self._deactivate(name)
                result["deactivated"].append(name)
            for name in sorted(desired):
                plugin = desired[name]
                active = self._active.get(name)
                if active is not None and \
                        active.plugin.version == plugin.version and \
                        active.plugin.path == plugin.path and \
                        active.fingerprint == fingerprints[name]:
                    result["unchanged"].append(name)
                else:
                    to_stage.append(plugin)
        # Parallel staging lanes (per-plugin key = name).
        staged: dict[str, dict[str, Any]] = {}
        if to_stage:
            workers = min(16, max(2, len(to_stage)))
            try:
                workers = max(1, int(os.environ.get(
                    "NM_PLUGIN_LOAD_WORKERS") or workers))
            except ValueError:
                pass
            if workers == 1 or len(to_stage) == 1:
                for plugin in to_stage:
                    staged[plugin.name] = self._stage(plugin)
            else:
                from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
                with ThreadPoolExecutor(
                        max_workers=workers,
                        thread_name_prefix="nm-plugin-load", work_kind="unknown") as pool:
                    outcomes = list(pool.map(self._stage, to_stage))
                staged = {pl.name: out
                          for pl, out in zip(to_stage, outcomes)}
        for name in sorted(staged):
            outcome = self._register_staged(
                desired[name], staged[name],
                fingerprint=fingerprints[name])
            if outcome["ok"]:
                result["activated"].append(name)
            else:
                result["failed"].append(
                    {"plugin": name, "error": outcome["error"]})
        result["ok"] = not result["failed"]
        with self._lock:
            self._synced_at = result["at"]
            self._last_sync = result
        self._learn("sync", result["ok"],
                    f"activated={result['activated']} "
                    f"failed={[f['plugin'] for f in result['failed']]}",
                    started,
                    status=None if result["ok"] else "errored")
        return result

    def activate(self, name: str) -> dict[str, Any]:
        """Enable (registry) + activate one plugin live."""
        with self._sync_lock:
            reg = self.registry
            if reg is None:
                return {"ok": False, "name": name,
                        "error": "no database on context"}
            try:
                plugin = reg.enable(name)
            except Exception as exc:  # noqa: BLE001 - reported
                self._record_failure(name, "enable", exc)
                return {"ok": False, "name": name,
                        "error": f"{type(exc).__name__}: {exc}",
                        "consent": self._consent_of(name)}
            fingerprint = self._fingerprint(plugin)
            with self._lock:
                active = self._active.get(name)
                unchanged = active is not None and \
                    active.plugin.version == plugin.version and \
                    active.fingerprint == fingerprint
            if unchanged:
                return {"ok": True, "name": name, "active": True,
                        "version": plugin.version, "unchanged": True}
            outcome = self._register_staged(
                plugin, self._stage(plugin), fingerprint=fingerprint)
            return {"name": name, "version": plugin.version, **outcome}

    def deactivate(self, name: str) -> dict[str, Any]:
        """Deactivate live + disable in the registry."""
        with self._sync_lock:
            with self._lock:
                was_active = name in self._active
                if was_active:
                    self._deactivate(name)
            reg = self.registry
            if reg is None:
                return {"ok": was_active, "name": name,
                        "error": "no database on context"}
            try:
                plugin = reg.disable(name)
            except Exception as exc:  # noqa: BLE001
                self._record_failure(name, "disable", exc)
                return {"ok": False, "name": name,
                        "was_active": was_active,
                        "error": f"{type(exc).__name__}: {exc}"}
            return {"ok": True, "name": name, "active": False,
                    "was_active": was_active, "version": plugin.version}

    def _consent_of(self, name: str) -> dict[str, Any] | None:
        reg = self.registry
        if reg is None:
            return None
        try:
            return reg.consent_status(reg.get(name))
        except Exception:  # noqa: BLE001
            return None

    def _stage(self, plugin: InstalledPlugin) -> dict[str, Any]:
        """Load + resolve one plugin as a staged generation.

        Runs outside the state lock, in parallel with other
        plugins. Nothing is registered and the live generation is
        untouched; failure is this plugin's alone.
        """
        reg = self.registry
        assert reg is not None
        started = time.perf_counter()
        consent = reg.consent_status(plugin)
        if not consent["approved"]:
            err = PluginError(
                f"consent not approved (NM_PLUGIN_CONSENT="
                f"{consent['mode']}); run `nm plugin approve {plugin.name}`")
            self._record_failure(plugin.name, "consent", err)
            self._learn("activate", False, str(err), started,
                        status="denied")
            return {"ok": False, "error": str(err), "consent": consent}
        try:
            loaded = load_plugin(plugin.manifest, plugin.path,
                                 activate=False)
        except Exception as exc:  # noqa: BLE001 - isolated
            self._record_failure(plugin.name, "load", exc)
            self._learn("activate", False,
                        f"{type(exc).__name__}: {exc}", started,
                        status="errored")
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
        try:
            tool_fns = [(tool, loaded.resolve(tool.entry))
                        for tool in plugin.manifest.tools if tool.entry]
            cmd_fns = [(cmd, loaded.resolve(cmd.entry)
                        if cmd.entry else None)
                       for cmd in plugin.manifest.commands]
            for hook in plugin.manifest.hooks:
                loaded.resolve(hook.entry)
        except Exception as exc:  # noqa: BLE001 - rollback staged
            self._record_failure(plugin.name, "resolve", exc)
            self._learn("activate", False,
                        f"{type(exc).__name__}: {exc}", started,
                        status="errored")
            try:
                unload_plugin(loaded)
            except Exception:  # noqa: BLE001
                pass
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": True, "loaded": loaded, "consent": consent,
                "tool_fns": tool_fns, "cmd_fns": cmd_fns,
                "started": started}

    def _register_staged(self, plugin: InstalledPlugin,
                         staged: dict[str, Any], *,
                         fingerprint: str = "") -> dict[str, Any]:
        """Swap a staged generation in, atomically.

        On registration failure the previous generation is
        re-registered (rollback) — a broken hot reload never takes
        a working plugin down with it.
        """
        if not staged.get("ok"):
            with self._lock:
                still = plugin.name in self._active
            return {"ok": False, "active": still,
                    "error": staged.get("error", "stage failed"),
                    **({"consent": staged["consent"]}
                       if "consent" in staged else {})}
        loaded = staged["loaded"]
        started = staged.get("started") or time.perf_counter()
        with self._lock:
            try:
                from .wiring import wire_capabilities
                caps = wire_capabilities(
                    self.context, plugin,
                    notifier=lambda text, title="": self.deliver_notify(
                        plugin.name, text, title=title),
                    granted=staged["consent"]["granted"])
            except Exception as exc:  # noqa: BLE001
                self._record_failure(plugin.name, "wire", exc)
                unload_plugin(loaded)
                self._learn("activate", False,
                            f"{type(exc).__name__}: {exc}", started,
                            status="errored")
                return {"ok": False,
                        "active": plugin.name in self._active,
                        "error": f"{type(exc).__name__}: {exc}"}
            previous = self._active.get(plugin.name)
            if previous is not None:
                self._deactivate(plugin.name, unload=False)
            active = _Active(
                plugin=plugin, loaded=loaded, caps=caps,
                fingerprint=fingerprint or self._fingerprint(plugin),
                tool_fns=staged["tool_fns"], cmd_fns=staged["cmd_fns"])
            self._active[plugin.name] = active
            try:
                for tool, fn in staged["tool_fns"]:
                    self._register_tool(active, tool, fn)
                for cmd, fn in staged["cmd_fns"]:
                    self._register_command(active, cmd, fn)
                active.hooks_attached = self.hook_bus.attach(
                    loaded, caps)
                loaded.activate()
            except Exception as exc:  # noqa: BLE001 - rollback
                self._record_failure(plugin.name, "register", exc)
                self._deactivate(plugin.name)
                restored = False
                if previous is not None:
                    restored = self._restore_previous(previous)
                self._learn("activate", False,
                            f"{type(exc).__name__}: {exc}", started,
                            status="errored")
                return {"ok": False, "active": restored,
                        "rolled_back": restored,
                        "error": f"{type(exc).__name__}: {exc}"}
            if previous is not None:
                try:
                    unload_plugin(previous.loaded)
                except Exception:  # noqa: BLE001
                    pass
        _log.info("plugin %s %s live: %d tools, %d commands, %d hooks",
                  plugin.name, plugin.version, len(active.tool_names),
                  len(active.command_kinds), active.hooks_attached)
        self._learn("activate", True,
                    f"{plugin.name} {plugin.version}", started)
        return {"ok": True, "active": True,
                "tools": list(active.tool_names),
                "commands": list(active.command_kinds),
                "hooks": active.hooks_attached}

    def _restore_previous(self, previous: _Active) -> bool:
        """Re-register the previous generation after a failed swap.
        Caller holds the state lock."""
        previous.tool_names = []
        previous.command_kinds = []
        previous.displaced_tools = {}
        previous.displaced_commands = {}
        self._active[previous.plugin.name] = previous
        try:
            for tool, fn in previous.tool_fns:
                self._register_tool(previous, tool, fn)
            for cmd, fn in previous.cmd_fns:
                self._register_command(previous, cmd, fn)
            previous.hooks_attached = self.hook_bus.attach(
                previous.loaded, previous.caps)
            previous.loaded.activate()
            return True
        except Exception as exc:  # noqa: BLE001 - honest failure
            self._record_failure(previous.plugin.name, "rollback", exc)
            self._deactivate(previous.plugin.name)
            return False

    def _activate(self, plugin: InstalledPlugin) -> dict[str, Any]:
        """Stage + swap one plugin in (back-compat entry)."""
        return self._register_staged(plugin, self._stage(plugin))

    def _deactivate(self, name: str, *, unload: bool = True) -> None:
        active = self._active.pop(name, None)
        if active is None:
            return
        tools = getattr(self.context, "tools", None)
        for tool_name in active.tool_names:
            if tools is not None and hasattr(tools, "unregister"):
                try:
                    tools.unregister(tool_name)
                except Exception:  # noqa: BLE001
                    _log.debug("unregister %s failed", tool_name,
                               exc_info=True)
            displaced = active.displaced_tools.get(tool_name)
            if displaced is not None and tools is not None:
                self._restore_tool(tools, displaced)
        self._tools_meta = [m for m in self._tools_meta
                            if m.get("plugin") != name]
        for kind in active.command_kinds:
            record = self._commands.get(kind)
            if record is not None and record.get("plugin") == name:
                del self._commands[kind]
            displaced = active.displaced_commands.get(kind)
            if displaced is not None and kind not in self._commands:
                self._commands[kind] = displaced
            elif kind not in self._commands:
                try:
                    from ..social.chat.control import unregister_dynamic_command
                    unregister_dynamic_command(kind)
                except Exception:  # noqa: BLE001
                    _log.debug("dynamic catalog unregister failed",
                               exc_info=True)
        try:
            self.hook_bus.detach(name)
        except Exception:  # noqa: BLE001
            _log.debug("hook detach %s failed", name, exc_info=True)
        if unload:
            try:
                unload_plugin(active.loaded)
            except Exception:  # noqa: BLE001
                _log.debug("unload %s failed", name, exc_info=True)

    @staticmethod
    def _restore_tool(tools: Any, spec: Any) -> None:
        try:
            tools.register(
                spec.name, spec.fn,
                description=getattr(spec, "description", ""),
                capability=getattr(spec, "capability", ""),
                parameters=getattr(spec, "parameters", None),
                confirm=getattr(spec, "confirm", False),
                kind=getattr(spec, "kind", "io"))
        except Exception:  # noqa: BLE001 - recorded by caller status
            _log.warning("could not restore displaced tool %s",
                         getattr(spec, "name", "?"), exc_info=True)

    # ── tool registration ───────────────────────────────────────────
    def _register_tool(self, active: _Active, tool: ContributedTool,
                       fn: Callable[..., Any]) -> None:
        plugin = active.plugin
        capability = derive_capability(tool, plugin)
        tools = getattr(self.context, "tools", None)
        meta: dict[str, Any] = {
            "name": tool.name, "registered_name": None,
            "plugin": plugin.name, "version": plugin.version,
            "description": tool.description, "capability": capability,
            "declared_capability": tool.capability, "kind": tool.kind,
            "confirm": tool.confirm, "callable": True,
            "schema": dict(tool.schema),
        }
        if tools is None or not hasattr(tools, "register"):
            meta["error"] = "no tool registry on context"
            self._tools_meta.append(meta)
            self._record_failure(plugin.name, "register_tool",
                                 PluginError(meta["error"]))
            return
        registered = tool.name
        existing = tools.get(registered) if hasattr(tools, "get") else None
        if existing is not None:
            policy = conflict_policy()
            conflict = {"plugin": plugin.name, "kind": "tool",
                        "name": tool.name, "policy": policy,
                        "at": time.time()}
            if policy == "namespace":
                registered = f"{plugin.name}_{tool.name}"
                conflict["registered_name"] = registered
                if hasattr(tools, "get") and tools.get(registered):
                    conflict["resolution"] = "refused (namespaced name taken)"
                    self.conflicts.append(conflict)
                    meta["error"] = conflict["resolution"]
                    self._tools_meta.append(meta)
                    return
                conflict["resolution"] = "namespaced"
            elif policy == "plugin_wins":
                conflict["resolution"] = "displaced incumbent"
                active.displaced_tools[registered] = existing
                tools.unregister(registered)
            else:  # refuse
                conflict["resolution"] = "refused (incumbent stands)"
                self.conflicts.append(conflict)
                meta["error"] = conflict["resolution"]
                self._tools_meta.append(meta)
                self._record_failure(
                    plugin.name, "conflict",
                    PluginError(f"tool {tool.name!r} already registered; "
                                f"refused (NM_PLUGIN_CONFLICT=refuse)"))
                return
            self.conflicts.append(conflict)
        # Extension capabilities become first-class for the registry
        # self-test instead of silent unknown strings.
        try:
            from ..core.policy import Capability
            if capability not in Capability.ALL and \
                    hasattr(tools, "register_capability_extension"):
                tools.register_capability_extension(capability)
        except Exception:  # noqa: BLE001
            _log.debug("capability extension register failed",
                       exc_info=True)
        wrapper = self._tool_wrapper(active, tool, fn)
        tools.register(
            registered, wrapper,
            description=tool.description or f"{plugin.name} tool {tool.name}",
            capability=capability,
            parameters=dict(tool.schema) or
            {"type": "object", "properties": {}},
            confirm=tool.confirm, kind=tool.kind,
            title=tool.title or tool.name)
        active.tool_names.append(registered)
        meta["registered_name"] = registered
        self._tools_meta.append(meta)

    def _tool_wrapper(self, active: _Active, tool: ContributedTool,
                      fn: Callable[..., Any]) -> Callable[..., Any]:
        caps = active.caps
        plugin_name = active.plugin.name
        timeout = effective_limits(active.plugin.manifest)["entry_timeout_s"]

        def _call(**kwargs: Any) -> Any:
            return call_with_timeout(
                lambda: _invoke_tool_entry(fn, caps, kwargs),
                timeout, f"plugin {plugin_name!r} tool {tool.name!r}")

        _call.__name__ = tool.name
        _call.__doc__ = tool.description or f"Plugin tool {tool.name}"
        return _call

    # ── command registration / dispatch ─────────────────────────────
    def _register_command(self, active: _Active, cmd: ContributedCommand,
                          fn: Callable[..., Any] | None) -> None:
        plugin = active.plugin
        for kind in [cmd.name, *cmd.aliases]:
            registered = kind
            existing = self._commands.get(registered)
            if existing is not None and \
                    existing.get("plugin") != plugin.name:
                policy = conflict_policy()
                conflict = {"plugin": plugin.name, "kind": "command",
                            "name": kind, "policy": policy,
                            "incumbent": existing.get("plugin"),
                            "at": time.time()}
                if policy == "namespace":
                    registered = f"{plugin.name}-{kind}"
                    conflict["registered_name"] = registered
                    if registered in self._commands:
                        conflict["resolution"] = \
                            "refused (namespaced name taken)"
                        self.conflicts.append(conflict)
                        continue
                    conflict["resolution"] = "namespaced"
                elif policy == "plugin_wins":
                    conflict["resolution"] = "displaced incumbent"
                    active.displaced_commands[registered] = existing
                else:
                    conflict["resolution"] = "refused (incumbent stands)"
                    self.conflicts.append(conflict)
                    self._record_failure(
                        plugin.name, "conflict",
                        PluginError(
                            f"command {kind!r} already provided by "
                            f"{existing.get('plugin')!r}; refused "
                            f"(NM_PLUGIN_CONFLICT=refuse)"))
                    continue
                self.conflicts.append(conflict)
            self._commands[registered] = {
                "name": cmd.name, "kind": registered,
                "plugin": plugin.name, "version": plugin.version,
                "title": cmd.title or cmd.name,
                "description": cmd.description, "public": cmd.public,
                "min_args": cmd.min_args, "max_args": cmd.max_args,
                "usage": cmd.usage, "aliases": list(cmd.aliases),
                "entry": cmd.entry, "callable": fn is not None,
                "_fn": fn, "_caps": active.caps,
                "_timeout": effective_limits(
                    plugin.manifest)["entry_timeout_s"],
            }
            active.command_kinds.append(registered)
            # Catalog presence: /help, /list, parse_control see the kind.
            try:
                from ..social.chat.control import register_dynamic_command
                register_dynamic_command(
                    registered, cmd.min_args, cmd.max_args,
                    public=cmd.public,
                    details={"what": cmd.description or cmd.title or
                             f"{plugin.name} plugin command",
                             "usage": cmd.usage or f"/{registered}",
                             "example": f"/{registered}",
                             "related": "/plugin commands"},
                    oneliner=cmd.description or cmd.title or "")
            except Exception:  # noqa: BLE001 - dispatch still works
                _log.debug("dynamic catalog register failed",
                           exc_info=True)

    def commands(self) -> dict[str, dict[str, Any]]:
        """Live command kinds → public metadata (no callables leaked)."""
        self._ensure_synced()
        with self._lock:
            return {kind: {k: v for k, v in rec.items()
                           if not k.startswith("_")}
                    for kind, rec in sorted(self._commands.items())}

    def dispatch_command(self, kind: str, arg: str = "", tail: str = "",
                         message: Any = None) -> str | None:
        """Dispatch a plugin command; ``None`` = not a plugin command.

        The record is snapshotted under the lock and executed
        *outside* it: one slow plugin command never blocks other
        commands, sync, or status (no serial queue behind a plugin).
        """
        self._ensure_synced()
        with self._lock:
            record = self._commands.get(kind) or \
                self._commands.get(str(kind or "").lower())
            record = dict(record) if record is not None else None
        if record is None:
            return None
        fn = record["_fn"]
        if fn is None:
            return (f"plugin command /{record['name']} "
                    f"({record['plugin']}) is declared but has no "
                    f"entry — uncallable")
        tokens = f"{arg or ''} {tail or ''}".split()
        if len(tokens) < record["min_args"] or (
                record["max_args"] is not None
                and len(tokens) > record["max_args"]):
            usage = record["usage"] or f"/{record['name']}"
            return f"usage: {usage}"
        caps = record["_caps"]
        started = time.perf_counter()
        try:
            result = call_with_timeout(
                lambda: _invoke_command_entry(
                    fn, caps, arg or "", tail or "", message),
                record["_timeout"],
                f"plugin {record['plugin']!r} command {kind!r}")
        except Exception as exc:  # noqa: BLE001 - user-facing string
            self._record_failure(record["plugin"], "command", exc)
            self._learn("dispatch_command", False,
                        f"{record['plugin']}/{kind}: "
                        f"{type(exc).__name__}: {exc}", started,
                        status="errored")
            return (f"plugin command /{record['name']} failed: "
                    f"{type(exc).__name__}: {exc}")
        self._learn("dispatch_command", True,
                    f"{record['plugin']}/{kind}", started)
        if result is None:
            return ""
        if isinstance(result, str):
            return result
        try:
            return json.dumps(result, default=str)
        except (TypeError, ValueError):
            return str(result)

    # ── hooks ───────────────────────────────────────────────────────
    def emit(self, hook: str, *args: Any, **kwargs: Any) -> Any:
        """Emit a hook to every live plugin implementing it
        (parallel within priority tiers; see PluginHookBus.emit)."""
        started = time.perf_counter()
        results = self.hook_bus.emit(hook, *args, **kwargs)
        errors = results.errors
        self._learn("emit_hook", not errors,
                    f"{hook}: {len(results.results)} ok, "
                    f"{len(errors)} failed", started,
                    status=None if not errors else "errored")
        return results

    # ── introspection ───────────────────────────────────────────────
    def tools(self) -> list[dict[str, Any]]:
        """Live (and refused/uncallable) contributed tool records."""
        self._ensure_synced()
        with self._lock:
            out = [dict(m) for m in self._tools_meta]
            known = {(m["plugin"], m["name"]) for m in out}
            for name, active in self._active.items():
                for tool in active.plugin.manifest.tools:
                    if not tool.entry and (name, tool.name) not in known:
                        out.append({
                            "name": tool.name, "registered_name": None,
                            "plugin": name,
                            "version": active.plugin.version,
                            "description": tool.description,
                            "capability": derive_capability(
                                tool, active.plugin),
                            "declared_capability": tool.capability,
                            "kind": tool.kind, "confirm": tool.confirm,
                            "callable": False,
                            "error": "no entry declared (uncallable)",
                            "schema": dict(tool.schema)})
            return out

    def list_plugins(self) -> list[dict[str, Any]]:
        """Installed plugins (latest per name) with live state."""
        reg = self.registry
        if reg is None:
            return []
        from .manifest import version_key
        latest: dict[str, InstalledPlugin] = {}
        versions: dict[str, list[str]] = {}
        for plugin in reg.list():
            versions.setdefault(plugin.name, []).append(plugin.version)
            cur = latest.get(plugin.name)
            if cur is None or version_key(plugin.version) > \
                    version_key(cur.version):
                latest[plugin.name] = plugin
        with self._lock:
            active_versions = {name: a.plugin.version
                               for name, a in self._active.items()}
        out: list[dict[str, Any]] = []
        for name in sorted(latest):
            plugin = latest[name]
            out.append({
                "name": name, "version": plugin.version,
                "versions": sorted(versions[name],
                                   key=version_key),
                "enabled": plugin.enabled,
                "active": active_versions.get(name) == plugin.version,
                "display_name": plugin.manifest.display_name,
                "description": plugin.manifest.description,
                "permissions": list(plugin.manifest.permissions),
                "conflicts": [{"name": c.name, "spec": c.spec}
                              for c in plugin.manifest.conflicts],
                "consent": reg.consent_status(plugin),
                "contributes": plugin.manifest.contribution_summary(),
                "contribution_detail":
                    plugin.manifest.contribution_detail(),
                "warnings": list(plugin.manifest.warnings),
                "path": plugin.path,
            })
        return out

    def info(self, name: str) -> dict[str, Any]:
        """One plugin's full record (installed + live + consent)."""
        self._ensure_synced()
        if True:
            for row in self.list_plugins():
                if row["name"] == name:
                    return {"ok": True, **row}
            return {"ok": False, "name": name,
                    "error": f"no plugin called {name!r}"}

    def marketplace(self, query: str = "") -> dict[str, Any]:
        """Marketplace listings (shipping installs + ratings), searched."""
        from .marketplace import Marketplace
        market = Marketplace(plugins_dir=self.plugin_home)
        rows = market.search(query) if query else market.listings()
        return {"ok": True, "query": query, "plugins": rows,
                "installed_search": [
                    p.to_dict() for p in
                    (self.registry.search(query)
                     if query and self.registry else [])]}

    def status(self) -> dict[str, Any]:
        """Full live status for surfaces/CLI (JSON-safe)."""
        self._ensure_synced()
        try:
            shipping = _shipping_list(self.plugin_home)
        except Exception:  # noqa: BLE001
            shipping = []
        try:
            skill_packs = list_skill_packs(self.plugin_home)
        except Exception:  # noqa: BLE001
            skill_packs = []
        with self._lock:
            snapshot = {
                "synced_at": self._synced_at,
                "last_sync": self._last_sync,
                "active": sorted(self._active),
                "failures": list(self.failures),
                "conflicts": list(self.conflicts),
                "notifications": {
                    "queued": list(self._notifications),
                    "delivered": self._delivered,
                    "notifier_wired": self._notifier() is not None,
                },
            }
        return {
            "live": True,
            **snapshot,
            "conflict_policy": conflict_policy(),
            "consent_mode": consent_mode(),
            "plugin_home": str(self.plugin_home),
            "plugins": self.list_plugins(),
            "commands": self.commands(),
            "tools": self.tools(),
            "hooks": self.hook_bus.hooks(),
            "shipping": shipping,
            "skill_packs": skill_packs,
        }

# ── entry invocation shapes ─────────────────────────────────────────

def _positional_params(fn: Callable[..., Any]) -> tuple[list[str], bool]:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return [], True
    names: list[str] = []
    var = False
    for p in sig.parameters.values():
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD):
            names.append(p.name)
        elif p.kind == p.VAR_POSITIONAL:
            var = True
        elif p.kind in (p.KEYWORD_ONLY, p.VAR_KEYWORD):
            # Keyword parameters mean the entry wants tool kwargs.
            var = True
    return names, var


def _invoke_tool_entry(fn: Callable[..., Any], caps: PluginCapabilities,
                       kwargs: dict[str, Any]) -> Any:
    """entry(caps, **kwargs) | entry(caps, kwargs) | entry(caps) |
    entry(kwargs) | entry() — by signature, not by trial."""
    names, var = _positional_params(fn)
    if var or len(names) >= 2:
        if len(names) >= 2 and names[1] in _DICT_PARAM_NAMES and not var:
            return fn(caps, dict(kwargs))
        return fn(caps, **kwargs)
    if len(names) == 1:
        if names[0] in _DICT_PARAM_NAMES:
            return fn(dict(kwargs))
        if names[0] in _CAPS_PARAM_NAMES:
            return fn(caps)
        # Unknown single param: caps is the documented shape.
        return fn(caps)
    return fn()


def _invoke_command_entry(fn: Callable[..., Any], caps: PluginCapabilities,
                          arg: str, tail: str, message: Any) -> Any:
    """fn(caps, arg, tail, message) with graceful shorter shapes."""
    names, var = _positional_params(fn)
    if var or len(names) >= 4:
        return fn(caps, arg, tail, message)
    if len(names) == 3:
        return fn(caps, arg, tail)
    if len(names) == 2:
        return fn(caps, tail if tail else arg)
    if len(names) == 1:
        return fn(caps)
    return fn()
