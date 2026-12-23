"""Durable i18n state — locale preferences + translation overrides.

Catalogs are pinned data; what was missing is the department's
*durable state*: which locale each chat/owner prefers, and owner
translation overrides that beat the catalog without editing pinned
files.  This specialist owns that store:

- **Schema + migration** — versioned JSON document
  (``schema: 2``); a v1 flat ``{scope: locale}`` map or an
  unversioned ``{preferences: ...}`` document migrates forward on
  load, and the migration is reported, never silent.
- **Atomic persistence** — every mutation is one atomic save
  (unique tmp file + fsync + ``os.replace`` + directory fsync)
  under a lock, with a ``.bak`` copy of the previous good file.
  A corrupt main file recovers from ``.bak``; if both are unreadable
  the corrupt file is quarantined (``.corrupt-<ts>``) instead of
  being silently overwritten, and the loss is named in
  :attr:`LocaleStore.load_errors`.
- **Scopes** — preferences are per scope (``owner``, a chat key, a
  group id…): unlimited scopes, unlimited locales, owner override
  always wins.  Resolution walks scope -> owner -> default.
- **Overrides** — per-locale key -> text replacements consulted by
  the runtime before the catalog chain (source ``"override"`` in
  the translation record, so provenance stays honest).
- **Audit** — every mutation appends an audit row (action, scope/
  locale, key, timestamp); ``NM_I18N_AUDIT_KEEP=0`` keeps the whole
  ledger, a positive value bounds it (owner's choice, never ours).
- **Learning** — mutations record true-label department outcomes,
  fail-open; a learning failure never breaks a preference write.

Default path: ``$NM_HOME/data/i18n-store.json`` (``NM_I18N_STORE``
overrides).  Standalone: ``python -m nomorals.i18n.store`` proves
write/reload/migrate/recover in a temp directory.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

_log = logging.getLogger(__name__)

__all__ = [
    "SCHEMA_VERSION",
    "LocaleStore",
    "StoreError",
    "default_store",
    "default_store_path",
    "main",
]

SCHEMA_VERSION = 2
OWNER_SCOPE = "owner"


class StoreError(ValueError):
    """A store operation cannot be honoured as asked."""


def default_store_path() -> Path:
    """Store path: ``NM_I18N_STORE`` > ``$NM_HOME/data/...``."""
    raw = (os.environ.get("NM_I18N_STORE") or "").strip()
    if raw:
        return Path(raw)
    home = (os.environ.get("NM_HOME") or "").strip()
    base = Path(home) if home else Path.home() / ".nomorals"
    return base / "data" / "i18n-store.json"


def _audit_keep() -> int:
    raw = (os.environ.get("NM_I18N_AUDIT_KEEP") or "").strip()
    try:
        return int(raw) if raw else 0  # 0 = keep the whole ledger
    except ValueError:
        return 0


class LocaleStore:
    """Durable locale preferences + translation overrides + audit.

    In-memory when ``path`` is ``None`` (tests, ephemeral scopes);
    JSON-backed otherwise with atomic saves and backup recovery.
    Thread-safe; reloads when the file changes under it (another
    process wrote), so long-lived surfaces never serve stale state.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self._lock = threading.RLock()
        self._preferences: dict[str, str] = {}
        self._overrides: dict[str, dict[str, str]] = {}
        self._audit: list[dict[str, Any]] = []
        self.load_errors: list[str] = []
        self.migrated_from: int | None = None
        self.recovered_from_backup = False
        self._stamp: tuple[int, int] | None = None
        if self.path is not None:
            self._load()

    # -- persistence -------------------------------------------------
    def _read(self, path: Path) -> dict[str, Any]:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise StoreError(f"store document is not an object: {path}")
        return data

    def _apply(self, data: dict[str, Any]) -> None:
        schema = data.get("schema")
        if schema is None and data and all(
                isinstance(v, str) for v in data.values()):
            # v1: flat {scope: locale} map.
            self.migrated_from = 1
            self._preferences = {str(k): str(v)
                                 for k, v in data.items()}
            self._overrides, self._audit = {}, []
            return
        if schema is None:
            self.migrated_from = 1
        elif int(schema) > SCHEMA_VERSION:
            raise StoreError(
                f"store schema {schema} is newer than this build "
                f"({SCHEMA_VERSION}); refusing to guess")
        prefs = data.get("preferences") or {}
        self._preferences = {str(k): str(v) for k, v in prefs.items()
                             if isinstance(v, str) and v}
        overrides = data.get("overrides") or {}
        self._overrides = {
            str(loc): {str(k): str(v) for k, v in rows.items()}
            for loc, rows in overrides.items()
            if isinstance(rows, dict)}
        audit = data.get("audit") or []
        self._audit = [row for row in audit if isinstance(row, dict)]

    def _load(self) -> None:
        assert self.path is not None
        if not self.path.exists():
            return
        try:
            self._apply(self._read(self.path))
        except Exception as exc:  # noqa: BLE001 — recovery path
            backup = self.path.with_suffix(self.path.suffix + ".bak")
            recovered = False
            if backup.exists():
                try:
                    self._apply(self._read(backup))
                    recovered = True
                    self.recovered_from_backup = True
                except Exception:  # noqa: BLE001
                    recovered = False
            self.load_errors.append(
                f"main store unreadable ({type(exc).__name__}: {exc}); "
                + ("recovered from backup" if recovered
                   else "no readable backup; starting empty, corrupt "
                        "file quarantined on next save"))
            if not recovered:
                self._preferences, self._overrides, self._audit = {}, {}, []
                self._quarantine_pending = True
        self._stamp = self._file_stamp()

    def _file_stamp(self) -> tuple[int, int] | None:
        try:
            stat = self.path.stat()  # type: ignore[union-attr]
            return (stat.st_mtime_ns, stat.st_size)
        except (OSError, AttributeError):
            return None

    def _reload_if_changed(self) -> None:
        if self.path is None:
            return
        stamp = self._file_stamp()
        if stamp is not None and stamp != self._stamp:
            self._load()

    def _save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if getattr(self, "_quarantine_pending", False) \
                and self.path.exists():
            quarantine = self.path.with_suffix(
                self.path.suffix + f".corrupt-{int(time.time())}")
            try:
                shutil.copy2(self.path, quarantine)
            except OSError as exc:
                _log.warning("i18n store quarantine failed: %s", exc)
            self._quarantine_pending = False
        keep = _audit_keep()
        audit = self._audit[-keep:] if keep > 0 else self._audit
        payload = {"schema": SCHEMA_VERSION,
                   "preferences": self._preferences,
                   "overrides": self._overrides,
                   "audit": audit}
        text = json.dumps(payload, ensure_ascii=False, indent=1,
                          sort_keys=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                   prefix=self.path.name + ".",
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            if self.path.exists():
                try:
                    shutil.copy2(
                        self.path,
                        self.path.with_suffix(self.path.suffix + ".bak"))
                except OSError as exc:
                    _log.warning("i18n store backup failed: %s", exc)
            os.replace(tmp, self.path)
            try:
                dir_fd = os.open(str(self.path.parent), os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass  # directory fsync is best-effort off POSIX
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self._stamp = self._file_stamp()

    def _mutate(self, action: str, apply_fn: Any, **audit: Any) -> Any:
        with self._lock:
            self._reload_if_changed()
            snapshot = (dict(self._preferences),
                        {k: dict(v) for k, v in self._overrides.items()},
                        list(self._audit))
            try:
                result = apply_fn()
                self._audit.append({"action": action,
                                    "at": time.time(), **audit})
                self._save()
            except BaseException:
                (self._preferences, self._overrides,
                 self._audit) = snapshot
                self._record(action, False)
                raise
            self._record(action, True)
            return result

    def _record(self, action: str, success: bool) -> None:
        try:
            from .department import record_outcome

            record_outcome(f"store:{action}", success,
                           status=None if success else "errored")
        except Exception:  # noqa: BLE001 — learning never breaks work
            _log.debug("i18n store learning unavailable", exc_info=True)

    # -- preferences ---------------------------------------------------
    def set_preference(self, scope: str, locale: str) -> str:
        """Set one scope's preferred locale (normalised, durable)."""
        from .locale import normalize_locale

        scope = str(scope or "").strip() or OWNER_SCOPE
        normalised = normalize_locale(locale)
        if not normalised:
            raise StoreError(f"bad locale {locale!r}")

        def apply() -> str:
            self._preferences[scope] = normalised
            return normalised

        return self._mutate("set_preference", apply,
                            scope=scope, locale=normalised)

    def preference(self, scope: str = OWNER_SCOPE, *,
                   default: str = "") -> str:
        """Scope's locale, else owner's, else ``default``."""
        with self._lock:
            self._reload_if_changed()
            scope = str(scope or "").strip() or OWNER_SCOPE
            return (self._preferences.get(scope)
                    or self._preferences.get(OWNER_SCOPE)
                    or default)

    def clear_preference(self, scope: str) -> bool:
        """Remove one scope's preference; True when one existed."""
        scope = str(scope or "").strip() or OWNER_SCOPE

        def apply() -> bool:
            return self._preferences.pop(scope, None) is not None

        return self._mutate("clear_preference", apply, scope=scope)

    def preferences(self) -> dict[str, str]:
        """All scope -> locale preferences (a copy)."""
        with self._lock:
            self._reload_if_changed()
            return dict(self._preferences)

    # -- overrides -----------------------------------------------------
    def set_override(self, locale: str, key: str, text: str) -> None:
        """Owner translation override: beats the catalog for key."""
        from .locale import normalize_locale

        normalised = normalize_locale(locale)
        if not normalised:
            raise StoreError(f"bad locale {locale!r}")
        if not str(key or "").strip():
            raise StoreError("override needs a key")

        def apply() -> None:
            self._overrides.setdefault(normalised, {})[str(key)] = \
                str(text)

        self._mutate("set_override", apply, locale=normalised,
                     key=str(key)[:120])

    def override(self, locale: str, key: str) -> str | None:
        """Override text for (locale, key), walking the fallback chain."""
        from .locale import fallback_chain, normalize_locale

        requested = normalize_locale(locale)
        if not requested:
            return None
        with self._lock:
            self._reload_if_changed()
            for served in fallback_chain(requested):
                rows = self._overrides.get(served)
                if rows and key in rows:
                    return rows[key]
        return None

    def clear_override(self, locale: str, key: str) -> bool:
        """Remove one override; True when one existed."""
        from .locale import normalize_locale

        normalised = normalize_locale(locale) or str(locale or "")

        def apply() -> bool:
            rows = self._overrides.get(normalised) or {}
            existed = rows.pop(key, None) is not None
            if not rows:
                self._overrides.pop(normalised, None)
            return existed

        return self._mutate("clear_override", apply,
                            locale=normalised, key=str(key)[:120])

    def overrides(self, locale: str = "") -> dict[str, dict[str, str]]:
        """All overrides, or one locale's (copies)."""
        with self._lock:
            self._reload_if_changed()
            if locale:
                from .locale import normalize_locale

                loc = normalize_locale(locale) or locale
                return {loc: dict(self._overrides.get(loc) or {})}
            return {k: dict(v) for k, v in self._overrides.items()}

    # -- whole-store ---------------------------------------------------
    def export_dict(self) -> dict[str, Any]:
        """The full store document (schema, prefs, overrides, audit)."""
        with self._lock:
            self._reload_if_changed()
            return {"schema": SCHEMA_VERSION,
                    "preferences": dict(self._preferences),
                    "overrides": {k: dict(v) for k, v in
                                  self._overrides.items()},
                    "audit": list(self._audit)}

    def import_dict(self, payload: dict[str, Any], *,
                    replace: bool = False) -> dict[str, Any]:
        """Merge (or replace with) an exported store document."""
        if not isinstance(payload, dict):
            raise StoreError("import payload must be an object")
        incoming = LocaleStore()
        incoming._apply(payload)

        def apply() -> dict[str, Any]:
            if replace:
                self._preferences = dict(incoming._preferences)
                self._overrides = {k: dict(v) for k, v in
                                   incoming._overrides.items()}
            else:
                self._preferences.update(incoming._preferences)
                for loc, rows in incoming._overrides.items():
                    self._overrides.setdefault(loc, {}).update(rows)
            return {"preferences": len(self._preferences),
                    "overrides": sum(len(v) for v in
                                     self._overrides.values())}

        return self._mutate("import", apply, replace=replace)

    def stats(self) -> dict[str, Any]:
        """Store status: counts, schema, recovery/migration honesty."""
        with self._lock:
            self._reload_if_changed()
            return {
                "path": str(self.path) if self.path else None,
                "schema": SCHEMA_VERSION,
                "migrated_from": self.migrated_from,
                "recovered_from_backup": self.recovered_from_backup,
                "load_errors": list(self.load_errors),
                "scopes": len(self._preferences),
                "override_locales": len(self._overrides),
                "overrides": sum(len(v) for v in
                                 self._overrides.values()),
                "audit_rows": len(self._audit),
            }


_DEFAULT: LocaleStore | None = None
_DEFAULT_LOCK = threading.Lock()


def default_store() -> LocaleStore:
    """Process-wide store at :func:`default_store_path` (lazy)."""
    global _DEFAULT
    with _DEFAULT_LOCK:
        if _DEFAULT is None:
            _DEFAULT = LocaleStore(default_store_path())
        return _DEFAULT


def main(argv: Any = None) -> int:
    """Standalone proof: write, reload, migrate, recover — temp only."""
    import json as _json

    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="i18n-store-proof-") as tmp:
        path = Path(tmp) / "store.json"
        store = LocaleStore(path)
        store.set_preference("chat:1", "yo")
        store.set_override("yo", "Welcome", "Kaabo")
        reloaded = LocaleStore(path)
        checks["durable-reload"] = \
            reloaded.preference("chat:1") == "yo" \
            and reloaded.override("yo", "Welcome") == "Kaabo"
        checks["owner-fallback"] = \
            reloaded.preference("chat:unknown", default="en") == "en"
        legacy = Path(tmp) / "legacy.json"
        legacy.write_text(_json.dumps({"owner": "pcm"}),
                          encoding="utf-8")
        migrated = LocaleStore(legacy)
        checks["v1-migration"] = migrated.preference() == "pcm" \
            and migrated.migrated_from == 1
        path.write_text("{corrupt", encoding="utf-8")
        recovered = LocaleStore(path)
        checks["backup-recovery"] = recovered.recovered_from_backup \
            and recovered.preference("chat:1") == "yo"
    ok = all(checks.values())
    print(_json.dumps({"ok": ok, "checks": checks}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
