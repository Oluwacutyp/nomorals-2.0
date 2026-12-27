"""Exactly-once notification ledger (wave 17, owner report 2026-12-23).

The bug this organ exists to kill: one event (a sparks claim) arrived
FOUR times — personal bot, public bot, userbot, and the group — because
every fan-out path treated "deliver to the person" as "deliver on every
surface that can reach the person", and no path could see what another
path (or another process) had already sent.  A double-send then quoted
itself, and Devon answered her own system notification with "say that
again? i spaced" because nothing marked it as hers/system rather than
conversation.

The contract, enforced here at one shared choke point:

* **Canonical identity.**  Every notification is one event for one
  person: ``(person_key, event_key)`` where ``event_key`` is the
  producer's canonical ``event_id`` when it has one, else a content
  fingerprint (class + normalized title/body) inside a dedupe window.
  The same claim re-fired by the economy job, the group surface, the
  notifier and a retry all resolve to the same row.
* **Atomic claim.**  Claiming is a single ``INSERT ... ON CONFLICT DO
  NOTHING`` (or a compare-and-swap ``UPDATE`` for takeover/failover)
  against a durable SQLite table, so concurrent surfaces *and*
  concurrent processes sharing the database elect exactly one sender.
  Losers are told ``already_delivered`` / ``in_flight`` — a terminal
  answer, never a reason to retry on their surface.
* **One preferred surface.**  Surfaces are ranked by the owner's
  per-class preference (``telegram-personal`` > ``telegram-bot`` >
  ``telegram`` userbot by default: the userbot speaks *as* the owner
  account, which is exactly how Devon ended up conversing with her own
  notifications).  Only the winner sends.
* **Failover once, on real failure.**  If the preferred surface's send
  actually fails, exactly one failover surface may claim and try.  A
  second failure exhausts the pass (a later redelivery pass, after a
  backoff, may try again — that is a new pass, not a third copy).
  Skipped/unavailable surfaces never consume the failover.
* **Groups never get the personal copy.**  A group surface is not a
  personal delivery target.  Groups may receive at most one aggregate
  summary per event+group, claimed under a separate group scope
  (:meth:`NotificationLedger.claim_group_summary`).
* **Own notifications are not conversation.**
  :func:`is_own_system_notification` recognises meta-stamped, ledger-
  recorded, banner/stamp-formatted and economy/system-templated
  messages so the gateway (and, via the same predicate, the runtime)
  never feeds Devon her own notifications as a turn.

Storage is one lazily-created table in the caller's database (the same
shape as ``gateway_drops``), a standalone SQLite file when a path is
given (cross-process), or a process-shared in-memory ledger when no
database exists (CLI contexts still dedupe within the process).
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from ...core.logging_setup import get_logger
from .send_retry import (
    DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS,
    classify_send_outcome,
)

__all__ = [
    "NotificationLedger",
    "ClaimResult",
    "DeliveryResult",
    "canonical_event_key",
    "classify_notification",
    "content_fingerprint",
    "normalize_notification_text",
    "surface_preference",
    "rank_surfaces",
    "is_group_chat_id",
    "platform_family",
    "destination_scope",
    "group_scope_token",
    "is_own_account_surface",
    "is_bot_surface",
    "ephemeral_outcome_unknown",
    "redact_phones",
    "is_own_system_notification",
    "mark_system_notification",
    "notification_ledger_for",
    "shared_memory_ledger",
    "DEFAULT_SURFACE_PREFERENCE",
    "NOTIFICATION_CLASSES",
    "STATE_CLAIMED",
    "STATE_DELIVERED",
    "STATE_FAILED",
    "STATE_EXHAUSTED",
    "STATE_UNKNOWN",
    "DEFAULT_UNKNOWN_TTL_SECONDS",
    "STATE_DELIVERY_UNKNOWN",
    "STATE_QUEUED",
    "STATE_DELIVERY_UNKNOWN_ESCALATED",
    "STATE_QUEUED_ESCALATED",
    "STATE_SUPPRESSED",
]

_log = get_logger(__name__)

STATE_CLAIMED = "claimed"
STATE_DELIVERED = "delivered"
STATE_FAILED = "failed"          # one real failure; one failover may claim
STATE_EXHAUSTED = "exhausted"    # preferred + failover both failed this pass
#: Nested stand-down (D5): a downstream claim proved the event
#: already delivered; this claim retires suppressed — never
#: stamped delivered (that would mint on someone else's send),
#: never re-claimable inside retention.
STATE_SUPPRESSED = "suppressed"
# Wave 81 breaker slice C: a dispatched-but-unconfirmed send (ack
# lost, may already be live) and a bridge-down queued send (will
# land exactly once) are NAMED states, not a claim left in flight.
# A claimed row's lease expiry elects a takeover sender — applied
# to a maybe-live send that takeover is a blind duplicate. These
# states are never takeover/failover/fingerprint-expiry eligible:
# after DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS they escalate to
# the owner (``*_escalated``, surfaced once by
# escalate_stale_delivery_unknown) and only an explicit
# resolve_delivery_unknown verdict (landed / did not land) moves
# them. ``retry_after`` carries the escalation deadline and
# ``updated_at`` the moment the outcome became unknown.
STATE_DELIVERY_UNKNOWN = "delivery_unknown"
STATE_QUEUED = "queued"
STATE_DELIVERY_UNKNOWN_ESCALATED = "delivery_unknown_escalated"
STATE_QUEUED_ESCALATED = "queued_escalated"
#: States that must never be pruned, taken over or re-claimed.
STUCK_STATES = (STATE_DELIVERY_UNKNOWN, STATE_QUEUED,
                STATE_DELIVERY_UNKNOWN_ESCALATED,
                STATE_QUEUED_ESCALATED)
_ESCALATED_FOR = {STATE_DELIVERY_UNKNOWN:
                  STATE_DELIVERY_UNKNOWN_ESCALATED,
                  STATE_QUEUED: STATE_QUEUED_ESCALATED}
#: Provenance marker for wave-82 mark_unknown rows: error is
#: stored ``kind: reason``. Those rows expire into ONE
#: reconciliation claim; breaker mark_delivery_unknown rows
#: (raw reason) escalate and never blind-resend.
_UNKNOWN_MARKERS = ("delivery_unknown:", "queued:")


def _wave82_marked(row: dict[str, Any]) -> bool:
    return str(row.get("error") or "").startswith(
        _UNKNOWN_MARKERS)


#: D8: wave-82 reconciliation-claim regime is retired for
#: sparks/economy — those classes escalate to the owner and
#: never blind-resend, whatever mark the row carries.
_ESCALATE_ONLY_CLASSES = frozenset({"sparks", "economy"})


def _wave82_applies(row: dict[str, Any]) -> bool:
    return _wave82_marked(row) and str(
        row.get("notification_class") or "").strip().lower() \
        not in _ESCALATE_ONLY_CLASSES
#: Wave-82 name for the same dispatched-unconfirmed state.
#: One state, two marks: mark_unknown rows (error prefixed
#: ``kind:``) expire into one reconciliation claim after
#: DEFAULT_UNKNOWN_TTL_SECONDS; mark_delivery_unknown rows
#: (breaker, raw reason) escalate to the owner and are never
#: blind-resent. The prefix is the provenance marker.
STATE_UNKNOWN = STATE_DELIVERY_UNKNOWN

#: Notification classes the preference/fan-out policy distinguishes.
#: Producers may pass any class string; these are the ones with
#: first-class routing (the audited fan-out families).
NOTIFICATION_CLASSES = (
    "sparks", "mining", "economy", "pulse", "failure",
    "briefing", "watcher", "system", "general",
)

#: Default surface ranking.  Personal bot first (owner-only surface),
#: public/gated bot second, userbot last — it sends as the owner's own
#: account, so its copies read as the owner talking to herself and are
#: the ones Devon mistook for conversation.  Groups are absent on
#: purpose: a group is never a personal-delivery surface.
DEFAULT_SURFACE_PREFERENCE: tuple[str, ...] = (
    "telegram-personal",
    "telegram-bot",
    "whatsapp",
    "discord",
    "telegram",
    "sms",
    "webhook",
    "web",
    "local",
)

#: Fingerprint-identity window: identical content for the same person
#: inside this window is the same event re-fired, not a new event.
#: Matches the notifier's historical (kind, title) dedupe window.
DEFAULT_FINGERPRINT_WINDOW_SECONDS = 600.0
#: Outbound system-send fingerprint window (gateway double-send guard).
#: Shorter: it guards retries/quoted re-sends of one send, not events.
DEFAULT_OUTBOUND_WINDOW_SECONDS = 180.0
#: A claim whose sender died mid-send may be taken over after this.
DEFAULT_CLAIM_LEASE_SECONDS = 120.0
#: How long a delivery-unknown claim withholds failover before it
#: EXPIRES into reconciliation (wave 82). Wave 81 left such claims
#: merely "in flight": the 120s claim lease then let any re-claim
#: take over and send the duplicate the unknown state exists to
#: prevent — or, with no re-claim, the row sat claimed forever and
#: the event was silently never resolved. Now unknown is its own
#: state with its own deadline: inside it, re-claims are told
#: ``delivery_unknown`` (no copy); past it, exactly one
#: reconciliation send may claim (attempts < 2), and a second
#: unknown expiry exhausts the pass instead of looping forever.
#: Evidence (a bridge record / inbound echo) reconciles earlier
#: via :meth:`NotificationLedger.reconcile_unknown`.
DEFAULT_UNKNOWN_TTL_SECONDS = 900.0
#: After preferred+failover both fail, a fresh pass may claim after this
#: (the notifier's own redelivery backoff is >= 60s, so this never
#: blocks a legitimate redelivery while still stopping surface ping-pong).
DEFAULT_EXHAUSTED_RETRY_SECONDS = 60.0
#: Event-id rows are kept this long (exactly-once across restarts);
#: fingerprint rows expire with their window.  Pruned opportunistically.
RETENTION_SECONDS = 60.0 * 86400.0

_TABLE = "notification_ledger"
_DDL = f"""
CREATE TABLE IF NOT EXISTS {_TABLE} (
    person_key TEXT NOT NULL,
    event_key TEXT NOT NULL,
    notification_class TEXT NOT NULL DEFAULT 'general',
    fingerprint TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'claimed',
    surface TEXT NOT NULL DEFAULT '',
    chat_key TEXT NOT NULL DEFAULT '',
    claim_token TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    claimed_at REAL NOT NULL DEFAULT 0,
    delivered_at REAL NOT NULL DEFAULT 0,
    retry_after REAL NOT NULL DEFAULT 0,
    expires_at REAL NOT NULL DEFAULT 0,
    message_id TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (person_key, event_key)
)
"""
#: Pending personal notifications (wave 29): a member who never
#: started the public bot cannot be DM'd by it, and the userbot
#: must never bulk-DM as fallback.  The personal card queues here
#: (same shared DB, so any surface/process sees it) and delivers
#: when the user starts the bot — matched by dm_id (the id the
#: bot start arrives from) or by an unguessable deep-link token.
_PENDING_TABLE = "notification_pending"
_PENDING_DDL = f"""
CREATE TABLE IF NOT EXISTS {_PENDING_TABLE} (
    pending_id TEXT PRIMARY KEY,
    person_key TEXT NOT NULL DEFAULT '',
    dm_id TEXT NOT NULL DEFAULT '',
    group_scope TEXT NOT NULL DEFAULT '',
    event_keys TEXT NOT NULL DEFAULT '[]',
    text TEXT NOT NULL DEFAULT '',
    buttons TEXT NOT NULL DEFAULT '[]',
    event_lines TEXT NOT NULL DEFAULT '[]',
    state TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL DEFAULT 0,
    expires_at REAL NOT NULL DEFAULT 0,
    delivered_at REAL NOT NULL DEFAULT 0
)
"""
_INDEX_DDL = (
    f"CREATE INDEX IF NOT EXISTS idx_{_TABLE}_fingerprint "
    f"ON {_TABLE} (fingerprint, updated_at)"
)

# ── text normalization / fingerprint ─────────────────────────────────────

_HTML_TAG = re.compile(r"<[^>]+>")
_MD_MARKS = re.compile(r"(\*\*|__|`{1,3}|~~)")
_QUOTE_PREFIX = re.compile(r"^\s*(?:>\s?|▎\s?|│\s?)+", re.M)
_WS = re.compile(r"\s+")
# The typography stamp (plain + sans-bold face) and banner decoration are
# presentation, not identity: the same event with/without them is one event.
_STAMP_LINE = re.compile(
    r"(?:powered by peacethefirst|𝗣𝗼𝘄𝗲𝗿𝗲𝗱 𝗯𝘆 𝗽𝗲𝗮𝗰𝗲𝘁𝗵𝗲𝗳𝗶𝗿𝘀𝘁)"
    # Wave 29: rendered cards close the stamp with markup
    # (``_𝗣𝗼𝘄…_`` WhatsApp, ``<i>𝗣𝗼𝘄…</i>`` Telegram) — the
    # old ``\s*$`` anchor never matched a real card, so Devon's
    # own sparks card read as conversation and she answered it.
    r"[\s_*`~]*(?:</?[a-z]+>)?[\s_*`~]*$",
    re.I,
)

# Phone/JID shapes that must never ride a quote, a card label or
# a fingerprint: international runs with spaces/dashes/dots/parens,
# WhatsApp JIDs/LIDs, and bare long digit runs.
_PHONE_RE = re.compile(
    r"(?:\+?\d[\d\s\-.()]{6,}\d"
    r"(?:@[a-z.]+)?|\d{7,}@(?:s\.whatsapp\.net|lid|g\.us))")


def redact_phones(text: Any) -> str:
    """Replace phone/JID-shaped runs with ``[number hidden]``.

    Quoted sparks cards carried the member's raw number into the
    group (quote header / label / brain context) and Devon echoed
    it.  Redaction at quote-stamp, card-render and system-send
    boundaries means the number never enters those surfaces at
    all.  Short numbers (amounts, streaks, counts) are untouched:
    a run needs 8+ digit-ish characters."""
    def _sub(m: re.Match) -> str:
        digits = sum(ch.isdigit() for ch in m.group(0))
        return "[number hidden]" if digits >= 8 else m.group(0)
    return _PHONE_RE.sub(_sub, str(text or ""))


def is_own_account_surface(platform: Any) -> bool:
    """True when a surface speaks AS the owner's own account
    (WhatsApp paired account, Telegram userbot): bulk-DMing group
    members from it reads as the owner personally texting every
    member — the wave-29 live bug.  Such surfaces never fan out
    DMs without explicit per-group opt-in."""
    p = str(platform or "").strip().lower()
    return p in ("whatsapp", "wa", "telegram", "telegram-userbot",
                 "userbot") or p.endswith("userbot")


def is_bot_surface(platform: Any) -> bool:
    """True for bot-account surfaces (public/personal Telegram
    bots, Discord bot): the only surfaces allowed to DM members
    by default, and even then only members who started the bot
    (or via ephemeral in-group delivery — see economy_jobs)."""
    p = str(platform or "").strip().lower()
    return "bot" in p or p in ("discord", "slack")


def ephemeral_outcome_unknown(result: Any) -> bool:
    """True when an ephemeral send may already be live (wave 86,
    breaker F8): explicit delivery_unknown/queued flags, or an
    error that is not a clean terminal refusal. Adapters flatten
    a lost ack into ``{"ok": False, "error": ...}`` with no flag,
    so a timeout/connection/5xx/unclassifiable error must NOT
    fall through to a DM copy; only a terminal refusal (400/403,
    not-admin, bad request — Telegram provably did not accept
    it) earns the DM fallback."""
    if result is None:
        return False
    if isinstance(result, dict):
        if result.get("ok"):
            return False
        if result.get("delivery_unknown") or result.get("queued"):
            return True
        error: Any = str(result.get("error") or "")
        if not error:
            return True
    elif isinstance(result, BaseException):
        if getattr(result, "delivery_unknown", False) \
                or getattr(result, "queued", False):
            return True
        error = result
    else:
        if getattr(result, "ok", False):
            return False
        if getattr(result, "delivery_unknown", False) \
                or getattr(result, "queued", False):
            return True
        error = str(getattr(result, "error", "") or "")
        if not error:
            return True
    from .send_retry import classify_send_outcome

    return classify_send_outcome(error) != "failed_terminal"


def normalize_notification_text(text: Any) -> str:
    """Canonical form for fingerprinting: HTML/markdown/quote/stamp
    decoration stripped, whitespace collapsed, case-folded.  A quoted
    re-send of a notification normalizes to the original — that is the
    double-send shape this must collapse."""
    body = html.unescape(str(text or ""))
    body = redact_phones(body)
    body = _HTML_TAG.sub(" ", body)
    body = _QUOTE_PREFIX.sub("", body)
    body = _MD_MARKS.sub("", body)
    body = _STAMP_LINE.sub("", body.strip())
    return _WS.sub(" ", body).strip().casefold()


def content_fingerprint(*parts: Any) -> str:
    """Stable fingerprint of normalized content parts."""
    joined = "\x1f".join(
        normalize_notification_text(p) for p in parts
        if normalize_notification_text(p))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:32]


def canonical_event_key(
    *,
    event_id: str = "",
    notification_class: str = "general",
    title: str = "",
    body: str = "",
    text: str = "",
    fingerprint: str = "",
) -> str:
    """The one identity every surface/process computes for an event.

    A producer-supplied ``event_id`` is canonical forever (``id:...``);
    without one, identity is the content fingerprint (``fp:...``) and
    the ledger applies the dedupe window to it."""
    eid = str(event_id or "").strip()
    if eid:
        return f"id:{eid}"
    fp = str(fingerprint or "").strip() or content_fingerprint(
        notification_class, title, body or text)
    return f"fp:{fp}"


# ── classification ───────────────────────────────────────────────────────

_CLASS_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mining", ("mining", "mine", "hashrate", "⛏")),
    ("sparks", ("sparks", "daily claim", "claim", "✨", "🪙")),
    ("pulse", ("pulse", "morning pulse", "daily pulse")),
    ("failure", ("failure", "failed", "error", "crash", "dead-letter",
                 "❌", "🚨", "⚠️")),
    ("briefing", ("briefing", "digest")),
    ("watcher", ("watcher", "watch", "price_alert", "alert")),
    ("economy", ("economy", "balance", "quest", "shop", "gift")),
)


def classify_notification(
    kind: str = "", title: str = "", body: str = "",
    *, output_kind: str | None = None,
    explicit: str = "",
) -> str:
    """Map a producer kind/title to a notification class for routing.

    Explicit class wins; then the kind itself when it already names a
    class; then audited fan-out families (sparks/mining/pulse/failure
    banners) by keyword.  Unknown kinds are ``general`` — still
    exactly-once, just default-ranked."""
    if explicit and str(explicit).strip():
        return str(explicit).strip().lower()
    kind_l = str(kind or "").strip().lower()
    if kind_l in NOTIFICATION_CLASSES and kind_l not in (
            "system", "general"):
        return kind_l
    haystack = " ".join(
        str(x or "").lower()
        for x in (kind, output_kind or "", title, body[:200]))
    for cls, hints in _CLASS_HINTS:
        if any(h in haystack for h in hints):
            return cls
    if kind_l in ("system", "immune", "watchtower", "backup", "ops",
                  "monitor", "update", "trial", "offline-sync"):
        return "system"
    return "general"


# ── surface preference ───────────────────────────────────────────────────

def _parse_surface_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(s).strip().lower() for s in raw if str(s).strip()]
    return [s.strip().lower() for s in str(raw).split(",") if s.strip()]


def surface_preference(
    notification_class: str = "general",
    preferences: Any = None,
) -> list[str]:
    """Owner's ranked surfaces for a class.

    Resolution order: explicit ``preferences`` (dict class->list/"a,b",
    with ``"*"``/``"default"`` fallback, or a bare list), then
    ``NM_NOTIFY_SURFACES_<CLASS>``, then ``NM_NOTIFY_SURFACES``, then
    :data:`DEFAULT_SURFACE_PREFERENCE`.  Unlisted surfaces rank after
    listed ones (stable), never before."""
    cls = str(notification_class or "general").strip().lower()
    if isinstance(preferences, dict):
        for key in (cls, "*", "default"):
            ranked = _parse_surface_list(preferences.get(key))
            if ranked:
                return ranked
    elif preferences is not None:
        ranked = _parse_surface_list(preferences)
        if ranked:
            return ranked
    for env_key in (f"NM_NOTIFY_SURFACES_{cls.upper().replace('-', '_')}",
                    "NM_NOTIFY_SURFACES"):
        ranked = _parse_surface_list(os.environ.get(env_key, ""))
        if ranked:
            return ranked
    return list(DEFAULT_SURFACE_PREFERENCE)


def rank_surfaces(
    surfaces: Iterable[str],
    notification_class: str = "general",
    preferences: Any = None,
) -> list[str]:
    """``surfaces`` sorted by the owner's preference for the class."""
    ranked = surface_preference(notification_class, preferences)
    order = {name: i for i, name in enumerate(ranked)}
    return sorted(
        (str(s or "").strip().lower() for s in surfaces),
        key=lambda s: (order.get(s, len(order)), s))


