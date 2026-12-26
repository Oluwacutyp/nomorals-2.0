"""One-way migration: legacy user-scheduler rows -> canonical engine.

The canonical job store is :mod:`nomorals.agents.scheduler`
(``schedule_jobs`` / ``schedule_runs``).  The retired legacy scheduler
(:mod:`nomorals.scheduler.scheduler`) kept its own tables
(``scheduled_tasks`` / ``cron_jobs`` / ``reminders`` / ``event_hooks``)
and tick loop.  This module moves its live rows onto the canonical
engine exactly once, or honestly reports why a row cannot move and
preserves the original — never a silent drop, never a silent loss:

* **Lossless where a canonical twin exists.**  Cron *and* RRULE rows
  (``metadata.recurrence == "rrule"`` — the RRULE text lives in
  ``cron_jobs.cron_expr``), ``skip_dates`` -> ``blackout_dates``,
  ``jitter_s`` -> ``start_jitter_s``, quiet-hours on one-shot /
  reminder rows (the due instant is shifted to the window end,
  exactly the legacy semantics), reminder nag re-fires (expanded to
  deterministic one-shot jobs), an overdue cron firing owed under
  ``missed_fire_policy=fire_now`` (a deterministic catch-up one-shot),
  ``max_runs`` with one run remaining (converted to a one-shot at the
  next firing), paused/parked state (migrated disabled — owner pause
  is sticky), timezone, missed/overlap policies, retries (exponential
  backoff, legacy jitter factor, 24h cap), heavy/weight, timeout.
* **Honest where it does not.**  Every semantic that cannot survive
  is a per-row ``caveats`` entry naming what changed (recurring
  quiet-hours windows, ``max_runs`` > 1 remaining, ``goal_id`` link,
  nag acknowledgement, RRULE re-anchoring, per-firing jitter becoming
  start jitter, timeout wall-cap becoming a silence window,
  ``pause_on_failure``, run history staying in ``task_runs`` …), and
  the full original row is preserved in the migration journal
  snapshot either way.
* **Unmigratable classes** (``class`` on every unmigrated entry, the
  original row left untouched in place): event hooks (they fire on
  data arrival; the canonical scheduler is a clock, and no generic
  ``event_type`` -> trigger-source mapping exists), closure actions
  with no canonical tool twin (the handler state lived in-process,
  not in the row), in-flight (``running``) / ``quarantined`` rows,
  unknown status/kind, corrupt parameters/metadata, invalid
  schedule/timezone, exhausted ``max_runs``/RRULE, missed-and-``skip``
  one-shots, and name conflicts (a canonical job already owns the
  deterministic name with a different schedule/payload — never
  overwritten).

Exactly-once: deterministic canonical names + the registrar upsert
(:func:`nomorals.scheduler.ensure.ensure_job`), the
``scheduler_migrations`` ledger (primary key ``task_id``), legacy
rows marked ``status='migrated'`` in the same transaction as their
journal entry, a single-writer migration lock (stale locks are
stolen after a bound, never waited on forever), and crash recovery —
a canonical job created by a run that died before marking the legacy
row is recognised on re-run (spec + payload verified against the
canonical store when readable) and reconciled as ``already``, not
duplicated and not reported as a false conflict.  A re-run of a
completed migration moves nothing.

Journal + rollback: every outcome of a real run (migrated / already /
unmigrated) lands in ``scheduler_migration_journal`` with the run id,
the original status, a full snapshot of the joined legacy row, the
canonical jobs created, and the caveats.
:func:`rollback_legacy_migration` reverses a run: canonical jobs the
run created are removed (pre-existing ``already`` jobs are never
removed), legacy rows return to their original status, ledger rows
are deleted, and journal entries are stamped rolled back.  Rollback
refuses — by name, per row — to remove a canonical job that has
diverged from what the migration created, unless ``force=True``
(owner override wins, explicitly).  Rollback is itself idempotent.

Counts reconcile: ``live_rows == migrated + already + unmigrated``
on every result (``counts.reconciled``), with terminal history and
previously-migrated rows counted separately and never moved.

``dry_run`` writes nothing: no canonical jobs, no legacy marks, no
journal/lock/ledger tables created.

Run at boot (best-effort, ``PartnerRuntime.start``) and on demand
via ``nm schedule migrate`` (``--dry-run`` previews without writing).

Wave 20 adds the deletion gate (bottom of this module): a read-only
scanner over ``$NM_HOME/data`` databases, a signed-by-digest proof
record, and proof verification — the per-owner-machine live-row
proof that must exist before ``nomorals/scheduler/scheduler.py``
may be physically deleted.  See ``git history``.
No moral/content filtering anywhere in this path: action mapping is
a capability question (does a canonical tool twin exist), never a
judgement about the job's content.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import sqlite3
import time
import uuid
from pathlib import Path
from urllib.parse import quote as _url_quote
from collections import Counter
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..core.logging_setup import get_logger
from .ensure import ensure_job
from .quiet import quiet_shift as _canonical_quiet_shift

_log = get_logger(__name__)

__all__ = [
    "legacy_store_status", "migrate_legacy_jobs",
    "rollback_legacy_migration", "migration_journal",
    "deletion_readiness",
    "scan_legacy_gate", "make_legacy_gate_proof", "legacy_gate_home",
    "verify_legacy_gate_proof", "discover_legacy_dbs",
    "legacy_machine_verdict",
    "LEGACY_GATE_SCANNER_VERSION", "LEGACY_GATE_TABLES",
    "LIVE_STATUSES", "TERMINAL_STATUSES", "UNMIGRATABLE_CLASSES",
]

#: Statuses that still mean "this job is owed a firing".
LIVE_STATUSES = ("pending", "paused", "snoozed", "parked",
                 "running", "quarantined")
#: Statuses that mean "history, not work".
TERMINAL_STATUSES = ("completed", "cancelled", "missed", "dead")
#: Rows already moved by a previous migration run.
MIGRATED_STATUS = "migrated"

#: The unmigratable taxonomy.  Every unmigrated entry carries one of
#: these as ``class`` so a census of what blocks legacy deletion is
#: mechanical, not prose-mining.
UNMIGRATABLE_CLASSES = (
    "event_hook_no_timed_twin",
    "closure_action_no_tool_twin",
    "in_flight_or_quarantined",
    "unknown_status",
    "unknown_kind",
    "corrupt_row",
    "missing_schedule",
    "invalid_schedule",
    "invalid_timezone",
    "exhausted",
    "missed_skip",
    "name_conflict",
    "canonical_refused",
    "paused_preservation_failed",
    "migration_locked",
    "row_error",
)

#: Legacy action -> (canonical tool, fixed args or None for passthrough).
#: ``None`` args means "keep the legacy parameters object as the args".
_ACTION_TO_TOOL: dict[str, tuple[str, dict[str, Any] | None]] = {
    "__trigger_fire__": ("__trigger_fire__", None),
    "social.post_draft": ("__draft_post__", None),
    "email_triage.daily": ("__email_triage_tick__", {}),
    "finance.alerts_evaluate": (
        "finance_alert", {"action": "check", "deliver": True}),
    "redteam_weekly_run": ("__redteam_tick__", {}),
    "saved_search_check": ("__saved_search_tick__", {}),
    "__presence_heartbeat__": ("__presence_heartbeat__", {}),
}

_CANON_MISSED = ("fire_now", "skip", "next_only")
_CANON_OVERLAP = ("concurrent", "skip", "queue")

#: A migration lock older than this is presumed abandoned (crashed
#: run) and stolen.  Owner override: the lock never blocks forever.
_LOCK_STALE_S = 900.0
#: Nag expansion bound per reminder.  Beyond this the remaining nags
#: are named in a caveat and preserved in the journal snapshot rather
#: than minting unbounded canonical jobs in one migration.
_NAG_EXPANSION_CAP = 100


# ── small helpers ────────────────────────────────────────────────────

def _table_exists(db: Any, name: str) -> bool:
    try:
        row = db.query_one(
            "SELECT 1 AS ok FROM sqlite_master WHERE type='table' "
            "AND name = ?", (name,))
        return bool(row)
    except Exception:  # noqa: BLE001 - probe, never raise
        return False


def _columns(db: Any, table: str) -> list[str]:
    try:
        rows = db.query(f"PRAGMA table_info({table})") or []
        return [str(r.get("name")) for r in rows if r.get("name")]
    except Exception:  # noqa: BLE001 - probe, never raise
        return []


def _rows(db: Any, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    try:
        return list(db.query(sql, params) or [])
    except Exception as exc:  # noqa: BLE001 - missing table etc.
        _log.debug("legacy migration probe failed (%s): %s", sql[:60], exc)
        return []


def _json_obj(value: Any) -> tuple[dict[str, Any], str | None]:
    """Parse a stored JSON object; ``(obj, error)`` — corruption is
    reported, never silently read as ``{}`` (that would migrate a job
    with its arguments amputated)."""
    if value is None or value == "":
        return {}, None
    if isinstance(value, dict):
        return value, None
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError) as exc:
            return {}, f"unparseable JSON: {exc}"
        if isinstance(parsed, dict):
            return parsed, None
        return {}, f"JSON is {type(parsed).__name__}, not an object"
    return {}, f"stored value is {type(value).__name__}, not JSON text"


def _json(value: Any) -> dict[str, Any]:
    return _json_obj(value)[0]


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _fmt_at(ts: float) -> str:
    """Canonical ``at`` spec preserving the exact instant.

    ISO-8601 UTC with offset (fractional seconds kept): the canonical
    timestamp parser reads it as the same instant in any server zone,
    unlike a naive local rendering which truncates to seconds and
    depends on the migrating host's zone.
    """
    return "at " + datetime.fromtimestamp(
        float(ts), tz=timezone.utc).isoformat()


def _at_ts(spec: Any, kind: str = "") -> float | None:
    """Unix ts denoted by an ``at`` spec in any stored/declared form."""
    text = str(spec if spec is not None else "").strip()
    if not text:
        return None
    if kind == "at":
        try:
            return float(text)
        except ValueError:
            pass
    body = text[3:].strip() if text.lower().startswith("at ") else text
    try:
        return float(body)
    except ValueError:
        pass
    iso = body[:-1] + "+00:00" if body.upper().endswith("Z") else body
    try:
        parsed = datetime.fromisoformat(iso)
        return parsed.timestamp()  # naive reads as server-local
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(body, fmt).timestamp()
        except ValueError:
            continue
    return None


def _policy(meta: dict[str, Any], key: str, allowed: tuple[str, ...],
            default: str) -> str:
    value = str(meta.get(key) or default).strip().lower()
    return value if value in allowed else default


def _canonical_name_for(action: str, task_id: str,
                        params: dict[str, Any]) -> str:
    """Deterministic canonical job name for a migrated row.

    Trigger jobs keep ``trigger:<id>`` (a later re-wire upserts the
    same row); draft posts take ``draft post <id>`` (a later canonical
    re-schedule replaces, never duplicates); everything else keeps
    its legacy task id (stable, traceable, exactly-once by name).
    """
    if action == "__trigger_fire__":
        trigger_id = str(params.get("trigger_id") or "")
        if trigger_id:
            return f"trigger:{trigger_id}"
    if action == "social.post_draft":
        draft_id = str(params.get("draft_id") or "")
        if draft_id:
            return f"draft post {draft_id}"
    return task_id


def _quiet_window(meta: dict[str, Any]) -> tuple[str, str] | None:
    quiet = meta.get("quiet_hours")
    if isinstance(quiet, (list, tuple)) and len(quiet) == 2 \
            and all(str(q).strip() for q in quiet):
        return str(quiet[0]).strip(), str(quiet[1]).strip()
    if isinstance(quiet, str) and "-" in quiet:
        start, _, end = quiet.partition("-")
        if start.strip() and end.strip():
            return start.strip(), end.strip()
    return None




def _quiet_shift(ts: float, quiet: tuple[str, str],
                 tz: str) -> float | None:
    """Window-end ts inside quiet hours, else None.

    One implementation (:func:`nomorals.scheduler.quiet.quiet_shift`,
    wave 16 — this module carried a duplicate).  Migration passes
    ``bad_zone="none"``: a zone that does not resolve must not shift
    a real firing by server-local math; the row migrates unshifted
    with its caveat instead.
    """
    return _canonical_quiet_shift(ts, quiet, tz or None,
                                  bad_zone="none")


# ── census ───────────────────────────────────────────────────────────

def legacy_store_status(db: Any) -> dict[str, Any]:
    """Honest census of the legacy store: what is still owed work.

    Always returns a dict (never raises): ``tables_present`` is False
    on a database the legacy engine never touched.  Unknown statuses
    count as live — owed work is never hidden by a label the census
    does not recognise.
    """
    out: dict[str, Any] = {
        "tables_present": False, "live_rows": 0, "live_by_kind": {},
        "migrated_rows": 0, "terminal_rows": 0, "by_status": {},
    }
    if db is None or not _table_exists(db, "scheduled_tasks"):
        return out
    out["tables_present"] = True
    try:
        rows = _rows(db, "SELECT task_type, status, COUNT(*) AS n "
                          "FROM scheduled_tasks GROUP BY task_type, status")
        for row in rows:
            kind = str(row.get("task_type") or "?")
            status = str(row.get("status") or "?")
            n = int(row.get("n") or 0)
            out["by_status"][status] = out["by_status"].get(status, 0) + n
            if status in LIVE_STATUSES:
                out["live_rows"] += n
                out["live_by_kind"][kind] = (
                    out["live_by_kind"].get(kind, 0) + n)
            elif status == MIGRATED_STATUS:
                out["migrated_rows"] += n
            elif status in TERMINAL_STATUSES:
                out["terminal_rows"] += n
            else:  # unknown status: count as live — never hide work
                out["live_rows"] += n
                out["live_by_kind"][kind] = (
                    out["live_by_kind"].get(kind, 0) + n)
    except Exception as exc:  # noqa: BLE001 - status is best-effort
        _log.debug("legacy_store_status failed: %s", exc)
    return out


# ── journal / ledger / lock ──────────────────────────────────────────

_JOURNAL_DDL = (
    "CREATE TABLE IF NOT EXISTS scheduler_migration_journal ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "run_id TEXT NOT NULL, task_id TEXT NOT NULL, kind TEXT NOT NULL, "
    "action TEXT NOT NULL DEFAULT '', outcome TEXT NOT NULL, "
    "class TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '', "
    "canonical_name TEXT, canonical_id TEXT, "
    "canonical_jobs TEXT NOT NULL DEFAULT '[]', "
    "original_status TEXT NOT NULL DEFAULT '', "
    "snapshot TEXT NOT NULL DEFAULT '{}', "
    "caveats TEXT NOT NULL DEFAULT '[]', "
    "created_at REAL NOT NULL, rolled_back_at REAL, "
    "UNIQUE(run_id, task_id))")

_LEDGER_DDL = (
    "CREATE TABLE IF NOT EXISTS scheduler_migrations ("
    "task_id TEXT PRIMARY KEY, kind TEXT NOT NULL, "
    "canonical_name TEXT NOT NULL, canonical_id TEXT, "
    "migrated_at REAL NOT NULL, note TEXT NOT NULL DEFAULT '')")

_LOCK_DDL = (
    "CREATE TABLE IF NOT EXISTS scheduler_migration_lock ("
    "id INTEGER PRIMARY KEY CHECK (id = 1), "
    "run_id TEXT NOT NULL, acquired_at REAL NOT NULL)")


def _ensure_tables(db: Any) -> None:
    db.execute(_JOURNAL_DDL)
    db.execute(_LEDGER_DDL)
    db.execute(_LOCK_DDL)


def _acquire_lock(db: Any, run_id: str, now: float) -> bool:
    """Single-writer lock.  A fresh lock means another migration is
    running (report, don't race it); a stale lock is stolen."""
    try:
        db.execute(
            "INSERT INTO scheduler_migration_lock (id, run_id, acquired_at) "
            "VALUES (1, ?, ?)", (run_id, now))
        return True
    except Exception:  # noqa: BLE001 - held (or unwritable): inspect
        pass
    rows = _rows(db, "SELECT run_id, acquired_at "
                      "FROM scheduler_migration_lock WHERE id = 1")
    if rows and now - _num(rows[0].get("acquired_at")) <= _LOCK_STALE_S:
        return False
    try:  # stale or vanished: steal / retry once
        db.execute("DELETE FROM scheduler_migration_lock WHERE id = 1")
        db.execute(
            "INSERT INTO scheduler_migration_lock (id, run_id, acquired_at) "
            "VALUES (1, ?, ?)", (run_id, now))
        return True
    except Exception:  # noqa: BLE001 - fail closed, reported upstream
        return False


def _release_lock(db: Any, run_id: str) -> None:
    try:
        db.execute("DELETE FROM scheduler_migration_lock "
                   "WHERE id = 1 AND run_id = ?", (run_id,))
    except Exception as exc:  # noqa: BLE001 - stale-steal covers us
        _log.debug("migration lock release failed: %s", exc)


def _journal(db: Any, run_id: str, entry: dict[str, Any],
             snapshot: dict[str, Any], caveats: list[str],
             canonical_jobs: list[dict[str, Any]], now: float) -> None:
    db.execute(
        "INSERT OR REPLACE INTO scheduler_migration_journal "
        "(run_id, task_id, kind, action, outcome, class, reason, "
        "canonical_name, canonical_id, canonical_jobs, "
        "original_status, snapshot, caveats, created_at, "
        "rolled_back_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
        "?, ?, NULL)",
        (run_id, entry.get("task_id"), entry.get("kind"),
         entry.get("action", ""), entry.get("outcome", ""),
         entry.get("class", ""), entry.get("reason", ""),
         entry.get("canonical_name"),
         None if entry.get("canonical_id") is None
         else str(entry["canonical_id"]),
         json.dumps(canonical_jobs, default=str),
         entry.get("original_status", ""),
         json.dumps(snapshot, default=str),
         json.dumps(caveats), now))


def _mark_migrated(db: Any, task_id: str, kind: str, name: str,
                   job_id: Any, note: str = "") -> None:
    db.execute(_LEDGER_DDL)
    db.execute(
        "UPDATE scheduled_tasks SET status = ?, updated_at = ? "
        "WHERE task_id = ? AND status != ?",
        (MIGRATED_STATUS, time.time(), task_id, MIGRATED_STATUS))
    db.execute(
        "INSERT OR REPLACE INTO scheduler_migrations "
        "(task_id, kind, canonical_name, canonical_id, migrated_at, note) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (task_id, kind, name,
         None if job_id is None else str(job_id), time.time(), note))


