"""Sandboxed plugin loading.

Plugins run in-process but isolated: each load imports into its own
generation namespace ``nomorals.plugins._loaded.<name>.g<n>`` (never
injected into ``sys.modules`` under their bare name), so staging a new
version, probing health, or running a lifecycle hook can never purge
or half-replace the generation that is live — the canonical
``nomorals.plugins._loaded.<name>`` alias is swapped only when a load
is explicitly activated, and a failed load leaves the previous
generation fully intact (hot-reload rollback). The *only* Devon
surface a plugin receives is the :class:`PluginCapabilities` object
handed to its entry point. Every capability method checks the granted
permission set first — ungranted access raises
:exc:`PermissionDenied` — and reports the call to the audit sink when
one is wired, so every capability use is explicit and auditable.

Beyond one-shot entry points, plugins can declare **hooks**
(``manifest["hooks"]``): named extension points the host emits and every
attached plugin can implement, in priority order, with per-plugin error
isolation (pluggy's semantics, minus the decorator framework). See
:class:`PluginHookBus`.

This is cooperative sandboxing (CPython has no true sandbox): it stops
accidental overreach and makes every capability use explicit and
auditable. It does not defend against actively malicious code — don't
install plugins you don't trust. Long-running or untrusted entry points
should be invoked through :func:`call_entry` with a timeout so a hung
plugin can't hang the host.
"""

from __future__ import annotations

import importlib.util
import inspect
import itertools
import os
import queue
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

from ..core.logging_setup import get_logger
from .errors import LoadError, PermissionDenied, PluginTimeout
from .manifest import PluginManifest, effective_limits

__all__ = [
    "PluginCapabilities",
    "PluginConfig",
    "LoadedPlugin",
    "PluginHookBus",
    "HookCall",
    "HookResults",
    "load_plugin",
    "unload_plugin",
    "call_entry",
    "call_with_timeout",
]

_log = get_logger(__name__)

#: ``audit(action, permission, detail)`` — wired by ``wiring.py`` to the
#: event bus; ``None`` disables auditing.
AuditSink = Callable[[str, str, str], None]


class PluginConfig:
    """Schema-validated settings for one plugin.

    Reads merge ``manifest.default_config`` with stored overrides;
    writes validate against ``manifest.config_schema`` and persist into
    the plugin's kv store under a reserved key (so they survive
    upgrades — kv is namespaced per plugin *name*, not version).

    Without a kv store wired (``storage.kv`` not granted), reads still
    work from defaults but writes raise :exc:`PermissionDenied`.
    """

    _KV_KEY = "__plugin_config__"

    def __init__(self, manifest: PluginManifest, kv: Any | None = None
                 ) -> None:
        self._manifest = manifest
        self._kv = kv

    def _overrides(self) -> dict[str, Any]:
        if self._kv is None:
            return {}
        try:
            stored = self._kv.get(self._KV_KEY, {})
        except Exception:  # noqa: BLE001 - kv backends vary; read defensively
            return {}
        return stored if isinstance(stored, dict) else {}

    def all(self) -> dict[str, Any]:
        """Defaults merged with stored overrides (overrides win)."""
        from .manifest import apply_schema_defaults
        merged = dict(self._manifest.default_config)
        merged.update(self._overrides())
        return apply_schema_defaults(merged, self._manifest.config_schema)

    def get(self, key: str, default: Any = None) -> Any:
        return self.all().get(key, default)

    def set(self, key: str, value: Any) -> None:
        """Validate ``value`` and persist it as an override."""
        self.update({key: value})

    def update(self, mapping: dict[str, Any]) -> None:
        """Validate a batch of overrides and persist them."""
        if self._kv is None:
            raise PermissionDenied(
                "plugin config: no store wired (grant 'storage.kv' to "
                "persist settings)")
        if not isinstance(mapping, dict):
            raise PermissionDenied(
                f"plugin config: update needs a dict, got "
                f"{type(mapping).__name__}")
        from .manifest import validate_against_schema
        schema = self._manifest.config_schema
        merged = self.all()
        merged.update(mapping)
        if schema:
            props = schema.get("properties", {})
            # Validate per-key when the schema describes the key —
            # sharper errors than whole-object validation.
            for key, value in mapping.items():
                sub = props.get(key)
                if isinstance(sub, dict):
                    validate_against_schema(value, sub, f"config.{key}")
            validate_against_schema(merged, schema, "config")
        overrides = self._overrides()
        overrides.update(mapping)
        self._kv.set(self._KV_KEY, overrides)

    def reset(self) -> None:
        """Drop all stored overrides, back to manifest defaults."""
        if self._kv is None:
            raise PermissionDenied(
                "plugin config: no store wired (grant 'storage.kv' to "
                "persist settings)")
        self._kv.delete(self._KV_KEY)


