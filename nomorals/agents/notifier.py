"""Notifier: durable alerts, delivered to the owner exactly once.

Every subsystem that produces something the owner should see (arena build
reviews, research suggestions, news digests, finished directives, backup
results) funnels through here instead of each wiring its own send loop.

* **Durable first** — the row lands in ``notifications`` before any send, so
  a dead platform never loses an alert; undelivered rows can be re-sent.
* **Exactly-once per person+event** (wave 17) — delivery claims the
  event in the shared :mod:`..social.chat.notification_ledger` before
  sending.  ONE preferred surface (owner preference per notification
  class; personal bot > public bot > userbot by default) delivers;
  every other surface — and every other process/path that fires the
  same event — is suppressed as already-delivered, never retried.
  Failover happens once, only when the preferred send actually fails.
  A group never receives the personal copy.  (The old behaviour —
  send to every resolved owner channel — is how one sparks claim
  arrived on all three Telegram surfaces plus the group.)
* **Feature-gated** — the ``notifier`` flag (``/features notifier on|off``).
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from ..core.ids import new_id
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)

__all__ = ["Notifier", "notify", "notify_doc", "resolve_gateway",
           "resolve_brain_gate", "is_own_system_notification",
           "DeliveryOutcome",
           "ATTEMPT_SENT", "ATTEMPT_FAILED", "ATTEMPT_SKIPPED",
           "STATE_DIGEST", "STATE_LOGGED", "STATE_HELD_BRAIN",
           "STATE_HELD_FOCUS",
           "STATE_SUPERSEDED"]


def resolve_gateway(context: Any) -> Any | None:
    """Find the live chat gateway for a context.

    The runtime stores it in ``context.extras["gateway"]`` (see
    ``PartnerRuntime``); older/CLI code may set ``context.gateway``
    directly.  Returns ``None`` when there is no live gateway (CLI
    contexts) — delivery then degrades to persist-only.
    """
    gw = getattr(context, "gateway", None)
    if gw is not None:
        return gw
    try:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            return extras.get("gateway")
    except Exception as exc:  # noqa: BLE001 - gateway resolution is best-effort
        record_failure("notifier.resolve_gateway", exc)
        pass
    return None


def resolve_brain_gate(context: Any) -> Any | None:
    """Find the runtime's competence gate (``brain_gate.BrainGate``).

    The runtime stores it in ``context.extras["brain_gate"]`` next to
    the gateway (see ``PartnerRuntime``).  Returns ``None`` when no
    runtime owns this context (CLI, offline tests) — the degraded
    hold then simply does not apply, exactly like a missing gateway
    degrading delivery to persist-only.
    """
    gate = getattr(context, "brain_gate", None)
    if gate is not None:
        return gate
    try:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            return extras.get("brain_gate")
    except Exception as exc:  # noqa: BLE001 - best-effort, like the gateway
        record_failure("notifier.resolve_brain_gate", exc)
        pass
    return None


def is_own_system_notification(message: Any, **kw: Any) -> bool:
    """True when ``message`` is our own system/economy notification —
    never conversation Devon should answer (wave 17: she replied
    "say that again? i spaced" to her own notification).  The one
    predicate, shared with the gateway; the runtime wires it into
    turn intake.  See
    :func:`nomorals.social.chat.notification_ledger.is_own_system_notification`.
    """
    from ..social.chat.notification_ledger import (
        is_own_system_notification as _predicate,
    )

    return _predicate(message, **kw)


def _focus_priority(decision: Any, alert_hints: Any,
                    critical: bool) -> str:
    """Priority for the focus policy, from what the publish already
    knows — nothing invented.  The alert policy's own escalation
    judgement is the signal: a page the policy escalated (failure /
    actionable / recurrence, ``decision.escalated``) is ``urgent`` and
    interrupts even during focus; everything else is ``normal`` and
    waits for the digest.  Hinted publishes without a decision fall
    back to the hints themselves (``failed`` / ``actionable`` →
    urgent).  ``critical`` is ``safety`` — moot in practice, since
    critical bypasses the gate entirely.
    """
    if critical:
        return "safety"
    if decision is not None and getattr(decision, "escalated", False):
        return "urgent"
    if isinstance(alert_hints, dict):
        failed = bool(alert_hints.get("failed"))
        actionable = bool(alert_hints.get("actionable"))
    elif alert_hints is not None:
        failed = bool(getattr(alert_hints, "failed", False))
        actionable = bool(getattr(alert_hints, "actionable", False))
    else:
        return "normal"
    return "urgent" if failed or actionable else "normal"


#: proactive notification kinds -> PartnerSettings toggle each one obeys.
#: Only these kinds go through the proactive gate; every other kind keeps
#: the historical behavior (feature flag ``notifier`` only).
PROACTIVE_KIND_SETTINGS: dict[str, str] = {
    "briefing": "proactive_briefing",
    "watcher": "proactive_watchers",
}

#: delivery states recorded in ``notifications.delivery_state``
STATE_SENT = "sent"
STATE_FAILED = "failed"            # gateway live, but no owner channel reached
STATE_PENDING = "pending"          # stored; no live gateway (redeliver later)
STATE_HELD_QUIET = "held-quiet-hours"
#: Brain competence gate: a proactive push is an UNSOLICITED send —
#: while the brain is degraded (no model rung answering), it does
#: not go out on the owner's personal surfaces.  Stored, visible on
#: /notify like every other held state, never redelivered stale.
STATE_HELD_BRAIN = "held-brain-degraded"
#: Focus gate (audit R3-55): a publish that would otherwise page
#: now, held because a focus session is in progress and the
#: interruption policy says it is not worth interrupting for.
#: Stored, visible on /notify like every other held state.  The
#: hold lifts when the session ends — :meth:`flush_held_focus`
#: (called by the ``/focus stop`` verb) and the redelivery tick
#: both release held rows then — but "never redelivered stale"
#: still holds: every release passes the Pass-3 freshness
#: recheck first, so a superseded fact retires unsent and a
#: moot-deadline action demotes instead of paging.
STATE_HELD_FOCUS = "held-focus"
STATE_DISABLED = "disabled"        # proactive master/kind switch off
STATE_MUTED = "muted"              # feature flag ``notifier`` off
STATE_DEDUPED = "deduped"
STATE_DEAD = "dead"                # dead-letter: delivery retries exhausted
#: Doc 15 Pass 3: retired at release by the freshness recheck —
#: a later record superseded this row's fact before it could be
#: delivered, so it is never sent.  Terminal like ``dead`` (the
#: redelivery queue never picks it up), but the content stays
#: readable and the supersession is journaled on the candidate's
#: release record — never a silent drop.
STATE_SUPERSEDED = "superseded"
#: alert-policy tiers (Pass 7): the row is the whole delivery — a
#: DIGEST row waits to be read batched on /notify, a LOGGED row is
#: silent housekeeping kept only as journal evidence.  Both are
#: intentionally unsent and never picked up by redelivery.
STATE_DIGEST = "digest"
STATE_LOGGED = "logged"

#: delivery states that the redelivery queue is allowed to pick up.
#: Intentionally-unsent states (disabled/deduped/muted/held-quiet-hours)
#: and the terminal ``dead`` state are never retried.
RETRYABLE_STATES = (STATE_PENDING, STATE_FAILED)

#: retention for settled notification rows (mirrors the news prune,
#: v89 / 796aa152: the table grows forever without one — every publish
#: stores a row — and the dedupe scan walks the whole history).
#: Owner's call 2026-11-18: 60 days (was 90, matching the news prune).
NOTIF_RETENTION_DAYS = 60.0

#: opportunistic prune cadence, seconds.  The gate lives at module
#: scope, not on the instance: Notifier instances are ephemeral —
#: call sites build a fresh ``Notifier(context)`` per publish — so an
#: instance clock would never throttle and every publish would pay a
#: prune attempt.  One process-wide monotonic clock prunes at most
#: once an hour across all instances in the process.
_NOTIF_PRUNE_INTERVAL_S = 3600.0
_LAST_PRUNE_NOTIFICATIONS_MONO = 0.0

#: per-channel attempt states recorded in ``notification_deliveries`` —
#: one row per owner target per delivery pass, so ``/notify`` can show
#: *why* a send didn't land instead of a bare "failed".
ATTEMPT_SENT = "sent"
ATTEMPT_FAILED = "failed"
ATTEMPT_SKIPPED = "skipped"   # target resolved but not attempted
                              # (platform not running, unresolvable entry)


class DeliveryOutcome:
    """Result of one delivery pass over the resolved owner targets.

    ``attempts`` is one dict per target — ``platform``, ``chat_id``,
    ``source`` (raw config entry), ``note`` (how the platform was
    resolved), ``state`` (sent/failed/skipped), ``message_id`` on
    success, ``error`` on failure/skip, ``attempted_at``.  Truthy when
    at least one channel was reached, so existing ``if outcome:``
    call sites keep working.
    """

    def __init__(self, attempts: list[dict[str, Any]] | None = None) -> None:
        self.attempts: list[dict[str, Any]] = list(attempts or [])
        #: Exactly-once ledger verdict (wave 17): the event was already
        #: delivered (or is in flight) on another surface/path — this
        #: pass correctly sent nothing.  ``delivered_surface`` names
        #: the winner when known.  ``actual_failures`` counts real
        #: send failures (preferred + the one failover), so fallbacks
        #: never become a third copy.
        self.suppressed_already_delivered = False
        #: Wave 86: claim lost to in-flight / delivery-unknown /
        #: queued winner — NOT delivered, NOT a failover opening.
        #: The row stays pending for reconciliation.
        self.suppressed_unknown = False
        self.delivered_surface = ""
        self.actual_failures = 0
        self.event_key = ""
        self.notification_class = ""

    @property
    def delivered(self) -> int:
        return sum(1 for a in self.attempts
                   if a.get("state") == ATTEMPT_SENT)

    @property
    def first_channel(self) -> str:
        for a in self.attempts:
            if a.get("state") == ATTEMPT_SENT:
                return str(a.get("platform") or "")
        return ""

    def __bool__(self) -> bool:
        return self.delivered > 0

    def __len__(self) -> int:
        return len(self.attempts)

    def describe_failures(self) -> str:
        parts = []
        for a in self.attempts:
            if a.get("state") == ATTEMPT_SENT:
                continue
            where = (f"{a.get('platform') or '?'}:{a.get('chat_id') or '?'}"
                     if a.get("platform") else f"entry {a.get('source')!r}")
            reason = a.get("error") or a.get("state")
            parts.append(f"{where} {a.get('state')} ({reason})")
        return "; ".join(parts)

#: Delivery retry policy — exponential backoff with jitter, the standard
#: shape for transient delivery failures (AWS Architecture Blog,
#: "Exponential Backoff And Jitter").  ``attempt`` is 1-based:
#: 60s, 120s, 240s, … capped at 6h.  After
#: :data:`DELIVERY_MAX_ATTEMPTS` failed attempts the row is dead-lettered
#: (``delivery_state = "dead"``) instead of retried forever — a dead
#: channel must page once, not spin the queue for weeks.
#: Registered cap (slice 27); 0 = retry forever, never dead-letter
#: (the ``retry_count < ?`` SQL gate is omitted at 0 — ``< 0``
#: would match no rows at all).
DELIVERY_MAX_ATTEMPTS = register_cap(
    "NM_AGENTS_NOTIFIER_DELIVERY_MAX_ATTEMPTS",
    8,
    area="agents",
    what="most failed delivery attempts before a notification is dead-lettered (0 = unlimited)",
    protective=True,
)
DELIVERY_BACKOFF_BASE_SECONDS = 60.0
DELIVERY_BACKOFF_CAP_SECONDS = 6 * 3600.0


def delivery_backoff(attempt: int) -> float:
    """Seconds to wait before redelivery attempt ``attempt`` (1-based)."""
    attempt = max(1, int(attempt))
    backoff = DELIVERY_BACKOFF_BASE_SECONDS * (2.0 ** (attempt - 1))
    backoff = min(backoff, DELIVERY_BACKOFF_CAP_SECONDS)
    # full jitter, capped: spreads clustered retries without the wait
    # drifting far from the schedule.
    return backoff + random.uniform(0.0, min(30.0, backoff * 0.25))


#: env kill-switch for the Termux system-notification fallback.
#: Default on — on Termux an Android notification is the last-resort
#: channel when no chat adapter is live in the session.
TERMUX_NOTIFY_ENV = "NM_TERMUX_NOTIFY"

_termux_notify_bin: str | bool | None = None  # cached shutil.which result

#: kinds exempt from Notifier-level quiet hours.  ``briefing`` is a
#: scheduled send the owner explicitly asked for at a chosen time (like an
#: alarm); ``watcher`` alerts carry their own per-watcher quiet-hours
#: logic in the alerting pipeline (watchers.py) — holding them twice
#: would delay urgent hits for no reason.
QUIET_HOURS_EXEMPT = ("briefing", "watcher")

#: A push kind that IS an adaptive kind earns its strip even when
#: the publisher passed no explicit output_kind (see _deliver).
#: Motivation and the pulse both publish by kind alone.
#: Wide rollout (feat/inline-buttons-wide): EVERY producer kind
#: maps to an adaptive kind, so no push is buttonless by default.
#: Kinds not listed here (e.g. "internal", and the scheduler's
#: "message" kind — a raw chat message, not an alert screen) keep
#: the old behaviour — explicit no buttons — so internal
#: forwarding never gains a strip it did not ask for. "job" is
#: the scheduler's push kind and rides the scheduled strip (job
#: derived from the title, same as "schedule" below). The map
#: below is the full producer-kind census (Dec 2026 audit): every
#: other kind that reaches ``Notifier.publish`` is listed, mapped
#: to the adaptive family its buttons belong to.
_KIND_OUTPUT_KINDS = {
    "motivation": "motivation",
    "pulse": "pulse",
    "briefing": "briefing",
    "watcher": "watcher",
    "mission": "mission",
    "missions": "mission",
    "finance": "finance",
    "price_alert": "finance",
    "finance_digest": "finance",
    "health": "health",
    "health-drift": "health",
    "research": "research",
    "paper_feed": "research",
    "trading": "trading",
    "marketdesk": "trading",
    "betdesk": "trading",
    "pumpdesk": "trading",
    "system": "system",
    "partner": "partner",
    "media": "media",
    "novel": "media",
    "wisdom-practice": "media",
    "offer_change": "media",
    "job": "scheduled",
    "schedule": "scheduled",
    "monitor": "monitor",
    "task": "task",
    "workflow": "workflow",
    "trial": "system",
    "update": "update",
    "game": "game",
    "arena_researcher": "game",
    "browser-takeover": "system",
    "digest": "briefing",
    "news": "briefing",
    "weekly_review": "partner",
    "breach_watch": "system",
    "swarm-board": "system",
    "training": "system",
    "immune": "system",
    "av_sweep": "system",
    "offline-sync": "system",
    "visual_idle": "system",
    "render": "system",
    "watchtower": "system",
    "flight_track": "travel",
    "airports_refresh": "travel",
    # Long tail, mapped by family (no per-item command exists for
    # these — the family strip is the honest next step, never a
    # fabricated per-item button):
    #   price_history — a retail price-watch tick fired; no chat
    #     command opens a product (the only /shop is the game).
    #   backup / inbox / delegation / geofence / ops / triage /
    #     trigger / captcha — system/automation events; Status +
    #     Jobs is the family's next step.
    #   presence_watch — a contact fired a presence episode; no
    #     per-contact status verb exists (/presence status is bare).
    #   commitment — a due-commitment nudge; the family strip lives
    #     on its own kind below (commitments due + status).
    #   upgrade_proposal — a filed/decided upgrade ticket; the
    #     per-proposal strip lives on its own kind below.
    "price_history": "system",
    "backup": "system",
    "inbox": "system",
    "delegation": "system",
    "geofence": "system",
    "ops": "system",
    "presence_watch": "system",
    "triage": "system",
    "trigger": "system",
    "captcha": "system",
    "commitment": "commitment",
    "upgrade_proposal": "proposal",
}


def _derive_push_meta(kind: str, output_kind: str, title: str,
                      body: str = "") -> dict[str, Any] | None:
    """Derive a button payload from the displayed push when the
    publisher passed no ``output_meta`` — the title/body IS the
    content, so the buttons come from it, never from a guess.

    Only kinds whose displayed text names the item are derived
    here; everything else threads its meta at the publish site
    (watcher id, mission id, briefing id, workflow id, novel
    slug, desk symbols), where the object is in hand. A derivation
    that cannot name the item returns None — the family strip
    answers instead of a fabricated button. Never raises.
    """
    try:
        import re as _re

        title = str(title or "")
        if kind == "price_alert" and output_kind == "finance":
            # Title is "🔔 {alert.describe()}": "BTC above 90,000",
            # "BTC→NGN crosses 1,500", "food budget hits 80%".
            # The first token names the target; only an uppercase
            # asset code earns asset buttons — a lowercase budget
            # category ("food") is not a symbol.
            stripped = _re.sub(r"^[^\w]+", "", title.strip())
            first = stripped.split(None, 1)[0] if stripped else ""
            # The token as displayed: only an already-uppercase asset
            # code earns asset buttons. Uppercasing here would turn
            # a lowercase budget category ("food") into a fake
            # symbol ("FOOD") — the case IS the signal.
            symbol = first.split("→", 1)[0].strip()
            lowered = title.lower()
            if "budget" in lowered:
                alert_kind = "budget_pct"
            elif "due within" in lowered or " due " in lowered:
                alert_kind = "bill_due"
            elif "moves" in lowered:
                alert_kind = "pct_change"
            elif "crosses" in lowered:
                alert_kind = "fx_rate"
            elif "above" in lowered:
                alert_kind = "price_above"
            elif "below" in lowered:
                alert_kind = "price_below"
            else:
                alert_kind = ""
            if symbol and _re.fullmatch(r"[A-Z0-9]{2,12}", symbol):
                return {"symbol": symbol, "alert_kind": alert_kind}
            return {"alert_kind": alert_kind} if alert_kind else None
        if kind == "research" and output_kind == "research":
            # "research (tech/devon) score 0.82: <topic>".
            m = _re.search(r"score\s+[\d.]+:\s*(.+?)\s*$", title)
            if m and m.group(1).strip():
                return {"topic": m.group(1).strip()[:60]}
            return None
        if kind == "arena_researcher":
            return {"game": "arena"}
        if kind == "health-drift" and output_kind == "health":
            # "• your last 3 nights averaged 5.8h sleep …" /
            # "• mood has averaged 2.1/5 …" / "• your recovery
            # signal (HRV) is running …" / "• movement is way down
            # …" — the first signal line names the headline metric,
            # so a redelivered row (stored before the publisher
            # threaded its meta) still opens that metric. The detail
            # words are the drift organ's own, stable across runs.
            for line in str(body or "").splitlines():
                low = line.lower()
                if "sleep" in low:
                    return {"metric": "sleep_debt"}
                if "mood" in low:
                    return {"metric": "mood_drop"}
                if "hrv" in low:
                    return {"metric": "hrv_decline"}
                if "movement" in low:
                    return {"metric": "activity_drop"}
            return None
        return None
    except Exception:  # noqa: BLE001 - derivation never breaks delivery
        return None


def _partner(context: Any) -> Any | None:
    return getattr(getattr(context, "settings", None), "partner", None)


def _in_quiet_hours_now(context: Any, now: float | None = None) -> bool:
    """True when ``now`` falls in the partner's proactive quiet window."""
    partner = _partner(context)
    if partner is None:
        return False
    try:
        start = int(getattr(partner, "quiet_start", 22) or 0)
        end = int(getattr(partner, "quiet_end", 8) or 0)
    except (TypeError, ValueError):
        return False
    if start == end:
        return False
    # owner's timezone, same resolution order as the briefing
    tzname = None
    settings = getattr(context, "settings", None)
    for attr in ("timezone", "tz", "owner_timezone"):
        tzname = getattr(settings, attr, None) if settings else None
        if tzname:
            break
    if not tzname and partner is not None:
        for attr in ("timezone", "tz"):
            tzname = getattr(partner, attr, None)
            if tzname:
                break
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(str(tzname)) if tzname else None
        hour = datetime.now(tz).hour if tz else datetime.now().hour
    except Exception as exc:  # noqa: BLE001 - tz data missing -> wall clock
        record_failure("notifier._in_quiet_hours_now.tz", exc)
        from datetime import datetime
        hour = (datetime.fromtimestamp(now).hour if now
                else datetime.now().hour)
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def proactive_gate(context: Any, kind: str) -> str | None:
    """Decide whether a proactive ``kind`` may send right now.

    Returns ``None`` when sending is allowed, otherwise a
    ``delivery_state`` explaining the hold (``"disabled"`` /
    ``"held-quiet-hours"``).  ``critical`` sends bypass the gate in
    ``publish`` — this helper only encodes the non-critical policy.
    """
    setting = PROACTIVE_KIND_SETTINGS.get(kind)
    if setting is None:
        return None  # not a proactive kind — historical behavior
    partner = _partner(context)
    if partner is None:
        return None  # no settings -> defaults allow (offline tests, CLI)
    if not bool(getattr(partner, "proactive_enabled", True)):
        return STATE_DISABLED
    if not bool(getattr(partner, setting, True)):
        return STATE_DISABLED
    if kind not in QUIET_HOURS_EXEMPT and _in_quiet_hours_now(context):
        return STATE_HELD_QUIET
    return None


