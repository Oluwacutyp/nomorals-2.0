"""Health service layer — one action surface for chat, CLI and brain.

This is the revived ``expose`` promise made real: every action here
delegates to the existing health engines (timeline, coach, patterns,
previsit, nutrition, form, training, challenges, drift, interventions,
failures). No engine is duplicated; this module only routes, renders
designed system messages (framed, each command individually copyable
in ``<code>…</code>``), and attaches buttons that correspond to the
thing just displayed.

Surfaces sharing this layer:
- chat: ``control_health(tail)`` — the full ``/health`` verb set
  including the new ``status`` / ``caps`` verbs;
- CLI: ``nomorals.cmdline.commands.health._cmd_health`` (``nm health``);
- brain: ``nomorals.tools.health_standalone`` (the ``health`` tool).

Tracking/coaching only — Devon is not a doctor. Owner-scoped: the
timeline refuses community context, and so does this layer.
"""

from __future__ import annotations

import re
from typing import Any

from . import limits as _limits

__all__ = ["ACTIONS", "health_action", "control_health",
           "health_buttons", "render_help", "strip_markup"]

ACTIONS = (
    "status", "caps", "log", "timeline", "summary", "search", "ask",
    "readiness", "week", "patterns", "route", "costs", "prep",
    "visited", "exercise", "meal", "form", "gait", "gate", "burnout",
    "proof", "family", "failures", "help",
    "department", "metrics", "learning", "qa",
)

#: Buttons correspond to the displayed surface: after readiness you get
#: week/patterns/gate, after timeline you get summary/patterns/prep…
_BUTTONS: dict[str, tuple[tuple[str, str], ...]] = {
    "status": (("🩺 Readiness", "/health readiness"),
               ("📅 This week", "/health week"),
               ("🧢 Caps", "/health caps")),
    "caps": (("🩺 Status", "/health status"),
             ("📜 Timeline", "/health timeline")),
    "log": (("📜 Timeline", "/health timeline"),
            ("🧾 Summary", "/health summary")),
    "timeline": (("🧾 Summary", "/health summary"),
                 ("🔍 Patterns", "/health patterns"),
                 ("🩺 Prep for visit", "/health prep")),
    "summary": (("📜 Timeline", "/health timeline"),
                ("🩺 Prep for visit", "/health prep")),
    "search": (("📜 Timeline", "/health timeline"),),
    "ask": (("🩺 Readiness", "/health readiness"),
            ("📅 This week", "/health week")),
    "readiness": (("📅 This week", "/health week"),
                  ("🔍 Patterns", "/health patterns"),
                  ("🏋️ Train today", "/train today")),
    "week": (("🩺 Readiness", "/health readiness"),
             ("🔍 Patterns", "/health patterns")),
    "patterns": (("📜 Timeline", "/health timeline"),
                 ("🩺 Readiness", "/health readiness")),
    "route": (("🩺 Prep for visit", "/health prep"),
              ("💰 Costs", "/health costs")),
    "costs": (("🩺 Prep for visit", "/health prep"),
              ("🧭 Route care", "/health route")),
    "prep": (("💰 Costs", "/health costs"),
             ("📜 Timeline", "/health timeline")),
    "visited": (("📜 Timeline", "/health timeline"),),
    "exercise": (("📋 My exercises", "/health exercise list"),
                 ("🩺 Status", "/health status")),
    "meal": (("📜 Timeline", "/health timeline"),
             ("📅 This week", "/health week")),
    "form": (("🏋️ Train today", "/train today"),
             ("🩺 Readiness", "/health readiness")),
    "gait": (("🏋️ Train today", "/train today"),),
    "gate": (("🩺 Readiness", "/health readiness"),
             ("🏋️ Train today", "/train today")),
    "burnout": (("🩺 Readiness", "/health readiness"),
                ("📅 This week", "/health week")),
    "proof": (("🏆 Challenges", "/challenge"),),
    "family": (("🩺 Status", "/health status"),),
    "failures": (("🩺 Status", "/health status"),
                 ("🧢 Caps", "/health caps")),
    "help": (("🩺 Status", "/health status"),
             ("🩺 Readiness", "/health readiness"),
             ("📜 Timeline", "/health timeline")),
}


def health_buttons(action: str) -> list[dict[str, str]]:
    """Button specs for ``action`` — each runs its own command."""
    return [{"label": label, "command": command}
            for label, command in _BUTTONS.get(action, _BUTTONS["help"])]