#: WhatsApp JID domains that name a room/feed, never a person:
#: groups, newsletter channels and broadcast/status lists.  A
#: personal copy addressed to one of these lands in front of the
#: whole room (wave-56 audit D1: only negative Telegram ids were
#: recognised, so a WA group read as a DM).
_GROUP_JID_SUFFIXES = ("@g.us", "@newsletter", "@broadcast")


def is_group_chat_id(chat_id: Any, kind: str = "") -> bool:
    """True when a destination is a group/channel, not a person DM.

    Shape first: Telegram group ids are negative (``-100...``
    supergroups) and WhatsApp group/channel JIDs end in
    ``@g.us`` / ``@newsletter`` / ``@broadcast`` — neither shape
    can be a DM whatever a caller labelled it, so shape wins over
    an explicit ``kind="dm"``.  ``kind`` decides only ambiguous
    ids (a positive Discord channel id vs a Discord DM id are
    indistinguishable by shape; the caller that knows passes
    ``kind="group"``).  Accepts a bare id or a ``platform:id``
    chat key."""
    cid = str(chat_id or "").strip()
    head, sep, tail = cid.partition(":")
    if sep and tail and head.replace("-", "").isalpha():
        cid = tail.strip()
    if cid.lower().endswith(_GROUP_JID_SUFFIXES):
        return True
    if cid.startswith("-") and cid[1:].isdigit():
        return True
    k = str(kind or "").strip().lower()
    if k in ("group", "supergroup", "channel", "community"):
        return True
    return False


def platform_family(platform: Any) -> str:
    """The destination namespace a surface belongs to.

    Telegram-family surfaces (personal bot, public bot, userbot,
    MTProto variants) are views of ONE chat namespace: the same
    chat id on each is the same destination.  Every other
    platform is its own namespace — ``discord:111`` and
    ``telegram:111`` are different destinations that happen to
    share digits (wave-56 audit D3/D4).  WhatsApp aliases
    (``wa``) fold into ``whatsapp``."""
    p = str(platform or "").strip().lower()
    if p.startswith("telegram") or p in ("tg", "userbot"):
        return "telegram"
    if p in ("whatsapp", "wa") or p.startswith(("whatsapp-", "wa-")):
        return "whatsapp"
    return p


def destination_scope(platform: Any, chat_id: Any) -> str:
    """Canonical exactly-once scope for one destination:
    ``<platform-family>:<chat id>``.

    Telegram-family surfaces fold into one scope (one chat, many
    views); whatsapp/discord/web/... keep their platform, so a
    numeric id collision across platforms never suppresses a
    distinct delivery.  WhatsApp DM JIDs canonicalise to their
    phone digits (``234…@s.whatsapp.net`` and bare ``234…`` are
    one destination; a ``:device`` suffix is not a destination),
    while group/channel JIDs keep their suffix — they are a
    different destination from any DM with the same digits."""
    cid = str(chat_id or "").strip()
    family = platform_family(platform)
    head, sep, tail = cid.partition(":")
    if sep and tail and head.replace("-", "").isalpha():
        # A full chat key was passed: its platform names the
        # namespace when the caller did not.
        if not family:
            family = platform_family(head)
        if platform_family(head) == family:
            cid = tail.strip()
    if family == "whatsapp" and cid.lower().endswith(
            "@s.whatsapp.net"):
        cid = cid[: -len("@s.whatsapp.net")].split(":", 1)[0]
    return f"{family}:{cid}" if family else cid


def group_scope_token(group_key: Any) -> str:
    """Compact group scope for claim-button actions:
    ``#<8 hex of sha256(group_key)>``.  A full group key in a
    callback busts Telegram's 47-byte payload budget on long
    quest ids / WhatsApp JIDs (wave 63); the handler resolves
    the token against stored rooms the tapper belongs to, so
    the token alone grants nothing."""
    return "#" + hashlib.sha256(
        str(group_key or "").encode()).hexdigest()[:8]