class PluginCapabilities:
    """The gated Devon surface handed to a plugin entry point.

    ``granted`` is the permission set from the manifest/install record.
    Each accessor checks its permission before returning anything.

    ``audit`` is an optional ``(action, permission, detail)`` sink —
    every capability method reports through it. ``limits`` carries the
    manifest's per-run budgets (``fetch_calls``, ``chat_calls`` …);
    exceeding one raises :exc:`PermissionDenied` with the budget named.
    """

    def __init__(self, *, granted: frozenset[str],
                 plugin_name: str = "",
                 manifest: PluginManifest | None = None,
                 artifacts: Any = None, kv: Any = None,
                 fetcher: Any = None, chatter: Any = None,
                 notifier: Any = None,
                 audit: AuditSink | None = None,
                 limits: dict[str, float] | None = None) -> None:
        self._granted = granted
        self._plugin_name = plugin_name
        self._manifest = manifest
        self._artifacts = artifacts
        self._kv = kv
        self._fetcher = fetcher
        self._chatter = chatter
        self._notifier = notifier
        self._audit = audit
        # Owner env overrides (NM_PLUGIN_* , 0 = unlimited) win over
        # declared limits — see manifest.effective_limits.
        self._limits = effective_limits(manifest, limits)
        self._usage: dict[str, int] = {
            "fetch_calls": 0, "chat_calls": 0, "fetch_bytes": 0}
        # Parallel tool/hook calls share one caps object; budgets are
        # check-and-increment under this lock or parallel calls race
        # straight through the cap.
        self._budget_lock = threading.Lock()

    def _check(self, perm: str) -> None:
        if perm not in self._granted:
            raise PermissionDenied(
                f"plugin lacks permission {perm!r}; granted: "
                f"{sorted(self._granted)}")

    def _record(self, action: str, permission: str, detail: str = "") -> None:
        if self._audit is not None:
            try:
                self._audit(action, permission, detail)
            except Exception:  # noqa: BLE001 - audit is fail-open
                _log.debug("capability audit failed", exc_info=True)

    def _budget(self, kind: str) -> None:
        with self._budget_lock:
            limit = self._limits.get(kind, 0)
            used = self._usage.get(kind, 0)
            if limit and used >= limit:
                raise PermissionDenied(
                    f"plugin {self._plugin_name!r} exceeded its {kind} "
                    f"budget ({int(limit)} per run)")
            self._usage[kind] = used + 1

    @property
    def granted(self) -> frozenset[str]:
        return self._granted

    @property
    def plugin_name(self) -> str:
        return self._plugin_name

    @property
    def usage(self) -> dict[str, int]:
        """Per-run capability counters (fetch_calls, chat_calls, fetch_bytes)."""
        with self._budget_lock:
            return dict(self._usage)

    @property
    def limits(self) -> dict[str, float]:
        """Effective per-run budgets (0 = unlimited)."""
        return dict(self._limits)

    def artifacts(self) -> Any:
        """Artifact store (put/get). Needs ``artifacts.read`` to read,
        ``artifacts.write`` to write — checked per call."""
        return _GuardedArtifacts(self)

    def kv(self) -> Any:
        """Private key-value store for this plugin. Needs ``storage.kv``."""
        self._check("storage.kv")
        self._record("kv", "storage.kv")
        if self._kv is None:
            raise PermissionDenied("storage.kv: no store wired")
        return self._kv

    def fetch(self, url: str, *, timeout: int = 30) -> bytes:
        """Fetch a URL. Needs ``network.fetch``.

        Enforces ``fetch_calls`` and cumulative ``fetch_bytes`` budgets
        (either ``0`` = unlimited). The wired fetcher additionally caps
        each single response at the same byte limit.
        """
        self._check("network.fetch")
        if self._fetcher is None:
            raise PermissionDenied("network.fetch: no fetcher wired")
        self._budget("fetch_calls")
        self._record("fetch", "network.fetch", str(url)[:200])
        data = self._fetcher(url, timeout=timeout)
        size = len(data) if isinstance(data, (bytes, bytearray)) else 0
        limit = self._limits.get("fetch_bytes", 0)
        with self._budget_lock:
            if limit and self._usage.get("fetch_bytes", 0) + size > limit:
                raise PermissionDenied(
                    f"plugin {self._plugin_name!r} exceeded its "
                    f"fetch_bytes budget ({int(limit)} per run)")
            self._usage["fetch_bytes"] = \
                self._usage.get("fetch_bytes", 0) + size
        return data

    def chat(self, messages: list[dict[str, str]]) -> str:
        """Chat completion via the model broker. Needs ``llm.chat``."""
        self._check("llm.chat")
        if self._chatter is None:
            raise PermissionDenied("llm.chat: no model wired")
        self._budget("chat_calls")
        self._record("chat", "llm.chat",
                     f"{len(messages) if isinstance(messages, list) else '?'} msgs")
        return self._chatter(messages)

    def notify(self, text: str, *, title: str = "") -> None:
        """Send a message back to the owner. Needs ``notify.send``.

        The default backend publishes a ``plugin.notify`` event on the
        host bus — owner surfaces (chat adapters) deliver it.
        """
        self._check("notify.send")
        self._record("notify", "notify.send", str(text)[:200])
        if self._notifier is None:
            raise PermissionDenied("notify.send: no notifier wired")
        self._notifier(str(text), title=str(title))

    def config(self) -> PluginConfig:
        """This plugin's settings (schema-validated, persisted in kv).

        Reads always work (manifest defaults); writes need
        ``storage.kv`` granted so overrides can persist.
        """
        self._record("config", "", "")
        manifest = self._manifest or PluginManifest(
            name=self._plugin_name or "unknown", version="0.0.0")
        kv = self._kv if "storage.kv" in self._granted else None
        return PluginConfig(manifest, kv)


