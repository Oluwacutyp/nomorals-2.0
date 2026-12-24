"""RuntimeMemoryMixin: PartnerRuntime command group (memory)."""

from __future__ import annotations

import re
import time
from .failures import record_failure

class RuntimeMemoryMixin:
    """RuntimeMemoryMixin for :class:`PartnerRuntime`."""


    # ── long-term memory: /remember /recall /forget ──────────────────────────
    def _control_remember(self, tail: str, *, chat_key: str = "") -> str:
        """Explicitly store something: /remember <text> [kind] [tags:a,b] [scope:name]."""
        from ...memory.base import ALL_KINDS

        raw = (tail or "").strip()
        if not raw:
            return ("usage: /remember <what to remember> [kind] [tags:a,b] [scope:name]\n"
                    "kinds: fact preference decision relationship episode skill lesson\n"
                    "scope puts it in a memory space, e.g. scope:project:devon-arena")
        tokens = raw.split()
        kind = "episode"
        for i, tok in enumerate(tokens):
            if tok.lower() in ALL_KINDS:
                kind = tok.lower()
                tokens = tokens[:i] + tokens[i + 1:]
                break
        content = " ".join(tokens)
        tags = ""
        scope = ""
        # trailing key:value options, parsed right-to-left so "scope:a b"
        # style values with spaces still work when quoted by position
        while " " in content:
            last = content.rsplit(" ", 1)[-1]
            if last.startswith("tags:"):
                content, _ = content.rsplit(" ", 1)
                tags = last[len("tags:"):]
            elif last.startswith("scope:"):
                content, _ = content.rsplit(" ", 1)
                scope = last[len("scope:"):]
            else:
                break
        content = content.strip()
        if not content:
            return "usage: /remember <what to remember> [kind] [tags:a,b] [scope:name]"
        record_id = self.context.memory.remember(
            content, kind=kind, importance=0.9,
            source="user:command", origin=f"chat:{chat_key or 'command'}",
            tags=tags, scope=scope,
        )
        scope_note = f" [scope {scope}]" if scope else ""
        return f"remembered it. [{kind}]{scope_note} {content[:120]} (id {record_id[:8]})"

    def _control_recall(self, tail: str) -> str:
        """Show the top memories matching the query (or the freshest, if none).
        /recall <query> [scope:name] — scope restricts to one memory space."""
        query = (tail or "").strip()
        scope = ""
        if " " in query and query.rsplit(" ", 1)[-1].startswith("scope:"):
            query, scopepart = query.rsplit(" ", 1)
            scope = scopepart[len("scope:"):]
            query = query.strip()
        if self.context.memory is None:
            return "memory is off in this session."
        result = self.context.memory.recall(query, limit=5, scope=scope)
        if not result.records:
            return "nothing in memory matches that yet — try /remember."
        lines = ["from memory:"]
        now = time.time()
        for r in result.records:
            days = (now - r.created_at) / 86400.0
            age = f"today" if days < 0.05 else f"{days:.0f}d ago" if days < 60 else f"{days / 30.0:.0f}mo ago"
            score = f" {r.score:.2f}" if r.score else ""
            tags = f" #{r.tags}" if r.tags else ""
            lines.append(f"  [{r.kind}]{tags} {r.content[:130]}  ({age}, id {r.id[:6]})")
        return "\n".join(lines)

    # ── representation review: /review /how did I do ─────────────────────
    def _control_review(self, tail: str, *, chat_key: str = "") -> str:
        """/review [days] — how well did I represent you?  Owner-only."""
        from ...cognition.representation import _ledger_for

        days = 30.0
        raw = (tail or "").strip()
        if raw:
            try:
                days = float(raw.split()[0])
            except (ValueError, IndexError):
                return "usage: /review [days] — e.g. /review 7"
            if not 0 < days <= 365:
                return "/review takes 1–365 days"
        try:
            ledger = _ledger_for(
                getattr(self, "context", None)
                and getattr(self.context, "settings", None))
            return ledger.summary(limit=10, since_days=days)
        except Exception as exc:  # noqa: BLE001 — review never breaks chat
            return f"couldn't pull the review: {exc}"

    # ── representation records: /representations ──────────────────────
    def _control_representations(self, tail: str, *,
                                 chat_key: str = "") -> str:
        """/representations [days] | show <id> | audit [id] — the raw
        record list, one record, and the audit trail.  Owner-only.
        /review is the quality-scored summary; this is the records
        themselves, with the grant each ran under.  List/show reads
        audit themselves (event "read", actor "owner"); reading the
        audit trail does not audit itself."""
        from ...cognition.representation import _ledger_for
        from ...tools.representation import (
            format_audit_trail,
            format_record,
        )

        raw = (tail or "").strip()
        verb, _, rest = raw.partition(" ")
        verb = verb.lower()
        try:
            ledger = _ledger_for(
                getattr(self, "context", None)
                and getattr(self.context, "settings", None))
        except Exception as exc:  # noqa: BLE001 — never breaks chat
            return f"couldn't open the ledger: {exc}"
        try:
            if verb == "show":
                rid = rest.strip().split()[0] if rest.strip() else ""
                if not rid:
                    return ("usage: /representations show <id>"
                            " — e.g. /representations show rep_abc123")
                rec = ledger.get(rid)
                if rec is None:
                    return f"no record with id {rid}."
                trail = ledger.audit_trail(action_id=rid)
                ledger.audit(rid, "owner", "read", "show record")
                return format_record(rec, with_audit=True, audit_rows=trail)
            if verb == "audit":
                rid = rest.strip().split()[0] if rest.strip() else None
                trail = ledger.audit_trail(action_id=rid, limit=50)
                return format_audit_trail(trail, rid)
            days = 30.0
            if raw:
                try:
                    days = float(raw.split()[0])
                except ValueError:
                    return ("usage: /representations [days] | show <id>"
                            " | audit [id]")
                if not 0 < days <= 365:
                    return "/representations takes 1–365 days"
            recs = ledger.recent(limit=10, since_days=days)
            ledger.audit(None, "owner", "read",
                         f"list: {len(recs)} records, {int(days)}d")
            if not recs:
                return ("No autonomous actions on record yet — I haven't"
                        " acted on your behalf in this window.")
            lines = [f"Actions on your behalf"
                     f" (last {int(days)}d, {len(recs)} shown):"]
            for r in recs:
                fb = {1: " 👍", -1: " 👎"}.get(r.owner_feedback, "")
                when = time.strftime("%m-%d %H:%M",
                                     time.localtime(r.created_at))
                desc = (r.description[:80] + "…") \
                    if len(r.description) > 80 else r.description
                lines.append(
                    f"• [{r.action_type}] {desc} — {r.outcome}{fb}"
                    f" ({when}, via"
                    f" {getattr(r, 'authority', None) or 'no grant recorded'}"
                    f", id {r.id})")
            return "\n".join(lines)
        except Exception as exc:  # noqa: BLE001 — never breaks chat
            return f"couldn't pull the records: {exc}"

    def _control_tutor(self, tail: str, *, chat_key: str = "") -> str:
        """/tutor — Socratic tutoring. Owner-only.

        /tutor <topic>             start in direct ("just tell me") mode
        /tutor guide me <topic>    start in socratic ("guide me") mode
        /tutor answer <text>       answer the current question
        /tutor hint                progressive hint (never the answer, socratic)
        /tutor status              mastery snapshot + mistake count
        /tutor stop                end the session
        """
        from ...learn.tutor import (
            TutorSession, end_session, get_notebook, get_session, set_session,
        )
        raw = (tail or "").strip()
        if not raw:
            return ("usage: /tutor [guide me] <topic> — e.g. /tutor guide me "
                    "fractions\n       /tutor answer <text> | /tutor hint | "
                    "/tutor status | /tutor stop")
        verb, _, rest = raw.partition(" ")
        verb = verb.lower()

        if verb == "stop":
            return ("session ended." if end_session(chat_key)
                    else "no tutoring session running.")
        if verb == "status":
            sess = get_session(chat_key)
            if sess is None:
                return "no tutoring session running."
            snap = sess.mastery.snapshot()
            nb = get_notebook(chat_key)
            lines = [f"📚 tutoring '{sess.topic}' ({sess.mode} mode, "
                     f"{sess.turns} turns)"]
            for skill, val in sorted(snap.items(), key=lambda kv: kv[1]):
                bar = "█" * int(val * 10) + "░" * (10 - int(val * 10))
                lines.append(f"  {skill}: {bar} {val:.0%}")
            lines.append(f"  mistakes notebooked: {nb.count()}")
            return "\n".join(lines)
        if verb == "hint":
            sess = get_session(chat_key)
            if sess is None:
                return "no tutoring session running — /tutor <topic> to start."
            try:
                turn = sess.hint()
            except Exception as exc:  # noqa: BLE001
                return f"hint failed: {exc}"
            return f"{turn.feedback}\n{turn.prompt}"
        if verb == "answer":
            sess = get_session(chat_key)
            if sess is None:
                return "no tutoring session running — /tutor <topic> to start."
            if not rest.strip():
                return "usage: /tutor answer <your answer>"
            try:
                turn = sess.respond(rest.strip())
            except Exception as exc:  # noqa: BLE001
                return f"couldn't process that: {exc}"
            out = f"{turn.feedback}\n\n{turn.prompt}" if turn.feedback else turn.prompt
            # Wrong answers become flashcards automatically.
            if turn.diagnosis == "wrong" and sess.mode == "socratic":
                try:
                    nb = get_notebook(chat_key)
                    nb.record(sess._current_question or sess.topic,
                              rest.strip(), sess.expected_answer,
                              topic=sess.topic)
                    out += "\n\n📝 noted in your mistake notebook for review."
                except Exception as e:
                    record_failure("runtime_memory.RuntimeMemoryMixin._control_tutor", e)
            if turn.done:
                out += "\n\n🎓 you've got this one — nice work."
            return out

        # Start a new session: "guide me <topic>" -> socratic, else direct.
        if verb == "guide" and rest.lower().startswith("me "):
            mode, topic = "socratic", rest[3:].strip()
        elif verb == "guide":
            return "did you mean: /tutor guide me <topic>?"
        else:
            mode, topic = "direct", raw
        if not topic:
            return "usage: /tutor [guide me] <topic>"
        try:
            sess = TutorSession(topic=topic, mode=mode)
            set_session(chat_key, sess)
            turn = sess.start()
        except Exception as exc:  # noqa: BLE001
            return f"couldn't start tutoring: {exc}"
        opener = ("🔍 socratic mode — I'll guide you, not tell you. "
                  "Answer with /tutor answer <text>."
                  if mode == "socratic" else
                  "📖 direct mode — straight teaching. "
                  "Ask with /tutor answer <text> to check yourself.")
        return f"{opener}\n\n{turn.prompt}"

    def _ekiti_llm(self, system: str, prompt: str) -> str:
        """(system, user) -> reply adapter over the runtime brain, for
        the Ekiti tutor. Raises on failure — EkitiTutor catches that
        and falls back to its documented scaffolding replies, so a
        down brain degrades the lesson, never breaks the command."""
        from ...llm.base import Message, SamplingParams
        from ...llm.brain import brain_for

        response = brain_for(self.context).chat(
            [Message.system(system), Message.user(prompt)],
            SamplingParams(temperature=0.7, max_tokens=300),
            task_kind="chat")
        if not response.ok or not response.text:
            raise RuntimeError(response.error or "empty LLM response")
        return response.text

    def _control_ekiti(self, tail: str, *, chat_key: str = "") -> str:
        """/ekiti — Ekiti/Ilawe Ekiti dialect tutoring. Owner-only.

        /ekiti converse <text>   practice conversation in Ekiti dialect
        /ekiti debate <topic>     argue with me in Ekiti (opposing side)
        /ekiti say <text>         native-speaker reference audio (XTTS, private)
        /ekiti check "<expected>" arm a pronunciation check, then send a voice note
        /ekiti tones              the three Yoruba tones + minimal pairs
        """
        from ...learn.dialect import (
            TONE_GUIDE,
            YORUBA_MINIMAL_PAIRS,
            arm_check,
            get_tutor,
        )
        raw = (tail or "").strip()
        if not raw:
            return ("usage: /ekiti converse <text> | /ekiti debate <topic> | "
                    '/ekiti say <text> | /ekiti check "<expected>" | /ekiti tones')
        verb, _, rest = raw.partition(" ")
        verb = verb.lower()
        rest = rest.strip()
        try:
            if verb == "tones":
                pairs = "\n".join(
                    f"• {form} = {gloss} ({tone})"
                    for form, gloss, tone in YORUBA_MINIMAL_PAIRS)
                return f"{TONE_GUIDE}\n\nMinimal pairs:\n{pairs}"
            if verb == "converse":
                if not rest:
                    return "usage: /ekiti converse <text in Yoruba/Ekiti>"
                tutor = get_tutor(chat_key, llm_fn=self._ekiti_llm)
                turn = tutor.converse(rest)
                out = turn.response
                if turn.correction:
                    out += f"\n\n💡 {turn.correction}"
                return out
            if verb == "debate":
                if not rest:
                    return "usage: /ekiti debate <topic>"
                tutor = get_tutor(chat_key, llm_fn=self._ekiti_llm)
                turn = tutor.debate(rest)
                return (f"🥊 round {turn.debate_round} — mi lòdì sí ọ̀!\n\n"
                        f"{turn.response}")
            if verb == "say":
                if not rest:
                    return "usage: /ekiti say <text>"
                tutor = get_tutor(chat_key, llm_fn=self._ekiti_llm)
                try:
                    result = tutor.reference_audio(rest[:500])
                except Exception as exc:  # noqa: BLE001
                    return f"reference audio failed: {exc}"
                path = result.get("path", "")
                chat = self._ref_from_key(chat_key)
                try:
                    sent = self.gateway.send_file(
                        chat.platform, chat, path,
                        caption="🎙️ Ekiti reference — shadow this")
                    if getattr(sent, "ok", False):
                        # The audio IS the reply — no "reference audio
                        # sent" receipt (owner no-meta-narration rule,
                        # 2026-11-01). Failure keeps its text below.
                        return ""
                except Exception as e:
                    record_failure("runtime_memory.RuntimeMemoryMixin._control_ekiti", e)
                return f"🎙️ reference audio saved at {path}"
            if verb == "check":
                try:
                    return arm_check(chat_key, rest)
                except Exception as exc:  # noqa: BLE001
                    return str(exc)
            return ("usage: /ekiti converse <text> | /ekiti debate <topic> | "
                    '/ekiti say <text> | /ekiti check "<expected>" | /ekiti tones')
        except Exception as exc:  # noqa: BLE001
            return f"ekiti tutor failed: {exc}"

    def _control_course(self, tail: str, *, chat_key: str = "") -> str:
        """/course — WAEC/JAMB course builder. Owner-only.

        /course <topic>          start scoping (3 questions first — never
                                 builds from a bare prompt)
        /course waec <subject>   browse the syllabus topics for a subject
        /course set <field> <v>  answer a scoping question (level/depth/start)
        /course build            storyboard + build the course
        /course list             saved courses
        /course teach <id>       start the embedded course tutor
        /course status           pending scoping state
        """
        from ...learn.curriculum import (
            Course, CourseScope, build_course, clear_pending_scope,
            courses_dir, find_topic, pending_scope, scoping_prompt,
            set_pending_scope, subject_topics, syllabus_code,
        )
        raw = (tail or "").strip()
        if not raw:
            return ("usage: /course <topic> — e.g. /course quadratic equations\n"
                    "       /course waec physics | /course build | /course list")
        verb, _, rest = raw.partition(" ")
        verb = verb.lower()

        if verb == "waec":
            subject = rest.strip()
            topics = subject_topics(subject)
            if not topics:
                return ("unknown subject — try: physics, chemistry, biology, "
                        "mathematics, english, economics")
            lines = [f"📖 WAEC {topics[0].subject} syllabus "
                     f"({len(topics)} topics):"]
            for t in topics:
                jamb = " ·JAMB" if t.jamb else ""
                lines.append(f"  {t.code.split()[-1]} {t.title}{jamb}")
            return "\n".join(lines)

        if verb == "list":
            files = sorted(courses_dir().glob("*.json"))
            if not files:
                return "no courses yet — /course <topic> to start one."
            lines = ["📚 saved courses:"]
            for f in files:
                c = Course.load(f.stem)
                if c is not None:
                    lines.append(f"  {c.id} — {c.title} "
                                 f"({len(c.lessons)} lessons)")
            return "\n".join(lines)

        if verb == "status":
            scope = pending_scope(chat_key)
            if scope is None:
                return "no course being scoped — /course <topic> to start."
            return (f"📚 scoping **{scope.topic}**: level={scope.level}, "
                    f"depth={scope.depth}, start={scope.start}\n"
                    f"{scoping_prompt(scope).splitlines()[1]}")

        if verb == "set":
            scope = pending_scope(chat_key)
            if scope is None:
                return "nothing to set — /course <topic> first."
            field, _, value = rest.partition(" ")
            field, value = field.strip().lower(), value.strip().lower()
            if field == "level" and value in ("waec", "jamb", "both"):
                scope.level = value
            elif field == "depth" and value in ("quick", "full"):
                scope.depth = value
            elif field == "start" and value:
                scope.start = value
            elif field == "weeks" and value.isdigit():
                scope.weeks = max(1, int(value))
            else:
                return ("usage: /course set level <waec|jamb|both> | "
                        "/course set depth <quick|full> | "
                        "/course set start <code|topic|syllabus order> | "
                        "/course set weeks <n>")
            set_pending_scope(chat_key, scope)
            return f"set {field}={value} for **{scope.topic}**."

        if verb == "build":
            scope = pending_scope(chat_key)
            if scope is None:
                return "nothing to build — /course <topic> first."
            try:
                course = build_course(scope)
            except ValueError as exc:
                return str(exc)
            except Exception as exc:  # noqa: BLE001
                return f"course build failed: {exc}"
            course.save()
            clear_pending_scope(chat_key)
            lines = [f"✅ **{course.title}** — {len(course.lessons)} lessons:"]
            for ls in course.lessons[:10]:
                lines.append(f"  {ls.n}. {ls.title} ({ls.syllabus_code})")
            if len(course.lessons) > 10:
                lines.append(f"  …and {len(course.lessons) - 10} more")
            lines.append(f"\n/course teach {course.id} — start the tutor")
            return "\n".join(lines)

        if verb == "teach":
            cid = rest.strip().split()[0] if rest.strip() else ""
            course = Course.load(cid) if cid else None
            if course is None:
                from ...social.chat.tgbot_buttons import actionable

                return actionable(
                    "unknown course id.",
                    [[("📚 Courses", "course list")]])
            try:
                from ...learn.curriculum import course_tutor
                from ...learn.tutor import set_session
                session = course_tutor(course)
                set_session(chat_key, session)
                turn = session.start()
            except Exception as exc:  # noqa: BLE001
                return f"couldn't start the course tutor: {exc}"
            return (f"📚 tutoring from **{course.title}** "
                    f"(course content only)\n\n{turn.feedback}\n{turn.prompt}")

        # Otherwise: the tail is a topic -> start scoping (never build bare).
        scope = CourseScope(topic=raw)
        hit = find_topic(raw)
        if hit is not None:
            scope.subject = hit.subject
        set_pending_scope(chat_key, scope)
        code_hint = f"\n🔎 matched syllabus: {syllabus_code(hit)}" \
            if hit is not None else ""
        return scoping_prompt(scope) + code_hint

    def _control_forget(self, tail: str) -> str:
        """Forget by id, or by the best matching description."""
        target = (tail or "").strip()
        if not target:
            return "usage: /forget <id or description>"
        if self.context.memory is None:
            return "memory is off in this session."
        if re.fullmatch(r"[0-9a-f]{12}", target):
            removed = self.context.memory.forget(
                target, reason="explicit", actor="chat")
            return (f"forgotten (tombstoned — undo with "
                    f"`/memories restore {target}`)." if removed
        else f"no memory with id {target} — /recall <query> to search instead")
        record = self.context.memory.find_one(target)
        if record is None:
            return "didn't find that in memory — give me the id from /recall, or better words."
        self.context.memory.forget(record.id, reason="explicit",
                                   actor="chat")
        return (f"forgotten: [{record.kind}] {record.content[:110]}\n"
                f"undo: `/memories restore {record.id}`")

    # ── core mind (wave 87) ──────────────────────────────────────────────────
    def _control_mind(self, tail: str, chat_key: str) -> str:
        """/mind — the manual override over the Core Mind."""
        tail = (tail or "").strip()
        if tail in ("", "status"):
            return self.mind.status()
        if tail == "clear":
            n = self.mind.clear(chat_key)
            return f"mind: {n} pending clarification(s) cleared."
        if tail == "pending":
            pend = self.mind.pending()
            if not pend:
                return "no open clarifications."
            lines = []
            for key, p in pend.items():
                lines.append(f"  {key}: “{p.get('question', '')[:80]}”")
            return "open clarifications:\n" + "\n".join(lines)
        # /mind <goal> — force the routing and show the decision
        intent = self.mind.decide(tail, live_game=self.mind._live_game(chat_key))
        if intent.kind == "chat":
            return (f"the mind reads no goal in “{tail[:60]}” — “{tail[:30]}” "
                    f"stays conversation. Try a verb: research/build/browse/"
                    f"download/mission: …")
        if intent.action == "ask":
            question = self.mind._question_for(intent)
            self.mind._set_pending(chat_key, intent, question)
            return f"decision: {intent.kind} (ask) — {intent.why}\n{question}"
        reply = self.mind._dispatch(intent, chat_key, self._fake_message(chat_key))
        return f"decision: {intent.kind} (route {intent.route}) — {intent.why}\n" + \
            (reply or "(no reply)")

    def _control_health(self, tail: str, *, chat_key: str = "") -> str:
        """Patient-side health timeline. Owner-only. TRACKING ONLY.

        /health log <text>     log an event ("headache, 3/5, since morning")
        /health timeline       chronological entries
        /health summary [days] human-readable recap (default 30 days)
        /health ask <question> ask your biometrics (sleep/recovery/activity)
        /health readiness      recovery score from sleep + HRV + strain
        /health week           this week's movement/sleep/recovery recap
        /health patterns       mood↔sleep correlations from your logs
        /health route <symptoms>  conservative care routing (navigation only)
        /health costs          typical Nigerian private-hospital costs (approximate)
        /health prep [symptoms] pre-visit packet: timeline + questions + what to bring
        /health visited <notes> post-visit recap: what the doctor said, structured
        /health exercise <kind> field=value; ... structured CBT exercise
        (thought_record, behavioral_activation, cognitive_restructuring,
        sleep_routine, activity_routine, relapse_prevention, session_prep)
        /health exercise list [kind] | show <id> | complete <id> | kinds

        Devon is not a doctor. This records what the user reports;
        it never interprets medically.
        """
        from ...health.previsit import (
            format_recap,
            format_route,
            prepare_visit,
            summarize_visit,
            triage_route,
        )
        from ...health.timeline import HealthTimeline, parse_health_note
        raw = (tail or "").strip()
        _verb0 = raw.split()[0].lower() if raw else ""
        if _verb0 in ("status", "caps", "search", "form", "gait",
                      "gate", "burnout", "proof", "family",
                      "failures", "help", "?"):
            from ...health.service import control_health
            return control_health(tail, chat_key=chat_key)
        if not raw:
            return ("usage: /health log <text> — e.g. /health log headache, "
                    "3/5, since morning\n"
                    "       /health timeline | /health summary [days]\n"
                    "       /health ask <question> — e.g. /health ask how "
                    "did I sleep this week?\n"
                    "       /health readiness | /health week\n"
                    "       /health route <symptoms> — where to go next\n"
                    "       /health costs — typical private-hospital costs\n"
                    "       /health prep [symptoms] — pre-visit packet\n"
                    "       /health visited <notes> — post-visit recap\n"
                    "       /health meal [photo path] — photo meal logging (2 questions)\n"
                    "       /health exercise <kind> field=value; ... — "
                    "structured CBT exercise\n"
                    "       /health exercise list [kind] | show <id> | "
                    "complete <id> | kinds\n"
                    "tracking only — I'm not a doctor; show the log to "
                    "yours for medical guidance.")
        verb, _, rest = raw.partition(" ")
        verb = verb.lower()
        try:
            tl = HealthTimeline()
        except Exception as exc:  # noqa: BLE001
            return f"health log unavailable: {exc}"
        try:
            if verb == "log":
                if not rest.strip():
                    return "usage: /health log <text>"
                draft = parse_health_note(rest)
                ev = tl.log(draft["event_type"], draft["text"],
                            severity=draft["severity"], source="chat")
                sev = f" [{ev.severity}/5]" if ev.severity else ""
                return (f"logged 🩺 {ev.event_type}{sev}: "
                        f"{ev.text[:120]}")
            if verb == "timeline":
                events = tl.timeline(limit=50)
                if not events:
                    return "health timeline is empty — /health log <text> to start."
                lines = [f"🩺 health timeline ({len(events)} entries):"]
                for ev in events[-20:]:
                    sev = f" [{ev.severity}/5]" if ev.severity else ""
                    lines.append(f"• {ev.when_str()} · {ev.event_type}{sev}: "
                                 f"{ev.text[:100]}")
                return "\n".join(lines)
            if verb == "summary":
                days = 30
                if rest.strip().isdigit():
                    days = int(rest.strip())  # 0 = all time, no clamp
                return tl.summary(days=days)
            if verb == "route":
                if not rest.strip():
                    return ("usage: /health route <symptoms> — e.g. "
                            "/health route headache and fever since morning")
                symptoms = [s.strip() for s in rest.split(",") if s.strip()]
                route = triage_route(
                    symptoms or [rest.strip()],
                    history=tl.timeline(event_type="symptom", limit=20))
                return format_route(route)
            if verb == "costs":
                # AA-38: the health surface reads costs through the
                # health.expose facade (disclaimer-stamped), not the
                # previsit formatter directly.
                from ...health.expose import price_transparency
                return price_transparency()
            if verb == "prep":
                symptoms = [s.strip() for s in rest.split(",")
                            if s.strip()] or None
                return prepare_visit(symptoms, timeline=tl)
            if verb == "visited":
                if not rest.strip():
                    return "usage: /health visited <what the doctor said>"
                return format_recap(
                    summarize_visit(rest.strip(), timeline=tl))
            if verb == "meal":
                # Photo meal logging (owner-only, tracking only).
                # /health meal <photo path> — one-shot log through the
                # health.expose facade (AA-38): identified items, the
                # photo estimate AND the undercount-adjusted range, and
                # the follow-up questions, in one answer.
                photo_path = rest.strip()
                if photo_path:
                    from ...health.expose import log_meal_photo
                    try:
                        result = log_meal_photo(photo_path)
                    except Exception as exc:  # noqa: BLE001
                        return f"couldn't log that photo: {exc}"
                    if not result.get("ok"):
                        return (f"couldn't log this one — "
                                f"{result.get('error') or 'photo unreadable'}. "
                                "try a clearer photo of the food.")
                    lines = ["🍽️ meal logged from photo:"]
                    for item in result["items"]:
                        hint = (f" ({item['portion_hint']})"
                                if item.get("portion_hint") else "")
                        lines.append(f"  • {item['name']}{hint} — "
                                     f"{item['cal_low']}-{item['cal_high']} cal")
                    lines.append(f"photo estimate: {result['photo_estimate']['text']}")
                    lines.append(f"adjusted: {result['undercount_adjusted']['text']}")
                    for n, q in enumerate(result["follow_up_questions"], 1):
                        lines.append(f"{n}. {q}")
                    lines.append(result["note"])
                    return "\n".join(lines)
                # /health meal — arms the flow: send a photo of your meal,
                # Devon identifies it and asks at most 2 questions the photo
                # can't answer (hidden fats, portion, drinks).
                from ...health import nutrition as _nut
                _nut.arm_meal_flow(chat_key)
                return ("send a photo of your meal — I'll identify the foods "
                        "and ask at most 2 questions the photo can't answer "
                        "(oil, portion size, drinks). estimates are always "
                        "approximate ranges, never exact numbers.")
            if verb == "ask":
                if not rest.strip():
                    return ("usage: /health ask <question> — e.g. /health ask "
                            "how did I sleep this week?")
                from ...health.coach import HealthCoach
                coach = HealthCoach(timeline=tl)
                return coach.ask(rest.strip()).text
            if verb == "readiness":
                from ...health.coach import HealthCoach
                coach = HealthCoach(timeline=tl)
                return coach.readiness().format()
            if verb == "week":
                from ...health.coach import HealthCoach
                coach = HealthCoach(timeline=tl)
                return coach.weekly_recap().text
            if verb == "patterns":
                from ...health.patterns import detect_patterns, format_patterns
                return format_patterns(detect_patterns(tl, days=30))
            if verb == "exercise":
                # The exercise logic lives in the health organ itself
                # (health.interventions.control_interventions) — this
                # method only routes, keeping the organ's own gates
                # on the verb path.
                from ...health.interventions import (
                    InterventionStore,
                    control_interventions,
                )
                store = getattr(self, "_intervention_store", None)
                if store is None:
                    store = InterventionStore()
                    self._intervention_store = store
                return control_interventions(rest, store=store)
            return ("usage: /health log <text> | /health timeline | "
                    "/health summary [days] | /health ask <question> | "
                    "/health readiness | /health week | "
                    "/health route <symptoms> | "
                    "/health costs | /health prep [symptoms] | "
                    "/health visited <notes> | "
                    "/health exercise <kind> field=value; ...")
        finally:
            tl.close()

    def _control_train(self, tail: str, *, chat_key: str = "") -> str:
        """Recovery-gated training plans + voice coaching. Owner-only.

        /train plan <goal> [equipment] [weeks] — periodized plan
        /train today — today's workout, gated by recovery
        /train readiness — recovery score from sleep + HRV + strain
        /train log [completed|skipped] [rpe] [notes]
        /train list — your plans
        """
        from ...health.training import TrainingCoach, control_train
        coach = getattr(self, "_training_coach", None)
        if coach is None:
            coach = TrainingCoach()
            self._training_coach = coach
        return control_train(tail or "", coach=coach)

    def _control_form(self, tail: str, *, chat_key: str = "") -> str:
        """Seer-powered form coach — video movement analysis. Owner-only.

        /form analyze <video-or-photo> <exercise> — form read + fixes
        /form gait <video> — running gait risk flags
        /form movements — the 5 coached movements
        /form apply <analysis-id> — mobility work into today's session
        """
        from ...health.form import FormStore, control_form
        from ...health.training import TrainingCoach
        coach = getattr(self, "_training_coach", None)
        if coach is None:
            coach = TrainingCoach()
            self._training_coach = coach
        store = getattr(self, "_form_store", None)
        if store is None:
            store = FormStore()
            self._form_store = store
        # (slice 37) analyze/gait run as background chat jobs; the job
        # sees the stage and stops before the analysis on cancel.
        from ...core.jobs import job_hooks
        from .chat_jobs import _long_form

        report, cancelled = job_hooks()
        if _long_form(tail or ""):
            if cancelled():
                return "🛑 stopped — form analysis not started."
            report("form: analysing the movement…")
        return control_form(tail or "", coach=coach, store=store)

    def _control_film(self, tail: str, *, chat_key: str = "") -> str:
        """VOD film study — mistakes + highlights + fingerprints. Owner-only.

        /film analyze <video> <game> [exercise] — VOD breakdown
        /film games — supported games
        /film fingerprint [game] — recurring playstyle patterns
        /film list [game] — past breakdowns
        /film export <id> — shareable summary
        """
        from ...games.film import (FingerprintStore, FilmStore,
                                   control_film)
        store = getattr(self, "_film_store", None)
        if store is None:
            store = FilmStore()
            self._film_store = store
        fps = getattr(self, "_fingerprint_store", None)
        if fps is None:
            fps = FingerprintStore()
            self._fingerprint_store = fps
        # (slice 37) analyze runs as a background chat job; the job
        # sees the stage and stops before the breakdown on cancel.
        from ...core.jobs import job_hooks
        from .chat_jobs import _long_film

        report, cancelled = job_hooks()
        if _long_film(tail or ""):
            if cancelled():
                return "🛑 stopped — film breakdown not started."
            report("film: breaking the VOD down…")
        return control_film(tail or "", store=store, fingerprints=fps)

    def _control_audio(self, tail: str, *, chat_key: str = "") -> str:
        """Transcript-as-timeline audio editing. Owner-only.

        /audio edit <file> [lang] — transcribe with word timings
        /audio fillers <file> [lang] — cut filler words
        /audio enhance <file> — denoise before transcribing
        """
        from ...audio.edit import control_audio
        # (slice 37) edit/fillers/enhance run as background chat jobs;
        # the job sees the stage and stops before the work on cancel.
        from ...core.jobs import job_hooks
        from .chat_jobs import _long_audio

        report, cancelled = job_hooks()
        if _long_audio(tail or ""):
            if cancelled():
                return "🛑 stopped — audio work not started."
            report("audio: working on the file…")
        return control_audio(tail or "")

    def _control_overview(self, tail: str, *, chat_key: str = "") -> str:
        """Interactive Audio Overviews — the podcast you can talk to. Owner-only.

        /overview make <deep-dive|debate|brief> [lang] <Title :: text ;; ...>
        /overview list — saved overviews
        /overview ask <question> — interrupt, get a grounded answer
        /overview voices — the two hosts
        """
        from ...audio.overview import control_overview
        # (slice 37) make runs as a background chat job; the job sees
        # the stage and stops before the build on cancel.
        from ...core.jobs import job_hooks
        from .chat_jobs import _long_overview

        report, cancelled = job_hooks()
        if _long_overview(tail or ""):
            if cancelled():
                return "🛑 stopped — overview not started."
            report("overview: building the episode…")
        return control_overview(tail or "")

    def _control_models(self, tail: str, *, chat_key: str = "") -> str:
        """One command that installs every missing model. Owner-only.

        /models [install] — install everything missing (unified registry)
        /models status|plan|verify|update — inspect without installing
        /models force|repair|purge <name> — override/repair/remove bytes
        /models learners — journal-trained learners' status
        /models <name> — install just that one
        """
        from ...audio.models import control_models
        return control_models(tail or "", context=getattr(self, "context", None))

    def _control_mcp(self, tail: str, *, chat_key: str = "") -> str:
        """The MCP client in chat. Owner-only.

        /mcp — status · /mcp list — servers · /mcp tools [server] —
        tool lists · /mcp call <server> <tool> [json-args] — one call ·
        /mcp resources/read/prompts/prompt — the rest of the protocol ·
        /mcp enable/disable/connect/ping/close — connection control ·
        /mcp server — Devon's own MCP server + client config.
        """
        from ...tools.mcp_client import control_mcp
        return control_mcp(tail or "", self.settings,
                           context=getattr(self, "context", None))

    def _control_control(self, tail: str, *, chat_key: str = "") -> str:
        """The control plane in chat. Owner-only.

        /control — summary · /control agents — everything Devon has ·
        /control describe <kind> <name> — one agent's platform view ·
        /control route <goal> [execute] — rank (and optionally run) the
        best candidate · /control mcp — gateway servers · /control
        skills [name] · /control receipts — provenance chain check.
        """
        from ...tools.control import control_chat
        return control_chat(tail or "", self.context)

    def _control_a2a(self, tail: str, *, chat_key: str = "") -> str:
        """The A2A client in chat. Owner-only.

        /a2a — status · /a2a list — agents · /a2a card <agent> — the
        card · /a2a send <agent> <text> [--wait N] [--skill id] —
        one delegation · /a2a task <agent> <task-id> — state +
        answer · /a2a cancel <agent> <task-id> — cancel · /a2a
        close [agent] — drop connections · /a2a identity
        [name-or-id] — Devon's signed identity card · /a2a trust
        [peer] — peer reputation.
        """
        from ...tools.a2a_client import control_a2a, default_trust_store

        return control_a2a(tail or "", self.settings,
                           trust_store=default_trust_store())

    def _control_llmguard(self, tail: str, *, chat_key: str = "") -> str:
        """The LLM I/O guardrails in chat. Owner-only.

        /llmguard — status · /llmguard status — rail switches + counts
        · /llmguard recent [n] — the latest rail findings.
        """
        from ...llm.guardrails import control_llmguard
        from ...llm.brain import brain_for
        return control_llmguard(
            tail or "", self.settings, brain=brain_for(self.context))

    def _control_prompt(self, tail: str, *, chat_key: str = "") -> str:
        """The prompt compiler in chat. Owner-only, list-only.

        /prompt — status of every compiled task · /prompt status
        [task] — one task's numbers · /prompt list — tasks +
        versions. Compiling happens through `nm prompt compile` or
        the prompt_compile tool, never from chat.
        """
        from ...llm.prompt_compiler import control_prompt

        return control_prompt(tail or "", self.settings)

    def _control_character(self, tail: str, *, chat_key: str = "") -> str:
        """Conversational story characters — talk to them. Owner-only.

        /character list — talkable characters
        /character talk <name> <question> — interview them
        /character add <name> [book] [--cutoff N] — add a character
        /character cutoff <name> <chapter> — move their knowledge cutoff
        /character forget <name> — remove a character
        /character provision [xtts|rvc|faceswap|all|status] — install
        the character voice/face models on this box
        """
        from ...audio.characters import control_character
        return control_character(tail or "")

    def _control_audiobook(self, tail: str, *, chat_key: str = "") -> str:
        """EPUB → audiobook, one click + store disclosure. Owner-only.

        /audiobook make <epub> [narrator=<ref>] [stores...] — build it
        /audiobook status — produced audiobooks
        """
        from ...audio.audiobook import control_audiobook
        # (slice 37) make renders a whole EPUB as a background chat
        # job; the job sees the stage and stops before the build.
        from ...core.jobs import job_hooks
        from .chat_jobs import _long_audiobook

        report, cancelled = job_hooks()
        if _long_audiobook(tail or ""):
            if cancelled():
                return "🛑 stopped — audiobook not started."
            report("audiobook: rendering the book…")
        return control_audiobook(tail or "")

    def _control_graph(self, tail: str, *, chat_key: str = "") -> str:
        """Live world-graph planning substrate. Owner-only.

        /graph add <type> <label> — node (person|project|commitment|asset|schedule|deadline)
        /graph link <from-id> <to-id> <type> — edge (depends_on|blocks|owned_by|due)
        /graph disrupt <id> [note] — mark disrupted, propagate to dependents
        /graph clear <id> — clear a disruption
        /graph show [id] — summary, or one node + dependents
        /graph breaks <id> — what breaks if this node fails
        /graph path — critical path (longest dependency chain)
        /graph sync — project memory into the graph (read-only)
        """
        from ...planning.graph import WorldGraph, control_graph
        g = getattr(self, "_world_graph", None)
        if g is None:
            # Same home anchoring as runtime_reach._world_graph:
            # never the process-global NM_HOME when this runtime
            # has its own home (tenant/test isolation).
            from pathlib import Path

            home = getattr(getattr(getattr(self, "context", None),
                                   "settings", None), "home_path", None)
            g = (WorldGraph(str(Path(home) / "planning" / "world_graph.db"))
                 if home else WorldGraph())
            self._world_graph = g
        return control_graph(tail or "", graph=g)

    def _control_route(self, tail: str, *, chat_key: str = "") -> str:
        """Predict → Build → Solve routing pipeline. Owner-only.

        /route plan <stop1>; <stop2>; ... — optimal order + honest times
        /route add <label> [lat,lng] — save a stop
        /route stops — list saved stops
        /route record <from> > <to> <minutes> [cost_kobo] — teach the model
        /route stats — what the cost model has learned
        """
        from ...planning.route import RoutePlanner, control_route
        p = getattr(self, "_route_planner", None)
        if p is None:
            p = RoutePlanner()
            self._route_planner = p
        return control_route(tail or "", planner=p)

    def _control_eta(self, tail: str, *, chat_key: str = "") -> str:
        """Honest time estimates — bands, not points. Owner-only.

        /eta <task-type> [seg=min] ... — banded estimate
        /eta record <task> <predicted> <actual> — feed a real outcome
        /eta risk <task> <elapsed> — miss probability right now
        /eta stats [task] — history per task type
        """
        from ...planning.estimates import control_eta
        return control_eta(tail or "")

    def _control_congestion(self, tail: str, *, chat_key: str = "") -> str:
        """Multi-agent congestion prediction — owner-only.

        /congestion status | register <name> [kind] [capacity] |
        advise <resource> [agents=N] | predict <resource> |
        alternate <resource> <alternate>
        """
        from ...planning.congestion import control_congestion
        return control_congestion(tail or "")

    def _control_planning(self, tail: str, *, chat_key: str = "") -> str:
        """Unified planning organ — owner-only.

        Census #20: /planning status|alerts|graph|route|eta|
        congestion|whatif|logistics|montecarlo|pert|calibration|
        failures. Delegates to planning.service (the one
        implementation chat / CLI / brain share); graph/route/eta/
        congestion take the same verbs as /graph, /route, /eta,
        /congestion. The reply is the designed frame with copyable
        commands, wrapped with tappable buttons.
        """
        from ...planning.service import (
            PlanningService,
            buttons_for_planning,
            handle_planning_command,
        )
        from ...social.chat.tgbot_buttons import actionable

        svc = PlanningService(home=self.context.settings.home_path)
        text = handle_planning_command(tail or "", svc)
        try:
            return actionable(text, buttons_for_planning())
        except Exception:  # noqa: BLE001 — buttons never fail a command
            return text

    def _control_routine(self, tail: str, *, chat_key: str = "") -> str:
        """Natural-language smart-home routines. Owner-only.

        /routine <natural language>  parse → describe → pending confirm
        /routine confirm <id>        validate → activate via Home Assistant
        /routine list                pending drafts
        """
        from ...integrations import expose as _expose
        from ...integrations.routines import (
            describe, load_aliases, pending_draft,
        )
        rest = (tail or "").strip()
        if not rest:
            return ("usage: /routine <natural language> — e.g. "
                    "\"/routine every morning at 7, turn on the kitchen "
                    "lights\"\n"
                    "       /routine confirm <id> — activate a parsed routine\n"
                    "       /routine list — show pending drafts")
        if rest == "list":
            from ...integrations import routines as _r
            drafts = list(_r._DRAFTS.values())
            if not drafts:
                return "no pending routine drafts."
            lines = ["pending routines:"]
            for d in drafts:
                lines.append(f"• {d.id}: {d.raw[:60]}")
            return "\n".join(lines)
        if rest.startswith("confirm "):
            draft_id = rest[len("confirm "):].strip()
            draft = pending_draft(draft_id)
            if draft is None:
                return f"no pending draft '{draft_id}'. Use /routine list."
            try:
                routine = _expose.confirm_automation(draft)
            except Exception as exc:  # noqa: BLE001 — show the problem
                return f"can't activate yet:\n{exc}"
            # Register the local trigger twin (nomorals/triggers) so
            # the routine fires in Devon even without Home Assistant.
            try:
                from ...integrations.routines import register_local
                _eng = (getattr(self.context, "extras", {}) or {}).get(
                    "trigger_engine")
                register_local(_eng, routine)
            except Exception:  # noqa: BLE001 - best-effort twin
                pass
            # activate via Home Assistant (best-effort wiring)
            try:
                import asyncio
                from ...integrations.smarthome_integration import (
                    SmartHomeIntegration)
                integration = getattr(self, "_smarthome", None)
                if integration is None:
                    return (f"✅ routine validated: {describe(draft)}\n"
                            "⚠️ smart-home backend not connected here — "
                            "connect Home Assistant to activate it.")
                result = asyncio.run(_expose.activate_automation(
                    routine, integration))
                return (f"✅ routine active: {result.name}\n"
                        f"(Home Assistant automation {result.ha_automation_id})")
            except Exception as exc:  # noqa: BLE001 — never break chat
                return (f"✅ routine validated: {describe(draft)}\n"
                        f"⚠️ activation failed: {exc}")
        # parse a new routine
        memory = getattr(self, "_memory", None)
        devices: list[dict] = []
        try:
            aliases = load_aliases(memory)
        except Exception as _partner_exc:
            record_failure("runtime_memory.RuntimeMemoryMixin._control_routine", _partner_exc)
            aliases = {}
        # Parse + validate + describe through the integrations facade
        # (AA-11): expose.parse_automation is the one composition of
        # build_routine → validate → describe; the draft still lands in
        # the same routines draft store the confirm path reads.
        parsed = _expose.parse_automation(rest, devices=devices,
                                          aliases=aliases, memory=memory)
        out = parsed["description"]
        if parsed["errors"]:
            out += "\n\n⚠️ needs fixing:\n" + "\n".join(
                f"• {e['message']}" for e in parsed["errors"])
        else:
            out += (f"\n\nReply `/routine confirm {parsed['draft_id']}` "
                    "to activate it.")
        return out

    def _control_home(self, tail: str, *, chat_key: str = "") -> str:
        """Home digital twin. Owner-only.

        /home status            current snapshot
        /home what changed [h]  changes in the last h hours (default 12)
        /home unusual?          statistical anomalies
        """
        from ...integrations import expose as _expose
        twin = getattr(self, "_home_twin", None)
        if twin is None:
            twin = _expose.make_home_twin()
            self._home_twin = twin
        rest = (tail or "").strip().lower()
        if not rest or rest == "status":
            return twin.summary()
        if rest.startswith("what changed"):
            hours = 12.0
            parts = rest.split()
            if len(parts) > 2:
                try:
                    hours = float(parts[2])
                except ValueError as e:
                    record_failure("runtime_memory.RuntimeMemoryMixin._control_home", e)
            import time as _t
            return _expose.what_changed_since(
                twin, _t.time() - hours * 3600)
        if rest in ("unusual?", "unusual", "anomalies"):
            anomalies = twin.anomalies()
            if not anomalies:
                return "nothing unusual — everything matches your home's normal patterns."
            lines = ["⚠️ unusual:"]
            for a in anomalies[:8]:
                lines.append(f"• {a.message}")
            return "\n".join(lines)
        return ("usage: /home status | /home what changed [hours] | "
                "/home unusual?")

    def _control_store(self, tail: str, *, chat_key: str = "") -> str:
        """Self-hosted storefronts (Medusa / WooCommerce). Owner-only.

        /store provision <business>   provision a Medusa store
        /store woo <business> <url>    provision a WooCommerce store
        /store list                   all stores + status
        /store catalog <id> <desc>    AI-generate a product catalog
        /store products ...           the store's own catalog (add/list/remove/feed)
        /store page <product_id>      storefront page (cover brief, brief-only)
        /store pay ...                rails, quotes, charges, records, refunds, disputes
        /store invoice ...            create/list/pay
        /store subscribe ...          create/list/cancel
        /store ship ...               quotes, ETAs, shipments, tracking
        /store reconcile ...          payments → finance ledger (run/status/unreconciled)
        /store ticket ...             support inbox (open/list/reply/close/stats)
        /store report [YYYY-MM]       monthly revenue report
        /store tax <amount_kobo> [cc] Nigeria VAT 7.5% (or another jurisdiction)
        /store <id> <instruction>     conversational management
        """
        from ...commerce.commands import COMMERCE_VERBS, handle_store_commerce
        from ...commerce.medusa import StoreManager
        mgr = getattr(self, "_store_manager", None)
        if mgr is None:
            mgr = StoreManager()
            self._store_manager = mgr
        rest = (tail or "").strip()
        if not rest:
            return ("usage: /store provision <business> | /store woo "
                    "<business> <url> | /store list | /store catalog <id> "
                    "<description> | /store products ... | /store pay ... | "
                    "/store invoice ... | /store subscribe ... | /store ship ... | "
                    "/store reconcile ... | /store ticket ... | /store report "
                    "[YYYY-MM] | /store tax <amount_kobo> [cc] | /store <id> "
                    "<instruction>")
        low = rest.lower()
        if low == "list":
            stores = mgr.list()
            if not stores:
                return "no stores yet — /store provision <business>."
            lines = ["🏪 stores:"]
            for s in stores:
                lines.append(f"• {s.id}: {s.name} [{s.engine}] — {s.status}")
            return "\n".join(lines)
        if low.startswith("provision "):
            business = rest[len("provision "):].strip()
            try:
                store = mgr.provision_store(business)
            except Exception as exc:  # noqa: BLE001 — show the problem
                return f"provisioning failed: {exc}"
            return (f"🏪 store '{store.name}' → {store.status}\n"
                    f"API: {store.api_url}\nAdmin: {store.admin_url}")
        if low.startswith("woo "):
            parts = rest[4:].strip().split(None, 1)
            if len(parts) < 2:
                return "usage: /store woo <business> <site-url>"
            try:
                store = mgr.provision_woocommerce(parts[0], site_url=parts[1])
            except Exception as exc:  # noqa: BLE001
                return f"provisioning failed: {exc}"
            return (f"🏪 WooCommerce store '{store.name}' → {store.status}\n"
                    f"API: {store.api_url}")
        if low.startswith("catalog "):
            parts = rest[8:].strip().split(None, 1)
            if len(parts) < 2:
                return "usage: /store catalog <id> <business description>"
            store = mgr.get(parts[0])
            if store is None:
                return f"no store '{parts[0]}'. Use /store list."
            llm_fn = getattr(self, "_llm_fn", None)
            try:
                created = mgr.generate_catalog(store, parts[1], llm_fn=llm_fn)
            except Exception as exc:  # noqa: BLE001
                return f"catalog failed: {exc}"
            lines = [f"✅ {len(created)} products created:"]
            for p in created[:10]:
                lines.append(f"• {p['name']} — ₦{p['price_naira']:,}")
            return "\n".join(lines)
        # Commerce organs (audit gap R1-5): catalog, storefront,
        # payments, invoices, subscriptions, logistics, reconciliation,
        # support, analytics, tax — before the <id> <instruction>
        # fallthrough, so a store id can never shadow a commerce verb.
        first = low.split(None, 1)[0] if low else ""
        if first in COMMERCE_VERBS:
            return handle_store_commerce(
                rest, home=self.context.settings.home_path,
                settings=self.context.settings)
        # /store <id> <instruction>
        parts = rest.split(None, 1)
        if len(parts) < 2:
            return ("usage: /store <id> <instruction> — e.g. "
                    "'/store store_abc123 add 10% discount this weekend'")
        store = mgr.get(parts[0])
        if store is None:
            return f"no store '{parts[0]}'. Use /store list."
        result = mgr.manage(store, parts[1])
        return result.get("message", str(result))

    def _control_track(self, tail: str, *, chat_key: str = "") -> str:
        """Flight price watchers — persistent monitoring as a sentence.

        Owner-only.

        /track LOS LHR 2026-12-01 [under 400k]   watch a route
        /track list                              active watchers
        /untrack <watch_id>                      stop watching
        """
        from ...finance.ledger import format_naira
        from ...travel.watchers import PriceWatcher, parse_watch_request
        watcher = getattr(self, "_price_watcher", None)
        if watcher is None:
            watcher = PriceWatcher()
            self._price_watcher = watcher
        rest = (tail or "").strip()
        if not rest:
            return ("usage: /track LOS LHR 2026-12-01 [under 400k] | "
                    "/track list | /untrack <watch_id>")
        low = rest.lower()
        if low == "list":
            watches = watcher.list_watches()
            if not watches:
                return ("no active watchers — /track LOS LHR 2026-12-01 "
                        "to start one.")
            lines = ["✈️ watching:"]
            for w in watches:
                target = (f" (target {format_naira(w.target_kobo)})"
                          if w.target_kobo else "")
                last = (f" — last {format_naira(w.last_kobo)}"
                        if w.last_kobo else "")
                lines.append(f"• {w.id}: {w.route} {w.departure_date}"
                             f"{target}{last}")
            return "\n".join(lines)
        parsed = parse_watch_request(rest)
        if parsed is None or not parsed.get("departure_date"):
            return ("I need a route and date — e.g. "
                    "'/track LOS LHR 2026-12-01 under 400k'.")
        try:
            w = watcher.watch(
                parsed["origin"], parsed["destination"],
                parsed["departure_date"],
                target_kobo=parsed["target_kobo"])
        except ValueError as exc:
            return f"couldn't start the watch: {exc}"
        # immediate first check so the owner sees a price right away
        alert = None
        try:
            alert = watcher.check(w)
        except Exception as e:
            record_failure("runtime_memory.RuntimeMemoryMixin._control_track", e)
        msg = (f"👀 watching {w.route} on {w.departure_date}")
        if w.target_kobo:
            msg += f" — I'll ping you under {format_naira(w.target_kobo)}"
        msg += f" (id {w.id})."
        if alert is not None:
            msg += "\n" + alert.text
        elif w.last_kobo:
            msg += f" Current: {format_naira(w.last_kobo)}."
        return msg

    def _control_untrack(self, tail: str, *, chat_key: str = "") -> str:
        """Stop a price watcher. Owner-only. /untrack <watch_id>"""
        from ...travel.watchers import PriceWatcher
        watcher = getattr(self, "_price_watcher", None)
        if watcher is None:
            watcher = PriceWatcher()
            self._price_watcher = watcher
        wid = (tail or "").strip()
        if not wid:
            return "usage: /untrack <watch_id> — see /track list."
        if watcher.unwatch(wid):
            return f"stopped watching {wid}."
        return f"no watcher '{wid}'. Use /track list."

    def _control_trip(self, tail: str, *, chat_key: str = "") -> str:
        """Auto itineraries from forwarded booking confirmations. Owner-only.

        /trip                  list trips
        /trip <id>             itinerary summary
        /trip add <text>       parse a pasted confirmation
        /trip calendar <id>    sync to Google Calendar (confirmation-gated)
        /trip docs <id>        vault docs for a trip
        /trip visa <origin> <destination> <passport>
                               advisory visa answer from the curated table
                               (ISO codes, e.g. /trip visa NG GH NG) —
                               unknown routes stay unknown, never guessed.
        /trip visa <trip_id> <passport>
                               same answer for a built trip: the trip's
                               first flight's IATA codes are mapped to
                               countries through the airports data, then
                               answered through the same table — an
                               airport the data does not know stays
                               unknown, never guessed.
        """
        from ...travel.itinerary import (ItineraryBuilder,
                                         ItineraryStoreError,
                                         added_message)
        builder = getattr(self, "_trip_builder", None)
        if builder is None:
            builder = ItineraryBuilder()
            self._trip_builder = builder
        rest = (tail or "").strip()
        if not rest:
            trips = builder.list_trips()
            if trips is None:
                return ("trips unavailable right now — the trip store "
                        "couldn't be read; try again in a moment.")
            if not trips:
                return ("no trips yet — forward a booking confirmation "
                        "(email, PDF, screenshot) and I'll build the "
                        "itinerary.\nusage: /trip <id> | /trip add <text> | "
                        "/trip calendar <id> | /trip docs <id>")
            lines = ["🧳 trips:"]
            for t in trips[:10]:
                n = (len(t.flights) + len(t.hotels) + len(t.cars))
                lines.append(f"  • {t.id} — {t.name or 'untitled'} "
                             f"({n} segment(s))")
            return "\n".join(lines)
        low = rest.lower()
        if low.startswith("add "):
            trip = builder.ingest_email(rest[4:].strip())
            if trip.is_empty():
                return ("couldn't parse a booking from that — I need a "
                        "flight number, PNR, or hotel name. Try forwarding "
                        "the full confirmation.")
            return added_message(trip) + f"\n(trip id: {trip.id})"
        if low.startswith("calendar "):
            tid = rest[9:].strip()
            gcal = self._resolve_gcal()
            if gcal is None:
                return ("Google Calendar isn't connected — connect it first, "
                        "then /trip calendar <id>.")
            try:
                created = builder.to_calendar(tid, gcal, confirmed=False)
            except ItineraryStoreError:
                return ("trips unavailable right now — the trip store "
                        "couldn't be read; try again in a moment.")
            if not created:
                return (f"nothing to sync for {tid} — no dated segments, or "
                        "the trip doesn't exist.")
            return (f"📅 {len(created)} event(s) prepared for {tid} — "
                    "approve the calendar checkpoint to create them.")
        if low.startswith("docs "):
            tid = rest[5:].strip()
            try:
                docs = builder.vault_docs(tid)
            except ItineraryStoreError:
                return ("trips unavailable right now — the trip store "
                        "couldn't be read; try again in a moment.")
            if not docs:
                return f"no docs for {tid}."
            return f"📎 {tid} vault:\n" + "\n".join(f"  • {d}" for d in docs)
        if low.startswith("visa "):
            # Advisory only: the curated table answers from explicit ISO
            # codes, or — for a built trip — from the trip's first
            # flight's IATA codes mapped to countries through the
            # airports data (travel/airports.py). An airport the data
            # does not know stays unknown, never guessed.
            from ...travel.visa import documents_required, visa_needed

            parts = rest[5:].split()
            if len(parts) == 2 and parts[0].lower().startswith("trip_"):
                trip_id, passport = parts[0], parts[1].upper()
                answer = builder.visa_for_trip(trip_id, passport)
                if not answer["known"]:
                    return (f"🛂 {trip_id} ({passport} passport): "
                            f"unknown — {answer['notes']}")
                needed = answer["needed"]
                verdict = ("visa / ETA / ESTA required — apply before "
                           "travelling" if needed else "no visa needed")
                lines = [f"🛂 {answer['origin_iata']} → "
                         f"{answer['destination_iata']} "
                         f"({answer['origin_country']} → "
                         f"{answer['destination_country']}, "
                         f"{passport} passport): {answer['status']} — "
                         f"{verdict}."]
                if answer["stay_days"]:
                    lines.append(f"Stay: up to {answer['stay_days']} days.")
                docs = documents_required(
                    answer["origin_country"] or "",
                    answer["destination_country"] or "", passport)
                if docs["documents"]:
                    lines.append("Documents: "
                                 + ", ".join(docs["documents"]) + ".")
                if answer["notes"]:
                    lines.append(answer["notes"])
                return "\n".join(lines)
            if len(parts) != 3:
                return ("usage: /trip visa <origin> <destination> "
                        "<passport> — ISO country codes, "
                        "e.g. /trip visa NG GH NG")
            origin, destination, passport = (p.upper() for p in parts)
            answer = visa_needed(origin, destination, passport)
            if not answer["known"]:
                return (f"🛂 {origin} → {destination} "
                        f"({passport} passport): unknown — {answer['notes']}")
            needed = answer["needed"]
            verdict = ("visa / ETA / ESTA required — apply before "
                       "travelling" if needed else "no visa needed")
            lines = [f"🛂 {origin} → {destination} "
                     f"({passport} passport): {answer['status']} — "
                     f"{verdict}."]
            if answer["stay_days"]:
                lines.append(f"Stay: up to {answer['stay_days']} days.")
            docs = documents_required(origin, destination, passport)
            if docs["documents"]:
                lines.append("Documents: "
                             + ", ".join(docs["documents"]) + ".")
            if answer["notes"]:
                lines.append(answer["notes"])
            return "\n".join(lines)
        try:
            trip = builder.get_trip(rest.split()[0])
        except ItineraryStoreError:
            return ("trips unavailable right now — the trip store "
                    "couldn't be read; try again in a moment.")
        if trip is None:
            return ("usage: /trip <id> | /trip add <text> | "
                    "/trip calendar <id> | /trip docs <id>")
        return builder.summary(trip.id)

    def _control_i18n(self, tail: str, *, chat_key: str = "") -> str:
        """The /i18n reply — the shared i18n control (same words as
        ``nm i18n`` and the ``i18n`` brain tool).  Owner-only."""
        from ...i18n.control import control_i18n

        return control_i18n(tail, context=getattr(self, "context", None),
                            chat_key=chat_key)

    def _control_location(self, tail: str, *, chat_key: str = "") -> str:
        """The /location reply — the shared location control (same
        words as ``nm location`` and the ``location`` brain tool).
        Consent-gated primitives over the same stores ``/map fence``
        and ``/map share`` use.  Owner-only."""
        from ...location.control import control_location

        return control_location(
            tail, context=getattr(self, "context", None),
            chat_key=chat_key)

    def _control_travel(self, tail: str, *, chat_key: str = "") -> str:
        """The /travel reply — the shared travel control (same words
        as ``nm travel`` and the ``travel`` brain tool).  Price
        watchers, itineraries, visa, airports, white-label clients
        and group trips on one verb.  Owner-only."""
        from ...travel.control import control_travel

        return control_travel(
            tail, context=getattr(self, "context", None),
            chat_key=chat_key)

    def _resolve_gcal(self) -> Any:
        """Connected GCalendarConnector or None.

        The instance is injected by the runtime setup (``self._gcal_instance``).
        Never raises; returns None when calendar isn't wired up so the
        handler reports honestly instead of faking events.
        """
        try:
            return getattr(self, "_gcal_instance", None)
        except Exception as e:
            record_failure("runtime_memory.RuntimeMemoryMixin._resolve_gcal", e)
            return None

