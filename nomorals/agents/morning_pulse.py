"""Morning pulse — the autonomous daily briefing with voice.

The user's priority demonstration of system autonomy: news → briefing →
voice → delivery, all automatic, no manual commands.  Fires daily at the owner-set slot time (default 06:00 in the
owner's timezone, Africa/Lagos).  The legacy anchor was 23:00
America/Denver — arithmetic that lands at 06:00 Lagos but reads as
"morning at 11pm"; wave-14 made every slot owner-editable by
command and button (``nomorals.pulses.slots``) and anchored the
defaults to the owner.

Pipeline (``run_pulse``):
1. **News radar** — ``NewsAgent.run()`` fetches fresh items so the pulse
   never reports stale news.
2. **Compose** — ``BriefingComposer`` builds the text briefing; the LLM
   then writes a conversational two-host script from it.
3. **Voice** — ``UniversalTTS`` synthesizes each host turn; turns are
   concatenated into one audio file.
4. **Deliver** — text via ``Notifier.publish``; audio via the shared
   voice transport (``social.chat.voice_transport``): a voice bubble
   when the surface lands one, a labelled audio file otherwise —
   never a file passed off as a voice note.

Every stage degrades gracefully: news failure → pulse still goes out with
the briefing; voice failure → text still delivers; total failure → a short
fallback message, never silence.  Never raises.

Scheduler: ``ensure_pulse_job`` registers one durable ``morning-pulse``
job (idempotent by name) at the configured slot time/timezone.  Safe to call
on every boot.  Wired into ``PartnerRuntime`` alongside
``ensure_briefing_job``.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from ..llm.brain import brain_for
from ..scheduler.ensure import ensure_job, remove_job_by_name
from .failures import record_failure

_log = logging.getLogger(__name__)

PULSE_JOB_NAME = "morning-pulse"
#: Owner-anchored defaults (wave-14): morning means morning where
#: the owner lives.  The legacy 23:00 America/Denver anchor landed
#: at 06:00 Africa/Lagos; the default now says so directly.  Any
#: explicit owner setting (settings seed, sidecar, command edit)
#: still wins over these defaults.
DEFAULT_PULSE_TIME = "06:00"
PULSE_TIMEZONE = "Africa/Lagos"
#: The retired anchor, kept for migration/reporting only.
LEGACY_PULSE_TIME = "23:00"
LEGACY_PULSE_TIMEZONE = "America/Denver"

#: Two hosts for the conversational format (cf. the Setorch reference's
#: "Brian & Emma").  espeak voice variants: plain + female variant.
HOST_1_NAME = "Devon"
HOST_1_VOICE = ""          # default espeak voice
HOST_2_NAME = "Pulse"
HOST_2_VOICE = "en+f3"    # espeak female variant


# ── prefs ────────────────────────────────────────────────────────────────

def _workspace_dir(context: Any) -> str:
    return str(getattr(getattr(context, "settings", None),
                       "workspace_dir", "") or "")


def _store(context: Any) -> dict[str, Any]:
    """The durable owner-edit document (pulse_prefs.json)."""
    from ..pulses.slots import load_store

    return load_store(
        _workspace_dir(context) or None,
        on_error=lambda exc: record_failure(
            "morning_pulse._store.sidecar", exc))


def owner_timezone(context: Any) -> str:
    """The owner's timezone: command edit > settings > env > Lagos."""
    store = _store(context)
    if store.get("owner_timezone"):
        return str(store["owner_timezone"])
    settings = getattr(context, "settings", None)
    for key in ("owner_timezone", "timezone", "pulse_timezone"):
        value = getattr(settings, key, None) if settings else None
        if isinstance(value, str) and value.strip():
            return value.strip()
    from ..pulses.timezone import resolve_owner_tz

    name, _tz, _src = resolve_owner_tz(None)
    return name


def _scope(scope: str | None) -> str:
    from ..pulses.slots import normalize_scope

    return normalize_scope(scope)


def _is_group_scope(scope: str | None) -> bool:
    return _scope(scope).startswith("group:")


def _group_key(scope: str | None) -> str:
    canonical = _scope(scope)
    return canonical[len("group:"):] if canonical.startswith(
        "group:") else ""


def _scope_digest(scope: str) -> str:
    import hashlib

    return hashlib.sha1(scope.encode()).hexdigest()[:10]


def scope_timezone(context: Any, scope: str | None = "owner") -> str:
    """Reference timezone for a scope (owner's, or the group's own).

    A group that never set one seeds from the owner's zone — a
    default, not a leak: group edits write only the group subtree.
    """
    if not _is_group_scope(scope):
        return owner_timezone(context)
    from ..pulses.slots import scoped_store

    sub = scoped_store(_store(context), _scope(scope))
    return str(sub.get("timezone") or sub.get("owner_timezone")
               or owner_timezone(context))


def _scoped(context: Any, scope: str | None) -> dict[str, Any]:
    from ..pulses.slots import scoped_store

    return scoped_store(_store(context), _scope(scope))


def _prefs(context: Any) -> dict[str, Any]:
    """Morning prefs — a view over :func:`_slot_prefs` (one truth)."""
    prefs = _slot_prefs(context, "morning")
    return {"time": prefs["time"], "timezone": prefs["timezone"],
            "enabled": prefs["enabled"]}


def pulse_time(context: Any) -> str:
    """Daily pulse time HH:MM (default 06:00 owner-local)."""
    return str(_prefs(context).get("time") or DEFAULT_PULSE_TIME)


def pulse_timezone(context: Any) -> str:
    """Pulse timezone (default: the owner's timezone)."""
    return str(_prefs(context).get("timezone") or PULSE_TIMEZONE)


def pulse_enabled(context: Any) -> bool:
    return bool(_prefs(context).get("enabled", True))


# ── last-run marker (catch-up + "did it deliver?" observability) ──

def _marker_path(context: Any) -> Path | None:
    """Sidecar JSON: the last pulse run's outcome.  Never raises."""
    try:
        ws = getattr(getattr(context, "settings", None), "workspace_dir", "")
        if not ws:
            return None
        return Path(ws) / "pulse_last_run.json"
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._marker_path", exc)
        return None


def _read_marker(context: Any) -> dict[str, Any]:
    try:
        p = _marker_path(context)
        if p is not None and p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._read_marker", exc)
        pass
    return {}


def _write_marker(context: Any, result: dict[str, Any]) -> None:
    try:
        p = _marker_path(context)
        if p is None:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "ts": time.time(),
            "stages": result.get("stages", []),
            "delivered_text": bool(result.get("delivered_text")),
            "delivered_audio": bool(result.get("delivered_audio")),
            "elapsed_s": result.get("elapsed_s", 0),
        }), encoding="utf-8")
    except Exception:  # noqa: BLE001
        _log.debug("morning-pulse: marker write failed", exc_info=True)


def last_pulse_run(context: Any) -> dict[str, Any]:
    """When the pulse last ran and whether it reached the owner."""
    return _read_marker(context)


def _pulse_due_today(context: Any) -> float:
    """Epoch of today's pulse time in the pulse timezone (DST-safe)."""
    return _slot_due_today(context, "morning")


def check_pulse_catchup(context: Any, *, explicit: bool = False) -> dict[str, Any]:
    """Catch-up for the pulse (mirrors briefing.check_catchup).

    A missed pulse is SKIPPED, never fired late (owner order
    2026-11-20): if today's pulse time passed without a delivery, the
    miss is journaled and the next firing stays on the clock.  Only an
    explicit catch-up — the ``pulse`` tool's ``catchup`` action, or
    ``/pulse catchup`` — runs the missed pulse on demand.  Safe to
    call on every boot.  Never raises.
    """
    try:
        if not pulse_enabled(context):
            return {"catchup": False, "reason": "pulse disabled"}
        due = _pulse_due_today(context)
        now = time.time()
        if not due or now < due:
            return {"catchup": False, "reason": "pulse time not reached"}
        marker = _read_marker(context)
        last_ts = float(marker.get("ts") or 0)
        if last_ts >= due and (marker.get("delivered_text")
                               or marker.get("delivered_audio")):
            return {"catchup": False, "reason": "already delivered"}
        run_late, reason = _catchup_gate(context, "morning", due, now,
                                         explicit=explicit)
        if not run_late:
            _journal_missed_skip(context, "morning",
                                 PULSE_JOB_NAME, due, now, reason=reason)
            return {"catchup": False, "reason": reason}
        _log.info("morning-pulse: explicit catch-up firing (last delivered "
                  "run before today's %s)", pulse_time(context))
        result = run_pulse(context)
        result["catchup"] = True
        return result
    except Exception as exc:  # noqa: BLE001
        _log.warning("morning-pulse catch-up failed: %s", exc)
        return {"catchup": False, "reason": f"{type(exc).__name__}: {exc}"}


# ── scheduler registration ───────────────────────────────────────────────

#: Execution policies for the pulse job: a missed pulse is SKIPPED,
#: never fired late (owner order 2026-11-20 — a missed morning/evening
#: pulse firing hours late throws the day's clock off balance); the
#: next firing stays on the clock (missed_fire_policy=skip, now
#: phase-preserving in the scheduler).  Pulses must never stack two
#: (overlap=skip), and get a generous wall-clock cap for TTS.
PULSE_POLICIES = {
    "missed_fire_policy": "skip",
    "overlap_policy": "skip",
    "run_timeout_s": 1800.0,
}


def _pulse_spec_matches(job_spec: str, want: str) -> bool:
    """True when the stored job spec is the wanted pulse time.

    The stored spec may carry the timezone (``"23:00 America/Denver"``);
    only the wall-clock part is compared.
    """
    return bool(job_spec) and job_spec.split()[0] == want


def ensure_pulse_job(context: Any) -> dict[str, Any]:
    """Register the single durable ``morning-pulse`` job (idempotent).

    Runs ``daily HH:MM`` at the configured pulse time/timezone, with
    the owner's catch-up policy as ``missed_fire_policy`` (default
    ``skip``), ``overlap_policy=skip`` (pulses never stack), and a 30-minute
    run cap for TTS.  Safe to call on every boot.  If the owner changed
    the time — or the policies drifted — the job is replaced.
    """
    from .scheduler import Scheduler

    sched = Scheduler(context)
    want = pulse_time(context)
    tz = pulse_timezone(context)
    job = ensure_job(
        sched, PULSE_JOB_NAME, f"daily {want}", "tool",
        {"tool": "pulse", "args": {"action": "run"}},
        timezone=tz, **_slot_policies(context, "morning"),
        on_error=lambda site, exc: record_failure(
            f"morning_pulse.ensure_pulse_job.{site}", exc))
    _log.info("scheduled morning-pulse job: %s (daily %s %s)",
              PULSE_JOB_NAME, want, tz)
    # scheduled = this call (re)registered the job (created OR
    # updated/replaced); already_scheduled = it existed before.
    return {"name": PULSE_JOB_NAME, "scheduled": job.get("status") in ("created", "updated"), "already_scheduled": job.get("status") != "created", "status": job.get("status"),
            "job_id": job.get("id")}


# ── stage runner ─────────────────────────────────────────────────────────

def _run_stage(name: str, fn: Any, *, attempts: int = 2,
               base_delay_s: float = 5.0) -> tuple[bool, Any, float, int]:
    """Run one pipeline stage with exponential-backoff retries.

    Returns ``(ok, value, seconds, attempts_used)``.  Never raises — a
    stage that exhausts its attempts reports ``ok=False`` and the
    pipeline degrades gracefully to the next stage.
    """
    started = time.monotonic()
    last_exc: Exception | None = None
    for attempt in range(1, max(1, attempts) + 1):
        try:
            value = fn()
            return True, value, time.monotonic() - started, attempt
        except Exception as exc:  # noqa: BLE001 - a stage failure is a result
            last_exc = exc
            _log.warning("morning-pulse: stage %s attempt %d/%d failed: %s",
                         name, attempt, attempts, exc)
            if attempt < attempts:
                time.sleep(min(60.0, base_delay_s * (2.0 ** (attempt - 1))))
    _log.error("morning-pulse: stage %s failed after %d attempt(s): %s",
               name, attempts, last_exc)
    return False, None, time.monotonic() - started, attempts


def _ledger(context: Any, kind: str, summary: str, *,
            cost_seconds: float = 0.0, ok: bool = True,
            learned: str = "",
            metadata: dict[str, Any] | None = None) -> None:
    """Journal to the unified autonomy ledger.  Never raises."""
    try:
        from .autonomy_ledger import record_ledger

        record_ledger(context, "pulse", kind, PULSE_JOB_NAME, summary,
                      cost_seconds=cost_seconds, ok=ok, learned=learned,
                      metadata=metadata)
    except Exception:  # noqa: BLE001
        _log.debug("morning-pulse ledger write failed", exc_info=True)


def _slot_policy(context: Any, slot: str,
                 scope: str | None = "owner") -> str:
    """Effective catch-up policy: per-slot edit > scope global > skip."""
    prefs = _slot_prefs(context, slot, scope=scope)
    if prefs.get("catchup"):
        return str(prefs["catchup"])
    return str(_scoped(context, scope).get("catchup_policy")
               or "skip")


def _slot_policies(context: Any, slot: str,
                   scope: str | None = "owner") -> dict[str, Any]:
    """Scheduler policies for a slot, honouring the owner's policy.

    ``skip`` keeps the historical never-fire-late behaviour;
    ``catchup``/``window:<h>`` map to the scheduler's fire-late
    handling where it exists, and the boot catch-up gate
    (:func:`_catchup_gate`) enforces the window either way.
    """
    policies = dict(PULSE_POLICIES)
    if _slot_policy(context, slot, scope=scope) != "skip":
        policies["missed_fire_policy"] = "fire_now"
    return policies


def _catchup_gate(context: Any, slot: str, due: float, now: float,
                  *, explicit: bool,
                  scope: str | None = "owner") -> tuple[bool, str]:
    from ..pulses.slots import catchup_decision

    return catchup_decision(_slot_policy(context, slot, scope=scope),
                            due_ts=due, now_ts=now, explicit=explicit)