def strip_markup(text: str) -> str:
    """Plain-text rendering (CLI): drop copyable-command markup."""
    return re.sub(r"</?code>", "", text or "")


def _frame(title: str, body: str) -> str:
    lines = [f"╭─ 🩺 {title} ─────────────────"]
    lines += [f"│ {line}" if line else "│"
              for line in (body or "").splitlines()]
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def render_help() -> str:
    rows = [
        ("status", "organ status: data, readiness, caps, vision"),
        ("caps", "every cap + its NM_HEALTH_* knob (0 = unlimited)"),
        ("log <text>", "log an event (\"headache, 3/5, since morning\")"),
        ("timeline [n]", "chronological entries (0 = all)"),
        ("summary [days]", "recap (default 30 days, 0 = all time)"),
        ("search <text>", "search your log"),
        ("ask <question>", "ask your biometrics"),
        ("readiness", "recovery score from sleep + HRV + strain"),
        ("week", "this week's movement/sleep/recovery recap"),
        ("patterns", "mood↔sleep correlations from your logs"),
        ("route <symptoms>", "conservative care routing (navigation)"),
        ("costs", "typical Nigerian private-hospital costs"),
        ("prep [symptoms]", "pre-visit packet"),
        ("visited <notes>", "post-visit recap, structured"),
        ("exercise …", "structured CBT exercises (list|show|kinds)"),
        ("meal [photo]", "photo meal logging"),
        ("form <video> <exercise>", "lifting-form analysis (vision)"),
        ("gait <video>", "running gait risk flags (vision)"),
        ("gate", "recovery gate for a hard session"),
        ("burnout", "3-day burnout forecast from readiness history"),
        ("proof <photo>", "challenge photo-proof verification"),
        ("family", "family-mode blueprint (design only, honest)"),
        ("failures", "health failure ledger"),
    ]
    body = "\n".join(f"<code>/health {verb}</code> — {what}"
                     for verb, what in rows)
    body += ("\n<code>/train today</code> — recovery-gated workout"
             "\n<code>/form analyze &lt;video&gt; &lt;exercise&gt;</code>"
             " — form coach"
             "\ntracking only — I'm not a doctor.")
    return _frame("HEALTH", body)


def _result(action: str, text: str, *, ok: bool = True,
            data: Any = None) -> dict[str, Any]:
    return {"ok": ok, "action": action, "text": text, "data": data,
            "buttons": health_buttons(action)}


def _timeline(timeline: Any) -> tuple[Any, bool]:
    if timeline is not None:
        return timeline, False
    from .timeline import HealthTimeline
    return HealthTimeline(), True


def _status(tl: Any) -> dict[str, Any]:
    from .coach import HealthCoach
    from .failures import failure_count
    from .timeline import health_db_path
    events = tl.timeline(limit=0)
    readiness = HealthCoach(timeline=tl).readiness(log=False)
    caps = _limits.limits_report()
    data = {
        "events": len(events),
        "last_event": ({"when": events[-1].when_str(),
                        "type": events[-1].event_type,
                        "text": events[-1].text[:120]}
                       if events else None),
        "logging_streak_days": tl.logging_streak(),
        "readiness": {"level": readiness.level,
                      "score": readiness.score,
                      "has_data": readiness.has_data},
        "failures_total": failure_count(),
        "form_vision": caps["form_vision"],
        "db_path": str(health_db_path()),
        "caps": caps["caps"],
    }
    body = (
        f"events logged: {data['events']} · streak: "
        f"{data['logging_streak_days']}d\n"
        + (f"last: {data['last_event']['when']} · "
           f"{data['last_event']['type']} — {data['last_event']['text']}\n"
           if data["last_event"] else "last: nothing logged yet\n")
        + (f"readiness: {readiness.level} ({readiness.score:.0f}/100)\n"
           if readiness.has_data else
           "readiness: no synced biometrics yet (honest gap)\n")
        + f"form vision: {caps['form_vision']} · "
          f"failures recorded: {data['failures_total']}\n"
          f"db: {data['db_path']}\n"
          "<code>/health caps</code> — caps & knobs · "
          "<code>/health readiness</code> · "
          "<code>/health timeline</code>")
    return _result("status", _frame("HEALTH STATUS", body), data=data)


