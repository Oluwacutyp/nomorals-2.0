"""RuntimeMissionMixin: PartnerRuntime command group (mission)."""

from __future__ import annotations

import threading
from typing import Any, Callable
from ...core.logging_setup import get_logger
_log = get_logger(__name__)


def _no_mission_reply(name: str):  # type: ignore[no-untyped-def]
    """The no-such-mission reply, shared by every mission verb:
    the next action (the active list) rides as a DECLARED button
    (presentation architecture), never a printed
    "/mission list …" hint."""
    from ...social.chat.tgbot_buttons import actionable

    return actionable(
        f"no mission matching {name!r}.",
        [[("📋 Active missions", "mission list")]])


#: Detailed entries per mission-list page: one page never dumps the
#: whole list into one message, and each entry carries full details
#: (name/id, kind, what it is doing, when it started, progress/state,
#: what it is waiting on) — never just the brief label.
_MISSION_LIST_PAGE_SIZE = 5


def _mission_kind(m: Any) -> str:
    """The mission's kind: its template, else its tags, else ''."""
    meta = getattr(m, "metadata", None) or {}
    template = str(meta.get("template") or "").strip()
    if template:
        return template
    tags = [str(t) for t in (getattr(m, "tags", None) or []) if str(t or "").strip()]
    return ", ".join(tags[:3])