def _insert_before_stamp(text: str, line: str) -> str:
    """Append ``line`` to ``text`` keeping a trailing stamp last.

    The stamp is the footer (owner law): a policy line appended
    AFTER it breaks apply_stamp's idempotence — the text no longer
    closes with the stamp, so delivery appends a second one (the
    2026-11-11 double-stamp: the failure alert carried "Powered by
    peacethefirst" twice).  Insert before the stamp when one closes
    the text, else append plainly.
    """
    from ..social.chat.typography import (
        DEFAULT_STAMP_TEXT,
        STAMP_HTML,
        STAMP_HTML_LEGACY,
        STAMP_TEXT_STYLED,
    )

    body = str(text or "")
    tail = body.rstrip()
    # Wave 28: the styled face forms too — a Doc footer carries
    # STAMP_TEXT_STYLED, which this list missed, so the policy line
    # landed after the stamp and delivery stamped a second time.
    for form in (STAMP_HTML, STAMP_HTML_LEGACY,
                 f"_{STAMP_TEXT_STYLED}_", STAMP_TEXT_STYLED,
                 f"_{DEFAULT_STAMP_TEXT}_",
                 DEFAULT_STAMP_TEXT):
        if tail == form or tail.endswith("\n" + form):
            head = tail[: -len(form)].rstrip("\n")
            return f"{head}\n{line}\n{form}" if head else f"{line}\n{form}"
    return f"{body}\n{line}" if body else line