def health_action(action: str, *, text: str = "", days: int = 30,
                  limit: int = 50, path: str = "", exercise: str = "",
                  chat_key: str = "", timeline: Any = None,
                  vision: Any = None, seer: Any = None,
                  readiness_history: Any = None) -> dict[str, Any]:
    """Run one health action over the real engines. Never raises.

    Every outcome records department learning under its true
    label (ok=success, engine failure=errored, unknown/usage=
    denied access-path) via ``health.department``."""
    import time as _time
    _started = _time.perf_counter()
    result = _health_action(action, text=text, days=days, limit=limit,
                            path=path, exercise=exercise,
                            chat_key=chat_key, timeline=timeline,
                            vision=vision, seer=seer,
                            readiness_history=readiness_history)
    try:
        from .department import record_health_outcome
        act = str(result.get("action") or action or "status")
        if result.get("ok"):
            record_health_outcome(
                act, True, detail=f"health {act}",
                latency_ms=(_time.perf_counter() - _started) * 1000)
        elif act == "help":
            record_health_outcome(
                act, False, detail="denied: unknown/usage action",
                status="denied",
                latency_ms=(_time.perf_counter() - _started) * 1000)
        else:
            record_health_outcome(
                act, False,
                detail=f"errored: {(result.get('data') or {}).get('error') or 'action failed'}",
                status="errored",
                latency_ms=(_time.perf_counter() - _started) * 1000)
    except Exception:  # noqa: BLE001 - learning never breaks health
        pass
    return result


