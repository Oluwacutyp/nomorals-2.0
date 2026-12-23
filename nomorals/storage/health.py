"""Unified storage health + retention housekeeping (storage round B).

One read-only core behind every storage surface — chat ``/storage``,
``nm storage``, the ``storage_status``/``storage_check`` brain tools —
so the dashboard can never drift between surfaces, plus the single
retention housekeeping beat that finally runs the sweep methods the
stores always had (KV/docstore expired rows, finished queue rows,
blob trash/orphans/tmp, FTS drift/optimize, analytics exports).

Two backup systems live side by side and are ALWAYS labelled
distinctly here (the census failure was surfaces silently targeting
the wrong one):

* ``local`` — :class:`~nomorals.storage.backup.BackupManager`
  snapshots in ``backup_dir`` (``manifest.json`` list + ``nomorals-*``
  files). ``nm backup``, ``/backup run local``.
* ``coordinator`` — the encrypted offsite generations
  (:mod:`nomorals.backup.coordinator`, ``backup-<stamp>/`` dirs with
  their own ``manifest.json``). Daily job, ``/backup run``/``ship``.

:func:`storage_health` never mutates: no migrate, no manifest
recovery, no table creation. A database that has never been migrated
reports every migration pending instead of being migrated by a read.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import time
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

__all__ = [
    "storage_health",
    "format_storage_reply",
    "local_backup_manager",
    "run_housekeeping",
    "ensure_housekeeping_job",
    "HOUSEKEEPING_JOB_NAME",
    "HOUSEKEEPING_TOOL",
]

_log = get_logger(__name__)

HOUSEKEEPING_JOB_NAME = "storage-housekeeping"
HOUSEKEEPING_TOOL = "__storage_housekeeping_tick__"

#: FTS tables whose source table is known, for drift checks. Unknown
#: FTS tables report their indexed count with drift=None (honest).
_FTS_SOURCES = {"memories_fts": "memories"}


def _human(n: Any) -> str:
    try:
        value = float(n or 0)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f}{unit}" if unit != "B" else f"{int(value)}B"
        value /= 1024
    return f"{value:.1f}TB"  # pragma: no cover


def _age(seconds: float | None) -> str:
    if seconds is None:
        return "never"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{seconds / 3600:.1f}h ago"
    return f"{seconds / 86400:.1f}d ago"


def local_backup_manager(db: Any, settings: Any) -> Any:
    """The LOCAL BackupManager built from settings — every knob wired.

    Single construction site for CLI/API/chat/tools so
    ``backup.git_branch``/``git_author``/``keep``/``compress``/
    ``include_blobs`` can never be dead on one surface again.
    """
    from .backup import BackupManager

    backup = getattr(settings, "backup", None)
    return BackupManager(
        db,
        settings.backup_dir,
        keep=int(getattr(backup, "keep", 14)),
        compress=bool(getattr(backup, "compress", True)),
        git_repo=str(getattr(backup, "git_repo", "") or ""),
        git_branch=str(getattr(backup, "git_branch", "backups") or "backups"),
        git_author=str(getattr(backup, "git_author", "") or
                       "NoMorals Core <nm@localhost>"),
        include_blobs=bool(getattr(backup, "include_blobs", True)),
        blob_dir=getattr(settings, "blob_dir", None),
    )


def _migration_status(db: Any) -> dict[str, Any]:
    """MigrationRunner.status without mutating an unmigrated DB.

    ``MigrationRunner.__init__`` creates its bookkeeping tables, so it
    is only constructed when they already exist (the live case). A
    fresh database reports current=0 / everything pending, untouched.
    """
    from .migrations import MIGRATIONS

    versions = [m.version for m in MIGRATIONS if not m.repeatable]
    latest = max(versions) if versions else 0
    try:
        tables = set(db.tables())
    except Exception as exc:  # noqa: BLE001 - health reports, never raises
        return {"current_version": 0, "latest_version": latest,
                "applied_count": 0, "pending": [], "pending_count": 0,
                "repeatable_pending": [], "problems": [str(exc)]}
    if "schema_migrations" not in tables:
        pending = [m.label for m in MIGRATIONS if not m.repeatable]
        return {"current_version": 0, "latest_version": latest,
                "applied_count": 0, "pending": pending,
                "pending_count": len(pending),
                "repeatable_pending": [m.label for m in MIGRATIONS
                                       if m.repeatable],
                "repeatable_applied": 0, "problems": [],
                "note": "never migrated (read-only check; nothing applied)"}
    from .schema import MigrationRunner

    runner = MigrationRunner(db)
    status = runner.status(MIGRATIONS)
    with contextlib.suppress(Exception):
        status["history_tail"] = [
            {k: row.get(k) for k in ("version", "name", "applied_at")}
            for row in runner.history()[-5:]]
    return status


def _local_backups(backup_dir: Path | None, now: float) -> dict[str, Any]:
    """LOCAL system generations, read straight off the manifest file.

    Deliberately not ``BackupManager.list()``: that recovers (rewrites)
    a corrupt manifest, and a health read must not mutate. Corruption
    is reported as a problem instead.
    """
    out: dict[str, Any] = {"system": "local", "label": "local snapshots "
                           "(BackupManager)", "count": 0, "bytes": 0,
                           "latest": None, "latest_age_s": None,
                           "generations": [], "problems": []}
    if backup_dir is None or not backup_dir.is_dir():
        return out
    manifest = backup_dir / "manifest.json"
    entries: list[Any] = []
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if isinstance(data, list):
                entries = data
            else:
                out["problems"].append(
                    "local manifest.json is not a list — run a local "
                    "backup to trigger recovery")
        except (OSError, ValueError) as exc:
            out["problems"].append(f"local manifest unreadable: {exc}")
    gens = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        created = float(entry.get("created_at") or 0)
        gens.append({"name": str(entry.get("name") or ""),
                     "size": int(entry.get("size") or 0),
                     "created_at": created,
                     "age_s": max(0.0, now - created) if created else None,
                     "schema_version": entry.get("schema_version"),
                     "label": entry.get("label") or ""})
    gens.sort(key=lambda g: g["created_at"])
    out["generations"] = gens
    out["count"] = len(gens)
    out["bytes"] = sum(g["size"] for g in gens)
    if gens:
        out["latest"] = gens[-1]["name"]
        out["latest_age_s"] = gens[-1]["age_s"]
    return out


def _coordinator_backups(backup_dir: Path | None,
                         now: float) -> dict[str, Any]:
    """COORDINATOR (encrypted offsite) generations in the same dir."""
    out: dict[str, Any] = {"system": "coordinator",
                           "label": "encrypted offsite generations "
                                    "(BackupCoordinator)",
                           "count": 0, "bytes": 0, "latest": None,
                           "latest_age_s": None, "generations": [],
                           "problems": []}
    if backup_dir is None or not backup_dir.is_dir():
        return out
    gens = []
    for child in sorted(backup_dir.iterdir()):
        if not child.is_dir() or not child.name.startswith("backup-"):
            continue
        created = child.stat().st_mtime
        total = 0
        manifest_file = child / "manifest.json"
        if manifest_file.is_file():
            try:
                data = json.loads(manifest_file.read_text(encoding="utf-8"))
                created = float(data.get("created_at") or created)
                total = int(data.get("total_encrypted_bytes") or 0)
            except (OSError, ValueError) as exc:
                out["problems"].append(
                    f"{child.name} manifest unreadable: {exc}")
        gens.append({"name": child.name, "size": total,
                     "created_at": created,
                     "age_s": max(0.0, now - created)})
    gens.sort(key=lambda g: g["created_at"])
    out["generations"] = gens
    out["count"] = len(gens)
    out["bytes"] = sum(g["size"] for g in gens)
    if gens:
        out["latest"] = gens[-1]["name"]
        out["latest_age_s"] = gens[-1]["age_s"]
    # Outbox: generations encrypted but not yet shipped.
    outbox = backup_dir / "outbox"
    queued = 0
    if outbox.is_dir():
        queued = sum(1 for p in outbox.iterdir() if p.is_file())
    out["outbox_queued"] = queued
    return out


def _blob_health(db: Any, blob_dir: Path | None) -> dict[str, Any]:
    out: dict[str, Any] = {"count": 0, "bytes": 0, "orphans": None,
                           "trash": 0, "root": str(blob_dir or "")}
    if blob_dir is None:
        return out
    try:
        if db.table_exists("blobs"):
            out["count"] = int(db.scalar(
                "SELECT COUNT(*) FROM blobs", default=0) or 0)
            out["bytes"] = int(db.scalar(
                "SELECT COALESCE(SUM(stored),0) FROM blobs",
                default=0) or 0)
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)
    if blob_dir.is_dir():
        trash = blob_dir / ".trash"
        if trash.is_dir():
            out["trash"] = sum(1 for p in trash.glob("*.json"))
        # Orphans without constructing BlobStore (its __init__ mkdirs):
        # 64-hex files with no index row, trash excluded.
        try:
            indexed = ({r["sha256"] for r in
                        db.query("SELECT sha256 FROM blobs")}
                       if db.table_exists("blobs") else set())
            orphans = 0
            for path in blob_dir.rglob("*"):
                if not path.is_file():
                    continue
                if trash.is_dir() and trash.resolve() in \
                        path.resolve().parents:
                    continue
                name = path.stem if path.suffix == ".gz" else path.name
                if len(name) == 64 and name not in indexed:
                    orphans += 1
            out["orphans"] = orphans
        except Exception as exc:  # noqa: BLE001
            out["orphans_error"] = str(exc)
    return out


def _fts_health(db: Any, settings: Any) -> dict[str, Any]:
    enabled = bool(getattr(getattr(settings, "storage", None),
                           "fts", True))
    out: dict[str, Any] = {"enabled": enabled, "indexes": []}
    try:
        rows = db.query(
            "SELECT name, sql FROM sqlite_master WHERE type='table' "
            "AND sql LIKE '%fts5%' ORDER BY name")
    except Exception:  # noqa: BLE001
        return out
    for row in rows:
        name = row["name"]
        if name.endswith(("_data", "_idx", "_content", "_docsize",
                          "_config", "_vocab")):
            continue
        entry: dict[str, Any] = {"table": name}
        try:
            entry["indexed"] = int(db.scalar(
                f'SELECT COUNT(*) FROM "{name}"', default=0) or 0)
        except Exception as exc:  # noqa: BLE001
            entry["error"] = str(exc)
            out["indexes"].append(entry)
            continue
        source = _FTS_SOURCES.get(name)
        if source and db.table_exists(source):
            entry["source"] = source
            entry["source_count"] = int(db.scalar(
                f'SELECT COUNT(*) FROM "{source}"', default=0) or 0)
            entry["drift"] = entry["indexed"] - entry["source_count"]
            entry["healthy"] = entry["drift"] == 0
        else:
            entry["drift"] = None
        out["indexes"].append(entry)
    return out


def storage_health(db: Any, settings: Any = None, *, full: bool = False,
                   top_tables: int = 8) -> dict[str, Any]:
    """The unified storage dashboard dict. Read-only; never migrates.

    ``full=True`` runs the full ``integrity_check`` + foreign-key
    check; the default quick mode uses ``quick_check`` (still real,
    skips index-content verification) and skips the FK scan.
    """
    now = time.time()
    backup_dir = getattr(settings, "backup_dir", None)
    blob_dir = getattr(settings, "blob_dir", None)
    home = getattr(settings, "home_path", None)
    db_path = getattr(db, "path", None)

    snap: dict[str, Any] = {}
    with contextlib.suppress(Exception):
        snap = db.stats_snapshot()
    wal: dict[str, Any] = {}
    with contextlib.suppress(Exception):
        wal = db.wal_health()

    if full:
        integrity = db.integrity_check()
        fk = db.foreign_key_check()
    else:
        integrity = str(db.scalar("PRAGMA quick_check",
                                  default="unknown"))
        fk = []
    tables = []
    try:
        names = db.tables()
    except Exception:  # noqa: BLE001
        names = []
    for name in names:
        try:
            tables.append({"name": name,
                           "rows": int(db.row_count(name))})
        except Exception:  # noqa: BLE001 - a broken table still counts
            tables.append({"name": name, "rows": -1})
    tables.sort(key=lambda t: -t["rows"])

    # Backend / shadow / parity state (observability only — a health
    # read never resolves or flips a backend).
    resolution = getattr(db, "store_resolution", None)
    if resolution is not None and hasattr(resolution, "to_dict"):
        backend = resolution.to_dict()
        store = getattr(resolution, "store", None)
        backend["shadow"] = type(store).__name__ == "ShadowDocumentStore"
    else:
        configured = str(getattr(getattr(settings, "storage", None),
                                 "backend", "sqlite") or "sqlite")
        backend = {"configured_backend": configured,
                   "active_backend": configured, "degraded": False,
                   "shadow": bool(getattr(
                       getattr(settings, "storage", None),
                       "mongo_shadow", False)),
                   "note": "no live resolution attached to this handle"}

    disk: dict[str, Any] = {}
    anchor = home or (db_path.parent if db_path else Path.cwd())
    with contextlib.suppress(Exception):
        usage = shutil.disk_usage(anchor)
        disk = {"free_bytes": usage.free, "total_bytes": usage.total,
                "used_bytes": usage.used, "anchor": str(anchor)}
    if settings is not None and home is not None:
        with contextlib.suppress(Exception):
            from ..core import diskspace

            disk["report"] = diskspace.disk_report(
                home, getattr(settings, "db_path", anchor), blob_dir)

    local = _local_backups(backup_dir, now)
    coordinator = _coordinator_backups(backup_dir, now)
    problems: list[str] = []
    if integrity.strip().lower() != "ok":
        problems.append(f"integrity: {integrity}")
    if fk:
        problems.append(f"{len(fk)} foreign-key violation(s)")
    migrations = _migration_status(db)
    problems.extend(migrations.get("problems") or [])
    if migrations.get("pending_count"):
        problems.append(
            f"{migrations['pending_count']} migration(s) pending")
    problems.extend(local["problems"])
    problems.extend(coordinator["problems"])

    return {
        "ok": not problems,
        "problems": problems,
        "checked_at": now,
        "mode": "full" if full else "quick",
        "database": {
            "path": str(db_path) if db_path else ":memory:",
            "size_bytes": snap.get("size_bytes", 0),
            "wal_size_bytes": wal.get("wal_size_bytes",
                                      snap.get("wal_size_bytes", 0)),
            "wal": wal,
            "journal_mode": snap.get("journal_mode"),
            "page_count": snap.get("page_count", 0),
            "page_size": snap.get("page_size", 0),
            "freelist_count": snap.get("freelist_count", 0),
            "freelist_bytes": int(snap.get("freelist_count", 0) or 0)
            * int(snap.get("page_size", 0) or 0),
            "connections": snap.get("connections"),
            "integrity": integrity,
            "foreign_key_violations": fk,
            "table_count": len(names),
            "largest_tables": tables[:max(0, int(top_tables))],
        },
        "migrations": migrations,
        "backups": {"local": local, "coordinator": coordinator},
        "blobs": _blob_health(db, blob_dir),
        "fts": _fts_health(db, settings),
        "backend": backend,
        "disk": disk,
    }


def format_storage_reply(data: dict[str, Any], *,
                         title: str = "storage",
                         commands: list[str] | None = None) -> str:
    """Designed system-message rendering (framed, tabular, copyable).

    Every command gets its own backticked line so it can be copied
    individually; buttons are attached by the chat handler.
    """
    lines = [f"╭─ 🗄️ {title} ─────────────────────────"]
    if data.get("error"):
        lines.append(f"│ ✗ {data['error']}")
    db = data.get("database") or {}
    if db:
        mark = "✅" if data.get("ok", True) else "⚠️"
        lines.append(
            f"│ {mark} db {_human(db.get('size_bytes'))} · "
            f"WAL {_human(db.get('wal_size_bytes'))} · "
            f"freelist {_human(db.get('freelist_bytes'))} "
            f"({db.get('freelist_count', 0)} pages)")
        lines.append(
            f"│ integrity ({data.get('mode', 'quick')}): "
            f"{db.get('integrity', '?')} · {db.get('table_count', 0)} "
            f"tables · journal {db.get('journal_mode', '?')}")
        fk = db.get("foreign_key_violations") or []
        if fk:
            lines.append(f"│ ⛔ {len(fk)} foreign-key violation(s): "
                         + ", ".join(str(r.get("table")) for r in fk[:5]))
        largest = db.get("largest_tables") or []
        if largest:
            lines.append("│ largest: " + " · ".join(
                f"{t['name']} {t['rows']:,}" for t in largest[:5]))
    mig = data.get("migrations") or {}
    if mig:
        lines.append(
            f"│ migrations: v{mig.get('current_version')} / "
            f"latest v{mig.get('latest_version')} · "
            f"{mig.get('pending_count', 0)} pending · "
            f"{len(mig.get('problems') or [])} problem(s)")
        if mig.get("pending"):
            lines.append("│ pending: "
                         + ", ".join(mig["pending"][:5]))
    backups = data.get("backups") or {}
    for key in ("local", "coordinator"):
        system = backups.get(key) or {}
        if system:
            lines.append(
                f"│ backup[{key}]: {system.get('count', 0)} "
                f"generation(s), latest "
                f"{_age(system.get('latest_age_s'))}"
                + (f" ({system['latest']})" if system.get("latest")
                   else ""))
    blobs = data.get("blobs") or {}
    if blobs:
        lines.append(
            f"│ blobs: {blobs.get('count', 0)} "
            f"({_human(blobs.get('bytes'))}) · orphans "
            f"{blobs.get('orphans')} · trash {blobs.get('trash', 0)}")
    backend = data.get("backend") or {}
    if backend:
        lines.append(
            f"│ backend: {backend.get('active_backend', '?')} "
            f"(configured {backend.get('configured_backend', '?')}"
            f"{', shadow' if backend.get('shadow') else ''}"
            f"{', DEGRADED' if backend.get('degraded') else ''})")
    disk = data.get("disk") or {}
    if disk.get("free_bytes") is not None:
        lines.append(f"│ disk free: {_human(disk['free_bytes'])}")
    for key, value in (data.get("extra") or {}).items():
        lines.append(f"│ {key}: {value}")
    for problem in (data.get("problems") or [])[:6]:
        lines.append(f"│ ⚠️ {problem}")
    lines.append("├─ copyable commands ─────────────")
    for command in commands or ["/storage", "/storage check full",
                                "/storage migrations",
                                "/storage backups", "/backup status",
                                "nm storage status"]:
        lines.append(f"│ `{command}`")
    lines.append("╰─────────────────────────────────")
    return "\n".join(lines)


# ── retention housekeeping ─────────────────────────────────────────────

def _setting(settings: Any, name: str, default: Any) -> Any:
    storage = getattr(settings, "storage", None)
    value = getattr(storage, name, None)
    return default if value is None else value


def run_housekeeping(db: Any, settings: Any = None, *,
                     dry_run: bool = False) -> dict[str, Any]:
    """One retention sweep. Each leg is individually configurable.

    Defaults (documented in docs/STORAGE.md): expired-TTL rows
    (KV + docstore) and finished queue rows older than the queue
    retention purge — their designed semantics; blob trash, orphans
    and analytics exports NEVER delete by default (retention 0 =
    keep forever / opt-in switch). ``dry_run`` counts what would go
    where the store can count cheaply and deletes nothing.
    """
    report: dict[str, Any] = {"ok": True, "dry_run": dry_run, "legs": {}}
    legs: dict[str, Any] = report["legs"]

    # Wave 9: independent retention legs run in parallel lanes (they
    # used to queue serially behind the slowest sweep); the ordered
    # tail — backup-if-due, then scrub of that backup, then the health
    # history snapshot of the result — stays serial by dependency.
    _pending: list[tuple[str, Any]] = []

    def _run_leg(name: str, fn: Any) -> None:
        try:
            legs[name] = fn()
        except Exception as exc:  # noqa: BLE001 - one leg never kills the beat
            legs[name] = {"error": f"{type(exc).__name__}: {exc}"}
            report["ok"] = False
            _log.warning("housekeeping leg %s failed: %s", name, exc)

    def _flush_parallel() -> None:
        if not _pending:
            return
        pending, _pending[:] = list(_pending), []
        if len(pending) == 1:
            _run_leg(*pending[0])
            return
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
        with ThreadPoolExecutor(
                max_workers=min(8, len(pending)),
                thread_name_prefix="nm-housekeeping", work_kind="unknown") as pool:
            list(pool.map(lambda item: _run_leg(*item), pending))

    def leg(name: str, fn: Any, *, parallel: bool = True) -> None:
        if parallel:
            _pending.append((name, fn))
        else:
            _flush_parallel()
            _run_leg(name, fn)

    if _setting(settings, "housekeeping_kv_expired", True):
        def _kv() -> dict[str, Any]:
            from .kv import KVStore

            kv = KVStore(db)
            if dry_run:
                return {"would_purge": "expired TTL rows (count n/a)"}
            return {"purged": kv.delete_expired()}
        leg("kv_expired", _kv)

    if _setting(settings, "housekeeping_docstore_expired", True):
        def _doc() -> dict[str, Any]:
            store = getattr(db, "document_store", None)
            if store is None:
                return {"skipped": "no document store attached"}
            if dry_run:
                return {"would_purge": "expired documents (count n/a)"}
            return {"purged": store.sweep_expired()}
        leg("docstore_expired", _doc)

    if _setting(settings, "housekeeping_queue_finished", True):
        def _queue() -> dict[str, Any]:
            from .queue import WorkQueue

            retention = float(_setting(
                settings, "housekeeping_queue_retention_seconds",
                7 * 86400.0))
            if retention == 0:
                return {"skipped": "retention 0 = keep forever"}
            queue = WorkQueue(db)
            if dry_run:
                return {"would_purge": queue.purge(
                    older_than_s=retention, dry_run=True)}
            return {"purged": queue.purge(older_than_s=retention)}
        leg("queue_finished", _queue)

    blob_dir = getattr(settings, "blob_dir", None)
    if blob_dir is not None and Path(blob_dir).is_dir():
        def _blobs() -> dict[str, Any]:
            from .blob import BlobStore

            store = BlobStore(db, blob_dir)
            out: dict[str, Any] = {}
            trash_retention = float(_setting(
                settings, "housekeeping_blob_trash_retention_seconds", 0.0))
            if _setting(settings, "housekeeping_blob_trash", True) \
                    and trash_retention > 0:
                out["trash_emptied"] = (
                    len(store.list_trash()) if dry_run else
                    store.empty_trash(older_than_s=trash_retention))
            else:
                out["trash"] = "kept (retention 0 = never empty)"
            orphans_on = bool(_setting(
                settings, "housekeeping_blob_orphans", False))
            tmp_on = bool(_setting(settings, "housekeeping_blob_tmp", True))
            if orphans_on or tmp_on:
                out["sweep"] = store.sweep(
                    delete_orphans=orphans_on and not dry_run,
                    delete_tmp=tmp_on and not dry_run,
                    tmp_older_than_s=float(_setting(
                        settings,
                        "housekeeping_blob_tmp_older_than_seconds", 3600.0)))
            return out
        leg("blobs", _blobs)

    if _setting(settings, "housekeeping_fts", True) and \
            bool(getattr(getattr(settings, "storage", None), "fts", True)):
        def _fts() -> dict[str, Any]:
            from .fts import FTSIndex

            out = []
            for index in _fts_health(db, settings)["indexes"]:
                entry = dict(index)
                if not dry_run and "error" not in entry:
                    FTSIndex(db, entry["table"],
                             columns=["content"]).optimize()
                    entry["optimized"] = True
                out.append(entry)
            return {"indexes": out}
        leg("fts", _fts)

    exports_retention = float(_setting(
        settings, "housekeeping_analytics_exports_retention_seconds", 0.0))
    if _setting(settings, "housekeeping_analytics_exports", True) \
            and exports_retention > 0:
        def _exports() -> dict[str, Any]:
            home = getattr(settings, "home_path", None)
            if home is None:
                return {"skipped": "no home path"}
            exports = Path(home) / "exports"
            if not exports.is_dir():
                return {"purged": 0}
            cutoff = time.time() - exports_retention
            purged = 0
            for path in exports.iterdir():
                if path.is_file() and path.stat().st_mtime < cutoff:
                    purged += 1
                    if not dry_run:
                        path.unlink(missing_ok=True)
            return {"purged": purged}
        leg("analytics_exports", _exports)

    if _setting(settings, "housekeeping_db_optimize", False) \
            and not dry_run:
        leg("db_optimize", lambda: (db.optimize(), {"done": True})[1])

    # Local snapshots on their configured cadence: backup.interval_seconds
    # finally governs BackupManager.backup_if_due (0 = off). This beat
    # is the scheduler; the manager decides whether one is due.
    interval = float(getattr(getattr(settings, "backup", None),
                             "interval_seconds", 0) or 0)
    if interval > 0 and settings is not None:
        def _backup() -> dict[str, Any]:
            if dry_run:
                return {"would_check_due": interval}
            info = local_backup_manager(db, settings).backup_if_due(interval)
            return {"created": info.name if info else None,
                    "interval_seconds": interval}
        leg("local_backup_if_due", _backup, parallel=False)

    # Mined from restic/Litestream practice (see docs/STORAGE.md):
    # check before prune, and a backup is only real once verified.
    # Scrub leg: verify the newest local backup on this beat and
    # stamp last-verified in kv, so "backup age" and "verified age"
    # are separate, alertable facts (Devon can read both).
    if _setting(settings, "housekeeping_backup_scrub", True) and settings is not None:
        def _scrub() -> dict[str, Any]:
            if dry_run:
                return {"would_verify": "newest local backup"}
            mgr = local_backup_manager(db, settings)
            backups = mgr.list()
            if not backups:
                return {"skipped": "no local backups yet"}
            newest = backups[-1]
            problems = mgr.verify(newest)
            from .kv import KVStore
            kv = KVStore(db)
            stamp = {"backup": newest.name, "ok": not problems,
                     "problems": problems, "at": time.time()}
            kv.set("storage:last_backup_verified", stamp)
            if problems:
                raise RuntimeError(
                    f"newest local backup {newest.name} failed "
                    f"verification: {problems}")
            return {"verified": newest.name}
        leg("backup_scrub", _scrub, parallel=False)

    # Health history: one compact snapshot per beat in kv, so Devon
    # (and /storage) can see trends — growth, WAL, freelist, backup
    # age — and self-improvement loops have storage telemetry to
    # reason over. Bounded by housekeeping_history_keep (0 = keep
    # all, the unlimited default is opt-in via a positive value;
    # shipped default keeps the last 365 beats).
    if _setting(settings, "housekeeping_health_history", True) and not dry_run:
        def _history() -> dict[str, Any]:
            from .kv import KVStore
            kv = KVStore(db)
            health = storage_health(db, settings)
            entry = {"at": time.time(), "ok": health.get("ok"),
                     "db_bytes": (health.get("database") or {}).get("size_bytes"),
                     "wal_bytes": (health.get("database") or {}).get("wal_size_bytes"),
                     "freelist": (health.get("database") or {}).get("freelist_count"),
                     "tables": (health.get("database") or {}).get("table_count")}
            history = kv.get("storage:health_history") or []
            if not isinstance(history, list):
                history = []
            history.append(entry)
            keep = int(_setting(settings, "housekeeping_history_keep", 365))
            if keep > 0:
                history = history[-keep:]
            kv.set("storage:health_history", history)
            return {"recorded": entry, "kept": len(history)}
        leg("health_history", _history, parallel=False)
    _flush_parallel()
    # Deterministic report order regardless of lane completion order.
    report["legs"] = {name: legs[name] for name in sorted(legs)}
    return report


def ensure_housekeeping_job(context: Any, *,
                            scheduler: Any = None,
                            scheduler_factory: Any = None) -> dict[str, Any]:
    """Register the durable ``storage-housekeeping`` beat (idempotent).

    Payload is the ``__storage_housekeeping_tick__`` tool (routine
    authority, like the backup ticks). Interval from
    ``storage.housekeeping_interval_seconds`` (0 = off — and an
    existing job is removed, so turning it off actually turns it off).
    A changed interval replaces the job. Never raises.
    """
    try:
        settings = getattr(context, "settings", None)
        interval = float(_setting(
            settings, "housekeeping_interval_seconds", 3600.0))
        sched = scheduler
        if sched is None and scheduler_factory is not None:
            sched = scheduler_factory(context)
        if sched is None:
            return {"name": HOUSEKEEPING_JOB_NAME, "scheduled": False,
                    "reason": "no scheduler injected"}
        have = [j for j in sched.list_jobs()
                if j.get("name") == HOUSEKEEPING_JOB_NAME]
        if interval <= 0:
            for job in have:
                with contextlib.suppress(Exception):
                    sched.remove(job["id"])
            return {"name": HOUSEKEEPING_JOB_NAME, "scheduled": False,
                    "reason": "disabled (interval 0)"}
        spec = f"every {int(interval)}s"
        if have and have[0].get("spec") == spec:
            return {"name": HOUSEKEEPING_JOB_NAME,
                    "already_scheduled": True,
                    "job_id": have[0].get("id")}
        for job in have:
            with contextlib.suppress(Exception):
                sched.remove(job["id"])
        job = sched.add(
            HOUSEKEEPING_JOB_NAME, spec, "tool",
            {"tool": HOUSEKEEPING_TOOL, "args": {}},
            heavy=True, overlap_policy="skip", routine=True)
        return {"name": HOUSEKEEPING_JOB_NAME, "scheduled": True,
                "job_id": job.get("id"), "spec": spec}
    except Exception as exc:  # noqa: BLE001 - boot wiring never breaks boot
        _log.warning("housekeeping job not registered: %s", exc)
        return {"name": HOUSEKEEPING_JOB_NAME, "scheduled": False,
                "reason": str(exc)[:200]}