def _journal_missed_skip(context: Any, slot: str, job_name: str,
                         due: float, now: float,
                         reason: str = "",
                         scope: str | None = "owner") -> str:
    """Journal a missed slot as skipped, never fired late.

    Returns the reason string.  The miss is visible in the autonomy
    ledger (kind ``skipped``, lateness + policy in the metadata) and
    in the log — never silent.
    """
    lateness = int(now - due)
    if not reason:
        reason = (f"missed: skipped — {slot} slot was {lateness}s late, "
                  f"not fired (missed_fire_policy=skip); next firing "
                  f"stays on the clock")
    _log.info("pulse/%s: %s", slot, reason)
    # The ledger summary names the slot: catchup_decision's reason
    # is slot-agnostic, and a skipped row that doesn't say WHICH
    # pulse was missed is not journaled by name.
    summary = reason if slot in reason else f"{slot} pulse: {reason}"
    _ledger(context, "skipped", summary, ok=False, metadata={
        "slot": slot, "job": job_name, "lateness_s": lateness,
        "missed_fire_policy": _slot_policy(context, slot,
                                           scope=scope),
        "scope": _scope(scope),
        "stale": True})
    return reason


def _emit_bus(data: dict[str, Any]) -> None:
    """Publish ``pulse.finished`` for other systems.  Fail-open."""
    try:
        from ..core.events import Event, global_bus

        global_bus.publish(Event(topic="pulse.finished", data=data,
                                 source="nomorals.agents.morning_pulse"))
    except Exception:  # noqa: BLE001
        _log.debug("morning-pulse bus publish failed", exc_info=True)


# ── the pipeline ─────────────────────────────────────────────────────────

def _fetch_news(context: Any) -> tuple[list[dict[str, Any]],
                                      dict[str, Any]]:
    """News radar stage.  Returns ``(catch-up items, pick)``; raises
    only on unexpected breakage — the stage runner converts that to
    a graceful degradation.

    Streaming (owner order 2026-11-18): ``poll()`` pushes what clears
    the interest bar as it finds it, so the pulse no longer carries
    the full undelivered pile.  What the poll holds (quiet hours /
    the per-day cap / no score yet) is the catch-up — the pick's top
    held stories by interest, bounded — and the pick names what the
    slot archives once the catch-up confirms, so the pile drains
    every slot instead of rolling into an 82-page digest.  ``poll()``
    (not ``run()``) is the fetch call — ``run()`` briefs via
    ``brief()``, which would mark the set delivered before this
    pulse has delivered anything.
    """
    from .news import NewsAgent

    agent = NewsAgent(context)
    _migrate_seen_store(context, agent)
    report = agent.poll()
    pick: dict[str, Any] = {"shown": [], "archivable": [],
                            "held_rest": 0, "not_shown": 0, "line": ""}
    if not report.get("ok"):
        return [], pick
    pick = agent.pick_catchup()
    items = pick["shown"]
    # Owner-language delivery (translation organ): rows are localized
    # HERE, at the pulse's composition input, so the headlines, the
    # story segments and the voice script (written from these items)
    # are all in the owner's language before TTS ever sees them.
    if items:
        from ..llm.translate import localize_news_rows

        items = localize_news_rows(context, items)
    _log.info("morning-pulse: news radar got %d items (%d held over)",
              len(items), pick["not_shown"])
    return items, pick


def _compose_briefing(context: Any) -> str:
    """Briefing compose stage.  Returns the text (possibly a fallback)."""
    text, _briefing = _compose_briefing_doc(context)
    return text


def _compose_briefing_doc(context: Any) -> tuple[str, Any]:
    """Compose stage, Doc form: ``(text, briefing)``.

    The briefing object rides along so the delivery stage can do
    its delivery-confirmed bookkeeping (F7: the alert-digest fold —
    see :func:`mark_briefing_digest_folded`) against exactly the
    sections that were composed, budgets applied.
    """
    from datetime import datetime

    from ..core.tz import safe_zoneinfo
    from .morning_briefing import BriefingComposer

    composer = BriefingComposer()
    tz = safe_zoneinfo(pulse_timezone(context))
    date = datetime.now(tz).strftime("%Y-%m-%d")
    briefing = composer.compose(context, date)
    return briefing.render_text(), briefing


def run_pulse(context: Any) -> dict[str, Any]:
    """Run the full morning-pulse pipeline.  Never raises.

    Every stage runs through the stage runner (exponential-backoff
    retries), lands a ledger entry with its cost, and degrades
    gracefully: news failure → pulse still goes out with the briefing;
    voice failure → text still delivers; total failure → a short
    fallback message, never silence.

    Returns {ok, text, audio_path, delivered_text, delivered_audio,
    stages} — stages names each completed step for observability.
    ``ok`` means the pipeline ran to completion (it never raises);
    whether anything reached the owner is in ``delivered_text`` /
    ``delivered_audio`` (and the ledger/bus event).
    """
    stages: list[str] = []
    started = time.monotonic()

    # ── 1. news radar ────────────────────────────────────────────────
    ok, news_pack, secs, att = _run_stage(
        "news", lambda: _fetch_news(context))
    news_items, news_pick = news_pack or ([], {
        "shown": [], "archivable": [], "held_rest": 0,
        "not_shown": 0, "line": ""})
    news_items = news_items or []
    _ledger(context, "stage",
            f"news radar: {'ok' if ok else 'FAILED'} "
            f"({len(news_items)} items, {news_pick['not_shown']} held "
            f"over, {att} attempt(s))",
            cost_seconds=secs, ok=ok,
            metadata={"stage": "news", "items": len(news_items),
                      "held_over": news_pick["not_shown"],
                      "attempts": att})
    if ok:
        stages.append("news")

    # ── 2. compose ───────────────────────────────────────────────────
    _composed: dict[str, Any] = {}

    def _compose() -> str:
        text, briefing = _compose_briefing_doc(context)
        _composed["briefing"] = briefing
        return text

    ok, briefing_text, secs, att = _run_stage("compose", _compose)
    briefing_text = briefing_text or "(briefing unavailable tonight)"
    _ledger(context, "stage",
            f"compose: {'ok' if ok else 'fallback'} ({att} attempt(s))",
            cost_seconds=secs, ok=True,  # fallback text still delivers
            metadata={"stage": "compose", "attempts": att,
                      "fallback": not ok})
    stages.append("compose")

    # ── 3. script (two-host conversational) ──────────────────────────
    script = _write_script(context, briefing_text, news_items)
    # Judge degraded NOW, against the briefing the script was
    # written from: the model-down note appended below mutates
    # briefing_text, so comparing at result time read False in
    # exactly the degraded case the flag exists to name.
    script_degraded = script == _script_template_body(briefing_text)
    stages.append("script")

    # ── 4. voice ─────────────────────────────────────────────────────
    ok, audio_path, secs, att = _run_stage(
        "voice", lambda: _synthesize(context, script))
    audio_path = audio_path or ""
    _ledger(context, "stage",
            f"voice: {'ok' if ok and audio_path else 'FAILED'} "
            f"({att} attempt(s))",
            cost_seconds=secs, ok=bool(audio_path),
            learned="" if audio_path else "TTS failed — text-only delivery",
            metadata={"stage": "voice", "attempts": att})
    if audio_path:
        stages.append("voice")

    # Model-down honesty (root-cause fix is the note + the path to
    # bring a model up, never silence): the solid briefing still
    # delivers; what's missing is named in the delivered text.
    model_note = _model_down_note(context, "morning")
    if model_note:
        briefing_text = briefing_text.rstrip() + "\n\n" + model_note

    # ── 5. deliver ───────────────────────────────────────────────────
    text_ok = _deliver_text(context, briefing_text)
    audio_ok = _deliver_audio(context, audio_path) if audio_path else False
    stages.append("deliver")
    if text_ok and _composed.get("briefing") is not None:
        # The composed briefing reached the owner: fold its alert
        # digest (F7 — each digest item surfaces in exactly one
        # briefing).  Text delivery is the confirmation; the voice
        # script is derived prose, so an audio-only delivery does
        # not consume the digest.
        try:
            from .morning_briefing import mark_briefing_digest_folded

            mark_briefing_digest_folded(context, _composed["briefing"])
        except Exception:  # noqa: BLE001 — bookkeeping never blocks
            _log.debug("morning-pulse: digest fold marking failed",
                       exc_info=True)

    # ── 6. the catch-up ──────────────────────────────────────────────
    # The held stories, as their own delivery, in confirmed segments
    # (F6): a story is marked delivered in the news ledger only when
    # its segment actually reached the owner, so a failed segment's
    # stories stay undelivered and resume next pulse — nothing is
    # silently dropped and nothing repeats.  Once the catch-up
    # confirms, the scored stories that missed the cut archive — the
    # held pile drains this slot instead of rolling forward.
    story_keys = _deliver_stories(context, "morning", news_items,
                                  news_pick["line"])
    archived = 0
    if story_keys and news_pick["archivable"]:
        archived = _archive_stories(
            context, news_pick["archivable"], channel="pulse-catchup")
    if news_items:
        stages.append("stories")
        _ledger(context, "stage",
                f"news stories: {len(story_keys)}/{len(news_items)} "
                f"delivered, {archived} archived, "
                f"{news_pick['not_shown']} held over",
                ok=bool(story_keys),
                metadata={"stage": "stories",
                          "delivered": len(story_keys),
                          "pending": len(news_items) - len(story_keys),
                          "archived": archived,
                          "held_over": news_pick["not_shown"]})

    elapsed = round(time.monotonic() - started, 1)
    delivered = text_ok or audio_ok or bool(story_keys)
    _log.info("morning-pulse done in %ss: stages=%s text=%s audio=%s",
              elapsed, stages, text_ok, audio_ok)
    _ledger(context, "run",
            f"morning pulse: stages={','.join(stages)} "
            f"text={'delivered' if text_ok else 'FAILED'} "
            f"audio={'delivered' if audio_ok else 'n/a' if not audio_path else 'FAILED'}",
            cost_seconds=elapsed, ok=delivered,
            learned="" if delivered else "nothing delivered — check gateway",
            metadata={"stages": stages, "delivered_text": text_ok,
                      "delivered_audio": audio_ok})
    _emit_bus({
        "stages": stages,
        "delivered_text": text_ok,
        "delivered_audio": audio_ok,
        "elapsed_s": elapsed,
        "ok": delivered,
    })
    result = {"ok": True, "stages": stages, "text": briefing_text,
                "audio_path": audio_path, "delivered_text": text_ok,
                "delivered_audio": audio_ok, "elapsed_s": elapsed,
                # The script the brain didn't write is the template,
                # byte for byte — the flag names that, it never gates.
                "script_degraded": script_degraded,
                "stories_delivered": len(story_keys),
                "stories_pending": len(news_items) - len(story_keys),
                "stories_left_out": news_pick["not_shown"],
                "stories_archived": archived}
    _write_marker(context, result)
    return result


def model_state(context: Any) -> str:
    """One-line model health for pulse status — probed, not guessed."""
    try:
        from .partner.brain_dispatch import brain_available

        if brain_available(context):
            return "up — a real model is answering"
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse.model_state", exc)
    return ("DOWN — no model is up (mock/no provider); briefings "
            "still deliver from the solid parts, the conversational "
            "script/summaries are what's missing. Bring one up: "
            "/models status · /model <provider>, then /pulse run")


def _model_down_note(context: Any, slot: str) -> str:
    """The delivered-text note when no model is up ("" when up)."""
    try:
        from .partner.brain_dispatch import brain_available

        if brain_available(context):
            return ""
    except Exception:  # noqa: BLE001 — unknown reads as down, labelled
        pass
    return ("⚠ No model is up right now, so the brain's part is "
            "missing: this briefing is the solid part (news + "
            "composed sections) without the conversational script/"
            "model summaries. Nothing is blocked — bring a model up "
            "with /models status or /model <provider>, then "
            f"/pulse run {slot} retries the full briefing.")


def _script_template_body(briefing_text: str) -> str:
    """The template's text, pure — so the caller can tell a
    brain-written script from the fallback by exact equality."""
    body = " ".join(briefing_text.split())[:800]
    return f"{HOST_1_NAME}: Good evening. Here's your pulse. {body}"


def _script_template(briefing_text: str) -> str:
    """The single-host template: the script when no brain wrote one."""
    _log.info("morning-pulse: using fallback single-host script")
    return _script_template_body(briefing_text)


def _write_script(context: Any, briefing_text: str,
                  news_items: list[dict[str, Any]]) -> str:
    """Write the two-host conversational script via the brain.

    The digest pass (braindispatch F4): when the runtime is bound
    and a real model is up, the script is written through the
    brain's tool loop (``generate_with_tools``) — mock never
    satisfies the consult, so mock text never becomes the script.
    The direct ``brain.chat`` call below is the fallback for
    contexts with no runtime bound (bare registries, tests that
    stub ``brain_for``); in production the runtime is always
    bound, so the fallback never serves mock text there. No brain
    at all means the single-host template — a script the brain
    didn't write is never dressed up as one.
    Returns "Host: line" format, one turn per line.
    """
    headlines = "\n".join(
        f"- {n.get('title', '')}" for n in news_items[:5])
    prompt = (
        f"You are writing a 90-second morning news pulse for a "
        f"personal AI's daily briefing. Two hosts: {HOST_1_NAME} "
        f"(warm, direct) and {HOST_2_NAME} (sharp, playful). "
        f"Write ONLY dialogue lines, one per line, in this exact "
        f"format:\n{HOST_1_NAME}: <line>\n{HOST_2_NAME}: <line>\n\n"
        f"Cover these in conversational order — no bullet lists, "
        f"no headlines read verbatim, talk like humans:\n"
        f"{briefing_text[:1500]}\n\n"
        f"Top stories:\n{headlines}\n\n"
        f"Rules: every line a complete spoken sentence. "
        f"Numbers written out (twenty-three, not 23). "
        f"No URLs, no markup, no stage directions. "
        f"Keep it under 200 words total."
    )
    extras = getattr(context, "extras", None)
    runtime = extras.get("partner_runtime") \
        if isinstance(extras, dict) else None
    brain = getattr(runtime, "brain", None) if runtime is not None else None
    if brain is not None and hasattr(brain, "generate_with_tools"):
        from .partner.brain_dispatch import brain_available

        if not brain_available(context):
            return _script_template(briefing_text)
        try:
            from ..social.chat.base import (
                ChatKind,
                ChatMessage,
                ChatRef,
            )

            message = ChatMessage(
                chat=ChatRef(platform="local", chat_id="pulse",
                             kind=ChatKind.DM),
                incoming=True, text=prompt, sender_id="owner",
                message_id="", meta={"via": "pulse"})
            result = brain.generate_with_tools(
                message,
                context_lines=[f"Top stories:\n{headlines}"],
                is_owner=True)
            text = (getattr(result, "answer", "") or "").strip()
            # accept the brain's script when it actually looks like
            # dialogue (Speaker: line turns) — a missing host name
            # alone shouldn't discard a good script.
            dialogue_lines = [ln for ln in text.splitlines()
                              if ":" in ln and ln.partition(":")[2].strip()]
            if len(dialogue_lines) >= 2 or HOST_1_NAME in text:
                _log.info("morning-pulse: brain wrote %d-char script",
                          len(text))
                return text
            _log.info("morning-pulse: brain reply wasn't dialogue-shaped; "
                      "using template fallback")
        except Exception as exc:  # noqa: BLE001
            _log.warning("morning-pulse: loop script failed: %s", exc)
        return _script_template(briefing_text)

    # Direct path (no runtime bound): the old brain_for.chat call,
    # gated on a real model being up — a mock router never
    # satisfies it, so mock text never becomes the script.
    try:
        router = getattr(context, "router", None)
        if router is not None:
            from .partner.brain_dispatch import brain_available

            if not brain_available(context):
                return _script_template(briefing_text)
            from ..llm.base import Message

            response = brain_for(context).chat(
                [Message(role="user", content=prompt)],
                task_kind="creative")
            text = (getattr(response, "text", "") or "").strip()
            # accept the LLM script when it actually looks like dialogue
            # (Speaker: line turns) — a missing host name alone shouldn't
            # discard a good script.
            dialogue_lines = [ln for ln in text.splitlines()
                              if ":" in ln and ln.partition(":")[2].strip()]
            if len(dialogue_lines) >= 2 or HOST_1_NAME in text:
                _log.info("morning-pulse: LLM wrote %d-char script",
                          len(text))
                return text
            _log.info("morning-pulse: LLM reply wasn't dialogue-shaped; "
                      "using template fallback")
    except Exception as exc:  # noqa: BLE001
        _log.warning("morning-pulse: LLM script failed: %s", exc)

    # Fallback: single-host template from the briefing.
    return _script_template(briefing_text)


