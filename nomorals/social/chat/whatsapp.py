"""WhatsApp adapter — Python client for the WhatsApp bridge.

WhatsApp has no friendly official API for a personal account (the Cloud API
is business-oriented and cannot do the userbot-style companionship), so this
system talks to the *bridge* — a per-account process that holds the
WhatsApp Web session (pairing-code/QR login, media, presence) and speaks a
JSON-lines protocol over localhost TCP. Two engines implement that one
protocol: the Go program (``bridge/bin/whatsapp-bridge-*``, whatsmeow —
the default, one self-contained file, nothing to install) and the
Node/Baileys bridge (``bridge/whatsapp-bridge.mjs``) as the second rung.

Protocol (one JSON object per line):

  bridge -> python
    {"type":"status","state":"open|closed","user":"<jid>","lid":"<lid>@lid"}
    # "lid" is the account's own LID on LID-migrated accounts (""
    # or absent when the account has none) — the self-chat may
    # live under it instead of the phone JID in "user".
    {"type":"qr","data":"<qr string>"}
    {"type":"message","id":"<wa message id>","chat":{"id","kind","title"},
     "from":{"id","name"},"text":"...",
     "media":[{"path","mime","kind"}],"reply_to":"","mentioned":false,"ts":<ms>}
    # when the message REPLY-quotes an earlier one, the bridges
    # also carry the quoted message's own text and media —
    # downloaded at inbound, the only moment the bytes are
    # reachable: "quoted_text":"..." and
    # "quoted_media":[{"path","mime","kind"}].  Without them a
    # reply-media command (/sticker on a replied photo) can see
    # THAT a message was quoted but never WHAT was quoted.
    # when the message IS a location share (a static pin, a
    # venue, or one update of a live share), message and
    # own_message events also carry
    # "location":{"lat":<deg>,"lon":<deg>,"live":<bool>} — plus
    # "name"/"address" (a venue pin) and "accuracy" (metres)
    # ONLY when the sender's message itself carried them:
    # absent fields stay absent, never zero-filled.  The
    # adapter stamps it as meta["location"], the shape the
    # runtime's inbound-location seam (M6/M9) reads.
    # a chat whose id ends in "@newsletter" is a CHANNEL (kind
    # "channel"); "@g.us" is a group.  The adapter derives the
    # kind from the JID (see _kind_for_jid), so a bridge build
    # that still calls newsletter traffic "dm" cannot get a
    # channel post conversed with — channels stay silent and are
    # only noted into the channel registry (§16/P4).
    {"type":"receipt","chat":"<jid>","ids":["<msg id>",...],"kind":"delivered|read"}
    {"type":"lid_mapping","lid":"<lid>@lid","pn":"<digits>@s.whatsapp.net"}
    # Baileys lid-mapping.update, closed shape: the gateway
    # coordinator attests it into both identity stores.
    # A message carrying a contact card also carries
    # "contact":{"name","phone"} (TEL extracted bridge-side,
    # raw vCard never on the wire) and from.alt (the
    # sender's LID <-> phone-JID other form).
    {"id":"<req>","ok":true,"error":""}          # response to a command
    # send/send_media responses also carry "message_id": the real
    # WhatsApp message id (the receipt key space) — "id" alone is the
    # request id and identifies nothing on WhatsApp's side.

  python -> bridge
    {"id":"<req>","cmd":"send","chat":"<jid>","text":"...","reply_to":""}
    {"id":"<req>","cmd":"send_media","chat":"<jid>","path":"...","caption":"...","ptt":false}
    {"id":"<req>","cmd":"typing","chat":"<jid>","seconds":3,"presence":"composing|recording"}
    {"id":"<req>","cmd":"history","chat":"<jid>","limit":20}
    {"id":"<req>","cmd":"read","chat":"<jid>"}            # best-effort receipts
    {"id":"<req>","cmd":"presence","state":"available|unavailable"}   # account presence (§15)
    {"id":"<req>","cmd":"status_view","message_id":"<msg id>","from":"<poster jid>"}  # view one status (§15)
    {"id":"<req>","cmd":"status_react","message_id":"<msg id>","from":"<poster jid>","emoji":"<emoji>"}  # react to one status (§15)
    {"id":"<req>","cmd":"reject_call","call_id":"<call id>","from":"<caller jid>"}  # reject one ringing call
    # "id" is ONLY the request correlation id — _send_cmd writes
    # it last, over whatever the caller put there.  A command's
    # TARGET therefore never travels in "id": a message target
    # rides "message_id", a call target rides "call_id".  (The
    # status family once sent its target in "id"; every view and
    # reaction was aimed at the random request id instead, and
    # both bridges answered ok — pinned on the real wire by
    # tests/test_truthbuild_wire.py.)
    {"id":"<req>","cmd":"chats","limit":30}               # best-effort listing
    {"id":"<req>","cmd":"status"}
    # group/community depth (bridge read-only set):
    {"id":"<req>","cmd":"group_list"}                   # all groups: id/subject/size/isCommunity
    {"id":"<req>","cmd":"group_info","chat":"<@g.us>"}  # metadata + admins + invite link (if permitted)
    {"id":"<req>","cmd":"group_participants","chat":"<@g.us>"}  # roster with admin roles
    {"id":"<req>","cmd":"community_list"}              # communities + their linked groups
    {"id":"<req>","cmd":"channel_info","chat":"<@newsletter>"}  # channel name/description + follower count (newsletter metadata)

Offline resilience: when the bridge is down, ``send``/``send_media`` queue
to a persistent outbox (``data/chat/outbox/whatsapp.jsonl``) and flush FIFO
on reconnect — a bridge restart no longer eats composed replies.

The bridge owns the credential state (``.creds/`` directory); this client
stores nothing. Commands the bridge doesn't implement answer ok:false and
the adapter degrades gracefully (``mark_read``/``chats`` return False/[]).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import random as _random
import secrets
import socket
import threading
import time
import uuid
from typing import Any

from ...core.limits import register_cap
from ...core.logging_setup import get_logger, scrub_secrets
from .baileys_guard import BURST_MAX, BURST_WINDOW_S, BaileysPacer, WarningDetector
from .base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    IncomingHandler,
    MediaRef,
    SendResult,
    catalog_product_shape_error,
    contact_shape_error,
    label_assoc_shape_error,
    label_edit_shape_error,
    location_shape_error,
    search_shape_error,
    status_audience_shape_error,
)
from .button_pagination import (
    button_nav_form_from_env,
    button_nav_from_env,
    button_overflow_from_env,
    button_page_size_from_env,
    clamp_page_size,
    continued_body,
    flatten_buttons,
    list_unverified_threshold_from_env,
    parse_nav_data,
    parse_plain_nav,
    parse_plain_page_word,
    plain_nav_window_s_from_env,
    plan_pages,
    scrub_nav_tokens,
    strip_nav_buttons,
)
from .failures import record_failure
from .live_edit import LiveEditQueue
from .platform_limits import for_platform

__all__ = ["WhatsAppAdapter", "Outbox", "GROUP_CAPABILITIES"]

_log = get_logger(__name__)

#: Group/community capabilities exposed over the bridge JSON-lines protocol
#: (the bridge program's read-only group set). One source of truth: the
#: WhatsApp-native menu (control.whatsapp_menu) renders its
#: "groups & communities" section from this table, and the adapter methods
#: below implement it. ``(key, plain_words, what_it_does)``.
GROUP_CAPABILITIES: tuple[tuple[str, str, str], ...] = (
    ("groups", "list my groups",
     "every group: name, member count, community or not"),
    ("group info", "info on a group by name",
     "subject, description, admins, settings, invite link"),
    ("group members", "who is in a group by name",
     "the member roster with admin roles"),
    ("communities", "list my communities",
     "communities and their linked groups"),
    # ── administration (owner-confirmed; denied to outsiders) ──
    ("group create", "create a group called <name>",
     "new WhatsApp group, optional initial members"),
    ("group members update", "add/remove/promote/demote <user> in <group>",
     "member management with per-user results"),
    ("group rename", "rename <group> to <name>",
     "change the group subject"),
    ("group description", "set the description of <group>",
     "change the group description"),
    ("group picture", "set <group>'s picture to <image>",
     "change the group picture"),
    ("group settings", "lock <group> / open <group> to admins only",
     "announce-only and admin-only-settings toggles"),
    ("group leave", "leave <group>",
     "exit a group"),
    ("group invite", "new invite link for <group>",
     "revoke and reissue the invite link"),
    ("community create", "create a community called <name>",
     "new WhatsApp community"),
    ("community broadcast", "announce <text> to <community>",
     "post to the community announcement group"),
    ("community link", "link <group> into <community>",
     "attach a subgroup to a community"),
    ("channel create", "create a channel called <name>",
     "new WhatsApp channel (newsletter)"),
    ("channel post", "post <text> to <channel>",
     "publish to a channel"),
)

#: How many unsent messages the outbox holds (oldest dropped past this).
#: Registered cap (slice 25 — an infix ``*_MAX_*`` name the AST scan
#: misses); 0 = the outbox grows without bound (no oldest-drop).
OUTBOX_MAX_ENTRIES = register_cap(
    "NM_SOCIAL_WHATSAPP_OUTBOX_MAX_ENTRIES", 200, area="social",
    what="most unsent messages the WhatsApp outbox holds (0 = unlimited)",
)
#: Entries older than this are dropped on flush, never delivered. A
#: queued entry is a reply to a moment — a bridge flap or a restart —
#: and past a few minutes the moment is gone: replaying it at the
#: next attach presents a stale send as a fresh one (the 2026-11-04
#: boot flood: a full command catalog landing in the owner's
#: self-chat at startup). Five minutes covers reconnect backoff
#: (capped at 60s) and a bridge-supervisor restart with room to
#: spare; anything older is aged out and journaled, not sent.
OUTBOX_TTL_S = 300.0
#: Inbound messages older than this on arrival are replays, not live
#: turns: WhatsApp delivers everything composed while a linked
#: device was offline the moment the bridge (re)connects, and a
#: history sync can re-surface older messages still. The adapter
#: still delivers them (persistence, the antidelete cache and the
#: journals must see them) but stamps ``meta["stale_replay"]`` —
#: the runtime observes them and never answers or executes them, so
#: a /help typed during a restart cannot detonate as a boot flood.
STALE_INBOUND_S = 180.0
#: Consecutive button-carrying sends the bridge reports as
#: "interactive" with NO button tap coming back before the
#: account's form preference flips to "list" on its own. The
#: bridge's "interactive" only means WhatsApp accepted the send —
#: a client that silently renders it as bare text produces no
#: error and no tap, so without this count the journal would say
#: "interactive" forever while the owner sees no buttons. A tap
#: (any button, on any send) resets the count and proves the
#: form; a "text" reply still flips immediately, as before.
BUTTONS_UNVERIFIED_THRESHOLD = 3
#: The list form's own evidence leash (button pagination,
#: 2026-12-11): consecutive list-form sends with NO tap coming
#: back before the preference flips to "text" — the whole
#: keyboard then rides as copyable text lines, the one form
#: every client renders. Longer than the native leash (wide
#: keyboards like the 44-button shop are legitimately tapped
#: rarely) and user-configurable through
#: NM_WA_LIST_UNVERIFIED_THRESHOLD (see button_pagination);
#: NM_WA_BUTTON_PAGE_TTL_HOURS and NM_WA_BUTTON_PAGE_SESSIONS
#: bound the next/back page sessions the same way (a session
#: is one paged menu per chat): hours a session stays walkable
#: (default 24, 0 = never expires) and how many sessions the
#: store keeps (default 0 = unlimited — any limit here must be
#: the owner's choice, never a hidden cap).
ENV_BUTTON_PAGE_TTL_HOURS = "NM_WA_BUTTON_PAGE_TTL_HOURS"
ENV_BUTTON_PAGE_SESSIONS = "NM_WA_BUTTON_PAGE_SESSIONS"
DEFAULT_BUTTON_PAGE_TTL_HOURS = 24
DEFAULT_BUTTON_PAGE_SESSIONS = 0
#: this constant is only the default the env helper falls
#: back to.
BUTTONS_LIST_UNVERIFIED_THRESHOLD = 10


def _jittered_backoff(base: float, attempt: int, *, cap: float = 60.0,
                      rng: Any = None) -> float:
    """Exponential backoff with full-ish jitter for reconnect loops.

    Deterministic when ``rng`` is an injected ``random.Random`` (tests);
    uses the module random otherwise.
    """
    rng = rng or _random
    delay = min(base * (2.0 ** max(0, attempt - 1)), cap)
    return max(0.5, delay * rng.uniform(0.7, 1.3))


#: Error text for a send whose command reached the bridge but whose
#: ack never came back (the flap ate it). Worded to fall in NEITHER
#: the transient nor the terminal substring table of
#: :mod:`nomorals.social.chat.send_retry`: upper layers must not file
#: it as a clean retry (that is how one reply became five copies in a
#: real group, 2026-11-04) nor as a clean failure — the truth is
#: "unknown", and the only safe handling is to not send it again.
UNCONFIRMED_SEND_ERROR = (
    "bridge ack unconfirmed after dispatch — held, not re-sent "
    "(a duplicate is worse than a held send)")

#: Bridge commands that PUT a message on WhatsApp and are therefore
#: wrapped by the Baileys safety guard (see _send_cmd_guarded). Reads,
#: edits, typing, history, search, group admin, presence and call
#: control are not message sends and pass through unwrapped.
_GUARD_SEND_CMDS = frozenset({
    "send", "send_media", "send_poll", "send_location", "send_contact",
    "forward", "react", "status_react", "status_send",
    "group_status_send",
    # Wave 68: authored list/buttons/flow are message sends too —
    # guard, own-echo mark and sent-id registration like every
    # other send verb (they used to ride _admin_cmd unguarded
    # under verbs neither bridge even implemented).
    "send_list", "send_buttons", "send_flow", "richmsg",
})

#: Body of the follow-up text message that carries a media send's
#: keyboard when the producer wrote no caption to ride with it
#: (see WhatsAppAdapter.send_media): a bare pointer — the message
#: exists for its buttons, which are the content.
_MEDIA_KEYBOARD_BODY = "👇"


def _canonical_jid(jid: Any, kind: str = "") -> str:
    """One chat identity across its honest addressing forms
    (wave 81 breaker A): bare phone, ``@c.us``,
    ``@s.whatsapp.net`` and device suffixes (``:12``) are the
    SAME DM, so every per-chat key (page session, nav lane,
    tap proof, echo/redelivery scope, unconfirmed guard,
    outbox dedupe) canonicalises through here.  Namespaces
    never merge: ``@g.us`` / ``@newsletter`` / ``@broadcast``
    / ``@lid`` keep their domain, so a group or LID whose user
    part equals a DM's phone digits is a different chat, and
    a LID user part is never read as a phone number.  A bare
    id takes its namespace from ``kind`` (group/channel),
    defaulting to the phone DM form ``_jid`` mints."""
    raw = str(jid or "").strip()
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


class Outbox:
    """Persistent send queue for bridge outages.

    When the WhatsApp bridge is down, sends land here (JSON-lines, one
    file) instead of dying. The adapter flushes FIFO on reconnect; entries
    past ``OUTBOX_TTL_S`` are dropped, not delivered stale. Bounded at
    ``OUTBOX_MAX_ENTRIES`` — the queue is a resilience buffer, not an
    unbounded log.
    """

    def __init__(self, path: str, *, max_entries: int = OUTBOX_MAX_ENTRIES,
                 ttl_s: float = OUTBOX_TTL_S) -> None:
        self.path = path
        # A 0 max is an unbounded queue (slice 25): max(1, 0) would
        # silently shrink it to one entry.
        self.max_entries = int(max_entries) if int(max_entries) > 0 else 0
        self.ttl_s = float(ttl_s)
        self._lock = threading.Lock()

    def _read_all(self) -> list[dict[str, Any]]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh if line.strip()]
        except FileNotFoundError:
            return []
        except Exception as exc:  # noqa: BLE001 - corrupt queue: start over
            _log.warning("whatsapp outbox unreadable (%s) — starting fresh", exc)
            return []

    def _write_all(self, entries: list[dict[str, Any]]) -> bool:
        tmp = f"{self.path}.tmp.{os.getpid()}.{threading.get_ident()}"
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                for entry in entries:
                    fh.write(json.dumps(entry, separators=(",", ":")) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            return True
        except Exception as exc:  # noqa: BLE001 - outbox is best-effort
            _log.debug("whatsapp outbox write failed: %s", exc)
            return False

    def pending(self) -> list[dict[str, Any]]:
        """Entries not yet delivered (oldest first). Never raises."""
        with self._lock:
            return self._read_all()

    def pending_count(self) -> int:
        return len(self.pending())

    #: Row bookkeeping that is not part of a send's identity.
    _DEDUPE_IGNORE = frozenset({
        "enqueued_at", "dispatched_at", "held", "held_reason",
        "_dispatched_text", "_outcome_known"})
    #: Fields that may carry the send's INTENT identity — the
    #: producer's name for this one logical send, as opposed to
    #: its rendered payload (wave 82).
    _INTENT_FIELDS = ("intent_id", "send_id", "idempotency_key",
                      "notification_event_id")

    @classmethod
    def intent_of(cls, entry: dict[str, Any]) -> str:
        for field in cls._INTENT_FIELDS:
            value = str((entry or {}).get(field) or "").strip()
            if value:
                return value
        return ""

    @classmethod
    def dedupe_key(cls, entry: dict[str, Any]) -> str:
        """Canonical identity of one queued send. INTENT first
        (wave 82): when the producer named the logical send
        (intent_id / send_id / idempotency_key /
        notification_event_id), that name scoped to the chat IS
        the identity — a retry that re-renders the payload
        (different buttons form, origin, wording) still dedupes,
        and two DISTINCT intents with byte-identical payloads
        (two identical claim cards, two short replies) both
        queue instead of one silently eating the other, which
        wave 81's payload-only key did. Without an intent name,
        identity is the whole payload minus flush bookkeeping,
        so a retry layer re-entering the identical bridge-down
        send recognises the row already queued."""
        intent = cls.intent_of(entry)
        if intent:
            return json.dumps(
                {"intent": intent,
                 "chat_id": str((entry or {}).get("chat_id") or ""),
                 "kind": str((entry or {}).get("kind") or "")},
                sort_keys=True, separators=(",", ":"))
        payload = {k: v for k, v in (entry or {}).items()
                   if k not in cls._DEDUPE_IGNORE}
        if payload.get("chat_id"):
            # Same chat, alias addressing form = same queued
            # send; same digits in another namespace (group /
            # LID) stays a different row (breaker A).
            payload["chat_id"] = _canonical_jid(
                payload["chat_id"],
                str(payload.get("chat_kind") or ""))
        return json.dumps(payload, sort_keys=True,
                          separators=(",", ":"), default=str)

    def enqueue_once(self, entry: dict[str, Any]) -> str:
        """Queue ``entry`` exactly once: ``"queued"`` (new row),
        ``"deduped"`` (an identical row is already pending —
        fresh, dispatched or held — so this re-entry adds
        nothing), or ``"failed"`` (the store could not be
        written). Dedupe spans held rows too: a held row may
        already have landed, and a fresh twin would deliver
        the duplicate the hold exists to prevent."""
        with self._lock:
            entries = self._read_all()
            key = self.dedupe_key(entry)
            if any(self.dedupe_key(row) == key for row in entries):
                return "deduped"
            entries.append({**entry, "enqueued_at": time.time()})
            # Bound: drop oldest first (skipped entirely at 0).
            if self.max_entries and len(entries) > self.max_entries:
                dropped = len(entries) - self.max_entries
                entries = entries[dropped:]
                _log.warning("whatsapp outbox full — dropped %d oldest", dropped)
            return "queued" if self._write_all(entries) else "failed"

    def enqueue(self, entry: dict[str, Any]) -> bool:
        """Append one entry. True only when a new row was queued
        (False = deduped against a pending identical row, or
        the write failed — see :meth:`enqueue_once`)."""
        return self.enqueue_once(entry) == "queued"

    def clear(self) -> None:
        with self._lock:
            self._write_all([])

    def held_count(self) -> int:
        """Rows held after an unconfirmed dispatch (see :meth:`flush`)."""
        return sum(1 for e in self.pending() if e.get("held"))

    def flush(self, deliver: Any, reconcile: Any = None) -> dict[str, int]:
        """Deliver queued entries FIFO via ``deliver(entry) -> bool``.

        Send-once across reconnects: a fresh entry is stamped
        ``dispatched_at`` and the stamp is PERSISTED before
        ``deliver`` runs, so a flap or crash between the bridge send
        and its bookkeeping leaves a dispatched row — never a pristine
        row a later flush would blindly send a second time. Every
        fate change is written through immediately, not batched at
        the end.

        An entry found already stamped at flush time is NEVER
        re-delivered. ``reconcile(entry)`` gives it its one fate:
        ``"sent"`` (the bridge's own record shows the message — the
        ack was lost, not the send; row removed), ``"held"`` (no
        trace found: the row is marked held and stays in the file as
        the journal of that decision — ambiguity resolves to NOT
        re-sending, because a duplicate in a real group is worse
        than a held row), or anything else / no callback (cannot
        decide now; the row waits for a later flush). ``deliver``
        may set ``entry["_outcome_known"]`` before returning False
        to prove nothing was dispatched (no connection, write
        failed, bridge answered with a definitive refusal) — the
        stamp is then cleared and the row stays fresh.

        Expired entries are dropped; failed ones stay queued (in
        order). Returns ``{"sent", "dropped", "kept", "held"}``.
        """
        with self._lock:
            rows = self._read_all()
            now = time.time()
            sent = dropped = held = 0

            def persist() -> None:
                self._write_all(rows)

            for entry in list(rows):
                age = now - float(entry.get("enqueued_at", now))
                if age > self.ttl_s:
                    rows.remove(entry)
                    dropped += 1
                    # Journaled, never silent: an aged-out entry is a
                    # reply that will never be sent, and the record
                    # (kind + chat + age — never the text) is how a
                    # "she never answered" report gets explained.
                    _log.warning(
                        "whatsapp outbox: aged out %s entry for %s "
                        "(%.0fs old, past the %.0fs reply window) — "
                        "dropped, not delivered stale",
                        entry.get("kind"), entry.get("chat_id"),
                        age, self.ttl_s)
                    persist()
                    continue
                if entry.get("held"):
                    held += 1
                    continue
                if entry.get("dispatched_at"):
                    fate = "unknown"
                    if reconcile is not None:
                        try:
                            fate = str(reconcile(entry))
                        except Exception as exc:  # noqa: BLE001 - reconcile must not break the queue
                            _log.debug("whatsapp outbox reconcile failed: %s", exc)
                            fate = "unknown"
                    if fate == "sent":
                        rows.remove(entry)
                        sent += 1
                        persist()
                    elif fate == "held":
                        entry["held"] = True
                        entry["held_reason"] = str(
                            entry.get("held_reason") or
                            "dispatched but never confirmed — held, not "
                            "re-sent (a duplicate is worse than a held send)")
                        held += 1
                        _log.warning(
                            "whatsapp outbox: holding %s entry for %s — %s",
                            entry.get("kind"), entry.get("chat_id"),
                            entry["held_reason"])
                        persist()
                    # "unknown": leave the row exactly as it stands; a
                    # later flush reconciles again. Never re-deliver.
                    continue
                entry["dispatched_at"] = now
                persist()
                try:
                    ok = bool(deliver(entry))
                except Exception as exc:  # noqa: BLE001 - deliver must not break the queue
                    _log.debug("whatsapp outbox deliver failed: %s", exc)
                    ok = False
                if ok:
                    rows.remove(entry)
                    sent += 1
                    persist()
                elif entry.pop("_outcome_known", False):
                    entry.pop("dispatched_at", None)
                    persist()
                else:
                    persist()
            return {"sent": sent, "dropped": dropped,
                    "kept": len(rows), "held": held}


def _split_text(text: str, *, limit: int | None = None) -> list[str]:
    """Split long text on paragraph/line boundaries so no chunk exceeds
    *limit* characters. Short text returns unchanged as a single chunk.
    Default limit is the PlatformLimits cap for WhatsApp."""
    if limit is None:
        limit = for_platform("whatsapp").max_text
    text = text or ""
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for para in text.split("\n\n"):
        # a single huge paragraph: hard-split it
        while len(para) > limit:
            cut = para.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            chunks.append(para[:cut])
            para = para[cut:].lstrip()
        piece_len = len(para) + 2
        if current and current_len + piece_len > limit:
            chunks.append("\n\n".join(current))
            current, current_len = [], 0
        current.append(para)
        current_len += piece_len
    if current:
        chunks.append("\n\n".join(current))
    return [c for c in chunks if c] or [text]


def _fake_quote_payload(raw: Any) -> dict[str, str] | None:
    """Normalize a fabricated-quote request, or None.

    Shape: ``{"participant": "<jid>", "text": "<quoted words>",
    "stanza_id": "<id>"}``. The stanza id is minted here when
    absent so every retry of ONE send carries the same quoted
    identity; participant must be a JID (a bare number would
    print/route wrong) and the words non-empty, capped.
    """
    if not isinstance(raw, dict):
        return None
    participant = str(raw.get("participant") or "").strip()
    text = str(raw.get("text") or "").strip()
    if "@" not in participant or not text or len(text) > 1000:
        return None
    stanza = str(raw.get("stanza_id") or "").strip()
    if not stanza or len(stanza) > 64 or not stanza.isalnum():
        import secrets

        stanza = secrets.token_hex(16).upper()
    return {"participant": participant, "text": text,
            "stanza_id": stanza}


def _wa_message_key(obj: dict[str, Any]
                    ) -> dict[str, Any] | None:
    """The message's full original key from a bridge event
    (gapfix166) — the key WhatsApp itself assigned the message
    (remoteJid/id/participant/participantAlt/fromMe), which the
    bridges now emit on every message event.  Normalized to
    those fields only, strings/bool coerced; None when the
    bridge sent no usable key (an older bridge, or a feed that
    carries no key) — the caller then falls back to bridge
    memory exactly as before, never a half-shaped key."""
    raw = obj.get("key")
    if not isinstance(raw, dict):
        return None
    remote_jid = str(raw.get("remoteJid") or "").strip()
    mid = str(raw.get("id") or "").strip()
    if not remote_jid or not mid:
        return None
    key: dict[str, Any] = {"remoteJid": remote_jid, "id": mid,
                           "fromMe": bool(raw.get("fromMe"))}
    participant = str(raw.get("participant") or "").strip()
    if participant:
        key["participant"] = participant
    participant_alt = str(raw.get("participantAlt") or "").strip()
    if participant_alt:
        key["participantAlt"] = participant_alt
    return key


def _wa_envelope(obj: dict[str, Any], text: str) -> dict[str, Any]:
    """The defense envelope (brief §1.3) from a bridge event —
    PASS-THROUGH ONLY: the bridge is an external process
    whose event schema this repo does not own, so every field is
    read defensively under its plausible names and stays absent
    when the bridge doesn't send it.  Nothing is invented."""
    mentions: list[str] = []
    raw = obj.get("mentions") or obj.get("mentioned_jids") \
        or obj.get("mentionedJids") or []
    if isinstance(raw, list):
        mentions = [str(m) for m in raw if m]
    ctx = obj.get("context") or obj.get("contextInfo") or {}
    if isinstance(ctx, dict):
        for jid in ctx.get("mentionedJid") or []:
            if str(jid) and str(jid) not in mentions:
                mentions.append(str(jid))
    entities = [{"type": "mention", "offset": 0, "length": 0,
                 "user_id": m} for m in mentions]
    media: dict[str, Any] | None = None
    sticker: dict[str, Any] | None = None
    media_list = obj.get("media") or []
    if isinstance(media_list, list) and media_list \
            and isinstance(media_list[0], dict):
        first = media_list[0]
        media = {"kind": str(first.get("kind") or ""),
                 "mime": str(first.get("mime") or ""),
                 "bytes": first.get("size") or first.get("bytes"),
                 "count": len(media_list)}
        fname = str(first.get("name") or first.get("path") or "")
        if "." in fname:
            media["ext"] = fname.rsplit(".", 1)[-1].lower()
        if media["kind"] == "sticker":
            sticker = {"animated": bool(first.get("animated")),
                       "bytes": media["bytes"],
                       "key": str(obj.get("id") or ""), "pack": "",
                       # A sound sticker (audio nested on the
                       # StickerMessage): the bridge reports it,
                       # so a received sound sticker is recognised
                       # here, not silently treated as silent.
                       "sound": bool(first.get("sound"))}
    forward: dict[str, Any] | None = None
    fwd = obj.get("forward")
    if obj.get("is_forwarded") or obj.get("forwarding_score") \
            or isinstance(fwd, dict):
        fwd = fwd if isinstance(fwd, dict) else {}
        forward = {"is_forwarded": True,
                   "score": obj.get("forwarding_score")
                   or fwd.get("score"),
                   "origin_kind": str(fwd.get("origin_kind") or ""),
                   "origin_name": str(fwd.get("origin_name") or ""),
                   "sender_chat_id": str(
                       fwd.get("sender_chat_id") or ""),
                   "is_automatic": False}
    return {"entities": entities, "mentions": mentions,
            "media": media, "forward": forward,
            "quote_depth": 1 if obj.get("reply_to") else 0,
            "quoted_chars": len(str(obj.get("quoted_text") or "")),
            "sticker": sticker, "raw_len": len(text),
            # A poll message, when the bridge reports one
            # (Baileys pollMessage, or a normalized poll field).
            # WhatsApp has no game messages — the key stays
            # absent and the sensor reads it as no game.
            "poll": bool(obj.get("poll")
                         or obj.get("pollMessage"))}


def _wa_quoted_media(obj: dict[str, Any]) -> dict[str, Any] | None:
    """The replied-to message's media as the bridge downloaded
    it (``quoted_media`` rows of {path, mime, kind}) — the first
    row with a real path, shaped for the ``replied_media_local``
    meta the runtime's media resolver reads.  None when the
    event carries no quoted media (a text reply, no reply, or a
    bridge too old to send the field): the resolver then falls
    through exactly as it did before quoted media existed."""
    rows = obj.get("quoted_media") or []
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and row.get("path"):
                return {"path": str(row["path"]),
                        "kind": str(row.get("kind") or "file"),
                        "mime": str(row.get("mime") or ""),
                        "name": str(row.get("name") or "")}
    return None


def _wa_stamp_quoted(msg: ChatMessage, obj: dict[str, Any]) -> None:
    """Carry a bridge event's quoted-message payload onto the
    delivered message: the quoted media's local bytes for the
    reply-media commands, and the quoted text for the reply
    context readers.  Absent fields stamp nothing."""
    quoted = _wa_quoted_media(obj)
    if quoted is not None:
        msg.meta["replied_media_local"] = quoted
    participant = str(obj.get("quoted_participant") or "").strip()
    if participant and "@" in participant:
        # Whose message was quoted (bridge contextInfo
        # participant) — /fakequote attributes its fabricated
        # bubble to exactly this person. Internal only: never
        # rendered (it is a JID, often a phone number).
        msg.meta["quoted_participant"] = participant
    quoted_sender = str(obj.get("quoted_sender") or "").strip()
    if quoted_sender:
        # The quoted message's author (bridge contextInfo
        # participant): reply-target commands (getpp, mod
        # doors) name WHO was replied to on WhatsApp exactly
        # as Telegram's reply_to_sender does.
        msg.meta["reply_to_sender"] = {"id": quoted_sender}
    quoted_text = str(obj.get("quoted_text") or "")
    if quoted_text:
        # Wave 29: a quoted sparks card carried raw numbers
        # into brain context and Devon echoed them in-group.
        from .notification_ledger import redact_phones

        msg.meta["quoted_text"] = redact_phones(quoted_text)


def _wa_stamp_location(msg: ChatMessage, obj: dict[str, Any]) -> None:
    """Carry a bridge event's location share onto the delivered
    message as ``meta["location"]`` — the inbound shape the
    partner runtime's location seam reads (M6/M9): an armed
    pending /map mark completes from it first, then the
    LiveLocationBroker evaluates it, exactly as a Telegram pin
    flows.  The position is the one the SENDER supplied in the
    share, never anything this adapter went and got.

    Shape discipline mirrors the Telegram adapter's: the
    coordinates must parse as numbers and pass the one
    location shape rule, or nothing is stamped (a bridge
    claiming a location it cannot back must not feed the
    seam).  ``accuracy`` rides only when the source message
    actually carried one — absent stays absent, never
    zero-filled into fake precision."""
    loc = obj.get("location")
    if not isinstance(loc, dict) or not loc:
        return
    try:
        lat = float(loc["lat"])
        lon = float(loc["lon"])
    except (KeyError, TypeError, ValueError):
        return
    if location_shape_error(lat, lon):
        return
    stamped: dict[str, Any] = {
        "lat": lat, "lon": lon, "live": bool(loc.get("live"))}
    accuracy = loc.get("accuracy")
    if (isinstance(accuracy, (int, float))
            and not isinstance(accuracy, bool) and accuracy >= 0):
        stamped["accuracy"] = float(accuracy)
    msg.meta["location"] = stamped


def _wa_media_refs(obj: dict[str, Any]) -> list[MediaRef]:
    """Media refs a bridge event carries (downloaded at arrival).
    Owner turns use this too: a photo the owner drops in his
    self-chat is a turn WITH media, exactly like anyone else's —
    the own_message carve-outs used to build text-only turns and
    silently drop the bytes the bridge had already fetched."""
    return [
        MediaRef(path=str(m.get("path") or ""),
                 mime=str(m.get("mime") or ""),
                 kind=str(m.get("kind") or "file"),
                 is_voice=str(m.get("kind") or "") == "voice")
        for m in (obj.get("media") or [])
        if isinstance(m, dict) and m.get("path")
    ]


def _whatsapp_poll_shape_error(question: str,
                               options: list[str]) -> str:
    """WhatsApp's own poll shape rules, checked BEFORE any
    bridge traffic (the bridges re-check them — a malformed
    poll must refuse in words at every layer, never as a raw
    protocol error): 2–12 options, a non-empty question of at
    most 255 characters, options of at most 100 characters."""
    if not question:
        return "a poll needs a question"
    if len(question) > 255:
        return "poll questions cap at 255 characters"
    if not 2 <= len(options) <= 12:
        return "a WhatsApp poll needs 2–12 options"
    for option in options:
        if not option:
            return "poll options cannot be empty"
        if len(option) > 100:
            return "poll options cap at 100 characters each"
    return ""


def _jid_user_part(jid: str) -> str:
    """The user part of a JID: ``2348012345678:12@s.whatsapp.net``
    → ``2348012345678``. Device parts and domains are addressing
    detail; identity comparisons key off this."""
    local = (jid or "").split("@", 1)[0]
    return local.split(":", 1)[0].strip()


def _kind_for_jid(chat_id: str, claimed: str = "",
                  *, default: str = ChatKind.DM) -> str:
    """The chat kind a JID *is*, whatever the bridge called it.

    The JID's server suffix is protocol truth on every WhatsApp
    engine: ``…@newsletter`` is a channel and ``…@g.us`` is a
    group.  Bridges older than the channel build label
    newsletter traffic "dm" (their kindOf knew two shapes), and
    a channel post filed as a DM would be conversed with — the
    one thing a channel must never get (§16 posture).  The
    adapter therefore derives the kind from the JID and only
    falls back to the bridge's claim for the shapes the JID
    itself doesn't decide (DMs, status)."""
    cid = (chat_id or "").strip()
    if cid.endswith("@newsletter"):
        return ChatKind.CHANNEL
    if cid.endswith("@g.us"):
        return ChatKind.GROUP
    kind = str(claimed or "").strip().lower()
    return kind if kind in ChatKind.ALL else default


def _is_command_text(text: str) -> bool:
    """True when *text* parses as a registered Devon command —
    the runtime's own verdict (``parse_control``), so a message
    promoted to a turn on this test would actually dispatch
    there.  Unknown slashes and plain text are False: they keep
    whatever fate they already had.  A parse failure resolves
    to False — the persist-only side is the safe side."""
    stripped = (text or "").strip()
    if stripped.startswith("."):
        # wave7: bare floor dot-commands typed as-him promote
        # like slash commands (real bridge shape, LID-safe)
        try:
            from ...arena.living_floor import parse_floor_text
            return parse_floor_text(stripped) is not None
        except Exception as exc:  # noqa: BLE001
            record_failure(
                "whatsapp.WhatsAppAdapter._is_command_text", exc)
            return False
    if not stripped.startswith("/"):
        return False
    try:
        from .control import parse_control

        return parse_control(text) is not None
    except Exception as exc:  # noqa: BLE001 - recognition
        record_failure(           # never breaks intake
            "whatsapp.WhatsAppAdapter._is_command_text", exc)
        return False


class WhatsAppAdapter(ChatAdapter):
    """Client for the local WhatsApp bridge (bridge/bin/ Go program
    by default, or the Node bridge/whatsapp-bridge.mjs)."""

    name = "whatsapp"
    supports_lid_mapping = True
    supported_kinds = (ChatKind.DM, ChatKind.GROUP, ChatKind.CHANNEL)

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8787,
        reconnect_delay: float = 3.0,
        media_dir: str = "data/media/whatsapp",
        outbox_dir: str = "data/chat/outbox",
        outbox_enabled: bool = True,
    ) -> None:
        super().__init__(media_dir=media_dir)
        self.host = host
        self.port = int(port)
        self.reconnect_delay = max(1.0, float(reconnect_delay))
        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._responses: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._responses_lock = threading.Lock()
        self.connected = threading.Event()
        self.user_jid: str = ""
        # The account's own LID ("<lid>@lid") on LID-migrated
        # accounts, from the bridge's status events; "" while the
        # bridge hasn't reported one (older bridge, or the account
        # has no LID). The self-chat may be addressed by it instead
        # of the phone JID — see _is_self_chat.
        self.user_lid: str = ""
        # The account's own WhatsApp profile (push) name, from the
        # bridge's status events ("user_name"). The bridge reports
        # NO sender name for the account's own messages, so this is
        # the name the owner's own turns are resolved with — without
        # it his identity degrades to a placeholder downstream
        # (register #29: /stats answered "unknown's attributes").
        self.user_name: str = ""
        # Progressive-display edit throttle (same seam as the
        # Telegram bot adapter's edit_progress): ~1 edit / 1s, on
        # change only.
        from .progress_throttle import ProgressThrottler
        self._progress = ProgressThrottler()
        # Live-edit queue (gapfix151 follow-up): the ticker used to
        # block on the synchronous bridge edit, so the observed
        # cadence was tick_s + edit round-trip (1s, 5s, 9s on the
        # owner's box). Edits now queue and the ticker never waits
        # on the wire; the per-message 1s throttle lives in the
        # queue, not in the one shared ProgressThrottler.
        self._live_edit = LiveEditQueue(self._send_live_edit)
        # last QR login code, so the owner/app can surface it without
        # watching stdout (the bridge re-emits a QR whenever the session
        # needs re-linking)
        self.last_qr: str = ""
        self.last_qr_at: float = 0.0
        # last pairing code (bridge in WA_PAIRING_CODE mode), so the
        # /pair flow can surface it like the QR (§15)
        self.last_pairing_code: str = ""
        self.last_pairing_code_at: float = 0.0
        self.bridge_state: str = "unknown"
        # Bridge build identity (2026-11-12 view-once
        # diagnostic): the program marker + build block from the
        # bridge's status events.  The program string alone
        # cannot tell a pre-fix binary from a current one
        # ("gobridge/1.0.0" in every build) — the build block's
        # commit/built time + unwrap_inbound flag can.  An older
        # bridge sends no build block: {} reads as unknown, never
        # as a current binary.
        self.bridge_program: str = ""
        self.bridge_build: dict[str, Any] = {}
        # Wave 49 stale-bridge verdict: reasons the RUNNING bridge
        # does not match the bridge sources on disk ([] = current
        # or not yet assessed).  A stale bridge is named here and
        # in the log, never silently served as current — the
        # committed binary sat a month behind its sources while
        # every probe verified it.
        self.bridge_stale: list[str] = []
        self._bridge_stale_key: tuple[str, str] = ("", "")
        # Outbound resilience: sends while the bridge is down are queued to
        # disk and flushed on reconnect, so a bridge restart doesn't eat
        # the reply the brain already composed.
        self.outbox_enabled = bool(outbox_enabled)
        self._outbox_dir = str(outbox_dir)
        self.outbox = Outbox(os.path.join(outbox_dir, "whatsapp.jsonl"))
        #: Delivery receipts from the bridge's messages.update feed:
        #: message_id -> {"status": "sent|delivered|read", "ts": float}.
        #: Bounded — only the freshest few hundred are kept.
        self._receipts: dict[str, dict[str, Any]] = {}
        self._receipts_lock = threading.Lock()
        #: VoIP call leg (bridge/whatsapp-voip.mjs): per-call rows +
        #: bounded inbound PCM pumps. call_pcm_in broadcasts are
        #: consumed HERE, never delivered as chat (60ms flood).
        #: Voice session pulls via pull_call_pcm() or binds
        #: on_call_pcm(call_id, from_jid, pcm_bytes); on_call_state /
        #: on_call_incoming are the optional desk callbacks.
        self._call_rows: dict[str, dict[str, Any]] = {}
        self._call_lock = threading.Lock()
        self.on_call_pcm: Any = None
        self.on_call_state: Any = None
        self.on_call_incoming: Any = None
        self.on_call_video_ended: Any = None
        #: Message ids THIS adapter sent (bridge-assigned, from send
        #: responses): the bridge echoes Devon's own sends back as
        #: own_message events, and the self-chat carve-out below must
        #: tell her echoes apart from the owner typing on his phone.
        #: Bounded by count and age — an id is only meaningful while
        #: its echo could still plausibly arrive.
        self._sent_ids: dict[tuple[str, str], float] = {}
        self._sent_ids_lock = threading.Lock()
        #: Content marks for Devon's own sends, recorded at DISPATCH
        #: (before the bridge ack): (chat user part, text hash) →
        #: dispatch time. The id mark above only exists once the ack
        #: lands, so an echo racing the ack — or a send whose ack was
        #: lost, or one dispatched by a previous process — came back
        #: through the self-chat carve-out as a fresh owner turn and
        #: Devon answered herself (wave 18). The content mark closes
        #: that race for plain reply text; command-shaped text is
        #: never content-matched (see _was_own_reply), so an owner
        #: /help can never be eaten by a guess. Bounded like
        #: ``_sent_ids``; the window is short because an echo arrives
        #: in seconds, and a longer window only risks eating the
        #: owner typing the same words himself.
        self._own_send_marks: dict[tuple[str, str], float] = {}
        self._own_send_marks_lock = threading.Lock()
        #: Sends dispatched to the bridge whose ack was lost (a flap
        #: between the bridge send and its response): (chat jid, text)
        #: → dispatch time. A repeat of the same send inside the
        #: window is answered from the bridge's own history, or held
        #: unconfirmed — never dispatched a second time, no matter
        #: how many retry layers above ask again. Bounded like
        #: ``_sent_ids`` (same window: an ack older than that is not
        #: plausibly still in flight).
        self._unconfirmed: dict[tuple[str, str], float] = {}
        self._unconfirmed_lock = threading.Lock()
        #: Button derivation parity with the Telegram bot adapter
        #: (buttons completion, 2026-11-08): the freshest command
        #: per chat and whether the most recent inbound there was a
        #: command — a plain send with no declared buttons derives
        #: its keyboard from them (personal_buttons_for /
        #: adaptive_buttons_for), exactly like the bot adapter.
        self._last_command: dict[str, str] = {}
        self._last_inbound_was_command: dict[str, bool] = {}
        #: chat_id -> freshest inbound sender (wave 82 nav
        #: isolation): a page session opened for one member's
        #: menu must not be walkable by another member of the
        #: same group tapping/typing its key.
        self._last_sender: dict[str, str] = {}
        #: The interactive form this account's button sends use:
        #: "" = NativeFlow quick_reply (the default), "list" = a
        #: ListMessage, "text" = the whole keyboard as copyable
        #: text lines. The value is EVIDENCE, never a guess: it
        #: flips to "list" when a send comes back
        #: buttons_form=text (the bridge had to degrade the
        #: quick_reply form), when enough consecutive sends come
        #: back buttons_form=interactive with no tap proving the
        #: form renders (see BUTTONS_UNVERIFIED_THRESHOLD), and
        #: on to "text" when list sends likewise go unacked past
        #: their threshold (NM_WA_LIST_UNVERIFIED_THRESHOLD;
        #: list sends that degrade to text count toward it too)
        #: — or when the owner pins it through /pair buttons;
        #: the render probe
        #: reads it back.
        self._buttons_form_pref: str = ""
        #: True only when the preference is the OWNER's explicit
        #: pin (/pair buttons). Evidence-learned preferences
        #: (the unacked ladder) are False — and a learned "text"
        #: must never pre-empt a native/list attempt on the
        #: owner's self-chat or a help menu (wave 48: no tap
        #: coming back is not a route failure; the plain list
        #: it produced, wa_page token and all, is the live bug).
        self._buttons_form_pinned: bool = False
        #: The buttons_form the bridge reported for the most recent
        #: button-carrying send ("" = none yet / not reported).
        self._last_buttons_form: str = ""
        #: The form the bridge reported for the most recent send
        #: that went through _send_text_outcome with buttons —
        #: stashed per send so the buttons journal names the
        #: form THIS send rode ("" when the bridge reported none).
        self._last_send_buttons_form: str = ""
        #: Consecutive button-carrying sends reported
        #: "interactive" with no tap observed since (see
        #: ``BUTTONS_UNVERIFIED_THRESHOLD``): the render-evidence
        #: count. A tap resets it; the threshold flips the
        #: account to the list form. Persisted with the form
        #: evidence so a restart does not unlearn it.
        self._buttons_unacked_interactive: int = 0
        #: The list form's twin count: consecutive list-form
        #: sends with no tap observed since. At the list
        #: threshold the account flips to the text form — a
        #: ListMessage the client silently swallows (or
        #: truncates past Meta's 10-row cap, the shape the
        #: bridges used to send) produces no error and no tap,
        #: exactly like an unrendered interactive message.
        #: A tap resets BOTH counts. Persisted with the rest
        #: of the form evidence.
        self._buttons_unacked_list: int = 0
        #: True once a button tap has come back for the form in
        #: force — the only honest proof the form renders. A tap
        #: sets it; pinning a form through /pair buttons clears
        #: it (the proof belonged to the old form).
        self._buttons_form_proven: bool = False
        #: Loud-logged once per boot when a button-carrying send
        #: comes back with no buttons_form at all (a stale
        #: pre-buttons bridge binary).
        self._buttons_unknown_logged: bool = False
        #: Callback datas this adapter recently sent as button
        #: payloads (data → send time): a tap re-enters as the
        #: command the button carried, so an inbound turn whose
        #: text matches one of these is a tap, not a typed
        #: command. Bounded; a typed command that happens to
        #: match a recent data false-positives, which only
        #: resets the unverified count — never a send.
        self._sent_button_data: dict[tuple[str, str], float] = {}
        #: Re-entrancy guard for the table/diff → PNG render (see
        #: :meth:`_send_rendered_image`): the media send's keyboard
        #: follow-up re-enters :meth:`send` with the caption as its
        #: body, and without the guard the same table would render
        #: again and loop. Thread-local: sends run on the adapter
        #: thread and the outbox-flush thread.
        self._render_local = threading.local()
        #: Wave 81: page-session store lock — load/modify/save of
        #: whatsapp_button_pages.json is one atomic step, so two
        #: chats opening menus (or a nav expiry prune racing an
        #: open) cannot lose each other's sessions. RLock: the
        #: load/save helpers take it too.
        self._button_pages_lock = threading.RLock()
        #: Wave 81 nav lane: next/back renders run OFF the bridge
        #: reader thread (see _handle_page_nav). Lazily built
        #: PriorityLaneExecutor, per-chat FIFO; futures tracked
        #: so tests/shutdown can wait for idle.
        self._nav_executor: Any = None
        self._nav_executor_lock = threading.Lock()
        self._nav_futures: set[Any] = set()
        self._nav_futures_lock = threading.Lock()
        # The form evidence above is persisted beside the outbox
        # and restored here (buttons completion repair, 2026-11-11):
        # it used to live only in these two attributes, so every
        # restart unlearned that quick_reply degrades on this
        # account and the first button sends after each restart
        # went out in the form already known to fail.
        self._load_buttons_form()
        # Baileys safety guard (audit gap R1-19): warm-up caps +
        # burst refusal + first-warning stop, durable beside the
        # outbox. Loaded last — it only reads the outbox dir.
        self._guard_load()

    # ── button derivation + form evidence ─────────────────────────
    def _deliver(self, handler: Any, message: Any) -> None:
        """Track the inbound turn for button derivation, then hand
        it to the base delivery — every dispatch site in this
        adapter funnels through here. A next/back navigation tap
        never reaches the handler: it is pure menu walking, so
        the adapter re-renders the requested page of the same
        screen itself and consumes the turn (an unknown or
        expired session falls through to the handler instead —
        the tap is then an unknown command, honestly, never a
        silent swallow). Wave 81: the render runs on the nav
        lane, never on this (reader) thread — the render's send
        waits for a bridge ack only the reader can deliver, so
        rendering inline stalled intake until the ack timed out
        ambiguous. The fall-through, when the lane finds no
        session/page, is delivered from the lane too."""
        self._track_inbound(message)
        _meta = getattr(message, "meta", None) or {}
        if isinstance(_meta, dict) and _meta.get("stale_replay"):
            # Wave 87 (striker F1): a replayed tap/plain word is
            # observed, never executed — nav must not render past
            # the stale stamp. Fall through to handler, which
            # owns stale-turn policy.
            super()._deliver(handler, message)
            return
        try:
            if self._handle_page_nav(message, handler):
                return
            if self._handle_plain_page_word(message, handler):
                return
        except Exception as exc:  # noqa: BLE001 - nav never breaks intake
            record_failure(
                "whatsapp.WhatsAppAdapter._deliver.page_nav", exc)
        super()._deliver(handler, message)

    def _track_inbound(self, message: Any) -> None:
        """Remember the freshest command per chat (the derivation
        origin state the Telegram bot adapter keeps): a turn whose
        text is a command stamps the chat's origin; any other turn
        clears the was-a-command flag so a stale origin never
        lends buttons to an unrelated reply. Never raises."""
        try:
            chat_ref = getattr(message, "chat", None)
            chat_id = _canonical_jid(
                getattr(chat_ref, "chat_id", ""),
                str(getattr(chat_ref, "kind", "") or ""))
            if not chat_id:
                return
            sender = str(getattr(message, "sender_id", "")
                         or "").strip()
            if sender:
                last_sender = getattr(self, "_last_sender", None)
                if last_sender is None:
                    last_sender = self._last_sender = {}
                last_sender[chat_id] = sender
                if len(last_sender) > 256:
                    last_sender.pop(next(iter(last_sender)), None)
            text = str(getattr(message, "text", "") or "").strip()
            if text.startswith("/"):
                self._last_inbound_was_command[chat_id] = True
                self._last_command[chat_id] = text[1:].strip()
            else:
                self._last_inbound_was_command[chat_id] = False
            # A tap re-enters as the command the button carried
            # (the bridges map a button/list tap back to
            # "/<id>"): an inbound turn whose text is a callback
            # data this adapter recently sent is a tap, and a tap
            # is the only proof a form renders — reset the
            # unverified count and mark the form proven (see
            # :meth:`note_button_tap`). A typed command that
            # happens to match a recent data false-positives
            # here; that only resets the count, never a send.
            tap_text = text[1:] if text.startswith("/") else text
            # Tap proof is per chat: callback data replayed in
            # another chat proves nothing about this account's
            # form rendering there (breaker A).
            if tap_text and (chat_id, tap_text) \
                    in self._sent_button_data:
                self.note_button_tap()
            if len(self._last_command) > 256:
                self._last_command.pop(
                    next(iter(self._last_command)), None)
            if len(self._last_inbound_was_command) > 256:
                self._last_inbound_was_command.pop(
                    next(iter(self._last_inbound_was_command)), None)
        except Exception as exc:  # noqa: BLE001
            record_failure('whatsapp.WhatsAppAdapter._track_inbound', exc)

    def _derive_buttons(self, chat: ChatRef, text: str, *,
                        origin_command: str | None = None,
                        output_kind: str | None = None,
                        output_meta: dict[str, Any] | None = None
                        ) -> Any:
        """The keyboard a plain send on this surface carries when
        the caller declared none — the Telegram bot adapter's
        derivation contract mirrored: this adapter IS the owner's
        personal account surface, so the personal set is tried
        first, then the adaptive set, both keyed on the chat's
        freshest command. A passed ``origin_command`` (the funnel's
        own command for this reply) wins over the tracked one, so
        a reply whose turn the intake never recorded still earns
        its keyboard. Never raises; None when nothing fits.

        ``output_kind`` / ``output_meta`` (the producer's own
        classification, via the gateway) drive the kind
        keyboards — a game output earns its rematch/next/
        leaderboard rows — exactly as on the Telegram bot
        adapter; without a kind the text patterns decide."""
        try:
            from .adaptive_buttons import adaptive_buttons_for
            from .content_buttons import content_buttons_for
            from .tgbot_buttons import personal_buttons_for

            if origin_command:
                fresh_origin = origin_command
            elif self._last_inbound_was_command.get(
                    _canonical_jid(chat.chat_id, chat.kind)):
                fresh_origin = self._last_command.get(
                    _canonical_jid(chat.chat_id, chat.kind), "")
            else:
                fresh_origin = ""
            return (personal_buttons_for(text, fresh_origin)
                    or adaptive_buttons_for(
                        output_kind=output_kind,
                        payload=output_meta,
                        origin_command=fresh_origin, text=text)
                    or content_buttons_for(text, fresh_origin))
        except Exception as exc:  # noqa: BLE001
            record_failure('whatsapp.WhatsAppAdapter._derive_buttons', exc)
            return None

    def note_button_tap(self, form: str = "") -> None:
        """A button tap came back — the only honest proof a form
        renders. Resets the unverified count and marks the form
        proven, so the evidence loop stops counting sends that
        already proved themselves. Called from the inbound tap
        path (:meth:`_track_inbound`, which recognises a tap by
        its callback data) and from the /pair buttons probe tap
        branch. Never raises."""
        try:
            # A tap proves whichever form carried it — both
            # evidence counts reset, whichever rung the account
            # is on (a copied text command counts too: the text
            # form working is still the form working).
            self._buttons_unacked_interactive = 0
            self._buttons_unacked_list = 0
            self._buttons_form_proven = True
            form = str(form or "").strip().lower()
            # Wave 48 healing: a tap on a reprobed native/list
            # keyboard proves the learned "text" verdict stale —
            # clear it to the proven form so every surface
            # attempts buttons again, not just self-chat/help.
            proven_form = form or self._last_buttons_form
            if self._buttons_form_pref == "text" \
                    and not self._buttons_form_pinned \
                    and proven_form in ("interactive", "list"):
                self._buttons_form_pref = (
                    "list" if proven_form == "list" else "")
            if form in ("interactive", "list", "text"):
                self._last_buttons_form = form
            self._save_buttons_form()
            _log.info("whatsapp: button tap came back%s — the form "
                      "is proven to render; the unverified count "
                      "resets",
                      f" (form: {form})" if form else "")
        except Exception as exc:  # noqa: BLE001 - tap proof never breaks intake
            record_failure("whatsapp.WhatsAppAdapter.note_button_tap",
                           exc)

    def _record_sent_button_data(self, buttons: Any,
                                 chat: Any = None) -> None:
        """Remember the callback datas of a button-carrying send
        just dispatched, so an inbound turn carrying one is
        recognisable as a tap (see :meth:`_track_inbound`).
        Bounded (256 datas, 7 days): a tap only ever follows a
        recent send. Never raises."""
        try:
            now = time.time()
            for row in buttons or []:
                for pair in row or []:
                    try:
                        data = str(pair[1])
                    except (IndexError, TypeError):
                        continue
                    if data:
                        scope = _canonical_jid(
                            getattr(chat, "chat_id", ""),
                            str(getattr(chat, "kind", "") or ""))
                        self._sent_button_data[(scope, data)] = now
            if len(self._sent_button_data) > 256:
                stale = sorted(self._sent_button_data.items(),
                               key=lambda kv: kv[1])
                for key, _ts in stale[:len(self._sent_button_data)
                                      - 256]:
                    self._sent_button_data.pop(key, None)
            cutoff = now - 7 * 24 * 3600.0
            for key, ts in list(self._sent_button_data.items()):
                if ts < cutoff:
                    self._sent_button_data.pop(key, None)
        except Exception as exc:  # noqa: BLE001 - bookkeeping only
            record_failure(
                "whatsapp.WhatsAppAdapter._record_sent_button_data",
                exc)

    def _note_buttons_form(self, form: str, jid: str,
                           requested_form: str = "") -> None:
        """Record what form a button-carrying send actually went
        out in — and, for the interactive form, whether anything
        ever proved it rendered.

        A "text" report means the bridge had to degrade the
        declared buttons to text action lines: the actions still
        landed — as text — but a degraded form is a fact the
        ledger must carry (the failure kind /pair journal
        counts), and it is the EVIDENCE that flips this account's
        form preference to the list form for later sends.

        An "interactive" report is weaker evidence than it looks:
        it only means WhatsApp accepted the send. A client that
        silently shows it as bare text produces no error and no
        tap, so every such send with no tap since increments the
        unverified count — and at
        ``BUTTONS_UNVERIFIED_THRESHOLD`` the account flips to the
        list form on its own, loudly. A tap (see
        :meth:`note_button_tap`) resets the count and proves the
        form.

        The list form carries the same loop one rung down
        (button pagination, 2026-12-11): a "list" report only
        means WhatsApp accepted the ListMessage(s), so unacked
        list sends count toward
        ``NM_WA_LIST_UNVERIFIED_THRESHOLD`` (default 10).
        Wave 68: that count flips the preference back to
        native quick_reply — the OTHER tappable form — never
        to "text". No tap is not a route failure (wave 48's
        live /help bug was exactly a learned "text" verdict
        suppressing buttons forever); plain text is only ever
        that one send's fallback when the bridge actually
        degrades it, or the owner's explicit pin. An actual
        degradation likewise just swaps the starting tappable
        form (quick<->list) for the next send.
        ``requested_form`` names the form THIS
        send asked for ("quick" / "list" / "text", from
        :meth:`_buttons_requested_form`) so a degradation is
        read against what was attempted — a wide keyboard
        asked for list even with no list preference pinned —
        and a "text" report on a send that ASKED for text is
        the form working as ordered, not a degradation: no
        ledger entry, no flip. A tap resets both counts.

        NO form at all ("" — a bridge that predates the buttons
        contract) is journaled explicitly as "unknown" instead of
        silently doing nothing: the journal row names it, the
        ledger carries it, and the loud log fires once per boot."""
        # Bookkeeping must never break a send that already
        # landed: a partially-constructed adapter (no __init__
        # state) lazily gains the form-evidence defaults
        # instead of dying on the first missing attribute
        # (wave67, same class as _render_local above).
        for _attr, _default in (
                ("_buttons_form_pref", ""),
                ("_buttons_form_pinned", False),
                ("_last_buttons_form", ""),
                ("_buttons_unacked_interactive", 0),
                ("_buttons_unacked_list", 0),
                ("_buttons_form_proven", False),
                ("_buttons_unknown_logged", False)):
            if not hasattr(self, _attr):
                setattr(self, _attr, _default)
        form = str(form or "")
        if not form:
            # Stale pre-buttons bridge binary: ok, but no form
            # evidence at all. Say so — the ledger carries it,
            # the journal names it "unknown", and the loud log
            # fires once per boot — never silently pretend the
            # send rode a known form.
            self._last_buttons_form = "unknown"
            self._save_buttons_form()
            record_failure(
                "whatsapp.WhatsAppAdapter.send.buttons.unknown_form",
                RuntimeError(
                    "button-carrying send to "
                    f"{jid} came back ok with no buttons_form — "
                    "unknown form; the bridge may predate the "
                    "buttons contract"))
            if not self._buttons_unknown_logged:
                self._buttons_unknown_logged = True
                _log.warning(
                    "whatsapp: button-carrying send to %s came "
                    "back ok with NO buttons_form — unknown form; "
                    "the bridge may predate the buttons contract "
                    "(logged once per boot)", jid)
            return
        self._last_buttons_form = form
        self._save_buttons_form()
        # What this send ASKED for decides what a degradation
        # proves. Callers pass it; the preference is the
        # fallback for any path that cannot name it.
        requested = str(requested_form or "").strip().lower()
        if requested not in ("quick", "list", "text"):
            requested = (self._buttons_form_pref
                         if self._buttons_form_pref in ("list", "text")
                         else "quick")
        if form == "text":
            if requested == "text" \
                    or (self._buttons_form_pref == "text"
                        and self._buttons_form_pinned):
                # Text was ordered (the owner's pin) and text is
                # what went out — the form working, not
                # degrading. A wave-48 reprobe (learned text,
                # native/list attempted) degrading to text is an
                # ACTUAL route failure and ledgers below.
                # No ledger entry, no flip, counts untouched:
                # only a tap (a copied command coming back)
                # proves or resets anything here.
                return
            self._buttons_unacked_interactive = 0
            record_failure(
                "whatsapp.WhatsAppAdapter.send.buttons",
                RuntimeError(
                    "buttons degraded to text action lines "
                    f"for {jid} — the bridge reported "
                    "buttons_form=text; the actions ride "
                    "the message body as “label — /command” "
                    "lines"))
            # Wave 68 ladder: an actual degradation swaps the
            # STARTING tappable form for the next send
            # (quick->list, list->quick) — it never learns
            # "text". Text was this send's fallback because
            # this route refused this send; the next send
            # attempts a tappable form again and only its own
            # refusal may degrade it. An owner pin is never
            # rewritten by evidence.
            if not self._buttons_form_pinned:
                self._buttons_form_pref = (
                    "" if requested == "list" else "list")
                self._buttons_unacked_list = 0
                self._save_buttons_form()
                _log.info("whatsapp: buttons_form=text for %s — "
                          "next sends start from the %s form "
                          "(evidence, /pair buttons can pin it)",
                          jid,
                          self._buttons_form_pref or "quick")
            return
        if form == "list":
            # A list report is acceptance, not rendering —
            # count unacked list sends; at the threshold the
            # starting form swaps to native (wave 68, never
            # text). A learned-text account reprobing list
            # (wave 48/68) heals to list on acceptance; a
            # text-PINNED account never asks for list, so a
            # list report there is a stale bridge answering a
            # different request and must not unpin text.
            if self._buttons_form_pref == "text":
                if self._buttons_form_pinned:
                    return
                self._buttons_form_pref = "list"
            self._count_unacked_list(jid)
            return
        if form != "interactive":
            return
        # An interactive report with no tap since is unverified
        # rendering, not proof — count it, and flip the
        # starting form to list at the threshold. A learned
        # text/list account that reprobed native (requested
        # quick) heals to native on acceptance; a PINNED
        # list/text account never sends native, so an
        # interactive report there counts for nothing.
        if self._buttons_form_pref in ("list", "text"):
            if self._buttons_form_pinned \
                    or requested != "quick":
                return
            self._buttons_form_pref = ""
            self._buttons_unacked_list = 0
        self._buttons_unacked_interactive += 1
        self._save_buttons_form()
        if self._buttons_unacked_interactive < \
                BUTTONS_UNVERIFIED_THRESHOLD:
            return
        self._buttons_unacked_interactive = 0
        self._buttons_form_pref = "list"
        self._buttons_form_pinned = False
        self._save_buttons_form()
        record_failure(
            "whatsapp.WhatsAppAdapter.send.buttons.unverified",
            RuntimeError(
                f"{BUTTONS_UNVERIFIED_THRESHOLD} consecutive "
                "button-carrying sends reported interactive with "
                f"no button tap coming back for {jid} — "
                "interactive is unverified on this account; "
                "sends now use the list form"))
        _log.warning(
            "whatsapp: %d consecutive button-carrying sends "
            "reported interactive with no button tap for %s — "
            "interactive is UNVERIFIED on this account (the "
            "bridge's 'interactive' only means WhatsApp "
            "accepted the send); sends now use the list form "
            "(a tap proves a form — /pair buttons can pin it "
            "back)", BUTTONS_UNVERIFIED_THRESHOLD, jid)

    def _count_unacked_list(self, jid: str) -> None:
        """Count one list-form send with no tap proving it
        rendered and, at the env-configurable threshold
        (NM_WA_LIST_UNVERIFIED_THRESHOLD, default 10), swap
        the starting form back to native quick_reply — wave
        68: unacked is not failure, so the swap is between
        tappable forms, never to learned text. Loudly and
        ledgered; a tap resets the count before it can flip
        (see :meth:`note_button_tap`). An owner-pinned list
        preference is honoured and never swapped."""
        self._buttons_unacked_list += 1
        self._save_buttons_form()
        threshold = list_unverified_threshold_from_env()
        if self._buttons_unacked_list < threshold:
            return
        self._buttons_unacked_list = 0
        self._buttons_unacked_interactive = 0
        if self._buttons_form_pinned:
            self._save_buttons_form()
            return
        self._buttons_form_pref = ""
        self._buttons_form_pinned = False
        self._save_buttons_form()
        record_failure(
            "whatsapp.WhatsAppAdapter.send.buttons"
            ".list_unverified",
            RuntimeError(
                f"{threshold} consecutive button-carrying "
                "sends went out in the list form with no "
                f"button tap coming back for {jid} — the list "
                "form is unverified on this account; sends "
                "now start from native quick_reply"))
        _log.warning(
            "whatsapp: %d consecutive button-carrying sends "
            "in the list form with no button tap for %s — the "
            "list form is UNVERIFIED on this account (the "
            "bridge's 'list' only means WhatsApp accepted "
            "the ListMessage); sends now start from native "
            "quick_reply (a tap proves a form — /pair "
            "buttons can pin it back)", threshold, jid)

    def _buttons_journal_path(self) -> str:
        """Where the button-delivery journal lives: beside the
        form store, in the adapter's own durable store
        directory (one JSON row per button-carrying send/edit)."""
        return os.path.join(self._outbox_dir,
                            "whatsapp_buttons_journal.jsonl")

    def _journal_buttons(self, *, direction: str, chat: ChatRef,
                         buttons: Any, declared: bool,
                         derived: bool, output_kind: str | None,
                         form: str) -> None:
        """Append one journal row for a button-carrying send or
        edit: what was declared vs derived, which output kind
        drove it, the form the bridge reported, and the bridge
        build that sent it. This is the evidence that closes
        the "buttons render on WhatsApp groups" question: the
        row names the delivery path instead of guessing it.
        Never raises: journaling must not break a send."""
        if not buttons:
            return
        try:
            rows = []
            for row in buttons:
                if not row:
                    continue
                rows.append([[str(label), str(data)]
                             for label, data in row])
            # The paginated shape this send asked for: the form
            # plus how many messages the plan spreads it over
            # (a 44-button shop keyboard is native over 42 nav
            # pages, never one 44-row ListMessage).
            reprobe = (direction == "send"
                       and self._buttons_reprobe(chat, buttons))
            requested = self._buttons_requested_form(
                buttons, nav=direction == "send", reprobe=reprobe)
            # A "send" journal entry names the nav plan when the
            # send paged one page at a time (the same decision the
            # send path made, so the count matches what went out);
            # an edit journals the bridge's send-every-page shape
            # instead. The nav key here is a placeholder — the
            # journal counts pages, it never renders one.
            nav_form = (self._nav_paging_form(
                buttons, reprobe=reprobe)
                if direction == "send" else None)
            pages = plan_pages(
                buttons, requested,
                page_size=button_page_size_from_env(),
                overflow=button_overflow_from_env(),
                nav=nav_form is not None,
                nav_key="journal" if nav_form is not None else None)
            entry = {
                "ts": time.time(),
                "adapter": "whatsapp",
                "direction": str(direction or ""),
                "chat": str(getattr(chat, "chat_id", "") or ""),
                "output_kind": str(output_kind or ""),
                "declared": bool(declared),
                "derived": bool(derived),
                "buttons": rows,
                "form": str(form or ""),
                # The form this send ASKED for (the adapter's one
                # policy: text-pinned → "text", list-pinned or
                # over-wide → "list", else native "quick") —
                # beside the form the bridge REPORTED, so a flip
                # is visible in the journal even when the bridge
                # misreports or reports nothing at all
                # ("unknown"). A multi-page plan names its page
                # count in the form itself ("list:5pages") so
                # the pagination is visible at a glance, with
                # the exact plan beside it.
                "requested_form": (
                    requested if len(pages) <= 1 else
                    f"{requested}:{len(pages)}pages"),
                "requested_pages": len(pages),
                "requested_page_size": clamp_page_size(
                    requested, button_page_size_from_env()),
                "requested_overflow": button_overflow_from_env(),
                # Whether this send paged one page at a time with
                # Next/Back (the page count above is the nav page
                # count then) or blasted every page at once.
                "requested_nav": bool(nav_form is not None),
                "bridge_program": str(self.bridge_program or ""),
                "bridge_build": dict(self.bridge_build or {}),
            }
            # The journal is the first write a fresh outbox
            # ever sees (an edit journals before any send
            # persists the form store) — create the directory
            # like _save_buttons_form does, or the row is lost
            # to a silent FileNotFoundError.
            journal_path = self._buttons_journal_path()
            os.makedirs(os.path.dirname(journal_path) or ".",
                        exist_ok=True)
            with open(journal_path, "a",
                      encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
        except Exception as exc:  # noqa: BLE001 - journal only
            record_failure(
                "whatsapp.WhatsAppAdapter._journal_buttons", exc)

    # ── next/back page sessions ───────────────────────────────────
    # A paged menu goes out one page at a time: page 1 rides the
    # menu's own send, the rest of the keyboard waits in this
    # durable store (one session per menu per chat) until a
    # Next/Back tap asks for it. The store is JSON beside the
    # outbox, like the form store and the journal — a restart
    # must not strand a menu mid-walk.
    def _button_pages_path(self) -> str:
        """Where the paged-menu sessions live."""
        return os.path.join(self._outbox_dir,
                            "whatsapp_button_pages.json")

    def _button_page_ttl_s(self) -> float:
        """Seconds a page session stays walkable: the
        NM_WA_BUTTON_PAGE_TTL_HOURS env (default 24, 0 = never
        expires; garbage keeps the default)."""
        raw = str(os.environ.get(ENV_BUTTON_PAGE_TTL_HOURS)
                  or "").strip()
        if not raw:
            return DEFAULT_BUTTON_PAGE_TTL_HOURS * 3600.0
        try:
            hours = float(raw)
        except ValueError:
            return DEFAULT_BUTTON_PAGE_TTL_HOURS * 3600.0
        return hours * 3600.0 if hours > 0 else 0.0

    def _button_page_session_cap(self) -> int:
        """How many page sessions the store keeps: the
        NM_WA_BUTTON_PAGE_SESSIONS env (default 0 = unlimited —
        any limit here is the owner's choice, never a hidden
        cap; garbage or negative keeps the default)."""
        raw = str(os.environ.get(ENV_BUTTON_PAGE_SESSIONS)
                  or "").strip()
        if not raw:
            return DEFAULT_BUTTON_PAGE_SESSIONS
        try:
            cap = int(raw)
        except ValueError:
            return DEFAULT_BUTTON_PAGE_SESSIONS
        return cap if cap > 0 else DEFAULT_BUTTON_PAGE_SESSIONS

    def _button_pages_guard(self) -> threading.RLock:
        """The page-session lock, lazily minted for partially
        constructed adapters (tests that skip __init__)."""
        lock = getattr(self, "_button_pages_lock", None)
        if lock is None:
            lock = self._button_pages_lock = threading.RLock()
        return lock

    def _load_button_pages(self) -> dict[str, Any]:
        """The page-session store with expired sessions pruned.
        A missing or corrupt store reads as empty — a lost
        session only ever costs a tap its page (the tap falls
        through to the handler), never a send or a startup."""
        with self._button_pages_guard():
            return self._load_button_pages_locked()

    def _load_button_pages_locked(self) -> dict[str, Any]:
        path = self._button_pages_path()
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return {}
        except Exception as exc:  # noqa: BLE001 - corrupt store: empty
            record_failure(
                "whatsapp.WhatsAppAdapter._load_button_pages", exc)
            return {}
        sessions = (data or {}).get("sessions") or {}
        if not isinstance(sessions, dict):
            return {}
        ttl = self._button_page_ttl_s()
        now = time.time()
        kept: dict[str, Any] = {}
        for key, session in sessions.items():
            if not isinstance(session, dict):
                continue
            if ttl > 0:
                try:
                    created = float(session.get("created") or 0)
                except (TypeError, ValueError):
                    created = 0.0
                if created and now - created > ttl:
                    continue
            kept[str(key)] = session
        return kept

    def _save_button_pages(self, sessions: dict[str, Any]) -> bool:
        """Persist the page-session store atomically (tmp +
        fsync + os.replace under the store lock). Returns
        whether the write landed; never raises — a lost write
        only ever costs a later tap its page, and the caller
        that minted a session falls back instead of handing
        out a key no tap can resolve (wave 81)."""
        with self._button_pages_guard():
            path = self._button_pages_path()
            tmp = (f"{path}.tmp.{os.getpid()}"
                   f".{threading.get_ident()}")
            try:
                os.makedirs(os.path.dirname(path) or ".",
                            exist_ok=True)
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump({"sessions": sessions}, fh)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, path)
                return True
            except Exception as exc:  # noqa: BLE001 - store only
                record_failure(
                    "whatsapp.WhatsAppAdapter._save_button_pages",
                    exc)
                return False

    def _open_button_page_session(
            self, chat: ChatRef, text: str, buttons: Any,
            form: str) -> str:
        """Open a page session for a wide keyboard and return its
        key ("" when the store could not be written — the caller
        then sends the keyboard the old way instead of breaking
        the send). The session keeps the whole keyboard, the
        screen's body and title, and the form, so any page of the
        same screen re-renders from it. Load/modify/save is one
        locked step: concurrent menu opens in other chats keep
        their sessions (wave 81)."""
        try:
            with self._button_pages_guard():
                sessions = self._load_button_pages_locked()
                # 64-bit key (breaker A): the token is the only
                # handle a tap carries, and a colliding mint
                # must never overwrite another chat's session —
                # it fails open (caller sends the old way).
                key = ""
                for _ in range(16):
                    candidate = secrets.token_hex(8)
                    if candidate not in sessions:
                        key = candidate
                        break
                if not key:
                    return ""
                title = ""
                for line in str(text or "").splitlines():
                    if line.strip():
                        title = line.strip()[:80]
                        break
                now = time.time()
                sessions[key] = {
                    "chat_id": self._jid(chat),
                    # Wave 82 nav isolation: the member whose turn
                    # opened this menu. A tap/typed key from a
                    # different member of the same group does not
                    # walk (or read) this session. "" when the
                    # opener is unknown (proactive send) — legacy
                    # sessions likewise stay walkable.
                    "owner_sender": str(
                        (getattr(self, "_last_sender", None)
                         or {}).get(_canonical_jid(
                             chat.chat_id, chat.kind), "")),
                    "current_page": 1,
                    "title": title,
                    "body": str(text or ""),
                    "buttons": [[str(label), str(data)]
                                for label, data
                                in flatten_buttons(buttons)],
                    "form": str(form or "list"),
                    "page_size": clamp_page_size(
                        form, button_page_size_from_env()),
                    "created": now,
                    # Where the walk currently stands and when
                    # it last moved — a typed plain word
                    # ("next") carries no session key, so it
                    # resolves against the freshest session in
                    # the chat and moves from THIS page
                    # (wave 81 breaker slice B).
                    "page": 1,
                    "updated": now,
                }
                cap = self._button_page_session_cap()
                if cap and len(sessions) > cap:
                    ordered = sorted(
                        sessions.items(),
                        key=lambda kv: float(
                            (kv[1] or {}).get("created") or 0))
                    excess = len(sessions) - cap
                    mine = _canonical_jid(
                        sessions[key].get("chat_id"))
                    # Evict this chat's own oldest menus first:
                    # one chat opening menus must not evict
                    # another chat's only walkable page while it
                    # still holds older ones of its own.
                    candidates = [
                        k for k, v in ordered if k != key
                        and _canonical_jid(
                            (v or {}).get("chat_id")) == mine]
                    candidates += [
                        k for k, _v in ordered
                        if k != key and k not in candidates]
                    for old_key in candidates[:excess]:
                        sessions.pop(old_key, None)
                if not self._save_button_pages(sessions):
                    return ""
                return key
        except Exception as exc:  # noqa: BLE001 - session never breaks a send
            record_failure(
                "whatsapp.WhatsAppAdapter._open_button_page_session",
                exc)
            return ""

    def _send_button_page(self, chat: ChatRef, key: str,
                          page: int, *, sender_id: str = "",
                          sender_alt: str = "") -> bool:
        """Render page ``page`` of a stored session into the chat:
        the screen's own body on page 1, its title plus the
        ``continued i/n`` line after, and that page's buttons
        (items + Next/Back) as one native-or-list message. True
        when the tap is consumed — the page landed, is queued
        for its one delivery, or its dispatch is unconfirmed
        (falling through would double-handle it); False when
        there is no such session/page or the render definitively
        failed — the tap then falls through to the handler
        instead of being silently swallowed (wave 81). The store
        lock is never held across the send."""
        try:
            with self._button_pages_guard():
                sessions = self._load_button_pages_locked()
                session = sessions.get(key)
                if not isinstance(session, dict):
                    return False
                session_chat = _canonical_jid(
                    session.get("chat_id"))
                if session_chat != _canonical_jid(
                        self._jid(chat), chat.kind):
                    return False
                owner = str(session.get("owner_sender") or "")
                if owner and sender_id and not \
                        self._is_own_jid(sender_id) and \
                        _canonical_jid(owner) not in \
                        {_canonical_jid(one) for one in
                         (sender_id, sender_alt) if one}:
                    # Another member's menu (wave 82, canonical
                    # identity breaker A): not theirs to walk.
                    return False
                # DM sender binding (breaker A): a frame
                # addressed to this chat but sent by a third
                # party is not this chat's tap.  The peer (any
                # alias form), the owner, and the legacy
                # no-sender shape tap; group menus stay public
                # to the room that received them.
                if sender_id and session_chat.endswith(
                        ("@s.whatsapp.net", "@lid")):
                    senders = [sender_id, sender_alt]
                    if not any(
                            _canonical_jid(one) == session_chat
                            or self._is_own_jid(one)
                            for one in senders if one):
                        return False
                ttl = self._button_page_ttl_s()
                try:
                    created = float(session.get("created") or 0)
                except (TypeError, ValueError):
                    created = 0.0
                if ttl > 0 and created and \
                        time.time() - created > ttl:
                    sessions.pop(key, None)
                    self._save_button_pages(sessions)
                    return False
                session = dict(session)
            form = str(session.get("form") or "list")
            try:
                page_size = int(session.get("page_size") or 0)
            except (TypeError, ValueError):
                page_size = 0
            pages = plan_pages(
                session.get("buttons") or [], form,
                page_size=page_size or None,
                overflow="paginate", nav=True, nav_key=key)
            if page < 1 or page > len(pages):
                return False
            wanted = pages[page - 1]
            title = str(session.get("title") or "")
            if page == 1:
                body = str(session.get("body") or title)
            elif title:
                body = (f"{title}\n"
                        f"{continued_body(page, len(pages))}")
            else:
                body = continued_body(page, len(pages))
            # A nav page exists only because native/list was
            # attempted; rendering it as text would print the
            # wa_page token (wave 48). Pin the session's own
            # form for this render — fallback to text lines
            # happens only if the bridge actually refuses it,
            # and the bridges filter nav data from those lines.
            result = self.send(
                chat, body,
                buttons=[[pair for pair in wanted.buttons]],
                output_kind="wa_page_nav",
                buttons_form=("list" if form == "list"
                              else "quick"))
            consumed = bool(
                result.ok
                or getattr(result, "queued", False)
                or getattr(result, "delivery_unknown", False))
            if consumed:
                # Stamp where the walk stands, so a typed plain
                # word moves from the page actually on screen —
                # never a stale page 1 after taps walked ahead.
                try:
                    with self._button_pages_guard():
                        sessions = \
                            self._load_button_pages_locked()
                        current = sessions.get(key)
                        if isinstance(current, dict):
                            current["page"] = page
                            current["current_page"] = page
                            current["updated"] = time.time()
                            if sender_id and not current.get(
                                    "owner_sender"):
                                current["owner_sender"] = sender_id
                            self._save_button_pages(sessions)
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "whatsapp.WhatsAppAdapter"
                        "._send_button_page.stamp", exc)
            if result.ok:
                # The nav tap was a walk, not a command — it must
                # not lend its text as the origin of the next
                # derived keyboard (the stale-origin guard).
                chat_id = _canonical_jid(
                    getattr(chat, "chat_id", ""),
                    str(getattr(chat, "kind", "") or ""))
                self._last_command.pop(chat_id, None)
                self._last_inbound_was_command[chat_id] = False
                return True
            return consumed
        except Exception as exc:  # noqa: BLE001 - nav never breaks intake
            record_failure(
                "whatsapp.WhatsAppAdapter._send_button_page", exc)
            return False

    # ── nav lane (wave 81: renders off the reader thread) ─────
    def _nav_lane(self) -> Any:
        """The per-chat FIFO lane nav renders ride. Private
        threads (farm=False): a render blocks waiting for a
        bridge ack, and that wait must own a real thread the
        reader can feed — never the reader itself."""
        executor = getattr(self, "_nav_executor", None)
        if executor is not None:
            return executor
        lock = getattr(self, "_nav_executor_lock", None)
        if lock is None:
            lock = self._nav_executor_lock = threading.Lock()
        with lock:
            if getattr(self, "_nav_executor", None) is None:
                from ...core.lanes import PriorityLaneExecutor

                self._nav_executor = PriorityLaneExecutor(
                    workers=8, interactive_reserve=2,
                    thread_name_prefix="wa-nav", farm=False,
                    work_kind="io")
            return self._nav_executor

    def _submit_nav(self, chat: ChatRef, job: Any) -> bool:
        """Queue one nav job on its chat's lane (FIFO per chat,
        parallel across chats). False only when no lane/thread
        could take it — the caller then falls through to the
        handler rather than rendering on the reader."""
        futures = getattr(self, "_nav_futures", None)
        if futures is None:
            futures = self._nav_futures = set()
        lock = getattr(self, "_nav_futures_lock", None)
        if lock is None:
            lock = self._nav_futures_lock = threading.Lock()

        def _track(future: Any) -> None:
            with lock:
                futures.add(future)

            def _done(done: Any) -> None:
                with lock:
                    futures.discard(done)

            future.add_done_callback(_done)

        try:
            future = self._nav_lane().submit(
                job, priority=0,
                key="wa-nav:" + _canonical_jid(
                    self._jid(chat), chat.kind))
        except Exception as exc:  # noqa: BLE001 - lane fallback below
            record_failure(
                "whatsapp.WhatsAppAdapter._submit_nav", exc)
            from concurrent.futures import Future

            future = Future()

            def _run() -> None:
                try:
                    job()
                except BaseException as job_exc:  # noqa: BLE001
                    future.set_exception(job_exc)
                else:
                    future.set_result(None)

            _track(future)
            try:
                threading.Thread(
                    target=_run, name="wa-nav-fallback",
                    daemon=True).start()
                return True
            except Exception as exc2:  # noqa: BLE001
                future.cancel()
                record_failure(
                    "whatsapp.WhatsAppAdapter._submit_nav.thread",
                    exc2)
                return False
        _track(future)
        return True

    def _wait_nav_idle(self, timeout: float = 5.0) -> bool:
        """Wait until queued nav renders finish (tests, shutdown
        drain). True when idle within ``timeout``."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            lock = getattr(self, "_nav_futures_lock", None)
            if lock is None:
                snapshot = list(
                    getattr(self, "_nav_futures", ()) or ())
            else:
                with lock:
                    snapshot = list(
                        getattr(self, "_nav_futures", ()) or ())
            futures = [f for f in snapshot if not f.done()]
            if not futures:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            for future in futures:
                # Job errors are ledgered in-job; a timeout here just
                # means the nav job outlived the drain budget.
                with contextlib.suppress(Exception):
                    future.result(timeout=min(remaining, 0.5))

    def stop(self) -> None:  # type: ignore[override]
        super().stop()
        executor = getattr(self, "_nav_executor", None)
        if executor is not None:
            self._nav_executor = None
            try:
                executor.shutdown(wait=False)
            except Exception as exc:  # noqa: BLE001
                record_failure(
                    "whatsapp.WhatsAppAdapter.stop.nav", exc)

    #: How long after a menu was last walked plain words still
    #: move it. Past this, "next" is conversation again.
    _PLAIN_NAV_WINDOW_S = 1800.0

    def _resolve_plain_nav(
            self, chat: ChatRef, sender_id: str,
            plain: tuple[str, int], *,
            sender_alt: str = "",
            from_owner: bool = False) -> tuple[str, int] | None:
        """``(key, page)`` a plain-word move targets, or None.

        The freshest session in this chat that this sender may
        walk (their own, or an ownerless legacy/proactive one —
        but in a group an ownerless session is NOT claimed by a
        plain word: any member typing "next" would walk a menu
        meant for whoever it was sent to; ownerless plain-word
        walking is DM-only, where the chat itself is the
        isolation). The target page must exist."""
        try:
            with self._button_pages_guard():
                sessions = self._load_button_pages_locked()
            now = time.time()
            # Union window: env kill switch (breaker) capped by
            # the stricter 30-minute wave-82 window.
            window = min(plain_nav_window_s_from_env(),
                         self._PLAIN_NAV_WINDOW_S)
            if window <= 0:
                return None
            chat_scope = _canonical_jid(
                self._jid(chat), getattr(chat, "kind", ""))
            senders = {_canonical_jid(one) for one in
                       (sender_id, sender_alt) if one}
            best: tuple[float, str, dict[str, Any]] | None = None
            for key, session in sessions.items():
                if not isinstance(session, dict):
                    continue
                if _canonical_jid(session.get("chat_id")) != \
                        chat_scope:
                    continue
                owner = str(session.get("owner_sender") or "")
                if owner:
                    if not from_owner and \
                            _canonical_jid(owner) not in senders:
                        continue
                elif chat_scope.endswith(
                        ("@g.us", "@newsletter")) \
                        and not from_owner:
                    continue
                try:
                    stamp = float(session.get("updated")
                                  or session.get("created") or 0)
                except (TypeError, ValueError):
                    stamp = 0.0
                if not stamp or stamp > now or now - stamp > window:
                    continue
                if best is None or stamp > best[0]:
                    best = (stamp, str(key), session)
            if best is None:
                return None
            _stamp, key, session = best
            form = str(session.get("form") or "list")
            try:
                page_size = int(session.get("page_size") or 0)
            except (TypeError, ValueError):
                page_size = 0
            pages = plan_pages(
                session.get("buttons") or [], form,
                page_size=page_size or None,
                overflow="paginate", nav=True, nav_key=key)
            try:
                current = int(session.get("current_page")
                              or session.get("page") or 1)
            except (TypeError, ValueError):
                current = 1
            move, absolute = plain
            target = (current + 1 if move == "next"
                      else current - 1 if move == "back"
                      else absolute)
            if target < 1 or target > len(pages):
                return None
            return (key, target)
        except Exception as exc:  # noqa: BLE001 - nav never breaks intake
            record_failure(
                "whatsapp.WhatsAppAdapter._resolve_plain_nav", exc)
            return None

    def _handle_page_nav(self, message: Any,
                         handler: Any = None) -> bool:
        """Consume a next/back navigation tap: queue the
        re-render of the requested page on the nav lane and
        return True immediately — the reader thread that
        delivered this tap is the only thread that can deliver
        the render send's bridge ack, so it must never wait on
        the render (wave 81). False when the turn is not a nav
        tap at all. When the lane finds no session/page (or the
        render definitively fails) the turn is delivered to
        ``handler`` from the lane — an unknown command,
        honestly, never a silent swallow; with no handler the
        render is still attempted and its verdict dropped."""
        try:
            text = str(getattr(message, "text", "") or "")
            parsed = parse_nav_data(text)
            chat = getattr(message, "chat", None)
            if chat is None:
                return False
            sender_id = str(getattr(message, "sender_id", "")
                            or "")
            if parsed is None:
                # Plain words walk the menu too (wave 82):
                # "next" / "back" / "page 3" typed in the chat
                # move the freshest page session THIS member
                # owns in THIS chat — never another member's,
                # never a stale one (30-minute plain-word
                # window; the rows themselves live by the
                # session TTL). No live session, or the move
                # leaves the page range: not navigation, the
                # turn is conversation and falls through.
                # Slash form is the command route's (breaker);
                # parse_plain_nav tolerates it as a parser, the
                # handler must not hijack commands.
                if text.strip().startswith("/"):
                    return False
                plain = parse_plain_nav(text)
                if plain is None:
                    return False
                _meta0 = getattr(message, "meta", None) or {}
                resolved = self._resolve_plain_nav(
                    chat, sender_id, plain,
                    sender_alt=str(_meta0.get("sender_alt_id")
                                   or "") if isinstance(
                                       _meta0, dict) else "",
                    from_owner=bool(isinstance(_meta0, dict)
                                    and _meta0.get("from_owner")))
                if resolved is None:
                    return False
                parsed = resolved
                plain_move = plain
            key, page = parsed
            if parsed is not None and \
                    parse_nav_data(text) is None:
                pass  # plain_move set above
            else:
                plain_move = None

            sender_id = str(
                getattr(message, "sender_id", "") or "")
            meta = getattr(message, "meta", None) or {}
            sender_alt = str(
                meta.get("sender_alt_id") or "") \
                if isinstance(meta, dict) else ""

            def _job() -> None:
                try:
                    target = page
                    if plain_move is not None and \
                            plain_move[0] in ("next", "back"):
                        # Lane-time re-resolve (breaker rapid
                        # double-next): move from where the
                        # previous word landed, not intake page.
                        again = self._resolve_plain_nav(
                            chat, sender_id, plain_move,
                            sender_alt=sender_alt,
                            from_owner=bool(
                                isinstance(meta, dict)
                                and meta.get("from_owner")))
                        if again is None or again[0] != key:
                            raise LookupError(key)
                        target = again[1]
                    if self._send_button_page(
                            chat, key, target,
                            sender_id=sender_id,
                            sender_alt=sender_alt):
                        return
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "whatsapp.WhatsAppAdapter._handle_page_nav"
                        ".job", exc)
                if handler is not None:
                    ChatAdapter._deliver(self, handler, message)

            return self._submit_nav(chat, _job)
        except Exception as exc:  # noqa: BLE001 - nav never breaks intake
            record_failure(
                "whatsapp.WhatsAppAdapter._handle_page_nav", exc)
            return False

    def _handle_plain_page_word(self, message: Any,
                                handler: Any = None) -> bool:
        """Consume a typed plain-word page move ("next", "back",
        "prev", "page 2" — no slash) against the freshest page
        session in this chat (wave 81 breaker slice B: plain
        words used to fall through to the brain and the page
        never moved).

        The guards are the feature — a bare word carries no
        session key, so it moves a page ONLY when every one
        holds, and otherwise the turn is honest chat for the
        handler: the whole message is the word (a sentence
        containing "next" never parses; a bare number is the
        pick mechanism's, a slash form the command route's);
        a session exists in THIS chat and was touched inside
        the plain-word window (a stale menu must not hijack
        tomorrow's "next" — its tap still works for the full
        session TTL); and in a group/channel the word is the
        owner's (another member's "next" is conversation, not
        navigation — a DM's sole peer is the menu's audience,
        same as their tap). Boundaries clamp and re-render the
        current page: feedback, never a wrap or a deadlock.
        The render rides the nav lane like a tap; if it finds
        no session/page after all, the turn falls through to
        ``handler`` from the lane, never silently swallowed."""
        try:
            parsed = parse_plain_page_word(
                getattr(message, "text", ""))
            if parsed is None:
                return False
            chat = getattr(message, "chat", None)
            if chat is None:
                return False
            # Namespace from the JID, not the claimed kind
            # (breaker A): a group JID labelled "dm" still
            # needs the owner's word.
            chat_scope = _canonical_jid(
                self._jid(chat), getattr(chat, "kind", ""))
            if chat_scope.endswith(("@g.us", "@newsletter")):
                meta = getattr(message, "meta", None)
                if not (isinstance(meta, dict)
                        and meta.get("from_owner")):
                    return False
            window = plain_nav_window_s_from_env()
            if window <= 0:
                return False
            jid = chat_scope
            now = time.time()
            best_key = ""
            best: dict[str, Any] | None = None
            best_stamp = 0.0
            with self._button_pages_guard():
                sessions = self._load_button_pages_locked()
            for key, session in sessions.items():
                if not isinstance(session, dict):
                    continue
                if _canonical_jid(session.get("chat_id")) != jid:
                    continue
                try:
                    stamp = float(session.get("updated")
                                  or session.get("created")
                                  or 0)
                except (TypeError, ValueError):
                    stamp = 0.0
                if not stamp or now - stamp > window:
                    continue
                if stamp >= best_stamp:
                    best_key, best, best_stamp = \
                        key, session, stamp
            if best is None:
                return False
            move, wanted = parsed

            def _job() -> None:
                try:
                    # Resolve the target HERE, on the lane, from
                    # the session as it stands when this word's
                    # turn comes: two rapid "next"s queue FIFO,
                    # and the second must move from where the
                    # first landed — an intake-time read renders
                    # the same page twice (stale-page deadlock).
                    with self._button_pages_guard():
                        session = \
                            self._load_button_pages_locked() \
                            .get(best_key)
                    if not isinstance(session, dict) or \
                            _canonical_jid(
                                session.get("chat_id")) != jid:
                        raise LookupError(best_key)
                    form = str(session.get("form") or "list")
                    try:
                        page_size = int(
                            session.get("page_size") or 0)
                    except (TypeError, ValueError):
                        page_size = 0
                    pages = plan_pages(
                        session.get("buttons") or [], form,
                        page_size=page_size or None,
                        overflow="paginate", nav=True,
                        nav_key=best_key)
                    if not pages:
                        raise LookupError(best_key)
                    try:
                        current = int(session.get("page") or 1)
                    except (TypeError, ValueError):
                        current = 1
                    current = min(max(1, current), len(pages))
                    if move == "next":
                        target = current + 1
                    elif move == "back":
                        target = current - 1
                    else:
                        target = int(wanted or current)
                    target = min(max(1, target), len(pages))
                    if self._send_button_page(
                            chat, best_key, target,
                            sender_id=str(getattr(
                                message, "sender_id", "")
                                or "")):
                        return
                except LookupError:
                    pass  # session vanished: honest fall-through
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "whatsapp.WhatsAppAdapter"
                        "._handle_plain_page_word.job", exc)
                if handler is not None:
                    ChatAdapter._deliver(self, handler, message)

            return self._submit_nav(chat, _job)
        except Exception as exc:  # noqa: BLE001 - nav never breaks intake
            record_failure(
                "whatsapp.WhatsAppAdapter._handle_plain_page_word",
                exc)
            return False

    # ── the keyboard form policy (one seam) ─────────────────────
    def _buttons_list_form(self, buttons: Any) -> bool:
        """True when a declared keyboard must go out in the
        bridges' LIST form — the adapter's ONE form policy. Every
        WhatsApp delivery path that carries a keyboard decides
        through here, never per call site: text sends
        (:meth:`_send_text_outcome`, which the outbox flush also
        funnels through), keyboard edits (:meth:`edit_message`),
        and media ride-alongs (:meth:`send_media`).

        Two independent grounds, either sufficient:

        * the persisted per-account preference is "list" — the
          owner's pin, or the learned evidence that quick_reply
          degrades on this account (see :meth:`_note_buttons_form`);
        * the keyboard carries more buttons than WhatsApp's
          native quick_reply set holds (three) and next/back
          navigation does not apply (navigation off, text
          overflow, or a page size below 3). A wider keyboard
          with navigation off goes list — paginated by the
          bridges into ListMessages of at most 10 rows TOTAL
          each (Meta's cap), so every row stays tappable
          however wide the keyboard is; the draft card's
          Edit/Discard and the session menu's sections were the
          demotion bug this policy ends. With navigation on (the
          default) a keyboard wider than a list page (>10) pages
          one list at a time — nine rows plus Next/Back — while
          4–10 buttons ride one whole list (wave 81: list is the
          default nav form for >3 buttons; native 2/1/2 paging
          is explicit NM_WA_BUTTON_NAV_FORM=native opt-in).

        A "text" preference outranks both grounds: the evidence
        ladder already walked past list on this account, so
        even a wide keyboard rides as copyable lines.

        Keyboards of three or fewer with no preference in
        force keep the native quick_reply form — the same
        single InteractiveMessage as before pagination.
        """
        return self._buttons_requested_form(buttons) == "list"

    def _nav_paging_form(self, buttons: Any, *,
                         reprobe: bool = False) -> str | None:
        """The requested form one-page-at-a-time navigation uses
        for this keyboard, or None when nav paging does not
        apply: navigation off (NM_WA_BUTTON_NAV), text overflow,
        a text-pinned account, a keyboard that fits on one page,
        or a page size below 3 (no room for a nav button beside
        an item). A pinned list preference pages in the list
        form; otherwise the configured nav form
        (NM_WA_BUTTON_NAV_FORM — list by default since wave 81,
        so a >3-button keyboard is one list or list pages of
        nine rows + Next/Back, never a 2/1/2 native walk; the
        returned name
        is the requested-form name (\"quick\" for native),
        matching :meth:`_buttons_requested_form`."""
        if not buttons:
            return None
        if not button_nav_from_env():
            return None
        if button_overflow_from_env() != "paginate":
            return None
        if self._buttons_form_pref == "text" and not reprobe:
            return None
        form = ("list" if self._buttons_form_pref == "list"
                else button_nav_form_from_env())
        flat = flatten_buttons(buttons)
        size = clamp_page_size(form, button_page_size_from_env())
        if size < 3 or len(flat) <= size:
            return None
        return "quick" if form == "native" else "list"

    def _buttons_requested_form(self, buttons: Any, *,
                                nav: bool = True,
                                override: str = "",
                                reprobe: bool = False) -> str:
        """The form a keyboard goes out in — the adapter's ONE
        policy, named: "text" when the evidence ladder (or the
        owner's pin) put the account there, the nav form
        ("quick" native or "list") when next/back paging
        applies to a wide keyboard, "list" when the preference
        is list or (with navigation off) the keyboard is wider
        than native's three, else native "quick".

        ``nav=False`` is the edit path's override: an edit
        hands the whole keyboard to the bridge for its own
        send-every-page pagination (there is no page session
        behind an edit), so the nav form must not apply there.
        """
        if not buttons:
            return "quick"
        if override in ("quick", "list", "text"):
            # Wave 32: an authored form (the producer declared a
            # quick-reply vs list spec — e.g. the deployment
            # buttons probe) outranks the account preference and
            # the width guess for THIS send only. The evidence
            # ladder still learns from the reported form; the
            # preference itself is not rewritten by an override.
            return override
        if self._buttons_form_pref == "text" and not reprobe:
            return "text"
        # Wave 48 reprobe: a learned (unpinned) "text" preference
        # is stale inference — no tap is not a failed route — so
        # the self-chat / help send attempts native/list first
        # and only an actual bridge degradation on THIS send
        # falls back to text lines.
        nav_form = (self._nav_paging_form(buttons, reprobe=reprobe)
                    if nav else None)
        if nav_form is not None:
            return nav_form
        if self._buttons_form_pref == "list":
            return "list"
        return ("list"
                if sum(len(row) for row in buttons if row) > 3
                else "quick")

    #: Origins whose keyboard always reprobes native/list past
    #: a learned text verdict (wave 48 live bug: WA self-chat
    #: /help plain list). Help everywhere + self-chat anything.
    _REPROBE_ORIGINS = frozenset(
        {"help", "list", "menu", "commands"})

    def _buttons_reprobe(self, chat: ChatRef, buttons: Any, *,
                         origin_command: str | None = None) -> bool:
        """True when this send must attempt native/list buttons
        first despite a learned "text" preference. Wave 48
        scoped this to self-chat/help; wave 68 audit: the
        learned verdict is stale inference on EVERY surface
        (no tap != route failure, in any chat, for any
        command — media, edits and outbox flushes included),
        so every button-carrying send reprobes. Plain text
        remains only that send's fallback on an actual bridge
        degradation. An owner-pinned text preference is
        honoured — that is an instruction, not inference.
        Never raises."""
        try:
            return bool(buttons) \
                and self._buttons_form_pref == "text" \
                and not self._buttons_form_pinned
        except Exception as exc:  # noqa: BLE001 - policy never breaks a send
            record_failure(
                "whatsapp.WhatsAppAdapter._buttons_reprobe", exc)
            return False

    def _buttons_wire_fields(self, buttons: Any, *,
                             nav: bool = True,
                             override: str = "",
                             reprobe: bool = False) -> dict[str, Any]:
        """The bridge-request fields that carry the form policy
        for one keyboard: ``buttons_style`` when the form is
        not native, plus the pagination contract —
        ``buttons_overflow`` (paginate|text, env-configured)
        and ``buttons_page_size`` (env-configured, clamped to
        the form's platform ceiling: list ≤ 10, native ≤ 3) —
        so both bridges page identically to the planner in
        :mod:`.button_pagination`. A ≤3 native keyboard with
        no preference still produces the identical single
        InteractiveMessage; the fields only name the defaults
        the bridges already apply. ``nav=False`` is the edit
        path's override (see :meth:`_buttons_requested_form`).
        """
        requested = self._buttons_requested_form(
            buttons, nav=nav, override=override, reprobe=reprobe)
        fields: dict[str, Any] = {}
        if requested in ("list", "text"):
            fields["buttons_style"] = requested
        fields["buttons_overflow"] = button_overflow_from_env()
        fields["buttons_page_size"] = clamp_page_size(
            requested, button_page_size_from_env())
        return fields

    def _buttons_form_store_path(self) -> str:
        """Where the button-form evidence persists: beside the
        outbox, in the adapter's own durable store directory."""
        return os.path.join(self._outbox_dir,
                            "whatsapp_buttons_form.json")

    def _load_buttons_form(self) -> None:
        """Restore the persisted button-form evidence at startup.

        A missing store is the honest unprobed default (quick_reply,
        no evidence yet). A corrupt one is journaled and also lands
        on the default — never a startup failure, and never a
        silent reset of LEARNED evidence: when a persisted list
        preference is restored, the restore is logged, so "the form
        reverted" vs "the form was never learned" stay
        distinguishable in the journal."""
        try:
            with open(self._buttons_form_store_path(),
                      encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return
        except Exception as exc:  # noqa: BLE001 - corrupt store: default + journal
            record_failure(
                "whatsapp.WhatsAppAdapter._load_buttons_form", exc)
            return
        pref = str((data or {}).get("preference") or "")
        if pref in ("", "list", "text"):
            self._buttons_form_pref = pref
        # Legacy stores carry no pin source: treat as learned
        # (wave 48) so a stale ladder verdict self-heals via
        # the self-chat/help reprobe instead of pinning plain
        # text forever. An owner pin re-persists as pinned.
        self._buttons_form_pinned = bool(
            (data or {}).get("pinned")) and bool(pref)
        last = str((data or {}).get("last_form") or "")
        if last:
            self._last_buttons_form = last
        proven = (data or {}).get("proven")
        if isinstance(proven, bool):
            self._buttons_form_proven = proven
        try:
            unacked = int((data or {}).get("unacked_interactive") or 0)
        except (TypeError, ValueError):
            unacked = 0
        self._buttons_unacked_interactive = max(0, unacked)
        try:
            unacked_list = int(
                (data or {}).get("unacked_list") or 0)
        except (TypeError, ValueError):
            unacked_list = 0
        self._buttons_unacked_list = max(0, unacked_list)
        if self._buttons_form_pref in ("list", "text"):
            _log.info("whatsapp: restored the persisted button-form "
                      "preference — this account's button sends use "
                      "the %s form (learned evidence, not a guess)",
                      self._buttons_form_pref)

    # ── Baileys safety guard (audit gap R1-19) ────────────────────
    # A personal number that cold-blasts or bursts looks like a bulk
    # sender to WhatsApp, and a ban is usually permanent for that
    # number. The guard (nomorals/social/chat/baileys_guard.py)
    # wraps every outbound message send at _send_cmd: warm-up daily
    # caps, a burst refusal, and a latching stop on the first
    # WhatsApp warning. Its state is durable beside the outbox so
    # a restart never resets the warm-up — a warm-up that resets
    # on every restart is a fake guard.
    def _guard_store_path(self) -> str:
        return os.path.join(self._outbox_dir,
                            "whatsapp_baileys_guard.json")

    def _guard_load(self) -> None:
        """Restore the durable guard state, or start it fresh.

        There is no daily cap anymore (owner order 2026-11-25),
        so there is no session age to seed and no first-seen day
        to track — the guard is the burst window plus the warning
        latch. A state file from an older build may still carry
        ``first_seen_day`` / ``age_assumed`` and pacer daily
        fields; they are read past, never honoured. A corrupt
        state file is journaled and starts fresh, never a startup
        failure."""
        self._guard_lock = threading.Lock()
        self._guard_last_sent_at = 0.0
        data: dict[str, Any] = {}
        try:
            with open(self._guard_store_path(),
                      encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            data = {}
        except Exception as exc:  # noqa: BLE001 - corrupt store: fresh + journal
            record_failure(
                "whatsapp.WhatsAppAdapter._guard_load", exc)
            data = {}
        if not isinstance(data, dict):
            data = {}
        pacer_state = data.get("pacer")
        warning_state = data.get("warning")
        self._pacer = BaileysPacer.from_state(
            pacer_state if isinstance(pacer_state, dict) else {})
        self._warning_detector = WarningDetector.from_state(
            warning_state if isinstance(warning_state, dict) else {})

    def _guard_save(self) -> None:
        """Persist pacer + detector state (atomic tmp+replace).

        Best-effort: a failed write is journaled, never breaks
        the send. Called with _guard_lock held."""
        try:
            path = self._guard_store_path()
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            payload = {
                "pacer": self._pacer.state_dict(),
                "warning": self._warning_detector.state_dict(),
            }
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            os.replace(tmp, path)
        except Exception as exc:  # noqa: BLE001 - guard state is best-effort
            record_failure(
                "whatsapp.WhatsAppAdapter._guard_save", exc)

    def _guard_refusal(self) -> str:
        """The guard's refusal for this send, or "" when it may go.

        Called with _guard_lock held. Wording is deliberate: the
        burst refusal reads TRANSIENT to send_retry ("slow down,
        try again") — the gateway retries with backoff and the
        message goes out seconds later, safe because the refusal
        is pre-dispatch so no duplicate can exist. The latched
        warning reads TERMINAL ("disabled") — the gateway fails
        once, loudly, instead of retrying a send that must not
        happen. There is no daily cap to refuse on anymore."""
        if not self._warning_detector.may_send():
            return ("Baileys safety guard stopped all sends — a "
                    "WhatsApp warning was latched ("
                    + (self._warning_detector.first_warning[:200]
                       or "unknown warning")
                    + "); sending disabled until the owner clears "
                    "it (/pair guard clear)")
        ok, reason = self._pacer.may_send()
        if ok:
            return ""
        return ("Baileys safety guard held this send — "
                + reason + "; slow down, try again shortly")

    def _guard_note_bridge_text(self, text: str) -> None:
        """Feed bridge-side text to the warning detector.

        Called with _guard_lock held. On a trip: loud log +
        failure-ledger entry + durable save, so a refused burst
        is VISIBLE, never silent."""
        if not text:
            return
        tripped = self._warning_detector.note(text)
        if not tripped:
            return
        _log.warning("whatsapp: Baileys warning latched — sends "
                     "stopped: %s", text[:200])
        record_failure("whatsapp.WhatsAppAdapter.baileys_guard",
                       RuntimeError(
                           "WhatsApp warning latched: " + text[:200]))
        self._guard_save()

    def _guard_after_response(self, response: Any) -> None:
        """Account for one guarded dispatch. Called with
        _guard_lock held, after _send_cmd_raw returns.

        Every bridge error text is fed to the warning detector.
        A confirmed send — and an ambiguous one, which may well
        be live — counts in the burst window: under-counting real
        sends is the unsafe direction. A refused (pre-dispatch)
        or cleanly failed send counts nothing."""
        if not isinstance(response, dict):
            return
        err = str(response.get("error") or "")
        if err:
            self._guard_note_bridge_text(err)
        if response.get("ok") or response.get("ambiguous"):
            self._pacer.record_sent()
            self._guard_last_sent_at = time.time()
        self._guard_save()

    def _guard_flush_delay_s(self) -> float:
        """Human-like spacing for outbox replays (bulk path only).

        Interactive sends get the burst gate only — an 8s sleep per
        chunk would wreck live replies. The flush runs on a
        daemon thread, so a short sleep there is invisible.
        Returns 0 when idle, else the remaining human delay."""
        try:
            last = float(getattr(self, "_guard_last_sent_at", 0.0) or 0.0)
            if not last:
                return 0.0
            with self._guard_lock:
                delay = self._pacer.next_delay_s()
            return max(0.0, delay - (time.time() - last))
        except Exception as exc:  # noqa: BLE001 - pacing never blocks a flush
            record_failure(
                "whatsapp.WhatsAppAdapter._guard_flush_delay", exc)
            return 0.0

    def baileys_guard_state(self) -> dict[str, Any]:
        """The guard's live state, for /pair guard and the journal."""
        with self._guard_lock:
            det = self._warning_detector
            return {
                "burst_max": BURST_MAX,
                "burst_window_s": BURST_WINDOW_S,
                "warning_stopped": det.stopped,
                "first_warning": det.first_warning,
                "first_warning_at": det.first_warning_at,
            }

    def clear_baileys_warning(self) -> str:
        """Owner-only: lift the latched warning stop (burst window
        untouched). The latch is a safety stop, not a punishment —
        clearing it is the owner's call, and the clear is logged."""
        with self._guard_lock:
            det = self._warning_detector
            if not det.stopped:
                return ("✅ the Baileys safety guard has no warning "
                        "latched — WhatsApp sends are flowing.")
            warning = det.first_warning
            self._warning_detector = WarningDetector()
            self._guard_save()
        _log.warning("whatsapp: owner cleared the latched Baileys "
                     "warning: %s", warning[:200])
        return ("✅ cleared — WhatsApp sends flow again. The "
                "latched warning was: "
                + (warning[:200] or "unknown"))

    def _save_buttons_form(self) -> None:
        """Persist the button-form evidence, atomically like the
        outbox itself (tmp file + os.replace). Best-effort: a
        failed write is journaled and loses the memory, never
        the send."""
        try:
            path = self._buttons_form_store_path()
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"preference": self._buttons_form_pref,
                           "pinned": self._buttons_form_pinned,
                           "last_form": self._last_buttons_form,
                           "proven": self._buttons_form_proven,
                           "unacked_interactive":
                               self._buttons_unacked_interactive,
                           "unacked_list":
                               self._buttons_unacked_list}, fh)
            os.replace(tmp, path)
        except Exception as exc:  # noqa: BLE001 - persistence is best-effort
            record_failure(
                "whatsapp.WhatsAppAdapter._save_buttons_form", exc)

    def buttons_form_state(self) -> dict[str, Any]:
        """The account's button-form evidence, for /pair buttons:
        the remembered preference, the last reported form, whether
        a tap has ever proven the form in force, and the
        unverified count against its threshold."""
        return {"preference": self._buttons_form_pref or "quick",
                "pinned": self._buttons_form_pinned,
                "last_form": self._last_buttons_form,
                "proven": self._buttons_form_proven,
                "unacked_interactive":
                    self._buttons_unacked_interactive,
                "unverified_threshold": BUTTONS_UNVERIFIED_THRESHOLD,
                "unacked_list": self._buttons_unacked_list,
                "list_unverified_threshold":
                    list_unverified_threshold_from_env(),
                "button_overflow": button_overflow_from_env(),
                "button_page_size": button_page_size_from_env()}

    def set_buttons_form_preference(self, style: str) -> str:
        """Pin the account's button form ("list", "text" or
        "quick") — the owner's explicit override of the
        evidence default, via /pair buttons. Returns the
        preference now in force.

        A pin restarts the evidence: the unverified counts and
        any tap proof belonged to the old form."""
        style = str(style or "").strip().lower()
        self._buttons_form_pref = (
            style if style in ("list", "text") else "")
        self._buttons_form_pinned = bool(self._buttons_form_pref)
        self._buttons_unacked_interactive = 0
        self._buttons_unacked_list = 0
        self._buttons_form_proven = False
        self._save_buttons_form()
        return self._buttons_form_pref or "quick"

    # ── delivery receipts ────────────────────────────────────────────────
    def delivery_status(self, message_id: str) -> dict[str, Any] | None:
        """Last known receipt for a sent message, or None. Never raises."""
        try:
            with self._receipts_lock:
                row = self._receipts.get(str(message_id or ""))
                return dict(row) if row else None
        except Exception as exc:  # noqa: BLE001
            record_failure('whatsapp.WhatsAppAdapter.delivery_status', exc)
            return None

    def _note_receipt(self, message_id: str, status: str) -> None:
        message_id = str(message_id or "")
        if not message_id:
            return
        with self._receipts_lock:
            self._receipts[message_id] = {"status": status, "ts": time.time()}
            if len(self._receipts) > 500:
                # evict oldest
                oldest = sorted(self._receipts.items(),
                                key=lambda kv: kv[1].get("ts", 0.0))[:100]
                for key, _ in oldest:
                    self._receipts.pop(key, None)

    # ── own-send echoes + the self-chat ─────────────────────────────
    def _sent_id_scope(self, chat_id: str) -> str:
        scope = _canonical_jid(chat_id)
        if scope and self._is_own_jid(chat_id):
            return "self-chat"
        return scope

    def _note_sent_id(self, message_id: str,
                      chat_id: str = "") -> None:
        """Remember a bridge-assigned id this adapter just sent,
        scoped to its chat (breaker A): stanza ids are only
        unique inside a chat, so a colliding id in another
        chat is not this send echoing.  An unscoped note (no
        chat known) keeps the legacy any-chat claim."""
        message_id = str(message_id or "")
        if not message_id:
            return
        now = time.time()
        with self._sent_ids_lock:
            self._sent_ids[(self._sent_id_scope(chat_id),
                            message_id)] = now
            if len(self._sent_ids) > 512:
                stale = [k for k, ts in self._sent_ids.items()
                         if now - ts > 600.0]
                for key in stale:
                    self._sent_ids.pop(key, None)
                while len(self._sent_ids) > 512:
                    oldest = min(self._sent_ids,
                                 key=lambda k: self._sent_ids[k])
                    self._sent_ids.pop(oldest, None)

    def _note_sent_ids(self, response: Any,
                       chat_id: str = "") -> None:
        """Remember every id a send reply carries: ``message_id``
        (the first page, the compat key) plus ``message_ids``
        (all pages of a paginated keyboard), so every page's
        own-echo is recognised, not just the first."""
        if not isinstance(response, dict):
            return
        self._note_sent_id(
            str(response.get("message_id") or ""), chat_id)
        ids = response.get("message_ids")
        if isinstance(ids, (list, tuple)):
            for mid in ids:
                self._note_sent_id(str(mid or ""), chat_id)

    def _was_sent_by_me(self, message_id: str,
                        chat_id: str = "") -> bool:
        """True when *message_id* is one of this adapter's own sends
        echoing back through the bridge's own_message feed —
        in the same chat it was sent to (or unscoped, the
        legacy shape)."""
        message_id = str(message_id or "")
        if not message_id:
            return False
        scopes = {self._sent_id_scope(chat_id), ""}
        with self._sent_ids_lock:
            stamps = [self._sent_ids.get((scope, message_id))
                      for scope in scopes]
        return any(ts is not None
                   and (time.time() - ts) <= 600.0
                   for ts in stamps)

    #: How long a dispatch-time content mark can claim an echo.
    _OWN_SEND_MARK_WINDOW_S = 180.0

    def _own_send_mark_key(self, chat_id: str,
                           text: str) -> tuple[str, str]:
        # Canonical chat scope (breaker A): alias forms of one
        # DM share the mark, but a group/LID whose user part
        # equals the DM's digits never claims its echo.  The
        # self-chat's phone/LID forms are one scope, like the
        # redelivery dedupe.
        # Wave 87 (striker F2): bridge-degraded echo appends
        # "• label — /cmd" lines to body; strip that trailing
        # block on both note and check so degraded echo matches.
        _lines = str(text or "").splitlines()
        while _lines and _lines[-1].strip().startswith("•"):
            _lines.pop()
        normalized = " ".join("\n".join(_lines).split())
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        scope = _canonical_jid(chat_id)
        if scope and self._is_own_jid(chat_id):
            scope = "self-chat"
        return (scope, digest)

    def _note_own_send(self, chat_id: str, text: str) -> None:
        """Mark one outbound send's content at dispatch time, so its
        echo is recognised even when the ack (and its message id)
        never lands. Never raises — marking must not break a send."""
        if not chat_id or not str(text or "").strip():
            return
        try:
            key = self._own_send_mark_key(chat_id, text)
            now = time.time()
            with self._own_send_marks_lock:
                self._own_send_marks[key] = now
                if len(self._own_send_marks) > 512:
                    stale = [k for k, ts in self._own_send_marks.items()
                             if now - ts > self._OWN_SEND_MARK_WINDOW_S]
                    for k in stale:
                        self._own_send_marks.pop(k, None)
                    while len(self._own_send_marks) > 512:
                        oldest = min(self._own_send_marks,
                                     key=lambda k:
                                     self._own_send_marks[k])
                        self._own_send_marks.pop(oldest, None)
        except Exception as exc:  # noqa: BLE001 - marking never breaks
            record_failure(
                "whatsapp.WhatsAppAdapter._note_own_send", exc)

    def _was_own_reply(self, chat_id: str, text: str,
                       message_id: str) -> bool:
        """True when an own-account message is Devon's own reply
        echoing back, not the owner typing.

        Two proofs, strongest first: the bridge-assigned id this
        adapter was acked with (``_was_sent_by_me``), then the
        dispatch-time content mark for the same chat. The content
        mark NEVER claims command-shaped text: if Devon once sent
        the literal words "/help" and the owner then types /help in
        the self-chat, the owner's command wins — a guessed echo
        must never eat an explicit command (wave 18: the live
        self-chat /help earned total silence). A command-shaped
        echo with no acked id is therefore treated as the owner's,
        which can at worst re-dispatch once; Devon's reply to it is
        plain text and content-marked, so no loop forms."""
        if self._was_sent_by_me(message_id, chat_id):
            return True
        if not chat_id:
            return False
        if not str(text or "").strip():
            # Wave 87: empty-text interactive/list echo — owner
            # cannot send empty, so a recent own button send in
            # this chat claims it.
            key = self._own_send_mark_key(chat_id, "\x00buttons")
            with self._own_send_marks_lock:
                ts = self._own_send_marks.get(key)
            return ts is not None and \
                (time.time() - ts) <= self._OWN_SEND_MARK_WINDOW_S
        if _is_command_text(text):
            return False
        key = self._own_send_mark_key(chat_id, text)
        with self._own_send_marks_lock:
            ts = self._own_send_marks.get(key)
        return ts is not None and \
            (time.time() - ts) <= self._OWN_SEND_MARK_WINDOW_S

    # ── unconfirmed dispatches (send-once across reconnects) ───────
    #: How long a dispatch with a lost ack stays guarded. Matches the
    #: ``_sent_ids`` window — the bridge's per-chat history reaches
    #: back far beyond it in any chat quiet enough for a lost ack to
    #: matter.
    _UNCONFIRMED_WINDOW_S = 600.0

    def _note_unconfirmed(self, key: tuple[str, str]) -> None:
        now = time.time()
        with self._unconfirmed_lock:
            self._unconfirmed[key] = now
            if len(self._unconfirmed) > 512:
                stale = [k for k, ts in self._unconfirmed.items()
                         if now - ts > self._UNCONFIRMED_WINDOW_S]
                for k in stale:
                    self._unconfirmed.pop(k, None)
                while len(self._unconfirmed) > 512:
                    oldest = min(self._unconfirmed,
                                 key=lambda k: self._unconfirmed[k])
                    self._unconfirmed.pop(oldest, None)

    def _unconfirmed_at(self, key: tuple[str, str]) -> float | None:
        """Dispatch time of an unconfirmed send, or None when the key
        is not (or no longer) guarded."""
        with self._unconfirmed_lock:
            ts = self._unconfirmed.get(key)
        if ts is None or (time.time() - ts) > self._UNCONFIRMED_WINDOW_S:
            return None
        return ts

    def _clear_unconfirmed(self, key: tuple[str, str]) -> None:
        with self._unconfirmed_lock:
            self._unconfirmed.pop(key, None)

    def _history_find_own(self, chat: ChatRef, text: str, *,
                          since: float) -> bool:
        """Ask the bridge's own message store whether a text this
        account sent is already in *chat* — the reconciliation query
        for a dispatch whose ack was lost. The bridge remembers its
        sends independently of this adapter's connection state, so
        the answer survives a reconnect. Best-effort: any failure
        reads as "not found" (holding is the safe direction)."""
        if not self.connected.is_set():
            return False
        try:
            response = self._send_cmd(
                {"cmd": "history", "chat": self._jid(chat), "limit": 50},
                timeout=15)
        except Exception as exc:  # noqa: BLE001 - a failed query finds nothing
            _log.debug("whatsapp history reconcile query failed: %s", exc)
            return False
        if not response.get("ok"):
            return False
        floor_ms = (float(since) - 5.0) * 1000.0
        for entry in response.get("messages") or []:
            if entry.get("incoming"):
                continue
            if str(entry.get("text") or "") != text:
                continue
            try:
                ts_ms = float(entry.get("ts") or 0)
            except (TypeError, ValueError):
                ts_ms = 0.0
            if ts_ms and ts_ms < floor_ms:
                continue
            return True
        return False

    def _reconcile_entry(self, entry: dict[str, Any]) -> str:
        """The one fate for an outbox row dispatched by an earlier
        flush whose outcome was never recorded (see Outbox.flush):

        * ``"sent"`` — the bridge's history shows the message: the
          ack was lost, not the send.
        * ``"held"`` — no trace: the row is NOT re-sent. It may have
          landed; a duplicate in a real group is worse than a held
          row, so ambiguity resolves to holding.
        * ``"unknown"`` — cannot ask right now (bridge down); a
          later flush asks again.

        Media rows resolve to ``"held"`` directly: history cannot
        match them (the bridge's media paths are its own downloads,
        never our source paths), so no honest query exists.
        """
        if not self.connected.is_set():
            return "unknown"
        if str(entry.get("kind") or "text") == "media":
            return "held"
        chat = self._chat_from_entry(entry)
        text = str(entry.get("_dispatched_text") or entry.get("text") or "")
        if not text:
            return "held"
        since = float(entry.get("dispatched_at") or 0.0)
        return ("sent" if self._history_find_own(chat, text, since=since)
                else "held")

    def _own_display_name(self, obj: dict[str, Any]) -> str:
        """The owner's display name for one of his own turns.

        Resolution chain (member-resolution law: every path, ends
        at the identity or an honest label — never an empty name
        that downstream code turns into a placeholder):
        1. the event's own name field (older wire shapes carried
           it flat; the Go bridge carries it as from.name),
        2. the account's WhatsApp profile name, learned from the
           bridge's status events (``user_name``),
        3. the account's own number — his id as the honest label.
        """
        name = str(obj.get("name") or "").strip()
        if not name:
            name = str((obj.get("from") or {}).get("name") or "").strip()
        if not name:
            name = (self.user_name or "").strip()
        if not name:
            name = _jid_user_part(self.user_jid)
        return name

    def _is_own_jid(self, jid: str) -> bool:
        """True when *jid* is one of this account's own identities,
        in any addressing form: device suffixes (``:4``) and the
        ``@c.us`` / ``@s.whatsapp.net`` domain pair are addressing
        detail, not identity — the exact-string match this replaces
        missed ``234…:4@c.us`` against a status-learned
        ``234…@s.whatsapp.net`` and filed the owner's own self-chat
        /help as a stranger DM (wave 18). Domain-aware: an @lid
        form is judged against the account LID, a phone form
        against the phone JID, so a LID user part that happens to
        equal a phone number proves nothing."""
        jid = str(jid or "").strip()
        user = _jid_user_part(jid)
        if not user:
            return False
        if jid.endswith("@lid"):
            return bool(self.user_lid) and \
                user == _jid_user_part(self.user_lid)
        if jid.endswith(("@s.whatsapp.net", "@c.us")):
            return bool(self.user_jid) and \
                user == _jid_user_part(self.user_jid)
        if "@" in jid:
            # Group/channel/broadcast/other namespaces: a user
            # part equal to the owner's number proves nothing
            # (breaker A — 234…@g.us is not the owner).
            return False
        # Bare id = phone form (see _jid): judge it against the
        # phone JID only, never the LID user part.
        return bool(self.user_jid) and \
            user == _jid_user_part(self.user_jid)

    def _learn_own_identity(self, *jids: str) -> None:
        """Learn the account's own identities from a proven-own
        event (an ``own_message`` feed entry, or a ``message``
        whose key says fromMe): the sender of such an event IS the
        paired account, so its JID forms are identity proof of the
        same strength as a status event. Only fills blanks — a
        status event stays authoritative and may replace — so a
        bridge that never reports a LID in status still teaches the
        adapter the LID the first time the owner writes from it,
        instead of the self-chat staying unrecognised (and silent)
        for the whole session."""
        for jid in jids:
            jid = str(jid or "").strip()
            if not jid or not _jid_user_part(jid):
                continue
            if jid.endswith("@lid"):
                if not self.user_lid:
                    self.user_lid = jid
            elif jid.endswith(("@s.whatsapp.net", "@c.us")):
                if not self.user_jid:
                    self.user_jid = jid

    def _is_self_chat(self, chat_id: str, kind: str, *,
                      proven_own: bool = False,
                      sender_id: str = "",
                      sender_alt: str = "") -> bool:
        """True when *chat_id* is this account's own "Message
        yourself" chat: a DM whose JID is one of the account's own
        identities — the phone JID (the ``user`` the bridge reports
        in its status events) or, on LID-migrated accounts, the
        account's LID (``lid`` in the same events): WhatsApp
        addresses the self-chat by whichever identity the account
        lives under, and the LID's user part never equals the
        phone number, so both must be accepted. Groups, channels
        and broadcasts are never the self-chat.

        Wave 18: status identity is no longer the ONLY proof. When
        the event itself proves the paired account sent the
        message (``proven_own`` — the bridge's own_message feed or
        a key with fromMe) and the sender is the chat peer, the
        chat can only be "Message yourself": nobody else is in it.
        That proof holds before any status event, after an empty
        status clobbered the learned identity, and on a LID
        self-chat whose LID the bridge never reported — the three
        shapes in which the owner's self-chat typing used to fall
        to persist-only silence. Without proven_own, sender==chat
        is just an ordinary DM and proves nothing."""
        if not chat_id:
            return False
        if (kind or "").strip().lower() in (
                str(ChatKind.GROUP), str(ChatKind.CHANNEL)):
            return False
        if chat_id.endswith(("@g.us", "@newsletter")) \
                or chat_id == "status@broadcast":
            return False
        if self._is_own_jid(chat_id):
            return True
        if proven_own:
            # Canonical equality in a DM namespace: phone forms
            # pair with each other, @lid only with @lid, and a
            # broadcast/other-domain chat is never the self-chat
            # however its user part lines up (breaker A).
            chat_scope = _canonical_jid(chat_id, kind)
            if chat_scope.endswith(("@s.whatsapp.net", "@lid")):
                for sender in (sender_id, sender_alt):
                    sender = str(sender or "").strip()
                    if sender and _canonical_jid(sender) \
                            == chat_scope:
                        return True
        return False

    # ── outbox ───────────────────────────────────────────────────────────
    def _chat_from_entry(self, entry: dict[str, Any]) -> ChatRef:
        return ChatRef(
            platform=self.name,
            chat_id=str(entry.get("chat_id") or ""),
            kind=_kind_for_jid(str(entry.get("chat_id") or ""),
                               str(entry.get("chat_kind") or "")),
            thread_id=str(entry.get("thread_id") or ""),
        )

    def _enqueue(self, entry: dict[str, Any]) -> SendResult:
        """Queue one send for the reconnect flush. Returns a queued result.

        Wave 81 exactly-once: the result is flagged ``queued``
        (non-retryable — send_retry, gateway lanes and claim
        ledgers must not re-enter it or mark it failed) and the
        outbox dedupes an identical pending row, so however many
        retry layers ask, one row — and one delivery — exists.
        The queued id is derived from the send's identity, so a
        deduped re-entry reports the same handle."""
        if not self.outbox_enabled:
            return SendResult(ok=False, platform=self.name,
                              error="bridge not connected (outbox disabled)")
        outcome = self.outbox.enqueue_once(entry)
        if outcome == "failed":
            return SendResult(
                ok=False, platform=self.name,
                error="bridge not connected (outbox write failed)")
        _log.info("whatsapp: bridge down — %s %s send for %s",
                  outcome, entry.get("kind"), entry.get("chat_id"))
        digest = hashlib.sha256(
            Outbox.dedupe_key(entry).encode()).hexdigest()[:8]
        return SendResult(
            ok=False, platform=self.name,
            message_id="queued-" + digest,
            error="bridge not connected — queued for delivery on reconnect",
            queued=True,
        )

    def _note_bridge_staleness(self) -> None:
        """Wave 49: compare the running bridge's reported source
        hash + capabilities against the bridge sources on disk.
        Cached per (program, source_hash) so status broadcasts do
        not re-hash the tree; a mismatch logs once per identity
        and lands on ``bridge_stale`` for /health and /pair."""
        build = self.bridge_build or {}
        key = (self.bridge_program,
               str(build.get("source_hash") or ""))
        if key == self._bridge_stale_key and key != ("", ""):
            return
        self._bridge_stale_key = key
        reasons: list[str] = []
        try:
            from .whatsapp_bridge_rebuild import (
                CAPABILITIES, go_source_files, node_source_files,
                repo_root_default, source_hash)
            root = repo_root_default()
            files = node_source_files(root) \
                if "nomorals-whatsapp-bridge" in self.bridge_program \
                else go_source_files(root)
            expected = source_hash(files)
            reported = key[1].lower()
            if not reported or reported == "unknown":
                reasons.append(
                    "running bridge carries no source stamp "
                    "(pre-wave-49 build) — Devon rebuilds and "
                    "restarts it on the next update")
            elif reported != expected:
                reasons.append(
                    f"running bridge source {reported[:12]}… != "
                    f"sources on disk {expected[:12]}… — Devon "
                    "rebuilds and restarts it on the next update")
            missing = [c for c in CAPABILITIES if not build.get(c)]
            if missing:
                reasons.append(
                    "running bridge lacks capabilities: "
                    + ", ".join(missing))
        except Exception:  # noqa: BLE001 - assessment must not break status
            reasons = []
        self.bridge_stale = reasons
        if reasons:
            _log.warning("whatsapp bridge STALE: %s",
                         "; ".join(reasons))

    def _flush_outbox_async(self) -> None:
        """Flush the outbox on a side thread — never on the reader thread."""
        def _job() -> None:
            try:
                report = self.outbox.flush(
                    self._deliver_entry, reconcile=self._reconcile_entry)
                if report["sent"] or report["dropped"] or report["held"]:
                    _log.info("whatsapp outbox flush: %s", report)
            except Exception as exc:  # noqa: BLE001
                # Ledger, not just debug: a flush that dies leaves
                # queued replies undelivered with no trace (wave 71).
                record_failure(
                    "whatsapp.WhatsAppAdapter._flush_outbox_async", exc)
                _log.debug("whatsapp outbox flush failed: %s", exc)

        threading.Thread(target=_job, name="wa-outbox-flush", daemon=True).start()

    def _deliver_entry(self, entry: dict[str, Any]) -> bool:
        """Deliver one outbox entry. True when delivered.

        The flush stamps the entry dispatched before this runs (see
        Outbox.flush). When the outcome is KNOWN — nothing was
        dispatched, or the bridge definitively answered — this sets
        ``entry["_outcome_known"]`` so the flush clears the stamp and
        the entry stays an ordinary queued row. When a dispatch's
        outcome is unknown (its ack was lost), the marker stays
        unset: the stamp survives and the next flush reconciles the
        entry instead of re-sending it.
        """
        if not self.connected.is_set():
            entry["_outcome_known"] = True  # nothing was dispatched
            return False
        # Baileys guard: outbox replays are the bulk path, so they
        # ride human-like spacing between entries (interactive sends
        # get cap+burst only — see _guard_flush_delay_s).
        delay = self._guard_flush_delay_s()
        if delay > 0:
            time.sleep(delay)
        chat = self._chat_from_entry(entry)
        kind = str(entry.get("kind") or "text")
        try:
            if kind == "media":
                media = MediaRef(path=str(entry.get("path") or ""),
                                 kind=str(entry.get("media_kind") or "file"),
                                 name=str(entry.get("name") or ""),
                                 view_once=bool(entry.get("view_once")),
                                 audio_path=str(
                                     entry.get("audio_path") or ""),
                                 audio_seconds=float(
                                     entry.get("audio_seconds") or 0))
                result = self.send_media(
                    chat, media,
                    caption=str(entry.get("caption") or ""),
                    buttons=entry.get("buttons") or None,
                    origin_command=str(
                        entry.get("origin_command") or "") or None,
                    buttons_form=str(
                        entry.get("buttons_form") or ""))
                if result.ok or not (result.delivery_unknown
                                     or result.error
                                     == UNCONFIRMED_SEND_ERROR):
                    entry["_outcome_known"] = True
                return bool(result.ok)
            # Text entries render EXACTLY like the live path in send():
            # WhatsApp-markdown conversion + platform split. The flush
            # used to hand the stored text to the bridge raw, so a reply
            # queued during an outage went out with Telegram HTML still
            # in it (and unsplit past the platform cap).
            text = str(entry.get("text") or "")
            try:
                from .platforms import format_for_platform
                text = format_for_platform(text, "whatsapp")
            except Exception as exc:  # noqa: BLE001 - same best-effort as send()
                record_failure('whatsapp.WhatsAppAdapter._deliver_entry', exc)
            reply_to = str(entry.get("reply_to") or "")
            entry_buttons = entry.get("buttons") or None
            # Tables / diffs queued during an outage render the same
            # way as the live path (audit gap R1-2) — otherwise the
            # outage case stays mangled. A rendered image resolves
            # like any media send: ok, or a definitive refusal, marks
            # the outcome known; an unconfirmed dispatch leaves the
            # stamp for reconcile, which resolves media rows to held
            # (never re-sent).
            rendered = None if entry.get("fake_quote") else \
                self._send_rendered_image(
                chat, text, buttons=entry_buttons,
                reply_to=reply_to,
                mentions=entry.get("mentions") or None,
                origin_command=str(
                    entry.get("origin_command") or "") or None,
                buttons_form=str(entry.get("buttons_form") or ""))
            if rendered is not None:
                if rendered.ok or not (rendered.delivery_unknown
                                       or rendered.error
                                       == UNCONFIRMED_SEND_ERROR):
                    entry["_outcome_known"] = True
                return bool(rendered.ok)
            chunks = _split_text(text)
            if chunks:
                # The first chunk is what a later reconciliation looks
                # for in the bridge's history (formatted, as sent).
                entry["_dispatched_text"] = chunks[0]
            entry_mentions = entry.get("mentions") or None
            for i, chunk in enumerate(chunks):
                result, outcome_known = self._send_text_outcome(
                    chat, chunk, reply_to=reply_to if i == 0 else "",
                    buttons=entry_buttons if i == 0 else None,
                    mentions=entry_mentions if i == 0 else None,
                    buttons_form=(str(
                        entry.get("buttons_form") or "")
                        if i == 0 else ""),
                    reprobe=(self._buttons_reprobe(
                        chat, entry_buttons,
                        origin_command=str(
                            entry.get("origin_command") or "")
                        or None) if i == 0 else False),
                    fake_quote=(entry.get("fake_quote")
                                if i == 0 else None))
                if not result.ok:
                    if outcome_known:
                        entry["_outcome_known"] = True
                    return False
            return True
        except Exception as exc:  # noqa: BLE001
            # Ledger, not just debug: this swallow hid a seam
            # TypeError that left entries queued forever (wave 71).
            record_failure(
                "whatsapp.WhatsAppAdapter._deliver_entry", exc)
            _log.debug("whatsapp outbox entry failed: %s", exc)
            return False

    # ── helpers ──────────────────────────────────────────────────────────────
    def _jid(self, chat: ChatRef) -> str:
        """Normalize a chat to a WhatsApp JID."""
        jid = (chat.chat_id or "").strip()
        if chat.kind == ChatKind.DM and jid and "@" not in jid:
            # A bare phone number (no domain at all) → personal chat
            # JID. Anything already carrying a domain is a complete JID
            # and passes through untouched — the old suffix whitelist
            # rewrote unknown domains (``@lid`` privacy ids, future
            # Baileys domains) into ``digits@c.us``, a *different*
            # address that silently misroutes the send.
            digits = "".join(c for c in jid if c.isdigit() or c == "+")
            jid = f"{digits}@c.us" if digits else jid
        return jid

    # ── low-level protocol ───────────────────────────────────────────────────
    def _write_line(self, obj: dict[str, Any]) -> None:
        data = (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8")
        with self._send_lock:
            if self._sock is None:
                raise ConnectionError("whatsapp bridge not connected")
            self._sock.sendall(data)

    def _send_cmd(self, cmd: dict[str, Any], *, timeout: float = 25.0) -> dict[str, Any]:
        """Send a command to the bridge and wait for its response.

        Message-bearing commands ride the Baileys safety guard
        (_send_cmd_guarded): warm-up caps, burst refusal, and a
        latching stop on the first WhatsApp warning. Everything
        else (reads, edits, admin) goes straight to the raw path."""
        # Dispatch-time own-reply mark (wave 18): record the content
        # BEFORE the bridge can echo it back, so the echo is known
        # even if it races the ack or the ack is lost. Every send
        # path funnels through here — direct, outbox flush, media
        # captions — so this is the one seam that sees them all.
        _verb = str((cmd or {}).get("cmd") or "")
        if _verb in _GUARD_SEND_CMDS:
            # Every message-bearing verb, not just send/send_media:
            # a poll Devon posts in the self-chat, a location, a
            # forwarded message — each echoes back as an
            # own_message, and an unmarked echo is a fresh owner
            # turn she answers (the reply loop, generalized).
            if (cmd or {}).get("buttons"):
                self._note_own_send(
                    str((cmd or {}).get("chat")
                        or (cmd or {}).get("dest") or ""),
                    "\x00buttons")
            self._note_own_send(
                str((cmd or {}).get("chat")
                    or (cmd or {}).get("dest") or ""),
                str((cmd or {}).get("text")
                    or (cmd or {}).get("body")
                    or (cmd or {}).get("caption")
                    or (cmd or {}).get("question")
                    or (cmd or {}).get("name") or ""))
            response = self._send_cmd_guarded(cmd, timeout=timeout)
            # Acked ids from ANY send verb are own-reply proof
            # (send_poll/send_location used to return their id to
            # the caller without ever registering it here).
            self._note_sent_ids(
                response,
                str((cmd or {}).get("chat")
                    or (cmd or {}).get("dest") or ""))
            return response
        return self._send_cmd_raw(cmd, timeout=timeout)

    def _send_cmd_guarded(self, cmd: dict[str, Any], *, timeout: float = 25.0) -> dict[str, Any]:
        """The guard's seam: check → dispatch → record, under one
        lock so the count is exact. _send_lock only guards the
        socket write in _write_line, not the whole call, so the
        guard takes its own lock — taken only here, so it cannot
        deadlock. A refusal returns ok=False with the guard's
        reason and NEVER dispatches: the outcome is known, so
        there is no "ambiguous" on it."""
        with self._guard_lock:
            refused = self._guard_refusal()
            if refused:
                return {"ok": False, "error": refused}
            response = self._send_cmd_raw(cmd, timeout=timeout)
            self._guard_after_response(response)
            return response

    def _send_cmd_raw(self, cmd: dict[str, Any], *, timeout: float = 25.0) -> dict[str, Any]:
        req_id = uuid.uuid4().hex[:12]
        event = threading.Event()
        self._responses_lock.acquire()
        self._responses[req_id] = (event, {})
        self._responses_lock.release()
        try:
            self._write_line({**cmd, "id": req_id})
            if not event.wait(timeout):
                # The command line reached the bridge; only its
                # response is missing. For a send that distinction is
                # life-or-death (the message may already be live), so
                # the timeout return is marked ambiguous — send paths
                # read the mark, everything else just sees a timeout.
                return {"id": req_id, "ok": False,
                        "error": "bridge response timeout",
                        "ambiguous": True}
            with self._responses_lock:
                return self._responses.pop(req_id, (event, {}))[1]
        except ConnectionError as exc:
            # Two shapes share this class, and only one is a known
            # non-send: "whatsapp bridge not connected" is raised
            # by _write_line BEFORE any byte leaves (no socket at
            # all). Any other ConnectionError here came out of
            # sendall — BrokenPipe, reset — after the write may
            # have partly landed, so it is ambiguous exactly like
            # a lost ack: the send paths must guard it, never
            # retry it blind (groupdup2 — a mid-write failure
            # retried as a clean failure re-sends a live message).
            return {"id": req_id, "ok": False, "error": str(exc),
                    "ambiguous": str(exc)
                    != "whatsapp bridge not connected"}
        finally:
            # never leak the pending entry — a late response must not
            # wake a future command reusing nothing (ids are unique, but
            # the dict would grow without bound)
            with self._responses_lock:
                self._responses.pop(req_id, None)

    def redownload_message(self, message_id: str, *,
                           timeout: float = 25.0) -> dict[str, Any]:
        """Ask the bridge to re-run the arrival download for one
        cached message id (the ``redownload`` command). The
        Python side calls this once, within minutes of a
        view-once arrival whose download failed — it can only
        succeed while the CDN copy lives. Never raises: a
        bridge-down / timeout / refusal comes back as
        ``{"ok": False, "error": ...}`` so the caller can treat
        it as best-effort. An older bridge answers
        ``unknown cmd`` the same way."""
        mid = str(message_id or "").strip()
        if not mid:
            return {"ok": False, "error": "redownload: message_id required"}
        try:
            return self._send_cmd(
                {"cmd": "redownload", "message_id": mid},
                timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - total, never raises
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def _reader_loop(self, handler: IncomingHandler) -> None:
        sock = self._sock
        if sock is None:
            return
        buf = b""
        try:
            while not self.stopped:
                try:
                    chunk = sock.recv(65536)
                except TimeoutError:
                    # run() sets a 1.0s socket timeout so this loop can
                    # re-check `stopped` — a timeout (socket.timeout,
                    # the same class) means the bridge was simply quiet
                    # for a tick. It is NOT a disconnect: keep reading,
                    # and never let it reach the exit path below (which
                    # clears `connected` and makes run() reconnect —
                    # an idle bridge flapped once a second that way).
                    continue
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, _, buf = buf.partition(b"\n")
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line.decode("utf-8", "replace"))
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    try:
                        self._dispatch(obj, handler)
                    except Exception as exc:  # noqa: BLE001 - per-message isolation
                        # One poison bridge frame must not kill the
                        # reader (forcing a reconnect that replays it
                        # into an endless flap) or lose every message
                        # behind it.
                        _log.exception(
                            "whatsapp bridge dispatch failed for %r frame",
                            obj.get("type"))
                        record_failure(
                            "whatsapp.WhatsAppAdapter._reader_loop", exc)
        except OSError as e:
            _log.debug("whatsapp bridge read loop ended: %s", e)
        except Exception as exc:  # noqa: BLE001 - reader death is visible
            _log.exception("whatsapp bridge read loop died")
            record_failure("whatsapp.WhatsAppAdapter._reader_loop", exc)
        finally:
            self.connected.clear()

    def _seen_inbound_redelivery(self, message_id: str,
                                 chat_id: str = "") -> bool:
        """True when this platform message id already arrived
        inside the window — a bridge redelivery (reconnect
        replay), not a new message. Bounded (1024 ids, 600s);
        the window runs from first sight, so a replay an hour
        later is a new event, not a drop. Never raises.

        The key is chat-scoped (wave 18): WhatsApp stanza ids are
        only unique inside a chat, and the bare-id key let an
        unrelated group message eat the owner's self-chat /help
        whole when the ids collided — one platform message, one
        turn, but only within its own chat. The self-chat's two
        addressing forms (phone JID / LID) canonicalise to one
        scope, so the same self-chat message delivered under both
        forms still dedupes exactly once."""
        from collections import OrderedDict

        seen = getattr(self, "_seen_inbound", None)
        if seen is None:
            seen = self._seen_inbound = OrderedDict()
        scope = _canonical_jid(chat_id)
        if scope and self._is_own_jid(chat_id):
            scope = "self-chat"
        key = f"{scope}\x00{message_id}" if scope else message_id
        now = time.time()
        try:
            while seen and next(iter(seen.values())) < now - 600.0:
                seen.popitem(last=False)
            if key in seen:
                return True
            seen[key] = now
            while len(seen) > 1024:
                seen.popitem(last=False)
        except Exception:  # noqa: BLE001 - dedupe never breaks intake
            return False
        return False

    def _dispatch(self, obj: dict[str, Any], handler: IncomingHandler) -> None:
        kind = obj.get("type")
        if kind in (None, "response") and "id" in obj:
            # response to one of our commands — the bridge sends these
            # both untyped and as {"type": "response", ...}; accept both
            req_id = str(obj.get("id") or "")
            if req_id:
                with self._responses_lock:
                    pending = self._responses.get(req_id)
                if pending is not None:
                    pending[1].update(obj)
                    pending[0].set()
            return
        if kind == "status":
            # Never clobber a learned identity with an empty one:
            # both bridges broadcast status for closed/reconnecting/
            # parked states, and before the first open (or after a
            # flap) those payloads carry user=""/lid="". Assigning
            # them wiped the identity the self-chat verdict keys
            # off, so the owner's next self-chat message fell to
            # persist-only silence until another open status
            # happened to land (wave 18). An empty field means
            # "not reported", never "the account has none" — the
            # same rule user_name already followed below.
            _user = str(obj.get("user") or "").strip()
            if _user:
                self.user_jid = _user
            _lid = str(obj.get("lid") or "").strip()
            if _lid:
                self.user_lid = _lid
            # Bridge build identity (2026-11-12 view-once
            # diagnostic): record the program marker + build
            # block the bridge reports, so /health and /pair can
            # prove which binary is actually running.  A bridge
            # that sends no build block leaves {} (unknown).
            self.bridge_program = str(obj.get("program") or "")
            _build = obj.get("build")
            self.bridge_build = (
                dict(_build) if isinstance(_build, dict) else {})
            self._note_bridge_staleness()
            # An older bridge reports no user_name — never let its
            # empty value clobber a name already learned.
            self.user_name = str(obj.get("user_name") or "") or self.user_name
            state = str(obj.get("state") or "")
            self.bridge_state = state
            if state == "open":
                was_down = not self.connected.is_set()
                self.connected.set()
                _log.info("whatsapp bridge connected as %s", self.user_jid)
                if was_down:
                    # Bridge (re)connected — drain anything the brain sent
                    # while it was away.
                    self._flush_outbox_async()
            else:
                self.connected.clear()
                if state:
                    _log.warning("whatsapp bridge state: %s", state)
                    # Baileys guard: a non-"open" bridge state is
                    # the earliest warning signal there is — a
                    # "banned" state latches the stop here, before
                    # any further send is attempted. Ordinary
                    # states ("close", "connecting") match nothing
                    # in the detector and pass through untouched.
                    with self._guard_lock:
                        self._guard_note_bridge_text(
                            "bridge state: " + state)
        elif kind == "lid_mapping":
            # Bridge lid-mapping event (Baileys
            # lid-mapping.update / Go bridge equivalent):
            # {"type":"lid_mapping","lid":"<lid>@lid",
            #  "pn":"<digits>@s.whatsapp.net"}.  Closed
            # extraction — only the two id fields ride to
            # the gateway door; attestor is fixed there,
            # never read from the payload.  Unwired (no
            # gateway) journals nothing and drops: a
            # mapping nobody attested merges nobody.
            _lid_ev = str(obj.get("lid") or "").strip()
            _pn_ev = str(obj.get("pn") or "").strip()
            if _lid_ev and _pn_ev:
                self._emit_lid_mapping(
                    {"lid": _lid_ev, "pn": _pn_ev})
        elif kind == "receipt":
            # Delivery receipts from the bridge's messages.update feed:
            # {"type":"receipt","chat":"<jid>","ids":[...],"kind":"delivered|read"}
            status = str(obj.get("kind") or "").strip().lower()
            if status in ("delivered", "read"):
                for mid in obj.get("ids") or []:
                    self._note_receipt(str(mid or ""), status)
        elif kind in ("call_incoming", "call_state", "call_pcm_in",
                      "call_video_error"):
            # VoIP leg broadcasts: consumed into the call rows/PCM
            # pumps, never conversation. Stock call_offer still
            # arrives separately and drives anticall/fakecall.
            self._consume_call_broadcast(obj)
        elif kind == "qr":
            self.last_qr = str(obj.get("data") or "")
            self.last_qr_at = time.time()
            self.connected.clear()
            _log.warning("whatsapp QR received — scan it with WhatsApp "
                         "(Linked Devices); also available via health()")
            print("WHATSAPP QR:\n" + self.last_qr)
        elif kind == "pairing_code":
            self.last_pairing_code = str(obj.get("data") or "")
            self.last_pairing_code_at = time.time()
            self.connected.clear()
            _log.warning(
                "whatsapp pairing code received — type it into "
                "WhatsApp (Linked Devices → Link with phone number); "
                "also available via health()")
        elif kind == "own_message":
            # The owner's own outgoing message (shared-account mode).
            # Persist-only: the brain records it (double-reply discipline,
            # per-chat profile) and stays silent — never replies to self.
            #
            # ONE carve-out: the account's own self-chat ("Message
            # yourself"). A message the owner types there is written
            # in a chat with nobody else in it — it can only be FOR
            # Devon — so it is delivered as an owner DM turn
            # (incoming, from_owner, self_chat) and commands and
            # conversation route exactly like the Telegram owner DM.
            # The bridge echoes Devon's own sends through this same
            # event, so ids she sent are checked first: her reply's
            # echo stays persist-only, or she would answer herself
            # forever. Own CONVERSATION in every other chat — DMs
            # with other people, groups — keeps the persist-only
            # discipline untouched: she never replies as the owner
            # mid-chat.
            #
            # SECOND carve-out — the owner's commands typed inside
            # a GROUP or a 1:1 DM. On the Telegram userbot he is
            # the operator everywhere: his commands dispatch.
            # Here the bridge's own_message event is the same
            # proof of authorship the self-chat carve-out already
            # trusts (the event exists only for the paired
            # account's own messages), so a message of his in a
            # group — or in a DM with a third party — that parses
            # as a registered command is delivered as an owner
            # turn (incoming, from_owner, owner_command) and
            # reaches the same control dispatch. The DM half is
            # the 2026-11-08 truth fix: the groups-only promotion
            # left EVERY chatops command typed as-him inside a
            # contact's DM dead silent — he replied /viewonce to
            # the very photo he wanted revealed, in the chat
            # where the answer belongs, and the persist-only
            # fallback swallowed the command whole (the handler
            # was never broken; it was never reached). A typed
            # command is an explicit summons, not conversation:
            # promoting it does not open a conversation path,
            # because everything else he types in that DM —
            # plain text, unknown slashes — is NOT promoted: it
            # stays persist-only as-him conversation, never
            # answered, never a game move, exactly as before.
            # A stale command (typed while the surface was down)
            # gets the self-chat treatment too: stamped
            # stale_replay, observed, never detonated at
            # reconnect.
            chat = obj.get("chat") or {}
            chat_id = str(chat.get("id") or "")
            if not chat_id:
                return
            # Cross-branch dedupe (ownmsg fix): the same platform
            # message id delivered as a turn through the "message"
            # branch must not deliver a second turn here, and vice
            # versa — _seen_inbound_redelivery records the id on
            # first sight and both branches consult the one set.
            # One platform message, one turn.
            _mid = str(obj.get("id") or "")
            if _mid and self._seen_inbound_redelivery(_mid, chat_id):
                _log.info(
                    "whatsapp: dropping redelivered own_message %s",
                    _mid)
                return
            ts = obj.get("ts") or 0
            try:
                ts = float(ts) / 1000.0
            except (TypeError, ValueError):
                ts = time.time()
            chat_kind = _kind_for_jid(
                chat_id, str(chat.get("kind") or ""))
            message_id = str(obj.get("id") or "")
            # The sender of an own_message IS the paired account —
            # that provenance is identity proof. Learn from it
            # (fills blanks only) and use it for the self-chat
            # verdict, so recognition no longer depends solely on
            # a status event having landed first (wave 18).
            _own_from = obj.get("from") or {}
            _own_sender = str(_own_from.get("id") or "")
            _own_alt = str(_own_from.get("alt") or "")
            _own_key = _wa_message_key(obj) or {}
            if not _own_sender:
                _own_sender = str(_own_key.get("participant") or "")
            if not _own_alt:
                _own_alt = str(_own_key.get("participantAlt") or "")
            self._learn_own_identity(_own_sender, _own_alt)
            _own_sender_id = self.user_jid or _own_sender or _own_alt
            sent_by_me = self._was_own_reply(
                chat_id, str(obj.get("text") or ""), message_id)
            _is_status = chat_id == "status@broadcast"
            if not sent_by_me and not _is_status and \
                    self._is_self_chat(
                        chat_id, chat_kind, proven_own=True,
                        sender_id=_own_sender, sender_alt=_own_alt):
                turn = ChatMessage(
                    chat=ChatRef(
                        platform=self.name,
                        chat_id=chat_id,
                        kind=chat_kind,
                        title=str(chat.get("title") or ""),
                        peer=chat_id,
                    ),
                    incoming=True,
                    text=str(obj.get("text") or ""),
                    sender=self._own_display_name(obj),
                    sender_id=_own_sender_id,
                    message_id=message_id,
                    media=_wa_media_refs(obj),
                    reply_to=str(obj.get("reply_to") or ""),
                    ts=ts,
                )
                turn.meta["from_owner"] = True
                turn.meta["self_chat"] = True
                if obj.get("view_once"):
                    turn.meta["view_once"] = True
                _wa_stamp_quoted(turn, obj)
                # A pin dropped in the self-chat is the
                # WhatsApp shape of Flow B: it must reach the
                # runtime's location seam like any pin.
                _wa_stamp_location(turn, obj)
                if ts and (time.time() - ts) > STALE_INBOUND_S:
                    # Offline-delivered at (re)connect: the owner
                    # typed this while the surface was down. It is
                    # observed, never answered — a stale self-chat
                    # command detonating at boot is the flood this
                    # stamp exists to prevent.
                    turn.meta["stale_replay"] = True
                self._deliver(handler, turn)
                return
            if not sent_by_me and not _is_status \
                    and (chat_kind or "").strip().lower() in (
                        str(ChatKind.GROUP), str(ChatKind.DM)) \
                    and _is_command_text(str(obj.get("text") or "")):
                turn = ChatMessage(
                    chat=ChatRef(
                        platform=self.name,
                        chat_id=chat_id,
                        kind=chat_kind,
                        title=str(chat.get("title") or ""),
                        peer=chat_id,
                    ),
                    incoming=True,
                    text=str(obj.get("text") or ""),
                    sender=self._own_display_name(obj),
                    sender_id=_own_sender_id,
                    message_id=message_id,
                    media=_wa_media_refs(obj),
                    reply_to=str(obj.get("reply_to") or ""),
                    ts=ts,
                )
                turn.meta["from_owner"] = True
                turn.meta["owner_command"] = True
                _wa_stamp_quoted(turn, obj)
                _wa_stamp_location(turn, obj)
                if ts and (time.time() - ts) > STALE_INBOUND_S:
                    # Offline-delivered at (re)connect, like the
                    # self-chat above: observed, never executed.
                    turn.meta["stale_replay"] = True
                self._deliver(handler, turn)
                return
            msg = ChatMessage(
                chat=ChatRef(
                    platform=self.name,
                    chat_id=chat_id,
                    kind=chat_kind,
                    title=str(chat.get("title") or ""),
                    peer=chat_id,
                ),
                incoming=False,
                text=str(obj.get("text") or ""),
                sender="",
                message_id=message_id,
                reply_to=str(obj.get("reply_to") or ""),
                ts=ts,
            )
            msg.meta["own_message"] = True
            # No silent swallow (wave 18): a persist-only own
            # message names WHY it was not promoted, on the record
            # and in the log, so a "she never answered" report is
            # diagnosable from the journal instead of guesswork.
            # The reasons are the deliberate disciplines: Devon's
            # own reply echo, a status/channel surface that is
            # never a command seat, or the owner's own conversation
            # in a third-party chat (plain text / unknown slash).
            if sent_by_me:
                msg.meta["own_reply"] = True
                _ignored = "own_reply_echo"
            elif _is_status:
                _ignored = "status_broadcast"
            elif (chat_kind or "").strip().lower() == \
                    str(ChatKind.CHANNEL):
                _ignored = "channel"
            elif str(obj.get("text") or "").strip().startswith("/"):
                _ignored = "unknown_command"
            else:
                _ignored = "plain_own_text"
            msg.meta["own_ignored_reason"] = _ignored
            _log.info(
                "whatsapp: own_message in %s persist-only (%s)",
                chat_id, _ignored)
            # Owner-replied suppression (register #28): the quoted
            # target rides along so the runtime's ledger can mark
            # that exact message answered-by-owner.
            if obj.get("reply_to"):
                msg.meta["reply_to"] = str(obj.get("reply_to"))
            # The sender IS the owner — flag it for group recognition.
            msg.meta["from_owner"] = True
            if obj.get("view_once"):
                # View-once the owner sent from another device:
                # the bridge downloads it at arrival (like
                # anyone else's) and this is the only seam that
                # can carry it into the personal surface — the
                # persist-only message used to drop the media
                # entirely.  Scoped to view-once only: ordinary
                # own sends keep the old media-less shape.
                msg.media = [
                    MediaRef(path=str(m.get("path") or ""),
                             mime=str(m.get("mime") or ""),
                             kind=str(m.get("kind") or "file"),
                             is_voice=str(m.get("kind") or "")
                             == "voice")
                    for m in (obj.get("media") or [])
                    if m.get("path")
                ]
                msg.meta["view_once"] = True
                if not msg.media:
                    msg.meta["view_once_media_missing"] = True
                    _own_err = next(
                        (str(m.get("download_error") or "")
                         for m in (obj.get("media") or [])
                         if isinstance(m, dict)
                         and not m.get("path")
                         and m.get("download_error")),
                        "")
                    if _own_err:
                        msg.meta["view_once_download_error"] = _own_err
            _wa_stamp_quoted(msg, obj)
            # Stamped for the record; the echo stays
            # persist-only (incoming=False), so the runtime's
            # location seam does not act on it — the same
            # discipline as the Telegram userbot's own-message
            # echoes.  The seam acts where his messages are
            # owner turns: the self-chat above.
            _wa_stamp_location(msg, obj)
            self._deliver(handler, msg)
        elif kind == "call_offer":
            # Personal surface feed (chat & privacy wave): a call
            # ringing this account, forwarded by the bridges
            # (whatsmeow CallOffer / Baileys 'call').  Delivered
            # as a service message — the runtime's personal hook
            # may reject it under the owner's anticall toggle and
            # consumes it; it is never conversation.  An older
            # bridge never sends these, and then anticall simply
            # has no feed — nothing here invents one.
            caller = str(obj.get("from") or "")
            call_id = str(obj.get("id") or "")
            if not caller or not call_id:
                return
            ts = obj.get("ts") or 0
            try:
                ts = float(ts) / 1000.0
            except (TypeError, ValueError):
                ts = time.time()
            msg = ChatMessage(
                chat=ChatRef(
                    platform=self.name,
                    chat_id=caller,
                    kind=ChatKind.DM,
                    title="",
                    peer=caller,
                ),
                incoming=True,
                text="",
                sender="",
                sender_id=caller,
                message_id="",
                ts=ts,
            )
            msg.meta["service"] = "call_offer"
            msg.meta["call_id"] = call_id
            # Fake-video auto-answer keys off this: only a VIDEO
            # offer is answered with the owner's clip. Older bridges
            # never send the flag — absent reads voice, never guessed.
            msg.meta["call_video"] = bool(obj.get("video"))
            msg.meta["call_group"] = bool(obj.get("group"))
            self._deliver(handler, msg)
        elif kind == "status_post":
            # Personal surface feed (§15): a status post this
            # account can see, media already downloaded by the
            # bridge.  Delivered as a service message — the runtime's
            # personal-surface hook saves it (per-account toggle) and
            # consumes it; it is never conversation, never a reply
            # target.  An older bridge never sends these, and then
            # the status saver simply has no feed — nothing here
            # invents one.
            frm = obj.get("from") or {}
            poster_id = str(frm.get("id") or "")
            if not poster_id:
                return
            # The poster's OTHER addressing form (LID <-> phone
            # JID), reported by the Go bridge as from.alt and by
            # Baileys keys as participantAlt: the receipt/react
            # verbs must be addressed with the form WhatsApp
            # keyed the status under, and the adapter used to
            # drop it here — the alt never reached the seam
            # (status-view fix, gapfix166).  sender_id stays
            # from.id verbatim; the alt rides alongside in meta.
            poster_alt_id = str(frm.get("alt") or "").strip()
            ts = obj.get("ts") or 0
            try:
                ts = float(ts) / 1000.0
            except (TypeError, ValueError):
                ts = time.time()
            msg = ChatMessage(
                chat=ChatRef(
                    platform=self.name,
                    chat_id="status@broadcast",
                    kind=ChatKind.DM,
                    title="status",
                    peer=poster_id,
                ),
                incoming=True,
                text=str(obj.get("text") or ""),
                sender=str(frm.get("name") or ""),
                sender_id=poster_id,
                message_id=str(obj.get("id") or ""),
                media=[
                    MediaRef(path=str(m.get("path") or ""),
                             mime=str(m.get("mime") or ""),
                             kind=str(m.get("kind") or "file"),
                             is_voice=str(m.get("kind") or "") == "voice")
                    for m in (obj.get("media") or [])
                    if m.get("path")
                ],
                ts=ts,
            )
            msg.meta["service"] = "status_post"
            if poster_alt_id:
                msg.meta["poster_alt_id"] = poster_alt_id
            if self._is_own_jid(poster_id) \
                    or self._is_own_jid(poster_alt_id):
                # Both bridges drop the account's own statuses,
                # but a bridge that forwards one must not get it
                # saved/reacted to as somebody else's post: stamp
                # the provenance so downstream can ignore it as
                # our own system surface, never conversation.
                msg.meta["own_message"] = True
                msg.meta["from_owner"] = True
            if obj.get("view_once"):
                msg.meta["view_once"] = True
            # Media the bridge reported WITHOUT a local path
            # (its download failed) was filtered out of the
            # media list above — the same silent-drop shape the
            # 2026-11-06 photo fix killed for ordinary messages:
            # the status saver could not tell "a text status"
            # from "a photo status we dropped". Stamp the
            # arrival so the personal surface journals the miss
            # (meta["media_unavailable"] is the brain's copy of
            # this stamp; the saver's is status_media_missing).
            _status_missed = [
                m for m in (obj.get("media") or [])
                if isinstance(m, dict) and not m.get("path")
            ]
            if _status_missed:
                msg.meta["status_media_missing"] = True
                msg.meta["media_unavailable"] = [
                    {"kind": str(m.get("kind") or "file"),
                     "reason": str(m.get("download_error")
                                   or "download_failed")}
                    for m in _status_missed
                ]
                if obj.get("view_once"):
                    # A view-once status whose download failed:
                    # the bridge's failure string rides along so
                    # the miss journal names the reason.
                    msg.meta["view_once_download_error"] = str(
                        msg.meta["media_unavailable"][0].get("reason")
                        or "download_failed")
            self._deliver(handler, msg)
        elif kind in ("native_form_answer", "status_reaction"):
            # Peaceport inbound (bridge/whatsapp-peaceport.mjs):
            # a submitted native form, or a viewer's tap on a
            # reaction-sticker status.  Service messages — the
            # runtime journals/consumes them; neither is
            # conversation and neither is ever auto-answered.
            # Answers ride in meta whole (labels included when
            # the bridge still knew the session); an unknown
            # session is stamped known=False, never dropped.
            frm = obj.get("from") or {}
            sender_id = str(frm.get("id") or "")
            if not sender_id:
                return
            chat_obj = obj.get("chat") or {}
            chat_id = str(chat_obj.get("id") or "") \
                or "status@broadcast"
            ts = obj.get("ts") or 0
            try:
                ts = float(ts) / 1000.0
            except (TypeError, ValueError):
                ts = time.time()
            msg = ChatMessage(
                chat=ChatRef(
                    platform=self.name,
                    chat_id=chat_id,
                    kind=(ChatKind.GROUP
                          if chat_id.endswith("@g.us")
                          else ChatKind.DM),
                    title=str(chat_obj.get("title") or ""),
                    peer=sender_id,
                ),
                incoming=True,
                text="",
                sender=str(frm.get("name") or ""),
                sender_id=sender_id,
                message_id=str(obj.get("id") or ""),
                ts=ts,
            )
            msg.meta["service"] = kind
            if kind == "native_form_answer":
                msg.meta["form_session"] = str(
                    obj.get("session") or "")
                msg.meta["form_known"] = bool(obj.get("known"))
                msg.meta["form_title"] = str(
                    obj.get("title") or "")
                msg.meta["form_labels"] = dict(
                    obj.get("labels") or {})
                msg.meta["form_answers"] = dict(
                    obj.get("answers") or {})
            else:
                msg.meta["status_reaction_emoji"] = str(
                    obj.get("emoji") or "")
                msg.meta["status_id"] = str(
                    obj.get("status_id") or "")
                msg.meta["status_reaction_kind"] = str(
                    obj.get("kind") or "")
            self._deliver(handler, msg)
        elif kind in ("revoke", "edit"):
            # Evidentiary feeds (defense brief §2.1), pass-through:
            # recognized IF the bridge sends them (Baileys emits
            # protocol REVOKE / edited-message updates).  An older
            # bridge that never sends them simply never feeds the
            # sensors — nothing here invents an event.
            chat = obj.get("chat") or {}
            chat_id = str(chat.get("id") or obj.get("chat_id")
                          or "")
            mid = str(obj.get("id") or obj.get("message_id")
                      or "")
            if not chat_id or not mid:
                return
            ts = obj.get("ts") or 0
            try:
                ts = float(ts) / 1000.0
            except (TypeError, ValueError):
                ts = time.time()
            ref = ChatRef(
                platform=self.name, chat_id=chat_id,
                kind=_kind_for_jid(
                    chat_id, str(chat.get("kind") or ""),
                    default=ChatKind.GROUP),
                title=str(chat.get("title") or ""), peer=chat_id)
            if kind == "revoke":
                self._deliver(handler, ChatMessage(
                    chat=ref, incoming=True, text="", sender="",
                    sender_id=str((obj.get("from") or {}).get("id")
                                  or ""),
                    message_id=mid, ts=ts,
                    meta={"service": "delete",
                          "deleted_ids": [mid],
                          # MediaVault law stamp: a revoke is a
                          # sender delete-for-everyone — the vault
                          # tombstones it and bans resurrection.
                          "sender_deleted": True,
                          "deleted_for_everyone": True,
                          "deleted_message_id": mid,
                          "deleted_message_ids": [mid],
                          "by_user_id": str(
                              (obj.get("from") or {}).get("id")
                              or "")}))
            else:
                msg = ChatMessage(
                    chat=ref, incoming=True,
                    text=str(obj.get("text") or ""),
                    sender=str((obj.get("from") or {}).get("name")
                             or ""),
                    sender_id=str((obj.get("from") or {}).get("id")
                                  or ""),
                    message_id=mid, ts=ts)
                msg.meta["edited"] = True
                msg.meta["envelope"] = _wa_envelope(
                    obj, msg.text)
                # Own-account edits (wave 18 generalization): the
                # edit feed carried no owner verdict at all, so
                # (a) Devon editing her own progress message in
                # the self-chat re-entered as an incoming turn,
                # and (b) the owner editing a self-chat message
                # INTO a command was a stranger DM edit — silent.
                # Same verdicts as the message branch: Devon's
                # acked/content-marked edit is persist-only; the
                # owner's self-chat edit is a self-chat turn; his
                # group/DM command edit is an owner command.
                _edit_key = _wa_message_key(obj) or {}
                _edit_proven = bool(_edit_key.get("fromMe"))
                _edit_sender = msg.sender_id or str(
                    _edit_key.get("participant") or "")
                _edit_alt = str((obj.get("from") or {}).get("alt")
                                or _edit_key.get(
                                    "participantAlt") or "")
                if _edit_proven:
                    self._learn_own_identity(
                        _edit_sender, _edit_alt)
                if _edit_proven or self._is_own_jid(_edit_sender) \
                        or self._is_own_jid(_edit_alt):
                    msg.meta["from_owner"] = True
                    if self._was_own_reply(chat_id, msg.text, mid):
                        msg.incoming = False
                        msg.meta["own_message"] = True
                        msg.meta["own_reply"] = True
                        msg.meta["own_ignored_reason"] = \
                            "own_reply_echo"
                    elif chat_id == "status@broadcast":
                        msg.incoming = False
                        msg.meta["own_message"] = True
                        msg.meta["own_ignored_reason"] = \
                            "status_broadcast"
                    elif self._is_self_chat(
                            chat_id, str(ref.kind or ""),
                            proven_own=_edit_proven,
                            sender_id=_edit_sender,
                            sender_alt=_edit_alt):
                        msg.meta["self_chat"] = True
                    elif str(ref.kind or "").strip().lower() in (
                            str(ChatKind.GROUP), str(ChatKind.DM)) \
                            and _is_command_text(msg.text):
                        msg.meta["owner_command"] = True
                self._deliver(handler, msg)
        elif kind == "view_once_withheld":
            # The empty envelope (Nov 2026): a view-once reached
            # this linked device, but WhatsApp withheld its
            # content before it arrived — there is nothing to
            # download. The arrival itself is real and must
            # reach the personal surface as a withheld-arrival
            # trace row, so /vv can name it instead of reporting
            # "zero trace rows". Not conversation: empty text,
            # no media — the runtime consumes it after journaling.
            chat = obj.get("chat") or {}
            chat_id = str(chat.get("id") or "")
            if not chat_id:
                return
            _mid = str(obj.get("id") or "")
            if _mid and self._seen_inbound_redelivery(_mid, chat_id):
                _log.info("whatsapp: dropping redelivered "
                          "withheld view-once %s", _mid)
                return
            ts = obj.get("ts") or 0
            try:
                ts = float(ts) / 1000.0
            except (TypeError, ValueError):
                ts = time.time()
            _from = obj.get("from") or {}
            _from_id = str(_from.get("id") or "")
            wa_msg = ChatMessage(
                chat=ChatRef(
                    platform=self.name,
                    chat_id=chat_id,
                    kind=_kind_for_jid(
                        chat_id, str(chat.get("kind") or "")),
                    title=str(chat.get("title") or ""),
                    peer=_from_id or chat_id,
                ),
                incoming=True,
                text="",
                sender=str(_from.get("name") or ""),
                sender_id=_from_id,
                message_id=_mid,
                ts=ts,
            )
            wa_msg.meta["view_once"] = True
            wa_msg.meta["view_once_withheld"] = True
            wa_msg.meta["view_once_media_missing"] = True
            wa_msg.meta["view_once_download_error"] = \
                "withheld_by_whatsapp"
            if _from_id and self._is_own_jid(_from_id):
                wa_msg.meta["own_message"] = True
            self._deliver(handler, wa_msg)
        elif kind == "message":
            # Bridge redelivery dedupe (groupdup): the same
            # platform message id inside the window is a replay,
            # not a new message — drop it here so the runtime
            # never answers it twice. Edits ride a different
            # event kind and are never dropped here (the antiedit
            # layer owns them); the reply-claims content key
            # catches a redelivery that minted a fresh id.
            chat = obj.get("chat") or {}
            chat_id = str(chat.get("id") or "")
            if not chat_id:
                return
            _mid = str(obj.get("id") or "")
            if _mid and self._seen_inbound_redelivery(_mid, chat_id):
                _log.info("whatsapp: dropping redelivered message %s",
                          _mid)
                return
            ts = obj.get("ts") or 0
            try:
                ts = float(ts) / 1000.0
            except (TypeError, ValueError):
                ts = time.time()
            wa_msg = ChatMessage(
                    chat=ChatRef(
                        platform=self.name,
                        chat_id=chat_id,
                        kind=_kind_for_jid(
                            chat_id, str(chat.get("kind") or "")),
                        title=str(chat.get("title") or ""),
                        peer=str((obj.get("from") or {}).get("id") or chat_id),
                    ),
                    incoming=True,
                    text=str(obj.get("text") or ""),
                    sender=str((obj.get("from") or {}).get("name") or ""),
                    # The bridge sends the author's JID as from.id —
                    # keep it as the stable sender_id (group identity
                    # must not key off the mutable pushName alone), and
                    # the WhatsApp message id as message_id (the
                    # gateway/reply machinery keys off it).
                    sender_id=str((obj.get("from") or {}).get("id") or ""),
                    message_id=str(obj.get("id") or ""),
                    media=[
                        MediaRef(path=str(m.get("path") or ""), mime=str(m.get("mime") or ""),
                                 kind=str(m.get("kind") or "file"),
                                 is_voice=str(m.get("kind") or "") == "voice")
                        for m in (obj.get("media") or [])
                        if m.get("path")
                    ],
                    reply_to=str(obj.get("reply_to") or ""),
                    # @-mentions of this account in groups — the bridge
                    # computes it from contextInfo.mentionedJid, so group
                    # replies trigger exactly like Telegram's _mentions_me.
                    mentioned=bool(obj.get("mentioned")),
                    ts=ts,
                )
            wa_msg.meta["envelope"] = _wa_envelope(obj, wa_msg.text)
            # The message's full original key (gapfix166): the
            # bridges emit it on the event now, so a reaction to
            # this message can carry the key WhatsApp assigned
            # instead of rebuilding it from bridge memory — a
            # restart, an old message, or a message that arrived
            # while the bridge was down all refused honestly
            # before.  Absent on older bridges: the react path
            # falls back to memory exactly as before.
            _wa_key = _wa_message_key(obj)
            if _wa_key is not None:
                wa_msg.meta["wa_key"] = _wa_key
            # Media the bridge reported WITHOUT a local path (its
            # download failed) was filtered out of wa_msg.media
            # above — silently, until 2026-11-06: the brain then
            # could not tell "no photo was sent" from "a photo was
            # sent and we dropped it", and in the owner's voice
            # claimed the photo never arrived. Stamp the arrival
            # so the brain records it honestly (the brain reads
            # meta["media_unavailable"]).
            _wa_missed = [
                {"kind": str(m.get("kind") or "file"),
                 "reason": str(m.get("download_error")
                               or "download_failed")}
                for m in (obj.get("media") or [])
                if isinstance(m, dict) and not m.get("path")
            ]
            if _wa_missed:
                wa_msg.meta["media_unavailable"] = _wa_missed
            _wa_stamp_quoted(wa_msg, obj)
            _wa_stamp_location(wa_msg, obj)
            _shared_list = obj.get("contacts")
            if isinstance(_shared_list, list) and \
                    _shared_list:
                # Card array: closed shapes, NO user_id —
                # on WhatsApp that is vCard-authored
                # (waid=) and sender-craftable; ownership
                # is phone-equality only at the gateway.
                wa_msg.meta["shared_contacts"] = [{
                    "phone": str(
                        c.get("phone") or "")[:32],
                    "name": str(
                        c.get("name") or "")[:120],
                } for c in _shared_list[:8]
                    if isinstance(c, dict)
                    and c.get("phone")]
            _shared = obj.get("contact")
            if isinstance(_shared, dict) and (
                    _shared.get("phone")
                    or _shared.get("vcard")):
                # Contact card arrival: stamp the closed
                # shape only.  The gateway consumes and
                # strips the digits at intake and attests
                # tier-1 ONLY if the card is the sender's
                # own — a third-party card stores nothing.
                _card_phone = str(
                    _shared.get("phone") or "")[:32]
                if not _card_phone and _shared.get("vcard"):
                    # Older bridge shape: TEL out of the
                    # vCard here, card itself discarded.
                    _tel = re.search(
                        r"TEL[^:\r\n]*:([^\r\n]+)",
                        str(_shared.get("vcard"))[:4096],
                        re.IGNORECASE)
                    if _tel:
                        _card_phone = re.sub(
                            r"[^+\d]", "", _tel.group(1))[:32]
                wa_msg.meta["shared_contact"] = {
                    "phone": _card_phone,
                    "name": str(
                        _shared.get("name") or "")[:120],
                }
            _alt = str((obj.get("from") or {}).get("alt") or "").strip()
            if _alt:
                # The sender's other addressing form (LID ↔ phone
                # JID), reported by the bridge alongside from.id:
                # identity resolution folds both forms of one
                # person into one identity instead of minting a
                # second one per form (register #29).
                wa_msg.meta["sender_alt_id"] = _alt
            # Own-account recognition (ownmsg fix): the bridge
            # delivers the paired account's own messages in
            # groups as ordinary "message" events (Baileys
            # fromMe) as well as own_message events, and this
            # branch used to stamp nothing for them — so the
            # runtime's _is_operator fell through (the sender
            # allowlist is Telegram ids; a group chat is not an
            # owner chat) and the §33 gate fired on the owner's
            # own /game quit. The sender is the paired account
            # when from.id — or its reported alt form — matches
            # the account's phone JID or LID: stamp from_owner,
            # and owner_command when the text parses as a
            # registered command (the same stamps the
            # own_message carve-out applies). Plain own text
            # stays as-him conversation — commands only.
            _from_id = str((obj.get("from") or {}).get("id") or "")
            # Wave 18 — the fromMe shape, first-class. Three proofs
            # the sender is the paired account, any one sufficient:
            # the key's own fromMe flag (the bridge's provenance,
            # previously read for reactions and ignored here), or
            # from.id / its alt form matching a learned own
            # identity by user part (device suffix and @c.us forms
            # included — the exact-string match missed both and
            # filed the owner's self-chat /help as a stranger DM).
            _key = _wa_key or {}
            _proven_own = bool(_key.get("fromMe"))
            _participant = str(_key.get("participant") or "")
            _participant_alt = str(
                _key.get("participantAlt") or "")
            if _proven_own:
                self._learn_own_identity(
                    _from_id, _alt, _participant, _participant_alt)
            _sender_own = _proven_own or self._is_own_jid(_from_id) \
                or self._is_own_jid(_alt) \
                or (_proven_own and (
                    self._is_own_jid(_participant)
                    or self._is_own_jid(_participant_alt)))
            if _sender_own:
                wa_msg.meta["from_owner"] = True
                _chat_kind = str(wa_msg.chat.kind or "")
                _is_status = chat_id == "status@broadcast"
                if self._was_own_reply(
                        chat_id, wa_msg.text, wa_msg.message_id):
                    # Devon's own reply echoing through the
                    # message branch (the own_message branch always
                    # checked this; this branch never did, so a
                    # command-shaped echo re-dispatched as an owner
                    # command — the reply loop). Persist-only,
                    # exactly like the own_message echo.
                    wa_msg.incoming = False
                    wa_msg.meta["own_message"] = True
                    wa_msg.meta["own_reply"] = True
                    wa_msg.meta["own_ignored_reason"] = \
                        "own_reply_echo"
                    _log.info(
                        "whatsapp: own reply echo in %s "
                        "persist-only (message branch)", chat_id)
                elif _is_status:
                    # A status is never a command seat: the
                    # account's own status text must not dispatch
                    # as an owner command answered to
                    # status@broadcast.
                    wa_msg.incoming = False
                    wa_msg.meta["own_message"] = True
                    wa_msg.meta["own_ignored_reason"] = \
                        "status_broadcast"
                elif self._is_self_chat(
                        chat_id, _chat_kind,
                        proven_own=_proven_own,
                        sender_id=_from_id or _participant,
                        sender_alt=_alt or _participant_alt):
                    # The self-chat arriving through the message
                    # branch is the same first-class owner surface
                    # as through own_message: stamp it, so gateway
                    # and runtime owner verdicts agree on either
                    # shape. Plain text is conversation here, not
                    # only commands.
                    wa_msg.meta["self_chat"] = True
                    if not wa_msg.sender:
                        wa_msg.sender = self._own_display_name(obj)
                    if not wa_msg.sender_id:
                        wa_msg.sender_id = self.user_jid or _from_id
                elif _chat_kind.strip().lower() in (
                        str(ChatKind.GROUP), str(ChatKind.DM)) \
                        and _is_command_text(wa_msg.text):
                    wa_msg.meta["owner_command"] = True
            if ts and (time.time() - ts) > STALE_INBOUND_S:
                # Offline-delivered / history-replayed on (re)connect:
                # observed by the runtime, never answered or executed
                # (see STALE_INBOUND_S).
                wa_msg.meta["stale_replay"] = True
            if obj.get("view_once"):
                # The bridge unwrapped a view-once payload (§15):
                # the personal surface preserves the downloaded
                # media before WhatsApp vanishes it.
                wa_msg.meta["view_once"] = True
                if not wa_msg.media:
                    # The bridge could not download it in time —
                    # the personal surface journals the miss
                    # instead of the message passing silently.
                    wa_msg.meta["view_once_media_missing"] = True
                    if _wa_missed:
                        # The bridge's own failure string rides
                        # along so the miss journal names the
                        # reason instead of a bare "download
                        # failed".
                        wa_msg.meta["view_once_download_error"] = str(
                            _wa_missed[0].get("reason")
                            or "download_failed")
            self._deliver(handler, wa_msg)

    # ── lifecycle ────────────────────────────────────────────────────────────
    def run(self, handler: IncomingHandler) -> None:
        """Connect, read forever, reconnect with jittered exponential backoff."""
        attempt = 0
        while not self.stopped:
            connected_at = 0.0
            try:
                sock = socket.create_connection((self.host, self.port), timeout=15)
                self._sock = sock
                sock.settimeout(1.0)
                reader = threading.Thread(target=self._reader_loop, args=(handler,),
                                          name=f"wa-{self.name}-reader", daemon=True)
                reader.start()
                connected_at = time.monotonic()
                # Backoff resets only after a STABLE connection (below):
                # resetting on connect made an instantly-dying bridge
                # flap forever at the minimum delay.
                # The reader clears `connected` on exit. If it dies the
                # socket dropped and we must reconnect — watch its
                # liveness, don't just sleep until stopped.
                while not self.stopped and reader.is_alive():
                    time.sleep(0.25)
                if not self.stopped:
                    _log.warning("whatsapp bridge connection lost")
            except OSError as exc:
                self.connected.clear()
                self._sock = None
                if self.stopped:
                    return
                _log.warning("whatsapp bridge unreachable at %s:%s (%s)",
                             self.host, self.port, exc)
            except Exception as exc:  # noqa: BLE001 - reconnect, never die
                # A non-OSError (thread spawn failure, handler wiring)
                # used to kill run() outright — WhatsApp deaf until a
                # manual restart, with the adapter thread's crash
                # budget as the only net.
                self.connected.clear()
                self._sock = None
                if self.stopped:
                    return
                _log.exception("whatsapp bridge run loop error")
                record_failure("whatsapp.WhatsAppAdapter.run", exc)
            finally:
                if self._sock is not None:
                    try:
                        self._sock.close()
                    except OSError:  # noqa: E103 - socket already dead
                        pass
                    self._sock = None
            if self.stopped:
                return
            if connected_at and time.monotonic() - connected_at >= 30.0:
                attempt = 0  # stable connection earns a fresh ladder
            attempt += 1
            delay = _jittered_backoff(self.reconnect_delay, attempt, cap=60.0)
            _log.warning("whatsapp bridge: reconnecting in %.0fs (attempt %d)",
                         delay, attempt)
            # Interruptible: an owner stop during backoff takes effect
            # now, not after up to 60s of sleep.
            deadline = time.monotonic() + delay
            while not self.stopped and time.monotonic() < deadline:
                time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))

    def wait_for_bridge(self, timeout: float = 60.0) -> bool:
        started = time.monotonic()
        while time.monotonic() - started < timeout:
            if self.connected.is_set():
                return True
            if self.stopped:
                return False
            time.sleep(0.2)
        return False

    def preflight(self) -> None:
        """One-time setup check: is the bridge reachable at all?

        Unlike Telethon's interactive login this never prompts — it just
        fails fast with a clear message when the bridge program isn't
        running, instead of letting ``run()`` spin on reconnect backoff
        silently.
        """
        try:
            sock = socket.create_connection((self.host, self.port), timeout=5)
            sock.close()
        except OSError as exc:
            raise RuntimeError(
                f"whatsapp bridge not reachable at {self.host}:{self.port} "
                f"({exc}); start a bridge first — Devon's pairing "
                "supervisor launches one per paired account (the Go "
                "program under bridge/bin/ by default, or the Node "
                "bridge/whatsapp-bridge.mjs)") from exc

    # ── outbound ─────────────────────────────────────────────────────────────
    def _send_text_outcome(self, chat: ChatRef, text: str,
                           *, reply_to: str = "",
                           buttons: Any = None,
                           mentions: Any = None,
                           fresh: bool = False,
                           buttons_form: str = "",
                           reprobe: bool = False,
                           fake_quote: Any = None,
                           ) -> tuple[SendResult, bool]:
        """One text send; returns ``(result, outcome_known)``.

        ``outcome_known`` is False ONLY when a dispatch's ack was
        lost — the message may already be live and nobody may send
        it again. Every other outcome (delivered, definitively
        refused, never dispatched) is known.

        Send-once guard: a send identical to one whose ack was lost
        inside the window is never dispatched again. It is first
        reconciled against the bridge's own history — visible there
        means the original landed (report success; the bridge's
        history carries no message id, so the result's id is empty
        rather than invented). Not visible means it stays
        unconfirmed and held.

        ``fresh`` marks the first dispatch attempt of a reply the
        runtime composed for a LIVE inbound turn (the gateway sets
        it on that attempt only — its retry layers re-enter with
        fresh=False). A fresh solicited reply is never swallowed by
        the guard: the owner asked again, so the guard entry is
        released and the reply dispatches. Without this, a menu
        whose chunks lost their acks in a boot flap made every
        later identical /help unanswerable for the whole window
        (2026-11-04: the flood, then silence).
        """
        started = time.perf_counter()
        # Wave 48: internal nav tokens never reach the user,
        # whatever path composed this body.
        text = scrub_nav_tokens(text)
        jid = self._jid(chat)
        fq = _fake_quote_payload(fake_quote)
        if fake_quote is not None and fq is None:
            return SendResult(
                ok=False, platform=self.name,
                error="fake quote needs a participant JID and "
                      "quoted words — nothing sent",
                seconds=time.perf_counter() - started), True
        if fq is not None:
            build = getattr(self, "bridge_build", None) or {}
            if build and not build.get("fake_quote"):
                # An older bridge would ignore the field and
                # send the reply PLAIN — a fabricated quote
                # that lands unquoted is a lie about what
                # went out. Refuse; update rebuilds bridges.
                return SendResult(
                    ok=False, platform=self.name,
                    error="this bridge build has no "
                          "fabricated-quote verb yet — "
                          "nothing sent (update rebuilds it)",
                    seconds=time.perf_counter() - started), True
        key = (_canonical_jid(jid, chat.kind), text,
               (fq["participant"], fq["text"]) if fq else None)
        prior = self._unconfirmed_at(key)
        if prior is not None and fresh:
            self._clear_unconfirmed(key)
            _log.warning(
                "whatsapp: releasing a guarded identical send to %s "
                "for a fresh solicited reply (the earlier dispatch's "
                "ack was lost; a new live turn asked again)", jid)
            prior = None
        if prior is not None:
            if self._history_find_own(chat, text, since=prior):
                self._clear_unconfirmed(key)
                self.stats["sent"] += 1
                _log.info("whatsapp: unconfirmed send to %s found in "
                          "bridge history — counting it sent, not "
                          "re-sending", jid)
                return SendResult(ok=True, platform=self.name,
                                  message_id="",
                                  seconds=time.perf_counter() - started), True
            return SendResult(ok=False, platform=self.name,
                              error=UNCONFIRMED_SEND_ERROR,
                                  delivery_unknown=True,
                              seconds=time.perf_counter() - started), False
        last_error = "bridge rejected send"
        request: dict[str, Any] = {"cmd": "send", "chat": jid,
                                   "text": text, "reply_to": reply_to}
        if fq is not None:
            # Fabricated quote: the bridges build contextInfo
            # (stanza + participant + quoted body) from this —
            # no real message need exist in their cache.
            request["fake_quote"] = fq
        if mentions:
            # /tagall's payload: the bridges attach these JIDs as
            # the message's mention set (they notify whether or
            # not the text names them — hidetag rides this).
            request["mentions"] = [str(m) for m in mentions if m]
        # One page at a time for a crowded menu (nav paging):
        # page 1 goes out now with its Next button and the rest
        # of the keyboard waits in the page session — a tap on
        # Next/Back re-renders that page of the same screen. The
        # full keyboard still rides the wire fields and the
        # journal (the form policy names the nav form), but the
        # bridge only ever sees this one page's buttons. When
        # the session could not be opened the keyboard goes out
        # the old way instead of breaking the send.
        send_buttons = buttons
        if buttons and not buttons_form:
            nav_form = self._nav_paging_form(
                buttons, reprobe=reprobe)
            if nav_form is not None:
                nav_key = self._open_button_page_session(
                    chat, text, buttons, nav_form)
                if nav_key:
                    pages = plan_pages(
                        buttons, nav_form,
                        page_size=button_page_size_from_env(),
                        overflow="paginate", nav=True,
                        nav_key=nav_key)
                    if pages:
                        send_buttons = [[
                            (label, data)
                            for label, data in pages[0].buttons]]
        if buttons and self._buttons_requested_form(
                buttons, override=buttons_form,
                reprobe=reprobe) == "text":
            # Text rendering must never print internal nav
            # buttons (wave 48 wa_page leak): drop them; item
            # buttons ride as copyable lines. If nothing is
            # left, the send is plain text.
            send_buttons = strip_nav_buttons(send_buttons) or None
            if send_buttons is None:
                buttons = None
        if buttons:
            # The bridge renders what WhatsApp supports natively
            # and degrades the rest to text action lines — the
            # keyboard is never silently dropped (presentation
            # contract, same as every other platform). When this
            # account's evidence says the quick_reply form does
            # not land, the bridges are asked for the LIST form
            # instead (buttons_style) — same commands, other
            # interactive shape.
            request["buttons"] = [
                [[str(label), str(data)] for label, data in row]
                for row in send_buttons if row]
            # Form + pagination follow the adapter's one
            # keyboard policy (_buttons_wire_fields): the
            # persisted preference, or a keyboard wider than
            # native's 3, goes out list/text; the overflow mode
            # and clamped page size ride along so the bridges
            # page a wide keyboard into ≤10-row ListMessages
            # (or ≤3-button interactive pages) instead of one
            # over-cap message.
            request.update(self._buttons_wire_fields(
                buttons, override=buttons_form, reprobe=reprobe))
        for attempt in (1, 2):
            try:
                response = self._send_cmd(request)
            except Exception:  # noqa: BLE001 - outcome unknown
                # The write may have landed and the reply was
                # lost (a socket TimeoutError/OSError escaping
                # _send_cmd — _send_cmd only marks the timeout
                # and ConnectionError shapes ambiguous itself).
                # An exception here is a lost ack, not a clean
                # failure: guard the key and report unconfirmed,
                # so no retry layer re-dispatches a message that
                # may already be live (groupdup2 — candidate (c)
                # proven: the raise propagated with no guard
                # noted and the gateway's retry re-sent it).
                self._note_unconfirmed(key)
                self.stats["send_errors"] += 1
                return SendResult(ok=False, platform=self.name,
                                  error=UNCONFIRMED_SEND_ERROR,
                                  delivery_unknown=True,
                                  seconds=time.perf_counter()
                                  - started), False
            if response.get("ok"):
                self.stats["sent"] += 1
                if buttons:
                    # What form the keyboard actually went out in
                    # (interactive / list / text-degraded) is
                    # ledgered — and a text degradation is the
                    # evidence that flips later sends to the list
                    # form (see _note_buttons_form). The reported
                    # form is also stashed for this send, so the
                    # buttons journal names the form THIS send
                    # rode ("unknown" when the bridge reported
                    # none — a stale pre-buttons binary, never a
                    # silent gap).
                    self._note_buttons_form(
                        str(response.get("buttons_form") or ""), jid,
                        requested_form=self._buttons_requested_form(
                            buttons, override=buttons_form,
                            reprobe=reprobe))
                    self._last_send_buttons_form = str(
                        response.get("buttons_form") or "unknown")
                    # The dispatched datas are what a tap comes
                    # back as — remember them so the inbound tap
                    # path can recognise one. With nav paging
                    # that is page 1's buttons (items + Next),
                    # not the whole keyboard: a tap for a page
                    # that never went out is not a tap.
                    self._record_sent_button_data(send_buttons, chat)
                # The bridge's reply id is OUR request id — the real
                # WhatsApp message id rides in ``message_id`` (it is
                # the key space delivery receipts use; the request id
                # matched nothing and made receipts unresolvable).
                self._note_sent_ids(response, self._jid(chat))
                return SendResult(
                    ok=True, platform=self.name,
                    message_id=str(response.get("message_id") or ""),
                    seconds=time.perf_counter() - started,
                    # Per-send form verdict (wave 32): the form
                    # THIS keyboard rode, on the result — a caller
                    # proving native render never reads the
                    # adapter-wide stash a concurrent send may
                    # have overwritten.
                    buttons_form=(str(
                        response.get("buttons_form") or "unknown")
                        if buttons else "")), True
            if response.get("ambiguous"):
                # The command reached the bridge; only its ack is
                # missing. The old code retried here on the "timeout"
                # substring — that retry is exactly how one reply
                # became five copies in a real group (2026-11-04).
                # An unconfirmed dispatch is never re-dispatched:
                # guard the key and report the outcome as unknown.
                self._note_unconfirmed(key)
                self.stats["send_errors"] += 1
                return SendResult(ok=False, platform=self.name,
                                  error=UNCONFIRMED_SEND_ERROR,
                                  delivery_unknown=True,
                                  seconds=time.perf_counter() - started), False
            last_error = str(response.get("error") or last_error)
            # only retry transient failures, not rejections
            if "timeout" not in last_error.lower() and \
               "not connected" not in last_error.lower():
                break
            if attempt == 1:
                time.sleep(1.0)
        self.stats["send_errors"] += 1
        return SendResult(ok=False, platform=self.name, error=last_error,
                          seconds=time.perf_counter() - started), True

    def _send_with_retry(self, chat: ChatRef, text: str,
                         *, reply_to: str = "",
                         buttons: Any = None,
                         mentions: Any = None,
                         fresh: bool = False,
                         buttons_form: str = "",
                         reprobe: bool = False,
                         fake_quote: Any = None) -> SendResult:
        """One text send with a single retry on transient bridge failure."""
        result, _outcome_known = self._send_text_outcome(
            chat, text, reply_to=reply_to, buttons=buttons,
            mentions=mentions, fresh=fresh,
            buttons_form=buttons_form, reprobe=reprobe,
            fake_quote=fake_quote)
        return result

    def _send_rendered_image(self, chat: ChatRef, text: str, *,
                             buttons: Any = None,
                             reply_to: str = "",
                             mentions: Any = None,
                             origin_command: str | None = None,
                             buttons_form: str = "",
                             ) -> SendResult | None:
        """Send a table/diff as a PNG image instead of mangled text.

        Returns ``None`` when the text needs no image render — or the
        send cannot ride the media door (a reply, or a mention, has
        no media-door form) — so the caller falls through to the
        plain-text path. Otherwise returns the media send's result
        when the image is out (or its dispatch is unconfirmed — the
        image may already be live, so the caller must NOT fall back
        to text and double-send). A render failure, or a DEFINITIVE
        media refusal, also returns ``None``: the text still goes
        out as text, never dropped. Never raises.
        """
        if reply_to or mentions:
            return None
        # Never raises: a partially-constructed adapter (no
        # __init__ state yet) lazily gains the re-entry guard
        # instead of dying on the missing attribute — the text
        # path below must always stay reachable.
        _render_local = getattr(self, "_render_local", None)
        if _render_local is None:
            _render_local = self._render_local = threading.local()
        if getattr(_render_local, "active", False):
            return None
        try:
            from .whatsapp_render import needs_image_render, render_for_whatsapp
        except Exception as exc:  # noqa: BLE001 - render is garnish
            record_failure(
                "whatsapp.WhatsAppAdapter._send_rendered_image", exc)
            return None
        if not needs_image_render(text):
            return None
        try:
            # Stable path per (chat, text): the media send-once guard
            # keys on (jid, path, caption), so a retry of the same
            # table re-renders the same file and the guard holds the
            # repeat instead of double-sending the image.
            digest = hashlib.sha256(
                f"{self._jid(chat)}\x00{text}".encode()
            ).hexdigest()[:16]
            out_dir = os.path.join(self.media_dir, "renders")
            kind, png = render_for_whatsapp(
                text, out_dir, stem=f"wa-render-{digest}")
            if kind != "image":
                return None
            # The media send's keyboard follow-up re-enters send()
            # with the caption as its body; the guard keeps that
            # re-entry on the plain-text path, or the same table
            # would render again and loop.
            self._render_local.active = True
            try:
                result = self.send_media(
                    chat, MediaRef(path=png, kind="image"),
                    caption=text, buttons=buttons,
                    origin_command=origin_command,
                    buttons_form=buttons_form)
            finally:
                self._render_local.active = False
            if result.ok or result.delivery_unknown \
                    or result.error == UNCONFIRMED_SEND_ERROR:
                return result
            # Definitive refusal (nothing was dispatched) — fall
            # through to the plain-text path below.
            _log.warning(
                "whatsapp: table/diff image send refused (%s); "
                "sending as text", result.error or "bridge error")
            return None
        except Exception as exc:  # noqa: BLE001 - text fallback
            record_failure(
                "whatsapp.WhatsAppAdapter._send_rendered_image", exc)
            _log.warning(
                "whatsapp: table/diff render failed (%s); sending as text",
                exc)
            return None

    def send(self, chat: ChatRef, text: str, *,
             reply_to: str = "",
             buttons: list[list[tuple[str, str]]] | None = None,
             reply_keyboard: list[list[str]] | None = None,
             parse_mode: str = "",
             mentions: list[str] | None = None,
             fresh: bool = False,
             output_kind: str | None = None,
             output_meta: dict[str, Any] | None = None,
             origin_command: str | None = None,
             buttons_form: str = "",
             intent_id: str = "",
             fake_quote: Any = None) -> SendResult:
        """``output_kind`` / ``output_meta`` name the output being
        sent (the producer's own classification — a game move, a
        search result) for the kind keyboards the Telegram bot
        adapter derives from them. Declaring them here is the
        seam the gateway needs: it passes them only to adapters
        whose ``send`` declares them, and without them a game
        reply on WhatsApp could never earn its keyboard.
        ``origin_command`` is the command this reply answers; a
        passed one wins over the tracked origin when deriving the
        reply's keyboard, exactly like ``edit_message``."""
        started = time.perf_counter()
        declared = buttons is not None
        if buttons is None:
            # Derivation parity with the Telegram bot adapter: a
            # caller that declared no keyboard gets the surface's
            # derived one (explicit buttons — including an
            # explicit empty list — always win). Derived before
            # the connected check so a queued send carries the
            # same keyboard the live path would have sent.
            buttons = self._derive_buttons(
                chat, text, origin_command=origin_command,
                output_kind=output_kind,
                output_meta=output_meta)
        derived = (not declared) and bool(buttons)
        # Wave 48: self-chat / help attempts native/list first
        # past a learned text verdict (see _buttons_reprobe).
        reprobe = self._buttons_reprobe(
            chat, buttons, origin_command=origin_command)
        if not self.connected.is_set():
            queued = self._enqueue({
                "kind": "text",
                "chat_id": chat.chat_id,
                "chat_kind": chat.kind,
                "thread_id": chat.thread_id,
                "text": text,
                "reply_to": reply_to,
                "buttons": [[[str(label), str(data)]
                             for label, data in row]
                            for row in buttons if row]
                           if buttons else None,
                "mentions": [str(m) for m in mentions if m]
                            if mentions else None,
                # Wave 68: the flush must decide the keyboard
                # form exactly like the live send — origin and
                # authored form ride the queue, not lost to it.
                "origin_command": origin_command or "",
                "buttons_form": buttons_form or "",
                # Wave 82: the producer's intent name rides the
                # queued row — dedupe keys on it, not payload.
                "intent_id": str(intent_id or ""),
                # The fabricated quote rides the queue too —
                # flushing it plain would misreport the send.
                "fake_quote": _fake_quote_payload(fake_quote),
            })
            # A queued send's form is unknown until the flush —
            # the journal still names what was queued, so the
            # queued keyboard is evidence too, not a gap.
            self._journal_buttons(
                direction="send", chat=chat, buttons=buttons,
                declared=declared, derived=derived,
                output_kind=output_kind, form="queued")
            return queued
        # Convert Telegram HTML / canonical markdown to WhatsApp markdown
        # (game output and styled menus are authored Telegram-first).
        try:
            from .platforms import format_for_platform
            text = format_for_platform(text, "whatsapp")
        except Exception as exc:  # noqa: BLE001
            record_failure('whatsapp.WhatsAppAdapter.send', exc)
        # Tables / diffs would arrive as a mangled wall of reflowed
        # monospace — render to PNG and send the image with the text
        # as caption (audit gap R1-2). A reply or a mention cannot
        # ride the media door, so those stay text; a render failure
        # or a definitive media refusal falls back to text inside
        # the helper, never drops the message.
        rendered = None if fake_quote is not None else \
            self._send_rendered_image(
            chat, text, buttons=buttons, reply_to=reply_to,
            mentions=mentions, origin_command=origin_command,
            buttons_form=buttons_form)
        if rendered is not None:
            if rendered.ok:
                self._journal_buttons(
                    direction="send", chat=chat, buttons=buttons,
                    declared=declared, derived=derived,
                    output_kind=output_kind,
                    form=getattr(self, "_last_buttons_form", ""))
            return rendered
        # WhatsApp caps a text message well above this; split long sends so
        # one giant alert doesn't get silently truncated by the bridge.
        chunks = _split_text(text)
        result: SendResult | None = None
        for i, chunk in enumerate(chunks):
            result = self._send_with_retry(
                chat, chunk,
                reply_to=reply_to if i == 0 else "",
                buttons=buttons if i == 0 else None,
                mentions=mentions if i == 0 else None,
                fresh=fresh,
                buttons_form=buttons_form if i == 0 else "",
                reprobe=reprobe if i == 0 else False,
                fake_quote=fake_quote if i == 0 else None)
            if not result.ok:
                return result
        assert result is not None
        self._journal_buttons(
            direction="send", chat=chat, buttons=buttons,
            declared=declared, derived=derived,
            output_kind=output_kind,
            form=getattr(self, "_last_send_buttons_form", ""))
        return result

    def edit_progress(self, chat: ChatRef, message_id: str,
                      new_text: str) -> dict[str, Any] | None:
        """Queue a live progress edit; never blocks on the network.

        WhatsApp edits are real but narrow: the Go bridge sends a
        protocol edit (whatsmeow BuildEdit) for a message this
        bridge itself sent, inside WhatsApp's edit window; the
        server refuses anything else (someone else's message, a
        window-expired message) and the refusal comes back by
        name. Returns the queued-accept dict, or the bridge's
        verdict dict when the queue is stopped and the synchronous
        fallback ran, or None when throttled (unchanged / too
        soon) or refused — refusals are logged, never hidden, and
        a None here never blocks the caller's real result. Never
        raises.
        """
        if not self.connected.is_set():
            return None
        if not message_id:
            return None
        try:
            if self._live_edit.submit(str(chat.chat_id),
                                      str(message_id), new_text,
                                      context=chat):
                return {"ok": True, "queued": True}
        except Exception as exc:  # noqa: BLE001 - fall through
            record_failure("whatsapp.WhatsAppAdapter.edit_progress", exc)
        # Queue unavailable (stopped): the old synchronous path,
        # gated as before.
        if not self._progress.should_edit(new_text):
            return None
        return self._edit_progress_sync(chat, message_id, new_text)

    def _send_live_edit(self, chat_id: str, message_id: str,
                        item) -> bool:
        """The live-edit queue's send_fn: one bridge edit. Returns
        True only when the edit landed.

        A final render (buttons present) rides the full edit
        verb, so the queued final render keeps its keyboard
        exactly like the synchronous one it replaces (the verb
        owns its own refusal handling, including the
        revoke-and-resend settle). A tick (text only) rides the
        progress sync, as before."""
        chat = item.context
        if chat is None or not self.connected.is_set():
            return False
        # A final render rides the full edit verb — with its buttons
        # when authored, derived from its origin command when not —
        # so the queued final render keeps its keyboard exactly like
        # the synchronous one it replaces. A tick (no buttons, no
        # origin — a progress update, not an answer) rides the
        # progress sync, as before. Routing a buttonless final
        # render to the sync was the "WhatsApp has no buttons"
        # defect: the sync is text-only, so the answer's keyboard
        # never reached the bridge.
        if (item.buttons is not None
                or getattr(item, "origin_command", "")):
            verdict = self.edit_message(
                chat, message_id, item.text, buttons=item.buttons,
                origin_command=getattr(item, "origin_command", "") or "")
            if isinstance(verdict, dict) and verdict.get("ok"):
                return True
            # Flood/rate-limit verdicts back the queue off; they
            # must not count as failures toward dropping the
            # message (wave 55: this leg never parsed them).
            from .live_edit import (LiveEditRateLimited,
                                    _rate_limit_from_error)
            wait = _rate_limit_from_error(
                str((verdict or {}).get("error") or ""))
            if wait is not None:
                raise LiveEditRateLimited(wait)
            return False
        result = self._edit_progress_sync(chat, message_id, item.text)
        if result is not None:
            return True
        from .live_edit import LiveEditRateLimited, _rate_limit_from_error
        wait = _rate_limit_from_error(
            str(getattr(self, "_last_live_edit_error", "") or ""))
        if wait is not None:
            raise LiveEditRateLimited(wait)
        return False

    def _edit_progress_sync(self, chat: ChatRef, message_id: str,
                            new_text: str) -> dict[str, Any] | None:
        """One synchronous bridge edit — the old ``edit_progress``
        body minus the global gate (the queue throttles per
        message instead). Returns the bridge's verdict dict on
        success, None on refusal/failure. Never raises."""
        try:
            from .platforms import format_for_platform
            wire = format_for_platform(new_text or "", "whatsapp")
        except Exception as exc:  # noqa: BLE001 - raw text beats no edit
            record_failure("whatsapp.WhatsAppAdapter.edit_progress", exc)
            wire = new_text or ""
        try:
            response = self._send_cmd(
                {"cmd": "edit", "chat": self._jid(chat),
                 "message_id": str(message_id),
                 "text": wire[:for_platform("whatsapp").max_text]},
                timeout=15)
        except Exception as exc:  # noqa: BLE001 - progress is best-effort
            record_failure("whatsapp.WhatsAppAdapter.edit_progress", exc)
            return None
        if not response.get("ok"):
            self._last_live_edit_error = str(
                response.get("error") or "bridge error")
            _log.debug("whatsapp: edit refused for %s in %s: %s",
                       message_id, chat.key,
                       response.get("error") or "bridge error")
            return None
        self._last_live_edit_error = ""
        return response

    def queue_live_edit(self, chat: ChatRef, message_id: str,
                        text: str, **kwargs: Any) -> bool:
        """The countdown's queued verb: prefer this over the
        synchronous live-session edit — the countdown thread must
        never wait on the network either. Returns True when the
        edit was accepted by the queue.

        ``buttons`` / ``parse_mode`` ride the queued item when
        given (the control funnel's final render), so the queued
        edit reproduces the synchronous one exactly; a tick
        passes neither and rides the progress sync, as before.
        ``origin_command`` rides the item too, so a queued final
        render derives its keyboard from the turn's command even
        when the item carries no authored buttons."""
        try:
            return bool(self._live_edit.submit(
                str(chat.chat_id), str(message_id), text,
                buttons=kwargs.get("buttons"),
                parse_mode=kwargs.get("parse_mode") or "",
                origin_command=kwargs.get("origin_command") or "",
                context=chat,
                # Wave 55: final was silently dropped on this leg
                # alone — WA finals waited the tick interval and a
                # later tick could overwrite the settled render.
                final=bool(kwargs.get("final")),
                sequence=kwargs.get("sequence"),
                stream=kwargs.get("stream") or ""))
        except Exception:  # noqa: BLE001
            return False

    def supersede_live_edit(self, chat: ChatRef,
                            message_id: str) -> bool:
        """Barrier before a synchronous final (see LiveEditQueue)."""
        try:
            return bool(self._live_edit.supersede(
                str(chat.chat_id), str(message_id)))
        except Exception:  # noqa: BLE001
            return False

    def release_live_edit(self, chat: ChatRef,
                          message_id: str) -> None:
        try:
            self._live_edit.release_final(
                str(chat.chat_id), str(message_id))
        except Exception:  # noqa: BLE001
            pass

    def send_media(self, chat: ChatRef, media: MediaRef, *,
                   caption: str = "", parse_mode: str = "",
                   buttons: list[list[tuple[str, str]]] | None = None,
                   origin_command: str | None = None,
                   output_kind: str | None = None,
                   output_meta: dict[str, Any] | None = None,
                   buttons_form: str = "",
                   intent_id: str = "",
                   ) -> SendResult:
        """Send a photo/video/audio/document via the bridge's send_media.

        ``buttons``: the keyboard placement follows the adapter's
        one form policy (:meth:`_buttons_list_form`). A keyboard
        rides ON the media only when the media can head an
        InteractiveMessage (image / video / document, not
        view-once, not a video note) AND the whole keyboard fits
        WhatsApp's native quick_reply set — three or fewer, no
        list preference in force; the bridges head the uploaded
        media with those buttons and the reply's buttons_form is
        ledgered the same way as text sends. Every other keyboard
        rides a follow-up text message instead
        (:meth:`_send_media_buttons_followup`): the media goes
        out bare, and the text door carries the caption + the
        full keyboard under the same policy — native quick_reply
        or the list form — so every action lands as a real
        tappable button. Neither bridge can head media with a
        ListMessage (their send_media paths never read
        ``buttons_style``), and their on-media fallback for an
        over-wide keyboard is inert caption lines — the demotion
        the button fix programme (Lane 2) ends here. This
        parameter existing is also what unblocks the gateway's
        media path, which passes declared buttons only to
        adapters whose send_media declares them. Omitted, the
        keyboard derives from the origin command (passed, else
        tracked) exactly like :meth:`send` — a media-headed reply
        used to go out bare because this verb never derived.

        When the bridge is down the media is queued (path + caption
        + buttons) and flushed on reconnect — same as text; the
        placement is decided when the flush re-enters here."""
        started = time.perf_counter()
        path = (media.path or "").strip()
        if not path:
            return SendResult(ok=False, platform=self.name,
                              error="media has no path",
                              seconds=time.perf_counter() - started)
        # Special forms (parity bundle #10): a VIDEO NOTE is a
        # round video (kind "video_note", alias "ptv") and
        # VIEW-ONCE (media.view_once) wraps a photo/video so the
        # recipient gets one look. Both are validated HERE, before
        # any queueing or wire traffic: a form the media cannot
        # carry is an honest refusal, never a silent plain send —
        # a view-once ask that went out as a permanent copy would
        # be a lie about what was delivered.
        kind = (media.kind or "").lower()
        video_note = kind in ("video_note", "ptv")
        if video_note and kind == "ptv":
            kind = "video_note"
        view_once = bool(getattr(media, "view_once", False))
        if view_once and kind not in ("image", "photo", "video"):
            return SendResult(
                ok=False, platform=self.name,
                error="view-once applies to photos and videos — "
                      f"this is a {kind or 'unknown'} attachment",
                seconds=time.perf_counter() - started)
        # Sound-sticker audio: rides only on a sticker (the
        # bridge nests it on StickerMessage field 26); any other
        # kind with audio attached is a caller error, refused
        # here rather than sent as a silent file with a stray
        # payload.
        audio_path = str(
            getattr(media, "audio_path", "") or "").strip()
        audio_seconds = 0.0
        try:
            audio_seconds = float(
                getattr(media, "audio_seconds", 0) or 0)
        except (TypeError, ValueError):
            audio_seconds = 0.0
        if audio_path and kind != "sticker":
            return SendResult(
                ok=False, platform=self.name,
                error="sound audio only rides on a sticker — "
                      f"this is a {kind or 'unknown'} attachment",
                seconds=time.perf_counter() - started)
        if buttons is None:
            buttons = self._derive_buttons(
                chat, caption, origin_command=origin_command,
                output_kind=output_kind, output_meta=output_meta)
        wire_buttons = (
            [[[str(label), str(data)] for label, data in row]
             for row in buttons if row] if buttons else None)
        # Music-engine v2, generalised: a dressed audio (it carries a
        # caption) goes out as a DOCUMENT, not an audio message: both
        # bridges drop the caption on an audio message (the
        # AudioMessage proto has no caption field), while a document
        # carries the caption and can head the interactive message.
        # The file is the same audio, playable inline. `dressed` is
        # the one-message-card signal — an audio send WITH a caption;
        # every other audio send is untouched. (The v2 trigger was
        # the card thumbnail; the card is text art now, so the
        # caption itself is the signal.) Computed here, before the
        # offline enqueue, so a queued-then-flushed card replays as
        # a document too. Audio only: for every other kind the
        # caption is the follow-up's body (see the ride-along
        # comment below), so `dressed` must not fire there — a
        # captioned image/video/voice/video-note otherwise rides
        # its caption on the media and the follow-up degrades to
        # the bare pointer.
        dressed = kind == "audio" and bool((caption or "").strip())
        send_kind = "document" if (kind == "audio" and dressed) else kind
        # Keyboard placement (the form policy decides, see the
        # docstring): ON the media only when the media can head an
        # interactive message and the policy keeps the native form;
        # otherwise the keyboard rides the follow-up text message
        # and the media goes out bare — caption included, since
        # the caption is the follow-up's body there. View-once and
        # video-note sends never take the interactive head (the
        # wrap would replace the very form the caller asked for).
        headable = (send_kind in ("image", "photo", "video", "document",
                                  "file")
                    and not view_once and not video_note)
        # On-media only in the native form: a list or text
        # keyboard rides the follow-up text door instead (the
        # bridges paginate the list there; text lines need no
        # header), exactly as the list form always has. A
        # nav-paged keyboard reports "quick" too, but its FULL
        # keyboard cannot head the media — it rides the
        # follow-up text door, where nav paging renders it one
        # page at a time.
        # Wave 68: media decides through the same reprobe as
        # text — a learned text verdict must not demote a
        # media keyboard to caption lines either; an authored
        # buttons_form outranks the preference for this send.
        reprobe = self._buttons_reprobe(
            chat, buttons, origin_command=origin_command)
        on_media = bool(wire_buttons) and headable and \
            self._buttons_requested_form(
                buttons, override=buttons_form,
                reprobe=reprobe) == "quick" and \
            self._nav_paging_form(buttons, reprobe=reprobe) is None
        ride_along = bool(wire_buttons) and not on_media
        if not self.connected.is_set():
            entry: dict[str, Any] = {
                "kind": "media",
                "chat_id": chat.chat_id,
                "chat_kind": chat.kind,
                "thread_id": chat.thread_id,
                "path": path,
                "media_kind": send_kind,
                "name": media.name or "",
                "caption": caption,
                "buttons": wire_buttons,
                "view_once": view_once,
                "origin_command": origin_command or "",
                "buttons_form": buttons_form or "",
                "intent_id": str(intent_id or ""),
            }
            if audio_path:
                entry["audio_path"] = audio_path
                entry["audio_seconds"] = audio_seconds
            return self._enqueue(entry)
        # Same send-once guard as text (see _send_text_outcome): a
        # media dispatch whose ack was lost is never re-dispatched.
        # History cannot reconcile media, so a guarded repeat is
        # simply held unconfirmed.
        media_key = (_canonical_jid(self._jid(chat), chat.kind),
                     "\x00media\x00" + path + "\x00"
                     + (audio_path + "\x00" if audio_path else "")
                     + caption)
        if self._unconfirmed_at(media_key) is not None:
            return SendResult(ok=False, platform=self.name,
                              error=UNCONFIRMED_SEND_ERROR,
                                  delivery_unknown=True,
                              seconds=time.perf_counter() - started)
        cmd: dict[str, Any] = {
            "cmd": "send_media",
            "chat": self._jid(chat),
            "path": path,
            # In the ride-along form the media goes out bare: the
            # caption is the follow-up text's body (the send-once
            # guard key above still keys on the original caption).
            # A dressed card is the exception: its caption rides the
            # document itself — the card is complete in message 1 —
            # and the follow-up below is just the keyboard under the
            # bare pointer, never the caption twice.
            "caption": caption if (dressed or not ride_along) else "",
            # The kind rides along (the offline enqueue payload has
            # always carried it): a sticker WebP or an animation
            # should reach the bridge AS what it is (§21). Whether
            # the bridge renders kinds beyond voice is the bridge's
            # side of the contract — reported, not assumed.
            "media_kind": send_kind,
        }
        if audio_path:
            cmd["audio_path"] = audio_path
            cmd["audio_seconds"] = audio_seconds
        if on_media:
            cmd["buttons"] = wire_buttons
            cmd.update(self._buttons_wire_fields(
                buttons, override=buttons_form, reprobe=reprobe))
        if kind in ("voice", "ptt"):
            cmd["ptt"] = True  # voice-note bubble instead of an audio file
        if video_note:
            # A round video note (bundle #10): the bridges build
            # the protocol's ptv form — not a plain video file.
            cmd["ptv"] = True
        if view_once:
            cmd["view_once"] = True
        try:
            response = self._send_cmd(cmd, timeout=60)
        except Exception:  # noqa: BLE001 - outcome unknown
            # Same lost-ack law as text (see _send_text_outcome):
            # an exception escaping _send_cmd means the media
            # write may have landed with the reply lost — guard
            # the key and report unconfirmed, never re-dispatch.
            self.stats["send_errors"] += 1
            self._note_unconfirmed(media_key)
            return SendResult(ok=False, platform=self.name,
                              error=UNCONFIRMED_SEND_ERROR,
                                  delivery_unknown=True,
                              seconds=time.perf_counter() - started)
        if response.get("ok"):
            self._clear_unconfirmed(media_key)
            self.stats["sent"] += 1
            if on_media:
                self._note_buttons_form(
                    str(response.get("buttons_form") or ""),
                    self._jid(chat),
                    requested_form=self._buttons_requested_form(
                        buttons, override=buttons_form,
                        reprobe=reprobe))
                self._record_sent_button_data(buttons, chat)
            self._note_sent_ids(response, self._jid(chat))
            if ride_along:
                # The media is confirmed out; only now does the
                # keyboard follow (an unconfirmed dispatch must
                # not sprout a follow-up the guard cannot hold).
                # A dressed card already carries its caption on the
                # document — the follow-up is the keyboard under the
                # bare pointer, never the caption twice.
                self._send_media_buttons_followup(
                    chat, "" if dressed else caption, buttons,
                    origin_command=origin_command,
                    buttons_form=buttons_form)
            # B1: bridge partial success (media landed, caption/
            # buttons follow-up failed) surfaces as degraded-ok.
            _degraded = scrub_secrets(
                str(response.get("degraded") or ""))
            return SendResult(ok=True, platform=self.name,
                              message_id=str(response.get("message_id") or ""),
                              error=_degraded,
                              delivery_degraded=bool(_degraded),
                              seconds=time.perf_counter() - started)
        self.stats["send_errors"] += 1
        if response.get("ambiguous"):
            # Dispatched, ack lost — never re-dispatched (see
            # _send_text_outcome for the incident this prevents).
            self._note_unconfirmed(media_key)
            return SendResult(ok=False, platform=self.name,
                              error=UNCONFIRMED_SEND_ERROR,
                                  delivery_unknown=True,
                              seconds=time.perf_counter() - started)
        return SendResult(ok=False, platform=self.name,
                          error=str(response.get("error") or "bridge rejected media"),
                          seconds=time.perf_counter() - started)

    def _send_media_buttons_followup(
            self, chat: ChatRef, caption: str, buttons: Any, *,
            origin_command: str | None = None,
            buttons_form: str = "") -> None:
        """The text message that carries a media send's keyboard
        when the media itself cannot head it (see :meth:`send_media`
        for the placement rule): the producer's caption — or the
        bare pointer :data:`_MEDIA_KEYBOARD_BODY` when there is
        none — plus the full keyboard, through the ordinary text
        door, so the one form policy gives it native quick_reply
        or the list form exactly like any text delivery and every
        action stays tappable.

        The media is already delivered when this runs: a failed
        follow-up never fails the media send (an error verdict
        would invite the gateway's retry to duplicate the media).
        It is journaled by name instead — the delivery's record
        says the keyboard did not land, rather than the actions
        silently printing as dead rows somewhere."""
        body = str(caption or "").strip() or _MEDIA_KEYBOARD_BODY
        try:
            result = self.send(
                chat, body, buttons=buttons,
                origin_command=origin_command,
                buttons_form=buttons_form)
            error = "" if result.ok else str(
                result.error or "send failed")
        except Exception as exc:  # noqa: BLE001 - journaled, not raised
            error = str(exc)
        if error:
            count = sum(len(row) for row in buttons if row) \
                if buttons else 0
            record_failure(
                "whatsapp.WhatsAppAdapter.send_media.buttons",
                RuntimeError(
                    "media landed but its keyboard follow-up did "
                    f"not: {error} (chat {chat.key}, "
                    f"{count} buttons)"))

    def send_voice(self, chat: ChatRef, audio_path: str, *,
                   caption: str = "") -> SendResult:
        """Send a voice note. Convenience wrapper over :meth:`send_media`."""
        return self.send_media(
            chat, MediaRef(path=audio_path, kind="voice"), caption=caption)

    def send_view_once(self, chat: ChatRef, media_path: str, *,
                       kind: str = "image",
                       caption: str = "") -> SendResult:
        """Send a photo/video as VIEW-ONCE (parity bundle #10):
        the recipient gets one look. Convenience wrapper over
        :meth:`send_media` with the view-once form set — the
        bridges put the flag/wrap on the wire, verified there."""
        return self.send_media(
            chat, MediaRef(path=media_path, kind=kind, view_once=True),
            caption=caption)

    def send_video_note(self, chat: ChatRef, video_path: str, *,
                        caption: str = "") -> SendResult:
        """Send a ROUND video note (parity bundle #10): the
        protocol's ptv form, not a plain video file. Convenience
        wrapper over :meth:`send_media`."""
        return self.send_media(
            chat, MediaRef(path=video_path, kind="video_note"),
            caption=caption)

    def mark_read(self, chat: ChatRef) -> bool:
        """Send read receipts for a chat. Best-effort: older bridges that
        don't implement the ``read`` command answer ok:false and we return
        False instead of raising."""
        if not self.connected.is_set():
            return False
        response = self._send_cmd(
            {"cmd": "read", "chat": self._jid(chat)}, timeout=10)
        return bool(response.get("ok"))

    def set_presence(self, online: bool) -> dict[str, Any]:
        """Assert the account's global presence (§15 always-online).

        The bridge's ``presence`` verb: whatsmeow SendPresence on
        the Go engine, Baileys sendPresenceUpdate with no chat on
        the Node engine.  Returns the bridge's verdict dict — a
        bridge that doesn't implement the verb answers ok:false
        with that reason, never a fake success."""
        return self._admin_cmd("presence", {
            "state": "available" if online else "unavailable"},
            timeout=10)

    def view_status(self, poster_id: str, message_id: str,
                    ts: float = 0.0, poster_alt_id: str = ""
                    ) -> dict[str, Any]:
        """Mark one contact status as viewed by this account (§15
        status viewing): the bridge's ``status_view`` verb sends
        the read receipt for that status post (whatsmeow MarkRead
        on status@broadcast / Baileys readMessages with the
        status key).  The bridge's verdict dict comes back —
        ok:false carries the honest reason, and a landed view
        carries ``receipt_mode``: "read" when the poster is
        notified, "read-self" when the account's WhatsApp read
        receipts are OFF and the platform downgraded the receipt
        so the poster never sees it (the bridges read the
        account's privacy setting to say so; a rung that cannot
        read it reports "unknown").  *ts* (the post's timestamp)
        is accepted for call-shape compatibility and deliberately
        NOT sent: the bridges stamp the receipt at read time,
        like the phone (status mining, 2026-11-07).
        *poster_alt_id* (gapfix166) is the poster's OTHER
        addressing form (LID <-> phone) when the bridge reported
        one: the bridges prefer it as the receipt's participant,
        because a status keyed under one form while the receipt
        carries the other is a silent no-op that still returns
        ok.  Absent, the payload is exactly the old shape."""
        poster_id = str(poster_id or "").strip()
        message_id = str(message_id or "").strip()
        poster_alt_id = str(poster_alt_id or "").strip()
        if not poster_id or not message_id:
            return {"ok": False,
                    "error": "status_view needs the poster's jid "
                             "and the status message id"}
        payload: dict[str, Any] = {
            "message_id": message_id, "from": poster_id}
        if poster_alt_id:
            payload["from_alt"] = poster_alt_id
        return self._admin_cmd("status_view", payload,
                               timeout=10)

    def send_status(self, text: str = "", *,
                    media_path: str = "",
                    caption: str = "",
                    audience: list[str] | None = None,
                    mentions: list[str] | None = None
                    ) -> dict[str, Any]:
        """Post a status as the account owner (§15 status
        posting — the send half of the status family, the
        owner's /poststatus): the bridges' ``status_send``
        verb. Text, or an image/video already on disk with an
        optional caption. The Go engine's whatsmeow resolves
        the audience from the account's server-side status
        recipients and cannot take a per-post list — a
        non-empty *audience* there is refused in words,
        never silently posted wider than asked; the Baileys
        rung needs the explicit statusJidList — *audience*
        when given, else the account's own status privacy
        list applied to the bridge's session contacts, else
        an honest refusal (a status encrypted for nobody is
        not a post). Changing the account's audience itself
        is :meth:`set_status_audience`. The bridge's verdict
        dict comes back — ok carries the new status message
        id, ok:false the honest reason."""
        text = str(text or "").strip()
        media_path = str(media_path or "").strip()
        if not text and not media_path:
            return {"ok": False,
                    "error": "status_send needs text or a "
                             "media path"}
        payload: dict[str, Any] = {
            "text": text, "path": media_path,
            "caption": str(caption or "")}
        if audience:
            payload["audience"] = [str(a) for a in audience if a]
        if mentions:
            # Status mentions (/statusmention): JIDs the
            # status must notify; both bridges put them in
            # the message contextInfo mentionedJid.
            payload["mentions"] = [str(m) for m in mentions if m]
        return self._admin_cmd("status_send", payload,
                               timeout=30)

    def send_group_status(self, group: ChatRef | str,
                          text: str = "", *,
                          media_path: str = "",
                          caption: str = "") -> dict[str, Any]:
        """Post a GROUP status (groupStatusMessageV2 — the
        purple-ring status a group shows): the bridges'
        ``group_status_send`` verb. Text, or an image/video
        already on disk with an optional caption — the same
        content shape as :meth:`send_status`, wrapped in the
        V2 envelope instead of sent to status@broadcast.

        The audience IS the group: both engines relay to the
        @g.us JID and encrypt with the group's sender key, so
        every member is reached and NO per-person audience
        list rides the wire — there is no audience parameter
        here, and no participant JID in either form (phone or
        LID) is ever substituted for the destination: the
        group JID is the destination, whatever alternate form
        the poster or any member carries (the statusview fix's
        poster_alt_id lesson — the alt rides view/react, never
        the send's destination). A non-group JID is refused
        rather than misrouted as an ordinary message. Per
        engine, both probed live against the pinned
        libraries: the Go engine sends TEXT — whatsmeow's
        stanza typing does not descend into the V2 envelope,
        so a media group status there would go out as a
        text-typed stanza with no mediatype and is refused
        by the bridge. Baileys refuses everything on the
        pinned 6.7.24 — its protocol definitions carry no
        groupStatusMessageV2 field (a probe envelope encodes
        to zero bytes), so the bridge refuses and names the
        Go engine and the Baileys upgrade that would carry
        the field; on a Baileys that carries it, text sends,
        and media sends only when its message typing unwraps
        the envelope. Media group statuses are refused on
        both engines today, each naming its reason — never a
        faked post. The bridge's verdict dict comes back — ok
        carries the new status message id, ok:false the
        honest reason."""
        group_jid = self._group_jid(group)
        if not group_jid.endswith("@g.us"):
            return {"ok": False,
                    "error": "a group status needs a group "
                             "(@g.us) — that chat is not one"}
        text = str(text or "").strip()
        media_path = str(media_path or "").strip()
        if not text and not media_path:
            return {"ok": False,
                    "error": "group_status_send needs text or a "
                             "media path"}
        payload: dict[str, Any] = {
            "group": group_jid, "text": text,
            "path": media_path, "caption": str(caption or "")}
        return self._admin_cmd("group_status_send", payload,
                               timeout=30)

    # ── status depth (parity bundle #13) ─────────────────
    #: What a viewers count actually covers, in the
    #: read-verdict tradition: the bridges remember views
    #: from the read receipts the server delivers them, and
    #: WhatsApp offers a linked device no server-side
    #: viewer list — so the count is views THIS bridge has
    #: seen since it connected, and zero seen is worded "no
    #: views seen", never "nobody viewed".
    _VIEWERS_COVERAGE = (
        "views this bridge has seen since it connected — "
        "WhatsApp gives a linked device no server-side "
        "viewer list, so views from before it connected, "
        "or while it was down, are not in this count")

    def status_audience(self) -> dict[str, Any]:
        """Read the account's status audience (parity #13):
        the bridges' ``status_audience`` verb — the account's
        status privacy list, normalized to the shared
        vocabulary (contacts / except / only). Both engines
        read the same status-namespace list the phone sets.
        The verdict passes through; ``list_known`` False
        means the list itself could not be handed back, so
        the mode stands alone."""
        return self._admin_cmd("status_audience", {},
                               timeout=20)

    def set_status_audience(self, mode: str,
                            audience: list[str] | None = None
                            ) -> dict[str, Any]:
        """Set the account's status audience (parity #13):
        the bridges' ``status_audience_set`` verb. The
        shape rule runs BEFORE traffic
        (:func:`status_audience_shape_error` — contacts
        takes no list, except/only name their people, and
        entries are person JIDs). Both bridges prove the
        write by reading the list back, so an ok verdict
        carries the server's values, not the requested
        ones."""
        entries = [str(a).strip() for a in (audience or [])
                   if str(a).strip()]
        problem = status_audience_shape_error(mode, entries)
        if problem:
            return {"ok": False, "error": problem}
        return self._admin_cmd(
            "status_audience_set",
            {"mode": str(mode).strip().lower(),
             "list": entries}, timeout=30)

    def status_viewers(self, message_id: str
                       ) -> dict[str, Any]:
        """Who has viewed one of the account's status posts
        (parity #13): the bridges' ``status_viewers`` verb.
        The bridges answer from the read receipts they have
        seen for the post (see :data:`_VIEWERS_COVERAGE`,
        attached here like search's coverage line);
        ``posted_here`` says whether this bridge was the
        one that posted it."""
        mid = str(message_id or "").strip()
        if not mid:
            return {"ok": False,
                    "error": "status_viewers needs the "
                             "status post's id"}
        verdict = self._admin_cmd(
            "status_viewers", {"message_id": mid}, timeout=15)
        if verdict.get("ok"):
            verdict = dict(verdict)
            verdict["coverage"] = self._VIEWERS_COVERAGE
        return verdict

    # ── chat & privacy ops (FEI gap wave F) ─────────────────────
    # Owner-invoked verbs on his own account, each riding a
    # bridge command both engines implement (Go/whatsmeow +
    # Baileys — see bridge/gobridge/messages.go and
    # bridge/whatsapp-bridge.mjs).  Every method returns the
    # bridge's verdict dict: ok:false carries the honest reason
    # (a rung that lacks the verb says so), never a fake success.

    def edit_message(self, chat: ChatRef, message_id: str,
                     text: str, *,
                     buttons: list[list[tuple[str, str]]] | None = None,
                     origin_command: str = "",
                     ) -> dict[str, Any]:
        """Edit one of this account's OWN messages — the bridge's
        ``edit`` verb WITHOUT edit_progress's throttle (that one
        serves progressive display; this is the owner's /editmsg).
        Both bridges refuse a target that isn't the account's own
        or isn't in their memory, and WhatsApp's ~15-minute edit
        window is enforced server-side — refusals come back in
        the verdict, verbatim.

        ``buttons`` (buttons completion, 2026-11-08) is
        presence-significant, mirroring the session layer's
        contract: None derives the keyboard from the origin
        command (passed, else the chat's tracked one) exactly like
        :meth:`send` — a working-message edit used to land
        text-only because this verb never derived; a list REPLACES
        the message with that text + keyboard (both bridges rebuild
        the interactive/list replacement inside the edit wrap); an
        EMPTY list is a keyboard-CLEARING edit — the settled
        render. When a bridge refuses a clearing edit outright
        (window expired, target forgotten), the adapter falls
        back to revoke + a fresh send of the settled render, so a
        settled card never keeps live buttons: the verdict then
        carries ``via: "revoke_resend"`` and the NEW message_id
        (the session registry re-keys on the next render, its
        standing self-heal).

        The text is converted to the WhatsApp dialect first (the
        one-formatting-system law): ``send`` and ``edit_progress``
        both convert, and this verb skipping the conversion was a
        divergence — canonical ``**bold**`` edited in through here
        would have shown its raw markers in the chat.
        """
        message_id = str(message_id or "").strip()
        if not message_id:
            return {"ok": False, "error": "edit needs a message_id"}
        wire = str(text or "")
        try:
            from .platforms import format_for_platform
            wire = format_for_platform(wire, "whatsapp")
        except Exception as exc:  # noqa: BLE001 - raw beats no edit
            record_failure("whatsapp.WhatsAppAdapter.edit_message", exc)
        if buttons is None:
            derived = True
            buttons = self._derive_buttons(
                chat, text, origin_command=origin_command or None)
        else:
            derived = False
        payload: dict[str, Any] = {
            "chat": self._jid(chat), "message_id": message_id,
            "text": wire}
        if buttons is not None:
            payload["buttons"] = [
                [[str(label), str(data)] for label, data in row]
                for row in buttons if row]
            # The same one form policy as every other delivery
            # path (_buttons_wire_fields) — an edited card's
            # overflow buttons paginate (the bridges put page
            # one in the edit and follow with the rest) instead
            # of demoting to inert text. A keyboard-CLEARING
            # edit (empty list) carries no fields: nothing to
            # page. Edits pass nav=False: an edit hands the
            # whole keyboard to the bridge (no page session
            # behind an edit), so the nav form must not apply.
            if buttons:
                payload.update(self._buttons_wire_fields(
                    buttons, nav=False,
                    reprobe=self._buttons_reprobe(
                        chat, buttons,
                        origin_command=origin_command or None)))
        verdict = self._admin_cmd("edit", payload, timeout=15)
        if verdict.get("ok") and buttons:
            # The bridges report the edited keyboard's form
            # (and its page count / ids when paginated) — feed
            # it to the same evidence loop as a send and name
            # it in the journal; a bridge that reports nothing
            # leaves the form honestly empty rather than
            # counting an edit against a stale binary. The
            # edited keyboard is tappable too, so its datas
            # join the tap watch and its page ids the echo set.
            reported = str(verdict.get("buttons_form") or "")
            if reported:
                self._note_buttons_form(
                    reported, self._jid(chat),
                    requested_form=self._buttons_requested_form(
                        buttons, nav=False,
                        reprobe=self._buttons_reprobe(
                            chat, buttons,
                            origin_command=origin_command
                            or None)))
            self._note_sent_ids(verdict, self._jid(chat))
            self._record_sent_button_data(buttons, chat)
            self._journal_buttons(
                direction="edit", chat=chat, buttons=buttons,
                declared=not derived, derived=derived,
                output_kind=None, form=reported)
        if verdict.get("ok") or buttons is None or len(buttons) > 0:
            return verdict
        # A keyboard-CLEARING edit the bridge refused: revoke the
        # card and re-send the settled render without buttons, so
        # the settled state is what the chat actually shows.
        revoked = self._admin_cmd("message_delete", {
            "chat": self._group_jid(chat), "message_id": message_id})
        if not revoked.get("ok"):
            return verdict
        resent = self.send(chat, str(text or ""), buttons=[])
        if not resent.ok:
            return {"ok": False,
                    "error": "edit refused ("
                             + str(verdict.get("error") or "bridge error")
                             + "); the card was revoked but the settled "
                               "re-send failed: "
                             + str(resent.error or "send failed")}
        return {"ok": True, "message_id": resent.message_id,
                "via": "revoke_resend"}

    def chat_modify(self, chat: ChatRef, *,
                    archive: bool | None = None,
                    pin: bool | None = None,
                    mute_seconds: int | None = None,
                    read: bool | None = None) -> dict[str, Any]:
        """Chat-state changes on one chat — archive / pin / mute /
        mark read-or-unread — via the bridges' ``chat_modify``
        (whatsmeow app-state patches / Baileys chatModify).
        Tri-state: a field left None is not sent, so the bridge
        leaves that aspect alone.  mute_seconds: -1 = no end,
        0 = unmute, >0 = that many seconds."""
        payload: dict[str, Any] = {"chat": self._jid(chat)}
        if archive is not None:
            payload["archive"] = bool(archive)
        if pin is not None:
            payload["pin"] = bool(pin)
        if mute_seconds is not None:
            payload["mute_seconds"] = int(mute_seconds)
        if read is not None:
            payload["read"] = bool(read)
        if len(payload) == 1:
            return {"ok": False,
                    "error": "chat_modify needs at least one change"}
        return self._admin_cmd("chat_modify", payload, timeout=20)

    def chat_archive(self, chat: ChatRef,
                     archived: bool) -> dict[str, Any]:
        return self.chat_modify(chat, archive=archived)

    def chat_mute(self, chat: ChatRef, *,
                  seconds: int | None) -> dict[str, Any]:
        """Mute/unmute one CHAT (not a member): seconds -1 = no
        end, 0 = unmute, >0 = mute for that long."""
        return self.chat_modify(chat, mute_seconds=seconds)

    def chat_mark_read(self, chat: ChatRef,
                       read: bool) -> dict[str, Any]:
        """Mark a whole chat read (True) or unread (False) — the
        chat-list state, distinct from mark_read's receipts."""
        return self.chat_modify(chat, read=read)

    def star_message(self, chat: ChatRef, message_id: str,
                     star: bool = True) -> dict[str, Any]:
        """Star/unstar one message (bridges' ``message_star``):
        the key is built from bridge memory — a message neither
        bridge has seen is an honest refusal."""
        message_id = str(message_id or "").strip()
        if not message_id:
            return {"ok": False,
                    "error": "star needs a message_id"}
        return self._admin_cmd("message_star", {
            "chat": self._jid(chat), "message_id": message_id,
            "star": bool(star)}, timeout=15)

    def react_message(self, chat: ChatRef, message_id: str,
                      emoji: str = "",
                      key: dict[str, Any] | None = None
                      ) -> dict[str, Any]:
        """React to one CHAT message as the owner (bridges'
        ``react``; parity G1 — the message-level sibling of
        react_status).  *key* (gapfix166) is the message's full
        original key as the bridge reported it on the inbound
        event (remoteJid/id/participant/fromMe) — the bridges
        prefer it over their own memory, so a message the
        bridge has not seen in this process lifetime still
        reacts instead of refusing honestly.  A malformed key
        (no remoteJid/id) refuses here, never half-shaped on
        the wire; absent, the bridges rebuild the key from
        memory exactly as before.  An empty emoji REMOVES the
        owner's reaction (the shape the phone itself sends)."""
        message_id = str(message_id or "").strip()
        if not message_id:
            return {"ok": False,
                    "error": "react needs a message_id"}
        payload: dict[str, Any] = {
            "chat": self._jid(chat), "message_id": message_id,
            "emoji": str(emoji or "")}
        if key is not None:
            shaped = _wa_message_key({"key": key})
            if shaped is None:
                return {"ok": False,
                        "error": "react key needs remoteJid and "
                                 "id"}
            payload["key"] = shaped
        return self._admin_cmd("react", payload, timeout=15)

    def forward_message(self, chat: ChatRef, message_id: str,
                        dest: ChatRef) -> dict[str, Any]:
        """Forward one message into another chat as the owner
        (bridges' ``forward``; parity G1).  Both engines re-send
        the ORIGINAL message out of bridge memory with the
        forwarded mark — never a retyped copy; a message the
        bridge never saw, and view-once wraps, refuse honestly.
        One call is one forward: this verb never retries, so a
        command can never double-send by accident."""
        message_id = str(message_id or "").strip()
        if not message_id:
            return {"ok": False,
                    "error": "forward needs a message_id"}
        return self._admin_cmd("forward", {
            "chat": self._jid(chat), "message_id": message_id,
            "dest": self._jid(dest)}, timeout=30)

    def react(self, chat: ChatRef, message_id: str,
              emoji: str, key: dict[str, Any] | None = None
              ) -> SendResult:
        """The §22 base reaction verb, carried on WhatsApp by
        the bridges' ``react`` (parity G1): before this, the
        adapter inherited the base class's honest "reactions
        not supported" — the verb simply didn't exist on either
        engine.  An empty emoji removes the reaction.  *key*
        (gapfix166) is the message's full original key when
        the caller holds it (the acknowledge path passes the
        inbound message's wa_key) — the bridges prefer it over
        their own memory."""
        verdict = self.react_message(chat, message_id, emoji,
                                     key=key)
        if isinstance(verdict, dict) and verdict.get("ok"):
            return SendResult(ok=True, platform=self.name,
                              message_id=str(message_id or ""))
        error = ""
        if isinstance(verdict, dict):
            error = str(verdict.get("error") or "")
        return SendResult(ok=False, platform=self.name,
                          error=error or "the bridge refused")

    def react_status(self, poster_id: str, message_id: str,
                     emoji: str, poster_alt_id: str = ""
                     ) -> dict[str, Any]:
        """React to one contact status post as the owner (the
        status_react toggle's verb): the bridges' ``status_react``
        — a reaction keyed on the post at status@broadcast.
        *poster_alt_id* (gapfix166) is the poster's OTHER
        addressing form when the bridge reported one: the
        bridges prefer it as the reaction's participant (and, on
        the Baileys rung, its audience), because a reaction
        keyed under the wrong form is dropped silently.  Absent,
        the payload is exactly the old shape."""
        poster_id = str(poster_id or "").strip()
        message_id = str(message_id or "").strip()
        emoji = str(emoji or "").strip()
        poster_alt_id = str(poster_alt_id or "").strip()
        if not poster_id or not message_id or not emoji:
            return {"ok": False,
                    "error": "status_react needs the poster's jid, "
                             "the status message id and an emoji"}
        payload: dict[str, Any] = {
            "message_id": message_id, "from": poster_id,
            "emoji": emoji}
        if poster_alt_id:
            payload["from_alt"] = poster_alt_id
        return self._admin_cmd("status_react", payload,
                               timeout=15)

    # -- own identity (§/parity G3, census bundle #5) --------
    # The account could be READ (a push name arrives on every
    # message) but nothing on it could be CHANGED — no verb
    # existed on either engine.  These ride the bridges'
    # profile/privacy verbs; a refusal (WhatsApp rate-limits
    # profile changes) surfaces verbatim, never retried here.

    def get_profile(self) -> dict[str, Any]:
        """The account's current identity as the bridges read
        it: {"ok", "name", "about", "has_photo"} — a bridge
        that could not read the about/photo says so in
        "info_error" instead of inventing values."""
        return self._admin_cmd("profile_get", {}, timeout=15)

    def contact_info(self, jid: str, *, timeout: float = 20
                     ) -> dict[str, Any]:
        """One OTHER contact, live (bridges' ``contact_info``):
        {"ok", "jid", "registered", "about", "has_photo",
        "photo_url", "picture_id", "verified_name", "lid",
        "business"}.  The about is the profile About text, the
        photo URL is the direct image URL when the account's
        privacy lets it through, the LID is WhatsApp's linked
        identity for the number, and "business" carries the
        business profile (description, email, address, website)
        when the contact is a business — absent otherwise, never
        invented.  "registered" is False when WhatsApp says the
        number is not on WhatsApp at all.  {} when the bridge is
        down; {"ok": False, ...} with the honest reason when the
        read itself refuses.  Last seen is NOT in here: WhatsApp
        publishes no last-seen fetch — it only arrives through
        presence subscription, which Devon does not run — so the
        dossier says so instead of faking a time."""
        jid = str(jid or "").strip()
        if not jid:
            return {"ok": False,
                    "error": "contact_info needs a JID"}
        if "@" not in jid:
            digits = "".join(c for c in jid if c.isdigit())
            if not digits:
                return {"ok": False,
                        "error": "contact_info needs a JID or "
                                 "phone number"}
            jid = f"{digits}@s.whatsapp.net"
        return self._admin_cmd("contact_info", {"jid": jid},
                               timeout=timeout)

    def set_profile_name(self, name: str) -> dict[str, Any]:
        """Set the account's profile (push) name (bridges'
        ``profile_set`` field=name: whatsmeow app-state
        push-name patch / Baileys updateProfileName)."""
        name = str(name or "").strip()
        if not name:
            return {"ok": False,
                    "error": "a profile name cannot be empty"}
        return self._admin_cmd("profile_set", {
            "field": "name", "value": name}, timeout=20)

    def set_about(self, text: str) -> dict[str, Any]:
        """Set the account's About text (bridges' ``profile_set``
        field=about: whatsmeow SetStatusMessage — the profile
        "about", not a status broadcast — / Baileys
        updateProfileStatus).  An empty text clears it."""
        return self._admin_cmd("profile_set", {
            "field": "about", "value": str(text or "")},
            timeout=20)

    def set_profile_photo(self, path: str = "", *,
                          remove: bool = False) -> dict[str, Any]:
        """Set (or remove) the account's profile photo from a
        local image file (bridges' ``profile_set`` field=photo).
        The Go rung needs JPEG — WhatsApp's own picture
        contract — and refuses other formats in words; the
        Baileys rung crops/resizes any image itself."""
        if remove:
            return self._admin_cmd("profile_set", {
                "field": "photo", "remove": True}, timeout=30)
        path = str(path or "").strip()
        if not path:
            return {"ok": False,
                    "error": "profile photo needs an image path "
                             "(or remove=True)"}
        return self._admin_cmd("profile_set", {
            "field": "photo", "path": path}, timeout=30)

    def get_privacy(self) -> dict[str, Any]:
        """The account's privacy settings as the bridge reads
        them: {"ok", "settings": {category: value}} — a
        category the protocol cannot read back is ABSENT from
        the map, never reported with a guessed value."""
        return self._admin_cmd("privacy_get", {}, timeout=15)

    def set_privacy(self, category: str,
                    value: str) -> dict[str, Any]:
        """Set one privacy category (bridges' ``privacy_set``).
        The vocabulary is the protocol's own, validated in the
        shared table (chatops.PRIVACY_CATEGORIES) and again in
        the bridges; a category one engine has no setter for
        answers unsupported on that rung — honestly, in the
        verdict."""
        category = str(category or "").strip().lower()
        value = str(value or "").strip().lower()
        if not category or not value:
            return {"ok": False,
                    "error": "privacy_set needs a category and "
                             "a value"}
        return self._admin_cmd("privacy_set", {
            "category": category, "value": value}, timeout=20)

    # -- commerce: labels + catalog (parity bundle #17) --

    def get_labels(self) -> dict[str, Any]:
        """The account's label definitions and associations
        (bridges' ``labels``): {"ok", "labels", "chat_labels",
        "message_labels", "coverage"} — the coverage line
        names the reach in words: a linked device gets no
        label query endpoint on either engine, so the read
        is the account's app-state sync itself (the Go
        bridge fetches it for the read; the Baileys bridge
        answers from the sync it has seen since it
        connected)."""
        return self._admin_cmd("labels", {}, timeout=45)

    def edit_label(self, name: str = "", *,
                   label_id: str = "", color: Any = None,
                   deleted: bool = False) -> dict[str, Any]:
        """Create, rename/recolor, or delete one label
        definition (bridges' ``label_edit``: whatsmeow
        app-state label patch / Baileys addLabel).  The
        definition is a whole record — name, color and the
        deleted flag travel together — so a rename carries
        the label's current color, resolved by the caller
        from a fresh read.  Shape refuses BEFORE traffic;
        a reply without the label's id is unproven, never
        success."""
        name = str(name or "").strip()
        label_id = str(label_id or "").strip()
        problem = label_edit_shape_error(
            name, color, deleted=deleted, label_id=label_id)
        if problem:
            return {"ok": False, "error": problem}
        # the label's id rides as label_id both ways: the
        # wire's bare "id" is the request's correlation id
        # and _send_cmd overwrites it on every command.
        payload: dict[str, Any] = {
            "label_id": label_id, "name": name,
            "deleted": bool(deleted)}
        if color is not None:
            payload["color"] = int(color)
        verdict = self._admin_cmd("label_edit", payload,
                                  timeout=20)
        if verdict.get("ok") and not deleted \
                and not str(verdict.get("label_id") or ""):
            return {"ok": False, "error": (
                "the bridge accepted the label but returned "
                "no id for it — the write is unproven")}
        return verdict

    def label_chat(self, chat: ChatRef, label_id: str, *,
                   labeled: bool = True) -> dict[str, Any]:
        """Apply a label to a whole chat, or lift it
        (bridges' ``label_chat``).  Shape refuses BEFORE
        traffic."""
        jid = self._jid(chat)
        label_id = str(label_id or "").strip()
        problem = label_assoc_shape_error(jid, label_id)
        if problem:
            return {"ok": False, "error": problem}
        return self._admin_cmd("label_chat", {
            "chat": jid, "label_id": label_id,
            "labeled": bool(labeled)}, timeout=20)

    def label_message(self, chat: ChatRef, message_id: str,
                      label_id: str, *,
                      labeled: bool = True) -> dict[str, Any]:
        """Apply a label to one message, or lift it
        (bridges' ``label_message``).  Shape refuses BEFORE
        traffic."""
        jid = self._jid(chat)
        label_id = str(label_id or "").strip()
        message_id = str(message_id or "").strip()
        problem = label_assoc_shape_error(
            jid, label_id, message_id, need_message=True)
        if problem:
            return {"ok": False, "error": problem}
        return self._admin_cmd("label_message", {
            "chat": jid, "message_id": message_id,
            "label_id": label_id,
            "labeled": bool(labeled)}, timeout=20)

    def get_catalog(self, jid: str = "", *, limit: int = 10,
                    cursor: str = "") -> dict[str, Any]:
        """Read a product catalog (bridges' ``catalog``):
        the account's own when ``jid`` is empty, another
        business's when it names one.  Baileys' business
        socket carries the read; the Go bridge answers its
        own refusal in words (whatsmeow implements no
        catalog API) and that verdict rides through
        untouched."""
        payload: dict[str, Any] = {
            "limit": max(1, min(100, int(limit or 10)))}
        if str(jid or "").strip():
            payload["jid"] = str(jid).strip()
        if str(cursor or "").strip():
            payload["cursor"] = str(cursor).strip()
        return self._admin_cmd("catalog", payload,
                               timeout=30)

    def create_product(self, name: str, price: Any,
                       currency: str, *,
                       description: str = "",
                       retailer_id: str = "",
                       url: str = "") -> dict[str, Any]:
        """Add one product to the account's own catalog
        (bridges' ``catalog_product`` action=create).
        Shape refuses BEFORE traffic; a reply without the
        new product's id is unproven, never success."""
        name = str(name or "").strip()
        currency = str(currency or "").strip().upper()
        problem = catalog_product_shape_error(
            name, price, currency)
        if problem:
            return {"ok": False, "error": problem}
        payload: dict[str, Any] = {
            "action": "create", "name": name,
            "price": float(price), "currency": currency,
            "description": str(description or "")}
        if str(retailer_id or "").strip():
            payload["retailer_id"] = str(retailer_id).strip()
        if str(url or "").strip():
            payload["url"] = str(url).strip()
        verdict = self._admin_cmd("catalog_product", payload,
                                  timeout=30)
        product = verdict.get("product") or {}
        if verdict.get("ok") and not str(
                product.get("id") or ""):
            return {"ok": False, "error": (
                "the bridge accepted the product but "
                "returned no id for it — the write is "
                "unproven")}
        return verdict

    def update_product(self, product_id: str, *,
                       name: Any = None, price: Any = None,
                       currency: Any = None,
                       description: Any = None,
                       retailer_id: Any = None,
                       url: Any = None) -> dict[str, Any]:
        """Change one product in the account's own catalog,
        read-modify-write: the catalog write is a whole
        record, so the current product is resolved from a
        fresh catalog read (paged, bounded) and the merged
        record goes out — a field left as None keeps the
        value the catalog already carries.  A product the
        read cannot find refuses in words; nothing is
        written on a guess."""
        product_id = str(product_id or "").strip()
        if not product_id:
            return {"ok": False,
                    "error": "changing a product needs "
                             "the product's id"}
        current = None
        cursor = ""
        for _page in range(5):
            verdict = self.get_catalog(limit=50,
                                       cursor=cursor)
            if not verdict.get("ok"):
                return verdict
            for row in verdict.get("products") or []:
                if str(row.get("id") or "") == product_id:
                    current = row
                    break
            cursor = str(verdict.get("next_cursor") or "")
            if current is not None or not cursor:
                break
        if current is None:
            return {"ok": False, "error": (
                "that product is not in your catalog as "
                "the bridge reads it — nothing was changed")}
        merged = {
            "name": (str(name).strip() if name is not None
                     else str(current.get("name") or "")),
            "price": (price if price is not None
                      else current.get("price")),
            "currency": (str(currency).strip().upper()
                         if currency is not None
                         else str(current.get("currency")
                                  or "")),
            "description": (
                str(description) if description is not None
                else str(current.get("description") or "")),
            "retailer_id": (
                str(retailer_id) if retailer_id is not None
                else str(current.get("retailer_id") or "")),
            "url": (str(url) if url is not None
                    else str(current.get("url") or "")),
        }
        problem = catalog_product_shape_error(
            merged["name"], merged["price"],
            merged["currency"])
        if problem:
            return {"ok": False, "error": problem}
        payload: dict[str, Any] = {
            "action": "update", "product_id": product_id,
            "name": merged["name"],
            "price": float(merged["price"]),
            "currency": merged["currency"],
            "description": merged["description"]}
        if merged["retailer_id"]:
            payload["retailer_id"] = merged["retailer_id"]
        if merged["url"]:
            payload["url"] = merged["url"]
        return self._admin_cmd("catalog_product", payload,
                               timeout=30)

    def delete_product(self, product_id: str
                       ) -> dict[str, Any]:
        """Remove one product from the account's own
        catalog (bridges' ``catalog_product``
        action=delete)."""
        product_id = str(product_id or "").strip()
        if not product_id:
            return {"ok": False,
                    "error": "deleting a product needs "
                             "the product's id"}
        return self._admin_cmd("catalog_product", {
            "action": "delete", "product_id": product_id},
            timeout=30)

    # -- polls (§/parity G3, census bundle #6) ----------------

    def send_poll(self, chat: ChatRef, question: str,
                  options: list[str], *, anonymous: bool = True,
                  multiple: bool = False, quiz: bool = False,
                  correct_option: int | None = None,
                  explanation: str = "",
                  selectable_count: int | None = None
                  ) -> SendResult:
        """Send a native WhatsApp poll via the bridges'
        ``send_poll`` (whatsmeow BuildPollCreation / Baileys
        sendMessage {poll}).  Same signature as the Telegram
        adapters' verb, so the group runtime's cross-post call
        works unchanged.  Platform truth that shapes the
        mapping, stated rather than silently absorbed:

        * WhatsApp polls have NO quiz mode: a quiz request
          refuses in words — quietly posting it as an opinion
          poll would change its meaning.
        * WhatsApp polls are never anonymous — voters are
          visible to participants by design, so ``anonymous``
          is accepted for signature parity and documented
          here, not faked.
        * Shape rules (2–12 options, question ≤255 chars,
          options ≤100) refuse BEFORE traffic."""
        if quiz:
            return SendResult(ok=False, platform=self.name, error=(
                "WhatsApp polls have no quiz mode — there is "
                "no correct-answer or explanation field to "
                "carry it"))
        question = str(question or "").strip()
        options = [str(o).strip() for o in (options or [])]
        problem = _whatsapp_poll_shape_error(question, options)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        # Wave 39: exact selectable_count (native shape), not
        # just the 1-or-all the multiple boolean could express.
        if selectable_count is not None:
            if not isinstance(selectable_count, int) \
                    or isinstance(selectable_count, bool) \
                    or not 1 <= selectable_count <= len(options):
                return SendResult(ok=False, platform=self.name,
                                  error=(
                    f"selectable_count {selectable_count!r} "
                    f"must be an int in 1..{len(options)}"))
            selectable = selectable_count
        else:
            selectable = len(options) if multiple else 1
        result = self._admin_cmd("send_poll", {
            "chat": self._jid(chat), "question": question,
            "options": options, "selectable": selectable,
            "selectable_count": selectable},
            timeout=20)
        if not result.get("ok"):
            return SendResult(ok=False, platform=self.name,
                              error=str(result.get("error") or
                                        "the bridge refused the poll"))
        message_id = str(result.get("message_id") or "")
        if not message_id:
            return SendResult(ok=False, platform=self.name,
                              error=("the bridge sent the poll but "
                                     "returned no message id — the "
                                     "send is unproven"))
        return SendResult(ok=True, platform=self.name,
                          message_id=message_id)

    def poll_results(self, chat: ChatRef,
                     message_id: str) -> dict[str, Any]:
        """Tallies for one poll (bridges' ``poll_results``):
        {question, options: [{text, voters}], total_voters} —
        the format_poll_results verdict shape.  Results live
        in bridge memory: the bridges tally the votes they
        decrypted on polls they have seen; a poll outside that
        memory answers ok=False in words, never numbers
        invented to fill the shape."""
        message_id = str(message_id or "").strip()
        if not message_id:
            return {"ok": False,
                    "error": "poll_results needs the poll's "
                             "message id"}
        return self._admin_cmd("poll_results", {
            "chat": self._jid(chat), "message_id": message_id},
            timeout=15)

    # -- wave 42: voice speed / HD media / sticker reactions --
    @staticmethod
    def voice_speed_plan(duration_s: float, speed: float,
                         source_path: str = "",
                         output_path: str = "") -> dict[str, Any]:
        """Atempo re-encode plan for WhatsApp's viewer speeds
        (1.5x/2x). Native speed is viewer-side; Devon delivers
        the sped note as a new voice note — labelled, exact."""
        if float(duration_s) <= 0:
            return {"ok": False, "error": "duration must be > 0"}
        if float(speed) not in (1.0, 1.5, 2.0):
            return {"ok": False, "error": (
                "voice speed must be 1.0, 1.5 or 2.0 "
                "(WhatsApp's viewer speeds)")}
        stages, remaining = [], float(speed)
        while remaining > 2.0:
            stages.append(2.0)
            remaining /= 2.0
        stages.append(remaining)
        filt = ",".join(f"atempo={s:g}" for s in stages)
        argv = ["ffmpeg", "-y", "-i", source_path or "<in>",
                "-filter:a", filt, "-vn",
                output_path or "<out>"]
        return {"ok": True, "speed": float(speed),
                "duration_s": float(duration_s),
                "new_duration_s": float(duration_s) / float(speed),
                "filter": filt, "argv": argv}

    def send_voice_at_speed(self, chat: ChatRef, audio_path: str,
                            *, duration_s: float, speed: float,
                            runner=None,
                            output_path: str = ""
                            ) -> dict[str, Any]:
        """Re-encode via injected runner(argv)->output_path, then
        send as a voice note. No runner bound = the plan comes
        back unexecuted, never a fake sped send."""
        plan = self.voice_speed_plan(
            duration_s, speed, source_path=str(audio_path or ""),
            output_path=output_path)
        if not plan.get("ok"):
            return plan
        if runner is None:
            return {"ok": False, "plan": plan, "error": (
                "voice-speed re-encode needs a bound runner; "
                "plan returned unexecuted")}
        try:
            produced = str(runner(plan["argv"]) or output_path)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "plan": plan,
                    "error": str(exc)[:300]}
        if not produced:
            return {"ok": False, "plan": plan,
                    "error": "runner produced no output path"}
        sent = self.send_voice(
            chat, produced,
            caption=f"{speed:g}x voice note (Devon re-encode)")
        return {"ok": bool(sent.ok), "plan": plan,
                "message_id": sent.message_id,
                "error": sent.error}

    def send_media_hd(self, chat: ChatRef, media_path: str, *,
                      kind: str = "image", caption: str = "",
                      width: int = 0, height: int = 0
                      ) -> dict[str, Any]:
        """HD photo/video send: the bridge verb carries hd=True
        so bridges skip the standard-quality downscale. Kinds
        HD cannot apply to refuse before traffic."""
        kind = str(kind or "").lower()
        if kind not in ("image", "photo", "video"):
            return {"ok": False, "error": (
                f"HD send applies to photos/videos, not {kind}")}
        if not str(media_path or "").strip():
            return {"ok": False, "error": "HD send needs a path"}
        payload: dict[str, Any] = {
            "chat": self._jid(chat), "path": str(media_path),
            "kind": kind, "caption": str(caption or ""),
            "hd": True, "quality": "hd"}
        if width and height:
            payload["width"] = int(width)
            payload["height"] = int(height)
        verdict = self._admin_cmd("send_media", payload,
                                  timeout=60)
        if isinstance(verdict, dict):
            verdict.setdefault("hd_requested", True)
        return verdict

    def react_with_sticker(self, chat: ChatRef, message_id: str,
                           sticker_path: str, *,
                           key: dict[str, Any] | None = None
                           ) -> dict[str, Any]:
        """Sticker reaction: bridges' ``sticker_reaction`` verb.
        A missing sticker file refuses here; the emoji react
        path is never silently substituted."""
        message_id = str(message_id or "").strip()
        sticker_path = str(sticker_path or "").strip()
        if not message_id or not sticker_path:
            return {"ok": False, "error": (
                "sticker reaction needs message_id and "
                "sticker_path")}
        payload: dict[str, Any] = {
            "chat": self._jid(chat), "message_id": message_id,
            "sticker_path": sticker_path}
        if key is not None:
            shaped = _wa_message_key({"key": key})
            if shaped is None:
                return {"ok": False, "error": (
                    "sticker reaction key needs remoteJid "
                    "and id")}
            payload["key"] = shaped
        return self._admin_cmd("sticker_reaction", payload,
                               timeout=20)

    @staticmethod
    def parse_sticker_reaction(event: dict[str, Any]
                               ) -> dict[str, Any] | None:
        event = event or {}
        reaction = event.get("sticker_reaction") or \
            event.get("reaction") or {}
        if not isinstance(reaction, dict):
            return None
        sticker = reaction.get("sticker") or {}
        if not sticker and not reaction.get("sticker_id"):
            return None
        return {"message_id": str(
                    event.get("message_id") or
                    reaction.get("message_id") or ""),
                "sender": str(event.get("sender") or
                              reaction.get("sender") or ""),
                "sticker_id": str(
                    reaction.get("sticker_id") or
                    sticker.get("id") or ""),
                "removed": bool(reaction.get("removed"))}

    # -- peaceport: Peace-xmd bridge shapes (native form, webview,
    #    icon buttons, biz pills, admin badge, status reaction
    #    post, view-once album) — bridge/whatsapp-peaceport.mjs.
    #    Validation mirrors the bridge so a bad shape refuses here
    #    in words before traffic; the bridge re-validates (the
    #    wire is never trusted from one side only).  A stale
    #    bridge answers "unknown cmd" verbatim — never migrated
    #    onto a lookalike send that would claim the shape landed.
    def send_native_form(
            self, chat: ChatRef, title: str,
            fields: list[dict[str, Any]], *, body: str = "",
            footer: str = "", button_text: str = "",
            header: str = "") -> dict[str, Any]:
        """Native multi-step form card (a2ui_form v2).  Fields:
        ``{label, options?}`` — options make a choice step, no
        options a text field (``required`` honoured).  Answers
        return as ``native_form_answer`` bridge events carrying
        the ``session`` this returns."""
        title = str(title or "").strip()
        if not title:
            return {"ok": False,
                    "error": "native form needs a title"}
        if not isinstance(fields, list) or not 1 <= len(fields) <= 5:
            return {"ok": False, "error": (
                "native form needs 1..5 fields")}
        shaped: list[dict[str, Any]] = []
        for f in fields:
            if not isinstance(f, dict) \
                    or not str(f.get("label") or "").strip():
                return {"ok": False, "error": (
                    "every form field needs a label")}
            row: dict[str, Any] = {
                "label": str(f["label"]).strip()[:60]}
            options = f.get("options")
            if options is not None:
                if not isinstance(options, list) \
                        or not 2 <= len(options) <= 6 \
                        or any(not str(o).strip() for o in options):
                    return {"ok": False, "error": (
                        f"field {row['label']!r} needs 2..6 "
                        "non-empty options")}
                row["options"] = [str(o).strip()[:40]
                                  for o in options]
            elif f.get("required") is False:
                row["required"] = False
            shaped.append(row)
        payload: dict[str, Any] = {
            "chat": self._jid(chat), "title": title[:60],
            "fields": shaped}
        for key, value in (("body", body), ("footer", footer),
                           ("button_text", button_text),
                           ("header", header)):
            if str(value or "").strip():
                payload[key] = str(value).strip()
        return self._admin_cmd("send_native_form", payload,
                               timeout=20)

    def send_webview(self, chat: ChatRef, url: str, *,
                     label: str = "", body: str = ""
                     ) -> dict[str, Any]:
        """In-app webview CTA button (https only)."""
        url = str(url or "").strip()
        if not url.lower().startswith("https://"):
            return {"ok": False, "error": (
                "webview takes https links only")}
        payload: dict[str, Any] = {
            "chat": self._jid(chat), "url": url}
        if label.strip():
            payload["label"] = label.strip()[:40]
        if body.strip():
            payload["body"] = body.strip()
        return self._admin_cmd("send_webview", payload, timeout=20)

    def send_icon_buttons(
            self, chat: ChatRef, body: str,
            buttons: list[dict[str, Any]]) -> dict[str, Any]:
        """Quick-reply buttons with native icons (REVIEW /
        DEFAULT / PROMOTION / DOCUMENT).  Taps return through
        the same interactive-response path as every keyboard."""
        if not isinstance(buttons, list) \
                or not 1 <= len(buttons) <= 3:
            return {"ok": False, "error": (
                "icon buttons need 1..3 buttons")}
        shaped = []
        for b in buttons:
            icon = str((b or {}).get("icon") or "").upper()
            if icon not in ("REVIEW", "DEFAULT", "PROMOTION",
                            "DOCUMENT"):
                return {"ok": False, "error": (
                    f"unknown button icon {icon!r} (one of "
                    "REVIEW/DEFAULT/PROMOTION/DOCUMENT)")}
            if not str(b.get("label") or "").strip() \
                    or not str(b.get("id") or "").strip():
                return {"ok": False, "error": (
                    "every icon button needs a label and an id")}
            shaped.append({"label": str(b["label"]).strip()[:40],
                           "id": str(b["id"]).strip()[:256],
                           "icon": icon})
        return self._admin_cmd("send_icon_buttons", {
            "chat": self._jid(chat), "body": str(body or ""),
            "buttons": shaped}, timeout=20)

    def send_biz_pills(self, chat: ChatRef, number: str, *,
                       name: str = "Devon", description: str = "",
                       pills: list[Any] | None = None
                       ) -> dict[str, Any]:
        """Business vcard with interaction pills (DM only).
        The verdict names its mode: ``pills`` when the proto
        carried them, ``plain`` when only the contact card
        could go out — never a pills claim on a plain card."""
        jid = self._jid(chat)
        if not jid.endswith(("@s.whatsapp.net", "@lid")):
            return {"ok": False, "error": (
                "biz pills are DM-only — pills do not render "
                "in groups/channels")}
        digits = "".join(c for c in str(number or "") if c.isdigit())
        if not digits or digits[0] == "0" \
                or not 7 <= len(digits) <= 15:
            return {"ok": False, "error": (
                "biz pills need a valid phone number")}
        payload: dict[str, Any] = {
            "chat": jid, "number": digits,
            "name": str(name or "Devon"),
            "description": str(description or "")}
        if pills is not None:
            payload["pills"] = list(pills)
        return self._admin_cmd("send_biz_pills", payload,
                               timeout=20)

    def admin_badge(self, chat: ChatRef, *, on: bool = True,
                    label: str | None = None) -> dict[str, Any]:
        """Group member label + admin badge (protocolMessage
        type 30).  ``label=""`` clears the tag; ``None`` keeps
        the bridge default."""
        jid = self._jid(chat)
        if not jid.endswith("@g.us"):
            return {"ok": False, "error": (
                "admin badge needs a group chat")}
        payload: dict[str, Any] = {"chat": jid, "on": bool(on)}
        if label is not None:
            payload["label"] = str(label)[:30]
        return self._admin_cmd("admin_badge", payload, timeout=20)

    def status_reaction_post(
            self, emoji: str, media_path: str, *,
            audience: list[str], caption: str = "",
            coverage: float = 1.0) -> dict[str, Any]:
        """Post a status whose whole surface is a reaction
        sticker: viewers tapping flood ``emoji`` and the tap
        returns privately as a ``status_reaction`` bridge
        event.  Audience is explicit (status_send law)."""
        if not str(emoji or "").strip():
            return {"ok": False, "error": (
                "status reaction post needs an emoji")}
        if not str(media_path or "").strip():
            return {"ok": False, "error": (
                "status reaction post needs an image/video path "
                "(the sticker rides media, not text status)")}
        audience = [str(a) for a in (audience or []) if a]
        if not audience:
            return {"ok": False, "error": (
                "status reaction post needs an explicit audience "
                "(no guessed fan-out)")}
        return self._admin_cmd("status_reaction_post", {
            "emoji": str(emoji).strip(), "path": str(media_path),
            "caption": str(caption or ""), "audience": audience,
            "coverage": float(coverage)}, timeout=60)

    def send_vo_album(
            self, chat: ChatRef,
            items: list[dict[str, Any]]) -> dict[str, Any]:
        """Native album of 2..10 images/videos whose children
        are view-once (albumMessage + MEDIA_ALBUM association
        + viewOnce flag per child)."""
        if not isinstance(items, list) \
                or not 2 <= len(items) <= 10:
            return {"ok": False, "error": (
                "view-once album needs 2..10 items")}
        shaped = []
        for it in items:
            kind = str((it or {}).get("kind") or "").lower()
            if kind not in ("image", "video") \
                    or not str(it.get("path") or "").strip():
                return {"ok": False, "error": (
                    "every album item needs a path and kind "
                    "image|video")}
            shaped.append({"path": str(it["path"]), "kind": kind})
        return self._admin_cmd("send_vo_album", {
            "chat": self._jid(chat), "items": shaped}, timeout=120)

    def send_native_card(self, chat: ChatRef, title: str,
                         html: str, *, height: int = 460
                         ) -> dict[str, Any]:
        """Designed card message (self-contained HTML, bounded).
        The plain message rides alongside from the caller — the
        card is display, real state stays on commands."""
        html = str(html or "")
        if not html.strip():
            return {"ok": False,
                    "error": "card needs html"}
        if len(html.encode("utf-8")) > 64 * 1024:
            return {"ok": False, "error": (
                "card html is oversize (64KB cap)")}
        if "http://" in html or "https://" in html:
            return {"ok": False, "error": (
                "card html must be self-contained "
                "(no external urls)")}
        return self._admin_cmd("send_native_card", {
            "chat": self._jid(chat),
            "title": str(title or "Devon").strip()[:120],
            "html": html,
            "height": max(200, min(900, int(height or 460)))},
            timeout=20)

    # -- wave 43: list/buttons, business quick replies + away/
    #    greeting, catalog cart/orders, flows, broadcast,
    #    live location, group events, block/report lifecycles --
    def _authored_interactive(
            self, chat: ChatRef, verb: str,
            payload: dict[str, Any], *, keyboard: Any,
            requested: str, fallback_body: str,
            fallback_buttons: Any, fallback_form: str,
            degraded: Any = ()) -> dict[str, Any]:
        """Dispatch an authored interactive verb (wave 68).

        ``send_list`` / ``send_buttons`` existed only on this
        side of the wire: neither bridge implemented them, so
        every authored list/CTA send died ``unknown cmd`` live
        while fake-bridge tests passed. Both bridges now
        implement the verbs (biz node included); this seam
        additionally (a) feeds the verdict to the same
        evidence loop / journal / tap watch as a keyboard
        send, and (b) migrates a STALE bridge's definitive
        pre-dispatch ``unknown cmd`` refusal onto the legacy
        ``send`` keyboard verb — nothing was dispatched, so
        the migration cannot duplicate (exactly-once), and
        any part the legacy verb cannot carry (CTA kinds)
        is named in ``degraded``, never silently dropped.
        Any other refusal is returned verbatim: a dispatch
        whose outcome is unknown is never re-sent."""
        verdict = self._admin_cmd(verb, payload, timeout=20)
        if isinstance(verdict, dict) and verdict.get("ok"):
            form = str(verdict.get("buttons_form") or (
                "list" if requested == "list"
                else "interactive"))
            verdict.setdefault("buttons_form", form)
            self._note_buttons_form(
                form, self._jid(chat), requested_form=requested)
            self._record_sent_button_data(keyboard, chat)
            self._journal_buttons(
                direction="send", chat=chat, buttons=keyboard,
                declared=True, derived=False,
                output_kind=verb, form=form)
            return verdict
        error = str((verdict or {}).get("error") or "") \
            if isinstance(verdict, dict) else ""
        if not error.startswith("unknown cmd"):
            return verdict if isinstance(verdict, dict) else {
                "ok": False, "error": "bridge refused"}
        result = self.send(
            chat, fallback_body, buttons=fallback_buttons,
            buttons_form=fallback_form)
        return {"ok": bool(result.ok),
                "message_id": result.message_id,
                "buttons_form": result.buttons_form,
                "migrated_from": verb,
                "degraded": list(degraded),
                "error": result.error}

    def send_list_message(self, chat: ChatRef, *, body: str,
                          button_text: str,
                          sections: Any) -> dict[str, Any]:
        """Native list message via bridges' ``send_list``
        (wave 68: implemented on both bridges, biz node
        included; a stale bridge's unknown-cmd refusal
        migrates to the legacy list keyboard — see
        :meth:`_authored_interactive`). Shape law before
        traffic: body + button (<=20 chars), sections with
        titled rows, <=10 rows total, unique ids."""
        body = str(body or "").strip()
        button_text = str(button_text or "").strip()
        if not body or not button_text or len(button_text) > 20:
            return {"ok": False, "error": (
                "list needs body and button_text <= 20 chars")}
        if not isinstance(sections, (list, tuple)) or not sections:
            return {"ok": False, "error": "list needs sections"}
        shaped, seen, total = [], set(), 0
        for section in sections:
            if not isinstance(section, dict):
                return {"ok": False, "error": "section not object"}
            rows = []
            for row in section.get("rows") or []:
                if not isinstance(row, dict):
                    return {"ok": False, "error": "row not object"}
                rid = str(row.get("id") or "").strip()
                title = str(row.get("title") or "").strip()
                if not rid or not title or len(title) > 24:
                    return {"ok": False, "error": (
                        "list row needs id and title <= 24")}
                if rid in seen:
                    return {"ok": False, "error": (
                        f"duplicate list row id {rid!r}")}
                seen.add(rid)
                rows.append({"id": rid, "title": title,
                             "description": str(
                                 row.get("description")
                                 or "")[:72]})
                total += 1
            if not rows:
                return {"ok": False, "error": "section has no rows"}
            shaped.append({"title": str(
                section.get("title") or "")[:24], "rows": rows})
        if total > 10:
            return {"ok": False, "error": (
                f"list has {total} rows; native lists carry "
                "<= 10")}
        keyboard = [[(row["title"], row["id"])
                     for section in shaped
                     for row in section["rows"]]]
        return self._authored_interactive(
            chat, "send_list",
            {"chat": self._jid(chat), "body": body,
             "button_text": button_text, "sections": shaped},
            keyboard=keyboard, requested="list",
            fallback_body=body, fallback_buttons=keyboard,
            fallback_form="list")

    def send_buttons_message(self, chat: ChatRef, *, body: str,
                             buttons: Any) -> dict[str, Any]:
        """Quick-reply / CTA buttons via bridges'
        ``send_buttons``: <=3 quick replies, titles <=20,
        CTA url https / call phone / copy code validated."""
        body = str(body or "").strip()
        if not body:
            return {"ok": False, "error": "buttons need a body"}
        if not isinstance(buttons, (list, tuple)) or not buttons:
            return {"ok": False, "error": "buttons list empty"}
        shaped, seen = [], set()
        for btn in buttons:
            if not isinstance(btn, dict):
                return {"ok": False, "error": "button not object"}
            kind = str(btn.get("kind") or "quick_reply")
            title = str(btn.get("title") or "").strip()
            bid = str(btn.get("id") or title).strip()
            if kind not in ("quick_reply", "url", "call",
                            "copy_code"):
                return {"ok": False, "error": (
                    f"button kind {kind!r} unknown")}
            if not title or len(title) > 20 or bid in seen:
                return {"ok": False, "error": (
                    "button needs unique id, title <= 20")}
            seen.add(bid)
            entry: dict[str, Any] = {"id": bid, "title": title,
                                     "kind": kind}
            if kind == "url":
                if not str(btn.get("url") or "").startswith(
                        "https://"):
                    return {"ok": False, "error": (
                        "url button needs https url")}
                entry["url"] = str(btn["url"])
            elif kind == "call":
                phone = str(btn.get("phone") or "")
                if not phone.lstrip("+").isdigit() \
                        or not 5 <= len(phone.lstrip("+")) <= 15:
                    return {"ok": False, "error": (
                        "call button phone malformed")}
                entry["phone"] = phone
            elif kind == "copy_code":
                if not str(btn.get("code") or ""):
                    return {"ok": False, "error": (
                        "copy_code button needs code")}
                entry["code"] = str(btn["code"])[:64]
            shaped.append(entry)
        quick = [b for b in shaped
                 if b["kind"] == "quick_reply"]
        if len(quick) > 3:
            return {"ok": False, "error": (
                "native carries <= 3 quick-reply buttons")}
        keyboard = [[(b["title"], b["id"]) for b in shaped
                     if b["kind"] == "quick_reply"]]
        cta_lines, degraded = [], []
        for b in shaped:
            if b["kind"] == "url":
                cta_lines.append(f"• {b['title']} — {b['url']}")
            elif b["kind"] == "call":
                cta_lines.append(
                    f"• {b['title']} — {b['phone']}")
            elif b["kind"] == "copy_code":
                cta_lines.append(
                    f"• {b['title']} — ```{b['code']}```")
            if b["kind"] != "quick_reply":
                degraded.append(
                    f"{b['kind']} button {b['title']!r} rode "
                    "as a text line on the stale-bridge "
                    "migration")
        fallback_body = body + (
            "\n" + "\n".join(cta_lines) if cta_lines else "")
        return self._authored_interactive(
            chat, "send_buttons",
            {"chat": self._jid(chat), "body": body,
             "buttons": shaped},
            keyboard=keyboard, requested="quick",
            fallback_body=fallback_body,
            fallback_buttons=keyboard or [],
            fallback_form="quick", degraded=degraded)

    @staticmethod
    def parse_interactive_tap(event: dict[str, Any]
                              ) -> dict[str, Any] | None:
        """List-row / button tap intake: one shape for both."""
        event = event or {}
        tap = event.get("interactive") or event.get("tap") or {}
        if not isinstance(tap, dict):
            return None
        selected = str(tap.get("selected_id")
                       or tap.get("id") or "").strip()
        if not selected:
            return None
        return {"selected_id": selected,
                "title": str(tap.get("title") or ""),
                "kind": str(tap.get("kind") or "button"),
                "message_id": str(event.get("message_id")
                                  or tap.get("message_id")
                                  or ""),
                "sender": str(event.get("sender") or "")}

    def upsert_quick_reply(self, shortcut: str, body: str,
                           *, keywords: Any = ()
                           ) -> dict[str, Any]:
        """Business quick reply upsert (app-state sync leg is
        the bridge verb; shortcut law: /word, body required)."""
        shortcut = str(shortcut or "").strip().lstrip("/")
        body = str(body or "").strip()
        if not shortcut or not all(
                c.isalnum() or c in "_-" for c in shortcut):
            return {"ok": False, "error": (
                "quick-reply shortcut is one word")}
        if not body:
            return {"ok": False, "error": (
                "quick reply needs a body")}
        return self._admin_cmd("quick_reply_upsert", {
            "shortcut": shortcut, "body": body,
            "keywords": [str(k) for k in (keywords or ())]},
            timeout=15)

    def list_quick_replies(self) -> dict[str, Any]:
        return self._admin_cmd("quick_reply_list", {},
                               timeout=15)

    def delete_quick_reply(self, shortcut: str
                           ) -> dict[str, Any]:
        shortcut = str(shortcut or "").strip().lstrip("/")
        if not shortcut:
            return {"ok": False, "error": "shortcut required"}
        return self._admin_cmd("quick_reply_delete", {
            "shortcut": shortcut}, timeout=15)

    def send_quick_reply(self, chat: ChatRef, shortcut: str,
                         *, variables: dict[str, Any] | None = None,
                         body: str = "") -> dict[str, Any]:
        """Send a saved reply; ``{name}`` variables render from
        the caller's map, a missing variable refuses by name
        instead of sending a literal brace to a customer."""
        shortcut = str(shortcut or "").strip().lstrip("/")
        if not shortcut:
            return {"ok": False, "error": "shortcut required"}
        payload: dict[str, Any] = {
            "chat": self._jid(chat), "shortcut": shortcut}
        if body:
            rendered = str(body)
            for key, value in (variables or {}).items():
                rendered = rendered.replace(
                    "{" + str(key) + "}", str(value))
            if "{" in rendered and "}" in rendered:
                return {"ok": False, "error": (
                    "quick-reply variable unfilled: "
                    + rendered[rendered.index("{"):
                               rendered.index("}") + 1])}
            payload["rendered_body"] = rendered
        payload["variables"] = {
            str(k): str(v)
            for k, v in (variables or {}).items()}
        # Wave 68: ``quick_reply_send`` was a verb neither
        # bridge implements (unknown cmd live). The rendered
        # body rides the real ``send`` verb; without a body
        # there is no bridge-side saved-reply store to read,
        # so refuse by name instead of dispatching a verb
        # that cannot land.
        if not payload.get("rendered_body"):
            return {"ok": False, "error": (
                "quick reply needs its body on this route — "
                "the bridges carry no saved-reply store; "
                "pass body= with the saved text")}
        return self._admin_cmd("send", {
            "chat": self._jid(chat),
            "text": payload["rendered_body"],
            "saved_reply": shortcut}, timeout=20)

    def set_business_automation(self, kind: str, message: str,
                                *, enabled: bool = True,
                                schedule: dict[str, Any] | None = None
                                ) -> dict[str, Any]:
        """Away / greeting automation config via bridge
        app-state verb. Kind is away|greeting, never blurred."""
        kind = str(kind or "").strip().lower()
        if kind not in ("away", "greeting"):
            return {"ok": False, "error": (
                "automation kind is away or greeting")}
        if enabled and not str(message or "").strip():
            return {"ok": False, "error": (
                f"{kind} automation needs a message")}
        return self._admin_cmd("business_automation", {
            "kind": kind, "message": str(message or ""),
            "enabled": bool(enabled),
            "schedule": dict(schedule or {})}, timeout=15)

    @staticmethod
    def decide_auto_reply(kind: str, *, now_hour: int,
                          open_hour: int = 9,
                          close_hour: int = 17,
                          first_contact: bool = False,
                          already_replied: bool = False
                          ) -> dict[str, Any]:
        """Pure away/greeting decision: greeting fires once on
        first contact; away fires outside open hours, once per
        conversation window (already_replied suppresses)."""
        kind = str(kind or "").strip().lower()
        if kind == "greeting":
            fire = bool(first_contact and not already_replied)
            reason = "first contact" if fire else (
                "not first contact / already greeted")
        elif kind == "away":
            inside = int(open_hour) <= int(now_hour) \
                < int(close_hour)
            fire = bool(not inside and not already_replied)
            reason = "outside open hours" if fire else (
                "inside open hours" if inside
                else "already away-replied")
        else:
            return {"fire": False, "kind": kind,
                    "error": "kind is away or greeting"}
        return {"fire": fire, "kind": kind, "reason": reason,
                "native_app_state": False,
                "label": "Devon automation decision"}

    def handle_business_inbound(self, chat: ChatRef, *,
                                kind: str, message: str,
                                now_hour: int, **decide_kw: Any
                                ) -> dict[str, Any]:
        decision = self.decide_auto_reply(
            kind, now_hour=now_hour, **decide_kw)
        if not decision.get("fire"):
            return {"ok": True, "sent": False,
                    "decision": decision}
        if not str(message or "").strip():
            return {"ok": False, "sent": False,
                    "decision": decision,
                    "error": "auto-reply message empty"}
        # Wave 68: ``send_text`` is not a bridge verb; the
        # real verb is ``send`` (unknown cmd live before).
        verdict = self._admin_cmd("send", {
            "chat": self._jid(chat),
            "text": str(message)}, timeout=20)
        return {"ok": bool(verdict.get("ok")), "sent": True,
                "decision": decision, "verdict": verdict}

    def checkout_cart(self, chat: ChatRef, items: Any, *,
                      currency: str = "USD",
                      note: str = "") -> dict[str, Any]:
        """Catalog cart checkout: line totals in minor units,
        exact arithmetic, order verb to the bridge. Empty cart
        and non-positive lines refuse before traffic."""
        if not isinstance(items, (list, tuple)) or not items:
            return {"ok": False, "error": "cart is empty"}
        lines, total = [], 0
        for item in items:
            if not isinstance(item, dict):
                return {"ok": False, "error": "cart line object"}
            qty = int(item.get("quantity") or 0)
            unit = int(item.get("unit_price_minor") or 0)
            pid = str(item.get("product_id") or "").strip()
            if not pid or qty <= 0 or unit < 0:
                return {"ok": False, "error": (
                    "cart line needs product_id, quantity > 0, "
                    "unit_price_minor >= 0")}
            lines.append({"product_id": pid,
                          "title": str(item.get("title") or ""),
                          "quantity": qty,
                          "unit_price_minor": unit,
                          "line_total_minor": qty * unit})
            total += qty * unit
        verdict = self._admin_cmd("order_message_send", {
            "chat": self._jid(chat), "items": lines,
            "currency": str(currency or "USD").upper(),
            "total_minor": total, "note": str(note or "")},
            timeout=20)
        if isinstance(verdict, dict):
            verdict.setdefault("total_minor", total)
            verdict.setdefault("lines", lines)
        return verdict

    @staticmethod
    def parse_order_message(event: dict[str, Any]
                            ) -> dict[str, Any] | None:
        event = event or {}
        order = event.get("order") or event.get("order_message")
        if not isinstance(order, dict):
            return None
        items = []
        total = 0
        for item in order.get("items") or []:
            if not isinstance(item, dict):
                continue
            qty = int(item.get("quantity") or 0)
            unit = int(item.get("unit_price_minor")
                       or item.get("price_minor") or 0)
            items.append({"product_id": str(
                item.get("product_id") or ""),
                "quantity": qty, "unit_price_minor": unit,
                "line_total_minor": qty * unit})
            total += qty * unit
        return {"order_id": str(order.get("order_id")
                                or order.get("id") or ""),
                "items": items, "total_minor": total,
                "currency": str(order.get("currency") or ""),
                "status": str(order.get("status") or "placed"),
                "sender": str(event.get("sender") or "")}

    def update_order_status(self, order_id: str, status: str
                            ) -> dict[str, Any]:
        status = str(status or "").strip().lower()
        if status not in ("placed", "confirmed", "shipped",
                          "delivered", "cancelled"):
            return {"ok": False, "error": (
                "order status is placed/confirmed/shipped/"
                "delivered/cancelled")}
        if not str(order_id or "").strip():
            return {"ok": False, "error": "order_id required"}
        return self._admin_cmd("order_message_status", {
            "order_id": str(order_id), "status": status},
            timeout=15)

    def send_flow(self, chat: ChatRef, *, flow_id: str,
                  flow_token: str, cta: str = "Open",
                  screen: str = "", body: str = "",
                  route: str = "cloud") -> dict[str, Any]:
        """WhatsApp Flow send (wave 68): the companion
        bridges carry it as a NativeFlow ``flow`` button via
        ``send_flow`` (biz node included); ``route`` names
        the authored route and a non-cloud route still
        refuses by name. Token is per-session and never
        reused/guessed here."""
        if str(route or "").lower() != "cloud":
            return {"ok": False, "error": (
                "flows ride the Cloud route; bridges refuse "
                "the flow verb by name")}
        if not str(flow_id or "").strip() \
                or not str(flow_token or "").strip():
            return {"ok": False, "error": (
                "flow needs flow_id and flow_token")}
        payload = {
            "messaging_product": "whatsapp",
            "to": self._jid(chat), "type": "interactive",
            "interactive": {
                "type": "flow",
                "body": {"text": str(body or "Open the form")},
                "action": {"name": "flow", "parameters": {
                    "flow_message_version": "3",
                    "flow_id": str(flow_id),
                    "flow_token": str(flow_token),
                    "flow_cta": str(cta or "Open")[:20],
                    "flow_action": "navigate",
                    "flow_action_payload": {
                        "screen": str(screen or "")}}}}}
        # Wave 68: ``flow_message_send`` was unknown to both
        # bridges. The companion bridges now carry the flow
        # as a NativeFlow ``flow`` button (biz node included)
        # via ``send_flow``; the Cloud payload rides along
        # for a cloud route / the caller's records. A stale
        # bridge's unknown-cmd refusal is named, never
        # faked as a text lookalike.
        verdict = self._admin_cmd("send_flow", {
            "chat": self._jid(chat),
            "body": str(body or "Open the form"),
            "cta": str(cta or "Open")[:20],
            "flow_id": str(flow_id),
            "flow_token": str(flow_token),
            "screen": str(screen or ""),
            "cloud_payload": payload}, timeout=20)
        if isinstance(verdict, dict):
            verdict.setdefault("cloud_payload", payload)
            if verdict.get("ok"):
                verdict.setdefault("buttons_form",
                                   "interactive")
            elif str(verdict.get("error") or "").startswith(
                    "unknown cmd"):
                verdict["error"] = (
                    "running bridge predates send_flow "
                    "(stale bridge — Devon rebuilds/restarts "
                    "it on update); flow not sent")
        return verdict

    @staticmethod
    def parse_flow_response(event: dict[str, Any]
                            ) -> dict[str, Any] | None:
        event = event or {}
        reply = (event.get("interactive") or {}).get(
            "nfm_reply") or event.get("flow_response")
        if not isinstance(reply, dict):
            return None
        raw = reply.get("response_json") or reply.get("data")
        data: Any = raw
        if isinstance(raw, str):
            try:
                import json as _json
                data = _json.loads(raw)
            except Exception:  # noqa: BLE001 - named below
                return {"ok": False,
                        "error": "flow response_json unparsable",
                        "sender": str(event.get("sender") or "")}
        return {"ok": True, "data": data,
                "name": str(reply.get("name") or "flow"),
                "sender": str(event.get("sender") or "")}

    def broadcast_send(self, chats: Any, text: str, *,
                       opt_outs: Any = (),
                       max_recipients: int = 256
                       ) -> dict[str, Any]:
        """Labelled broadcast fan-out: one send per recipient,
        opt-outs skipped by name, per-recipient receipts.
        native_broadcast=False always -- the fan-out is the
        equivalent, never passed off as a native list."""
        text = str(text or "").strip()
        if not text:
            return {"ok": False, "error": "broadcast text empty"}
        recipients = [str(c) for c in (chats or ())]
        if not recipients:
            return {"ok": False, "error": "no recipients"}
        if len(recipients) > int(max_recipients):
            return {"ok": False, "error": (
                f"broadcast caps {max_recipients} recipients")}
        opted = {str(c) for c in (opt_outs or ())}
        receipts, skipped = [], []
        for jid in recipients:
            if jid in opted:
                skipped.append(jid)
                continue
            verdict = self._admin_cmd("send", {
                "chat": jid, "text": text,
                "broadcast_fanout": True}, timeout=20)
            receipts.append({"chat": jid,
                             "ok": bool(verdict.get("ok")),
                             "message_id": verdict.get(
                                 "message_id", ""),
                             "error": verdict.get("error", "")})
        return {"ok": all(r["ok"] for r in receipts)
                and bool(receipts),
                "native_broadcast": False,
                "label": "Devon broadcast fan-out",
                "receipts": receipts, "skipped_opt_out": skipped,
                "sent": sum(1 for r in receipts if r["ok"])}

    def start_live_location(self, chat: ChatRef, latitude: float,
                            longitude: float, *,
                            duration_s: int = 3600
                            ) -> dict[str, Any]:
        problem = location_shape_error(latitude, longitude)
        if problem:
            return {"ok": False, "error": problem}
        if not 60 <= int(duration_s) <= 8 * 3600:
            return {"ok": False, "error": (
                "live location duration is 60s..8h")}
        return self._admin_cmd("live_location_start", {
            "chat": self._jid(chat),
            "latitude": float(latitude),
            "longitude": float(longitude),
            "duration_s": int(duration_s)}, timeout=20)

    def update_live_location(self, session_id: str,
                             latitude: float, longitude: float
                             ) -> dict[str, Any]:
        problem = location_shape_error(latitude, longitude)
        if problem:
            return {"ok": False, "error": problem}
        if not str(session_id or "").strip():
            return {"ok": False, "error": "session_id required"}
        return self._admin_cmd("live_location_update", {
            "session_id": str(session_id),
            "latitude": float(latitude),
            "longitude": float(longitude)}, timeout=15)

    def stop_live_location(self, session_id: str
                           ) -> dict[str, Any]:
        if not str(session_id or "").strip():
            return {"ok": False, "error": "session_id required"}
        return self._admin_cmd("live_location_stop", {
            "session_id": str(session_id)}, timeout=15)

    def create_group_event(self, chat: ChatRef, title: str, *,
                           starts_at: float,
                           ends_at: float = 0,
                           description: str = "",
                           location: str = ""
                           ) -> dict[str, Any]:
        title = str(title or "").strip()
        if not title:
            return {"ok": False, "error": "event needs a title"}
        if float(starts_at) <= 0:
            return {"ok": False, "error": (
                "event needs starts_at (epoch)")}
        if ends_at and float(ends_at) <= float(starts_at):
            return {"ok": False, "error": (
                "event ends_at must follow starts_at")}
        return self._admin_cmd("group_event_create", {
            "chat": self._jid(chat), "title": title[:100],
            "starts_at": float(starts_at),
            "ends_at": float(ends_at or 0),
            "description": str(description or "")[:1000],
            "location": str(location or "")}, timeout=20)

    def rsvp_group_event(self, event_id: str, state: str
                         ) -> dict[str, Any]:
        state = str(state or "").strip().lower()
        if state not in ("going", "maybe", "not_going"):
            return {"ok": False, "error": (
                "rsvp state is going/maybe/not_going")}
        if not str(event_id or "").strip():
            return {"ok": False, "error": "event_id required"}
        return self._admin_cmd("group_event_rsvp", {
            "event_id": str(event_id), "state": state},
            timeout=15)

    def cancel_group_event(self, event_id: str
                           ) -> dict[str, Any]:
        if not str(event_id or "").strip():
            return {"ok": False, "error": "event_id required"}
        return self._admin_cmd("group_event_cancel", {
            "event_id": str(event_id)}, timeout=15)

    @staticmethod
    def parse_event_rsvp(event: dict[str, Any]
                         ) -> dict[str, Any] | None:
        event = event or {}
        rsvp = event.get("event_rsvp") or event.get("rsvp")
        if not isinstance(rsvp, dict):
            return None
        state = str(rsvp.get("state") or "").lower()
        if state not in ("going", "maybe", "not_going"):
            return None
        return {"event_id": str(rsvp.get("event_id") or ""),
                "state": state,
                "sender": str(event.get("sender") or "")}

    def report_contact(self, jid: str, *, reason: str = "",
                       confirmed: bool = False
                       ) -> dict[str, Any]:
        """Report is its own act, separate from block, and
        confirm-gated: an unconfirmed report sends nothing."""
        jid = str(jid or "").strip()
        if not jid:
            return {"ok": False, "error": "report needs a jid"}
        if not confirmed:
            return {"ok": False, "error": (
                "report_contact is confirm-gated; "
                "confirmed=True required")}
        return self._admin_cmd("report_contact", {
            "jid": jid, "reason": str(reason or "")[:500]},
            timeout=15)

    def block_and_report(self, jid: str, *, reason: str = "",
                         confirmed: bool = False
                         ) -> dict[str, Any]:
        """Block then report as two named acts; either verdict
        is reported separately, never merged into one ok."""
        blocked = self.block_user(jid, "block")
        reported = self.report_contact(
            jid, reason=reason, confirmed=confirmed)
        return {"ok": bool(blocked.get("ok"))
                and bool(reported.get("ok")),
                "block": blocked, "report": reported}

    def send_location(self, chat: ChatRef, latitude: float,
                      longitude: float) -> SendResult:
        """Drop a static location pin via the bridges'
        ``send_location`` (whatsmeow LocationMessage / Baileys
        sendMessage {location}) — parity bundle #9.  A bare
        pin carries coordinates only; a NAMED place rides
        :meth:`send_venue`, which is the same bridge verb with
        its name/address fields set (WhatsApp's one named-pin
        form).  Shape refuses BEFORE traffic, and a send the
        bridge cannot prove with a message id is unproven,
        never success."""
        problem = location_shape_error(latitude, longitude)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        return self._send_bridge_location(
            chat, float(latitude), float(longitude), "", "")

    def send_venue(self, chat: ChatRef, latitude: float,
                   longitude: float, title: str,
                   address: str = "") -> SendResult:
        """Send a named place: WhatsApp renders a location
        message's name + address as the pin's label — the
        platform's venue form (parity bundle #9)."""
        problem = location_shape_error(latitude, longitude)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        title = str(title or "").strip()
        if not title:
            return SendResult(ok=False, platform=self.name,
                              error="a venue needs the place's "
                                    "name")
        return self._send_bridge_location(
            chat, float(latitude), float(longitude), title,
            str(address or "").strip())

    def _send_bridge_location(self, chat: ChatRef, latitude: float,
                              longitude: float, name: str,
                              address: str) -> SendResult:
        result = self._admin_cmd("send_location", {
            "chat": self._jid(chat), "latitude": latitude,
            "longitude": longitude, "name": name,
            "address": address}, timeout=20)
        if not result.get("ok"):
            return SendResult(ok=False, platform=self.name,
                              error=str(result.get("error") or
                                        "the bridge refused the "
                                        "location"))
        message_id = str(result.get("message_id") or "")
        if not message_id:
            return SendResult(ok=False, platform=self.name,
                              error=("the bridge sent the location "
                                     "but returned no message id — "
                                     "the send is unproven"))
        return SendResult(ok=True, platform=self.name,
                          message_id=message_id)

    def send_contact(self, chat: ChatRef, phone: str, name: str,
                     *, vcard: str = "") -> SendResult:
        """Share a contact card via the bridges' ``send_contact``
        (whatsmeow ContactMessage / Baileys sendMessage
        {contacts}) — parity bundle #9.  The card body is the
        standard vCard 3.0 from vcf.build_vcard unless the
        caller passes a richer one; both bridges require the
        card text (it is what recipients' phones parse), so a
        number the vCard builder cannot card refuses here,
        before traffic."""
        problem = contact_shape_error(phone, name)
        if problem:
            return SendResult(ok=False, platform=self.name,
                              error=problem)
        name = str(name).strip()
        phone = str(phone).strip()
        card = str(vcard or "").strip()
        if not card:
            from .vcf import build_vcard

            card = build_vcard(name, [phone])
        if not card:
            return SendResult(ok=False, platform=self.name,
                              error=("no vCard could be built for "
                                     "that number — the card was "
                                     "not sent"))
        result = self._admin_cmd("send_contact", {
            "chat": self._jid(chat), "name": name,
            "phone": phone, "vcard": card}, timeout=20)
        if not result.get("ok"):
            return SendResult(ok=False, platform=self.name,
                              error=str(result.get("error") or
                                        "the bridge refused the "
                                        "contact card"))
        message_id = str(result.get("message_id") or "")
        if not message_id:
            return SendResult(ok=False, platform=self.name,
                              error=("the bridge sent the contact "
                                     "card but returned no message "
                                     "id — the send is unproven"))
        return SendResult(ok=True, platform=self.name,
                          message_id=message_id)

    def reject_call(self, call_id: str,
                    from_jid: str) -> dict[str, Any]:
        """Reject one ringing call (the anticall toggle's verb):
        the bridges' ``reject_call`` — both engines can see call
        offers and reject them; neither can answer one."""
        call_id = str(call_id or "").strip()
        from_jid = str(from_jid or "").strip()
        if not call_id or not from_jid:
            return {"ok": False,
                    "error": "reject_call needs the call id and "
                             "the caller's jid"}
        return self._admin_cmd("reject_call", {
            "call_id": call_id, "from": from_jid}, timeout=15)

    def stream_call(self, call_id: str, from_jid: str,
                    media_path: str = "") -> dict[str, Any]:
        """Answer one ringing call and stream the chosen clip
        into it — the anticall-video verb.  NEITHER bridge
        engine can do this today: whatsmeow and Baileys both
        expose call-offer events + reject only, with zero call
        media (bridge/call-spike.mjs, re-verified 2026-12-25).
        So this verb exists as the honest seam: it names the
        route limit and returns ok:False WITHOUT sending any
        bridge command, and the call router falls back to
        reject + notify.  When a bridge gains a real
        answer/stream verb, this method sends it and the
        router starts streaming with no other change — a
        stream is claimed only on that verb's ok."""
        return {"ok": False,
                "error": "no bridge route can answer/stream a "
                         "WhatsApp call yet (both engines see "
                         "call offers and can reject only)"}
    def answer_call(self, call_id: str, from_jid: str, *,
                    video: bool = True,
                    video_source: str = "",
                    playback: dict[str, Any] | None = None
                    ) -> dict[str, Any]:
        """Answer one ringing call (the fake-video auto-answer verb):
        the bridges' ``call_answer`` on the lazy voip leg
        (baileys-voip / meowcaller). ``video_source`` is the owner's
        stored clip feeding the camera leg. A bridge without the
        voip leg installed refuses in words — never a faked answer;
        the caller then falls back to the anticall reject path."""
        call_id = str(call_id or "").strip()
        from_jid = str(from_jid or "").strip()
        if not call_id or not from_jid:
            return {"ok": False,
                    "error": "answer_call needs the call id and "
                             "the caller's jid"}
        payload: dict[str, Any] = {
            "call_id": call_id, "from": from_jid,
            "video": bool(video),
            "video_source": str(video_source or "")}
        if playback:
            from .calldesk import playback_wire_plan
            payload["playback"] = playback_wire_plan(playback)
        return self._admin_cmd("call_answer", payload, timeout=15)

    # ── VoIP call envelopes (bridge/whatsapp-voip.mjs) ────────
    # Python -> bridge: call_status/call_place/call_answer (above)/
    # call_reject (reject_call, stock)/call_hangup/call_pcm/
    # call_directive (talkthrough per-frame warp directives).
    # Bridge -> Python broadcasts call_incoming/call_state/
    # call_pcm_in/call_video_error are consumed in _dispatch into
    # bounded per-call PCM pumps for the voice session.

    def call_status(self) -> dict[str, Any]:
        return self._admin_cmd("call_status", {}, timeout=15)

    def place_call(self, to_jid: str, *, video: bool = False,
                   video_source: str = "",
                   dedupe_key: str = "",
                   playback: dict[str, Any] | None = None
                   ) -> dict[str, Any]:
        """Place a voice/video call; video_source loops the owner's
        fakecall clip through the bridge ffmpeg H.264 pump."""
        to_jid = str(to_jid or "").strip()
        if not to_jid:
            return {"ok": False, "error": "place_call needs a jid"}
        payload: dict[str, Any] = {
            "to": to_jid, "video": bool(video or video_source),
            "video_source": str(video_source or "")}
        if dedupe_key:
            payload["dedupe_key"] = str(dedupe_key)
        if playback:
            from .calldesk import playback_wire_plan
            payload["playback"] = playback_wire_plan(playback)
        return self._admin_cmd("call_place", payload, timeout=30)

    def hangup_call(self, call_id: str) -> dict[str, Any]:
        call_id = str(call_id or "").strip()
        if not call_id:
            return {"ok": False, "error": "hangup_call needs a call id"}
        return self._admin_cmd("call_hangup",
                               {"call_id": call_id}, timeout=15)

    def send_call_pcm(self, call_id: str, pcm: bytes) -> dict[str, Any]:
        """Outbound voice: s16le mono 16kHz PCM, chunked to the
        bridge's 6s envelope cap, base64 on the wire."""
        import base64 as _b64
        call_id = str(call_id or "").strip()
        data = bytes(pcm or b"")
        if not call_id:
            return {"ok": False, "error": "send_call_pcm needs a call id"}
        if not data or len(data) % 2:
            return {"ok": False,
                    "error": "pcm must be non-empty s16le (even bytes)"}
        cap = 1920 * 100  # 60ms frame x 100 = 6s, mirrors bridge
        sent = frames = dropped = 0
        for off in range(0, len(data), cap):
            res = self._admin_cmd("call_pcm", {
                "call_id": call_id,
                "pcm_b64": _b64.b64encode(data[off:off + cap]).decode(),
            }, timeout=15)
            if not res.get("ok"):
                return {"ok": False, "sent_bytes": sent,
                        "error": str(res.get("error")
                                     or "bridge refused call_pcm")}
            sent += min(cap, len(data) - off)
            frames += int(res.get("frames") or 0)
            dropped += int(res.get("dropped") or 0)
        return {"ok": True, "call_id": call_id, "sent_bytes": sent,
                "frames": frames, "dropped": dropped}

    def send_call_directives(self, call_id: str,
                             directives: Any) -> dict[str, Any]:
        """Talkthrough warp directives (director leg) to the bridge
        pump: one per video frame, chunked to 90 (6s at 15fps, the
        bridge queue bound). Accepts Directive objects (as_dict) or
        plain dicts; only known fields ride, bridge re-clamps."""
        call_id = str(call_id or "").strip()
        if not call_id:
            return {"ok": False,
                    "error": "send_call_directives needs a call id"}
        items = list(directives or [])
        if not items:
            return {"ok": False, "error": "no directives to send"}
        keys = ("t", "viseme", "mouth_open", "mouth_width",
                "mouth_round", "jaw_drop", "brow_lift", "head_dx",
                "head_dy", "blink", "speaking")
        wire = []
        for item in items:
            data = item.as_dict() if hasattr(item, "as_dict") else item
            if not isinstance(data, dict):
                return {"ok": False,
                        "error": "directive must be a dict/Directive"}
            wire.append({k: data[k] for k in keys if k in data})
        accepted = dropped = queued = 0
        for off in range(0, len(wire), 90):
            res = self._admin_cmd("call_directive", {
                "call_id": call_id,
                "directives": wire[off:off + 90]}, timeout=15)
            if not res.get("ok"):
                return {"ok": False, "accepted": accepted,
                        "error": str(res.get("error")
                                     or "bridge refused call_directive")}
            accepted += int(res.get("accepted") or 0)
            dropped += int(res.get("dropped") or 0)
            queued = int(res.get("queued") or 0)
        return {"ok": True, "call_id": call_id,
                "accepted": accepted, "dropped": dropped,
                "queued": queued}

    def _call_row(self, call_id: str) -> dict[str, Any]:
        from .calldesk import FramePump
        row = self._call_rows.get(call_id)
        if row is None:
            if len(self._call_rows) >= 32:  # evict oldest terminal
                for old_id, old in list(self._call_rows.items()):
                    if old.get("state") in ("ended", "rejected",
                                            "missed", "failed"):
                        del self._call_rows[old_id]
                        break
            row = {"call_id": call_id, "from": "", "state": "",
                   "video": False, "group": False, "pump": FramePump(),
                   "pcm_frames": 0, "video_error": "",
                   "video_ended": False}
            self._call_rows[call_id] = row
        return row

    def _consume_call_broadcast(self, obj: dict[str, Any]) -> bool:
        """Consume one voip broadcast. PCM lands in the bounded pump
        (+ optional callback); state/incoming update the row. A bad
        envelope is dropped in words in the log, never guessed."""
        kind = str(obj.get("type") or "")
        call_id = str(obj.get("call_id") or "").strip()
        if not call_id:
            return False
        callback = None
        args: tuple = ()
        with self._call_lock:
            row = self._call_row(call_id)
            if obj.get("from"):
                row["from"] = str(obj["from"])
            if kind == "call_incoming":
                row["state"] = "ringing"
                row["video"] = bool(obj.get("video"))
                row["group"] = bool(obj.get("group"))
                callback, args = self.on_call_incoming, (dict(row),)
            elif kind == "call_state":
                row["state"] = str(obj.get("state") or "").lower()
                if "video" in obj:
                    row["video"] = bool(obj.get("video"))
                if "group" in obj:
                    row["group"] = bool(obj.get("group"))
                callback, args = self.on_call_state, (dict(row),)
            elif kind == "call_video_ended":
                # Mode once played to the exact end (or timed cap):
                # the pump ended cleanly. Desk hangs up exactly once.
                row["video_ended"] = True
                row["playback_mode"] = str(obj.get("mode") or "")
                callback, args = self.on_call_video_ended, (dict(row),)
            elif kind == "call_video_error":
                row["video_error"] = str(obj.get("error") or "")[:500]
                _log.warning("whatsapp fakecall video pump: %s",
                             row["video_error"])
                callback, args = self.on_call_state, (dict(row),)
            elif kind == "call_pcm_in":
                import base64 as _b64
                try:
                    if int(obj.get("sample_rate") or 16000) != 16000:
                        raise ValueError("sample_rate is not 16000")
                    pcm = _b64.b64decode(str(obj.get("pcm_b64") or ""),
                                         validate=True)
                    if not pcm or len(pcm) % 2:
                        raise ValueError("pcm is not s16le")
                except Exception as exc:  # noqa: BLE001
                    _log.warning("whatsapp call_pcm_in dropped: %s", exc)
                    return False
                row["pcm_frames"] += row["pump"].push(pcm)
                callback = self.on_call_pcm
                args = (call_id, row["from"], pcm)
            else:
                return False
        if callable(callback):  # outside the lock, failure-isolated
            try:
                callback(*args)
            except Exception:  # noqa: BLE001
                _log.exception("whatsapp call callback failed")
        return True

    def pull_call_pcm(self, call_id: str,
                      max_frames: int = 50) -> bytes:
        """Drain up to max_frames of inbound 60ms PCM for a call."""
        with self._call_lock:
            row = self._call_rows.get(str(call_id or ""))
            if row is None:
                return b""
            out = []
            for _ in range(max(0, int(max_frames))):
                frame = row["pump"].pull()
                if frame is None:
                    break
                out.append(frame)
            return b"".join(out)

    def call_rows(self) -> list[dict[str, Any]]:
        with self._call_lock:
            return [{k: v for k, v in row.items() if k != "pump"}
                    | {"buffered_frames": len(row["pump"].buf),
                       "dropped_frames": row["pump"].dropped}
                    for row in self._call_rows.values()]

    def block_user(self, jid: str,
                   action: str) -> dict[str, Any]:
        """Block/unblock one user on this account (bridges'
        ``blocklist``: whatsmeow UpdateBlocklist / Baileys
        updateBlockStatus)."""
        jid = str(jid or "").strip()
        action = str(action or "").strip().lower()
        if not jid:
            return {"ok": False, "error": "blocklist needs a jid"}
        if action not in ("block", "unblock"):
            return {"ok": False,
                    "error": "blocklist action must be block "
                             "or unblock"}
        return self._admin_cmd("blocklist", {
            "jid": jid, "action": action}, timeout=15)

    def set_disappearing(self, chat: ChatRef,
                         seconds: int) -> dict[str, Any]:
        """Set one chat's disappearing-messages timer (bridges'
        ``chat_disappear``; 0 = off).  Both engines set it for
        DMs and groups: the Go engine via whatsmeow
        SetDisappearingTimer; the Baileys engine via
        groupToggleEphemeral for groups and the
        ephemeral-setting protocol message (sendMessage with
        disappearingMessagesInChat) for DMs."""
        return self._admin_cmd("chat_disappear", {
            "chat": self._jid(chat),
            "seconds": int(seconds)}, timeout=15)

    def check_number(self, phone: str) -> dict[str, Any]:
        """The one registration question WhatsApp publishes
        (bridges' ``check_number``): {"ok", "exists", "jid"}.
        There is deliberately no ban field — WhatsApp publishes
        nothing about other numbers' ban state."""
        phone = str(phone or "").strip()
        if not phone:
            return {"ok": False,
                    "error": "check_number needs a phone number"}
        return self._admin_cmd("check_number", {
            "phone": phone}, timeout=15)

    def chats(self, limit: int = 30) -> list[dict[str, Any]]:
        """Recent chats (id, title, kind, last_ts). Best-effort: returns []
        when the bridge doesn't implement the ``chats`` command."""
        if not self.connected.is_set():
            return []
        response = self._send_cmd(
            {"cmd": "chats", "limit": max(1, int(limit))}, timeout=15)
        if not response.get("ok"):
            return []
        out = []
        for entry in response.get("chats") or []:
            out.append({
                "id": str(entry.get("id") or ""),
                "title": str(entry.get("title") or ""),
                "kind": _kind_for_jid(
                    str(entry.get("id") or ""),
                    str(entry.get("kind") or "")),
                "last_ts": float(entry.get("ts") or 0) / 1000.0,
            })
        return [c for c in out if c["id"]]

    # ── groups & communities (bridge read-only set) ────────
    def _group_jid(self, chat: ChatRef | str) -> str:
        """Normalize a chat ref or raw string to a group JID for group calls."""
        if isinstance(chat, ChatRef):
            jid = self._jid(chat)
        else:
            jid = str(chat or "").strip()
        return jid

    def groups(self, limit: int = 100) -> list[dict[str, Any]]:
        """Every group the account participates in.

        ``[{"id", "subject", "size", "is_community", "linked_parent"}]``,
        sorted by subject. Best-effort: [] when the bridge is down or an
        older bridge doesn't implement ``group_list``.
        """
        if not self.connected.is_set():
            return []
        response = self._send_cmd({"cmd": "group_list"}, timeout=30)
        if not response.get("ok"):
            return []
        out = []
        for entry in response.get("groups") or []:
            try:
                out.append({
                    "id": str(entry.get("id") or ""),
                    "subject": str(entry.get("subject") or ""),
                    "size": int(entry.get("size") or 0),
                    "is_community": bool(entry.get("isCommunity")),
                    "is_community_announce": bool(entry.get("isCommunityAnnounce")),
                    "linked_parent": str(entry.get("linkedParent") or ""),
                })
            except (TypeError, ValueError):  # noqa: BLE001 - skip malformed rows
                continue
        return [g for g in out if g["id"]][:max(1, int(limit))]

    def group_info(self, chat: ChatRef | str) -> dict[str, Any]:
        """Full metadata for one group: subject, description, size, admins,
        settings flags, and the invite link when the account may see it.
        {} when unknown, unreachable, or not a group.
        """
        if not self.connected.is_set():
            return {}
        response = self._send_cmd(
            {"cmd": "group_info", "chat": self._group_jid(chat)}, timeout=20)
        if not response.get("ok"):
            return {}
        group = response.get("group") or {}
        return {
            "id": str(group.get("id") or ""),
            "subject": str(group.get("subject") or ""),
            "desc": str(group.get("desc") or ""),
            "size": int(group.get("size") or 0),
            "creation": float(group.get("creation") or 0),
            "owner": str(group.get("owner") or ""),
            "is_community": bool(group.get("isCommunity")),
            "linked_parent": str(group.get("linkedParent") or ""),
            "announce": bool(group.get("announce")),
            "restrict": bool(group.get("restrict")),
            "member_add_mode": bool(group.get("memberAddMode")),
            "join_approval_mode": bool(group.get("joinApprovalMode")),
            "ephemeral_hours": int(group.get("ephemeralHours") or 0),
            "admins": [str(j) for j in (group.get("admins") or [])],
            "invite": str(group.get("invite") or ""),
        }

    def group_participants(self, chat: ChatRef | str,
                           timeout: float = 20) -> list[dict[str, Any]]:
        """The member roster: ``[{"jid", "name", "role"}]`` where role is
        ``""``/``"admin"``/``"superadmin"``. Names come from the local
        contact store and may be empty for strangers — never invented.
        [] on failure. ``timeout`` is the bridge wait per call
        (the /lookup roster scan passes a short one so a bounded
        scan can never stall a chat command)."""
        if not self.connected.is_set():
            return []
        response = self._send_cmd(
            {"cmd": "group_participants", "chat": self._group_jid(chat)},
            timeout=timeout)
        if not response.get("ok"):
            return []
        out = []
        for entry in response.get("participants") or []:
            try:
                out.append({
                    "jid": str(entry.get("jid") or ""),
                    "name": str(entry.get("name") or ""),
                    "role": str(entry.get("role") or ""),
                })
            except (TypeError, ValueError):  # noqa: BLE001 - skip malformed rows
                continue
        return [p for p in out if p["jid"]]

    def communities(self) -> list[dict[str, Any]]:
        """Communities the account participates in, each with its linked
        groups: ``[{"id", "subject", "desc", "size", "groups": [...]}]``.
        [] on failure.
        """
        if not self.connected.is_set():
            return []
        response = self._send_cmd({"cmd": "community_list"}, timeout=30)
        if not response.get("ok"):
            return []
        out = []
        for entry in response.get("communities") or []:
            try:
                out.append({
                    "id": str(entry.get("id") or ""),
                    "subject": str(entry.get("subject") or ""),
                    "desc": str(entry.get("desc") or ""),
                    "size": int(entry.get("size") or 0),
                    "groups": [
                        {"id": str(g.get("id") or ""),
                         "subject": str(g.get("subject") or ""),
                         "size": int(g.get("size") or 0)}
                        for g in (entry.get("groups") or [])
                        if g.get("id")
                    ],
                })
            except (TypeError, ValueError):  # noqa: BLE001 - skip malformed rows
                continue
        return [c for c in out if c["id"]]

    # ── group administration (bridge admin set) ──────────
    # Mutating ops on the owner's personal account. WhatsApp may flag
    # aggressive automation — every one of these is owner-confirmed on the
    # spine-tool side (capability-gated, denied to outsiders by the
    # public/private matrix). The bridge answers ok:false with the real
    # Baileys reason when WhatsApp refuses; nothing is faked.

    def _admin_cmd(self, cmd: str, payload: dict[str, Any],
                   *, timeout: float = 30.0) -> dict[str, Any]:
        """Send a mutating group/community/channel command to the bridge.

        Returns ``{"ok": True, ...}`` or ``{"ok": False, "error": ...}``
        with the bridge's honest reason. ``{}`` when disconnected.
        """
        if not self.connected.is_set():
            return {"ok": False, "error": "whatsapp bridge not connected"}
        payload = dict(payload)
        payload["cmd"] = cmd
        try:
            return self._send_cmd(payload, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - honest error, not a crash
            return {"ok": False, "error": str(exc)[:200]}

    def group_create(self, subject: str,
                     participants: list[str] | None = None) -> dict[str, Any]:
        """Create a group. ``participants`` are user JIDs (…@s.whatsapp.net)."""
        subject = (subject or "").strip()
        if not subject:
            return {"ok": False, "error": "missing subject for the new group"}
        return self._admin_cmd("group_create", {
            "subject": subject,
            "participants": [str(p) for p in (participants or []) if p],
        }, timeout=45)

    def group_members_update(self, chat: ChatRef | str, action: str,
                             participants: list[str]) -> dict[str, Any]:
        """Add/remove/promote/demote members. ``action`` ∈ add|remove|promote|demote."""
        action = (action or "").strip().lower()
        if action not in ("add", "remove", "promote", "demote"):
            return {"ok": False,
                    "error": f"bad action {action!r} (want add|remove|promote|demote)"}
        parts = [str(p) for p in (participants or []) if p]
        if not parts:
            return {"ok": False, "error": "no participants given"}
        return self._admin_cmd("group_members_update", {
            "chat": self._group_jid(chat), "action": action,
            "participants": parts,
        }, timeout=45)

    def group_set_subject(self, chat: ChatRef | str, subject: str) -> dict[str, Any]:
        """Rename a group."""
        return self._admin_cmd("group_set_subject", {
            "chat": self._group_jid(chat), "subject": (subject or "").strip(),
        })

    def group_set_description(self, chat: ChatRef | str,
                              description: str) -> dict[str, Any]:
        """Set a group's description."""
        return self._admin_cmd("group_set_description", {
            "chat": self._group_jid(chat), "description": description or "",
        })

    def group_set_picture(self, chat: ChatRef | str, path: str) -> dict[str, Any]:
        """Set a group's picture from a local image file."""
        return self._admin_cmd("group_set_picture", {
            "chat": self._group_jid(chat), "path": (path or "").strip(),
        }, timeout=45)

    def group_leave(self, chat: ChatRef | str) -> dict[str, Any]:
        """Leave a group."""
        return self._admin_cmd("group_leave", {"chat": self._group_jid(chat)})

    def group_join_link(self, link: str) -> dict[str, Any]:
        """Join a group through its invite link (parity G2).

        Accepts the full ``chat.whatsapp.com/<code>`` URL or
        the bare code — the normalization happens here so both
        bridge engines only ever see a code.  An empty argument
        refuses before any bridge traffic.  The verdict is the
        bridge's own state machine: ``state`` is one of
        ``joined`` (the accept landed and the membership
        re-read finds the account inside), ``already_member``
        (no act was needed or taken), or ``approval_pending``
        (the group files join requests for admin approval —
        the request is in, the account is NOT a member yet);
        a dead link is an ok:False whose error says revoked
        vs not-valid distinctly.  Nothing here re-labels one
        state as another."""
        raw = str(link or "").strip()
        code = raw
        if "chat.whatsapp.com/" in code:
            code = code.split("chat.whatsapp.com/")[-1]
        code = code.strip().strip("/").split("/")[0].split("?")[0].strip()
        if not code:
            return {"ok": False,
                    "error": "missing invite link: pass the "
                             "chat.whatsapp.com link or its code"}
        return self._admin_cmd("group_join_link", {"code": code},
                               timeout=45)

    def group_set_settings(self, chat: ChatRef | str, *,
                           announce: bool | None = None,
                           restrict: bool | None = None) -> dict[str, Any]:
        """Group settings: ``announce`` (only admins send), ``restrict``
        (only admins change settings). Pass only what should change."""
        payload: dict[str, Any] = {"chat": self._group_jid(chat)}
        if announce is not None:
            payload["announce"] = bool(announce)
        if restrict is not None:
            payload["restrict"] = bool(restrict)
        if len(payload) == 1:
            return {"ok": False, "error": "nothing to change: pass announce= and/or restrict="}
        return self._admin_cmd("group_set_settings", payload)

    def group_revoke_invite(self, chat: ChatRef | str) -> dict[str, Any]:
        """Revoke the invite link and get a fresh one. Returns ``invite``."""
        return self._admin_cmd("group_revoke_invite",
                               {"chat": self._group_jid(chat)})

    def group_join_approval(self, chat: ChatRef | str, mode: str) -> dict[str, Any]:
        """Require admin approval for new members: ``mode`` ∈ on|off."""
        return self._admin_cmd("group_join_approval", {
            "chat": self._group_jid(chat), "mode": (mode or "").strip().lower(),
        })

    def group_member_add_mode(self, chat: ChatRef | str, mode: str) -> dict[str, Any]:
        """Who may add members: ``mode`` ∈ admin|all."""
        return self._admin_cmd("group_member_add_mode", {
            "chat": self._group_jid(chat), "mode": (mode or "").strip().lower(),
        })

    # ── group moderation seam (the runtime's admin_* grammar) ──
    # The group runtime (runtime_group._mod_run and the defense
    # sensors) moderates through adapter verbs — admin_ban /
    # admin_restrict / admin_delete / admin_pin … — with the
    # Telegram contract: return {"ok": True, ...} on success,
    # {"ok": False, "error": ...} on refusal; the runtime audits
    # either way and never reports a refusal as success.  This
    # section is that grammar for WhatsApp, mapped onto what the
    # platform ACTUALLY affords — no verb fakes an affordance
    # WhatsApp does not have:
    #
    #   ban      → remove the member (group_members_update).
    #              WhatsApp keeps no ban list: removal IS the ban,
    #              and return is possible only via a fresh invite
    #              or re-add — the same end-state Telegram's ban
    #              produces for a member who never rejoins.
    #   unban    → vacuous success, deliberately NO bridge call:
    #              with no ban list, a removed member is already
    #              free to rejoin via the invite link.  (Kick is
    #              ban+unban in the runtime — if unban re-added
    #              the member, kick would undo itself.)
    #   promote / demote → group_members_update, real.
    #   delete   → bridge message_delete (protocol revoke; the
    #              bridges resolve the message author's key from
    #              their own message memory — an admin may revoke
    #              any member's message, the owner her own).
    #   pin      → bridge message_pin (BOTH engines: the
    #              protocol's pin-in-chat message — whatsmeow
    #              builds it directly; Baileys' sendMessage
    #              {pin} builds the same message from the
    #              bridge's cached key).
    #   restrict (mute) → UNSUPPORTED, honestly: WhatsApp has NO
    #              per-member mute.  The only silences are
    #              removing the member (a kick wearing a mute's
    #              clothes — it cannot auto-expire and unmute
    #              cannot reliably reverse it) and setting the
    #              WHOLE group to admins-only (punishing every
    #              member for one member's mute).  Neither honors
    #              the verb's contract, so the verb refuses with
    #              the reason and the runtime audits the refusal
    #              (admin_action_failed / moderation_unexecuted)
    #              instead of a fake success.  Timed mutes on
    #              WhatsApp stay a named platform gap.
    #   admin_member → the roster's word on one member's role;
    #              this is also the runtime's admin-gate source
    #              (_group_admin_ok) on this platform.
    #   join requests → bridge group_join_requests (the door
    #              list) + group_join_request_decide, real on
    #              BOTH engines (whatsmeow
    #              GetGroupRequestParticipants /
    #              UpdateGroupRequestParticipants; Baileys
    #              groupRequestParticipantsList /
    #              groupRequestParticipantsUpdate).  WhatsApp
    #              admits fully or not at all — there is no
    #              restricted-admit state — so §28's request
    #              decisions on this platform are approve /
    #              reject only, and the surfaces say so.

    def _member_jid(self, chat: ChatRef | str, user_id: str) -> str:
        """Resolve a runtime member id to the JID the bridge
        verbs need.  Runtime ids on this platform are usually
        full JIDs already (the bridges emit sender ids in JID
        form) and pass through untouched; a bare user part is
        matched against the group roster first — that is what
        keeps LID-addressed members (``…@lid``) reachable, since
        a bare LID user part is indistinguishable from a phone
        number — and only an unmatched bare number falls back to
        the phone server."""
        uid = str(user_id or "").strip()
        if not uid:
            return ""
        if "@" in uid:
            return uid
        for row in self.group_participants(chat):
            jid = str(row.get("jid") or "")
            if _jid_user_part(jid) == uid:
                return jid
        digits = "".join(c for c in uid if c.isdigit())
        return f"{digits}@s.whatsapp.net" if digits else ""

    def _members_update_checked(self, chat: ChatRef | str,
                                  action: str,
                                  user_id: str) -> dict[str, Any]:
        """group_members_update for ONE member, with the bridge's
        per-user status honored: the bridge answers ok=True for
        the batch even when WhatsApp refused this member (status
        401/403/404…), so the member's own row decides — a "200"
        (or the bridge's "sent" when the server returned no rows)
        is success, anything else is the refusal, named."""
        jid = self._member_jid(chat, user_id)
        if not jid:
            return {"ok": False,
                    "error": f"no WhatsApp identity for {user_id!r}"}
        out = self.group_members_update(chat, action, [jid])
        if not isinstance(out, dict) or out.get("ok") is False:
            return out if isinstance(out, dict) else \
                {"ok": False, "error": "bridge gave no answer"}
        return self._per_user_verdict(out, jid, action)

    @staticmethod
    def _per_user_verdict(out: dict[str, Any], jid: str,
                          action: str) -> dict[str, Any]:
        """One member's verdict inside a batch reply whose ok
        was already honored: the member's OWN row decides (see
        _members_update_checked) — a "200" (or the bridge's
        "sent" when the server returned no rows) is success,
        anything else is the refusal, named."""
        rows = out.get("results") or []
        mine = [r for r in rows
                if _jid_user_part(str(r.get("jid") or ""))
                == _jid_user_part(jid)]
        row = mine[0] if mine else (rows[0] if len(rows) == 1
                                    else None)
        if row is None:
            return out
        status = str(row.get("status") or "")
        if status in ("200", "sent"):
            return {"ok": True, "action": action, "jid": jid,
                    "status": status}
        return {"ok": False, "jid": jid,
                "error": f"WhatsApp refused the {action} for "
                         f"{jid} (status {status or 'unknown'})"}

    def admin_member(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """One member's standing, from the group roster:
        ``{"status": "creator"|"administrator"|"member"}`` —
        the shape the runtime's admin gate reads.  A member the
        roster doesn't hold (or a bridge that can't answer) is
        an honest ok=False, never a guessed role."""
        uid = str(user_id or "").strip()
        if not uid:
            return {"ok": False, "error": "no member id given"}
        for row in self.group_participants(chat):
            jid = str(row.get("jid") or "")
            if jid == uid or _jid_user_part(jid) == \
                    _jid_user_part(uid):
                role = str(row.get("role") or "")
                status = {"superadmin": "creator",
                          "admin": "administrator"}.get(
                              role, "member")
                return {"ok": True, "status": status,
                        "role": role, "jid": jid,
                        "name": str(row.get("name") or "")}
        return {"ok": False,
                "error": "member not in the group roster "
                         "(or the bridge is unreachable)"}

    def admin_ban(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Ban = remove from the group (see the seam note above:
        WhatsApp has no ban list; removal is the whole verb)."""
        return self._members_update_checked(chat, "remove", user_id)

    def admin_unban(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Unban: nothing to lift — WhatsApp keeps no ban list,
        so a removed member is already free to rejoin through
        the group's invite link.  Vacuous success by design, and
        deliberately NOT a re-add: the runtime's kick is
        ban+unban, and a re-adding unban would undo every kick."""
        return {"ok": True, "action": "unban",
                "note": "WhatsApp keeps no ban list — a removed "
                        "member may rejoin via the invite link"}

    def admin_promote(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Promote a member to group admin."""
        return self._members_update_checked(chat, "promote", user_id)

    def admin_demote(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Demote a group admin back to member."""
        return self._members_update_checked(chat, "demote", user_id)

    def admin_restrict(self, chat: ChatRef, user_id: str,
                       minutes: int = 60,
                       until: int | None = None) -> dict[str, Any]:
        """Mute — UNSUPPORTED on WhatsApp, honestly (see the seam
        note above): there is no per-member mute to apply, and
        neither removal nor group-wide admins-only mode honors
        this verb's timed, per-member, reversible contract.  The
        refusal carries the reason; the runtime audits it as a
        non-execution, never as a mute that happened."""
        return {"ok": False,
                "error": "unsupported: WhatsApp has no per-member "
                         "mute — a member can only be removed, or "
                         "the whole group set to admins-only; "
                         "neither is a mute, so nothing was applied"}

    def admin_unrestrict(self, chat: ChatRef, user_id: str) -> dict[str, Any]:
        """Unmute — equally unsupported: no per-member mute
        exists on WhatsApp, so there is none to lift."""
        return {"ok": False,
                "error": "unsupported: WhatsApp has no per-member "
                         "mute, so there is no mute to lift"}

    def admin_delete(self, chat: ChatRef, message_id: str) -> dict[str, Any]:
        """Delete a message for everyone (protocol revoke).  The
        bridge resolves the author's message key from its own
        message memory; a message it never saw is an honest
        refusal, not a guessed key."""
        mid = str(message_id or "").strip()
        if not mid:
            return {"ok": False, "error": "no message id given"}
        return self._admin_cmd("message_delete", {
            "chat": self._group_jid(chat), "message_id": mid,
        })

    def admin_pin(self, chat: ChatRef, message_id: str,
                  silent: bool = True) -> dict[str, Any]:
        """Pin a message in the group.  Real on both bridge
        engines — the protocol's pin-in-chat message: whatsmeow
        builds it directly, and Baileys' sendMessage {pin}
        builds the same message from the bridge's own cached
        key (a message the bridge never saw refuses honestly
        on either engine, since its key cannot be built)."""
        mid = str(message_id or "").strip()
        if not mid:
            return {"ok": False, "error": "no message id given"}
        return self._admin_cmd("message_pin", {
            "chat": self._group_jid(chat), "message_id": mid,
        })

    def admin_unpin(self, chat: ChatRef,
                    message_id: str = "") -> dict[str, Any]:
        """Unpin.  WhatsApp unpins a SPECIFIC message (there is
        no 'unpin the pinned one' verb without its key), so the
        bare runtime call — which names no message — is an
        honest unsupported; with a message id the bridge
        message_unpin verb does the real thing (both engines)."""
        mid = str(message_id or "").strip()
        if not mid:
            return {"ok": False,
                    "error": "unsupported: WhatsApp unpins a "
                             "specific message — no message id "
                             "was given, so there is nothing to "
                             "unpin"}
        return self._admin_cmd("message_unpin", {
            "chat": self._group_jid(chat), "message_id": mid,
        })

    def admin_join_requests(self, chat: ChatRef) -> dict[str, Any]:
        """Pending join requests at an approval-mode group's
        door: ``{"ok": True, "requests": [{"jid", "name",
        "requested_at"}]}`` — §28's discovery read.  WhatsApp
        reports only who asked and when; the name rides along
        only when the bridge's contact store knows one (the Go
        engine), else "".  A group whose approval mode is off
        simply has nobody waiting — an empty list, not an
        error.  A refusal (bridge down, an older bridge without
        the verb, no admin standing) is an honest ok=False: the
        runtime reads it as "the door can't be seen", never as
        "nobody is waiting"."""
        if not self.connected.is_set():
            return {"ok": False,
                    "error": "whatsapp bridge not connected"}
        response = self._send_cmd(
            {"cmd": "group_join_requests",
             "chat": self._group_jid(chat)}, timeout=20)
        if not isinstance(response, dict) \
                or not response.get("ok"):
            return {"ok": False,
                    "error": str(
                        (response or {}).get("error")
                        or "bridge gave no answer")}
        out = []
        for entry in response.get("requests") or []:
            jid = str(entry.get("jid") or "")
            if not jid:
                continue
            try:
                ts = float(entry.get("requested_at") or 0)
            except (TypeError, ValueError):
                ts = 0.0
            out.append({"jid": jid,
                        "name": str(entry.get("name") or ""),
                        "requested_at": ts})
        return {"ok": True, "requests": out}

    def admin_join_request(self, chat: ChatRef, user_id: str,
                           approve: bool) -> dict[str, Any]:
        """Decide one pending join request (DESIGN §28) — the
        Telegram contract exactly: approve admits the requester;
        decline refuses them (they may request again — a decline
        is not a ban).  The requester's own per-user status
        decides, as with member updates: a batch ok cannot hide
        this requester's refusal."""
        jid = self._member_jid(chat, user_id)
        if not jid:
            return {"ok": False,
                    "error": f"no WhatsApp identity for {user_id!r}"}
        action = "approve" if approve else "reject"
        out = self._admin_cmd("group_join_request_decide", {
            "chat": self._group_jid(chat), "action": action,
            "participants": [jid],
        }, timeout=45)
        if not isinstance(out, dict) or out.get("ok") is False:
            return out if isinstance(out, dict) else \
                {"ok": False, "error": "bridge gave no answer"}
        return self._per_user_verdict(out, jid, action)

    # ── communities ─────────────────────────────────────────────────────

    def community_create(self, subject: str,
                         description: str = "") -> dict[str, Any]:
        """Create a community."""
        subject = (subject or "").strip()
        if not subject:
            return {"ok": False, "error": "missing subject for the new community"}
        return self._admin_cmd("community_create", {
            "subject": subject, "description": description or "",
        }, timeout=45)

    def community_leave(self, chat: ChatRef | str) -> dict[str, Any]:
        """Leave a community."""
        return self._admin_cmd("community_leave",
                               {"chat": self._group_jid(chat)})

    def community_members_update(self, chat: ChatRef | str, action: str,
                                 participants: list[str]) -> dict[str, Any]:
        """Add/remove/promote/demote community members."""
        action = (action or "").strip().lower()
        if action not in ("add", "remove", "promote", "demote"):
            return {"ok": False,
                    "error": f"bad action {action!r} (want add|remove|promote|demote)"}
        parts = [str(p) for p in (participants or []) if p]
        if not parts:
            return {"ok": False, "error": "no participants given"}
        return self._admin_cmd("community_members_update", {
            "chat": self._group_jid(chat), "action": action,
            "participants": parts,
        }, timeout=45)

    def community_set_subject(self, chat: ChatRef | str,
                              subject: str) -> dict[str, Any]:
        """Rename a community."""
        return self._admin_cmd("community_set_subject", {
            "chat": self._group_jid(chat), "subject": (subject or "").strip(),
        })

    def community_set_description(self, chat: ChatRef | str,
                                  description: str) -> dict[str, Any]:
        """Set a community's description."""
        return self._admin_cmd("community_set_description", {
            "chat": self._group_jid(chat), "description": description or "",
        })

    def community_link_group(self, community: ChatRef | str,
                             group: ChatRef | str) -> dict[str, Any]:
        """Link a subgroup into a community."""
        return self._admin_cmd("community_link_group", {
            "community": self._group_jid(community),
            "group": self._group_jid(group),
        }, timeout=45)

    def community_unlink_group(self, community: ChatRef | str,
                               group: ChatRef | str) -> dict[str, Any]:
        """Unlink a subgroup from a community."""
        return self._admin_cmd("community_unlink_group", {
            "community": self._group_jid(community),
            "group": self._group_jid(group),
        }, timeout=45)

    def community_broadcast(self, community: ChatRef | str,
                            text: str) -> dict[str, Any]:
        """Post an announcement to a community's announcement group.

        Finds the community's announce group and sends there — that is how
        WhatsApp broadcasts to every member.
        """
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty announcement"}
        groups = self.groups(limit=500)
        want = self._group_jid(community)
        announce_jid = ""
        for g in groups:
            if g["id"] == want and g["is_community_announce"]:
                announce_jid = g["id"]
                break
        if not announce_jid:
            for g in groups:
                if g.get("linked_parent") == want and g["is_community_announce"]:
                    announce_jid = g["id"]
                    break
        if not announce_jid:
            return {"ok": False,
                    "error": "no announcement group found for that community"}
        chat = ChatRef(platform="whatsapp", chat_id=announce_jid,
                        kind=ChatKind.GROUP, title="")
        result = self.send(chat, text)
        return {"ok": result.ok, "message_id": result.message_id,
                "error": result.error or ""}

    # ── channels (WhatsApp newsletters) ─────────────────────────────────

    def channel_create(self, name: str,
                       description: str = "") -> dict[str, Any]:
        """Create a WhatsApp channel (newsletter)."""
        name = (name or "").strip()
        if not name:
            return {"ok": False, "error": "missing name for the new channel"}
        return self._admin_cmd("channel_create", {
            "name": name, "description": description or "",
        }, timeout=45)

    def channel_delete(self, chat: ChatRef | str) -> dict[str, Any]:
        """Delete a channel the account owns."""
        return self._admin_cmd("channel_delete",
                               {"chat": self._newsletter_jid(chat)})

    def channel_follow(self, chat: ChatRef | str) -> dict[str, Any]:
        """Follow a channel."""
        return self._admin_cmd("channel_follow",
                               {"chat": self._newsletter_jid(chat)})

    def channel_unfollow(self, chat: ChatRef | str) -> dict[str, Any]:
        """Unfollow a channel."""
        return self._admin_cmd("channel_unfollow",
                               {"chat": self._newsletter_jid(chat)})

    def channel_resolve_invite(self, code: str) -> dict[str, Any]:
        """Resolve a channel invite code (the tail of a
        whatsapp.com/channel/<code> link) to the channel's JID
        via the bridge's ``channel_resolve`` (Baileys
        newsletterMetadata 'invite').  Returns ``{"ok": True,
        "chat": "<jid>", "name": ...}`` or the bridge's honest
        error — a link that resolves nowhere stays unresolved."""
        code = (code or "").strip()
        if not code:
            return {"ok": False, "error": "missing channel invite code"}
        return self._admin_cmd("channel_resolve", {"invite": code})

    def channel_react(self, chat: ChatRef | str, server_id: str,
                      emoji: str) -> dict[str, Any]:
        """React to one channel post (§14 mass react): the
        bridge's ``channel_react`` → Baileys
        newsletterReactMessage(jid, serverId, emoji).  The
        server_id is the number at the end of the post link.
        A bridge whose Baileys build lacks the verb answers
        ok:false with that reason — never a fake success."""
        server_id = str(server_id or "").strip()
        if not server_id:
            return {"ok": False,
                    "error": "missing server_id (the number at "
                             "the end of the channel post link)"}
        return self._admin_cmd("channel_react", {
            "chat": self._newsletter_jid(chat),
            "server_id": server_id, "emoji": str(emoji or ""),
        })

    def channel_set_name(self, chat: ChatRef | str, name: str) -> dict[str, Any]:
        """Rename a channel the account owns."""
        return self._admin_cmd("channel_set_name", {
            "chat": self._newsletter_jid(chat), "name": (name or "").strip(),
        })

    def channel_set_description(self, chat: ChatRef | str,
                                description: str) -> dict[str, Any]:
        """Set a channel's description."""
        return self._admin_cmd("channel_set_description", {
            "chat": self._newsletter_jid(chat),
            "description": description or "",
        })

    def channel_post(self, chat: ChatRef | str, text: str) -> dict[str, Any]:
        """Post to a channel. Works on channels the account follows/owns —
        posting is a send to the newsletter JID."""
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty post"}
        chat_ref = ChatRef(platform="whatsapp",
                            chat_id=self._newsletter_jid(chat),
                            kind=ChatKind.CHANNEL, title="")
        result = self.send(chat_ref, text)
        return {"ok": result.ok, "message_id": result.message_id,
                "error": result.error or ""}

    #: The exactly-once window for channel posts: a post's
    #: deterministic stanza id derives from (channel, content,
    #: this window), so an accidental double-fire of the same
    #: post inside the window collapses onto ONE wire id (the
    #: bridges use a caller-supplied id verbatim), while a
    #: deliberate repost of the same words later gets a fresh
    #: id and posts again.
    _CHANNEL_POST_WINDOW = 600.0

    def _channel_post_id(self, jid: str, text: str,
                         media_path: str) -> str:
        """The deterministic stanza id for one channel post."""
        material = str(media_path or "")
        if media_path:
            try:
                st = os.stat(media_path)
                material = f"{media_path}:{st.st_size}:{st.st_mtime_ns}"
            except OSError:
                material = str(media_path)
        window = int(time.time() // self._CHANNEL_POST_WINDOW)
        digest = hashlib.sha256(
            f"{jid}\n{text}\n{material}\n{window}".encode()
        ).hexdigest()
        return digest[:24].upper()

    def channel_send(self, chat: ChatRef | str, text: str = "", *,
                     media_path: str = "",
                     caption: str = "") -> dict[str, Any]:
        """Post to a channel as the owner (channel stories
        build — the /chanstory send half): the bridges'
        ``channel_send`` verb.  On WhatsApp this posts a
        channel POST — it lands in the channel feed.
        WhatsApp's Channel Status (the Status-tray stories
        that expire in 24h) is a distinct feature neither
        bridge library exposes (status mining, 2026-11-07):
        a named wall, never something this verb dresses a
        post up as.  Text, or an image /
        video already on disk with an optional caption.  The
        verdict carries the stanza ``message_id`` and, on the
        Go engine, the post's ``server_id`` — its public
        identity (the number in its link); Baileys' send result
        exposes none, so the field is simply absent there,
        never invented.  Posting requires channel admin on the
        account; WhatsApp refuses a non-admin server-side and
        that refusal comes back in the verdict verbatim."""
        jid = self._newsletter_jid(chat)
        if not jid.endswith("@newsletter"):
            return {"ok": False,
                    "error": f"not a channel JID: {jid or '(empty)'} "
                             f"(channels end in @newsletter)"}
        text = str(text or "").strip()
        media_path = str(media_path or "").strip()
        if not text and not media_path:
            return {"ok": False,
                    "error": "channel_send needs text or a media path"}
        payload: dict[str, Any] = {
            "chat": jid, "text": text, "path": media_path,
            "caption": str(caption or ""),
            "message_id": self._channel_post_id(jid, text, media_path),
        }
        return self._admin_cmd("channel_send", payload, timeout=45)

    def channel_view_posts(self, chat: ChatRef | str,
                           server_ids: list[str]) -> dict[str, Any]:
        """Mark channel posts viewed as the owner (channel
        stories build — the view half): the bridges'
        ``channel_view`` verb.  On the Go engine that is
        whatsmeow's NewsletterMarkViewed, the view receipt
        that moves a post's view counter; the Baileys rung has
        no mark-viewed verb in its library and answers an
        honest ok:false naming the gap — the caller surfaces
        whichever truth came back, never a fake view."""
        jid = self._newsletter_jid(chat)
        ids = [str(s or "").strip() for s in (server_ids or [])]
        ids = [s for s in ids if s]
        if not ids:
            return {"ok": False,
                    "error": "channel_view needs at least one "
                             "server_id (the number at the end of "
                             "the channel post link)"}
        return self._admin_cmd("channel_view", {
            "chat": jid, "server_ids": ids}, timeout=20)

    def fetch_channel_posts(self, channels: Any = None, *,
                            count: int = 10) -> list[dict[str, Any]]:
        """Recent posts from channels this account follows —
        the feed the personal surface's channel cycle saves
        and views (channel stories build).  Row shape (both
        engines): ``{poster_id, poster_name, story_id, text,
        path, kind, media_missing, views, ts}`` where story_id
        is the post's server_id — the view/react key.

        Enumeration: the Go engine's verb enumerates the
        followed channels itself (GetSubscribedNewsletters);
        the Baileys library has no enumeration verb, so when
        its no-chat call refuses, the channels this surface
        already knows (its recent channel chats) are fetched
        one by one.  *channels* pins the list explicitly on
        either engine.  Any failure reads as an empty feed —
        absence, never invented posts."""
        count = max(1, min(50, int(count or 10)))
        jids: list[str] = []
        for c in (channels or []):
            jid = self._newsletter_jid(c)
            if jid.endswith("@newsletter") and jid not in jids:
                jids.append(jid)
        if not jids:
            res = self._admin_cmd("channel_fetch", {"count": count},
                                  timeout=45)
            if res.get("ok"):
                return self._channel_post_rows(res)
            # No enumeration on this engine: fall back to the
            # channel chats this surface already knows.
            for row in self.chats(limit=500):
                if str(row.get("kind") or "") == "channel":
                    jid = str(row.get("id") or "")
                    if jid.endswith("@newsletter") \
                            and jid not in jids:
                        jids.append(jid)
        out: list[dict[str, Any]] = []
        for jid in jids:
            res = self._admin_cmd("channel_fetch", {
                "chat": jid, "count": count}, timeout=45)
            if res.get("ok"):
                out.extend(self._channel_post_rows(res))
        return out

    @staticmethod
    def _channel_post_rows(res: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for row in (res.get("posts") or []):
            if not isinstance(row, dict):
                continue
            out.append({
                "poster_id": str(row.get("chat") or ""),
                "poster_name": str(row.get("name") or ""),
                "story_id": str(row.get("server_id") or ""),
                "text": str(row.get("text") or ""),
                "path": str(row.get("path") or ""),
                "kind": str(row.get("kind") or ""),
                "media_missing": bool(row.get("media_missing")),
                "views": int(row.get("views") or 0),
                "ts": float(row.get("ts") or 0) / 1000.0,
            })
        return out

    def channel_info(self, chat: ChatRef | str) -> dict[str, Any]:
        """Read a channel's newsletter metadata through the
        bridge's ``channel_info``: name, description, and the
        follower count the platform exposes.  ``subscribers``
        is an int when the metadata carries one and stays None
        when it doesn't — absence, never a fabricated 0.  A
        bridge without the verb (an older build) answers
        ok:false, and that refusal is the result."""
        res = self._admin_cmd("channel_info",
                              {"chat": self._newsletter_jid(chat)})
        if not res.get("ok"):
            return {"ok": False,
                    "error": str(res.get("error")
                                 or "channel_info failed")}
        subs = res.get("subscribers")
        try:
            subs = int(subs) if subs is not None else None
        except (TypeError, ValueError):
            subs = None
        return {"ok": True,
                "name": str(res.get("name") or ""),
                "description": str(res.get("description") or ""),
                "subscribers": subs}

    def admin_member_count(self, chat: ChatRef) -> dict[str, Any]:
        """The runtime's channel-sampling contract (the same
        ``{"ok", "count"}`` shape the Telegram bot adapter
        answers): the one count WhatsApp exposes to a surface
        is a channel's follower count, read from its newsletter
        metadata.  The follower LIST is never enumerable on
        WhatsApp (platform fact) — a count is all there is.
        Groups expose no count verb (their rosters are read
        member by member) and DMs have nothing to count, so
        both answer ok:False and callers render ABSENCE —
        sampled-never is not a 0."""
        if not self._jid(chat).endswith("@newsletter"):
            return {"ok": False,
                    "error": "whatsapp exposes a member count "
                             "only for channels (newsletter "
                             "metadata)"}
        info = self.channel_info(chat)
        if not info.get("ok"):
            return {"ok": False,
                    "error": str(info.get("error") or "")}
        if info.get("subscribers") is None:
            return {"ok": False,
                    "error": "the channel metadata carried no "
                             "follower count"}
        return {"ok": True, "count": int(info["subscribers"])}

    def _newsletter_jid(self, chat: ChatRef | str) -> str:
        """Normalize a chat ref or raw string to a newsletter JID."""
        if isinstance(chat, ChatRef):
            jid = self._jid(chat)
        else:
            jid = str(chat or "").strip()
        return jid

    def typing(self, chat: ChatRef, seconds: float = 3.0,
               action: str = "typing") -> bool:
        """Typing indicator. ``action="recording"`` maps to WhatsApp's
        recording presence (voice-note replies); anything else is the
        regular "typing" indicator."""
        if not self.connected.is_set() or seconds <= 0:
            return False
        presence = "recording" if action == "recording" else "composing"
        response = self._send_cmd(
            {"cmd": "typing", "chat": self._jid(chat),
             "seconds": max(1, int(seconds)), "presence": presence},
            timeout=5)
        return bool(response.get("ok"))

    @staticmethod
    def _entry_message(chat: ChatRef,
                       entry: dict[str, Any]) -> ChatMessage:
        """One bridge history/search row → ChatMessage (the
        row shape both bridge verbs answer with)."""
        try:
            ts = float(entry.get("ts") or time.time()) / 1000.0
        except (TypeError, ValueError):
            ts = time.time()
        return ChatMessage(
            chat=chat,
            incoming=bool(entry.get("incoming", True)),
            text=str(entry.get("text") or ""),
            sender=str(entry.get("sender") or ""),
            message_id=str(entry.get("id") or ""),
            media=[
                MediaRef(path=str(m.get("path") or ""),
                         mime=str(m.get("mime") or ""),
                         kind=str(m.get("kind") or "file"),
                         is_voice=str(m.get("kind") or "") == "voice")
                for m in (entry.get("media") or [])
                if m.get("path")
            ],
            reply_to=str(entry.get("reply_to") or ""),
            ts=ts,
        )

    def history(self, chat: ChatRef, limit: int = 20, *,
                include_own: bool = False,
                include_bots: bool = False) -> list[ChatMessage]:
        """The bridge's remembered messages for the chat,
        oldest first.  The bridge returns both sides already,
        so include_own/include_bots are accepted for the
        shared export shape and change nothing here."""
        if not self.connected.is_set():
            return []
        response = self._send_cmd(
            {"cmd": "history", "chat": self._jid(chat),
             "limit": int(limit)}, timeout=15)
        if not response.get("ok"):
            return []
        return [self._entry_message(chat, entry)
                for entry in response.get("messages") or []]

    # ── message search (parity bundle #11) ───────────────
    #: WhatsApp search reach, stated in the verdict: the
    #: bridges carry no server-side search — whatsmeow and
    #: Baileys expose none to a linked device — so the
    #: bridges filter the messages they themselves have
    #: seen (their in-memory history, the same store
    #: `history` serves).  The coverage line says exactly
    #: that, so a result never reads as a search of the
    #: phone's full archive.
    _SEARCH_COVERAGE = (
        "the messages the bridge has seen this session "
        "(WhatsApp offers a linked device no server-side "
        "search)")

    def search_messages(self, chat: ChatRef, query: str,
                        limit: int = 20) -> dict[str, Any]:
        """Search one chat via the bridges' ``search`` verb
        (a filter over the bridge's remembered messages for
        the chat — the census's honest first rung)."""
        problem = search_shape_error(query)
        if problem:
            return {"ok": False, "error": problem}
        if not self.connected.is_set():
            return {"ok": False,
                    "error": "whatsapp bridge not connected"}
        response = self._send_cmd(
            {"cmd": "search", "chat": self._jid(chat),
             "query": str(query).strip(),
             "limit": int(limit)}, timeout=20)
        if not response.get("ok"):
            return {"ok": False,
                    "error": str(response.get("error") or
                                 "the bridge refused the search")}
        messages = [self._entry_message(chat, entry)
                    for entry in response.get("messages") or []]
        messages.reverse()  # bridge answers oldest-first
        try:
            total = int(response.get("total")
                        or len(messages))
        except (TypeError, ValueError):
            total = len(messages)
        return {"ok": True, "query": str(query).strip(),
                "messages": messages, "total": total,
                "coverage": self._SEARCH_COVERAGE}

    def search_global(self, query: str,
                      limit: int = 20) -> dict[str, Any]:
        """Search across every chat the bridge remembers:
        the adapter fan-out over :meth:`chats` — one
        ``search`` per chat (a small per-chat cap; one
        loud room cannot crowd out the rest), merged
        newest-first under the caller's cap."""
        problem = search_shape_error(query)
        if problem:
            return {"ok": False, "error": problem}
        if not self.connected.is_set():
            return {"ok": False,
                    "error": "whatsapp bridge not connected"}
        rows = self.chats(limit=30)
        if not rows:
            return {"ok": False,
                    "error": "no chats came back from the "
                             "bridge to search"}
        merged: list[ChatMessage] = []
        total = 0
        searched = 0
        refused = ""
        for row in rows:
            ref = ChatRef(
                platform=self.name, chat_id=row["id"],
                kind=row["kind"], title=row["title"])
            verdict = self.search_messages(ref, query, limit=5)
            if verdict.get("ok"):
                searched += 1
                total += int(verdict.get("total") or 0)
                merged.extend(verdict.get("messages") or [])
            elif not refused:
                refused = str(verdict.get("error") or "")
        if not searched:
            return {"ok": False,
                    "error": refused or
                    "the bridge refused the search"}
        merged.sort(key=lambda m: m.ts, reverse=True)
        return {"ok": True, "query": str(query).strip(),
                "messages": merged[:max(1, int(limit))],
                "total": total,
                "coverage": (f"{searched} of {len(rows)} chats — "
                             + self._SEARCH_COVERAGE)}

    def health(self) -> dict[str, Any]:
        return {**super().health(), "connected": self.connected.is_set(),
                "user": self.user_jid, "bridge": f"{self.host}:{self.port}",
                "bridge_state": self.bridge_state,
                "bridge_program": self.bridge_program,
                "bridge_build": dict(self.bridge_build),
                "qr_pending": bool(self.last_qr),
                "qr_age_s": round(time.time() - self.last_qr_at, 1)
                if self.last_qr else None,
                "pairing_code_pending": bool(self.last_pairing_code),
                "pairing_code_age_s":
                round(time.time() - self.last_pairing_code_at, 1)
                if self.last_pairing_code else None,
                "outbox_pending": self.outbox.pending_count(),
                "outbox_held": self.outbox.held_count(),
                "receipts_tracked": len(self._receipts)}
