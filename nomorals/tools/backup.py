"""Backup + storage tools — scheduled ticks and on-demand surfaces.

On-demand (Devon can back up when asked, not only on schedule):
``backup_now`` / ``backup_list`` / ``backup_verify`` (sys.backup),
``storage_status`` / ``storage_check`` (db.read),
``storage_vacuum`` / ``storage_prune`` (db.admin). Every backup tool
takes ``system`` = ``coordinator`` (encrypted offsite generations,
the default) or ``local`` (BackupManager snapshots) — labelled in
every result so a verify can never silently target the wrong system.

Scheduler-internal tools (``__backup_tick__`` / ``__backup_drill__``):
they run the encrypted offsite 3-2-1 pipeline
(:mod:`nomorals.backup.coordinator`) on the live scheduler's tick.
Registered via closure in :func:`register`, NOT via the ``TOOLS`` dict:
the registry calls fns with no ``context`` arg, and a
``context``-taking fn would fail with TypeError (the pre-existing
``presence_sense`` failure mode). Same closure pattern as
``pulse``/``briefing`` and the other ``__*_tick__`` tools in
:mod:`nomorals.tools.autonomy`.

Fail-closed by construction: a tick that cannot even build its
coordinator (vault locked, no backup key, no settings) records the
failure in the scheduler failure ledger, attempts a notifier report so
the owner hears about it, and returns ``{"ok": False}`` — the
scheduler records that as a failed run. It never raises, and never
silently skips. A run that gets far enough to have a backup id is
already reported by the coordinator itself
(:func:`nomorals.backup.report.report_backup_failure`), so the tool
does not report twice — it only records the ledger entry.
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger
from ..scheduler.failures import record_failure
from ..core.policy import Capability

__all__ = ["register", "BACKUP_QUERY_ACTIONS",
           "backup_query", "format_backup_query"]

_log = get_logger(__name__)


def _build_coordinator(context: Any) -> Any:
    """Build the backup coordinator for this home.

    Root is the Devon home (the plan snapshots ``data/nomorals.db`` and
    the user-data dirs under it); the work dir is the configured backup
    dir, so generations land where ``/backup status`` looks. The vault
    holds the encryption key; the GitHub connector is attached only
    when a GitHub credential is actually stored — without one the
    coordinator queues the generation in the outbox (the designed
    offline path) instead of failing every day.
    """
    from ..accounts.vault import open_vault
    from ..agents.notifier import Notifier
    from ..backup.coordinator import BackupCoordinator, open_s3_store
    from ..backup.errors import BackupError
    from ..connectors.github import GitHubConnector

    settings = getattr(context, "settings", None)
    if settings is None:
        raise BackupError(
            "backup tick needs settings (home + backup dir) — no "
            "settings on this context")
    vault = open_vault(getattr(context, "db", None), context=context,
                       actor="backup")
    connector = None
    github = GitHubConnector(vault)
    if github._load_credential() is not None:  # noqa: SLF001 - token via vault
        connector = github
    return BackupCoordinator(
        root=settings.home_path, work_dir=settings.backup_dir,
        vault=vault, connector=connector, notifier=Notifier(context),
        s3_store=open_s3_store(),
        # getattr, not a hard read: a settings object that cannot
        # name a workspace skips the session seal (the coordinator
        # treats None as "no session step") instead of failing a
        # tick that was building fine before the wiring.
        session_workspace_dir=getattr(settings, "workspace_dir", None),
        **BackupCoordinator.retention_from_settings(settings),
    )


def _report_failure_best_effort(context: Any, backup_id: str,
                                error: BaseException) -> None:
    """Attempt a notifier report for a tick that never got a coordinator.

    Best effort only — reporting never raises, and a failed report must
    not mask the failure it reports.  The streak marker lives beside
    the backup generations (``settings.backup_dir``) so a setup failure
    that pages every morning pages once per streak instead.
    """
    try:
        from ..agents.notifier import Notifier
        from ..backup.report import report_backup_failure

        state_dir = None
        settings = getattr(context, "settings", None)
        if settings is not None:
            state_dir = getattr(settings, "backup_dir", None)
        report_backup_failure(Notifier(context), backup_id, error,
                              state_dir=state_dir)
    except Exception:  # noqa: BLE001 - reporting never raises
        _log.warning("backup failure report failed", exc_info=True)


def register(registry: Any) -> None:
    _context = registry.context

    @registry.register(
        "__backup_tick__",
        description="Run one scheduled backup generation (daily): "
        "snapshot -> encrypt -> ship to GitHub Releases or queue in "
        "the outbox when offline. Scheduler-internal; runs daily at "
        "02:00. Routine and silent on success — the run reports "
        "itself through the notifier.",
        capability=Capability.SYS_BACKUP,
        result_protocol="dict_ok",
    )
    def _backup_tick_tool() -> dict[str, Any]:
        from ..backup.coordinator import run_scheduled_backup

        try:
            coordinator = _build_coordinator(_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            record_failure("backup.tick", exc)
            _report_failure_best_effort(_context, "scheduled", exc)
            return {"ok": False,
                    "error": f"backup tick could not start: {exc}"}
        try:
            result = run_scheduled_backup(coordinator)
        except Exception as exc:  # noqa: BLE001 - coordinator already reported via notifier
            record_failure("backup.tick", exc)
            return {"ok": False, "error": f"backup tick failed: {exc}"}
        return {"ok": True,
                "backup_id": result.get("backup_id"),
                "shipped": bool(result.get("shipped")),
                "queued": bool(result.get("queued")),
                "manifest_pushed": bool(result.get("manifest_pushed")),
                "s3": bool(result.get("s3")),
                "s3_error": str(result.get("s3_error", "")),
                "total_encrypted_bytes": result.get(
                    "total_encrypted_bytes", 0)}

    @registry.register(
        "__backup_drill__",
        description="Run the monthly restore drill over the latest "
        "backup generation: decrypt + verify + restore-check. "
        "Scheduler-internal; runs monthly on the 1st at 03:00. "
        "Reports itself through the notifier; a failed drill is a "
        "failed run.",
        capability=Capability.SYS_BACKUP,
        result_protocol="dict_ok",
    )
    def _backup_drill_tool(backup_id: str = "") -> dict[str, Any]:
        try:
            coordinator = _build_coordinator(_context)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            record_failure("backup.drill", exc)
            _report_failure_best_effort(_context, "scheduled", exc)
            return {"ok": False,
                    "error": f"backup drill could not start: {exc}"}
        try:
            # run_drill directly (not run_scheduled_drill) so an explicit
            # backup_id reaches the drill; with no id it drills the latest
            # generation, exactly as the scheduled run does.
            report = coordinator.run_drill(backup_id=backup_id)
        except Exception as exc:  # noqa: BLE001 - coordinator already reported via notifier
            record_failure("backup.drill", exc)
            return {"ok": False, "error": f"backup drill failed: {exc}"}
        return {"ok": bool(report.ok),
                "backup_id": report.backup_id,
                "summary": report.summary()}


    # ── on-demand storage + backup tools ─────────────────────────────
    def _db_settings() -> tuple[Any, Any]:
        db = getattr(_context, "db", None)
        settings = getattr(_context, "settings", None)
        if db is None:
            raise ValueError("no database attached to this context")
        return db, settings

    @registry.register(
        "storage_status",
        description="Unified storage dashboard: DB size/WAL/freelist, "
        "integrity (quick), migration status (current/latest/pending/"
        "problems), BOTH backup systems labelled (local snapshots vs "
        "encrypted coordinator generations) with ages, blob counts/"
        "orphans/trash, FTS indexes, backend/shadow state, disk free, "
        "largest tables. Read-only; never migrates.",
        capability=Capability.DB_READ,
        parameters={},
        result_protocol="dict_ok",
    )
    def _storage_status_tool() -> dict[str, Any]:
        from ..storage.health import format_storage_reply, storage_health

        try:
            db, settings = _db_settings()
            data = storage_health(db, settings)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        data["text"] = format_storage_reply(data)
        return data

    @registry.register(
        "storage_check",
        description="Storage integrity check: full=True runs the full "
        "integrity_check + foreign-key check + migration validation; "
        "full=False is the quick check. Read-only; never migrates.",
        capability=Capability.DB_READ,
        parameters={"full": "bool (optional, default False) — full "
                            "integrity + FK check"},
        result_protocol="dict_ok",
    )
    def _storage_check_tool(full: bool = False) -> dict[str, Any]:
        from ..storage.health import format_storage_reply, storage_health

        try:
            db, settings = _db_settings()
            data = storage_health(db, settings, full=bool(full))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        data["text"] = format_storage_reply(
            data, title=f"storage check ({data['mode']})")
        return data

    @registry.register(
        "storage_vacuum",
        description="VACUUM the state database (reclaim freelist pages) "
        "and report size/freelist before and after. db.admin — "
        "confirm-gated by policy.",
        capability=Capability.DB_ADMIN,
        parameters={},
        result_protocol="dict_ok",
    )
    def _storage_vacuum_tool() -> dict[str, Any]:
        from ..storage.health import storage_health

        try:
            db, settings = _db_settings()
            before = storage_health(db, settings)["database"]
            db.vacuum()
            db.optimize()
            after = storage_health(db, settings)["database"]
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "before": before, "after": after,
                "reclaimed_bytes": int(before.get("size_bytes") or 0)
                - int(after.get("size_bytes") or 0)}

    @registry.register(
        "storage_prune",
        description="Retention housekeeping sweep: expired KV/docstore "
        "rows, finished queue rows past retention, blob trash/orphans/"
        "tmp, FTS drift+optimize, analytics exports — each leg "
        "configurable in storage.housekeeping_* (trash/orphans/exports "
        "never delete by default). dry_run=True (default) deletes "
        "nothing; pass dry_run=False to actually prune.",
        capability=Capability.DB_ADMIN,
        parameters={"dry_run": "bool (optional, default True)"},
        result_protocol="dict_ok",
    )
    def _storage_prune_tool(dry_run: bool = True) -> dict[str, Any]:
        from ..storage.health import run_housekeeping

        try:
            db, settings = _db_settings()
            return run_housekeeping(db, settings, dry_run=bool(dry_run))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    @registry.register(
        "__storage_housekeeping_tick__",
        description="Scheduler-internal retention housekeeping beat "
        "(storage.housekeeping_* config) + local backup-if-due on "
        "backup.interval_seconds. Routine; silent on success.",
        capability=Capability.DB_ADMIN,
        result_protocol="dict_ok",
    )
    def _housekeeping_tick_tool() -> dict[str, Any]:
        from ..storage.health import run_housekeeping

        try:
            db, settings = _db_settings()
            return run_housekeeping(db, settings, dry_run=False)
        except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
            record_failure("storage.housekeeping", exc)
            return {"ok": False, "error": f"housekeeping failed: {exc}"}

    @registry.register(
        "backup_now",
        description="Back up NOW on request. system='coordinator' "
        "(default) runs one encrypted offsite generation (snapshot -> "
        "encrypt -> ship to GitHub Releases or queue in the outbox); "
        "system='local' takes a local BackupManager snapshot; "
        "system='both' does both. The result names the system(s) run.",
        capability=Capability.SYS_BACKUP,
        parameters={
            "system": "str (optional) — coordinator | local | both",
            "label": "str (optional) — generation label",
        },
        result_protocol="dict_ok",
    )
    def _backup_now_tool(system: str = "coordinator",
                         label: str = "manual") -> dict[str, Any]:
        system = str(system or "coordinator").strip().lower()
        if system not in ("coordinator", "local", "both"):
            return {"ok": False, "error": "system must be coordinator | "
                    "local | both"}
        out: dict[str, Any] = {"ok": True, "systems": {}}
        if system in ("local", "both"):
            try:
                from ..storage.health import local_backup_manager

                db, settings = _db_settings()
                manager = local_backup_manager(db, settings)
                info = manager.create(label=label or "manual")
                removed = manager.rotate()
                out["systems"]["local"] = {
                    "ok": True, "backup": info.to_dict(),
                    "rotated": removed}
            except Exception as exc:  # noqa: BLE001
                out["ok"] = False
                out["systems"]["local"] = {"ok": False, "error": str(exc)}
        if system in ("coordinator", "both"):
            try:
                coordinator = _build_coordinator(_context)
                result = coordinator.run_backup(label=label or "manual")
                out["systems"]["coordinator"] = {
                    "ok": True,
                    "backup_id": result.get("backup_id"),
                    "shipped": bool(result.get("shipped")),
                    "queued": bool(result.get("queued")),
                    "manifest_pushed": bool(result.get("manifest_pushed")),
                    "total_encrypted_bytes": result.get(
                        "total_encrypted_bytes", 0),
                    "reason": result.get("reason", "")}
            except Exception as exc:  # noqa: BLE001
                out["ok"] = False
                out["systems"]["coordinator"] = {
                    "ok": False, "error": str(exc),
                    "hint": "coordinator needs the vault backup key — "
                            "/backup key sets it up; system='local' "
                            "needs no key"}
        return out

    @registry.register(
        "backup_list",
        description="List backup generations, labelled by system: "
        "system='both' (default) | 'coordinator' (encrypted offsite) "
        "| 'local' (BackupManager snapshots), with ages and sizes.",
        capability=Capability.SYS_BACKUP,
        parameters={"system": "str (optional) — both | coordinator | local"},
        result_protocol="dict_ok",
    )
    def _backup_list_tool(system: str = "both") -> dict[str, Any]:
        from ..storage.health import storage_health

        system = str(system or "both").strip().lower()
        if system not in ("both", "coordinator", "local"):
            return {"ok": False, "error": "system must be both | "
                    "coordinator | local"}
        try:
            db, settings = _db_settings()
            backups = storage_health(db, settings)["backups"]
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        if system != "both":
            backups = {system: backups[system]}
        return {"ok": True, "backups": backups}

    @registry.register(
        "backup_verify",
        description="Verify a backup generation of ONE named system: "
        "system='coordinator' (default) checks the latest encrypted "
        "generation's manifest files + live DB integrity; "
        "system='local' restore-verifies the latest local snapshot. "
        "backup_id names a specific generation. Never guesses the "
        "system.",
        capability=Capability.SYS_BACKUP,
        parameters={
            "system": "str (optional) — coordinator | local",
            "backup_id": "str (optional) — specific generation id/name",
        },
        result_protocol="dict_ok",
    )
    def _backup_verify_tool(system: str = "coordinator",
                            backup_id: str = "") -> dict[str, Any]:
        system = str(system or "coordinator").strip().lower()
        if system not in ("coordinator", "local"):
            return {"ok": False, "error": "system must be coordinator | local"}
        try:
            db, settings = _db_settings()
            if system == "local":
                from ..storage.health import local_backup_manager

                manager = local_backup_manager(db, settings)
                target = None
                if backup_id:
                    target = next(
                        (b for b in manager.list()
                         if b.name == backup_id
                         or b.snapshot_id == backup_id), None)
                    if target is None:
                        return {"ok": False, "system": "local",
                                "error": f"no local backup {backup_id!r}"}
                problems = manager.verify(target)
                return {"ok": not problems, "system": "local",
                        "backup": (target.name if target else
                                   (manager.latest().name
                                    if manager.latest() else None)),
                        "problems": problems}
            from pathlib import Path

            from ..backup.manifest import (
                MANIFEST_NAME, load_manifest, verify_manifest_files)
            from ..backup.verify import verify_database_file

            backup_dir = Path(settings.backup_dir)
            gens = sorted(p.name for p in backup_dir.iterdir()
                          if p.is_dir() and p.name.startswith("backup-"))                 if backup_dir.is_dir() else []
            if backup_id:
                gens = [g for g in gens if g == backup_id]
            if not gens:
                return {"ok": False, "system": "coordinator",
                        "error": "no coordinator generations to verify"}
            manifest = load_manifest(backup_dir / gens[-1] / MANIFEST_NAME)
            problems = verify_manifest_files(backup_dir / gens[-1], manifest)
            db_info = verify_database_file(settings.db_path)
            if db_info.get("integrity") != "ok":
                problems.append(f"live DB integrity: "
                                f"{db_info.get('integrity')}")
            return {"ok": not problems, "system": "coordinator",
                    "backup": gens[-1], "problems": problems,
                    "database": db_info}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "system": system, "error": str(exc)}


# ── composed query (wave 149) ────────────────────────────────────
# One composed surface over the backup/storage organ exactly: the
# same BackupManager local snapshots, encrypted coordinator
# generations, storage_health dashboard and housekeeping the
# backup_now/backup_list/backup_verify/storage_* brain tools and
# /backup chat surface use — no second store, manifest parser or
# retention rule.  Both systems are labelled in every result so a
# verify can never silently target the wrong one.  Reads never
# migrate and never create a database; writes (now/drill/vacuum/
# prune) are the endpoint's POST-only set.

BACKUP_QUERY_ACTIONS = (
    "status", "home", "actions", "systems", "list", "storage",
    "check", "verify", "now", "drill", "vacuum", "prune")
_BQ_WRITES = ("now", "drill", "vacuum", "prune")
_BQ_SYSTEMS = ("coordinator", "local")
_BQ_SOURCE = ("backup/storage organ exactly (local BackupManager "
              "snapshots + encrypted BackupCoordinator generations "
              "+ storage_health + housekeeping); one backup dir "
              "every surface, both systems labelled, reads never "
              "migrate or create a database")
_BQ_CATALOGUE = (
    {"name": "list", "action": "list",
     "does": "backup generations paged, labelled local vs "
             "coordinator, newest first"},
    {"name": "systems", "action": "systems",
     "does": "the two backup systems and what each one is"},
    {"name": "storage", "action": "storage",
     "does": "storage dashboard: DB, migrations, blobs, disk, "
             "both backup systems"},
    {"name": "check", "action": "check",
     "does": "integrity check, quick or full (full=true)"},
    {"name": "verify", "action": "verify",
     "does": "verify one named system's generation (restore-check "
             "local, manifest+DB coordinator)"},
    {"name": "now", "action": "now",
     "does": "back up now: coordinator, local, or both (POST)"},
    {"name": "drill", "action": "drill",
     "does": "restore drill over a generation (POST)"},
    {"name": "vacuum", "action": "vacuum",
     "does": "VACUUM the state database, before/after named (POST)"},
    {"name": "prune", "action": "prune",
     "does": "retention housekeeping sweep, dry_run by default "
             "(POST)"},
)


def _bq_err(msg, kind="bad_input", action="", **extra):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _BQ_SOURCE, **extra}


def _bq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _bq_generations(settings, system):
    """Generation rows for the named system(s), newest first,
    read through the organ's own non-mutating manifest readers."""
    import time as _time

    from ..storage.health import _coordinator_backups, _local_backups

    backup_dir = getattr(settings, "backup_dir", None)
    now = _time.time()
    systems = {}
    rows = []
    if system in ("both", "local"):
        local = _local_backups(backup_dir, now)
        systems["local"] = {k: v for k, v in local.items()
                            if k != "generations"}
        rows += [{"system": "local", **g}
                 for g in local["generations"]]
    if system in ("both", "coordinator"):
        coord = _coordinator_backups(backup_dir, now)
        systems["coordinator"] = {k: v for k, v in coord.items()
                                  if k != "generations"}
        rows += [{"system": "coordinator", **g}
                 for g in coord["generations"]]
    rows.sort(key=lambda g: g.get("created_at") or 0, reverse=True)
    return systems, rows


