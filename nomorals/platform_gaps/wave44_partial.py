"""Wave-44 platform completions: the next twelve partial rows.

Each row below was ``partial`` because one leg was missing
code-side: a render leg that was only a plan, an intake that was
only recognition, a write that refused as unbound with no bound
shape, or a ledger with no conversion/alert lifecycle.  This
module supplies exactly those legs over the same fake-able
transport seam, composing the wave-32/37/38/39 services instead
of duplicating them:

* WhatsApp: status music/collage render+send, sticker-pack
  maker (render -> validate -> send), view-once receive intake
  into the open-once guard, Click-to-WhatsApp conversion
  attribution, voice-note transcription (injected STT, deduped),
  reminder firing report, chunked AI summary / translate+send.
* Telegram: privacy read/write over an injected userbot leg
  (verify-after-write), voice-chat join/speak/leave over an
  injected media leg, livestream start/stop over an injected
  MTProto/RTMP leg (stream keys refused unread), collectible
  username valuation history/alerts + owner-gated bid leg.
* Discord: clip/remix render+send over an injected renderer.

Honesty law unchanged: injected legs are deployment bindings,
unbound legs refuse by name and never fake success, Devon
equivalents stay labelled (``native_*`` False where the native
surface is not what ran), and nothing here has run live.  Rows
whose missing leg is a native surface Devon cannot express
(guidance/recognition/owner-client acts) stay ``partial`` in
the catalog and are named in docs/WAVE44_PLATFORM.md.
"""
from __future__ import annotations

import hashlib
import time
from typing import Any, Callable, Mapping, Optional, Sequence

from .common import FakeTransport, GapError, GapTransport, require_id, require_text
from .deeper_partial import WhatsAppDeeperService, validate_sticker_pack
from .discord_more import DiscordExtendedGapService, parse_clip
from .further_partial import (
    PRIVACY_CATEGORIES, TelegramFurtherService, WhatsAppFurtherService,
    parse_collectible, parse_privacy_rules)
from .unverified_partial import TelegramUnverifiedService, parse_live_stream
from .whatsapp_more import WhatsAppExtendedGapService, parse_ctwa_referral

__all__ = [
    "WAVE44_FEATURES", "WhatsAppWave44Service",
    "TelegramWave44Service", "DiscordWave44Service",
    "parse_view_once_message", "parse_sticker_pack_message",
    "parse_status_music", "build_wave44_services",
]

WAVE44_FEATURES = (
    "wa.status_music_collage", "wa.sticker_maker",
    "wa.view_once_receive", "wa.click_to_whatsapp_ads",
    "wa.voice_transcription", "wa.reminders",
    "wa.ai_summary_translate", "tg.privacy", "tg.voice_chats",
    "tg.live_streams", "tg.collectible_usernames",
    "dc.clips_remix")

_PRIVACY_LEVELS = ("everybody", "contacts", "nobody")
_SECRET_KEYS = ("stream_key", "rtmp_key", "password", "token",
                "secret", "private_key")


def _tenant(value: Any) -> str:
    return require_text(value, "tenant_id", max_len=128)


def _hash(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:16]


def _refuse_secrets(payload: Mapping[str, Any], surface: str) -> None:
    for key in payload:
        if any(s in str(key).lower() for s in _SECRET_KEYS) \
                and payload.get(key):
            raise GapError(
                f"{surface}: {key!r} refused unread -- secrets "
                "never transit Devon")


def _result(resp: Any) -> dict[str, Any]:
    return resp if isinstance(resp, dict) else {}


# ================================================================ WhatsApp

def parse_status_music(message: Any) -> Optional[dict[str, Any]]:
    """Recognise a music status intake shape; ordinary status
    media is never upgraded into a music status."""
    if not isinstance(message, Mapping):
        return None
    music = message.get("music") or message.get("status_music")
    if not isinstance(music, Mapping) or not music.get("track_id"):
        return None
    return {"track_id": str(music["track_id"]),
            "title": str(music.get("title") or "")[:128],
            "artist": str(music.get("artist") or "")[:128],
            "start_s": music.get("start_s"),
            "duration_s": music.get("duration_s"),
            "native_music_status": True}


