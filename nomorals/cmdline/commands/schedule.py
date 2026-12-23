"""``nm schedule`` — CLI mirror of the ``/schedule`` chat command.

Manages the same in-process cron-style jobs (the ``schedule_jobs`` table
the chat command writes to): at / every / daily, with
``message | tool | command`` actions.

    nm schedule list [page|all] [per n] [state] [filter] [--json]
    nm schedule status [name-or-id] [--json]
    nm schedule health [--json]
    nm schedule explain <name-or-id> [--json]
    nm schedule preview <name-or-id> [n] [--json]
    nm schedule runs <name-or-id> [n] [--json]
    nm schedule update <name-or-id> key=value … [--json]
    nm schedule pause|resume <name-or-id> [recompute|fire_now|missed_policy]
    nm schedule revive <name-or-id|dead> [now]
    nm schedule add <name> <when> message <text...>
    nm schedule add <name> <when> tool <tool-name> [<json-args>]
    nm schedule add <name> <when> command <shell-command...>
    nm schedule rm <name-or-id>
    nm schedule enable|disable <name-or-id>
    nm schedule routine <name-or-id> <on|off>
    nm schedule run <name-or-id> [consume]
    nm schedule cron <minute hour day month weekday> [tz <IANA>] [n <1..10>] [--json]
    nm schedule migrate [--dry-run] [--json]

``when``: 'at 2026-12-25 09:00' | 'every 30m' | 'daily 02:00' | '22:00' | '30m'

The ``cron`` verb inspects an expression WITHOUT creating a job:
validates it, describes it in plain words, lists the next firings.
Month names work (``JAN``–``DEC``, full names too), as do day names.

The ``migrate`` verb moves live rows from the retired legacy
scheduler store onto this canonical engine (exactly once, never
silently dropping a job); ``--dry-run`` previews without writing.

The ``add`` argument parsing is identical to ``/schedule add``: every word
after ``<name>`` up to the first ``message|tool|command`` keyword is the
``when`` spec, and the rest is the payload.
"""

from __future__ import annotations

__all__ = [
    "_cmd_schedule",
]

import contextlib
import json
import sys
import time
from typing import Any


def _scheduler(context: Any):
    """The single access point: SchedulerFacade over the canonical
    agent engine (context's facade when wired, else built here)."""
    facade = getattr(context, "scheduler_facade", None)
    if facade is not None:
        return facade.agent_scheduler
    from ...agents.scheduler import Scheduler, parse_schedule_spec
    from ...scheduler.facade import SchedulerFacade

    agent = Scheduler(context)
    facade = SchedulerFacade(agent_scheduler=agent,
                             spec_parser=parse_schedule_spec,
                             backend="agent")
    with contextlib.suppress(Exception):  # frozen context stand-ins
        context.scheduler_facade = facade
    return facade.agent_scheduler


def _facade(context: Any):
    _scheduler(context)
    return getattr(context, "scheduler_facade", None)


def _usage() -> int:
    print("usage: nm schedule list [page|all] [per n] [enabled|disabled|failed|overdue|routine|heavy] [filter] [--json]\n"
          "       nm schedule status [name-or-id] [--json]\n"
          "       nm schedule health [--json]\n"
          "       nm schedule explain <name-or-id> [--json]\n"
          "       nm schedule preview <name-or-id> [n] [--json]\n"
          "       nm schedule runs <name-or-id> [n] [--json]\n"
          "       nm schedule update <name-or-id> key=value … [--json]\n"
          "       nm schedule pause|resume <name-or-id> [recompute|fire_now|missed_policy]\n"
          "       nm schedule revive <name-or-id|dead> [now]\n"
          "       nm schedule add <name> <when> message <text...> |\n"
          "                              tool <tool-name> [<json-args>] |\n"
          "                              command <shell-command...>\n"
          "                              [tz <IANA>] [after <job>] [depends <id1,id2>]\n"
          "                              [dependspolicy <all|any|latest>] [retry <n>] [delay <s>]\n"
          "                              [backoff <constant|linear|exponential>] [missed <fire|skip|next>]\n"
          "                              [overlap <skip|queue|concurrent>] [timeout <s>] [heavy]\n"
          "                              [routine [on|off]]  (quiet on success; failures still surface)\n"
          "       nm schedule rm <name-or-id>\n"
          "       nm schedule enable|disable <name-or-id>\n"
          "       nm schedule routine <name-or-id> <on|off>\n"
          "       nm schedule run <name-or-id> [consume]\n"
          "       nm schedule cron <minute hour day month weekday> "
          "[tz <IANA>] [n <1..10>] [--json]\n"
          "       nm schedule migrate [--dry-run] [--json]\n"
          "when: 'at 2026-12-25 09:00' | 'every 30m' | 'daily 02:00' | "
          "'22:00' | '30m' | 'daily 22:00 America/New_York' | 'cron 0 22 * * *'",
          file=sys.stderr)
    return 2