def backup_query(action="status", *, limit=20, offset=0, system="",
                 label="manual", backup_id="", full=False,
                 dry_run=True, context=None, manager=None,
                 coordinator=None):
    """Composed surface over the backup/storage organ exactly;
    validation before any store touch, no second store or parser.
    Reads never migrate/create; writes (now, drill, vacuum, prune)
    are the endpoint's POST-only set.  ``manager``/``coordinator``
    inject the organ legs (tests); otherwise they are built from
    the context settings exactly as the brain tools build them."""
    import os
    from pathlib import Path
    from types import SimpleNamespace

    action = str(action or "status").strip().lower()
    if action not in BACKUP_QUERY_ACTIONS:
        return _bq_err(
            f"unknown backup action {action!r} — one of "
            f"{', '.join(BACKUP_QUERY_ACTIONS)}", action=action)
    for field, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _bq_err(f"{field} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _bq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for field, v in (("system", system), ("label", label),
                     ("backup_id", backup_id)):
        if not isinstance(v, str):
            return _bq_err(f"{field} must be a string",
                           action=action)
    for field, v in (("full", full), ("dry_run", dry_run)):
        if not isinstance(v, bool):
            return _bq_err(f"{field} must be a boolean",
                           action=action)
    system_v = system.strip().lower()
    if action in ("status", "list"):
        system_v = system_v or "both"
        allowed = ("both",) + _BQ_SYSTEMS
    elif action == "now":
        system_v = system_v or "coordinator"
        allowed = ("both",) + _BQ_SYSTEMS
    elif action in ("verify", "drill"):
        system_v = system_v or "coordinator"
        allowed = _BQ_SYSTEMS
    else:
        allowed = ("", "both") + _BQ_SYSTEMS
    if system_v not in allowed:
        return _bq_err(
            f"system for {action} must be one of "
            f"{', '.join(a for a in allowed if a)}", action=action)
    if manager is not None and not hasattr(manager, "list"):
        return _bq_err("manager must be a BackupManager",
                       action=action)
    if coordinator is not None and not hasattr(
            coordinator, "run_backup"):
        return _bq_err("coordinator must be a BackupCoordinator",
                       action=action)

    base = {"ok": True, "action": action,
            "actions": list(BACKUP_QUERY_ACTIONS),
            "source": _BQ_SOURCE, "write": action in _BQ_WRITES,
            "system": system_v}
    if action in ("home", "actions", "systems"):
        page, meta = _bq_page(
            [dict(s) for s in _BQ_CATALOGUE], limit, offset)
        return {**base, "catalogue": page, **meta,
                "writes": list(_BQ_WRITES),
                "systems": {
                    "coordinator": "encrypted offsite generations "
                                   "(BackupCoordinator, daily + "
                                   "monthly drill)",
                    "local": "local snapshots (BackupManager, "
                             "rotation by keep)"}}

    settings = getattr(context, "settings", None)
    if settings is None:
        from ..core.config import Settings

        settings = Settings(home=os.environ.get("NM_HOME")
                            or os.path.expanduser("~/.nomorals"))
    db = getattr(context, "db", None)
    owned_db = None

    def _db(write=False):
        nonlocal db, owned_db
        if db is not None:
            return db
        db_path = getattr(settings, "db_path", None)
        if db_path is None or not Path(db_path).is_file():
            return None
        from ..storage.db import Database

        owned_db = Database(db_path, readonly=not write)
        db = owned_db
        return db

    def _manager():
        if manager is not None:
            return manager
        from ..storage.health import local_backup_manager

        handle = _db(write=action in _BQ_WRITES)
        if handle is None:
            return None
        return local_backup_manager(handle, settings)

    def _coordinator():
        if coordinator is not None:
            return coordinator
        ctx = context
        if getattr(ctx, "settings", None) is None or \
                getattr(ctx, "db", None) is None:
            ctx = SimpleNamespace(db=_db(write=True),
                                  settings=settings)
        return _build_coordinator(ctx)

    try:
        if action in ("status", "list"):
            systems, rows = _bq_generations(settings, system_v)
            page, meta = _bq_page(rows, limit, offset)
            out = {**base, "systems": systems,
                   "generations": page, **meta,
                   "backup_dir": str(getattr(
                       settings, "backup_dir", "") or "")}
            if action == "status":
                handle = _db()
                out["db_present"] = handle is not None
                if handle is not None:
                    from ..storage.health import storage_health

                    health = storage_health(handle, settings)
                    out["health_ok"] = bool(health.get("ok"))
                    out["problems"] = health.get("problems") or []
                    out["database"] = health.get("database") or {}
                    out["disk"] = health.get("disk") or {}
                else:
                    out["problems"] = [
                        "no database file yet — generations read "
                        "off disk, storage dashboard unavailable"]
            return out
        if action in ("storage", "check"):
            handle = _db()
            if handle is None:
                return _bq_err(
                    "no database file yet — nothing to check",
                    kind="unavailable", action=action)
            from ..storage.health import (
                format_storage_reply, storage_health)

            health = storage_health(handle, settings,
                                    full=bool(full))
            systems, rows = _bq_generations(settings, "both")
            page, meta = _bq_page(rows, limit, offset)
            return {**base, "health_ok": bool(health.get("ok")),
                    "problems": health.get("problems") or [],
                    "mode": health.get("mode"),
                    "database": health.get("database") or {},
                    "migrations": health.get("migrations") or {},
                    "blobs": health.get("blobs") or {},
                    "disk": health.get("disk") or {},
                    "systems": systems, "generations": page,
                    **meta,
                    "text": format_storage_reply(health)}
        if action == "verify":
            if system_v == "local":
                mgr = _manager()
                if mgr is None:
                    return _bq_err(
                        "no database file yet — no local backup "
                        "system to verify", kind="unavailable",
                        action=action)
                target = None
                if backup_id:
                    target = next(
                        (b for b in mgr.list()
                         if b.name == backup_id
                         or b.snapshot_id == backup_id), None)
                    if target is None:
                        return _bq_err(
                            f"no local backup {backup_id!r}",
                            kind="not_found", action=action)
                problems = mgr.verify(target)
                latest = mgr.latest()
                return {**base, "verified": not problems,
                        "backup": (target.name if target else
                                   (latest.name if latest
                                    else None)),
                        "problems": problems}
            from ..backup.manifest import (
                MANIFEST_NAME, load_manifest, verify_manifest_files)
            from ..backup.verify import verify_database_file

            backup_dir = Path(settings.backup_dir)
            gens = sorted(p.name for p in backup_dir.iterdir()
                          if p.is_dir()
                          and p.name.startswith("backup-")) \
                if backup_dir.is_dir() else []
            if backup_id:
                gens = [g for g in gens if g == backup_id]
                if not gens:
                    return _bq_err(
                        f"no coordinator backup {backup_id!r}",
                        kind="not_found", action=action)
            if not gens:
                return _bq_err(
                    "no coordinator generations to verify",
                    kind="not_found", action=action)
            manifest = load_manifest(
                backup_dir / gens[-1] / MANIFEST_NAME)
            problems = verify_manifest_files(
                backup_dir / gens[-1], manifest)
            db_info = verify_database_file(settings.db_path)
            if db_info.get("integrity") != "ok":
                problems.append(
                    f"live DB integrity: {db_info.get('integrity')}")
            return {**base, "verified": not problems,
                    "backup": gens[-1], "problems": problems,
                    "database": db_info}
        if action == "now":
            out = {**base, "systems": {}}
            if system_v in ("local", "both"):
                try:
                    mgr = _manager()
                    if mgr is None:
                        raise ValueError(
                            "no database file yet — nothing to "
                            "snapshot")
                    info = mgr.create(label=label or "manual")
                    out["systems"]["local"] = {
                        "ok": True, "backup": info.to_dict(),
                        "rotated": mgr.rotate()}
                except Exception as exc:  # noqa: BLE001
                    out["ok"] = False
                    out["systems"]["local"] = {
                        "ok": False, "error": str(exc)}
            if system_v in ("coordinator", "both"):
                try:
                    result = _coordinator().run_backup(
                        label=label or "manual")
                    out["systems"]["coordinator"] = {
                        "ok": True,
                        "backup_id": result.get("backup_id"),
                        "shipped": bool(result.get("shipped")),
                        "queued": bool(result.get("queued")),
                        "manifest_pushed": bool(
                            result.get("manifest_pushed")),
                        "total_encrypted_bytes": result.get(
                            "total_encrypted_bytes", 0),
                        "reason": result.get("reason", "")}
                except Exception as exc:  # noqa: BLE001
                    out["ok"] = False
                    out["systems"]["coordinator"] = {
                        "ok": False, "error": str(exc),
                        "hint": "coordinator needs the vault backup "
                                "key — /backup key sets it up; "
                                "system='local' needs no key"}
            if not out["ok"]:
                failed = [s for s, r in out["systems"].items()
                          if not r.get("ok")]
                out["error"] = (
                    f"backup failed for {', '.join(failed)} — see "
                    "systems for the named reason")
                out["error_kind"] = "upstream"
            return out
        if action == "drill":
            if system_v == "local":
                mgr = _manager()
                if mgr is None:
                    return _bq_err(
                        "no database file yet — no local backup "
                        "to drill", kind="unavailable",
                        action=action)
                problems = mgr.verify()
                latest = mgr.latest()
                return {**base, "drill_ok": not problems,
                        "backup": latest.name if latest else None,
                        "problems": problems,
                        "summary": "local restore-check "
                                   + ("passed" if not problems
                                      else "found problems")}
            report = _coordinator().run_drill(backup_id=backup_id)
            return {**base, "drill_ok": bool(report.ok),
                    "backup": report.backup_id,
                    "summary": report.summary()}
        if action == "vacuum":
            handle = _db(write=True)
            if handle is None:
                return _bq_err(
                    "no database file yet — nothing to vacuum",
                    kind="unavailable", action=action)
            from ..storage.health import storage_health

            before = storage_health(handle, settings)["database"]
            handle.vacuum()
            handle.optimize()
            after = storage_health(handle, settings)["database"]
            return {**base, "before": before, "after": after,
                    "reclaimed_bytes": int(
                        before.get("size_bytes") or 0)
                    - int(after.get("size_bytes") or 0)}
        if action == "prune":
            handle = _db(write=True)
            if handle is None:
                return _bq_err(
                    "no database file yet — nothing to prune",
                    kind="unavailable", action=action)
            from ..storage.health import run_housekeeping

            result = run_housekeeping(handle, settings,
                                      dry_run=bool(dry_run))
            return {**base, "dry_run": bool(dry_run),
                    "housekeeping": result}
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _bq_err(str(exc)[:400], kind="upstream",
                       action=action)
    finally:
        if owned_db is not None:
            owned_db.close()
    return _bq_err(f"unhandled backup action {action!r}",
                   kind="upstream", action=action)


