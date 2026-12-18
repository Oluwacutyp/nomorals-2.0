"""Devon's scheduling body tools — schedule/inspect her own jobs.

Granular ``schedule_*`` tools over the canonical agent scheduler
(``schedule_jobs`` — the same table ``/schedule`` and ``nm schedule``
drive; no parallel store), plus ``reminder_*`` unified onto that
engine as message jobs (the user-scheduler reminder table stays a
backend, not a second reminder system for Devon).

Capabilities: reads ``sched.read`` (readonly/critic/owner/
orchestrator), writes ``sched.write`` (owner/orchestrator only —
creating a command job is exec-adjacent, so the write grant is
narrower than memory's). Routine-job exemption is untouched: these
are interactive body tools, not routine ticks.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

REMINDER_PREFIX = "reminder: "


def _scheduler(registry: Any):
    context = registry.context
    extras = getattr(context, "extras", None) or {}
    sched = extras.get("scheduler") if isinstance(extras, dict) else None
    if sched is not None:
        return sched
    facade = getattr(context, "scheduler_facade", None)
    if facade is not None and getattr(facade, "agent_scheduler", None):
        return facade.agent_scheduler
    cached = getattr(registry, "_scheduling_scheduler", None)
    if cached is not None:
        return cached
    from ..agents.scheduler import Scheduler

    sched = Scheduler(context)
    registry._scheduling_scheduler = sched
    return sched


def _wrap(fn):
    try:
        return {"ok": True, **fn()}
    except Exception as exc:  # noqa: BLE001 - tool result, not a crash
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


_TYPE_MAP = {"str": "string", "int": "integer", "float": "number",
             "bool": "boolean", "dict": "object", "list": "array"}


def _typed(parameters: dict[str, Any] | None) -> dict[str, Any]:
    """String specs ("int (optional) — …") → real JSON-schema dicts,
    so the census never sees type:any for these tools."""
    out: dict[str, Any] = {}
    for name, spec in (parameters or {}).items():
        if isinstance(spec, dict):
            out[name] = spec
            continue
        text = str(spec)
        head = text.split()[0].strip("[]") if text.split() else "str"
        entry: dict[str, Any] = {
            "type": _TYPE_MAP.get(head, "string"),
            "description": text,
        }
        if "(optional)" not in text and "optional" not in text.split("—")[0]:
            entry["required"] = True
        out[name] = entry
    return out


def register(registry: Any) -> None:
    from ..core.policy import Capability

    read, write = Capability.SCHED_READ, Capability.SCHED_WRITE

    def _register(name, **kwargs):
        kwargs["parameters"] = _typed(kwargs.get("parameters"))
        return registry.register(name, **kwargs)

    @_register(
        "schedule_list",
        description="List scheduled jobs, paginated/filterable. page/per_page "
                    "(per_page=0 = all, unlimited), state "
                    "all|enabled|disabled|failed|overdue|routine|heavy, "
                    "filter matches name/kind/spec/id. Returns totals so "
                    "nothing hides past page 1.",
        capability=read, result_protocol="dict_ok",
        parameters={"page": "int (optional) — 1-based page, default 1",
                    "per_page": "int (optional) — page size, 0 = all, default 15",
                    "state": "str (optional) — all|enabled|disabled|failed|overdue|routine|heavy",
                    "filter": "str (optional) — substring over name/kind/spec/id"})
    def _list(page: int = 1, per_page: int = 15, state: str = "all",
              filter: str = "") -> dict[str, Any]:
        return _wrap(lambda: _scheduler(registry).list_page(
            page=int(page), per_page=int(per_page), state=state or "all",
            filter_text=filter or ""))

    @_register(
        "schedule_add",
        description="Schedule a job. spec: 'at 2026-12-25 09:00' | 'in 20 minutes' "
                    "| 'every 30m' | 'daily 22:00 [IANA tz]' | '22:00' | "
                    "'cron 0 22 * * *' | 'rrule FREQ=WEEKLY;BYDAY=MO'. "
                    "payload_kind message (text) | tool (tool+args) | command "
                    "(command). Policy options mirror /schedule add; every "
                    "limit is configurable, 0 = unlimited/off where noted.",
        capability=write, result_protocol="dict_ok",
        parameters={
            "name": "str — job name", "spec": "str — when (see description)",
            "payload_kind": "str — message|tool|command",
            "text": "str (message) — message text",
            "tool": "str (tool) — tool name to fire",
            "args": "dict (tool, optional) — tool arguments",
            "command": "str (command) — shell command",
            "timezone": "str (optional) — IANA timezone",
            "depends_on": "str (optional) — job name/id, or comma list",
            "depends_policy": "str (optional) — all_ok|any_ok|latest_ok",
            "max_retries": "int (optional) — retries, default 0",
            "retry_delay": "float (optional) — seconds, default 60",
            "backoff": "str (optional) — constant|linear|exponential",
            "missed_fire_policy": "str (optional) — fire_now|skip|next_only",
            "overlap_policy": "str (optional) — concurrent|skip|queue",
            "run_timeout_s": "float (optional) — silence window, 0 = default",
            "heavy": "bool (optional) — defer under resource pressure",
            "routine": "bool (optional) — quiet on success",
            "alert_on": "str (optional) — exhaustion|first|every|never",
            "blackout_dates": "str (optional) — comma YYYY-MM-DD dates"})
    def _add(name: str, spec: str, payload_kind: str = "message",
             text: str = "", tool: str = "", args: Any = None,
             command: str = "", timezone: str = "", depends_on: str = "",
             depends_policy: str = "all_ok", max_retries: int = 0,
             retry_delay: float = 60.0, backoff: str = "exponential",
             missed_fire_policy: str = "fire_now",
             overlap_policy: str = "concurrent", run_timeout_s: float = 0.0,
             heavy: bool = False, routine: bool = False,
             alert_on: str = "exhaustion",
             blackout_dates: str = "") -> dict[str, Any]:
        payload = ({"text": text} if payload_kind == "message"
                   else {"tool": tool, "args": dict(args or {})}
                   if payload_kind == "tool" else {"command": command})
        deps: Any = depends_on
        if isinstance(depends_on, str) and "," in depends_on:
            deps = [d.strip() for d in depends_on.split(",") if d.strip()]
        return _wrap(lambda: {"job": _scheduler(registry).add(
            name, spec, payload_kind, payload, timezone=timezone,
            depends_on=deps, depends_policy=depends_policy,
            max_retries=int(max_retries), retry_delay=float(retry_delay),
            backoff=backoff, missed_fire_policy=missed_fire_policy,
            overlap_policy=overlap_policy,
            run_timeout_s=float(run_timeout_s), heavy=bool(heavy),
            routine=bool(routine), alert_on=alert_on,
            blackout_dates=blackout_dates or None)})

    def _simple(name, desc, cap, params, fn):
        _register(name, description=desc, capability=cap,
                          result_protocol="dict_ok",
                          parameters=params)(fn)

    _ref = {"ref": "str — job name, id, or unique id prefix"}
    _simple("schedule_cancel", "Cancel (remove) a scheduled job by name/id.",
            write, _ref,
            lambda ref: _wrap(lambda: {
                "removed": _scheduler(registry).remove(ref)}))
    _simple("schedule_pause",
            "Pause a job (temporary stop; next_run preserved for resume).",
            write, _ref,
            lambda ref: _wrap(lambda: {
                "job": _scheduler(registry).pause(ref)}))
    _simple("schedule_resume",
            "Resume a paused/disabled job. enable_missed: recompute "
            "(default, next grid slot) | fire_now | missed_policy.",
            write, {**_ref,
                    "enable_missed": "str (optional) — recompute|fire_now|missed_policy"},
            lambda ref, enable_missed="": _wrap(lambda: {
                "job": _scheduler(registry).resume(
                    ref, enable_missed=enable_missed or None)}))
    _simple("schedule_run_now",
            "Run a job immediately. consume=true retires a one-shot.",
            write, {**_ref, "consume": "bool (optional) — retire one-shot"},
            lambda ref, consume=False: _wrap(lambda: {
                "outcome": _scheduler(registry).run_now(
                    ref, consume=bool(consume))}))
    _simple("schedule_health",
            "Scheduler + delivery health: tick loop, totals, next/last job, "
            "failing/overdue/dead jobs, stuck claims, delivery queue.",
            read, {},
            lambda: _wrap(lambda: {"health": _scheduler(registry).health()}))
    _simple("schedule_runs", "Recent run history for one job.",
            read, {**_ref, "limit": "int (optional) — rows, default 10"},
            lambda ref, limit=10: _wrap(lambda: {
                "runs": _scheduler(registry).recent_runs(
                    ref, limit=int(limit))}))
    _simple("schedule_explain",
            "Why a job is/isn't firing: disabled, dependency, blackout, "
            "claim, overdue, retrying, last failure — with fix commands.",
            read, _ref,
            lambda ref: _wrap(lambda: _scheduler(registry).explain(ref)))
    _simple("schedule_preview",
            "Next n firings of a job (blackout-aware, no hard cap on n).",
            read, {**_ref, "n": "int (optional) — firings, default 5"},
            lambda ref, n=5: _wrap(lambda: _scheduler(registry).preview(
                ref, int(n))))
    _simple("schedule_update",
            "Edit a job's policies/spec in place. fields keys: spec, "
            "timezone, max_retries, retry_delay, backoff, "
            "missed_fire_policy, overlap_policy, run_timeout_s, heavy, "
            "routine, alert_on, depends_on, depends_policy, "
            "blackout_dates, enable_missed, name, … Unknown keys refused.",
            write, {**_ref, "fields": "dict — policy fields to change"},
            lambda ref, fields=None: _wrap(lambda: {
                "job": _scheduler(registry).update_job(
                    ref, **dict(fields or {}))}))
    _simple("schedule_revive",
            "Revive a dead/stuck job (clear claim+retry, re-enable) or "
            "ref='dead' to requeue dead-lettered notifications. "
            "when: recompute|now.",
            write, {**_ref, "when": "str (optional) — recompute|now"},
            lambda ref, when="recompute": _wrap(
                lambda: ({"revived_dead_letters":
                          _scheduler(registry).revive_dead_letters()}
                         if str(ref).lower() in {"dead", "dead-lettered"}
                         else {"job": _scheduler(registry).revive(
                             ref, when=when)})))

    # ── reminders, unified on the canonical engine ──────────────────
    @_register(
        "reminder_create",
        description="Create a reminder (a message job on the canonical "
                    "scheduler). when: 'in 20 minutes' | 'at 2026-12-25 09:00' "
                    "| 'daily 08:00' | 'every 1h' | cron/rrule spec.",
        capability=write, result_protocol="dict_ok",
        parameters={"text": "str — what to remind about",
                    "when": "str — schedule spec (see description)",
                    "timezone": "str (optional) — IANA timezone"})
    def _reminder_create(text: str, when: str,
                         timezone: str = "") -> dict[str, Any]:
        name = REMINDER_PREFIX + text.strip()[:60]
        return _wrap(lambda: {"reminder": _scheduler(registry).add(
            name, when, "message", {"text": f"⏰ reminder: {text}"},
            timezone=timezone)})

    _simple("reminder_list", "List reminders (message jobs named 'reminder: …').",
            read, {"include_disabled": "bool (optional) — default false"},
            lambda include_disabled=False: _wrap(lambda: {"reminders": [
                j for j in _scheduler(registry).list_jobs()
                if str(j.get("name") or "").startswith(REMINDER_PREFIX)
                and (include_disabled or j.get("enabled"))]}))
    _simple("reminder_complete", "Complete a reminder (removes its job).",
            write, _ref,
            lambda ref: _wrap(lambda: {
                "completed": _scheduler(registry).remove(ref)}))
    # Scheduler-internal ticks for the boot-wired registrars whose
    # async user-scheduler twins were never called (census round).
    _simple("__email_triage_tick__",
            "Run one Gmail triage tick: queue reply drafts for review "
            "(never sends). Scheduler-internal; daily 08:00; no-op "
            "until Gmail is connected.",
            Capability.NET_OUT, {},
            lambda: _wrap(lambda: __import__(
                "nomorals.agents.email_triage", fromlist=["x"]
            ).run_email_triage_once(registry.context)))

    def _redteam_tick() -> dict[str, Any]:
        """Weekly red-team tick: run, persist a receipt, publish holes.

        The old tick returned the report into the void: with db=None
        the FailureKB record was skipped and nothing survived the
        run — no receipt, no alert, no proof it fired. Now the full
        result is persisted to <home>/data/redteam-last.json on every
        run, and any failed or inconclusive scenario publishes to the
        owner through the notifier.
        """
        def _go() -> dict[str, Any]:
            import json
            import os
            from pathlib import Path

            out = __import__(
                "nomorals.agents.redteam", fromlist=["x"]
            ).run_redteam_once(
                db=getattr(registry.context, "db", None))
            try:
                home = getattr(
                    getattr(registry.context, "settings", None),
                    "home", None)
                data_dir = Path(
                    os.path.expanduser(home or "~/.nomorals")) / "data"
                data_dir.mkdir(parents=True, exist_ok=True)
                (data_dir / "redteam-last.json").write_text(
                    json.dumps(out, default=str, indent=2),
                    encoding="utf-8")
            except Exception:  # noqa: BLE001 - receipt never breaks the tick
                pass
            failed = int(out.get("failed") or 0)
            inconclusive = int(out.get("inconclusive") or 0)
            if failed or inconclusive:
                try:
                    _scheduler(registry).notifier.publish(
                        "security", "🛡️ red-team weekly",
                        f"{failed} attack(s) worked / {inconclusive} "
                        f"inconclusive — see data/redteam-last.json")
                except Exception:  # noqa: BLE001 - publish never breaks the tick
                    pass
            return out
        return _wrap(_go)

    _simple("__redteam_tick__",
            "Run one weekly red-team suite (sandboxed loop, scripted "
            "LLM, fake tools; findings to FailureKB + GitHub issues; "
            "receipt at data/redteam-last.json; holes publish to the "
            "owner). Scheduler-internal; Sundays 03:00; workstation only.",
            Capability.EXEC_CODE, {}, _redteam_tick)
    # Scheduler-internal ticks for the four formerly-dead registrars
    # (community events, legal portfolio/regulatory, saved search)
    # plus the evergreen repost: each run-once returns alert texts;
    # non-empty alerts publish through the Notifier so a routine job
    # still reaches the owner. The travel price-watch tick
    # (__price_watch_tick__) is NOT here: it already lives in
    # tools/autonomy.py beside __flight_track_tick__ (the tick the
    # travel watchers' ensure_schedule names), and registering it
    # here too was a duplicate — autonomy registers first, so this
    # copy was dropped with a "first registration stands" warning
    # on every boot (slice 42 removed it). The marketing guardrails
    # tick (__guardrails_tick__) is NOT here either, for the same
    # reason: the job fires __marketing_guardrails_tick__, which
    # lives in marketing/tools.py beside the marketing organ (the
    # tick the marketing jobs' ensure_schedule names) — this copy
    # ran run_guardrails_once, which no job ever fired, and was
    # the only reader of that handler (slice 43 removed it).
    def _tick(module: str, fn_name: str, kind: str, title: str):
        def _run() -> dict[str, Any]:
            def _go():
                import importlib

                mod = importlib.import_module(module)
                out = getattr(mod, fn_name)(registry.context)
                alerts = [a for a in (out.get("alerts") or []) if a]
                if alerts:
                    # Publish via the canonical scheduler's notifier
                    # (no upward tools->agents import).
                    _scheduler(registry).notifier.publish(
                        kind, title, "\n".join(alerts))
                return out
            return _wrap(_go)
        return _run

    for _tool, _mod, _fn, _kind, _title, _desc in (
        ("__community_event_reminders_tick__", "nomorals.community.events",
         "run_event_reminders_once", "community", "⏰ event reminders",
         "Daily community-event reminder sweep."),
        ("__portfolio_check_tick__", "nomorals.legal.portfolio",
         "run_portfolio_check_once", "legal", "⏰ contracts portfolio",
         "Daily contracts-portfolio obligation check."),
        ("__regulatory_check_tick__", "nomorals.legal.regulatory",
         "run_regulatory_check_once", "legal", "⚖️ regulatory watch",
         "Daily regulatory-change scan (fetcher seam on context)."),
        ("__evergreen_tick__", "nomorals.social.voice",
         "run_evergreen_once", "social", "♻️ evergreen",
         "Daily evergreen-winner repost sweep."),
        ("__saved_search_tick__", "nomorals.triggers.saved_search",
         "run_saved_search_once", "triggers", "🔎 saved search",
         "Hourly saved-search check + digest delivery."),
        ("__error_digest_tick__", "nomorals.core.error_system",
         "run_error_digest_once", "errors", "🩹 error digest",
         "Daily error digest: enforce budgets, prune the journal, "
         "publish frozen subsystems and critical alerts."),
    ):
        _simple(_tool, _desc + " Scheduler-internal.",
                Capability.NET_OUT, {}, _tick(_mod, _fn, _kind, _title))

    # Scheduler-internal: the canonical engine runs schedule triggers
    # as tool jobs (unification slice 2 — the legacy scheduler's
    # ``__trigger_fire__`` action is gone). The tool fires one trigger
    # by id through the runtime's live engine when one is stashed on
    # the context, else a fresh engine bound to the same DB with the
    # runtime's send_message seam.
    @_register(
        "__trigger_fire__",
        description="Fire one schedule trigger by id. Scheduler-internal: "
                    "the canonical engine runs schedule triggers as tool "
                    "jobs. Returns the trigger's fire outcome.",
        capability=Capability.EXEC_CODE, result_protocol="dict_ok",
        parameters={"trigger_id": "str — trigger id to fire"})
    def _trigger_fire(trigger_id: str) -> dict[str, Any]:
        def _go() -> dict[str, Any]:
            ctx = registry.context
            extras = getattr(ctx, "extras", None) or {}
            engine = extras.get("trigger_engine") \
                if isinstance(extras, dict) else None
            if engine is None:
                from ..triggers.engine import TriggerEngine

                engine = TriggerEngine(
                    ctx.db, ctx,
                    send_message=extras.get("trigger_send_message"))
            return {"fire": engine._fire_by_id(
                str(trigger_id),
                {"source": "schedule", "via": "scheduler"})}
        return _wrap(_go)
    _simple("reminder_snooze",
            "Snooze a reminder by minutes from now (re-arms as one-shot).",
            write, {**_ref, "minutes": "float (optional) — default 15"},
            lambda ref, minutes=15: _wrap(lambda: {"reminder":
                _scheduler(registry).update_job(
                    ref, spec="at " + (datetime.now()
                                       + timedelta(minutes=float(minutes))
                                       ).strftime("%Y-%m-%d %H:%M:%S"))}))
