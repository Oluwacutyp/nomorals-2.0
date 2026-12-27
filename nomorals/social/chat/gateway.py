"""The chat gateway: every platform, one brain, at the same time.

The gateway owns:

* **Simultaneity.** One adapter thread per platform (Telegram userbot,
  Discord bot, WhatsApp bridge, local console). A message from any of them
  lands on one inbound callback; a reply from the brain goes out on the
  platform it came from.
* **Ordering.** Sends to the same chat are serialized with a per-chat lock,
  so the runtime and the autonomy agent (which may send at the same moment)
  never interleave badly.
* **Rate limiting.** A per-sender-per-chat rolling one-hour window,
  enforced here and never trusted to the platform — this is what keeps a userbot account
  from getting flagged in the first week. One sender's flood exhausts
  only ITS window, never the whole chat's (2026-12-13: a 128-message
  bot flood filled the chat's window and silenced the owner's
  commands). Every drop is registered (in-memory ring + durable
  ``gateway_drops`` table) and visible in :meth:`ChatGateway.status` —
  a drop is never silent. Machine chatter (engine warmup lines) is
  filtered before the window entirely.
* **Registry.** Every chat the companion ever sees is upserted into the
  ``chats`` table, tagged as owner (primary partner) or US-based per config.
* **Dry run.** In dry-run mode sends are logged and acknowledged but never
  leave the machine — how you test the whole loop without touching an account.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from ...core.ids import new_id, new_short_id
from ...core.logging_setup import get_logger, scrub_secrets
from ...core.retry import BackoffPolicy
from ...storage.db import Database
from ...core.cross_stack_bridge import (
    LidMappingCoordinator,
    canon_surface_id,
    whatsapp_id_kind,
)
from ..identity import IdentityStore
from .base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    IncomingHandler,
    MediaRef,
    SendResult,
    SendVerdict,
    is_owner_chat,
)
from .chunking import (
    chunk_for_platform,
    label_chunks,
    media_kind_for,
    split_caption,
    utf16_len,
)
from .failures import record_failure
from .notification_ledger import (
    destination_scope,
    ephemeral_outcome_unknown,
    is_bot_surface,
    is_own_account_surface,
    is_own_system_notification,
    mark_system_notification,
    notification_ledger_for,
    redact_phones,
)
from .outbox import OUTBOX_TOPIC_PREFIX, Outbox
from .platform_limits import for_platform
from .send_retry import send_with_retry

__all__ = ["ChatGateway", "OwnerTarget", "PLATFORM_CATALOGUE",
           "is_machine_chatter", "is_own_system_notification",
           "parse_chat_keys", "resolve_owner_targets"]

#: Every platform the builder can construct, in boot order. The
#: single catalogue behind ``build_adapters`` and the /platforms
#: listing: a platform that was never built (not in the boot set,
#: never hot-started) must still be VISIBLE as startable, or the
#: owner cannot discover that /start <platform> exists.
PLATFORM_CATALOGUE = (
    "local", "telegram", "telegram-bot", "telegram-personal",
    "discord", "whatsapp", "webhook", "sms", "web")

_log = get_logger(__name__)

_KNOWN_SEND_VERDICTS = frozenset(v.value for v in SendVerdict)

#: Verdict buckets for aggregates (gateway residuals): only a fresh
#: delivered send is "sent"; stand-down/suppressed/unresolved are
#: never failures and never mintable. Garbage verdicts fail closed
#: to unresolved.
_UNRESOLVED_SEND_VERDICTS = frozenset({
    "in_flight", "delivery_unknown", "delivery_unknown_escalated",
    "queued", "queued_escalated"})
_SUPPRESSED_SEND_VERDICTS = frozenset({
    "already_delivered", "skipped", "dry_run", "refused", "partial"})


def _send_verdict_bucket(result: Any) -> str:
    verdict = str(getattr(result, "verdict", "") or "").strip().lower()
    suppressed = str(
        getattr(result, "suppressed_reason", "") or "").strip().lower()
    if verdict and verdict not in _KNOWN_SEND_VERDICTS:
        return "unresolved"
    if suppressed and suppressed not in _KNOWN_SEND_VERDICTS:
        return "unresolved"
    verdict = verdict or suppressed
    if getattr(result, "delivery_unknown", False) \
            or getattr(result, "queued", False) \
            or verdict in _UNRESOLVED_SEND_VERDICTS:
        return "unresolved"
    if verdict in _SUPPRESSED_SEND_VERDICTS:
        return "suppressed"
    if getattr(result, "ok", False) and verdict in ("", "delivered"):
        return "sent"
    return "failed"


def _no_adapter_result(platform: Any) -> SendResult:
    """No-adapter refusal: platform value never echoed (garbage /
    secret-shaped platform strings stay out of errors/logs)."""
    return SendResult(
        ok=False, platform=str(platform or ""),
        error="bad_input: platform",
        verdict=SendVerdict.REFUSED.value,
        suppressed_reason=SendVerdict.REFUSED.value)


def _finite_nonnegative(value: Any) -> float | None:
    try:
        number = float(value or 0.0)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")) \
            or number < 0:
        return None
    return number


def _stored_send_result(platform: str, data: Any, *,
                        replayed: bool = False) -> SendResult:
    """Closed SendResult from a stored/outbox outcome dict (PR-B).

    The gateway is a producer: it must never drop the stored
    verdict and re-stamp ``delivered`` from ``ok``/message_id
    alone.  A replayed delivery is ``already_delivered``
    stand-down, garbage verdict/age fields are ``bad_input``
    named by field (never echoed) and fail closed to
    ``delivery_unknown`` — unknown never mints.
    """
    if not isinstance(data, dict):
        return SendResult(
            ok=False, platform=platform,
            error="bad_input: stored_result",
            verdict=SendVerdict.DELIVERY_UNKNOWN.value,
            suppressed_reason=SendVerdict.DELIVERY_UNKNOWN.value,
            delivery_unknown=True)
    verdict = str(data.get("verdict") or "").strip().lower()
    state = str(data.get("state") or "").strip().lower()
    if not verdict and state == "sent":
        verdict = SendVerdict.DELIVERED.value
    elif not verdict and state in _KNOWN_SEND_VERDICTS:
        verdict = state
    age_s = _finite_nonnegative(data.get("age_s"))
    escalate_at = _finite_nonnegative(data.get("escalate_at"))
    if verdict not in _KNOWN_SEND_VERDICTS or age_s is None \
            or escalate_at is None:
        field = ("verdict" if verdict not in _KNOWN_SEND_VERDICTS
                 else "age_s" if age_s is None else "escalate_at")
        return SendResult(
            ok=False, platform=platform,
            message_id=str(data.get("message_id") or ""),
            error=f"bad_input: {field}",
            verdict=SendVerdict.DELIVERY_UNKNOWN.value,
            suppressed_reason=SendVerdict.DELIVERY_UNKNOWN.value,
            delivery_unknown=True)
    if replayed and verdict == SendVerdict.DELIVERED.value:
        verdict = SendVerdict.ALREADY_DELIVERED.value
    suppressed = str(
        data.get("suppressed_reason") or "").strip().lower()
    if verdict != SendVerdict.DELIVERED.value and not suppressed:
        suppressed = verdict
    return SendResult(
        ok=(verdict == SendVerdict.DELIVERED.value
            and bool(data.get("ok"))),
        platform=platform,
        message_id=str(data.get("message_id") or ""),
        error=str(data.get("error") or ""),
        verdict=verdict,
        suppressed_reason=suppressed,
        delivery_unknown=bool(
            data.get("delivery_unknown")
            or verdict.startswith("delivery_unknown")),
        queued=bool(data.get("queued")
                    or verdict.startswith("queued")),
        escalated=bool(data.get("escalated")
                       or verdict.endswith("_escalated")),
        age_s=age_s, escalate_at=escalate_at)

#: Signals that a text is written in the house dialect (markdown-ish:
#: ``**bold**``, `` `code` ``, ``[text](url)``) or already carries
#: producer-authored Telegram HTML. Plain text with none of these is
#: NOT the gateway's business — it passes through byte-identical.
_HOUSE_DIALECT = re.compile(
    r"\*\*|`|\[[^\]\n]+\]\([^)\n]+\)"
    r"|~~[^~\n]+~~|__[^_\n]+__|\*[^*\n]+\*"
    r"|<(?:b|strong|i|em|u|ins|s|strike|del|code|pre|a|blockquote|"
    r"tg-spoiler)[\s>]")


def _present_outbound(platform: str, text: str,
                      parse_mode: str,
                      mark_commands: bool = False) -> tuple[str, str]:
    """Present ``text`` for ``platform`` at the send boundary (F1).

    The bug this closes: producers write one markdown-ish dialect
    (``agents/render.py`` wraps every notification title in ``**…**``)
    but the push path never set a parse mode, so the Bot API printed
    the asterisks literally while Telethon's markdown default rendered
    the same bytes bold — one message, two faces. Here, for platforms
    with an HTML parse mode (the Telegram family), dialect text is
    converted to Bot API HTML (:func:`.platforms.to_telegram`,
    escaping-correct) and ``parse_mode="HTML"`` is set explicitly —
    for the personal adapter too, whose implicit markdown default was
    the other half of the split.

    An explicit caller ``parse_mode`` always wins — the mode itself
    is never second-guessed. But explicit-HTML text still crosses
    the markup-integrity repair before it is chunked: authored HTML
    carrying a tag Telegram does not accept (help prose's literal
    ``<command>`` placeholders) used to sail through untouched, the
    API rejected the entity parse, and the adapter's plain fallback
    shipped the layer's own tags as literal text (owner screenshot
    2026-11-06: the stamp printed raw on help page 2). Repair makes
    the markup valid for the surface up front, so a paged
    presentation keeps ONE parse-mode discipline on every part;
    it is a no-op on already-valid HTML. Platforms without HTML
    (WhatsApp self-converts in its adapter; Discord renders the
    markdown dialect natively; local/SMS are plain) and texts with
    no dialect signal pass through byte-identical, so unformatted
    callers are unaffected. Never raises.

    ``mark_commands`` (system sends only — command replies,
    output pushes, buttoned screens; never plain Devon chat)
    marks every command the text mentions as its own copyable
    span BEFORE dialect conversion, so Telegram receives a
    ``<code>`` entity per command and WhatsApp the monospace
    form (owner order 2026-12-11). Already-marked spans are
    protected, so a text marked upstream passes unchanged.
    """
    if mark_commands and text:
        try:
            from .output_style import mark_copyable_commands
            text = mark_copyable_commands(text, platform, parse_mode)
        except Exception as exc:  # noqa: BLE001 - never break a send
            record_failure('gateway._present_outbound#copyable', exc)
    if parse_mode:
        if text and str(parse_mode).strip().upper() == "HTML":
            try:
                if for_platform(platform).supports_html:
                    from ..format_conformance import repair_telegram_html
                    return repair_telegram_html(text), parse_mode
            except Exception as exc:  # noqa: BLE001 - never break a send
                record_failure(
                    'gateway._present_outbound#repair', exc)
        return text, parse_mode
    if not text:
        return text, parse_mode
    try:
        if not for_platform(platform).supports_html:
            return text, parse_mode
        if not _HOUSE_DIALECT.search(text):
            return text, parse_mode
        from .platforms import to_telegram

        return to_telegram(text), "HTML"
    except Exception as exc:  # noqa: BLE001 - presentation never breaks a send
        record_failure('gateway._present_outbound', exc)
        return text, parse_mode


def _send_accepts(adapter: Any, name: str) -> bool:
    """True when ``adapter.send`` can receive keyword ``name`` —
    declared explicitly OR via ``**kwargs``. The declared-only
    check dropped authored buttons (and fresh/output_kind/origin/
    mentions/buttons_form) for every ``send(chat, text, **kw)``
    adapter, which accepts them all (wave-36 suite queue:
    motivation push arrived buttonless)."""
    try:
        import inspect

        params = inspect.signature(adapter.send).parameters
    except (TypeError, ValueError):
        return False
    if name in params:
        return True
    return any(param.kind is inspect.Parameter.VAR_KEYWORD
               for param in params.values())


def _media_accepts(adapter: Any, name: str) -> bool:
    """True when ``adapter.send_media`` can receive keyword
    ``name`` — declared explicitly OR via ``**kwargs``.

    Media slice 2 (breaker B4): kwargs are probed BEFORE dispatch,
    never discovered by catching ``TypeError`` after it. A
    ``TypeError`` raised inside an adapter may come after the
    media already landed; retrying with fewer kwargs then
    re-dispatches a possibly-sent file (duplicate)."""
    try:
        import inspect

        params = inspect.signature(adapter.send_media).parameters
    except (TypeError, ValueError):
        return False
    if name in params:
        return True
    return any(param.kind is inspect.Parameter.VAR_KEYWORD
               for param in params.values())


def _caption_degraded(
        result: SendResult, error: str, *,
        dropped_chars: int = 0,
        dropped_pieces: int = 0) -> SendResult:
    """Media landed, a caption-remainder piece did not (B1).

    The verdict stays ok — reporting whole-send failure invites
    the outbox/caller retry to re-send the landed media — with
    the degradation named on the result, never silent."""
    # scrub_secrets: the piece error may carry a token-bearing
    # request URL; the note lands in result.error AND the log.
    note = ("caption remainder failed after media landed: "
            f"{scrub_secrets(error or 'send failed')}; dropped "
            f"{dropped_chars} chars in {dropped_pieces} "
            "caption piece(s)")
    _log.warning("gateway: %s (platform %s, message %s)",
                 note, result.platform, result.message_id)
    result.delivery_degraded = True
    result.error = note
    return result


def _normalize_buttons(
        buttons: list | None) -> list | None:
    """Lower rich ``Action`` items in button rows to JSON-safe
    dicts (``{label, data, style?, icon_custom_emoji_id?}``) so
    the durable outbox's JSON round-trip and every adapter see
    the same button. Legacy ``(label, data)`` pairs pass through
    untouched — this changes nothing for existing callers. The
    adapter rebuilds the identical button from either form (see
    ``TelegramBotAdapter._button_from_item``)."""
    if buttons is None:
        return None
    out: list = []
    for row in buttons or []:
        orow: list = []
        for item in row or []:
            if hasattr(item, "to_legacy"):
                label, data = item.to_legacy()
                entry: dict[str, Any] = {"label": str(label),
                                         "data": str(data)}
                style = str(getattr(item, "style", "") or "")
                icon = str(getattr(item, "icon_custom_emoji_id", "")
                           or "")
                if style:
                    entry["style"] = style
                if icon:
                    entry["icon_custom_emoji_id"] = icon
                orow.append(entry)
            else:
                orow.append(item)
        if orow:
            out.append(orow)
    return out or None


def present_outbound(platform: str, text: str,
                     parse_mode: str = "") -> tuple[str, str]:
    """Present ``text`` for ``platform`` at the send boundary — the
    public face of :func:`_present_outbound`, for callers that
    deliver without going through :meth:`Gateway.send` (the living
    card host's edit path): the edit must carry the same converted
    text and parse mode the send would have used, so a card's first
    edit formats exactly like its first send. Both callers are
    system surfaces (control replies, living cards), so commands
    are marked copyable here too."""
    return _present_outbound(platform, text, parse_mode,
                             mark_commands=True)


class _HourWindow:
    """A rolling per-hour counter for one platform.

    A limit of ``0`` (or less) means *unlimited* — no counting at all.
    """

    def __init__(self, limit: int) -> None:
        self.limit = int(limit)
        self._events: list[float] = []
        self._lock = threading.Lock()

    def allow(self, now: float | None = None) -> bool:
        if self.limit <= 0:
            return True
        now = now if now is not None else time.time()
        with self._lock:
            cutoff = now - 3600.0
            while self._events and self._events[0] < cutoff:
                self._events.pop(0)
            if len(self._events) >= self.limit:
                return False
            self._events.append(now)
            return True

    def pending(self, now: float | None = None) -> int:
        if self.limit <= 0:
            return 0
        now = now if now is not None else time.time()
        cutoff = now - 3600.0
        with self._lock:
            return sum(1 for t in self._events if t >= cutoff)

    def set_limit(self, limit: int) -> None:
        """Change the cap live, under the window's own lock (the same lock
        ``allow()``/``pending()`` read it under)."""
        with self._lock:
            self.limit = int(limit)


#: Machine chatter that must never be delivered as chat inbound
#: (2026-12-13: an external signal bot's MT5 engine warmup — one
#: message per indicator, 128 in a startup burst — arrived as chat
#: inbound, filled the chat's 60/hour window, and silenced the whole
#: chat including the owner's commands).
#:
#: * STRONG patterns match on text alone: they are engine-progress
#:   lines no human types ("warmup rsi_50_hier_m1 done in 1s").
#: * WEAK patterns match only when the sender is a bot (adapters stamp
#:   ``meta["sender_is_bot"]``): generic engine progress that could
#:   plausibly be a human's status line.
#: * ``NM_MACHINE_CHATTER_SENDERS`` (comma-separated sender ids or
#:   @usernames) names chatter sources outright — the operator pins
#:   the noisy bot instead of waiting for a pattern to match it.
#: Filtered messages are log-only (DEBUG) + counted on stats: they
#: never reach the brain, never consume a rate window, and never
#: produce a reply. Real signal content from the same bot (an actual
#: alert, not a warmup line) is NOT chatter and still flows.
_MACHINE_CHATTER_STRONG: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*warmup\s+\S+\s+done in\s+\d+(\.\d+)?s?\s*$", re.I),
    re.compile(r"^\s*warmup\s+\S+\s+(failed|error|timeout)\b", re.I),
    re.compile(r"^\s*engine warmup\b.*\bdone\b", re.I),
)
_MACHINE_CHATTER_WEAK: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*(loading|initiali[sz]ing|syncing|calibrating|"
               r"preloading|warming up)\b.*\b(done|complete|ok|ready)\b",
               re.I),
    re.compile(r"^\s*\S+\s+done in\s+\d+(\.\d+)?s?\s*$", re.I),
)


def _machine_chatter_senders() -> set[str]:
    """Sender ids/usernames pinned as machine-chatter sources."""
    raw = os.environ.get("NM_MACHINE_CHATTER_SENDERS", "") or ""
    return {s.strip().lstrip("@").lower()
            for s in raw.split(",") if s.strip()}


def is_machine_chatter(text: str, *, sender_is_bot: bool = False,
                       sender_id: str = "",
                       sender_username: str = "") -> bool:
    """True when ``text`` is engine/machine chatter, never a turn.

    Never raises; a bad pattern match degrades to "not chatter"
    (the message flows normally) rather than dropping real chat.
    """
    try:
        body = str(text or "")
        if not body.strip():
            return False
        for pat in _MACHINE_CHATTER_STRONG:
            if pat.search(body):
                return True
        pinned = _machine_chatter_senders()
        if pinned and (
                str(sender_id or "").strip().lower() in pinned
                or str(sender_username or "").strip().lstrip("@").lower()
                in pinned):
            return True
        if sender_is_bot:
            for pat in _MACHINE_CHATTER_WEAK:
                if pat.search(body):
                    return True
        return False
    except Exception:  # noqa: BLE001 - the filter must never eat intake
        return False


class ChatGateway:
    """Runs N chat adapters at once and funnels everything through one callback."""

    def __init__(
        self,
        adapters: dict[str, ChatAdapter],
        *,
        db: Database | None = None,
        dry_run: bool = False,
        max_per_hour: int = 60,
        owner_chats: set[str] | None = None,
        owner_sender_ids: set[str] | None = None,
        us_chats: set[str] | None = None,
        clock: Callable[[], float] = time.time,
        adapter_builder: Callable[[str], ChatAdapter | None] | None = None,
        session_bridge: Any = None,
        identity_store: IdentityStore | None = None,
        member_registry: Any = None,
        artifact_store: Any = None,
        inbound_artifact_hook: Callable[[Any, bytes], Any] | None = None,
        durable_outbox: bool | None = None,
        outbox: Outbox | None = None,
        durable_drain_sync: bool = True,
        retry_policy: BackoffPolicy | None = None,
        # Bot-first sender arbitration (duplicate-sends fix): the
        # Telegram bots own a shared chat; the userbot only covers
        # when the bots are really down (see bot_down.py). None
        # means "read the env knob at construction" — the runtime
        # passes the ChatSettings values through here.
        bot_first: bool | None = None,
        userbot_fallback: bool | None = None,
        bot_down_probes: int | None = None,
        bot_down_probe_interval_s: float | None = None,
        tune: Any = None,
        outbox_lane_workers: int | None = None,
    ) -> None:
        """Create the gateway.

        ``session_bridge`` is an optional ``os.SessionBridge`` (injected —
        this module is L4 and must not import ``os``/L6). When present,
        every inbound message is attached to its OS Session before the
        brain's handler runs (``message.meta["os_session_id"]``).

        ``identity_store`` is an optional
        :class:`nomorals.social.identity.IdentityStore`. When present,
        every inbound sender is registered in it (auto-linking on the
        store's HIGH-confidence signals only — a WhatsApp JID *is* a
        phone number) and the unified ``person_id`` is stamped on
        ``message.meta`` for downstream memory/relationship consumers,
        the same seam as the owner verdict and the OS session id.

        ``member_registry`` is the community MemberRegistry
        surface-feeding door (duck-typed ``observe_surface``).
        ``None`` (default) binds the env-configured shared
        registry lazily on first dispatched inbound
        (``NM_MEMBER_REGISTRY_DB`` / ``NM_BIND_MEMBER_REGISTRY=1``,
        the same instance septorch/devon/gang/guild bind);
        unconfigured stays honestly unbound.  ``False`` is the
        explicit-unbound sentinel.  An injected instance wins.
        Feeding is identity-only (no membership written),
        fail-open for intake, and guarded: only dispatched,
        platform-authenticated senders feed — webhook only
        when HMAC-signed, never local/console/sms/web,
        service, bot, or shared anonymous/service ids.

        ``artifact_store`` is an optional ArtifactStore (injected —
        this module is L4 and must not import ``storage.artifacts``).
        When present, every inbound FILE a chat surface saved to the
        media cache is also registered as an artifact (body +
        provenance: platform, chat, sender, message id, kind), so a
        received file is searchable / convertible / exportable
        through the /artifact surface like every other artifact
        (WS1-P6).  Registration is a deliberate FAIL-OPEN side
        index: a failure is recorded and logged, and the message
        flows to the handler untouched — an indexing failure must
        never drop a message.  Identical bytes register once:
        re-sending the same file dedups against the existing
        chat-inbound artifact instead of minting a duplicate row.

        ``inbound_artifact_hook`` is an optional callable
        ``(artifact, data) -> object`` (injected, like the store
        itself — the L5 composition wires the WS3-P7 desk-bundle
        landing here).  When present, it is offered every file
        that inbound registration just stored, bytes in hand; it
        decides by content (the bundle contract), never by name.
        Fail-open exactly like registration: a hook failure is
        journaled and the message flows on.

        ``durable_outbox`` (H-26, both options, new user rule):
        ``None`` (the default) means ON wherever a ``db`` is available
        — every send becomes a row before it becomes a network call,
        and receipts are queryable via :meth:`receipts` / ``nm sent``.
        Pass ``False`` to opt out explicitly (fire-and-forget sends,
        the old behaviour); pass ``True`` to force it on (and log a
        warning when there is no db to persist to). Per-send
        ``durable=True`` overrides the flag. Durable sends are for
        anything the owner would care about losing (reports, media,
        digests); typing indicators never use the outbox.
        ``durable_drain_sync`` drains the outbox synchronously inside
        :meth:`send` (so callers still get a delivery verdict); False
        returns a receipt handle immediately and leaves delivery to a
        later drain. ``retry_policy`` overrides the default
        classified-retry backoff (tests pass a zero-delay policy).
        """
        if not adapters:
            raise ValueError("ChatGateway needs at least one adapter")
        self.adapters = dict(adapters)
        #: Preflight failures by adapter name (redacted). Populated in
        #: :meth:`start` when an adapter's preflight raises — the caller
        #: (e.g. ``run_chat_bot``) reads this to report the ACTUAL failure
        #: reason instead of a generic "did NOT start — set the token"
        #: message that sends the owner chasing a token that's already set.
        self.preflight_errors: dict[str, str] = {}
        self._known = dict(adapters)
        #: Lazy factory for hot-starting a platform that was skipped at boot
        #: (dependency installed since, credentials added, …).
        self._adapter_builder = adapter_builder
        #: Optional os.SessionBridge (L6), injected to keep layering clean.
        self.session_bridge = session_bridge
        self.db = db
        self.dry_run = dry_run
        self.clock = clock
        self.owner_chats = set(owner_chats or ())
        #: Sender ids that are the owner on ANY chat (``partner.owner_sender_ids``,
        #: the same set the Telegram adapter gates callbacks on). The chat-key
        #: test above cannot see the owner in a group — a group chat key is
        #: never in owner_chats — and it cannot see a button tap, which
        #: carries no owner stamp. The owner is a PERSON, not a chat: his
        #: commands are exempt wherever he sends them, typed or tapped,
        #: DM or group. A sender id is platform-independent (his Telegram
        #: user id is the same number on every Telegram surface), so this
        #: also covers surfaces whose chat key carries an adapter prefix.
        self.owner_sender_ids = {
            str(v).strip() for v in (owner_sender_ids or ())
            if str(v).strip()
        }
        self.us_chats = set(us_chats or ())
        self._inbound: IncomingHandler | None = None
        #: Cross-platform identity store (see __init__ docstring).
        self.identity_store = identity_store
        #: MemberRegistry feeding state: injected instance,
        #: False = explicit-unbound, None = resolve shared
        #: lazily.  _registry_resolved latches the lazy door
        #: (including failure — a broken configured store is
        #: journaled once, never retried per message).
        if member_registry is False:
            self.member_registry = None
        elif member_registry is not None:
            if not callable(getattr(member_registry,
                                    "observe_surface", None)):
                raise TypeError(
                    "member_registry must provide "
                    "observe_surface()")
            self.member_registry = member_registry
        else:
            # Resolve the env-configured shared registry ONCE
            # at construction, fail-fast like every other
            # stack's bind: a configured-but-unopenable store
            # raises here, never catch-and-degrade per message.
            from ...community.member_registry import (
                shared_member_registry)
            self.member_registry = shared_member_registry()
        self._registry_resolved = True
        self._registry_feed_stats = {"fed": 0, "skipped": 0,
                                     "failed": 0}
        #: Known-surface coalescing cache: (platform, sender)
        #: -> (canonical, fed_at).  Repeat sightings inside
        #: an hour stamp from cache with no sqlite write, so
        #: a busy group does not serialize adapter threads on
        #: the registry lock per message.
        self._registry_known: dict[tuple[str, str],
                                   tuple[str, float]] = {}
        #: New-surface mint budget window (timestamps).
        self._registry_mints: list[float] = []
        #: Adapter lid-mapping pair coalescing: canon pair
        #: -> applied_at.  The bridge reports sender alt on
        #: EVERY message; the coordinator runs once an hour
        #: per pair, not per message.
        self._lid_pair_seen: dict[tuple[str, str], float] = {}
        self._lid_mapping_stats = {"applied": 0,
                                   "refused": 0,
                                   "skipped": 0}
        self._contact_share_stats = {"attested": 0,
                                     "third_party": 0,
                                     "refused": 0}
        self._contact_attested_seen: dict[
            tuple[str, str], float] = {}
        #: Inbound-file artifact registration (see __init__
        #: docstring).  Duck-typed ArtifactStore or None.
        self.artifact_store = artifact_store
        #: Optional post-registration hook over stored inbound
        #: files (see __init__ docstring).  Callable or None.
        self.inbound_artifact_hook = inbound_artifact_hook
        #: Optional console mirror: called with each inbound ChatMessage so
        #: the local terminal can show a rich card. Best-effort — never
        #: raises, never blocks the feed. Set by scripts/run_chat_bot.py.
        self.console_mirror: Callable[[Any], None] | None = None
        #: Wave 32 inbound/outbound observers: fail-open taps on
        #: the one funnel (deployment probe runners wait for a
        #: button tap / bot /start / menu send through these;
        #: nothing else may fork the feed). Inbound observers run
        #: synchronously just before pending-sparks delivery and
        #: the brain handler — after the system-notification /
        #: machine-chatter / rate-limit filters, so they see
        #: exactly the messages that dispatch — and must be fast
        #: and never raise into intake (a raising observer is
        #: journaled and skipped). Outbound observers run after a
        #: direct/durable send verdict, never for dry-run or
        #: contained/private sends.
        self._inbound_observers: list[Callable[[Any], Any]] = []
        self._outbound_observers: list[Callable[..., Any]] = []
        self._observers_lock = threading.Lock()
        #: Proven-delivered outbound log for UX dedupe:
        #: (seq, chat_key, text, proven) at the verdict
        #: funnel; proven = ok and not queued/unknown.
        self._ux_outbound_log: list = []
        self._ux_outbound_seq = 0
        self._chat_locks: dict[str, threading.Lock] = {}
        #: Outbox lanes state (see _submit_outbox_lane).  The
        #: executor builds lazily on first send so constructing a
        #: gateway never spawns threads it may not need.
        self._tune = tune
        self._outbox_lane_workers = outbox_lane_workers
        self._outbox_executor: Any = None
        self._outbox_lane_lock = threading.Lock()
        self._outbox_lane_local = threading.local()
        self._outbox_seen: dict[tuple[str, str], Any] = {}
        self._outbox_seen_order: list[tuple[str, str]] = []
        self._outbox_lane_stats = {"submitted": 0, "sent": 0,
                                   "failed": 0, "suppressed": 0,
                                   "unresolved": 0, "deduped": 0,
                                   "retries": 0, "fallbacks": 0}
        #: Last-use stamp per chat lock (hang-fix 2026-12-13): the
        #: prune below needs to know which locks are idle, and the
        #: rate-limit stamp is not a use stamp. Pruned alongside.
        self._chat_lock_seen_at: dict[str, float] = {}
        self._locks_guard = threading.Lock()
        #: Durable outbox (G2, H-26). Built lazily from ``db`` when
        #: durability is on and no outbox was injected. Without a db
        #: there is nowhere to persist rows, so durability degrades to
        #: direct sends (logged, never a silent drop). Default (None)
        #: is ON when a db is available, OFF without one.
        if durable_outbox is None:
            durable_outbox = db is not None or outbox is not None
        self.durable_outbox = bool(durable_outbox)
        self.outbox = outbox
        if self.durable_outbox and self.outbox is None:
            if db is not None:
                try:
                    self.outbox = Outbox(db)
                except Exception as exc:  # noqa: BLE001 - durability is opt-in, never fatal
                    _log.warning("chat gateway: could not build outbox: %s", exc)
                    self.outbox = None
            else:
                _log.warning("chat gateway: durable_outbox needs a db — "
                             "sends will go direct (no receipts)")
        self.durable_drain_sync = bool(durable_drain_sync)
        self.retry_policy = retry_policy
        #: Guards ``adapters``/``_known``: start_one/stop_one mutate them from
        #: the control thread while send()/status()/stop() read them from
        #: adapter, pool, and autonomy threads. Unlocked, a stop_one() pop
        #: racing a stop()/status() iteration raised "dictionary changed size
        #: during iteration".
        self._adapters_guard = threading.Lock()
        #: Guards ``stats``: inbound/dropped/dry_run counters are bumped from
        #: every adapter thread plus the pool; ``+=`` on a dict value is a
        #: read-modify-write and lost increments otherwise.
        self._stats_lock = threading.Lock()
        #: Inbound windows are PER SENDER PER CHAT, not per chat and
        #: not per platform (2026-12-13: one sender's 128-message
        #: startup flood filled the whole chat's 60/hour window and
        #: silenced the owner's commands in that chat). A single spam
        #: sender exhausts ONLY its own window now; every other
        #: sender in the same chat keeps its own budget. Keyed by
        #: ``chat.key`` + sender id (an anonymous sender — no id at
        #: all — shares the chat's bare key, the conservative
        #: fallback), created lazily on first message.
        self._windows: dict[str, _HourWindow] = {}
        #: Sender ids LEARNED to be the owner: whenever a message
        #: passes as owner-exempt (owner chat, owner sender id,
        #: self-chat stamp), its sender id is remembered, so the
        #: owner's commands in a GROUP stay exempt even when
        #: ``partner.owner_sender_ids`` was never configured — the
        #: group chat key is never in owner_chats, and without this
        #: the owner in a group was rate-limited like a stranger.
        #: In-memory for the session; configured ids always win.
        self._learned_owner_senders: set[str] = set()
        #: Recent rate-limit drops, newest last (bounded ring): every
        #: drop is REGISTERED here and (when a db exists) in the
        #: durable ``gateway_drops`` table — a drop is never silent
        #: or invisible. ``drops()`` / ``status()`` expose them.
        self._recent_drops: list[dict[str, Any]] = []
        self._recent_drops_lock = threading.Lock()
        self._drops_table_ready = False
        #: Last honest rate-limit reply per chat key (epoch seconds): a
        #: limited sender hears WHY once per hour per chat, never once
        #: per dropped message — the reply itself must never become a
        #: flood. See _notify_rate_limited.
        self._limited_reply_at: dict[str, float] = {}
        self._max_per_hour = int(max_per_hour)
        self.stats = {"dropped_rate_limited": 0, "dry_run_sends": 0,
                      "inbound": 0, "machine_chatter_ignored": 0,
                      "own_system_notifications_ignored": 0,
                      "outbound_duplicates_suppressed": 0}
        #: Exactly-once notification ledger (wave 17), shared with the
        #: Notifier through the same database: outbound system sends
        #: claim their fingerprint here (double-send/quoted re-send
        #: guard across surfaces), and inbound copies of our own
        #: notifications are recognised against it so Devon never
        #: answers them as conversation.
        self.notification_ledger = notification_ledger_for(
            db, scope=f"gateway:{id(self)}")
        #: Bot-first sender arbitration (duplicate-sends fix,
        #: bot_down.py): the sustained down-detector for the
        #: Telegram BotFather bots, plus the two policy knobs.
        #: Built here so every sender in this gateway — the
        #: Notifier, the runtime's arbitration, the tick markers
        #: — reads ONE verdict. The detector reads the live
        #: adapter map, so hot-started adapters are seen.
        from .bot_down import (
            BotDownDetector, bot_first_enabled,
            userbot_fallback_enabled)
        self.bot_first = (True if bot_first is None
                          else bool(bot_first))
        if bot_first is None:
            self.bot_first = bot_first_enabled()
        self.userbot_fallback = (True if userbot_fallback is None
                                 else bool(userbot_fallback))
        if userbot_fallback is None:
            self.userbot_fallback = userbot_fallback_enabled()
        self.bot_down = BotDownDetector(
            self._snapshot_adapters,
            probes=bot_down_probes,
            probe_interval_s=bot_down_probe_interval_s)

    # ── lifecycle ────────────────────────────────────────────────────────────
    def _bump(self, key: str, amount: int = 1) -> None:
        """Thread-safe stats increment (see ``_stats_lock``)."""
        with self._stats_lock:
            self.stats[key] = self.stats.get(key, 0) + amount

    def _adapter_for(self, platform: str) -> ChatAdapter | None:
        """Thread-safe adapter lookup (see ``_adapters_guard``)."""
        with self._adapters_guard:
            return self.adapters.get(platform)

    def _snapshot_adapters(self) -> dict[str, ChatAdapter]:
        with self._adapters_guard:
            return dict(self.adapters)

    def start(self, handler: IncomingHandler) -> list[str]:
        # Adapters always deliver into the gateway's funnel (registry, rate
        # limit, error isolation); the brain's handler sits at the far end of it.
        self._inbound = handler
        # One-time interactive setup (e.g. Telegram first-run login) must run
        # on the main thread while the keyboard is still free — the console
        # starts below and reads stdin from then on.
        for name in list(self._snapshot_adapters()):
            try:
                adapter = self._adapter_for(name)
                if adapter is None:
                    continue
                adapter.preflight()
            except KeyboardInterrupt:  # noqa: E106 - re-raised; only adapter errors are swallowed
                raise
            except Exception as exc:  # noqa: BLE001 - login failed: keep the rest
                # scrub_secrets: the exception may carry the full request URL
                # including a Telegram bot token (HttpClient embeds it).
                reason = scrub_secrets(str(exc))
                self.preflight_errors[name] = reason
                _log.warning("chat preflight failed for %s: %s", name, reason)
                self._unwire_lid_mapping(adapter)
                with self._adapters_guard:
                    self.adapters.pop(name, None)
        started: list[str] = []
        for name, adapter in self._snapshot_adapters().items():
            self._wire_lid_mapping(name, adapter)
            try:
                _started = adapter.start(self._on_inbound)
            except Exception:
                self._unwire_lid_mapping(adapter)
                raise
            if _started:
                started.append(name)
            elif not (adapter._thread is not None
                      and adapter._thread.is_alive()):
                # Already-running False keeps the live
                # seat wired; only a dead start unwires.
                self._unwire_lid_mapping(adapter)
        _log.info("chat gateway up: %s (dry_run=%s)", ",".join(started) or "none", self.dry_run)
        return started

    def add_inbound_observer(
            self, fn: Callable[[Any], Any]) -> Callable[[], None]:
        """Register a fail-open inbound observer; returns the
        unsubscribe callable. See the ``__init__`` note for the
        exact placement in the funnel."""
        with self._observers_lock:
            self._inbound_observers.append(fn)

        def _unsubscribe() -> None:
            with self._observers_lock:
                if fn in self._inbound_observers:
                    self._inbound_observers.remove(fn)

        return _unsubscribe

    def add_outbound_observer(
            self, fn: Callable[..., Any]) -> Callable[[], None]:
        """Register a fail-open outbound observer called as
        ``fn(platform, chat, text, buttons=..., result=...,
        system_notification=..., notification_class=...)``
        after a send verdict; returns the unsubscribe callable."""
        with self._observers_lock:
            self._outbound_observers.append(fn)

        def _unsubscribe() -> None:
            with self._observers_lock:
                if fn in self._outbound_observers:
                    self._outbound_observers.remove(fn)

        return _unsubscribe

    def _notify_inbound_observers(self, message: ChatMessage) -> None:
        with self._observers_lock:
            observers = list(self._inbound_observers)
        for fn in observers:
            try:
                fn(message)
            except Exception as exc:  # noqa: BLE001 - fail-open
                record_failure(
                    "gateway.ChatGateway.inbound_observer", exc)

    def _notify_outbound_observers(
            self, platform: str, chat: ChatRef, text: str, *,
            buttons: Any, result: SendResult,
            system_notification: bool,
            notification_class: str) -> None:
        with self._observers_lock:
            self._ux_outbound_seq += 1
            _proven = bool(getattr(result, "ok", False)) \
                and not getattr(result, "queued", False) \
                and not getattr(
                    result, "delivery_unknown", False)
            self._ux_outbound_log.append(
                (self._ux_outbound_seq,
                 str(getattr(chat, "key", "") or ""),
                 str(text or "")[:4000], _proven))
            del self._ux_outbound_log[:-200]
            observers = list(self._outbound_observers)
        for fn in observers:
            try:
                fn(platform, chat, text, buttons=buttons,
                   result=result,
                   system_notification=system_notification,
                   notification_class=notification_class)
            except Exception as exc:  # noqa: BLE001 - fail-open
                record_failure(
                    "gateway.ChatGateway.outbound_observer", exc)

    def stop(self) -> None:
        executor = getattr(self, "_outbox_executor", None)
        if executor is not None:
            self._outbox_executor = None
            try:
                executor.shutdown(wait=False)
            except Exception as exc:  # noqa: BLE001
                record_failure("gateway.outbox_lanes_stop", exc)
        for adapter in self._snapshot_adapters().values():
            self._unwire_lid_mapping(adapter)
            try:
                adapter.stop()
            except Exception as exc:  # noqa: BLE001
                # One adapter's stop must never prevent the rest from
                # stopping — but the failure is now logged, not swallowed.
                _log.warning(
                    "chat gateway: stop failed for %s: %s",
                    getattr(adapter, "name", "?"),
                    scrub_secrets(str(exc)),
                )

    # ── hot start/stop (control commands) ───────────────────────────────────
    def known_platforms(self) -> list[str]:
        """Every platform the owner could start here: the ones this
        gateway was built with PLUS the builder's whole catalogue —
        a never-built platform is known-but-not-running, not
        unknown."""
        return sorted(set(self._known) | set(PLATFORM_CATALOGUE))

    def set_rate_limit(self, limit: int) -> None:
        """Change the per-chat hourly inbound cap live.

        Power mode calls this with 0 (= unlimited); locking power restores the
        configured base. Existing windows pick the new limit up immediately.
        """
        self._max_per_hour = int(limit)
        # Snapshot first, then update each window under its own lock (see
        # _HourWindow.set_limit): no lock is ever held across a window lock
        # here, so the _locks_guard -> window-lock ordering used by
        # _on_inbound/_pending_total can never invert.
        with self._locks_guard:
            windows = list(self._windows.values())
        for window in windows:
            window.set_limit(self._max_per_hour)

    def start_one(self, name: str, handler: IncomingHandler,
                  adapter: ChatAdapter | None = None) -> dict[str, Any]:
        """Hot-start one platform. An explicit *adapter* supersedes
        the known instance and the builder — the pairing live-attach
        reconcile builds the WhatsApp adapter against the resolved
        account's own bridge port, which neither the boot-time known
        instance nor the config-driven builder can know."""
        name = name.strip().lower()
        if adapter is None:
            with self._adapters_guard:
                adapter = self._known.get(name)
        if adapter is None and self._adapter_builder is not None:
            try:
                adapter = self._adapter_builder(name)
            except Exception as exc:  # noqa: BLE001 - report, don't crash the session
                return {"ok": False, "error": scrub_secrets(str(exc))}
        if adapter is None:
            return {"ok": False, "error": f"platform {name!r} is unknown or disabled in settings"}
        # Check-and-register is atomic under _adapters_guard: adapter.start
        # only spawns the receive thread (non-blocking, no callbacks), so
        # holding the guard across it is safe and closes the
        # double-start race between two control threads.
        with self._adapters_guard:
            current = self.adapters.get(name)
            if (current is not None and current._thread is not None
                    and current._thread.is_alive()):
                return {"ok": False, "error": f"{name} is already running"}
            self._known[name] = adapter
            self.adapters[name] = adapter
            self._wire_lid_mapping(name, adapter)
            # Hot-start delivers through the SAME funnel as
            # boot start: shared-contact strip, identity
            # doors, rate limit.  adapter.start(handler)
            # here bypassed all of it.
            self._inbound = handler
            try:
                started = adapter.start(self._on_inbound)
            except Exception as exc:  # noqa: BLE001 - report, don't crash the session
                # adapter.start runs preflight internally; its exception may
                # carry a token-bearing URL — redact before it leaves here.
                reason = scrub_secrets(str(exc))
                self.preflight_errors[name] = reason
                self.adapters.pop(name, None)
                self._unwire_lid_mapping(adapter)
                return {"ok": False, "error": reason}
        if not started and not (
                adapter._thread is not None
                and adapter._thread.is_alive()):
            self._unwire_lid_mapping(adapter)
            with self._adapters_guard:
                if self.adapters.get(name) is adapter:
                    self.adapters.pop(name, None)
        if started:
            _log.info("chat platform started on demand: %s", name)
            return {"ok": True, "platform": name}
        return {"ok": False, "error": f"{name} was already running"}

    def stop_one(self, name: str) -> dict[str, Any]:
        name = name.strip().lower()
        # Pop-then-stop is atomic under _adapters_guard: adapter.stop only
        # sets the stop event (non-blocking), so no deadlock with an adapter
        # thread calling back into the gateway.
        with self._adapters_guard:
            adapter = self.adapters.pop(name, None)
        if adapter is None:
            return {"ok": False, "error": f"{name} is not running"}
        self._unwire_lid_mapping(adapter)
        try:
            adapter.stop()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": scrub_secrets(str(exc))}
        _log.info("chat platform stopped on demand: %s", name)
        return {"ok": True, "platform": name}

    @property
    def delivery_mode(self) -> str:
        """Effective delivery mode for substantive sends.

        ``durable`` — sends go through the outbox (row first, receipt
        after); ``direct`` — durability off by construction;
        ``durable-requested-unavailable`` — durability was requested
        but no outbox exists (no db), so sends go direct and carry
        ``delivery_degraded=True`` on their result.
        """
        if self.outbox is not None:
            return "durable"
        if self.durable_outbox:
            return "durable-requested-unavailable"
        return "direct"

    def status(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        with self._adapters_guard:
            names = sorted(set(list(self.adapters) + list(self._known)))
            known = dict(self._known)
            running = set(self.adapters)
        for name in names:
            adapter = known.get(name)
            if adapter is None:
                continue
            out[name] = {
                **adapter.health(),
                "running_in_session": name in running,
                "hour_pending": self._pending_total(),
            }
        with self._stats_lock:
            out["_stats"] = dict(self.stats)
        out["_delivery_mode"] = self.delivery_mode
        out["_member_registry"] = {
            "bound": bool(self.member_registry),
            "resolved": bool(self._registry_resolved),
            **self._registry_feed_stats,
        }
        try:
            out["_outbox_lanes"] = self.outbox_lane_stats()
        except Exception:  # noqa: BLE001 - status never raises
            pass
        # Rate-limit state, inspectable from the terminal: what was
        # dropped, where, and how full each sender's window is — the
        # 2026-12-13 silence was invisible exactly because none of
        # this existed anywhere queryable.
        out["_rate_limits"] = {
            "dropped_rate_limited": self.stats.get(
                "dropped_rate_limited", 0),
            "machine_chatter_ignored": self.stats.get(
                "machine_chatter_ignored", 0),
            "own_system_notifications_ignored": self.stats.get(
                "own_system_notifications_ignored", 0),
            "outbound_duplicates_suppressed": self.stats.get(
                "outbound_duplicates_suppressed", 0),
            "recent_drops": self.drops(limit=10),
            "windows": self._window_snapshot(limit=50),
        }
        # Bot-first arbitration state (duplicate-sends fix): which
        # Telegram bot is proven down, and why — so /status and the
        # owner can see which sender is authoritative. The "_"
        # prefix keeps it out of _running_platforms / resolver sets.
        try:
            detector = getattr(self, "bot_down", None)
            if detector is not None:
                out["_bot_down"] = detector.status()
        except Exception:  # noqa: BLE001 - status never raises
            pass
        return out

    def preferred_telegram_sender(
            self, chat: ChatRef | str) -> str | None:
        """The Telegram platform a reply to ``chat`` should go out
        on (double-send-still): one sender per chat, bot-first.

        Bot-first among the RUNNING adapters, in
        ``TELEGRAM_BOT_PREFERENCE`` order; the userbot covers only
        when the bots are proven down (the sustained detector
        verdict) and the userbot fallback is enabled. A bot
        candidate is a target only when the detector proves it UP:
        a running-but-unproven adapter (never started, suspect,
        stale verdict) must never take a reply another surface
        could send — a wrong redirect is silence, a missed one is
        at worst a double the answer-claim suppress catches. No
        detector means no opinion on a bot candidate. Returns None
        when the helper has no opinion — a non-Telegram chat, no
        Telegram adapter running, or the ``NM_TELEGRAM_BOT_FIRST``
        kill-switch off — and the caller keeps the message's own
        platform. It never raises, and it never decides
        reachability: whether the preferred sender can actually
        post in this room (a group the bot never joined, a DM the
        bot cannot open) is the caller's gate.
        """
        try:
            from .bot_down import TELEGRAM_BOT_PREFERENCE

            ref = (chat if isinstance(chat, ChatRef)
                   else ChatRef.parse(str(chat)))
            platform = str(getattr(ref, "platform", "") or "")
            if platform not in ("telegram-bot",
                                "telegram-personal", "telegram"):
                return None
            if not bool(getattr(self, "bot_first", True)):
                return None
            running = set(self._snapshot_adapters())
            if not running:
                return None
            detector = getattr(self, "bot_down", None)
            if detector is not None:
                try:
                    if detector.bots_down():
                        if not bool(getattr(
                                self, "userbot_fallback", True)):
                            return None
                        return ("telegram"
                                if "telegram" in running else None)
                except Exception:  # noqa: BLE001 - verdict fault: preference order decides
                    pass
            for cand in TELEGRAM_BOT_PREFERENCE:
                if cand not in running:
                    continue
                if cand == "telegram":
                    return cand
                # A bot takes a reply only on a proven-up verdict.
                if detector is None:
                    return None
                try:
                    if detector.verdict(cand) == "up":
                        return cand
                except Exception:  # noqa: BLE001 - unproven: no opinion
                    return None
            return None
        except Exception:  # noqa: BLE001 - no opinion on a probe fault
            return None

    def _window_snapshot(self, limit: int = 50) -> list[dict[str, Any]]:
        """Per-sender windows by pending count, most-full first."""
        with self._locks_guard:
            items = [(key, w.pending()) for key, w in self._windows.items()]
        items.sort(key=lambda kv: kv[1], reverse=True)
        return [{"window": key, "pending": n, "limit": self._max_per_hour}
                for key, n in items[:max(0, limit)]]

    def drops(self, limit: int = 20) -> list[dict[str, Any]]:
        """Recent rate-limit drops, newest first (in-memory ring)."""
        with self._recent_drops_lock:
            recent = list(self._recent_drops)
        return recent[::-1][:max(0, limit)]

    @staticmethod
    def _rate_window_key(message: ChatMessage) -> str:
        """Rate-limit window for one message: its chat AND its sender.

        One sender's flood must never consume another sender's
        budget in the same chat — the 2026-12-13 silence. An
        anonymous message (no sender id) falls back to the bare
        chat key, the conservative shared bucket.
        """
        sender = str(getattr(message, "sender_id", "") or "").strip()
        key = str(getattr(message.chat, "key", "") or "")
        return f"{key}\x00{sender}" if sender else key

    def _register_drop(self, message: ChatMessage, reason: str) -> None:
        """Record a rate-limit drop: in-memory ring + durable table.

        Never raises: registration must never break intake. The
        durable row is one per (chat, sender, hour) with a count,
        so a 128-message burst is one row, not 128 rows.
        """
        now = self.clock()
        record = {
            "ts": now,
            "chat_key": str(getattr(message.chat, "key", "") or ""),
            "sender_id": str(getattr(message, "sender_id", "") or ""),
            "sender": str(getattr(message, "sender", "") or ""),
            "text": str(getattr(message, "text", "") or "")[:200],
            "reason": reason,
        }
        with self._recent_drops_lock:
            self._recent_drops.append(record)
            del self._recent_drops[:-200]
        if self.db is None:
            return
        try:
            if not self._drops_table_ready:
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS gateway_drops ("
                    "chat_key TEXT NOT NULL, sender_id TEXT NOT NULL, "
                    "hour_bucket INTEGER NOT NULL, count INTEGER NOT NULL "
                    "DEFAULT 0, first_ts REAL NOT NULL, last_ts REAL NOT NULL, "
                    "sample_text TEXT NOT NULL DEFAULT '', "
                    "reason TEXT NOT NULL DEFAULT '', "
                    "PRIMARY KEY (chat_key, sender_id, hour_bucket))")
                self._drops_table_ready = True
            bucket = int(now // 3600)
            self.db.execute(
                "INSERT INTO gateway_drops (chat_key, sender_id, "
                "hour_bucket, count, first_ts, last_ts, sample_text, "
                "reason) VALUES (?, ?, ?, 1, ?, ?, ?, ?) "
                "ON CONFLICT(chat_key, sender_id, hour_bucket) DO UPDATE "
                "SET count = count + 1, last_ts = excluded.last_ts, "
                "sample_text = excluded.sample_text",
                (record["chat_key"], record["sender_id"], bucket, now,
                 now, record["text"], reason))
        except Exception as exc:  # noqa: BLE001 - registration is best-effort
            _log.debug("gateway drop registration failed: %s", exc)

    def _pending_total(self) -> int:
        """Sum of in-window inbound events across all chats (diagnostics)."""
        total = 0
        with self._locks_guard:
            for window in self._windows.values():
                total += window.pending()
        return total

    def _prune_windows(self, now: float) -> None:
        """Drop rate windows idle for a day. One entry per chat key seen is
        otherwise a slow unbounded leak on a years-running bot. Acquires
        ``_locks_guard`` itself — never call while holding it."""
        with self._locks_guard:
            stale: list[str] = []
            if len(self._windows) > 1000:
                stale = [
                    key for key, window in self._windows.items()
                    if not window._events or window._events[-1] < now - 86400.0
                ]
                for key in stale:
                    self._windows.pop(key, None)
            # Same leak class, same prune (hang-fix 2026-12-13): the
            # per-chat send locks and last-rate-limit-reply stamps
            # grew one entry per chat forever with no pruning at all.
            # A lock object dropped here is still held by any sender
            # already inside it (the caller keeps its reference); a
            # sender arriving after the prune builds a fresh lock, so
            # pruning only runs for chats idle over a day — a live
            # chat never loses its lock mid-send.
            stale_locks: list[str] = []
            if len(self._chat_locks) > 1000:
                stale_locks = [
                    key for key in self._chat_locks
                    if self._chat_lock_seen_at.get(key, 0.0) < now - 86400.0
                ]
                for key in stale_locks:
                    self._chat_locks.pop(key, None)
                    self._chat_lock_seen_at.pop(key, None)
                    self._limited_reply_at.pop(key, None)
        if stale:
            _log.info("chat gateway: pruned %d idle rate windows", len(stale))
            self._bump("inbound_service")
        if stale_locks:
            _log.info("chat gateway: pruned %d idle chat locks", len(stale_locks))

    # ── registry ─────────────────────────────────────────────────────────────
    def platforms_for_chat_id(self, chat_id: str) -> list[str]:
        """Platforms the chat registry has seen this chat id on.

        Owner rows first, then most-recently-active — the data-driven way
        to resolve a bare ``owner_chats`` entry (``"123456789"``) to a
        platform without guessing.  Never raises.
        """
        if self.db is None or not chat_id:
            return []
        try:
            rows = self.db.query(
                "SELECT platform, MAX(is_owner) AS own, MAX(last_active) AS la "
                "FROM chats WHERE chat_id = ? "
                "GROUP BY platform ORDER BY own DESC, la DESC",
                (str(chat_id),),
            )
            return [str(r.get("platform") or "")
                    for r in rows if r.get("platform")]
        except Exception as exc:  # noqa: BLE001 - registry is best-effort
            record_failure('gateway.ChatGateway.platforms_for_chat_id', exc)
            return []

    def register_chat(self, chat: ChatRef) -> dict[str, Any]:
        """Upsert a chat into the registry; returns the row (or a local one)."""
        key = chat.key
        is_owner = 1 if key in self.owner_chats else 0
        in_us = 1 if key in self.us_chats else 0
        if self.db is None:
            return {"key": key, "is_owner": is_owner, "in_us": in_us}
        try:
            from ...storage.conversations import ConversationLog
            row = ConversationLog(self.db).upsert_chat(
                chat_id=key, platform=chat.platform,
                platform_chat_id=chat.chat_id, kind=chat.kind,
                title=chat.title, peer=chat.peer, is_owner=is_owner,
                in_us=in_us, now=self.clock())
            return row or {"key": key, "is_owner": is_owner, "in_us": in_us}
        except Exception as exc:  # noqa: BLE001 - registry must never block a message
            _log.debug("chat registry upsert failed: %s", exc)
            return {"key": key, "is_owner": is_owner, "in_us": in_us}

    def touch(self, chat: ChatRef) -> None:
        if self.db is None:
            return
        try:
            from ...storage.conversations import ConversationLog
            ConversationLog(self.db).touch_chat(chat.key, self.clock())
        except Exception as exc:  # noqa: BLE001 - touch is best-effort, but log it
            _log.warning("chat touch failed for %s: %s", chat.key, exc)

    def _notify_rate_limited(self, message: ChatMessage) -> None:
        """Tell a limited sender WHY, once per hour per chat.

        A dropped command is never ignored silently: the sender gets
        one short reply naming the limit. Bounded to one reply per
        chat key per hour so the reply itself can never become a
        flood — the stamp is set BEFORE sending, so a failed send
        does not retry. Best-effort and never raises: a notification
        failure must not break the feed. The owner never reaches
        here (exempt by the sender test in _on_inbound).
        """
        try:
            key = message.chat.key
            now = self.clock()
            if now - float(self._limited_reply_at.get(key) or 0) < 3600.0:
                return
            self._limited_reply_at[key] = now
            self.send(
                message.chat.platform, message.chat,
                "I'm at my message limit for this chat right now — "
                "slow down a little and try again in a bit.",
            )
        except Exception as exc:  # noqa: BLE001 - notification never breaks intake
            _log.debug("rate-limit notice failed for %s: %s",
                       message.chat.key, exc)

    # ── inbound ──────────────────────────────────────────────────────────────
    def _on_inbound(self, message: ChatMessage) -> None:
        self._bump("inbound")
        # Forged-stamp strip: identity stamps are gateway-
        # minted only.  A caller-supplied meta value must
        # never flow downstream when the store/registry is
        # unbound or feeding fails.
        for _stamp in ("person_id", "registry_canonical",
                       "registry_canonical_id",
                       "registry_fed", "registry_feed_skip"):
            message.meta.pop(_stamp, None)
        # Shared-contact digits leave meta NOW, before
        # total recall / observers / brain: the card phone
        # is identity evidence for one door, not content.
        # It rides a private attribute to
        # _apply_shared_contact, which stamps verdict only.
        message._shared_contact_pending = (
            message.meta.pop("shared_contacts", None)
            or message.meta.pop("shared_contact", None))
        row = self.register_chat(message.chat)
        self.touch(message.chat)
        # Owner messages are NEVER rate-limited: the cap exists to protect
        # the bot from group floods, not to drop the owner's own commands.
        # Same single owner test the partner runtime uses for gating, so
        # the two can never disagree — plus the SENDER test: the owner is
        # a person, not a chat. The chat-key test alone could never see
        # him in a group (a group chat key is never in owner_chats) or on
        # a button tap (which carries no owner stamp), so his game
        # commands were dropped at the cap exactly like a stranger's.
        # The sender id is the same number on every Telegram surface,
        # so one set covers typed commands, taps, DMs and groups.
        # Chat-key proof counts only in a DM: a group key in
        # owner_chats must never make every member the owner —
        # in a room, identity is the SENDER (2026-12-22).
        _chat_proof = is_owner_chat(
            message.chat,
            owner_chats=self.owner_chats,
            db_is_owner=bool(row.get("is_owner")),
        ) and str(getattr(message.chat, "kind", "") or "") == "dm"
        # Webhook chat_id is caller-asserted JSON: chat proof counts
        # only for HMAC-signed posts. Token/open callers claiming an
        # owner chat_id are participants, never the owner.
        if str(getattr(message.chat, "platform", "") or "") == "webhook" \
                and (message.meta or {}).get("webhook_auth") != "hmac":
            _chat_proof = False
        is_owner = _chat_proof \
            or (message.meta or {}).get("self_chat") is True \
            or (message.meta or {}).get("owner_command") is True \
            or str(message.sender_id or "").strip() in self.owner_sender_ids \
            or str(message.sender_id or "").strip() \
            in self._learned_owner_senders
        # Owner learning: an owner-exempt message teaches the gateway
        # its sender id, so the owner's commands in a group stay
        # exempt even when owner_sender_ids was never configured.
        if is_owner and str(message.sender_id or "").strip():
            sid = str(message.sender_id or "").strip()
            if sid not in self._learned_owner_senders:
                self._learned_owner_senders.add(sid)
                _log.info("gateway: learned owner sender %s", sid)
        # The self_chat verdict rides alongside the single owner test:
        # the WhatsApp adapter stamps it only for the paired account's
        # own "Message yourself" chat — a surface only the account
        # owner can write in. The runtime's operator test honors the
        # same stamp, so the two can never disagree. The owner_command
        # verdict is the same provenance one step over: the adapter
        # stamps it only on a bridge own_message event — a message
        # the paired account itself sent — in a group, promoted to a
        # turn because it parses as a registered command, so the
        # owner can command from inside a WhatsApp group. Same
        # agreement: the runtime honors it identically.
        # Stash the owner verdict on the message so downstream (runtime
        # command gating) uses the same answer instead of recomputing it
        # with less information.
        message.meta["is_owner"] = is_owner
        # Total recall: remember literally everything from every
        # surface (bot DM, userbot on the owner's own account,
        # WhatsApp, groups, channels) at this one choke point —
        # before rate limiting, so even a dropped flood message is
        # remembered per the configured ingest mode. Best-effort:
        # remembering never breaks intake. The brain's persist
        # dedupes against the total_recall_row_id stamp.
        if self.db is not None:
            try:
                from ...memory.total_recall import ingest_message as _tr_ingest
                _tr_ingest(self.db, message,
                           settings=getattr(self, "memory_settings", None),
                           is_owner=is_owner)
            except Exception as exc:  # noqa: BLE001
                record_failure("gateway.total_recall_ingest", exc)
        # Cross-platform identity: register the sender and stamp the
        # unified person_id on the message (the same meta seam as the
        # owner verdict / OS session). Registration auto-links ONLY on
        # the store's HIGH-confidence signals (phone match, owner
        # flag); weak signals are suggestions, never merges. Identity
        # bookkeeping never drops a message.
        _id_skip = bool(
            (message.meta or {}).get("service")
            or (message.meta or {}).get("sender_is_bot") is True
            or str(message.sender_id or "") in
            self._REGISTRY_SHARED_SENDER_IDS
            or str(message.sender_id or "").lower().endswith(
                ("@g.us", "@broadcast", "@newsletter"))
            or (str(getattr(message.chat, "platform", "")
                     or "").strip().lower() == "webhook"
                and (message.meta or {}).get(
                    "webhook_auth") != "hmac"))
        if self.identity_store is not None \
                and message.sender_id and not _id_skip:
            try:
                person = self.identity_store.register(
                    message.chat.platform, message.sender_id,
                    display_name=message.sender or "",
                    username=message.sender_username or "",
                    is_owner=is_owner)
                message.meta["person_id"] = person.person_id
            except Exception as exc:  # noqa: BLE001 - never drops
                record_failure(
                    "gateway.ChatGateway._on_inbound.identity", exc)
        # Service-feed messages (meta["service"]: status posts, call
        # offers, delete notices) are machine feed for the personal
        # surfaces, not conversation — and they do not get their own
        # buckets: EVERY WhatsApp status post lands in the single
        # "whatsapp:status@broadcast" chat.  Rate-limiting that bucket
        # at the conversational cap silently starved the whole status
        # family (viewing / reacting / saving) on any account whose
        # contacts post more statuses than the cap (2026-11-07: the
        # owner's toggles were on and nothing ever arrived).  The
        # limiter guards conversation; the service feed bypasses it.
        is_service = bool((message.meta or {}).get("service"))
        if is_service:
            self._bump("inbound_service")
        # Own system notifications (wave 17): our claim/mining/pulse/
        # failure notifications echo back inbound on sibling surfaces
        # (the personal bot's copy seen by the userbot, the userbot's
        # own send seen as the owner account).  They are NOT
        # conversation — Devon answered one with "say that again? i
        # spaced".  Unlike machine chatter this applies even when the
        # sender reads as the owner (that is exactly the userbot
        # shape), because the predicate requires system signals
        # (meta stamp / ledger fingerprint / banner+template), never
        # owner identity alone: Stephanie typing about sparks stays a
        # turn.  Marked on meta first so any downstream consumer
        # (runtime intake included) sees the same verdict.
        _own_bot_ids = {
            str(getattr(a, "_me_id", "") or "").strip()
            for name, a in self._snapshot_adapters().items()
            if "bot" in name or "personal" in name
        } - {""}
        # Owner commands are never system notifications (wave 18):
        # a self-chat / owner_command turn whose text is a slash
        # command is an explicit summons, even when the ledger
        # fingerprint matches content Devon sent before (a menu
        # line, an echoed "/help") or the text carries a banner
        # shape. Eating it here was a silent no-reply on the
        # owner's own command seat. The exemption needs the
        # adapter's provenance stamps (self_chat / owner_command —
        # only the paired account's own messages earn them) and
        # yields to explicit system meta stamps, which only our
        # own notification machinery sets. Plain banner/template
        # text in the self-chat stays ignored exactly as before:
        # that is the notification-echo shape this filter exists
        # for, and the adapter already persist-onlys Devon's own
        # reply echoes before they reach here.
        _meta = message.meta or {}
        # Generalized across surfaces (Stephanie: a report is an
        # example of a class): the stamps are the WhatsApp shape,
        # but the owner typing a slash command on ANY surface —
        # Telegram Saved Messages / bot DM, Discord self-DM,
        # local console — is the same explicit summons. is_owner
        # here is the gateway's own verdict (owner chat DM,
        # owner sender id, learned owner, adapter stamps), never
        # a stranger's claim.
        _owner_command_turn = bool(
            message.incoming
            and is_owner
            and str(message.text or "").strip().startswith("/")
            and not any(_meta.get(k) for k in (
                "system_notification", "notification_event_id",
                "notification_class", "own_system_notification")))
        if not _owner_command_turn and is_own_system_notification(
                message, own_sender_ids=_own_bot_ids,
                ledger=getattr(self, "notification_ledger", None)):
            mark_system_notification(message)
            self._bump("own_system_notifications_ignored")
            _log.info("gateway: ignoring own system notification in %s: "
                      "%.80s", message.chat.key, message.text)
            return
        # Machine chatter (2026-12-13): engine warmup / progress
        # lines are log-only — they never reach the brain and never
        # consume a rate window. The owner is never filtered (an
        # owner typing such a line is a human). This runs on service
        # messages too: a bot's warmup line routed as a peer_post
        # observation is still warmup text, not a turn and not an
        # observation worth keeping. Real signal content from the
        # same bot (an actual alert, not a warmup line) is not
        # chatter and flows normally.
        if not is_owner and is_machine_chatter(
                message.text,
                sender_is_bot=bool((message.meta or {}).get(
                    "sender_is_bot")),
                sender_id=str(message.sender_id or ""),
                sender_username=str(message.sender_username or "")):
            self._bump("machine_chatter_ignored")
            _log.debug("gateway: ignoring machine chatter from %s in %s: %.80s",
                       message.sender_id or message.sender,
                       message.chat.key, message.text)
            return
        if not is_owner and not is_service:
            prune_windows = False
            wkey = self._rate_window_key(message)
            with self._locks_guard:
                window = self._windows.get(wkey)
                if window is None:
                    window = _HourWindow(self._max_per_hour)
                    self._windows[wkey] = window
                    prune_windows = len(self._windows) > 1000
            if prune_windows:
                self._prune_windows(self.clock())
            if not window.allow(self.clock()):
                self._bump("dropped_rate_limited")
                self._register_drop(
                    message,
                    f"over {window.limit}/h for this sender in this chat")
                _log.warning("rate limit: dropping inbound from %s "
                             "(sender %s, >%s/h for this sender in this "
                             "chat)",
                             message.chat.key,
                             message.sender_id or message.sender,
                             window.limit)
                # Never silent: the sender hears WHY once per hour per
                # chat (see _notify_rate_limited). The owner never
                # reaches this branch — the sender test above exempts
                # him on every path — so this only ever answers a
                # stranger, and only once per window.
                self._notify_rate_limited(message)
                return
        # Attach the OS Session (when a bridge is injected): every surface
        # shares one Session per chat, so memory/persona/missions are keyed
        # off the session, not the platform. Never drops the message.
        # The value attached is the session's CONVERSATION id (deterministic
        # "platform:chat_id" — the chat key), NOT the session record's own
        # random id: conversation history is durable and keyed by the
        # conversation, so an ended/rotated session record must never
        # orphan it, and chat-key consumers (double-reply guard, per-chat
        # profiles, curation) must see the same scope the brain writes.
        if self.session_bridge is not None:
            try:
                session = self.session_bridge.session_for_message(
                    message, is_owner=is_owner)
                message.meta["os_session_id"] = session.conversation_id
                message.meta["os_gating_mode"] = session.state.get(
                    "gating_mode", "")
            except Exception:  # noqa: BLE001 — session attach never drops
                _log.debug("session attach failed for %s", message.chat.key,
                           exc_info=True)
        # Inbound-file artifact registration (WS1-P6): files a chat
        # surface saved to the media cache also land in the
        # ArtifactStore, so "the file you sent me yesterday" is
        # addressable via /artifact.  Deliberately FAIL-OPEN, like
        # the identity/session seams above: the method records its
        # own failures and never raises into the feed.
        self._register_inbound_artifacts(message)
        # MemberRegistry surface feeding: the message has
        # survived service/chatter/rate filters and will
        # dispatch, so its sender is a real platform-
        # authenticated sighting.  Identity-only, fail-open,
        # guarded inside (webhook HMAC-only etc.).  Stamps
        # meta["registry_canonical_id"] for downstream
        # cross-stack consumers; person_id (IdentityStore)
        # remains a separate id space, never conflated.
        self._feed_member_registry(message)
        # Adapter lid-mapping: the WhatsApp bridge reports
        # the sender's other addressing form (LID <-> phone
        # JID) on the message key; fold both surfaces into
        # one person in BOTH stores through the coordinator
        # instead of minting a twin per form.  Then the
        # shared-contact door: a contact card is tier-1
        # evidence ONLY when the card IS the sender.
        self._apply_sender_alt_mapping(message)
        self._apply_shared_contact(message)
        # Wave 32 observers: the message has survived every
        # intake filter and is about to dispatch (pending-sparks
        # delivery, then the brain handler). Synchronous, so a
        # probe waiter can snapshot pre-delivery state and claim
        # its own bound tap before the runtime sees it.
        self._notify_inbound_observers(message)
        # Start-the-bot pending delivery (wave 29): a member who
        # never started the public bot had their personal sparks
        # card queued instead of bulk-DM'd from the userbot.
        # Their /start (deep-link payload ``sparks`` or a pending
        # token) delivers it now, exactly once, before the menu
        # turn dispatches.  Best-effort: never breaks intake.
        try:
            _text = str(message.text or "").strip()
            if (message.incoming and _text.startswith("/start")
                    and str(getattr(message.chat, "kind", ""))
                    == "dm"
                    and is_bot_surface(message.chat.platform)):
                _payload = _text[len("/start"):].strip()
                _token = (_payload if _payload.startswith(
                    "sparks_") else "")
                from .notification_ledger import deliver_pending_sparks

                deliver_pending_sparks(
                    getattr(self, "notification_ledger", None),
                    dm_id=str(message.sender_id or
                              message.chat.chat_id or ""),
                    token=_token,
                    send=lambda plat, chat, txt, **kw:
                        self.send(plat, chat, txt, **kw),
                    platform=str(message.chat.platform))
        except Exception as exc:  # noqa: BLE001
            record_failure("gateway.pending_sparks_start", exc)
        # Septorch UX tap host wiring: a card-button tap re-enters
        # as "/septorch_tap uxb_..." (Telegram signed callback,
        # WhatsApp button/list id). Claim exactly that shape here —
        # after intake filters (owner/identity/rate), before the
        # brain — and execute through ux_tap_host with the actor
        # derived from platform+sender only. Anything else flows
        # to the brain untouched. A tap failure never falls
        # through to a brain turn on the synthetic command.
        try:
            from .ux_host import handle_tap_message

            _tap = handle_tap_message(self, message)
        except Exception as exc:  # noqa: BLE001 - named, handled
            record_failure("gateway.ux_tap_host", exc)
            _tap = {"handled": True, "ok": False,
                    "error_kind": "tap_host_failed"} \
                if str(message.text or "").strip().startswith(
                    "/septorch_tap ") else None
        if _tap is not None:
            self._bump("ux_taps_handled")
            mirror = self.console_mirror
            if mirror is not None \
                    and message.chat.platform != "local":
                try:
                    mirror(message)
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        'gateway.ChatGateway._on_inbound', exc)
            return
        handler = self._inbound
        if handler is not None:
            _log.info("gateway: dispatching inbound %s to the brain", message.chat.key)
            # Adapter-supplied meta can never inject a card:
            # clear any producer result before the brain runs;
            # only the brain's tool-trace stash may set it.
            (message.meta or {}).pop("ux_producer_result", None)
            _ux_seq0 = getattr(self, "_ux_outbound_seq", 0)
            try:
                handler(message)
                # UX producer auto-send: the brain stashes a
                # septorch tool result in meta; send its card
                # (ack first, two-phase activation inside
                # send_ux_card) for the platform-authenticated
                # sender only. Consumed once — popped before
                # send so a retry/echo cannot double-send.
                _ux_result = (message.meta or {}).pop(
                    "ux_producer_result", None)
                # Dedupe only against sends PROVEN delivered
                # during this handler turn (gateway verdict
                # ok, not queued/unknown) to this chat. A
                # queued/failed/suppressed reply proves
                # nothing and the full card + ack go out.
                from .ux_host import proven_reply_lines
                _ux_reply_lines = proven_reply_lines(
                    list(getattr(self, "_ux_outbound_log",
                                 []) or []),
                    _ux_seq0, str(message.chat.key or ""))
                if isinstance(_ux_result, dict):
                    from .ux_host import actor_for as _ux_actor
                    _actor = _ux_actor(
                        message.chat.platform,
                        getattr(message, "sender_id", ""))
                    if _actor and message.incoming and not (
                            message.meta or {}).get("service") \
                            and not (message.meta or {}).get(
                                "sender_is_bot"):
                        _receipt = self.send_ux_card(
                            message.chat.platform,
                            message.chat, _ux_result,
                            actor=_actor,
                            already_sent_lines=_ux_reply_lines)
                        self._bump("ux_cards_auto_sent")
                        _log.info(
                            "gateway: ux card auto-send %s ok=%s",
                            message.chat.key,
                            _receipt.get("ok"))
            except Exception as exc:  # noqa: BLE001 - brain errors must not kill the feed
                _log.exception("inbound brain failed for %s: %s", message.chat.key, exc)
                # No silent no-reply (wave 18): an owner command on
                # his own seat (WhatsApp self-chat / owner_command)
                # that dies in the brain earns one honest error
                # ack in the same chat, not total silence. Scoped
                # to owner-provenance turns only — a stranger's
                # failed turn gets no new outbound surface — and
                # best-effort: the ack itself must never raise
                # into the feed. The adapter marks the ack as an
                # own send, so its echo cannot loop back as a turn.
                _meta = message.meta or {}
                if message.incoming and is_owner and (
                        _meta.get("self_chat") is True
                        or _meta.get("owner_command") is True
                        or str(getattr(message.chat, "kind", "")
                               or "") == "dm"):
                    try:
                        self.send(
                            message.chat.platform, message.chat,
                            "⚠️ I hit an error handling that — "
                            "it's logged. Try again in a moment.")
                    except Exception as ack_exc:  # noqa: BLE001
                        _log.debug(
                            "owner error ack failed for %s: %s",
                            message.chat.key, ack_exc)
        # Console mirror: rich inbound card on the local terminal.
        # Best-effort, never raises, never blocks.
        mirror = self.console_mirror
        if mirror is not None and message.chat.platform != "local":
            try:
                mirror(message)
            except Exception as exc:  # noqa: BLE001 - mirror must never break the feed
                record_failure('gateway.ChatGateway._on_inbound', exc)

    # ── member-registry surface feeding ─────────────────────────
    #: Platforms whose sender_id is NOT a platform-
    #: authenticated person surface: local/console are the
    #: operator seat, sms sender ids are raw phone numbers
    #: (never stored clear), web sessions are not a stable
    #: person surface.  Webhook is conditional (HMAC only).
    _REGISTRY_SKIP_PLATFORMS = frozenset(
        {"local", "console", "sms", "web", ""})
    #: Adapter-authenticated person platforms (canon
    #: spellings).  Anything else — unknown adapters whose
    #: sender is asserted, not authenticated — never mints
    #: stamp-grade surface rows.  Webhook is conditional.
    _REGISTRY_PLATFORMS = frozenset(
        {"telegram", "discord", "whatsapp"})
    #: Shared/service sender ids that name many humans or
    #: the platform itself — feeding one would merge every
    #: anonymous admin into a single canonical person.
    _REGISTRY_SHARED_SENDER_IDS = frozenset({
        "1087968824",   # Telegram GroupAnonymousBot
        "136817688",    # Telegram Channel_Bot
        "777000",       # Telegram service notifications
    })

    def _registry_feed_guard(self, message: ChatMessage,
                             platform: str,
                             sender_id: str) -> str:
        """Skip reason for a sighting, or "" to feed.  The
        registry surface row is stamp-grade evidence, so
        only platform-authenticated person senders mint
        one: caller-asserted webhook ids (token/open),
        operator seats, raw-phone sms ids, service feed,
        bots, and shared anonymous/service ids never do."""
        if not message.incoming:
            return "not_incoming"
        if not sender_id:
            return "no_sender_id"
        if platform in self._REGISTRY_SKIP_PLATFORMS:
            return f"platform_{platform or 'unknown'}"
        if platform == "webhook":
            if (message.meta or {}).get(
                    "webhook_auth") != "hmac":
                return "webhook_unsigned"
        elif platform not in self._REGISTRY_PLATFORMS:
            return f"platform_untrusted_{platform}"
        if str(getattr(message.chat, "kind", "") or "") \
                == "channel":
            return "channel_post"
        own_ids = {
            str(getattr(a, "_me_id", "") or "").strip()
            for a in self._snapshot_adapters().values()
        } - {""}
        if sender_id in own_ids:
            return "own_account"
        meta = message.meta or {}
        if meta.get("service"):
            return "service_feed"
        if meta.get("sender_is_bot") is True:
            return "bot_sender"
        if sender_id in self._REGISTRY_SHARED_SENDER_IDS:
            return "shared_sender_id"
        if sender_id.endswith(("@g.us", "@broadcast",
                               "@newsletter")):
            return "chat_not_person"
        return ""

    def _feed_member_registry(self, message: ChatMessage) -> None:
        """Feed one dispatched sender sighting to the bound
        MemberRegistry (identity-only).  Fail-open: any
        failure is journaled + counted, the message flows.
        On success stamps meta["registry_canonical_id"]
        (the m_ canonical — distinct from IdentityStore
        person_id) and meta["registry_fed"]."""
        platform = str(getattr(message.chat, "platform", "")
                       or "").strip().lower()
        # Canon spelling union (telegram-bot -> telegram)
        # without importing the registry on the skip path.
        platform = {
            "telegram-bot": "telegram",
            "telegram-personal": "telegram",
            "telegram_bot": "telegram",
            "tg": "telegram", "wa": "whatsapp",
            "baileys": "whatsapp",
        }.get(platform, platform)
        sender_id = str(message.sender_id or "").strip()
        if platform == "whatsapp" and "@" in sender_id:
            # Strip :device — one person, one surface row.
            local, _, domain = sender_id.partition("@")
            sender_id = f"{local.split(':', 1)[0]}@{domain}"
        if platform in ("telegram", "discord") \
                and sender_id.isdigit():
            sender_id = str(int(sender_id))
        skip = self._registry_feed_guard(
            message, platform, sender_id)
        if skip:
            self._registry_feed_stats["skipped"] += 1
            message.meta["registry_fed"] = False
            message.meta["registry_feed_skip"] = skip
            return
        registry = self.member_registry
        if registry is None:
            message.meta["registry_fed"] = False
            message.meta["registry_feed_skip"] = "unbound"
            return
        now = self.clock()
        cached = self._registry_known.get(
            (platform, sender_id))
        if cached and now - cached[1] < 3600.0:
            message.meta["registry_fed"] = True
            message.meta["registry_canonical"] = cached[0]
            message.meta["registry_canonical_id"] = cached[0]
            return
        if not cached:
            # New-surface mint budget: raid-shaped distinct
            # sender floods cannot mint unbounded rows.
            self._registry_mints = [
                t for t in self._registry_mints
                if now - t < 3600.0]
            if len(self._registry_mints) >= 5000:
                self._registry_feed_stats["skipped"] += 1
                message.meta["registry_fed"] = False
                message.meta["registry_feed_skip"] = \
                    "mint_budget"
                return
            self._registry_mints.append(now)
        kind = str(getattr(message.chat, "kind", "") or "")
        group_key = message.chat.key if kind in (
            "group", "channel") else ""
        try:
            out = registry.observe_surface(
                platform, sender_id,
                name=message.sender or "",
                username=message.sender_username or "",
                group_key=group_key)
        except Exception as exc:  # noqa: BLE001 - never drops
            self._registry_feed_stats["failed"] += 1
            message.meta["registry_fed"] = False
            message.meta["registry_feed_skip"] = "feed_failed"
            record_failure(
                "gateway.member_registry.feed", exc)
            return
        canonical = str(out.get("canonical_id") or "") \
            if isinstance(out, dict) else ""
        if isinstance(out, dict) and out.get("fed") \
                and canonical.startswith("m_"):
            self._registry_feed_stats["fed"] += 1
            message.meta["registry_fed"] = True
            # registry_canonical is the key existing
            # cross-stack consumers read; _id is the alias.
            message.meta["registry_canonical"] = canonical
            message.meta["registry_canonical_id"] = canonical
            if len(self._registry_known) >= 10000:
                self._registry_known.pop(
                    next(iter(self._registry_known)), None)
            self._registry_known[(platform, sender_id)] = \
                (canonical, now)
        else:
            self._registry_feed_stats["skipped"] += 1
            message.meta["registry_fed"] = False
            message.meta["registry_feed_skip"] = (
                "opted_out" if isinstance(out, dict)
                and out.get("opted_out")
                else "refused")

    def _wire_lid_mapping(self, name: str,
                          adapter: Any) -> None:
        """Hand the WhatsApp adapter the lid-mapping event
        door.  Only the whatsapp/baileys seat gets it: the
        handler is adapter-internal trust (attestor fixed
        in the coordinator), never a member-content path,
        so no other platform may reach it."""
        if str(name or "").strip().lower() not in (
                "whatsapp", "baileys", "wa"):
            return
        # Wire-by-type, not seat name alone: only adapter
        # types declaring supports_lid_mapping (the
        # WhatsApp adapter) receive the door.
        if getattr(type(adapter), "supports_lid_mapping",
                   False) is not True:
            return
        setter = getattr(adapter, "set_lid_mapping_handler",
                         None)
        if callable(setter):
            setter(self.apply_lid_mapping_event, owner=self)

    def _unwire_lid_mapping(self, adapter: Any) -> None:
        # Only the wiring owner unwires.
        if getattr(adapter, "_lid_mapping_owner",
                   None) is not self:
            return
        setter = getattr(adapter, "set_lid_mapping_handler",
                         None)
        if callable(setter):
            try:
                setter(None)
            except Exception:  # noqa: BLE001
                pass

    def _identity_event_guard(
            self, message: ChatMessage) -> str:
        """Skip reason for adapter identity events, or "".
        Same trust bar as registry feeding: dispatched,
        incoming, person sender, never service/bot/own/
        shared/group surfaces."""
        meta = message.meta or {}
        if not message.incoming:
            return "not_incoming"
        if meta.get("service"):
            return "service_feed"
        if meta.get("sender_is_bot") is True:
            return "bot_sender"
        if meta.get("from_owner") is True or meta.get(
                "self_chat") is True or meta.get(
                "own_message") is True:
            return "own_account"
        sender = str(message.sender_id or "").strip()
        if not sender:
            return "no_sender_id"
        if sender in self._REGISTRY_SHARED_SENDER_IDS:
            return "shared_sender_id"
        if sender.endswith(("@g.us", "@broadcast",
                            "@newsletter")):
            return "chat_not_person"
        if str(getattr(message.chat, "kind", "") or "") \
                == "channel":
            return "channel_post"
        return ""

    def _apply_sender_alt_mapping(
            self, message: ChatMessage) -> None:
        """Bridge-reported sender alt (LID <-> PN) -> both
        stores via the coordinator.  WhatsApp seat only:
        a sender_alt_id asserted by any other platform (or
        a webhook caller) is stripped, never trusted.
        Fail-open: identity bookkeeping never drops a
        message; the verdict stamps kinds only."""
        meta = message.meta
        alt = str(meta.pop("sender_alt_id", "") or "").strip()
        if not alt:
            return
        platform = str(getattr(message.chat, "platform", "")
                       or "").strip().lower()
        platform = {"wa": "whatsapp",
                    "baileys": "whatsapp"}.get(
                        platform, platform)
        if platform != "whatsapp":
            self._lid_mapping_stats["skipped"] += 1
            return
        # Alt rides a private attribute to the contact
        # door, never meta: a phone-JID alt is plaintext
        # digits and must not reach observers/brain/logs.
        message._sender_alt_pending = canon_surface_id(
            "whatsapp", alt)
        skip = self._identity_event_guard(message)
        sender = canon_surface_id(
            "whatsapp", str(message.sender_id or ""))
        alt_c = canon_surface_id("whatsapp", alt)
        kinds = {whatsapp_id_kind(sender),
                 whatsapp_id_kind(alt_c)}
        if skip or sender == alt_c or kinds not in (
                {"lid", "phone_jid"}, {"lid", "bare"}):
            self._lid_mapping_stats["skipped"] += 1
            meta["lid_mapping"] = {
                "ok": False,
                "error": skip or "alt_pair_shape_refused"}
            return
        pair = tuple(sorted((sender, alt_c)))
        now = self.clock()
        seen = self._lid_pair_seen.get(pair)
        if seen is not None and now - seen < 3600.0:
            meta["lid_mapping"] = {"ok": True,
                                   "coalesced": True}
            return
        try:
            out = self.apply_lid_mapping(
                sender, alt_c, attestor="adapter-pn",
                signal="adapter sender alt",
                register_missing=True)
        except Exception as exc:  # noqa: BLE001
            record_failure(
                "gateway.lid_mapping.sender_alt", exc)
            out = {"ok": False, "error": "apply_raised"}
        if out.get("ok"):
            self._lid_mapping_stats["applied"] += 1
            if len(self._lid_pair_seen) >= 10000:
                self._lid_pair_seen.pop(
                    next(iter(self._lid_pair_seen)), None)
            self._lid_pair_seen[pair] = now
            # Canonical may have moved: re-feed so the
            # stamp on THIS message is the joined m_.
            self._feed_member_registry(message)
            if out.get("person_id"):
                meta["person_id"] = out["person_id"]
        else:
            self._lid_mapping_stats["refused"] += 1
        meta["lid_mapping"] = {
            "ok": bool(out.get("ok")),
            "error": str(out.get("error") or ""),
            "kinds": sorted(kinds)}

    def _apply_shared_contact(
            self, message: ChatMessage) -> None:
        """Shared contact card -> tier-1 attestation ONLY
        when the card is the sender's own.

        Ownership proof, either: the card's platform
        user_id IS the sender_id (Telegram contact share),
        or the card's phone digits equal the sender's
        phone-JID / alt-PN digits (WhatsApp).  A card for
        anybody else is third-party data: nothing is
        stored against the sender, nothing is stored
        against the card's owner, and the digits are
        stripped from meta either way — they never reach
        the brain, logs, or total recall downstream of
        this door.  Fail-open, verdict kinds only."""
        meta = message.meta
        shared = getattr(message,
                         "_shared_contact_pending", None)
        message._shared_contact_pending = None
        meta.pop("shared_contact", None)
        meta.pop("shared_contacts", None)
        if shared is None:
            return
        if isinstance(shared, list):
            # Card array: ownership-check each; first
            # sender-owned attests, the rest are named
            # third-party and store nothing.
            verdicts = []
            for card in shared[:8]:
                message._shared_contact_pending = card
                self._apply_shared_contact(message)
                verdicts.append(str(meta.get(
                    "shared_contact_ownership") or ""))
                if verdicts[-1] == \
                        "sender_owned_attested":
                    break
            meta["shared_contact_cards"] = len(verdicts)
            return
        platform = str(getattr(message.chat, "platform", "")
                       or "").strip().lower()
        platform = {"wa": "whatsapp",
                    "baileys": "whatsapp",
                    "telegram-bot": "telegram",
                    "telegram-personal": "telegram",
                    "tg": "telegram"}.get(platform, platform)
        if platform not in ("whatsapp", "telegram") \
                or not isinstance(shared, dict):
            self._contact_share_stats["refused"] += 1
            meta["shared_contact_ownership"] = \
                "platform_refused"
            return
        skip = self._identity_event_guard(message)
        if skip:
            self._contact_share_stats["refused"] += 1
            meta["shared_contact_ownership"] = skip
            return
        import unicodedata as _ud
        digits = "".join(
            c if c.isascii() else str(_ud.digit(c))
            for c in str(shared.get("phone") or "")
            if c.isdigit())
        if digits.startswith("00"):
            digits = digits[2:]
        strong = digits if 10 <= len(digits) <= 15 \
            and not digits.startswith("0") else ""
        card_user = str(shared.get("user_id") or "").strip()
        sender = str(message.sender_id or "").strip()
        # Alt PN counts as sender phone ONLY when the
        # lid-mapping door joined/coalesced the pair — a
        # refused mapping (conflict: alt belongs to
        # somebody else) must not launder card ownership.
        _alt_trusted = bool(
            (meta.get("lid_mapping") or {}).get("ok"))
        sender_phones = set()
        for raw in (sender,
                    str(getattr(message,
                                "_sender_alt_pending", "")
                        or "") if _alt_trusted else ""):
            canon = canon_surface_id("whatsapp", raw) \
                if platform == "whatsapp" else raw
            if whatsapp_id_kind(canon) == "phone_jid":
                sender_phones.add(
                    canon.split("@", 1)[0].split(":", 1)[0])
        # card user_id is platform-set on Telegram only;
        # on WhatsApp it is vCard-authored (waid=) and
        # sender-craftable — phone equality only there.
        owned = bool(
            (platform == "telegram" and card_user
             and card_user == sender)
            or (strong and strong in sender_phones))
        if not owned or not strong:
            self._contact_share_stats["third_party"] += 1
            meta["shared_contact_ownership"] = (
                "third_party_refused" if strong
                else "card_phone_not_strong")
            return
        import hashlib as _hl
        _seen_key = (platform, sender, _hl.sha256(
            strong.encode()).hexdigest()[:16])
        _seen_at = self._contact_attested_seen.get(_seen_key)
        if _seen_at is not None and \
                self.clock() - _seen_at < 3600.0:
            meta["shared_contact_ownership"] = \
                "sender_owned_attested"
            meta["shared_contact_coalesced"] = True
            return
        attested = []
        _registry_refused = False
        if self.member_registry is not None:
            try:
                out = self.member_registry \
                    .attest_contact_share(
                        platform, sender, strong)
                if out.get("ok"):
                    attested.append("member_registry")
                    if out.get("canonical_id"):
                        meta["registry_canonical"] = \
                            out["canonical_id"]
                        meta["registry_canonical_id"] = \
                            out["canonical_id"]
                else:
                    meta["shared_contact_registry_error"] = \
                        str(out.get("error") or "")
                    _registry_refused = True
            except Exception as exc:  # noqa: BLE001
                record_failure(
                    "gateway.contact_share.registry", exc)
        if not _registry_refused:
            if self.identity_store is not None:
                try:
                    person = self.identity_store.register(
                        platform, sender,
                        display_name=message.sender or "",
                        username=message.sender_username or "",
                        phone="+" + strong,
                        phone_provenance=
                        "explicit_contact_share")
                    meta["person_id"] = person.person_id
                    attested.append("identity_store")
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "gateway.contact_share.identity", exc)
        if attested:
            if len(self._contact_attested_seen) >= 10000:
                self._contact_attested_seen.pop(
                    next(iter(
                        self._contact_attested_seen)), None)
            _bound = (1 if self.identity_store else 0) + \
                (1 if self.member_registry else 0)
            if len(attested) >= _bound:
                self._contact_attested_seen[_seen_key] = \
                    self.clock()
            self._contact_share_stats["attested"] += 1
            meta["shared_contact_ownership"] = \
                "sender_owned_attested"
            meta["shared_contact_attested"] = attested
        else:
            self._contact_share_stats["refused"] += 1
            meta["shared_contact_ownership"] = \
                "attestation_refused"

    def apply_lid_mapping(
            self, first_id: str, second_id: str, *,
            attestor: str, signal: str = "",
            register_missing: bool = False,
            ) -> dict[str, Any]:
        """Adapter lid-mapping coordinator door: one
        attested bare/JID/LID mapping applied to BOTH
        the IdentityStore and the MemberRegistry, or
        neither (preflight both, divergence named,
        replay converges).  A merge changes the m_
        canonical, so the known-surface cache entries
        for both surfaces are invalidated — a stale
        cached canonical must never stamp post-merge
        messages.  Adapter-internal: attestor is the
        adapter/operator naming itself, never member
        content."""
        coordinator = LidMappingCoordinator(
            identity_store=self.identity_store,
            registry=self.member_registry)
        out = coordinator.apply(
            first_id, second_id, attestor=attestor,
            signal=signal,
            register_missing=register_missing)
        if out.get("ok") or out.get("applied"):
            for raw in (first_id, second_id):
                sid = canon_surface_id(
                    "whatsapp", str(raw or ""))
                self._registry_known.pop(
                    ("whatsapp", sid), None)
        return out

    def apply_lid_mapping_event(
            self, event: Any, *,
            register_missing: bool = True,
            ) -> dict[str, Any]:
        """Baileys lid-mapping event -> both stores.
        Attestor fixed to the adapter; payload fields
        closed-extracted in the coordinator."""
        # Event-door coalescing + mint budget: a mapping
        # flood must not mint unbounded surfaces around
        # the registry feed budget.
        _lid = canon_surface_id(
            "whatsapp", str((event or {}).get("lid")
                            or "")) if isinstance(
                                event, dict) else ""
        _pn = canon_surface_id(
            "whatsapp", str((event or {}).get("pn")
                            or "")) if isinstance(
                                event, dict) else ""
        _pair = tuple(sorted((_lid, _pn)))
        _now = self.clock()
        if _lid and _pn:
            _seen = self._lid_pair_seen.get(_pair)
            if _seen is not None and _now - _seen < 3600.0:
                return {"ok": True, "coalesced": True,
                        "applied": []}
            self._registry_mints = [
                t for t in self._registry_mints
                if _now - t < 3600.0]
            if len(self._registry_mints) >= 5000:
                return {"ok": False,
                        "error": "mint_budget"}
            self._registry_mints.append(_now)
        coordinator = LidMappingCoordinator(
            identity_store=self.identity_store,
            registry=self.member_registry)
        out = coordinator.apply_event(
            event, register_missing=register_missing)
        if out.get("ok") and _lid and _pn:
            if len(self._lid_pair_seen) >= 10000:
                self._lid_pair_seen.pop(
                    next(iter(self._lid_pair_seen)), None)
            self._lid_pair_seen[_pair] = _now
        if out.get("ok") or out.get("applied"):
            # Canonical may have moved for either side;
            # drop every whatsapp cache entry rather
            # than guess spellings from the payload.
            self._registry_known = {
                k: v for k, v in
                self._registry_known.items()
                if k[0] != "whatsapp"}
        return out

    def sync_identity_store_to_registry(self) -> dict[str, Any]:
        """Backfill: feed every IdentityStore surface into
        the bound MemberRegistry (explicit operator door,
        never automatic at construction — stored identities
        predate the guards).  Same platform guards as live
        feeding (webhook/local/sms/web/bot/shared ids skip;
        stored phone digits are NEVER passed as an explicit
        claim — a WhatsApp JID derives its own HMAC).
        Surfaces of one person join into one canonical ONLY
        where IdentityStore recorded a HIGH-confidence link
        for that surface; medium username links feed as
        separate canonicals, never merged here."""
        registry = self.member_registry
        if registry is None or self.identity_store is None:
            return {"ok": False, "fed": 0, "joined": 0,
                    "skipped": 0,
                    "error": "registry or identity_store "
                             "unbound"}
        people_fn = getattr(self.identity_store, "people",
                            None)
        people = list(people_fn()) if callable(people_fn) \
            else list(getattr(self.identity_store, "_people",
                              {}).values())
        fed = joined = skipped = 0
        for person in people:
            if getattr(person, "quarantine", None):
                # Conflated record: never backfill/join.
                skipped += len(getattr(
                    person, "identities", []) or [])
                continue
            links = getattr(person, "links", {}) or {}
            anchor: tuple[str, str] | None = None
            for ident in getattr(person, "identities", []):
                platform = str(getattr(ident, "platform", "")
                               or "").strip().lower()
                platform = {
                    "telegram-bot": "telegram",
                    "telegram-personal": "telegram",
                    "telegram_bot": "telegram",
                    "tg": "telegram", "wa": "whatsapp",
                    "baileys": "whatsapp",
                }.get(platform, platform)
                # Same canon as live feeding: device suffix
                # stripped, @c.us folded — a stored device
                # JID backfills onto the live surface row,
                # never a split twin.  Bare/LID stay themselves.
                sender_id = canon_surface_id(
                    platform, str(
                        getattr(ident, "platform_id", "")
                        or "").strip())
                if platform not in self._REGISTRY_PLATFORMS \
                        or platform == "webhook" \
                        or not sender_id \
                        or sender_id in \
                        self._REGISTRY_SHARED_SENDER_IDS \
                        or sender_id.endswith(
                            ("@g.us", "@broadcast",
                             "@newsletter")):
                    skipped += 1
                    continue
                try:
                    out = registry.observe_surface(
                        platform, sender_id,
                        name=getattr(ident, "display_name", "")
                        or "",
                        username=getattr(ident, "username", "")
                        or "")
                except Exception as exc:  # noqa: BLE001
                    skipped += 1
                    record_failure(
                        "gateway.member_registry.backfill",
                        exc)
                    continue
                if not (isinstance(out, dict)
                        and out.get("fed")):
                    skipped += 1
                    continue
                fed += 1
                link = links.get(f"{platform}:{sender_id}") \
                    or links.get(
                        f"{platform}:{getattr(ident, 'platform_id', '')}")
                _sig = str(link.get("signal") or "") \
                    if isinstance(link, dict) else ""
                high = isinstance(link, dict) and str(
                    link.get("confidence") or "") == "high" \
                    and (_sig.startswith("owner-confirmed")
                         or "whatsapp-bridge" in _sig)
                if anchor is None:
                    anchor = (platform, sender_id)
                elif high:
                    try:
                        res = registry.join_surfaces(
                            anchor[0], anchor[1],
                            platform, sender_id,
                            reason="identity_store "
                                   "high-confidence link "
                                   "backfill")
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "gateway.member_registry."
                            "backfill_join", exc)
                        continue
                    if isinstance(res, dict) and res.get("ok") \
                            and not res.get("already_joined"):
                        joined += 1
        return {"ok": True, "fed": fed, "joined": joined,
                "skipped": skipped,
                "people": len(people)}

    # ── inbound artifact registration (WS1-P6) ──────────────────────
    def _register_inbound_artifacts(self, message: ChatMessage) -> None:
        """Register this message's saved files as artifacts.

        Scope, deliberately: a media ref registers when it carries
        REAL BYTES — a local path naming an existing, non-empty
        regular file (the adapters save inbound media into the media
        cache before the message reaches the gateway, so the path
        IS the saved file; the artifact rides that identity, no
        second copy of record-keeping — the blob layer holds the
        bytes).  Two families are NOT registered here, because
        another organ governs their preservation:

        * view-once / ephemeral media — the personal vault's
          view-once save path (owner toggles) owns those bytes;
          indexing them into a searchable/exportable store would
          outlive the one-look contract they arrived under.
        * service-feed media (status posts and machine notices,
          ``meta["service"]``) — the personal surfaces' status
          machinery (status_saving toggle, vault saves) owns them.

        Byte-less kinds (location, contact, polls) never appear as
        file refs and are skipped by the path check regardless.
        The registered artifact ids are stamped on
        ``message.meta["artifact_ids"]`` for downstream consumers.

        FAIL-OPEN by design (recorded, like the identity seam):
        any failure — store down, unreadable file, db error — is
        journaled via ``record_failure`` and the message flows on
        untouched.  Registration is an index, never a gate.
        """
        store = self.artifact_store
        if store is None or not message.incoming:
            return
        if (message.meta or {}).get("service"):
            return
        if not message.media:
            return
        ids: list[str] = []
        for ref in message.media:
            try:
                art_id = self._register_one_inbound_file(
                    store, message, ref)
            except Exception as exc:  # noqa: BLE001 — fail-open, recorded
                record_failure(
                    "gateway.ChatGateway._register_inbound_artifacts",
                    exc)
                continue
            if art_id:
                ids.append(art_id)
        if ids:
            prior = (message.meta or {}).get("artifact_ids")
            message.meta["artifact_ids"] = [
                *(prior if isinstance(prior, list) else []), *ids]

    def _register_one_inbound_file(self, store: Any,
                                   message: ChatMessage,
                                   ref: MediaRef) -> str:
        """One media ref → one artifact (or the existing one).

        Returns the artifact id, or "" when the ref carries no
        registrable bytes.  Dedup is BY CONTENT within the
        chat-inbound origin: the blob layer already dedups bytes,
        and a re-sent identical file must not mint a duplicate
        artifact row either — the first registration wins and its
        id is returned (the provenance kept is the first arrival's;
        the file is the same file)."""
        import hashlib
        from pathlib import Path

        if ref.view_once:
            return ""
        path = Path(ref.path or "")
        if not path.is_file():
            return ""
        data = path.read_bytes()
        if not data:
            return ""
        digest = hashlib.sha256(data).hexdigest()
        for existing in store.find_by_content_hash(digest):
            if (existing.metadata or {}).get("origin") == "chat_inbound":
                self._offer_inbound_hook(existing, data)
                return str(existing.id)
        import mimetypes

        filename = ref.name or path.name
        mime = ref.mime or mimetypes.guess_type(filename)[0] or ""
        chat = message.chat
        art = store.put(
            data,
            type=ref.kind or "file",
            creator="chat_inbound",
            mime=mime,
            metadata={
                "origin": "chat_inbound",
                "filename": filename,
                "name": filename,
                "title": filename,
                "platform": chat.platform,
                "chat": chat.key,
                "chat_id": chat.chat_id,
                "chat_kind": str(chat.kind),
                "sender": message.sender,
                "sender_id": message.sender_id,
                "sender_username": message.sender_username,
                "message_id": message.message_id,
                "kind": ref.kind,
                "source_path": str(path),
                "ts": message.ts,
            },
            provenance={
                "source_type": "chat",
                "source_id": chat.key,
                "source_timestamp": message.ts,
            },
        )
        self._offer_inbound_hook(art, data)
        return str(art.id)

    def _offer_inbound_hook(self, art: Any, data: bytes) -> None:
        """Offer one stored inbound file to the injected hook
        (WS3-P7 desk-bundle landing).  Fail-open, like everything
        on the registration path: a hook failure is journaled and
        never reaches the message flow."""
        hook = self.inbound_artifact_hook
        if hook is None:
            return
        try:
            hook(art, data)
        except Exception as exc:  # noqa: BLE001 — fail-open, recorded
            record_failure(
                "gateway.ChatGateway._offer_inbound_hook", exc)

    # ── outbound ────────────────────────────────────────────────────────────
    def _lock_for(self, chat: ChatRef) -> threading.Lock:
        with self._locks_guard:
            lock = self._chat_locks.get(chat.key)
            if lock is None:
                lock = threading.Lock()
                self._chat_locks[chat.key] = lock
            # Last-use stamp for the idle-lock prune (hang-fix
            # 2026-12-13): acquiring the lock is the use.
            self._chat_lock_seen_at[chat.key] = time.time()
            return lock

    # ── outbound: one chunk through one adapter, with classified retry ─
    def _send_one_chunk(
        self,
        adapter: ChatAdapter,
        chat: ChatRef,
        chunk: str,
        *,
        reply_to: str = "",
        buttons: list[list[tuple[str, str]]] | None = None,
        reply_keyboard: list[list[str]] | None = None,
        parse_mode: str = "",
        fresh: bool = False,
        output_kind: str | None = None,
        output_meta: dict[str, Any] | None = None,
        origin_command: str | None = None,
        mentions: list[str] | None = None,
        buttons_form: str = "",
        intent_id: str = "",
    ) -> tuple[SendResult, int]:
        """Send one already-sized chunk. Returns ``(result, attempts)``.

        Parse mode is gated on the platform's descriptor; keyboards
        are not — authored buttons reach every adapter that declares
        them and each renders its own form (native keyboard or
        tappable action lines). Retries are classified
        (transient → backoff+jitter, terminal → 1 attempt).

        ``fresh`` reaches the adapter on the FIRST attempt only, and
        only when the adapter's ``send`` declares it — the retry
        wrapper below re-enters ``_call`` for later attempts, and a
        retry must never present itself as a fresh solicited reply
        (that distinction is what send-once guards key on).

        ``output_kind`` / ``output_meta`` follow the same declared-only
        rule: they reach the adapter only when its ``send`` declares
        both, so an adapter that cannot use the producer's output
        classification never sees it.

        ``origin_command`` follows the same declared-only rule: the
        command this reply answers reaches the adapter only when its
        ``send`` declares it — the adapter prefers it over its own
        tracked origin when deriving the reply's keyboard.

        ``mentions`` follows the same declared-only rule: the ping
        list reaches the adapter only when its ``send`` declares
        it (WhatsApp does; the Telegram adapters do not — their
        @username text is the native tag).
        """
        limits = for_platform(chat.platform)
        kwargs: dict[str, Any] = {"reply_to": reply_to}
        # Authored buttons are NEVER stripped here (buttons
        # everywhere, 2026-12-12): supports_buttons names whether
        # the platform renders a NATIVE keyboard, not whether the
        # actions may travel. Stripping silently lost authored
        # per-item actions (a drafts board's Approve/Discard ids)
        # on the userbot/SMS/web/local — derivation cannot
        # reproduce them. The buttons reach any adapter whose
        # send declares them, and each adapter renders its own
        # honest form: native keyboard, Discord view, WhatsApp
        # interactive/list, or tappable action lines in the text.
        if buttons is not None and _send_accepts(adapter, "buttons"):
            kwargs["buttons"] = buttons
        if reply_keyboard is not None and _send_accepts(
                adapter, "reply_keyboard"):
            kwargs["reply_keyboard"] = reply_keyboard
        if parse_mode and limits.supports_html:
            kwargs["parse_mode"] = parse_mode
        adapter_accepts_fresh = bool(
            fresh and _send_accepts(adapter, "fresh"))
        adapter_accepts_kind = bool(
            output_kind is not None
            and _send_accepts(adapter, "output_kind")
            and _send_accepts(adapter, "output_meta"))
        adapter_accepts_origin = bool(
            origin_command is not None
            and _send_accepts(adapter, "origin_command"))
        adapter_accepts_buttons_form = bool(
            buttons_form and _send_accepts(adapter, "buttons_form"))
        adapter_accepts_mentions = bool(
            mentions and _send_accepts(adapter, "mentions"))
        adapter_accepts_intent = bool(
            intent_id and _send_accepts(adapter, "intent_id"))
        attempts = 0

        def _call() -> SendResult:
            nonlocal attempts
            attempts += 1
            call_kwargs = kwargs
            if adapter_accepts_fresh:
                call_kwargs = {**call_kwargs,
                               "fresh": fresh and attempts == 1}
            if adapter_accepts_kind:
                call_kwargs = {**call_kwargs,
                               "output_kind": output_kind,
                               "output_meta": output_meta}
            if adapter_accepts_origin:
                call_kwargs = {**call_kwargs,
                               "origin_command": origin_command}
            if adapter_accepts_mentions:
                call_kwargs = {**call_kwargs,
                               "mentions": mentions}
            if adapter_accepts_buttons_form:
                call_kwargs = {**call_kwargs,
                               "buttons_form": buttons_form}
            if adapter_accepts_intent:
                # Wave 82: intent identity reaches the adapter
                # (its offline outbox dedupes on it, not payload).
                call_kwargs = {**call_kwargs,
                               "intent_id": intent_id}
            result = adapter.send(chat, chunk, **call_kwargs)
            if result.ok:
                self.touch(chat)
            return result

        return send_with_retry(
            _call, platform=chat.platform, policy=self.retry_policy,
        )

    def _send_one_media(
        self,
        adapter: ChatAdapter,
        chat: ChatRef,
        media: MediaRef,
        *,
        caption: str = "",
        caption_parse_mode: str = "",
        buttons: list[list[tuple[str, str]]] | None = None,
        origin_command: str | None = None,
        output_kind: str | None = None,
        output_meta: dict[str, Any] | None = None,
    ) -> tuple[SendResult, int]:
        """Send one media item with classified retry.

        ``origin_command`` reaches the adapter only when its
        ``send_media`` declares it — the adapter prefers it over its
        own tracked origin when deriving the media's keyboard.
        ``output_kind`` / ``output_meta`` reach it the same way, so
        a media-headed output earns its adaptive kind keyboard
        instead of going out bare.
        """
        def _call() -> SendResult:
            # B4: every optional kwarg is signature-probed before
            # dispatch (declared or **kwargs). An adapter without
            # the F7 caption kwarg / media-buttons verb simply
            # never receives it — formatting/buttons degrade,
            # delivery doesn't, and no TypeError is ever used as
            # the discovery mechanism after dispatch.
            extra: dict[str, Any] = {}
            if caption_parse_mode and _media_accepts(
                    adapter, "parse_mode"):
                extra["parse_mode"] = caption_parse_mode
            if buttons and _media_accepts(adapter, "buttons"):
                extra["buttons"] = buttons
            if origin_command is not None and _media_accepts(
                    adapter, "origin_command"):
                extra["origin_command"] = origin_command
            if output_kind is not None and _media_accepts(
                    adapter, "output_kind") and _media_accepts(
                    adapter, "output_meta"):
                extra["output_kind"] = output_kind
                extra["output_meta"] = output_meta
            try:
                result = adapter.send_media(
                    chat, media, caption=caption, **extra)
            except TypeError as exc:
                # Raised inside the adapter — the media may
                # already have landed. Never re-dispatch with
                # fewer kwargs (duplicate); delivery-unknown
                # stops every retry layer at one attempt.
                return SendResult(
                    ok=False, platform=chat.platform,
                    error=("TypeError inside send_media, media "
                           "not re-dispatched: "
                           f"{scrub_secrets(str(exc))}"),
                    delivery_unknown=True)
            if result.ok:
                self.touch(chat)
            return result

        return send_with_retry(
            _call, platform=chat.platform, policy=self.retry_policy,
        )

    def _deliver_outbox_payload(
        self, payload: dict[str, Any],
    ) -> tuple[SendResult, int]:
        """The outbox drain's send function: one row → one adapter call."""
        platform = str(payload.get("platform") or "")
        chat_key = str(payload.get("chat_key") or "")
        try:
            chat = ChatRef(
                platform=platform,
                chat_id=str(payload.get("chat_id") or ""),
                kind=str(payload.get("chat_kind") or ChatKind.DM),
                thread_id=str(payload.get("thread_id") or ""),
            )
        except Exception as exc:  # noqa: BLE001 - bad row fails loudly, not silently
            return SendResult(
                ok=False, platform=platform,
                error="bad_input: outbox_row",
                verdict=SendVerdict.REFUSED.value,
                suppressed_reason=SendVerdict.REFUSED.value), 1
        adapter = self._adapter_for(platform)
        if adapter is None:
            return _no_adapter_result(platform), 1
        if str(payload.get("kind") or "") == "chat_send_file":
            media = payload.get("media") or {}
            ref = MediaRef(
                path=str(media.get("path") or ""),
                mime=str(media.get("mime") or ""),
                kind=str(media.get("kind") or "file"),
                name=str(media.get("name") or ""),
                view_once=bool(media.get("view_once")),
            )
            cap_mode = str(media.get("caption_parse_mode") or "")
            media_buttons = media.get("buttons")
            if media_buttons is not None:
                try:
                    media_buttons = [[(str(a), str(b)) for a, b in row]
                                     for row in media_buttons]
                except (TypeError, ValueError):
                    media_buttons = None
            result, attempts = self._send_one_media(
                adapter, chat, ref,
                caption=str(media.get("caption") or ""),
                caption_parse_mode=cap_mode,
                buttons=media_buttons,
            )
            # A caption that was chunked at submit time: the remainder
            # goes out as text, in order, as part of the same row.
            rest = payload.get("caption_rest") or []
            if result.ok and rest:
                for index, piece in enumerate(rest):
                    piece_result, _ = self._send_one_chunk(
                        adapter, chat, str(piece), parse_mode=cap_mode)
                    if not piece_result.ok:
                        # B1: media landed — degraded-ok, so the
                        # outbox completes the row instead of
                        # retrying it into a duplicate media.
                        # Name the dropped remainder amount: the
                        # failed piece plus every piece after it.
                        remaining = rest[index:]
                        return _caption_degraded(
                            result, piece_result.error,
                            dropped_chars=sum(
                                len(str(item))
                                for item in remaining),
                            dropped_pieces=len(remaining)), attempts
            return result, attempts
        buttons_raw = payload.get("buttons")
        buttons: list[list[tuple[str, str]]] | None = None
        if buttons_raw is not None:
            try:
                buttons = [[(str(a), str(b)) for a, b in row]
                           for row in buttons_raw]
            except (TypeError, ValueError):
                buttons = None
        return self._send_one_chunk(
            adapter, chat, str(payload.get("text") or ""),
            reply_to=str(payload.get("reply_to") or ""),
            buttons=buttons,
            reply_keyboard=payload.get("reply_keyboard"),
            parse_mode=str(payload.get("parse_mode") or ""),
            output_kind=payload.get("output_kind"),
            output_meta=payload.get("output_meta"),
            origin_command=payload.get("origin_command"),
            mentions=payload.get("mentions"),
            # Wave 86 (breaker F10): intent identity rides the
            # durable row to the adapter (WA offline dedupe keys
            # on it); legacy rows fall back to the notification
            # event id they already carry.
            intent_id=str(payload.get("intent_id")
                          or payload.get("notification_event_id")
                          or ""),
            # The row's fresh mark counts only on its first delivery
            # attempt (deliver_chat stamps _attempts from the job;
            # the queue's lease increments it before the send, so a
            # first delivery reads 1). A redelivery is a retry and
            # re-enters unmarked.
            fresh=bool(payload.get("fresh"))
            and int(payload.get("_attempts") or 0) <= 1,
        )

    def drain_queued(self) -> dict[str, Any]:
        """Reconnect pump: drain every queued outbox topic, in order.

        The durable outbox already persists failed chat replies — the
        missing piece was a pump. Rows only drained when the next send
        to the SAME chat happened, so a chat whose owner went quiet
        after a failed send kept its queued replies indefinitely. This
        drains every topic with live rows through the normal per-chat
        drain, so a reconnect flushes queued replies even when the
        owner stays quiet. One bad topic never blocks the rest.
        """
        if self.outbox is None:
            return {"ok": False, "error": "no outbox"}
        try:
            rows = self.outbox.queue.topics()
        except Exception as exc:  # noqa: BLE001 - listing is best-effort
            return {"ok": False,
                    "error": f"cannot list outbox topics: {exc}"}
        pumped: dict[str, Any] = {}
        for row in rows:
            topic = str(row.get("topic") or "")
            if str(row.get("status")) not in ("ready", "leased"):
                continue
            parts = topic.split(":", 2)
            if len(parts) != 3 or parts[0] != OUTBOX_TOPIC_PREFIX:
                continue
            _, platform, chat_key = parts
            try:
                pumped[topic] = self.outbox.deliver_chat(
                    chat_key, platform, self._deliver_outbox_payload)
            except Exception as exc:  # noqa: BLE001 - one bad topic never blocks the rest
                _log.warning("outbox pump failed for %s: %s", topic, exc)
                pumped[topic] = {"ok": False, "error": str(exc)}
        return {"ok": True, "topics": pumped}

    def _chunked(self, chat: ChatRef, text: str, *,
                 formatted: bool = False) -> list[str]:
        """Labelled chunks for ``text`` on this chat's platform. SMS is
        returned as a single chunk — its adapter owns segmentation.

        Formatted (parse-mode) sends on the Telegram family chunk with
        the markup-balanced splitter (:func:`..format_conformance.chunk`)
        instead of the lossless content chunker: a formatted chunk must
        be *independently valid* HTML — the lossless chunker can split
        inside a ``<b>…</b>`` span, and the Bot API rejects the
        unbalanced half. Unformatted sends keep the exact lossless
        chunking they have always had.
        """
        if formatted:
            try:
                limits = for_platform(chat.platform)
                if limits.supports_html:
                    from ..format_conformance import chunk as _balanced

                    # Reserve room for the " (i/n)" labels appended
                    # below (the lossless chunker reserves it itself).
                    budget = max(64, int(limits.max_text) - 10)
                    chunks = _balanced(text, chat.platform, max_len=budget)
                    if chunks:
                        return label_chunks(chunks)
            except Exception:  # noqa: BLE001 - fall back to lossless
                _log.debug("gateway: balanced chunking failed; "
                           "using lossless chunker", exc_info=True)
        chunks = chunk_for_platform(text, chat.platform)
        return label_chunks(chunks)

    def _send_direct(
        self,
        platform: str,
        chat: ChatRef,
        text: str,
        *,
        ordered: bool = True,
        reply_to: str = "",
        buttons: list[list[tuple[str, str]]] | None = None,
        reply_keyboard: list[list[str]] | None = None,
        parse_mode: str = "",
        fresh: bool = False,
        output_kind: str | None = None,
        output_meta: dict[str, Any] | None = None,
        origin_command: str | None = None,
        mentions: list[str] | None = None,
        buttons_form: str = "",
        intent_id: str = "",
    ) -> SendResult:
        """Synchronous path: chunk, then send chunk-by-chunk in order.
        Stops at the first failed chunk — later chunks must never overtake
        a failed earlier one (ordering survives retry)."""
        adapter = self._adapter_for(chat.platform)
        if adapter is None:
            return _no_adapter_result(platform)
        chunks = self._chunked(chat, text, formatted=bool(parse_mode))
        total = len(chunks)

        def _do() -> SendResult:
            last = SendResult(
                ok=False, platform=platform,
                message_id=new_short_id("skip"),
                error="skipped: no chunks",
                verdict=SendVerdict.SKIPPED.value,
                suppressed_reason=SendVerdict.SKIPPED.value)
            for i, chunk in enumerate(chunks):
                is_last = i == total - 1
                result, _attempts = self._send_one_chunk(
                    adapter, chat, chunk,
                    reply_to=reply_to if i == 0 else "",
                    buttons=buttons if is_last else None,
                    reply_keyboard=reply_keyboard if is_last else None,
                    # EVERY chunk carries the parse mode — applying it
                    # to the last chunk only left chunks 1..n-1 of a
                    # formatted send rendering literally.
                    parse_mode=parse_mode,
                    fresh=fresh,
                    # The output kind rides the last chunk only, like
                    # the buttons it derives: an earlier chunk earning
                    # the keyboard would strand it mid-message.
                    output_kind=output_kind if is_last else None,
                    output_meta=output_meta if is_last else None,
                    # The origin command rides the last chunk only,
                    # like the kind: it is the reply's keyboard, not
                    # a chunk's.
                    origin_command=origin_command if is_last else None,
                    # The ping list rides the FIRST chunk only: the
                    # @-text it pings lives there, like reply_to.
                    mentions=mentions if i == 0 else None,
                    buttons_form=buttons_form if is_last else "",
                    # Per-chunk intent: chunk 2 of one send is a
                    # distinct delivery from chunk 1, and a retry
                    # of either dedupes against itself only.
                    intent_id=(f"{intent_id}:{i}/{total}"
                               if intent_id else ""),
                )
                if not result.ok:
                    # Wave 81: the chunk verdict's exactly-once
                    # flags ride the wrapper — dropping them here
                    # made an unconfirmed/queued chunk look like a
                    # clean failure to claim ledgers and lanes.
                    return SendResult(
                        ok=False, platform=platform,
                        message_id=str(result.message_id or ""),
                        error=f"chunk {i + 1}/{total}: {result.error}",
                        verdict=str(getattr(result, "verdict", "")
                                    or ""),
                        suppressed_reason=str(getattr(
                            result, "suppressed_reason", "") or ""),
                        delivery_unknown=bool(getattr(
                            result, "delivery_unknown", False)),
                        queued=bool(getattr(result, "queued", False)),
                        escalated=bool(getattr(
                            result, "escalated", False)),
                        age_s=float(getattr(result, "age_s", 0.0)
                                    or 0.0),
                        escalate_at=float(getattr(
                            result, "escalate_at", 0.0) or 0.0))
                last = result
            return last

        if ordered:
            with self._lock_for(chat):
                return _do()
        return _do()

    def _send_durable(
        self,
        platform: str,
        chat: ChatRef,
        text: str,
        *,
        ordered: bool = True,
        reply_to: str = "",
        buttons: list[list[tuple[str, str]]] | None = None,
        reply_keyboard: list[list[str]] | None = None,
        parse_mode: str = "",
        durable_kind: str = "chat",
        fresh: bool = False,
        output_kind: str | None = None,
        output_meta: dict[str, Any] | None = None,
        origin_command: str | None = None,
        mentions: list[str] | None = None,
        system_notification: bool = False,
        notification_event_id: str = "",
        notification_class: str = "",
        intent_id: str = "",
    ) -> SendResult:
        """Durable path: every chunk becomes a row, then the chat's queue
        drains in order. Returns the delivery verdict when
        ``durable_drain_sync`` is on, else a receipt handle (the first
        job id) for ``nm sent``.

        ``fresh`` rides the row: the drain delivers it to the adapter
        on the row's FIRST delivery attempt only — a redelivery of a
        failed row is a retry, and retries are never fresh.

        ``output_kind`` / ``output_meta`` ride the LAST chunk's row
        the same way, so a durable send derives the same keyboard
        the direct path would.

        ``origin_command`` rides the LAST chunk's row the same way,
        so a durable send derives from the turn's command exactly
        like the direct path.

        ``mentions`` rides the FIRST chunk's row the same way, so
        a durable send pings the same members the direct path
        would."""
        assert self.outbox is not None  # noqa: S101 - caller checked
        chunks = self._chunked(chat, text, formatted=bool(parse_mode))
        total = len(chunks)
        # Wave 82 intent identity: a named send keeps ONE group
        # and per-chunk idempotency keys across retries — a
        # re-submit of the same intent returns the original rows
        # (stored verdict included) instead of queueing twins
        # with a fresh group id, which payload identity could
        # never recognise once rendering differed.
        group_id = (f"intent:{intent_id}" if intent_id
                    else new_id("send"))

        def _submit() -> list[dict[str, Any]]:
            receipts: list[dict[str, Any]] = []
            for i, chunk in enumerate(chunks):
                is_last = i == total - 1
                receipts.append(self.outbox.submit_receipt(
                    platform=platform, chat=chat, text=chunk,
                    reply_to=reply_to if i == 0 else "",
                    buttons=buttons if is_last else None,
                    reply_keyboard=reply_keyboard if is_last else None,
                    # Every chunk row carries the parse mode (see
                    # _send_direct) — the drain sends each row as-is.
                    parse_mode=parse_mode,
                    durable_kind=durable_kind, group_id=group_id,
                    idempotency_key=(
                        f"intent:{intent_id}:{i}/{total}"
                        if intent_id else ""),
                    fresh=fresh,
                    output_kind=output_kind if is_last else None,
                    output_meta=output_meta if is_last else None,
                    origin_command=origin_command if is_last else None,
                    mentions=mentions if i == 0 else None,
                    # Wave 17 marking rides every chunk row: the
                    # whole logical message is one system
                    # notification, claimed once at submit.
                    system_notification=system_notification,
                    notification_event_id=notification_event_id,
                    notification_class=notification_class,
                    # Per-chunk intent, same shape as direct path.
                    intent_id=(f"{intent_id}:{i}/{total}"
                               if intent_id else ""),
                ))
            return receipts

        def _receipt(job_ids: list[str]) -> SendResult:
            # Wave 86 (breaker F11): a notification row sitting in
            # the outbox has NOT delivered — ok=True here made
            # claim ledgers mark delivered and a later dead-letter
            # became silent loss. Named queued verdict instead;
            # conversational sends keep the receipt-handle shape.
            # PR-B D2 flip: a receipt handle is queued for every
            # caller class, never a fresh delivered/mintable ok.
            return SendResult(
                ok=False, platform=platform,
                message_id=job_ids[0] if job_ids else "",
                error="queued for delivery on reconnect "
                      "(durable outbox row)",
                verdict=SendVerdict.QUEUED.value,
                suppressed_reason=SendVerdict.QUEUED.value,
                queued=True)

        def _finish(receipts: list[dict[str, Any]]) -> SendResult:
            # D7: replay truth rides the submit receipt — a
            # repeat intent stands down / stays unresolved with
            # its stored verdict, never drains into a second
            # mintable delivered.
            for receipt in receipts:
                if receipt.get("replayed"):
                    return _stored_send_result(
                        platform, receipt, replayed=True)
            job_ids = [str(r["job_id"]) for r in receipts]
            if not self.durable_drain_sync:
                return _receipt(job_ids)
            return self._collect_durable(platform, chat, job_ids)

        if ordered:
            with self._lock_for(chat):
                return _finish(_submit())
        return _finish(_submit())

    def _collect_durable(
        self, platform: str, chat: ChatRef, job_ids: list[str],
    ) -> SendResult:
        """Drain this chat's queue and reduce it to one verdict for the
        submitted jobs. A job still queued after the drain (transient
        head in backoff) is a queued-for-retry failure, not a silent
        drop — the row stays queryable via ``nm sent``."""
        assert self.outbox is not None  # noqa: S101 - caller checked
        # Idempotent replay: a submit that hit an already-done row
        # returns its stored verdict without re-sending.
        if len(job_ids) == 1:
            stored = self.outbox.job_result(job_ids[0])
            if stored is not None:
                # A terminal row found before this drain is a
                # replay, not this call's fresh delivery.
                return _stored_send_result(
                    platform, stored, replayed=True)
        outcomes = self.outbox.deliver_chat(
            chat.key, platform, self._deliver_outbox_payload)
        by_job = {o["job_id"]: o for o in outcomes}
        last_id = ""
        fresh_delivered = 0
        for job_id in job_ids:
            outcome = by_job.get(job_id)
            if outcome is None:
                stored = self.outbox.job_result(job_id)
                if stored is not None:
                    replay = _stored_send_result(
                        platform, stored, replayed=True)
                    if replay.stand_down:
                        last_id = str(
                            stored.get("message_id") or last_id)
                        continue
                    return replay
                # Wave 86 (breaker F11): the row WILL drain once;
                # a clean-failure verdict opened failover/next-tick
                # copies that landed beside the original.
                return SendResult(
                    ok=False, platform=platform,
                    error="queued for retry (see: nm sent --to "
                          f"{chat.key})",
                    verdict=SendVerdict.QUEUED.value,
                    suppressed_reason=SendVerdict.QUEUED.value,
                    queued=True)
            if not outcome["ok"]:
                return _stored_send_result(platform, outcome)
            fresh_delivered += 1
            last_id = str(outcome.get("message_id") or last_id)
        if not fresh_delivered:
            # Every job was a replay stand-down: no fresh
            # delivery in this call, never mintable.
            return SendResult(
                ok=False, platform=platform, message_id=last_id,
                error="deduped:already_delivered — already "
                      "delivered, stand-down",
                verdict=SendVerdict.ALREADY_DELIVERED.value,
                suppressed_reason=(
                    SendVerdict.ALREADY_DELIVERED.value))
        return SendResult(
            ok=True, platform=platform, message_id=last_id,
            verdict=SendVerdict.DELIVERED.value)

    def escalate_stale_notifications(
        self, *, now: float | None = None,
        owner_notice: Any = None, limit: int = 100,
    ) -> dict[str, Any]:
        """D7 sweep: escalate due stuck rows in BOTH stores
        (notification ledger + durable outbox) and hand each
        newly escalated row to ``owner_notice`` exactly once —
        both stores CAS to ``*_escalated``, so a second sweep
        returns nothing for the same row.  Escalation never
        resends, never mints, never drops the row.  Garbage
        ``now``/``limit`` is ``bad_input`` by field, no echo."""
        if now is not None and _finite_nonnegative(now) is None:
            return {"ok": False, "error": "bad_input: now",
                    "escalated": [], "notice_errors": []}
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1 or limit > 1000:
            return {"ok": False, "error": "bad_input: limit",
                    "escalated": [], "notice_errors": []}
        escalated: list[dict[str, Any]] = []
        ledger = getattr(self, "notification_ledger", None)
        if ledger is not None:
            for entry in ledger.escalate_stale_delivery_unknown(
                    now=now, limit=limit):
                escalated.append({
                    "store": "notification_ledger",
                    "state": str(entry.get("state") or ""),
                    "verdict": str(entry.get("verdict")
                                   or entry.get("state") or ""),
                    "person_key": str(
                        entry.get("person_key") or ""),
                    "surface": str(entry.get("surface") or ""),
                    "event_key": str(
                        entry.get("event_key") or ""),
                    "age_s": float(entry.get("age_s") or 0.0),
                    "escalate_at": float(
                        entry.get("escalate_at") or 0.0)})
        if self.outbox is not None:
            for entry in self.outbox.escalate_stale_delivery_unknown(
                    now=now, limit=limit):
                escalated.append({
                    "store": "outbox",
                    "state": str(entry.get("state") or ""),
                    "verdict": str(entry.get("verdict")
                                   or entry.get("state") or ""),
                    "job_id": str(entry.get("job_id") or ""),
                    "chat_key": str(entry.get("chat_key") or ""),
                    "age_s": float(entry.get("age_s") or 0.0),
                    "escalate_at": float(
                        entry.get("escalate_at") or 0.0)})
        notice_errors: list[str] = []
        if owner_notice is not None:
            for entry in escalated:
                try:
                    owner_notice(dict(entry))
                except Exception as exc:  # noqa: BLE001
                    # Notice failure is named, never swallowed;
                    # the escalated state persists for resolve.
                    notice_errors.append(
                        f"{entry['store']}: "
                        f"{type(exc).__name__}")
        return {"ok": not notice_errors,
                "error": ("owner_notice_failed"
                          if notice_errors else ""),
                "escalated": escalated,
                "notice_errors": notice_errors}

    def resolve_notification_unknown(
        self, *, person: str = "", event_key: str = "",
        job_id: str = "", delivered: Any = None,
        message_id: str = "", now: float | None = None,
    ) -> dict[str, Any]:
        """D7 resolve-both-stores: one owner verdict moves the
        stuck ledger row and/or outbox row.  ``delivered`` must
        be an exact bool; garbage fields are ``bad_input`` by
        field, never echoed.  Nothing stuck is named
        ``not_stuck``, never a fake resolution."""
        if not isinstance(delivered, bool):
            return {"ok": False, "error": "bad_input: delivered"}
        for field, value in (("person", person),
                             ("event_key", event_key),
                             ("job_id", job_id),
                             ("message_id", message_id)):
            if not isinstance(value, str):
                return {"ok": False,
                        "error": f"bad_input: {field}"}
        if bool(event_key.strip()) != bool(person.strip()):
            return {"ok": False,
                    "error": "bad_input: person/event_key"}
        if not event_key.strip() and not job_id.strip():
            return {"ok": False,
                    "error": "bad_input: event_key/job_id"}
        if now is not None and _finite_nonnegative(now) is None:
            return {"ok": False, "error": "bad_input: now"}
        ledger_state = ""
        ledger = getattr(self, "notification_ledger", None)
        if event_key.strip() and ledger is not None:
            ledger_state = ledger.resolve_delivery_unknown(
                person.strip(), event_key.strip(),
                delivered=delivered, message_id=message_id,
                now=now)
        outbox_state = ""
        if job_id.strip() and self.outbox is not None:
            receipt = self.outbox.resolve_delivery_unknown(
                job_id.strip(), delivered=delivered,
                message_id=message_id, now=now)
            if receipt is not None:
                outbox_state = str(receipt.get("state") or "")
        resolved = bool(ledger_state or outbox_state)
        return {"ok": resolved,
                "error": "" if resolved else "not_stuck",
                "ledger_state": ledger_state,
                "outbox_state": outbox_state}

    def receipts(
        self,
        *,
        chat_key: str = "",
        platform: str = "",
        since: float = 0.0,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Delivery receipts from the durable outbox (G4). Empty when
        durability was never enabled — receipts only exist for durable
        sends."""
        if self.outbox is None:
            return []
        return self.outbox.receipts(
            chat_key=chat_key, platform=platform, since=since, limit=limit)

    # ── outbox lanes (multi-group adoption) ─────────────────────────
    # Real sends ride per-chat FIFO lanes on a priority executor:
    # parallel across chats/platforms, ordered inside one room
    # (Telegram family views of a group are ONE lane), deduped by
    # caller send id, owner sends on the reserved interactive lane,
    # exception retry/backoff blocks only its own chat.  The sync
    # send()/send_file() API is unchanged — the caller waits on its
    # own lane future; send_async() exposes the future for fan-out
    # (broadcasts, digests) so one slow chat never serialises the
    # rest.  Any lane failure falls back to the inline path: lanes
    # are speed, never a new way to lose a message.  Scheduling
    # only — width adapts to the profile envelope, capability and
    # message quality never shrink with it.
    def set_tune(self, tune: Any) -> None:
        """Adopt the environment envelope for lane sizing.  If the
        executor already built at a different width and is idle, it
        is rebuilt lazily at the new width."""
        self._tune = tune
        with self._outbox_lane_lock:
            executor = self._outbox_executor
            if executor is not None:
                try:
                    idle = executor.stats().get("pending", 0) == 0
                except Exception:  # noqa: BLE001
                    idle = False
                if idle and executor.workers != self._outbox_lane_width():
                    self._outbox_executor = None
                    executor.shutdown(wait=False)

    def _outbox_lane_width(self) -> int:
        """Lane workers: explicit override → env → profile envelope
        → 16.  0 = lanes off (inline sends, the old path)."""
        override = getattr(self, "_outbox_lane_workers", None)
        if override is not None:
            return max(0, int(override))
        env = os.environ.get("NM_OUTBOX_LANES_WORKERS", "").strip()
        if env:
            try:
                return max(0, int(env))
            except ValueError:
                pass
        if os.environ.get("NM_OUTBOX_LANES", "1").strip().lower() \
                in {"0", "off", "no", "false"}:
            return 0
        tune = getattr(self, "_tune", None)
        if tune is not None:
            def _field(*names: str) -> int:
                sources = [tune]
                for attr in ("sizing_envelope", "envelope",
                             "live_signals", "sizing", "signals"):
                    try:
                        value = tune.get(attr) if isinstance(
                            tune, dict) else getattr(tune, attr, None)
                        if callable(value):
                            value = value()
                        if value is not None:
                            sources.append(value)
                    except Exception:  # noqa: BLE001
                        continue
                for source in sources:
                    for name in names:
                        try:
                            value = source.get(name) if isinstance(
                                source, dict) else getattr(
                                    source, name, None)
                            if value is not None:
                                return int(value)
                        except Exception:  # noqa: BLE001
                            continue
                return 0
            chats = _field("chat_width", "max_parallel_chats",
                           "parallel_chats")
            threads = _field("threads", "workers")
            missions = _field("mission_max_concurrent", "missions",
                              "mission_width")
            groups = _field("group_actor_parallelism")
            if chats or threads or missions or groups:
                # Floor 4: even the smallest profile keeps owner +
                # several groups moving; ceiling 64 for big boxes.
                return max(4, min(64, max(chats * 4, threads,
                                          missions * 4, groups)))
        return 16

    def _outbox_lane_executor(self) -> Any | None:
        width = self._outbox_lane_width()
        if width <= 0:
            return None
        with self._outbox_lane_lock:
            if self._outbox_executor is None:
                try:
                    from ...core.lanes import PriorityLaneExecutor

                    self._outbox_executor = PriorityLaneExecutor(
                        workers=width, interactive_reserve=2,
                        thread_name_prefix="nm-outbox")
                except Exception as exc:  # noqa: BLE001 - fallback inline
                    record_failure("gateway.outbox_lanes_build", exc)
                    return None
            return self._outbox_executor

    @staticmethod
    def _wa_canonical_jid(chat_id: str, kind: str = "") -> str:
        """WhatsApp chat identity for lane keying (wave 81
        breaker A; mirrors whatsapp._canonical_jid — duplicated
        here so the gateway never imports an adapter): bare
        phone / @c.us / @s.whatsapp.net / device suffix are one
        DM lane; @g.us / @newsletter / @lid namespaces never
        merge with it or each other."""
        raw = str(chat_id or "").strip()
        if not raw:
            return ""
        if "@" in raw:
            local, _, domain = raw.partition("@")
            domain = domain.strip().lower()
        else:
            local = raw
            claimed = str(kind or "").strip().lower()
            domain = ("g.us" if claimed == str(ChatKind.GROUP)
                      else "newsletter"
                      if claimed == str(ChatKind.CHANNEL)
                      else "s.whatsapp.net")
        user = local.split(":", 1)[0].strip().lstrip("+")
        if domain in ("c.us", "s.whatsapp.net"):
            domain = "s.whatsapp.net"
        if not user or not domain:
            return raw.lower()
        return f"{user}@{domain}"

    @staticmethod
    def _send_lane_key(chat: ChatRef) -> str:
        platform = str(getattr(chat, "platform", "") or "")
        chat_id = str(getattr(chat, "chat_id", "") or "")
        kind = str(getattr(chat, "kind", "") or "")
        if platform == "whatsapp" and chat_id:
            thread = str(getattr(chat, "thread_id", "") or "")
            base = "whatsapp:" + ChatGateway._wa_canonical_jid(
                chat_id, kind)
            return f"{base}:{thread}" if thread else base
        if platform in ("telegram", "telegram-bot",
                        "telegram-personal") \
                and kind in ("group", "channel") \
                and chat_id.startswith("-"):
            thread = str(getattr(chat, "thread_id", "") or "")
            base = f"telegram:{chat_id}"
            return f"{base}:{thread}" if thread else base
        return str(getattr(chat, "key", "") or f"{platform}:{chat_id}")

    def _lane_priority(self, chat: ChatRef, priority: Any) -> int:
        if isinstance(priority, (int, float)) \
                and not isinstance(priority, bool):
            return int(priority)
        named = {"owner": 0, "interactive": 0, "urgent": 0,
                 "owner-command": 5, "command": 5, "high": 5,
                 "standard": 10, "normal": 10,
                 "background": 20, "low": 20}
        if priority is not None:
            value = named.get(str(priority).strip().lower())
            if value is not None:
                return value
        # Owner's own chats ride the reserved lane by default.
        if str(getattr(chat, "key", "") or "") in self.owner_chats:
            return 0
        if str(getattr(chat, "platform", "") or "") == "whatsapp":
            # Alias addressing forms of the owner's WA chat are
            # still the owner lane; another namespace with the
            # same digits is not (breaker A).
            mine = self._send_lane_key(chat)
            for owner_key in self.owner_chats:
                platform, _, rest = str(owner_key).partition(":")
                if platform != "whatsapp" or not rest:
                    continue
                if "whatsapp:" + self._wa_canonical_jid(rest) \
                        == mine:
                    return 0
        return 10

    def _submit_outbox_lane(self, chat: ChatRef, deliver: Callable,
                            *, send_id: str = "",
                            priority: Any = None,
                            retry_transient: bool = True) -> Any | None:
        """Submit one prepared send to its chat lane.  Returns the
        future, or None when lanes are off/unavailable (caller runs
        inline — the fallback is always the old path)."""
        lane_key = self._send_lane_key(chat)
        # Already inside a lane job for this chat: queueing behind
        # ourselves and waiting would deadlock; run inline (the
        # per-chat lock still orders the actual adapter call).
        if getattr(self._outbox_lane_local, "key", None) == lane_key:
            return None
        dedupe = (lane_key, str(send_id)) if send_id else None
        if dedupe is not None:
            with self._outbox_lane_lock:
                seen = self._outbox_seen.get(dedupe)
                if seen is not None and not seen.done():
                    # Concurrent duplicate of an in-flight intent:
                    # share the one send. A COMPLETED intent is
                    # not replayed from the lane cache (wave 82):
                    # re-entry must meet the claim ledger's current
                    # state — deduped, delivery_unknown, or the
                    # one reconciliation after expiry — never a
                    # stale verdict frozen at first send.
                    self._outbox_lane_stats["deduped"] += 1
                    return seen
                if seen is not None:
                    self._outbox_seen.pop(dedupe, None)
        executor = self._outbox_lane_executor()
        if executor is None:
            return None

        def _run() -> Any:
            self._outbox_lane_local.key = lane_key
            try:
                last: BaseException | None = None
                # Retry with backoff, blocking only this chat's
                # lane (see transient-result rule below).
                for attempt in range(3):
                    try:
                        result = deliver()
                    except BaseException as exc:  # noqa: BLE001
                        last = exc
                        if not retry_transient:
                            # Notification send raised after (maybe)
                            # claiming: re-entry meets in_flight and
                            # must not manufacture a verdict.
                            raise
                        with self._outbox_lane_lock:
                            self._outbox_lane_stats["retries"] += 1
                        time.sleep(0.05 * (attempt + 1))
                        continue
                    # Transient/unknown failure RESULT (inner chunk
                    # retry already exhausted): one more lane round
                    # with backoff, blocking only this chat.  Never
                    # retry a partial multi-chunk delivery (earlier
                    # chunks landed; re-sending duplicates them) or
                    # a durable queued-for-retry row.
                    # Wave 86 (breaker F2): notification sends
                    # never lane-retry — each round re-enters the
                    # claim ledger, consuming the ONE cross-surface
                    # failover on same-surface retries and ending
                    # in an exhausted suppression. The inner
                    # classified retry already ran; the ledger's
                    # failover is the next pass, not this lane.
                    if retry_transient \
                            and not getattr(result, "ok", False) \
                            and attempt < 2:
                        error = str(getattr(result, "error", "")
                                    or "")
                        partial = error.startswith("chunk ") and \
                            not error.startswith("chunk 1/")
                        # Wave 81: unconfirmed (may be live) and
                        # queued (already in the adapter outbox)
                        # results are exactly-once outcomes — a
                        # lane round re-entering either duplicates.
                        exactly_once = bool(
                            getattr(result, "delivery_unknown",
                                    False)
                            or getattr(result, "queued", False))
                        if not exactly_once and not partial \
                                and "queued for retry" \
                                not in error \
                                and not error.startswith(
                                    "deduped:"):
                            from .send_retry import \
                                classify_send_error

                            if classify_send_error(error) in (
                                    "transient", "unknown"):
                                with self._outbox_lane_lock:
                                    self._outbox_lane_stats[
                                        "retries"] += 1
                                time.sleep(0.05 * (attempt + 1))
                                continue
                    with self._outbox_lane_lock:
                        self._outbox_lane_stats[
                            _send_verdict_bucket(result)] += 1
                    return result
                with self._outbox_lane_lock:
                    self._outbox_lane_stats["failed"] += 1
                raise last  # type: ignore[misc]
            finally:
                self._outbox_lane_local.key = None

        try:
            future = executor.submit(
                _run, priority=self._lane_priority(chat, priority),
                key=f"outbox:{lane_key}")
        except Exception as exc:  # noqa: BLE001 - LaneFull etc: inline
            record_failure("gateway.outbox_lanes_submit", exc)
            with self._outbox_lane_lock:
                self._outbox_lane_stats["fallbacks"] += 1
            return None
        with self._outbox_lane_lock:
            self._outbox_lane_stats["submitted"] += 1
            if dedupe is not None:
                self._outbox_seen[dedupe] = future
                self._outbox_seen_order.append(dedupe)
                while len(self._outbox_seen_order) > 10000:
                    old = self._outbox_seen_order.pop(0)
                    self._outbox_seen.pop(old, None)
        return future

    def outbox_lane_stats(self) -> dict[str, Any]:
        with self._outbox_lane_lock:
            stats = dict(self._outbox_lane_stats)
            executor = self._outbox_executor
        stats["width"] = self._outbox_lane_width()
        stats["lanes"] = executor.stats() if executor else None
        return stats

    # -- handler side-send containment (wave-17) -------------------
    # A handler running under an audience frame (handler_containment)
    # may side-send extra messages mid-command.  Personal output
    # addressed to the group is rerouted private; output addressed
    # to a different group is contained to the actor.  Public /
    # group output passes untouched, no frame passes untouched,
    # and containment reroutes — it never refuses the command.

    def _contained_route(self, chat: ChatRef) -> tuple[Any, str]:
        from .handler_containment import current_audience, \
            route_side_send

        frame = current_audience()
        if frame is None:
            return None, "pass"
        return frame, route_side_send(
            frame, target_chat_key=chat.key,
            target_kind=str(chat.kind or "dm"))

    def _deliver_private(self, frame: Any, chat: ChatRef,
                         text: str, *, route: str,
                         buttons: Any = None,
                         reply_to: str = "") -> SendResult:
        """Ephemeral (same room, no buttons) -> DM -> pointer.

        Content is NEVER posted publicly as a fallback.
        """
        from .handler_containment import (ROUTE_PRIVATE,
                                          containment_bypass,
                                          record_containment)

        record_containment(route, kind=frame.kind)
        actor = str(frame.actor_id or "")
        if route == ROUTE_PRIVATE and actor and not buttons:
            adapter = self._adapter_for(chat.platform)
            verb = getattr(adapter, "send_ephemeral", None)
            if callable(verb):
                # Wave 63: authored HTML must parse (or strip),
                # never render raw tags in the ephemeral card.
                eparse = "HTML" if "<" in str(text or "") else ""
                try:
                    out = verb(chat, actor, text,
                               parse_mode=eparse)
                except TypeError:
                    from .platforms import strip_html

                    try:
                        out = verb(chat, actor, strip_html(text))
                    except Exception as exc:  # noqa: BLE001
                        out = exc
                except Exception as exc:  # noqa: BLE001
                    out = exc
                if isinstance(out, dict) and out.get("ok"):
                    _mid = out.get("message_id")
                    if not isinstance(_mid, (str, int)) \
                            or not str(_mid).strip():
                        return SendResult(
                            ok=False, platform=chat.platform,
                            error="bad_input: message_id",
                            verdict=(
                                SendVerdict.DELIVERY_UNKNOWN.value),
                            suppressed_reason=(
                                SendVerdict.DELIVERY_UNKNOWN.value),
                            delivery_unknown=True)
                    return SendResult(
                        ok=True, platform=chat.platform,
                        message_id=str(_mid),
                        verdict=SendVerdict.DELIVERED.value)
                if ephemeral_outcome_unknown(out):
                    # Wave 86 (breaker F8): ack may be lost after
                    # Telegram accepted the ephemeral — a DM
                    # fallthrough delivers the same card twice.
                    _err = (str(out.get("error") or "")
                            if isinstance(out, dict)
                            else str(out or ""))
                    return SendResult(
                        ok=False, platform=chat.platform,
                        error=_err or "ephemeral delivery unknown",
                        delivery_unknown=True)
        if actor:
            dm = ChatRef(platform=chat.platform, chat_id=actor,
                         kind=ChatKind.DM)
            with containment_bypass():
                sent = self.send(chat.platform, dm, text,
                                 buttons=buttons,
                                 reply_to=reply_to, fresh=True)
            if sent is not None and (sent.ok
                                     or sent.non_retryable):
                # Unknown/queued DM: no pointer on top of a
                # maybe-live copy.
                return sent
        # Last rung: a bare pointer where the command was asked
        # (never the content, never into a foreign room).
        origin = frame.origin_chat_key or ""
        if frame.in_group and origin:
            room = ChatRef.parse(origin, kind=ChatKind.GROUP)
            with containment_bypass():
                return self.send(
                    room.platform, room,
                    "that's yours alone — check your DMs with me.",
                    fresh=True)
        return SendResult(
            ok=False, platform=chat.platform,
            error="personal output contained: no private route "
                  "to the actor (content not posted publicly)")

    def send_async(self, platform: str, chat: ChatRef | str,
                   text: str, **kw: Any) -> Any:
        """Queue one send on its chat lane; returns a Future of
        SendResult.  Cross-chat sends run in parallel, same-chat
        sends stay FIFO.  Falls back to an already-completed future
        on the inline path when lanes are off."""
        from concurrent.futures import Future

        ref = chat if isinstance(chat, ChatRef) \
            else ChatRef.parse(str(chat))
        send_id = str(kw.pop("send_id", "") or "")
        priority = kw.pop("priority", None)
        from .handler_containment import current_audience, \
            handler_audience

        _frame = current_audience()

        def _lane_send():
            if _frame is None:
                return self.send(platform, ref, text,
                                 _lane_bypass=True, **kw)
            with handler_audience(_frame):
                return self.send(platform, ref, text,
                                 _lane_bypass=True, **kw)

        future = self._submit_outbox_lane(
            ref, _lane_send,
            send_id=send_id, priority=priority)
        if future is not None:
            return future
        done: Future = Future()
        try:
            done.set_result(self.send(platform, ref, text,
                                      _lane_bypass=True, **kw))
        except BaseException as exc:  # noqa: BLE001
            done.set_exception(exc)
        return done

    def drain_outbox(self) -> dict[str, list[dict[str, Any]]]:
        """Drain every durable-outbox topic in parallel across
        chats (per-chat FIFO inside each topic).  One dead platform
        blocks only its own chats."""
        if self.outbox is None:
            return {}
        topics_fn = getattr(self.outbox, "topics", None)
        if not callable(topics_fn):
            return self.outbox.drain_all(self._deliver_outbox_payload)
        results: dict[str, list[dict[str, Any]]] = {}
        futures = {}
        for topic, platform, chat_key in topics_fn():
            ref = ChatRef.parse(chat_key) \
                if ":" in chat_key else None
            if ref is None:
                continue
            future = self._submit_outbox_lane(
                ref,
                lambda ck=chat_key, pf=platform:
                    self.outbox.deliver_chat(
                        ck, pf, self._deliver_outbox_payload))
            if future is None:
                results[topic] = self.outbox.deliver_chat(
                    chat_key, platform, self._deliver_outbox_payload)
            else:
                futures[topic] = future
        for topic, future in futures.items():
            try:
                results[topic] = future.result()
            except Exception as exc:  # noqa: BLE001 - per-topic isolation
                results[topic] = [{
                    "job_id": "", "ok": False,
                    "state": "failed_transient", "attempts": 0,
                    "message_id": "",
                    "error": f"{type(exc).__name__}: {exc}"}]
        return results

    def send_ux_card(
        self,
        platform: str,
        chat: ChatRef | str,
        result: dict[str, Any],
        *,
        actor: str,
        scope: str | None = None,
        store_path: str = "",
        already_sent_lines: Any = None,
    ) -> dict[str, Any]:
        """Send a septorch result card with tappable buttons.

        The producer door for the UX envelope: registers buttons
        server-side by id (``ux_plan``), sends the ack first, then
        the card with ``septorch_tap uxb_...`` callbacks the
        inbound tap host executes exactly once. ``actor`` is the
        host actor the card is for. Receipt ``live`` is False —
        gateway verdicts only, live tap walk still owed.
        """
        from .ux_host import send_ux_card as _send_ux_card

        chat_ref = chat if isinstance(chat, ChatRef) \
            else ChatRef.parse(str(chat))
        return _send_ux_card(
            self, platform, chat_ref, result,
            actor=actor, scope=scope, store_path=store_path,
            already_sent_lines=already_sent_lines)

    def send(
        self,
        platform: str,
        chat: ChatRef | str,
        text: str,
        *,
        reply_to: str = "",
        ordered: bool = True,
        buttons: list[list[tuple[str, str]]] | None = None,
        reply_keyboard: list[list[str]] | None = None,
        parse_mode: str = "",
        durable: bool | None = None,
        durable_kind: str = "chat",
        fresh: bool = False,
        output_kind: str | None = None,
        output_meta: dict[str, Any] | None = None,
        origin_command: str | None = None,
        mentions: list[str] | None = None,
        system: bool = False,
        send_id: str = "",
        priority: Any = None,
        system_notification: bool = False,
        notification_event_id: str = "",
        notification_class: str = "",
        buttons_form: str = "",
        allow_own_account_dm: bool = False,
        _lane_bypass: bool = False,
    ) -> SendResult:
        """Send one message on one platform. Ordered per chat by default.

        ``buttons`` is ``[[(label, callback_data), ...], ...]`` — rendered
        as an inline keyboard by adapters whose platform supports it
        (TelegramBotAdapter); stripped elsewhere. Rows may also carry
        rich ``Action`` items (``style`` / ``icon_custom_emoji_id``):
        they are normalized to JSON-safe dicts here, so the durable
        outbox and the adapters see the same button.
        ``reply_keyboard`` is
        ``[[text, ...], ...]`` — a persistent bottom keyboard, rendered
        by the Telegram adapters, stripped elsewhere. When both are
        passed, the message's OWN buttons win — ``buttons`` rides as
        the inline keyboard attached to the message (owner order,
        2026-12-06).

        ``mentions`` is the reply's ping list (platform ids —
        WhatsApp JIDs; the text must carry the matching
        ``@<local>`` form). It rides the FIRST chunk only (the
        @-text lives there, like ``reply_to``) and reaches only
        adapters whose ``send`` declares it — every other
        adapter never sees the kwarg, exactly like
        ``output_kind`` / ``output_meta``.

        ``fresh`` marks the first dispatch attempt of a reply composed
        for a live inbound turn. It is forwarded to adapters that
        declare it (WhatsApp's send-once guard releases for a fresh
        solicited reply) on the FIRST attempt of each chunk only —
        this gateway's own retry layer re-enters without it, so a
        retry can never masquerade as a fresh ask.

        ``durable`` routes the send through the durable outbox (row
        first, then network call; receipts via :meth:`receipts` /
        ``nm sent``). None means the gateway's ``durable_outbox`` flag
        (default OFF). ``durable_kind`` labels the row (``chat``,
        ``report``, ``media``, ``digest``).

        ``output_kind`` / ``output_meta`` name the output being sent
        (the producer's own classification — a search result, a game
        move) for adapters that derive content keyboards from it
        (the Telegram bot adapter's adaptive derivation). They ride
        the LAST chunk only, like authored buttons, survive the
        durable outbox as row fields, and reach only adapters whose
        ``send`` declares them — every other adapter's behavior is
        byte-for-byte what it was.

        ``origin_command`` is the command this reply answers (the
        inbound turn's text, e.g. ``"/status"``). It rides the LAST
        chunk only, like the buttons it derives, and reaches only
        adapters whose ``send`` declares it — those prefer it over
        their own tracked origin, so a reply whose turn the adapter
        never recorded (or whose origin a later inbound overwrote)
        still earns its keyboard instead of going out bare.

        ``system_notification`` (wave 17) marks a system/economy
        notification (sparks/mining/pulse/failure/...): the send is
        claimed in the shared notification ledger scoped to the
        destination (telegram-family views of one chat fold
        together; other platforms keep their namespace), by
        ``notification_event_id`` when the producer supplied one —
        distinct events with identical text both deliver — else
        by content fingerprint, and recorded so the inbound
        echo is recognised as our own — never conversation.  A
        suppressed duplicate preserves the ledger verdict
        (wave 86, PR-B D2 flip): ``already_delivered`` is a
        stand-down (ok=False, never mintable, winner id kept);
        ``in_flight`` / stuck states return their verdict
        (winner may still fail — never mark delivered, never
        fail over), ``exhausted`` returns ok=False clean failure.
        ``allow_own_account_dm`` is the producer's explicit
        per-group opt-in for a personal-class DM on an
        own-account surface; without it the gateway start-gate
        refuses (breaker F16).
        Unsolicited ``output_kind`` pushes (no ``origin_command``,
        not ``fresh``) get the same guard; conversational replies
        and command answers never do.

        ``buttons_form`` (wave 32) is an authored keyboard-form
        override (``quick`` | ``list`` | ``text``) for adapters
        that declare it (WhatsApp): the producer that authored a
        quick-reply vs list spec names its form instead of the
        account policy guessing from width/preference. It rides
        the direct path only — a durable row has no form field,
        so a form-critical send passes ``durable=False`` and
        reads the verdict on ``SendResult.buttons_form``.
        """
        chat = chat if isinstance(chat, ChatRef) else ChatRef.parse(str(chat))
        text = text if text is not None else ""
        _frame, _route = self._contained_route(chat)
        if _route in ("private", "contained") and text.strip():
            return self._deliver_private(
                _frame, chat, scrub_secrets(text), route=_route,
                buttons=buttons, reply_to=reply_to)
        # The lookup below uses ``chat.platform``, NOT the
        # ``platform`` argument — the census found the argument
        # dead and misleading. Say so loudly when they disagree,
        # so a caller that THINKS it addressed the bot does not
        # silently land on the userbot (or vice versa).
        if platform and str(chat.platform or "") \
                and str(chat.platform) != str(platform):
            _log.warning(
                "chat gateway: send() platform=%r disagrees with "
                "chat.platform=%r for %s — the lookup uses "
                "chat.platform; the platform argument is ignored",
                platform, chat.platform, chat.key)
        # Outbound secret guard: agent text leaving the system must never
        # carry secret-shaped values (defense against exfiltration via a
        # compromised model response). Tool inputs and stored memory are
        # NOT scrubbed — they legitimately carry credentials for API use.
        scrubbed = scrub_secrets(text)
        if scrubbed != text:
            _log.warning(
                "gateway.send: scrubbed secret-shaped content for %s",
                chat.key)
            text = scrubbed
        adapter = self._adapter_for(chat.platform)
        if adapter is None:
            _result = _no_adapter_result(platform)
            self._notify_outbound_observers(
                platform, chat, text, buttons=buttons, result=_result,
                system_notification=system_notification,
                notification_class=notification_class)
            return _result
        if not text.strip():
            _result = SendResult(
                ok=False, platform=platform,
                message_id=new_short_id("skip"),
                error="skipped: empty text",
                verdict=SendVerdict.SKIPPED.value,
                suppressed_reason=SendVerdict.SKIPPED.value)
            self._notify_outbound_observers(
                platform, chat, text, buttons=buttons, result=_result,
                system_notification=system_notification,
                notification_class=notification_class)
            return _result
        if self.dry_run:
            self._bump("dry_run_sends")
            _log.info("DRY-RUN send %s: %s", chat.key, text[:120])
            return SendResult(
                ok=False, platform=platform,
                message_id=new_short_id("dry"),
                error="dry_run: not sent",
                verdict=SendVerdict.DRY_RUN.value,
                suppressed_reason=SendVerdict.DRY_RUN.value)

        # F1 presentation: house-dialect text bound for the Telegram
        # family is converted to Bot API HTML here (see
        # _present_outbound) so EVERY producer — the Notifier above
        # all — renders formatted with zero producer changes. Explicit
        # parse modes and non-HTML platforms pass through untouched.
        # System sends (a command reply, an output-kind push, a
        # buttoned screen, a non-chat durable kind, or an explicit
        # system=True) get copyable-command markup; plain Devon
        # chat — no origin, no kind, no buttons — stays plain.
        _system_send = bool(
            system or origin_command or output_kind is not None
            or buttons or reply_keyboard
            or (durable_kind or "chat") not in ("chat", ""))
        text, parse_mode = _present_outbound(
            chat.platform, text, parse_mode,
            mark_commands=_system_send)

        # Rich Action items become JSON-safe dicts here, before
        # either branch: the durable outbox round-trips buttons
        # through JSON, and the direct path's adapters rebuild
        # the identical button from the dict form.
        buttons = _normalize_buttons(buttons)

        if not _lane_bypass and ordered:
            from .handler_containment import current_audience, \
                handler_audience

            _lane_frame = current_audience()

            # The lane retries deliver() wholesale on a transient
            # result/exception (see _submit_outbox_lane). ``fresh``
            # is a first-attempt-only mark across EVERY retry layer:
            # when the inner chunk retry is budget-exhausted and the
            # lane round is the retry that lands, re-presenting
            # fresh=True releases WhatsApp's send-once guard for a
            # dispatch that is not fresh (wave-71 campaign:
            # fresh_seen [True, True]). Only the lane's first round
            # carries it.
            _lane_rounds = [0]

            def _ordered_send():
                _lane_rounds[0] += 1
                _fresh = fresh and _lane_rounds[0] == 1

                def _deliver():
                    return self.send(
                        platform, chat, text, reply_to=reply_to,
                        ordered=ordered, buttons=buttons,
                        reply_keyboard=reply_keyboard,
                        parse_mode=parse_mode, durable=durable,
                        durable_kind=durable_kind, fresh=_fresh,
                        output_kind=output_kind,
                        output_meta=output_meta,
                        origin_command=origin_command,
                        mentions=mentions, system=system,
                        system_notification=system_notification,
                        notification_event_id=notification_event_id,
                        notification_class=notification_class,
                        buttons_form=buttons_form,
                        allow_own_account_dm=allow_own_account_dm,
                        _lane_bypass=True)

                if _lane_frame is None:
                    return _deliver()
                with handler_audience(_lane_frame):
                    return _deliver()

            _future = self._submit_outbox_lane(
                chat, _ordered_send,
                # Wave 82 intent identity: the producer's event
                # id names this logical send just as send_id
                # does — lane dedupe must not depend on which
                # field the producer used.
                send_id=send_id or notification_event_id,
                priority=priority,
                retry_transient=not (
                    system_notification or notification_event_id
                    or (output_kind is not None
                        and not origin_command and not fresh)))
            if _future is not None:
                return _future.result()
        # Outbound exactly-once guard (wave 17): a system notification
        # claims its producer event id when it has one (distinct
        # events with identical text are distinct deliveries —
        # wave-56 audit D2), else its content fingerprint, scoped
        # to the destination: telegram-family views of one chat
        # fold together so personal-bot + public-bot + userbot
        # copies (and quoted re-sends) collapse to one delivery,
        # while discord/web/whatsapp destinations keep their own
        # namespace (audit D3).  Claimed here, after the lane branch, so
        # lane re-entry never claims against itself; concurrent
        # surfaces race on the ledger and exactly one wins.  A real
        # failure opens the one failover for another surface.
        _notif_claim = None
        _is_notification_send = bool(
            system_notification or notification_event_id
            or (output_kind is not None and not origin_command
                and not fresh))
        # Start-gate at the choke point (wave 86, breaker F16):
        # a personal-class system DM on an own-account surface
        # (WA paired account / Telegram userbot) speaks AS the
        # owner to a member who may never have started the bot.
        # The economy tick queues pending instead; any other
        # producer/route/retry reaching here without the explicit
        # per-group opt-in is refused BEFORE claiming, so no
        # failover is consumed and no copy lands. Owner's own
        # chats are exempt (notifier to self is not bulk DM).
        if _is_notification_send and not allow_own_account_dm \
                and notification_class in (
                    "sparks", "economy", "mining") \
                and str(chat.kind or "") == ChatKind.DM \
                and is_own_account_surface(chat.platform) \
                and chat.key not in self.owner_chats \
                and f"{chat.platform}:{chat.chat_id}" \
                not in self.owner_chats \
                and str(chat.chat_id or "") not in (
                    getattr(self, "owner_sender_ids", None)
                    or ()):
            self._bump("start_gate_refused")
            _log.info(
                "gateway.send: start-gate refused personal %s DM "
                "to %s on own-account surface (no opt-in)",
                notification_class, chat.key)
            _result = SendResult(
                ok=False, platform=platform,
                error="start-gate: personal notification DM on "
                      "own-account surface without opt-in "
                      "(queue pending for bot start instead)",
                verdict=SendVerdict.REFUSED.value,
                suppressed_reason=SendVerdict.REFUSED.value)
            self._notify_outbound_observers(
                platform, chat, text, buttons=buttons, result=_result,
                system_notification=_is_notification_send,
                notification_class=notification_class)
            return _result
        if _is_notification_send and text.strip():
            # Phone redaction at the system-send boundary: a
            # quoted/labelled number never rides a system card
            # into a group or DM (wave 29 quoted-sparks leak).
            text = redact_phones(text)
            _ledger = getattr(self, "notification_ledger", None)
            if _ledger is not None:
                # Canonical destination scope: telegram-family
                # views of one chat fold together, WA phone JID
                # and bare digits are one destination, and
                # discord/web/whatsapp ids never collide with a
                # telegram chat id sharing their digits.
                _scope = destination_scope(
                    chat.platform, chat.chat_id or chat.key)
                _notif_claim = _ledger.claim_outbound(
                    scope=_scope,
                    text=text, surface=str(chat.platform or ""),
                    chat_key=chat.key,
                    event_id=notification_event_id,
                    window_seconds=(
                        900.0 if notification_class in (
                            "sparks", "economy", "mining")
                        else 180.0))
                if not _notif_claim.claimed:
                    self._bump("outbound_duplicates_suppressed")
                    _log.info(
                        "gateway.send: suppressed duplicate system "
                        "notification to %s (%s, winner: %s)",
                        chat.key, _notif_claim.reason,
                        _notif_claim.surface or "?")
                    # Wave 86 (breaker F1): preserve the verdict.
                    # Only already_delivered is success; in_flight
                    # / delivery_unknown / queued withhold as
                    # unknown (winner may still fail — callers
                    # must neither mark delivered nor fail over);
                    # exhausted is a clean failure nobody has.
                    _reason = str(_notif_claim.reason or "")
                    _verdict = str(
                        getattr(_notif_claim, "verdict", "")
                        or _reason or "delivery_unknown")
                    _mid = (_notif_claim.message_id
                            or f"deduped:{_verdict}")
                    # PR-B: ClaimResult.verdict rides verbatim —
                    # already_delivered stand-down, stuck states
                    # unresolved, exhausted clean failure.  ok is
                    # fresh-delivered only; unknown never mints.
                    _result = SendResult(
                        ok=False, platform=platform,
                        message_id=_mid,
                        error=(f"deduped:{_verdict} — "
                               + ("already delivered, stand-down"
                                  if _verdict
                                  == "already_delivered"
                                  else "not delivered"
                                  if _verdict == "exhausted"
                                  else "delivery unconfirmed, "
                                       "withheld")),
                        verdict=_verdict,
                        suppressed_reason=_verdict,
                        delivery_unknown=bool(
                            _notif_claim.delivery_unknown),
                        queued=bool(_notif_claim.queued),
                        escalated=bool(getattr(
                            _notif_claim, "escalated", False)),
                        age_s=float(getattr(
                            _notif_claim, "age_s", 0.0) or 0.0),
                        escalate_at=float(getattr(
                            _notif_claim, "escalate_at", 0.0)
                            or 0.0))
                    self._notify_outbound_observers(
                        platform, chat, text, buttons=buttons,
                        result=_result,
                        system_notification=_is_notification_send,
                        notification_class=notification_class)
                    return _result
        use_durable = durable if durable is not None else self.durable_outbox
        if use_durable and self.outbox is not None:
            result = self._send_durable(
                platform, chat, text, ordered=ordered, reply_to=reply_to,
                buttons=buttons, reply_keyboard=reply_keyboard,
                parse_mode=parse_mode, durable_kind=durable_kind,
                fresh=fresh, output_kind=output_kind,
                output_meta=output_meta, origin_command=origin_command,
                mentions=mentions,
                system_notification=_is_notification_send,
                notification_event_id=notification_event_id,
                notification_class=notification_class,
                intent_id=send_id or notification_event_id)
        elif use_durable and self.outbox is None:
            _log.warning(
                "gateway.send: durable requested for %s but no outbox "
                "(no db) — sending direct", chat.key)
            result = self._send_direct(
                platform, chat, text, ordered=ordered, reply_to=reply_to,
                buttons=buttons, reply_keyboard=reply_keyboard,
                parse_mode=parse_mode, fresh=fresh,
                output_kind=output_kind, output_meta=output_meta,
                origin_command=origin_command, mentions=mentions,
                buttons_form=buttons_form,
                intent_id=send_id or notification_event_id)
            result.delivery_degraded = True
        else:
            result = self._send_direct(
                platform, chat, text, ordered=ordered, reply_to=reply_to,
                buttons=buttons, reply_keyboard=reply_keyboard,
                parse_mode=parse_mode, fresh=fresh,
                output_kind=output_kind, output_meta=output_meta,
                origin_command=origin_command, mentions=mentions,
                buttons_form=buttons_form,
                intent_id=send_id or notification_event_id)
        if buttons_form and use_durable and self.outbox is not None:
            # The durable row cannot carry the form override; the
            # send above rode the account policy. Named on the
            # result, never silently claimed as the authored form.
            result.delivery_degraded = True
            _log.warning(
                "gateway.send: buttons_form=%r cannot ride the "
                "durable outbox for %s; form-critical sends pass "
                "durable=False", buttons_form, chat.key)
        if _notif_claim is not None:
            _ledger = self.notification_ledger
            if result.ok:
                _ledger.mark_delivered(
                    _notif_claim,
                    message_id=str(result.message_id or ""),
                    surface=str(chat.platform or ""))
            elif getattr(result, "delivery_unknown", False) \
                    or getattr(result, "queued", False):
                # Wave 81/82: not a clean failure. The dispatch
                # may already be live (unknown) or sits in the
                # adapter's durable outbox for its one delivery
                # (queued) — leave the claim IN FLIGHT; marking
                # it failed opens the one failover and the
                # person gets a second copy. Park it named
                # (breaker): expiry escalates, never lease-
                # takeover blind resend.
                _ledger.mark_delivery_unknown(
                    _notif_claim,
                    error=str(result.error or ""),
                    queued=bool(getattr(result, "queued", False)
                                and not getattr(
                                    result, "delivery_unknown",
                                    False)))
                _log.info(
                    "gateway.send: %s for %s — claim unknown, "
                    "no failover until reconciliation",
                    "delivery unknown" if getattr(
                        result, "delivery_unknown", False)
                    else "queued in adapter outbox", chat.key)
            else:
                _ledger.mark_failed(
                    _notif_claim,
                    error=str(result.error or "send failed"))
        self._log_non_brain_send(chat, text, result, reply_to=reply_to,
                                 fresh=fresh, system=_system_send)
        self._notify_outbound_observers(
            platform, chat, text, buttons=buttons, result=result,
            system_notification=_is_notification_send,
            notification_class=notification_class)
        return result

    def _log_non_brain_send(self, chat, text, result, *, reply_to="",
                            fresh=False, system=False) -> None:
        """Non-brain sends (commands/games/system/proactive) land in
        the same history the brain reads; brain replies (fresh plain
        chat) are already persisted by the brain. Never raises."""
        try:
            if getattr(self, "db", None) is None or not result.ok:
                return
            if fresh and not system:
                return
            from ...memory.total_recall import log_outbound
            log_outbound(self.db, chat, text,
                         platform_message_id=str(
                             getattr(result, "message_id", "") or ""),
                         reply_to=reply_to,
                         settings=getattr(self, "memory_settings", None))
        except Exception as exc:  # noqa: BLE001
            record_failure("gateway.log_non_brain_send", exc)

    def send_file(
        self,
        platform: str,
        chat: ChatRef | str,
        path: str,
        *,
        caption: str = "",
        max_send_mb: float = 0.0,
        durable: bool | None = None,
        durable_kind: str = "media",
        kind: str = "",
        name: str = "",
        buttons: list[list[tuple[str, str]]] | None = None,
        origin_command: str | None = None,
        output_kind: str | None = None,
        output_meta: dict[str, Any] | None = None,
        view_once: bool = False,
        audience: str = "",
        send_id: str = "",
        priority: Any = None,
        _lane_bypass: bool = False,
    ) -> SendResult:
        """Send a file, auto-compressing when it would exceed ``max_send_mb``.

        Compression is best-effort: if it doesn't help (already-compressed
        formats, no ffmpeg for video), the original goes out — the caller
        can pre-check with the compress tool.

        Media over the platform's inline cap goes out as a document
        (``PlatformLimits.max_file_mb``), never as a failed inline
        attempt. A caption over the caption cap is chunked: first chunk
        as the caption, the rest as follow-up text. ``durable`` routes
        through the durable outbox like :meth:`send` (default: the
        gateway's ``durable_outbox`` flag).

        ``origin_command`` is the command this file answers; it reaches
        the adapter's ``send_media`` when declared, so the media's
        keyboard derives from the turn's command exactly like a text
        reply's. ``output_kind`` / ``output_meta`` reach it the same
        way, so a media-headed output earns its adaptive kind
        keyboard instead of going out bare.

        ``kind`` is the caller's declaration of what the file IS
        (``image`` / ``animation`` / ``video`` / ``audio`` / ``voice``
        / ``sticker``): a caller that knows its content is a picture
        or a GIF passes the kind and the file rides the platform's
        native path for it (a photo, an animation) instead of
        landing as a document attachment.  The default ``""`` keeps
        the historical document shape for genuine file sends; over
        the inline cap even a declared kind still downgrades to a
        document — that part is the platform's rule, not ours.
        ``name`` overrides the presented file name (the on-disk
        basename is the default); media callers pass a human name
        so a content-hash cache name never faces the user.
        ``buttons`` rides the media message on adapters that carry
        buttons on media sends, and is simply not offered where
        the adapter has no such verb.
        ``view_once`` (parity bundle #10) asks for the one-look
        form, and ``kind="video_note"`` for a round video note.
        Both are FORMS, not decorations: when the resolved kind
        cannot carry the form — the file resolved to a document
        over the inline cap, or view-once was asked of something
        that is not a photo/video — the send refuses with that
        reason instead of silently delivering a different shape
        than the caller asked for.

        ``audience="public"`` classifies the file as bound for a
        public surface: an image then leaves with the designed
        Peacethefirst brand mark burned into its corner (a derived
        copy is sent; the caller's file is never mutated).  The
        default "" is unclassified and sends unmarked — images made
        for the owner himself are personal and stay unmarked, and
        only a caller that knows the surface opts in.
        """
        if not _lane_bypass:
            _ref = chat if isinstance(chat, ChatRef) \
                else ChatRef.parse(str(chat))
            from .handler_containment import current_audience, \
                handler_audience

            _lane_frame = current_audience()

            def _lane_file():
                # The lane runs on another thread: carry the
                # audience frame across or containment is lost.
                if _lane_frame is None:
                    return self.send_file(
                        platform, _ref, path, caption=caption,
                        max_send_mb=max_send_mb, durable=durable,
                        durable_kind=durable_kind, kind=kind,
                        name=name, buttons=buttons,
                        origin_command=origin_command,
                        output_kind=output_kind,
                        output_meta=output_meta,
                        view_once=view_once, audience=audience,
                        _lane_bypass=True)
                with handler_audience(_lane_frame):
                    return self.send_file(
                        platform, _ref, path, caption=caption,
                        max_send_mb=max_send_mb, durable=durable,
                        durable_kind=durable_kind, kind=kind,
                        name=name, buttons=buttons,
                        origin_command=origin_command,
                        output_kind=output_kind,
                        output_meta=output_meta,
                        view_once=view_once, audience=audience,
                        _lane_bypass=True)

            _future = self._submit_outbox_lane(
                _ref, _lane_file,
                send_id=send_id, priority=priority)
            if _future is not None:
                return _future.result()
        chat = chat if isinstance(chat, ChatRef) else ChatRef.parse(str(chat))
        _frame, _route = self._contained_route(chat)
        if _route in ("private", "contained"):
            from .handler_containment import (containment_bypass,
                                              record_containment)

            record_containment(_route, kind=_frame.kind)
            actor = str(_frame.actor_id or "")
            if actor:
                dm = ChatRef(platform=chat.platform,
                             chat_id=actor, kind=ChatKind.DM)
                with containment_bypass():
                    return self.send_file(
                        chat.platform, dm, path, caption=caption,
                        max_send_mb=max_send_mb, durable=durable,
                        durable_kind=durable_kind, kind=kind,
                        name=name, buttons=buttons,
                        origin_command=origin_command,
                        output_kind=output_kind,
                        output_meta=output_meta,
                        view_once=view_once, audience=audience,
                        _lane_bypass=True)
            return SendResult(
                ok=False, platform=platform,
                error="personal file contained: no private route "
                      "to the actor (file not posted publicly)")
        adapter = self._adapter_for(chat.platform)
        if adapter is None:
            return _no_adapter_result(platform)
        target = path
        if max_send_mb > 0:
            try:
                from ...tools.compress import compress_file

                size_mb = os.path.getsize(path) / (1024 * 1024)
                if size_mb > max_send_mb:
                    report = compress_file(path)
                    if report.get("ok") and report.get("new_bytes", 0) < report.get("original_bytes", 0):
                        target = str(report["path"])
                        _log.info("send_file: compressed %s -> %s (ratio %s)",
                                  path, target, report.get("ratio"))
            except Exception as exc:  # noqa: BLE001 - never block the send on compression
                _log.debug("send_file compression failed: %s", exc)
        if audience == "public" and str(kind or "") in ("image", "photo"):
            try:
                from pathlib import Path

                from .brandmark import burn_brand_mark

                src = Path(target)
                marked = src.with_name(
                    f"{src.stem}.brandmarked{src.suffix}")
                marked.write_bytes(burn_brand_mark(src.read_bytes()))
                target = str(marked)
                _log.info("send_file: brand mark burned for public "
                          "send: %s", target)
            except Exception as exc:  # noqa: BLE001 - never block the send on the mark
                _log.warning("send_file brand mark failed: %s", exc)
        limits = for_platform(chat.platform)
        try:
            size_bytes = os.path.getsize(target)
        except OSError:
            size_bytes = 0
        requested_kind = str(kind or "file")
        kind = media_kind_for(size_bytes, requested_kind, limits)
        if view_once and kind not in ("image", "photo", "video"):
            return SendResult(
                ok=False, platform=platform,
                error="view-once needs a photo or video — this file "
                      f"resolves to {kind} (over the inline cap or "
                      "not visual media), so it was not sent")
        if requested_kind == "video_note" and kind != "video_note":
            return SendResult(
                ok=False, platform=platform,
                error="this file is too large to send as a video "
                      "note — it exceeds the platform's inline cap, "
                      "so it was not sent as a plain document instead")
        caption_width = utf16_len if limits.utf16_lengths else len
        caption_chunks = split_caption(caption, max_caption=limits.max_caption,
                                       width=caption_width) \
            if caption and limits.max_caption > 0 \
            and caption_width(caption) > limits.max_caption \
            else [caption]
        caption_first = caption_chunks[0]
        caption_rest = caption_chunks[1:]
        # Formatting F7: a caption that fits ONE chunk goes through
        # the same presentation layer as text (to_telegram for the
        # Telegram family) and rides with its explicit parse mode —
        # matching send()'s behavior, including the adapters'
        # plain-text retry on an entity rejection.  A caption the
        # presentation would push past the caption cap, or one that
        # already needed several raw chunks, keeps the pre-F7 raw
        # path untouched: chunking formatted text mid-tag would
        # corrupt it, and a plain caption is unchanged either way.
        caption_parse_mode = ""
        if caption_first and not caption_rest:
            presented, mode = _present_outbound(
                chat.platform, caption_first, "",
                mark_commands=bool(origin_command
                                   or output_kind is not None
                                   or buttons))
            if mode and (limits.max_caption <= 0
                         or caption_width(presented) <= limits.max_caption):
                caption_first, caption_parse_mode = presented, mode
        media = MediaRef(path=target, mime="", kind=kind,
                         name=str(name or "")
                         or os.path.basename(target),
                         view_once=bool(view_once))
        use_durable = durable if durable is not None else self.durable_outbox
        if use_durable and self.outbox is not None:
            group_id = new_id("send")
            with self._lock_for(chat):
                receipt = self.outbox.submit_receipt(
                    platform=platform, chat=chat, kind="chat_send_file",
                    durable_kind=durable_kind, group_id=group_id,
                    media={"path": target, "mime": "", "kind": kind,
                           "name": str(name or "")
                           or os.path.basename(target),
                           "caption": caption_first,
                           "caption_parse_mode": caption_parse_mode,
                           "buttons": buttons,
                           "view_once": bool(view_once)},
                    caption_rest=caption_rest,
                )
                job_id = str(receipt["job_id"])
                if receipt.get("replayed"):
                    return _stored_send_result(
                        platform, receipt, replayed=True)
                if not self.durable_drain_sync:
                    return SendResult(
                        ok=False, platform=platform,
                        message_id=job_id,
                        error="queued for delivery on reconnect "
                              "(durable outbox row)",
                        verdict=SendVerdict.QUEUED.value,
                        suppressed_reason=SendVerdict.QUEUED.value,
                        queued=True)
                return self._collect_durable(platform, chat, [job_id])

        def _do() -> SendResult:
            result, _attempts = self._send_one_media(
                adapter, chat, media, caption=caption_first,
                caption_parse_mode=caption_parse_mode,
                buttons=buttons, origin_command=origin_command,
                output_kind=output_kind, output_meta=output_meta)
            if not result.ok:
                return result
            for index, piece in enumerate(caption_rest):
                piece_result = self._send_direct(
                    platform, chat, piece, ordered=False)
                if not piece_result.ok:
                    # B1: media landed — degraded-ok, never a
                    # whole-send failure inviting a resend.
                    # Name the dropped remainder amount: the
                    # failed piece plus every piece after it.
                    remaining = caption_rest[index:]
                    return _caption_degraded(
                        result, piece_result.error,
                        dropped_chars=sum(
                            len(item) for item in remaining),
                        dropped_pieces=len(remaining))
            return result

        with self._lock_for(chat):
            return _do()

    def broadcast(
        self,
        platform: str,
        chats: list[ChatRef | str],
        text: str,
        *,
        buttons: list[list[tuple[str, str]]] | None = None,
        parse_mode: str = "",
        pace_seconds: float = 1.0,
        stop_on: int = 3,
        system_notification: bool = False,
        notification_event_id: str = "",
        notification_class: str = "",
    ) -> dict[str, object]:
        """One message to many chats, with per-chat failure isolation.

        Broadcasts are where accounts get rate-limited into oblivion:
        ``pace_seconds`` spaces the sends (Telegram groups: 20 msg/min —
        keep it ≥3.0 there), and after ``stop_on`` consecutive failures the
        broadcast aborts rather than hammering a dead adapter. Each chat
        is its own result — one dead chat never kills the rest.

        Exactly-once (wave 17): the same Telegram-family chat listed
        on two surfaces (bot + userbot views of one group) is ONE
        destination — later surface copies are dropped before any
        send, and ``system_notification`` broadcasts additionally
        claim their outbound fingerprint per chat in the ledger.

        Returns ``{"sent", "failed", "aborted", "results"}``.
        """
        _seen_destinations: set[tuple[str, str]] = set()
        _unique_chats: list[ChatRef | str] = []
        for _chat in chats or []:
            _ref = _chat if isinstance(_chat, ChatRef) \
                else ChatRef.parse(str(_chat))
            _family = str(_ref.platform or "").split("-")[0]
            _dest = (_family, str(_ref.chat_id or ""))
            if _dest in _seen_destinations:
                _log.info("gateway.broadcast: dropping duplicate "
                          "surface copy for %s", _ref.key)
                continue
            _seen_destinations.add(_dest)
            _unique_chats.append(_chat)
        chats = _unique_chats
        results: list[dict[str, object]] = []
        sent = failed = suppressed = unresolved = 0
        aborted = False
        consecutive_failures = 0
        # stop_on is an abort contract: a parallel fan-out has
        # already sent everything before the first failure lands,
        # so it can never abort — pace-0 broadcasts with stop_on
        # set run the sequential abort path below (wave-36 queue).
        if pace_seconds <= 0 and len(chats or []) > 1 and not stop_on:
            # No pacing requested: fan out on the outbox lanes —
            # every chat in parallel, per-chat FIFO preserved.
            # (Paced broadcasts stay sequential: the pace IS the
            # platform rate-limit courtesy.)
            pending = []
            for chat in chats or []:
                ref = chat if isinstance(chat, ChatRef) \
                    else ChatRef.parse(str(chat))
                pending.append((ref, self.send_async(
                    platform, ref, text, buttons=buttons,
                    parse_mode=parse_mode, system=True,
                    system_notification=system_notification,
                    notification_event_id=notification_event_id,
                    notification_class=notification_class)))
            for ref, future in pending:
                try:
                    result = future.result()
                except Exception as exc:  # noqa: BLE001
                    result = SendResult(
                        ok=False, platform=platform,
                        error=f"{type(exc).__name__}: {exc}")
                _bucket = _send_verdict_bucket(result)
                results.append({
                    "chat": ref.key, "ok": result.ok,
                    "verdict": str(getattr(result, "verdict", "")
                                   or ""),
                    "bucket": _bucket,
                    "error": result.error or ""})
                if _bucket == "sent":
                    sent += 1
                elif _bucket == "suppressed":
                    suppressed += 1
                elif _bucket == "unresolved":
                    unresolved += 1
                else:
                    failed += 1
            self._bump("broadcast_sends", sent)
            return {"sent": sent, "failed": failed,
                    "suppressed": suppressed,
                    "unresolved": unresolved,
                    "aborted": False, "results": results}
        for chat in chats or []:
            if consecutive_failures >= stop_on:
                aborted = True
                _log.warning("broadcast aborted after %d consecutive failures",
                             consecutive_failures)
                break
            try:
                result = self.send(
                    platform, chat, text, buttons=buttons,
                    parse_mode=parse_mode, system=True,
                    system_notification=system_notification,
                    notification_event_id=notification_event_id,
                    notification_class=notification_class)
            except Exception as exc:  # noqa: BLE001 - one chat, not all
                result = SendResult(ok=False, platform=platform,
                                    error=f"{type(exc).__name__}: {exc}")
            ref = chat if isinstance(chat, ChatRef) else ChatRef.parse(str(chat))
            _bucket = _send_verdict_bucket(result)
            results.append({
                "chat": ref.key, "ok": result.ok,
                "verdict": str(getattr(result, "verdict", "") or ""),
                "bucket": _bucket,
                "error": result.error or ""})
            if _bucket == "sent":
                sent += 1
                consecutive_failures = 0
            elif _bucket == "suppressed":
                suppressed += 1
                consecutive_failures = 0
            elif _bucket == "unresolved":
                unresolved += 1
                consecutive_failures = 0
            else:
                failed += 1
                consecutive_failures += 1
            if pace_seconds > 0:
                time.sleep(pace_seconds)
        self._bump("broadcast_sends", sent)
        return {"sent": sent, "failed": failed,
                "suppressed": suppressed, "unresolved": unresolved,
                "aborted": aborted, "results": results}

    def typing(self, platform: str, chat: ChatRef | str, seconds: float = 3.0,
             action: str = "typing") -> bool:
        chat = chat if isinstance(chat, ChatRef) else ChatRef.parse(str(chat))
        adapter = self._adapter_for(chat.platform)
        if adapter is None or self.dry_run:
            return False
        try:
            return adapter.typing(chat, seconds, action=action)
        except Exception as exc:  # noqa: BLE001 - typing is cosmetic
            _log.debug("typing failed on %s: %s", platform, exc)
            return False

    def react(self, platform: str, chat: ChatRef | str, message_id: str,
              emoji: str, key: dict[str, Any] | None = None
              ) -> SendResult:
        """Place a reaction on one message through the origin adapter.

        The passthrough the conversational runtime was missing:
        the adapters (both WhatsApp bridges, both Telegram paths)
        implement ``react``; before this the gateway exposed
        ``typing`` but no reaction verb, so a caller had to hold an
        adapter directly. An adapter without the verb inherits the
        base class's honest refusal, which is what comes back —
        never a fake success.  *key* (gapfix166) is the message's
        full original key when the caller holds it (the WhatsApp
        acknowledge path passes the inbound message's wa_key) —
        it rides through only to an adapter whose react accepts
        it; an older three-arg react gets the plain call, so no
        platform's react breaks on the new parameter."""
        chat = chat if isinstance(chat, ChatRef) else ChatRef.parse(str(chat))
        adapter = self._adapter_for(chat.platform)
        if adapter is None:
            return SendResult(ok=False, platform=platform,
                              error="no adapter for this platform")
        if self.dry_run:
            return SendResult(ok=False, platform=platform,
                              error="dry run")
        try:
            if key is not None:
                try:
                    return adapter.react(chat, str(message_id or ""),
                                         str(emoji or ""), key=key)
                except TypeError:
                    pass
            return adapter.react(chat, str(message_id or ""),
                                 str(emoji or ""))
        except Exception as exc:  # noqa: BLE001 - a receipt never breaks intake
            return SendResult(ok=False, platform=platform,
                              error=f"{type(exc).__name__}: {exc}")

    def mark_read(self, platform: str, chat: ChatRef | str) -> bool:
        """Fire the adapter's read-receipt verb for one chat, where
        the adapter carries one (WhatsApp, Telegram MTProto). The
        Bot API has no such verb and the base adapter doesn't
        define it — those platforms honestly return False. Adapter
        return shapes differ (a bool on WhatsApp, a verdict dict
        on MTProto); both normalize here."""
        chat = chat if isinstance(chat, ChatRef) else ChatRef.parse(str(chat))
        adapter = self._adapter_for(chat.platform)
        if adapter is None or self.dry_run:
            return False
        fn = getattr(adapter, "mark_read", None)
        if not callable(fn):
            return False
        try:
            verdict = fn(chat)
        except Exception as exc:  # noqa: BLE001 - a receipt never breaks intake
            _log.debug("mark_read failed on %s: %s", platform, exc)
            return False
        if isinstance(verdict, dict):
            return bool(verdict.get("ok"))
        return bool(verdict)

    def history(self, platform: str, chat: ChatRef | str, limit: int = 20) -> list[ChatMessage]:
        chat = chat if isinstance(chat, ChatRef) else ChatRef.parse(str(chat))
        adapter = self._adapter_for(chat.platform)
        if adapter is None:
            return []
        try:
            return adapter.history(chat, limit=limit)
        except Exception as exc:  # noqa: BLE001
            _log.debug("history failed on %s: %s", platform, exc)
            return []

    def media_for(self, message: ChatMessage) -> list[str]:
        """Local paths of this message's media, ready for the tool layer."""
        return [m.path for m in message.media if m.path]


def parse_chat_keys(raw: str, *, platform: str = "") -> set[str]:
    """Parse a config string like 'telegram:123, discord:456' or '123,456'.

    A bare id (no colon) is kept as-is when no ``platform`` is given —
    callers that compare against a bare chat id (``is_owner_chat``) use
    it, and it is never silently dropped: a configured owner id must
    not vanish because the owner wrote it without a platform prefix.
    """
    keys: set[str] = set()
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            p, _, cid = part.partition(":")
            keys.add(f"{p.strip()}:{cid.strip()}")
        elif platform:
            keys.add(f"{platform}:{part}")
        else:
            keys.add(part)
    return keys


@dataclass
class OwnerTarget:
    """One resolved owner destination: platform + chat id to attempt.

    ``source`` is the raw config entry this came from; ``note`` says how
    the platform was chosen (``explicit``, ``alias``,
    ``chat-registry``, ``id-shape`` or ``console-fallback``) so the
    delivery log can show *why* a target was tried.
    """
    platform: str
    chat_id: str
    source: str = ""
    note: str = ""


def _running_platforms(status: dict[str, Any] | None) -> set[str]:
    out: set[str] = set()
    for name, info in (status or {}).items():
        if not name or str(name).startswith("_"):
            continue
        if isinstance(info, dict) and info.get("running_in_session"):
            out.add(str(name))
    return out


def _looks_like_phone(value: str) -> bool:
    v = value.strip().replace(" ", "")
    return v.startswith("+") and v[1:].isdigit() and len(v) >= 8


def _looks_numeric_id(value: str) -> bool:
    v = value.strip()
    return v.lstrip("-").isdigit() and len(v.lstrip("-")) >= 3


def _family(name: str) -> str:
    return str(name).strip().lower().split("-")[0]


def resolve_owner_targets(
    raw: str,
    *,
    status: dict[str, Any] | None,
    registry_lookup: Callable[[str], list[str]] | None = None,
) -> list[OwnerTarget]:
    """Turn ``partner.owner_chats`` into an ordered delivery-attempt list.

    The audit root cause: ``NM_PARTNER_OWNER_CHATS`` is documented (see
    ``docs/TERMUX_ENV_TEMPLATE.txt``) as *"your numeric Telegram ID"* — a
    bare ID with no ``platform:`` prefix.  The old notifier only parsed
    ``platform:id`` entries and silently skipped bare ones, so ``_deliver``
    returned 0 and every proactive send was stored ``"failed"`` even with
    a live gateway.  This resolver closes that gap, systematically:

    * ``platform:id`` entries are kept as-is; when the named platform is
      unknown to the gateway but a same-family one is known (``telegram``
      vs ``telegram-bot``), it is aliased — and the alias is noted on the
      target so the delivery log stays honest.
    * bare IDs are resolved against the chat registry first (data, not
      guesses: the platform the registry has seen that chat id on), then
      by ID shape against *running* platforms — numeric IDs go to the
      telegram family / discord, ``+``-prefixed numbers to
      whatsapp/sms.  Numeric IDs are never offered to phone-number
      platforms (a Telegram user id must not become an SMS recipient).
    * when nothing resolves and the local console is running, one
      last-resort ``local:console`` target keeps the alert visible on the
      owner's terminal instead of silently lost.

    ``status`` is ``gateway.status()``; ``registry_lookup`` maps a chat id
    to the platforms the chat registry knows it on (owner rows first).
    The returned order is the attempt order — the fallback chain.
    Never raises.
    """
    targets: list[OwnerTarget] = []
    try:
        running = _running_platforms(status)
        known = {str(n) for n in (status or {}) if n and not str(n).startswith("_")}
        for part in (raw or "").split(","):
            entry = part.strip()
            if not entry:
                continue
            if ":" in entry:
                plat_raw, _, cid = entry.partition(":")
                plat = plat_raw.strip().lower()
                cid = cid.strip()
                if not (plat and cid):
                    continue
                if plat in known:
                    targets.append(OwnerTarget(plat, cid, source=entry,
                                              note="explicit"))
                else:
                    # Same-family alias: prefer a RUNNING platform
                    # (telegram -> telegram-bot), else any known one.
                    chosen = next(
                        (n for n in sorted(known)
                         if _family(n) == _family(plat) and n in running),
                        "",
                    ) or next(
                        (n for n in sorted(known)
                         if _family(n) == _family(plat) and n != plat),
                        "",
                    )
                    if chosen:
                        targets.append(OwnerTarget(
                            chosen, cid, source=entry,
                            note=f"alias {plat}->{chosen}"))
                    else:
                        targets.append(OwnerTarget(
                            plat, cid, source=entry,
                            note="platform not known to gateway"))
                continue
            # ── bare entry (no platform prefix) ──
            resolved: list[str] = []
            if registry_lookup is not None:
                try:
                    resolved = [p for p in (registry_lookup(entry) or [])
                                if p]
                except Exception as exc:  # noqa: BLE001 - registry is best-effort
                    record_failure('gateway.resolve_owner_targets', exc)
                    resolved = []
            if resolved:
                for plat in resolved:
                    targets.append(OwnerTarget(
                        plat.strip().lower(), entry, source=entry,
                        note="chat-registry"))
            elif _looks_like_phone(entry):
                for plat in ("whatsapp", "sms"):
                    if plat in running:
                        targets.append(OwnerTarget(
                            plat, entry, source=entry,
                            note="id-shape: phone number"))
            elif _looks_numeric_id(entry):
                for plat in ("telegram-bot", "telegram", "discord"):
                    if plat in running:
                        targets.append(OwnerTarget(
                            plat, entry, source=entry,
                            note="id-shape: numeric chat id"))
            else:
                targets.append(OwnerTarget(
                    "", entry, source=entry,
                    note="could not resolve to a platform"))
        # dedupe, order-preserving
        seen: set[tuple[str, str]] = set()
        unique: list[OwnerTarget] = []
        for t in targets:
            key = (t.platform, t.chat_id)
            if key in seen:
                continue
            seen.add(key)
            unique.append(t)
        targets = unique
        if not targets and "local" in running:
            targets.append(OwnerTarget(
                "local", "console", source="",
                note="console-fallback: no owner channel resolved"))
        return targets
    except Exception as exc:  # noqa: BLE001 - resolution must never break delivery
        record_failure('gateway.resolve_owner_targets#2', exc)
        return targets