def _synthesize(context: Any, script: str) -> str:
    """Synthesize the script to a WAV file.  Returns path or ''.

    Two-host format: each "Host: line" turn is synthesized with that
    host's voice, then concatenated.  Single voice when only one host
    appears.
    """
    from ..voice.tts import UniversalTTS

    turns: list[tuple[str, str]] = []
    for line in script.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        speaker, _, text = line.partition(":")
        speaker, text = speaker.strip(), text.strip()
        if text:
            turns.append((speaker, text))
    if not turns:
        return ""

    # tempfile.gettempdir() honours TMPDIR/TEMP/TMP on every OS. The old
    # os.environ.get("TMPDIR", "/tmp") ignored Windows' TEMP/TMP and fell
    # back to "/tmp" (C:\\tmp — often unwritable) when TMPDIR is unset.
    workdir = Path(tempfile.gettempdir()) / "morning-pulse"
    workdir.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time())
    parts: list[str] = []

    for i, (speaker, text) in enumerate(turns):
        # Host 2 gets the alternate voice; everyone else the default.
        voice_lang = (HOST_2_VOICE if speaker == HOST_2_NAME
                      else HOST_1_VOICE)
        out = str(workdir / f"turn-{stamp}-{i}.wav")
        try:
            # SystemTTSBackend honors SYSTEM_TTS_LANG for espeak -v.
            if voice_lang:
                os.environ["SYSTEM_TTS_LANG"] = voice_lang
            elif "SYSTEM_TTS_LANG" in os.environ:
                del os.environ["SYSTEM_TTS_LANG"]
            engine = UniversalTTS(backend="system", audience="private")
            res = engine.speak(text, out_path=out)
            path = str(res.get("path", "") or "")
            if path and os.path.isfile(path):
                parts.append(path)
        except Exception as exc:  # noqa: BLE001 — one bad turn skips
            _log.warning("morning-pulse: turn %d TTS failed: %s", i, exc)
    # restore env
    if "SYSTEM_TTS_LANG" in os.environ:
        del os.environ["SYSTEM_TTS_LANG"]

    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    # Concatenate WAVs.
    import wave
    out_path = str(workdir / f"pulse-{stamp}.wav")
    try:
        with wave.open(parts[0], "rb") as w0:
            params = w0.getparams()
        with wave.open(out_path, "wb") as out:
            out.setparams(params)
            for p in parts:
                with wave.open(p, "rb") as w:
                    out.writeframes(w.readframes(w.getnframes()))
    except Exception as exc:  # noqa: BLE001
        _log.warning("morning-pulse: WAV concat failed: %s", exc)
        return parts[0]
    _log.info("morning-pulse: synthesized %d turns → %s",
              len(parts), out_path)
    return out_path


def _deliver_text(context: Any, text: str) -> bool:
    """Deliver the text pulse via Notifier.  Never raises.

    No length cut: the gateway chunks long messages losslessly, so the
    full briefing text goes out (paginated), never sliced mid-sentence.
    """
    from .notifier import Notifier
    title = "🌅 Morning pulse"
    try:
        notifier = Notifier(context)
        res = notifier.publish("pulse", title, text, force=True)
        delivered = bool(res.get("delivered"))
        if not delivered:
            _log.warning(
                "morning-pulse: text not delivered — gateway=%s",
                _delivery_diagnosis(context))
        return delivered
    except Exception as exc:  # noqa: BLE001
        _log.warning("morning-pulse: text delivery failed: %s", exc)
        return False


def _deliver_audio(context: Any, audio_path: str) -> bool:
    """Deliver the voice note via the live gateway.  Never raises.

    Target resolution and the proactive gate are the SAME machinery the
    text path (Notifier) uses: ``resolve_owner_targets`` (bare numeric
    owner-chat IDs resolve by id-shape — the old naive ``platform:id``
    split silently skipped them, so the voice note never delivered while
    the text did) and ``proactive_allowed`` per chat (a chat in quiet
    mode / with proactive off holds the text briefing — the voice note
    must not bypass that gate).

    The send itself goes through the shared voice transport
    (``social.chat.voice_transport``), like every other surface: it
    converts to OGG/Opus, sends with the surface's native voice type,
    and claims a voice note only when a real bubble landed. When the
    transport can deliver nothing (no conversion possible, or the
    surface rejected its sends), the pulse makes ONE labelled file
    attempt per target — the audio still reaches the owner, reported
    as a file, never as a voice note.
    """
    if not audio_path or not os.path.isfile(audio_path):
        return False
    try:
        from ..partner.chat_modes import proactive_allowed
        from ..social.chat.base import ChatRef, MediaRef
        from ..social.chat.gateway import resolve_owner_targets
        from ..social.chat.voice_transport import send_voice_note
        from .notifier import resolve_gateway
        gateway = resolve_gateway(context)
        if gateway is None:
            _log.warning("morning-pulse: audio not delivered — %s",
                         _delivery_diagnosis(context))
            return False
        settings = getattr(context, "settings", None)
        partner = getattr(settings, "partner", None)
        raw = getattr(partner, "owner_chats", "") or ""
        try:
            status = gateway.status() or {}
        except Exception as exc:  # noqa: BLE001 - a broken status() must not kill delivery
            record_failure("morning_pulse._deliver_audio.status", exc)
            status = {}
        registry_lookup = getattr(gateway, "platforms_for_chat_id", None)
        try:
            targets = resolve_owner_targets(
                raw, status=status, registry_lookup=registry_lookup)
        except Exception:  # noqa: BLE001 - resolution must never break delivery
            _log.warning("morning-pulse: owner target resolution failed",
                         exc_info=True)
            targets = []
        reached = 0
        for target in targets:
            plat, cid = target.platform, target.chat_id
            if not (plat and cid):
                continue
            # Per-chat proactive toggle / quiet mode: the text path holds
            # these sends — the voice note obeys the same gate.
            if not proactive_allowed(f"{plat}:{cid}"):
                _log.info("morning-pulse: voice note skipped for %s:%s — "
                          "proactive messages are off for this chat "
                          "(quiet mode / /chatmode feature proactive off)",
                          plat, cid)
                continue
            try:
                if not status.get(plat, {}).get("running_in_session"):
                    continue
                adapter = gateway._adapter_for(plat)
                if adapter is None or getattr(gateway, "dry_run", False):
                    continue
                ref = ChatRef(platform=plat, chat_id=cid)
                delivery = send_voice_note(adapter, ref, audio_path)
                if delivery.ok:
                    reached += 1
                    if not delivery.voice_note:
                        _log.info(
                            "morning-pulse: audio reached %s:%s as a "
                            "file, not a voice note — %s",
                            plat, cid, delivery.reason)
                    continue
                # The transport sent nothing: one labelled file
                # attempt — honest name, honest mime, no voice flag.
                media = MediaRef(
                    path=audio_path, kind="audio",
                    name=os.path.basename(audio_path),
                    mime=_audio_mime(audio_path))
                result = adapter.send_media(ref, media)
                if getattr(result, "ok", False):
                    reached += 1
                    _log.info(
                        "morning-pulse: audio reached %s:%s as a "
                        "file, not a voice note — voice transport: %s",
                        plat, cid, delivery.reason)
            except Exception as exc:  # noqa: BLE001 — one dead channel skips
                record_failure("morning_pulse._deliver_audio.channel", exc)
                continue
        _log.info("morning-pulse: audio reached %d channel(s)", reached)
        return reached > 0
    except Exception as exc:  # noqa: BLE001
        _log.warning("morning-pulse: audio delivery failed: %s", exc)
        return False


def _audio_mime(path: str) -> str:
    """Honest MIME for a labelled file send, from the file's suffix."""
    return {".wav": "audio/wav", ".mp3": "audio/mpeg",
            ".ogg": "audio/ogg", ".opus": "audio/ogg",
            ".m4a": "audio/mp4"}.get(
                os.path.splitext(path)[1].lower(), "application/octet-stream")


def _to_voice_ogg(wav_path: str) -> tuple[str, str]:
    """Legacy alias for the canonical WAV → OGG/Opus converter.

    The conversion lives in exactly one place —
    :func:`nomorals.tools.audio.wav_to_voice_ogg` (the voice transport
    uses it for every surface). Kept under its old name for importers;
    returns (path, mime), falling back to the original file + its
    honest mime when conversion is impossible.
    """
    from ..tools.audio import wav_to_voice_ogg
    return wav_to_voice_ogg(wav_path)


def _delivery_diagnosis(context: Any) -> str:
    """One-line diagnosis of WHY delivery can't reach the owner.

    The /notify audit found silent 0-deliveries; this makes the cause
    visible in logs instead of a bare False.
    """
    from .notifier import resolve_gateway
    if resolve_gateway(context) is None:
        return "no live gateway in context (scheduler context?)"
    settings = getattr(context, "settings", None)
    partner = getattr(settings, "partner", None)
    raw = (getattr(partner, "owner_chats", "") or "").strip()
    if not raw:
        return "owner_chats is empty — no destination configured"
    return (f"owner_chats={raw[:60]!r} but no platform reports "
            "running_in_session")


# ── tool registration ──────────────────────────────────────────────────

def register(registry: Any) -> None:
    """Register the ``pulse`` tool (owner-editable briefing slots)."""
    from ..core.policy import Capability

    context = registry.context

    @registry.register(
        "pulse",
        description=(
            "Daily briefings, owner-editable slots (morning/afternoon/"
            "evening/midnight + any the owner adds). "
            "action=run (deliver now) | status (HEALTH: last/next runs, "
            "stale flags, job + model state) | config (EDITABLE "
            "settings: time/timezone/voice/on-off/policy per slot) | "
            "set/add/remove/rename/voice/on/off/policy (edit slots; "
            "args carries the rest, e.g. args='morning time 07:00 "
            "Africa/Lagos') | catchup (run undelivered slots) | "
            "ensure (re-register scheduler jobs). "
            "slot=<slot id>|all (default morning). "
            "scope=owner (default) | group:<chat key> — a group's "
            "own slots, fully isolated from the owner's."
        ),
        capability=Capability.DB_READ,
        parameters={
            "action": "str — run|status|config|set|add|remove|rename|"
                      "voice|on|off|policy|catchup|ensure",
            "slot": "str — slot id or all (default morning)",
            "args": "str — edit arguments for set/add/remove/rename/"
                    "voice/policy",
            "scope": "str — owner | group:<chat key>",
        },
    )
    def pulse(*, action: str = "", slot: str = "morning",
              args: str = "", scope: str = "owner",
              ) -> dict[str, Any]:
        slot = (slot or "morning").strip().lower()
        act = (action or "").strip().lower()
        if act in ("set", "add", "remove", "rename", "voice", "on",
                   "off", "policy"):
            edit_args = args.split() if args else (
                [slot] if slot not in ("morning", "all") else [])
            return edit_pulse(context, act, edit_args, scope=scope)
        if slot not in all_slots(context, scope=scope) \
                and slot != "all":
            return {"error": f"unknown slot {slot!r} — slots: "
                             f"{', '.join(all_slots(context, scope=scope))}"}
        if act == "run":
            if slot == "all":
                return {s: run_slot(context, s, scope=scope)
                        for s in all_slots(context, scope=scope)}
            return run_slot(context, slot, scope=scope)
        if act == "status":
            rows = slot_rows(context, scope=scope)
            # job rides along (None when the scheduler list failed
            # or no job is registered): status is the health view,
            # and "job": None is the honest missing-job signal.
            out = {r["id"]: dict(r) for r in rows}
            return {"health": out, "model": model_state(context),
                    "owner_timezone": owner_timezone(context),
                    "text": pulse_status_text(context, slot,
                                              scope=scope)} \
                if slot == "all" else {
                    **out.get(slot, {}), "model": model_state(context),
                    "text": pulse_status_text(context, slot,
                                              scope=scope)}
        if act == "catchup":
            if slot == "all":
                return check_all_catchup(context, explicit=True,
                                         scope=scope)
            return check_slot_catchup(context, slot, explicit=True,
                                      scope=scope)
        if act == "ensure":
            return ensure_pulse_jobs(context, scope=scope)
        if act == "config":
            rows = slot_rows(context, with_jobs=False, scope=scope)
            settings = {r["id"]: {
                "time": r["time"], "timezone": r["timezone"],
                "enabled": r["enabled"], "voice": r["voice"],
                "title": r["title"], "catchup": r["catchup"],
            } for r in rows}
            if slot == "all":
                return {"settings": settings,
                        "owner_timezone": owner_timezone(context),
                        "catchup_policy": str(
                            _scoped(context, scope).get(
                                "catchup_policy") or "skip"),
                        "hosts": [HOST_1_NAME, HOST_2_NAME],
                        "scope": _scope(scope),
                        "text": pulse_config_text(context, slot,
                                                  scope=scope)}
            # flat single-slot format (backward compat + settings)
            one = settings.get(slot, {})
            return {**one, "hosts": [HOST_1_NAME, HOST_2_NAME],
                    "text": pulse_config_text(context, slot,
                                              scope=scope)}
        return {"error": f"unsupported pulse action {act!r}"}


