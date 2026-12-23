"""One-way migration: legacy user-scheduler rows -> canonical engine.

The scheduler round (``feat/scheduler``, merged) made
:mod:`nomorals.agents.scheduler` (``schedule_jobs`` / ``schedule_runs``)
the ONE job store. The legacy user scheduler
(:mod:`nomorals.scheduler.scheduler`) kept its own tables
(``scheduled_tasks`` / ``cron_jobs`` / ``reminders`` / ``event_hooks``)
and its own tick loop. Rows written there before the unification
never fire on the canonical engine — this module moves them, exactly
once, and never silently drops one:

* every live row (``pending`` / ``paused`` / ``snoozed`` / ``parked``)
  is either migrated to an equivalent canonical job, reported as
  already-there (a canonical job with the same name + spec already
  exists), or reported as unmigrated with a reason — and left
  untouched in the last case so a later slice (or a human) can still
  see it;
* migrated rows are marked ``status='migrated'`` in place and recorded
  in the ``scheduler_migrations`` ledger, so a re-run is a no-op;
* terminal rows (``completed`` / ``cancelled`` / ``missed`` / ``dead``)
  are history, not work — counted, never moved, never deleted.

Action mapping (legacy action handlers were in-process closures or
registered names — only actions with a canonical tool twin migrate):

* ``__trigger_fire__`` -> tool ``__trigger_fire__`` (same args);
* ``social.post_draft`` -> tool ``__draft_post__`` (same args);
* ``email_triage.daily`` -> tool ``__email_triage_tick__``;
* ``finance.alerts_evaluate`` -> tool ``finance_alert``
  (``{"action": "check", "deliver": True}`` — the canonical finance
  alerts job);
* ``redteam_weekly_run`` -> tool ``__redteam_tick__``;
* ``saved_search_check`` -> tool ``__saved_search_tick__``;
* ``__presence_heartbeat__`` -> tool ``__presence_heartbeat__``;
* reminders (``send_reminder``) -> message jobs named ``reminder: …``
  (the canonical reminder shape).

Anything else — per-job closure actions (shorts/content-pipeline
``task_id`` actions), event hooks (no timed equivalent on a time
scheduler), unknown actions — is reported unmigrated, never dropped.

Caveats that do not survive the move are recorded per row in the
result (``caveats``): legacy quiet-hours windows, reminder nag
re-fires, cron ``max_runs`` / ``goal_id``. The migrated job fires;
the caveat says what it no longer does.

Run at boot (best-effort, ``PartnerRuntime.start``) and on demand
via ``nm schedule migrate`` (``--dry-run`` previews without writing).
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any

from ..core.logging_setup import get_logger
from .ensure import ensure_job

_log = get_logger(__name__)

__all__ = ["legacy_store_status", "migrate_legacy_jobs",
           "LIVE_STATUSES", "TERMINAL_STATUSES"]

#: Statuses that still mean "this job is owed a firing".
LIVE_STATUSES = ("pending", "paused", "snoozed", "parked",
                 "running", "quarantined")
#: Statuses that mean "history, not work".
TERMINAL_STATUSES = ("completed", "cancelled", "missed", "dead")
#: Rows already moved by a previous migration run.
MIGRATED_STATUS = "migrated"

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

#: Missed/overlap policies the canonical engine accepts.
_CANON_MISSED = ("fire_now", "skip", "next_only")
_CANON_OVERLAP = ("concurrent", "skip", "queue")


def _table_exists(db: Any, name: str) -> bool:
    try:
        row = db.query_one(
            "SELECT 1 AS ok FROM sqlite_master WHERE type='table' "
            "AND name = ?", (name,))
        return bool(row)
    except Exception:  # noqa: BLE001 - probe, never raise
        return False


def _rows(db: Any, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    try:
        return list(db.query(sql, params) or [])
    except Exception as exc:  # noqa: BLE001 - missing table etc.
        _log.debug("legacy migration probe failed (%s): %s", sql[:60], exc)
        return []


def _json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            return {}
    return {}


def _fmt_at(ts: float) -> str:
    """Canonical ``at`` spec for an absolute timestamp (server-local)."""
    return "at " + datetime.fromtimestamp(float(ts)).strftime(
        "%Y-%m-%d %H:%M:%S")


def _policy(meta: dict[str, Any], key: str, allowed: tuple[str, ...],
            default: str) -> str:
    value = str(meta.get(key) or default).strip().lower()
    return value if value in allowed else default


def _canonical_name_for(action: str, task_id: str,
                        params: dict[str, Any]) -> str:
    """Canonical job name for a migrated row.

    Trigger jobs keep the ``trigger:<id>`` name the engine wires
    (so a later re-wire upserts the same row); draft posts take the
    canonical ``draft post <id>`` name (so a later canonical
    re-schedule replaces, never duplicates, the migrated job);
    everything else keeps its legacy task id (stable, traceable).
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