def parse_sticker_pack_message(message: Any) -> Optional[dict[str, Any]]:
    """Recognise an inbound sticker-pack message shape."""
    if not isinstance(message, Mapping):
        return None
    pack = message.get("sticker_pack")
    if not isinstance(pack, Mapping) or not pack.get("name"):
        return None
    stickers = pack.get("stickers")
    return {"name": str(pack["name"])[:128],
            "publisher": str(pack.get("publisher") or "")[:128],
            "sticker_count": (len(stickers)
                              if isinstance(stickers, (list, tuple))
                              else None),
            "animated": bool(pack.get("animated")),
            "native_pack": True}


def parse_view_once_message(message: Any) -> Optional[dict[str, Any]]:
    """Recognise a view-once receive shape without touching media.

    Media bytes/URLs in the payload are refused by omission:
    the parse carries identity + kind only, so nothing downstream
    can persist what was never handed to it.
    """
    if not isinstance(message, Mapping):
        return None
    vo = message.get("view_once") or message.get("viewOnceMessage")
    if vo is None and not message.get("is_view_once"):
        return None
    inner = vo if isinstance(vo, Mapping) else {}
    kind = str(inner.get("kind") or message.get("media_kind")
               or "media").lower()
    if kind not in ("image", "video", "voice", "media"):
        kind = "media"
    return {"message_id": str(message.get("message_id")
                              or message.get("id") or ""),
            "sender": str(message.get("sender") or ""),
            "kind": kind, "view_once": True,
            "media_carried": False}