# ═══════════════════════════════════════════════════════════════════════
# Multi-slot briefings: morning / afternoon / evening
# Extends the morning pulse with two shorter briefings.  Each slot has
# its own schedule, enable switch, last-run marker, and content builder.
# The news delivery ledger (delivery_state) keeps slots from repeating
# each other's stories — one newness truth for every slot (F6).
# ═══════════════════════════════════════════════════════════════════════

#: Slot definitions.  ``voice`` controls whether the slot synthesizes
#: audio (morning does; afternoon/evening/midnight are text-first).
BRIEFING_SLOTS: dict[str, dict[str, Any]] = {
    "morning": {
        "job_name": PULSE_JOB_NAME,          # "morning-pulse" (existing)
        "default_time": DEFAULT_PULSE_TIME,  # "06:00" owner-local
        "title": "🌅 Morning pulse",
        "voice": True,
        "marker": "pulse_last_run.json",     # existing marker
    },
    "afternoon": {
        "job_name": "afternoon-pulse",
        "default_time": "13:00",
        "title": "☀️ Afternoon briefing",
        "voice": False,
        "marker": "pulse_last_run_afternoon.json",
    },
    "evening": {
        "job_name": "evening-pulse",
        "default_time": "19:00",
        "title": "🌆 Evening wrap",
        "voice": False,
        "marker": "pulse_last_run_evening.json",
    },
    "midnight": {
        "job_name": "midnight-pulse",
        "default_time": "00:00",
        "title": "🌃 Midnight briefing",
        "voice": False,
        "marker": "pulse_last_run_midnight.json",
    },
}

#: Market symbols for the afternoon snapshot (best-effort each).
AFTERNOON_SYMBOLS = ["XAUUSD", "BTC", "ETH", "EURUSD"]


def all_slots(context: Any, scope: str | None = "owner",
              ) -> dict[str, dict[str, Any]]:
    """Effective slot registry for ONE scope: builtins + added − removed.

    Each spec carries job_name/title/voice/marker/default_time.
    Custom slots get a generic briefing (fresh headlines + still
    open) — adding a slot is a real schedule, not a label.  Group
    scope (wave-17) reads only the group's subtree: its job names
    and markers are digest-namespaced per group, so two groups'
    "morning" slots — and the owner's — can never collide or leak
    into each other.
    """
    canonical = _scope(scope)
    store = _scoped(context, canonical)
    removed = {str(x) for x in (store.get("removed_slots") or [])}
    out: dict[str, dict[str, Any]] = {}
    digest = _scope_digest(canonical) \
        if canonical.startswith("group:") else ""
    for slot_id, spec in BRIEFING_SLOTS.items():
        if slot_id not in removed:
            entry_spec = dict(spec)
            if digest:
                entry_spec["job_name"] = \
                    f"pulse-g{digest}-{slot_id}"
                entry_spec["marker"] = \
                    f"pulse_last_run_g{digest}_{slot_id}.json"
            out[slot_id] = entry_spec
    for slot_id, entry in (store.get("slots") or {}).items():
        if slot_id in out or slot_id in removed:
            continue
        if not isinstance(entry, dict) or not entry.get("custom"):
            continue
        out[str(slot_id)] = {
            "job_name": (f"pulse-g{digest}-{slot_id}" if digest
                         else f"pulse-{slot_id}"),
            "default_time": str(entry.get("time") or "07:00"),
            "title": str(entry.get("title")
                         or str(slot_id).replace("-", " ").title()),
            "voice": bool(entry.get("voice", False)),
            "marker": (f"pulse_last_run_g{digest}_{slot_id}.json"
                       if digest
                       else f"pulse_last_run_{slot_id}.json"),
            "custom": True,
        }
    return out


def _slot_prefs(context: Any, slot: str,
                scope: str | None = "owner") -> dict[str, Any]:
    """Per-slot prefs.  Precedence (highest first):

    1. owner command/button edits (``pulse_prefs.json`` ``slots``) —
       what the owner last set is the truth, never shadowed;
    2. settings namespace seed (``settings.pulse.<slot>_time``…);
    3. legacy flat sidecar keys (``time``/``<slot>_time``…);
    4. owner-anchored defaults (slot default time, owner timezone).

    The old reader returned early on a settings namespace, so
    sidecar edits were silently invisible — one root cause of
    "can't tune time/timezones".
    """
    slot = (slot or "morning").strip().lower()
    canonical = _scope(scope)
    spec = all_slots(context, scope=canonical).get(slot) \
        or BRIEFING_SLOTS.get(slot, BRIEFING_SLOTS["morning"])
    if canonical.startswith("group:"):
        # Group prefs: builtin defaults + the group's own edits.
        # Owner settings seeds, legacy flat keys and owner slot
        # edits are unreachable here — that is the isolation.
        out_g: dict[str, Any] = {
            "time": spec["default_time"],
            "timezone": scope_timezone(context, canonical),
            "enabled": True, "voice": spec["voice"],
            "title": spec.get("title", slot), "catchup": "",
        }
        entry_g = (_scoped(context, canonical).get("slots")
                   or {}).get(slot)
        if isinstance(entry_g, dict):
            for key in ("time", "timezone", "title", "catchup"):
                if entry_g.get(key):
                    out_g[key] = str(entry_g[key])
            for key in ("enabled", "voice"):
                if entry_g.get(key) is not None:
                    out_g[key] = bool(entry_g[key])
        return out_g
    store = _store(context)
    out: dict[str, Any] = {
        "time": spec["default_time"],
        "timezone": owner_timezone(context),
        "enabled": True, "voice": spec["voice"],
        "title": spec.get("title", slot), "catchup": "",
    }
    # 3. legacy flat sidecar keys
    t = store.get(f"{slot}_time") or (
        store.get("time") if slot == "morning" else None)
    if t:
        out["time"] = str(t)
    e = store.get(f"{slot}_enabled")
    if e is None and slot == "morning":
        e = store.get("enabled")
    if e is not None:
        out["enabled"] = bool(e)
    if store.get("timezone"):
        out["timezone"] = str(store["timezone"])
    v = store.get(f"{slot}_voice")
    if v is not None:
        out["voice"] = bool(v)
    # 2. settings namespace seed
    bs = getattr(getattr(context, "settings", None), "pulse", None)
    if bs is not None and hasattr(bs, "__dict__"):
        d = bs.__dict__
        t = d.get(f"{slot}_time") or (
            d.get("time") if slot == "morning" else None)
        if t:
            out["time"] = str(t)
        e = d.get(f"{slot}_enabled")
        if e is None and slot == "morning":
            e = d.get("enabled")
        if e is not None:
            out["enabled"] = bool(e)
        if d.get("timezone"):
            out["timezone"] = str(d["timezone"])
        if d.get(f"{slot}_timezone"):
            out["timezone"] = str(d[f"{slot}_timezone"])
        v = d.get(f"{slot}_voice")
        if v is not None:
            out["voice"] = bool(v)
    # 1. owner edits win
    entry = (store.get("slots") or {}).get(slot)
    if isinstance(entry, dict):
        for key in ("time", "timezone", "title", "catchup"):
            if entry.get(key):
                out[key] = str(entry[key])
        for key in ("enabled", "voice"):
            if entry.get(key) is not None:
                out[key] = bool(entry[key])
    return out


def slot_time(context: Any, slot: str = "morning",
              scope: str | None = "owner") -> str:
    return str(_slot_prefs(context, slot, scope=scope).get("time")
               or DEFAULT_PULSE_TIME)


def slot_enabled(context: Any, slot: str = "morning",
                 scope: str | None = "owner") -> bool:
    return bool(_slot_prefs(context, slot, scope=scope).get(
        "enabled", True))


def slot_voice(context: Any, slot: str = "morning",
               scope: str | None = "owner") -> bool:
    return bool(_slot_prefs(context, slot, scope=scope).get(
        "voice", False))


def slot_rows(context: Any, *, with_jobs: bool = True,
              scope: str | None = "owner") -> list[dict[str, Any]]:
    """One row per effective slot: prefs + last run + job + health."""
    from ..pulses.slots import staleness

    jobs: dict[str, Any] = {}
    if with_jobs:
        try:
            from .scheduler import Scheduler

            jobs = {str(j.get("name")): j
                    for j in Scheduler(context).list_jobs()}
        except Exception as exc:  # noqa: BLE001 — status never crashes
            record_failure("morning_pulse.slot_rows.jobs", exc)
    rows: list[dict[str, Any]] = []
    for slot_id, spec in all_slots(context, scope=scope).items():
        prefs = _slot_prefs(context, slot_id, scope=scope)
        marker = (last_pulse_run(context)
                  if slot_id == "morning"
                  and not _is_group_scope(scope)
                  else _read_slot_marker(context, slot_id,
                                         scope=scope))
        job = jobs.get(spec["job_name"])
        if not with_jobs:
            job_state = ""
        elif job is None:
            job_state = ("MISSING — no scheduler job (pulse ensure "
                         "re-registers it)")
        elif not job.get("enabled", True):
            job_state = "registered but disabled in scheduler"
        else:
            job_state = f"registered, next {job.get('next_run_iso') or '—'}"
        health = staleness(
            hhmm=str(prefs["time"]), tz_name=str(prefs["timezone"]),
            enabled=bool(prefs["enabled"]),
            last_ts=float(marker.get("ts") or 0),
            last_delivered=bool(marker.get("delivered_text")
                                or marker.get("delivered_audio")))
        rows.append({
            "id": slot_id, "title": prefs.get("title") or spec["title"],
            "time": prefs["time"], "timezone": prefs["timezone"],
            "enabled": bool(prefs["enabled"]),
            "voice": bool(prefs["voice"]),
            "catchup": prefs.get("catchup") or "",
            # The full last-run marker rides the row: status is
            # the health view, and stages/elapsed/delivered_*
            # are the evidence — flattening to last_ts alone
            # dropped the very facts status exists to show.
            "last_run": dict(marker),
            "last_ts": float(marker.get("ts") or 0),
            "last_delivered": bool(marker.get("delivered_text")
                                   or marker.get("delivered_audio")),
            "job_state": job_state, "job": job,
            "stale": health["stale"], "missed": health["missed"],
            "next_run_utc": health["next_run_utc"],
            "last_due_utc": health["last_due_utc"],
            "scope": _scope(scope),
        })
    return rows


def pulse_status_text(context: Any, slot: str = "all",
                      scope: str | None = "owner") -> str:
    """HEALTH render (status): last/next/stale/job/model. ≠ config."""
    from ..pulses.slots import render_status

    rows = slot_rows(context, scope=scope)
    if slot not in ("all", ""):
        rows = [r for r in rows if r["id"] == slot]
    return render_status(
        rows, owner_tz=scope_timezone(context, scope),
        model_state=model_state(context),
        scope_label=_group_key(scope) if _is_group_scope(scope)
        else "")


def pulse_config_text(context: Any, slot: str = "all",
                      scope: str | None = "owner") -> str:
    """CONFIG render: editable settings + how to change them. ≠ status."""
    from ..pulses.slots import render_config

    rows = slot_rows(context, with_jobs=False, scope=scope)
    if slot not in ("all", ""):
        rows = [r for r in rows if r["id"] == slot]
    group = _is_group_scope(scope)
    return render_config(
        rows, owner_tz=scope_timezone(context, scope),
        global_policy=str(_scoped(context, scope).get(
            "catchup_policy") or "skip"),
        scope_label=_group_key(scope) if group else "",
        command_prefix="/pulse group" if group else "/pulse")


def edit_pulse(context: Any, verb: str,
               args: list[str],
               scope: str | None = "owner") -> dict[str, Any]:
    """Apply one edit durably + re-register affected jobs.

    ``scope`` isolates the edit: a group-scope edit writes only
    that group's subtree and re-registers only its jobs; owner
    slots/timezone/policy are unreachable from it (wave-17).

    Returns {ok, message, changed}.  Validation errors come back as
    plain ``ok=False`` messages — never a traceback, never a
    half-applied edit.
    """
    from ..pulses.slots import (PulseConfigError, apply_scoped_edit,
                                save_store)

    ws = _workspace_dir(context)
    if not ws:
        return {"ok": False, "changed": [],
                "message": "no workspace dir on this context — "
                           "pulse settings have nowhere durable to "
                           "live; nothing was changed"}
    canonical = _scope(scope)
    store = _store(context)
    current = {slot_id: _slot_prefs(context, slot_id,
                                    scope=canonical)
               for slot_id in all_slots(context, scope=canonical)}
    try:
        message, changed = apply_scoped_edit(
            store, scope=canonical,
            builtin_ids=set(BRIEFING_SLOTS), current=current,
            verb=verb, args=args)
    except PulseConfigError as exc:
        try:
            from ..pulses.department import record_outcome

            record_outcome(f"edit:{verb}", False,
                           detail=str(exc)[:160], status="errored")
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "changed": [], "message": str(exc)}
    save_store(ws, store)
    # Re-register (or remove) the scheduler jobs so the edit is
    # live immediately — an edit that waits for a reboot is the
    # old bug wearing a new hat.
    notes: list[str] = []
    for slot_id in changed:
        try:
            if slot_id in all_slots(context, scope=canonical):
                ensure_slot_job(context, slot_id, scope=canonical)
            else:
                from .scheduler import Scheduler

                if canonical.startswith("group:"):
                    job_name = (f"pulse-g{_scope_digest(canonical)}"
                                f"-{slot_id}")
                else:
                    spec = BRIEFING_SLOTS.get(slot_id) or {
                        "job_name": f"pulse-{slot_id}"}
                    job_name = spec["job_name"]
                remove_job_by_name(Scheduler(context), job_name)
        except Exception as exc:  # noqa: BLE001 — edit saved; say so
            record_failure("morning_pulse.edit_pulse.ensure", exc)
            notes.append(f"(saved, but re-registering the {slot_id} "
                         f"job failed: {exc} — /pulse ensure retries)")
    if notes:
        message += " " + " ".join(notes)
    _ledger(context, "config", f"pulse edit {verb} {args}: {message}",
            ok=True, metadata={"verb": verb, "changed": changed,
                               "scope": canonical})
    try:
        from ..pulses.department import record_outcome

        record_outcome(f"edit:{verb}", True, detail=message[:160])
    except Exception:  # noqa: BLE001 — learning never breaks edits
        pass
    return {"ok": True, "changed": changed, "message": message,
            "scope": canonical}