class _GuardedArtifacts:
    def __init__(self, caps: PluginCapabilities) -> None:
        self._caps = caps

    def _store(self, need: str) -> Any:
        self._caps._check(need)
        store = self._caps._artifacts
        if store is None:
            raise PermissionDenied(f"{need}: no artifact store wired")
        return store

    def put(self, data: bytes, **kwargs: Any) -> Any:
        store = self._store("artifacts.write")
        self._caps._record("artifacts.put", "artifacts.write")
        return store.put(data, **kwargs)

    def put_text(self, text: str, **kwargs: Any) -> Any:
        store = self._store("artifacts.write")
        self._caps._record("artifacts.put_text", "artifacts.write")
        return store.put_text(text, **kwargs)

    def get(self, artifact_id: str) -> Any:
        self._caps._check("artifacts.read")
        self._caps._record("artifacts.get", "artifacts.read", artifact_id)
        store = self._caps._artifacts
        if store is None:
            raise PermissionDenied("artifacts.read: no store wired")
        return store.get(artifact_id)


@dataclass
class HookCall:
    """One plugin's answer to a hook emission."""
    plugin: str
    hook: str
    ok: bool
    result: Any = None
    error: str = ""


@dataclass
class HookResults:
    """Everything that happened during one :meth:`PluginHookBus.emit`."""
    calls: list[HookCall] = field(default_factory=list)

    @property
    def results(self) -> list[tuple[str, Any]]:
        """``(plugin_name, result)`` for every successful impl, in order."""
        return [(c.plugin, c.result) for c in self.calls if c.ok]

    @property
    def errors(self) -> list[tuple[str, str]]:
        """``(plugin_name, error)`` for every failed impl, in order."""
        return [(c.plugin, c.error) for c in self.calls if not c.ok]

    def first(self) -> Any:
        """First non-None result (pluggy ``firstresult`` semantics)."""
        for _, result in self.results:
            if result is not None:
                return result
        return None