def legacy_store_status(db: Any) -> dict[str, Any]:
    """Honest census of the legacy store: what is still owed work.

    Always returns a dict (never raises): ``tables_present`` is False
    on a database the legacy engine never touched.
    """
    out: dict[str, Any] = {
        "tables_present": False, "live_rows": 0, "live_by_kind": {},
        "migrated_rows": 0, "terminal_rows": 0,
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


def _existing_canonical(scheduler: Any, name: str) -> dict[str, Any] | None:
    """The canonical job with ``name``, if one already exists."""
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


def _payloads_equal(want: dict[str, Any], have: Any) -> bool:
    if isinstance(have, dict):
        return have == want
    if isinstance(have, str):
        return _json(have) == want
    return False


def _specs_equal(existing: dict[str, Any], want_spec: str,
                 want_tz: str) -> bool:
    """Canonical spec equivalence (stored detail + kind vs declared)."""
    try:
        from .ensure import specs_equivalent

        return bool(specs_equivalent(
            existing.get("spec"), want_spec,
            kind_a=str(existing.get("kind") or ""),
            timezone_a=str(existing.get("timezone") or ""),
            timezone_b=want_tz))
    except Exception:  # noqa: BLE001 - fall back to text compare
        return str(existing.get("spec") or "").strip() == want_spec.strip()


def _mark_migrated(db: Any, task_id: str, kind: str, name: str,
                   job_id: Any, note: str = "") -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS scheduler_migrations ("
        "task_id TEXT PRIMARY KEY, kind TEXT NOT NULL, "
        "canonical_name TEXT NOT NULL, canonical_id TEXT, "
        "migrated_at REAL NOT NULL, note TEXT NOT NULL DEFAULT '')")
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


def migrate_legacy_jobs(db: Any, scheduler: Any, *,
                        dry_run: bool = False,
                        now: float | None = None) -> dict[str, Any]:
    """Move live legacy rows onto the canonical scheduler.

    ``scheduler`` is duck-typed (``list_jobs`` / ``ensure_job`` or
    ``add`` / ``remove`` — the canonical agent scheduler, or a test
    fake). With ``dry_run`` nothing is written: the result previews
    exactly what a real run would do.
    """
    at = now if now is not None else time.time()
    result: dict[str, Any] = {
        "dry_run": bool(dry_run), "tables_present": False,
        "live_rows": 0, "terminal_rows": 0, "already_migrated_rows": 0,
        "migrated": [], "already": [], "unmigrated": [], "caveats": [],
    }
    if db is None:
        result["unmigrated"].append(
            {"task_id": "?", "kind": "?",
             "reason": "no database — nothing to migrate from"})
        return result
    status = legacy_store_status(db)
    result["tables_present"] = bool(status.get("tables_present"))
    result["terminal_rows"] = int(status.get("terminal_rows") or 0)
    result["already_migrated_rows"] = int(status.get("migrated_rows") or 0)
    if not result["tables_present"]:
        return result
    live = _rows(
        db,
        "SELECT t.task_id, t.task_type, t.action, t.parameters, t.status, "
        "t.metadata, c.cron_expr, c.max_runs, c.goal_id, "
        "r.text AS reminder_text, "
        "r.due_at AS reminder_due, r.user_id AS reminder_user, "
        "h.event_type AS hook_event "
        "FROM scheduled_tasks t "
        "LEFT JOIN cron_jobs c ON c.task_id = t.task_id "
        "LEFT JOIN reminders r ON r.task_id = t.task_id "
        "LEFT JOIN event_hooks h ON h.task_id = t.task_id "
        "ORDER BY t.created_at ASC")
    live = [row for row in live
            if str(row.get("status") or "") in LIVE_STATUSES
            or str(row.get("status") or "") not in (
                *LIVE_STATUSES, *TERMINAL_STATUSES, MIGRATED_STATUS)]
    result["live_rows"] = len(live)
    for row in live:
        task_id = str(row.get("task_id") or "")
        kind = str(row.get("task_type") or "?")
        action = str(row.get("action") or "")
        params = _json(row.get("parameters"))
        meta = _json(row.get("metadata"))
        _migrate_one(db, scheduler, result, row, task_id, kind, action,
                     params, meta, dry_run=dry_run, now=at)
    return result


def _migrate_one(db: Any, scheduler: Any, result: dict[str, Any],
                 row: dict[str, Any], task_id: str, kind: str, action: str,
                 params: dict[str, Any], meta: dict[str, Any], *,
                 dry_run: bool, now: float) -> None:
    """Migrate one live legacy row (or report why it cannot move)."""
    tz = str(meta.get("tz") or "")
    missed = _policy(meta, "missed_fire_policy", _CANON_MISSED, "fire_now")
    overlap = _policy(meta, "overlap_policy", _CANON_OVERLAP, "concurrent")
    caveats: list[str] = []
    if meta.get("quiet_hours"):
        caveats.append("legacy quiet-hours window does not survive "
                       "(canonical has blackout dates, not daily windows)")
    if kind == "cron" and row.get("max_runs") is not None:
        caveats.append("legacy max_runs does not survive "
                       "(canonical cron runs until removed)")
    if kind == "cron" and row.get("goal_id"):
        caveats.append("legacy goal_id link does not survive "
                       "(note kept in the migration ledger)")
    if kind == "reminder" and float(meta.get("nag_every_s") or 0) > 0:
        caveats.append("legacy nag re-fires do not survive "
                       "(migrated as a single firing)")

    if str(row.get("status") or "") in ("running", "quarantined"):
        result["unmigrated"].append({
            "task_id": task_id, "kind": kind,
            "reason": f"legacy row is {row.get('status')} — an "
                      "in-flight/quarantined firing is not migrated "
                      "mid-flight; it resolves on the legacy store "
                      "or is recovered, then migrates"})
        return
    if kind == "event_hook":
        result["unmigrated"].append({
            "task_id": task_id, "kind": kind,
            "reason": "event hooks have no timed equivalent on the "
                      "canonical scheduler (they fire on data arrival, "
                      "not on a clock) — left in place, still listed"})
        return

    if kind == "reminder":
        text = str(row.get("reminder_text") or params.get("text") or "")
        due = row.get("reminder_due")
        if due is None:
            result["unmigrated"].append({
                "task_id": task_id, "kind": kind,
                "reason": "reminder has no due_at — cannot schedule it"})
            return
        name = "reminder: " + text.strip()[:48]
        spec = _fmt_at(float(due))
        payload: dict[str, Any] = {
            "text": f"⏰ reminder: {text}",
            "legacy_task_id": task_id,
        }
        if row.get("reminder_user"):
            payload["legacy_user_id"] = str(row["reminder_user"])
        payload_kind = "message"
        tool_args: dict[str, Any] | None = None
    elif kind == "cron":
        cron_expr = str(row.get("cron_expr") or "")
        if not cron_expr:
            result["unmigrated"].append({
                "task_id": task_id, "kind": kind,
                "reason": "cron row has no expression — cannot schedule it"})
            return
        mapping = _ACTION_TO_TOOL.get(action)
        if mapping is None:
            result["unmigrated"].append({
                "task_id": task_id, "kind": kind,
                "reason": f"action {action!r} has no canonical tool twin "
                          "(in-process closure / unregistered handler) — "
                          "left in place, still listed"})
            return
        tool, fixed_args = mapping
        name = _canonical_name_for(action, task_id, params)
        spec = f"cron {cron_expr}"
        payload = {"tool": tool,
                   "args": dict(params) if fixed_args is None
                   else dict(fixed_args)}
        payload_kind = "tool"
        tool_args = None
    elif kind == "one_time":
        run_at = meta.get("run_at")
        if run_at is None:
            result["unmigrated"].append({
                "task_id": task_id, "kind": kind,
                "reason": "one-time row has no run_at — cannot schedule it"})
            return
        mapping = _ACTION_TO_TOOL.get(action)
        if mapping is None:
            result["unmigrated"].append({
                "task_id": task_id, "kind": kind,
                "reason": f"action {action!r} has no canonical tool twin — "
                          "left in place, still listed"})
            return
        tool, fixed_args = mapping
        name = _canonical_name_for(action, task_id, params)
        spec = _fmt_at(float(run_at))
        payload = {"tool": tool,
                   "args": dict(params) if fixed_args is None
                   else dict(fixed_args)}
        payload_kind = "tool"
        tool_args = None
    else:
        result["unmigrated"].append({
            "task_id": task_id, "kind": kind,
            "reason": f"unknown legacy task type {kind!r} — left in place"})
        return
    _ = tool_args

    # A canonical job with this name already exists: same schedule +
    # same payload means the job survived already (mark the legacy
    # row migrated); a different schedule is a real conflict — never
    # overwrite the live job, never drop the legacy row.
    existing = _existing_canonical(scheduler, name)
    if existing is not None:
        have_payload = existing.get("payload")
        if payload_kind == "message":
            # Reminder payloads carry migration provenance extras
            # (legacy_task_id / legacy_user_id) — compare the text,
            # not the extras.
            have_text = (_json(have_payload).get("text")
                         if have_payload is not None else None)
            same_payload = have_text == payload.get("text")
        else:
            same_payload = _payloads_equal(payload, have_payload)
        same = (_specs_equal(existing, spec, tz)
                and same_payload
                and str(existing.get("payload_kind") or "")
                == payload_kind)
        if same:
            if not dry_run:
                with db.transaction():
                    _mark_migrated(db, task_id, kind, name,
                                   existing.get("id"),
                                   note="already on canonical engine")
            result["already"].append({
                "task_id": task_id, "kind": kind,
                "reason": f"canonical job {name!r} already exists with "
                          "the same schedule"})
            for note in caveats:
                result["caveats"].append({"task_id": task_id, "note": note})
            return
        if kind == "reminder":
            # Same-text reminders are two jobs, not one collision:
            # disambiguate with the legacy id instead of refusing.
            alt = f"{name} [{task_id}]"
            if _existing_canonical(scheduler, alt) is None:
                caveats.append(
                    f"reminder name {name!r} already taken by a "
                    f"different job; migrated as {alt!r}")
                name = alt
            else:
                result["unmigrated"].append({
                    "task_id": task_id, "kind": kind,
                    "reason": f"canonical jobs {name!r} and {alt!r} "
                              "already exist with different "
                              "schedules — refusing to overwrite"})
                return
        else:
            result["unmigrated"].append({
                "task_id": task_id, "kind": kind,
                "reason": f"canonical job {name!r} already exists "
                          "with a different schedule — refusing "
                          "to overwrite it"})
            return

    if dry_run:
        result["migrated"].append({
            "task_id": task_id, "kind": kind, "canonical_name": name,
            "canonical_id": None, "dry_run": True})
        for note in caveats:
            result["caveats"].append({"task_id": task_id, "note": note})
        return
    try:
        job = ensure_job(
            scheduler, name, spec, payload_kind, payload,
            missed_fire_policy=missed, overlap_policy=overlap,
            timezone=tz,
            run_timeout_s=max(0.0, float(meta.get("timeout_s") or 0.0)),
            max_retries=max(0, int(meta.get("max_attempts") or 1) - 1),
            retry_delay=max(0.0, float(meta.get("retry_base_s") or 60.0)),
            heavy=bool(meta.get("heavy"))
            or float(meta.get("weight") or 0.0) >= 1.0,
            routine=False)
        if str(row.get("status") or "") in ("paused", "parked"):
            # Owner pause is sticky across migration: a paused
            # legacy job must not come back enabled and firing.
            set_enabled = getattr(scheduler, "set_enabled", None)
            job_id_tmp = job.get("id") if isinstance(job, dict) else None
            if callable(set_enabled) and job_id_tmp is not None:
                try:
                    set_enabled(job_id_tmp, False)
                    caveats.append(
                        f"legacy status {row.get('status')} preserved "
                        "as disabled on the canonical engine")
                except Exception as exc:  # noqa: BLE001
                    caveats.append(
                        f"could not preserve legacy "
                        f"{row.get('status')} state: {exc}")
    except Exception as exc:  # noqa: BLE001 - report, never drop
        _log.warning("legacy migration failed for %s: %s", task_id, exc)
        result["unmigrated"].append({
            "task_id": task_id, "kind": kind,
            "reason": f"canonical add refused: {type(exc).__name__}: {exc}"})
        return
    job_id = job.get("id") if isinstance(job, dict) else None
    with db.transaction():
        _mark_migrated(db, task_id, kind, name, job_id,
                       note="; ".join(caveats))
    result["migrated"].append({
        "task_id": task_id, "kind": kind, "canonical_name": name,
        "canonical_id": job_id})
    for note in caveats:
        result["caveats"].append({"task_id": task_id, "note": note})
    _log.info("legacy scheduler job migrated: %s (%s) -> %s",
              task_id, kind, name)
