"""Persisted registry of installed plugin packages.

Follows the ``nomorals/skills/registry.py`` pattern: a ``Database`` plus
``CREATE TABLE IF NOT EXISTS`` DDL executed eagerly at construction.

Multiple versions of one plugin coexist (``PRIMARY KEY (name,
version)``); ``enable``/``disable`` flips the per-version switch.
Installing copies the plugin directory into the registry's plugin home
so the source can go away afterwards.

Install/upgrade enforce the manifest contract before anything lands:

* ``requires_devon`` — the running engine must satisfy the spec, else
  :exc:`IncompatibleEngine`.
* ``dependencies`` — every ``name[spec]`` must be installed at a
  satisfying version, else :exc:`DependencyError` naming exactly what is
  missing.
* ``requirements`` (pip packages) can't be installed by the registry —
  they're surfaced as a ``plugin.requirements_noted`` event so the host
  can decide.

Lifecycle (WordPress discipline): ``on_install``/``on_upgrade`` run
fail-fast — a failing install hook rolls the install back.
``on_enable``/``on_disable``/``on_uninstall`` run fail-open: a broken
hook is captured, emitted as ``plugin.lifecycle_failed``, and never
traps the plugin in its current state. Deactivation keeps data;
``remove()`` only purges the plugin's kv rows when the manifest sets
``purge_data_on_remove: true``.
"""

from __future__ import annotations

import json
import os
import shutil
import time
import stat
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.events import Event, global_bus
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from .errors import (
    AlreadyInstalled,
    DependencyError,
    IncompatibleEngine,
    LoadError,
    ManifestError,
    NotInstalled,
    PluginError,
)
from .errors import PermissionDenied
from .manifest import (
    MANIFEST_FILENAME,
    PluginManifest,
    env_limit,
    load_manifest_file,
    satisfies_version,
)
from .manifest import version_key as _version_key

__all__ = ["PluginRegistry", "PLUGIN_PACKAGES_DDL", "InstalledPlugin",
           "consent_mode", "max_download_bytes", "max_plugin_bytes"]

PLUGIN_PACKAGES_DDL = """
CREATE TABLE IF NOT EXISTS plugin_packages (
    name        TEXT NOT NULL,
    version     TEXT NOT NULL,
    manifest    TEXT NOT NULL,
    path        TEXT NOT NULL,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    PRIMARY KEY (name, version)
);
CREATE INDEX IF NOT EXISTS idx_plugin_packages_name
    ON plugin_packages(name);
"""

_log = get_logger(__name__)

# Plugins are small by nature — refuse anything bigger rather than
# filling the disk with a corrupt/huge download or zip bomb. Defaults
# only: NM_PLUGIN_MAX_BYTES / NM_PLUGIN_MAX_DOWNLOAD_BYTES override,
# 0 = unlimited.
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
MAX_PLUGIN_BYTES = 100 * 1024 * 1024

PLUGIN_CONSENT_DDL = """
CREATE TABLE IF NOT EXISTS plugin_consent (
    name        TEXT NOT NULL,
    version     TEXT NOT NULL,
    permissions TEXT NOT NULL,
    mode        TEXT NOT NULL,
    approved    INTEGER NOT NULL DEFAULT 0,
    approved_at REAL,
    updated_at  REAL NOT NULL,
    PRIMARY KEY (name, version)
);
"""

CONSENT_MODES = ("manifest", "prompt", "deny_new")


# Registration only (slice 33): max_plugin_bytes()/max_download_bytes()
# already read these knobs at call time via env_limit(); 0 = no size
# bound. Protective: the 100 MiB defaults bound what one plugin (or
# one download) can hold on disk. NM_PLUGIN_MAX_BYTES is also read in
# plugins/shipping.py with the same 100 MiB default — same knob.
register_cap("NM_PLUGIN_MAX_BYTES", 104857600, area="plugins",
             what="largest unpacked plugin accepted, bytes (0 = unlimited)",
             protective=True)
register_cap("NM_PLUGIN_MAX_DOWNLOAD_BYTES", 104857600, area="plugins",
             what="largest plugin download accepted, bytes (0 = unlimited)",
             protective=True)


def max_plugin_bytes() -> int:
    """Unpacked plugin size cap (NM_PLUGIN_MAX_BYTES, 0 = unlimited)."""
    return int(env_limit("NM_PLUGIN_MAX_BYTES", MAX_PLUGIN_BYTES))


def max_download_bytes() -> int:
    """Plugin download cap (NM_PLUGIN_MAX_DOWNLOAD_BYTES, 0 = unlimited)."""
    return int(env_limit("NM_PLUGIN_MAX_DOWNLOAD_BYTES",
                         MAX_DOWNLOAD_BYTES))


def consent_mode() -> str:
    """NM_PLUGIN_CONSENT: manifest (default) | prompt | deny_new.

    ``manifest`` — the owner installing a plugin *is* the consent; the
    manifest permissions are recorded as granted. ``prompt`` — install
    records a pending consent request; enable/activation refuses until
    ``approve`` records approval for (at least) those permissions.
    ``deny_new`` — same refusal, but no pending request is recorded
    for never-approved plugins (deny-by-default posture).
    """
    mode = str(os.environ.get("NM_PLUGIN_CONSENT", "manifest")
               or "manifest").strip().lower()
    return mode if mode in CONSENT_MODES else "manifest"