class WhatsAppWave44Service:
    """wa.* wave-44 rows, composing the earlier WA services."""

    def __init__(self, transport: Optional[GapTransport] = None,
                 *, renderer: Optional[Callable] = None,
                 transcriber: Optional[Callable] = None,
                 summarizer: Optional[Callable] = None,
                 translator: Optional[Callable] = None) -> None:
        self.transport = transport or FakeTransport()
        self.renderer = renderer
        self.transcriber = transcriber
        self.extended = WhatsAppExtendedGapService(self.transport)
        self.deeper = WhatsAppDeeperService(self.transport)
        self.further = WhatsAppFurtherService(
            self.transport, summarizer=summarizer,
            translator=translator)
        self._conversions: dict[str, dict[str, Any]] = {}
        self._transcribed: dict[str, dict[str, Any]] = {}

    # -- wa.status_music_collage -------------------------------------
    def render_and_send_collage_status(
            self, tenant_id: str, images: list[str],
            output_path: str, *, layout: str = "grid",
            music_path: str = "", music_start_s: float = 0.0,
            music_duration_s: float = 0.0, caption: str = "",
            audience: Optional[list[str]] = None) -> dict[str, Any]:
        """Plan -> injected render leg -> status_send.

        The render leg receives the exact ffmpeg argv the plan
        carries; an unbound renderer refuses by name instead of
        posting a path that was never rendered.
        """
        _tenant(tenant_id)
        plan = self.extended.collage_plan(
            images, output_path, layout=layout,
            music_path=music_path, music_start_s=music_start_s,
            music_duration_s=music_duration_s, caption=caption)
        if self.renderer is None:
            return {"ok": False, "reason": "renderer_unbound",
                    "detail": "bind a render leg (ffmpeg runner); "
                              "a compose plan is not a status",
                    "plan": plan.summary(), "sent": False}
        rendered = self.renderer(plan.ffmpeg_argv(), plan.output_path)
        if isinstance(rendered, Mapping) and \
                rendered.get("ok") is False:
            return {"ok": False, "reason": "render_failed",
                    "plan": plan.summary(), "sent": False}
        out = self.extended.send_collage_status(
            plan, audience=audience)
        return {**out, "rendered": True, "plan": plan.summary(),
                "music": bool(music_path)}

    # -- wa.sticker_maker ---------------------------------------------
    def make_and_send_sticker_pack(
            self, tenant_id: str, chat_id: str, *, name: str,
            publisher: str, sources: Sequence[Mapping[str, Any]],
            tray_source: str = "") -> dict[str, Any]:
        """Render each source to native pack law, validate, send.

        ``sources`` rows: {path, emojis, animated?}.  The injected
        renderer converts one source to a 512x512 webp and returns
        its path; defects in the assembled manifest refuse the
        send with every defect named (wave-37 validator).
        """
        tenant = _tenant(tenant_id)
        if not 3 <= len(sources) <= 30:
            raise GapError("sticker pack needs 3..30 sources")
        if self.renderer is None:
            return {"ok": False, "reason": "renderer_unbound",
                    "detail": "bind a sticker render leg "
                              "(512x512 webp); Devon does not "
                              "fake converted stickers",
                    "sent": False}
        stickers = []
        for row in sources:
            src = require_text(row.get("path"), "sticker path",
                               max_len=512)
            out_path = self.renderer(
                ["sticker-render", src, "512x512", "webp"],
                src.rsplit(".", 1)[0] + ".webp")
            stickers.append({
                "path": str(out_path), "width": 512, "height": 512,
                "emojis": list(row.get("emojis") or []),
                "animated": bool(row.get("animated"))})
        tray = tray_source or stickers[0]["path"]
        manifest = {"name": name, "publisher": publisher,
                    "tray_icon": tray, "stickers": stickers}
        checked = validate_sticker_pack(manifest)
        if not checked["valid"]:
            return {"ok": False, "reason": "pack_defects",
                    "defects": checked["defects"], "sent": False}
        sent = self.deeper.send_sticker_pack(
            tenant, chat_id, manifest)
        return {**sent, "made": True,
                "label": "Devon-made sticker pack"}

    # -- wa.view_once_receive ------------------------------------------
    def receive_view_once(self, tenant_id: str, message: Any,
                          *, now: Optional[float] = None
                          ) -> dict[str, Any]:
        """Intake -> open-once guard.  Ordinary messages are not
        sealed; view-once media itself is never carried/stored."""
        tenant = _tenant(tenant_id)
        parsed = parse_view_once_message(message)
        if parsed is None:
            return {"ok": False, "reason": "not_view_once"}
        if not parsed["message_id"]:
            return {"ok": False, "reason": "missing_message_id"}
        noted = self.deeper.note_view_once(
            tenant, parsed["message_id"], now=now)
        return {"ok": True, **parsed, "guard": noted,
                "persisted": False, "reforwardable": False}

    def open_view_once(self, tenant_id: str, message_id: str,
                       **kw: Any) -> dict[str, Any]:
        return self.deeper.open_view_once(tenant_id, message_id, **kw)

    # -- wa.click_to_whatsapp_ads --------------------------------------
    def record_ctwa_conversion(
            self, tenant_id: str, chat_id: str, *,
            conversion_id: str, kind: str = "lead",
            value_minor: Optional[int] = None,
            currency: str = "",
            now: Optional[float] = None) -> dict[str, Any]:
        """Conversion against a first-touch CTWA attribution.

        Dedupe by conversion id; a conversion with no prior
        attribution is recorded as unattributed, never invented
        into an ad click.
        """
        tenant = _tenant(tenant_id)
        chat = require_id(chat_id, "chat_id")
        cid = require_id(conversion_id, "conversion_id")
        key = f"{tenant}\x1f{cid}"
        if key in self._conversions:
            return {"ok": True, "duplicate": True,
                    **self._conversions[key]}
        if value_minor is not None and (
                isinstance(value_minor, bool)
                or not isinstance(value_minor, int)
                or value_minor < 0):
            raise GapError("value_minor must be a non-negative int")
        attribution = self.extended.attribution.get(chat)
        record = {
            "conversion_id": cid, "chat_id": chat,
            "kind": require_text(kind, "kind", max_len=32),
            "value_minor": value_minor,
            "currency": currency.upper()[:3],
            "attributed": attribution is not None,
            "source_id": (attribution["referral"]["source_id"]
                          if attribution else None),
            "recorded_at": time.time() if now is None else now}
        self._conversions[key] = record
        return {"ok": True, "duplicate": False, **record}

    def ctwa_funnel_report(self, tenant_id: str) -> dict[str, Any]:
        _tenant(tenant_id)
        conversions = [c for c in self._conversions.values()]
        return {"ok": True,
                "first_touches": self.extended.attribution_funnel(),
                "conversions": len(conversions),
                "attributed_conversions": sum(
                    1 for c in conversions if c["attributed"]),
                "ads_side": "Meta (Devon owns intake+attribution)"}

    # -- wa.voice_transcription -----------------------------------------
    def transcribe_voice_note(
            self, tenant_id: str, chat_id: str, *,
            message_id: str, media_ref: str,
            duration_s: Optional[float] = None) -> dict[str, Any]:
        """Injected STT -> labelled inline transcript, deduped
        per (tenant, message): a redelivered voice note is never
        transcribed or surfaced twice."""
        tenant = _tenant(tenant_id)
        mid = require_id(message_id, "message_id")
        key = _hash(tenant, mid)
        if key in self._transcribed:
            return {"ok": True, "duplicate": True,
                    **self._transcribed[key]}
        if self.transcriber is None:
            return {"ok": False, "reason": "transcriber_unbound",
                    "detail": "bind Devon STT; never invent a "
                              "transcript",
                    "native_transcription": False}
        heard = self.transcriber(
            require_text(media_ref, "media_ref", max_len=512))
        if isinstance(heard, Mapping):
            text = str(heard.get("text") or "")
            language = str(heard.get("language") or "")
            confidence = heard.get("confidence")
        else:
            text, language, confidence = str(heard), "", None
        out = self.deeper.surface_transcript(
            tenant, chat_id, transcript=text, language=language,
            confidence=confidence, duration_s=duration_s,
            message_id=mid)
        record = {"message_id": mid, "transcript": text,
                  "native_transcription": False}
        self._transcribed[key] = record
        return {**out, "duplicate": False, **record}

    # -- wa.reminders ----------------------------------------------------
    def reminder_report(self, tenant_id: str, *,
                        now: Optional[float] = None,
                        fire: bool = False) -> dict[str, Any]:
        """Due set + optional exactly-once firing (wave-38 ledger)
        with the native-remind absence labelled, not hidden."""
        out = self.further.due_reminders(
            tenant_id, now=now, fire=fire)
        return {**out, "due_count": len(out["due"]),
                "fired_count": len(out["fired"]),
                "label": "Devon reminders (not native WhatsApp)"}

    # -- wa.ai_summary_translate -----------------------------------------
    def summarise_chunked(self, tenant_id: str, messages: Any, *,
                          chat_id: Optional[str] = None,
                          chunk_size: int = 50) -> dict[str, Any]:
        """Long chats summarise in chunks then combine -- the
        summarizer never sees an unbounded dump, and an unbound
        summarizer refuses (wave-38 law) before any send."""
        tenant = _tenant(tenant_id)
        if not isinstance(messages, (list, tuple)) or not messages:
            raise GapError("messages must be a non-empty list")
        if not 1 <= chunk_size <= 500:
            raise GapError("chunk_size must be 1..500")
        texts = [require_text(m, "message") for m in messages]
        chunks = [texts[i:i + chunk_size]
                  for i in range(0, len(texts), chunk_size)]
        if len(chunks) == 1:
            return self.further.summarise(
                tenant, texts, chat_id=chat_id)
        partials = []
        for chunk in chunks:
            out = self.further.summarise(tenant, chunk)
            if not out.get("ok"):
                return out
            partials.append(out["summary"])
        combined = self.further.summarise(
            tenant, partials, chat_id=chat_id)
        if combined.get("ok"):
            combined["chunks"] = len(chunks)
            combined["message_count"] = len(texts)
        return combined

    def translate_and_send(self, tenant_id: str, chat_id: str,
                           text: str, *, target_lang: str
                           ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        out = self.further.translate(
            tenant, text, target_lang=target_lang)
        if not out.get("ok"):
            return {**out, "sent": False}
        resp = _result(self.transport.request("wa.send_text", {
            "chat_id": require_id(chat_id, "chat_id"),
            "tenant_id": tenant,
            "text": f"🌐 Devon translation ({target_lang})\n"
                    f"{out['translated']}",
            "translation_of_lang": target_lang}))
        return {**out, "sent": resp.get("ok") is not False,
                "proven": bool(resp.get("message_id")
                               or resp.get("id"))}

    def snapshot(self) -> dict[str, Any]:
        return {"platform": "whatsapp",
                "features": [f for f in WAVE44_FEATURES
                             if f.startswith("wa.")],
                "conversions": len(self._conversions),
                "transcribed": len(self._transcribed),
                "view_once_audit": self.deeper.guard.audit()}


# ================================================================ Telegram

class TelegramWave44Service:
    """tg.* wave-44 rows over injected userbot/media/RTMP legs."""

    def __init__(self, transport: Optional[GapTransport] = None,
                 *, userbot: Optional[Callable] = None,
                 media_leg: Optional[Callable] = None,
                 stream_leg: Optional[Callable] = None,
                 fragment_leg: Optional[Callable] = None) -> None:
        self.transport = transport or FakeTransport()
        self.userbot = userbot
        self.media_leg = media_leg
        self.stream_leg = stream_leg
        self.fragment_leg = fragment_leg
        self.further = TelegramFurtherService(self.transport)
        self.unverified = TelegramUnverifiedService(self.transport)
        self._voice: dict[str, dict[str, Any]] = {}
        self._streams: dict[str, dict[str, Any]] = {}
        self._valuations: dict[str, list[dict[str, Any]]] = {}

    # -- tg.privacy ------------------------------------------------------
    def fetch_privacy(self, tenant_id: str) -> dict[str, Any]:
        """Read every category over the userbot leg; the bot
        route's blindness is named when no leg is bound."""
        _tenant(tenant_id)
        if self.userbot is None:
            audit = self.further.privacy_audit(tenant_id)
            return {**audit, "ok": False,
                    "reason": "userbot_route_unbound"}
        payload = self.userbot("privacy.get", {})
        parsed = parse_privacy_rules(payload)
        return {"ok": True, **parsed,
                "known_categories": [
                    c for c, v in parsed["rules"].items()
                    if v is not None]}

    def set_privacy_verified(self, tenant_id: str, category: str,
                             level: str, *,
                             allow: Sequence[Any] = (),
                             disallow: Sequence[Any] = ()
                             ) -> dict[str, Any]:
        """Write one category, then re-read and verify the level
        actually landed; an unverified write never reads as set."""
        _tenant(tenant_id)
        if category not in PRIVACY_CATEGORIES:
            raise GapError(f"unknown privacy category {category!r}")
        if level not in _PRIVACY_LEVELS:
            raise GapError(f"unknown privacy level {level!r}")
        if self.userbot is None:
            return self.further.set_privacy(
                tenant_id, category, level)
        self.userbot("privacy.set", {
            "category": category, "level": level,
            "allow": [str(x) for x in allow],
            "disallow": [str(x) for x in disallow]})
        after = parse_privacy_rules(
            self.userbot("privacy.get", {}))["rules"][category]
        verified = bool(after and after["level"] == level)
        return {"ok": verified, "verified": verified,
                "category": category, "level": level,
                "read_back": after, "write_route": "tg-userbot"}

    # -- tg.voice_chats ----------------------------------------------------
    def join_voice_chat(self, tenant_id: str, chat_id: Any, *,
                        title: str = "") -> dict[str, Any]:
        """Join over the injected media (WebRTC/MTProto) leg;
        unbound refuses -- a plan is not a joined call."""
        tenant = _tenant(tenant_id)
        chat = require_id(chat_id, "chat_id")
        if self.media_leg is None:
            return {"ok": False, "reason": "media_leg_unbound",
                    "detail": "bind the group-call media leg; "
                              "Devon will not fake presence in "
                              "a voice chat",
                    "joined": False}
        resp = _result(self.media_leg("voice_chat.join", {
            "chat_id": chat, "title": title[:128]}))
        session = {"tenant_id": tenant, "chat_id": chat,
                   "call_id": str(resp.get("call_id") or chat),
                   "muted": True, "speaking": False,
                   "joined_at": time.time()}
        self._voice[f"{tenant}\x1f{chat}"] = session
        return {"ok": True, "joined": True, **session}

    def set_voice_chat_mute(self, tenant_id: str, chat_id: Any,
                            *, muted: bool) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        chat = require_id(chat_id, "chat_id")
        session = self._voice.get(f"{tenant}\x1f{chat}")
        if session is None:
            return {"ok": False, "reason": "not_joined"}
        if self.media_leg is None:
            return {"ok": False, "reason": "media_leg_unbound"}
        self.media_leg("voice_chat.mute",
                       {"chat_id": chat, "muted": bool(muted)})
        session["muted"] = bool(muted)
        session["speaking"] = not muted
        return {"ok": True, **session}

    def leave_voice_chat(self, tenant_id: str, chat_id: Any
                         ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        chat = require_id(chat_id, "chat_id")
        session = self._voice.pop(f"{tenant}\x1f{chat}", None)
        if session is None:
            return {"ok": False, "reason": "not_joined"}
        if self.media_leg is not None:
            self.media_leg("voice_chat.leave", {"chat_id": chat})
        return {"ok": True, "left": True, "chat_id": chat,
                "duration_s": round(
                    time.time() - session["joined_at"], 3)}

    # -- tg.live_streams ---------------------------------------------------
    def start_live_stream_bound(self, tenant_id: str, chat_id: Any,
                                *, title: str,
                                announce: bool = True,
                                **kwargs: Any) -> dict[str, Any]:
        """Start over the injected MTProto/RTMP leg.  Stream keys
        are refused unread; the leg owns ingest credentials."""
        tenant = _tenant(tenant_id)
        chat = require_id(chat_id, "chat_id")
        name = require_text(title, "title", max_len=128)
        _refuse_secrets(kwargs, "tg.live_streams")
        if self.stream_leg is None:
            return self.unverified.start_live_stream(
                tenant, chat)
        resp = _result(self.stream_leg("live_stream.start", {
            "chat_id": chat, "title": name}))
        stream = {"tenant_id": tenant, "chat_id": chat,
                  "title": name,
                  "stream_id": str(resp.get("stream_id") or chat),
                  "live": True, "started_at": time.time(),
                  "rtmp_ingest": bool(resp.get("rtmp"))}
        self._streams[f"{tenant}\x1f{chat}"] = stream
        out: dict[str, Any] = {"ok": True, "started": True,
                               **stream}
        if announce:
            out["announce"] = self.unverified.announce_live_stream(
                tenant, chat, name)
        return out

    def stop_live_stream(self, tenant_id: str, chat_id: Any
                         ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        chat = require_id(chat_id, "chat_id")
        stream = self._streams.pop(f"{tenant}\x1f{chat}", None)
        if stream is None:
            return {"ok": False, "reason": "not_live"}
        if self.stream_leg is not None:
            self.stream_leg("live_stream.stop", {"chat_id": chat})
        return {"ok": True, "stopped": True, "chat_id": chat,
                "duration_s": round(
                    time.time() - stream["started_at"], 3)}

    def record_live_stream(self, tenant_id: str, payload: Any
                           ) -> dict[str, Any]:
        parsed = parse_live_stream(payload)
        return {"ok": parsed["recognised"], **parsed}

    # -- tg.collectible_usernames -------------------------------------------
    def record_valuation(self, tenant_id: str, payload: Any, *,
                         alert_below_ton: Optional[float] = None,
                         now: Optional[float] = None
                         ) -> dict[str, Any]:
        """Watch + valuation history + threshold alert.  History
        is tenant-sealed; a price drop through the alert line
        fires once per crossing, not on every poll."""
        tenant = _tenant(tenant_id)
        watched = self.further.watch_collectible(tenant, payload)
        if not watched.get("ok"):
            return watched
        parsed = parse_collectible(payload) or {}
        price = parsed.get("price_ton")
        key = f"{tenant}\x1f{parsed.get('username', '').lower()}"
        history = self._valuations.setdefault(key, [])
        previous = history[-1]["price_ton"] if history else None
        entry = {"price_ton": price,
                 "at": time.time() if now is None else now}
        history.append(entry)
        alert = bool(
            alert_below_ton is not None and price is not None
            and price <= alert_below_ton
            and (previous is None or previous > alert_below_ton))
        return {"ok": True, "username": parsed.get("username"),
                "price_ton": price, "previous_ton": previous,
                "history_points": len(history), "alert": alert,
                "read_only": True}

    def bid_collectible_bound(self, tenant_id: str, username: str,
                              *, amount_ton: float,
                              confirm_spend: bool = False,
                              ceiling_ton: Optional[float] = None
                              ) -> dict[str, Any]:
        """Owner-gated bid over an injected Fragment leg.  The
        wave-38 guard runs first; only a confirmed, ceilinged
        bid reaches a bound leg, and unbound still refuses."""
        guard = self.further.bid_collectible(
            tenant_id, username, amount_ton=amount_ton,
            confirm_spend=confirm_spend, ceiling_ton=ceiling_ton)
        if guard.get("reason") != "fragment_route_unbound":
            return guard
        if self.fragment_leg is None:
            return guard
        resp = _result(self.fragment_leg("fragment.bid", {
            "username": username.lstrip("@"),
            "amount_ton": amount_ton, "ceiling_ton": ceiling_ton}))
        return {"ok": resp.get("ok") is not False,
                "bid_placed": resp.get("ok") is not False,
                "username": username.lstrip("@"),
                "amount_ton": amount_ton,
                "moved": amount_ton if resp.get("ok") is not False
                else 0}

    def snapshot(self) -> dict[str, Any]:
        return {"platform": "telegram",
                "features": [f for f in WAVE44_FEATURES
                             if f.startswith("tg.")],
                "voice_sessions": len(self._voice),
                "live_streams": len(self._streams),
                "valuations": {k: len(v) for k, v
                               in self._valuations.items()}}


# ================================================================ Discord

class DiscordWave44Service:
    """dc.clips_remix: plan -> injected render -> send, plus
    native clip intake recognition (wave-32 parse_clip)."""

    def __init__(self, transport: Optional[GapTransport] = None,
                 *, renderer: Optional[Callable] = None) -> None:
        self.transport = transport or FakeTransport()
        self.renderer = renderer
        self.extended = DiscordExtendedGapService(self.transport)

    def render_and_send_clip(
            self, tenant_id: str, channel_id: Any,
            media_path: str, output_path: str, *, start_s: float,
            duration_s: float, caption: str = "",
            remix: Optional[Mapping[str, Any]] = None
            ) -> dict[str, Any]:
        _tenant(tenant_id)
        channel = require_id(channel_id, "channel_id")
        plan = self.extended.clip_plan(
            media_path, output_path, start_s=start_s,
            duration_s=duration_s)
        remix_plan = self._remix_plan(remix)
        if self.renderer is None:
            return {"ok": False, "reason": "renderer_unbound",
                    "detail": "bind a clip render leg; an argv "
                              "plan is not a clip",
                    "plan": plan, "remix": remix_plan,
                    "sent": False}
        rendered = self.renderer(plan["argv"], plan["output_path"])
        if isinstance(rendered, Mapping) and \
                rendered.get("ok") is False:
            return {"ok": False, "reason": "render_failed",
                    "plan": plan, "sent": False}
        resp = _result(self.transport.request(
            f"POST /channels/{channel}/messages", {
                "content": caption[:2000],
                "attachments": [{"filename": output_path}],
                "clip": {"native_clip": False,
                         "remix": remix_plan}}))
        return {"ok": resp.get("ok") is not False,
                "proven": bool(resp.get("id")
                               or resp.get("message_id")),
                "rendered": True, "native_clip": False,
                "label": "Devon clip/remix (not native Clips)",
                "plan": plan, "remix": remix_plan}

    @staticmethod
    def _remix_plan(remix: Optional[Mapping[str, Any]]
                    ) -> dict[str, Any]:
        if not remix:
            return {"effects": [], "captions": []}
        effects = remix.get("effects") or []
        captions = remix.get("captions") or []
        if not isinstance(effects, (list, tuple)) \
                or len(effects) > 10:
            raise GapError("remix effects must be a list of <=10")
        if not isinstance(captions, (list, tuple)) \
                or len(captions) > 20:
            raise GapError("remix captions must be a list of <=20")
        return {"effects": [str(e)[:64] for e in effects],
                "captions": [
                    {"text": str(c.get("text") or "")[:200],
                     "at_s": c.get("at_s")}
                    if isinstance(c, Mapping)
                    else {"text": str(c)[:200], "at_s": None}
                    for c in captions]}

    def record_clip(self, message: Mapping[str, Any]
                    ) -> dict[str, Any]:
        parsed = parse_clip(dict(message))
        if parsed is None:
            return {"ok": False, "reason": "not_a_clip"}
        return {"ok": True, **parsed}

    def snapshot(self) -> dict[str, Any]:
        return {"platform": "discord",
                "features": ["dc.clips_remix"]}


def build_wave44_services(**ports: Any) -> dict[str, Any]:
    """Fake by default: constructing/exercising sends nothing."""
    return {
        "whatsapp": WhatsAppWave44Service(
            ports.get("whatsapp"),
            renderer=ports.get("renderer"),
            transcriber=ports.get("transcriber"),
            summarizer=ports.get("summarizer"),
            translator=ports.get("translator")),
        "telegram": TelegramWave44Service(
            ports.get("telegram"),
            userbot=ports.get("userbot"),
            media_leg=ports.get("media_leg"),
            stream_leg=ports.get("stream_leg"),
            fragment_leg=ports.get("fragment_leg")),
        "discord": DiscordWave44Service(
            ports.get("discord"),
            renderer=ports.get("renderer")),
        "features": WAVE44_FEATURES}