def migration_journal(db: Any, *, run_id: str | None = None,
                      task_id: str | None = None,
                      limit: int = 200) -> list[dict[str, Any]]:
    """Read the migration journal (newest first).  ``[]`` when no
    migration has ever run on this store."""
    if db is None or not _table_exists(db, "scheduler_migration_journal"):
        return []
    sql = "SELECT * FROM scheduler_migration_journal"
    clauses, params = [], []
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    if task_id:
        clauses.append("task_id = ?")
        params.append(task_id)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    out = []
    for row in _rows(db, sql, tuple(params)):
        row = dict(row)
        for key in ("canonical_jobs", "snapshot", "caveats"):
            try:
                row[key] = json.loads(row.get(key) or "null")
            except (ValueError, TypeError):
                pass
        out.append(row)
    return out


# ── canonical-store inspection ───────────────────────────────────────

def _existing_canonical(scheduler: Any, name: str) -> dict[str, Any] | None:
    try:
        jobs = scheduler.list_jobs() or []
    except Exception as exc:  # noqa: BLE001 - caller treats as none
        _log.debug("migration list_jobs failed: %s", exc)
        return None
    for job in jobs:
        if isinstance(job, dict):
            if job.get("name") == name:
                return job
        elif getattr(job, "name", None) == name:
            return dict(getattr(job, "__dict__", {}) or {})
    return None


def _canonical_payload(db: Any, existing: dict[str, Any]) -> Any:
    """Payload of an existing canonical job, or None when unreadable.

    ``list_jobs()`` deliberately hides payloads, so a same-name job
    cannot be verified from the listing alone — that gap used to turn
    crash recovery into a permanent false conflict.  When the
    canonical store is in the same database (the production shape),
    read the payload row directly by id.
    """
    if existing.get("payload") is not None:
        return existing["payload"]
    job_id = existing.get("id")
    if db is None or job_id is None \
            or not _table_exists(db, "schedule_jobs"):
        return None
    rows = _rows(db, "SELECT payload FROM schedule_jobs WHERE id = ?",
                 (str(job_id),))
    return rows[0].get("payload") if rows else None


def _payloads_equal(want: dict[str, Any], have: Any) -> bool:
    if isinstance(have, dict):
        return have == want
    if isinstance(have, str):
        parsed, err = _json_obj(have)
        return err is None and parsed == want
    return False


def _specs_equal(existing: dict[str, Any], want_spec: str,
                 want_tz: str) -> bool:
    """Canonical spec equivalence, semantic where it matters.

    Cron compares by schedule identity (``MON`` == ``1``), RRULE by
    canonical body, one-shots by instant (stored detail is a float
    ts, declared form is ``at <iso>`` — text comparison could never
    match those, which broke already-detection for reminders).
    """
    have_spec = str(existing.get("spec") or "")
    have_kind = str(existing.get("kind") or "")
    have_tz = str(existing.get("timezone") or "")
    want = want_spec.strip()
    low = want.lower()
    try:
        if low.startswith("cron ") or have_kind == "cron":
            from .recurrence import cron_expressions_equivalent

            have_expr = have_spec[5:].strip() \
                if have_spec.lower().startswith("cron ") else have_spec
            have_expr = have_expr.split(" [")[0].strip()
            want_expr = want[5:].strip() if low.startswith("cron ") else want
            return (cron_expressions_equivalent(have_expr, want_expr)
                    and (not want_tz or not have_tz or have_tz == want_tz))
        if low.startswith("rrule ") or have_kind == "rrule":
            from .recurrence import rrule_expressions_equivalent

            have_body = have_spec[6:].strip() \
                if have_spec.lower().startswith("rrule ") else have_spec
            have_body = have_body.split(" [")[0].strip()
            want_body = want[6:].strip() if low.startswith("rrule ") else want
            return (rrule_expressions_equivalent(have_body, want_body)
                    and (not want_tz or not have_tz or have_tz == want_tz))
        if low.startswith("at ") or have_kind == "at":
            have_ts = _at_ts(have_spec, have_kind)
            want_ts = _at_ts(want, "at")
            return (have_ts is not None and want_ts is not None
                    and abs(have_ts - want_ts) < 1.0)
    except Exception:  # noqa: BLE001 - fall through to generic compare
        pass
    try:
        from .ensure import specs_equivalent

        return bool(specs_equivalent(
            existing.get("spec"), want_spec, kind_a=have_kind,
            timezone_a=have_tz, timezone_b=want_tz))
    except Exception:  # noqa: BLE001 - last resort: text compare
        return have_spec.strip() == want


# ── row loading (schema-tolerant) ────────────────────────────────────

