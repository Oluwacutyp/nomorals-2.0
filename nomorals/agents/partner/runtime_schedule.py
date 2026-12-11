"""RuntimeScheduleMixin: PartnerRuntime command group (schedule)."""

from __future__ import annotations

import json
import time
from typing import Any, Callable

from .failures import record_failure


def _notify_row_excerpt(row: Any) -> str:
    """The /notify body excerpt for one stored row (Formatting F7).

    A row stored with its presentation Doc (``doc_json``, F7)
    presents FROM the Doc through the layer: its own summary line,
    whole — never the stored canonical body sliced mid-word.  Rows
    without a Doc (every string publish, every pre-F7 row) keep the
    historical excerpt exactly.  Never raises.
    """
    try:
        raw = row.get("doc_json") if isinstance(row, dict) else None
        if raw:
            from ...social.chat.present import body_text, doc_from_json

            doc = doc_from_json(raw)
            if doc is not None:
                text = doc.summary or body_text(doc)
                first = next(
                    (line.strip() for line in str(text).splitlines()
                     if line.strip()), "")
                if first:
                    return " ".join(first.split())
    except Exception as exc:  # noqa: BLE001 - the view must never break on a row
        record_failure("runtime_schedule._notify_row_excerpt", exc)
    return str(row.get("body", "")).replace("\n", " ")[:80]