@dataclass
class _HookImpl:
    plugin: str
    hook: str
    priority: int
    fn: Callable[..., Any]
    caps: PluginCapabilities


class PluginHookBus:
    """Emit named hooks to every attached plugin that implements them.

    A plugin declares hooks in its manifest::

        "hooks": {
          "on_message": "my_plugin:on_message",
          "on_boot": {"entry": "my_plugin:on_boot", "priority": 10}
        }

    :meth:`attach` resolves each declared entry point and validates the
    implementation **at attach time** (must be callable and accept the
    capabilities object as its first argument) — a bad impl raises
    :exc:`LoadError` immediately, not when the hook fires.

    :meth:`emit` calls impls in priority order (highest first, then plugin
    name for determinism), each as ``fn(caps, *args, **kwargs)``. One
    plugin's exception is captured in the returned :class:`HookResults`
    and never stops the others. :meth:`emit_first` returns the first
    non-None result, for resolution-style hooks.
    """

    def __init__(self) -> None:
        self._impls: dict[str, list[_HookImpl]] = {}
        self._lock = threading.Lock()

    def attach(self, loaded: LoadedPlugin,
               caps: PluginCapabilities) -> int:
        """Register every hook impl declared by a loaded plugin.

        Atomic: every impl is resolved and validated before any is
        registered, so a bad hook never leaves a half-attached
        plugin. Re-attaching a plugin replaces its previous impls
        (hot reload) instead of duplicating them. Returns the
        number of hooks attached.
        """
        staged: list[_HookImpl] = []
        for hook in loaded.manifest.hooks:
            fn = loaded.resolve(hook.entry)
            self._validate_impl(loaded.name, hook.name, fn)
            staged.append(_HookImpl(
                plugin=loaded.name, hook=hook.name,
                priority=hook.priority, fn=fn, caps=caps))
        with self._lock:
            for hook_name in list(self._impls):
                kept = [i for i in self._impls[hook_name]
                        if i.plugin != loaded.name]
                if kept:
                    self._impls[hook_name] = kept
                else:
                    self._impls.pop(hook_name, None)
            for impl in staged:
                bucket = self._impls.setdefault(impl.hook, [])
                bucket.append(impl)
                bucket.sort(key=lambda i: (-i.priority, i.plugin))
        _log.info("attached %d hooks for plugin %s",
                  len(staged), loaded.name)
        return len(staged)

    def detach(self, plugin_name: str) -> int:
        """Remove every hook impl belonging to a plugin."""
        removed = 0
        with self._lock:
            for hook, bucket in list(self._impls.items()):
                kept = [i for i in bucket if i.plugin != plugin_name]
                removed += len(bucket) - len(kept)
                if kept:
                    self._impls[hook] = kept
                else:
                    self._impls.pop(hook, None)
        return removed

    def hooks(self) -> dict[str, list[str]]:
        """Map of hook name → plugin names implementing it, in call order."""
        with self._lock:
            return {hook: [i.plugin for i in bucket]
                    for hook, bucket in sorted(self._impls.items())}

    def _snapshot(self, hook: str) -> list[_HookImpl]:
        with self._lock:
            return list(self._impls.get(hook, []))

    def _call_one(self, impl: _HookImpl, hook: str,
                  args: tuple, kwargs: dict) -> HookCall:
        try:
            timeout = impl.caps.limits.get("entry_timeout_s", 0)
            result = call_with_timeout(
                impl.fn, timeout,
                f"plugin {impl.plugin!r} hook {hook!r}",
                impl.caps, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - isolate, record
            _log.warning("plugin %s hook %s failed: %s",
                         impl.plugin, hook, exc)
            return HookCall(plugin=impl.plugin, hook=hook, ok=False,
                            error=f"{type(exc).__name__}: {exc}")
        return HookCall(plugin=impl.plugin, hook=hook, ok=True,
                        result=result)

    @staticmethod
    def _hook_workers() -> int:
        """Parallel hook width; NM_PLUGIN_HOOK_WORKERS owner override
        (1 = serial, 0/unset = auto)."""
        raw = (os.environ.get("NM_PLUGIN_HOOK_WORKERS") or "").strip()
        if raw:
            try:
                return max(1, int(raw))
            except ValueError:
                pass
        return min(16, (os.cpu_count() or 4) * 2)

    def emit(self, hook: str, *args: Any, **kwargs: Any) -> HookResults:
        """Call every impl of ``hook``; isolate per-plugin failures.

        Priority tiers run in order (a higher-priority tier finishes
        before the next starts — priority semantics preserved), but
        impls *within* a tier run in parallel, so one slow plugin
        never head-of-line blocks its peers. Results are returned
        in priority/plugin order regardless of completion order.
        """
        impls = self._snapshot(hook)
        results = HookResults()
        if not impls:
            return results
        tiers: dict[int, list[_HookImpl]] = {}
        for impl in impls:
            tiers.setdefault(impl.priority, []).append(impl)
        workers = self._hook_workers()
        for priority in sorted(tiers, reverse=True):
            tier = tiers[priority]
            if workers <= 1 or len(tier) == 1:
                results.calls.extend(
                    self._call_one(i, hook, args, kwargs) for i in tier)
                continue
            from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
            with ThreadPoolExecutor(
                    max_workers=min(workers, len(tier)),
                    thread_name_prefix="nm-plugin-hook", work_kind="unknown") as pool:
                # map preserves input order in the results.
                results.calls.extend(pool.map(
                    lambda i: self._call_one(i, hook, args, kwargs),
                    tier))
        return results

    def emit_first(self, hook: str, *args: Any, **kwargs: Any) -> Any:
        """First non-None result wins (priority order); impls after
        the winner are not called at all. Failures are skipped
        (still logged)."""
        for impl in self._snapshot(hook):
            call = self._call_one(impl, hook, args, kwargs)
            if call.ok and call.result is not None:
                return call.result
        return None

    @staticmethod
    def _validate_impl(plugin_name: str, hook: str,
                       fn: Callable[..., Any]) -> None:
        if not callable(fn):
            raise LoadError(
                f"plugin {plugin_name!r}: hook {hook!r} target is not "
                f"callable")
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError) as exc:
            raise LoadError(
                f"plugin {plugin_name!r}: hook {hook!r} has no "
                f"inspectable signature: {exc}") from exc
        params = list(sig.parameters.values())
        positional = [p for p in params
                      if p.kind in (p.POSITIONAL_ONLY,
                                    p.POSITIONAL_OR_KEYWORD)]
        accepts_var = any(p.kind == p.VAR_POSITIONAL for p in params)
        if not accepts_var and len(positional) < 1:
            raise LoadError(
                f"plugin {plugin_name!r}: hook {hook!r} must accept the "
                f"capabilities object as its first argument")