# ── per-slot markers ─────────────────────────────────────────────────

def _slot_marker_path(context: Any, slot: str,
                      scope: str | None = "owner") -> Path | None:
    try:
        ws = getattr(getattr(context, "settings", None), "workspace_dir", "")
        if not ws:
            return None
        spec = (all_slots(context, scope=scope).get(slot)
                or BRIEFING_SLOTS.get(slot, BRIEFING_SLOTS["morning"]))
        return Path(ws) / spec["marker"]
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._slot_marker_path", exc)
        return None


def _read_slot_marker(context: Any, slot: str,
                      scope: str | None = "owner") -> dict[str, Any]:
    try:
        p = _slot_marker_path(context, slot, scope=scope)
        if p is not None and p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._read_slot_marker", exc)
        pass
    return {}


def _write_slot_marker(context: Any, slot: str,
                       result: dict[str, Any],
                       scope: str | None = "owner") -> None:
    try:
        p = _slot_marker_path(context, slot, scope=scope)
        if p is None:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "ts": time.time(),
            "slot": slot,
            "stages": result.get("stages", []),
            "delivered_text": bool(result.get("delivered_text")),
            "delivered_audio": bool(result.get("delivered_audio")),
            "elapsed_s": result.get("elapsed_s", 0),
        }), encoding="utf-8")
    except Exception:  # noqa: BLE001
        _log.debug("pulse: marker write failed for slot %s", slot,
                   exc_info=True)


# ── the delivery ledger is the one newness truth (F6) ──────────────
#
# Until F6 the pulses kept a parallel per-day seen-marker
# (``pulse_seen.json``) next to the news store's ``delivery_state``
# ledger, and the two drifted: a story could be "seen" to one and
# undelivered to the other.  The marker is retired — every slot now
# draws from ``NewsAgent.undelivered()`` and records delivery through
# ``NewsAgent.mark_delivered()``, so "delivered" has exactly one
# meaning across the pulses, the /news digest, and brief().

def _seen_path(context: Any) -> Path | None:
    """Where the RETIRED pulse seen-marker lived (migration input)."""
    try:
        ws = getattr(getattr(context, "settings", None), "workspace_dir", "")
        return Path(ws) / "pulse_seen.json" if ws else None
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._seen_path", exc)
        return None


def _migrate_seen_store(context: Any, agent: Any = None) -> int:
    """One-time cutover: fold the retired seen-marker into the ledger.

    Every key the marker recorded as delivered is marked delivered in
    the news store (URL/id keys directly; title keys — stories stored
    without a URL — matched by title and marked by id), so the first
    ledger-sourced pulse doesn't re-flood the owner with stories
    earlier slots already showed.  The marker file is then renamed
    aside (``.retired``) and never consulted again.  Idempotent and
    never raises; returns how many rows the migration marked.
    """
    try:
        p = _seen_path(context)
        if p is None:
            return 0
        if p.with_name(p.name + ".retired").is_file():
            return 0  # cutover already done — the marker stays retired
        if not p.is_file():
            return 0
        data = json.loads(p.read_text(encoding="utf-8"))
        keys: set[str] = set()
        if isinstance(data, dict):
            for day in data.values():
                if isinstance(day, dict):
                    keys.update(str(k) for k in day)
        marked = 0
        if keys:
            from .news import NewsAgent

            agent = agent or NewsAgent(context)
            marked += agent.mark_delivered(sorted(keys),
                                           channel="pulse-migration")
            by_title = [str(r.get("id")) for r in agent.undelivered()
                        if str(r.get("title", "")) in keys]
            if by_title:
                marked += agent.mark_delivered(
                    by_title, channel="pulse-migration")
        try:
            p.replace(p.with_name(p.name + ".retired"))
        except Exception:  # noqa: BLE001 - already migrated / read-only fs
            pass
        if marked:
            _log.info("pulse: seen-store cutover marked %d stor%s "
                      "delivered in the news ledger",
                      marked, "y" if marked == 1 else "ies")
        return marked
    except Exception:  # noqa: BLE001
        _log.debug("pulse: seen-store migration failed", exc_info=True)
        return 0


# ── the full story list: rendering + confirmed-segment delivery ────

#: Chars of story text per delivery segment.  Sized so banner + title
#: + the gateway's "(i/n)" label stay under the 4096-char Bot API cap:
#: one segment is ONE gateway chunk on Telegram, so the segment's
#: publish result is a truthful per-chunk delivery confirmation.
STORY_SEGMENT_CHARS = 2800

#: Segments delivered inline before the remainder overflows into ONE
#: large publish of everything left (the gateway chunks it, and past
#: ~10 chunks the bot adapter routes it to a single document — the
#: existing overflow route for extreme news days). Registered cap
#: (slice 27); 0 = never merge into an overflow segment.
STORY_MAX_INLINE_SEGMENTS = register_cap(
    "NM_AGENTS_MORNING_PULSE_STORY_MAX_INLINE_SEGMENTS",
    10,
    area="agents",
    what="most story segments delivered inline before the overflow merge (0 = unlimited)",
)

#: Title every story-list segment carries (the "(i/n)" continuation
#: label is appended per segment when there is more than one).
STORY_LIST_TITLE = "🗞 Catch-up — held stories"


def _story_key(item: dict[str, Any]) -> str:
    """The ledger key for a story row (mark_delivered matches URL/id)."""
    return str(item.get("url") or item.get("id") or "")


def _story_block(item: dict[str, Any]) -> str:
    """One story as the owner reads it: headline + publisher + link,
    with the summary in an expandable blockquote (tap-to-expand on
    Telegram; other transports render it as a plain quote)."""
    import html as _html

    from .news import _short_summary, publisher_of

    title = str(item.get("title", "")).strip() or "(untitled)"
    source = publisher_of(item)
    url = str(item.get("url", "") or "").strip()
    lines = [f"• **{title}**" + (f" — {source}" if source else "")]
    note = str(item.get("translation_note", "") or "").strip()
    if note:
        lines.append(f"  ⚠ {note}")
    original = str(item.get("title_original", "") or "").strip()
    if original and original != title:
        # the original headline, kept as a small secondary line when
        # the story was delivered translated (translation organ).
        lines.append(f"  ◦ original: {original}")
    if url:
        lines.append(url)
    summary = _short_summary(str(item.get("summary", "") or ""), 400)
    if summary:
        # producer-authored HTML passes the F1 converter verbatim, so
        # the summary content is escaped HERE — quote=False, because
        # Telegram's HTML parser does NOT decode &#x27; (owner
        # screenshot 2026-12-07); only <>& need escaping in content.
        lines.append(
            f"<blockquote expandable>"
            f"{_html.escape(summary, quote=False)}</blockquote>")
    return "\n".join(lines)


def _pack_story_segments(
        items: list[dict[str, Any]],
        budget: int = STORY_SEGMENT_CHARS,
        max_inline: int = STORY_MAX_INLINE_SEGMENTS,
) -> list[tuple[str, list[str]]]:
    """Group story blocks into publish-sized segments, in order.

    Returns ``[(text, keys)]`` — the keys are exactly the stories in
    that segment's text, so a confirmed segment marks exactly its own
    stories.  A single block larger than the budget still goes out
    (as its own segment) — packing never drops a story.  Past
    ``max_inline`` segments the remainder merges into one overflow
    segment (see STORY_MAX_INLINE_SEGMENTS).
    """
    segments: list[tuple[str, list[str]]] = []
    cur: list[str] = []
    cur_keys: list[str] = []
    cur_len = 0
    for it in items:
        block = _story_block(it)
        add = len(block) + (1 if cur else 0)
        if cur and cur_len + add > budget:
            segments.append(("\n".join(cur), cur_keys))
            cur, cur_keys, cur_len = [], [], 0
            add = len(block)
        cur.append(block)
        cur_keys.append(_story_key(it))
        cur_len += add
    if cur:
        segments.append(("\n".join(cur), cur_keys))
    if max_inline and len(segments) > max_inline:
        head = segments[:max_inline - 1]
        tail = segments[max_inline - 1:]
        head.append(("\n".join(t for t, _ in tail),
                     [k for _, ks in tail for k in ks]))
        segments = head
    return segments


def _mark_stories_delivered(context: Any, keys: list[str],
                            channel: str) -> None:
    """Record confirmed story deliveries in the news ledger."""
    if not keys:
        return
    try:
        from .news import NewsAgent

        NewsAgent(context).mark_delivered(keys, channel=channel)
    except Exception:  # noqa: BLE001
        _log.debug("pulse: ledger mark failed", exc_info=True)


def _archive_stories(context: Any, rows: list[dict[str, Any]],
                     channel: str) -> int:
    """Archive the catch-up's scored leftovers (the drain door).

    Mirrors :func:`_mark_stories_delivered`: a fresh agent over the
    same context, so the call works from any slot.  Never raises —
    a failed archive leaves the rows held for the next slot.
    """
    if not rows:
        return 0
    try:
        from .news import NewsAgent

        return NewsAgent(context).archive_rows(rows, channel=channel)
    except Exception:  # noqa: BLE001
        _log.debug("pulse: catch-up archive failed", exc_info=True)
        return 0


#: How long a delivered story list stays pageable (the pager stash
#: in the KV store).  A week covers a missed weekend; the list is a
#: reading surface, not an archive — the news ledger keeps the truth.
STORY_PAGES_TTL_S = 7 * 24 * 3600


def _story_pages_kv(context: Any) -> Any:
    """The KV namespace holding delivered story-list pages."""
    from ..storage.kv import KVStore

    return KVStore(context.db).namespaced("pulse_stories")


def _story_page_footer(page: int, total: int) -> str:
    """The pager's own chrome line — the position lives HERE, in the
    live message, never as an (i/n) label on a split dump."""
    return f"— page {page} of {total} —"


def story_page_render(context: Any, batch: str, page: int,
                      ) -> dict[str, Any] | None:
    """Render one page of a delivered story list, with its pager
    buttons — the render the ``/pulse stories`` control verb (and
    its button taps) serve.  ``batch`` is the id _deliver_stories
    minted, or "latest".  Returns None when the batch is unknown
    (expired stash, mistyped id) — the caller answers honestly."""
    try:
        kv = _story_pages_kv(context)
        if (batch or "").strip().lower() in ("", "latest"):
            batch = str(kv.get("latest", "") or "")
        stash = kv.get(batch, None) if batch else None
    except Exception as exc:  # noqa: BLE001 - a broken stash reads empty
        record_failure("morning_pulse.story_page_render", exc)
        return None
    if not isinstance(stash, dict) or not stash.get("pages"):
        return None
    pages = stash["pages"]
    total = len(pages)
    page = min(max(1, int(page or 1)), total)
    text = str(pages[page - 1].get("text") or "")
    if total > 1:
        text += f"\n\n{_story_page_footer(page, total)}"
    buttons: list = []
    nav: list = []
    if page > 1:
        nav.append(("◀ Prev", f"pulse stories {batch} {page - 1}"))
    if page < total:
        nav.append(("Next ▶", f"pulse stories {batch} {page + 1}"))
    if nav:
        buttons.append(nav)
    return {"text": text, "buttons": buttons, "page": page,
            "pages": total, "batch": batch,
            "slot": str(stash.get("slot") or "")}


def _deliver_stories(context: Any, slot: str,
                     items: list[dict[str, Any]],
                     left_out_line: str = "") -> list[str]:
    """Deliver the catch-up list as ONE paged message; mark on
    confirmed delivery.

    The paging-law shape (2026-11-07) over the F6 contract (a story
    is marked only when its delivery confirms; nothing is ever
    repeated): the packed segments become the PAGES of one live
    message.  Page 1 is the publish; the remaining pages are stashed
    (KV, a week) and served by :func:`story_page_render` through the
    pager's Next/Prev buttons (``pulse stories <batch> <n>``) — no
    (i/n)-labelled segment dump ever goes out.  When the publish
    confirms, the whole list has been delivered — presented in full
    via the pager, nothing held back — so every story marks.  When
    it does not confirm, nothing marks and the whole list resumes
    next pulse, in order.  A one-page list publishes exactly as it
    always did (no stash, no buttons).  ``left_out_line`` — the
    catch-up's honest count of the stories held over — rides page 1
    (live and stashed alike).  Returns the ledger keys marked
    delivered.  Never raises.
    """
    if not items:
        return []
    try:
        from .notifier import Notifier

        notifier = Notifier(context)
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._deliver_stories.notifier", exc)
        return []
    segments = _pack_story_segments(items)
    if left_out_line:
        # page 1 carries the count, before any packing decision —
        # the stash below stores exactly what the owner reads.
        first_text, first_keys = segments[0]
        segments[0] = (first_text + "\n\n" + left_out_line, first_keys)
    total = len(segments)
    all_keys = [k for _t, ks in segments for k in ks]
    if total == 1:
        text, keys = segments[0]
        try:
            res = notifier.publish("pulse", STORY_LIST_TITLE, text,
                                   force=True)
        except Exception as exc:  # noqa: BLE001
            _log.warning("pulse/%s: story list failed: %s", slot, exc)
            return []
        if not res.get("delivered"):
            _log.warning("pulse/%s: story list not delivered — %d "
                         "stor%s stay undelivered for next pulse",
                         slot, len(keys),
                         "y" if len(keys) == 1 else "ies")
            return []
        _mark_stories_delivered(context, keys, channel=f"pulse-{slot}")
        return list(keys)
    # Multi-page: stash the pages first (a confirmed publish must
    # never point at pages that do not exist), then publish page 1
    # with the pager's buttons (the Notifier attaches them from the
    # output kind, derived from THIS output — never inherited).
    from datetime import datetime

    batch = f"{slot}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    try:
        kv = _story_pages_kv(context)
        kv.set(batch, {
            "slot": slot, "ts": time.time(),
            "pages": [{"text": t, "keys": list(ks)}
                      for t, ks in segments],
        }, ttl=STORY_PAGES_TTL_S)
        kv.set("latest", batch, ttl=STORY_PAGES_TTL_S)
    except Exception as exc:  # noqa: BLE001 - no stash, no pager:
        record_failure("morning_pulse._deliver_stories.stash", exc)
        # fall back to delivering page 1 alone rather than a labelled
        # dump; the rest stays undelivered for the next pulse.
        segments = segments[:1]
        total = 1
        all_keys = list(segments[0][1])
    text = segments[0][0]
    if total > 1:
        text += f"\n\n{_story_page_footer(1, total)}"
    try:
        res = notifier.publish(
            "pulse", STORY_LIST_TITLE, text, force=True,
            output_kind="pulse_stories" if total > 1 else None,
            output_meta={"batch": batch, "page": 1, "pages": total}
            if total > 1 else None)
    except Exception as exc:  # noqa: BLE001
        _log.warning("pulse/%s: story list failed: %s", slot, exc)
        return []
    if not res.get("delivered"):
        _log.warning("pulse/%s: story list not delivered — %d stor%s "
                     "stay undelivered for next pulse",
                     slot, len(all_keys),
                     "y" if len(all_keys) == 1 else "ies")
        return []
    _mark_stories_delivered(context, all_keys, channel=f"pulse-{slot}")
    return list(all_keys)