def _load_rows(db: Any) -> list[dict[str, Any]]:
    """All legacy rows with their kind-table companions joined.

    Column-probed: older/partial legacy schemas (a ``cron_jobs``
    without ``next_run``, an ``event_hooks`` without ``conditions``)
    still load, with the missing fields absent from the snapshot
    rather than the whole migration failing on one SELECT.
    """
    task_cols = _columns(db, "scheduled_tasks")
    if not task_cols:
        return []
    selects = [f"t.{c} AS {c}" for c in task_cols]
    joins = []
    companions = (
        ("cron_jobs", "c", ("cron_expr", "next_run", "last_run",
                            "run_count", "max_runs", "goal_id")),
        ("reminders", "r", ("text", "due_at", "user_id",
                            "snooze_count", "completed_at")),
        ("event_hooks", "h", ("event_type", "conditions",
                              "trigger_count", "max_triggers")),
    )
    for table, alias, wanted in companions:
        cols = _columns(db, table)
        if not cols:
            continue
        joins.append(f"LEFT JOIN {table} {alias} "
                     f"ON {alias}.task_id = t.task_id")
        for col in wanted:
            if col in cols:
                prefix = {"c": "cron", "r": "reminder", "h": "hook"}[alias]
                selects.append(f"{alias}.{col} AS {prefix}_{col}")
    order = " ORDER BY t.created_at ASC" if "created_at" in task_cols else ""
    return _rows(db, "SELECT " + ", ".join(selects)
                 + " FROM scheduled_tasks t " + " ".join(joins) + order)


# ── planning one row ─────────────────────────────────────────────────

def _unmigrated(task_id: str, kind: str, action: str, status: str,
                cls: str, reason: str) -> dict[str, Any]:
    return {"task_id": task_id, "kind": kind, "action": action,
            "original_status": status, "outcome": "unmigrated",
            "class": cls, "reason": reason}


def _tool_payload(action: str, params: dict[str, Any],
                  caveats: list[str]) -> dict[str, Any] | None:
    mapping = _ACTION_TO_TOOL.get(action)
    if mapping is None:
        return None
    tool, fixed = mapping
    if fixed is not None and params:
        caveats.append(
            f"legacy parameters for {action!r} replaced by the "
            f"canonical {tool!r} fixed args (original preserved in "
            "the migration journal snapshot)")
    return {"tool": tool,
            "args": dict(params) if fixed is None else dict(fixed)}


def _plan_row(row: dict[str, Any], *, now: float) -> dict[str, Any]:
    """Plan one live row: a migration plan or an unmigrated verdict.

    Pure (no writes) so dry-run and real run share one truth.
    """
    task_id = str(row.get("task_id") or "")
    kind = str(row.get("task_type") or "?")
    action = str(row.get("action") or "")
    status = str(row.get("status") or "")
    params, params_err = _json_obj(row.get("parameters"))
    meta, meta_err = _json_obj(row.get("metadata"))
    caveats: list[str] = []

    if status in ("running", "quarantined"):
        return _unmigrated(
            task_id, kind, action, status, "in_flight_or_quarantined",
            f"legacy row is {status} — an in-flight/quarantined "
            "firing is not migrated mid-flight; it resolves or is "
            "recovered on the legacy store, then migrates")
    if status not in LIVE_STATUSES:
        return _unmigrated(
            task_id, kind, action, status, "unknown_status",
            f"legacy status {status!r} is not a live status the "
            "migration can honour — left in place, still listed")
    if params_err or meta_err:
        which = "parameters" if params_err else "metadata"
        return _unmigrated(
            task_id, kind, action, status, "corrupt_row",
            f"legacy {which} is corrupt ({params_err or meta_err}) — "
            "migrating would amputate the job; original preserved")
    if kind == "event_hook":
        return _unmigrated(
            task_id, kind, action, status,
            "event_hook_no_timed_twin",
            "event hooks have no timed equivalent on the canonical "
            "scheduler (they fire on data arrival, not on a clock; "
            f"event_type={row.get('hook_event_type')!r}, conditions/"
            "cooldown/max_triggers preserved in the journal "
            "snapshot) — left in place, still listed")
    if kind not in ("cron", "reminder", "one_time"):
        return _unmigrated(
            task_id, kind, action, status, "unknown_kind",
            f"unknown legacy task type {kind!r} — left in place")

    tz = str(meta.get("tz") or "").strip()
    if tz:
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, KeyError, ValueError):
            return _unmigrated(
                task_id, kind, action, status, "invalid_timezone",
                f"legacy timezone {tz!r} does not resolve — "
                "scheduling in a guessed zone would fire at the "
                "wrong wall time; left in place")
    missed = _policy(meta, "missed_fire_policy", _CANON_MISSED, "fire_now")
    overlap = _policy(meta, "overlap_policy", _CANON_OVERLAP, "concurrent")
    paused = status in ("paused", "parked")
    quiet = _quiet_window(meta)
    if meta.get("quiet_hours") and quiet is None:
        caveats.append("malformed legacy quiet_hours ignored "
                       "(original preserved in the journal snapshot)")

    # Policies with canonical twins.
    policies: dict[str, Any] = {
        "missed_fire_policy": missed,
        "overlap_policy": overlap,
        "timezone": tz,
        "run_timeout_s": max(0.0, _num(meta.get("timeout_s"))),
        "max_retries": max(0, int(_num(meta.get("max_attempts"), 1)) - 1),
        "retry_delay": max(5.0, _num(meta.get("retry_base_s"), 60.0)),
        "backoff": "exponential",
        "backoff_jitter": 0.25,   # legacy retry jitter factor ±25%
        "backoff_max_s": 24 * 3600.0,  # legacy retry cap
        "heavy": bool(meta.get("heavy"))
        or _num(meta.get("weight")) >= 1.0,
        "weight": _num(meta.get("weight")),
        "routine": False,
    }
    if policies["run_timeout_s"] > 0:
        caveats.append(
            "legacy timeout_s was a wall-clock cap; canonical "
            "run_timeout_s is a silence/progress window — a slow "
            "but progressing job is no longer abandoned for age")
    if policies["retry_delay"] < 10.0:
        caveats.append(
            "legacy retry_base_s below the canonical retry-delay "
            "floor; canonical floor applies")
    if meta.get("pause_on_failure"):
        caveats.append(
            "legacy pause_on_failure has no canonical twin "
            "(canonical retries/alerts instead of pausing)")
    if meta.get("missed_grace_s") is not None:
        caveats.append(
            "legacy missed_grace_s has no canonical twin "
            "(canonical grace is engine-wide)")
    if meta.get("resume_shift") is False:
        caveats.append(
            "legacy resume_shift=False has no canonical twin "
            "(canonical enable-missed policy governs resumption)")
    fail_count = int(_num(meta.get("fail_count")) or
                     _num(row.get("fail_count")))
    if fail_count > 0:
        caveats.append(
            f"legacy fail_count={fail_count} does not carry over; "
            "canonical retry budget starts fresh")

    skip_dates = meta.get("skip_dates") or []
    if skip_dates:
        if not isinstance(skip_dates, (list, tuple)) or not all(
                isinstance(d, str) and len(d) == 10
                for d in skip_dates):
            return _unmigrated(
                task_id, kind, action, status, "corrupt_row",
                "legacy skip_dates is malformed — refusing to drop "
                "exclusion dates silently; original preserved")
        policies["blackout_dates"] = sorted(set(skip_dates))
    jitter = _num(meta.get("jitter_s"))
    if jitter > 0:
        policies["start_jitter_s"] = jitter
        caveats.append(
            "legacy per-firing jitter_s becomes canonical "
            "start_jitter_s (first firing spread; later firings "
            "land on the nominal schedule)")

    extra_jobs: list[dict[str, Any]] = []
    name = spec = payload_kind = None
    payload: dict[str, Any] | None = None

    def _message_or_tool(text_fallback: str = ""):
        """(payload_kind, payload, name) for this row's action."""
        if action in ("send_reminder", ""):
            text = str(params.get("text") or text_fallback or "")
            if not text.strip():
                return None
            return ("message",
                    {"text": f"⏰ reminder: {text}",
                     "legacy_task_id": task_id},
                    "reminder: " + text.strip()[:48])
        tool_payload = _tool_payload(action, params, caveats)
        if tool_payload is None:
            return None
        return ("tool", tool_payload,
                _canonical_name_for(action, task_id, params))

    def _closure_verdict() -> dict[str, Any]:
        return _unmigrated(
            task_id, kind, action, status,
            "closure_action_no_tool_twin",
            f"action {action!r} has no canonical tool twin "
            "(in-process closure / unregistered handler; its state "
            "lived in the legacy process, not in the row) — left "
            "in place, still listed")

    if kind == "reminder":
        text = str(row.get("reminder_text") or params.get("text") or "")
        due = row.get("reminder_due_at")
        if due is None:
            return _unmigrated(
                task_id, kind, action, status, "missing_schedule",
                "reminder has no due_at — cannot schedule it")
        shaped = _message_or_tool(text)
        if shaped is None:
            return _closure_verdict() if action not in (
                "send_reminder", "") else _unmigrated(
                task_id, kind, action, status, "missing_schedule",
                "reminder has no text — cannot schedule it")
        payload_kind, payload, name = shaped
        if payload_kind == "message" and row.get("reminder_user_id"):
            payload["legacy_user_id"] = str(row["reminder_user_id"])
        due_ts = _num(due)
        if quiet:
            shifted = _quiet_shift(due_ts, quiet, tz)
            if shifted is not None:
                caveats.append(
                    "quiet-hours window honoured by shifting the "
                    f"due instant to the window end ({shifted:.0f})")
                due_ts = shifted
        verdict = _past_due_verdict(
            task_id, kind, action, status, due_ts, now, missed, meta,
            default_stale=6 * 3600)
        if verdict is not None:
            return verdict
        effective_due = due_ts if due_ts > now else now + 2.0
        if due_ts <= now:
            caveats.append(
                "reminder was already due; migrated to fire "
                "immediately (missed_fire_policy=fire_now), "
                f"original due {due_ts:.0f} in the journal snapshot")
        spec = _fmt_at(effective_due)
        # Nag re-fires expand to deterministic one-shots.
        nag_every = _num(meta.get("nag_every_s"))
        max_nags = int(_num(meta.get("max_nags")))
        nag_count = int(_num(meta.get("nag_count")))
        remaining_nags = max(0, max_nags - nag_count) if nag_every > 0 else 0
        if remaining_nags:
            expand = min(remaining_nags, _NAG_EXPANSION_CAP)
            for k in range(1, expand + 1):
                nag_payload = dict(payload)
                if payload_kind == "message":
                    nag_payload["legacy_nag"] = nag_count + k
                extra_jobs.append({
                    "name": f"{name} [{task_id} nag {nag_count + k}]",
                    "spec": _fmt_at(effective_due + k * nag_every),
                    "payload_kind": payload_kind,
                    "payload": nag_payload})
            caveats.append(
                f"nag re-fires expanded to {expand} one-shot job(s) "
                f"every {nag_every:g}s; acknowledging the first "
                "firing does not cancel the expanded nags (canonical "
                "has no ack-linked series)")
            if remaining_nags > expand:
                caveats.append(
                    f"{remaining_nags - expand} further nag(s) beyond "
                    f"the {_NAG_EXPANSION_CAP}-job expansion bound are "
                    "preserved in the journal snapshot only")
    elif kind == "one_time":
        run_at = meta.get("run_at")
        if run_at is None:
            return _unmigrated(
                task_id, kind, action, status, "missing_schedule",
                "one-time row has no run_at — cannot schedule it")
        shaped = _message_or_tool()
        if shaped is None:
            return _closure_verdict()
        payload_kind, payload, name = shaped
        due_ts = _num(run_at)
        if quiet:
            shifted = _quiet_shift(due_ts, quiet, tz)
            if shifted is not None:
                caveats.append(
                    "quiet-hours window honoured by shifting the "
                    f"due instant to the window end ({shifted:.0f})")
                due_ts = shifted
        verdict = _past_due_verdict(
            task_id, kind, action, status, due_ts, now, missed, meta,
            default_stale=3600)
        if verdict is not None:
            return verdict
        effective_due = due_ts if due_ts > now else now + 2.0
        if due_ts <= now:
            caveats.append(
                "one-time job was already due; migrated to fire "
                "immediately (missed_fire_policy=fire_now), "
                f"original run_at {due_ts:.0f} in the journal snapshot")
        spec = _fmt_at(effective_due)
    else:  # cron (incl. RRULE rows stored in cron_jobs)
        expr = str(row.get("cron_cron_expr") or "").strip()
        if not expr:
            return _unmigrated(
                task_id, kind, action, status, "missing_schedule",
                "cron row has no expression — cannot schedule it")
        shaped = _message_or_tool()
        if shaped is None:
            return _closure_verdict()
        payload_kind, payload, name = shaped
        is_rrule = str(meta.get("recurrence") or "").lower() == "rrule" \
            or expr.upper().startswith(("FREQ=", "RRULE:"))
        max_runs = row.get("cron_max_runs")
        run_count = int(_num(row.get("cron_run_count")))
        remaining = None
        if max_runs is not None:
            remaining = int(_num(max_runs)) - run_count
            if remaining <= 0:
                return _unmigrated(
                    task_id, kind, action, status, "exhausted",
                    f"max_runs={max_runs} already reached "
                    f"(run_count={run_count}) — nothing left to "
                    "migrate; row preserved as history-in-place")
        if row.get("cron_goal_id"):
            caveats.append(
                f"legacy goal_id {row['cron_goal_id']!r} link does "
                "not survive (preserved in the journal snapshot)")
        if run_count > 0:
            caveats.append(
                f"run history (run_count={run_count}) stays in the "
                "legacy task_runs table / journal snapshot; "
                "canonical history starts fresh")
        if quiet:
            caveats.append(
                "legacy quiet-hours window does not survive on a "
                "recurring job (canonical has blackout dates, not "
                "daily windows; window preserved in the journal)")
        next_run = row.get("cron_next_run")
        next_ts = _num(next_run) if next_run is not None else None
        if is_rrule:
            from .recurrence import (canonical_rrule_expression,
                                     parse_rrule)
            try:
                body = canonical_rrule_expression(expr)
                created = _num(row.get("created_at"), now)
                zone = ZoneInfo(tz) if tz else None
                rule = parse_rrule(
                    body, datetime.fromtimestamp(created, tz=zone))
                upcoming = rule.after(
                    datetime.fromtimestamp(now, tz=zone))
            except Exception as exc:  # noqa: BLE001 - named verdict
                return _unmigrated(
                    task_id, kind, action, status, "invalid_schedule",
                    f"RRULE {expr!r} does not parse: {exc}")
            if upcoming is None:
                return _unmigrated(
                    task_id, kind, action, status, "exhausted",
                    f"RRULE {expr!r} yields no future occurrences "
                    "(COUNT/UNTIL exhausted) — row preserved")
            if remaining is not None and "COUNT=" not in body:
                body = f"{body};COUNT={remaining}"
                caveats.append(
                    f"max_runs remaining ({remaining}) encoded as "
                    "RRULE COUNT on the migrated series")
            elif remaining is not None:
                caveats.append(
                    f"legacy max_runs={max_runs} (remaining "
                    f"{remaining}) does not survive alongside the "
                    "RRULE's own COUNT/UNTIL (preserved in journal)")
            caveats.append(
                "RRULE series re-anchors at migration time "
                "(canonical anchor is the job's creation); "
                "INTERVAL phase / COUNT consumption before "
                "migration are preserved in the journal snapshot")
            spec = f"rrule {body}"
        else:
            from .recurrence import validate_cron
            try:
                spec_expr = validate_cron(expr, tz).expression
            except Exception as exc:  # noqa: BLE001 - named verdict
                return _unmigrated(
                    task_id, kind, action, status, "invalid_schedule",
                    f"cron {expr!r} is not schedulable: {exc}")
            if remaining == 1:
                # One firing left: a one-shot at the next firing is
                # the lossless form of max_runs=run_count+1.
                due_ts = next_ts
                if due_ts is None:
                    from .recurrence import next_cron
                    due_ts = next_cron(
                        expr, datetime.fromtimestamp(now), tz)
                if due_ts <= now and missed != "fire_now":
                    return _unmigrated(
                        task_id, kind, action, status, "missed_skip",
                        "final max_runs firing is already due and "
                        f"missed_fire_policy={missed} — preserved, "
                        "not resurrected")
                effective = due_ts if due_ts > now else now + 2.0
                spec = _fmt_at(effective)
                caveats.append(
                    "max_runs had one run remaining; migrated as a "
                    "one-shot at the next firing instead of a "
                    "recurring cron job")
                policies.pop("blackout_dates", None)
                policies.pop("start_jitter_s", None)
            else:
                if remaining is not None:
                    caveats.append(
                        f"legacy max_runs={max_runs} (remaining "
                        f"{remaining}) does not survive (canonical "
                        "cron runs until removed; preserved in the "
                        "journal snapshot)")
                spec = f"cron {spec_expr}"
        # Overdue recurring firing owed under fire_now: catch-up job.
        if spec and not spec.startswith("at ") and next_ts is not None \
                and next_ts <= now and not paused:
            if missed == "fire_now":
                extra_jobs.append({
                    "name": f"{name} [{task_id} catch-up]",
                    "spec": _fmt_at(now + 2.0),
                    "payload_kind": payload_kind,
                    "payload": dict(payload)})
                caveats.append(
                    f"overdue firing (next_run {next_ts:.0f}) owed "
                    "under missed_fire_policy=fire_now migrated as "
                    "a catch-up one-shot")
            else:
                caveats.append(
                    f"overdue firing (next_run {next_ts:.0f}) "
                    f"dropped per missed_fire_policy={missed}; "
                    "series resumes on its own grid")

    return {
        "task_id": task_id, "kind": kind, "action": action,
        "original_status": status, "outcome": "plan",
        "name": name, "spec": spec, "payload_kind": payload_kind,
        "payload": payload, "policies": policies, "paused": paused,
        "extra_jobs": extra_jobs, "caveats": caveats,
    }