def _emit(topic: str, data: dict[str, Any]) -> None:
    """Publish a telemetry event. Best-effort: a broken bus or subscriber
    must never break plugin management (fail-open telemetry, fail-closed
    function)."""
    try:
        global_bus.publish(Event(topic=topic, data=data, source=__name__))
    except Exception:  # noqa: BLE001 - telemetry is fail-open
        _log.debug("event %s failed", topic, exc_info=True)


class _DbShim:
    """Minimal agent-context stand-in for capability wiring.

    Lifecycle hooks need real backends (kv, artifacts, …); all
    :func:`wiring.wire_capabilities` needs from a context is ``.db``
    (plus optional ``.settings`` / ``.router``).
    """

    def __init__(self, db: Any) -> None:
        self.db = db


@dataclass
class InstalledPlugin:
    name: str
    version: str
    manifest: PluginManifest
    path: str
    enabled: bool
    created_at: float
    updated_at: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "display_name": self.manifest.display_name,
            "description": self.manifest.description,
            "author": self.manifest.author,
            "license": self.manifest.license,
            "homepage": self.manifest.homepage,
            "tags": list(self.manifest.tags),
            "requires_devon": self.manifest.requires_devon,
            "dependencies": [
                {"name": d.name, "spec": d.spec}
                for d in self.manifest.dependencies
            ],
            "entry_points": dict(self.manifest.entry_points),
            "lifecycle": dict(self.manifest.lifecycle),
            "contributes": self.manifest.contribution_summary(),
            "contribution_detail": self.manifest.contribution_detail(),
            "warnings": list(self.manifest.warnings),
            "permissions": list(self.manifest.permissions),
            "limits": dict(self.manifest.limits),
            "path": self.path,
            "enabled": self.enabled,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class PluginRegistry:
    """Install, list, enable/disable, remove, upgrade plugin packages."""

    def __init__(self, db: Any, plugin_home: str | Path) -> None:
        self.db = db
        self.home = Path(plugin_home)
        self.home.mkdir(parents=True, exist_ok=True)
        db.executescript(PLUGIN_PACKAGES_DDL)
        db.executescript(PLUGIN_CONSENT_DDL)
        #: Outcome of the marketplace test gate on the last install /
        #: upgrade attempt (``run_plugin_tests`` result dict), or None
        #: when no gate has run yet on this registry instance.
        self.last_test_result: dict[str, Any] | None = None

    # ── consent ─────────────────────────────────────────────────────
    def _record_consent(self, plugin: InstalledPlugin, *,
                        approved: bool) -> None:
        now = time.time()
        self.db.execute(
            "INSERT INTO plugin_consent "
            "(name, version, permissions, mode, approved, approved_at, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(name, version) DO UPDATE SET "
            "permissions=excluded.permissions, mode=excluded.mode, "
            "approved=excluded.approved, "
            "approved_at=excluded.approved_at, "
            "updated_at=excluded.updated_at",
            (plugin.name, plugin.version,
             json.dumps(sorted(plugin.manifest.permissions)),
             consent_mode(), int(approved),
             now if approved else None, now))

    def consent_status(self, plugin: InstalledPlugin) -> dict[str, Any]:
        """Consent/grant state for one installed plugin.

        ``granted`` is what capabilities actually receive: the recorded
        approved permission set (an approval covers a later version
        whose permissions are a subset of the approved set), else —
        in ``manifest`` mode — the manifest set itself (owner install
        = consent), else empty until approved.
        """
        mode = consent_mode()
        wanted = set(plugin.manifest.permissions)
        rows = self.db.execute(
            "SELECT * FROM plugin_consent WHERE name=?",
            (plugin.name,)).fetchall()
        # One approval record must cover the whole wanted set.
        # Unioning records would grant combinations the owner never
        # approved together (v1: net, v2: kv -> net+kv).
        approved_sets: list[set[str]] = []
        pending = False
        for row in rows:
            try:
                perms = set(json.loads(row["permissions"]))
            except (ValueError, TypeError):
                perms = set()
            if row["approved"]:
                approved_sets.append(perms)
            elif row["version"] == plugin.version:
                pending = True
        if mode == "manifest":
            return {"mode": mode, "approved": True, "pending": False,
                    "permissions": sorted(wanted),
                    "granted": sorted(wanted),
                    "source": "manifest (owner install = consent)"}
        approved = any(wanted <= perms for perms in approved_sets)
        return {"mode": mode, "approved": approved,
                "pending": bool(pending and not approved),
                "permissions": sorted(wanted),
                "granted": sorted(wanted) if approved else [],
                "source": "recorded approval" if approved
                else "awaiting approval (nm plugin approve "
                     f"{plugin.name})"}

    def approve(self, name: str, version: str = "") -> dict[str, Any]:
        """Record owner approval of a plugin's manifest permissions."""
        plugin = self.get(name, version)
        self._record_consent(plugin, approved=True)
        _emit("plugin.consent_approved", {
            "name": plugin.name, "version": plugin.version,
            "permissions": sorted(plugin.manifest.permissions)})
        return self.consent_status(plugin)

    def _consent_gate_install(self, plugin: InstalledPlugin) -> None:
        """Record consent state after install/upgrade.

        manifest mode: approved grant recorded. prompt: pending
        request recorded and the plugin lands disabled until approved.
        deny_new: lands disabled, nothing recorded.
        """
        mode = consent_mode()
        if mode == "manifest":
            self._record_consent(plugin, approved=True)
            return
        status = self.consent_status(plugin)
        if status["approved"]:
            self._record_consent(plugin, approved=True)
            return
        if mode == "prompt":
            self._record_consent(plugin, approved=False)
        if plugin.enabled:
            self.db.execute(
                "UPDATE plugin_packages SET enabled=0, updated_at=? "
                "WHERE name=? AND version=?",
                (time.time(), plugin.name, plugin.version))
            plugin.enabled = False
        _emit("plugin.consent_pending", {
            "name": plugin.name, "version": plugin.version,
            "mode": mode,
            "permissions": sorted(plugin.manifest.permissions)})
        _log.warning(
            "plugin %s installed disabled: NM_PLUGIN_CONSENT=%s needs "
            "`nm plugin approve %s` first", plugin.name, mode, plugin.name)

    def config_get(self, name: str, key: str = "") -> Any:
        """Plugin config (defaults + stored overrides); one key or all."""
        from .loader import PluginConfig
        from .wiring import PluginKV
        plugin = self.get(name)
        cfg = PluginConfig(plugin.manifest, PluginKV(self.db, plugin.name))
        return cfg.get(key) if key else cfg.all()

    def config_set(self, name: str, key: str, value: Any) -> dict[str, Any]:
        """Validate + persist one config override; returns full config."""
        from .loader import PluginConfig
        from .wiring import PluginKV
        plugin = self.get(name)
        cfg = PluginConfig(plugin.manifest, PluginKV(self.db, plugin.name))
        cfg.set(key, value)
        return cfg.all()

    def _gate_own_tests(self, staged: Path) -> None:
        """Run the plugin's own tests; refuse the install on failure.

        The marketplace test gate (audit gap R1-15): a plugin whose own
        tests fail is rejected BEFORE anything lands — no DB row, no
        directory. A plugin with no test files passes vacuously and the
        result says so honestly. Zip sources are gated on their
        extracted contents. Raises :exc:`PluginTestFailed` (a
        :exc:`PluginError`) on failure or timeout.
        """
        from .marketplace import run_plugin_tests

        if staged.is_dir():
            self.last_test_result = run_plugin_tests(staged)
            return
        import tempfile

        with tempfile.TemporaryDirectory(prefix="devon-plugin-tests-") as tmp:
            dest = Path(tmp) / "extracted"
            dest.mkdir(parents=True)
            self._safe_extract(staged, dest)
            # Tolerate a single top-level directory wrapper, same rule
            # as _record_install.
            inner = [p for p in dest.iterdir() if p.is_dir()]
            root = (inner[0] if len(inner) == 1
                    and not (dest / MANIFEST_FILENAME).exists() else dest)
            self.last_test_result = run_plugin_tests(root)

    # ── install ─────────────────────────────────────────────────────
    def install(self, source: str | Path, *,
                enabled: bool = True) -> InstalledPlugin:
        started = time.perf_counter()
        try:
            plugin = self._install(source, enabled=enabled)
        except Exception as exc:
            self._record_outcome("install", False, exc, started)
            raise
        self._record_outcome("install", True, plugin.name, started)
        return plugin

    @staticmethod
    def _record_outcome(action: str, success: bool, detail: Any,
                        started: float) -> None:
        try:
            from .department import record_plugins_outcome
            record_plugins_outcome(
                action, success,
                detail=(f"{type(detail).__name__}: {detail}"
                        if isinstance(detail, BaseException)
                        else str(detail)),
                latency_ms=(time.perf_counter() - started) * 1000,
                status=None if success else "errored")
        except Exception:  # noqa: BLE001 - learning fail-open
            pass

    def _install(self, source: str | Path, *,
                 enabled: bool = True) -> InstalledPlugin:
        """Install a plugin from a directory path, zip file, or URL.

        Enforces ``requires_devon`` and ``dependencies`` before anything
        lands; runs the plugin's OWN test suite first (marketplace test
        gate — a failing suite refuses the install atomically, before
        any file or DB row lands); runs the ``on_install`` lifecycle
        hook fail-fast (a failing hook rolls the install back).

        Returns the installed record. Raises :exc:`AlreadyInstalled`,
        :exc:`ManifestError`, :exc:`DependencyError`,
        :exc:`IncompatibleEngine`, :exc:`PluginTestFailed`, or
        :exc:`PluginError` on download failure. The test outcome of the
        last attempt is on ``self.last_test_result``.
        """
        staged, manifest = self._stage(source)
        try:
            return self._install_staged(staged, manifest,
                                        enabled=enabled)
        finally:
            self._cleanup_staged(staged, source)

    def _install_staged(self, staged: Path, manifest: PluginManifest,
                        *, enabled: bool) -> InstalledPlugin:
        if self._get(manifest.name, manifest.version) is not None:
            raise AlreadyInstalled(
                f"{manifest.name} {manifest.version} already installed")
        self._check_engine(manifest)
        self._check_dependencies(manifest)
        self._check_conflicts(manifest)
        # Marketplace test gate (audit gap R1-15): the plugin's own
        # tests run before anything lands; a failure refuses the
        # install atomically.
        self._gate_own_tests(staged)
        plugin = self._record_install(staged, manifest, enabled=enabled)
        try:
            self._run_lifecycle(plugin, "on_install", fail_fast=True)
        except Exception:
            # Fail-fast install: a broken on_install leaves no trace.
            self._rollback_install(plugin)
            raise
        self._consent_gate_install(plugin)
        for warning in plugin.manifest.warnings:
            _log.warning("plugin %s: %s", plugin.name, warning)
        _emit("plugin.installed", {
            "name": plugin.name,
            "version": plugin.version,
            "enabled": bool(enabled),
            "path": str(plugin.path),
        })
        if manifest.requirements:
            _emit("plugin.requirements_noted", {
                "name": plugin.name,
                "version": plugin.version,
                "requirements": list(manifest.requirements),
            })
            _log.warning(
                "plugin %s lists pip requirements %s — install them "
                "yourself; the registry never pip-installs",
                plugin.name, manifest.requirements)
        return plugin

    def upgrade(self, source: str | Path, *,
                enabled: bool = True) -> InstalledPlugin:
        started = time.perf_counter()
        try:
            plugin = self._upgrade(source, enabled=enabled)
        except Exception as exc:
            self._record_outcome("upgrade", False, exc, started)
            raise
        self._record_outcome("upgrade", True, plugin.name, started)
        return plugin

    def _upgrade(self, source: str | Path, *,
                 enabled: bool = True) -> InstalledPlugin:
        """Install a *newer* version of an installed plugin.

        The new version must sort above the latest installed one, else
        :exc:`PluginError`. Runs ``on_upgrade`` fail-fast (failure rolls
        the new version back; the old version is untouched). The
        plugin's kv data carries over automatically — kv is namespaced
        per plugin *name*, not version. When nothing of that name is
        installed, behaves like :meth:`install`.
        """
        staged, manifest = self._stage(source)
        try:
            return self._upgrade_staged(staged, manifest, source,
                                        enabled=enabled)
        finally:
            self._cleanup_staged(staged, source)

    def _upgrade_staged(self, staged: Path, manifest: PluginManifest,
                        source: str | Path, *,
                        enabled: bool) -> InstalledPlugin:
        try:
            current = self.get(manifest.name)
        except NotInstalled:
            return self._install_staged(staged, manifest,
                                        enabled=enabled)
        if _version_key(manifest.version) <= _version_key(current.version):
            raise PluginError(
                f"upgrade refused: {manifest.version} is not newer than "
                f"installed {current.version}")
        if self._get(manifest.name, manifest.version) is not None:
            raise AlreadyInstalled(
                f"{manifest.name} {manifest.version} already installed")
        self._check_engine(manifest)
        self._check_dependencies(manifest)
        self._check_conflicts(manifest)
        # Same test gate as install: a newer version whose own tests
        # fail is refused and the old version stays untouched.
        self._gate_own_tests(staged)
        plugin = self._record_install(staged, manifest, enabled=enabled)
        try:
            self._run_lifecycle(plugin, "on_upgrade", fail_fast=True)
        except Exception:
            self._rollback_install(plugin)
            raise
        self._consent_gate_install(plugin)
        for warning in plugin.manifest.warnings:
            _log.warning("plugin %s: %s", plugin.name, warning)
        _log.info("upgraded plugin %s %s -> %s",
                  manifest.name, current.version, manifest.version)
        _emit("plugin.upgraded", {
            "name": plugin.name,
            "from_version": current.version,
            "to_version": plugin.version,
        })
        return plugin

    def _stage(self, source: str | Path) -> tuple[Path, PluginManifest]:
        """Resolve a source to a staged path + validated manifest."""
        src = str(source)
        if src.startswith(("http://", "https://")):
            staged = self._download(src)  # always a zip file
        else:
            staged = Path(src)
            if not staged.exists():
                raise ManifestError(f"plugin source not found: {src}")
        if staged.is_dir():
            manifest = load_manifest_file(staged)
        elif zipfile.is_zipfile(staged):
            manifest = self._manifest_from_zip(staged)
        else:
            raise ManifestError(
                f"plugin source {src!r} is neither a directory nor a "
                f"zip file")
        return staged, manifest

    def _cleanup_staged(self, staged: Path, source: str | Path) -> None:
        """Remove a downloaded staging zip (never a user source)."""
        try:
            downloads = (self.home / "_downloads").resolve()
            if staged.resolve().parent == downloads:
                staged.unlink(missing_ok=True)
        except OSError:
            pass

    def _record_install(self, staged: Path, manifest: PluginManifest,
                        *, enabled: bool) -> InstalledPlugin:
        """Land files + DB row atomically.

        Files stage into a sibling temp dir, validate there, then
        rename into place; an existing destination (orphan from a
        crashed install — the DB check already refused a real
        duplicate) is quarantined aside, never deleted, and a DB
        failure removes the landed files. A failed install leaves
        neither a half-copied directory nor a destroyed predecessor.
        """
        dest = self.home / f"{manifest.name}-{manifest.version}"
        if staged.is_dir():
            cap = max_plugin_bytes()
            if cap:
                total = sum(f.stat().st_size for f in staged.rglob("*")
                            if f.is_file() and not f.is_symlink())
                if total > cap:
                    raise ManifestError(
                        f"plugin directory is {total} bytes, over the "
                        f"{cap}-byte cap (NM_PLUGIN_MAX_BYTES; "
                        f"0 = unlimited)")
        staging = self.home / f".staging-{manifest.name}-{uuid.uuid4().hex}"
        quarantined: Path | None = None
        try:
            if staged.is_dir():
                shutil.copytree(staged, staging, symlinks=True)
            else:
                staging.mkdir(parents=True)
                self._safe_extract(staged, staging)
                inner = [p for p in staging.iterdir() if p.is_dir()]
                if len(inner) == 1 and not \
                        (staging / MANIFEST_FILENAME).exists():
                    for child in list(inner[0].iterdir()):
                        shutil.move(str(child), staging)
                    inner[0].rmdir()
            # re-validate after staging (manifest must be at top level)
            manifest = load_manifest_file(staging)
            if dest.exists() or dest.is_symlink():
                quarantined = self.home / (
                    f".orphan-{dest.name}-{int(time.time())}-"
                    f"{uuid.uuid4().hex[:8]}")
                dest.rename(quarantined)
                _log.warning(
                    "quarantined orphan plugin dir %s -> %s",
                    dest, quarantined)
            staging.rename(dest)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        now = time.time()
        try:
            self.db.execute(
                "INSERT INTO plugin_packages "
                "(name, version, manifest, path, enabled, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (manifest.name, manifest.version,
                 json.dumps(manifest.to_dict()), str(dest),
                 int(enabled), now, now),
            )
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            if quarantined is not None and quarantined.exists():
                quarantined.rename(dest)
            raise
        _log.info("installed plugin %s %s", manifest.name, manifest.version)
        installed = self._get(manifest.name, manifest.version)
        assert installed is not None  # just inserted
        return installed

    def _rollback_install(self, plugin: InstalledPlugin) -> None:
        """Undo a failed install/upgrade: drop the record + files."""
        self.db.execute(
            "DELETE FROM plugin_packages WHERE name=? AND version=?",
            (plugin.name, plugin.version))
        self._remove_tree(plugin.path)
        _log.warning("rolled back plugin %s %s after lifecycle failure",
                     plugin.name, plugin.version)

    def _remove_tree(self, raw_path: str) -> None:
        """Remove a plugin dir only if it truly lives under home.

        Resolved containment (a symlinked path pointing outside is
        unlinked, never followed into rmtree).
        """
        path = Path(raw_path)
        home = self.home.resolve()
        try:
            if path.is_symlink():
                if path.absolute().parent.resolve() == home or \
                        path.absolute().is_relative_to(home):
                    path.unlink(missing_ok=True)
                return
            resolved = path.resolve()
            if resolved != home and resolved.is_relative_to(home) \
                    and resolved.exists():
                shutil.rmtree(resolved, ignore_errors=True)
        except OSError:
            _log.debug("remove_tree %s failed", raw_path, exc_info=True)

    # ── contract checks ─────────────────────────────────────────────
    def _check_engine(self, manifest: PluginManifest) -> None:
        spec = manifest.requires_devon
        if not spec:
            return
        from ..version import __version__
        if not satisfies_version(__version__, spec):
            raise IncompatibleEngine(
                f"plugin {manifest.name!r} requires Devon {spec}, but "
                f"this engine is {__version__} — upgrade Devon first")

    def _check_dependencies(self, manifest: PluginManifest) -> None:
        problems: list[str] = []
        for dep in manifest.dependencies:
            rows = self.db.execute(
                "SELECT version, enabled FROM plugin_packages "
                "WHERE name=?", (dep.name,)).fetchall()
            satisfied = [r["version"] for r in rows
                         if dep.satisfied_by(r["version"])]
            enabled_ok = [r["version"] for r in rows
                          if dep.satisfied_by(r["version"])
                          and r["enabled"]]
            if not satisfied:
                have = ", ".join(r["version"] for r in rows) \
                    or "not installed"
                want = dep.spec or "any version"
                problems.append(
                    f"{dep.name} (want {want}; have {have})")
            elif not enabled_ok:
                # Installed but disabled: the bridge would activate
                # this plugin without its dependency live.
                problems.append(
                    f"{dep.name} {satisfied[0]} is installed but "
                    f"disabled — enable it first")
        if problems:
            raise DependencyError(
                f"plugin {manifest.name!r} has unsatisfied dependencies: "
                + "; ".join(problems))
        cycle = self._dependency_cycle(manifest)
        if cycle:
            raise DependencyError(
                f"plugin {manifest.name!r} dependency cycle: "
                + " -> ".join(cycle))

    def _dependency_cycle(self, manifest: PluginManifest) -> list[str]:
        """Cycle through installed manifests + the candidate, if any."""
        graph: dict[str, list[str]] = {
            manifest.name: [d.name for d in manifest.dependencies]}
        for plugin in sorted(self.list(),
                             key=lambda pl: _version_key(pl.version)):
            # Latest installed version's edges win per name.
            if plugin.name != manifest.name:
                graph[plugin.name] = [
                    d.name for d in plugin.manifest.dependencies]
        stack: list[str] = []
        visiting: set[str] = set()
        done: set[str] = set()

        def visit(node: str) -> list[str] | None:
            if node in visiting:
                return stack[stack.index(node):] + [node]
            if node in done or node not in graph:
                return None
            visiting.add(node)
            stack.append(node)
            for nxt in graph[node]:
                found = visit(nxt)
                if found:
                    return found
            stack.pop()
            visiting.discard(node)
            done.add(node)
            return None

        return visit(manifest.name) or []

    def _check_conflicts(self, manifest: PluginManifest) -> None:
        """Refuse install when a declared conflict is installed
        (either direction: candidate conflicts with installed, or
        an installed plugin conflicts with the candidate)."""
        problems: list[str] = []
        for conflict in manifest.conflicts:
            rows = self.db.execute(
                "SELECT version FROM plugin_packages WHERE name=?",
                (conflict.name,)).fetchall()
            hit = [r["version"] for r in rows
                   if conflict.satisfied_by(r["version"])]
            if hit:
                problems.append(
                    f"conflicts with installed {conflict.name} "
                    f"{hit[0]}")
        for plugin in self.list():
            if plugin.name == manifest.name:
                continue
            for conflict in plugin.manifest.conflicts:
                if conflict.name == manifest.name and \
                        conflict.satisfied_by(manifest.version):
                    problems.append(
                        f"installed {plugin.name} {plugin.version} "
                        f"conflicts with {manifest.name} "
                        f"{manifest.version}")
        if problems:
            raise DependencyError(
                f"plugin {manifest.name!r} cannot coexist: "
                + "; ".join(sorted(set(problems))))

    def _run_lifecycle(self, plugin: InstalledPlugin, hook: str, *,
                       fail_fast: bool) -> Any:
        """Run one lifecycle entry point for an installed plugin.

        ``fail_fast=True`` (install/upgrade): exceptions propagate as
        :exc:`PluginError`. ``False`` (enable/disable/uninstall): the
        failure is captured, emitted, and swallowed — a broken hook
        must never trap the plugin in its current state.
        """
        from .loader import load_plugin, unload_plugin
        from .wiring import wire_capabilities

        target = plugin.manifest.lifecycle.get(hook)
        if not target:
            return None
        # Generation load: lifecycle must never purge the live
        # generation (enable/disable/uninstall run while live).
        loaded = load_plugin(plugin.manifest, plugin.path,
                             activate=False)
        try:
            consent = self.consent_status(plugin)
            # on_install/on_upgrade are the owner's install act, so
            # manifest permissions apply; later lifecycle hooks get
            # exactly the consent grant, nothing wider.
            if consent["approved"]:
                granted = consent["granted"]
            elif hook in ("on_install", "on_upgrade"):
                granted = plugin.manifest.permissions
            else:
                granted = []
            caps = wire_capabilities(
                _DbShim(self.db), plugin,
                workspace_base=self.home.parent,
                granted=granted)
            from .loader import call_with_timeout
            from .manifest import effective_limits
            timeout = effective_limits(
                plugin.manifest)["entry_timeout_s"]
            return call_with_timeout(
                loaded.lifecycle, timeout,
                f"plugin {plugin.name!r} lifecycle {hook!r}",
                hook, caps)
        except Exception as exc:
            _log.warning("plugin %s lifecycle %s failed: %s",
                         plugin.name, hook, exc)
            _emit("plugin.lifecycle_failed", {
                "name": plugin.name, "version": plugin.version,
                "hook": hook, "error": f"{type(exc).__name__}: {exc}",
            })
            if fail_fast:
                raise PluginError(
                    f"plugin {plugin.name!r} lifecycle {hook!r} failed: "
                    f"{exc}") from exc
            return None
        finally:
            unload_plugin(loaded)

    def _manifest_from_zip(self, zip_path: Path) -> PluginManifest:
        """Read + validate the manifest inside a zip without extracting.

        Tolerates the manifest at the top level or inside one wrapper
        directory (same rule as the extractor below).
        """
        from .manifest import load_manifest
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            candidate = None
            for n in names:
                if n == MANIFEST_FILENAME or n.endswith(
                        "/" + MANIFEST_FILENAME):
                    candidate = n
                    break
            if candidate is None:
                raise ManifestError(
                    f"no {MANIFEST_FILENAME} in plugin zip {zip_path}")
            try:
                data = json.loads(zf.read(candidate).decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise ManifestError(
                    f"could not read manifest in {zip_path}: {exc}") from exc
        return load_manifest(data)

    def _safe_extract(self, zip_path: Path, dest: Path) -> None:
        """Extract a plugin zip, guarding zip-slip and zip bombs.

        Symlink/hardlink/device entries are rejected outright: the
        classic escape is a symlink entry followed by a file entry
        *through* it, which a pre-extraction path check cannot see
        because the symlink does not exist yet when checked.
        Extraction is a manual stream copy, never extractall.
        """
        resolved_dest = dest.resolve()
        total = 0
        seen: set[str] = set()
        cap = max_plugin_bytes()
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            for info in infos:
                total += info.file_size
                if cap and total > cap:
                    raise ManifestError(
                        f"plugin zip {zip_path} unpacks to more than "
                        f"{cap} bytes (NM_PLUGIN_MAX_BYTES) — refusing")
                if info.filename in seen:
                    raise ManifestError(
                        f"duplicate entry in plugin zip: "
                        f"{info.filename!r}")
                seen.add(info.filename)
                mode = (info.external_attr >> 16) & 0xFFFF
                kind = stat.S_IFMT(mode) if mode else 0
                if kind and kind not in (stat.S_IFREG, stat.S_IFDIR):
                    raise ManifestError(
                        f"unsafe entry type in plugin zip: "
                        f"{info.filename!r} (symlink/device/fifo)")
                p = Path(info.filename)
                if p.is_absolute() or ".." in p.parts:
                    raise ManifestError(
                        f"unsafe path in plugin zip: {info.filename!r}")
                target = (dest / p).resolve()
                if target != resolved_dest and \
                        not target.is_relative_to(resolved_dest):
                    raise ManifestError(
                        f"unsafe path in plugin zip: {info.filename!r}")
            for info in infos:
                target = dest / Path(info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                # A pre-existing symlink in the staging tree must
                # never be written through.
                if target.is_symlink() or \
                        target.parent.resolve() != \
                        (resolved_dest / Path(info.filename).parent) \
                        .resolve():
                    raise ManifestError(
                        f"unsafe path in plugin zip: {info.filename!r}")
                with zf.open(info) as src, open(target, "wb") as fh:
                    shutil.copyfileobj(src, fh, 65536)

    def _download(self, url: str) -> Path:
        tmp = self.home / "_downloads"
        tmp.mkdir(parents=True, exist_ok=True)
        dest = tmp / f"dl_{uuid.uuid4().hex}.zip"
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "DevonPluginRegistry/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp, \
                    open(dest, "wb") as fh:
                final = str(getattr(resp, "url", url) or url)
                if not final.startswith(("http://", "https://")):
                    raise PluginError(
                        f"download redirected to non-http(s): {final!r}")
                total = 0
                for chunk in iter(lambda: resp.read(65536), b""):
                    total += len(chunk)
                    cap = max_download_bytes()
                    if cap and total > cap:
                        raise PluginError(
                            f"download exceeds {cap} bytes "
                            f"(NM_PLUGIN_MAX_DOWNLOAD_BYTES): {url}")
                    fh.write(chunk)
        except PluginError:
            dest.unlink(missing_ok=True)
            raise
        except Exception as exc:
            dest.unlink(missing_ok=True)
            raise PluginError(f"download failed for {url}: {exc}") from exc
        return dest

    # ── read ────────────────────────────────────────────────────────
    def _row_to_plugin(self, row: Any) -> InstalledPlugin:
        from .manifest import load_manifest
        manifest = load_manifest(json.loads(row["manifest"]))
        return InstalledPlugin(
            name=row["name"], version=row["version"], manifest=manifest,
            path=row["path"], enabled=bool(row["enabled"]),
            created_at=row["created_at"], updated_at=row["updated_at"])

    def _get(self, name: str, version: str) -> InstalledPlugin | None:
        row = self.db.execute(
            "SELECT * FROM plugin_packages WHERE name=? AND version=?",
            (name, version)).fetchone()
        return self._row_to_plugin(row) if row else None

    def get(self, name: str, version: str = "") -> InstalledPlugin:
        """Get a plugin; latest version when ``version`` is empty."""
        if version:
            plugin = self._get(name, version)
        else:
            # Numeric version ordering — lexicographic ORDER BY would rank
            # "1.9.0" above "1.10.0".
            rows = self.db.execute(
                "SELECT * FROM plugin_packages WHERE name=?",
                (name,)).fetchall()
            best = None
            for row in rows:
                if best is None or _version_key(
                        row["version"]) > _version_key(best["version"]):
                    best = row
            plugin = self._row_to_plugin(best) if best else None
        if plugin is None:
            raise NotInstalled(f"plugin {name!r} is not installed")
        return plugin

    def list(self, *, enabled_only: bool = False) -> list[InstalledPlugin]:
        q = "SELECT * FROM plugin_packages"
        if enabled_only:
            q += " WHERE enabled=1"
        q += " ORDER BY name, version"
        return [self._row_to_plugin(r) for r in self.db.execute(q).fetchall()]

    def search(self, query: str) -> list[InstalledPlugin]:
        """Case-insensitive search over name, display name, description,
        author, and tags."""
        q = str(query or "").strip().lower()
        if not q:
            return []
        hits: list[InstalledPlugin] = []
        for plugin in self.list():
            m = plugin.manifest
            haystack = " ".join([
                plugin.name, m.display_name, m.description, m.author,
                " ".join(m.tags),
            ]).lower()
            if q in haystack:
                hits.append(plugin)
        return hits

    def health(self, name: str, version: str = "") -> dict[str, Any]:
        """No-side-effects check: can this plugin load, do its entry
        points resolve, are deps + engine satisfied?

        Loads the plugin's modules in isolation, resolves every
        declared target, then unloads — nothing is *called*. Returns a
        plain dict the host (or CLI) can render.
        """
        from .loader import load_plugin, unload_plugin
        from ..version import __version__

        plugin = self.get(name, version)
        manifest = plugin.manifest
        report: dict[str, Any] = {
            "name": plugin.name,
            "version": plugin.version,
            "enabled": plugin.enabled,
            "manifest_ok": True,
            "loadable": False,
            "load_error": None,
            "entry_points": {},
            "lifecycle": {},
            "hooks": [h.name for h in manifest.hooks],
            "contributes": manifest.contribution_summary(),
            "contribution_detail": manifest.contribution_detail(),
            "commands": {},
            "tools": {},
            "warnings": list(manifest.warnings),
            "permissions": list(manifest.permissions),
            "consent": self.consent_status(plugin),
            "dependencies": [],
            "conflicts": [],
            "engine": {
                "requires": manifest.requires_devon or "any",
                "running": __version__,
                "ok": satisfies_version(__version__,
                                       manifest.requires_devon),
            },
        }
        for dep in manifest.dependencies:
            rows = self.db.execute(
                "SELECT version FROM plugin_packages WHERE name=?",
                (dep.name,)).fetchall()
            installed = [r["version"] for r in rows]
            report["dependencies"].append({
                "name": dep.name,
                "spec": dep.spec or "any",
                "installed": installed,
                "satisfied": any(dep.satisfied_by(v) for v in installed),
            })
        for conflict in manifest.conflicts:
            rows = self.db.execute(
                "SELECT version FROM plugin_packages WHERE name=?",
                (conflict.name,)).fetchall()
            installed = [r["version"] for r in rows]
            report["conflicts"].append({
                "name": conflict.name,
                "spec": conflict.spec or "any",
                "installed": installed,
                "conflicting": any(
                    conflict.satisfied_by(v) for v in installed),
            })
        loaded = None
        try:
            # Probe generation: health must not purge/replace the
            # live generation (it claims no side effects).
            loaded = load_plugin(manifest, plugin.path, activate=False)
            report["loadable"] = True
            for key, target in manifest.entry_points.items():
                try:
                    loaded.resolve(target)
                    report["entry_points"][key] = {"ok": True, "target": target}
                except LoadError as exc:
                    report["entry_points"][key] = {
                        "ok": False, "target": target, "error": str(exc)}
            for key, target in manifest.lifecycle.items():
                try:
                    loaded.resolve(target)
                    report["lifecycle"][key] = {"ok": True, "target": target}
                except LoadError as exc:
                    report["lifecycle"][key] = {
                        "ok": False, "target": target, "error": str(exc)}
            for hook in manifest.hooks:
                try:
                    loaded.resolve(hook.entry)
                except LoadError as exc:
                    report.setdefault("hook_errors", {})[hook.name] = str(exc)
            for cmd in manifest.commands:
                if not cmd.entry:
                    report["commands"][cmd.name] = {
                        "ok": False, "callable": False,
                        "error": "no entry declared (uncallable)"}
                    continue
                try:
                    loaded.resolve(cmd.entry)
                    report["commands"][cmd.name] = {
                        "ok": True, "callable": True, "target": cmd.entry}
                except LoadError as exc:
                    report["commands"][cmd.name] = {
                        "ok": False, "callable": True,
                        "target": cmd.entry, "error": str(exc)}
            for tool in manifest.tools:
                if not tool.entry:
                    report["tools"][tool.name] = {
                        "ok": False, "callable": False,
                        "error": "no entry declared (uncallable)"}
                    continue
                try:
                    loaded.resolve(tool.entry)
                    report["tools"][tool.name] = {
                        "ok": True, "callable": True, "target": tool.entry,
                        "capability": tool.capability,
                        "kind": tool.kind, "confirm": tool.confirm}
                except LoadError as exc:
                    report["tools"][tool.name] = {
                        "ok": False, "callable": True,
                        "target": tool.entry, "error": str(exc)}
        except LoadError as exc:
            report["load_error"] = str(exc)
        finally:
            if loaded is not None:
                unload_plugin(loaded)
        report["ok"] = bool(
            report["loadable"]
            and report["engine"]["ok"]
            and all(d["satisfied"] for d in report["dependencies"])
            and not any(c["conflicting"] for c in report["conflicts"])
            and all(v.get("ok") for v in
                    report["entry_points"].values()))
        return report

    # ── enable / disable / remove ───────────────────────────────────
    def enable(self, name: str, version: str = "") -> InstalledPlugin:
        plugin = self.get(name, version)
        consent = self.consent_status(plugin)
        if not consent["approved"]:
            raise PermissionDenied(
                f"plugin {name!r} needs consent approval first "
                f"(NM_PLUGIN_CONSENT={consent['mode']}; permissions "
                f"{consent['permissions']}) — run "
                f"`nm plugin approve {name}`")
        self.db.execute(
            "UPDATE plugin_packages SET enabled=1, updated_at=? "
            "WHERE name=? AND version=?",
            (time.time(), plugin.name, plugin.version))
        plugin.enabled = True
        _emit("plugin.enabled", {"name": plugin.name,
                                 "version": plugin.version})
        self._run_lifecycle(plugin, "on_enable", fail_fast=False)
        return plugin

    def disable(self, name: str, version: str = "") -> InstalledPlugin:
        plugin = self.get(name, version)
        self.db.execute(
            "UPDATE plugin_packages SET enabled=0, updated_at=? "
            "WHERE name=? AND version=?",
            (time.time(), plugin.name, plugin.version))
        plugin.enabled = False
        _emit("plugin.disabled", {"name": plugin.name,
                                  "version": plugin.version})
        self._run_lifecycle(plugin, "on_disable", fail_fast=False)
        return plugin

    def remove(self, name: str, version: str = "") -> None:
        plugin = self.get(name, version)
        # Uninstall hook runs while the files are still on disk; a
        # broken hook is captured, never blocks removal.
        self._run_lifecycle(plugin, "on_uninstall", fail_fast=False)
        self.db.execute(
            "DELETE FROM plugin_packages WHERE name=? AND version=?",
            (plugin.name, plugin.version))
        self._remove_tree(plugin.path)
        if plugin.manifest.purge_data_on_remove:
            from .wiring import purge_plugin_data
            purged = purge_plugin_data(self.db, plugin.name)
            _log.info("purged %d kv rows for removed plugin %s",
                      purged, plugin.name)
        _log.info("removed plugin %s %s", plugin.name, plugin.version)
        _emit("plugin.removed", {"name": plugin.name,
                                 "version": plugin.version})