def _cmd_schedule(args: Any, context: Any) -> int:
    """Route ``nm schedule <verb>``."""
    words = list(getattr(args, "task", None) or [])
    if not words:
        return _usage()
    verb = words[0].lower()
    try:
        if verb in ("list", "status"):
            if verb == "status" and len(words) > 1:
                return _schedule_explain(args, context, words[1:])
            return _schedule_list(args, context, words[1:])
        if verb in ("explain", "why"):
            return _schedule_explain(args, context, words[1:])
        if verb in ("preview", "next"):
            return _schedule_preview(args, context, words[1:])
        if verb in ("update", "edit"):
            return _schedule_update(args, context, words[1:])
        if verb in ("pause", "resume"):
            return _schedule_pause_resume(context, words[1:], verb)
        if verb == "revive":
            return _schedule_revive(context, words[1:])
        if verb == "health":
            return _schedule_health(args, context)
        if verb == "runs":
            return _schedule_runs(args, context, words[1:])
        if verb == "add":
            return _schedule_add(context, words[1:])
        if verb in ("rm", "remove", "cancel"):
            return _schedule_remove(context, words[1:])
        if verb in ("enable", "disable"):
            return _schedule_enable(context, words[1:], enabled=(verb == "enable"))
        if verb == "routine":
            return _schedule_routine(context, words[1:])
        if verb == "run":
            return _schedule_run(context, words[1:])
        if verb == "cron":
            return _schedule_cron(args, words[1:])
        if verb == "migrate":
            return _schedule_migrate(args, context, words[1:])
    except Exception as exc:  # noqa: BLE001 - fail fast with the real error
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"unknown schedule verb: {verb}", file=sys.stderr)
    return 2