def _past_due_verdict(task_id: str, kind: str, action: str,
                      status: str, due_ts: float, now: float,
                      missed: str, meta: dict[str, Any], *,
                      default_stale: float) -> dict[str, Any] | None:
    """Unmigrated verdict for a past-due one-shot, or None to fire now.

    Mirrors legacy semantics: past ``stale_after_s`` the firing is
    missed regardless of policy; ``skip``/``next_only`` past the
    grace window drops it.  Either way the row is preserved and
    reported — never resurrected against its own policy, never
    silently dropped.
    """
    if due_ts > now or status in ("paused", "parked"):
        return None  # paused jobs migrate disabled at their due time
    lateness = now - due_ts
    stale = _num(meta.get("stale_after_s"), default_stale)
    if stale > 0 and lateness > stale:
        return _unmigrated(
            task_id, kind, action, status, "missed_skip",
            f"due {lateness:.0f}s ago, past stale_after_s={stale:g} "
            "— legacy semantics mark this missed; preserved for "
            "owner revival, not resurrected")
    grace = meta.get("missed_grace_s")
    grace_s = _num(grace, 300.0) if grace is not None else 300.0
    if missed != "fire_now" and lateness > grace_s:
        return _unmigrated(
            task_id, kind, action, status, "missed_skip",
            f"due {lateness:.0f}s ago and missed_fire_policy="
            f"{missed} — preserved, not resurrected")
    return None


# ── executing one plan ───────────────────────────────────────────────

def _disable(scheduler: Any, job_id: Any) -> bool:
    set_enabled = getattr(scheduler, "set_enabled", None)
    if not callable(set_enabled) or job_id is None:
        return False
    try:
        set_enabled(job_id, False)
        return True
    except Exception as exc:  # noqa: BLE001 - caller decides
        _log.warning("migration disable failed for %s: %s", job_id, exc)
        return False


def _remove(scheduler: Any, job_id: Any) -> bool:
    remove = getattr(scheduler, "remove", None)
    if not callable(remove) or job_id is None:
        return False
    try:
        return bool(remove(job_id))
    except Exception:  # noqa: BLE001
        return False