def _health_action(action: str, *, text: str = "", days: int = 30,
                   limit: int = 50, path: str = "", exercise: str = "",
                   chat_key: str = "", timeline: Any = None,
                   vision: Any = None, seer: Any = None,
                   readiness_history: Any = None) -> dict[str, Any]:
    action = (action or "status").strip().lower()
    if action in ("prices",):
        action = "costs"
    if action not in ACTIONS:
        return _result("help", render_help(), ok=False, data={
            "error": f"unknown health action {action!r}",
            "actions": list(ACTIONS)})
    try:
        if action == "help":
            return _result("help", render_help(),
                           data={"actions": list(ACTIONS)})
        if action in ("department", "metrics", "learning", "qa"):
            from .department import run_health_department, suppress_learning
            dept_action = {"department": "health"}.get(action, action)
            with suppress_learning():
                data = run_health_department(dept_action)
            return _result(action, f"health {action}: "
                           f"{'ok' if data.get('ok') else 'failed'}",
                           ok=bool(data.get("ok")), data=data)
        if action == "caps":
            return _result("caps", _limits.render_limits(),
                           data=_limits.limits_report())
        if action == "family":
            from .expose import family_mode_blueprint
            bp = family_mode_blueprint()
            return _result("family", _frame(
                "FAMILY MODE", bp["status"] + "\n" + bp["guarantee_today"]
                + "\n" + "\n".join(f"• {d}" for d in bp["design"])),
                data=bp)
        if action == "failures":
            from .failures import format_failures, recent_failures
            return _result("failures", format_failures(limit),
                           data=[{"site": f.site, "type": f.exc_type,
                                  "message": f.message, "ts": f.ts}
                                 for f in recent_failures(limit)])
        if action == "costs":
            from .expose import price_transparency
            return _result("costs", price_transparency())
        if action == "meal":
            from .expose import log_meal_photo
            if path:
                data = log_meal_photo(path, seer=seer)
                if not data.get("ok"):
                    return _result("meal", "couldn't log this one — "
                                   f"{data.get('error') or 'photo unreadable'}"
                                   ". try a clearer photo of the food.",
                                   ok=False, data=data)
                lines = ["🍽️ meal logged from photo:"]
                lines += [f"  • {i['name']} — {i['cal_low']}-"
                          f"{i['cal_high']} cal" for i in data["items"]]
                lines.append(f"photo estimate: "
                             f"{data['photo_estimate']['text']}")
                lines.append(f"adjusted: "
                             f"{data['undercount_adjusted']['text']}")
                lines += [f"{n}. {q}" for n, q in
                          enumerate(data["follow_up_questions"], 1)]
                lines.append(data["note"])
                return _result("meal", "\n".join(lines), data=data)
            if chat_key:
                from . import nutrition as _nut
                _nut.arm_meal_flow(chat_key)
                return _result("meal", "send a photo of your meal — I'll "
                               "identify the foods and ask only what the "
                               "photo can't answer (oil, portion, drinks).")
            return _result("meal", "usage: <code>/health meal "
                           "&lt;photo path&gt;</code> — or run it in chat "
                           "and send the photo.", ok=False)
        if action in ("form", "gait"):
            mode = _limits.form_vision_mode()
            if action == "form":
                from .expose import analyze_lifting_form
                if not path or not exercise:
                    return _result("form", "usage: <code>/health form "
                                   "&lt;video&gt; &lt;exercise&gt;</code>",
                                   ok=False)
                data = analyze_lifting_form(
                    path, exercise, vision=vision, vision_mode=mode)
                body = (f"{exercise}: {data['band']} "
                        f"({data['score']:.0%}) · vision: {mode}\n"
                        + "\n".join(f"• {i['label']}: {i['observed']} → "
                                    f"{i['fix']}" for i in data["issues"])
                        + f"\n{data['note']}")
                return _result("form", _frame("FORM", body),
                               ok=bool(data["available"]), data=data)
            from .form import analyze_gait
            if not path:
                return _result("gait", "usage: <code>/health gait "
                               "&lt;video&gt;</code>", ok=False)
            if mode == "off" and vision is None:
                return _result("gait", "vision is off "
                               "(NM_HEALTH_FORM_VISION=off) — gait "
                               "analysis unavailable, nothing faked.",
                               ok=False)
            gait = analyze_gait(path, vision=vision)
            return _result("gait", gait.format(),
                           ok=bool(gait.available),
                           data={"available": gait.available,
                                 "vision_mode": mode})
        if action == "proof":
            from .expose import verify_challenge_photo
            if not path:
                return _result("proof", "usage: <code>/health proof "
                               "&lt;photo&gt;</code>", ok=False)
            data = verify_challenge_photo(path, verifier=seer)
            return _result("proof", f"accepted: {data['accepted']} — "
                           f"{data['verdict']}\n{data['note']}", data=data)
        if action == "exercise":
            from .interventions import control_interventions
            return _result("exercise", control_interventions(text))
        if action == "gate":
            from .expose import gate_hard_session
            tl, own = _timeline(timeline)
            try:
                from .coach import HealthCoach
                r = HealthCoach(timeline=tl).readiness(log=False)
                data = (gate_hard_session(readiness_score=r.score)
                        if r.has_data else gate_hard_session())
            finally:
                if own:
                    tl.close()
            return _result("gate", data["message"], data=data)
        if action == "burnout":
            from .expose import forecast_burnout
            history = list(readiness_history or [])
            if not history:
                tl, own = _timeline(timeline)
                try:
                    from .coach import HealthCoach
                    history = [p.score for p in
                               HealthCoach(timeline=tl)
                               .readiness_history(days=14)]
                finally:
                    if own:
                        tl.close()
            data = forecast_burnout(history)
            return _result("burnout", data["forecast"], data=data)

        # ── timeline-backed actions ────────────────────────────────
        tl, own = _timeline(timeline)
        try:
            if action == "status":
                return _status(tl)
            if action == "log":
                if not text.strip():
                    return _result("log", "usage: <code>/health log "
                                   "&lt;text&gt;</code>", ok=False)
                from .timeline import parse_health_note
                draft = parse_health_note(text)
                ev = tl.log(draft["event_type"], draft["text"],
                            severity=draft["severity"], source="service")
                sev = f" [{ev.severity}/5]" if ev.severity else ""
                return _result("log", f"logged 🩺 {ev.event_type}{sev}: "
                               f"{ev.text[:120]}",
                               data={"id": ev.id, "type": ev.event_type,
                                     "severity": ev.severity})
            if action == "timeline":
                events = tl.timeline(limit=limit, recent=True)
                if not events:
                    return _result("timeline", "health timeline is empty "
                                   "— <code>/health log &lt;text&gt;</code> "
                                   "to start.", data=[])
                lines = [f"🩺 health timeline ({len(events)} entries):"]
                for ev in events:
                    sev = f" [{ev.severity}/5]" if ev.severity else ""
                    lines.append(f"• {ev.when_str()} · {ev.event_type}"
                                 f"{sev}: {ev.text[:100]}")
                return _result("timeline", "\n".join(lines), data=[
                    {"id": e.id, "type": e.event_type, "text": e.text,
                     "ts": e.ts, "severity": e.severity} for e in events])
            if action == "summary":
                # days <= 0 = all time (no 365-day cap on this surface)
                return _result("summary",
                               tl.summary(days=days))
            if action == "search":
                if not text.strip():
                    return _result("search", "usage: <code>/health search "
                                   "&lt;text&gt;</code>", ok=False)
                hits = tl.search(text, limit=limit)
                body = "\n".join(f"• {e.when_str()} · {e.event_type}: "
                                 f"{e.text[:100]}" for e in hits) \
                    or f"no matches for {text!r} in your log."
                return _result("search", body, data=[
                    {"id": e.id, "type": e.event_type, "text": e.text}
                    for e in hits])
            if action in ("ask", "readiness", "week"):
                from .coach import HealthCoach
                coach = HealthCoach(timeline=tl)
                if action == "ask":
                    if not text.strip():
                        return _result("ask", "usage: <code>/health ask "
                                       "&lt;question&gt;</code>", ok=False)
                    ans = coach.ask(text)
                    return _result("ask", ans.text,
                                   data={"has_data": ans.has_data,
                                         "intent": ans.intent})
                if action == "readiness":
                    r = coach.readiness()
                    return _result("readiness", r.format(), data={
                        "level": r.level, "score": r.score,
                        "has_data": r.has_data, "reasons": r.reasons})
                ans = coach.weekly_recap()
                return _result("week", ans.text,
                               data={"has_data": ans.has_data})
            if action == "patterns":
                from .patterns import detect_patterns, format_patterns
                pats = detect_patterns(tl, days=days if days > 0 else 36500)  # patterns engine needs a window; 0=all-time approx
                return _result("patterns", format_patterns(pats),
                               data=[str(p) for p in pats])
            if action == "route":
                if not text.strip():
                    return _result("route", "usage: <code>/health route "
                                   "&lt;symptoms&gt;</code>", ok=False)
                from .previsit import format_route, triage_route
                symptoms = [s.strip() for s in text.split(",") if s.strip()]
                route = triage_route(
                    symptoms or [text.strip()],
                    history=tl.timeline(event_type="symptom", limit=20))
                return _result("route", format_route(route))
            if action == "prep":
                from .previsit import prepare_visit
                symptoms = [s.strip() for s in text.split(",")
                            if s.strip()] or None
                return _result("prep", prepare_visit(symptoms, timeline=tl))
            if action == "visited":
                if not text.strip():
                    return _result("visited", "usage: <code>/health visited "
                                   "&lt;what the doctor said&gt;</code>",
                                   ok=False)
                from .previsit import format_recap, summarize_visit
                return _result("visited", format_recap(
                    summarize_visit(text.strip(), timeline=tl)))
        finally:
            if own:
                tl.close()
        return _result("help", render_help(), ok=False)
    except Exception as exc:  # noqa: BLE001 — service never raises
        from .failures import record_failure
        record_failure(f"service.{action}", exc)
        return _result(action, f"health {action} unavailable: {exc}",
                       ok=False, data={"error": str(exc)})


def control_health(tail: str, *, chat_key: str = "",
                   timeline: Any = None) -> str:
    """Chat entry: the full ``/health`` verb set. Owner-only upstream.

    ``/health`` / ``/health help`` → designed help; ``status`` and
    ``caps`` are new; every other verb delegates to the same engines
    the runtime already used, so behaviour is preserved.
    """
    raw = (tail or "").strip()
    if not raw or raw.split()[0].lower() in ("help", "?"):
        return render_help()
    verb, _, rest = raw.partition(" ")
    verb, rest = verb.lower(), rest.strip()
    kwargs: dict[str, Any] = {"chat_key": chat_key, "timeline": timeline}
    if verb == "summary" and rest.isdigit():
        kwargs["days"] = int(rest)
    elif verb == "timeline" and rest.isdigit():
        kwargs["limit"] = int(rest)
    elif verb == "meal":
        kwargs["path"] = rest
    elif verb == "form":
        parts = rest.split()
        kwargs["path"] = parts[0] if parts else ""
        kwargs["exercise"] = parts[1] if len(parts) > 1 else ""
    elif verb in ("gait", "proof"):
        kwargs["path"] = rest
    else:
        kwargs["text"] = rest
    return health_action(verb, **kwargs)["text"]