def _schedule_migrate(args: Any, context: Any,
                      words: list[str] | None = None) -> int:
    """``nm schedule migrate [--dry-run] [--json]``.

    Move live rows from the retired legacy scheduler store
    (``scheduled_tasks`` / ``cron_jobs`` / ``reminders``) onto the
    canonical engine — exactly once, never silently dropping a job.
    ``--dry-run`` previews without writing. Unmigratable rows are
    listed with their reason and left in place.
    """
    from ...scheduler.migration import migrate_legacy_jobs

    dry_run = bool(getattr(args, "dry_run", False) or (
        words and any(
            w in ("--dry-run", "--dryrun", "dry-run", "dryrun")
            for w in words)))
    try:
        result = migrate_legacy_jobs(
            getattr(context, "db", None), _scheduler(context),
            dry_run=dry_run)
    except Exception as exc:  # noqa: BLE001 - fail fast with the error
        print(f"migrate failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1
    if _as_json(args):
        print(json.dumps(result, indent=2, default=str))
        return 0
    migrated = result.get("migrated") or []
    already = result.get("already") or []
    unmigrated = result.get("unmigrated") or []
    caveats = result.get("caveats") or []
    print(f"legacy store: {'present' if result.get('tables_present') else 'absent (nothing to migrate)'}")
    print(f"  live rows: {result.get('live_rows', 0)}, "
          f"terminal (history): {result.get('terminal_rows', 0)}, "
          f"already migrated: {result.get('already_migrated_rows', 0)}")
    if dry_run:
        print("  DRY RUN — nothing written")
    print(f"  migrated: {len(migrated)}, already there: {len(already)}, "
          f"unmigrated: {len(unmigrated)}")
    for row in migrated:
        print(f"  ✅ {row.get('task_id')} ({row.get('kind')}) "
              f"-> {row.get('canonical_name')}")
    for row in already:
        print(f"  ➡️ {row.get('task_id')} ({row.get('kind')}): "
              f"{row.get('reason')}")
    for row in unmigrated:
        print(f"  ⚠️ {row.get('task_id')} ({row.get('kind')}): "
              f"{row.get('reason')}")
    for row in caveats:
        print(f"  ℹ️ {row.get('task_id')}: {row.get('note')}")
    return 0


def _schedule_cron(args: Any, words: list[str]) -> int:
    """``nm schedule cron <expr> [tz <IANA>] [n <1..10>] [--json]``.

    Inspect a cron expression without creating a job: validate it,
    describe it in plain words, list the next firings. Garbage,
    impossible expressions and unknown zones are refused by name
    (exit 1, message on stderr) — nothing is stored.
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from ...scheduler.recurrence import (
        inspect_cron,
        parse_cron_preview_args,
        render_cron_preview,
    )

    try:
        expr, timezone, n = parse_cron_preview_args(words)
        result = inspect_cron(expr, n=n, timezone=timezone)
    except ValueError as exc:
        print(f"cron: {exc}", file=sys.stderr)
        return 1
    if _as_json(args):
        frame = ZoneInfo(timezone) if timezone else None
        print(json.dumps({
            "expression": result["expression"],
            "description": result["description"],
            "timezone": result["timezone"],
            "next": [
                (datetime.fromtimestamp(ts, tz=frame).isoformat()
                 if frame is not None
                 else datetime.fromtimestamp(ts).isoformat())
                for ts in result["next"]
            ],
        }, indent=2))
        return 0
    print(render_cron_preview(result))
    return 0


def _as_json(args: Any) -> bool:
    return bool(getattr(args, "json", False))


def _schedule_list(args: Any, context: Any, words: list[str] | None = None) -> int:
    from ...agents.scheduler_surfaces import parse_list_args, render_list

    try:
        opts = parse_list_args(words or [])
    except ValueError as exc:
        print(f"schedule list: {exc}", file=sys.stderr)
        return 2
    result = _scheduler(context).list_page(**opts)
    if _as_json(args):
        print(json.dumps(result, indent=2, default=str))
        return 0
    if not result["total"]:
        print("no scheduled jobs — nm schedule add <name> <when> message <text>")
        return 0
    print(render_list(result, prefix="nm schedule"))
    return 0


def _schedule_explain(args: Any, context: Any, rest: list[str]) -> int:
    if not rest:
        print("usage: nm schedule explain <name-or-id>", file=sys.stderr)
        return 2
    from ...agents.scheduler_surfaces import render_explain
    from ...core.errors import AmbiguousRef

    try:
        data = _scheduler(context).explain(" ".join(rest))
    except (LookupError, AmbiguousRef) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if _as_json(args):
        print(json.dumps(data, indent=2, default=str))
        return 0
    print(render_explain(data, prefix="nm schedule"))
    return 0


def _schedule_preview(args: Any, context: Any, rest: list[str]) -> int:
    n = 5
    if rest and rest[-1].isdigit() and len(rest) > 1:
        n, rest = int(rest[-1]), rest[:-1]
    if not rest:
        print("usage: nm schedule preview <name-or-id> [n]", file=sys.stderr)
        return 2
    from ...agents.scheduler_surfaces import render_preview
    from ...core.errors import AmbiguousRef

    try:
        data = _scheduler(context).preview(" ".join(rest), n)
    except (LookupError, AmbiguousRef, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if _as_json(args):
        print(json.dumps(data, indent=2, default=str))
        return 0
    print(render_preview(data, prefix="nm schedule"))
    return 0


def _schedule_update(args: Any, context: Any, rest: list[str]) -> int:
    from ...agents.scheduler_surfaces import parse_update_args
    from ...core.errors import AmbiguousRef

    try:
        ref, fields = parse_update_args(rest)
        job = _scheduler(context).update_job(ref, **fields)
    except (LookupError, AmbiguousRef, ValueError) as exc:
        print(f"schedule update: {exc}", file=sys.stderr)
        return 1
    if _as_json(args):
        print(json.dumps(job, indent=2, default=str))
        return 0
    print(f"{job['name']} updated ({', '.join(sorted(fields))}) — "
          f"{job['kind']} {job['spec']} (next {job.get('next_run_iso') or '—'}).")
    print(f"  `nm schedule explain {job['name']}`")
    return 0


def _schedule_pause_resume(context: Any, rest: list[str], verb: str) -> int:
    enable_missed = None
    if rest and rest[-1].lower() in {"recompute", "fire_now", "missed_policy"} \
            and len(rest) > 1:
        enable_missed, rest = rest[-1].lower(), rest[:-1]
    if not rest:
        print(f"usage: nm schedule {verb} <name-or-id>", file=sys.stderr)
        return 2
    from ...core.errors import AmbiguousRef

    sched = _scheduler(context)
    try:
        job = (sched.pause(" ".join(rest)) if verb == "pause"
               else sched.resume(" ".join(rest), enable_missed=enable_missed))
    except (LookupError, AmbiguousRef, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"{job['name']} {'paused' if verb == 'pause' else 'resumed'} "
          f"(next {job.get('next_run_iso') or '—'}).")
    return 0


def _schedule_revive(context: Any, rest: list[str]) -> int:
    when = "recompute"
    if rest and rest[-1].lower() in {"now", "recompute"} and len(rest) > 1:
        when, rest = rest[-1].lower(), rest[:-1]
    if not rest:
        print("usage: nm schedule revive <name-or-id|dead> [now]",
              file=sys.stderr)
        return 2
    from ...core.errors import AmbiguousRef

    sched = _scheduler(context)
    ref = " ".join(rest)
    if ref.lower() in {"dead", "dead-lettered", "dead_letters"}:
        print(f"revived {sched.revive_dead_letters()} dead-lettered "
              "notification(s) — redelivery sweep will retry them.")
        return 0
    try:
        job = sched.revive(ref, when=when)
    except (LookupError, AmbiguousRef, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"{job['name']} revived — enabled, claim/retry cleared "
          f"(next {job.get('next_run_iso') or '—'}).")
    return 0


def _schedule_health(args: Any, context: Any) -> int:
    """``nm schedule health`` — scheduler + delivery health snapshot."""
    try:
        h = _scheduler(context).health()
    except Exception as exc:  # noqa: BLE001 - health must never raise
        print(f"scheduler health check failed: {exc}", file=sys.stderr)
        return 1
    if _as_json(args):
        print(json.dumps(h, indent=2, default=str))
        return 0
    print("scheduler health:", "OK" if h.get("ok") else "DEGRADED")
    loop_state = h.get("loop_state") or (
        "running" if h.get("running") else "not-started")
    print(f"  tick loop: {loop_state} (every {h.get('tick_seconds', '?')}s)")
    age = h.get("last_tick_age_s")
    print("  last tick (this process):",
          f"{age}s ago" if age is not None else "never")
    hb = h.get("daemon_heartbeat") or {}
    if hb.get("last_tick_at"):
        print(f"  daemon heartbeat: {hb.get('age_s')}s ago "
              f"(pid {hb.get('pid')}, "
              f"{'alive' if hb.get('alive') else 'STALE — no live runtime'})")
    else:
        print("  daemon heartbeat: none recorded — no runtime has "
              "ticked against this DB yet")
    jobs = h.get("jobs") or {}
    print(f"  jobs: {jobs.get('total', 0)} total, {jobs.get('enabled', 0)} "
          f"enabled, {jobs.get('due_now', 0)} due now")
    nxt = h.get("next_job")
    if nxt:
        print(f"  next: {nxt['name']} at {nxt.get('next_run_iso')} "
              f"(in {nxt.get('in_s', '?')}s)")
    last = h.get("last_job")
    if last:
        from ...agents.job_reports import summarize_last_result

        print(f"  last ran: {'✅' if last.get('ok') else '❌'} {last['name']} — "
              f"{summarize_last_result(last, with_mark=False)}")
    d = h.get("delivery") or {}
    q = d.get("queue") or {}
    print(f"  delivery queue: {q.get('retryable', 0)} retrying, "
          f"{q.get('held', 0)} held (quiet hours), "
          f"{q.get('dead', 0)} dead-lettered")
    live = d.get("live_owner_channels") or []
    print("  live owner channels:", ", ".join(live) or "NONE")
    if d.get("termux_fallback"):
        print("  fallback: termux-notification available")
    for reason in h.get("reasons") or []:
        print(f"  ⚠️ {reason}")
    for note in h.get("notes") or []:
        print(f"  ℹ️ {note}")
    for label, key in (("❌ failing", "failing"), ("⏰ overdue", "overdue"),
                       ("💀 dead", "dead_jobs")):
        for job in h.get(key) or []:
            print(f"  {label}: {job['name']}")
    for name in h.get("stuck_claims") or []:
        print(f"  🔒 stuck claim: {name}")
    from ...agents.scheduler_surfaces import health_fix_commands

    print("copyable fix commands:")
    for cmd in health_fix_commands(h, prefix="nm schedule"):
        print(f"  `{cmd}`")
    return 0


def _schedule_add(context: Any, parts: list[str]) -> int:
    """parts = the tail after 'add': [name, spec..., message|tool|command, ...]."""
    if len(parts) < 3:
        print("usage: nm schedule add <name> <when> message <text...> |\n"
              "                              tool <tool-name> [<json-args>] |\n"
              "                              command <shell-command...>\n"
              "  e.g. nm schedule add goodnight 22:00 message goodnight",
              file=sys.stderr)
        return 2
    from ...agents.scheduler_surfaces import parse_add_name

    name, rest = parse_add_name(parts)
    payload_kind = ""
    split_at = -1
    for i, tok in enumerate(rest):
        if tok.lower() in {"message", "tool", "command"}:
            payload_kind = tok.lower()
            split_at = i
            break
    if split_at < 0:
        print("add needs an action: message <text> | tool <name> [<json-args>] | "
              "command <cmd>", file=sys.stderr)
        return 2
    spec = " ".join(rest[:split_at])
    payload_parts = rest[split_at + 1:]
    # trailing options: tz <IANA> | after <job> | depends <id1,id2> |
    #   dependspolicy <all|any|latest> | retry <n> | delay <s> |
    #   backoff <constant|linear|exponential> | missed <fire|skip|next> |
    #   overlap <skip|queue|concurrent> | timeout <s> | heavy |
    #   routine [on|off]
    from ...agents.scheduler import parse_routine_word
    timezone, depends_on = "", ""
    depends_policy = "all_ok"
    max_retries, retry_delay = 0, 60.0
    backoff = "exponential"
    missed_fire_policy = "fire_now"
    overlap_policy = "concurrent"
    run_timeout_s = 0.0
    heavy = False
    routine = False
    while payload_parts:
        # single-word flag
        if payload_parts[-1].lower() == "heavy" and len(payload_parts) >= 1:
            # 'heavy' takes no value; only valid as the last token or
            # followed by another option key
            heavy = True
            payload_parts = payload_parts[:-1]
            continue
        if payload_parts[-1].lower() == "routine":
            # bare flag, the `heavy` idiom: quiet on success
            routine = True
            payload_parts = payload_parts[:-1]
            continue
        if len(payload_parts) < 2:
            break
        key = payload_parts[-2].lower()
        val = payload_parts[-1]
        if key == "routine":
            parsed_routine = parse_routine_word(val)
            if parsed_routine is None:
                print(f"routine must be on or off, got {val!r} — "
                      "e.g. 'routine on' (a bare 'routine' also works); "
                      "nothing was scheduled", file=sys.stderr)
                return 2
            routine = parsed_routine
            payload_parts = payload_parts[:-2]
            continue
        if key == "tz":
            timezone = val
            payload_parts = payload_parts[:-2]
        elif key == "after":
            depends_on = val
            payload_parts = payload_parts[:-2]
        elif key == "depends":
            depends_on = [d.strip() for d in val.split(",") if d.strip()]
            payload_parts = payload_parts[:-2]
        elif key == "dependspolicy":
            if val.lower() not in {"all", "any", "latest"}:
                break
            depends_policy = {"all": "all_ok", "any": "any_ok",
                              "latest": "latest_ok"}[val.lower()]
            payload_parts = payload_parts[:-2]
        elif key == "retry":
            try:
                max_retries = max(0, int(val))
            except ValueError:
                break
            payload_parts = payload_parts[:-2]
        elif key == "delay":
            try:
                retry_delay = max(10.0, float(val))
            except ValueError:
                break
            payload_parts = payload_parts[:-2]
        elif key == "backoff":
            if val.lower() not in {"constant", "linear", "exponential"}:
                break
            backoff = val.lower()
            payload_parts = payload_parts[:-2]
        elif key == "missed":
            mapping = {"fire": "fire_now", "skip": "skip", "next": "next_only"}
            if val.lower() not in mapping:
                break
            missed_fire_policy = mapping[val.lower()]
            payload_parts = payload_parts[:-2]
        elif key == "overlap":
            if val.lower() not in {"skip", "queue", "concurrent"}:
                break
            overlap_policy = val.lower()
            payload_parts = payload_parts[:-2]
        elif key == "timeout":
            try:
                run_timeout_s = max(0.0, float(val))
            except ValueError:
                break
            payload_parts = payload_parts[:-2]
        else:
            break
    payload: dict[str, Any]
    if payload_kind == "message":
        payload = {"text": " ".join(payload_parts)}
    elif payload_kind == "tool":
        if not payload_parts:
            print("tool action needs: <tool name> [<json-args>]", file=sys.stderr)
            return 2
        args: dict[str, Any] = {}
        if len(payload_parts) > 1:
            try:
                parsed = json.loads(" ".join(payload_parts[1:]))
                if isinstance(parsed, dict):
                    args = parsed
            except (ValueError, TypeError):
                print('tool args must be a JSON object, e.g. {"query":"ai news"}',
                      file=sys.stderr)
                return 2
        payload = {"tool": payload_parts[0], "args": args}
    else:
        if not payload_parts:
            print("command action needs the command text — e.g.\n"
                  "  nm schedule add backup every 1h command python3 backup.py",
                  file=sys.stderr)
            return 2
        payload = {"command": " ".join(payload_parts)}
    try:
        job = _facade(context).add_agent_job(name, spec, payload_kind, payload,
                        timezone=timezone, depends_on=depends_on,
                        depends_policy=depends_policy,
                        max_retries=max_retries, retry_delay=retry_delay,
                        backoff=backoff,
                        missed_fire_policy=missed_fire_policy,
                        overlap_policy=overlap_policy,
                        run_timeout_s=run_timeout_s, heavy=heavy,
                        routine=routine)
    except (ValueError, RuntimeError) as exc:
        print(f"scheduling failed: {exc}", file=sys.stderr)
        return 1
    when = time.strftime("%m-%d %H:%M", time.localtime(job["next_run"]))
    marker = " [routine]" if routine else ""
    print(f"scheduled {job['name']} — {job['kind']} ({spec}) — "
          f"next {when}{marker}")
    note = _scheduler(context).disabled_note()
    if note:
        print(note)
    return 0


def _schedule_runs(args: Any, context: Any, rest: list[str]) -> int:
    """``nm schedule runs <name-or-id>`` — per-execution history."""
    if not rest:
        print("usage: nm schedule runs <name-or-id>", file=sys.stderr)
        return 2
    from ...core.errors import AmbiguousRef

    limit = 15
    if rest and rest[-1].isdigit() and len(rest) > 1:
        limit, rest = int(rest[-1]), rest[:-1]
    ref = " ".join(rest)
    sched = _scheduler(context)
    try:
        runs = sched.recent_runs(ref, limit=limit)
    except AmbiguousRef as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if not runs:
        print(f"no runs recorded for {ref!r}")
        return 0
    if _as_json(args):
        print(json.dumps(runs, indent=2, default=str))
        return 0
    print(f"recent runs for {ref}:")
    for r in runs:
        ts = time.strftime("%m-%d %H:%M", time.localtime(r["started_at"]))
        # AA-67: a run that never executed (skipped/missed) gets its
        # own mark — neither success nor failure.
        mark = {"skipped": "⏭", "missed": "🕐"}.get(
            r.get("status") or "", "✅" if r["ok"] else "❌")
        print(f"  {mark} {ts} {r['seconds']}s [{r['trigger_source']}] "
              f"{r['result'][:90]}")
    return 0


def _schedule_remove(context: Any, rest: list[str]) -> int:
    if not rest:
        print("usage: nm schedule rm <name-or-id>", file=sys.stderr)
        return 2
    from ...core.errors import AmbiguousRef

    ref = " ".join(rest)
    sched = _scheduler(context)
    try:
        removed = sched.remove(ref)
    except AmbiguousRef as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if not removed:
        print(f"no job named {ref!r} — nm schedule list to see the jobs",
              file=sys.stderr)
        return 1
    print("removed.")
    return 0


def _schedule_enable(context: Any, rest: list[str], enabled: bool) -> int:
    verb = "enable" if enabled else "disable"
    if not rest:
        print(f"usage: nm schedule {verb} <name-or-id>", file=sys.stderr)
        return 2
    from ...core.errors import AmbiguousRef

    ref = " ".join(rest)
    sched = _scheduler(context)
    try:
        job = sched.set_enabled(ref, enabled=enabled)
    except (LookupError, AmbiguousRef) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"{job['name']} {'enabled' if job['enabled'] else 'disabled'} "
          f"(next {job.get('next_run_iso') or '—'}).")
    return 0


def _schedule_routine(context: Any, rest: list[str]) -> int:
    """``nm schedule routine <name-or-id> <on|off>`` — toggle the #71
    quiet-on-success flag on an existing job (Pass #84)."""
    from ...agents.scheduler import parse_routine_word
    from ...core.errors import AmbiguousRef

    value = parse_routine_word(rest[-1]) if rest else None
    if len(rest) < 2 or value is None:
        print("usage: nm schedule routine <name-or-id> <on|off>",
              file=sys.stderr)
        return 2
    ref = " ".join(rest[:-1])
    sched = _scheduler(context)
    try:
        job = sched.set_routine(ref, value)
    except (LookupError, AmbiguousRef) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"{job['name']} routine {'on' if job['routine'] else 'off'} "
          f"(next {job.get('next_run_iso') or '—'}).")
    return 0


def _schedule_run(context: Any, rest: list[str]) -> int:
    if not rest:
        print("usage: nm schedule run <name-or-id> [consume]", file=sys.stderr)
        return 2
    from ...core.errors import AmbiguousRef

    ref = " ".join(rest)
    consume = bool(rest) and rest[-1].lower() == "consume"
    if consume and len(rest) > 1:
        # Only treat trailing "consume" as the option when the
        # remaining ref resolves; a job literally named "... consume"
        # still wins.
        sched_probe = _scheduler(context)
        try:
            sched_probe._find(" ".join(rest[:-1]))
            ref = " ".join(rest[:-1])
        except Exception:  # noqa: BLE001
            consume = False
    elif consume:
        print("usage: nm schedule run <name-or-id> [consume] [consume]",
              file=sys.stderr)
        return 2
    facade = _facade(context)
    try:
        outcome = facade.run_agent_job(ref, consume=consume)
    except (LookupError, AmbiguousRef) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"ran {outcome['name']}: {outcome['result'][:400]}")
    return 0