def _normalize_event_lines(event_lines: Any) -> list[dict[str, Any]]:
    """Canonical per-event lines for a pending aggregate card.

    Accepts a mapping ``event_key -> line`` (or ``-> {line,
    section, buttons}``) or an iterable of dicts / ``(event_key,
    line)`` pairs.  Entries with an empty ``event_key`` are card
    furniture (header/footer/Home button): they ride every
    rendering.  Lines are phone-redacted at rest, like the card
    text.  This is the record that lets delivery render ONLY the
    undelivered lines when some events were already delivered
    elsewhere (wave-56 audit D6) instead of re-sending the whole
    opaque aggregate."""
    entries: list[dict[str, Any]] = []
    if not event_lines:
        return entries
    if isinstance(event_lines, dict):
        items = [{"event_key": k, **(v if isinstance(v, dict)
                                     else {"line": v})}
                 for k, v in event_lines.items()]
    else:
        items = []
        for item in event_lines:
            if isinstance(item, dict):
                items.append(item)
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                items.append({"event_key": item[0], "line": item[1]})
    for item in items:
        buttons = []
        for btn in item.get("buttons") or []:
            if isinstance(btn, (list, tuple)) and len(btn) >= 2:
                buttons.append([str(btn[0]), str(btn[1])])
        entries.append({
            "event_key": str(item.get("event_key") or ""),
            "line": redact_phones(item.get("line") or ""),
            "section": str(item.get("section") or ""),
            "buttons": buttons,
        })
    return entries


# ── claim / delivery results ─────────────────────────────────────────────

@dataclass
class ClaimResult:
    """Verdict of one atomic claim attempt.

    ``claimed`` True means the caller is the ONE sender and must call
    :meth:`NotificationLedger.mark_delivered` or ``mark_failed`` with
    ``token``.  False means do not send: ``reason`` is
    ``already_delivered`` (terminal — the person has it),
    ``in_flight`` (another surface/process is sending it now),
    ``exhausted`` (preferred+failover already failed this pass) or
    ``ledger_unavailable`` (fail-open: caller may send, dedupe could
    not be proven — recorded, never silent)."""
    claimed: bool
    reason: str
    token: str = ""
    state: str = ""
    surface: str = ""            # winning/delivering surface, when known
    message_id: str = ""
    attempts: int = 0
    failover: bool = False       # this claim is the one allowed failover
    event_key: str = ""
    person_key: str = ""
    #: Stuck-outcome surfacing (slice C): why it is unknown, how
    #: long it has been unknown, and when it escalates to owner.
    error: str = ""
    age_s: float = 0.0
    escalate_at: float = 0.0
    #: True when THIS claim() call won the opportunistic
    #: escalation CAS — the caller owns the owner notice; the
    #: alarm is never eaten by a later sweep finding nothing.
    escalated_now: bool = False

    @property
    def escalated(self) -> bool:
        return self.state in _ESCALATED_FOR.values()

    @property
    def verdict(self) -> str:
        """SendVerdict-shaped suppression verdict for losers."""
        if self.claimed:
            return ""
        if self.reason in ("already_delivered", "in_flight",
                           "exhausted") or self.state in STUCK_STATES:
            return self.state if self.state in STUCK_STATES \
                else self.reason
        return "delivery_unknown"

    @property
    def already_delivered(self) -> bool:
        return self.reason == "already_delivered"

    @property
    def delivery_unknown(self) -> bool:
        return self.state in (STATE_DELIVERY_UNKNOWN,
                              STATE_DELIVERY_UNKNOWN_ESCALATED)

    @property
    def queued(self) -> bool:
        return self.state in (STATE_QUEUED, STATE_QUEUED_ESCALATED)


@dataclass
class DeliveryResult:
    """Outcome of :meth:`NotificationLedger.deliver_once`."""
    delivered: bool = False
    suppressed: bool = False     # already delivered / in flight elsewhere
    surface: str = ""
    message_id: str = ""
    error: str = ""
    attempts: list[dict[str, Any]] = field(default_factory=list)
    #: Named terminal-for-this-pass state (slice C):
    #: delivered / delivery_unknown / queued / failed / exhausted.
    state: str = ""
    delivery_unknown: bool = False
    queued: bool = False
    verdict: str = ""
    suppressed_reason: str = ""
    escalated: bool = False
    escalated_now: bool = False
    age_s: float = 0.0
    escalate_at: float = 0.0


# ── the ledger ───────────────────────────────────────────────────────────