def _mission_list_entry(store: Any, m: Any) -> str:
    """One mission's full details for /mission list.

    Name/id, kind, what it is doing (goal), when it started (and
    finished, when terminal), progress/state, and what it is waiting
    on (stall, last error, or making progress). Every line is real,
    persisted state — nothing is guessed.
    """
    from datetime import UTC, datetime

    from ...missions import StallCode

    p = store.progress(m.id)
    stall = (m.state or {}).get("stall") or {}
    name = str(m.name or "mission")
    kind = _mission_kind(m)
    goal = str(m.goal or "")
    lines = [f"🎯 {name} [{m.status}] · id {str(m.id)[:8]}"]
    what = f"{kind} — {goal}" if kind else goal
    if what:
        lines.append(str(what)[:160])
    started = datetime.fromtimestamp(
        float(m.created_at or 0.0), tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
    when = f"started {started}"
    if m.finished_at:
        when += (" · finished " + datetime.fromtimestamp(
            float(m.finished_at), tz=UTC).strftime("%Y-%m-%d %H:%M UTC"))
    lines.append(when)
    prog = (f"progress {p['steps_done']}/{p['total_steps']} steps "
            f"({p['percent']:.0f}%)")
    if p.get("current_step"):
        prog += f" · now: {p['current_step']}"
    lines.append(prog)
    if stall:
        code = stall.get("code")
        label = StallCode.LABELS.get(code, code)
        lines.append(f"waiting on: [{code}] {label} — {stall.get('message')}")
    elif p.get("last_error"):
        lines.append(f"waiting on: last error — {str(p['last_error'])[:120]}")
    elif str(m.status) in ("running", "pending", "paused"):
        lines.append("waiting on: — making progress")
    return "\n".join(lines)


class RuntimeMissionMixin:
    """RuntimeMissionMixin for :class:`PartnerRuntime`."""


    # ── missions: chat-visible progress ──────────────────────────────────────
    def _control_mission(self, tail: str, chat_key: str = "") -> str:
        """Mission progress and control, from persisted state.

        /mission status [id|name] — % complete, current step, ETA, stall reason
        /mission results [id|name] — the stored step outputs (the deliverable)
        /mission list [page] | /mission list history [page] — active
            missions, then history, 5 detailed entries per page
        /mission stall <id> <code> <message> — record a concrete blocker
        /mission clear <id>       — drop the stall record (progress resumed)
        /mission pause <id>       — freeze it (status → paused)
        /mission resume <id>      — continue it in the background
        /mission replan <id>      — paused/failed: force replan policy on and resume
        /mission cancel <id> [reason] — stop it for good (terminal)
        /mission retry <id>       — fresh attempt: cancel + requeue the goal
        /mission watch <id>       — this chat gets milestone updates
        /mission unwatch <id>     — stop milestone updates in this chat
        /mission new <template> <args> — create from a template
            (research <topic> | build <what> | fix <target>)
        """
        from ...core.errors import AmbiguousRef, NoMoralsError
        from ...missions import (
            MissionStatus,
            MissionStore,
            MissionWatchers,
            StallCode,
            render_results_text,
            render_status_text,
            wired_runner,
        )
        from ...social.chat.tgbot_buttons import actionable

        store = MissionStore(self.context.db)

        def _resolve(ref: str) -> tuple[Any, str]:
            """_find_mission with ambiguity surfaced as a chat-ready reply.

            Returns ``(mission, "")`` on success, ``(None, "")`` when
            nothing matches, and ``(None, message)`` when the reference is
            ambiguous — the message lists the candidates instead of the
            resolver guessing one.
            """
            try:
                return self._find_mission(store, ref), ""
            except AmbiguousRef as exc:
                return None, str(exc)

        usage = ("usage: /mission status [id|name] | /mission results [id|name] | "
                 "/mission list [page] | /mission list history [page] | "
                 "/mission stall <id> <code> <message> | /mission clear <id> | "
                 "/mission pause <id> | /mission resume <id> | "
                 "/mission cancel <id> [reason] | /mission retry <id> | "
                 "/mission watch <id> | /mission unwatch <id> | "
                 "/mission new <template> <args>\n"
                 f"stall codes: {', '.join(sorted(StallCode.ALL))}; "
                 "templates: research <topic> | build <what> | fix <target>")
        parts = (tail or "").strip().split(None, 1)
        verb = (parts[0] if parts else "status").lower()
        rest = parts[1] if len(parts) > 1 else ""

        if verb == "list":
            # /mission list [page] | /mission list history [page] —
            # active missions first, history behind the History button.
            # One page never dumps the whole list into one message:
            # 5 detailed entries per page, Next/Prev to walk them.
            # The list is one live session ("missions"): opening it
            # posts the message, page taps edit it in place.
            args = (rest or "").split()
            scope = "history" if args and args[0].lower() == "history" else "active"
            page = 1
            nav_given = scope == "history"
            for a in args:
                if a.isdigit():
                    page = max(1, int(a))
                    nav_given = True
            # One query, partitioned in Python: active (live) and
            # history (terminal), both newest first.
            all_rows = store.list(limit=200)
            active = [m for m in all_rows if not m.terminal]
            history = [m for m in all_rows if m.terminal]
            rows = active if scope == "active" else history
            if not rows:
                if scope == "active" and history:
                    return actionable(
                        "no active missions — the list is clear.",
                        [[("📜 History", "mission list history")]],
                        session="missions", session_edit=nav_given)
                if scope == "history" and active:
                    return actionable(
                        "no finished missions yet — nothing in history.",
                        [[("▶️ Active", "mission list")]],
                        session="missions", session_edit=nav_given)
                return ("no missions at all — start one with "
                        "/mission new <research|build|fix> …")
            total_pages = max(1, -(-len(rows) // _MISSION_LIST_PAGE_SIZE))
            page = min(page, total_pages)
            start = (page - 1) * _MISSION_LIST_PAGE_SIZE
            page_rows = rows[start:start + _MISSION_LIST_PAGE_SIZE]
            scope_name = "active" if scope == "active" else "history"
            lines = [f"missions — {scope_name} (page {page}/{total_pages}, "
                     f"{len(active)} active · {len(history)} finished):"]
            buttons: list[list[tuple[str, str]]] = []
            for m in page_rows:
                # reconcile on read: a dead runner must not show as running
                store.reconcile(m.id)
                m = store.get(m.id)
                lines.append(_mission_list_entry(store, m))
                if not m.terminal:
                    buttons.append(
                        [(f"✖️ Cancel {str(m.name or m.id)[:20]}",
                          f"mission cancel {m.id}")])
            prefix = ("mission list history" if scope == "history"
                      else "mission list")
            nav: list[tuple[str, str]] = []
            if page > 1:
                nav.append(("◀️ Prev", f"{prefix} {page - 1}"))
            if page < total_pages:
                nav.append(("Next ▶️", f"{prefix} {page + 1}"))
            if nav:
                buttons.append(nav)
            if scope == "active" and history:
                buttons.append([("📜 History", "mission list history")])
            if scope == "history" and active:
                buttons.append([("▶️ Active", "mission list")])
            return actionable("\n\n".join(lines), buttons,
                              session="missions", session_edit=nav_given)

        if verb == "status":
            mission, _amb = _resolve(rest)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(rest)
            # reconcile on read: a dead runner must not report "running"
            rec = store.reconcile(mission.id)
            text = render_status_text(store.detail(mission.id))
            if rec["changed"]:
                text = (f"⚠️ reconciled: stale 'running' → {rec['status']}: "
                        f"{rec['reason']}\n{text}")
            return text

        if verb == "results":
            mission, _amb = _resolve(rest)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(rest)
            # reconcile on read, same as status: a dead runner must not
            # label a finished mission's stored outputs "partial".
            store.reconcile(mission.id)
            mission = store.get(mission.id)
            return render_results_text(mission)

        if verb == "stall":
            sub = rest.split(None, 2)
            if len(sub) < 3:
                return ("usage: /mission stall <id|name> <code> <message>\n"
                        f"codes: {', '.join(sorted(StallCode.ALL))}")
            ref, code, message = sub
            mission, _amb = _resolve(ref)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(ref)
            if code not in StallCode.ALL:
                return (f"unknown stall code {code!r} — one of: "
                        f"{', '.join(sorted(StallCode.ALL))}")
            try:
                out = wired_runner(self.context, store=store).mark_stalled(
                    mission.id, code, message)
            except (NoMoralsError, ValueError) as exc:
                return f"couldn't mark stall: {exc}"
            stall = out["stall"] or {}
            code = stall.get("code")
            label = StallCode.LABELS.get(code, code)
            hint = StallCode.UNBLOCK_HINTS.get(code, "")
            reply = (f"⚠️ {mission.name} marked stalled [{code}]: "
                     f"{label} — {stall.get('message')}")
            if hint:
                reply += f"\nunblocks: {hint}"
            return reply

        if verb == "clear":
            mission, _amb = _resolve(rest)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(rest)
            cleared = wired_runner(self.context, store=store).clear_stalled(mission.id)
            return (f"{mission.name}: stall cleared — back in play."
                    if cleared else f"{mission.name}: no stall recorded.")

        if verb == "pause":
            mission, _amb = _resolve(rest)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(rest)
            # idempotent: double-pause is a no-op success, and a finished
            # mission is already past pausing — never an error, never a
            # state rewrite.
            if mission.status == MissionStatus.PAUSED:
                return actionable(
                    f"⏸ {mission.name}: already paused — no change.",
                    [[("▶️ Resume it",
                       f"mission resume {mission.id}")]])
            if mission.terminal:
                return (f"{mission.name} is already {mission.status} — "
                        "nothing to pause.")
            try:
                store.set_status(mission.id, MissionStatus.PAUSED)
            except (NoMoralsError, ValueError) as exc:
                return f"couldn't pause: {exc}"
            return actionable(
                f"⏸ {mission.name}: paused.",
                [[("▶️ Resume it", f"mission resume {mission.id}")]])

        if verb == "resume":
            mission, _amb = _resolve(rest)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(rest)
            # a "running" mission whose runner died is not running —
            # reconcile first so resume restarts it instead of no-op'ing
            rec = store.reconcile(mission.id)
            if rec["changed"]:
                mission = store.get(mission.id)
            if mission.terminal:
                return (f"{mission.name} is {mission.status} — terminal "
                        "missions can't resume in place; "
                        f"/mission replan {mission.id} resumes the "
                        "remaining work (completed steps are kept), or "
                        "/mission retry starts a fresh attempt.")
            # idempotent: resume of a live mission is a no-op success
            if mission.status == MissionStatus.RUNNING:
                return (f"▶ {mission.name}: already running — no change; "
                        f"/mission status {mission.id} for progress.")
            runner = wired_runner(self.context, store=store)

            def _resume_job() -> None:
                try:
                    runner.resume(mission.id)
                except Exception:  # noqa: BLE001 - chat must stay alive
                    _log.exception("mission resume %s failed", mission.id)
                finally:
                    # One-shot thread: don't leak its DB connection.
                    self._release_db_thread()

            threading.Thread(target=_resume_job,
                             name=f"mission-resume-{mission.id[:8]}",
                             daemon=True).start()
            return (f"▶ {mission.name}: resumed in the background — "
                    f"/mission status {mission.id} for progress.")

        if verb == "replan":
            mission, _amb = _resolve(rest)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(rest)
            if mission.status not in (MissionStatus.PAUSED,
                                      MissionStatus.FAILED):
                return (f"{mission.name} is {mission.status} — replan is "
                        "for paused/failed missions; live ones replan "
                        "themselves on failure.")
            # force the replan policy on and reset the replan budget, then
            # resume: completed steps are skipped, the failed step is
            # re-driven, and the next failure replans instead of dying.
            meta = dict(mission.metadata or {})
            meta["replan_policy"] = "always"
            mission.metadata = meta
            state = dict(mission.state or {})
            state["replans"] = 0
            mission.state = state
            if mission.terminal:
                mission.status = MissionStatus.PENDING
                mission.finished_at = None
            store.save(mission)
            runner = wired_runner(self.context, store=store)

            def _replan_job() -> None:
                try:
                    runner.resume(mission.id)
                except Exception:  # noqa: BLE001 - chat must stay alive
                    _log.exception("mission replan %s failed", mission.id)
                finally:
                    self._release_db_thread()

            threading.Thread(target=_replan_job,
                             name=f"mission-replan-{mission.id[:8]}",
                             daemon=True).start()
            return (f"🔄 {mission.name}: replanning enabled (policy=always) "
                    f"and resumed in the background — "
                    f"/mission status {mission.id} for progress.")

        if verb == "cancel":
            sub = rest.split(None, 1)
            ref = sub[0] if sub else ""
            reason = sub[1].strip() if len(sub) > 1 else "cancelled by owner"
            mission, _amb = _resolve(ref)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(ref)
            # idempotent: a finished mission stays finished — cancelling
            # must never rewrite done/failed into cancelled, and a second
            # cancel is a no-op success, not an error.
            if mission.status == MissionStatus.CANCELLED:
                return f"⏹ {mission.name}: already cancelled — no change."
            if mission.terminal:
                return (f"⏹ {mission.name}: already {mission.status} — "
                        "nothing to cancel.")
            try:
                mission = store.set_status(mission.id, MissionStatus.CANCELLED,
                                           note=reason)
            except (NoMoralsError, ValueError) as exc:
                return f"couldn't cancel: {exc}"
            runner = wired_runner(self.context, store=store)
            runner.cancel(reason)  # cooperative: any in-flight runner stops
            if runner.reporter is not None:
                try:
                    # NOTE: mission is the fresh post-set_status row — passing
                    # the pre-cancel copy would let the milestone _mark save
                    # the stale status back over "cancelled".
                    runner.reporter.on_terminal(
                        mission, MissionStatus.CANCELLED, error=reason)
                except Exception:  # noqa: BLE001 - telemetry, not chat
                    _log.debug("cancel milestone push failed", exc_info=True)
            # The next action rides as buttons: the owner usually
            # cancels to clear the way for an update, so Retry update
            # is one tap — and the list is there to check the rest.
            return actionable(
                f"⏹ {mission.name}: cancelled ({reason}).",
                [[("↻ Retry update", "update")],
                 [("📋 Active missions", "mission list")]])

        if verb == "retry":
            mission, _amb = _resolve(rest)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(rest)
            if mission.status == MissionStatus.RUNNING:
                from ...social.chat.tgbot_buttons import actionable

                return actionable(
                    f"{mission.name} is still running — cancel it "
                    "first if you want to start over.",
                    [[("✖️ Cancel it",
                       f"mission cancel {mission.id}")]])
            # cancel + requeue: a fresh mission row keeps the goal, the plan
            # skeleton, the name and the budgets; spend, errors, stalls and
            # the milestone log start clean. The original row is kept
            # as-is when it is already terminal — its done/failed record
            # is history, not something retry may rewrite.
            fresh_state: dict[str, Any] = {}
            if mission.state.get("plan"):
                fresh_state["plan"] = mission.state["plan"]
            new = store.create_new(
                mission.goal,
                name=mission.name,
                budget_wall=mission.budget_wall,
                budget_tokens=mission.budget_tokens,
                state=fresh_state,
                metadata={**(mission.metadata or {}), "retry_of": mission.id},
            )
            if mission.terminal:
                old_note = (f"the {mission.status} original is kept as-is; "
                            "this is a brand-new attempt")
            else:
                try:
                    store.set_status(mission.id, MissionStatus.CANCELLED,
                                     note=f"superseded by retry {new.id}")
                except (NoMoralsError, ValueError) as exc:
                    _log.debug("retry: could not cancel old mission: %s", exc)
                old_note = "the previous attempt was cancelled"
            runner = wired_runner(self.context, store=store)

            def _retry_job() -> None:
                try:
                    runner.run(new, max_iterations=8)
                except Exception:  # noqa: BLE001 - chat must stay alive
                    _log.exception("mission retry %s failed", new.id)
                finally:
                    # One-shot thread: don't leak its DB connection.
                    self._release_db_thread()

            threading.Thread(target=_retry_job,
                             name=f"mission-retry-{new.id[:8]}",
                             daemon=True).start()
            return (f"🔁 {mission.name} is {mission.status}: retry starts a "
                    f"NEW attempt [{new.id}] linked via metadata.retry_of "
                    f"({old_note}) — running in the background.")

        if verb == "watch":
            mission, _amb = _resolve(rest)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(rest)
            if not chat_key:
                return "watch needs a chat context — run this from a chat."
            # reconcile on read: report the true state, not stale "running"
            store.reconcile(mission.id)
            mission = store.get(mission.id)
            sub_state = MissionWatchers(self.context.db).subscribe(
                mission.id, chat_key)
            state_note = f" (currently {mission.status})"
            if sub_state == "added":
                return (f"👀 watching {mission.name}: milestone updates "
                        f"will land in this chat.{state_note}")
            if sub_state == "already":
                return (f"already watching {mission.name} from this "
                        f"chat.{state_note}")
            return (f"⚠️ couldn't save the watch on {mission.name} — "
                    f"the subscription didn't persist, so milestone "
                    f"updates won't land in this chat. Try again in a "
                    f"bit.{state_note}")

        if verb == "unwatch":
            mission, _amb = _resolve(rest)
            if _amb:
                return _amb
            if mission is None:
                return _no_mission_reply(rest)
            if not chat_key:
                return "unwatch needs a chat context — run this from a chat."
            sub_state = MissionWatchers(self.context.db).unsubscribe(
                mission.id, chat_key)
            if sub_state == "removed":
                return f"stopped watching {mission.name} from this chat."
            if sub_state == "absent":
                return f"{mission.name} isn't watched from this chat."
            return (f"⚠️ couldn't save that — {mission.name} is still "
                    f"watched from this chat on record, so milestone "
                    f"updates may keep landing here. Try again in a bit.")

        if verb == "new":
            sub = rest.split(None, 1)
            template = sub[0] if sub else ""
            targs = sub[1].strip() if len(sub) > 1 else ""
            spec = self._mission_template_spec(template, targs)
            if spec is None:
                return ("usage: /mission new <template> <args>\n"
                        "templates: research <topic> | build <what> | "
                        "fix <target>")
            # Chat creation flows through the same role validation as
            # every other authoring path — a template step without a
            # valid role is rejected here, naming the step, instead of
            # creating a mission that can only fail at run time.
            from ...missions.mission import validate_plan_roles

            try:
                validate_plan_roles(spec["state"]["plan"],
                                    source="template plan")
                mission = store.create_new(**spec)
            except (NoMoralsError, ValueError) as exc:
                return f"couldn't create mission: {exc}"
            return (f"🚀 mission created: {mission.name} [{mission.id}] — "
                    f"{mission.goal}\n"
                    f"/mission resume {mission.id} to start it.")

        # Bare `/mission <goal>`: a multi-word tail that is not a
        # known verb is a goal — create it and start it in the
        # background (the brain-tool start parity; knob
        # mission_chat_bare_mode = start (default) | create-only).
        # A single unknown word stays a usage error (typo'd verb).
        goal = (tail or "").strip()
        if goal and " " in goal:
            try:
                mission = store.create_new(goal)
            except (NoMoralsError, ValueError) as exc:
                return f"couldn't create mission: {exc}"
            from ...cognition.surfaces import knob
            mode = str(knob(
                getattr(self.context, "settings", None),
                "mission_chat_bare_mode", "start")).lower()
            if mode == "create-only":
                return actionable(
                    f"🚀 mission created: {mission.name} "
                    f"[{mission.id}] — {mission.goal}",
                    [[("▶️ Start it",
                       f"mission resume {mission.id}")],
                     [("📋 Active missions", "mission list")]])
            runner = wired_runner(self.context, store=store)

            def _start_job() -> None:
                try:
                    runner.run(mission)
                except Exception:  # noqa: BLE001 - chat stays alive
                    _log.exception("mission start %s failed", mission.id)
                finally:
                    self._release_db_thread()

            threading.Thread(target=_start_job,
                             name=f"mission-start-{mission.id[:8]}",
                             daemon=True).start()
            return actionable(
                f"🚀 mission started: {mission.name} [{mission.id}] — "
                f"{mission.goal}",
                [[("📊 Status", f"mission status {mission.id}")],
                 [("📋 Active missions", "mission list")]])

        return usage

    @staticmethod
    def _mission_template_spec(template: str, args: str) -> dict[str, Any] | None:
        """Goal + plan skeleton for ``/mission new <template> <args>``.

        Returns the kwargs for ``MissionStore.create_new``, or None when
        the template is unknown.

        Every step declares the role that will execute it, matched to
        the work the step names: goal-driven agents (research, coding,
        critic) that can act on the step's goal text. The shell-only
        execution role is never assigned here — stamping every step
        "execution" is what made chat research missions "complete"
        with echo payloads and zero work done.
        """
        t = (template or "").lower()
        plans = {
            "research": [("gather sources", "research"),
                         ("synthesize findings", "research"),
                         ("write report", "research")],
            "build": [("design", "coding"),
                      ("implement", "coding"),
                      ("verify with tests", "critic")],
            "fix": [("reproduce", "coding"),
                    ("root-cause", "research"),
                    ("patch", "coding"),
                    ("verify", "critic")],
        }
        if t not in plans or not args.strip():
            return None
        arg = args.strip()
        goals = {
            "research": (f"Research {arg}: gather sources, synthesize "
                         "findings, report with citations"),
            "build": f"Build {arg}: design, implement, verify with tests",
            "fix": (f"Fix {arg}: reproduce the issue, find the root cause, "
                    "patch it, verify"),
        }
        return {
            "goal": goals[t],
            "name": f"{t} — {arg[:48]}",
            "state": {
                "plan": [
                    {"name": s, "goal": s, "role": role,
                     "kind": "io", "depends_on": []}
                    for s, role in plans[t]
                ]
            },
            "metadata": {"template": t, "template_args": arg[:200]},
        }

    @staticmethod
    def _find_mission(store: Any, ref: str) -> Any | None:
        """Resolve an id, id prefix, or name/goal substring to a mission.

        Empty ref → the default active mission (the documented ``[id|name]``
        UX for ``/mission status``), or None when there is none — the
        default never goes through prefix matching, so it can never
        match-all.
        Exact id wins, even when it is also a prefix of another mission's
        id. A prefix/name matching 2+ missions raises
        :class:`~nomorals.core.errors.AmbiguousRef` — the resolver never
        guesses; the caller renders the candidates and asks the user.
        """
        from ...core.errors import AmbiguousRef, NotFound
        from ...core.ids import min_unique_prefix_len, resolve_id_prefix

        filt = (ref or "").strip()
        if not filt:
            active = store.resumable()
            if active:
                return active[0]
            rows = store.list(limit=1)
            return rows[0] if rows else None
        try:
            return store.get(filt)
        except NotFound:
            _log.debug("mission lookup: no exact id match for %r, "
                       "trying prefix/name", ref)
        rows = store.list(limit=100)
        by_id: dict[str, Any] = {}
        for m in rows:
            by_id.setdefault(m.id, m)
        res = resolve_id_prefix(filt, by_id)
        if res.outcome in ("exact", "unique"):
            # the id channel is authoritative; name/goal search is only a
            # fallback when the id channel finds nothing at all
            return by_id[res.matches[0]]
        low = filt.lower()
        name_hits = [m for m in rows
                     if low in (m.name or "").lower()
                     or low in (m.goal or "").lower()]
        if res.outcome == "none":
            if len(name_hits) == 1:
                return name_hits[0]
            if not name_hits:
                return None
            ordered = [m.id for m in name_hits]
        else:  # ambiguous id prefix — never guess; union with name hits
            ordered = list(res.matches)
            for m in name_hits:
                if m.id not in ordered:
                    ordered.append(m.id)
        if len(ordered) == 1:
            return by_id[ordered[0]]
        if not ordered:
            return None
        raise AmbiguousRef(
            ref=filt,
            entity="mission",
            candidates=[(mid, f"[{by_id[mid].status}] {by_id[mid].name}")
                        for mid in ordered],
            min_prefix_len=min_unique_prefix_len(ordered),
            hint="/mission list shows the active ones.",
        )

    # ── image tools ──────────────────────────────────────────────────────────
    @staticmethod
    def _tool_data(outcome: Any) -> Any:
        """registry.call wraps the tool's dict in Ok(...); the tools ALSO
        report failure inside their dict ({'ok': False, 'error': ...}), so a
        lookup needs both layers checked. Returns (data, error_text)."""
        if not outcome.ok:
            return None, (outcome.error.message if outcome.error else "unknown")
        data = outcome.value
        if isinstance(data, dict) and data.get("ok") is False:
            return None, str(data.get("error") or "unknown")
        return data, None

    @staticmethod
    def _fake_message(chat_key: str) -> Any:
        """A minimal message shell for console-style /mind dispatch."""
        from dataclasses import dataclass, field

        @dataclass
        class _Msg:
            text: str = ""
            sender: str = "console"
            chat: Any = None

        @dataclass
        class _Chat:
            key: str
            platform: str = "local"
            kind: str = "dm"

        return _Msg(chat=_Chat(key=chat_key))
