"""Wave-35 top partial -> implemented department.

Audit rule (the honest cell): a parity row is promoted to
``implemented`` only when the *native* feature is code-complete on
both legs that exist for it -- send/act AND receive/parse (or the
full create/read/update/delete lifecycle) -- in the platform's own
wire shape, wired over the transport-seams pool (fake default,
injected live legs), with validation refusing malformed shapes
before any transport traffic.  ``implemented`` in the catalog has
always meant "code path exists" (see
``tech_radar/platform_parity.py``); live proof stays named in the
remedy column, exactly as for the other implemented rows.

Rows that stay ``partial`` by this rule, however complete the Devon
side is: labelled equivalents (``wa.chat_lock``, ``wa.voice_speed``
viewer-side speed, ``tg.ai_editor``), recognition-only rows
(``tg.fact_check``), guidance/attestation rows (``wa.passkeys``,
``dc.family_center``), and rows whose native leg needs a media/
gateway/account surface code cannot complete (voice join, native
message-effect send, Passport decrypt).

The ten promoted here (WA 2 / TG 4 / DC 4):

* ``wa.status_voice``    -- explicit voice-status send + recognition
* ``wa.invite_links``    -- fetch / revoke-reissue / join lifecycle
* ``tg.dice``            -- sendDice + value read-back/range check
* ``tg.spoiler``         -- spoiler text entity + media has_spoiler
* ``tg.mini_apps``       -- web_app buttons/menu + initData HMAC
* ``tg.webhook_polling`` -- webhook leg beside polling, secret verify
* ``dc.embeds``          -- embed builder (platform limits) + send/parse
* ``dc.polls``           -- create / expire / voters / results parse
* ``dc.threads``         -- create / archive / lock / join / list
* ``dc.voice_messages``  -- voice-message send (waveform) + recognition

Nothing here opens a socket or holds a credential value: bot tokens
enter only as HMAC keys for verification and are never stored or
recorded (the fake transport redacts secret-shaped keys besides).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import parse_qsl, urlparse

from .common import (FakeTransport, GapError, GapTransport, require_id,
                     require_text, response_id)

__all__ = [
    "PROMOTED_FEATURES", "WhatsAppTopService", "TelegramTopService",
    "DiscordTopService", "parse_voice_status", "parse_invite_code",
    "invite_link", "DICE_VALUES", "parse_dice", "spoiler_entities",
    "parse_spoiler_spans", "verify_webapp_init_data", "Embed",
    "parse_embed", "parse_poll", "parse_thread", "parse_voice_message",
    "FakeTransport",
]

#: feature_id -> live proof still owed (catalog remedy / GAP_WIRING).
PROMOTED_FEATURES: dict[str, str] = {
    "wa.status_voice": "voice status_send render proof on both bridges",
    "wa.invite_links": "group_info/revoke/join proof on both bridges",
    "tg.dice": "sendDice live value read-back on the bot route",
    "tg.spoiler": "spoiler entity + has_spoiler render proof",
    "tg.mini_apps": "web_app button + initData round-trip from a "
                    "hosted Devon page",
    "tg.webhook_polling": "webhook delivery against a hosted endpoint "
                          "(secret header + drop-pending)",
    "dc.embeds": "embed send/render proof on the bot route",
    "dc.polls": "poll create/vote/expire proof in a live guild",
    "dc.threads": "thread create/archive/lock proof in a live guild",
    "dc.voice_messages": "voice-message send/playback proof on the "
                         "bot route",
}


def _https_url(value: Any, name: str) -> str:
    url = require_text(value, name, max_len=2048)
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise GapError(f"{name} must be an https URL")
    return url


def _result(resp: Any) -> dict[str, Any]:
    if isinstance(resp, dict):
        inner = resp.get("result")
        if isinstance(inner, dict):
            return inner
        return resp
    return {}


# ================================================================ WhatsApp

MAX_VOICE_STATUS_S = 60.0        # WhatsApp voice-status ceiling (1 min)
_INVITE_CODE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_GROUP_JID = re.compile(r"^[\d-]+@g\.us$")


def parse_invite_code(link_or_code: Any) -> str:
    """Normalize a chat.whatsapp.com link / bare code to the code."""
    raw = require_text(link_or_code, "invite link", max_len=512)
    code = raw.split("chat.whatsapp.com/")[-1] \
        if "chat.whatsapp.com/" in raw else raw
    code = code.strip().strip("/").split("/")[0].split("?")[0].strip()
    if not _INVITE_CODE.match(code):
        raise GapError(f"malformed WhatsApp invite code {code!r}")
    return code


def invite_link(code: str) -> str:
    return f"https://chat.whatsapp.com/{parse_invite_code(code)}"


def parse_voice_status(message: Any) -> Optional[dict[str, Any]]:
    """Recognize an inbound voice status; plain audio returns None.

    Shape-tolerant over bridge payloads: status broadcast JID plus an
    ``audioMessage`` with ``ptt`` set.  A non-ptt audio status (music
    share) or a voice note in a normal chat is never upgraded.
    """
    if not isinstance(message, dict):
        return None
    key = message.get("key") or {}
    chat = str(message.get("chat_id") or message.get("remoteJid")
               or key.get("remoteJid") or "")
    if chat != "status@broadcast":
        return None
    body = message.get("message") or message
    audio = body.get("audioMessage") or body.get("audio_message") or {}
    if not isinstance(audio, dict) or not audio.get("ptt"):
        return None
    return {"kind": "voice_status", "chat_id": chat,
            "message_id": str(message.get("id") or key.get("id") or ""),
            "author": str(message.get("author")
                          or key.get("participant") or ""),
            "duration_s": audio.get("seconds") or audio.get("duration"),
            "mimetype": audio.get("mimetype") or ""}


class WhatsAppTopService:
    """wa.status_voice + wa.invite_links over the bridge seam."""

    def __init__(self, transport: Optional[GapTransport] = None) -> None:
        self.transport = transport or FakeTransport()
        self.voice_statuses_sent = 0

    # ------------------------------------------------------ voice status
    def send_voice_status(self, path: str, *, duration_s: float,
                          audience: Optional[list[str]] = None,
                          caption: str = "") -> dict[str, Any]:
        """Post a voice status via the bridges' real ``status_send``.

        Explicit entry the catalog remedy asked for: media_kind/ptt
        ride the command so a bridge never has to guess audio-as-voice
        from the file extension.
        """
        path = require_text(path, "path", max_len=1024)
        try:
            duration = float(duration_s)
        except (TypeError, ValueError):
            raise GapError("duration_s must be a number") from None
        if not 0 < duration <= MAX_VOICE_STATUS_S:
            raise GapError(
                f"voice status duration must be 1.."
                f"{MAX_VOICE_STATUS_S:g}s (WhatsApp ceiling)")
        aud = [require_text(a, "audience jid", max_len=128)
               for a in (audience or [])]
        resp = self.transport.request("wa.status_send", {
            "chat_id": "status@broadcast", "path": path,
            "caption": caption, "media_kind": "voice", "ptt": True,
            "duration_s": duration, "audience": aud})
        self.voice_statuses_sent += 1
        return {"ok": True, "message_id": response_id(resp),
                "kind": "voice_status", "duration_s": duration,
                "audience": aud}

    # ------------------------------------------------------ invite links
    @staticmethod
    def _group_jid(chat_id: str) -> str:
        jid = require_text(chat_id, "chat_id", max_len=128)
        if not _GROUP_JID.match(jid):
            raise GapError(f"invite links need a group JID, got {jid!r}")
        return jid

    @staticmethod
    def _invite_from(resp: Any) -> Optional[str]:
        data = _result(resp)
        for key in ("invite", "invite_link", "invite_code", "code",
                    "link"):
            if data.get(key):
                try:
                    return parse_invite_code(str(data[key]))
                except GapError:
                    continue
        return None

    def fetch_invite_link(self, chat_id: str) -> dict[str, Any]:
        """Current invite link via bridge ``group_info`` (the create/
        fetch leg the catalog named missing).  No link in the reply
        (not permitted / none issued) is reported, never invented."""
        jid = self._group_jid(chat_id)
        resp = self.transport.request("wa.group_info",
                                      {"chat_id": jid})
        code = self._invite_from(resp)
        return {"ok": code is not None, "chat_id": jid, "code": code,
                "link": invite_link(code) if code else None,
                "error": None if code else
                "bridge returned no invite link (permission?)"}

    def revoke_invite_link(self, chat_id: str) -> dict[str, Any]:
        """Revoke + reissue: returns the fresh link the bridge names."""
        jid = self._group_jid(chat_id)
        resp = self.transport.request("wa.group_revoke_invite",
                                      {"chat_id": jid})
        code = self._invite_from(resp)
        return {"ok": code is not None, "chat_id": jid, "code": code,
                "link": invite_link(code) if code else None,
                "revoked": True}

    def join_via_invite(self, link_or_code: str) -> dict[str, Any]:
        code = parse_invite_code(link_or_code)
        resp = self.transport.request("wa.group_join_link",
                                      {"code": code})
        data = _result(resp)
        state = str(data.get("state") or "")
        return {"ok": bool(data.get("ok", True)), "code": code,
                "state": state or None,
                "error": data.get("error")}

    def snapshot(self) -> dict[str, Any]:
        return {"voice_statuses_sent": self.voice_statuses_sent}


# ================================================================ Telegram

#: Bot API dice emoji -> inclusive value range.
DICE_VALUES: dict[str, tuple[int, int]] = {
    "\U0001f3b2": (1, 6),    # 🎲
    "\U0001f3af": (1, 6),    # 🎯
    "\U0001f3c0": (1, 5),    # 🏀
    "⚽": (1, 5),        # ⚽
    "\U0001f3b3": (1, 6),    # 🎳
    "\U0001f3b0": (1, 64),   # 🎰
}

_SPOILER_MEDIA = {"photo": "sendPhoto", "video": "sendVideo",
                  "animation": "sendAnimation"}
_ALLOWED_UPDATES = {
    "message", "edited_message", "channel_post", "edited_channel_post",
    "business_connection", "business_message", "edited_business_message",
    "deleted_business_messages", "message_reaction",
    "message_reaction_count", "inline_query", "chosen_inline_result",
    "callback_query", "shipping_query", "pre_checkout_query",
    "purchased_paid_media", "poll", "poll_answer", "my_chat_member",
    "chat_member", "chat_join_request", "chat_boost",
    "removed_chat_boost",
}
_SECRET_TOKEN = re.compile(r"^[A-Za-z0-9_-]{1,256}$")


def parse_dice(message: Any) -> Optional[dict[str, Any]]:
    """Read back a dice outcome; out-of-range values refuse loudly
    (a fairness proof must never record an impossible roll)."""
    if not isinstance(message, dict):
        return None
    dice = message.get("dice")
    if not isinstance(dice, dict):
        return None
    emoji, value = dice.get("emoji"), dice.get("value")
    if emoji not in DICE_VALUES:
        raise GapError(f"unknown dice emoji {emoji!r}")
    lo, hi = DICE_VALUES[emoji]
    if not isinstance(value, int) or isinstance(value, bool) \
            or not lo <= value <= hi:
        raise GapError(f"dice value {value!r} outside {lo}..{hi} "
                       f"for {emoji}")
    return {"emoji": emoji, "value": value, "min": lo, "max": hi,
            "message_id": message.get("message_id")}


def spoiler_entities(text: str,
                     spans: list[tuple[int, int]]) -> list[dict[str, Any]]:
    """Bot API spoiler MessageEntities for (offset, length) spans.

    Offsets are UTF-16 code units on the wire; spans are given in
    Python character offsets and converted, so emoji before a span
    cannot shift it.
    """
    if not spans:
        raise GapError("spoiler needs at least one span")
    entities = []
    for offset, length in spans:
        if offset < 0 or length <= 0 or offset + length > len(text):
            raise GapError(f"spoiler span ({offset},{length}) outside "
                           f"text of {len(text)} chars")
        u16_offset = len(text[:offset].encode("utf-16-le")) // 2
        u16_len = len(text[offset:offset + length]
                      .encode("utf-16-le")) // 2
        entities.append({"type": "spoiler", "offset": u16_offset,
                         "length": u16_len})
    return entities


def parse_spoiler_spans(message: Any) -> list[dict[str, Any]]:
    """Spoiler spans (text entities + media has_spoiler) on intake."""
    if not isinstance(message, dict):
        return []
    spans = [{"kind": "text", "offset": e.get("offset"),
              "length": e.get("length")}
             for e in (message.get("entities")
                       or message.get("caption_entities") or [])
             if isinstance(e, dict) and e.get("type") == "spoiler"]
    if message.get("has_media_spoiler"):
        spans.append({"kind": "media", "offset": None, "length": None})
    return spans


def verify_webapp_init_data(init_data: str, bot_token: str, *,
                            max_age_s: Optional[float] = 86400,
                            now: Optional[float] = None) -> dict[str, Any]:
    """Validate Mini App initData exactly as Telegram specifies:
    secret = HMAC_SHA256(key="WebAppData", msg=bot_token), hash over
    the sorted data-check-string.  Returns parsed fields; refuses
    tampered/stale data.  The token is a key only, never stored."""
    if not isinstance(init_data, str) or not init_data:
        raise GapError("init_data must be non-empty text")
    if not bot_token:
        raise GapError("bot_token required to verify initData")
    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    given = fields.pop("hash", "")
    if not given:
        raise GapError("initData carries no hash")
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", bot_token.encode(),
                      hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, given):
        raise GapError("initData hash mismatch (tampered or wrong bot)")
    if max_age_s is not None:
        try:
            auth_date = float(fields.get("auth_date", ""))
        except ValueError:
            raise GapError("initData auth_date missing/malformed") \
                from None
        age = (time.time() if now is None else now) - auth_date
        if age > max_age_s or age < -300:
            raise GapError(f"initData stale/future-dated (age {age:.0f}s)")
    return fields


class TelegramTopService:
    """tg.dice + tg.spoiler + tg.mini_apps + tg.webhook_polling."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 bot_username: str = "") -> None:
        self.transport = transport or FakeTransport()
        self.bot_username = bot_username
        self.dice_rolls: list[dict[str, Any]] = []
        self._webhook_secret: Optional[str] = None
        self._update_watermark = 0     # drop-pending / dedupe floor
        self.updates_seen = 0

    # ------------------------------------------------------------ dice
    def send_dice(self, chat_id: Any, emoji: str = "\U0001f3b2", *,
                  message_thread_id: Optional[int] = None,
                  disable_notification: bool = False,
                  protect_content: bool = False) -> dict[str, Any]:
        if emoji not in DICE_VALUES:
            raise GapError(f"dice emoji must be one of "
                           f"{sorted(DICE_VALUES)}, got {emoji!r}")
        payload: dict[str, Any] = {"chat_id": require_id(chat_id,
                                                         "chat_id"),
                                   "emoji": emoji}
        if message_thread_id is not None:
            payload["message_thread_id"] = int(message_thread_id)
        if disable_notification:
            payload["disable_notification"] = True
        if protect_content:
            payload["protect_content"] = True
        resp = self.transport.request("sendDice", payload)
        roll = parse_dice(_result(resp))
        if roll is not None:
            self.dice_rolls.append(roll)
        return {"ok": True, "message_id": response_id(resp),
                "emoji": emoji, "value": roll["value"] if roll else None,
                "value_proven": roll is not None}

    # --------------------------------------------------------- spoiler
    def send_spoiler_text(self, chat_id: Any, text: str,
                          spans: list[tuple[int, int]]) -> dict[str, Any]:
        text = require_text(text, "text")
        resp = self.transport.request("sendMessage", {
            "chat_id": require_id(chat_id, "chat_id"), "text": text,
            "entities": spoiler_entities(text, spans)})
        return {"ok": True, "message_id": response_id(resp),
                "spoiler_spans": len(spans)}

    def send_spoiler_media(self, chat_id: Any, kind: str, media: str, *,
                           caption: str = "",
                           caption_spans: Optional[list[tuple[int, int]]]
                           = None) -> dict[str, Any]:
        if kind not in _SPOILER_MEDIA:
            raise GapError(f"spoiler media kind must be one of "
                           f"{sorted(_SPOILER_MEDIA)}, got {kind!r}")
        payload: dict[str, Any] = {
            "chat_id": require_id(chat_id, "chat_id"), kind:
            require_text(media, "media", max_len=2048),
            "has_spoiler": True}
        if caption:
            payload["caption"] = require_text(caption, "caption",
                                              max_len=1024)
            if caption_spans:
                payload["caption_entities"] = spoiler_entities(
                    payload["caption"], caption_spans)
        resp = self.transport.request(_SPOILER_MEDIA[kind], payload)
        return {"ok": True, "message_id": response_id(resp),
                "kind": kind, "has_spoiler": True}

    # ------------------------------------------------------- mini apps
    @staticmethod
    def webapp_inline_button(text: str, url: str) -> dict[str, Any]:
        return {"text": require_text(text, "button text", max_len=64),
                "web_app": {"url": _https_url(url, "web_app url")}}

    @staticmethod
    def webapp_reply_button(text: str, url: str) -> dict[str, Any]:
        return {"text": require_text(text, "button text", max_len=64),
                "web_app": {"url": _https_url(url, "web_app url")}}

    def send_webapp_button(self, chat_id: Any, text: str,
                           button_text: str, url: str) -> dict[str, Any]:
        resp = self.transport.request("sendMessage", {
            "chat_id": require_id(chat_id, "chat_id"),
            "text": require_text(text, "text"),
            "reply_markup": {"inline_keyboard": [[
                self.webapp_inline_button(button_text, url)]]}})
        return {"ok": True, "message_id": response_id(resp),
                "web_app_url": _https_url(url, "web_app url")}

    def set_webapp_menu_button(self, text: str, url: str, *,
                               chat_id: Any = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"menu_button": {
            "type": "web_app",
            "text": require_text(text, "menu text", max_len=64),
            "web_app": {"url": _https_url(url, "web_app url")}}}
        if chat_id is not None:
            payload["chat_id"] = require_id(chat_id, "chat_id")
        resp = self.transport.request("setChatMenuButton", payload)
        return {"ok": True, "message_id": response_id(resp)}

    def answer_webapp_query(self, web_app_query_id: str,
                            result: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(result, dict) or not result.get("type"):
            raise GapError("web app query result needs a type "
                           "(InlineQueryResult shape)")
        resp = self.transport.request("answerWebAppQuery", {
            "web_app_query_id": require_id(web_app_query_id,
                                           "web_app_query_id"),
            "result": result})
        return {"ok": True, "message_id": response_id(resp)}

    # --------------------------------------------------------- webhook
    def set_webhook(self, url: str, *, secret_token: str = "",
                    allowed_updates: Optional[list[str]] = None,
                    drop_pending_updates: bool = False,
                    max_connections: Optional[int] = None
                    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"url": _https_url(url, "webhook url")}
        if secret_token:
            if not _SECRET_TOKEN.match(secret_token):
                raise GapError("secret_token must be 1-256 chars of "
                               "[A-Za-z0-9_-] (Bot API rule)")
            payload["secret_token"] = secret_token
        if allowed_updates is not None:
            unknown = set(allowed_updates) - _ALLOWED_UPDATES
            if unknown:
                raise GapError(f"unknown allowed_updates: "
                               f"{sorted(unknown)}")
            payload["allowed_updates"] = list(allowed_updates)
        if drop_pending_updates:
            payload["drop_pending_updates"] = True
        if max_connections is not None:
            if not 1 <= int(max_connections) <= 100:
                raise GapError("max_connections must be 1..100")
            payload["max_connections"] = int(max_connections)
        resp = self.transport.request("setWebhook", payload)
        # Held in memory only for header verification; never recorded
        # (transport redaction covers the call log besides).
        self._webhook_secret = secret_token or None
        return {"ok": True, "message_id": response_id(resp),
                "secret_set": bool(secret_token),
                "drop_pending_updates": drop_pending_updates}

    def delete_webhook(self, *, drop_pending_updates: bool = False
                       ) -> dict[str, Any]:
        resp = self.transport.request("deleteWebhook", {
            "drop_pending_updates": drop_pending_updates})
        self._webhook_secret = None
        return {"ok": True, "message_id": response_id(resp)}

    def webhook_info(self) -> dict[str, Any]:
        resp = self.transport.request("getWebhookInfo", {})
        info = _result(resp)
        return {"url": info.get("url") or "",
                "pending_update_count":
                    info.get("pending_update_count"),
                "last_error_message": info.get("last_error_message"),
                "allowed_updates": info.get("allowed_updates")}

    def verify_webhook_secret(self, header_value: Optional[str]) -> bool:
        """X-Telegram-Bot-Api-Secret-Token check, constant-time.  No
        secret configured = refuse, never silently accept."""
        if not self._webhook_secret or not header_value:
            return False
        return hmac.compare_digest(self._webhook_secret, header_value)

    def intake_update(self, update: Any, *,
                      secret_header: Optional[str] = None,
                      require_secret: bool = True) -> dict[str, Any]:
        """One webhook delivery: secret gate, then update_id dedupe /
        drop-pending watermark (replays and pre-watermark updates are
        acknowledged-and-dropped, never reprocessed)."""
        if require_secret and not self.verify_webhook_secret(
                secret_header):
            raise GapError("webhook secret header missing/mismatched")
        if not isinstance(update, dict) \
                or not isinstance(update.get("update_id"), int):
            raise GapError("update needs an integer update_id")
        uid = update["update_id"]
        if uid <= self._update_watermark:
            return {"accepted": False, "update_id": uid,
                    "reason": "duplicate_or_dropped_pending"}
        self._update_watermark = uid
        self.updates_seen += 1
        kind = next((k for k in update if k != "update_id"), "")
        return {"accepted": True, "update_id": uid, "kind": kind}

    def drop_pending_through(self, update_id: int) -> None:
        """Advance the watermark (drop-pending semantics locally)."""
        self._update_watermark = max(self._update_watermark,
                                     int(update_id))

    def snapshot(self) -> dict[str, Any]:
        return {"dice_rolls": list(self.dice_rolls),
                "updates_seen": self.updates_seen,
                "update_watermark": self._update_watermark,
                "webhook_secret_set": self._webhook_secret is not None}


# ================================================================= Discord

@dataclass
class Embed:
    """Discord embed with the platform's own limits enforced."""
    title: str = ""
    description: str = ""
    url: str = ""
    color: Optional[int] = None
    fields: list[tuple[str, str, bool]] = field(default_factory=list)
    footer_text: str = ""
    author_name: str = ""
    image_url: str = ""
    thumbnail_url: str = ""
    timestamp: str = ""

    def __post_init__(self) -> None:
        if not (self.title or self.description or self.fields):
            raise GapError("embed needs a title, description, or fields")
        for name, value, cap in (
                ("title", self.title, 256),
                ("description", self.description, 4096),
                ("footer_text", self.footer_text, 2048),
                ("author_name", self.author_name, 256)):
            if len(value) > cap:
                raise GapError(f"embed {name} exceeds {cap} chars")
        if len(self.fields) > 25:
            raise GapError("embed caps at 25 fields")
        total = len(self.title) + len(self.description) \
            + len(self.footer_text) + len(self.author_name)
        for fname, fvalue, _inline in self.fields:
            if not fname or len(fname) > 256:
                raise GapError("embed field name must be 1..256 chars")
            if not fvalue or len(fvalue) > 1024:
                raise GapError("embed field value must be 1..1024 chars")
            total += len(fname) + len(fvalue)
        if total > 6000:
            raise GapError(f"embed total {total} exceeds 6000 chars")
        if self.color is not None and not 0 <= self.color <= 0xFFFFFF:
            raise GapError("embed color must be 0..0xFFFFFF")
        for name, value in (("url", self.url),
                            ("image_url", self.image_url),
                            ("thumbnail_url", self.thumbnail_url)):
            if value:
                _https_url(value, f"embed {name}")

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if self.title:
            payload["title"] = self.title
        if self.description:
            payload["description"] = self.description
        if self.url:
            payload["url"] = self.url
        if self.color is not None:
            payload["color"] = self.color
        if self.fields:
            payload["fields"] = [
                {"name": n, "value": v, "inline": bool(i)}
                for n, v, i in self.fields]
        if self.footer_text:
            payload["footer"] = {"text": self.footer_text}
        if self.author_name:
            payload["author"] = {"name": self.author_name}
        if self.image_url:
            payload["image"] = {"url": self.image_url}
        if self.thumbnail_url:
            payload["thumbnail"] = {"url": self.thumbnail_url}
        if self.timestamp:
            payload["timestamp"] = self.timestamp
        return payload


def parse_embed(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict) or not (
            raw.get("title") or raw.get("description")
            or raw.get("fields")):
        return None
    return {"title": raw.get("title") or "",
            "description": raw.get("description") or "",
            "color": raw.get("color"),
            "fields": [{"name": f.get("name"), "value": f.get("value"),
                        "inline": bool(f.get("inline"))}
                       for f in (raw.get("fields") or [])
                       if isinstance(f, dict)],
            "footer_text": (raw.get("footer") or {}).get("text") or "",
            "author_name": (raw.get("author") or {}).get("name") or ""}


def parse_poll(message: Any) -> Optional[dict[str, Any]]:
    """Poll object + results from a message payload; None if no poll."""
    if not isinstance(message, dict):
        return None
    poll = message.get("poll")
    if not isinstance(poll, dict):
        return None
    answers = []
    for a in poll.get("answers") or []:
        if not isinstance(a, dict):
            continue
        media = a.get("poll_media") or {}
        answers.append({"answer_id": a.get("answer_id"),
                        "text": media.get("text") or "",
                        "emoji": media.get("emoji")})
    counts = {}
    results = poll.get("results") or {}
    for c in results.get("answer_counts") or []:
        if isinstance(c, dict) and c.get("id") is not None:
            counts[c["id"]] = {"count": c.get("count"),
                               "me_voted": bool(c.get("me_voted"))}
    for a in answers:
        a.update(counts.get(a["answer_id"],
                            {"count": None, "me_voted": False}))
    return {"question": (poll.get("question") or {}).get("text") or "",
            "answers": answers,
            "allow_multiselect": bool(poll.get("allow_multiselect")),
            "expiry": poll.get("expiry"),
            "finalized": bool(results.get("is_finalized"))}


_THREAD_TYPES = {"public": 11, "private": 12, "announcement": 10}
_AUTO_ARCHIVE = (60, 1440, 4320, 10080)


def parse_thread(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict) or raw.get("type") not in (10, 11, 12):
        return None
    meta = raw.get("thread_metadata") or {}
    return {"id": str(raw.get("id") or ""), "name": raw.get("name") or "",
            "type": raw.get("type"),
            "parent_id": raw.get("parent_id"),
            "archived": bool(meta.get("archived")),
            "locked": bool(meta.get("locked")),
            "auto_archive_duration": meta.get("auto_archive_duration"),
            "message_count": raw.get("message_count"),
            "member_count": raw.get("member_count")}


VOICE_MESSAGE_FLAG = 1 << 13       # IS_VOICE_MESSAGE (8192)
_AUDIO_EXT = (".ogg", ".mp3", ".m4a", ".wav", ".opus")


def parse_voice_message(message: Any) -> Optional[dict[str, Any]]:
    """Voice-message recognition: the IS_VOICE_MESSAGE flag decides;
    a plain audio attachment is never upgraded."""
    if not isinstance(message, dict):
        return None
    if not int(message.get("flags") or 0) & VOICE_MESSAGE_FLAG:
        return None
    att = next((a for a in (message.get("attachments") or [])
                if isinstance(a, dict)), {})
    return {"kind": "voice_message", "id": str(message.get("id") or ""),
            "duration_secs": att.get("duration_secs"),
            "waveform": att.get("waveform"),
            "filename": att.get("filename") or "",
            "url": att.get("url") or ""}


class DiscordTopService:
    """dc.embeds + dc.polls + dc.threads + dc.voice_messages."""

    def __init__(self, transport: Optional[GapTransport] = None, *,
                 application_id: str = "",
                 bot_token_ref: str = "") -> None:
        self.transport = transport or FakeTransport()
        self.application_id = application_id
        self.bot_token_ref = bot_token_ref

    # ---------------------------------------------------------- embeds
    def send_embed(self, channel_id: Any, embed: Embed, *,
                   content: str = "") -> dict[str, Any]:
        if not isinstance(embed, Embed):
            raise GapError("send_embed needs an Embed")
        payload: dict[str, Any] = {"embeds": [embed.to_payload()]}
        if content:
            payload["content"] = require_text(content, "content",
                                              max_len=2000)
        resp = self.transport.request(
            f"POST /channels/{require_id(channel_id, 'channel_id')}"
            f"/messages", payload)
        return {"ok": True, "message_id": response_id(resp),
                "embeds": 1}

    # ----------------------------------------------------------- polls
    def create_poll(self, channel_id: Any, question: str,
                    answers: list[str], *, duration_hours: int = 24,
                    allow_multiselect: bool = False,
                    content: str = "") -> dict[str, Any]:
        question = require_text(question, "poll question", max_len=300)
        if not 1 <= len(answers) <= 10:
            raise GapError("poll needs 1..10 answers")
        cleaned = [require_text(a, "poll answer", max_len=55)
                   for a in answers]
        if len(set(cleaned)) != len(cleaned):
            raise GapError("poll answers must be distinct")
        if not 1 <= int(duration_hours) <= 768:
            raise GapError("poll duration must be 1..768 hours "
                           "(32-day platform cap)")
        payload: dict[str, Any] = {"poll": {
            "question": {"text": question},
            "answers": [{"poll_media": {"text": a}} for a in cleaned],
            "duration": int(duration_hours),
            "allow_multiselect": bool(allow_multiselect),
            "layout_type": 1}}
        if content:
            payload["content"] = require_text(content, "content",
                                              max_len=2000)
        resp = self.transport.request(
            f"POST /channels/{require_id(channel_id, 'channel_id')}"
            f"/messages", payload)
        return {"ok": True, "message_id": response_id(resp),
                "question": question, "answers": cleaned}

    def expire_poll(self, channel_id: Any,
                    message_id: Any) -> dict[str, Any]:
        resp = self.transport.request(
            f"POST /channels/{require_id(channel_id, 'channel_id')}"
            f"/messages/{require_id(message_id, 'message_id')}"
            f"/polls/expire", {})
        poll = parse_poll(_result(resp))
        return {"ok": True, "message_id": response_id(resp),
                "poll": poll}

    def poll_voters(self, channel_id: Any, message_id: Any,
                    answer_id: int, *, after: str = "",
                    limit: int = 25) -> dict[str, Any]:
        if not 1 <= int(limit) <= 100:
            raise GapError("voters limit must be 1..100")
        query = f"?limit={int(limit)}" + (f"&after={after}" if after
                                          else "")
        resp = self.transport.request(
            f"GET /channels/{require_id(channel_id, 'channel_id')}"
            f"/messages/{require_id(message_id, 'message_id')}"
            f"/polls/{int(answer_id)}/voters{query}", {})
        users = _result(resp).get("users") or []
        return {"answer_id": int(answer_id),
                "voters": [str(u.get("id")) for u in users
                           if isinstance(u, dict) and u.get("id")]}

    # --------------------------------------------------------- threads
    @staticmethod
    def _archive_minutes(value: int) -> int:
        if int(value) not in _AUTO_ARCHIVE:
            raise GapError(f"auto_archive_duration must be one of "
                           f"{_AUTO_ARCHIVE} minutes")
        return int(value)

    def create_thread_from_message(self, channel_id: Any,
                                   message_id: Any, name: str, *,
                                   auto_archive_duration: int = 1440,
                                   rate_limit_per_user: int = 0
                                   ) -> dict[str, Any]:
        payload = {"name": require_text(name, "thread name",
                                        max_len=100),
                   "auto_archive_duration":
                       self._archive_minutes(auto_archive_duration)}
        if rate_limit_per_user:
            if not 0 <= int(rate_limit_per_user) <= 21600:
                raise GapError("rate_limit_per_user must be 0..21600")
            payload["rate_limit_per_user"] = int(rate_limit_per_user)
        resp = self.transport.request(
            f"POST /channels/{require_id(channel_id, 'channel_id')}"
            f"/messages/{require_id(message_id, 'message_id')}/threads",
            payload)
        return {"ok": True, "thread": parse_thread(_result(resp)),
                "thread_id": response_id(resp)}

    def create_thread(self, channel_id: Any, name: str, *,
                      kind: str = "public",
                      auto_archive_duration: int = 1440,
                      invitable: bool = True) -> dict[str, Any]:
        if kind not in _THREAD_TYPES:
            raise GapError(f"thread kind must be one of "
                           f"{sorted(_THREAD_TYPES)}")
        payload: dict[str, Any] = {
            "name": require_text(name, "thread name", max_len=100),
            "type": _THREAD_TYPES[kind],
            "auto_archive_duration":
                self._archive_minutes(auto_archive_duration)}
        if kind == "private":
            payload["invitable"] = bool(invitable)
        resp = self.transport.request(
            f"POST /channels/{require_id(channel_id, 'channel_id')}"
            f"/threads", payload)
        return {"ok": True, "thread": parse_thread(_result(resp)),
                "thread_id": response_id(resp)}

    def modify_thread(self, thread_id: Any, *, archived: Any = None,
                      locked: Any = None, name: str = "",
                      auto_archive_duration: Any = None
                      ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if archived is not None:
            payload["archived"] = bool(archived)
        if locked is not None:
            payload["locked"] = bool(locked)
            if locked:
                payload.setdefault("archived", True)
        if name:
            payload["name"] = require_text(name, "thread name",
                                           max_len=100)
        if auto_archive_duration is not None:
            payload["auto_archive_duration"] = self._archive_minutes(
                auto_archive_duration)
        if not payload:
            raise GapError("modify_thread needs a change to make")
        resp = self.transport.request(
            f"PATCH /channels/{require_id(thread_id, 'thread_id')}",
            payload)
        return {"ok": True, "thread": parse_thread(_result(resp)),
                "changes": payload}

    def join_thread(self, thread_id: Any) -> dict[str, Any]:
        resp = self.transport.request(
            f"PUT /channels/{require_id(thread_id, 'thread_id')}"
            f"/thread-members/@me", {})
        return {"ok": True, "message_id": response_id(resp)}

    def leave_thread(self, thread_id: Any) -> dict[str, Any]:
        resp = self.transport.request(
            f"DELETE /channels/{require_id(thread_id, 'thread_id')}"
            f"/thread-members/@me", {})
        return {"ok": True, "message_id": response_id(resp)}

    def list_active_threads(self, guild_id: Any) -> dict[str, Any]:
        resp = self.transport.request(
            f"GET /guilds/{require_id(guild_id, 'guild_id')}"
            f"/threads/active", {})
        threads = [parse_thread(t) for t in
                   (_result(resp).get("threads") or [])]
        return {"threads": [t for t in threads if t]}

    def list_archived_threads(self, channel_id: Any, *,
                              kind: str = "public", limit: int = 50
                              ) -> dict[str, Any]:
        if kind not in ("public", "private"):
            raise GapError("archived thread kind: public|private")
        if not 1 <= int(limit) <= 100:
            raise GapError("archived threads limit must be 1..100")
        resp = self.transport.request(
            f"GET /channels/{require_id(channel_id, 'channel_id')}"
            f"/threads/archived/{kind}?limit={int(limit)}", {})
        threads = [parse_thread(t) for t in
                   (_result(resp).get("threads") or [])]
        return {"threads": [t for t in threads if t],
                "has_more": bool(_result(resp).get("has_more"))}

    # -------------------------------------------------- voice messages
    def send_voice_message(self, channel_id: Any, filename: str, *,
                           duration_secs: float,
                           waveform: Any) -> dict[str, Any]:
        """Native voice message: IS_VOICE_MESSAGE flag + attachment
        carrying duration_secs and the base64 amplitude waveform.
        ``waveform`` is raw amplitude bytes or their base64 form."""
        filename = require_text(filename, "filename", max_len=256)
        if not filename.lower().endswith(_AUDIO_EXT):
            raise GapError(f"voice message filename must end with one "
                           f"of {_AUDIO_EXT}")
        try:
            duration = float(duration_secs)
        except (TypeError, ValueError):
            raise GapError("duration_secs must be a number") from None
        if duration <= 0:
            raise GapError("duration_secs must be positive")
        if isinstance(waveform, (bytes, bytearray)):
            raw = bytes(waveform)
        elif isinstance(waveform, str):
            try:
                raw = base64.b64decode(waveform, validate=True)
            except (binascii.Error, ValueError):
                raise GapError("waveform must be base64 amplitude "
                               "bytes") from None
        else:
            raise GapError("waveform must be bytes or base64 text")
        if not 1 <= len(raw) <= 256:
            raise GapError("waveform must carry 1..256 amplitude "
                           "samples")
        payload = {"flags": VOICE_MESSAGE_FLAG,
                   "attachments": [{
                       "id": 0, "filename": filename,
                       "duration_secs": duration,
                       "waveform": base64.b64encode(raw).decode()}]}
        resp = self.transport.request(
            f"POST /channels/{require_id(channel_id, 'channel_id')}"
            f"/messages", payload)
        return {"ok": True, "message_id": response_id(resp),
                "duration_secs": duration, "samples": len(raw)}

    def snapshot(self) -> dict[str, Any]:
        return {"application_id": self.application_id}