class NotificationLedger:
    """Durable exactly-once claims, shared across surfaces/processes.

    ``db`` may be a nomorals ``Database`` (``execute``/``query_one``),
    a ``sqlite3.Connection``, or a filesystem path (its own WAL
    connection — the cross-process shape).  ``None`` gives a private
    in-memory ledger; use :func:`shared_memory_ledger` /
    :func:`notification_ledger_for` for the process-shared fallback."""

    def __init__(self, db: Any = None, *, clock: Callable[[], float] = time.time):
        self._clock = clock
        # RLock: _ensure() holds it while _execute() re-acquires.
        self._lock = threading.RLock()
        self._ready = False
        self._conn: sqlite3.Connection | None = None
        self._db = None
        if isinstance(db, (str, os.PathLike)):
            path = str(db)
            if path != ":memory:":
                parent = os.path.dirname(os.path.abspath(path))
                os.makedirs(parent, exist_ok=True)
            self._conn = sqlite3.connect(
                path, check_same_thread=False, timeout=30.0)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=10000")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        elif isinstance(db, sqlite3.Connection):
            self._conn = db
        elif db is not None and hasattr(db, "execute") and hasattr(db, "query_one"):
            self._db = db
        elif db is None:
            self._conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
        else:
            raise TypeError(f"unsupported ledger db: {type(db).__name__}")

    # -- storage primitives (one atomic statement each) --
    def _ensure(self) -> None:
        if self._ready:
            return
        with self._lock:
            if self._ready:
                return
            self._execute(_DDL)
            self._execute(_INDEX_DDL)
            self._execute(_PENDING_DDL)
            self._migrate_pending_event_lines()
            self._ready = True

    def _migrate_pending_event_lines(self) -> None:
        """Add ``event_lines`` to a pre-wave-56 pending table
        (CREATE TABLE IF NOT EXISTS never alters an existing
        table).  Per-event lines are what let a partially
        suppressed aggregate card render only its undelivered
        lines (audit D6); legacy rows keep ``'[]'`` and are held
        rather than re-sent whole on partial suppression."""
        try:
            if self._conn is not None:
                with self._lock:
                    cols = {str(r[1]) for r in self._conn.execute(
                        f"PRAGMA table_info({_PENDING_TABLE})")}
                if "event_lines" in cols:
                    return
            self._execute(
                f"ALTER TABLE {_PENDING_TABLE} ADD COLUMN "
                "event_lines TEXT NOT NULL DEFAULT '[]'")
        except Exception as exc:  # noqa: BLE001 - column may exist
            _log.debug("pending event_lines migration: %s", exc)

    def _execute(self, sql: str, params: tuple = ()) -> int:
        """Run one statement; return affected rowcount."""
        if self._conn is not None:
            with self._lock:
                cur = self._conn.execute(sql, params)
                self._conn.commit()
                return int(cur.rowcount or 0)
        cur = self._db.execute(sql, params)
        return int(getattr(cur, "rowcount", 0) or 0)

    def _row(self, person_key: str, event_key: str) -> dict[str, Any] | None:
        sql = f"SELECT * FROM {_TABLE} WHERE person_key = ? AND event_key = ?"
        if self._conn is not None:
            with self._lock:
                cur = self._conn.execute(sql, (person_key, event_key))
                row = cur.fetchone()
            if row is None:
                return None
            return dict(row) if not isinstance(row, dict) else row
        row = self._db.query_one(sql, (person_key, event_key))
        return dict(row) if row else None

    # -- stuck delivery_unknown / queued (slice C) --
    @staticmethod
    def _escalate_at(row: dict[str, Any]) -> float:
        deadline = float(row.get("retry_after") or 0)
        if deadline:
            return deadline
        # Legacy row (pre-slice-C mark): deadline derives from
        # when the outcome became unknown.
        return (float(row.get("updated_at") or 0)
                + DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS)

    def _stuck_dict(self, row: dict[str, Any],
                    moment: float) -> dict[str, Any]:
        state = str(row.get("state") or "")
        since = float(row.get("updated_at") or moment)
        return {
            "person_key": str(row.get("person_key") or ""),
            "event_key": str(row.get("event_key") or ""),
            "notification_class": str(
                row.get("notification_class") or ""),
            "state": state,
            "surface": str(row.get("surface") or ""),
            "chat_key": str(row.get("chat_key") or ""),
            "attempts": int(row.get("attempts") or 0),
            "message_id": str(row.get("message_id") or ""),
            "reason": redact_phones(str(row.get("error") or "")),
            "error": redact_phones(str(row.get("error") or "")),
            "unknown_since": since,
            "age_s": max(0.0, moment - since),
            "escalate_at": self._escalate_at(row),
            "escalated": state in _ESCALATED_FOR.values(),
        }

    def _escalate_row(self, row: dict[str, Any],
                      moment: float) -> bool:
        """CAS one due unknown/queued row to its escalated state.
        Exactly one caller wins — that winner owns the owner
        notification; expiry never frees a resend."""
        state = str(row.get("state") or "")
        # Legacy literal 'unknown' rows migrate to escalated.
        target = _ESCALATED_FOR.get(state) or (
            STATE_DELIVERY_UNKNOWN_ESCALATED
            if state == "unknown" else None)
        if target is None or _wave82_applies(row) \
                or moment < self._escalate_at(row):
            return False
        return bool(self._execute(
            f"UPDATE {_TABLE} SET state=? WHERE person_key=? "
            "AND event_key=? AND state=? AND updated_at=?",
            (target, str(row.get("person_key") or ""),
             str(row.get("event_key") or ""), state,
             float(row.get("updated_at") or 0))))

    # -- claim --
    def claim(
        self,
        *,
        person: str,
        event_key: str,
        notification_class: str = "general",
        fingerprint: str = "",
        surface: str = "",
        chat_key: str = "",
        window_seconds: float | None = None,
        lease_seconds: float = DEFAULT_CLAIM_LEASE_SECONDS,
        now: float | None = None,
    ) -> ClaimResult:
        """Atomically claim the right to deliver one event to one person.

        Fingerprint events (``fp:...``) expire after ``window_seconds``
        (default :data:`DEFAULT_FINGERPRINT_WINDOW_SECONDS`): the same
        content after the window is a new event.  Event-id events do
        not expire inside retention.  Never raises: a ledger failure is
        ``ledger_unavailable`` (fail-open, logged) — an alert must not
        be lost because dedupe storage broke, but the bound is named."""
        person_key = str(person or "owner").strip() or "owner"
        moment = self._clock() if now is None else float(now)
        is_fp = event_key.startswith("fp:")
        window = (DEFAULT_FINGERPRINT_WINDOW_SECONDS
                  if window_seconds is None else float(window_seconds))
        expires = moment + window if is_fp and window > 0 else 0.0
        token = uuid.uuid4().hex
        try:
            self._ensure()
            inserted = self._execute(
                f"INSERT INTO {_TABLE} (person_key, event_key, "
                "notification_class, fingerprint, state, surface, "
                "chat_key, claim_token, attempts, claimed_at, expires_at, "
                "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,1,?,?,?,?) "
                "ON CONFLICT(person_key, event_key) DO NOTHING",
                (person_key, event_key, notification_class,
                 fingerprint or (event_key[3:] if is_fp else ""),
                 STATE_CLAIMED, surface, chat_key, token,
                 moment, expires, moment, moment))
            if inserted:
                return ClaimResult(
                    claimed=True, reason="claimed", token=token,
                    state=STATE_CLAIMED, surface=surface, attempts=1,
                    event_key=event_key, person_key=person_key)
            row = self._row(person_key, event_key)
            if row is None:  # raced with a prune; one retry as fresh
                return self.claim(
                    person=person, event_key=event_key,
                    notification_class=notification_class,
                    fingerprint=fingerprint, surface=surface,
                    chat_key=chat_key, window_seconds=window_seconds,
                    lease_seconds=lease_seconds, now=moment)
            state = str(row.get("state") or "")
            if (state in STUCK_STATES or state == "unknown") and not (
                    state in (STATE_DELIVERY_UNKNOWN,
                              STATE_QUEUED)
                    and _wave82_applies(row)):
                # Never takeover, never fingerprint-expiry reclaim,
                # never failover: the send may already be live
                # (unknown) or already queued for its one delivery.
                # Past the deadline it escalates (named), it does
                # not become claimable again.
                escalated_now = self._escalate_row(row, moment)
                if escalated_now:
                    state = _ESCALATED_FOR.get(
                        state, STATE_DELIVERY_UNKNOWN_ESCALATED)
                    row = {**row, "state": state}
                elif state == "unknown":
                    state = STATE_DELIVERY_UNKNOWN
                    row = {**row, "state": state}
                stuck = self._stuck_dict(row, moment)
                return ClaimResult(
                    claimed=False, reason=state, state=state,
                    surface=str(row.get("surface") or ""),
                    message_id=str(row.get("message_id") or ""),
                    attempts=int(row.get("attempts") or 0),
                    event_key=event_key, person_key=person_key,
                    error=stuck["reason"], age_s=stuck["age_s"],
                    escalate_at=stuck["escalate_at"],
                    escalated_now=escalated_now)
            row_expires = float(row.get("expires_at") or 0)
            if row_expires and moment >= row_expires \
                    and state not in STUCK_STATES:
                # Fingerprint window passed: same content is a NEW
                # event.  CAS on the exact row we read so two racing
                # re-claims still elect one sender.
                won = self._execute(
                    f"UPDATE {_TABLE} SET state=?, surface=?, chat_key=?, "
                    "claim_token=?, attempts=1, claimed_at=?, "
                    "delivered_at=0, retry_after=0, expires_at=?, "
                    "message_id='', error='', notification_class=?, "
                    "fingerprint=?, updated_at=? "
                    "WHERE person_key=? AND event_key=? AND expires_at=? "
                    "AND expires_at > 0",
                    (STATE_CLAIMED, surface, chat_key, token, moment,
                     expires, notification_class,
                     fingerprint or (event_key[3:] if is_fp else ""),
                     moment, person_key, event_key, row_expires))
                if won:
                    return ClaimResult(
                        claimed=True, reason="claimed", token=token,
                        state=STATE_CLAIMED, surface=surface, attempts=1,
                        event_key=event_key, person_key=person_key)
                row = self._row(person_key, event_key) or row
                state = str(row.get("state") or "")
            if state in (STATE_DELIVERED, STATE_SUPPRESSED):
                return ClaimResult(
                    claimed=False, reason="already_delivered", state=state,
                    surface=str(row.get("surface") or ""),
                    message_id=str(row.get("message_id") or ""),
                    attempts=int(row.get("attempts") or 0),
                    event_key=event_key, person_key=person_key)
            if state == STATE_CLAIMED:
                claimed_at = float(row.get("claimed_at") or 0)
                if moment - claimed_at < float(lease_seconds):
                    return ClaimResult(
                        claimed=False, reason="in_flight", state=state,
                        surface=str(row.get("surface") or ""),
                        attempts=int(row.get("attempts") or 0),
                        event_key=event_key, person_key=person_key)
                # Sender died mid-send (lease expired): takeover, CAS
                # on the dead claim's token+timestamp.
                won = self._execute(
                    f"UPDATE {_TABLE} SET surface=?, chat_key=?, "
                    "claim_token=?, attempts=attempts+1, claimed_at=?, "
                    "updated_at=? WHERE person_key=? AND event_key=? "
                    "AND state=? AND claimed_at=?",
                    (surface, chat_key, token, moment, moment,
                     person_key, event_key, STATE_CLAIMED, claimed_at))
                if won:
                    return ClaimResult(
                        claimed=True, reason="claimed", token=token,
                        state=STATE_CLAIMED, surface=surface,
                        attempts=int(row.get("attempts") or 0) + 1,
                        failover=True,
                        event_key=event_key, person_key=person_key)
                return ClaimResult(
                    claimed=False, reason="in_flight", state=state,
                    surface=str(row.get("surface") or ""),
                    event_key=event_key, person_key=person_key)
            if state in (STATE_UNKNOWN, STATE_QUEUED):
                deadline = float(row.get("retry_after") or 0)
                if moment < deadline:
                    return ClaimResult(
                        claimed=False, reason="delivery_unknown",
                        state=state,
                        surface=str(row.get("surface") or ""),
                        attempts=int(row.get("attempts") or 0),
                        event_key=event_key, person_key=person_key)
                if int(row.get("attempts") or 0) >= 2:
                    # The reconciliation send ALSO went unknown and
                    # its deadline passed: exhaust, never loop
                    # unknown -> resend -> unknown forever.
                    self._execute(
                        f"UPDATE {_TABLE} SET state=?, retry_after=?, "
                        "updated_at=? WHERE person_key=? "
                        "AND event_key=? AND state=? "
                        "AND retry_after=?",
                        (STATE_EXHAUSTED,
                         moment + DEFAULT_EXHAUSTED_RETRY_SECONDS,
                         moment, person_key, event_key,
                         state, deadline))
                    return ClaimResult(
                        claimed=False, reason="exhausted",
                        state=STATE_EXHAUSTED,
                        surface=str(row.get("surface") or ""),
                        attempts=int(row.get("attempts") or 0),
                        event_key=event_key, person_key=person_key)
                # Deadline passed with no evidence either way:
                # exactly ONE reconciliation claim (CAS on the
                # deadline read), labelled failover so its own
                # failure exhausts rather than ping-ponging.
                won = self._execute(
                    f"UPDATE {_TABLE} SET state=?, surface=?, "
                    "chat_key=?, claim_token=?, claimed_at=?, "
                    "attempts=attempts+1, retry_after=0, "
                    "updated_at=? WHERE person_key=? "
                    "AND event_key=? AND state=? AND retry_after=?",
                    (STATE_CLAIMED, surface, chat_key, token,
                     moment, moment, person_key, event_key,
                     state, deadline))
                if won:
                    return ClaimResult(
                        claimed=True, reason="claimed", token=token,
                        state=STATE_CLAIMED, surface=surface,
                        attempts=int(row.get("attempts") or 0) + 1,
                        failover=True,
                        event_key=event_key, person_key=person_key)
                return ClaimResult(
                    claimed=False, reason="delivery_unknown",
                    state=state,
                    surface=str(row.get("surface") or ""),
                    event_key=event_key, person_key=person_key)
            if state == STATE_FAILED:
                # The ONE failover: CAS failed -> claimed.  Whoever
                # wins is the failover sender; everyone else stands down.
                won = self._execute(
                    f"UPDATE {_TABLE} SET state=?, surface=?, chat_key=?, "
                    "claim_token=?, attempts=attempts+1, claimed_at=?, "
                    "updated_at=? WHERE person_key=? AND event_key=? "
                    "AND state=?",
                    (STATE_CLAIMED, surface, chat_key, token, moment,
                     moment, person_key, event_key, STATE_FAILED))
                if won:
                    return ClaimResult(
                        claimed=True, reason="claimed", token=token,
                        state=STATE_CLAIMED, surface=surface,
                        attempts=int(row.get("attempts") or 0) + 1,
                        failover=True,
                        event_key=event_key, person_key=person_key)
                fresh = self._row(person_key, event_key) or row
                return ClaimResult(
                    claimed=False,
                    reason=("already_delivered"
                            if fresh.get("state") == STATE_DELIVERED
                            else "in_flight"),
                    state=str(fresh.get("state") or ""),
                    surface=str(fresh.get("surface") or ""),
                    message_id=str(fresh.get("message_id") or ""),
                    event_key=event_key, person_key=person_key)
            if state == STATE_EXHAUSTED:
                retry_after = float(row.get("retry_after") or 0)
                if moment < retry_after:
                    return ClaimResult(
                        claimed=False, reason="exhausted", state=state,
                        surface=str(row.get("surface") or ""),
                        attempts=int(row.get("attempts") or 0),
                        event_key=event_key, person_key=person_key)
                # Backoff passed: a fresh delivery pass (redelivery).
                won = self._execute(
                    f"UPDATE {_TABLE} SET state=?, surface=?, chat_key=?, "
                    "claim_token=?, attempts=1, claimed_at=?, "
                    "retry_after=0, error='', updated_at=? "
                    "WHERE person_key=? AND event_key=? AND state=? "
                    "AND retry_after=?",
                    (STATE_CLAIMED, surface, chat_key, token, moment,
                     moment, person_key, event_key, STATE_EXHAUSTED,
                     retry_after))
                if won:
                    return ClaimResult(
                        claimed=True, reason="claimed", token=token,
                        state=STATE_CLAIMED, surface=surface, attempts=1,
                        event_key=event_key, person_key=person_key)
                return ClaimResult(
                    claimed=False, reason="in_flight", state=state,
                    event_key=event_key, person_key=person_key)
            return ClaimResult(
                claimed=False, reason="in_flight", state=state,
                surface=str(row.get("surface") or ""),
                event_key=event_key, person_key=person_key)
        except Exception as exc:  # noqa: BLE001 - fail-open, never lose alert
            _log.warning("notification ledger claim failed (%s/%s): %s",
                         person_key, event_key, exc)
            return ClaimResult(
                claimed=True, reason="ledger_unavailable", token="",
                state="", surface=surface,
                event_key=event_key, person_key=person_key)

    def mark_delivered(
        self, claim: ClaimResult, *, message_id: str = "",
        surface: str = "", now: float | None = None,
    ) -> bool:
        """Record successful delivery for a claim.  Token-checked: a
        stale claimant (lease taken over) cannot overwrite the winner."""
        if not claim.token:
            return False
        moment = self._clock() if now is None else float(now)
        try:
            self._ensure()
            return bool(self._execute(
                f"UPDATE {_TABLE} SET state=?, delivered_at=?, "
                "message_id=?, surface=CASE WHEN ? != '' THEN ? "
                "ELSE surface END, error='', updated_at=? "
                "WHERE person_key=? AND event_key=? AND claim_token=? "
                "AND state=?",
                (STATE_DELIVERED, moment, str(message_id or ""),
                 surface, surface, moment,
                 claim.person_key, claim.event_key, claim.token,
                 STATE_CLAIMED)))
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification ledger mark_delivered failed: %s", exc)
            return False

    def mark_suppressed(
        self, claim: ClaimResult, *, reason: str = "already_delivered",
        message_id: str = "", now: float | None = None,
    ) -> bool:
        """Retire a claim whose nested send stood down (D5).

        The winner delivered; this claim is suppressed, NOT
        stamped delivered, and never re-claimable inside
        retention.  Token-checked like the other marks."""
        if not claim.token:
            return False
        moment = self._clock() if now is None else float(now)
        try:
            self._ensure()
            return bool(self._execute(
                f"UPDATE {_TABLE} SET state=?, message_id=?, "
                "error=?, updated_at=? WHERE person_key=? "
                "AND event_key=? AND claim_token=? AND state=?",
                (STATE_SUPPRESSED, str(message_id or ""),
                 f"suppressed:{reason}"[:300], moment,
                 claim.person_key, claim.event_key, claim.token,
                 STATE_CLAIMED)))
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification ledger mark_suppressed "
                         "failed: %s", exc)
            return False

    def mark_failed(
        self, claim: ClaimResult, *, error: str = "",
        retry_after_seconds: float = DEFAULT_EXHAUSTED_RETRY_SECONDS,
        now: float | None = None,
    ) -> str:
        """Record a real send failure.  First failure opens the ONE
        failover (``failed``); a failover's failure exhausts the pass
        (``exhausted`` until the retry backoff).  Returns the new state."""
        if not claim.token:
            return ""
        moment = self._clock() if now is None else float(now)
        new_state = STATE_EXHAUSTED if claim.failover else STATE_FAILED
        retry_after = (moment + float(retry_after_seconds)
                       if new_state == STATE_EXHAUSTED else 0.0)
        try:
            self._ensure()
            won = self._execute(
                f"UPDATE {_TABLE} SET state=?, error=?, retry_after=?, "
                "updated_at=? WHERE person_key=? AND event_key=? "
                "AND claim_token=? AND state=?",
                (new_state, str(error or "")[:300], retry_after, moment,
                 claim.person_key, claim.event_key, claim.token,
                 STATE_CLAIMED))
            return new_state if won else ""
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification ledger mark_failed failed: %s", exc)
            return ""

    def mark_unknown(
        self, claim: ClaimResult, *, error: str = "",
        kind: str = "delivery_unknown",
        ttl_seconds: float = DEFAULT_UNKNOWN_TTL_SECONDS,
        now: float | None = None,
    ) -> str:
        """Record a dispatched-but-unconfirmed send (wave 82).

        The claim leaves ``claimed`` for ``unknown`` with a
        reconciliation deadline (``retry_after``): failover is
        withheld until the deadline — the copy may already be
        live — and the state is visible/expirable instead of a
        claim that looks merely in flight until its 120s lease
        lets a takeover duplicate it. Token-checked like the
        other marks. Returns the new state or ""."""
        if not claim.token:
            return ""
        moment = self._clock() if now is None else float(now)
        label = str(kind or "delivery_unknown").strip() \
            or "delivery_unknown"
        new_state = (STATE_QUEUED if label == "queued"
                     else STATE_UNKNOWN)
        try:
            self._ensure()
            won = self._execute(
                f"UPDATE {_TABLE} SET state=?, error=?, "
                "retry_after=?, updated_at=? WHERE person_key=? "
                "AND event_key=? AND claim_token=? AND state=?",
                (new_state,
                 f"{label}: {str(error or '')}"[:300],
                 moment + max(0.0, float(ttl_seconds)), moment,
                 claim.person_key, claim.event_key, claim.token,
                 STATE_CLAIMED))
            return new_state if won else ""
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification ledger mark_unknown "
                         "failed: %s", exc)
            return ""

    def reconcile_unknown(
        self, *, person: str, event_key: str, delivered: bool,
        message_id: str = "", surface: str = "",
        now: float | None = None,
    ) -> str:
        """Resolve an ``unknown`` claim from EVIDENCE (wave 82):
        a bridge record / inbound echo proving delivery, or a
        definitive no-trace verdict. ``delivered`` lands the row
        terminal; not-delivered opens the ONE failover
        (``failed``) immediately instead of waiting out the
        deadline. CAS on the unknown state — a row already
        reconciled/expired is untouched. Returns the new state
        or "" when there was no unknown row to resolve."""
        moment = self._clock() if now is None else float(now)
        new_state = STATE_DELIVERED if delivered else STATE_FAILED
        try:
            self._ensure()
            won = self._execute(
                f"UPDATE {_TABLE} SET state=?, delivered_at=?, "
                "message_id=CASE WHEN ? != '' THEN ? "
                "ELSE message_id END, "
                "surface=CASE WHEN ? != '' THEN ? ELSE surface END, "
                "retry_after=0, updated_at=? WHERE person_key=? "
                "AND event_key=? AND state IN (?, ?)",
                (new_state, moment if delivered else 0.0,
                 str(message_id or ""), str(message_id or ""),
                 surface, surface, moment,
                 str(person or ""), str(event_key or ""),
                 STATE_UNKNOWN, STATE_QUEUED))
            return new_state if won else ""
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification ledger reconcile_unknown "
                         "failed: %s", exc)
            return ""

    def sweep_expired_unknown(
        self, *, now: float | None = None,
    ) -> dict[str, int]:
        """Expire every ``unknown`` row past its deadline (wave
        82) even when nobody re-claims the event: first unknowns
        become ``failed`` (the one reconciliation failover may
        claim), second unknowns become ``exhausted``. Without
        the sweep an un-re-claimed unknown sat unresolved
        forever — neither delivered, failed, nor visible as
        expired. Returns counts by landing state."""
        moment = self._clock() if now is None else float(now)
        counts = {"failed": 0, "exhausted": 0}
        try:
            self._ensure()
            marker = ("(error LIKE 'delivery_unknown:%' "
                      "OR error LIKE 'queued:%') "
                      "AND notification_class NOT IN "
                      "('sparks', 'economy')")
            counts["failed"] = self._execute(
                f"UPDATE {_TABLE} SET state=?, retry_after=0, "
                "updated_at=? WHERE state IN (?, ?) "
                f"AND {marker} AND retry_after > 0 "
                "AND retry_after <= ? AND attempts < 2",
                (STATE_FAILED, moment, STATE_UNKNOWN,
                 STATE_QUEUED, moment))
            counts["exhausted"] = self._execute(
                f"UPDATE {_TABLE} SET state=?, retry_after=?, "
                "updated_at=? WHERE state IN (?, ?) "
                f"AND {marker} AND retry_after > 0 "
                "AND retry_after <= ? AND attempts >= 2",
                (STATE_EXHAUSTED,
                 moment + DEFAULT_EXHAUSTED_RETRY_SECONDS,
                 moment, STATE_UNKNOWN, STATE_QUEUED, moment))
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification ledger sweep_expired_"
                         "unknown failed: %s", exc)
        return counts

    def mark_delivery_unknown(
        self, claim: ClaimResult, *, error: str = "",
        queued: bool = False,
        escalate_after_seconds: float = (
            DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS),
        now: float | None = None,
    ) -> str:
        """Park a claim as ``delivery_unknown`` (ack lost, may be
        live) or ``queued`` (in an adapter outbox, lands once).

        This is the call every exactly-once caller must make
        instead of leaving the claim in flight: a claimed row's
        lease expiry elects a takeover sender, which for a
        maybe-live send is a blind duplicate. Token-checked;
        returns the new state or ""."""
        if not claim.token:
            return ""
        moment = self._clock() if now is None else float(now)
        new_state = STATE_QUEUED if queued else STATE_DELIVERY_UNKNOWN
        try:
            self._ensure()
            won = self._execute(
                f"UPDATE {_TABLE} SET state=?, error=?, retry_after=?, "
                "updated_at=? WHERE person_key=? AND event_key=? "
                "AND claim_token=? AND state=?",
                (new_state, (("ack: " + str(error))
                             if str(error or "").startswith(
                                 _UNKNOWN_MARKERS)
                             else str(error or new_state))[:300],
                 moment + max(0.0, float(escalate_after_seconds)),
                 moment, claim.person_key, claim.event_key,
                 claim.token, STATE_CLAIMED))
            if won:
                _log.warning(
                    "notification %s for %s on %s: %s — escalates "
                    "to owner at +%.0fs if unresolved, never "
                    "blind-resent", new_state, claim.person_key,
                    claim.surface or "?", str(error or "")[:120],
                    float(escalate_after_seconds))
            return new_state if won else ""
        except Exception as exc:  # noqa: BLE001
            _log.warning(
                "notification ledger mark_delivery_unknown "
                "failed: %s", exc)
            return ""

    def stuck_deliveries(
        self, *, now: float | None = None, limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Unknown/queued/escalated rows with age + reason — the
        owner-facing stuck list. Read-only; oldest first."""
        moment = self._clock() if now is None else float(now)
        try:
            self._ensure()
            marks = ",".join("?" * len(STUCK_STATES))
            rows = self._select(
                f"SELECT * FROM {_TABLE} WHERE state IN ({marks}) "
                "ORDER BY updated_at LIMIT ?",
                (*STUCK_STATES, max(1, int(limit))))
            return [self._stuck_dict(r, moment) for r in rows]
        except Exception as exc:  # noqa: BLE001 - surfacing is best-effort
            _log.warning("notification ledger stuck list failed: %s",
                         exc)
            return []

    def escalate_stale_delivery_unknown(
        self, *, now: float | None = None, limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Escalate every due unknown/queued row to its named
        ``*_escalated`` state and return the newly escalated
        rows (age + reason) — the notify-the-owner-once list.
        A second sweep returns []; escalation never frees a
        resend and never drops the row."""
        moment = self._clock() if now is None else float(now)
        out: list[dict[str, Any]] = []
        try:
            self._ensure()
            rows = self._select(
                f"SELECT * FROM {_TABLE} WHERE state IN (?, ?, ?) "
                "ORDER BY updated_at LIMIT ?",
                (STATE_DELIVERY_UNKNOWN, STATE_QUEUED, "unknown",
                 max(1, int(limit)) * 5))
            for row in rows:
                if len(out) >= max(1, int(limit)):
                    break
                if self._escalate_row(row, moment):
                    escalated = {**row,
                                 "state": _ESCALATED_FOR.get(
                                     str(row.get("state")),
                                     STATE_DELIVERY_UNKNOWN_ESCALATED)}
                    entry = self._stuck_dict(escalated, moment)
                    out.append(entry)
                    _log.warning(
                        "notification ESCALATED %s for %s on %s "
                        "(%.0fs unknown): %s — owner resolution "
                        "needed, not resent", entry["state"],
                        entry["person_key"], entry["surface"] or "?",
                        entry["age_s"], entry["reason"][:120])
            return out
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification ledger escalation failed: %s",
                         exc)
            return out

    def resolve_delivery_unknown(
        self, person: str, event_key: str, *, delivered: bool,
        message_id: str = "", now: float | None = None,
    ) -> str:
        """Owner/reconciler verdict for a stuck row.

        ``delivered=True`` (it landed) -> ``delivered``, terminal.
        ``delivered=False`` (proven not landed) -> ``failed``,
        which opens exactly one failover claim — an informed
        resend, never a blind one. Returns the new state, or ""
        when the row is not stuck."""
        moment = self._clock() if now is None else float(now)
        person_key = str(person or "owner").strip() or "owner"
        try:
            self._ensure()
            row = self._row(person_key, event_key)
            if row is None or str(row.get("state")) not in STUCK_STATES:
                return ""
            marks = ",".join("?" * len(STUCK_STATES))
            if delivered:
                won = self._execute(
                    f"UPDATE {_TABLE} SET state=?, delivered_at=?, "
                    "message_id=?, error='', retry_after=0, "
                    "updated_at=? WHERE person_key=? AND event_key=? "
                    f"AND state IN ({marks})",
                    (STATE_DELIVERED, moment, str(message_id or ""),
                     moment, person_key, event_key, *STUCK_STATES))
                return STATE_DELIVERED if won else ""
            reason = str(row.get("error") or "")
            won = self._execute(
                f"UPDATE {_TABLE} SET state=?, error=?, retry_after=0, "
                "updated_at=? WHERE person_key=? AND event_key=? "
                f"AND state IN ({marks})",
                (STATE_FAILED,
                 (reason + " [resolved: confirmed not delivered]"
                  ).strip()[:300],
                 moment, person_key, event_key, *STUCK_STATES))
            return STATE_FAILED if won else ""
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification ledger resolve failed: %s", exc)
            return ""

    # -- group aggregate scope --
    def claim_group_summary(
        self, *, group_key: str, event_key: str,
        notification_class: str = "general", surface: str = "",
        window_seconds: float | None = None,
        now: float | None = None,
    ) -> ClaimResult:
        """Claim the ONE aggregate summary a group may get for an event.
        Separate scope from personal delivery: the group summary never
        blocks (or duplicates) the person's own copy, and the personal
        copy never lands in the group.  The scope is the destination
        scope (:func:`destination_scope`): bot and userbot views of
        one Telegram group are one summary, not two, while a Discord
        channel and a Telegram group sharing digits are distinct
        groups with distinct summaries (wave-56 audit D4)."""
        key = str(group_key or "").strip()
        head, sep, tail = key.partition(":")
        if sep and tail and head.replace("-", "").isalpha():
            platform, group_id = head, tail
        else:
            platform, group_id = surface, key
        return self.claim(
            person=f"group:{destination_scope(platform, group_id)}",
            event_key=f"summary:{event_key}",
            notification_class=notification_class, surface=surface,
            chat_key=str(group_key), window_seconds=window_seconds,
            now=now)

    # -- outbound fingerprint scope (gateway double-send guard) --
    def claim_outbound(
        self, *, scope: str, text: str, surface: str = "",
        chat_key: str = "", event_id: str = "",
        window_seconds: float = DEFAULT_OUTBOUND_WINDOW_SECONDS,
        now: float | None = None,
    ) -> ClaimResult:
        """Claim one outbound system send at one destination.

        Identity: a producer ``event_id`` IS the event (wave-56
        audit D2) — two distinct events with identical rendered
        text both deliver, and a re-send of the same event is
        suppressed however its text was re-rendered.  Without an
        event id, identity is the content fingerprint inside the
        window: same normalized text to the same destination =
        a retry/quoted re-send, suppressed on every surface view
        of that destination.  The content fingerprint is stored
        either way, so the inbound echo is recognised as ours.

        Scope: the destination scope (:func:`destination_scope`)
        — telegram-family views of one chat fold together, other
        platforms keep their namespace (audit D3).  A bare scope
        is scoped by ``surface`` here; an already-scoped
        ``family:id`` scope passes through."""
        fp = content_fingerprint("outbound", text)
        eid = str(event_id or "").strip()
        if eid:
            event_key = eid if eid.startswith(("id:", "fp:")) \
                else f"id:{eid}"
        else:
            event_key = f"fp:{fp}"
        dest = str(scope or "").strip()
        if dest and ":" not in dest and surface:
            dest = destination_scope(surface, dest)
        return self.claim(
            person=f"outbound:{dest}", event_key=event_key,
            notification_class="system", fingerprint=fp, surface=surface,
            chat_key=chat_key, window_seconds=window_seconds, now=now)

    def lookup_fingerprint(
        self, fingerprint: str, *, within_seconds: float = 3600.0,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Most recent ledger row carrying this content fingerprint —
        how an inbound copy is recognised as our own notification even
        when it arrives on a surface that stamps no meta."""
        if not fingerprint:
            return None
        moment = self._clock() if now is None else float(now)
        try:
            self._ensure()
            sql = (f"SELECT * FROM {_TABLE} WHERE fingerprint = ? "
                   "AND updated_at >= ? ORDER BY updated_at DESC LIMIT 1")
            params = (fingerprint, moment - float(within_seconds))
            if self._conn is not None:
                with self._lock:
                    row = self._conn.execute(sql, params).fetchone()
                return dict(row) if row is not None else None
            row = self._db.query_one(sql, params)
            return dict(row) if row else None
        except Exception as exc:  # noqa: BLE001 - recognition is best-effort
            _log.debug("notification ledger fingerprint lookup failed: %s", exc)
            return None

    def release_claim(self, claim: ClaimResult) -> bool:
        """Release a claim without delivery/failure verdict — the
        tick-election mutex shape: the holder finished (its own
        per-event claims carry the exactly-once verdicts), so the
        election row goes away and a later tick may elect again.
        Token-checked; a taken-over claim cannot release the
        winner's row."""
        if not claim.token:
            return False
        try:
            self._ensure()
            return bool(self._execute(
                f"DELETE FROM {_TABLE} WHERE person_key=? "
                "AND event_key=? AND claim_token=? AND state=?",
                (claim.person_key, claim.event_key, claim.token,
                 STATE_CLAIMED)))
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification ledger release failed: %s", exc)
            return False

    # -- pending personal queue (start-the-bot delivery) --
    def queue_pending(
        self, *, person_key: str, dm_id: str, group_scope: str,
        event_keys: Iterable[str], text: str,
        buttons: Any = None, event_lines: Any = None,
        ttl_seconds: float = 7 * 86400.0,
        now: float | None = None,
    ) -> str:
        """Queue one personal card for start-the-bot delivery.
        Idempotent per (person, event set): re-queueing the same
        events returns the existing pending id, never a second
        copy.  Re-queueing after the card EXPIRED revives it
        (fresh expiry/text/buttons/lines) — it was never
        delivered, so losing it silently was audit D5; a
        DELIVERED card never revives.  ``event_lines`` records
        the per-event lines (see :func:`_normalize_event_lines`)
        so partial suppression at delivery renders only the
        undelivered lines (audit D6).  Returns the pending id
        (deep-link token) or ''."""
        moment = self._clock() if now is None else float(now)
        events = sorted(str(e) for e in event_keys if str(e))
        digest = hashlib.sha256(
            f"{person_key}|{group_scope}|"
            f"{'|'.join(events) or content_fingerprint(text)}"
            .encode()).hexdigest()[:24]
        pending_id = f"sparks_{digest}"
        lines_json = json.dumps(_normalize_event_lines(event_lines))
        try:
            self._ensure()
            self._execute(
                f"INSERT INTO {_PENDING_TABLE} (pending_id, "
                "person_key, dm_id, group_scope, event_keys, text, "
                "buttons, event_lines, state, created_at, expires_at) "
                "VALUES (?,?,?,?,?,?,?,?, 'pending',?,?) "
                "ON CONFLICT(pending_id) DO UPDATE SET "
                "text=excluded.text, buttons=excluded.buttons, "
                "dm_id=excluded.dm_id, "
                "event_lines=CASE WHEN excluded.event_lines != '[]' "
                "THEN excluded.event_lines ELSE event_lines END, "
                "state='pending', delivered_at=0, "
                "created_at=CASE WHEN state='expired' "
                "THEN excluded.created_at ELSE created_at END, "
                "expires_at=excluded.expires_at "
                "WHERE state IN ('pending', 'expired')",
                (pending_id, str(person_key), str(dm_id),
                 str(group_scope), json.dumps(events),
                 redact_phones(text),
                 json.dumps(buttons or []), lines_json, moment,
                 moment + float(ttl_seconds)))
            return pending_id
        except Exception as exc:  # noqa: BLE001 - queue is best-effort
            _log.warning("notification pending queue failed: %s", exc)
            return ""

    def pending_for(
        self, *, dm_id: str = "", token: str = "",
        now: float | None = None, limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Live pending cards for a bot-start: matched by the
        sender's dm_id and/or the deep-link token.  Expired rows
        are retired, never delivered stale."""
        moment = self._clock() if now is None else float(now)
        try:
            self._ensure()
            self._execute(
                f"UPDATE {_PENDING_TABLE} SET state='expired' "
                "WHERE state='pending' AND expires_at > 0 "
                "AND expires_at < ?", (moment,))
            clauses, params = [], []
            if str(dm_id or "").strip():
                clauses.append("dm_id = ?")
                params.append(str(dm_id).strip())
            if str(token or "").strip():
                clauses.append("pending_id = ?")
                params.append(str(token).strip())
            if not clauses:
                return []
            sql = (f"SELECT * FROM {_PENDING_TABLE} "
                   "WHERE state='pending' AND ("
                   + " OR ".join(clauses)
                   + ") ORDER BY created_at LIMIT ?")
            params.append(int(limit))
            if self._conn is not None:
                with self._lock:
                    rows = self._conn.execute(
                        sql, tuple(params)).fetchall()
                return [dict(r) for r in rows]
            rows = self._db.query(sql, tuple(params)) \
                if hasattr(self._db, "query") else []
            return [dict(r) for r in (rows or [])]
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification pending lookup failed: %s", exc)
            return []

    def mark_pending_delivered(
        self, pending_id: str, *, now: float | None = None,
    ) -> bool:
        moment = self._clock() if now is None else float(now)
        try:
            self._ensure()
            return bool(self._execute(
                f"UPDATE {_PENDING_TABLE} SET state='delivered', "
                "delivered_at=? WHERE pending_id=? "
                "AND state='pending'",
                (moment, str(pending_id))))
        except Exception as exc:  # noqa: BLE001
            _log.warning("notification pending mark failed: %s", exc)
            return False

    def pending_count(self, *, now: float | None = None) -> int:
        moment = self._clock() if now is None else float(now)
        try:
            self._ensure()
            sql = (f"SELECT COUNT(*) AS n FROM {_PENDING_TABLE} "
                   "WHERE state='pending' AND expires_at >= ?")
            if self._conn is not None:
                with self._lock:
                    row = self._conn.execute(sql, (moment,)).fetchone()
                return int(dict(row)["n"]) if row else 0
            row = self._db.query_one(sql, (moment,))
            return int(dict(row)["n"]) if row else 0
        except Exception:  # noqa: BLE001
            return 0

    # -- read-only inspection (wave 64 live-proof prep) --
    def _select(self, sql: str,
                params: tuple = ()) -> list[dict[str, Any]]:
        if self._conn is not None:
            with self._lock:
                rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]
        if hasattr(self._db, "query"):
            return [dict(r) for r in
                    (self._db.query(sql, params) or [])]
        cur = self._db.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def inspect_recent(
            self, *, limit: int = 20,
            classes: Iterable[str] | None = (
                "sparks", "mining", "economy"),
            now: float | None = None) -> dict[str, Any]:
        """Sanitized, READ-ONLY delivery-identity inspection.

        Wave 64: the owner verifying a live sparks tick needs to
        see, in one screenshot, which delivery identities exist,
        on which surface each landed, and that no identity was
        delivered twice — without the inspection itself sending,
        claiming, or even creating the ledger table (a doctor
        that mutates what it diagnoses hides the truth), and
        without leaking claim tokens, raw person/chat ids or
        phone numbers into a screenshot.  Identities are short
        hashes of ``(person_key, event_key)``; event tails are
        phone-redacted and truncated.

        Returns ``{available, rows, counts, pending}``; a missing
        table is ``available=False`` (nothing has claimed yet),
        never an error and never a created table."""
        moment = self._clock() if now is None else float(now)
        out: dict[str, Any] = {
            "available": False, "rows": [], "counts": {},
            "pending": 0, "duplicate_identities": 0,
            "stuck": [], "missing_table": False}
        try:
            tables = {str(r.get("name") or "") for r in self._select(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN (?, ?)", (_TABLE, _PENDING_TABLE))}
            if _TABLE not in tables:
                out["missing_table"] = True
                return out
            out["available"] = True
            wanted = [str(c).strip().lower() for c in (classes or [])
                      if str(c).strip()]
            where, params = "", ()
            if wanted:
                where = ("WHERE notification_class IN ("
                         + ",".join("?" * len(wanted)) + ")")
                params = tuple(wanted)
            counts: dict[str, int] = {}
            for row in self._select(
                    f"SELECT state, COUNT(*) AS n FROM {_TABLE} "
                    f"{where} GROUP BY state", params):
                counts[str(row.get("state") or "?")] = int(
                    row.get("n") or 0)
            out["counts"] = counts
            dup = self._select(
                f"SELECT COUNT(*) AS n FROM (SELECT 1 FROM {_TABLE} "
                f"{where} GROUP BY person_key, event_key "
                "HAVING COUNT(*) > 1)", params)
            out["duplicate_identities"] = int(
                dup[0].get("n") or 0) if dup else 0
            rows = []
            for row in self._select(
                    "SELECT person_key, event_key, "
                    "notification_class, state, surface, chat_key, "
                    "attempts, delivered_at, updated_at, error, "
                    f"retry_after FROM {_TABLE} "
                    f"{where} ORDER BY updated_at DESC, event_key "
                    "LIMIT ?", params + (max(1, int(limit)),)):
                identity = hashlib.sha256(
                    f"{row.get('person_key')}|"
                    f"{row.get('event_key')}".encode()
                ).hexdigest()[:10]
                event = redact_phones(
                    str(row.get("event_key") or ""))
                rows.append({
                    "identity": identity,
                    "event": event[:72],
                    "class": str(row.get("notification_class")
                                 or ""),
                    "state": str(row.get("state") or ""),
                    "surface": str(row.get("surface") or ""),
                    "attempts": int(row.get("attempts") or 0),
                    "delivered_at": float(
                        row.get("delivered_at") or 0),
                    "updated_at": float(row.get("updated_at") or 0),
                    "age_s": max(0.0, moment - float(
                        row.get("updated_at") or moment)),
                    "reason": redact_phones(
                        str(row.get("error") or ""))[:160],
                    "escalate_at": (
                        float(row.get("retry_after") or 0)
                        if str(row.get("state") or "")
                        in STUCK_STATES else 0.0),
                    "escalated": str(row.get("state") or "")
                    in _ESCALATED_FOR.values(),
                })
            out["rows"] = rows
            # Stuck/escalated, oldest first, read-only (never
            # stuck_deliveries: it writes DDL via _ensure()).
            stuck_where = (where + " AND " if where else "WHERE ") \
                + "state IN (" + ",".join(
                    "?" * len(STUCK_STATES)) + ")"
            stuck = []
            for row in self._select(
                    "SELECT person_key, event_key, state, "
                    "surface, attempts, updated_at, error, "
                    f"retry_after FROM {_TABLE} {stuck_where} "
                    "ORDER BY updated_at ASC, event_key LIMIT 5",
                    params + tuple(STUCK_STATES)):
                stuck.append({
                    "identity": hashlib.sha256(
                        f"{row.get('person_key')}|"
                        f"{row.get('event_key')}".encode()
                    ).hexdigest()[:10],
                    "state": str(row.get("state") or ""),
                    "surface": str(row.get("surface") or ""),
                    "attempts": int(row.get("attempts") or 0),
                    "age_s": max(0.0, moment - float(
                        row.get("updated_at") or moment)),
                    "reason": redact_phones(
                        str(row.get("error") or ""))[:160],
                    "escalate_at": float(
                        row.get("retry_after") or 0),
                    "escalated": str(row.get("state") or "")
                    in _ESCALATED_FOR.values(),
                })
            out["stuck"] = stuck
            if _PENDING_TABLE in tables:
                pend = self._select(
                    f"SELECT COUNT(*) AS n FROM {_PENDING_TABLE} "
                    "WHERE state='pending' AND expires_at >= ?",
                    (moment,))
                out["pending"] = int(
                    pend[0].get("n") or 0) if pend else 0
            return out
        except Exception as exc:  # noqa: BLE001 - inspection reports
            out["error"] = f"{type(exc).__name__}: {exc}"[:160]
            return out

    def prune(self, *, now: float | None = None) -> int:
        """Drop rows past retention (fingerprint rows past expiry,
        event-id rows past :data:`RETENTION_SECONDS`)."""
        moment = self._clock() if now is None else float(now)
        # Wave 82: hygiene also expires delivery-unknown rows
        # past their reconciliation deadline, so expiry is real
        # even for events nobody ever re-claims.
        self.sweep_expired_unknown(now=moment)
        try:
            self._ensure()
            # Stuck unknown/queued/escalated rows are never pruned:
            # deleting the record is silently dropping a maybe-live
            # send and re-arming a duplicate claim.
            marks = ",".join("?" * len(STUCK_STATES))
            return self._execute(
                f"DELETE FROM {_TABLE} WHERE state NOT IN ({marks}) "
                "AND ((expires_at > 0 AND expires_at < ?) "
                "OR updated_at < ?)",
                (*STUCK_STATES, moment - 86400.0,
                 moment - RETENTION_SECONDS))
        except Exception as exc:  # noqa: BLE001 - hygiene only
            _log.debug("notification ledger prune failed: %s", exc)
            return 0

    # -- orchestrated exactly-once delivery --
    def deliver_once(
        self,
        *,
        person: str,
        event_key: str,
        notification_class: str = "general",
        fingerprint: str = "",
        surfaces: Iterable[tuple[str, str, Callable[[], Any]]],
        preferences: Any = None,
        window_seconds: float | None = None,
        now: float | None = None,
    ) -> DeliveryResult:
        """Deliver one event to one person on ONE surface.

        ``surfaces`` is ``(surface, chat_key, send_fn)`` candidates;
        ``send_fn()`` returns a result with ``ok``/``message_id``/
        ``error`` (or a bool).  Candidates are tried in owner
        preference order; group chat keys are refused as personal
        copies; the first success ends it (remaining surfaces are
        recorded ``already_delivered``, never attempted); one real
        failure earns exactly one failover.  This is the API fan-out
        paths outside the notifier (economy jobs, group surface) call
        instead of sending per-surface themselves."""
        candidates = list(surfaces)
        ranked_names = rank_surfaces(
            [c[0] for c in candidates], notification_class, preferences)
        order = {name: i for i, name in enumerate(ranked_names)}
        candidates.sort(key=lambda c: order.get(
            str(c[0]).strip().lower(), len(order)))
        result = DeliveryResult()
        failures = 0
        for surface, chat_key, send_fn in candidates:
            surface_l = str(surface or "").strip().lower()
            chat_id = str(chat_key or "").rpartition(":")[2]
            if is_group_chat_id(chat_id):
                result.attempts.append({
                    "surface": surface_l, "chat_key": chat_key,
                    "state": "skipped",
                    "error": "group surface never receives the personal "
                             "copy (aggregate summary only)"})
                continue
            if result.delivered or result.suppressed:
                result.attempts.append({
                    "surface": surface_l, "chat_key": chat_key,
                    "state": "skipped",
                    "error": "already-delivered — exactly-once ledger"})
                continue
            if failures >= 2:
                result.attempts.append({
                    "surface": surface_l, "chat_key": chat_key,
                    "state": "skipped",
                    "error": "failover exhausted — preferred and one "
                             "failover already failed"})
                continue
            claim = self.claim(
                person=person, event_key=event_key,
                notification_class=notification_class,
                fingerprint=fingerprint, surface=surface_l,
                chat_key=chat_key, window_seconds=window_seconds, now=now)
            if not claim.claimed:
                # Exhausted stops fan-out too: it is suppressed,
                # never a clean failure inviting the next surface.
                result.suppressed = True
                result.state = claim.state
                result.verdict = claim.verdict
                result.suppressed_reason = claim.verdict
                result.escalated = claim.escalated
                result.escalated_now = claim.escalated_now
                result.age_s = claim.age_s
                result.escalate_at = claim.escalate_at
                result.delivery_unknown = claim.delivery_unknown
                result.queued = claim.queued
                result.surface = claim.surface
                result.message_id = claim.message_id
                result.error = claim.reason
                result.attempts.append({
                    "surface": surface_l, "chat_key": chat_key,
                    "state": "skipped",
                    "error": f"{claim.reason} — exactly-once ledger "
                             f"(winner: {claim.surface or '?'})"})
                continue
            exc_unknown = exc_queued = False
            try:
                sent = send_fn()
            except Exception as exc:  # noqa: BLE001 - a raise is a failure
                sent = None
                error = f"{type(exc).__name__}: {exc}"
                # A raised ack-lost is still ack-lost: dropping
                # its flags here marked it failed and the failover
                # sent the duplicate (slice C).
                exc_unknown = bool(
                    getattr(exc, "delivery_unknown", False)
                    or getattr(exc, "uncertain", False))
                exc_queued = bool(getattr(exc, "queued", False))
                if not (exc_unknown or exc_queued):
                    outcome = classify_send_outcome(error)
                    exc_unknown = outcome == "delivery_unknown"
                    exc_queued = outcome == "queued"
            else:
                error = str(getattr(sent, "error", "") or "")
            ok = bool(sent) if isinstance(sent, bool) else bool(
                getattr(sent, "ok", False))
            outcome = classify_send_outcome(sent) if sent is not None \
                else ""
            if exc_unknown:
                outcome = "delivery_unknown"
            elif exc_queued and outcome not in (
                    "delivery_unknown",
                    "delivery_unknown_escalated"):
                outcome = "queued"
            # Verdict beats ok: ok+unknown parks, ok+already
            # stands down, only outcome==delivered stamps.
            unknown = outcome in (
                "delivery_unknown", "delivery_unknown_escalated",
                "queued", "queued_escalated", "in_flight")
            if outcome == "already_delivered":
                message_id = str(
                    getattr(sent, "message_id", "") or "")
                self.mark_suppressed(
                    claim, reason="already_delivered",
                    message_id=message_id, now=now)
                result.suppressed = True
                result.state = STATE_SUPPRESSED
                result.verdict = "already_delivered"
                result.suppressed_reason = "already_delivered"
                result.surface = surface_l
                result.message_id = message_id
                result.error = "already_delivered"
                result.attempts.append({
                    "surface": surface_l, "chat_key": chat_key,
                    "state": "suppressed",
                    "message_id": message_id,
                    "error": "already_delivered — stand-down, "
                             "claim retired suppressed, not "
                             "stamped delivered"})
                continue
            if outcome == "exhausted":
                self.mark_suppressed(
                    claim, reason="exhausted", now=now)
                result.suppressed = True
                result.state = STATE_EXHAUSTED
                result.verdict = "exhausted"
                result.suppressed_reason = "exhausted"
                result.surface = surface_l
                result.error = "exhausted"
                result.attempts.append({
                    "surface": surface_l, "chat_key": chat_key,
                    "state": "suppressed",
                    "error": "exhausted — fan-out stopped"})
                continue
            if unknown:
                # Wave 22/81 + slice C: delivery unknown — and an
                # adapter-queued send that will land exactly
                # once — is NOT a real failure, and NOT a claim
                # left in flight either (lease expiry would elect
                # a takeover and blind-resend it). Park it in the
                # named state with its reason; it escalates to
                # the owner after the bounded wait and only an
                # explicit resolution moves it.
                queued = outcome in ("queued", "queued_escalated")
                state = self.mark_delivery_unknown(
                    claim, error=error or (
                        "queued" if queued else "delivery_unknown"),
                    queued=queued, now=now) or (
                        STATE_QUEUED if queued
                        else STATE_DELIVERY_UNKNOWN)
                result.suppressed = True
                result.state = state
                result.verdict = outcome
                result.suppressed_reason = outcome
                result.escalated = outcome.endswith("_escalated")
                result.delivery_unknown = not queued
                result.queued = queued
                result.surface = surface_l
                result.message_id = str(
                    getattr(sent, "message_id", "") or "")
                result.error = "queued" if queued else "delivery_unknown"
                result.attempts.append({
                    "surface": surface_l, "chat_key": chat_key,
                    "state": "uncertain", "named_state": state,
                    "error": "delivery unknown/queued — failover "
                             "withheld; escalates to owner if "
                             "unresolved, never blind-resent"})
                continue
            if ok and outcome == "delivered":
                message_id = str(getattr(sent, "message_id", "") or "")
                self.mark_delivered(claim, message_id=message_id,
                                    surface=surface_l, now=now)
                result.delivered = True
                result.state = STATE_DELIVERED
                result.verdict = "delivered"
                result.surface = surface_l
                result.message_id = message_id
                result.attempts.append({
                    "surface": surface_l, "chat_key": chat_key,
                    "state": "sent", "message_id": message_id,
                    "error": ""})
            else:
                failures += 1
                result.state = self.mark_failed(
                    claim, error=error or "send failed",
                    now=now) or STATE_FAILED
                result.verdict = outcome or "failed_unknown"
                result.error = error or "send failed"
                result.attempts.append({
                    "surface": surface_l, "chat_key": chat_key,
                    "state": "failed", "error": result.error})
        return result


# ── shared instances ─────────────────────────────────────────────────────

_shared_memory: NotificationLedger | None = None
_shared_lock = threading.Lock()
_by_db_id: dict[int, NotificationLedger] = {}
_by_scope: dict[str, NotificationLedger] = {}


def shared_memory_ledger(scope: str = "") -> NotificationLedger:
    """Process-shared in-memory ledger (no-database contexts).

    ``scope`` isolates tenants/contexts sharing one process: claims
    for one home/context must never suppress another's notifications
    (multi-tenant public side), while ephemeral instances of the
    SAME context still dedupe against each other."""
    global _shared_memory
    with _shared_lock:
        if not scope:
            if _shared_memory is None:
                _shared_memory = NotificationLedger(None)
            return _shared_memory
        ledger = _by_scope.get(scope)
        if ledger is None:
            ledger = NotificationLedger(None)
            _by_scope[scope] = ledger
        return ledger


def notification_ledger_for(db: Any = None,
                            *, scope: str = "") -> NotificationLedger:
    """The ledger for a database — one instance per DB object per
    process, so notifier, gateway and outbox share claims; the table
    itself is the cross-process truth.  ``None`` → scoped shared
    memory (see :func:`shared_memory_ledger`)."""
    if db is None:
        return shared_memory_ledger(scope)
    if isinstance(db, NotificationLedger):
        return db
    key = id(db)
    with _shared_lock:
        ledger = _by_db_id.get(key)
        if ledger is None:
            ledger = NotificationLedger(db)
            _by_db_id[key] = ledger
        return ledger


# ── own-notification recognition ─────────────────────────────────────────

#: Meta stamps that mark a message as our own system notification.
_SYSTEM_META_KEYS = (
    "system_notification", "notification_event_id", "notification_class",
    "own_system_notification",
)
_SYSTEM_ORIGINS = {
    "notifier", "notification", "system", "economy", "economy_jobs",
    "group_surface", "pulse", "mining", "sparks", "failure_banner",
}

# Strong system formats: banner-headed pushes (🔔 **Title**), failure
# banners, pulse headers.  Anchored at the start — a human quoting one
# mid-sentence with their own words around it is conversation.
_SYSTEM_FORMAT = re.compile(
    r"^\s*(?:🔔|🚨|⚠️|❌|✅|⛏️?|✨|🪙|🌅|📊)\s*(?:\*\*|<b>)?[^\n]{0,120}"
    r"(?:\*\*|</b>)?\s*(?:\n|$)")
# Economy/system templates (claim/mining/pulse receipts).  These need a
# bot/own sender (or ledger match) — a human typing about sparks is
# conversation, the template arriving from our own account is not.
_ECONOMY_TEMPLATE = re.compile(
    r"(?:\+\s?\d[\d,]*\s*sparks?\b"
    r"|\bmined\b[^\n]{0,60}\bsparks?\b"
    r"|\bclaimed\b[^\n]{0,60}\bsparks?\b"
    r"|\bbalance[:\s]+[\d,]+\s*sparks?\b"
    r"|\bdaily claim\b[^\n]{0,80}\bstreak\b"
    r"|\bmorning pulse\b|\bdaily pulse\b"
    r"|\bhashrate\b[^\n]{0,40}\bclaim\b"
    # Wave 29: the actual sparks card matched NONE of the above
    # ("sparks ready to claim", "daily unclaimed", "mining ready
    # (+50)") — that is why Devon answered her own card.
    r"|\bsparks waiting\b|\bsparks ready to claim\b"
    r"|\bdaily unclaimed\b|\bmining ready\b"
    r"|\bready to claim\b[^\n]{0,80}/(?:daily|mine|quests)"
    r"|\bclaim yours:[^\n]{0,80}/(?:daily|mine|quests)"
    r"|\bauto-claimed\b[^\n]{0,80}\bsparks?\b)",
    re.I)


def mark_system_notification(
    message: Any, *, event_key: str = "",
    notification_class: str = "",
) -> Any:
    """Stamp a message (inbound copy or outbound record) as our own
    system notification, so every downstream consumer can tell it from
    conversation via :func:`is_own_system_notification`."""
    try:
        meta = getattr(message, "meta", None)
        if isinstance(meta, dict):
            meta["system_notification"] = True
            meta["own_system_notification"] = True
            if event_key:
                meta["notification_event_id"] = event_key
            if notification_class:
                meta["notification_class"] = notification_class
    except Exception:  # noqa: BLE001 - marking never breaks a send
        pass
    return message


def is_own_system_notification(
    message: Any,
    *,
    own_sender_ids: Iterable[str] = (),
    own_usernames: Iterable[str] = (),
    ledger: NotificationLedger | None = None,
) -> bool:
    """True when ``message`` is Devon's/our own system notification —
    never a conversational turn, never something to answer with
    "say that again? i spaced".

    Accepts a ``ChatMessage``-shaped object or a plain dict.  Signals,
    strongest first: meta stamps (``system_notification`` /
    ``notification_event_id`` / system ``origin``); a ledger
    fingerprint match (we provably sent this exact content recently);
    banner/stamp system formatting; economy claim/mining/pulse
    templates from a bot or own-account sender.  A human's own words
    about sparks, with none of those signals, stay conversation.
    Never raises."""
    try:
        if isinstance(message, dict):
            text = str(message.get("text") or "")
            meta = message.get("meta") or {}
            sender_id = str(message.get("sender_id") or "")
            sender_username = str(message.get("sender_username") or "")
        else:
            text = str(getattr(message, "text", "") or "")
            meta = getattr(message, "meta", None) or {}
            sender_id = str(getattr(message, "sender_id", "") or "")
            sender_username = str(
                getattr(message, "sender_username", "") or "")
        if not isinstance(meta, dict):
            meta = {}
        if any(meta.get(k) for k in _SYSTEM_META_KEYS):
            return True
        origin = str(meta.get("origin") or meta.get("source") or "").lower()
        if origin in _SYSTEM_ORIGINS:
            return True
        if meta.get("system") is True and meta.get("notification"):
            return True
        # Quoted own notification (wave 29): an own/bot-account
        # message whose QUOTE is our system card is the echo loop
        # itself (Devon replying to her sparks card, phone in the
        # quote header) — never a turn.  A human quoting the card
        # with their own question stays conversation: this needs
        # own/bot/self provenance, checked below via from_own, so
        # only stash the quoted text here.
        _quoted = ""
        for _qk in ("quoted_text", "reply_to_text", "reply_text"):
            _qv = meta.get(_qk)
            if isinstance(_qv, str) and _qv.strip():
                _quoted = _qv
                break
        if not text.strip() and not _quoted:
            return False
        sender_is_bot = bool(meta.get("sender_is_bot"))
        # own_sender_ids / own_usernames name OUR accounts (the bots),
        # never the owner's personal id: the userbot speaks as the
        # owner account, so owner-id alone cannot tell Stephanie
        # typing "claimed 50 sparks, why?" (conversation) from our
        # notification echoing back.  The ledger fingerprint and
        # system formatting carry that case instead.
        own_ids = {str(s).strip() for s in own_sender_ids if str(s).strip()}
        own_names = {str(s).strip().lstrip("@").lower()
                     for s in own_usernames if str(s).strip()}
        from_own = (
            sender_is_bot
            or (sender_id and sender_id in own_ids)
            or (sender_username
                and sender_username.lstrip("@").lower() in own_names)
            or bool(meta.get("self_chat"))
            or bool(meta.get("own_message")))
        if ledger is not None:
            # We sent this exact normalized content recently (any
            # surface): the inbound copy is our own notification
            # echoing back, whatever account it appears from.
            for fp in (content_fingerprint("outbound", text),
                       content_fingerprint(text)):
                if ledger.lookup_fingerprint(fp) is not None:
                    return True
        if _SYSTEM_FORMAT.search(text):
            # Banner-headed system push.  From a human with no other
            # signal this could be a paste — but pasting our banner
            # back at Devon is still not a question to answer as
            # conversation; the stamp seals it either way.
            if from_own or _STAMP_LINE.search(text.strip()):
                return True
            # Bare banner format with economy/failure content is a
            # system template even when the sender is unlabelled
            # (userbot copies arrive as the owner account).
            if _ECONOMY_TEMPLATE.search(text):
                return True
        if from_own and _ECONOMY_TEMPLATE.search(text):
            return True
        if from_own and _STAMP_LINE.search(text.strip()):
            return True
        if from_own and _quoted and (
                _ECONOMY_TEMPLATE.search(_quoted)
                or _STAMP_LINE.search(_quoted.strip())
                or _SYSTEM_FORMAT.search(_quoted)):
            return True
        return False
    except Exception:  # noqa: BLE001 - predicate never eats intake on error
        return False


def _render_pending_remainder(
        entries: list[dict[str, Any]],
        claimed_keys: set[str],
) -> tuple[str, list[list[tuple[str, str]]]] | None:
    """Render a pending card from ONLY its undelivered lines.

    ``entries`` is the stored per-event line record; an entry
    rides when it is card furniture (empty event key) or its
    event was claimed by this delivery.  Returns ``(text,
    button_rows)``, or ``None`` when the record cannot prove
    coverage — a claimed event with no stored line would be
    marked delivered without its content ever riding, so the
    caller holds the card instead of sending a partial truth."""
    covered = {e["event_key"] for e in entries
               if e["event_key"] and (e["line"] or e["buttons"])}
    if not claimed_keys <= covered:
        return None
    kept = [e for e in entries
            if not e["event_key"] or e["event_key"] in claimed_keys]
    if not any(e["event_key"] for e in kept):
        return None
    lines: list[str] = []
    section = ""
    for entry in kept:
        if entry["section"] and entry["section"] != section:
            section = entry["section"]
            if lines:
                lines.append("")
            lines.append(f"**{section}**")
        if entry["line"]:
            lines.append(entry["line"])
    flat: list[tuple[str, str]] = []
    seen_actions: set[str] = set()
    for entry in kept:
        for label, action in entry["buttons"]:
            if action not in seen_actions:
                seen_actions.add(action)
                flat.append((label, action))
    buttons = [flat[i:i + 2] for i in range(0, len(flat), 2)]
    return redact_phones("\n".join(lines)), buttons


def deliver_pending_sparks(
        ledger: Any, *, dm_id: str = "", token: str = "",
        send: Any = None, platform: str = "telegram-bot",
        now: float | None = None) -> dict[str, Any]:
    """Deliver queued personal cards when a member starts the
    bot (wave 29).  Matched by the sender's dm_id and/or the
    deep-link token; each card claims its events in the ledger
    before sending (exactly-once against a tick racing the
    start), and only a delivered card leaves the queue.

    Partial suppression (wave-56 audit D6): when some of a
    card's events were already delivered elsewhere, only the
    undelivered events' lines ride — rendered from the stored
    per-event lines, with only their buttons.  A legacy opaque
    card (no per-event lines) is HELD, claims released, rather
    than re-delivering the delivered lines inside the whole
    aggregate; a producer re-queue with lines, or the events
    becoming claimable together, unblocks it.  All events
    already delivered retires the card; all merely in flight
    elsewhere holds it for the next Start."""
    now = now if now is not None else time.time()
    out = {"delivered": 0, "pending": 0, "suppressed": 0, "held": 0}
    if ledger is None or send is None:
        return out
    rows = ledger.pending_for(dm_id=dm_id, token=token, now=now)
    out["pending"] = len(rows)
    import json as _json

    from .base import ChatRef

    for row in rows:
        try:
            events = _json.loads(row.get("event_keys") or "[]")
        except Exception:  # noqa: BLE001
            events = []
        claims = []
        suppressed_reasons: list[str] = []
        for event_key in events:
            claim = ledger.claim(
                person=(f"economy:{row.get('group_scope')}:"
                        f"{row.get('person_key')}"),
                event_key=str(event_key),
                notification_class="sparks", surface=platform,
                chat_key=str(dm_id or row.get("dm_id") or ""),
                lease_seconds=900.0, now=now)
            if not claim.claimed:
                suppressed_reasons.append(str(claim.reason or ""))
            else:
                claims.append(claim)
        if suppressed_reasons and claims and not all(
                r == "already_delivered"
                for r in suppressed_reasons):
            # D6: partial unknown/in_flight/exhausted — hold the
            # whole card unsent; sending the remainder and
            # retiring would vanish the suppressed lines.
            for claim in claims:
                ledger.release_claim(claim)
            out["held"] += 1
            continue
        if suppressed_reasons and not claims:
            if all(r == "already_delivered"
                   for r in suppressed_reasons):
                # Delivered elsewhere in full: retire the row.
                ledger.mark_pending_delivered(
                    row["pending_id"], now=now)
                out["suppressed"] += 1
            else:
                # In flight / exhausted elsewhere: that sender
                # may still fail — hold for the next Start.
                out["held"] += 1
            continue
        try:
            buttons = [[tuple(b) for b in row_b]
                       for row_b in _json.loads(
                           row.get("buttons") or "[]")]
        except Exception:  # noqa: BLE001
            buttons = []
        text = str(row.get("text") or "")
        if suppressed_reasons:
            # Some lines already delivered elsewhere: they must
            # not ride again inside the aggregate (audit D6).
            try:
                entries = _normalize_event_lines(
                    _json.loads(row.get("event_lines") or "[]"))
            except Exception:  # noqa: BLE001
                entries = []
            rendered = _render_pending_remainder(
                entries, {c.event_key for c in claims})
            if rendered is None:
                for claim in claims:
                    ledger.release_claim(claim)
                out["held"] += 1
                continue
            text, entry_buttons = rendered
            if entry_buttons:
                buttons = entry_buttons
        chat = ChatRef(platform=platform,
                       chat_id=str(dm_id or row.get("dm_id")),
                       kind="dm",
                       peer=str(dm_id or row.get("dm_id")))
        # Wave 86 (breaker F4/F6): producer identity rides to
        # the gateway — fingerprint-only dedupe could eat a
        # distinct identical card or miss a re-rendered copy.
        _event_id = "pending-sparks:{}:{}".format(
            row.get("pending_id") or "",
            hashlib.sha256(
                "|".join(sorted(
                    c.event_key for c in claims)).encode()
            ).hexdigest()[:16])
        try:
            # Signature-probe once: a TypeError raised INSIDE the
            # send must never re-dispatch a second copy.
            import inspect as _inspect
            try:
                _params = _inspect.signature(send).parameters
                _full = any(
                    prm.kind == _inspect.Parameter.VAR_KEYWORD
                    for prm in _params.values()) or \
                    "notification_event_id" in _params
            except (TypeError, ValueError):
                _full = False
            if _full:
                result = send(
                    platform, chat, text,
                    buttons=buttons, parse_mode="",
                    system_notification=True,
                    notification_event_id=_event_id,
                    notification_class="sparks")
            else:
                result = send(platform, chat, text,
                              buttons=buttons, parse_mode="")
        except Exception as exc:  # noqa: BLE001
            result = False
            if getattr(exc, "delivery_unknown", False) or \
                    getattr(exc, "queued", False) or \
                    getattr(exc, "verdict", ""):
                result = exc
        _outcome = classify_send_outcome(result)
        ok = _outcome == "delivered"
        if _outcome == "already_delivered":
            # Nested stand-down: retire suppressed, card done
            # elsewhere — never stamp these claims delivered.
            for claim in claims:
                if hasattr(ledger, "mark_suppressed"):
                    ledger.mark_suppressed(
                        claim, reason="already_delivered",
                        message_id=str(getattr(
                            result, "message_id", "") or ""),
                        now=now)
                else:
                    ledger.release_claim(claim)
            ledger.mark_pending_delivered(
                row["pending_id"], now=now)
            out["suppressed"] += 1
        elif ok:
            for claim in claims:
                ledger.mark_delivered(
                    claim, surface=platform, now=now)
            ledger.mark_pending_delivered(
                row["pending_id"], now=now)
            out["delivered"] += 1
            if suppressed_reasons:
                out["suppressed"] += 1
        elif _outcome in (
                "delivery_unknown", "delivery_unknown_escalated",
                "queued", "queued_escalated", "in_flight",
                "exhausted"):
            # Ack lost / queued once: releasing the claims would
            # let the next Start blind-resend a maybe-live card.
            # Park named (escalates to owner); card stays pending
            # but its events are no longer claimable.
            queued = _outcome in ("queued", "queued_escalated")
            for claim in claims:
                ledger.mark_delivery_unknown(
                    claim,
                    error=str(getattr(result, "error", "")
                              or "delivery_unknown"),
                    queued=queued, now=now)
            out["held"] += 1
        else:
            for claim in claims:
                ledger.release_claim(claim)
    return out