# ── afternoon content: markets + fresh news + today's remainder ─────

def _afternoon_markets(context: Any) -> tuple[str, list[str]]:
    """Market snapshot lines + seen keys.  Never raises."""
    lines: list[str] = []
    keys: list[str] = []
    try:
        from ..integrations.market_data import quote
        for sym in AFTERNOON_SYMBOLS:
            try:
                q = quote(sym)
            except Exception as exc:  # noqa: BLE001
                record_failure("morning_pulse._afternoon_markets.quote", exc)
                continue
            if not q or q.get("price") is None:
                continue
            chg = q.get("change_pct_24h")
            chg_s = (f" ({chg:+.1f}% 24h)"
                     if isinstance(chg, (int, float)) else "")
            price = q["price"]
            if isinstance(price, float) and price >= 100:
                ps = f"${price:,.2f}"
            elif isinstance(price, float):
                ps = f"${price:,.4f}"
            else:
                ps = str(price)
            lines.append(f"• {sym}: {ps}{chg_s}")
            keys.append(f"mkt-{sym}")
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._afternoon_markets.outer", exc)
        pass
    return "\n".join(lines), keys


def _fresh_news_items(context: Any) -> tuple[list[dict[str, Any]],
                                             dict[str, Any]]:
    """The slot's catch-up: (items, pick).  Never raises.

    Streaming (owner order 2026-11-18): a slot's "fresh" is no
    longer the full undelivered set — the poll streams what clears
    the bar as it finds it, so what is left here is what the poll
    held (quiet hours / the per-day cap / no score yet): the pick's
    top held stories by interest, bounded, with the scored rest
    named for archiving once the catch-up confirms.
    """
    empty: dict[str, Any] = {"shown": [], "archivable": [],
                             "held_rest": 0, "not_shown": 0, "line": ""}
    try:
        from .news import NewsAgent

        agent = NewsAgent(context)
        _migrate_seen_store(context, agent)
        report = agent.poll()
        if not report.get("ok"):
            return [], empty
        pick = agent.pick_catchup()
        items = pick["shown"]
        if items:
            from ..llm.translate import localize_news_rows

            items = localize_news_rows(context, items)
        return items, pick
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._fresh_news_items.poll", exc)
        return [], empty


def _fresh_headlines(items: list[dict[str, Any]]) -> str:
    """Compact headline bullets for a slot's head text — the scannable
    summary; the full blocks (source, link, summary) ride the story
    segments delivered right after it."""
    lines = []
    for it in items:
        title = str(it.get("title", "")).strip()
        if title:
            lines.append(f"• {title}")
    return "\n".join(lines)


def _today_remainder(context: Any) -> str:
    """Scheduler jobs still due today.  Never raises."""
    try:
        from datetime import datetime

        from ..core.tz import safe_zoneinfo
        from .scheduler import Scheduler
        sched = Scheduler(context)
        jobs = sched.list_jobs()
        tz = safe_zoneinfo(PULSE_TIMEZONE)
        now = datetime.now(tz)
        lines = []
        for j in jobs or []:
            name = str(j.get("name", ""))
            if not name or "pulse" in name:
                continue
            spec = str(j.get("spec", ""))
            # crude: daily HH:MM specs later today
            if spec.startswith("daily "):
                try:
                    hh, mm = spec.split()[1].split(":")[:2]
                    if (int(hh), int(mm)) > (now.hour, now.minute):
                        lines.append(f"• {name} — {hh}:{mm}")
                except Exception as exc:  # noqa: BLE001
                    record_failure("morning_pulse._today_remainder.spec", exc)
                    continue
        return "\n".join(lines[:8])
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._today_remainder.outer", exc)
        return ""


def _realtalk_block(context: Any, slot: str) -> str:
    """The slot's real-talk segment (M2), or "" — never raises.

    One shared builder (``agents/realtalk.py``) serves every slot and
    the morning composer alike, and marks the Teachings ledger as it
    builds, so a talk served in any pulse is invisible to the others
    and to the Motivation class.  No grounded material → no segment;
    the pulse simply carries no talk that slot.
    """
    try:
        from .realtalk import compose_realtalk

        item = compose_realtalk(context, slot)
        if not item:
            return ""
        return "🗣️ *Real talk*\n" + str(item.get("text") or "")
    except Exception:  # noqa: BLE001
        _log.debug("pulse/%s: real-talk skipped", slot, exc_info=True)
        return ""


def _compose_afternoon(context: Any) -> tuple[
        str, list[dict[str, Any]], dict[str, Any]]:
    """Afternoon briefing head text + the slot's catch-up (items,
    pick).

    The head text carries the headline bullets (the scannable
    summary); every story's full block is delivered by the story
    segments and marked from their confirmations — the returned
    items are NOT marked by composing them here.  The pick names
    what the slot archives once the catch-up confirms.
    """
    parts = ["☀️ *Afternoon briefing* — what's moved since this morning.\n"]
    markets, _mkeys = _afternoon_markets(context)
    if markets:
        parts.append("*Markets*\n" + markets + "\n")
    items, pick = _fresh_news_items(context)
    news = _fresh_headlines(items)
    if news:
        parts.append("*Fresh headlines*\n" + news + "\n")
    talk = _realtalk_block(context, "afternoon")
    if talk:
        parts.append(talk + "\n")
    rest = _today_remainder(context)
    if rest:
        parts.append("*Still ahead today*\n" + rest + "\n")
    if len(parts) == 1:
        parts.append("Quiet afternoon — nothing new since the morning pulse.")
    return "\n".join(parts).strip(), items, pick


# ── evening content: day wrap + tomorrow + pending ───────────────────

def _day_wrap(context: Any) -> str:
    """What happened today, from the autonomy ledger.  Never raises."""
    try:
        from .autonomy_ledger import AutonomyLedger
        ledger = AutonomyLedger(context)
        rows = ledger.recent(limit=30, since_hours=14)
        if not rows:
            return ""
        # group by system, keep the interesting bits
        by_sys: dict[str, list[str]] = {}
        for r in rows:
            sys = str(r.get("system", "?"))
            summ = str(r.get("summary", "")).strip()
            if not summ or len(summ) > 120:
                continue
            by_sys.setdefault(sys, []).append(summ)
        lines = []
        for sys, sums in sorted(by_sys.items()):
            for s in sums[:3]:
                lines.append(f"• [{sys}] {s}")
        return "\n".join(lines[:12])
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._day_wrap", exc)
        return ""


def _tomorrow_preview(context: Any) -> str:
    """Tomorrow's scheduled jobs.  Never raises."""
    try:
        from .scheduler import Scheduler
        sched = Scheduler(context)
        jobs = sched.list_jobs()
        lines = []
        for j in jobs or []:
            name = str(j.get("name", ""))
            if not name or "pulse" in name:
                continue
            spec = str(j.get("spec", ""))
            if spec.startswith("daily "):
                try:
                    hhmm = spec.split()[1][:5]
                    lines.append(f"• {name} — {hhmm}")
                except Exception as exc:  # noqa: BLE001
                    record_failure("morning_pulse._tomorrow_preview.spec", exc)
                    continue
        out = "\n".join(lines[:8])
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._tomorrow_preview.outer", exc)
        out = ""
    # Tomorrow's Lagos weather — carried over from the retired
    # evening_pulse module (AA-44 consolidation, 2026-11-05): its
    # Tomorrow outlook always included the next-day forecast.  The
    # live engine's preview was jobs-only; the line rides here so the
    # evening wrap keeps it.  Best-effort: any failure omits the line.
    try:
        from .weather import fetch_forecast, geocode

        place = geocode("Lagos")
        if place is not None:
            fc = fetch_forecast(place.latitude, place.longitude, days=2,
                                units="metric")
            daily = (fc or {}).get("daily") or []
            if len(daily) > 1:
                # Provider fallbacks disagree on the element type:
                # Open-Meteo yields DayForecast objects, wttr.in /
                # met.no yield plain dicts.  Read both shapes.
                tom = daily[1]
                if isinstance(tom, dict):
                    from .weather import WMO

                    desc = WMO.get(int(tom.get("weather_code", -1)),
                                   ("—", ""))[0]
                    tmin = float(tom.get("temp_min", 0))
                    tmax = float(tom.get("temp_max", 0))
                else:
                    desc, tmin, tmax = (tom.description, tom.temp_min,
                                        tom.temp_max)
                wline = (f"• Weather tomorrow ({place.label}): "
                         f"{desc}, {tmin:.0f}–{tmax:.0f}°C")
                out = (out + "\n" + wline) if out else wline
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._tomorrow_preview.weather", exc)
    return out


def _pending_proposal_rows(context: Any) -> list[dict[str, Any]]:
    """Pending proposals as rows (id + what is being decided).  Never raises."""
    try:
        rows = context.db.query(
            "SELECT id, kind, platform, chat_id, content FROM proactive_log "
            "WHERE status = 'pending' LIMIT 5")
        out: list[dict[str, Any]] = []
        for r in rows or []:
            out.append(dict(r))
        return out
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._pending_items.proposals", exc)
        return []


def _pending_proposal_ids(context: Any) -> list[str]:
    """Ids of the proposals awaiting decision (the pulse buttons' payload)."""
    return [str(r.get("id") or "") for r in _pending_proposal_rows(context)
            if str(r.get("id") or "").strip()]


def _pending_items(context: Any) -> str:
    """Open proposals, fired alerts, running missions.  Never raises."""
    lines: list[str] = []
    # proposals awaiting decision — the line names WHAT is being
    # decided (kind → platform:chat + content snippet), because a
    # decision button is only meaningful when the owner can see the
    # proposal it would decide.
    for r in _pending_proposal_rows(context):
        pid = str(r.get("id") or "").strip()
        if not pid:
            continue
        kind = str(r.get("kind") or "").strip()
        platform = str(r.get("platform") or "").strip()
        chat_id = str(r.get("chat_id") or "").strip()
        snippet = " ".join(str(r.get("content") or "").split())
        if len(snippet) > 70:
            snippet = snippet[:69] + "…"
        where = ""
        if kind or platform or chat_id:
            where = f" [{kind}→{platform}:{chat_id}]"
        line = f"• proposal {pid}{where}"
        if snippet:
            line += f" — {snippet}"
        line += " awaiting decision"
        lines.append(line)
    # finance alerts armed
    try:
        from ..finance.alerts import AlertStore
        store = AlertStore(context.db)
        alerts = store.list_enabled() if hasattr(store, "list_enabled") else []
        if alerts:
            lines.append(f"• {len(alerts)} price alert(s) armed")
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._pending_items.alerts", exc)
        pass
    return "\n".join(lines)


def _compose_evening(context: Any) -> tuple[
        str, list[dict[str, Any]], dict[str, Any]]:
    """Evening wrap head text + the slot's catch-up (items, pick).

    F6: the wrap gains the day's still-held stories (headline
    bullets here; full blocks in the story segments) — the evening
    slot now sources from the same ledger as every other slot
    instead of leaving late-day stories for midnight to find.
    """
    parts = ["🌆 *Evening wrap* — closing out the day.\n"]
    wrap = _day_wrap(context)
    if wrap:
        parts.append("*Today*\n" + wrap + "\n")
    items, pick = _fresh_news_items(context)
    news = _fresh_headlines(items)
    if news:
        parts.append("*New since this afternoon*\n" + news + "\n")
    talk = _realtalk_block(context, "evening")
    if talk:
        parts.append(talk + "\n")
    tom = _tomorrow_preview(context)
    if tom:
        parts.append("*Tomorrow*\n" + tom + "\n")
    pend = _pending_items(context)
    if pend:
        parts.append("*Still open*\n" + pend + "\n")
    if len(parts) == 1:
        parts.append("Quiet day — nothing major to report.")
    return "\n".join(parts).strip(), items, pick


# ── midnight content: overnight fresh news + still open ─────────────────

def _compose_midnight(context: Any) -> tuple[
        str, list[dict[str, Any]], dict[str, Any]]:
    """Midnight briefing head text + the slot's catch-up (items,
    pick).

    Only what's new SINCE the evening wrap — by construction: the
    ledger's undelivered set excludes everything an earlier slot
    confirmed delivered, including across the midnight day boundary
    (the retired seen-store's today+yesterday pruning dance is gone).
    Plus anything still open overnight.
    """
    parts = ["🌃 *Midnight briefing* — overnight, since the evening wrap.\n"]
    items, pick = _fresh_news_items(context)
    news = _fresh_headlines(items)
    if news:
        parts.append("*Fresh headlines*\n" + news + "\n")
    talk = _realtalk_block(context, "midnight")
    if talk:
        parts.append(talk + "\n")
    pend = _pending_items(context)
    if pend:
        parts.append("*Still open*\n" + pend + "\n")
    if len(parts) == 1:
        parts.append("Quiet night — nothing new since the evening wrap.")
    return "\n".join(parts).strip(), items, pick


# ── generalized slot runner ──────────────────────────────────────────