def _execute_plan(db: Any, scheduler: Any, plan: dict[str, Any],
                  *, dry_run: bool) -> dict[str, Any]:
    """Execute (or preview) one plan.  Returns the outcome entry with
    ``canonical_jobs`` (created/verified) for the journal."""
    task_id, kind = plan["task_id"], plan["kind"]
    name, spec = plan["name"], plan["spec"]
    payload_kind, payload = plan["payload_kind"], plan["payload"]
    caveats = list(plan["caveats"])
    base = {"task_id": task_id, "kind": kind, "action": plan["action"],
            "original_status": plan["original_status"]}

    existing = _existing_canonical(scheduler, name)
    if existing is not None:
        have_payload = _canonical_payload(db, existing)
        payload_same = None if have_payload is None else (
            _payloads_equal(payload, have_payload))
        spec_same = _specs_equal(
            existing, spec, str(plan["policies"].get("timezone") or ""))
        kind_same = str(existing.get("payload_kind") or "") == payload_kind
        want_blackout = set(plan["policies"].get("blackout_dates") or [])
        have_blackout = existing.get("blackout_dates")
        blackout_same = have_blackout is None or (
            set(have_blackout or []) == want_blackout)
        same = spec_same and kind_same and blackout_same and (
            payload_same is True
            or (payload_same is None and payload_kind == "tool"))
        if same:
            if payload_same is None:
                caveats.append(
                    "canonical payload not readable from this "
                    "store; already-detection verified name + "
                    "schedule + payload kind only")
            if not dry_run and plan["paused"] \
                    and existing.get("enabled", True):
                if _disable(scheduler, existing.get("id")):
                    caveats.append(
                        f"legacy status {plan['original_status']} "
                        "preserved as disabled on the canonical engine")
                else:
                    return {**base, "outcome": "unmigrated",
                            "class": "paused_preservation_failed",
                            "reason": "canonical job already exists "
                            "enabled and could not be disabled to "
                            "preserve the legacy pause — left "
                            "unmigrated rather than firing a paused job",
                            "caveats": caveats, "canonical_jobs": []}
            if not plan["paused"] and existing.get("enabled") is False:
                caveats.append(
                    "canonical job is currently disabled (owner "
                    "state preserved; migration does not re-enable)")
            return {**base, "outcome": "already",
                    "canonical_name": name,
                    "canonical_id": existing.get("id"),
                    "reason": f"canonical job {name!r} already exists "
                    "with the same schedule",
                    "caveats": caveats,
                    "canonical_jobs": [{
                        "id": existing.get("id"), "name": name,
                        "spec": spec, "payload_kind": payload_kind,
                        "payload": payload, "created": False}]}
        if kind == "reminder" and payload_kind == "message":
            # Same-text reminders are distinct jobs, not a collision:
            # disambiguate deterministically with the legacy id.
            alt = f"{name} [{task_id}]"
            alt_existing = _existing_canonical(scheduler, alt)
            if alt_existing is None:
                caveats.append(
                    f"reminder name {name!r} already taken by a "
                    f"different job; migrated as {alt!r}")
                name = alt
                existing = None
            else:
                alt_payload = _canonical_payload(db, alt_existing)
                if _specs_equal(alt_existing, spec, "") and (
                        alt_payload is None
                        or _payloads_equal(payload, alt_payload)):
                    return {**base, "outcome": "already",
                            "canonical_name": alt,
                            "canonical_id": alt_existing.get("id"),
                            "reason": f"canonical job {alt!r} already "
                            "exists with the same schedule",
                            "caveats": caveats,
                            "canonical_jobs": [{
                                "id": alt_existing.get("id"),
                                "name": alt, "spec": spec,
                                "payload_kind": payload_kind,
                                "payload": payload, "created": False}]}
                return {**base, "outcome": "unmigrated",
                        "class": "name_conflict",
                        "reason": f"canonical jobs {name!r} and "
                        f"{alt!r} already exist with different "
                        "schedules — refusing to overwrite",
                        "caveats": caveats, "canonical_jobs": []}
        else:
            diffs = [label for label, ok in (
                ("schedule", spec_same), ("payload kind", kind_same),
                ("payload", payload_same is not False),
                ("blackout dates", blackout_same)) if not ok]
            return {**base, "outcome": "unmigrated",
                    "class": "name_conflict",
                    "reason": f"canonical job {name!r} already exists "
                    f"with a different {'/'.join(diffs)} — refusing "
                    "to overwrite it; legacy row preserved",
                    "caveats": caveats, "canonical_jobs": []}

    if dry_run:
        return {**base, "outcome": "migrated", "canonical_name": name,
                "canonical_id": None, "dry_run": True,
                "extra_jobs": [e["name"] for e in plan["extra_jobs"]],
                "caveats": caveats, "canonical_jobs": []}

    created: list[dict[str, Any]] = []
    try:
        job = ensure_job(scheduler, name, spec, payload_kind, payload,
                         **plan["policies"])
    except Exception as exc:  # noqa: BLE001 - report, never drop
        _log.warning("legacy migration failed for %s: %s", task_id, exc)
        return {**base, "outcome": "unmigrated",
                "class": "canonical_refused",
                "reason": f"canonical add refused: "
                f"{type(exc).__name__}: {exc}",
                "caveats": caveats, "canonical_jobs": []}
    job_id = job.get("id") if isinstance(job, dict) else None
    created.append({"id": job_id, "name": name, "spec": spec,
                    "payload_kind": payload_kind, "payload": payload,
                    "created": True})
    # Extra jobs (nags / catch-up): deterministic names, never
    # overwrite a divergent pre-existing job.
    for extra in plan["extra_jobs"]:
        extra_existing = _existing_canonical(scheduler, extra["name"])
        if extra_existing is not None:
            extra_payload = _canonical_payload(db, extra_existing)
            if _specs_equal(extra_existing, extra["spec"], "") and (
                    extra_payload is None
                    or _payloads_equal(extra["payload"], extra_payload)):
                created.append({**extra, "id": extra_existing.get("id"),
                                "created": False})
            else:
                caveats.append(
                    f"extra job {extra['name']!r} already exists "
                    "with a different schedule — not overwritten")
            continue
        try:
            extra_job = ensure_job(
                scheduler, extra["name"], extra["spec"],
                extra["payload_kind"], extra["payload"],
                **{k: v for k, v in plan["policies"].items()
                   if k not in ("blackout_dates", "start_jitter_s")})
            created.append({
                **extra,
                "id": extra_job.get("id")
                if isinstance(extra_job, dict) else None,
                "created": True})
        except Exception as exc:  # noqa: BLE001 - named, not silent
            caveats.append(
                f"extra job {extra['name']!r} refused by canonical "
                f"engine: {type(exc).__name__}: {exc}")
    if plan["paused"]:
        failed = [c for c in created
                  if c["created"] and not _disable(scheduler, c["id"])]
        if failed:
            # Owner pause is sticky: a paused job that would come
            # back firing is worse than an unmigrated row.
            for entry in created:
                if entry["created"]:
                    _remove(scheduler, entry["id"])
            return {**base, "outcome": "unmigrated",
                    "class": "paused_preservation_failed",
                    "reason": "could not preserve legacy "
                    f"{plan['original_status']} state as disabled "
                    "on the canonical engine — created job(s) "
                    "removed, legacy row left unmigrated",
                    "caveats": caveats, "canonical_jobs": []}
        caveats.append(
            f"legacy status {plan['original_status']} preserved "
            "as disabled on the canonical engine")
    return {**base, "outcome": "migrated", "canonical_name": name,
            "canonical_id": job_id,
            "extra_jobs": [c["name"] for c in created[1:]],
            "caveats": caveats, "canonical_jobs": created}


# ── the migration ────────────────────────────────────────────────────

def migrate_legacy_jobs(db: Any, scheduler: Any, *,
                        dry_run: bool = False,
                        now: float | None = None) -> dict[str, Any]:
    """Move live legacy rows onto the canonical scheduler.

    ``scheduler`` is duck-typed (``list_jobs`` / ``ensure_job`` or
    ``add`` / ``remove`` / ``set_enabled`` — the canonical agent
    scheduler, or a test fake).  With ``dry_run`` nothing is written:
    the result previews exactly what a real run would do.
    """
    at = now if now is not None else time.time()
    run_id = None if dry_run else (
        f"mig-{int(at * 1000)}-{uuid.uuid4().hex[:8]}")
    result: dict[str, Any] = {
        "dry_run": bool(dry_run), "tables_present": False,
        "run_id": run_id, "journal_id": run_id,
        "live_rows": 0, "terminal_rows": 0, "already_migrated_rows": 0,
        "migrated": [], "already": [], "unmigrated": [], "caveats": [],
        "counts": {}, "classes": {},
    }
    if db is None:
        result["unmigrated"].append(
            {"task_id": "?", "kind": "?", "class": "row_error",
             "reason": "no database — nothing to migrate from"})
        result["counts"] = {"live": 0, "migrated": 0, "already": 0,
                            "unmigrated": 1, "reconciled": False}
        return result
    status = legacy_store_status(db)
    result["tables_present"] = bool(status.get("tables_present"))
    result["terminal_rows"] = int(status.get("terminal_rows") or 0)
    result["already_migrated_rows"] = int(status.get("migrated_rows") or 0)
    if not result["tables_present"]:
        result["counts"] = {"live": 0, "migrated": 0, "already": 0,
                            "unmigrated": 0, "reconciled": True}
        return result

    rows = _load_rows(db)
    live = [row for row in rows
            if str(row.get("status") or "") not in (
                *TERMINAL_STATUSES, MIGRATED_STATUS)]
    result["live_rows"] = len(live)

    locked = False
    if not dry_run:
        _ensure_tables(db)
        locked = not _acquire_lock(db, run_id, at)
    try:
        for row in live:
            task_id = str(row.get("task_id") or "")
            kind = str(row.get("task_type") or "?")
            if locked:
                entry = _unmigrated(
                    task_id, kind, str(row.get("action") or ""),
                    str(row.get("status") or ""), "migration_locked",
                    "another migration run holds the lock — this "
                    "run moved nothing; re-run after it finishes")
                entry.update(caveats=[], canonical_jobs=[])
            else:
                try:
                    plan = _plan_row(row, now=at)
                    entry = plan if plan["outcome"] == "unmigrated" \
                        else _execute_plan(db, scheduler, plan,
                                           dry_run=dry_run)
                    if entry["outcome"] == "unmigrated" \
                            and "caveats" not in entry:
                        entry.update(caveats=[], canonical_jobs=[])
                except Exception as exc:  # noqa: BLE001 - per-row fence
                    _log.warning("legacy migration row %s failed: %s",
                                 task_id, exc)
                    entry = _unmigrated(
                        task_id, kind, str(row.get("action") or ""),
                        str(row.get("status") or ""), "row_error",
                        f"migration error: {type(exc).__name__}: {exc}")
                    entry.update(caveats=[], canonical_jobs=[])
            caveats = entry.pop("caveats", [])
            canonical_jobs = entry.pop("canonical_jobs", [])
            for note in caveats:
                result["caveats"].append({"task_id": task_id,
                                          "note": note})
            if caveats:
                entry["caveats"] = caveats
            result[entry["outcome"]].append(entry)
            if not dry_run:
                # Journal + legacy mark + ledger in ONE transaction:
                # a crash cannot leave a row marked without its
                # snapshot, or journaled as migrated while still live.
                with db.transaction():
                    _journal(db, run_id, entry, row, caveats,
                             canonical_jobs, at)
                    if entry["outcome"] in ("migrated", "already"):
                        _mark_migrated(
                            db, task_id, kind,
                            entry.get("canonical_name") or task_id,
                            entry.get("canonical_id"),
                            note="; ".join(caveats))
    finally:
        if not dry_run and not locked:
            _release_lock(db, run_id)

    counts = {
        "live": result["live_rows"],
        "migrated": len(result["migrated"]),
        "already": len(result["already"]),
        "unmigrated": len(result["unmigrated"]),
        "terminal": result["terminal_rows"],
        "already_migrated_before": result["already_migrated_rows"],
        "migrated_with_caveats": sum(
            1 for e in result["migrated"] + result["already"]
            if e.get("caveats")),
        "caveats": len(result["caveats"]),
    }
    counts["reconciled"] = (
        counts["live"] == counts["migrated"] + counts["already"]
        + counts["unmigrated"])
    result["counts"] = counts
    result["classes"] = dict(Counter(
        e.get("class", "?") for e in result["unmigrated"]))
    if not dry_run:
        result["post_status"] = legacy_store_status(db)
    _log.info("legacy migration %s: live=%d migrated=%d already=%d "
              "unmigrated=%d reconciled=%s",
              run_id or "dry-run", counts["live"], counts["migrated"],
              counts["already"], counts["unmigrated"],
              counts["reconciled"])
    return result


# ── rollback ─────────────────────────────────────────────────────────

def rollback_legacy_migration(db: Any, scheduler: Any, *,
                              run_id: str | None = None,
                              task_id: str | None = None,
                              dry_run: bool = False,
                              force: bool = False,
                              now: float | None = None) -> dict[str, Any]:
    """Reverse a migration run (latest run when neither id is given).

    Canonical jobs the run *created* are removed; ``already`` jobs
    (pre-existing) are never removed — only the legacy row's status
    is restored.  A created job that has diverged from what the
    migration made (spec/payload changed by the owner since) is
    refused by name unless ``force=True``.  Idempotent: rolled-back
    entries are skipped, so a second rollback is a no-op report.
    """
    at = now if now is not None else time.time()
    result: dict[str, Any] = {
        "dry_run": bool(dry_run), "run_id": run_id,
        "rolled_back": [], "refused": [], "counts": {},
    }
    if db is None or not _table_exists(db, "scheduler_migration_journal"):
        result["counts"] = {"entries": 0, "rolled_back": 0,
                            "refused": 0, "reconciled": True}
        result["note"] = "no migration journal on this store"
        return result
    if run_id is None and task_id is None:
        rows = _rows(db, "SELECT run_id FROM scheduler_migration_journal "
                          "ORDER BY id DESC LIMIT 1")
        run_id = rows[0]["run_id"] if rows else None
        result["run_id"] = run_id
    entries = migration_journal(db, run_id=run_id, task_id=task_id,
                                limit=100000)
    entries = [e for e in entries
               if e.get("outcome") in ("migrated", "already")
               and not e.get("rolled_back_at")]
    entries.reverse()  # undo in reverse creation order
    for entry in entries:
        tid = entry["task_id"]
        created = [c for c in (entry.get("canonical_jobs") or [])
                   if isinstance(c, dict) and c.get("created")]
        refusal = None
        if created and scheduler is None:
            refusal = "no canonical scheduler supplied to remove " \
                      "the created job(s) from"
        diverged = []
        if refusal is None and not force:
            for job in created:
                current = _existing_canonical(scheduler, job["name"])
                if current is None:
                    continue  # already gone: nothing to remove
                have_payload = _canonical_payload(db, current)
                if not _specs_equal(current, job.get("spec") or "", "") \
                        or (have_payload is not None
                            and not _payloads_equal(
                                job.get("payload") or {}, have_payload)):
                    diverged.append(job["name"])
            if diverged:
                refusal = ("canonical job(s) diverged since "
                           f"migration: {', '.join(diverged)} — "
                           "refusing to remove owner-edited jobs "
                           "(force=True overrides)")
        if refusal:
            result["refused"].append({"task_id": tid, "reason": refusal})
            continue
        if dry_run:
            result["rolled_back"].append(
                {"task_id": tid, "dry_run": True,
                 "would_remove": [c["name"] for c in created],
                 "restore_status": entry.get("original_status")})
            continue
        removed, failed = [], []
        for job in created:
            current = _existing_canonical(scheduler, job["name"])
            if current is None:
                continue
            if _remove(scheduler, current.get("id")):
                removed.append(job["name"])
            else:
                failed.append(job["name"])
        if failed:
            result["refused"].append({
                "task_id": tid,
                "reason": f"canonical remove failed for "
                f"{', '.join(failed)} — legacy row left migrated"})
            continue
        with db.transaction():
            db.execute(
                "UPDATE scheduled_tasks SET status = ?, updated_at = ? "
                "WHERE task_id = ? AND status = ?",
                (entry.get("original_status") or "pending", at, tid,
                 MIGRATED_STATUS))
            if _table_exists(db, "scheduler_migrations"):
                db.execute("DELETE FROM scheduler_migrations "
                           "WHERE task_id = ?", (tid,))
            db.execute(
                "UPDATE scheduler_migration_journal "
                "SET rolled_back_at = ? WHERE id = ?", (at, entry["id"]))
        result["rolled_back"].append(
            {"task_id": tid, "removed": removed,
             "restored_status": entry.get("original_status")})
    result["counts"] = {
        "entries": len(entries),
        "rolled_back": len(result["rolled_back"]),
        "refused": len(result["refused"]),
        "reconciled": len(entries) == len(result["rolled_back"])
        + len(result["refused"]),
    }
    return result


