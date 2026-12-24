"""Wave-33 platform-gap departments: the last 11 catalog gaps.

After wave 32 the parity catalog's remaining ``gap`` rows were all
account-surface, native-media-leg, or radar-watch features:
``wa.passkeys``, ``wa.avatar``, ``tg.live_stories``,
``tg.direct_messages_channel``, ``tg.passport``, ``tg.voice_chats``,
``dc.voice_stage``, ``dc.message_effects``, ``dc.quests_orbs``,
``dc.family_center``, ``dc.clyde_ai``.

This module gives each row the honest code-side partial that
actually exists, and nothing more:

* **Recognition** of the native shape when it arrives (live-story
  flags, monoforum chats, Passport ``passport_data``, Bot API
  video-chat service messages, voice/stage channel types, message
  effects, quest/orbs payloads, Clyde authorship, avatar/Meta-AI
  message shapes) — shape-tolerant where the platform shape is
  unverified, and labelled ``shape_unverified=True`` there.  A
  plain story/reaction/message is never upgraded into the native
  feature.
* **Devon-side equivalents**, labelled in the API itself
  (``native_passkey_enrolled=False``, ``native_avatar=False``,
  ``native_live_story=False``, ``native_voice_chat=False``,
  ``native_message_effect=False``, ``native_clyde=False`` ...):
  passkey setup guidance + recovery-hygiene attestation, persona
  cards + avatar-sticker sends over the real bridge ``send_media``
  verb, Devon live-session announces, a monoforum triage queue,
  Devon audio-room binding, a normal-reaction effect equivalent,
  an owner-reported Orbs ledger, Family Center guidance, and
  Devon-labelled AI replies.
* **Real platform shapes where a route exists**: Discord stage
  instances + voice-state request-to-speak/suppress over REST,
  Telegram Passport scope validation + authorization-link build,
  MTProto group-call constructor plans, Discord gateway voice-join
  (op 4) payload plans.
* **Guards that refuse by name** instead of faking native:
  enrolling a passkey, creating a Meta avatar, starting a native
  live story, decrypting Passport data, joining/speaking in a
  voice chat or Discord voice channel without the WebRTC/gateway
  leg, sending a native message effect, automating Quest/Orbs
  reward claims, reading a teen's account via Family Center, and
  sending as Clyde.

:data:`RADAR_WATCH` names, per row, what the tech radar must keep
watching and what live proof is owed; the parity catalog remedies
carry the same text, and partial rows keep emitting radar signals
(``signals_for_gaps``).  Nothing here is live-proofed, so every row
lands on ``partial``, never ``implemented``.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any, Callable, Optional
from urllib.parse import quote, urlencode

from .common import (FakeTransport, GapError, GapTransport, require_id,
                     require_text, response_id)

__all__ = [
    "RADAR_WATCH", "REMAINING_FEATURES",
    "WhatsAppRemainingGapService", "TelegramRemainingGapService",
    "DiscordRemainingGapService",
    "parse_avatar_message", "parse_live_story", "parse_monoforum_chat",
    "parse_passport_data", "parse_voice_chat_event",
    "parse_voice_stage_channel", "parse_message_effect",
    "parse_quest_payload", "parse_clyde_message",
    "PASSPORT_SCOPES", "PASSKEY_CHECKS", "FAMILY_CENTER_CHECKS",
    "FakeTransport",
]

REMAINING_FEATURES: tuple[str, ...] = (
    "wa.passkeys", "wa.avatar", "tg.live_stories",
    "tg.direct_messages_channel", "tg.passport", "tg.voice_chats",
    "dc.voice_stage", "dc.message_effects", "dc.quests_orbs",
    "dc.family_center", "dc.clyde_ai",
)

#: Per-row radar watch + live proof owed.  This is the machine-
#: readable form of "radar/proof owed, named": the catalog remedy
#: repeats it, and a row may only leave ``partial`` when its
#: ``proof_owed`` is actually run and recorded.
RADAR_WATCH: dict[str, dict[str, str]] = {
    "wa.passkeys": {
        "watch": "bridge/app-state exposure of passkey state; "
                 "WhatsApp passkey rollout surfaces",
        "proof_owed": "owner completes native passkey setup on a "
                      "real account; Devon attestation compared "
                      "against app state (never self-verified)"},
    "wa.avatar": {
        "watch": "bridge exposure of avatar/Meta-AI character "
                 "surfaces (avatar_sticker, meta_ai, ai_hub)",
        "proof_owed": "live avatar-sticker/Meta-AI message intake "
                      "shape + persona sticker send on a bridge"},
    "tg.live_stories": {
        "watch": "MTProto layer live-story constructors; Bot API "
                 "live-story fields",
        "proof_owed": "MTProto live-story start/view probe on a "
                      "userbot account; intake shape verification"},
    "tg.direct_messages_channel": {
        "watch": "MTProto monoforum constructors; Bot API channel "
                 "direct-messages fields",
        "proof_owed": "live monoforum intake + reply routing proof "
                      "on a channel with direct messages enabled"},
    "tg.passport": {
        "watch": "Bot API Passport scope/element changes",
        "proof_owed": "owner-gated end-to-end Passport request on "
                      "a real bot + decrypt leg with key custody "
                      "named (no plaintext storage)"},
    "tg.voice_chats": {
        "watch": "MTProto group-call layer; native WebRTC leg "
                 "options (polyglot)",
        "proof_owed": "group-call join/speak/listen on a live "
                      "voice chat via a real WebRTC leg"},
    "dc.voice_stage": {
        "watch": "Discord voice gateway + stage instance API "
                 "changes",
        "proof_owed": "bot-account stage instance + request-to-"
                      "speak proof in a live guild; voice gateway "
                      "join/speak leg"},
    "dc.message_effects": {
        "watch": "Discord message/emoji effect send shape "
                 "(experiment surfaces)",
        "proof_owed": "live effect message intake shape + native "
                      "send shape probe on a bot account"},
    "dc.quests_orbs": {
        "watch": "Discord Quests/Orbs surfaces and any official "
                 "API; reward-claim policy",
        "proof_owed": "owner-reported quest/orbs intake shape "
                      "proof; claims stay owner-surface only"},
    "dc.family_center": {
        "watch": "Discord Family Center guardian surfaces and "
                 "any official API",
        "proof_owed": "owner walks the guidance on a real guardian "
                      "account; no teen-account access, ever"},
    "dc.clyde_ai": {
        "watch": "Clyde/native AI surface availability and "
                 "mention routing",
        "proof_owed": "live Clyde message intake recognition; "
                      "Devon replies stay Devon-labelled"},
}

_SNOWFLAKE = re.compile(r"^\d{5,25}$")
_BOT_USERNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")


def _snowflake(value: Any, name: str) -> str:
    text = require_id(value, name)
    if not _SNOWFLAKE.match(text):
        raise GapError(f"{name} must be a Discord snowflake id")
    return text


def _fingerprint(value: Any) -> str:
    """SHA-256 fingerprint; the raw value is never stored."""
    raw = value if isinstance(value, (bytes, bytearray)) else \
        json.dumps(value, sort_keys=True, default=str).encode()
    return hashlib.sha256(bytes(raw)).hexdigest()


def _checklist(checks: Any, known: tuple[str, ...],
               name: str) -> dict[str, Any]:
    """Validate an attestation checklist against the known keys."""
    if not isinstance(checks, dict) or not checks:
        raise GapError(f"{name} checks must be a non-empty object")
    unknown = sorted(set(checks) - set(known))
    if unknown:
        raise GapError(f"unknown {name} checks: {', '.join(unknown)} "
                       f"(known: {', '.join(known)})")
    done = [k for k in known if checks.get(k) is True]
    missing = [k for k in known if checks.get(k) is not True]
    return {"done": done, "missing": missing,
            "score": round(len(done) / len(known), 3),
            "complete": not missing}


# ------------------------------------------------------------ WhatsApp

#: Recovery-hygiene checks Devon can track for passkey setup.  All
#: are owner-attested; Devon cannot see the native account surface.
PASSKEY_CHECKS: tuple[str, ...] = (
    "passkey_created", "recovery_email_set", "two_step_pin_set",
    "linked_devices_reviewed", "backup_codes_stored",
)

PASSKEY_GUIDANCE: tuple[str, ...] = (
    "Open WhatsApp Settings > Account > Passkeys on the phone "
    "that owns the number (Devon cannot do this step).",
    "Create the passkey and confirm it is stored in your "
    "password manager / platform keychain.",
    "Set a recovery email and a two-step verification PIN.",
    "Review linked devices and remove anything unrecognized.",
    "Store backup/recovery codes offline, then tell Devon so "
    "the hygiene checklist can be attested (attested, not "
    "verified — Devon never sees the native passkey).",
)


def parse_avatar_message(message: dict[str, Any]
                         ) -> Optional[dict[str, Any]]:
    """Recognize avatar / Meta-AI character shapes on a message.

    Shape-tolerant: bridges do not expose a verified avatar verb
    yet, so any of the known key families counts and the result is
    labelled ``shape_unverified``.  A plain message returns None.
    """
    if not isinstance(message, dict):
        return None
    kind = ""
    for key in ("avatar_sticker", "avatarSticker"):
        if message.get(key):
            kind = "avatar_sticker"
            break
    if not kind:
        for key in ("meta_ai", "metaAi", "ai_hub", "aiHub",
                    "ai_character", "aiCharacter"):
            if message.get(key):
                kind = "meta_ai_character"
                break
    if not kind and isinstance(message.get("avatar"), dict) \
            and message["avatar"]:
        kind = "avatar"
    if not kind:
        return None
    return {"kind": kind, "native_avatar": True,
            "shape_unverified": True,
            "message_id": str(message.get("id") or
                              message.get("message_id") or ""),
            "chat_id": str(message.get("chat_id") or
                           message.get("remoteJid") or "")}


class WhatsAppRemainingGapService:
    """Wave-33 WhatsApp rows: passkeys + avatar (guidance/equivalent)."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 clock: Callable[[], float] = time.time) -> None:
        self.transport = transport or FakeTransport()
        self.clock = clock
        self.passkey_attestations: dict[str, dict[str, Any]] = {}
        self.personas: dict[str, dict[str, Any]] = {}
        self.avatar_sightings: list[dict[str, Any]] = []

    def _call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.transport.request(method, payload)

    # ------------------------------------------------------- passkeys
    def passkey_guidance(self, account_label: str) -> dict[str, Any]:
        """Setup guidance for the native passkey surface.

        Devon guides and tracks hygiene; enrollment itself is an
        owner action in the native app, never bridge code.
        """
        label = require_text(account_label, "account_label",
                             max_len=128)
        return {"account": label, "steps": list(PASSKEY_GUIDANCE),
                "checks": list(PASSKEY_CHECKS),
                "native_passkey_enrolled": False, "verified": False,
                "radar": RADAR_WATCH["wa.passkeys"]}

    def send_passkey_guidance(self, chat_id: Any,
                              account_label: str) -> dict[str, Any]:
        """Guidance text rides the real bridge ``send`` verb."""
        guide = self.passkey_guidance(account_label)
        text = ("Devon guidance (not WhatsApp native): passkey "
                f"setup for {guide['account']}\n" +
                "\n".join(f"{i}. {s}" for i, s in
                          enumerate(guide["steps"], 1)))
        resp = self._call("wa.send_text", {
            "chat_id": require_id(chat_id, "chat_id"), "text": text})
        return {"ok": True, "message_id": response_id(resp),
                "native_passkey_enrolled": False, "verified": False}

    def record_passkey_attestation(self, account_label: str, *,
                                   attested_by: str,
                                   checks: dict[str, Any]
                                   ) -> dict[str, Any]:
        """Owner-attested recovery hygiene.  Never ``verified``:
        Devon has no route to the native passkey state."""
        label = require_text(account_label, "account_label",
                             max_len=128)
        who = require_text(attested_by, "attested_by", max_len=128)
        result = _checklist(checks, PASSKEY_CHECKS, "passkey")
        record = {"account": label, "attested_by": who,
                  "at": self.clock(), **result,
                  "status": "attested_unverified",
                  "native_passkey_enrolled": False,
                  "verified": False}
        self.passkey_attestations[label] = record
        return dict(record)

    def enroll_passkey(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "passkey enrollment is a native account-surface action "
            "on the owner's phone; Devon guides and attests hygiene "
            "only — refusing to fake enrollment")

    # --------------------------------------------------------- avatar
    def register_persona(self, name: str, *, description: str = "",
                         traits: Optional[list[str]] = None,
                         stickers: Optional[dict[str, str]] = None
                         ) -> dict[str, Any]:
        """Devon persona card — the labelled avatar equivalent."""
        key = require_text(name, "persona name", max_len=64)
        checked_stickers = {}
        for emotion, path in (stickers or {}).items():
            checked_stickers[require_text(emotion, "emotion",
                                          max_len=32)] = \
                require_text(path, "sticker path", max_len=512)
        card = {"name": key,
                "description": str(description or "")[:512],
                "traits": [require_text(t, "trait", max_len=64)
                           for t in (traits or [])][:16],
                "stickers": checked_stickers,
                "native_avatar": False,
                "native_ai_character": False,
                "label": "Devon persona surface, not a Meta avatar"}
        self.personas[key] = card
        return dict(card)

    def record_avatar_message(self, message: dict[str, Any]
                              ) -> Optional[dict[str, Any]]:
        parsed = parse_avatar_message(message)
        if parsed is None:
            return None
        self.avatar_sightings.append(parsed)
        return parsed

    def send_avatar_sticker(self, chat_id: Any, persona: str, *,
                            emotion: str) -> dict[str, Any]:
        """Persona sticker over the bridges' real ``send_media``."""
        card = self.personas.get(persona)
        if card is None:
            raise GapError(f"unknown persona {persona!r}; register "
                           "the Devon persona card first")
        path = card["stickers"].get(emotion)
        if not path:
            raise GapError(f"persona {persona!r} has no sticker "
                           f"for emotion {emotion!r}")
        resp = self._call("wa.send_media", {
            "chat_id": require_id(chat_id, "chat_id"), "path": path,
            "media_kind": "sticker", "persona": persona,
            "emotion": emotion})
        return {"ok": True, "message_id": response_id(resp),
                "persona": persona, "emotion": emotion,
                "native_avatar": False,
                "label": "Devon persona sticker, not a Meta avatar "
                         "sticker"}

    def create_native_avatar(self, *args: Any,
                             **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "Meta avatar / AI-character creation has no bridge "
            "route; the Devon persona surface is the equivalent "
            "until radar finds one — refusing to fake native")

    def snapshot(self) -> dict[str, Any]:
        return {"passkey_attestations":
                dict(self.passkey_attestations),
                "personas": dict(self.personas),
                "avatar_sightings": list(self.avatar_sightings),
                "radar": {k: RADAR_WATCH[k]
                          for k in ("wa.passkeys", "wa.avatar")}}