def _deliver_slot_text(context: Any, slot: str, text: str,
                       proposals: list[str] | None = None) -> bool:
    """Deliver a slot's text via Notifier.  Never raises.

    No length cut: the gateway chunks long messages losslessly, so the
    full briefing text goes out (paginated), never sliced mid-sentence.
    The pending-proposal ids ride as the ``"pulse"`` output kind's
    payload, so the direct delivery carries the decision buttons for
    the proposals the wrap lists — the scheduled alert never does
    (its payload holds only the job name).
    """
    spec = (all_slots(context).get(slot)
            or BRIEFING_SLOTS.get(slot, BRIEFING_SLOTS["morning"]))
    from .notifier import Notifier
    try:
        notifier = Notifier(context)
        res = notifier.publish("pulse", spec["title"], text,
                               output_kind="pulse",
                               output_meta={"proposals": list(proposals or [])},
                               force=True)
        delivered = bool(res.get("delivered"))
        if not delivered:
            _log.warning("pulse/%s: text not delivered — %s", slot,
                         _delivery_diagnosis(context))
        return delivered
    except Exception as exc:  # noqa: BLE001
        _log.warning("pulse/%s: text delivery failed: %s", slot, exc)
        return False


def _fold_evening_digest(context: Any, text: str) -> tuple[str, list[str]]:
    """Fold the DIGEST-tier alert backlog into the evening wrap text.

    Carried over from the retired evening_pulse module (AA-44
    consolidation, 2026-11-05): the evening briefing was the second
    daily fold of the alert digest — the morning briefing folds once
    via ``AlertDigestProvider`` — but the multi-slot engine never
    folded outside the morning pipeline, so digest items raised
    after the morning briefing waited a full day.  The fold renders
    through the shared :func:`alert_digest_lines`, exactly as the
    legacy module did.  Collecting marks NOTHING: the returned ids
    are marked folded by :func:`_mark_evening_digest_folded` only
    after the slot text is confirmed delivered, so a failed delivery
    leaves the digest intact for the next briefing.  Never raises.
    """
    try:
        from ..social.chat.present import SIGNPOSTS
        from .morning_briefing import alert_digest_lines
        from .notifier import Notifier

        rows = Notifier(context).digest_unfolded(limit=20)
        lines = alert_digest_lines(rows)
        if not lines:
            return text, []
        ids = [str(r.get("id") or "") for r in rows if r.get("id")]
        section = (f"{SIGNPOSTS['alert_digest']} Alert digest\n"
                   + "\n".join(lines))
        return (text.rstrip() + "\n\n" + section).strip(), ids
    except Exception as exc:  # noqa: BLE001 — the fold never sinks the slot
        record_failure("morning_pulse._fold_evening_digest", exc)
        return text, []


def _mark_evening_digest_folded(context: Any, ids: list[str]) -> int:
    """Mark evening-folded digest rows folded (post-delivery only)."""
    try:
        from .notifier import Notifier

        return Notifier(context).mark_digest_folded(ids)
    except Exception as exc:  # noqa: BLE001 — bookkeeping only
        record_failure("morning_pulse._mark_evening_digest_folded", exc)
        return 0


def _compose_generic(context: Any, slot: str) -> tuple[
        str, list[dict[str, Any]], dict[str, Any]]:
    """Owner-added slot content: fresh headlines + still-open items."""
    title = str(_slot_prefs(context, slot).get("title") or slot)
    parts = [f"💓 *{title}*\n"]
    items, pick = _fresh_news_items(context)
    news = _fresh_headlines(items)
    if news:
        parts.append("*Fresh headlines*\n" + news + "\n")
    pend = _pending_items(context)
    if pend:
        parts.append("*Still open*\n" + pend + "\n")
    if len(parts) == 1:
        parts.append("Quiet right now — nothing new to report.")
    return "\n".join(parts).strip(), items, pick


def _run_group_slot(context: Any, slot: str, scope: str,
                    ) -> dict[str, Any]:
    """Run a GROUP's slot into that group — and nowhere else.

    Content is the room-safe generic briefing (fresh headlines);
    owner-only material (pending proposals, alert digest, story
    catch-up marking, owner voice delivery) never rides a group
    pulse.  Delivery goes through the gateway in
    ``context.extras`` addressed to the group chat itself; with
    no gateway the run reports not-delivered honestly instead of
    falling back to the owner's channels (that fallback would be
    the leak).  Never raises.
    """
    started = time.monotonic()
    prefs = _slot_prefs(context, slot, scope=scope)
    title = str(prefs.get("title") or slot)
    try:
        items, _pick = _fresh_news_items(context)
        headlines = _fresh_headlines(items)
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._run_group_slot.news", exc)
        headlines = ""
    text = f"💓 *{title}*\n"
    text += ("\n*Fresh headlines*\n" + headlines if headlines
             else "\nQuiet right now — nothing new to report.")
    group_key = _group_key(scope)
    delivered = False
    audio_delivered = False
    gateway = (getattr(context, "extras", None) or {}).get("gateway")
    if gateway is not None and group_key:
        try:
            from ..social.chat.base import ChatKind, ChatRef

            platform, _, chat_id = group_key.partition(":")
            chat = ChatRef(platform=platform, chat_id=chat_id,
                           kind=ChatKind.GROUP)
            sent = gateway.send(platform, chat, text,
                                output_kind="pulse")
            delivered = bool(getattr(sent, "ok", False))
            if delivered and prefs.get("voice"):
                ok, audio_path, _secs, _att = _run_stage(
                    f"{slot}-group-voice",
                    lambda: _synthesize(
                        context, f"{title}: "
                        + " ".join(text.split())[:800]))
                if ok and audio_path:
                    sent_file = gateway.send_file(
                        platform, chat, audio_path, kind="voice")
                    audio_delivered = bool(
                        getattr(sent_file, "ok", False))
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_pulse._run_group_slot.deliver",
                           exc)
    result = {"ok": True, "slot": slot, "scope": scope,
              "text": text, "delivered_text": delivered,
              "delivered_audio": audio_delivered,
              "elapsed_s": round(time.monotonic() - started, 1),
              "stages": ["compose", "deliver"]}
    if not delivered:
        result["delivery_note"] = (
            "group pulse composed but not delivered — no gateway "
            "route to the group on this context (never rerouted "
            "to the owner)")
    _write_slot_marker(context, slot, result, scope=scope)
    _ledger(context, "run",
            f"group pulse {slot} [{group_key}]: "
            f"text={'delivered' if delivered else 'NOT delivered'}",
            cost_seconds=result["elapsed_s"], ok=delivered,
            metadata={"slot": slot, "scope": scope})
    return result


def run_slot(context: Any, slot: str = "morning",
             scope: str | None = "owner") -> dict[str, Any]:
    """Run one briefing slot end-to-end.  Never raises.

    Morning keeps the full pipeline (news → briefing → voice →
    deliver).  Afternoon/evening are shorter text-first briefings
    built from the slot's catch-up — the held stories, top by
    interest, bounded — while the poll streams the rest as it comes
    in.
    """
    slot = (slot or "morning").strip().lower()
    canonical = _scope(scope)
    if slot not in all_slots(context, scope=canonical):
        return {"ok": False,
                "error": f"unknown slot {slot!r} — slots: "
                         f"{', '.join(all_slots(context, scope=canonical))}"}
    if canonical.startswith("group:"):
        return _run_group_slot(context, slot, canonical)
    if slot == "morning":
        # The existing full pipeline; marker written by run_pulse.
        result = run_pulse(context)
        result["slot"] = "morning"
        return result

    started = time.monotonic()
    stages: list[str] = []
    if slot == "afternoon":
        text, story_items, story_pick = _compose_afternoon(context)
    elif slot == "midnight":
        text, story_items, story_pick = _compose_midnight(context)
    elif slot == "evening":
        text, story_items, story_pick = _compose_evening(context)
    else:  # owner-added slot: generic fresh-headlines briefing
        text, story_items, story_pick = _compose_generic(context, slot)
    stages.append("compose")

    # Evening only: fold the alert digest into the wrap (AA-44 — the
    # retired evening_pulse module's F7 fold, now on the live slot).
    digest_ids: list[str] = []
    if slot == "evening":
        text, digest_ids = _fold_evening_digest(context, text)

    # voice only when explicitly enabled for the slot
    audio_path = ""
    if slot_voice(context, slot):
        ok, audio_path, secs, att = _run_stage(
            f"{slot}-voice",
            lambda: _synthesize(
                context,
                f"{all_slots(context)[slot]['title']}: "
                + " ".join(text.split())[:800]))
        audio_path = audio_path or ""
        if audio_path:
            stages.append("voice")

    model_note = _model_down_note(context, slot)
    if model_note:
        text = text.rstrip() + "\n\n" + model_note
    pending_ids = _pending_proposal_ids(context)
    text_ok = _deliver_slot_text(context, slot, text,
                                 proposals=pending_ids)
    audio_ok = _deliver_audio(context, audio_path) if audio_path else False
    stages.append("deliver")

    # The digest fold is consumed only by a confirmed text delivery.
    if digest_ids and text_ok:
        _mark_evening_digest_folded(context, digest_ids)
        stages.append("digest")

    # The catch-up, in confirmed segments (F6): marking rides each
    # segment's own delivery confirmation — never the head text's —
    # so a story is recorded delivered only when the owner actually
    # received it, and a failed segment resumes next slot.  Once the
    # catch-up confirms, the scored stories that missed the cut
    # archive — the held pile drains this slot.
    story_keys = _deliver_stories(context, slot, story_items,
                                  story_pick["line"])
    archived = 0
    if story_keys and story_pick["archivable"]:
        archived = _archive_stories(
            context, story_pick["archivable"],
            channel=f"pulse-{slot}-catchup")
    if story_items:
        stages.append("stories")

    elapsed = round(time.monotonic() - started, 1)
    delivered = text_ok or audio_ok or bool(story_keys)
    _ledger(context, "run",
            f"{slot} briefing: stages={','.join(stages)} "
            f"text={'delivered' if text_ok else 'FAILED'} "
            f"stories={len(story_keys)}/{len(story_items)} "
            f"archived={archived} "
            f"held_over={story_pick['not_shown']}",
            cost_seconds=elapsed, ok=delivered)
    _emit_bus({"slot": slot, "stages": stages,
               "delivered_text": text_ok,
               "delivered_audio": audio_ok,
               "elapsed_s": elapsed, "ok": delivered})
    result = {"ok": True, "slot": slot, "stages": stages, "text": text,
              "audio_path": audio_path, "delivered_text": text_ok,
              "delivered_audio": audio_ok, "elapsed_s": elapsed,
              "pending_proposals": pending_ids,
              "stories_delivered": len(story_keys),
              "stories_pending": len(story_items) - len(story_keys),
              "stories_left_out": story_pick["not_shown"],
              "stories_archived": archived}
    _write_slot_marker(context, slot, result)
    _log.info("pulse/%s done in %ss: text=%s audio=%s", slot, elapsed,
              text_ok, audio_ok)
    return result


# ── per-slot scheduling + catch-up ───────────────────────────────────

def _slot_due_today(context: Any, slot: str,
                    scope: str | None = "owner") -> float:
    """Epoch of today's slot time in its timezone, DST-safe.

    ``datetime.replace(tzinfo=ZoneInfo)`` silently invents an offset
    for nonexistent (spring-forward) wall times; fire_at_local
    shifts to the first real instant instead.
    """
    try:
        from ..pulses.slots import last_due_utc, next_run_utc
        from datetime import datetime, timezone

        prefs = _slot_prefs(context, slot, scope=scope)
        now = datetime.now(timezone.utc)
        due = last_due_utc(str(prefs["time"]), str(prefs["timezone"]),
                           now)
        # last_due is yesterday's when today's hasn't arrived; the
        # catch-up gate wants TODAY's due either way.
        nxt = next_run_utc(str(prefs["time"]), str(prefs["timezone"]),
                           now)
        # today's due is the one on today's local date: if next run
        # is later today, due is still ahead -> return next; else due.
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(str(prefs["timezone"]))
        if nxt.astimezone(tz).date() == now.astimezone(tz).date():
            return nxt.timestamp()
        return due.timestamp()
    except Exception as exc:  # noqa: BLE001
        record_failure("morning_pulse._slot_due_today", exc)
        return 0.0


def ensure_slot_job(context: Any, slot: str = "morning",
                    scope: str | None = "owner") -> dict[str, Any]:
    """Register one durable briefing job for ``slot`` (idempotent)."""
    from .scheduler import Scheduler

    slot = (slot or "morning").strip().lower()
    canonical = _scope(scope)
    spec = all_slots(context, scope=canonical).get(slot)
    if spec is None:
        return {"error": f"unknown slot {slot!r}"}
    if not slot_enabled(context, slot, scope=canonical):
        # enabled=False → make sure no stale job lingers
        try:
            sched = Scheduler(context)
            remove_job_by_name(sched, spec["job_name"])
        except Exception as exc:  # noqa: BLE001
            record_failure("morning_pulse.ensure_slot_job.disable_remove", exc)
            pass
        return {"name": spec["job_name"], "disabled": True}
    if slot == "morning" and canonical == "owner":
        return ensure_pulse_job(context)  # existing path, unchanged

    sched = Scheduler(context)
    want = slot_time(context, slot, scope=canonical)
    tz = str(_slot_prefs(context, slot, scope=canonical).get(
        "timezone") or PULSE_TIMEZONE)
    job = ensure_job(
        sched, spec["job_name"], f"daily {want}", "tool",
        {"tool": "pulse", "args": {"action": "run", "slot": slot,
                                   "scope": canonical}},
        timezone=tz, **_slot_policies(context, slot,
                                      scope=canonical),
        on_error=lambda site, exc: record_failure(
            f"morning_pulse.ensure_slot_job.{site}", exc))
    _log.info("scheduled %s job: %s (daily %s %s)",
              slot, spec["job_name"], want, tz)
    return {"name": spec["job_name"], "scheduled": job.get("status") in ("created", "updated"), "already_scheduled": job.get("status") != "created", "status": job.get("status"),
            "job_id": job.get("id")}


def ensure_pulse_jobs(context: Any,
                      scope: str | None = "owner") -> dict[str, Any]:
    """Register all enabled slots in one scope.  Boot-safe."""
    out: dict[str, Any] = {}
    for slot in all_slots(context, scope=scope):
        try:
            out[slot] = ensure_slot_job(context, slot, scope=scope)
        except Exception as exc:  # noqa: BLE001
            out[slot] = {"error": f"{type(exc).__name__}: {exc}"}
    return out