def format_backup_query(out):
    """Plain-words rendering for TG/WA parity — names only what
    the query actually returned, both systems labelled."""
    if not out.get("ok"):
        return f"Backup: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action in ("home", "actions", "systems"):
        lines = ["Backup — two systems, never conflated:",
                 "• coordinator: encrypted offsite generations",
                 "• local: local snapshots"]
        lines += [f"• {row['name']}: {row['does']}"
                  for row in out.get("catalogue") or []]
        return "\n".join(lines)
    if action in ("status", "list"):
        systems = out.get("systems") or {}
        lines = []
        for name in ("coordinator", "local"):
            info = systems.get(name)
            if info is not None:
                lines.append(
                    f"{name}: {info.get('count', 0)} generation(s), "
                    f"latest {info.get('latest') or 'none'}")
        for gen in out.get("generations") or []:
            lines.append(
                f"• [{gen.get('system')}] {gen.get('name')} "
                f"({gen.get('size', 0)} bytes)")
        if out.get("has_more"):
            lines.append(
                f"… {out.get('total', 0) - out.get('count', 0)} "
                "more — ask for the next page")
        for problem in out.get("problems") or []:
            lines.append(f"⚠ {problem}")
        return "\n".join(lines) or "No backups yet."
    if action in ("storage", "check"):
        return out.get("text") or "Storage checked."
    if action == "verify":
        if out.get("verified"):
            return (f"Verified [{out.get('system')}] "
                    f"{out.get('backup')}: clean.")
        return (f"Verify [{out.get('system')}] "
                f"{out.get('backup')}: "
                + "; ".join(out.get("problems") or ["problems"]))
    if action == "now":
        lines = []
        for name, result in (out.get("systems") or {}).items():
            if result.get("ok"):
                lines.append(f"Backed up [{name}].")
            else:
                lines.append(
                    f"Backup [{name}] failed: "
                    f"{result.get('error')}")
        return "\n".join(lines) or "Backup ran."
    if action == "drill":
        return (f"Drill [{out.get('system')}] "
                f"{out.get('backup')}: {out.get('summary')}")
    if action == "vacuum":
        return (f"Vacuumed: reclaimed "
                f"{out.get('reclaimed_bytes', 0)} bytes.")
    if action == "prune":
        mode = "dry run, nothing deleted" if out.get("dry_run") \
            else "pruned"
        return f"Housekeeping {mode}."
    return "Backup done."