class LoadedPlugin:
    """A plugin whose modules are imported and entry points resolved.

    ``namespace`` is this load's private generation namespace;
    ``activate()`` publishes it under the canonical alias (the
    hot-reload swap), ``unload_plugin`` removes exactly this
    generation and nothing else.
    """

    def __init__(self, manifest: PluginManifest, path: Path,
                 modules: dict[str, ModuleType],
                 namespace: str = "") -> None:
        self.manifest = manifest
        self.path = path
        self._modules = modules
        self.namespace = namespace or \
            f"nomorals.plugins._loaded.{manifest.name}"
        self._activated = False

    def activate(self) -> None:
        """Publish this generation as the canonical live alias."""
        _activate_generation(self)
        self._activated = True

    @property
    def name(self) -> str:
        return self.manifest.name

    def resolve(self, target: str) -> Callable[..., Any]:
        """Resolve a ``"module:attr"`` target to a callable, without
        calling it. Raises :exc:`LoadError` when anything is off."""
        module_name, _, attr = target.partition(":")
        full = f"{self.namespace}.{module_name}"
        module = self._modules.get(full)
        if module is None:
            raise LoadError(
                f"plugin {self.name!r}: module {module_name!r} not loaded")
        fn: Any = module
        for part in attr.split("."):
            fn = getattr(fn, part, None)
            if fn is None:
                break
        if not callable(fn):
            raise LoadError(
                f"plugin {self.name!r}: {target} is not callable")
        return fn

    def entry(self, key: str, caps: PluginCapabilities) -> Any:
        """Resolve an entry point and call it with capabilities.

        Entry point targets look like ``"module:attr"``. The attribute
        must be callable; it is invoked as ``fn(caps)``.
        """
        try:
            target = self.manifest.entry_points[key]
        except KeyError:
            raise LoadError(
                f"plugin {self.name!r} has no entry point {key!r}") from None
        return self.resolve(target)(caps)

    def lifecycle(self, hook: str, caps: PluginCapabilities) -> Any:
        """Run a lifecycle entry (``on_install`` …) when declared.

        Returns ``None`` without calling anything when the manifest
        doesn't declare that lifecycle hook.
        """
        target = self.manifest.lifecycle.get(hook)
        if not target:
            return None
        return self.resolve(target)(caps)