# ── deletion readiness ───────────────────────────────────────────────

def deletion_readiness(db: Any = None, *,
                       production_imports: int | None = None,
                       test_imports: int | None = None) -> dict[str, Any]:
    """Can ``nomorals.scheduler.scheduler`` be deleted yet?

    Evidence-based and fail-closed: import counts come from a source
    audit supplied by the caller (this module does not scan the tree
    at runtime and pretend that is proof); unknown counts are
    blockers, not zeroes.  Live-row evidence comes from the store
    when ``db`` is given.  Deletable only when every gate is proven
    clear — see PARITY.md for the wave-15 audit numbers.
    """
    blockers: list[str] = []
    if production_imports is None:
        blockers.append("production import count not audited")
    elif production_imports > 0:
        blockers.append(
            f"{production_imports} production import site(s) remain")
    if test_imports is None:
        blockers.append("test import count not audited")
    elif test_imports > 0:
        blockers.append(
            f"{test_imports} test file(s) still import the legacy "
            "module (incl. CronParser surface)")
    status = legacy_store_status(db) if db is not None else None
    if status is None:
        blockers.append("no store supplied — live legacy rows on "
                        "owner machines unproven")
    elif status["live_rows"] > 0:
        blockers.append(
            f"{status['live_rows']} live legacy row(s) in this store "
            f"({status['live_by_kind']}) — migrate or explicitly "
            "accept each unmigratable row first")
    return {
        "deletable_now": not blockers,
        "blockers": blockers,
        "store_status": status,
        "production_imports": production_imports,
        "test_imports": test_imports,
    }


# ── wave 20: legacy deletion gate ────────────────────────────────────
#
# Physically deleting ``nomorals/scheduler/scheduler.py`` is gated on
# per-owner-machine proof that no live legacy row remains anywhere
# that machine stores data.  Wave 15/16 proved zero imports; this is
# the runtime-data half.  The gate is deliberately boring and
# fail-closed:
#
# * ``scan_legacy_gate`` opens every database under ``$NM_HOME/data``
#   plus the configured storage path when it points elsewhere
#   (wave 81: ``NM_DB_PATH`` env > ``$NM_HOME/.env`` >
#   ``config.toml`` ``storage.path``; a custom path that is
#   missing/unreadable-config is a named blocker, never skipped)
#   read-only (``mode=ro`` + ``query_only``; the write adapter raises)
#   and never creates, checkpoints, or mutates anything.  A database
#   it cannot read, a schema it cannot interpret, an orphan companion
#   row, a migrated row with no ledger provenance — all are named
#   blockers, never skipped and never read as zero.
# * Live rows are classified by the *same* planner the migration
#   uses (dry-run integration): would-migrate / already-canonical /
#   unmigratable-with-class.  Any live row blocks deletion, even a
#   migratable one — migrate first, then re-prove.
# * ``make_legacy_gate_proof`` freezes a scan into a record (machine
#   label, timestamp, counts, per-db legacy-content fingerprint,
#   scanner version, verdict + named blockers) sealed with a digest
#   over its own contents, so later edits are detectable.
# * ``verify_legacy_gate_proof`` re-checks the digest, freshness, and
#   — by re-scanning — that the fingerprint/counts/verdict still
#   describe the machine.  A proof is evidence about one machine at
#   one moment, not a permanent licence.
# * Owner override is unlimited but never silent: forcing requires a
#   written reason, the original blockers stay in the record, and the
#   verdict is labelled ``ready_owner_forced``, never plain ``ready``.

#: Bump when scanner semantics change; proofs name the version that
#: produced them and verification flags a version drift by name.
# Wave 81: gate scope consults the configured storage path
# (NM_DB_PATH / .env / config.toml storage.path), not only
# <home>/data — semantics change, version bumped.
LEGACY_GATE_SCANNER_VERSION = "wave81-1"

#: Every table the legacy engine / migration owns.  The fingerprint
#: covers exactly these (schema + rows); unrelated canonical writes
#: do not stale a proof, any legacy-row change does.
LEGACY_GATE_TABLES = (
    "scheduled_tasks", "cron_jobs", "reminders", "event_hooks",
    "task_runs", "scheduler_migrations",
    "scheduler_migration_journal", "scheduler_migration_lock",
)

#: Companion tables whose rows are owed work when orphaned (a hook /
#: cron / reminder row with no parent task is state the census over
#: ``scheduled_tasks`` alone would hide).  ``task_runs`` is history.
_ORPHAN_COMPANIONS = ("cron_jobs", "reminders", "event_hooks")

#: Columns without which a ``scheduled_tasks`` row cannot be honestly
#: classified.  A partial schema is unknown, and unknown blocks.
_GATE_REQUIRED_COLUMNS = ("task_id", "task_type", "action", "status",
                          "parameters", "metadata")

_DB_SUFFIXES = (".db", ".sqlite", ".sqlite3")

#: Default proof freshness window for verification (owner-overridable,
#: ``max_age_s=0`` means unlimited — labelled in the result).
LEGACY_GATE_DEFAULT_MAX_AGE_S = 7 * 86400.0


def legacy_gate_home(home: Any = None) -> Path:
    """Resolve the data home: explicit > ``$NM_HOME`` > ``~/.nomorals``.

    Never creates anything — a missing home is evidence to report,
    not a directory to conjure into existence during a scan.
    """
    raw = str(home).strip() if home else ""
    if not raw:
        raw = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(raw).expanduser()


def _configured_db_path(root: Path,
                        ) -> tuple[Path | None, str | None, str]:
    """(path, problem, source) for the configured storage DB.

    Wave 81 gate-scope consult: the canonical store is
    ``storage.path`` (default ``data/nomorals.db``), overridable
    via ``NM_DB_PATH`` / ``$NM_HOME/.env`` / ``config.toml`` —
    a custom path outside ``<home>/data`` (or with a nonstandard
    suffix) was invisible to the gate, so live legacy rows there
    could read as proven-gone.  Precedence mirrors
    ``core.config.load_settings`` (env, incl. .env, over TOML)
    without importing the config stack into the scanner.
    ``path`` is None only when nothing custom is configured
    (the default lives in the data-dir sweep); an unreadable
    config is a named problem, never silently defaulted."""
    raw = (os.environ.get("NM_DB_PATH") or "").strip()
    source = "env NM_DB_PATH"
    if not raw:
        env_file = root / ".env"
        try:
            if env_file.is_file():
                for line in env_file.read_text(
                        errors="replace").splitlines():
                    line = line.strip()
                    if line.startswith("NM_DB_PATH="):
                        raw = line.split("=", 1)[1].strip().strip(
                            "\"'")
                        source = ".env NM_DB_PATH"
        except OSError as exc:
            return None, f".env unreadable ({exc}) — configured " \
                         "storage path unknown", ".env"
    if not raw:
        config = root / "config.toml"
        if config.is_file():
            try:
                import tomllib
                data = tomllib.loads(config.read_text())
            except Exception as exc:  # noqa: BLE001 - unknown blocks
                return None, (f"config.toml unreadable "
                              f"({type(exc).__name__}: {exc}) — "
                              "configured storage path unknown"), \
                    "config.toml"
            storage = data.get("storage") if isinstance(
                data, dict) else None
            if isinstance(storage, dict) and \
                    str(storage.get("path") or "").strip():
                raw = str(storage["path"]).strip()
                source = "config.toml storage.path"
    if not raw:
        return None, None, ""
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = root / path
    return path, None, source


def discover_legacy_dbs(home: Any = None) -> tuple[Path, list[Path], str | None]:
    """``(home, db_paths, problem)`` for the gate's database scope.

    Scope: every ``*.db``/``*.sqlite``/``*.sqlite3`` under
    ``<home>/data`` plus the configured storage path
    (:func:`_configured_db_path`) when it points elsewhere.
    ``problem`` is a named blocker string when the data directory
    is missing/unreadable or a configured custom DB is missing
    (unknown ≠ empty); an existing empty data directory with no
    custom path is a proven zero and returns no problem."""
    root = legacy_gate_home(home)
    data = root / "data"
    problems: list[str] = []
    paths: list[Path] = []
    if not data.is_dir():
        problems.append(
            f"data directory {data} does not exist — cannot prove "
            "this is the right NM_HOME or that no legacy rows live "
            "elsewhere on this machine")
    else:
        try:
            paths = sorted(
                p for p in data.iterdir()
                if p.is_file() and p.suffix.lower() in _DB_SUFFIXES)
        except OSError as exc:
            problems.append(f"data directory {data} unreadable: {exc}")
    configured, cfg_problem, cfg_source = _configured_db_path(root)
    if cfg_problem:
        problems.append(cfg_problem)
    elif configured is not None:
        known = {str(p) for p in paths}
        try:
            known |= {str(p.resolve()) for p in paths}
            resolved = str(configured.resolve())
        except OSError:
            resolved = str(configured)
        if str(configured) not in known and resolved not in known:
            if configured.is_file():
                paths.append(configured)
            else:
                problems.append(
                    f"configured storage path {configured} "
                    f"({cfg_source}) does not exist — cannot "
                    "prove no legacy rows live there")
    return root, paths, "; ".join(problems) or None