# ------------------------------------------------------------ Telegram

def parse_live_story(payload: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Recognize a live-story shape; a normal story returns None.

    The MTProto live-story constructors are not probed yet, so
    recognition is shape-tolerant and labelled unverified.
    """
    if not isinstance(payload, dict):
        return None
    story = payload.get("story") if isinstance(
        payload.get("story"), dict) else payload
    live = None
    for key in ("live_story", "liveStory", "story_live"):
        if isinstance(story.get(key), dict):
            live = story[key]
            break
    if live is None and story.get("is_live") is True:
        live = {}
    if live is None and isinstance(story.get("live"), dict):
        live = story["live"]
    if live is None:
        return None
    return {"story_id": str(story.get("id") or ""),
            "chat_id": str(story.get("chat_id") or
                           (story.get("chat") or {}).get("id") or ""),
            "viewers": live.get("viewers"),
            "native_live_story": True, "shape_unverified": True}


def parse_monoforum_chat(chat: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Recognize a direct-messages channel (monoforum) chat shape."""
    if not isinstance(chat, dict):
        return None
    flags = ("monoforum", "is_monoforum", "direct_messages",
             "is_direct_messages_channel", "has_direct_messages")
    if not any(chat.get(f) for f in flags) \
            and chat.get("type") != "monoforum":
        return None
    return {"chat_id": str(chat.get("id") or ""),
            "title": str(chat.get("title") or ""),
            "type": str(chat.get("type") or "monoforum"),
            "native_direct_messages_channel": True,
            "shape_unverified": True}


#: Telegram Passport element/scope types (Bot API passport docs).
PASSPORT_SCOPES: frozenset[str] = frozenset({
    "personal_details", "passport", "driver_license",
    "identity_card", "internal_passport", "address", "utility_bill",
    "bank_statement", "rental_agreement", "passport_registration",
    "temporary_registration", "phone_number", "email",
})


def parse_passport_data(message: dict[str, Any]
                        ) -> Optional[dict[str, Any]]:
    """Recognize ``passport_data`` intake without storing secrets.

    Only element types and a SHA-256 fingerprint of the encrypted
    credentials are kept; the encrypted blob itself is never
    retained by this department.
    """
    if not isinstance(message, dict):
        return None
    data = message.get("passport_data")
    if not isinstance(data, dict) or not data:
        return None
    elements = data.get("data") or []
    types = [str(e.get("type") or "") for e in elements
             if isinstance(e, dict)]
    credentials = data.get("credentials") or {}
    return {"element_types": types,
            "credentials_fingerprint": _fingerprint(credentials),
            "from_id": str((message.get("from") or {}).get("id")
                           or ""),
            "native_passport": True, "decrypted": False,
            "plaintext_stored": False}


_VOICE_CHAT_FIELDS = {
    "video_chat_scheduled": "scheduled",
    "video_chat_started": "started",
    "video_chat_ended": "ended",
    "video_chat_participants_invited": "participants_invited",
}


def parse_voice_chat_event(message: dict[str, Any]
                           ) -> Optional[dict[str, Any]]:
    """Recognize Bot API video/voice-chat service messages."""
    if not isinstance(message, dict):
        return None
    for field_name, kind in _VOICE_CHAT_FIELDS.items():
        value = message.get(field_name)
        if isinstance(value, dict):
            return {"kind": kind,
                    "chat_id": str((message.get("chat") or {})
                                   .get("id") or ""),
                    "start_date": value.get("start_date"),
                    "duration": value.get("duration"),
                    "users": [str(u.get("id") or "") for u in
                              value.get("users") or []
                              if isinstance(u, dict)],
                    "native_voice_chat": True}
    return None


class TelegramRemainingGapService:
    """Wave-33 Telegram rows over the Bot API transport seam."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 bot_username: str = "",
                 passport_enabled: bool = False,
                 clock: Callable[[], float] = time.time) -> None:
        self.transport = transport or FakeTransport()
        self.bot_username = bot_username.lstrip("@")
        if self.bot_username and not _BOT_USERNAME.match(
                self.bot_username):
            raise GapError(f"invalid bot username {bot_username!r}")
        # Identity-document intake is owner-gated and off by
        # default; enabling it also needs the decrypt leg + key
        # custody named first (see decrypt_passport_data).
        self.passport_enabled = passport_enabled
        self.clock = clock
        self.live_sessions: dict[str, dict[str, Any]] = {}
        self.live_story_sightings: list[dict[str, Any]] = []
        self.direct_messages: dict[str, dict[str, Any]] = {}
        self.passport_intake: list[dict[str, Any]] = []
        self.voice_chat_sessions: dict[str, dict[str, Any]] = {}
        self.audio_room_bindings: dict[str, str] = {}
        self._seq = 0

    def _call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.transport.request(method, payload)

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq}"

    # --------------------------------------------------- live stories
    def record_live_story(self, payload: dict[str, Any]
                          ) -> Optional[dict[str, Any]]:
        parsed = parse_live_story(payload)
        if parsed is None:
            return None
        self.live_story_sightings.append(parsed)
        return parsed

    def start_native_live_story(self, *args: Any,
                                **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "native live stories need the MTProto live-story "
            "constructors, not yet probed (radar watch); refusing "
            "to fake a native live story — use the labelled Devon "
            "live session instead")

    def announce_live_session(self, chat_id: Any, *, title: str,
                              join_hint: str = "") -> dict[str, Any]:
        """Devon live-session equivalent, announced via Bot API."""
        title = require_text(title, "title", max_len=128)
        session_id = self._next_id("live")
        text = f"🔴 Live now (Devon session, not a Telegram live " \
               f"story): {title}"
        if join_hint:
            text += f"\n{require_text(join_hint, 'join_hint', max_len=256)}"
        resp = self._call("sendMessage", {
            "chat_id": require_id(chat_id, "chat_id"), "text": text})
        session = {"session_id": session_id, "title": title,
                   "chat_id": require_id(chat_id, "chat_id"),
                   "started_at": self.clock(), "ended_at": None,
                   "message_id": response_id(resp),
                   "native_live_story": False}
        self.live_sessions[session_id] = session
        return dict(session)

    def end_live_session(self, session_id: str) -> dict[str, Any]:
        session = self.live_sessions.get(session_id)
        if session is None:
            raise GapError(f"unknown live session {session_id!r}")
        if session["ended_at"] is not None:
            raise GapError(f"live session {session_id!r} already ended")
        session["ended_at"] = self.clock()
        resp = self._call("sendMessage", {
            "chat_id": session["chat_id"],
            "text": f"Live session ended: {session['title']} "
                    "(Devon session)"})
        return {**session, "end_message_id": response_id(resp)}

    # ------------------------------------------- direct-messages chan.
    def record_direct_message(self, *, channel_id: Any, sender: str,
                              text: str) -> dict[str, Any]:
        """Monoforum intake into the Devon triage queue."""
        msg_id = self._next_id("dm")
        record = {"id": msg_id,
                  "channel_id": require_id(channel_id, "channel_id"),
                  "sender": require_text(sender, "sender",
                                         max_len=128),
                  "text": require_text(text, "text", max_len=4096),
                  "state": "new", "assignee": "",
                  "received_at": self.clock(),
                  "native_direct_messages_channel": True,
                  "shape_unverified": True}
        self.direct_messages[msg_id] = record
        return dict(record)

    def triage_direct_message(self, msg_id: str, *, assignee: str = "",
                              state: str = "triaged") -> dict[str, Any]:
        record = self.direct_messages.get(msg_id)
        if record is None:
            raise GapError(f"unknown direct message {msg_id!r}")
        if state not in ("triaged", "closed"):
            raise GapError("triage state must be triaged|closed "
                           "(replied is set by replying)")
        if record["state"] in ("replied", "closed"):
            raise GapError(f"direct message {msg_id!r} is already "
                           f"{record['state']}")
        record["state"] = state
        if assignee:
            record["assignee"] = require_text(assignee, "assignee",
                                              max_len=128)
        return dict(record)

    def reply_direct_message(self, msg_id: str, *,
                             text: str) -> dict[str, Any]:
        """Reply rides Bot API ``sendMessage`` to the monoforum
        chat; live routing proof is still owed (radar watch)."""
        record = self.direct_messages.get(msg_id)
        if record is None:
            raise GapError(f"unknown direct message {msg_id!r}")
        if record["state"] == "closed":
            raise GapError(f"direct message {msg_id!r} is closed")
        resp = self._call("sendMessage", {
            "chat_id": record["channel_id"],
            "text": require_text(text, "text", max_len=4096)})
        record["state"] = "replied"
        return {**record, "reply_message_id": response_id(resp),
                "label": "Bot API reply to monoforum chat; live "
                         "routing proof owed"}

    def direct_message_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for record in self.direct_messages.values():
            counts[record["state"]] = counts.get(record["state"],
                                                 0) + 1
        return counts

    # -------------------------------------------------------- passport
    def build_passport_request(self, *, bot_id: Any,
                               scopes: list[Any], public_key: str,
                               nonce: str) -> dict[str, Any]:
        """Validate scopes + build the Passport authorization link.

        Owner-gated: refuses unless ``passport_enabled``.  The
        public key rides the link (it is public); only its
        fingerprint is kept in the returned record.
        """
        if not self.passport_enabled:
            raise GapError(
                "Telegram Passport intake is owner-gated and off; "
                "enable it only with encrypted-data handling and "
                "key custody named first")
        if not scopes:
            raise GapError("passport request needs at least one scope")
        checked: list[Any] = []
        seen: set[str] = set()
        for scope in scopes:
            if isinstance(scope, dict):
                name = str(scope.get("type") or "")
                entry: Any = {"type": name}
                for flag in ("selfie", "translation", "native_names"):
                    if scope.get(flag):
                        entry[flag] = True
            else:
                name, entry = str(scope), str(scope)
            if name not in PASSPORT_SCOPES:
                raise GapError(f"unknown passport scope {name!r} "
                               f"(known: {sorted(PASSPORT_SCOPES)})")
            if name in seen:
                raise GapError(f"duplicate passport scope {name!r}")
            seen.add(name)
            checked.append(entry)
        key = require_text(public_key, "public_key", max_len=8192)
        nonce = require_text(nonce, "nonce", max_len=256)
        params = urlencode({
            "bot_id": require_id(bot_id, "bot_id"),
            "scope": json.dumps({"v": 1, "data": checked}),
            "public_key": key, "nonce": nonce})
        return {"url": f"tg://passport?{params}",
                "scopes": sorted(seen),
                "public_key_fingerprint": _fingerprint(key),
                "native_passport": True,
                "label": "authorization link shape; live proof owed"}

    def record_passport_data(self, message: dict[str, Any]
                             ) -> Optional[dict[str, Any]]:
        parsed = parse_passport_data(message)
        if parsed is None:
            return None
        if not self.passport_enabled:
            raise GapError(
                "passport_data arrived while Passport intake is "
                "owner-gated off; refusing to retain identity-"
                "document material")
        record = {**parsed, "received_at": self.clock()}
        self.passport_intake.append(record)
        return dict(record)

    def decrypt_passport_data(self, *args: Any,
                              **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "Passport decryption leg is owed: it needs the bot's "
            "RSA private key under named custody plus the AES "
            "credential unwrap, and plaintext must never be stored "
            "— refusing to improvise identity-document crypto")

    # ----------------------------------------------------- voice chats
    def record_voice_chat_event(self, message: dict[str, Any]
                                ) -> Optional[dict[str, Any]]:
        parsed = parse_voice_chat_event(message)
        if parsed is None:
            return None
        chat_id = parsed["chat_id"]
        session = self.voice_chat_sessions.setdefault(chat_id, {
            "chat_id": chat_id, "state": "idle", "events": [],
            "native_voice_chat": True, "devon_joined": False})
        session["events"].append(parsed)
        session["state"] = {"scheduled": "scheduled",
                            "started": "live", "ended": "ended",
                            "participants_invited": session["state"]
                            }[parsed["kind"]]
        return {**parsed, "session_state": session["state"],
                "devon_joined": False}

    def group_call_plan(self, chat_id: Any, *, title: str = ""
                        ) -> dict[str, Any]:
        """MTProto group-call constructor plan (plan only)."""
        return {"chat_id": require_id(chat_id, "chat_id"),
                "title": str(title or "")[:128],
                "constructors": ["phone.createGroupCall",
                                 "phone.joinGroupCall",
                                 "phone.leaveGroupCall",
                                 "phone.discardGroupCall"],
                "plan_only": True, "native_voice_chat": False,
                "owed": "native WebRTC media leg (polyglot "
                        "candidate); constructors named, not sent"}

    def join_voice_chat(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "joining/speaking in a Telegram voice chat needs the "
            "MTProto group-call + WebRTC media leg, which is owed; "
            "refusing to fake presence — Devon audio rooms are "
            "the interim equivalent")

    def bind_audio_room(self, chat_id: Any, *,
                        room_id: str) -> dict[str, Any]:
        """Bind the labelled Devon audio-room equivalent."""
        chat = require_id(chat_id, "chat_id")
        room = require_text(room_id, "room_id", max_len=128)
        self.audio_room_bindings[chat] = room
        return {"chat_id": chat, "audio_room_id": room,
                "native_voice_chat": False,
                "label": "Devon audio room, not a Telegram voice chat"}

    def snapshot(self) -> dict[str, Any]:
        return {"live_sessions": dict(self.live_sessions),
                "live_story_sightings":
                    list(self.live_story_sightings),
                "direct_messages": dict(self.direct_messages),
                "passport_enabled": self.passport_enabled,
                "passport_intake": list(self.passport_intake),
                "voice_chat_sessions":
                    dict(self.voice_chat_sessions),
                "audio_room_bindings":
                    dict(self.audio_room_bindings),
                "radar": {k: RADAR_WATCH[k] for k in (
                    "tg.live_stories", "tg.direct_messages_channel",
                    "tg.passport", "tg.voice_chats")}}


# ------------------------------------------------------------- Discord

_CHANNEL_KINDS = {2: "voice", 13: "stage"}


def parse_voice_stage_channel(channel: dict[str, Any]
                              ) -> Optional[dict[str, Any]]:
    """Recognize voice (type 2) / stage (type 13) channels."""
    if not isinstance(channel, dict):
        return None
    kind = _CHANNEL_KINDS.get(channel.get("type"))
    if kind is None:
        return None
    return {"channel_id": str(channel.get("id") or ""),
            "guild_id": str(channel.get("guild_id") or ""),
            "name": str(channel.get("name") or ""), "kind": kind,
            "bitrate": channel.get("bitrate"),
            "user_limit": channel.get("user_limit"),
            "native_voice_stage": True}


def parse_message_effect(message: dict[str, Any]
                         ) -> Optional[dict[str, Any]]:
    """Recognize a message/emoji effect shape on a message.

    The native send shape is unprobed (radar watch), so
    recognition is shape-tolerant and labelled unverified; a
    plain message returns None and is never upgraded.
    """
    if not isinstance(message, dict):
        return None
    effect = None
    for key in ("message_effect", "emoji_effect", "effect"):
        if isinstance(message.get(key), dict) and message[key]:
            effect = message[key]
            break
    if effect is None and isinstance(message.get("effects"), list) \
            and message["effects"]:
        effect = {"effects": message["effects"]}
    if effect is None:
        return None
    return {"message_id": str(message.get("id") or ""),
            "channel_id": str(message.get("channel_id") or ""),
            "effect": effect, "native_message_effect": True,
            "shape_unverified": True}


def parse_quest_payload(payload: dict[str, Any]
                        ) -> Optional[dict[str, Any]]:
    """Recognize an owner-provided Discord quest/orbs payload."""
    if not isinstance(payload, dict):
        return None
    quest = payload.get("quest") or payload.get("discord_quest")
    orbs = payload.get("orbs")
    if not isinstance(quest, dict) and orbs is None:
        return None
    quest = quest if isinstance(quest, dict) else {}
    return {"quest_id": str(quest.get("id") or ""),
            "quest_name": str(quest.get("name") or
                              quest.get("title") or ""),
            "progress": quest.get("progress"),
            "completed": bool(quest.get("completed")),
            "orbs": orbs, "native_quests_orbs": True,
            "shape_unverified": True}


#: Family Center guardian checks Devon can track as guidance.
#: All owner-attested; Devon never accesses the teen's account.
FAMILY_CENTER_CHECKS: tuple[str, ...] = (
    "guardian_linked", "activity_summary_reviewed",
    "privacy_settings_reviewed", "dm_safety_settings_reviewed",
    "report_block_known",
)

FAMILY_CENTER_GUIDANCE: tuple[str, ...] = (
    "Link the guardian account in Discord Family Center from "
    "the guardian's own app (Devon cannot do this step).",
    "Review the activity summary together; it shows who the "
    "teen added/messaged, not message content.",
    "Review privacy + DM safety settings on the teen account "
    "with the teen present.",
    "Make sure the teen knows report/block and how to reach a "
    "trusted adult; Devon guidance never reads teen messages.",
)


def parse_clyde_message(message: dict[str, Any]
                        ) -> Optional[dict[str, Any]]:
    """Recognize a Clyde (native AI) authored message.

    Name/flag-based only — no Clyde user id is invented here.
    """
    if not isinstance(message, dict):
        return None
    author = message.get("author") or {}
    if not isinstance(author, dict):
        author = {}
    is_clyde = bool(message.get("clyde")) or \
        str(author.get("username") or "").lower() == "clyde"
    if not is_clyde:
        return None
    return {"message_id": str(message.get("id") or ""),
            "channel_id": str(message.get("channel_id") or ""),
            "author_id": str(author.get("id") or ""),
            "native_clyde": True, "shape_unverified": True}


class DiscordRemainingGapService:
    """Wave-33 Discord rows over the bot-route transport seam."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 application_id: str = "", bot_token_ref: str = "",
                 clock: Callable[[], float] = time.time) -> None:
        self.transport = transport or FakeTransport()
        self.application_id = application_id
        # Reference only (secret-store name); never a token value.
        self.bot_token_ref = bot_token_ref
        self.clock = clock
        self.message_effect_sightings: list[dict[str, Any]] = []
        self.quest_records: list[dict[str, Any]] = []
        self.orbs_balances: dict[str, list[dict[str, Any]]] = {}
        self.family_center_attestations: dict[str, dict[str, Any]] = {}
        self.clyde_sightings: list[dict[str, Any]] = []

    def _call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.transport.request(method, payload)

    # ---------------------------------------------------- voice/stage
    def create_stage_instance(self, channel_id: Any, *, topic: str,
                              privacy_level: int = 2
                              ) -> dict[str, Any]:
        """Stage instance create (real REST shape; bot proof owed).

        ``privacy_level``: 1 = public, 2 = guild-only.
        """
        channel = _snowflake(channel_id, "channel_id")
        if privacy_level not in (1, 2):
            raise GapError("privacy_level must be 1 (public) or "
                           "2 (guild-only)")
        resp = self._call("POST /stage-instances", {
            "channel_id": channel,
            "topic": require_text(topic, "topic", max_len=120),
            "privacy_level": privacy_level})
        return {"ok": True, "channel_id": channel,
                "stage_instance_id": response_id(resp),
                "native_voice_stage": True,
                "label": "stage instance REST shape; live guild "
                         "proof owed"}

    def get_stage_instance(self, channel_id: Any) -> dict[str, Any]:
        channel = _snowflake(channel_id, "channel_id")
        return self._call(f"GET /stage-instances/{channel}", {})

    def modify_stage_instance(self, channel_id: Any, *, topic: str,
                              privacy_level: Optional[int] = None
                              ) -> dict[str, Any]:
        channel = _snowflake(channel_id, "channel_id")
        body: dict[str, Any] = {
            "topic": require_text(topic, "topic", max_len=120)}
        if privacy_level is not None:
            if privacy_level not in (1, 2):
                raise GapError("privacy_level must be 1 or 2")
            body["privacy_level"] = privacy_level
        resp = self._call(f"PATCH /stage-instances/{channel}", body)
        return {"ok": True, "channel_id": channel,
                "stage_instance_id": response_id(resp)}

    def delete_stage_instance(self, channel_id: Any) -> dict[str, Any]:
        channel = _snowflake(channel_id, "channel_id")
        self._call(f"DELETE /stage-instances/{channel}", {})
        return {"ok": True, "channel_id": channel, "deleted": True}

    def request_to_speak(self, guild_id: Any, channel_id: Any, *,
                         withdraw: bool = False) -> dict[str, Any]:
        """Stage request-to-speak via own voice-state PATCH."""
        guild = _snowflake(guild_id, "guild_id")
        channel = _snowflake(channel_id, "channel_id")
        body = {"channel_id": channel,
                "request_to_speak_timestamp":
                    None if withdraw else
                    time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                  time.gmtime(self.clock()))}
        self._call(f"PATCH /guilds/{guild}/voice-states/@me", body)
        return {"ok": True, "guild_id": guild, "channel_id": channel,
                "requesting_to_speak": not withdraw,
                "native_voice_stage": True,
                "label": "voice-state REST shape; live stage proof "
                         "owed (speaking needs the voice gateway)"}

    def set_voice_suppress(self, guild_id: Any, user_id: Any, *,
                           suppress: bool,
                           channel_id: Any = None) -> dict[str, Any]:
        """Moderator suppress/unsuppress a stage speaker (REST)."""
        guild = _snowflake(guild_id, "guild_id")
        user = _snowflake(user_id, "user_id")
        body: dict[str, Any] = {"suppress": bool(suppress)}
        if channel_id is not None:
            body["channel_id"] = _snowflake(channel_id, "channel_id")
        self._call(f"PATCH /guilds/{guild}/voice-states/{user}", body)
        return {"ok": True, "guild_id": guild, "user_id": user,
                "suppress": bool(suppress)}

    def voice_join_payload(self, guild_id: Any, channel_id: Any, *,
                           self_mute: bool = False,
                           self_deaf: bool = False) -> dict[str, Any]:
        """Gateway voice-state-update (op 4) payload plan."""
        return {"op": 4, "d": {
                    "guild_id": _snowflake(guild_id, "guild_id"),
                    "channel_id": _snowflake(channel_id,
                                             "channel_id"),
                    "self_mute": bool(self_mute),
                    "self_deaf": bool(self_deaf)},
                "plan_only": True, "joined": False,
                "owed": "voice gateway + UDP media leg; payload "
                        "named, not sent"}

    def join_voice_channel(self, *args: Any,
                           **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "joining/speaking in a Discord voice/stage channel "
            "needs the voice gateway + media leg, which is owed; "
            "refusing to fake presence — stage instances and "
            "request-to-speak ride REST, audio does not")

    # ------------------------------------------------- message effects
    def record_message_effect(self, message: dict[str, Any]
                              ) -> Optional[dict[str, Any]]:
        parsed = parse_message_effect(message)
        if parsed is None:
            return None
        self.message_effect_sightings.append(parsed)
        return parsed

    def send_native_message_effect(self, *args: Any,
                                   **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "native Discord message-effect send shape is unprobed "
            "(radar watch); refusing to invent it — the labelled "
            "equivalent is a normal reaction")

    def send_effect_equivalent(self, channel_id: Any, message_id: Any,
                               *, emoji: str) -> dict[str, Any]:
        """Normal reaction as the labelled effect equivalent."""
        channel = _snowflake(channel_id, "channel_id")
        message = _snowflake(message_id, "message_id")
        emoji = require_text(emoji, "emoji", max_len=64)
        self._call(
            f"PUT /channels/{channel}/messages/{message}/reactions/"
            f"{quote(emoji, safe='')}/@me", {})
        return {"ok": True, "channel_id": channel,
                "message_id": message, "emoji": emoji,
                "native_message_effect": False,
                "label": "Devon reaction equivalent, not a native "
                         "message effect"}

    # --------------------------------------------------- quests / orbs
    def record_quest_payload(self, payload: dict[str, Any], *,
                             reported_by: str
                             ) -> Optional[dict[str, Any]]:
        """Owner-reported quest sighting; Devon never claims."""
        parsed = parse_quest_payload(payload)
        if parsed is None:
            return None
        record = {**parsed,
                  "reported_by": require_text(reported_by,
                                              "reported_by",
                                              max_len=128),
                  "at": self.clock(), "source": "owner_reported",
                  "claimed_by_devon": False}
        self.quest_records.append(record)
        return dict(record)

    def record_orbs_balance(self, user_id: Any, *, balance: int,
                            reported_by: str) -> dict[str, Any]:
        """Owner-reported Orbs balance snapshot (integer only)."""
        user = _snowflake(user_id, "user_id")
        if isinstance(balance, bool) or not isinstance(balance, int) \
                or balance < 0:
            raise GapError("orbs balance must be a non-negative "
                           "integer (owner-reported)")
        history = self.orbs_balances.setdefault(user, [])
        previous = history[-1]["balance"] if history else None
        record = {"user_id": user, "balance": balance,
                  "delta": (balance - previous
                            if previous is not None else None),
                  "reported_by": require_text(reported_by,
                                              "reported_by",
                                              max_len=128),
                  "at": self.clock(), "source": "owner_reported",
                  "moved_by_devon": False}
        history.append(record)
        return dict(record)

    def claim_quest_reward(self, *args: Any,
                           **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "Discord Quest/Orbs reward claims are an owner-surface "
            "action; Devon does not automate claims — it tracks "
            "owner-reported progress/balances only")

    # --------------------------------------------------- family center
    def family_center_guidance(self, guardian_label: str
                               ) -> dict[str, Any]:
        label = require_text(guardian_label, "guardian_label",
                             max_len=128)
        return {"guardian": label,
                "steps": list(FAMILY_CENTER_GUIDANCE),
                "checks": list(FAMILY_CENTER_CHECKS),
                "native_family_center": False, "verified": False,
                "radar": RADAR_WATCH["dc.family_center"]}

    def record_family_center_attestation(
            self, guardian_label: str, *, attested_by: str,
            checks: dict[str, Any]) -> dict[str, Any]:
        label = require_text(guardian_label, "guardian_label",
                             max_len=128)
        result = _checklist(checks, FAMILY_CENTER_CHECKS,
                            "family_center")
        record = {"guardian": label,
                  "attested_by": require_text(attested_by,
                                              "attested_by",
                                              max_len=128),
                  "at": self.clock(), **result,
                  "status": "attested_unverified",
                  "native_family_center": False, "verified": False,
                  "teen_content_stored": False}
        self.family_center_attestations[label] = record
        return dict(record)

    def read_teen_account(self, *args: Any,
                          **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "Family Center is a guardian guidance surface; Devon "
            "never accesses or reads a teen's account/messages")

    # ------------------------------------------------------------ clyde
    def record_clyde_message(self, message: dict[str, Any]
                             ) -> Optional[dict[str, Any]]:
        parsed = parse_clyde_message(message)
        if parsed is None:
            return None
        self.clyde_sightings.append(parsed)
        return parsed

    def route_ai_mention(self, *, text: str) -> dict[str, Any]:
        """Route an AI mention to Devon, labelled as Devon."""
        return {"text": require_text(text, "text", max_len=4096),
                "surface": "devon", "native_clyde": False,
                "impersonation": False,
                "label": "Devon is the AI surface here, not Clyde"}

    def send_as_clyde(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise GapError(
            "Devon never sends as Clyde or impersonates the "
            "native AI surface; replies are Devon-labelled")

    def send_devon_reply(self, channel_id: Any, *,
                         text: str) -> dict[str, Any]:
        channel = _snowflake(channel_id, "channel_id")
        resp = self._call(f"POST /channels/{channel}/messages", {
            "content": require_text(text, "text", max_len=2000)})
        return {"ok": True, "channel_id": channel,
                "message_id": response_id(resp), "surface": "devon",
                "native_clyde": False}

    def snapshot(self) -> dict[str, Any]:
        return {"message_effect_sightings":
                    list(self.message_effect_sightings),
                "quest_records": list(self.quest_records),
                "orbs_balances": {k: list(v) for k, v in
                                  self.orbs_balances.items()},
                "family_center_attestations":
                    dict(self.family_center_attestations),
                "clyde_sightings": list(self.clyde_sightings),
                "radar": {k: RADAR_WATCH[k] for k in (
                    "dc.voice_stage", "dc.message_effects",
                    "dc.quests_orbs", "dc.family_center",
                    "dc.clyde_ai")}}