def call_with_timeout(fn: Callable[..., Any], timeout: float | None,
                      label: str = "plugin call", *args: Any,
                      **kwargs: Any) -> Any:
    """Call ``fn(*args, **kwargs)`` with a wall-clock timeout.

    ``timeout`` of ``None``/``0`` = unlimited (direct call). Otherwise
    the call runs on a daemon worker thread; on expiry the *caller*
    gets :exc:`PluginTimeout` immediately while the worker is
    abandoned (CPython cannot kill threads). Plugin exceptions
    propagate unchanged. This is the enforcement behind the manifest
    ``entry_timeout_s`` limit for tools, commands, and entries alike.
    """
    if timeout is None or timeout <= 0:
        return fn(*args, **kwargs)
    if timeout != timeout or timeout in (float("inf"), float("-inf")):
        return fn(*args, **kwargs)  # non-finite = unlimited, honestly
    box: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)

    def _run() -> None:
        try:
            box.put((True, fn(*args, **kwargs)))
        except BaseException as exc:  # noqa: BLE001 - ferried to caller
            # BaseException too: a plugin raising SystemExit must not
            # leave an empty box that masks it as queue.Empty.
            box.put((False, exc))

    worker = threading.Thread(
        target=_run, name=f"plugin-{label}"[:64], daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise PluginTimeout(
            f"{label} exceeded {timeout:g}s "
            f"(worker abandoned, not killed)")
    ok, payload = box.get_nowait()
    if ok:
        return payload
    raise payload


def call_entry(loaded: LoadedPlugin, key: str, caps: PluginCapabilities,
               *, timeout: float | None = None) -> Any:
    """Call an entry point with a wall-clock timeout (0/None = unlimited)."""
    return call_with_timeout(
        loaded.entry, timeout, f"plugin {loaded.name!r} entry {key!r}",
        key, caps)


# -- generation namespaces -------------------------------------------------
#
# Every load gets ``nomorals.plugins._loaded.<name>.g<n>``. The
# canonical ``..._loaded.<name>`` alias points at the activated
# generation's modules. Staging/probing/lifecycle loads never touch
# the alias, so the live generation survives a failed hot reload,
# a health probe, and an enable/disable lifecycle run — the three
# paths that used to purge the live plugin out of sys.modules.

_GENERATION_COUNTER = itertools.count(1)
_LOAD_LOCK = threading.Lock()
#: canonical alias module name -> generation namespace owning it
_ALIAS_OWNER: dict[str, str] = {}
#: plugin name -> live generation namespaces (for parent cleanup)
_GENERATIONS: dict[str, set[str]] = {}


def _canonical(name: str) -> str:
    return f"nomorals.plugins._loaded.{name}"


def _ensure_parents(namespace: str, root: Path) -> None:
    """Synthetic package parents so relative imports resolve."""
    parts = namespace.split(".")
    # nomorals / nomorals.plugins are real; build from _loaded down.
    for i in range(3, len(parts) + 1):
        name = ".".join(parts[:i])
        if name not in sys.modules:
            pkg = ModuleType(name)
            pkg.__path__ = [str(root)]  # type: ignore[attr-defined]
            pkg.__package__ = name
            sys.modules[name] = pkg


def _activate_generation(loaded: LoadedPlugin) -> None:
    """Swap the canonical alias to ``loaded``'s generation."""
    canonical = _canonical(loaded.manifest.name)
    with _LOAD_LOCK:
        # Drop alias entries from the previous generation.
        prefix = canonical + "."
        for name in [n for n in sys.modules
                     if n.startswith(prefix)
                     and ".g" not in n[len(canonical):].split(".")[1:2]
                     and _ALIAS_OWNER.get(n) not in (None,
                                                     loaded.namespace)]:
            sys.modules.pop(name, None)
            _ALIAS_OWNER.pop(name, None)
        for full, module in loaded._modules.items():
            suffix = full[len(loaded.namespace):]  # ".mod" or ""
            alias = canonical + suffix
            sys.modules[alias] = module
            _ALIAS_OWNER[alias] = loaded.namespace
        _ensure_parents(canonical, loaded.path)


def _is_test_file(rel: Path) -> bool:
    parts = rel.parts
    if any(part in ("tests", "test", "__pycache__")
           or part.startswith(".") for part in parts[:-1]):
        return True
    name = parts[-1]
    return (name.startswith("test_") or name.endswith("_test.py")
            or name == "conftest.py")


def _import_tree(root: Path, namespace: str) -> dict[str, ModuleType]:
    """Import every ``*.py`` under ``root`` into ``namespace``.

    Test files are not imported (the marketplace gate runs them in a
    subprocess; executing them at load would run test code in the
    host). Duplicate module names, non-identifier file names, and
    symlinks escaping the plugin root are named LoadErrors — one
    bad plugin fails its own load, never the host's.
    """
    root_resolved = root.resolve()
    allow_external = (os.environ.get(
        "NM_PLUGIN_ALLOW_EXTERNAL_SYMLINKS") or "").strip().lower() \
        in ("1", "true", "yes", "on")
    files = sorted(
        (p for p in root.rglob("*.py")
         if not _is_test_file(p.relative_to(root))),
        key=lambda p: (len(p.relative_to(root).parts),
                       str(p.relative_to(root))))
    modules: dict[str, ModuleType] = {}
    try:
        _ensure_parents(namespace, root)
        for py in files:
            rel = py.relative_to(root)
            if not allow_external and py.is_symlink():
                if not py.resolve().is_relative_to(root_resolved):
                    raise LoadError(
                        f"plugin module {rel} is a symlink escaping "
                        f"the plugin root (owner override: "
                        f"NM_PLUGIN_ALLOW_EXTERNAL_SYMLINKS=1)")
            parts = list(rel.with_suffix("").parts)
            is_package = parts[-1] == "__init__"
            if is_package:
                parts = parts[:-1]
            if not all(part.isidentifier() for part in parts):
                raise LoadError(
                    f"plugin module path {rel} is not a valid Python "
                    f"module name (rename to identifiers)")
            mod_name = namespace + ("." + ".".join(parts) if parts else "")
            if mod_name in modules:
                raise LoadError(
                    f"duplicate plugin module {'.'.join(parts)!r} "
                    f"(both a module and a package?)")
            spec = importlib.util.spec_from_file_location(
                mod_name, py,
                submodule_search_locations=[str(py.parent)]
                if is_package else None)
            if spec is None or spec.loader is None:
                raise LoadError(f"cannot create spec for {py}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            modules[mod_name] = module
            try:
                spec.loader.exec_module(module)
            except BaseException as exc:
                raise LoadError(
                    f"plugin module {mod_name} failed: "
                    f"{type(exc).__name__}: {exc}") from exc
    except BaseException:
        # Roll back exactly this generation — never a neighbour's.
        for name in modules:
            if sys.modules.get(name) is modules[name]:
                sys.modules.pop(name, None)
        raise
    return modules


def load_plugin(manifest: PluginManifest, path: str | Path, *,
                activate: bool = True) -> LoadedPlugin:
    """Import a plugin directory as a fresh generation.

    ``activate=True`` (default) publishes the canonical alias once
    the whole tree imported cleanly; a failed import leaves any
    previously activated generation untouched. ``activate=False``
    stages/probes without disturbing the live generation (health,
    lifecycle, bridge staging). Parallel loads — same plugin or
    different — are safe: generations never share module objects.
    """
    root = Path(path)
    if not root.is_dir():
        raise LoadError(f"plugin path not a directory: {root}")
    generation = next(_GENERATION_COUNTER)
    namespace = f"{_canonical(manifest.name)}.g{generation}"
    with _LOAD_LOCK:
        _GENERATIONS.setdefault(manifest.name, set()).add(namespace)
    try:
        modules = _import_tree(root, namespace)
    except BaseException:
        with _LOAD_LOCK:
            _GENERATIONS.get(manifest.name, set()).discard(namespace)
            _cleanup_parents(manifest.name)
        raise
    if not modules:
        with _LOAD_LOCK:
            _GENERATIONS.get(manifest.name, set()).discard(namespace)
            _cleanup_parents(manifest.name)
        raise LoadError(
            f"plugin {manifest.name!r} contains no Python modules")
    loaded = LoadedPlugin(manifest, root, modules, namespace)
    if activate:
        loaded.activate()
    _log.info("loaded plugin %s (%d modules, %s)",
              manifest.name, len(modules), namespace)
    return loaded


def _cleanup_parents(name: str) -> None:
    """Drop synthetic parents when no generation of ``name`` lives.
    Caller holds _LOAD_LOCK."""
    if _GENERATIONS.get(name):
        return
    _GENERATIONS.pop(name, None)
    canonical = _canonical(name)
    for mod_name in [n for n in sys.modules
                     if n == canonical
                     or n.startswith(canonical + ".")]:
        # Only synthetic/alias entries remain at this point.
        sys.modules.pop(mod_name, None)
        _ALIAS_OWNER.pop(mod_name, None)
    if not _GENERATIONS:
        sys.modules.pop("nomorals.plugins._loaded", None)


def unload_plugin(loaded: LoadedPlugin) -> None:
    """Remove exactly ``loaded``'s generation from ``sys.modules``.

    The canonical alias is removed only if this generation owns it;
    other generations (the live one, a staged one) are untouched.
    Idempotent.
    """
    with _LOAD_LOCK:
        for name, module in list(loaded._modules.items()):
            if sys.modules.get(name) is module:
                sys.modules.pop(name, None)
        canonical = _canonical(loaded.manifest.name)
        for alias in [a for a, owner in _ALIAS_OWNER.items()
                      if owner == loaded.namespace]:
            sys.modules.pop(alias, None)
            _ALIAS_OWNER.pop(alias, None)
        # The generation package itself.
        sys.modules.pop(loaded.namespace, None)
        # Drop the synthetic canonical parent too when no other
        # generation owns the alias (other generations keep their
        # own g<n> namespaces and are unaffected).
        if not any(owner != loaded.namespace
                   for alias, owner in _ALIAS_OWNER.items()
                   if alias.startswith(canonical + ".")):
            sys.modules.pop(canonical, None)
        _GENERATIONS.get(loaded.manifest.name, set()).discard(
            loaded.namespace)
        _cleanup_parents(loaded.manifest.name)
    loaded._modules.clear()
    loaded._activated = False
    _log.info("unloaded plugin %s (%s)", loaded.manifest.name,
              loaded.namespace)


def _purge_namespace(namespace: str) -> None:
    """Back-compat helper: purge a namespace prefix outright."""
    prefix = namespace + "."
    for name in [n for n in sys.modules
                 if n == namespace or n.startswith(prefix)]:
        sys.modules.pop(name, None)