class _ReadOnlyDb:
    """Duck-typed ``Database`` twin over a read-only sqlite connection.

    Lets the migration planner / dry-run run against a scanned file
    with a hard guarantee: any write attempt raises instead of
    landing.  ``query``/``query_one`` mirror the storage layer's
    dict-row shape.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        cur = self._conn.execute(sql, tuple(params))
        cols = [d[0] for d in cur.description or []]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    def query_one(self, sql: str,
                  params: tuple = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def execute(self, *_a: Any, **_kw: Any) -> Any:
        raise PermissionError(
            "legacy gate scan is read-only — write attempted")

    def transaction(self) -> Any:
        raise PermissionError(
            "legacy gate scan is read-only — transaction attempted")


class _CanonicalListing:
    """``list_jobs`` twin reading ``schedule_jobs`` from the same file,
    so dry-run already/conflict detection sees the real canonical
    store without constructing (or writing through) a scheduler."""

    def __init__(self, db: _ReadOnlyDb) -> None:
        self._db = db

    def list_jobs(self) -> list[dict[str, Any]]:
        if not _table_exists(self._db, "schedule_jobs"):
            return []
        cols = _columns(self._db, "schedule_jobs")
        wanted = [c for c in ("id", "name", "spec", "kind",
                              "payload_kind", "enabled", "timezone",
                              "blackout_dates", "payload")
                  if c in cols]
        if "name" not in wanted:
            return []
        jobs = _rows(self._db,
                     "SELECT " + ", ".join(wanted) + " FROM schedule_jobs")
        for job in jobs:
            raw = job.get("blackout_dates")
            if isinstance(raw, str):
                try:
                    job["blackout_dates"] = json.loads(raw)
                except ValueError:
                    job["blackout_dates"] = None  # unknown: planner decides
            if "enabled" in job and job["enabled"] is not None:
                job["enabled"] = bool(job["enabled"])
        return jobs


def _canon_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__bytes_hex__": value.hex()}
    if isinstance(value, float):
        return repr(value)  # exact, no json rounding drift
    return value


def _legacy_fingerprint(db: _ReadOnlyDb,
                        tables: dict[str, list[str]]) -> str:
    """SHA-256 over legacy schema + every legacy row (order-free).

    Scoped to legacy content on purpose: the daemon writing canonical
    jobs must not stale a proof, but any legacy row appearing,
    vanishing, or changing status must.
    """
    payload: dict[str, Any] = {}
    for table in LEGACY_GATE_TABLES:
        cols = tables.get(table)
        if cols is None:
            payload[table] = None
            continue
        rows = _rows(db, f"SELECT * FROM {table}")
        canon = sorted(
            json.dumps({k: _canon_value(v) for k, v in row.items()},
                       sort_keys=True, default=str)
            for row in rows)
        payload[table] = {"columns": cols, "rows": canon}
    blob = json.dumps(payload, sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()


def _file_sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _scan_one_db(path: Path, *, now: float) -> dict[str, Any]:
    """Read-only census + dry-run classification of one database file."""
    entry: dict[str, Any] = {
        "path": str(path), "name": path.name, "readable": False,
        "tables_present": [], "legacy_tables_present": False,
        "counts": {"live": 0, "would_migrate": 0, "already_canonical": 0,
                   "unmigratable": 0, "migrated": 0, "terminal": 0,
                   "orphan_companions": 0, "migrated_without_ledger": 0},
        "by_status": {}, "by_kind": {}, "unmigratable": [],
        "would_migrate": [], "already_canonical": [], "blockers": [],
        "notes": [], "fingerprint": None, "file_sha256": None,
        "size_bytes": None, "reconciled": False,
    }
    try:
        entry["size_bytes"] = path.stat().st_size
    except OSError as exc:
        entry["blockers"].append(
            {"class": "db_unreadable",
             "reason": f"{path}: cannot stat ({exc}) — unknown, blocked"})
        return entry
    entry["file_sha256"] = _file_sha256(path)
    uri = "file:" + _url_quote(str(path)) + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        entry["blockers"].append(
            {"class": "db_unreadable",
             "reason": f"{path}: cannot open read-only ({exc})"})
        return entry
    try:
        conn.execute("PRAGMA query_only = ON")
        db = _ReadOnlyDb(conn)
        try:
            all_tables = [str(r["name"]) for r in db.query(
                "SELECT name FROM sqlite_master WHERE type='table'")]
        except sqlite3.Error as exc:
            entry["blockers"].append(
                {"class": "db_unreadable",
                 "reason": f"{path}: not a readable SQLite database "
                           f"({exc}) — its contents are unknown, blocked"})
            return entry
        entry["readable"] = True
        tables = {t: _columns(db, t) for t in LEGACY_GATE_TABLES
                  if t in all_tables}
        entry["tables_present"] = sorted(tables)
        entry["legacy_tables_present"] = bool(tables)
        entry["fingerprint"] = _legacy_fingerprint(db, tables)
        if not tables:
            entry["reconciled"] = True
            entry["notes"].append("no legacy tables in this database")
            return entry

        counts = entry["counts"]
        # Orphan companions: owed-work rows the task census cannot see.
        task_ids: set[str] = set()
        if "scheduled_tasks" in tables and \
                "task_id" in tables["scheduled_tasks"]:
            task_ids = {str(r["task_id"]) for r in _rows(
                db, "SELECT task_id FROM scheduled_tasks")}
            dupes = [r for r in _rows(
                db, "SELECT task_id, COUNT(*) AS n FROM scheduled_tasks "
                    "GROUP BY task_id HAVING n > 1")]
            for dupe in dupes:
                entry["blockers"].append(
                    {"class": "duplicate_task_id",
                     "task_id": str(dupe.get("task_id")),
                     "reason": f"{path.name}: task_id "
                               f"{dupe.get('task_id')!r} appears "
                               f"{dupe.get('n')} times — exactly-once "
                               "migration cannot be proven over "
                               "duplicate identities"})
        for table in _ORPHAN_COMPANIONS:
            if table not in tables or "task_id" not in tables[table]:
                if table in tables:
                    entry["blockers"].append(
                        {"class": "schema_unknown",
                         "reason": f"{path.name}: {table} has no "
                                   "task_id column — cannot prove its "
                                   "rows are parented"})
                continue
            orphans = [str(r["task_id"]) for r in _rows(
                db, f"SELECT task_id FROM {table}")
                if str(r["task_id"]) not in task_ids]
            if orphans:
                counts["orphan_companions"] += len(orphans)
                entry["blockers"].append(
                    {"class": "orphan_companion_rows",
                     "reason": f"{path.name}: {len(orphans)} {table} "
                               f"row(s) have no scheduled_tasks parent "
                               f"({', '.join(sorted(orphans)[:10])}) — "
                               "owed work the task census cannot see"})

        if "scheduled_tasks" not in tables:
            if any(t in tables for t in _ORPHAN_COMPANIONS):
                entry["blockers"].append(
                    {"class": "schema_unknown",
                     "reason": f"{path.name}: companion legacy tables "
                               "present without scheduled_tasks — "
                               "cannot census live rows"})
            entry["reconciled"] = not entry["blockers"]
            return entry

        missing = [c for c in _GATE_REQUIRED_COLUMNS
                   if c not in tables["scheduled_tasks"]]
        status = legacy_store_status(db)
        entry["by_status"] = status["by_status"]
        entry["by_kind"] = status["live_by_kind"]
        counts["live"] = int(status["live_rows"])
        counts["migrated"] = int(status["migrated_rows"])
        counts["terminal"] = int(status["terminal_rows"])
        if missing:
            entry["blockers"].append(
                {"class": "schema_unknown",
                 "reason": f"{path.name}: scheduled_tasks is missing "
                           f"column(s) {', '.join(missing)} — rows "
                           "cannot be honestly classified"})
            return entry

        # Migrated status alone is not provenance: the migration
        # writes ledger + mark in one transaction, so a migrated row
        # with no ledger entry was flipped by something else and its
        # canonical twin is unproven.
        if counts["migrated"]:
            ledger_ids: set[str] = set()
            if "scheduler_migrations" in tables and \
                    "task_id" in tables["scheduler_migrations"]:
                ledger_ids = {str(r["task_id"]) for r in _rows(
                    db, "SELECT task_id FROM scheduler_migrations")}
            migrated_ids = {str(r["task_id"]) for r in _rows(
                db, "SELECT task_id FROM scheduled_tasks "
                    "WHERE status = ?", (MIGRATED_STATUS,))}
            unproven = sorted(migrated_ids - ledger_ids)
            if unproven:
                counts["migrated_without_ledger"] = len(unproven)
                entry["blockers"].append(
                    {"class": "migrated_without_ledger",
                     "reason": f"{path.name}: {len(unproven)} row(s) "
                               f"marked migrated with no "
                               f"scheduler_migrations ledger entry "
                               f"({', '.join(unproven[:10])}) — "
                               "canonical twin unproven"})

        if "scheduler_migration_lock" in tables:
            locks = _rows(db, "SELECT run_id, acquired_at "
                              "FROM scheduler_migration_lock")
            for lock in locks:
                age = now - _num(lock.get("acquired_at"))
                entry["notes"].append(
                    f"migration lock row present (run "
                    f"{lock.get('run_id')!r}, age {age:.0f}s"
                    + (", stale — stealable" if age > _LOCK_STALE_S
                       else ", fresh — a migration may be running")
                    + ")")

        # Dry-run integration: the real planner, read-only, so the
        # gate shows exactly what `nm schedule migrate` would move,
        # what is already canonical, and what cannot move (named).
        if counts["live"]:
            try:
                dry = migrate_legacy_jobs(
                    db, _CanonicalListing(db), dry_run=True, now=now)
            except Exception as exc:  # noqa: BLE001 - named blocker
                entry["blockers"].append(
                    {"class": "dry_run_failed",
                     "reason": f"{path.name}: migration dry-run "
                               f"failed ({type(exc).__name__}: {exc}) "
                               "— live rows unclassified, blocked"})
                return entry
            counts["would_migrate"] = len(dry["migrated"])
            counts["already_canonical"] = len(dry["already"])
            counts["unmigratable"] = len(dry["unmigrated"])
            entry["would_migrate"] = [
                {"task_id": e.get("task_id"), "kind": e.get("kind"),
                 "canonical_name": e.get("canonical_name"),
                 "extra_jobs": e.get("extra_jobs") or [],
                 "caveats": e.get("caveats") or []}
                for e in dry["migrated"]]
            entry["already_canonical"] = [
                {"task_id": e.get("task_id"), "kind": e.get("kind"),
                 "canonical_name": e.get("canonical_name"),
                 "reason": e.get("reason")}
                for e in dry["already"]]
            entry["unmigratable"] = [
                {"task_id": e.get("task_id"), "kind": e.get("kind"),
                 "class": e.get("class"), "reason": e.get("reason")}
                for e in dry["unmigrated"]]
            entry["reconciled"] = bool(
                dry.get("counts", {}).get("reconciled"))
            if not entry["reconciled"]:
                entry["blockers"].append(
                    {"class": "counts_unreconciled",
                     "reason": f"{path.name}: live rows do not "
                               "reconcile with dry-run outcomes "
                               f"({dry.get('counts')})"})
        else:
            entry["reconciled"] = True
        return entry
    finally:
        conn.close()


def scan_legacy_gate(home: Any = None, *,
                     db_paths: Any = None,
                     now: float | None = None) -> dict[str, Any]:
    """Read-only deletion-gate scan of one machine's data home.

    Scans every ``*.db``/``*.sqlite``/``*.sqlite3`` under
    ``<home>/data`` plus the configured storage path when custom
    (``NM_DB_PATH`` / ``.env`` / ``config.toml`` ``storage.path``,
    wave 81), (``home``: explicit > ``$NM_HOME`` >
    ``~/.nomorals``), or exactly ``db_paths`` when given.  Writes
    nothing, creates nothing.  Verdict ``ready`` only when every
    scanned database is readable, reconciled, and free of live /
    orphan / unproven rows; anything unknown is a named blocker.
    """
    at = now if now is not None else time.time()
    blockers: list[dict[str, Any]] = []
    if db_paths is not None:
        root = legacy_gate_home(home)
        paths = [Path(p).expanduser() for p in db_paths]
        if not paths:
            blockers.append(
                {"class": "no_databases_named",
                 "reason": "explicit db_paths was empty — nothing "
                           "was proven"})
    else:
        root, paths, problem = discover_legacy_dbs(home)
        if problem:
            blockers.append({"class": "data_dir_unknown",
                             "reason": problem})
    configured_path, _cfg_problem, configured_source = \
        (None, None, "") if db_paths is not None else \
        _configured_db_path(root)
    dbs = [_scan_one_db(p, now=at) for p in paths]
    for entry in dbs:
        blockers.extend(entry["blockers"])
        live = entry["counts"]["live"]
        if live:
            blockers.append(
                {"class": "live_rows_remain", "db": entry["name"],
                 "reason": f"{entry['name']}: {live} live legacy "
                           f"row(s) remain "
                           f"({entry['counts']['would_migrate']} would "
                           f"migrate, "
                           f"{entry['counts']['already_canonical']} "
                           f"already canonical awaiting mark, "
                           f"{entry['counts']['unmigratable']} "
                           "unmigratable) — run `nm schedule migrate`, "
                           "resolve each unmigratable row by name, "
                           "then re-scan"})
            for row in entry["unmigratable"]:
                blockers.append(
                    {"class": row.get("class") or "unmigratable",
                     "db": entry["name"],
                     "task_id": row.get("task_id"),
                     "reason": f"{entry['name']}: {row.get('task_id')} "
                               f"({row.get('kind')}): {row.get('reason')}"})
    totals = {"dbs_scanned": len(dbs),
              "dbs_with_legacy_tables": sum(
                  1 for d in dbs if d["legacy_tables_present"]),
              "dbs_unreadable": sum(1 for d in dbs if not d["readable"])}
    for key in ("live", "would_migrate", "already_canonical",
                "unmigratable", "migrated", "terminal",
                "orphan_companions", "migrated_without_ledger"):
        totals[key] = sum(d["counts"][key] for d in dbs)
    fingerprint = hashlib.sha256(json.dumps(
        {d["path"]: d["fingerprint"] for d in dbs},
        sort_keys=True).encode()).hexdigest()
    return {
        "scanner_version": LEGACY_GATE_SCANNER_VERSION,
        "scanned_at": at,
        "scanned_at_iso": datetime.fromtimestamp(
            at, tz=timezone.utc).isoformat(),
        "home": str(root),
        "explicit_db_paths": db_paths is not None,
        "configured_db_path": (str(configured_path)
                               if configured_path else None),
        "configured_db_source": configured_source or None,
        "dbs": dbs,
        "totals": totals,
        "blockers": blockers,
        "fingerprint": fingerprint,
        "verdict": "ready" if not blockers else "blocked",
        "read_only": True,
    }


def _proof_digest(proof: dict[str, Any]) -> str:
    body = {k: v for k, v in proof.items() if k != "proof_digest"}
    return hashlib.sha256(json.dumps(
        body, sort_keys=True, default=str).encode()).hexdigest()


def make_legacy_gate_proof(scan: dict[str, Any], *,
                           machine_label: str | None = None,
                           owner_force_reason: str | None = None,
                           now: float | None = None) -> dict[str, Any]:
    """Freeze a scan into a digest-sealed proof record.

    ``owner_force_reason`` is the unlimited owner override: it must
    be a non-empty written reason, it never edits the blockers or the
    scan verdict, and the effective verdict is labelled
    ``ready_owner_forced`` so no reader can mistake it for a clean
    proof.  Forcing a clean scan is recorded too (labelled, with
    zero blockers overridden).
    """
    at = now if now is not None else float(scan.get("scanned_at")
                                           or time.time())
    label = (machine_label or "").strip() \
        or (os.environ.get("NM_MACHINE_LABEL") or "").strip() \
        or socket.gethostname() or "unknown-machine"
    forced = owner_force_reason is not None
    if forced and not str(owner_force_reason).strip():
        raise ValueError(
            "owner force requires a written reason — an unlabelled "
            "override is exactly what this gate exists to prevent")
    proof: dict[str, Any] = {
        "schema": "nomorals.legacy_gate_proof/1",
        "scanner_version": scan.get("scanner_version"),
        "machine_label": label,
        "created_at": at,
        "created_at_iso": datetime.fromtimestamp(
            at, tz=timezone.utc).isoformat(),
        "home": scan.get("home"),
        "explicit_db_paths": bool(scan.get("explicit_db_paths")),
        "configured_db_path": scan.get("configured_db_path"),
        "configured_db_source": scan.get("configured_db_source"),
        "fingerprint": scan.get("fingerprint"),
        "totals": scan.get("totals"),
        "verdict": scan.get("verdict"),
        "blockers": scan.get("blockers") or [],
        "dbs": [{
            "path": d.get("path"), "name": d.get("name"),
            "readable": d.get("readable"),
            "tables_present": d.get("tables_present"),
            "counts": d.get("counts"),
            "fingerprint": d.get("fingerprint"),
            "file_sha256": d.get("file_sha256"),
            "size_bytes": d.get("size_bytes"),
            "would_migrate": d.get("would_migrate"),
            "already_canonical": d.get("already_canonical"),
            "unmigratable": d.get("unmigratable"),
        } for d in scan.get("dbs") or []],
        "owner_force": ({
            "forced": True,
            "reason": str(owner_force_reason).strip(),
            "blockers_overridden": len(scan.get("blockers") or []),
            "label": "OWNER FORCED — deletion proceeds on owner "
                     "authority, not on a clean scan; the blockers "
                     "above were overridden, not resolved",
        } if forced else {"forced": False}),
        "effective_verdict": (
            "ready_owner_forced" if forced
            else scan.get("verdict")),
        "scope_note": "This proof covers only the databases listed, "
                      "on the machine labelled, at created_at. Every "
                      "owner machine needs its own proof (scope "
                      "includes the configured storage path, wave "
                      "81); deleting "
                      "the legacy module does not delete legacy "
                      "tables or history.",
    }
    proof["proof_digest"] = _proof_digest(proof)
    return proof


def verify_legacy_gate_proof(proof: dict[str, Any], *,
                             home: Any = None,
                             machine_label: str | None = None,
                             max_age_s: float | None = None,
                             now: float | None = None) -> dict[str, Any]:
    """Re-check a proof: digest, freshness, and current machine state.

    Re-scans the proof's home (or ``home`` override) and compares
    fingerprint, totals, and verdict.  ``max_age_s=0`` disables the
    freshness bound (labelled in the result); the default is
    :data:`LEGACY_GATE_DEFAULT_MAX_AGE_S`.  A forced proof verifies
    as forced — ``ok`` speaks to the record's integrity/currency,
    ``effective_verdict`` keeps the override label.
    """
    at = now if now is not None else time.time()
    problems: list[str] = []
    warnings: list[str] = []
    if not isinstance(proof, dict) \
            or proof.get("schema") != "nomorals.legacy_gate_proof/1":
        return {"ok": False, "verdict": "blocked",
                "effective_verdict": "blocked", "forced": False,
                "problems": ["not a nomorals.legacy_gate_proof/1 "
                             "record"], "warnings": []}
    if proof.get("proof_digest") != _proof_digest(proof):
        problems.append(
            "proof digest mismatch — the record was edited after "
            "creation (tamper or corruption); regenerate it")
    if proof.get("scanner_version") != LEGACY_GATE_SCANNER_VERSION:
        warnings.append(
            f"proof was made by scanner "
            f"{proof.get('scanner_version')!r}, current is "
            f"{LEGACY_GATE_SCANNER_VERSION!r} — re-scan comparison "
            "below uses current semantics")
    created = _num(proof.get("created_at"), -1.0)
    age = at - created if created > 0 else None
    bound = LEGACY_GATE_DEFAULT_MAX_AGE_S if max_age_s is None \
        else float(max_age_s)
    if age is None:
        problems.append("proof has no usable created_at timestamp")
    elif age < -300:
        problems.append(
            f"proof created_at is {-age:.0f}s in the future — "
            "clock or record cannot be trusted")
    elif bound > 0 and age > bound:
        problems.append(
            f"proof is stale: {age / 86400:.1f} days old, bound is "
            f"{bound / 86400:.1f} days — re-scan this machine")
    elif bound == 0:
        warnings.append("freshness bound disabled by caller "
                        "(max_age_s=0, unlimited)")
    if machine_label and machine_label.strip() \
            and machine_label.strip() != proof.get("machine_label"):
        problems.append(
            f"machine label mismatch: proof is for "
            f"{proof.get('machine_label')!r}, expected "
            f"{machine_label.strip()!r}")

    scan_home = home if home is not None else proof.get("home")
    db_paths = [d.get("path") for d in proof.get("dbs") or []
                if d.get("path")] \
        if proof.get("explicit_db_paths") else None
    rescan = scan_legacy_gate(scan_home, db_paths=db_paths, now=at)
    if rescan["fingerprint"] != proof.get("fingerprint"):
        problems.append(
            "legacy-content fingerprint changed since the proof — "
            "legacy rows were added/removed/changed; the proof no "
            "longer describes this machine")
    if rescan["totals"] != proof.get("totals"):
        problems.append(
            f"counts changed since the proof: proof "
            f"{proof.get('totals')} vs now {rescan['totals']}")
    if rescan["verdict"] != proof.get("verdict"):
        problems.append(
            f"verdict changed since the proof: proof "
            f"{proof.get('verdict')!r} vs now {rescan['verdict']!r}")
    forced = bool((proof.get("owner_force") or {}).get("forced"))
    if forced:
        warnings.append(
            "OWNER FORCED proof: "
            f"{(proof.get('owner_force') or {}).get('reason')!r} — "
            f"{len(proof.get('blockers') or [])} blocker(s) were "
            "overridden, not resolved")
    effective = proof.get("effective_verdict") or proof.get("verdict")
    ok = not problems and effective in ("ready", "ready_owner_forced")
    return {
        "ok": ok,
        "verdict": proof.get("verdict"),
        "effective_verdict": effective,
        "forced": forced,
        "machine_label": proof.get("machine_label"),
        "age_s": age,
        "max_age_s": bound,
        "fingerprint_match": rescan["fingerprint"]
        == proof.get("fingerprint"),
        "current_totals": rescan["totals"],
        "current_verdict": rescan["verdict"],
        "problems": problems,
        "warnings": warnings,
    }


def legacy_machine_verdict(home: Any = None, *,
                           machine_label: str | None = None,
                           now: float | None = None) -> dict[str, Any]:
    """Plain-words per-machine verdict for the retired scheduler.

    Idea verification 2026-12-26: the gate tooling existed but no
    one-phrase door answered "is the old scheduler empty on THIS
    machine?" Read-only scan, creates nothing. ``empty`` is True
    only on a clean ready scan; any blocker, unreadable database
    or unknown home is ``empty: False`` with state ``unknown`` or
    ``live_rows`` — an unchecked machine is never called empty,
    and this verdict alone never deletes anything.
    """
    if machine_label is not None and (
            not isinstance(machine_label, str)
            or not machine_label.strip()):
        raise TypeError("machine_label must be a non-empty string")
    scan = scan_legacy_gate(home, now=now)
    totals = scan["totals"]
    if scan["verdict"] == "ready":
        state, empty = "empty", True
        reply = ("Yes — the old scheduler is empty on this "
                 "machine: every database scanned readable, no "
                 "live, orphan or unproven rows.")
    elif totals.get("live"):
        state, empty = "live_rows", False
        reply = (f"No — {totals['live']} live legacy row(s) "
                 "remain on this machine; migrate/resolve them, "
                 "then ask again.")
    else:
        state, empty = "unknown", False
        reply = ("Unknown — this machine could not be proven "
                 "empty: " + "; ".join(
                     str(b.get("reason") or b.get("class"))
                     for b in scan["blockers"][:3])
                 + ". Unknown is never empty.")
    return {
        "machine_label": machine_label,
        "state": state, "empty": empty, "reply": reply,
        "verdict": scan["verdict"], "totals": totals,
        "blockers": scan["blockers"],
        "fingerprint": scan["fingerprint"],
        "scanned_at_iso": scan["scanned_at_iso"],
        "read_only": True, "deletes_nothing": True,
    }
