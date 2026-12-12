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

__all__ = ["register"]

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