def check_slot_catchup(context: Any, slot: str = "morning", *,
                       explicit: bool = False,
                       scope: str | None = "owner") -> dict[str, Any]:
    """Catch-up for one slot.  Never raises.

    Automatic (boot) catch-up never fires a missed slot late — the
    miss is journaled as skipped and the next firing stays on the
    clock.  Only an explicit catch-up (``/pulse catchup``, the pulse
    tool's ``catchup`` action) runs the missed slot on demand.
    """
    slot = (slot or "morning").strip().lower()
    canonical = _scope(scope)
    if slot not in all_slots(context, scope=canonical):
        return {"catchup": False, "reason": f"unknown slot {slot!r}"}
    if slot == "morning" and canonical == "owner":
        return check_pulse_catchup(context, explicit=explicit)
    try:
        if not slot_enabled(context, slot, scope=canonical):
            return {"catchup": False, "reason": f"{slot} disabled"}
        due = _slot_due_today(context, slot, scope=canonical)
        now = time.time()
        if not due or now < due:
            return {"catchup": False, "reason": f"{slot} time not reached"}
        marker = _read_slot_marker(context, slot, scope=canonical)
        last_ts = float(marker.get("ts") or 0)
        if last_ts >= due and (marker.get("delivered_text")
                               or marker.get("delivered_audio")):
            return {"catchup": False, "reason": "already delivered"}
        run_late, reason = _catchup_gate(
            context, slot, due, now, explicit=explicit,
            scope=canonical)
        if not run_late:
            _journal_missed_skip(
                context, slot,
                all_slots(context, scope=canonical)[slot][
                    "job_name"], due, now,
                reason=reason, scope=canonical)
            return {"catchup": False, "reason": reason}
        _log.info("pulse/%s: explicit catch-up firing", slot)
        result = run_slot(context, slot, scope=canonical)
        result["catchup"] = True
        return result
    except Exception as exc:  # noqa: BLE001
        _log.warning("pulse/%s catch-up failed: %s", slot, exc)
        return {"catchup": False,
                "reason": f"{type(exc).__name__}: {exc}"}


def check_all_catchup(context: Any, *, explicit: bool = False,
                      scope: str | None = "owner") -> dict[str, Any]:
    """Catch-up for every enabled slot.  Never raises.

    Automatic (boot) catch-up never fires a missed slot late; see
    :func:`check_slot_catchup`.
    """
    out: dict[str, Any] = {}
    for slot in all_slots(context, scope=scope):
        try:
            out[slot] = check_slot_catchup(
                context, slot, explicit=explicit, scope=scope)
        except Exception as exc:  # noqa: BLE001
            out[slot] = {"catchup": False,
                         "reason": f"{type(exc).__name__}: {exc}"}
    return out



# ── the /pulse command surface (chat + CLI share this truth) ────────

PULSE_USAGE = (
    "usage: /pulse status [slot] (health: last/next/stale/model) · "
    "/pulse config [slot] (editable settings) · "
    "/pulse set <slot> time 07:00 [timezone] · "
    "/pulse set <slot> timezone Africa/Lagos · "
    "/pulse set owner timezone Africa/Lagos · "
    "/pulse edit <slot> time|timezone|voice|enabled|policy|title "
    "(button asks, you type the answer; cancel/timeout safe) · "
    "/pulse voice <slot> on|off · /pulse on|off <slot> · "
    "/pulse add <name> <time> [timezone] [voice] · "
    "/pulse remove <slot> · /pulse rename <slot> <name> · "
    "/pulse policy skip|catchup|window:6 · "
    "/pulse group status|config|set|edit|add|remove|rename|voice|"
    "on|off|policy|run|catchup|ensure … (this group's own slots, "
    "group admins; never touches owner slots) · "
    "/pulse run [slot|all] · /pulse catchup [slot|all] · "
    "/pulse ensure · /pulse stories [batch] [page] · "
    "/pulse anchor|confirm|drift|adopt")

#: Verbs that mutate or fire — group scope requires admin/owner.
_GROUP_ADMIN_VERBS = frozenset({
    "set", "add", "remove", "rename", "voice", "on", "off",
    "policy", "edit", "run", "catchup", "ensure"})

_edit_flow_singleton: Any = None


def pulse_edit_flow() -> Any:
    """The process-wide armed-edit registry (per scope/chat/actor)."""
    global _edit_flow_singleton
    if _edit_flow_singleton is None:
        from ..pulses.edit_flow import PulseEditFlow

        def _record(action: str, ok: bool, detail: str = "",
                    status: str | None = None) -> None:
            from ..pulses.department import record_outcome

            record_outcome(action, ok, detail=detail, status=status)

        _edit_flow_singleton = PulseEditFlow(record=_record)
    return _edit_flow_singleton


def _flow_chat_key(context: Any, chat_key: str) -> str:
    # Workspace-namespaced so two contexts (tests, surfaces) never
    # share an armed edit for the same chat key by accident.
    return f"{_workspace_dir(context)}|{chat_key or ''}"


def consume_pulse_edit_answer(context: Any, text: str, *,
                              scope: str | None = "owner",
                              chat_key: str = "",
                              actor_id: str = "",
                              ) -> dict[str, Any]:
    """Offer a plain message as an armed edit's free-text answer.

    The dispatcher calls this for non-command messages; ``status``
    ``none`` means nothing was armed for this actor/chat/scope and
    the message belongs to normal conversation.  A ready answer is
    applied durably in its scope and answered with fresh config.
    """
    from ..pulses.slots import config_buttons

    canonical = _scope(scope)
    result = pulse_edit_flow().consume(
        text, scope=canonical,
        chat_key=_flow_chat_key(context, chat_key),
        actor_id=str(actor_id or ""))
    if result["status"] == "none":
        return {"status": "none", "ok": False, "text": "",
                "buttons": [], "session": ""}
    group = canonical.startswith("group:")
    prefix = "pulse group" if group else "pulse"
    session = "pulse-group-config" if group else "pulse-config"
    if result["status"] != "ready":
        return {**result, "buttons": config_buttons(
            slot_rows(context, with_jobs=False, scope=canonical),
            command_prefix=prefix), "session": session}
    applied = edit_pulse(context, result["verb"], result["args"],
                         scope=canonical)
    text_out = applied["message"]
    if applied["ok"]:
        text_out += "\n\n" + pulse_config_text(context,
                                                scope=canonical)
    return {"status": "applied" if applied["ok"] else "invalid",
            "ok": applied["ok"], "text": text_out,
            "changed": applied.get("changed", []),
            "summary": result.get("summary", ""),
            "buttons": config_buttons(
                slot_rows(context, with_jobs=False, scope=canonical),
                command_prefix=prefix),
            "session": session}


def handle_pulse_command(context: Any, tail: str, *,
                         scope: str | None = "owner",
                         chat_key: str = "",
                         actor_id: str = "",
                         is_owner: bool = False,
                         is_group_admin: bool = False,
                         ) -> dict[str, Any]:
    """One /pulse command -> {text, buttons, session, ok, scope}.

    Status and config are different renders with different buttons;
    edit verbs (typed or button-tapped — buttons ARE these commands)
    mutate the durable store, re-register jobs, and answer with the
    fresh config so the change is visible in the same message.
    ``edit <slot> <field>`` arms the free-text flow (button ->
    prompt -> typed answer, cancel/timeout safe; the dispatcher
    feeds plain messages to :func:`consume_pulse_edit_answer`).
    ``group …`` addresses THIS group's own slots (scope derived
    from ``chat_key``): reads are the room's, mutations/fire need
    group admin or owner standing — the caller passes the real
    standing, fail-closed.  Plain ``/pulse`` is always the owner's
    personal slots; the grant layer upstream decides who may run
    it (identity authorizes, audience routes the reply).
    Anchor verbs are handled by the caller (pulses tool).
    """
    from ..pulses.slots import (PulseConfigError, config_buttons,
                                status_buttons)

    parts = (tail or "").split()
    canonical = _scope(scope)
    if parts and parts[0].lower() == "group":
        if canonical == "owner":
            if not chat_key:
                return {"text": "group pulse needs a group chat — "
                                "/pulse group … works inside the "
                                "group whose slots it edits",
                        "buttons": [], "session": "", "ok": False,
                        "scope": canonical}
            canonical = _scope(f"group:{chat_key}")
        parts = parts[1:]
    group = canonical.startswith("group:")
    prefix = "pulse group" if group else "pulse"
    session_cfg = "pulse-group-config" if group else "pulse-config"
    session_status = ("pulse-group-status" if group
                      else "pulse-status")
    verb = parts[0].lower() if parts else "status"
    slots = all_slots(context, scope=canonical)

    def _out(text: str, buttons: Any, session: str,
             ok: bool = True) -> dict[str, Any]:
        return {"text": text, "buttons": buttons,
                "session": session, "ok": ok, "scope": canonical}

    if group and verb in _GROUP_ADMIN_VERBS \
            and not (is_owner or is_group_admin):
        return _out(
            "this group's pulse slots are edited by group admins "
            "(or the owner) — status/config stay readable: "
            "/pulse group status", [], "", ok=False)

    def _slot_arg(index: int = 1) -> str:
        return parts[index].lower() if len(parts) > index else "all"

    if verb == "edit":
        if len(parts) >= 2 and parts[1].lower() == "cancel":
            cancelled = pulse_edit_flow().cancel(
                scope=canonical,
                chat_key=_flow_chat_key(context, chat_key),
                actor_id=str(actor_id or ""))
            return _out(cancelled["text"], config_buttons(
                slot_rows(context, with_jobs=False, scope=canonical),
                command_prefix=prefix), session_cfg,
                ok=bool(cancelled["ok"]))
        if len(parts) < 3:
            return _out(
                "usage: /pulse edit <slot> "
                "time|timezone|voice|enabled|policy|title — then "
                "type the answer (or cancel)", [], "", ok=False)
        slot = parts[1].lower()
        if slot not in slots:
            return _out(f"unknown slot {slot!r} — slots: "
                        f"{', '.join(slots)}", [], "", ok=False)
        try:
            begun = pulse_edit_flow().begin(
                scope=canonical,
                chat_key=_flow_chat_key(context, chat_key),
                actor_id=str(actor_id or ""), slot=slot,
                field_name=parts[2],
                current=_slot_prefs(context, slot, scope=canonical),
                reference_tz=scope_timezone(context, canonical),
                scope_label=_group_key(canonical) if group else "")
        except PulseConfigError as exc:
            return _out(str(exc), [], "", ok=False)
        return _out(begun["text"],
                    [[("✖ Cancel edit", f"{prefix} edit cancel")]],
                    session_cfg)

    if verb in ("set", "add", "remove", "rename", "voice", "on",
                "off", "policy"):
        result = edit_pulse(context, verb, parts[1:],
                            scope=canonical)
        rows = slot_rows(context, with_jobs=False, scope=canonical)
        text = result["message"]
        if result["ok"]:
            text += "\n\n" + pulse_config_text(context,
                                                scope=canonical)
        return _out(text, config_buttons(rows,
                                         command_prefix=prefix),
                    session_cfg, ok=result["ok"])
    if verb == "status":
        slot = _slot_arg()
        if slot not in slots and slot != "all":
            return _out(f"unknown slot {slot!r} — slots: "
                        f"{', '.join(slots)}", [], "", ok=False)
        rows = slot_rows(context, scope=canonical)
        return _out(pulse_status_text(context, slot,
                                      scope=canonical),
                    status_buttons(rows, command_prefix=prefix),
                    session_status)
    if verb == "config":
        slot = _slot_arg()
        if slot not in slots and slot != "all":
            return _out(f"unknown slot {slot!r} — slots: "
                        f"{', '.join(slots)}", [], "", ok=False)
        rows = slot_rows(context, with_jobs=False, scope=canonical)
        return _out(pulse_config_text(context, slot,
                                      scope=canonical),
                    config_buttons(rows, command_prefix=prefix),
                    session_cfg)
    if verb == "run":
        slot = _slot_arg()
        if slot == "all":
            lines = []
            for s in slots:
                r = run_slot(context, s, scope=canonical)
                lines.append(
                    f"• {s}: {'delivered' if r.get('delivered_text') else 'not delivered'}"
                    + (" (text+audio)" if r.get("delivered_audio") else ""))
            return _out("briefings run:\n" + "\n".join(lines),
                        status_buttons(
                            slot_rows(context, scope=canonical),
                            command_prefix=prefix), session_status)
        if slot not in slots:
            return _out(f"unknown slot {slot!r} — slots: "
                        f"{', '.join(slots)}", [], "", ok=False)
        r = run_slot(context, slot, scope=canonical)
        if r.get("ok"):
            note = _model_down_note(context, slot) if not group else ""
            text = (f"{slot} briefing: "
                    f"{'delivered' if r.get('delivered_text') else 'not delivered'}"
                    + (" (text+audio)" if r.get("delivered_audio") else "")
                    + f" — {r.get('elapsed_s', 0)}s")
            if r.get("delivery_note"):
                text += "\n" + str(r["delivery_note"])
            if note and not r.get("delivered_text"):
                text += "\n" + note
            return _out(text, status_buttons(
                slot_rows(context, scope=canonical),
                command_prefix=prefix), session_status)
        return _out(f"{slot} briefing failed: {r.get('error', '?')}",
                    [], "", ok=False)
    if verb == "catchup":
        slot = _slot_arg()
        if slot in slots:
            r = check_slot_catchup(context, slot, explicit=True,
                                   scope=canonical)
            text = f"{slot} catch-up: {r}"
        elif slot == "all":
            text = (f"catch-up: "
                    f"{check_all_catchup(context, explicit=True, scope=canonical)}")
        else:
            return _out(f"unknown slot {slot!r} — slots: "
                        f"{', '.join(slots)}", [], "", ok=False)
        return _out(text, status_buttons(
            slot_rows(context, scope=canonical),
            command_prefix=prefix), session_status)
    if verb == "ensure":
        result = ensure_pulse_jobs(context, scope=canonical)
        return _out(f"scheduler jobs re-registered: {result}\n\n"
                    + pulse_status_text(context, scope=canonical),
                    status_buttons(
                        slot_rows(context, scope=canonical),
                        command_prefix=prefix), session_status)
    return _out(PULSE_USAGE, [], "", ok=False)