class Notifier:
    def __init__(self, context: Any, gateway: Any = None) -> None:
        self.context = context
        self.db = getattr(context, "db", None)
        self.settings = getattr(context, "settings", None)
        #: live gateway when one exists; resolved from the context when not
        #: passed explicitly (the runtime keeps it in context.extras).
        #: None in CLI contexts (delivery = persist only).
        self.gateway = gateway if gateway is not None else resolve_gateway(context)
        #: Doc 15 — the candidate + mandatory-decision machinery:
        #: every publish builds a ReportCandidate, is decided exactly
        #: once (Pass 2's reportability gate), and journals both
        #: beside the delivery path (see .report_candidate /
        #: .alert_policy).  Setting this False per-instance disables
        #: the machinery wholesale — no candidate, no gate, the
        #: historical hinted-only policy path: the rollback shape.
        self.observe_candidates = True

    #: identical (kind, title) within this window collapses to one alert
    DEDUPE_WINDOW_SECONDS = 600.0

    def _ledger(self) -> Any:
        """The shared exactly-once ledger for this context's database
        (scoped process-shared memory ledger when there is no
        database, so ephemeral Notifier instances of the same
        context/home still dedupe against each other — and never
        against another tenant's).
        """
        from ..social.chat.notification_ledger import (
            notification_ledger_for,
        )

        if self.db is not None:
            return notification_ledger_for(self.db)
        home = getattr(self.settings, "home_path", None) \
            if self.settings else None
        scope = (f"home:{home}" if home
                 else f"context:{id(self.context)}")
        return notification_ledger_for(None, scope=scope)

    def _notification_person(self, person_id: str = "") -> str:
        """The person an event is delivered to exactly once.  Explicit
        ``person_id`` wins; otherwise the owner (first configured
        owner sender id, else the literal ``owner`` scope — one owner,
        one copy, whatever surface wins)."""
        if str(person_id or "").strip():
            return str(person_id).strip()
        partner = getattr(self.settings, "partner", None) \
            if self.settings else None
        raw = str(getattr(partner, "owner_sender_ids", "") or "")
        for part in raw.split(","):
            if part.strip():
                return part.strip()
        gw_ids = getattr(self.gateway, "owner_sender_ids", None) or ()
        for value in gw_ids:
            if str(value).strip():
                return str(value).strip()
        return "owner"

    def _termux_once(self, title: str, body: str, *, person: str,
                     event_key: str,
                     notification_class: str) -> tuple[bool, Any]:
        """Termux fallback under the same exactly-once claim: it is a
        surface like any other, never a bonus copy after another
        surface already delivered (or already exhausted its failover).
        Returns ``(delivered, claim)`` so callers can tell suppression
        (person already has it) from failure."""
        if not self.termux_fallback_available():
            # Not a real surface here — never consume the claim (or
            # the one failover) on a fallback that cannot fire.
            from ..social.chat.notification_ledger import ClaimResult

            return False, ClaimResult(
                claimed=False, reason="termux_unavailable",
                event_key=event_key, person_key=person)
        ledger = self._ledger()
        claim = ledger.claim(
            person=person, event_key=event_key,
            notification_class=notification_class, surface="termux",
            chat_key="termux:system")
        if not claim.claimed:
            _log.info("notifier: termux fallback suppressed — %s "
                      "(winner: %s)", claim.reason, claim.surface or "?")
            return False, claim
        if self._termux_fallback(title, body):
            ledger.mark_delivered(claim, surface="termux")
            return True, claim
        ledger.mark_failed(claim, error="termux fallback failed")
        return False, claim

    # ── core ─────────────────────────────────────────────────────────────────
    def publish(
        self,
        kind: str,
        title: str = "",
        body: str = "",
        *,
        force: bool = False,
        critical: bool = False,
        channels: list[str] | None = None,
        proactive_check: bool = True,
        needs_brain: bool = False,
        output_kind: str | None = None,
        output_meta: dict[str, Any] | None = None,
        alert_subject: str = "",
        alert_hints: Any = None,
        doc: Any = None,
        event_id: str = "",
        person_id: str = "",
        notification_class: str = "",
        surface_preferences: Any = None,
    ) -> dict[str, Any]:
        """Persist an alert and best-effort deliver it. Never raises.

        ``critical`` bypasses the feature flag and the proactive gates:
        build failures and security-relevant events must get through even
        when the owner has the notifier muted.  It does NOT bypass dedupe
        — the same critical alert re-firing inside the dedupe window is
        spam, not signal.  ``force`` bypasses dedupe and the ``notifier``
        feature flag, but still respects the proactive master/kind
        switches — an explicit "don't push to me" always wins.

        ``channels`` optionally restricts delivery to a subset of the
        owner's platforms (e.g. ``["telegram"]``); ``None`` (default)
        delivers to every live owner channel, preserving the historical
        behavior for all existing callers.

        ``proactive_check`` (default on) applies the proactive gate to
        proactive kinds (``briefing``, ``watcher``): the master
        ``proactive_enabled`` switch, the per-kind toggle, and quiet
        hours.  A held send is still stored — with ``delivery_state``
        ``"disabled"`` / ``"held-quiet-hours"`` — so the owner can see
        what didn't go out and why.

        ``needs_brain`` (braindispatch F4): the body is a
        brain-composed piece, so delivery consults the brain too —
        when a router exists but no real model is up, the publish
        is held with ``delivery_state`` ``"held-brain-degraded"``
        (visible on ``/notify``, never redelivered stale) instead
        of sending brain-composed words while the brain is down.
        No-router contexts pass through — the compose-time gate
        already ruled there.  Deterministic text passes
        ``needs_brain=False`` (the default) and is never held by
        this consult.

        Focus gate (audit R3-55): a publish that would otherwise page
        now is held when a focus session is in progress and the
        interruption policy (``focus.interruption.should_interrupt``
        over ``autonomy.interruption.assess_worth``) says it is not
        worth interrupting for — stored with ``delivery_state``
        ``"held-focus"`` (or ``"logged"`` when the policy says drop),
        visible on ``/notify``, never redelivered stale.  Escalated
        pages (failure / actionable / recurrence) and ``critical``
        publishes still interrupt; with no session the gate is a
        no-op.

        ``output_kind`` / ``output_meta`` describe the output being
        pushed (e.g. ``"scheduled"`` + ``{"job": "memory-consolidation"}``)
        so delivery attaches ADAPTIVE buttons about that output. A push
        has no triggering command, so without these it gets NO buttons
        (explicit empty) — never stale Retry/Expand/Next inherited
        from an old command.

        ``alert_hints`` (Pass 7, :class:`~.alert_policy.AlertHints` or
        a plain dict) classifies an *unsolicited* alert for the ONE
        paging policy (:mod:`.alert_policy`): the decision may keep
        the alert out of the owner's chat entirely — DIGEST (stored,
        read batched on ``/notify``) or LOG (stored silently) — or
        PAGE it as today.  A recurrence page bypasses dedupe (the
        repeat IS the signal); failure/actionable pages keep dedupe.
        Every decided page carries the policy's decision line in its
        body, stating what escalated and naming the subject.

        ``doc`` (Formatting Pass F2) is a
        :class:`~nomorals.social.chat.present.Doc` the producer built
        instead of strings: the stored title/body derive from it
        (title ← ``doc.title`` when no title is given; body ← its
        canonical dialect body), so dedupe, ``/notify``, the Termux
        fallback and redelivery treat it exactly like a string alert,
        while delivery renders it per target platform through the
        presentation layer — HTML + explicit parse mode on the
        Telegram family, the native dialect elsewhere — with the
        Doc's own actions as its buttons.  Since F7 the row also
        stores the Doc's serialized form (``doc_json``, migration
        88), so redelivery reconstructs the Doc and re-renders it
        per platform WITH its structure; rows written before F7
        (NULL ``doc_json``) redeliver through the string path,
        formatted by the gateway like any dialect body.  A non-Doc
        ``doc`` is a producer bug: logged and ignored, never a lost
        alert.

        Doc 15 Pass 2 (the mandatory decision): every publish builds
        a :class:`~.report_candidate.ReportCandidate` from the call
        and is decided exactly once — hinted publishes through the
        historical hints classification, unhinted ones through the
        reportability gate on the candidate's own evidence — and the
        decision is journaled on the candidate's row
        (``candidate_journal()`` / ``decision_journal()``), hinted or
        not.  The gate suppresses unchanged ticks outright (no row,
        no push), dedupes semantic replays on their identity (never
        on a reworded title), holds materially-gapped fact claims to
        the digest tier with the gaps named, and passes bare legacy
        notices through with their gaps on record
        (RULE-LEGACY-PASSTHROUGH — the pass-7 pin).  Omitting hints
        no longer bypasses the decision.  Disable the whole
        machinery per-instance with ``observe_candidates = False``.

        Doc 15 Pass 3: the decision also records its routing
        (audience + channel policy) on the candidate's journal row,
        and every terminal outcome of this publish — sent, failed,
        pending, held, digested, muted, suppressed, deduped — is
        acked onto that same row (``AlertPolicy.record_delivery``),
        so the record an inspection reads is decision → routing →
        delivery ack, with release-time freshness verdicts appended
        later by :meth:`redeliver` / the digest fold.  A publish
        whose decision machinery failed (or is disabled) stores its
        row exactly as before and simply has no ack — the bound is
        named, never papered over.

        Exactly-once (wave 17): ``event_id`` is the producer's
        canonical event identity — the same claim/mining/pulse event
        fired from any path or process delivers ONCE to ``person_id``
        (default: the owner) on the owner's preferred surface for
        ``notification_class`` (derived from kind/title when omitted;
        ``surface_preferences`` overrides the per-class ranking).
        Without ``event_id``, identity is a content fingerprint
        inside the dedupe window.  A suppressed duplicate returns
        ``deduped=True`` with ``delivery_state="deduped"`` — the
        person already has it; that is success, not failure.
        """
        # Retention first: the table grows forever without this (every
        # publish stores a row), and the dedupe scan below walks the
        # whole history.  Opportunistic, hourly, never raises — a
        # failed prune never stops the publish.
        self._maybe_prune_notifications()
        doc_json = ""
        if doc is not None:
            from ..social.chat.present import Doc as _Doc
            from ..social.chat.present import body_text as _doc_body

            if isinstance(doc, _Doc):
                if not title:
                    title = doc.title
                if not body:
                    body = _doc_body(doc)
            else:
                _log.warning("notifier: publish(doc=...) got a non-Doc "
                             "%s — ignoring it, delivering strings",
                             type(doc).__name__)
                doc = None
            if doc is not None:
                doc_json = self._serialize_doc(doc)
        # Exactly-once identity (wave 17), computed from the
        # producer's original content — before any decision line is
        # appended — so the same event fired by another path/process
        # (which never sees the annotation) resolves to the same
        # ledger row.  ``force`` without a canonical event id keeps
        # its historical meaning (explicit resend bypasses dedupe);
        # a canonical event id is exactly-once even when forced.
        from ..social.chat.notification_ledger import (
            canonical_event_key as _canonical_event_key,
        )
        from ..social.chat.notification_ledger import (
            classify_notification as _classify_notification,
        )

        _notif_class = _classify_notification(
            kind, title, body, output_kind=output_kind,
            explicit=notification_class)
        _person = self._notification_person(person_id)
        _event_key = _canonical_event_key(
            event_id=event_id, notification_class=_notif_class,
            title=title, body=body)
        if force and not str(event_id or "").strip():
            _event_key = f"{_event_key}:force:{new_id()}"
        _surface_prefs = surface_preferences
        if _surface_prefs is None:
            _partner_cfg = getattr(self.settings, "partner", None) \
                if self.settings else None
            _surface_prefs = (
                getattr(_partner_cfg, "notification_surface_preferences",
                        None)
                or getattr(_partner_cfg, "notification_surfaces", None))
        decision = None
        if self.db is not None and self.observe_candidates:
            # The mandatory decision (Doc 15 P2): the candidate is
            # built from the producer's original call — before the
            # decision line may be appended to the body — decided
            # exactly once, and journaled whatever the delivery
            # outcome turns out to be.
            decision = self._decide_publish(
                kind=kind, title=title, body=body, force=force,
                critical=critical, channels=channels,
                alert_subject=alert_subject, alert_hints=alert_hints,
                output_kind=output_kind, output_meta=output_meta)
        elif alert_hints is not None and self.db is not None:
            # Candidate machinery disabled per-instance: the
            # historical hinted-only policy path — no candidate
            # journal, no gate.  The semantic identity is still
            # derived (purely, nothing journaled): it is the
            # exactly-once ledger key, and re-keying the same
            # event to a content fingerprint just because the
            # machinery is toggled off would deliver it twice.
            from .alert_policy import (
                AlertHints,
                AlertPolicy,
                candidate_identity,
            )

            hints = AlertHints.coerce(alert_hints)
            if hints is not None:
                decision = AlertPolicy.from_context(self.context).decide(
                    self.db, kind=kind, subject=alert_subject, hints=hints)
                try:
                    from .report_candidate import (
                        build_legacy_candidate,
                        caller_module,
                    )

                    _candidate = build_legacy_candidate(
                        kind=kind, title=title, body=body,
                        force=force, critical=critical,
                        channels=channels,
                        alert_subject=alert_subject,
                        alert_hints=alert_hints,
                        output_kind=output_kind,
                        output_meta=output_meta,
                        producer=caller_module())
                    decision.identity = candidate_identity(
                        _candidate, hints)
                    decision.dedupe_mode = (
                        "semantic" if decision.identity
                        else "legacy-fallback")
                except Exception as exc:  # noqa: BLE001 - never lose it
                    record_failure(
                        "notifier.legacy_identity", exc)
        if decision is not None:
            from .alert_policy import TIER_DIGEST, TIER_LOG

            if decision.suppressed:
                # RULE-TICK: the suppression is journaled in the
                # decision record above; no notification row (a
                # /notify surface flooded with ticks is the failure
                # this pass exists to end), no push.
                self._ack_decision(decision, "suppressed",
                                   detail=decision.reason)
                return {"id": "", "kind": kind, "title": title,
                        "delivered": False, "suppressed": True,
                        "tier": decision.tier,
                        "tier_reason": decision.reason,
                        "subject": decision.subject}
            if decision.deduped:
                # RULE-DEDUP-SEMANTIC: the same event — reworded or
                # not — already paged under this identity.
                self._ack_decision(decision, "deduped",
                                   detail=decision.reason)
                return {"id": "", "kind": kind, "title": title,
                        "delivered": False, "deduped": True,
                        "delivery_state": STATE_DEDUPED,
                        "tier": decision.tier,
                        "tier_reason": decision.reason,
                        "subject": decision.subject,
                        "identity": decision.identity}
            if decision.tier in (TIER_LOG, TIER_DIGEST):
                state = (STATE_LOGGED if decision.tier == TIER_LOG
                         else STATE_DIGEST)
                result = self._store(kind, title, body, delivered=0,
                                     delivery_state=state,
                                     doc_json=doc_json,
                                     event_key=_event_key,
                                     person_key=_person,
                                     notification_class=_notif_class)
                result["attempts"] = []
                result["tier"] = decision.tier
                result["tier_reason"] = decision.reason
                result["subject"] = decision.subject
                if decision.material_gaps:
                    result["material_gaps"] = list(decision.material_gaps)
                self._ack_decision(decision, state,
                                   nid=str(result.get("id") or ""),
                                   detail=decision.reason)
                return result
            # TIER_PAGE: deliver as today.  Only a recurrence
            # page forces past dedupe (the repeat IS the signal);
            # failure/actionable pages keep dedupe, so a
            # persisting failure re-pages on the dedupe cadence
            # rather than once per tick.
            if decision.force:
                force = True
            if decision.annotate:
                _line = decision.body_line()
                # Stamp-last: the policy line rides BEFORE a trailing
                # stamp, never after it — appending after the stamp
                # makes delivery stamp the text a second time.
                body = _insert_before_stamp(body, _line)
                if doc is not None:
                    # The Doc render is what the owner reads — the
                    # escalation line rides its footer too.
                    from dataclasses import replace as _dc_replace

                    doc = _dc_replace(
                        doc, footer=_insert_before_stamp(
                            doc.footer or "", _line))
                    # the stored form must be the Doc actually
                    # delivered (decision line included)
                    doc_json = self._serialize_doc(doc)
        # Semantic identity IS the exactly-once identity (wave 23):
        # the content-fingerprint event key collapsed two different
        # subjects sharing a title/body ("Render completed" x2) in
        # the wave-17 ledger, undoing the semantic dedup decision.
        # An explicit producer event_id still wins; an explicit
        # force-resend (not a decision recurrence) still bypasses.
        if (not str(event_id or "").strip()
                and decision is not None and decision.identity
                and not (force and not decision.force)):
            _event_key = _canonical_event_key(
                event_id=f"semantic:{decision.identity}",
                notification_class=_notif_class)
        if self.db is not None:
            # DEDUPE CHOKE POINT — every proactive send funnels through
            # here, including critical ones.  A publish carrying a
            # semantic identity was already adjudicated by the
            # mandatory decision (RULE-DEDUP-SEMANTIC): the legacy
            # test must not collapse two different operations that
            # share a title, so the same (kind, title) inside the
            # window collapses to one alert only as the FALLBACK for
            # identity-less publishes — a re-firing urgent alert is
            # spam, not signal.  ``force`` is the only escape hatch
            # (explicit owner/manual sends).
            if decision is not None and decision.identity:
                pass  # semantic dedupe already adjudicated above
            elif not force and self._is_duplicate(kind, title):
                # same alert already went out in the window — skip, don't re-spam
                self._ack_decision(
                    decision, "deduped",
                    detail="legacy (kind, title) dedupe — the same "
                           "alert already went out in the window")
                return {"id": "", "kind": kind, "title": title,
                        "delivered": False, "deduped": True,
                        "delivery_state": STATE_DEDUPED}
            if critical:
                pass  # critical skips the feature flag + proactive gates
            else:
                from .features import feature_enabled

                if not force and not feature_enabled(self.context, "notifier"):
                    # still record it — the owner can read the queue with /notify
                    result = self._store(kind, title, body, delivered=0,
                                         delivery_state=STATE_MUTED,
                                         doc_json=doc_json,
                                         event_key=_event_key,
                                         person_key=_person,
                                         notification_class=_notif_class)
                    result["attempts"] = []
                    self._ack_decision(
                        decision, STATE_MUTED,
                        nid=str(result.get("id") or ""),
                        detail="notifier feature flag off")
                    return result
                if proactive_check:
                    gate = proactive_gate(self.context, kind)
                    if gate is not None:
                        result = self._store(kind, title, body, delivered=0,
                                             delivery_state=gate,
                                             doc_json=doc_json,
                                             event_key=_event_key,
                                             person_key=_person,
                                             notification_class=_notif_class)
                        result["attempts"] = []
                        self._ack_decision(
                            decision, gate,
                            nid=str(result.get("id") or ""),
                            detail="proactive gate hold at publish")
                        return result
                    # Competence gate (brain_gate): a proactive push
                    # is an unsolicited send to the owner's own chats.
                    # While the brain is degraded — no model rung
                    # answering — it is held like a held reply, not
                    # sent as the owner on a personal surface.  The
                    # row is stored with its reason, visible on
                    # /notify, and never redelivered stale; critical
                    # sends never reach this block (they bypass the
                    # proactive gates above by design).
                    if kind in PROACTIVE_KIND_SETTINGS:
                        brain_gate = resolve_brain_gate(self.context)
                        if brain_gate is not None and brain_gate.hold_unsolicited(
                                platform="notifier",
                                chat_key=f"proactive:{kind}",
                                note="proactive push", personal=True):
                            result = self._store(
                                kind, title, body, delivered=0,
                                delivery_state=STATE_HELD_BRAIN,
                                doc_json=doc_json,
                                event_key=_event_key,
                                person_key=_person,
                                notification_class=_notif_class)
                            result["attempts"] = []
                            self._ack_decision(
                                decision, STATE_HELD_BRAIN,
                                nid=str(result.get("id") or ""),
                                detail="brain competence gate hold")
                            return result
                    # Needs-brain delivery consult (braindispatch F4):
                    # a brain-composed piece is held at delivery when
                    # a router exists but no real model is up — the
                    # compose-time gate may have cleared while the
                    # model was up.  No-router contexts pass through:
                    # the compose-time gate already ruled there, and
                    # a held row is never redelivered stale.
                    if needs_brain:
                        from .partner.brain_dispatch import brain_available

                        router = getattr(self.context, "router", None)
                        if router is not None \
                                and not brain_available(self.context):
                            result = self._store(
                                kind, title, body, delivered=0,
                                delivery_state=STATE_HELD_BRAIN,
                                doc_json=doc_json,
                                event_key=_event_key,
                                person_key=_person,
                                notification_class=_notif_class)
                            result["attempts"] = []
                            self._ack_decision(
                                decision, STATE_HELD_BRAIN,
                                nid=str(result.get("id") or ""),
                                detail="brain competence gate hold "
                                       "(needs-brain publish, "
                                       "no model up)")
                            return result
            # Focus gate (audit R3-55): a page that would otherwise
            # go out now is held when a focus session is in progress
            # and the interruption policy says it is not worth
            # interrupting for.  Only critical bypasses it — the
            # same precedent as the quiet-hours gate above (force
            # does not bypass quiet hours, so it does not bypass
            # focus either).  The gate itself is a no-op with no
            # session, no home path, or any failure inside it.
            if not critical:
                held = self._focus_gate(
                    kind, title, body, decision=decision,
                    alert_hints=alert_hints, doc_json=doc_json,
                    event_key=_event_key,
                    person_key=_person,
                    notification_class=_notif_class)
                if held is not None:
                    return held
        nid = new_id()
        if self.gateway is None:
            # no chat gateway at all — still try the Termux system
            # notification before parking the alert as pending.  Under
            # the exactly-once claim: another process/path may already
            # have delivered this event on a chat surface.
            _termux_sent, _termux_claim = self._termux_once(
                title, body, person=_person, event_key=_event_key,
                notification_class=_notif_class)
            if _termux_sent:
                result = self._store(kind, title, body, delivered=1,
                                     delivery_state=STATE_SENT, channel="termux",
                                     nid=nid, doc_json=doc_json,
                                     event_key=_event_key,
                                     person_key=_person,
                                     notification_class=_notif_class)
                attempts = [self._termux_attempt(title)]
                self._record_attempts(nid, attempts)
                result["attempts"] = attempts
                result["event_key"] = _event_key
                result["notification_class"] = _notif_class
                self._ack_decision(decision, STATE_SENT, nid=nid,
                                   channel="termux")
                return result
            if _termux_claim.reason == "already_delivered":  # in-flight/unknown parks pending below, never deduped-delivered (wave 86)
                result = self._store(kind, title, body, delivered=1,
                                     delivery_state=STATE_DEDUPED,
                                     channel=_termux_claim.surface,
                                     nid=nid, doc_json=doc_json,
                                     event_key=_event_key,
                                     person_key=_person,
                                     notification_class=_notif_class)
                result["attempts"] = []
                result["deduped"] = True
                result["event_key"] = _event_key
                result["notification_class"] = _notif_class
                self._ack_decision(decision, STATE_DEDUPED, nid=nid,
                                   channel=_termux_claim.surface,
                                   detail="already delivered exactly once "
                                          "on another surface")
                return result
            # next_retry_at = 0: the first redelivery attempt is due
            # immediately (a hot-starting platform should drain the queue
            # at once); backoff engages after an attempt actually fails.
            result = self._store(kind, title, body, delivered=0,
                                 delivery_state=STATE_PENDING, nid=nid,
                                 doc_json=doc_json,
                                 event_key=_event_key,
                                 person_key=_person,
                                 notification_class=_notif_class)
            result["attempts"] = []
            self._ack_decision(decision, STATE_PENDING, nid=nid,
                               detail="no live gateway — parked for "
                                      "redelivery")
            return result
        outcome = self._deliver(
            kind, title, body, channels=channels,
            output_kind=output_kind, output_meta=output_meta, doc=doc,
            person=_person, event_key=_event_key,
            notification_class=_notif_class,
            surface_preferences=_surface_prefs)
        reached = outcome.delivered
        if outcome.suppressed_already_delivered:
            # Exactly-once: another surface/path/process already
            # delivered this event to this person (or is sending it
            # now).  Suppressed is success — never a retry, never a
            # Termux bonus copy, never a second row in the chat.
            result = self._store(
                kind, title, body, delivered=1,
                delivery_state=STATE_DEDUPED,
                channel=outcome.delivered_surface, nid=nid,
                doc_json=doc_json,
                event_key=_event_key,
                person_key=_person,
                notification_class=_notif_class)
            self._record_attempts(nid, outcome.attempts)
            result["attempts"] = outcome.attempts
            result["deduped"] = True
            result["event_key"] = _event_key
            result["notification_class"] = _notif_class
            self._ack_decision(
                decision, STATE_DEDUPED, nid=nid,
                channel=outcome.delivered_surface,
                detail="already delivered exactly once on another "
                       "surface")
            return result
        if outcome.suppressed_unknown:
            # Wave 86: winner in flight / ack lost — park pending
            # under the SAME stored identity; redelivery meets
            # the ledger withholding, never a second copy, and
            # never a deduped-delivered record for a maybe-send.
            result = self._store(
                kind, title, body, delivered=0,
                delivery_state=STATE_PENDING,
                channel=outcome.delivered_surface, nid=nid,
                doc_json=doc_json,
                event_key=_event_key,
                person_key=_person,
                notification_class=_notif_class)
            self._record_attempts(nid, outcome.attempts)
            result["attempts"] = outcome.attempts
            result["delivery_unknown"] = True
            result["event_key"] = _event_key
            result["notification_class"] = _notif_class
            self._ack_decision(
                decision, STATE_PENDING, nid=nid,
                channel=outcome.delivered_surface,
                detail="delivery unconfirmed on another surface "
                       "— withheld pending reconciliation")
            return result
        if reached:
            result = self._store(kind, title, body, delivered=1,
                                 delivery_state=STATE_SENT,
                                 channel=outcome.first_channel, nid=nid,
                                 doc_json=doc_json,
                                 event_key=_event_key,
                                 person_key=_person,
                                 notification_class=_notif_class)
            self._record_attempts(nid, outcome.attempts)
            result["attempts"] = outcome.attempts
            result["event_key"] = _event_key
            result["notification_class"] = _notif_class
            self._ack_decision(decision, STATE_SENT, nid=nid,
                               channel=outcome.first_channel)
            return result
        # No owner chat channel reached in this pass (the Termux
        # reality: Discord banned the token, the Telegram user session
        # isn't connected here, …).  Last resort before parking the
        # alert: an Android system notification via termux-notification —
        # it lands in the shade of the phone running the bot.  It
        # claims through the ledger like any surface: after one real
        # chat failure it is the one failover; after preferred +
        # failover both failed it is suppressed, not a third copy.
        _termux_sent, _termux_claim = self._termux_once(
            title, body, person=_person, event_key=_event_key,
            notification_class=_notif_class)
        if _termux_sent:
            result = self._store(kind, title, body, delivered=1,
                                 delivery_state=STATE_SENT, channel="termux",
                                 nid=nid, doc_json=doc_json,
                                 event_key=_event_key,
                                 person_key=_person,
                                 notification_class=_notif_class)
            attempts = outcome.attempts + [self._termux_attempt(title)]
            self._record_attempts(nid, attempts)
            result["attempts"] = attempts
            result["event_key"] = _event_key
            result["notification_class"] = _notif_class
            self._ack_decision(decision, STATE_SENT, nid=nid,
                               channel="termux")
            return result
        if not reached:
            _log.warning("notifier: %r reached 0 chat channels%s", title,
                         (": " + outcome.describe_failures())
                         if outcome.attempts else " (no owner targets resolved)")
        state = STATE_SENT if reached else STATE_FAILED
        result = self._store(kind, title, body,
                             delivered=1 if reached else 0,
                             delivery_state=state, nid=nid,
                             doc_json=doc_json,
                             event_key=_event_key,
                             person_key=_person,
                             notification_class=_notif_class)
        self._record_attempts(nid, outcome.attempts)
        result["attempts"] = outcome.attempts
        self._ack_decision(
            decision, state, nid=nid,
            detail=("" if reached else
                    "no owner channel reached — redelivery queued"))
        return result

    def publish_doc(self, kind: str, doc: Any, **kw: Any) -> dict[str, Any]:
        """Publish a producer-built presentation Doc (Formatting F2).

        Sugar over ``publish(kind, "", "", doc=doc)``: the stored
        title/body derive from the Doc, delivery renders it per
        platform.  Every other ``publish`` keyword (``critical``,
        ``channels``, ``alert_hints``, …) passes through.
        """
        return self.publish(kind, "", "", doc=doc, **kw)

    def _decide_publish(self, *, kind: str, title: str, body: str,
                        force: bool, critical: bool,
                        channels: list[str] | None,
                        alert_subject: str, alert_hints: Any,
                        output_kind: str | None,
                        output_meta: dict[str, Any] | None) -> Any:
        """Build the ReportCandidate for one publish, take the ONE
        mandatory decision on it, and journal both (Doc 15 P2).

        Returns the :class:`~.alert_policy.AlertDecision` the
        delivery path consumes, or None when the machinery itself
        fails — the gate must never lose an alert, so the publish
        then follows the historical delivery path with the failure
        recorded.  Never raises (``publish`` never raises).  A
        candidate with missing evidence is the expected state for
        most legacy producers; the marks are the measurement the
        gate's rules read, not an error.
        """
        try:
            from .alert_policy import AlertHints, AlertPolicy
            from .report_candidate import (
                build_legacy_candidate,
                caller_module,
            )

            candidate = build_legacy_candidate(
                kind=kind, title=title, body=body, force=force,
                critical=critical, channels=channels,
                alert_subject=alert_subject, alert_hints=alert_hints,
                output_kind=output_kind, output_meta=output_meta,
                producer=caller_module())
            hints = AlertHints.coerce(alert_hints)
            decision = AlertPolicy.from_context(self.context) \
                .decide_candidate(self.db, candidate, hints=hints)
            AlertPolicy.record_candidate(
                self.db, candidate.to_dict(), decision=decision)
            return decision
        except Exception as exc:  # noqa: BLE001 - the gate never loses an alert
            record_failure("notifier.decide_publish", exc)
            return None

    def _focus_gate(self, kind: str, title: str, body: str, *,
                    decision: Any, alert_hints: Any,
                    doc_json: str = "", event_key: str = "",
                    person_key: str = "",
                    notification_class: str = "",
                    ) -> dict[str, Any] | None:
        """Focus gate (audit R3-55): consult the interruption policy
        before paging the owner during a focus session.

        Returns the stored held/logged result when the policy says
        the publish is not worth interrupting for, or ``None`` to
        deliver as decided.  A worth-it interruption delivered
        during focus is logged on the session (``timer.interrupt``)
        — the session's interruption counter had no production
        caller before this lane.

        Fail-open by design: no focus session, no home path, or any
        failure in the gate means "deliver as decided" — an alert is
        never lost because the focus check broke.  Never raises.
        """
        try:
            from ..autonomy.interruption import assess_worth
            from ..focus.interruption import should_interrupt
            from ..focus.sessions import FocusTimer
        except Exception:  # noqa: BLE001 - no policy available, deliver
            return None
        home = getattr(self.settings, "home_path", None)
        if home is None:
            return None
        try:
            timer = FocusTimer(str(Path(home) / "data" / "focus.json"))
            if timer.active() is None:
                return None
            verdict = should_interrupt(
                "", {"title": title, "kind": kind,
                     "priority": _focus_priority(
                         decision, alert_hints, critical=False),
                     "urgency": 0.5, "importance": 0.5},
                {"now": time.time()}, timer=timer, assess_fn=assess_worth)
        except Exception as exc:  # noqa: BLE001 - fail open, deliver
            _log.debug("notifier: focus gate failed, delivering as "
                       "decided: %s", exc)
            return None
        if verdict["worth_it"]:
            try:
                timer.interrupt(note=title)
            except Exception:  # noqa: BLE001 - logging never blocks
                _log.debug("notifier: focus session interrupt log "
                           "failed", exc_info=True)
            return None
        state = (STATE_HELD_FOCUS if verdict["decision"] == "defer"
                 else STATE_LOGGED)
        result = self._store(
            kind, title, body, delivered=0,
            delivery_state=state, doc_json=doc_json,
            event_key=event_key, person_key=person_key,
            notification_class=notification_class)
        result["attempts"] = []
        self._ack_decision(decision, state,
                           nid=str(result.get("id") or ""),
                           detail=verdict["reason"])
        return result

    def _ack_decision(self, decision: Any, state: str, *,
                      nid: str = "", channel: str = "",
                      detail: str = "") -> None:
        """Ack one publish's delivery outcome onto its candidate
        journal row (Doc 15 P3 — the delivery half of the decision
        record, G8's notification side).

        No-ops when there is no decision to ack against: the
        decision machinery was disabled for this instance, it
        failed (the publish then followed the historical path —
        its row simply carries no ack), or the decision came from
        the hinted-only legacy path, which journals no candidate.
        Never raises: an ack failure is recorded and the delivery
        that already happened stands.
        """
        if decision is None or self.db is None:
            return
        event_id = str(getattr(decision, "candidate_id", "") or "")
        if not event_id:
            return
        try:
            from .alert_policy import AlertPolicy

            AlertPolicy.record_delivery(
                self.db, event_id, state=state,
                notification_id=str(nid or ""), channel=channel,
                detail=detail)
        except Exception as exc:  # noqa: BLE001 - acks never break sends
            record_failure("notifier.ack_decision", exc)

    @staticmethod
    def _termux_attempt(title: str) -> dict[str, Any]:
        return {"platform": "termux", "chat_id": "", "source": "",
                "note": "last-resort system notification",
                "state": ATTEMPT_SENT, "message_id": "", "error": "",
                "attempted_at": time.time()}

    def _is_duplicate(self, kind: str, title: str) -> bool:
        """True when the same (kind, title) alerted within the dedupe window.

        Alert-policy DIGEST/LOG rows never "went out", so they do not
        count as the alert having fired — a subject whose first
        instances logged silently must still be able to page when the
        policy escalates it inside the window.  Superseded rows
        (Pass 3) never went out either, for the same reason.
        """
        try:
            cutoff = time.time() - self.DEDUPE_WINDOW_SECONDS
            row = self.db.query_one(
                "SELECT id FROM notifications WHERE kind = ? AND title = ? "
                "AND created_at > ? AND COALESCE(delivery_state, '') "
                "NOT IN (?, ?, ?)",
                (kind, title, cutoff, STATE_DIGEST, STATE_LOGGED,
                 STATE_SUPERSEDED),
            )
            return row is not None
        except Exception as exc:  # noqa: BLE001 - dedupe is best-effort
            record_failure("notifier._is_duplicate", exc)
            return False

    # ── retention prune (2026-11-18: third table of the same disease) ──
    def prune_notifications(
        self, older_than_days: float = NOTIF_RETENTION_DAYS,
    ) -> int:
        """Delete settled notification rows older than ``older_than_days``.

        Returns the number of rows deleted.  Only rows no live path
        can still deliver are dropped:

        * the four states :meth:`_due_redeliveries` reads — pending,
          failed, held-quiet-hours, held-focus — are live work and are
          NEVER pruned however old they are (the news prune's
          undelivered contract, in this table's vocabulary);
        * an unfolded DIGEST row is live work too — ``digest_unfolded``
          reads it FIFO with no age bound for the next briefing fold —
          so digest rows are dropped only once folded
          (``digest_folded_at`` set);
        * everything else is settled history after 60 days: sent,
          dead, superseded, disabled, muted, deduped, logged,
          held-brain-degraded (written once, read by no live path —
          the redelivery queue never picks it up), and pre-state-machine
          NULL/empty rows.

        Pre-F7 databases have no ``digest_folded_at`` column: the
        folded-aware DELETE raises, and the fallback treats every
        digest row as live work instead.  Never raises.
        """
        if self.db is None:
            return 0
        cutoff = time.time() - float(older_than_days) * 86400.0
        live = (STATE_PENDING, STATE_FAILED, STATE_HELD_QUIET,
                STATE_HELD_FOCUS)
        try:
            cur = self.db.execute(
                "DELETE FROM notifications WHERE created_at < ? AND ("
                "COALESCE(delivery_state, '') NOT IN (?, ?, ?, ?, ?) "
                "OR (delivery_state = ? "
                "AND COALESCE(digest_folded_at, 0) != 0))",
                (cutoff, *live, STATE_DIGEST, STATE_DIGEST),
            )
            return int(cur.rowcount or 0)
        except Exception:
            # noqa: BLE001 - pre-F7: no digest_folded_at column
            try:
                cur = self.db.execute(
                    "DELETE FROM notifications WHERE created_at < ? "
                    "AND COALESCE(delivery_state, '') "
                    "NOT IN (?, ?, ?, ?, ?)",
                    (cutoff, *live, STATE_DIGEST),
                )
                return int(cur.rowcount or 0)
            except Exception as exc:  # noqa: BLE001 - pruning is hygiene
                record_failure("notifier.prune", exc)
                return 0

    def _maybe_prune_notifications(self) -> None:
        """Opportunistic retention prune — at most once an hour, never raises.

        Hooked at the top of :meth:`publish` (which every producer
        funnels through, including ``publish_doc``): the table grows
        forever without this — every publish stores a row — and the
        dedupe scan below walks the whole history.  The clock is
        module-scoped (see ``_LAST_PRUNE_NOTIFICATIONS_MONO``):
        instances are ephemeral, so an instance clock would prune on
        every publish instead of hourly.
        """
        global _LAST_PRUNE_NOTIFICATIONS_MONO
        now_m = time.monotonic()
        if now_m - _LAST_PRUNE_NOTIFICATIONS_MONO < _NOTIF_PRUNE_INTERVAL_S:
            return
        _LAST_PRUNE_NOTIFICATIONS_MONO = now_m
        try:
            dropped = self.prune_notifications()
        except Exception:  # noqa: BLE001 - pruning is hygiene, not load-bearing
            _log.debug("notifier auto-prune failed", exc_info=True)
        else:
            if dropped:
                _log.info("notifier prune dropped %d stale rows", dropped)

    @staticmethod
    def _serialize_doc(doc: Any) -> str:
        """The stored JSON form of a publish's Doc (Formatting F7).

        Empty string when there is no Doc or serialization fails —
        the row then behaves exactly like a string row (redelivery
        through the string path).  Never raises."""
        if doc is None:
            return ""
        try:
            from ..social.chat.present import doc_to_json

            return doc_to_json(doc)
        except Exception:  # noqa: BLE001 - storage is best-effort
            _log.debug("notifier: doc serialization failed", exc_info=True)
            return ""

    def _store(self, kind: str, title: str, body: str, delivered: int,
               delivery_state: str = "", channel: str = "",
               retry_count: int = 0, next_retry_at: float = 0.0,
               nid: str | None = None,
               doc_json: str = "",
               event_key: str = "",
               person_key: str = "",
               notification_class: str = "",
               ) -> dict[str, Any]:
        nid = nid or new_id()
        # Wave 86 (breaker F3): producer identity persists
        # beside the row. Without it redelivery re-derived a
        # fingerprint identity and sent a second copy past a
        # delivery_unknown withholding. Self-migrating columns
        # (same shape as the doc_json fallback chain below).
        if self.db is not None and (event_key or person_key):
            for _col in ("event_key", "person_key",
                         "notification_class"):
                try:
                    with self.db.transaction():
                        self.db.execute(
                            "ALTER TABLE notifications "
                            f"ADD COLUMN {_col} TEXT")
                except Exception:  # noqa: BLE001 - exists / no table
                    pass
        if self.db is not None:
            try:
                with self.db.transaction():
                    self.db.execute(
                        "INSERT INTO notifications (id, kind, title, body, delivered, "
                        "delivery_state, channel, retry_count, next_retry_at, "
                        "doc_json, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (nid, kind, title, body, delivered, delivery_state,
                         channel, retry_count, next_retry_at,
                         doc_json or None, time.time()),
                    )
            except Exception:  # noqa: BLE001 - pre-F7: no doc_json column
                try:
                    with self.db.transaction():
                        self.db.execute(
                            "INSERT INTO notifications (id, kind, title, body, delivered, "
                            "delivery_state, channel, retry_count, next_retry_at, "
                            "created_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (nid, kind, title, body, delivered, delivery_state,
                             channel, retry_count, next_retry_at, time.time()),
                        )
                except Exception:  # noqa: BLE001 - pre-migration-83: no retry cols
                    try:
                        with self.db.transaction():
                            self.db.execute(
                                "INSERT INTO notifications (id, kind, title, body, delivered, "
                                "delivery_state, created_at) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (nid, kind, title, body, delivered, delivery_state,
                                 time.time()),
                            )
                    except Exception:  # noqa: BLE001 - pre-migration: no delivery_state
                        try:
                            # pre-migration DBs lack delivery_state — store anyway
                            with self.db.transaction():
                                self.db.execute(
                                    "INSERT INTO notifications (id, kind, title, body, delivered, "
                                    "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                                    (nid, kind, title, body, delivered, time.time()),
                                )
                        except Exception as exc:  # noqa: BLE001
                            record_failure("notifier._store.terminal", exc)
                            pass
            if event_key or person_key:
                try:
                    with self.db.transaction():
                        self.db.execute(
                            "UPDATE notifications SET event_key = ?, "
                            "person_key = ?, "
                            "notification_class = ? WHERE id = ?",
                            (event_key or None, person_key or None,
                             notification_class or None, nid))
                except Exception:  # noqa: BLE001 - identity best-effort
                    pass
        return {"id": nid, "kind": kind, "title": title,
                "delivered": bool(delivered),
                "delivery_state": delivery_state,
                "channel": channel}

    def _deliver(self, kind: str, title: str, body: str,
                 channels: list[str] | None = None,
                 output_kind: str | None = None,
                 output_meta: dict[str, Any] | None = None,
                 doc: Any = None,
                 person: str = "",
                 event_key: str = "",
                 notification_class: str = "",
                 surface_preferences: Any = None) -> DeliveryOutcome:
        """Deliver to the person exactly once.  Never raises.

        Wave 17: targets are ranked by the owner's per-class surface
        preference, the event is atomically claimed in the shared
        notification ledger before the first real send, ONE surface
        delivers, the rest are recorded already-delivered (never
        attempted), a group target never receives the personal copy,
        and exactly one failover is allowed — only after a real send
        failure.  Unavailable/skipped targets consume neither the
        claim nor the failover.

        Returns a :class:`DeliveryOutcome` — one attempt record per
        resolved owner target (sent / failed / skipped, with the
        platform's ``message_id`` on success and the error/reason on
        failure), so ``/notify`` can show *why* a send didn't land.

        Target resolution (:func:`resolve_owner_targets`) is the fix for
        the audit's 0-delivery root cause: ``owner_chats`` entries may be
        bare chat ids (``"123456789"``, exactly what
        ``docs/TERMUX_ENV_TEMPLATE.txt`` documents) or name a platform
        whose same-family sibling is the one actually running
        (``telegram`` vs ``telegram-bot``) — both used to resolve to zero
        targets and silently store ``"failed"``.

        ``channels`` restricts delivery to the named platforms
        (``["telegram"]`` matches the ``telegram``/``telegram-bot``
        family); ``None`` delivers to all resolved owner channels.

        Buttons: a push has no triggering command, so it NEVER inherits
        buttons from the last inbound command. When ``output_kind`` is
        given (or derivable — a ``"schedule"`` push carries its job in
        the title), delivery attaches ADAPTIVE buttons about that
        output; otherwise it sends explicit NO buttons (``[]``), so the
        adapter cannot fall through to stale origin buttons.

        ``doc`` (F2): when a presentation Doc rides along, each target
        receives the Doc rendered for its own platform (see
        :meth:`_deliver_doc_send`) and the Doc's actions — when it has
        any — replace the adaptive buttons.  The string ``text`` built
        below is still what the row stores and what redelivery sends.
        """
        from ..social.chat.base import ChatRef
        from ..social.chat.gateway import resolve_owner_targets

        # Adaptive buttons for this push — computed once, attached to
        # every channel send. [] = explicitly no buttons.
        buttons: list[list[tuple[str, str]]] = []
        try:
            from ..social.chat.adaptive_buttons import adaptive_buttons_for

            _okind = output_kind
            _ometa = output_meta
            if _okind is None:
                # A push whose kind IS an adaptive kind earns its
                # strip even when the publisher passed no explicit
                # output_kind — the motivation and pulse pushes both
                # publish by kind alone, and a bare kind used to mean
                # explicitly buttonless (owner report 2026-12-07).
                _okind = _KIND_OUTPUT_KINDS.get(kind)
            if _okind is None and kind in ("schedule", "job"):
                # Redelivery path: the stored row carries no
                # output_meta, but the title names the job
                # ("✅ scheduled: <job>") and its outcome prefix.
                # Derive both — a redelivered success must not
                # regain the failure strip.
                _okind = "scheduled"
                _ometa = {"job": title.split("scheduled:", 1)[-1].strip()
                          .lstrip("✅❌ ").strip(),
                          "ok": not title.lstrip().startswith("❌")}
            elif _okind == "scheduled" and _ometa is None:
                # A "job"/"schedule" push that arrived via the kind
                # map with no meta still needs its job + outcome
                # for the failure strip (Jobs/Status/Re-run).
                _ometa = {"job": title.split("scheduled:", 1)[-1].strip()
                          .lstrip("✅❌ ").strip(),
                          "ok": not title.lstrip().startswith("❌")}
            if _ometa is None and _okind is not None:
                # No publisher meta: derive the payload from the
                # displayed title (the price-alert symbol, the
                # research topic) so the buttons still name the
                # item on screen. A derivation that names nothing
                # leaves _ometa None — the family strip answers.
                _ometa = _derive_push_meta(kind, _okind, title,
                                           body or "")
            if _okind is not None:
                _kb = adaptive_buttons_for(output_kind=_okind,
                                           payload=_ometa,
                                           text=body or "")
                buttons = _kb if _kb else []
        except Exception as exc:  # noqa: BLE001 - buttons never break delivery
            record_failure("notifier._deliver.buttons", exc)
            buttons = []

        if doc is not None:
            # A Doc's own actions describe THIS output — they win over
            # the output_kind-derived adaptive buttons.
            try:
                from ..social.chat.present import actions_rows

                _doc_rows = actions_rows(doc)
                if _doc_rows:
                    buttons = _doc_rows
            except Exception as exc:  # noqa: BLE001 - buttons never break delivery
                record_failure("notifier._deliver.doc_buttons", exc)
                pass
        #: per-platform Doc renders, computed once per _deliver pass
        _doc_renders: dict[str, Any] = {}

        # Formatting F7 — the document route for Doc overflow (survey
        # §D.7 ladder rung 3, made deliberate): when a Doc's
        # overflow_text is itself document-sized (LongOutput's own
        # route decision), the overflow travels as a file attachment
        # via gateway.send_file instead of an ever-longer expandable
        # quote, and the in-chat Doc notes the attachment.  Targets
        # where the file send fails keep the full inline Doc — the
        # attachment is an enhancement, never a delivery requirement.
        # The temp file lives for this _deliver pass only.
        _overflow: dict[str, Any] | None = None
        if doc is not None and getattr(doc, "overflow_text", "") \
                and self.gateway is not None \
                and hasattr(self.gateway, "send_file"):
            try:
                from ..social.chat.progress_throttle import LongOutput

                _route, _ = LongOutput().route(doc.overflow_text)
                if _route == "document":
                    import tempfile

                    _fd, _path = tempfile.mkstemp(
                        prefix="devon-overflow-", suffix=".txt")
                    with os.fdopen(_fd, "w", encoding="utf-8") as _fh:
                        _fh.write(doc.overflow_text)
                    _overflow = {"path": _path,
                                 "chars": len(doc.overflow_text)}
            except Exception as exc:  # noqa: BLE001 - inline overflow remains
                record_failure("notifier._deliver.overflow", exc)
                _overflow = None

        outcome = DeliveryOutcome()
        # Exactly-once identity: publish passes it; direct/redelivery
        # callers derive the same fingerprint identity here so every
        # path into _deliver is ledger-guarded.
        from ..social.chat.notification_ledger import (
            canonical_event_key as _canonical_event_key,
        )
        from ..social.chat.notification_ledger import (
            classify_notification as _classify_notification,
        )
        from ..social.chat.notification_ledger import (
            content_fingerprint as _content_fingerprint,
        )
        from ..social.chat.notification_ledger import (
            is_group_chat_id as _is_group_chat_id,
        )
        from ..social.chat.notification_ledger import (
            surface_preference as _surface_preference,
        )

        if not notification_class:
            notification_class = _classify_notification(
                kind, title, body, output_kind=output_kind)
        if not event_key:
            event_key = _canonical_event_key(
                notification_class=notification_class,
                title=title, body=body)
        if not person:
            person = self._notification_person()
        if surface_preferences is None:
            _partner_cfg = getattr(self.settings, "partner", None) \
                if self.settings else None
            surface_preferences = (
                getattr(_partner_cfg, "notification_surface_preferences",
                        None)
                or getattr(_partner_cfg, "notification_surfaces", None))
        outcome.event_key = event_key
        outcome.notification_class = notification_class
        _ledger = self._ledger()
        _ledger_exhausted = False
        if self.gateway is None:
            return outcome
        from .render import banner
        # NO length cut here: the gateway chunks long messages losslessly
        # (paragraph → sentence → word boundary, labelled (i/n)). Cutting
        # at 3900 used to slice briefings mid-sentence and silently drop
        # the rest — the "briefings always get cut off" bug.
        text = banner(title, "🔔") + (f"\n{body}" if body else "")
        # The stamp (typography law): a Notifier push is PRESENTED
        # output by construction — briefings, alerts, digests and
        # job reports are the only things this organ sends, and
        # conversation never routes through it — so the signature
        # is applied HERE, at the organ's one text funnel, and
        # every push carries it. Idempotent (typography owns the
        # rule): a body already closing with the stamp passes
        # unchanged, and redelivery of a stored row never doubles.
        try:
            from ..social.chat.typography import apply_stamp

            text = apply_stamp(text)
        except Exception as exc:  # noqa: BLE001 - delivery never dies on it
            record_failure("notifier._deliver.stamp", exc)
        partner = getattr(self.settings, "partner", None) if self.settings else None
        raw = getattr(partner, "owner_chats", "") or ""
        status: dict[str, Any] = {}
        try:
            status = self.gateway.status() or {}
        except Exception:  # noqa: BLE001 - a broken status() must not kill delivery
            _log.warning("notifier: gateway.status() failed; treating all "
                         "channels as down")
        registry_lookup = getattr(self.gateway, "platforms_for_chat_id", None)
        try:
            targets = resolve_owner_targets(
                raw, status=status, registry_lookup=registry_lookup)
        except Exception:  # noqa: BLE001 - resolution must never break delivery
            _log.warning("notifier: owner target resolution failed",
                         exc_info=True)
            targets = []
        if not raw.strip():
            _log.warning("notifier: _deliver found no owner_chats configured — "
                         "nothing can be delivered to a chat channel")
        elif not targets:
            _log.warning("notifier: owner_chats=%r resolved to zero delivery "
                         "targets", raw[:80])
        want = {c.strip().lower() for c in (channels or []) if c.strip()}

        # DESTINATION VALIDATION (2026-12-06, owner error dumps in
        # other people's DMs): owner_chats is a CHAT list, and a
        # Telegram DM chat id IS the other person's user id — so a
        # third person's DM id in it fans every error dump out to
        # that person. A push target is the owner's own destination
        # only when its chat id IS one of his own user ids, from
        # sources that bind HIM (config owner_sender_ids, the
        # gateway's stored set, each adapter's own account id).
        # Anything else is refused at this shared site, so every
        # publish caller inherits it. Refused targets are recorded
        # as skipped and logged LOUDLY — never sent, never silent.
        from ..social.chat.owner_system import collect_owner_user_ids, is_owner_destination

        _sender_ids: list[str] = []
        _cfg_sender = getattr(partner, "owner_sender_ids", "") or ""
        _sender_ids.extend(str(s).strip() for s in
                           str(_cfg_sender).split(",") if s.strip())
        _gw_sender = getattr(self.gateway, "owner_sender_ids", None) or ()
        _sender_ids.extend(str(s).strip() for s in _gw_sender
                           if str(s).strip())
        _owner_ids = collect_owner_user_ids(
            sender_ids=_sender_ids,
            adapters=getattr(self.gateway, "adapters", {}) or {})

        def _wanted(target: Any) -> bool:
            if not want:
                return True
            fams = {target.platform.strip().lower(),
                    target.platform.strip().lower().split("-")[0]}
            src_plat = target.source.partition(":")[0].strip().lower()
            if src_plat:
                fams.add(src_plat)
                fams.add(src_plat.split("-")[0])
            return bool(fams & want)

        # SINGLE-SENDER COLLAPSE (duplicate-sends fix): a bare
        # owner id fans out to telegram-bot + telegram (+ discord)
        # and the old code sent the push to ALL of them — the same
        # alert twice in the same chat. Collapse each bare-source
        # Telegram-family group to one sender (bot first; the
        # userbot only when the detector says the bots are really
        # down), and record the stood-down senders as skipped
        # attempts so the collapse is visible in the outcome,
        # never silent. Explicit "platform:id" targets are the
        # owner's deliberate choice and pass through untouched.
        try:
            from ..social.chat.bot_down import pick_telegram_targets
            from ..social.chat.gateway import _running_platforms

            _detector = getattr(self.gateway, "bot_down", None)
            _bot_first = bool(getattr(self.gateway, "bot_first", True))
            _fallback = bool(getattr(
                self.gateway, "userbot_fallback", True))
            if _bot_first and targets:
                _bots_down = bool(
                    _fallback and _detector is not None
                    and _detector.bots_down())
                _collapsed = pick_telegram_targets(
                    targets,
                    running=_running_platforms(status),
                    bots_down=_bots_down)
                _dropped = [t for t in targets
                            if t not in _collapsed and _wanted(t)]
                for _drop in _dropped:
                    _picked = next(
                        (c for c in _collapsed
                         if c.chat_id == _drop.chat_id
                         and ":" not in str(c.source)),
                        None)
                    _via = (f"{_picked.platform} owns this chat"
                            if _picked is not None else "no sender")
                    outcome.attempts.append({
                        "platform": _drop.platform,
                        "chat_id": _drop.chat_id,
                        "source": _drop.source, "note": _drop.note,
                        "state": ATTEMPT_SKIPPED, "message_id": "",
                        "error": (f"stood down — bot-first "
                                  f"arbitration: {_via} "
                                  f"(bots_down={_bots_down})"),
                        "attempted_at": time.time(),
                    })
                    _log.info("notifier: %s:%s stood down — %s "
                              "(bots_down=%s)",
                              _drop.platform, _drop.chat_id, _via,
                              _bots_down)
                targets = _collapsed
        except Exception as exc:  # noqa: BLE001 - collapse never breaks delivery
            record_failure("notifier._deliver.collapse", exc)

        # EXACTLY-ONCE ORDER (wave 17): explicit "platform:id" targets
        # used to pass the collapse untouched and EVERY one received
        # the push — personal + public + userbot + group = four copies
        # of one claim.  Now targets are ranked by the owner's
        # per-class surface preference and the ledger elects one
        # sender; the rest stand down as already-delivered.
        _ranked = _surface_preference(notification_class,
                                      surface_preferences)
        _rank = {name: i for i, name in enumerate(_ranked)}
        targets = sorted(
            targets,
            key=lambda t: (_rank.get(
                str(t.platform or "").strip().lower(), len(_rank)),
                str(t.platform or "")))

        for target in targets:
            if not _wanted(target):
                continue
            attempt: dict[str, Any] = {
                "platform": target.platform, "chat_id": target.chat_id,
                "source": target.source, "note": target.note,
                "state": ATTEMPT_SKIPPED, "message_id": "",
                "error": "", "attempted_at": time.time(),
            }
            outcome.attempts.append(attempt)
            # A group never receives the personal copy (wave 17): at
            # most an aggregate summary, claimed under the group scope
            # by the group path — never this person's notification.
            if _is_group_chat_id(target.chat_id):
                attempt["error"] = (
                    "group surface never receives the personal copy "
                    "(aggregate summary only)")
                _log.info("notifier: %s:%s stood down — group target "
                          "for a personal notification",
                          target.platform, target.chat_id)
                continue
            # Exactly-once stand-downs (wave 17): once one surface has
            # delivered — or another path/process already did — every
            # remaining surface is already-delivered, NOT a retry.
            if outcome.delivered or outcome.suppressed_already_delivered \
                    or outcome.suppressed_unknown:
                attempt["error"] = (
                    "already-delivered — exactly-once ledger "
                    f"(winner: {outcome.delivered_surface or '?'})"
                    if not outcome.suppressed_unknown else
                    "delivery unconfirmed elsewhere — withheld, "
                    f"no failover (winner: "
                    f"{outcome.delivered_surface or '?'})")
                continue
            if _ledger_exhausted or outcome.actual_failures >= 2:
                attempt["error"] = (
                    "failover exhausted — preferred surface and the "
                    "one failover already failed this pass")
                continue
            # Destination validation (2026-12-06): a target that is
            # not the owner's own destination — a third person's DM
            # id that got into owner_chats — is REFUSED here, before
            # any send. A bare id that fanned out to several
            # platforms is refused on every one of them. The check
            # applies only when ground truth exists (a non-empty
            # owner-id set): with none configured there is nothing
            # to validate against, and the old delivery stands.
            if _owner_ids and not is_owner_destination(
                    target.platform, target.chat_id,
                    owner_user_ids=_owner_ids):
                attempt["error"] = (
                    "target is not an owner destination — refusing "
                    "to send an owner push to a third person's chat "
                    f"({target.source!r} resolved to "
                    f"{target.platform}:{target.chat_id}); check "
                    "NM_PARTNER_OWNER_CHATS for a wrong id")
                _log.warning(
                    "notifier: REFUSED push to non-owner target "
                    "%s:%s (source %r) — owner_chats holds a "
                    "third-person id; dump is journal-only",
                    target.platform, target.chat_id, target.source)
                record_failure(
                    "notifier._deliver.non_owner_target",
                    ValueError(
                        f"refused push to {target.platform}:"
                        f"{target.chat_id} (source {target.source!r})"))
                continue
            # Per-chat proactive toggle / quiet mode (spec §7): a chat
            # that never wants to be messaged first never gets a
            # proactive send — recorded as skipped, never silent.
            from ..partner.chat_modes import proactive_allowed
            _chat_key = f"{target.platform}:{target.chat_id}"
            if not proactive_allowed(_chat_key):
                attempt["error"] = (
                    "proactive messages are off for this chat "
                    "(quiet mode / /chatmode feature proactive off)")
                continue
            if not target.platform:
                # Unresolvable config entry — recorded, not silent.
                attempt["error"] = (
                    f"could not resolve {target.source!r} to a chat platform; "
                    f"check NM_PARTNER_OWNER_CHATS (want 'platform:id' or a "
                    f"bare chat id)")
                continue
            info = status.get(target.platform, {})
            if not (isinstance(info, dict) and info.get("running_in_session")):
                attempt["error"] = (
                    f"platform {target.platform!r} not running in this "
                    f"session")
                continue
            # ATOMIC CLAIM (wave 17): only now — this target is a real,
            # sendable surface — claim the event.  Skipped/unavailable
            # surfaces above consumed neither the claim nor the
            # failover.  Losing the claim means another surface, path
            # or process owns/delivered this event: stand down as
            # already-delivered, never retry here.
            _claim = _ledger.claim(
                person=person, event_key=event_key,
                notification_class=notification_class,
                fingerprint=_content_fingerprint(text),
                surface=str(target.platform or "").lower(),
                chat_key=_chat_key)
            if not _claim.claimed:
                attempt["error"] = (
                    f"{_claim.reason} — exactly-once ledger "
                    f"(winner: {_claim.surface or '?'})")
                if _claim.reason == "already_delivered":
                    outcome.suppressed_already_delivered = True
                    outcome.delivered_surface = _claim.surface
                elif _claim.reason in (
                        "in_flight", "delivery_unknown",
                        "queued", "delivery_unknown_escalated",
                        "queued_escalated") \
                        or _claim.delivery_unknown \
                        or _claim.queued:
                    outcome.suppressed_unknown = True
                    outcome.delivered_surface = _claim.surface
                elif _claim.reason == "exhausted":
                    _ledger_exhausted = True
                _log.info("notifier: %s:%s stood down — %s",
                          target.platform, target.chat_id, _claim.reason)
                continue
            try:
                if doc is not None:
                    # Presentation-layer delivery (F2): the Doc rendered
                    # for THIS target's platform, its parse mode
                    # explicit, its actions as the buttons.
                    result = self._deliver_doc_send(
                        target, doc, buttons, _doc_renders,
                        overflow=_overflow,
                        output_kind=_okind, output_meta=_ometa,
                        notification_event_id=event_key,
                        notification_class=notification_class)
                else:
                    # Explicit buttons (adaptive, or [] for none) — the
                    # adapter must NOT derive buttons from the last inbound
                    # command for a push.
                    # The style layer (output_style): a pushed
                    # system output wears its family's frame on the
                    # target's own platform — Telegram and WhatsApp
                    # look like the same product. The framed text is
                    # computed per target; any failure falls back to
                    # the banner text built above, never a lost push.
                    send_text = text
                    if _okind is not None:
                        try:
                            from ..social.chat.output_style import format_system_output
                            from ..social.chat.typography import apply_stamp as _apply_stamp
                            send_text = _apply_stamp(
                                format_system_output(
                                    _okind, title, body or "",
                                    platform=target.platform))
                        except Exception as exc:  # noqa: BLE001 - style never breaks delivery
                            record_failure(
                                "notifier._deliver.style", exc)
                            send_text = text
                    # The producer's output classification rides
                    # along: a push that loses its explicit buttons
                    # still derives a fallback keyboard (on the bot)
                    # / action lines (on the userbot) from it instead
                    # of shipping plain. Marking (wave 17): the
                    # gateway stamps this as our own system
                    # notification and dedupes its outbound
                    # fingerprint, so Devon never answers it as
                    # conversation.
                    _send_kw: dict[str, Any] = {"buttons": buttons}
                    if _okind is not None:
                        _send_kw["output_kind"] = _okind
                        _send_kw["output_meta"] = _ometa
                    _send_kw["system"] = True
                    _send_kw["system_notification"] = True
                    _send_kw["notification_event_id"] = event_key
                    _send_kw["notification_class"] = notification_class
                    # A gateway whose send() predates a kwarg
                    # (minimal doubles, older adapters): the kwarg
                    # is an enhancement, never a delivery
                    # requirement — strip the rejected kwarg and
                    # retry until the gateway accepts the call,
                    # exactly like the doc path's loop below. The
                    # old two-retry shape exhausted itself when a
                    # minimal gateway rejected buttons, then the
                    # marking kwargs, and still faced output_meta —
                    # every mission push failed as "unexpected
                    # keyword argument" (wave-21 suite queue).
                    # Only an unexpected-kwarg TypeError strips;
                    # any other TypeError is a real send failure.
                    _strippable = (
                        "output_kind", "output_meta", "buttons",
                        "system_notification",
                        "notification_event_id",
                        "notification_class", "system")
                    while True:
                        try:
                            result = self.gateway.send(
                                target.platform,
                                ChatRef(platform=target.platform,
                                        chat_id=target.chat_id),
                                send_text, **_send_kw)
                            break
                        except TypeError as exc:
                            _msg = str(exc)
                            if "unexpected keyword argument" not in _msg:
                                raise
                            _rejected = [k for k in _strippable
                                         if k in _msg and k in _send_kw]
                            if not _rejected:
                                raise
                            for _key in _rejected:
                                _send_kw.pop(_key, None)
                            _log.debug(
                                "notifier: gateway.send rejects %s — "
                                "retrying without", _rejected)
            except Exception as exc:  # noqa: BLE001 - one dead channel skips
                attempt["state"] = ATTEMPT_FAILED
                attempt["error"] = f"send raised: {exc}"[:300]
                outcome.actual_failures += 1
                _ledger.mark_failed(_claim, error=attempt["error"])
                _log.warning("notifier: send to %s:%s raised: %s",
                             target.platform, target.chat_id, exc)
                continue
            if getattr(result, "ok", False):
                # ok=True + message_id is the platform's delivery
                # confirmation (Telegram Bot API returns the accepted
                # message id; adapters report their own equivalents).
                attempt["state"] = ATTEMPT_SENT
                attempt["message_id"] = str(
                    getattr(result, "message_id", "") or "")
                outcome.delivered_surface = str(
                    target.platform or "").lower()
                _ledger.mark_delivered(
                    _claim, message_id=attempt["message_id"],
                    surface=outcome.delivered_surface)
            elif str(getattr(result, "verdict", "") or "").lower() \
                    == "already_delivered":
                # Gateway stand-down: winner already delivered.
                # Never a failure, never failover, never fresh.
                outcome.suppressed_already_delivered = True
                outcome.delivered_surface = str(
                    target.platform or "").lower()
                attempt["state"] = ATTEMPT_SKIPPED
                attempt["message_id"] = str(
                    getattr(result, "message_id", "") or "")
                attempt["error"] = "already_delivered — stand-down"
                _mark_suppressed = getattr(
                    _ledger, "mark_suppressed", None)
                if callable(_mark_suppressed):
                    _mark_suppressed(
                        _claim, message_id=attempt["message_id"],
                        surface=outcome.delivered_surface)
            elif str(getattr(result, "verdict", "") or "").lower() \
                    in ("skipped", "dry_run", "refused", "partial"):
                # Named suppression: not sent, not failed, no
                # failover copy and no actual-failure budget spent.
                attempt["state"] = ATTEMPT_SKIPPED
                attempt["error"] = str(
                    getattr(result, "verdict", "") or "suppressed")
                _release = getattr(_ledger, "release_claim", None)
                if callable(_release):
                    _release(_claim)
            elif getattr(result, "delivery_unknown", False) \
                    or getattr(result, "queued", False) \
                    or str(getattr(result, "verdict", "")
                           or "").lower() in (
                        "in_flight", "delivery_unknown",
                        "delivery_unknown_escalated", "queued",
                        "queued_escalated") \
                    or (str(getattr(result, "verdict", "") or "")
                        and str(getattr(result, "verdict", ""))
                        .lower() not in (
                            "delivered", "exhausted",
                            "failed_terminal", "failed_transient",
                            "failed_unknown")):
                # Garbage verdicts fail closed to unknown above.
                # Wave 81/82: may already be live / queued for
                # its one delivery — mark UNKNOWN with a
                # reconciliation deadline, no failover copy on
                # the next surface, and no lease takeover
                # duplicating it later.
                _ledger.mark_unknown(
                    _claim, error=str(
                        getattr(result, "error", "") or ""),
                    kind=("queued" if getattr(result, "queued",
                                              False)
                          and not getattr(
                              result, "delivery_unknown", False)
                          else "delivery_unknown"))
                attempt["state"] = "uncertain"
                attempt["error"] = str(
                    getattr(result, "error", "")
                    or "delivery unknown")[:300]
            else:
                attempt["state"] = ATTEMPT_FAILED
                attempt["error"] = str(
                    getattr(result, "error", "") or "send failed")[:300]
                outcome.actual_failures += 1
                # Real failure: opens the ONE failover claim for the
                # next surface (or exhausts the pass if this was it).
                _ledger.mark_failed(_claim, error=attempt["error"])
                _log.warning("notifier: send to %s:%s failed: %s",
                             target.platform, target.chat_id,
                             attempt["error"])
        if _overflow is not None:
            try:
                os.unlink(_overflow["path"])
            except OSError as exc:
                record_failure("notifier._deliver.unlink", exc)
                pass
        return outcome

    def _deliver_doc_send(self, target: Any, doc: Any,
                          buttons: list[list[tuple[str, str]]],
                          renders: dict[str, Any],
                          overflow: dict[str, Any] | None = None,
                          output_kind: str | None = None,
                          output_meta: dict[str, Any] | None = None,
                          notification_event_id: str = "",
                          notification_class: str = "",
                          ) -> Any:
        """One Doc → one gateway send for one target (Formatting F2).

        The Doc is rendered for the target's platform through the
        presentation layer (cached per platform in ``renders``) and
        sent with its parse mode explicit on the Telegram family —
        the gateway then applies it to EVERY chunk with its balanced
        markup chunking (the F1 formatted path), so a long Doc
        arrives formatted throughout, never just on the last chunk.

        Degradation mirrors the string path's buttons philosophy —
        an enhancement is never a delivery requirement: a gateway
        whose ``send()`` predates a kwarg loses that kwarg, not the
        alert. Buttons drop first; dropping the parse mode swaps the
        HTML for the plain rendering (raw HTML without a parse mode
        would render as literal tags). Any other error propagates to
        the caller's per-target failure path.

        ``overflow`` (F7): the prepared document-route payload for a
        Doc whose overflow_text is document-sized.  The file goes
        FIRST (so the in-chat note never claims an attachment that
        didn't land); when it lands, this target receives the Doc
        copy whose overflow moved into the attachment, its footer
        noting the fact.  When it doesn't, the target receives the
        full Doc with the overflow inline, exactly as before F7.
        """
        from ..social.chat.base import ChatRef
        from ..social.chat.present import render as _render_doc

        platform = str(target.platform or "")
        chat = ChatRef(platform=target.platform, chat_id=target.chat_id)
        variant = ""
        if overflow is not None:
            try:
                from ..social.chat.progress_throttle import LongOutput

                file_res = self.gateway.send_file(
                    platform, chat, overflow["path"],
                    caption=LongOutput().caption(doc.overflow_text))
                if getattr(file_res, "ok", False):
                    from dataclasses import replace as _dc_replace

                    note = ("📄 full detail attached as a document "
                            f"({overflow['chars']:,} chars)")
                    doc = _dc_replace(
                        doc, overflow_text="",
                        footer=(f"{doc.footer}\n{note}" if doc.footer
                                else note))
                    variant = "|attached"
                else:
                    _log.debug("notifier: overflow document send failed "
                               "for %s — overflow stays inline", platform)
            except Exception:  # noqa: BLE001 - inline overflow remains
                _log.debug("notifier: overflow document send raised for "
                           "%s — overflow stays inline", platform,
                           exc_info=True)
        cache_key = platform + variant
        rendered = renders.get(cache_key)
        if rendered is None:
            rendered = _render_doc(doc, platform)
            renders[cache_key] = rendered
        text, parse_mode = rendered.text, rendered.parse_mode
        # The stamp on the Doc route too (see _deliver): the render
        # is stamped per platform at this funnel — the cached
        # Rendered itself is never mutated, and a Doc that already
        # closes with the stamp (a Card stamped upstream) passes
        # unchanged via apply_stamp's footer-position rule.
        try:
            from ..social.chat.typography import apply_stamp

            text = apply_stamp(text)
        except Exception as exc:  # noqa: BLE001 - delivery never dies on it
            record_failure("notifier._deliver_doc_send.stamp", exc)
        use_buttons = True
        use_kind = True
        use_marking = True
        for _attempt in range(4):
            kw: dict[str, Any] = {}
            if use_buttons:
                kw["buttons"] = buttons
            if use_kind and output_kind is not None:
                # The producer's classification rides along so a
                # Doc push that loses its explicit buttons still
                # derives a fallback keyboard / action lines.
                kw["output_kind"] = output_kind
                kw["output_meta"] = output_meta
            if use_marking:
                kw["system"] = True
                kw["system_notification"] = True
                kw["notification_event_id"] = notification_event_id
                kw["notification_class"] = notification_class
            if parse_mode:
                kw["parse_mode"] = parse_mode
            try:
                return self.gateway.send(platform, chat, text, **kw)
            except TypeError as exc:
                msg = str(exc)
                if use_marking and any(
                        k in msg for k in (
                            "system_notification",
                            "notification_event_id",
                            "notification_class", "system")):
                    use_marking = False
                    _log.debug("notifier: gateway.send rejects "
                               "notification marking — retrying "
                               "without (doc path)")
                    continue
                if use_buttons and "buttons" in msg:
                    use_buttons = False
                    _log.debug("notifier: gateway.send rejects buttons "
                               "— retrying without (doc path)")
                    continue
                if use_kind and ("output_kind" in msg
                                 or "output_meta" in msg):
                    use_kind = False
                    _log.debug("notifier: gateway.send rejects "
                               "output_kind/output_meta — retrying "
                               "without (doc path)")
                    continue
                if parse_mode and "parse_mode" in msg:
                    plain = renders.get("__plain__" + variant)
                    if plain is None:
                        plain = _render_doc(doc, "local")
                        renders["__plain__" + variant] = plain
                    text, parse_mode = plain.text, ""
                    _log.debug("notifier: gateway.send rejects "
                               "parse_mode — retrying with the plain "
                               "rendering (doc path)")
                    continue
                raise
        # Reached only if a gateway rejects a kwarg its error message
        # doesn't name — the bare send either lands or fails honestly
        # into the caller's failure path.
        return self.gateway.send(platform, chat, text)

    def _record_attempts(self, nid: str,
                         attempts: list[dict[str, Any]]) -> None:
        """Persist one ``notification_deliveries`` row per attempt.

        Never raises; pre-migration DBs (no table yet) just skip.
        """
        if self.db is None or not nid or not attempts:
            return
        try:
            with self.db.transaction():
                for a in attempts:
                    self.db.execute(
                        "INSERT INTO notification_deliveries "
                        "(notification_id, platform, chat_id, state, "
                        "message_id, error, note, attempted_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (nid, str(a.get("platform") or ""),
                         str(a.get("chat_id") or ""),
                         str(a.get("state") or ""),
                         str(a.get("message_id") or ""),
                         str(a.get("error") or "")[:500],
                         str(a.get("note") or "")[:200],
                         float(a.get("attempted_at") or time.time())),
                    )
        except Exception as exc:  # noqa: BLE001 - tracking must not break sends
            _log.debug("notifier: could not record delivery attempts: %s", exc)

    def delivery_attempts(self, notification_id: str) -> list[dict[str, Any]]:
        """Per-channel attempt records for one notification, oldest first.

        Powers the honest ``/notify`` view.  Never raises; pre-migration
        DBs (no ``notification_deliveries`` table) return [].
        """
        if self.db is None or not notification_id:
            return []
        try:
            return self.db.query(
                "SELECT * FROM notification_deliveries "
                "WHERE notification_id = ? ORDER BY attempted_at ASC",
                (notification_id,),
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("notifier.delivery_attempts", exc)
            return []

    def termux_fallback_available(self) -> bool:
        """True when the Termux system-notification fallback can fire.

        The three gates: not disabled via ``NM_TERMUX_NOTIFY=0``, running
        on Termux, and the ``termux-notification`` binary on PATH
        (termux-api installed).  Never raises.
        """
        global _termux_notify_bin
        try:
            if str(os.environ.get(TERMUX_NOTIFY_ENV, "1")).strip().lower() in {
                    "0", "false", "no", "off"}:
                return False
            from ..core.profile import is_termux
            if not is_termux():
                return False
            if _termux_notify_bin is None:
                _termux_notify_bin = shutil.which("termux-notification") or False
            return bool(_termux_notify_bin)
        except Exception as exc:  # noqa: BLE001 - probing must never raise
            record_failure("notifier.termux_fallback_available", exc)
            return False

    def _termux_fallback(self, title: str, body: str) -> bool:
        """Last-resort delivery on Termux: an Android system notification.

        Fires only when no chat channel is live in the session (the phone
        reality: the Discord token got banned, the Telegram user session
        isn't connected here, …).  ``termux-notification`` lands in the
        Android notification shade of the device running the bot — the
        phone in the owner's hand.

        Never raises: returns True only when the notification was issued.
        """
        try:
            if not self.termux_fallback_available():
                return False
            bin_path = _termux_notify_bin
            if not isinstance(bin_path, str) or not bin_path:
                return False  # shouldn't happen — availability just passed
            text = (body or "").strip() or title
            proc = subprocess.run(
                [bin_path,
                 "--title", str(title)[:90],
                 "--content", text[:400],
                 "--id", f"devon-{int(time.time() * 1000)}"],
                timeout=15, capture_output=True)
            if proc.returncode == 0:
                _log.info("notifier: delivered via termux-notification: %r",
                          str(title)[:60])
                return True
            _log.warning("notifier: termux-notification failed (rc=%s): %s",
                         proc.returncode, (proc.stderr or b"")[:160])
            return False
        except Exception:  # noqa: BLE001 - fallback must never break delivery
            _log.debug("notifier: termux fallback errored", exc_info=True)
            return False

    # ── read side ────────────────────────────────────────────────────────────
    def recent(self, limit: int = 10, kind: str = "") -> list[dict[str, Any]]:
        if self.db is None:
            return []
        try:
            if kind:
                rows = self.db.query(
                    "SELECT * FROM notifications WHERE kind = ? ORDER BY created_at DESC LIMIT ?",
                    (kind, limit),
                )
            else:
                rows = self.db.query(
                    "SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?", (limit,)
                )
            return rows
        except Exception as exc:  # noqa: BLE001
            record_failure("notifier.recent", exc)
            return []

    def pending(self) -> list[dict[str, Any]]:
        """Undelivered alerts that are still being worked (retryable or
        held).  Intentionally-unsent rows (``disabled``, ``deduped``,
        ``muted``, the alert-policy tiers ``digest`` / ``logged``) and
        dead-lettered rows (``dead`` — retries exhausted) are excluded
        — redeliver must not resurrect what the owner turned off or the
        policy batched/silenced, and the dead queue has its own reader
        (:meth:`dead_letters`)."""
        if self.db is None:
            return []
        try:
            return self.db.query(
                "SELECT * FROM notifications WHERE delivered = 0 "
                "AND COALESCE(delivery_state, '') NOT IN "
                "('disabled', 'deduped', 'muted', 'dead', 'digest', "
                "'logged', 'superseded') "
                "ORDER BY created_at ASC LIMIT 20"
            )
        except Exception:  # noqa: BLE001
            try:  # pre-migration: no delivery_state column
                return self.db.query(
                    "SELECT * FROM notifications WHERE delivered = 0 "
                    "ORDER BY created_at ASC LIMIT 20"
                )
            except Exception as exc:  # noqa: BLE001
                record_failure("notifier.pending.fallback", exc)
                return []

    def digest_pending(self, limit: int = 20) -> list[dict[str, Any]]:
        """The bounded DIGEST buffer: alert-policy DIGEST-tier rows,
        newest first.  These were worth recording but not worth a
        page; ``/notify`` renders them batched.  Never raises."""
        if self.db is None:
            return []
        try:
            return self.db.query(
                "SELECT * FROM notifications WHERE delivery_state = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (STATE_DIGEST, max(1, int(limit))),
            )
        except Exception as exc:  # noqa: BLE001 - pre-policy DBs have no rows
            record_failure("notifier.digest_pending", exc)
            return []

    def digest_unfolded(self, limit: int = 20) -> list[dict[str, Any]]:
        """DIGEST-tier rows not yet folded into a briefing, oldest
        first (Formatting F7): the briefing's alert-digest section
        drains this queue FIFO, and :meth:`mark_digest_folded` —
        called only after the briefing carrying them is confirmed
        delivered — takes them out of the queue, so each digest item
        surfaces in exactly one briefing.  Pre-F7 databases (no
        ``digest_folded_at`` column) return []: folding is an F7
        behaviour and never guesses at an unmigrated store.  Never
        raises.

        Doc 15 Pass 3: this read is the digest tier's release seam
        — the moment digest content is chosen for a delivered
        briefing — so it passes the freshness recheck first
        (:meth:`_digest_release_filter`): an item whose fact a
        later record superseded is retired unsent and never folds
        as stale "waiting" text, and when every item is retired
        the fold is empty and no digest section is sent at all
        (acceptance scenario 5).  The moot-deadline rule does not
        apply here: a digest item is already a digest-level note.
        """
        if self.db is None:
            return []
        try:
            rows = self.db.query(
                "SELECT * FROM notifications WHERE delivery_state = ? "
                "AND COALESCE(digest_folded_at, 0) = 0 "
                "ORDER BY created_at ASC LIMIT ?",
                (STATE_DIGEST, max(1, int(limit))),
            )
        except Exception as exc:  # noqa: BLE001 - pre-F7 DBs have no fold column
            record_failure("notifier.digest_unfolded", exc)
            return []
        return self._digest_release_filter(rows, time.time())

    def _digest_release_filter(self, rows: list[dict[str, Any]],
                               now: float) -> list[dict[str, Any]]:
        """Retire superseded digest rows before a fold (Pass 3).

        Per row: linked candidate + a superseding later record →
        the row leaves the digest queue in the ``superseded``
        state (guarded on still being an unfolded digest row, so
        a row a racing reader already folded is untouched) and
        the retirement is journaled on its release record.  Every
        other row — fresh, unverifiable, unlinked — folds exactly
        as before; a recheck failure on a row keeps the row (a
        filter bug must never eat digest content).  Never raises.
        """
        kept: list[dict[str, Any]] = []
        for row in rows:
            try:
                fresh = self._release_freshness(row, now)
                if fresh.get("action") == "supersede" \
                        and fresh.get("event_id"):
                    retired = False
                    try:
                        with self.db.transaction():
                            cur = self.db.execute(
                                "UPDATE notifications SET "
                                "delivery_state = ? WHERE id = ? "
                                "AND delivery_state = ? AND "
                                "COALESCE(digest_folded_at, 0) = 0",
                                (STATE_SUPERSEDED, row["id"],
                                 STATE_DIGEST))
                            retired = int(
                                getattr(cur, "rowcount", 0) or 0) > 0
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "notifier.digest_unfolded.retire", exc)
                    if retired:
                        from .alert_policy import AlertPolicy

                        AlertPolicy.record_release(
                            self.db, str(fresh["event_id"]),
                            path="digest-fold", verdict="superseded",
                            ack="superseded",
                            notification_id=str(row.get("id") or ""),
                            age_s=fresh.get("age_s"),
                            superseded_by=str(
                                fresh.get("superseded_by") or ""),
                            detail=str(fresh.get("detail") or ""))
                    # retired here or state-moved elsewhere: the
                    # row does not fold as fresh content either way
                    continue
                kept.append(row)
            except Exception as exc:  # noqa: BLE001 - keep the row
                record_failure("notifier.digest_unfolded.recheck", exc)
                kept.append(row)
        return kept

    def mark_digest_folded(self, ids: Any) -> int:
        """Mark DIGEST rows folded into a delivered briefing (F7).

        Only rows still in the digest state are touched — a row the
        owner already saw another way is never re-marked.  Returns
        the number of rows marked.  Never raises.

        Doc 15 Pass 3: each row actually marked also gets its
        delivery ack on the candidate's record (release path
        ``digest-fold``, ack ``digest-delivered``) — the digest
        tier's half of the decision → release → ack chain.  The
        freshness verdict is re-read at fold time: a superseding
        record that landed between the fold's composition and its
        confirmed delivery is named on the record rather than
        hidden by a retroactive "fresh".
        """
        if self.db is None:
            return 0
        clean = [str(i) for i in (ids or []) if i]
        if not clean:
            return 0
        try:
            with self.db.transaction():
                marked = 0
                marked_ids: list[str] = []
                for nid in clean:
                    cur = self.db.execute(
                        "UPDATE notifications SET digest_folded_at = ? "
                        "WHERE id = ? AND delivery_state = ? "
                        "AND COALESCE(digest_folded_at, 0) = 0",
                        (time.time(), nid, STATE_DIGEST))
                    hit = int(getattr(cur, "rowcount", 0) or 0)
                    marked += hit
                    if hit:
                        marked_ids.append(nid)
        except Exception as exc:  # noqa: BLE001 - pre-F7 DBs have no fold column
            record_failure("notifier.mark_digest_folded", exc)
            return 0
        for nid in marked_ids:
            self._ack_digest_folded(nid)
        return marked

    def _ack_digest_folded(self, nid: str) -> None:
        """Journal one folded digest row's delivery ack (Pass 3).

        The verdict is re-read at fold time (see
        :meth:`mark_digest_folded`).  Unlinked rows (stored
        without the decision machinery) get no ack — the named
        bound.  Never raises; ack bookkeeping never changes the
        fold's own result."""
        try:
            from .alert_policy import AlertPolicy

            cand_row = AlertPolicy.candidate_for_notification(
                self.db, nid)
            if cand_row is None:
                return
            sup = AlertPolicy.superseding_record(self.db, cand_row)
            cand = cand_row.get("candidate")
            cand = cand if isinstance(cand, dict) else {}
            now = time.time()
            age = max(0.0, now - float(cand.get("event_time")
                                       or cand_row.get("ts") or now))
            if sup is not None:
                verdict = "superseded"
                detail = ("folded into a delivered briefing; a "
                          "later record superseded the fact after "
                          "the fold was composed — the record "
                          "states the order honestly")
            else:
                verdict = "fresh"
                detail = "folded into a delivered briefing"
            AlertPolicy.record_release(
                self.db, str(cand_row.get("event_id") or ""),
                path="digest-fold", verdict=verdict,
                ack="digest-delivered", notification_id=nid,
                age_s=age,
                superseded_by=(sup["event_id"] if sup else ""),
                detail=detail)
        except Exception as exc:  # noqa: BLE001 - bookkeeping only
            record_failure("notifier.mark_digest_folded.ack", exc)

    def alert_journal(self, limit: int = 50, kind: str = "",
                      subject: str = "") -> list[dict[str, Any]]:
        """Recent alert-policy tier decisions (the audit read).

        Every classified alert — paged, digested, or logged — leaves
        one journal row with its tier and reason; this is how the
        owner (or an audit) answers "why didn't that page me?".
        Never raises."""
        if self.db is None:
            return []
        try:
            from .alert_policy import AlertPolicy

            return AlertPolicy.journal(self.db, limit=limit, kind=kind,
                                       subject=subject)
        except Exception as exc:  # noqa: BLE001
            record_failure("notifier.alert_journal", exc)
            return []

    def decision_journal(self, limit: int = 50, kind: str = "",
                         verdict: str = "") -> list[dict[str, Any]]:
        """Recent mandatory decisions (Doc 15 P2), newest first.

        One entry per publish — hinted or not — carrying the
        candidate identity (``event_id``), the verdict and the
        reason: the 100%-coverage answer to "why was this sent /
        held / digested / suppressed", beside :meth:`alert_journal`
        (the hinted-decision ledger).  Never raises."""
        if self.db is None:
            return []
        try:
            from .alert_policy import AlertPolicy

            return AlertPolicy.decision_journal(
                self.db, limit=limit, kind=kind, verdict=verdict)
        except Exception as exc:  # noqa: BLE001
            record_failure("notifier.decision_journal", exc)
            return []

    def candidate_journal(self, limit: int = 50, kind: str = "",
                          producer_class: str = "") -> list[dict[str, Any]]:
        """Recent ReportCandidate records (Doc 15 P1), newest first.

        One row per publish — hinted AND unhinted — with the
        candidate, its missing-evidence marks and, from Pass 2, the
        mandatory decision taken on it, beside the decision-only
        :meth:`alert_journal`.  Never raises."""
        if self.db is None:
            return []
        try:
            from .alert_policy import AlertPolicy

            return AlertPolicy.candidate_journal(
                self.db, limit=limit, kind=kind,
                producer_class=producer_class)
        except Exception as exc:  # noqa: BLE001
            record_failure("notifier.candidate_journal", exc)
            return []

    def candidate_coverage(self) -> dict[str, Any]:
        """Candidate coverage over the retained journal: candidates
        recorded, complete vs gapped, per class and per missing
        field — the migration measurement for Doc 15 Pass 2."""
        if self.db is None:
            return {"candidates": 0, "complete": 0, "with_gaps": 0,
                    "by_class": {}, "gap_fields": {}}
        try:
            from .alert_policy import AlertPolicy

            return AlertPolicy.candidate_coverage(self.db)
        except Exception as exc:  # noqa: BLE001
            record_failure("notifier.candidate_coverage", exc)
            return {"candidates": 0, "complete": 0, "with_gaps": 0,
                    "by_class": {}, "gap_fields": {}}

    def dead_letters(self, limit: int = 10) -> list[dict[str, Any]]:
        """Dead-lettered notifications: delivery retries exhausted.

        The content is preserved — the owner can still read (and manually
        resend) what never reached a channel.  Never raises.
        """
        if self.db is None:
            return []
        try:
            return self.db.query(
                "SELECT * FROM notifications WHERE delivered = 0 "
                "AND delivery_state = ? ORDER BY created_at DESC LIMIT ?",
                (STATE_DEAD, max(1, int(limit))),
            )
        except Exception as exc:  # noqa: BLE001 - pre-migration: no delivery_state
            record_failure("notifier.dead_letters", exc)
            return []

    def revive_dead_letters(self, limit: int = 0) -> int:
        """Requeue dead-lettered rows for redelivery (0 = all).

        Resets retry_count/next_retry_at so the normal redelivery
        sweep picks them up — same path as any retryable row, no
        parallel sender. Returns rows revived; never raises."""
        if self.db is None:
            return 0
        try:
            rows = self.dead_letters(limit=int(limit) if limit else 1000000)
            now = time.time()
            with self.db.transaction():
                for row in rows:
                    self.db.execute(
                        "UPDATE notifications SET delivery_state = ?, "
                        "retry_count = 0, next_retry_at = ? WHERE id = ? "
                        "AND delivery_state = ?",
                        (STATE_PENDING, now, row["id"], STATE_DEAD))
            return len(rows)
        except Exception as exc:  # noqa: BLE001
            record_failure("notifier.revive_dead_letters", exc)
            return 0

    def queue_depth(self) -> dict[str, int]:
        """Current undelivered queue depth: ``retryable`` (pending/failed,
        still being retried with backoff), ``held`` (quiet hours),
        ``dead`` (retries exhausted).  Never raises."""
        out = {"retryable": 0, "held": 0, "dead": 0}
        if self.db is None:
            return out
        try:
            rows = self.db.query(
                "SELECT COALESCE(delivery_state, '') AS state, COUNT(*) AS n "
                "FROM notifications WHERE delivered = 0 GROUP BY state")
            for row in rows:
                state = str(row.get("state") or "")
                n = int(row.get("n") or 0)
                if state in RETRYABLE_STATES:
                    out["retryable"] += n
                elif state in (STATE_HELD_QUIET, STATE_HELD_FOCUS):
                    out["held"] += n
                elif state == STATE_DEAD:
                    out["dead"] += n
        except Exception as exc:  # noqa: BLE001
            record_failure("notifier.queue_depth", exc)
            pass
        return out

    def _due_redeliveries(self, limit: int) -> list[dict[str, Any]]:
        """Rows the retry queue should attempt right now: retryable rows
        whose backoff has elapsed, plus quiet-hour holds (re-checked, not
        re-attempted), plus focus holds whose session has ended (the
        release branch re-checks that first — a live session keeps
        holding, so a row only reaches the send path once the hold has
        lifted)."""
        if self.db is None:
            return []
        now = time.time()
        try:
            # Slice 27: the retry-count gate is omitted entirely at
            # 0 (``retry_count < 0`` matches nothing — SQL has no
            # unlimited sentinel, same as LIMIT 0).
            retry_gate = ("AND retry_count < ? "
                          if DELIVERY_MAX_ATTEMPTS else "")
            retry_params = ((DELIVERY_MAX_ATTEMPTS,)
                            if DELIVERY_MAX_ATTEMPTS else ())
            return self.db.query(
                "SELECT * FROM notifications WHERE delivered = 0 "
                "AND delivery_state IN (?, ?) AND next_retry_at <= ? "
                f"{retry_gate}"
                "UNION ALL "
                "SELECT * FROM notifications WHERE delivered = 0 "
                "AND delivery_state = ? AND next_retry_at <= ? "
                "UNION ALL "
                "SELECT * FROM notifications WHERE delivered = 0 "
                "AND delivery_state = ? AND next_retry_at <= ? "
                "ORDER BY created_at ASC LIMIT ?",
                (STATE_PENDING, STATE_FAILED, now, *retry_params,
                 STATE_HELD_QUIET, now, STATE_HELD_FOCUS, now,
                 max(1, int(limit))),
            )
        except Exception:  # noqa: BLE001 - pre-migration 83: no backoff cols
            try:
                return [r for r in self.pending()
                        if (r.get("delivery_state") or "") in
                        (*RETRYABLE_STATES, STATE_HELD_QUIET,
                         STATE_HELD_FOCUS)][:max(1, int(limit))]
            except Exception as exc:  # noqa: BLE001
                record_failure("notifier._due_redeliveries.fallback", exc)
                return []

    # ── Pass 3: freshness recheck before release ─────────────────

    def _release_freshness(self, row: dict[str, Any],
                           now: float) -> dict[str, Any]:
        """Recheck one due row's fact before it is released (P3).

        Returns a verdict dict: ``action`` — ``"deliver"`` (release
        it), ``"supersede"`` (retire it: a later record moved the
        fact on) or ``"demote"`` (its action deadline passed while
        held: it may only surface as a digest-level note, never as
        a live page); ``candidate_row`` — the row's decision
        record, or None when the notification was stored without
        one (decision machinery disabled or failed, or a direct
        store that bypassed publish — missions progress's
        quiet-hours notes are the live example): such rows have
        NO recheck source, are released exactly as before, and get
        no verdict record — the bound is stated, not smoothed
        over; ``verdict`` / ``age_s`` / ``superseded_by`` /
        ``detail`` / ``channels`` feed the release record and the
        send (delivery follows the recorded channels).

        The rules, named:

        * **RULE-RECHECK-SUPERSEDED** — the candidate journal
          holds a later record for the same subject asserting a
          different revision or outcome
          (:meth:`AlertPolicy.superseding_record`): the held fact
          is stale, and releasing it would deliver yesterday's
          state as today's news.  Retire it instead.
        * **RULE-RECHECK-MOOT-DEADLINE** — the candidate asserts
          an owner action (``action_needed``) whose parseable
          deadline has passed while the item sat held/failed: the
          action window is gone, so the item demotes to the
          digest tier rather than paging as if the action were
          still live.  An unparseable deadline never fires this
          rule (whose clock it names is unknowable —
          :func:`parse_deadline` refuses to guess one).
        * **RULE-RECHECK-AGE-HONEST** — when the recheck ran but
          the candidate carries no subject, no supersession check
          is possible: the release proceeds (nothing contradicts
          the fact) with verdict ``"unverifiable"`` and the fact's
          age on the record.  A subject-bearing candidate with no
          later contradicting record is ``"fresh"`` — fresh *as
          far as the journal knows*, the journal being the only
          freshness source legacy candidates honestly have: their
          ``observed_at == event_time`` anchor proves when the
          system last spoke, never when the world last changed.

        No producer-provided recheck seam exists to consult —
        candidates are durable records, a callback cannot persist
        — so the journal-derived recheck above is the honest one.
        Never raises: a recheck failure is recorded and the row
        releases on the historical path; the recheck must never
        lose an alert either.
        """
        out: dict[str, Any] = {
            "action": "deliver", "candidate_row": None,
            "event_id": "", "verdict": "", "age_s": None,
            "superseded_by": "", "detail": "", "channels": None,
        }
        if self.db is None:
            return out
        try:
            from .alert_policy import AlertPolicy
            from .report_candidate import parse_deadline

            cand_row = AlertPolicy.candidate_for_notification(
                self.db, str(row.get("id") or ""))
            if cand_row is None:
                return out
            out["candidate_row"] = cand_row
            out["event_id"] = str(cand_row.get("event_id") or "")
            out["channels"] = AlertPolicy.recorded_channels(cand_row)
            cand = cand_row.get("candidate")
            cand = cand if isinstance(cand, dict) else {}
            event_time = float(cand.get("event_time")
                               or cand_row.get("ts") or now)
            out["age_s"] = max(0.0, now - event_time)
            sup = AlertPolicy.superseding_record(self.db, cand_row)
            if sup is not None:
                out["action"] = "supersede"
                out["verdict"] = "superseded"
                out["superseded_by"] = sup["event_id"]
                moved = (f"outcome {sup['outcome']}"
                         if sup["outcome"]
                         else f"revision {sup['current_revision']}")
                out["detail"] = (
                    "release suppressed — a later record for this "
                    f"subject asserts {moved}; the held text is "
                    "stale")
                return out
            deadline_raw = str(cand.get("deadline") or "")
            deadline = (parse_deadline(deadline_raw)
                        if deadline_raw else None)
            if deadline is not None and now > deadline \
                    and cand.get("action_needed") is True:
                out["action"] = "demote"
                out["verdict"] = "moot-deadline"
                out["detail"] = (
                    f"action deadline {deadline_raw} passed while "
                    "held — demoted to the digest tier rather than "
                    "paged as a live action")
                return out
            subject = str(cand.get("subject") or "")
            out["verdict"] = "fresh" if subject else "unverifiable"
            notes = []
            if deadline_raw and deadline is None:
                notes.append("deadline unparseable — moot rule not "
                             "applied")
            if not subject:
                notes.append("candidate carries no subject — no "
                             "supersession check possible")
            out["detail"] = "; ".join(notes)
            return out
        except Exception as exc:  # noqa: BLE001 - recheck never loses an alert
            record_failure("notifier.release_freshness", exc)
            out["action"] = "deliver"
            out["candidate_row"] = None
            out["event_id"] = ""
            return out

    def _retire_release(self, row: dict[str, Any],
                        fresh: dict[str, Any]) -> None:
        """Retire a due row the freshness recheck refused to
        release: superseded rows leave the queue in their own
        terminal state; moot-deadline rows demote to the digest
        tier (from where the fold rechecks them again).  The
        refusal is journaled on the candidate's release record
        with the superseding fact named — never a silent drop.
        """
        from .alert_policy import AlertPolicy

        if fresh.get("action") == "supersede":
            new_state, ack = STATE_SUPERSEDED, "superseded"
        else:
            new_state, ack = STATE_DIGEST, "demoted-to-digest"
        try:
            with self.db.transaction():
                self.db.execute(
                    "UPDATE notifications SET delivery_state = ? "
                    "WHERE id = ?", (new_state, row["id"]))
        except Exception as exc:  # noqa: BLE001 - pre-migration DBs
            record_failure("notifier.retire_release", exc)
        if fresh.get("event_id"):
            AlertPolicy.record_release(
                self.db, str(fresh["event_id"]), path="redelivery",
                verdict=str(fresh.get("verdict") or ""), ack=ack,
                notification_id=str(row.get("id") or ""),
                age_s=fresh.get("age_s"),
                superseded_by=str(fresh.get("superseded_by") or ""),
                detail=str(fresh.get("detail") or ""))

    def _record_release_outcome(self, row: dict[str, Any],
                                fresh: dict[str, Any]) -> None:
        """Journal a release that WAS attempted: the freshness
        verdict it passed under, plus the delivery ack that
        followed (``sent`` / ``dead`` / ``failed``), read back
        from the row's resulting state.  Rows without a candidate
        record get no release record — the named unverifiable
        bound.  Never raises."""
        if not fresh.get("event_id") or self.db is None:
            return
        try:
            from .alert_policy import AlertPolicy

            current = self.db.query_one(
                "SELECT delivered, delivery_state FROM notifications "
                "WHERE id = ?", (row["id"],))
            state = str((current or {}).get("delivery_state") or "")
            if current and current.get("delivered"):
                ack = STATE_SENT
            elif state == STATE_DEAD:
                ack = STATE_DEAD
            else:
                ack = STATE_FAILED
            AlertPolicy.record_release(
                self.db, str(fresh["event_id"]), path="redelivery",
                verdict=str(fresh.get("verdict") or ""), ack=ack,
                notification_id=str(row.get("id") or ""),
                age_s=fresh.get("age_s"),
                detail=str(fresh.get("detail") or ""))
        except Exception as exc:  # noqa: BLE001 - bookkeeping only
            record_failure("notifier.record_release_outcome", exc)

    def _redeliver_row(self, row: dict[str, Any], now: float,
                       *, consume_attempt: bool,
                       channels: list[str] | None = None) -> bool:
        """Attempt one redelivery.  Returns True when it landed.

        Every attempt burns one retry and reschedules with exponential
        backoff.  A quiet-hour hold is not itself an attempt — the row
        only reaches this method once the hold has ended (see
        :meth:`redeliver`) — but a send attempted after the hold is a
        real attempt and counts toward the dead-letter cap.

        ``channels`` (Pass 3) is the channel restriction the
        decision recorded for this row, resolved by the caller from
        the candidate journal: delivery follows the record, not a
        send-time re-derivation.  None (unrecorded rows) keeps the
        historical all-owner-channels behaviour.
        """
        attempts = int(row.get("retry_count") or 0)
        if consume_attempt:
            attempts += 1
        outcome = DeliveryOutcome()
        if self.gateway is not None:
            # Formatting F7: a row stored with its Doc (doc_json,
            # migration 88) redelivers WITH its structure — the Doc
            # is reconstructed and rendered per platform again.
            # Pre-F7 rows (NULL) and unparseable forms keep the
            # historical string path, byte for byte.
            doc = None
            if row.get("doc_json"):
                try:
                    from ..social.chat.present import doc_from_json

                    doc = doc_from_json(row.get("doc_json"))
                except Exception as exc:  # noqa: BLE001 - fall back to string
                    record_failure("notifier._redeliver_row.doc", exc)
                    doc = None
            # Wave 86 (breaker F3): redelivery claims the SAME
            # producer identity stored at publish — never a
            # re-derived fingerprint/person that bypasses a
            # delivery_unknown withholding. Legacy rows without
            # stored identity keep the historical derivation.
            outcome = self._deliver(
                row["kind"], row.get("title", ""),
                row.get("body", ""), doc=doc,
                channels=channels,
                person=str(row.get("person_key") or ""),
                event_key=str(row.get("event_key") or ""),
                notification_class=str(
                    row.get("notification_class") or ""))
        # record this pass's per-channel attempts against the row, so
        # /notify shows every retry's channel detail, not just the last.
        self._record_attempts(str(row.get("id") or ""), outcome.attempts)
        reached = outcome.delivered
        channel = outcome.first_channel
        if outcome.suppressed_already_delivered:
            # Exactly-once: the person already has this event from
            # another surface/path.  The row is done — retire it as
            # sent on the winning surface, never re-send.
            reached = 1
            channel = outcome.delivered_surface or channel
        elif reached == 0 and not outcome.suppressed_unknown:
            # Termux under the same claim (one failover at most).
            # Suppressed-unknown withholds: no bonus copy.
            from ..social.chat.notification_ledger import (
                canonical_event_key as _canonical_event_key,
            )
            from ..social.chat.notification_ledger import (
                classify_notification as _classify_notification,
            )

            _cls = _classify_notification(
                str(row.get("kind") or ""), str(row.get("title", "")),
                str(row.get("body", "")))
            _termux_sent, _claim = self._termux_once(
                str(row.get("title", "")), str(row.get("body", "")),
                person=(str(row.get("person_key") or "")
                        or self._notification_person()),
                event_key=outcome.event_key or _canonical_event_key(
                    notification_class=_cls,
                    title=str(row.get("title", "")),
                    body=str(row.get("body", ""))),
                notification_class=_cls)
            if _termux_sent:
                reached, channel = 1, "termux"
                self._record_attempts(str(row.get("id") or ""),
                                      [self._termux_attempt(
                                          str(row.get("title", "")))])
            elif _claim.reason == "already_delivered":
                reached = 1
                channel = _claim.surface or channel
        try:
            with self.db.transaction():
                if reached:
                    self.db.execute(
                        "UPDATE notifications SET delivered = 1, "
                        "delivery_state = ?, channel = ? WHERE id = ?",
                        (STATE_SENT, channel, row["id"]),
                    )
                elif DELIVERY_MAX_ATTEMPTS and attempts >= DELIVERY_MAX_ATTEMPTS:
                    # dead-letter: the channel is down for good (or gone —
                    # e.g. a banned token).  Page once in the log, keep
                    # the content readable via dead_letters().
                    _log.warning(
                        "notifier: dead-lettering %r (%s) after %d failed "
                        "delivery attempts — content preserved, no more retries",
                        str(row.get("title", ""))[:80], row.get("kind"),
                        attempts)
                    self.db.execute(
                        "UPDATE notifications SET retry_count = ?, "
                        "delivery_state = ? WHERE id = ?",
                        (attempts, STATE_DEAD, row["id"]),
                    )
                else:
                    self.db.execute(
                        "UPDATE notifications SET retry_count = ?, "
                        "next_retry_at = ?, delivery_state = ? WHERE id = ?",
                        (attempts, now + delivery_backoff(attempts + 1),
                         row.get("delivery_state") or STATE_FAILED, row["id"]),
                    )
        except Exception:  # noqa: BLE001 - pre-migration 83: no retry cols
            try:
                with self.db.transaction():
                    if reached:
                        self.db.execute(
                            "UPDATE notifications SET delivered = 1, "
                            "delivery_state = ? WHERE id = ?",
                            (STATE_SENT, row["id"]),
                        )
            except Exception as exc:  # noqa: BLE001
                record_failure("notifier._redeliver_row.state", exc)
                pass
        return bool(reached)

    # ── focus-hold release (R3-55 remainder) ───────────────────────

    def _focus_session_active(self) -> bool:
        """True when a focus session is currently running.

        The hold applies while one runs, so the redelivery tick
        must not release held-focus rows until this is False.  No
        home path means no session can exist (the same reasoning
        as :meth:`_focus_gate`).  Any failure reading the timer
        fails CLOSED — assume a session is active and keep
        holding: a delayed release is recoverable at the next
        stop/tick, an interrupted focus session is not.
        Never raises.
        """
        try:
            home = getattr(self.settings, "home_path", None)
            if home is None:
                return False
            from ..focus.sessions import FocusTimer

            timer = FocusTimer(str(Path(home) / "data" / "focus.json"))
            return timer.active() is not None
        except Exception as exc:  # noqa: BLE001 - keep holding on doubt
            record_failure("notifier.focus_session_active", exc)
            return True

    def _release_held_focus_row(self, row: dict[str, Any],
                                now: float) -> str:
        """Release one held-focus row whose session has ended.

        Returns ``"sent"`` / ``"held"`` / ``"retired"``.  The
        release is a fresh decision, not a replay of the held
        text: the Pass-3 freshness recheck runs first (superseded
        facts retire unsent, moot-deadline actions demote), then
        the gates publish would apply right now are re-checked —
        the owner switching the kind off parks the row disabled,
        quiet hours keep it held (quiet-exempt kinds excepted),
        a degraded brain keeps proactive kinds held — and only a
        row that passes everything is sent, through the normal
        redelivery path with the decision's recorded channels.
        A failed send leaves the row held-focus (a hold consumes
        no retry attempt); the next stop or tick retries it.
        Never raises.
        """
        try:
            fresh = self._release_freshness(row, now)
            if fresh["action"] != "deliver":
                self._retire_release(row, fresh)
                return "retired"
            kind = str(row.get("kind") or "")
            if proactive_gate(self.context, kind) == STATE_DISABLED:
                # The owner turned this kind (or proactive
                # entirely) off while the row was held: honour the
                # switch — park the row in the terminal "disabled"
                # state instead of sending it (same shape as the
                # held-quiet branch of redeliver()).
                try:
                    with self.db.transaction():
                        self.db.execute(
                            "UPDATE notifications SET "
                            "delivery_state = ? WHERE id = ?",
                            (STATE_DISABLED, row["id"]),
                        )
                except Exception:  # noqa: BLE001 - bookkeeping only
                    _log.debug("notifier: could not park held-focus row "
                               "as disabled", exc_info=True)
                return "retired"
            if (_in_quiet_hours_now(self.context)
                    and kind not in QUIET_HOURS_EXEMPT):
                return "held"
            if kind in PROACTIVE_KIND_SETTINGS:
                brain_gate = resolve_brain_gate(self.context)
                if brain_gate is not None and brain_gate.hold_unsolicited(
                        platform="notifier",
                        chat_key=f"proactive:{kind}",
                        note="held-focus release", personal=True):
                    return "held"
            if self._redeliver_row(
                    row, now, consume_attempt=False,
                    channels=fresh["channels"]):
                self._record_release_outcome(row, fresh)
                return "sent"
            return "held"
        except Exception:  # noqa: BLE001 - one bad row must not stop the queue
            _log.debug("notifier: held-focus release row errored",
                       exc_info=True)
            return "held"

    def flush_held_focus(self, *, now: float | None = None
                         ) -> dict[str, int]:
        """Release held-focus rows now that the session has ended.

        Called by the ``/focus stop`` verb right after the session
        stops, so a held alert arrives at once instead of waiting
        for the redelivery tick.  The stop is an owner action, so
        the flush retries rows a failed tick attempt backed off —
        it does not consult ``next_retry_at``.  Returns the
        release counts (``sent`` / ``held`` / ``retired``).
        Never raises.
        """
        out = {"sent": 0, "held": 0, "retired": 0}
        if self.db is None:
            return out
        now_f = time.time() if now is None else float(now)
        try:
            rows = self.db.query(
                "SELECT * FROM notifications WHERE delivered = 0 "
                "AND delivery_state = ? ORDER BY created_at ASC",
                (STATE_HELD_FOCUS,),
            )
        except Exception as exc:  # noqa: BLE001 - no rows is a fact
            record_failure("notifier.flush_held_focus.query", exc)
            return out
        for row in rows:
            out[self._release_held_focus_row(row, now_f)] += 1
        return out

    def redeliver(self, *, limit: int = 20) -> int:
        """Re-send due pending alerts (call after a platform hot-starts, or
        let the scheduler tick drive it periodically).

        Only rows whose backoff has elapsed are attempted — a dead
        channel backs off (60s → 2m → 4m → … → 6h) instead of being
        hammered every tick.  Rows held for quiet hours are re-checked
        first — they only go out once quiet hours end, and the hold
        doesn't consume a retry attempt.  Rows held for focus are
        released the same way once no session is active (the
        ``/focus stop`` verb flushes them at once; this tick is the
        safety net for rows the stop could not release).  Rows that exhaust
        :data:`DELIVERY_MAX_ATTEMPTS` are dead-lettered
        (``delivery_state = "dead"``) instead of retried forever.
        Never raises.

        Doc 15 Pass 3: every release — a quiet-hours hold ending or
        a retry falling due — passes the freshness recheck
        (:meth:`_release_freshness`) before anything is sent.  A
        row whose fact was superseded while it waited is retired
        unsent (``superseded``); a row whose action deadline went
        moot demotes to the digest tier; a row that passes is sent
        under the channels its decision recorded, and the release
        (verdict + ack) is journaled on its candidate record.
        """
        sent = 0
        now = time.time()
        for row in self._due_redeliveries(limit=limit):
            state = (row.get("delivery_state") or "")
            try:
                if state == STATE_HELD_FOCUS:
                    # The hold lifts only when the session ends:
                    # while one runs, the row stays held even on
                    # the tick (the /focus stop verb flushes at
                    # once via flush_held_focus; the tick is the
                    # safety net for rows the stop could not
                    # release — quiet hours, a degraded brain, a
                    # failed send at stop time).
                    if self._focus_session_active():
                        continue  # session still running — keep holding
                    if self._release_held_focus_row(row, now) == "sent":
                        sent += 1
                    continue
                if state == STATE_HELD_QUIET:
                    # The hold is a *clock* decision, not a per-kind
                    # gate decision: rows land here from any producer
                    # that defers during quiet hours (missions progress
                    # stores kind="mission"; the proactive gate stores
                    # its own kinds).  Re-check the clock itself.
                    # proactive_gate() cannot answer for kinds it does
                    # not govern (it returns None for them) and its two
                    # governed kinds are quiet-exempt by design — so
                    # consulting it alone sent held rows out on the
                    # first sweep, in the middle of quiet hours.
                    if _in_quiet_hours_now(self.context):
                        continue  # still quiet — keep holding
                    if proactive_gate(self.context, row.get("kind") or "") \
                            == STATE_DISABLED:
                        # The owner turned this kind (or proactive
                        # entirely) off while the row was held: honour
                        # the switch — park the row in the terminal
                        # "disabled" state (redelivery never picks it
                        # up again) instead of sending it.
                        try:
                            with self.db.transaction():
                                self.db.execute(
                                    "UPDATE notifications SET "
                                    "delivery_state = ? WHERE id = ?",
                                    (STATE_DISABLED, row["id"]),
                                )
                        except Exception:  # noqa: BLE001 - bookkeeping only
                            _log.debug("notifier: could not park held row "
                                       "as disabled", exc_info=True)
                        continue
                    # Quiet hours ended — but release is a fresh
                    # decision (Pass 3): the fact is rechecked
                    # before the held text may go out.
                    fresh = self._release_freshness(row, now)
                    if fresh["action"] != "deliver":
                        self._retire_release(row, fresh)
                        continue
                    # The hold itself consumed no attempt, but a
                    # failed send here is a real attempt — it counts
                    # toward the dead-letter cap, else a dead channel
                    # retries every sweep forever.
                    if self._redeliver_row(
                            row, now, consume_attempt=True,
                            channels=fresh["channels"]):
                        sent += 1
                    self._record_release_outcome(row, fresh)
                    continue
                fresh = self._release_freshness(row, now)
                if fresh["action"] != "deliver":
                    self._retire_release(row, fresh)
                    continue
                if self._redeliver_row(
                        row, now, consume_attempt=True,
                        channels=fresh["channels"]):
                    sent += 1
                self._record_release_outcome(row, fresh)
            except Exception:  # noqa: BLE001 - one bad row must not stop the queue
                _log.debug("notifier: redelivery row errored", exc_info=True)
        return sent

    def delivery_summary(self, limit: int = 10,
                         kinds: tuple[str, ...] = ("briefing", "watcher")
                         ) -> list[dict[str, Any]]:
        """Recent proactive sends with their delivery states, newest first.

        Powers ``nm briefing status`` and the chat ``/notify`` view.
        """
        rows = self.recent(limit * 3)
        out = []
        for row in rows:
            if kinds and (row.get("kind") or "") not in kinds:
                continue
            out.append({
                "id": row.get("id", ""),
                "kind": row.get("kind", ""),
                "title": row.get("title", ""),
                "created_at": row.get("created_at", 0),
                "delivered": bool(row.get("delivered")),
                "channel": row.get("channel") or "",
                "delivery_state": (row.get("delivery_state") or
                                   ("sent" if row.get("delivered") else "pending")),
            })
            if len(out) >= limit:
                break
        return out


    def delivery_counts(self, hours: float = 24.0,
                        kinds: tuple[str, ...] | None = None
                        ) -> dict[str, int]:
        """How many proactive sends landed in each delivery state over the
        last ``hours`` — the numbers behind ``nm briefing status``.

        Counts every stored state the choke point records (sent / failed /
        pending / held-quiet-hours / disabled / muted).  Note: dedupe
        suppressions are deliberately NOT stored (a suppressed repeat is
        not an alert), so "deduped" never appears here — the dedupe
        window doing its job is visible as the *absence* of repeats.
        ``kinds`` restricts to e.g. ``("briefing", "watcher")``; ``None``
        counts everything.  Never raises; pre-migration DBs (no
        delivery_state column) fall back to delivered/undelivered counts.
        """
        if self.db is None:
            return {}
        cutoff = time.time() - max(1.0, float(hours or 24.0)) * 3600.0
        try:
            if kinds:
                placeholders = ",".join("?" for _ in kinds)
                rows = self.db.query(
                    "SELECT COALESCE(delivery_state, '') AS state, "
                    "COUNT(*) AS n FROM notifications "
                    "WHERE created_at > ? AND kind IN (%s) "
                    "GROUP BY state" % placeholders,
                    (cutoff, *kinds),
                )
            else:
                rows = self.db.query(
                    "SELECT COALESCE(delivery_state, '') AS state, "
                    "COUNT(*) AS n FROM notifications "
                    "WHERE created_at > ? GROUP BY state",
                    (cutoff,),
                )
            out: dict[str, int] = {}
            for row in rows:
                state = str(row.get("state") or "")
                if not state:
                    continue
                out[state] = out.get(state, 0) + int(row.get("n") or 0)
            return out
        except Exception:  # noqa: BLE001 — pre-migration: no delivery_state
            try:
                if kinds:
                    placeholders = ",".join("?" for _ in kinds)
                    rows = self.db.query(
                        "SELECT delivered, COUNT(*) AS n FROM notifications "
                        "WHERE created_at > ? AND kind IN (%s) "
                        "GROUP BY delivered" % placeholders,
                        (cutoff, *kinds),
                    )
                else:
                    rows = self.db.query(
                        "SELECT delivered, COUNT(*) AS n FROM notifications "
                        "WHERE created_at > ? GROUP BY delivered",
                        (cutoff,),
                    )
                out = {}
                for row in rows:
                    out["sent" if row.get("delivered") else "pending"] = int(
                        row.get("n") or 0)
                return out
            except Exception as exc:  # noqa: BLE001
                record_failure("notifier.delivery_counts.fallback", exc)
                return {}


def notify(context: Any, kind: str, title: str, body: str = "", **kw: Any) -> dict[str, Any]:
    """One-call helper: ``notify(context, "news", "Headlines", digest)``.

    Pass ``critical=True`` to bypass the feature gate.  Note: critical
    no longer bypasses dedupe — the same (kind, title) inside the dedupe
    window collapses to one alert; ``force=True`` is the explicit
    escape hatch for that too.
    """
    return Notifier(context).publish(kind, title, body, **kw)


def notify_doc(context: Any, kind: str, doc: Any, **kw: Any) -> dict[str, Any]:
    """One-call helper for presentation Docs (Formatting F2):
    ``notify_doc(context, "finance", doc)`` — the stored title/body
    derive from the Doc and delivery renders it per platform.  See
    :meth:`Notifier.publish` for the ``doc`` contract."""
    return Notifier(context).publish(kind, "", "", doc=doc, **kw)