class RuntimeScheduleMixin:
    """RuntimeScheduleMixin for :class:`PartnerRuntime`."""


    def _control_schedule(self, tail: str) -> str:
        from ...core.errors import AmbiguousRef
        scheduler = self._scheduler_or_build()
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        if verb == "health":
            return self._schedule_health(scheduler)
        if verb == "runs":
            ref = " ".join(parts[1:])
            if not ref:
                return "usage: /schedule runs <name or id>"
            try:
                runs = scheduler.recent_runs(ref, limit=10)
            except AmbiguousRef as exc:
                return str(exc)
            if not runs:
                return f"no runs recorded for {ref!r}"
            lines = [f"recent runs for {ref}:"]
            for r in runs:
                # AA-67: a run that never executed (skipped/missed)
                # gets its own mark — neither success nor failure.
                mark = {"skipped": "⏭", "missed": "🕐"}.get(
                    r.get("status") or "", "✅" if r["ok"] else "❌")
                ts = time.strftime("%m-%d %H:%M",
                                   time.localtime(r["started_at"]))
                from ..job_reports import summarize_last_result

                lines.append(
                    f"  {mark} {ts} {r['seconds']}s "
                    f"[{r['trigger_source']}] "
                    f"{summarize_last_result({'last_result': r['result']}, with_mark=False)}")
            return "\n".join(lines)
        if verb in {"status", "list"}:
            jobs = scheduler.list_jobs()
            if not jobs:
                return "no scheduled jobs — /schedule add <name> <when> <action>"
            lines = ["scheduled jobs:"]
            for job in jobs[:15]:
                state = "on " if job["enabled"] else "off"
                nxt = job.get("next_run_iso") or ("past" if job["kind"] == "at" else "—")
                lines.append(f"  [{state}] {job['name']} — {job['kind']} {job['spec']} (next: {nxt})")
                extras = []
                deps = job.get("depends_on") or []
                if deps:
                    deps = deps if isinstance(deps, list) else [deps]
                    extras.append("after:" + ",".join(d[:8] for d in deps))
                    if str(job.get("depends_policy") or "all_ok") != "all_ok":
                        extras.append(f"gate:{job['depends_policy']}")
                if job.get("max_retries"):
                    extras.append(f"retry×{job['max_retries']}")
                if job.get("retry_count"):
                    extras.append(f"retrying({job['retry_count']})")
                if job.get("heavy"):
                    extras.append("heavy")
                if job.get("routine"):
                    extras.append("routine")
                if str(job.get("missed_fire_policy") or "fire_now") != "fire_now":
                    extras.append(f"missed:{job['missed_fire_policy']}")
                if str(job.get("overlap_policy") or "concurrent") != "concurrent":
                    extras.append(f"overlap:{job['overlap_policy']}")
                if extras:
                    lines[-1] += " [" + ", ".join(extras) + "]"
                if job.get("last_result"):
                    # Formatting F7: re-presented from the job row's
                    # data (job_reports) — the result's own first
                    # fact line, whole — instead of slicing the
                    # stored contract string mid-word at 80 chars.
                    # The stored string itself is untouched.
                    from ..job_reports import summarize_last_result

                    lines.append(
                        f"        last: {summarize_last_result(job)}")
            return "\n".join(lines)
        if verb == "add":
            return self._schedule_add(parts[1:], scheduler)
        if verb in {"rm", "remove"}:
            ref = " ".join(parts[1:])
            if not ref:
                return "usage: /schedule rm <name or id>"
            try:
                if scheduler.remove(ref):
                    return "removed."
                from ...social.chat.tgbot_buttons import actionable

                return actionable(
                    f"no job named {ref!r}.",
                    [[("🗓️ Scheduled jobs", "schedule list")]])
            except AmbiguousRef as exc:
                return str(exc)
        if verb in {"enable", "disable"}:
            ref = " ".join(parts[1:])
            if not ref:
                return f"usage: /schedule {verb} <name or id>"
            try:
                job = scheduler.set_enabled(ref, enabled=(verb == "enable"))
            except (LookupError, AmbiguousRef) as exc:
                return str(exc)
            return f"{job['name']} {'enabled' if job['enabled'] else 'disabled'} (next {job.get('next_run_iso') or '—'})."
        if verb == "routine":
            # /schedule routine <name or id> <on|off> — toggle the #71
            # quiet-on-success flag on an existing job (Pass #84). The
            # value is the LAST word; everything before it is the ref
            # (job names may contain spaces).
            from ..scheduler import parse_routine_word
            args = parts[1:]
            value = parse_routine_word(args[-1]) if args else None
            if len(args) < 2 or value is None:
                return "usage: /schedule routine <name or id> <on|off>"
            ref = " ".join(args[:-1])
            try:
                job = scheduler.set_routine(ref, value)
            except (LookupError, AmbiguousRef) as exc:
                return str(exc)
            return (f"{job['name']} routine "
                    f"{'on' if job['routine'] else 'off'} "
                    f"(next {job.get('next_run_iso') or '—'}).")
        if verb == "run":
            args = parts[1:]
            consume = bool(args) and args[-1].lower() == "consume" \
                and len(args) > 1
            ref = " ".join(args[:-1] if consume else args)
            if not ref:
                return "usage: /schedule run <name or id> [consume]"
            try:
                if consume:
                    try:
                        scheduler._find(ref)
                    except Exception:  # noqa: BLE001 - literal name wins
                        consume = False
                        ref = " ".join(args)
                outcome = scheduler.run_now(ref, consume=consume)
            except (LookupError, AmbiguousRef) as exc:
                return str(exc)
            return f"ran {outcome['name']}: {outcome['result'][:400]}"
        if verb == "cron":
            return self._schedule_cron(parts[1:])
        return ("usage: /schedule add <name> <when> <message|tool|command> <...> [options] | list | "
                "health | runs <name> | rm <name> | enable|disable <name> | run <name> | "
                "routine <name> <on|off> | cron <expr> [tz <IANA>] [n <1..10>]\n"
                "  when: 'at 2026-12-25 09:00' | 'every 30m' | '22:00' | 'daily 22:00 America/New_York'\n"
                "        | 'cron 0 22 * * *' (minute hour day month weekday)\n"
                "  cron: inspect an expression without creating a job — "
                "e.g. /schedule cron 0 9 * JAN MON"
                "  action: message goodnight | tool web_research {\"query\":\"ai news\"} | command python3 -V\n"
                "  options: tz <IANA> | after <job> | retry <n> [delay <secs>] | routine [on|off] "
                "(quiet on success; failures still surface)")

    def _schedule_cron(self, words: list[str]) -> str:
        """``/schedule cron <expr> [tz <IANA>] [n <k>]`` — inspect a cron
        expression without creating a job: validate it, describe it in
        plain words, list the next firings. Garbage, impossible
        expressions and unknown zones are refused by name — nothing is
        stored, nothing is silently misread.
        """
        from ...scheduler.recurrence import (
            inspect_cron,
            parse_cron_preview_args,
            render_cron_preview,
        )

        try:
            expr, timezone, n = parse_cron_preview_args(words)
            return render_cron_preview(
                inspect_cron(expr, n=n, timezone=timezone))
        except ValueError as exc:
            return (f"cron: {exc}\n"
                    "usage: /schedule cron <minute hour day month weekday> "
                    "[tz <IANA>] [n <1..10>]")

    def _schedule_health(self, scheduler: Any) -> str:
        """Owner-visible scheduler health: ``/schedule health``.

        Answers "is my scheduler alive": tick loop state, last tick,
        next fire, last job outcome, and the delivery queue (retryable /
        dead-lettered) with the live owner channels.
        """
        try:
            h = scheduler.health()
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return f"scheduler health check failed: {exc}"
        lines = ["scheduler health: "
                 + ("OK" if h.get("ok") else "DEGRADED")]
        loop_state = h.get("loop_state") or (
            "running" if h.get("running") else "not-started")
        lines.append(f"  tick loop: {loop_state}"
                     f" (every {h.get('tick_seconds', '?')}s)")
        started = h.get("started_at")
        if started:
            lines.append("  started: "
                         + time.strftime("%m-%d %H:%M", time.localtime(started)))
        age = h.get("last_tick_age_s")
        lines.append("  last tick: "
                     + (f"{age}s ago" if age is not None else "never"))
        if h.get("tick_errors"):
            lines.append(f"  tick errors: {h['tick_errors']}")
        jobs = h.get("jobs") or {}
        lines.append(f"  jobs: {jobs.get('total', 0)} total, "
                     f"{jobs.get('enabled', 0)} enabled, "
                     f"{jobs.get('due_now', 0)} due now")
        nxt = h.get("next_job")
        if nxt:
            lines.append(f"  next: {nxt['name']} at {nxt.get('next_run_iso')} "
                         f"(in {nxt.get('in_s', '?')}s)")
        last = h.get("last_job")
        if last:
            from ..job_reports import summarize_last_result

            mark = "✅" if last.get("ok") else "❌"
            lines.append(
                f"  last ran: {mark} {last['name']} — "
                f"{summarize_last_result(last, with_mark=False)}")
        d = h.get("delivery") or {}
        q = d.get("queue") or {}
        lines.append(f"  delivery queue: {q.get('retryable', 0)} retrying, "
                     f"{q.get('held', 0)} held (quiet hours), "
                     f"{q.get('dead', 0)} dead-lettered")
        live = d.get("live_owner_channels") or []
        lines.append("  live owner channels: " + (", ".join(live) or "NONE"))
        if d.get("termux_fallback"):
            lines.append("  fallback: termux-notification available "
                         "(Android shade when no chat is live)")
        for reason in h.get("reasons") or []:
            lines.append(f"  ⚠️ {reason}")
        for note in h.get("notes") or []:
            lines.append(f"  ℹ️ {note}")
        return "\n".join(lines)

    def _schedule_add(self, parts: list[str], scheduler: Any) -> str:
        """parts = the tail after 'add': [name, spec..., verb, payload...]"""
        if len(parts) < 3:
            return ("usage: /schedule add <name> <when> <message|tool|command> <...>\n"
                    "  e.g. /schedule add goodnight 22:00 message goodnight 🌙")
        name = parts[0]
        rest = parts[1:]
        payload_kind = ""
        split_at = -1
        for i, tok in enumerate(rest):
            if tok.lower() in {"message", "tool", "command"}:
                payload_kind = tok.lower()
                split_at = i
                break
        if split_at < 0:
            return "add needs an action: message <text> | tool <name> <json> | command <cmd>"
        spec = " ".join(rest[:split_at])
        payload_parts = rest[split_at + 1:]
        # ── trailing options: tz <IANA> | after <job> | depends <id1,id2> |
        #   dependspolicy <all|any|latest> | retry <n> | delay <s> |
        #   backoff <constant|linear|exponential> | missed <fire|skip|next> |
        #   overlap <skip|queue|concurrent> | timeout <s> | heavy |
        #   routine [on|off]
        # stripped from the end of the payload so free-form message text
        # isn't polluted.
        from ..scheduler import parse_routine_word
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
            if payload_parts[-1].lower() == "heavy":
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
                    return (f"routine must be on or off, got {val!r} — "
                            "e.g. '... routine on' (a bare 'routine' "
                            "also works); nothing was scheduled")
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
                mapping = {"fire": "fire_now", "skip": "skip",
                           "next": "next_only"}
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
                return "tool action needs: <tool name> <json args>"
            args: dict[str, Any] = {}
            if len(payload_parts) > 1:
                try:
                    parsed = json.loads(" ".join(payload_parts[1:]))
                    if isinstance(parsed, dict):
                        args = parsed
                except (ValueError, TypeError):
                    return "tool args must be a JSON object, e.g. {\"query\":\"ai news\"}"
            payload = {"tool": payload_parts[0], "args": args}
        else:
            if not payload_parts:
                return ("command action needs the command text — e.g. "
                        "/schedule add backup every 1h command \"python3 backup.py\"")
            payload = {"command": " ".join(payload_parts)}
        try:
            job = scheduler.add(name, spec, payload_kind, payload,
                                timezone=timezone, depends_on=depends_on,
                                depends_policy=depends_policy,
                                max_retries=max_retries, retry_delay=retry_delay,
                                backoff=backoff,
                                missed_fire_policy=missed_fire_policy,
                                overlap_policy=overlap_policy,
                                run_timeout_s=run_timeout_s, heavy=heavy,
                                routine=routine)
        except (ValueError, RuntimeError) as exc:
            return f"scheduling failed: {exc}"
        when = time.strftime("%m-%d %H:%M", time.localtime(job["next_run"]))
        extras = []
        if timezone:
            extras.append(f"tz={timezone}")
        if depends_on:
            deps = depends_on if isinstance(depends_on, list) else [depends_on]
            extras.append("after=" + ",".join(deps))
        if max_retries:
            extras.append(f"retry×{max_retries} ({backoff})")
        if missed_fire_policy != "fire_now":
            extras.append(f"missed={missed_fire_policy}")
        if overlap_policy != "concurrent":
            extras.append(f"overlap={overlap_policy}")
        if run_timeout_s:
            extras.append(f"timeout={run_timeout_s:g}s")
        if heavy:
            extras.append("heavy")
        if routine:
            extras.append("routine")
        extra_s = (" [" + ", ".join(extras) + "]") if extras else ""
        return f"⏰ scheduled {job['name']} — {job['kind']} ({spec}) — next {when}{extra_s}"

    # ── scheduler: /schedule ─────────────────────────────────────────────────
    def _scheduler_or_build(self) -> Any:
        scheduler = getattr(self, "_scheduler", None)
        if scheduler is None:
            from ..scheduler import Scheduler

            scheduler = Scheduler(self.context, gateway=self.gateway)
            self._scheduler = scheduler
        return scheduler

    # ── notifications ────────────────────────────────────────────────────────
    def _control_notify(self, arg: str) -> Any:
        """notifications — recent alerts, with delivery states.

        /notify [n]            — the board above (unchanged)
        /notify decisions [n]  — every recent publish decision with
                                 its verdict + reason; suppressed and
                                 held included (doc 15 P6)
        /notify why <n>        — the full chain behind board row <n>:
                                 producer, fact asserted, decision,
                                 routing, release checks, delivery ack
        /notify why decision <n> — the same chain for decisions-
                                 board row <n> (how a suppressed or
                                 held alert is explained)
        /notify coverage       — candidate coverage in owner terms
        """
        from ..notifier import Notifier

        notifier = Notifier(self.context, self.gateway)
        text = (arg or "").strip()
        low = text.lower()
        if low == "coverage":
            from .. import inspection

            return inspection.render_coverage(
                notifier.candidate_coverage())
        if low == "decisions" or low.startswith("decisions "):
            from .. import inspection

            tail = text[len("decisions"):].strip()
            limit = int(tail) if tail.isdigit() else 15
            entries = notifier.decision_journal(limit=limit)
            rendered = inspection.render_decisions(entries)
            if not entries:
                return rendered
            # One Why button per board row — the payload is the
            # typed chain-walk for that row (same journal, same
            # newest-first numbering _notify_why resolves).
            from ...social.chat.tgbot_buttons import actionable, grid_layout
            buttons = [
                (f"❓ Why #{idx}", f"notify why decision {idx}")
                for idx in range(1, len(entries) + 1)]
            return actionable(rendered, grid_layout([buttons]))
        if low == "why" or low.startswith("why "):
            return self._notify_why(notifier, text[3:].strip())
        limit = int(text) if text.isdigit() else 10
        rows = notifier.recent(limit)
        if not rows:
            return "no notifications yet — arena builds, research, news and tasks land here."
        marks = {"sent": "✓", "failed": "✗", "pending": "…",
                 "held-quiet-hours": "⏸", "disabled": "⊘",
                 "muted": "⊘", "deduped": "⤺", "dead": "✖",
                 "digest": "▤", "logged": "·"}
        attempt_marks = {"sent": "✓", "failed": "✗", "skipped": "…"}
        lines = [f"notifications ({len(rows)}):"]
        for row in rows:
            when = time.strftime("%m-%d %H:%M", time.localtime(row.get("created_at", 0)))
            state = row.get("delivery_state") or (
                "sent" if row.get("delivered") else "pending")
            mark = marks.get(state, "?")
            body = _notify_row_excerpt(row)
            lines.append(f"  {when} [{row.get('kind')}] {mark} {state} "
                         f"{row.get('title', '')[:50]}")
            if body:
                lines.append(f"      {body}")
            # Honest delivery detail: per-channel attempts (sent via
            # which channel, or WHY each target didn't land) instead of
            # a bare ✗ failed.  Kept compact — at most 3 attempt lines.
            if state in ("failed", "dead", "sent"):
                try:
                    attempts = notifier.delivery_attempts(
                        str(row.get("id") or ""))[:3]
                except Exception as exc:  # noqa: BLE001 - detail is best-effort
                    record_failure("runtime_schedule._control_notify", exc)
                    attempts = []
                for a in attempts:
                    amark = attempt_marks.get(str(a.get("state") or ""), "?")
                    where = (f"{a.get('platform')}:{a.get('chat_id')}"
                             if a.get("platform") else
                             f"entry {a.get('source')!r}")
                    detail = ""
                    if a.get("state") == "sent" and a.get("message_id"):
                        detail = f" (msg {a.get('message_id')})"
                    elif a.get("error"):
                        detail = f" — {str(a.get('error'))[:90]}"
                    lines.append(f"      ↳ {amark} {where}"
                                 f"{detail}")
        lines.append("states: ✓sent ✗failed …pending ⏸held-quiet-hours "
                     "⊘disabled/muted ⤺deduped ✖dead ▤digest ·logged "
                     "(alert policy: digest = batched here, logged = "
                     "silent housekeeping) — see `nm briefing status`")
        return "\n".join(lines)

    def _notify_why(self, notifier: Any, rest: str) -> str:
        """The /notify why grammar (doc 15 P6):

        why              — the most recent decision, explained
        why decision <n> — decisions-board row <n>, explained
        why <n>          — /notify board row <n>, explained via the
                           decision record it came from (or the
                           honest no-record answer when it has none)
        """
        from .. import inspection

        db = self.context.db
        parts = rest.split()
        if parts and parts[0].lower() == "decision":
            entries = notifier.decision_journal(limit=50)
            if not entries:
                return "no decisions recorded yet — nothing to explain."
            n = 1
            if len(parts) > 1:
                if not parts[1].isdigit():
                    return ("usage: /notify why decision <n> — <n> is "
                            "a row on /notify decisions")
                n = int(parts[1])
            if not 1 <= n <= len(entries):
                return (f"decision #{n} isn't on the board — "
                        f"{len(entries)} decision(s) recorded")
            row = inspection.candidate_row_for(
                db, entries[n - 1].get("event_id", ""))
            if row is None:
                return ("that decision's evidence record has aged "
                        "out of the journal — the decision itself is "
                        "on /notify decisions")
            return inspection.render_why(row)
        if parts and not parts[0].isdigit():
            return ("usage: /notify why <n> (a /notify board row) · "
                    "/notify why decision <n> (a /notify decisions "
                    "row) · /notify why (the latest decision)")
        rows = notifier.recent(50)
        if not rows:
            return ("no notifications yet — nothing to explain. "
                    "/notify decisions shows what the gate decided "
                    "even when nothing was sent")
        n = int(parts[0]) if parts else 0
        if n == 0:
            entries = notifier.decision_journal(limit=1)
            if not entries:
                return "no decisions recorded yet — nothing to explain."
            row = inspection.candidate_row_for(
                db, entries[0].get("event_id", ""))
            if row is None:
                return ("the latest decision's evidence record has "
                        "aged out of the journal")
            return inspection.render_why(row)
        if not 1 <= n <= len(rows):
            return (f"notification #{n} isn't in the recent list — "
                    f"{len(rows)} row(s) on record")
        notification = rows[n - 1]
        row = inspection.why_for_notification(
            db, str(notification.get("id") or ""))
        if row is None:
            return inspection.render_why_missing(notification)
        return inspection.render_why(row)

    def _control_proactive(self, arg: str) -> str:
        """Owner-only: show the proactive push-send switches and the
        delivery states of recent proactive sends (briefing + watcher
        alerts).  Proactive messages go to the owner's DMs only — this
        command just reports; toggles are env vars (see /help)."""
        from ..morning_briefing import proactive_status

        payload = proactive_status(self.context)
        s = payload["settings"]
        marks = {"sent": "✓", "failed": "✗", "pending": "…",
                 "held-quiet-hours": "⏸", "disabled": "⊘",
                 "muted": "⊘", "deduped": "⤺", "dead": "✖"}
        lines = [
            "she speaks first — proactive push sends (owner DMs only):",
            f"  master:   {'ON' if s['proactive_enabled'] else 'OFF'}"
            "  (NM_PARTNER_PROACTIVE_ENABLED=0 silences everything)",
            f"  briefing: {'ON' if s['proactive_briefing'] else 'OFF'}"
            f"  daily {s['briefing_time']} ({s['timezone']})",
            f"  watchers: {'ON' if s['proactive_watchers'] else 'OFF'}",
            f"  quiet hours: {s['quiet_hours']} — watcher alerts hold, "
            "the scheduled briefing still goes out",
        ]
        recent = payload["recent"]
        counts = payload.get("counts") or {}
        if counts:
            agg = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
            lines.append(f"  last 24h: {agg}")
        health = payload.get("health") or {}
        for reason in health.get("degraded", []):
            lines.append(f"  ⚠️ degraded: {reason}")
        if not recent:
            lines.append("no proactive sends recorded yet")
        else:
            lines.append("recent sends:")
            for r in recent:
                when = time.strftime(
                    "%m-%d %H:%M", time.localtime(r.get("created_at", 0)))
                state = r.get("delivery_state", "?")
                lines.append(f"  {when} [{r.get('kind')}] "
                             f"{marks.get(state, '?')} {state} — "
                             f"{r.get('title', '')[:60]}")
        return "\n".join(lines)

    # ── directives (direct instructions to the core) ─────────────────────────
    def _control_task(self, tail: str, chat_key: str) -> str:
        from ..directives import DirectivesAgent
        from ..notifier import Notifier

        agent = DirectivesAgent(self.context, notifier=Notifier(self.context, self.gateway))
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "list"
        if verb == "add":
            text = " ".join(parts[1:]).strip()
            if not text:
                return "usage: /task add <instruction>"
            # wave 68 (F2): substantial task instructions pass through the
            # structuring sub-agent — the stored directive becomes the
            # god-tier spec (objective, steps, done-means), not the raw line.
            # wave 68 (F2): substantial task instructions pass through the
            # structuring sub-agent — the queued directive becomes the
            # god-tier spec (objective, steps, done-means), not the raw line.
            queued, brief_note = text, ""
            try:
                from ..brief import BriefAgent
                # pass #67: EVERY queued instruction is structured —
                # the old should_brief length gate let short asks into
                # the queue as raw prose while long ones got the spec.
                brief = BriefAgent(self.context).refine(text, kind="task")
                if brief.by == "model" and brief.objective:
                    queued = brief.as_goal()
                    brief_note = f" (structured: {len(brief.steps)} steps)"
                elif brief.by == "heuristic":
                    brief_note = " (structured heuristically)"
            except Exception as exc:  # noqa: BLE001 - structuring must never block the queue
                record_failure("runtime_schedule._control_task:523", exc)
            result = agent.add(queued)
            if not result.get("ok"):
                return f"could not add: {result.get('error')}"
            from ...social.chat.tgbot_buttons import actionable

            return actionable(
                f"queued {result['id'][:8]}: “{text[:70]}”{brief_note}",
                [[("▶️ Run it now", f"task run {result['id']}")]])
        if verb == "run":
            did = parts[1] if len(parts) > 1 else ""
            chat = self._ref_from_key(chat_key)
            try:
                self.gateway.send(chat.platform, chat, "⏳ executing directive…")
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_schedule._control_task:535", exc)
            result = agent.run(did)
            if not result.get("ok"):
                return f"task: {result.get('error')}"
            text = f"✅ {result['id'][:8]} done:\n{str(result.get('result', ''))[:3000]}"
            return self._send_long_checked(
                chat.platform, chat, text,
                title="task", frame_title="task")
        if verb == "list":
            return agent.format_list(agent.list(15))
        return "usage: /task add <instruction> | /task run [id] | /task list"
