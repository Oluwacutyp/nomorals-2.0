"""Wave-26 bridge/transport adapters for the wave-25 departments.

Wave 25 built five departments (stickers, themes, audiosticker,
birthdays, richmsg) behind injected transport protocols and an honest
WhatsApp route-capability matrix (:mod:`.wa_routes`), but nothing
translated a department intent/spec into an actual bridge envelope:
the Baileys (Node) and whatsmeow (Go) bridges had no
``sticker_react`` / ``chat_theme`` / ``richmsg`` verb, and Telegram /
Discord had no shaped equivalents.  This module is that adapter
layer, and the bridges gained the missing verbs
(``bridge/whatsapp-wave26.mjs``, ``bridge/gobridge/wave26.go``).

Laws (same house rules as :mod:`.wa_routes`, root-cause edition):

* **Capability first, honest cells.**  Every (intent x route) cell is
  ``supported`` / ``partial`` / ``unsupported`` / ``unverified`` with
  evidence and a remedy.  Where :mod:`.wa_routes` already owns the
  verdict (sticker_react, reactions, channel_annotate, polls,
  lists_buttons, view_once) this module *reads* it -- one matrix, no
  second opinion.  Richmsg catalog claims are ``unverified``
  provenance, so a claimed-supported kind is at best ``partial`` here
  (verb exists, live render proof owed), never ``supported``.
  ``unverified`` routes are excluded unless the caller opts in.
* **Translate, never fabricate.**  A channel invite code is not a JID,
  a cake-sticker hook is not a sticker asset, department proto bytes
  are not bridge uploads.  Missing material is a named seam
  (``media_materializer``, ``sticker_asset``, ``channel_resolution``)
  or an explicitly-labelled degraded fallback the caller opted into
  -- never a silent substitution dressed as the real verb.
* **Exactly-once by construction.**  Every envelope carries a
  tenant-scoped dedupe key and a deterministic client message id
  derived from it.  :class:`AdapterExecutor` claims the key in the
  route_router dedupe ledger before the first attempt; a done key
  returns the stored result, an uncertain key refuses a second send,
  only a retryable failure fails over, a definitive refusal and a
  delivery-unknown outcome stop the chain (route_router laws).
  The new bridge verbs additionally dedupe bridge-side on the same
  key, so a retried envelope that reaches the same bridge process
  collapses onto the first reply.
* **Multi-tenant.**  ``tenant_id`` is required on every intent and is
  part of the dedupe key and the envelope; two tenants sending the
  same sticker to the same chat are two sends, and one tenant's
  retry can never suppress another tenant's message.  No
  owner-only assumptions: group admins are principals in their own
  groups, exactly as the departments already model it.
* **Fake transport only in tests.**  Nothing here opens a socket.
  The executor takes an injected ``transport(envelope)``; production
  wiring passes a callable that hands ``envelope.bridge_cmd`` to the
  WhatsApp adapter's ``_send_cmd`` (or the Telegram/Discord adapter
  method named in the envelope) and classifies the reply.

Route ids: ``wa-baileys`` / ``wa-whatsmeow`` / ``wa-cloud`` (from
:mod:`.wa_routes`), ``tg-bot`` / ``tg-userbot``, ``discord-bot``.
Cross-platform failover only happens when the caller names more than
one platform -- a WhatsApp group message does not silently become a
Telegram message because Baileys hiccuped.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Protocol

from . import wa_routes
from .route_router import (
    Attempt,
    DuplicateDeliveryError,
    InMemoryDedupeLedger,
    NoRouteError,
    RouteHealth,
    RouteResult,
    SendOutcome,
)
from .wa_routes import Support

__all__ = [
    "Support",
    "AdapterError",
    "CapabilityRefusal",
    "RouteDescriptor",
    "ROUTES",
    "route_descriptor",
    "IntentSpec",
    "Envelope",
    "CapabilityCell",
    "INTENTS",
    "capability_cell",
    "capability_matrix",
    "matrix_errors",
    "make_intent",
    "sticker_reaction_intent",
    "emoji_reaction_intent",
    "channel_annotate_intent",
    "chat_theme_intent",
    "sound_sticker_intent",
    "birthday_text_intent",
    "birthday_cake_reaction_intent",
    "birthday_cake_sticker_intent",
    "richmsg_intent",
    "translate",
    "plan",
    "explain_plan",
    "AdapterExecutor",
    "FakeTransport",
    "MediaMaterializer",
    "DictMaterializer",
    "validate_bridge_cmd",
    "BRIDGE_VERBS",
    "StickerTransportAdapter",
    "ThemeTransportAdapter",
    "AudioStickerTransportAdapter",
    "BirthdayTransportAdapter",
    "RichMsgTransportAdapter",
]


class AdapterError(ValueError):
    """Malformed intent/spec -- caller bug, refused before routing."""


class CapabilityRefusal(AdapterError):
    """No honest route (or a named seam is unfilled).

    Carries the fallback/remedy so the caller can say the true thing
    to the user instead of inventing a success.
    """

    def __init__(self, message: str, *, fallback: str = "",
                 seam: str = "") -> None:
        super().__init__(message)
        self.fallback = fallback
        self.seam = seam


# ── routes ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RouteDescriptor:
    id: str
    platform: str            # whatsapp | telegram | discord
    transport: str           # baileys | whatsmeow | wa-cloud | tg-bot | tg-userbot | discord
    programmable: bool = True
    available: bool = True   # provisioned (Cloud API is not, today)
    chat_kinds: frozenset[str] = frozenset({"dm", "group", "channel"})
    cost_per_message: float = 0.0
    base_latency_ms: float = 400.0
    notes: str = ""


def _wa_descriptors() -> tuple[RouteDescriptor, ...]:
    return tuple(RouteDescriptor(
        id=r.id, platform="whatsapp", transport=r.transport,
        programmable=r.programmable, available=r.available,
        chat_kinds=r.chat_kinds, cost_per_message=r.cost_per_message,
        base_latency_ms=r.base_latency_ms, notes=r.notes)
        for r in wa_routes.WA_ROUTES)


ROUTES: tuple[RouteDescriptor, ...] = _wa_descriptors() + (
    RouteDescriptor(
        id="tg-bot", platform="telegram", transport="tg-bot",
        base_latency_ms=300.0,
        notes="Bot API adapter (telegram.py TelegramBotAdapter): "
              "setMessageReaction/sendPoll/sendLocation/sendContact/"
              "sendInvoice/sendSticker-shaped media; standard "
              "reaction set only; no wallpaper/theme verb"),
    RouteDescriptor(
        id="tg-userbot", platform="telegram", transport="tg-userbot",
        base_latency_ms=350.0,
        notes="MTProto userbot adapter (telegram.py TelegramAdapter): "
              "SendReactionRequest any emoji, InputMediaPoll/Geo/"
              "Contact; wallpaper/theme is MTProto-shaped but has "
              "no adapter verb yet (named seam)"),
    RouteDescriptor(
        id="discord-bot", platform="discord", transport="discord",
        base_latency_ms=300.0,
        notes="discord.py adapter: send/send_media/react (any unicode "
              "emoji); embeds/components/polls have no adapter verb "
              "yet, so rich forms degrade to labelled text/media"),
)

_ROUTE_BY_ID = {r.id: r for r in ROUTES}


def route_descriptor(route_id: str) -> RouteDescriptor:
    try:
        return _ROUTE_BY_ID[route_id]
    except KeyError:
        raise AdapterError(
            f"unknown route {route_id!r} "
            f"(known: {', '.join(_ROUTE_BY_ID)})") from None


# ── intents ───────────────────────────────────────────────────────────

#: Department intents this layer translates.  Richmsg kinds ride as
#: ``richmsg.<kind>`` for every builder kind in richmsg.core.
RICHMSG_KINDS = (
    "request_payment", "order", "product", "interactive", "list",
    "template", "location", "live_location", "contact", "poll",
    "event", "document", "view_once", "ephemeral",
)

INTENTS: tuple[str, ...] = (
    "stickers.sticker_reaction",
    "stickers.emoji_reaction",
    "stickers.channel_annotate",
    "themes.chat_theme",
    "audiosticker.sound_sticker",
    "birthdays.wish_text",
    "birthdays.cake_reaction",
    "birthdays.cake_sticker",
) + tuple(f"richmsg.{k}" for k in RICHMSG_KINDS)


@dataclass(frozen=True)
class IntentSpec:
    """One department intent, tenant-scoped, platform-agnostic.

    ``payload`` is the department's own spec dict (sticker payload,
    theme spec, richmsg spec, birthday intent, ...).  ``chat_id`` is
    the platform chat identity (WA JID / TG chat id / Discord channel
    id); ``chat_kind`` is dm|group|channel|status|broadcast.
    ``idempotency_key`` is the department's stable key when it has
    one (stickers sequence step, birthday wish); absent, a
    deterministic key is derived from tenant+intent+chat+payload, so
    an accidental double-submit of the identical intent dedupes
    while a deliberate different send does not.
    """

    tenant_id: str
    department: str
    intent: str
    chat_id: str
    chat_kind: str = "dm"
    platform: str = "whatsapp"
    payload: Mapping[str, Any] = field(default_factory=dict)
    principal_id: str = ""
    idempotency_key: str = ""
    fallback_text: str = ""
    fallback_emoji: str = ""

    def __post_init__(self) -> None:
        if not str(self.tenant_id or "").strip():
            raise AdapterError(
                "tenant_id is required (multi-tenant: no send "
                "without a tenant)")
        if self.intent not in INTENTS:
            raise AdapterError(
                f"unknown department intent {self.intent!r} "
                f"(known: {', '.join(INTENTS)})")
        if not str(self.chat_id or "").strip():
            raise AdapterError(f"{self.intent} needs a chat_id")

    @property
    def dedupe_key(self) -> str:
        if self.idempotency_key:
            material = (f"{self.tenant_id}|{self.intent}|"
                        f"id:{self.idempotency_key}")
        else:
            blob = json.dumps(
                _jsonable(dict(self.payload)), sort_keys=True,
                default=str)
            material = (f"{self.tenant_id}|{self.intent}|"
                        f"{self.platform}:{self.chat_id}|"
                        f"sha256:{hashlib.sha256(blob.encode()).hexdigest()}")
        return "w26:" + hashlib.sha256(material.encode()).hexdigest()[:40]

    @property
    def client_message_id(self) -> str:
        """Deterministic stanza/message id derived from the dedupe
        key: a bridge that honors caller ids (channel_send shape,
        the new wave-26 verbs) collapses a retry onto one wire id."""
        return hashlib.sha256(
            self.dedupe_key.encode()).hexdigest()[:24].upper()


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()
                if not str(k).startswith("_blob")}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (bytes, bytearray)):
        return {"sha256": hashlib.sha256(bytes(value)).hexdigest(),
                "bytes": len(value)}
    return value


def make_intent(intent: str, *, tenant_id: str, chat_id: str,
                payload: Mapping[str, Any] | None = None,
                **kwargs: Any) -> IntentSpec:
    department = intent.split(".", 1)[0]
    return IntentSpec(tenant_id=tenant_id, department=department,
                      intent=intent, chat_id=chat_id,
                      payload=dict(payload or {}), **kwargs)


# -- department intent constructors (the shapes departments emit) -----


def _target_fields(target: Any) -> dict[str, Any]:
    """Normalize a stickers Target / quoted-key dict / plain dict."""
    if isinstance(target, Mapping):
        key = target.get("key") if isinstance(
            target.get("key"), Mapping) else target
        return {
            "remote_jid": key.get("remoteJid") or target.get("remote_jid"),
            "message_id": key.get("id") or target.get("message_id"),
            "participant": key.get("participant") or target.get("participant"),
            "from_me": bool(key.get("fromMe", target.get("from_me", False))),
            "channel_code": target.get("channel_code"),
            "surface": target.get("surface"),
        }
    surface = getattr(target, "surface", None)
    return {
        "remote_jid": getattr(target, "remote_jid", None),
        "message_id": getattr(target, "message_id", None),
        "participant": getattr(target, "participant", None),
        "from_me": bool(getattr(target, "from_me", False)),
        "channel_code": getattr(target, "channel_code", None),
        "surface": getattr(surface, "value", surface),
    }


def _chat_kind_for_jid(jid: str) -> str:
    return wa_routes.jid_kind(jid) if jid else "dm"


def sticker_reaction_intent(*, tenant_id: str, target: Any,
                            payload: Mapping[str, Any],
                            sticker_path: str = "",
                            sticker_media_ref: str = "",
                            platform: str = "whatsapp",
                            chat_id: str = "", chat_kind: str = "",
                            **kwargs: Any) -> IntentSpec:
    """Stickers department: react to a message with a saved sticker.

    ``payload`` is ``stickers.payload.build_sticker_reaction_payload``
    output.  The sticker bytes travel by path/ref -- the bridge
    uploads them; bytes never ride inside a JSON envelope.
    """
    t = _target_fields(target)
    if platform == "whatsapp" and not t["remote_jid"]:
        raise CapabilityRefusal(
            "sticker reaction target is unresolved (channel invite "
            f"code {t['channel_code']!r} has no known newsletter "
            "JID); refusing to guess a destination",
            fallback="resolve the invite via channel_resolve first",
            seam="channel_resolution")
    body = dict(payload)
    body.update({"target": t, "sticker_path": sticker_path,
                 "sticker_media_ref": sticker_media_ref})
    return make_intent(
        "stickers.sticker_reaction", tenant_id=tenant_id,
        chat_id=chat_id or t["remote_jid"] or "",
        chat_kind=chat_kind or _chat_kind_for_jid(t["remote_jid"] or ""),
        platform=platform, payload=body, **kwargs)


def emoji_reaction_intent(*, tenant_id: str, chat_id: str,
                          message_id: str, emoji: str,
                          key: Mapping[str, Any] | None = None,
                          **kwargs: Any) -> IntentSpec:
    if not message_id:
        raise AdapterError("emoji reaction needs a message_id")
    return make_intent(
        "stickers.emoji_reaction", tenant_id=tenant_id,
        chat_id=chat_id,
        payload={"message_id": str(message_id), "emoji": str(emoji),
                 "key": dict(key) if key else None}, **kwargs)


def channel_annotate_intent(*, tenant_id: str, channel_jid: str,
                            server_id: str, emoji: str = "",
                            sticker_path: str = "",
                            sticker_media_ref: str = "",
                            **kwargs: Any) -> IntentSpec:
    if not str(server_id or "").strip():
        raise AdapterError(
            "channel annotate needs the post server_id (the number "
            "at the end of the channel post link)")
    return make_intent(
        "stickers.channel_annotate", tenant_id=tenant_id,
        chat_id=channel_jid, chat_kind="channel",
        payload={"server_id": str(server_id), "emoji": str(emoji),
                 "sticker_path": sticker_path,
                 "sticker_media_ref": sticker_media_ref}, **kwargs)


def chat_theme_intent(*, tenant_id: str, chat_id: str,
                      spec: Mapping[str, Any] | None = None,
                      setting: Any = None, wire_bytes: bytes = b"",
                      **kwargs: Any) -> IntentSpec:
    """Themes department: apply a ChatThemeSetting.

    Accepts the bridge spec dict (``themes.wire.setting_to_spec``),
    a ``ThemeSetting`` (converted via that same function), and/or
    the hand-encoded wire bytes.  At least one form is required;
    the wire hex is what a raw-relay bridge verb ships when its
    proto carries the type.
    """
    body: dict[str, Any] = {}
    if setting is not None:
        from ...themes.wire import setting_to_spec
        body["spec"] = setting_to_spec(setting)
    elif spec is not None:
        body["spec"] = dict(spec)
    if wire_bytes:
        body["wire_hex"] = bytes(wire_bytes).hex()
    elif isinstance(body.get("spec"), Mapping) \
            and body["spec"].get("wire_hex"):
        body["wire_hex"] = str(body["spec"]["wire_hex"])
    if not body.get("spec") and not body.get("wire_hex"):
        raise AdapterError(
            "chat theme intent needs a spec, a ThemeSetting, or "
            "wire bytes")
    kwargs.setdefault("chat_kind", _chat_kind_for_jid(chat_id))
    return make_intent("themes.chat_theme", tenant_id=tenant_id,
                       chat_id=chat_id, payload=body, **kwargs)


def sound_sticker_intent(*, tenant_id: str, chat_id: str,
                         sticker_path: str = "", audio_path: str = "",
                         audio_seconds: float = 0.0,
                         session_id: str = "",
                         proto_sha256: str = "",
                         **kwargs: Any) -> IntentSpec:
    """Audiosticker department: sticker + nested audio (field 26).

    The bridges already implement the sound-sticker send
    (``send_media`` with ``media_kind=sticker`` + ``audio_path``:
    two uploads, audio nested on StickerMessage field 26).  The
    department's future-proof proto bytes are *not* what the bridge
    ships -- it rebuilds the message from the two uploads -- so the
    adapter carries the proto hash as provenance and routes the
    media paths.  Bytes-only callers go through a materializer
    (see :class:`AudioStickerTransportAdapter`).
    """
    if not sticker_path or not audio_path:
        raise CapabilityRefusal(
            "sound sticker needs sticker and audio media paths "
            "(bridges upload both; bytes do not ride JSON)",
            fallback="materialize the WebP/OGG bytes to disk first",
            seam="media_materializer")
    return make_intent(
        "audiosticker.sound_sticker", tenant_id=tenant_id,
        chat_id=chat_id,
        payload={"sticker_path": sticker_path,
                 "audio_path": audio_path,
                 "audio_seconds": float(audio_seconds or 0),
                 "session_id": session_id,
                 "proto_sha256": proto_sha256}, **kwargs)


def birthday_text_intent(*, tenant_id: str, chat_id: str, text: str,
                         birthday_intent: Mapping[str, Any] | None = None,
                         **kwargs: Any) -> IntentSpec:
    if not str(text or "").strip():
        raise AdapterError("birthday wish text is empty")
    return make_intent(
        "birthdays.wish_text", tenant_id=tenant_id, chat_id=chat_id,
        payload={"text": str(text),
                 "birthday_intent": dict(birthday_intent or {})},
        **kwargs)


def birthday_cake_reaction_intent(
        *, tenant_id: str, chat_id: str,
        intent: Mapping[str, Any],
        target_message_id: str = "", **kwargs: Any) -> IntentSpec:
    """Cake reaction hook (``birthdays.intents.cake_reaction_intent``).

    Without a target message there is nothing to react *to*; the
    envelope then degrades (only with caller opt-in) to sending the
    fallback text -- labelled degraded, never a fake reaction.
    """
    kwargs.setdefault("fallback_text",
                      str(intent.get("fallback_text") or "🎂"))
    return make_intent(
        "birthdays.cake_reaction", tenant_id=tenant_id,
        chat_id=chat_id,
        payload={"emoji": str(intent.get("reaction") or "🎂"),
                 "message_id": target_message_id
                 or str(intent.get("target_message_id") or ""),
                 "birthday_intent": dict(intent)}, **kwargs)


def birthday_cake_sticker_intent(
        *, tenant_id: str, chat_id: str,
        intent: Mapping[str, Any], sticker_path: str = "",
        **kwargs: Any) -> IntentSpec:
    """Cake sticker hook.  The hook names a pack/style, not an
    asset; without a rendered ``sticker_path`` this is the named
    ``sticker_asset`` seam (degraded text only on opt-in)."""
    kwargs.setdefault("fallback_text",
                      str(intent.get("fallback_text") or "🎂🎉"))
    return make_intent(
        "birthdays.cake_sticker", tenant_id=tenant_id,
        chat_id=chat_id,
        payload={"sticker_path": sticker_path,
                 "sticker_hook": dict(intent.get("sticker_hook") or {}),
                 "birthday_intent": dict(intent)}, **kwargs)


def richmsg_intent(*, tenant_id: str, chat_id: str,
                   spec: Mapping[str, Any],
                   document_path: str = "", **kwargs: Any) -> IntentSpec:
    """Richmsg department spec (``richmsg.core`` builders).

    The creative/test in-card label is re-verified here
    (``assert_label_intact``): an adapter must never be the place a
    labelled card becomes an unlabelled one.  ``send_payment`` is
    spec-only by department law and is refused outright.
    """
    kind = str(spec.get("kind") or "")
    if kind == "send_payment":
        raise CapabilityRefusal(
            "send_payment is spec-only (real money movement); the "
            "adapter will not route it to any bridge",
            fallback="request_payment (labelled) or a human send")
    if kind not in RICHMSG_KINDS:
        raise AdapterError(f"unknown richmsg kind {kind!r}")
    from ...richmsg.core import assert_label_intact
    assert_label_intact(dict(spec))
    guard = (spec.get("meta") or {}).get("guard") or {}
    if guard.get("mode") == "real" and not (
            (spec.get("meta") or {}).get("consent_context")):
        raise CapabilityRefusal(
            "real-mode richmsg spec carries no consent context; "
            "refusing to route it",
            fallback="rebuild with consent_context or labelled mode")
    return make_intent(
        f"richmsg.{kind}", tenant_id=tenant_id, chat_id=chat_id,
        payload={"spec": _jsonable(dict(spec)),
                 "document_path": document_path}, **kwargs)


# ── capability matrix ─────────────────────────────────────────────────

S, P, U, V = (Support.SUPPORTED, Support.PARTIAL,
              Support.UNSUPPORTED, Support.UNVERIFIED)


@dataclass(frozen=True)
class CapabilityCell:
    intent: str
    route_id: str
    support: Support
    evidence: str
    remedy: str = ""


# WA verdicts owned by wa_routes: intent -> feature id.
_WA_FEATURE = {
    "stickers.sticker_reaction": "sticker_react",
    "stickers.emoji_reaction": "reactions",
    "stickers.channel_annotate": "channel_annotate",
    "birthdays.cake_reaction": "reactions",
    "richmsg.poll": "polls",
    "richmsg.interactive": "lists_buttons",
    "richmsg.list": "lists_buttons",
    "richmsg.view_once": "view_once",
}

# Local cells: intent -> route_id -> (support, evidence, remedy).
# WA cells not in _WA_FEATURE, plus every TG/Discord cell.  Evidence
# names the mechanism in this repo; nothing here claims live proof
# that has not happened.
_LOCAL: dict[str, dict[str, tuple[Support, str, str]]] = {
    "stickers.sticker_reaction": {
        "tg-bot": (P, "no sticker-reaction verb in Bot API adapter; "
                      "degrades to emoji reaction or sticker reply",
                   "emoji reaction (fallback_emoji) or quote-reply "
                   "with the sticker"),
        "tg-userbot": (P, "MTProto reactions are emoji/custom-emoji; "
                          "no sticker-as-reaction shape in adapter",
                       "emoji reaction or sticker reply"),
        "discord-bot": (P, "Discord reactions are emoji/custom-emoji; "
                           "a sticker rides as a reply message",
                        "emoji reaction or sticker reply"),
    },
    "stickers.emoji_reaction": {
        "tg-bot": (S, "setMessageReaction in telegram.py bot adapter "
                      "(standard reaction set)", ""),
        "tg-userbot": (S, "SendReactionRequest in telegram.py "
                          "userbot adapter (any emoji)", ""),
        "discord-bot": (S, "message.add_reaction in discord.py "
                           "adapter (any unicode emoji)", ""),
    },
    "stickers.channel_annotate": {
        "tg-bot": (P, "channel post reaction via setMessageReaction "
                      "where the bot may react; no sticker form",
                   "emoji reaction on the post"),
        "tg-userbot": (P, "SendReactionRequest on the channel post; "
                          "no sticker form", "emoji reaction"),
        "discord-bot": (P, "reaction on the announcement message; "
                           "no sticker form", "emoji reaction"),
    },
    "themes.chat_theme": {
        "wa-baileys": (V, "wave26 chat_theme verb relays the spec/"
                          "wire bytes only if the pinned Baileys "
                          "proto carries chatThemeSetting (upstream "
                          "does not; a vendored fork does) -- the "
                          "verb refuses honestly when absent",
                       "pin the vendored Baileys fork (themes/"
                       "routes.py) and prove live, or use whatsmeow"),
        "wa-whatsmeow": (V, "wave26 chat_theme verb unmarshals the "
                            "hand-encoded wire bytes into the "
                            "whatsmeow message; whether the pinned "
                            "proto carries ChatThemeSetting and the "
                            "stanza attributes suffice is unproven",
                         "prove live on a test group; bump the "
                         "whatsmeow pin if the type is absent"),
        "wa-cloud": (U, "Cloud API has no chat-theme message type",
                     "linked-device route (Baileys/whatsmeow)"),
        "tg-bot": (U, "Bot API has no chat wallpaper/theme verb",
                   "userbot wallpaper seam, or tell the user themes "
                   "are WhatsApp-only here"),
        "tg-userbot": (V, "MTProto setChatWallpaper-shaped verb is "
                          "believed to exist; no adapter verb yet "
                          "(themes/routes.py TG_PARITY)",
                       "implement the MTProto wallpaper verb and "
                       "prove it; until then refuse, never fake"),
        "discord-bot": (U, "Discord has no per-channel theme/"
                           "wallpaper surface for bots",
                        "no route; say so"),
    },
    "audiosticker.sound_sticker": {
        "wa-baileys": (P, "send_media sound-sticker path in "
                          "whatsapp-bridge.mjs (field-26 patch + "
                          "two uploads); live render proof owed",
                       "sticker and voice note as two sends"),
        "wa-whatsmeow": (P, "send_media sound-sticker path in "
                            "gobridge (StickerMessage.Audio field "
                            "26, two uploads); live proof owed",
                         "sticker and voice note as two sends"),
        "wa-cloud": (U, "Cloud sticker messages carry no nested "
                        "audio", "sticker + voice note as two sends"),
        "tg-bot": (P, "no audio-sticker form; degrades to sticker "
                      "then voice note (two steps, labelled)",
                   "two-step sticker+voice"),
        "tg-userbot": (P, "same two-step degradation as tg-bot",
                       "two-step sticker+voice"),
        "discord-bot": (P, "no audio-sticker form; sticker/media "
                           "then audio attachment (two steps)",
                        "two-step media+audio"),
    },
    "birthdays.wish_text": {
        "wa-baileys": (S, "bridge send verb (whatsapp.py send)", ""),
        "wa-whatsmeow": (S, "bridge send verb (gobridge cmdSend)", ""),
        "wa-cloud": (P, "template/24h-window text, DM only, route "
                        "not provisioned",
                     "linked-device route, or provision Cloud"),
        "tg-bot": (S, "sendMessage via telegram.py bot adapter", ""),
        "tg-userbot": (S, "send via telegram.py userbot adapter", ""),
        "discord-bot": (S, "send via discord.py adapter", ""),
    },
    "birthdays.cake_reaction": {
        "tg-bot": (S, "setMessageReaction 🎂 (standard set)", ""),
        "tg-userbot": (S, "SendReactionRequest 🎂", ""),
        "discord-bot": (S, "add_reaction 🎂", ""),
    },
    "birthdays.cake_sticker": {
        "wa-baileys": (P, "send_media sticker; silent stickers on "
                          "the Baileys rung still go out as images "
                          "(bridge comment), sound form is a real "
                          "StickerMessage",
                       "whatsmeow route, or fallback text"),
        "wa-whatsmeow": (S, "send_media media_kind=sticker builds "
                            "a StickerMessage (gobridge)", ""),
        "wa-cloud": (P, "sticker by media id/link after upload; "
                        "route not provisioned",
                     "linked-device route"),
        "tg-bot": (P, "sticker via send_media-shaped upload; no "
                      "dedicated sendSticker adapter verb yet",
                   "fallback text or media send"),
        "tg-userbot": (P, "sticker via media send; no dedicated "
                          "verb yet", "fallback text"),
        "discord-bot": (P, "guild sticker needs a sticker id; a "
                           "rendered asset rides as media",
                        "fallback text or media send"),
    },
}

# Richmsg WA cells.  Catalog provenance is unverified, so the best
# grade is partial (existing bridge verb or wave26 richmsg verb with
# a runtime proto gate), except Cloud template (officially shaped,
# still gated by route availability).
_RICH_WA: dict[str, dict[str, tuple[Support, str, str]]] = {
    "request_payment": {
        "wa-baileys": (P, "wave26 richmsg verb constructs "
                          "requestPaymentMessage only if the pinned "
                          "proto carries it; catalog claim "
                          "unverified, label preserved",
                       "labelled text card"),
        "wa-whatsmeow": (P, "wave26 richmsg verb, same proto gate "
                            "via reflection", "labelled text card"),
        "wa-cloud": (U, "no payment-request message type in Cloud "
                        "API", "labelled text card"),
    },
    "order": {
        "wa-baileys": (P, "wave26 richmsg verb, orderMessage proto "
                          "gate", "labelled text card"),
        "wa-whatsmeow": (P, "wave26 richmsg verb, proto gate",
                            "labelled text card"),
        "wa-cloud": (P, "commerce order/product messages exist in "
                        "the official shape; route not provisioned",
                     "labelled text card"),
    },
    "product": {
        "wa-baileys": (P, "wave26 richmsg verb, productMessage "
                          "proto gate; catalog writes ride Baileys",
                       "product card as media + text"),
        "wa-whatsmeow": (P, "wave26 richmsg verb, proto gate",
                            "media + text card"),
        "wa-cloud": (P, "product messages in official shape; not "
                        "provisioned", "media + text card"),
    },
    "template": {
        "wa-baileys": (P, "wave26 richmsg verb, templateMessage "
                          "proto gate (unofficial rendering "
                          "unproven)", "plain text of the params"),
        "wa-whatsmeow": (P, "wave26 richmsg verb, proto gate",
                            "plain text of the params"),
        "wa-cloud": (S, "official template messages are the Cloud "
                        "API's documented shape (route availability "
                        "still gates the pick)", ""),
    },
    "location": {
        "wa-baileys": (S, "bridge send_location verb", ""),
        "wa-whatsmeow": (S, "bridge send_location verb", ""),
        "wa-cloud": (P, "location message type exists; route not "
                        "provisioned", "linked-device route"),
    },
    "live_location": {
        "wa-baileys": (P, "wave26 richmsg verb, liveLocationMessage "
                          "proto gate; updates need a follow-up "
                          "verb (named seam)", "static location pin"),
        "wa-whatsmeow": (P, "wave26 richmsg verb, proto gate",
                            "static location pin"),
        "wa-cloud": (U, "no live-location type in Cloud API",
                     "static location pin"),
    },
    "contact": {
        "wa-baileys": (S, "bridge send_contact verb", ""),
        "wa-whatsmeow": (S, "bridge send_contact verb", ""),
        "wa-cloud": (P, "contacts message type exists; not "
                        "provisioned", "linked-device route"),
    },
    "event": {
        "wa-baileys": (P, "wave26 richmsg verb, eventMessage proto "
                          "gate", "text event card + poll for RSVP"),
        "wa-whatsmeow": (P, "wave26 richmsg verb, proto gate",
                            "text event card + poll"),
        "wa-cloud": (U, "no event message type in Cloud API",
                     "text event card"),
    },
    "document": {
        "wa-baileys": (S, "bridge send_media document path", ""),
        "wa-whatsmeow": (S, "bridge send_media document path", ""),
        "wa-cloud": (P, "document message type exists; not "
                        "provisioned", "linked-device route"),
    },
    "ephemeral": {
        "wa-baileys": (P, "disappearing timer is a chat setting "
                          "(chat_disappear verb), not a per-message "
                          "wrap the bridge builds today",
                       "set the chat timer, then send"),
        "wa-whatsmeow": (P, "same chat-timer truth as Baileys",
                           "set the chat timer, then send"),
        "wa-cloud": (U, "no disappearing control in Cloud API",
                     "manual delete inside its window"),
    },
}

# Richmsg TG/Discord cells (parity.py shapes TG; Discord degrades).
_RICH_TG_DC: dict[str, tuple[tuple[Support, str, str],
                               tuple[Support, str, str]]] = {
    # kind: ((tg-bot, tg-userbot shared note), discord)
    "request_payment": (
        (P, "sendInvoice spec via richmsg.parity (label carried); "
            "provider token/payload is route wiring, invoice "
            "adapter verb exists for Stars", "labelled text card"),
        (U, "Discord has no payment-request/invoice surface for "
            "bots", "labelled text card")),
    "order": (
        (P, "sendInvoice spec via parity; label carried",
         "labelled text card"),
        (U, "no order surface", "labelled text card")),
    "product": (
        (P, "sendInvoice spec via parity", "media + text card"),
        (P, "embed-shaped card degrades to labelled text/media "
            "(no embed adapter verb yet)", "text card")),
    "interactive": (
        (S, "sendMessage + inline_keyboard via parity", ""),
        (P, "components have no adapter verb yet; buttons degrade "
            "to numbered text lines", "numbered text options")),
    "list": (
        (P, "flattened to inline_keyboard via parity (no native "
            "list sections)", "inline keyboard"),
        (P, "select menus have no adapter verb yet; numbered text",
         "numbered text options")),
    "template": (
        (P, "params inlined as text via parity (no template "
            "concept)", "plain text"),
        (P, "params inlined as text", "plain text")),
    "location": (
        (S, "sendLocation (bot) / InputMediaGeoPoint (userbot) "
            "adapter verbs", ""),
        (P, "no location verb; coordinates as text/link",
         "text coordinates")),
    "live_location": (
        (P, "sendLocation live_period shape via parity; adapter "
            "verb is static-pin today", "static pin + updates"),
        (U, "no live-location surface", "static text pin")),
    "contact": (
        (S, "sendContact / InputMediaContact adapter verbs", ""),
        (P, "vCard as text/attachment", "text contact card")),
    "poll": (
        (S, "sendPoll / InputMediaPoll adapter verbs", ""),
        (P, "native Discord polls have no adapter verb yet; "
            "numbered options + reactions", "text poll")),
    "event": (
        (P, "text event card via parity (no native RSVP message)",
         "text + poll"),
        (P, "scheduled events have no adapter verb yet; text card",
         "text card")),
    "document": (
        (S, "sendDocument-shaped media send", ""),
        (S, "send_media attachment", "")),
    "view_once": (
        (U, "Telegram has no view-once message form for bots/"
            "userbots here", "self-destruct timer media, or refuse"),
        (U, "Discord has no view-once form", "refuse honestly")),
    "ephemeral": (
        (P, "auto-delete timer is a chat setting, not a message "
            "wrap in the adapter", "set chat auto-delete"),
        (U, "no ephemeral message form for bots",
         "delete after send (own message)")),
}


def capability_cell(intent: str, route_id: str) -> CapabilityCell:
    """The honest verdict for one intent on one route."""
    if intent not in INTENTS:
        raise AdapterError(f"unknown department intent {intent!r}")
    route = route_descriptor(route_id)
    if route.platform == "whatsapp" and intent in _WA_FEATURE:
        cell = wa_routes.cell_for(_WA_FEATURE[intent], route_id)
        return CapabilityCell(intent, route_id, cell.support,
                              cell.evidence, cell.remedy)
    if intent.startswith("richmsg."):
        kind = intent.split(".", 1)[1]
        if route.platform == "whatsapp":
            # poll/interactive/list/view_once already returned via
            # _WA_FEATURE above.
            support, evidence, remedy = _RICH_WA[kind][route_id]
            return CapabilityCell(intent, route_id, support,
                                  evidence, remedy)
        tg_cell, dc_cell = _RICH_TG_DC[kind]
        support, evidence, remedy = (
            tg_cell if route.platform == "telegram" else dc_cell)
        return CapabilityCell(intent, route_id, support, evidence,
                              remedy)
    support, evidence, remedy = _LOCAL[intent][route_id]
    return CapabilityCell(intent, route_id, support, evidence, remedy)


def capability_matrix() -> tuple[CapabilityCell, ...]:
    return tuple(capability_cell(intent, route.id)
                 for intent in INTENTS for route in ROUTES
                 if route.programmable)


def matrix_errors() -> tuple[str, ...]:
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for cell in capability_matrix():
        key = (cell.intent, cell.route_id)
        if key in seen:
            errors.append(f"duplicate cell {key}")
        seen.add(key)
        if not cell.evidence.strip():
            errors.append(f"unexplained cell {key}")
        if cell.support is not Support.SUPPORTED \
                and not cell.remedy.strip():
            errors.append(f"unremedied {cell.support.value} cell {key}")
    for intent in INTENTS:
        for route in ROUTES:
            if route.programmable and (intent, route.id) not in seen:
                errors.append(f"missing cell {(intent, route.id)}")
    return tuple(errors)


# ── envelope ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Envelope:
    """One route-shaped send: bridge cmd + capability verdict.

    ``bridge_cmd`` is the exact JSON-lines command for a WA bridge,
    or an adapter-call dict (``{"method": ..., "args": {...}}``) for
    Telegram/Discord.  ``steps`` carries multi-send degradations
    (audiosticker on TG/Discord) as ordered sub-commands; the
    envelope is still one dedupe unit.
    """

    tenant_id: str
    department: str
    intent: str
    platform: str
    route_id: str
    chat_id: str
    chat_kind: str
    verb: str
    bridge_cmd: Mapping[str, Any]
    dedupe_key: str
    client_message_id: str
    support: Support
    evidence: str
    fallback: str = ""
    degraded_from: str = ""
    warnings: tuple[str, ...] = ()
    steps: tuple[Mapping[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "department": self.department,
            "intent": self.intent,
            "platform": self.platform,
            "route": self.route_id,
            "chat": self.chat_id,
            "chat_kind": self.chat_kind,
            "verb": self.verb,
            "bridge_cmd": _jsonable(dict(self.bridge_cmd)),
            "dedupe_key": self.dedupe_key,
            "client_message_id": self.client_message_id,
            "support": self.support.value,
            "evidence": self.evidence,
            "fallback": self.fallback,
            "degraded_from": self.degraded_from,
            "warnings": list(self.warnings),
            "steps": [_jsonable(dict(s)) for s in self.steps],
        }


# ── translation ───────────────────────────────────────────────────────

#: Bridge verbs this layer emits for WhatsApp.  ``sticker_react`` /
#: ``chat_theme`` / ``richmsg`` are the wave-26 verbs; the rest are
#: existing bridge verbs (send/send_media/react/channel_react/
#: send_poll/send_location/send_contact/chat_disappear).
BRIDGE_VERBS = frozenset({
    "send", "send_media", "react", "channel_react", "send_poll",
    "send_location", "send_contact", "chat_disappear",
    "sticker_react", "chat_theme", "richmsg", "status_send",
    # Wave-35 invite-link lifecycle: real bridge admin verbs
    # (whatsapp.py group_info/group_revoke_invite/group_join_link).
    "group_info", "group_revoke_invite", "group_join_link",
    # Wave-36/37: channel stats + block/report bridge verbs
    # (whatsapp.py channel_info/fetch_channel_posts/block_user;
    # report_contact shape unprobed, labelled on the cmd).
    "channel_info", "channel_fetch", "blocklist",
    "report_contact",
})

_RICH_PROTO_FIELD = {
    "request_payment": "requestPaymentMessage",
    "order": "orderMessage",
    "product": "productMessage",
    "template": "templateMessage",
    "live_location": "liveLocationMessage",
    "event": "eventMessage",
}


def _envelope(intent: IntentSpec, route: RouteDescriptor,
              cell: CapabilityCell, verb: str,
              cmd: dict[str, Any], *, degraded_from: str = "",
              warnings: Iterable[str] = (),
              steps: Iterable[Mapping[str, Any]] = ()) -> Envelope:
    cmd = dict(cmd)
    # Every bridge command carries the exactly-once anchors; verbs
    # that predate wave 26 ignore unknown fields, the new verbs
    # dedupe on dedupe_key and honor client_message_id.
    cmd.setdefault("dedupe_key", intent.dedupe_key)
    cmd.setdefault("client_message_id", intent.client_message_id)
    cmd.setdefault("tenant_id", intent.tenant_id)
    return Envelope(
        tenant_id=intent.tenant_id, department=intent.department,
        intent=intent.intent, platform=route.platform,
        route_id=route.id, chat_id=intent.chat_id,
        chat_kind=intent.chat_kind, verb=verb, bridge_cmd=cmd,
        dedupe_key=intent.dedupe_key,
        client_message_id=intent.client_message_id,
        support=cell.support, evidence=cell.evidence,
        fallback=cell.remedy, degraded_from=degraded_from,
        warnings=tuple(warnings), steps=tuple(steps))


def _wa_chat(intent: IntentSpec) -> str:
    return wa_routes.normalize_jid(intent.chat_id).jid


def _parent_key(intent: IntentSpec) -> dict[str, Any]:
    t = dict(intent.payload.get("target") or {})
    return wa_routes.message_key(
        t.get("remote_jid") or intent.chat_id,
        str(t.get("message_id") or ""),
        from_me=bool(t.get("from_me")),
        participant=str(t.get("participant") or ""))


def _translate_wa(intent: IntentSpec, route: RouteDescriptor,
                  cell: CapabilityCell,
                  allow_degraded: bool) -> Envelope:
    p = intent.payload
    chat = _wa_chat(intent)
    kind = intent.intent

    if kind == "stickers.sticker_reaction":
        t = dict(p.get("target") or {})
        if not t.get("message_id"):
            raise AdapterError(
                "sticker reaction needs a parent message id")
        if not (p.get("sticker_path") or p.get("sticker_media_ref")):
            raise CapabilityRefusal(
                "sticker reaction needs the sticker media path/ref "
                "for the bridge upload",
                fallback="emoji reaction", seam="sticker_asset")
        if chat.endswith("@newsletter"):
            # Channel annotation form of the same verb.
            return _envelope(intent, route, cell, "sticker_react", {
                "cmd": "sticker_react", "chat": chat,
                "message_id": str(t["message_id"]),
                "server_id": str(t["message_id"]),
                "key": _parent_key(intent),
                "path": p.get("sticker_path") or "",
                "media_ref": p.get("sticker_media_ref") or "",
                "association_type": 11,
                "payload": _jsonable({k: v for k, v in p.items()
                                      if k != "target"}),
            })
        return _envelope(intent, route, cell, "sticker_react", {
            "cmd": "sticker_react", "chat": chat,
            "message_id": str(t["message_id"]),
            "key": _parent_key(intent),
            "path": p.get("sticker_path") or "",
            "media_ref": p.get("sticker_media_ref") or "",
            "association_type": 11,
            "payload": _jsonable({k: v for k, v in p.items()
                                  if k != "target"}),
        })

    if kind in ("stickers.emoji_reaction", "birthdays.cake_reaction"):
        if not p.get("message_id"):
            if allow_degraded and intent.fallback_text:
                return _envelope(
                    intent, route, cell, "send",
                    {"cmd": "send", "chat": chat,
                     "text": intent.fallback_text},
                    degraded_from=kind,
                    warnings=("no target message to react to; sent "
                              "fallback text instead",))
            raise CapabilityRefusal(
                f"{kind} has no target message_id to react to",
                fallback=intent.fallback_text or "send the emoji "
                         "as text", seam="target_message")
        cmd: dict[str, Any] = {
            "cmd": "react", "chat": chat,
            "message_id": str(p["message_id"]),
            "emoji": str(p.get("emoji") or "")}
        if p.get("key"):
            cmd["key"] = dict(p["key"])
        return _envelope(intent, route, cell, "react", cmd)

    if kind == "stickers.channel_annotate":
        if p.get("sticker_path") or p.get("sticker_media_ref"):
            return _envelope(intent, route, cell, "sticker_react", {
                "cmd": "sticker_react", "chat": chat,
                "message_id": str(p["server_id"]),
                "server_id": str(p["server_id"]),
                "key": {"remoteJid": chat,
                        "id": str(p["server_id"]), "fromMe": False},
                "path": p.get("sticker_path") or "",
                "media_ref": p.get("sticker_media_ref") or "",
                "association_type": 11})
        return _envelope(intent, route, cell, "channel_react", {
            "cmd": "channel_react", "chat": chat,
            "server_id": str(p["server_id"]),
            "emoji": str(p.get("emoji") or "")})

    if kind == "themes.chat_theme":
        return _envelope(intent, route, cell, "chat_theme", {
            "cmd": "chat_theme", "chat": chat,
            "spec": _jsonable(dict(p.get("spec") or {})),
            "wire_hex": str(p.get("wire_hex") or "")},
            warnings=("theme receipt is transport acceptance, not "
                      "proof WhatsApp applied it (sent-unverified)",
                      ))

    if kind == "audiosticker.sound_sticker":
        return _envelope(intent, route, cell, "send_media", {
            "cmd": "send_media", "chat": chat,
            "path": p["sticker_path"], "media_kind": "sticker",
            "audio_path": p["audio_path"],
            "audio_seconds": p.get("audio_seconds") or 0,
            "session_id": p.get("session_id") or "",
            "proto_sha256": p.get("proto_sha256") or ""})

    if kind == "birthdays.wish_text":
        return _envelope(intent, route, cell, "send", {
            "cmd": "send", "chat": chat, "text": p["text"]})

    if kind == "birthdays.cake_sticker":
        if not p.get("sticker_path"):
            if allow_degraded and intent.fallback_text:
                return _envelope(
                    intent, route, cell, "send",
                    {"cmd": "send", "chat": chat,
                     "text": intent.fallback_text},
                    degraded_from=kind,
                    warnings=("cake sticker asset not rendered; "
                              "sent fallback text",))
            raise CapabilityRefusal(
                "cake sticker hook names a pack/style, not an "
                "asset; no rendered sticker_path supplied",
                fallback=intent.fallback_text,
                seam="sticker_asset")
        return _envelope(intent, route, cell, "send_media", {
            "cmd": "send_media", "chat": chat,
            "path": p["sticker_path"], "media_kind": "sticker"})

    if kind.startswith("richmsg."):
        return _translate_rich_wa(intent, route, cell, chat)

    raise AdapterError(f"no WhatsApp translation for {kind}")


def _translate_rich_wa(intent: IntentSpec, route: RouteDescriptor,
                       cell: CapabilityCell, chat: str) -> Envelope:
    p = intent.payload
    spec = dict(p.get("spec") or {})
    fields = dict(spec.get("fields") or {})
    kind = intent.intent.split(".", 1)[1]

    if kind == "poll":
        return _envelope(intent, route, cell, "send_poll", {
            "cmd": "send_poll", "chat": chat,
            "question": fields.get("name") or "",
            "options": [o.get("optionName") for o in
                        fields.get("options") or []],
            "selectable_count":
                fields.get("selectableOptionsCount") or 1})
    if kind == "location":
        return _envelope(intent, route, cell, "send_location", {
            "cmd": "send_location", "chat": chat,
            "latitude": fields.get("degreesLatitude"),
            "longitude": fields.get("degreesLongitude"),
            "name": fields.get("name") or "",
            "address": fields.get("address") or ""})
    if kind == "contact":
        # The bridge verb takes name+phone (+vcard); the spec's
        # vCard carries the phone in its waid -- read it from there
        # (the spec's own field) rather than display text.
        phone = str(fields.get("phone") or "")
        if not phone:
            import re as _re
            match = _re.search(r"waid=(\d+)",
                               str(fields.get("vcard") or ""))
            phone = match.group(1) if match else ""
        return _envelope(intent, route, cell, "send_contact", {
            "cmd": "send_contact", "chat": chat,
            "name": fields.get("displayName") or "",
            "phone": phone,
            "vcard": fields.get("vcard") or ""})
    if kind in ("interactive", "list"):
        # Existing send verb: NativeFlow quick_reply / ListMessage
        # paging is the bridges' own degradation machinery.
        if kind == "interactive":
            buttons = [[b.get("text") or "", b.get("id") or ""]
                       for b in fields.get("buttons") or []]
            return _envelope(intent, route, cell, "send", {
                "cmd": "send", "chat": chat,
                "text": (fields.get("body") or {}).get("text") or "",
                "buttons": [buttons] if buttons else [],
                "buttons_style": "interactive"})
        rows = [[r.get("title") or "", r.get("id") or ""]
                for s in fields.get("sections") or []
                for r in s.get("rows") or []]
        return _envelope(intent, route, cell, "send", {
            "cmd": "send", "chat": chat,
            "text": fields.get("title") or "",
            "buttons": [rows] if rows else [],
            "buttons_style": "list"})
    if kind == "document":
        if not p.get("document_path"):
            raise CapabilityRefusal(
                "richmsg document spec carries no media; the "
                "bridge needs a document_path to upload",
                fallback="send the caption as text",
                seam="media_materializer")
        return _envelope(intent, route, cell, "send_media", {
            "cmd": "send_media", "chat": chat,
            "path": p["document_path"], "media_kind": "document",
            "caption": fields.get("caption") or "",
            "file_name": fields.get("fileName") or "",
            "mimetype": fields.get("mimetype") or ""})
    if kind == "ephemeral":
        return _envelope(intent, route, cell, "chat_disappear", {
            "cmd": "chat_disappear", "chat": chat,
            "expiration_seconds": int(fields.get("expiration") or 0)},
            warnings=("ephemeral is a chat timer setting on "
                      "WhatsApp, not a per-message wrap; the inner "
                      "message still needs its own send",))
    if kind == "view_once":
        inner = dict(fields.get("message") or {})
        inner_fields = dict(inner.get("fields") or {})
        path = p.get("document_path") or inner_fields.get("path") or ""
        if not path:
            raise CapabilityRefusal(
                "view-once wrap needs the inner media path",
                fallback="send normal media with an expiry note",
                seam="media_materializer")
        return _envelope(intent, route, cell, "send_media", {
            "cmd": "send_media", "chat": chat, "path": path,
            "media_kind": inner.get("kind") or "image",
            "view_once": True})
    # request_payment / order / product / template / live_location /
    # event: the wave-26 richmsg verb, proto-gated bridge-side.
    return _envelope(intent, route, cell, "richmsg", {
        "cmd": "richmsg", "chat": chat, "kind": kind,
        "proto_field": _RICH_PROTO_FIELD[kind],
        "proto_name_claim": spec.get("proto_name_claim") or "",
        "provenance": spec.get("provenance") or "",
        "fields": _jsonable(fields),
        "meta": _jsonable(dict(spec.get("meta") or {}))})


def _translate_tg(intent: IntentSpec, route: RouteDescriptor,
                  cell: CapabilityCell,
                  allow_degraded: bool) -> Envelope:
    p = intent.payload
    chat = intent.chat_id
    kind = intent.intent

    def call(method: str, args: dict[str, Any], **kw: Any) -> Envelope:
        return _envelope(intent, route, cell, method,
                         {"method": method, "chat_id": chat,
                          "args": args}, **kw)

    if kind.startswith("richmsg."):
        from ...richmsg.parity import to_telegram
        tg = to_telegram(dict(p.get("spec") or {}))
        method = str(tg.pop("method"))
        gaps = tuple(str(g) for g in tg.pop("gaps", []) or [])
        return call(method, tg, warnings=gaps,
                    degraded_from=kind if gaps else "")
    if kind in ("stickers.emoji_reaction", "birthdays.cake_reaction"):
        if not p.get("message_id"):
            if allow_degraded and intent.fallback_text:
                return call("sendMessage",
                            {"text": intent.fallback_text},
                            degraded_from=kind)
            raise CapabilityRefusal(
                f"{kind} has no target message_id",
                fallback=intent.fallback_text, seam="target_message")
        return call("react", {"message_id": str(p["message_id"]),
                              "emoji": str(p.get("emoji") or "")})
    if kind == "stickers.sticker_reaction":
        if intent.fallback_emoji and p.get("target", {}).get(
                "message_id"):
            return call("react", {
                "message_id": str(p["target"]["message_id"]),
                "emoji": intent.fallback_emoji},
                degraded_from=kind,
                warnings=("Telegram has no sticker-as-reaction; "
                          "emoji reaction instead",))
        if p.get("sticker_path"):
            return call("send_media",
                        {"path": p["sticker_path"],
                         "media_kind": "sticker",
                         "reply_to": str((p.get("target") or {})
                                         .get("message_id") or "")},
                        degraded_from=kind,
                        warnings=("sticker sent as a reply, not a "
                                  "reaction annotation",))
        raise CapabilityRefusal(
            "Telegram sticker reaction needs fallback_emoji or a "
            "sticker_path for the reply form",
            fallback="emoji reaction", seam="sticker_asset")
    if kind == "stickers.channel_annotate":
        return call("react", {"message_id": str(p["server_id"]),
                              "emoji": str(p.get("emoji") or "🎂")},
                    degraded_from=kind if p.get("sticker_path")
                    else "")
    if kind == "audiosticker.sound_sticker":
        steps = (
            {"method": "send_media", "chat_id": chat,
             "args": {"path": p["sticker_path"],
                      "media_kind": "sticker"}},
            {"method": "send_media", "chat_id": chat,
             "args": {"path": p["audio_path"],
                      "media_kind": "voice",
                      "seconds": p.get("audio_seconds") or 0}},
        )
        return call("send_media", dict(steps[0]["args"]),
                    degraded_from=kind, steps=steps,
                    warnings=("Telegram has no audio-sticker form; "
                              "sticker then voice note",))
    if kind == "birthdays.wish_text":
        return call("sendMessage", {"text": p["text"]})
    if kind == "birthdays.cake_sticker":
        if p.get("sticker_path"):
            return call("send_media",
                        {"path": p["sticker_path"],
                         "media_kind": "sticker"})
        if allow_degraded and intent.fallback_text:
            return call("sendMessage",
                        {"text": intent.fallback_text},
                        degraded_from=kind)
        raise CapabilityRefusal(
            "cake sticker asset not rendered",
            fallback=intent.fallback_text, seam="sticker_asset")
    if kind == "themes.chat_theme":
        # Only reached with allow_unverified (tg-userbot cell).
        return call("set_chat_wallpaper",
                    {"spec": _jsonable(dict(p.get("spec") or {})),
                     "wire_hex": str(p.get("wire_hex") or "")},
                    warnings=("MTProto wallpaper verb is a named "
                              "seam: no adapter implementation yet; "
                              "transport must refuse until proven",))
    raise AdapterError(f"no Telegram translation for {kind}")


def _translate_discord(intent: IntentSpec, route: RouteDescriptor,
                       cell: CapabilityCell,
                       allow_degraded: bool) -> Envelope:
    p = intent.payload
    chat = intent.chat_id
    kind = intent.intent

    def call(method: str, args: dict[str, Any], **kw: Any) -> Envelope:
        return _envelope(intent, route, cell, method,
                         {"method": method, "chat_id": chat,
                          "args": args}, **kw)

    if kind.startswith("richmsg."):
        spec = dict(p.get("spec") or {})
        fields = dict(spec.get("fields") or {})
        rkind = kind.split(".", 1)[1]
        label = ((spec.get("meta") or {}).get("guard") or {}
                 ).get("label")
        prefix = f"[{label}] " if label else ""
        if rkind == "interactive":
            lines = [prefix + str((fields.get("body") or {})
                                  .get("text") or "")]
            lines += [f"{i}. {b.get('text')}"
                      for i, b in enumerate(
                          fields.get("buttons") or [], 1)]
            return call("send", {"text": "\n".join(lines)},
                        degraded_from=kind,
                        warnings=("buttons degrade to numbered "
                                  "text (no components verb yet)",))
        if rkind == "list":
            lines = [prefix + str(fields.get("title") or "")]
            n = 0
            for s in fields.get("sections") or []:
                for r in s.get("rows") or []:
                    n += 1
                    lines.append(f"{n}. {r.get('title')}")
            return call("send", {"text": "\n".join(lines)},
                        degraded_from=kind)
        if rkind == "poll":
            lines = [str(fields.get("name") or "")]
            lines += [f"{i}. {o.get('optionName')}"
                      for i, o in enumerate(
                          fields.get("options") or [], 1)]
            return call("send", {"text": "\n".join(lines)},
                        degraded_from=kind,
                        warnings=("native poll verb not wired; "
                                  "text poll",))
        if rkind == "document":
            if not p.get("document_path"):
                raise CapabilityRefusal(
                    "document spec needs document_path",
                    seam="media_materializer")
            return call("send_media",
                        {"path": p["document_path"],
                         "caption": fields.get("caption") or ""})
        if rkind in ("product", "event", "template", "location",
                     "contact"):
            text = prefix + _discord_card_text(rkind, fields)
            return call("send", {"text": text}, degraded_from=kind,
                        warnings=(f"Discord {rkind} degrades to a "
                                  "labelled text card",))
        raise CapabilityRefusal(
            f"Discord cannot carry richmsg.{rkind}",
            fallback=cell.remedy)
    if kind in ("stickers.emoji_reaction", "birthdays.cake_reaction"):
        if not p.get("message_id"):
            if allow_degraded and intent.fallback_text:
                return call("send", {"text": intent.fallback_text},
                            degraded_from=kind)
            raise CapabilityRefusal(
                f"{kind} has no target message_id",
                fallback=intent.fallback_text, seam="target_message")
        return call("react", {"message_id": str(p["message_id"]),
                              "emoji": str(p.get("emoji") or "")})
    if kind == "stickers.sticker_reaction":
        if intent.fallback_emoji and (p.get("target") or {}).get(
                "message_id"):
            return call("react", {
                "message_id": str(p["target"]["message_id"]),
                "emoji": intent.fallback_emoji},
                degraded_from=kind)
        if p.get("sticker_path"):
            return call("send_media",
                        {"path": p["sticker_path"],
                         "media_kind": "sticker"},
                        degraded_from=kind)
        raise CapabilityRefusal(
            "Discord sticker reaction needs fallback_emoji or "
            "sticker_path", fallback="emoji reaction",
            seam="sticker_asset")
    if kind == "stickers.channel_annotate":
        return call("react", {"message_id": str(p["server_id"]),
                              "emoji": str(p.get("emoji") or "🎂")},
                    degraded_from=kind if p.get("sticker_path")
                    else "")
    if kind == "audiosticker.sound_sticker":
        steps = (
            {"method": "send_media", "chat_id": chat,
             "args": {"path": p["sticker_path"],
                      "media_kind": "sticker"}},
            {"method": "send_media", "chat_id": chat,
             "args": {"path": p["audio_path"],
                      "media_kind": "audio"}},
        )
        return call("send_media", dict(steps[0]["args"]),
                    degraded_from=kind, steps=steps,
                    warnings=("Discord has no audio-sticker form; "
                              "media then audio",))
    if kind == "birthdays.wish_text":
        return call("send", {"text": p["text"]})
    if kind == "birthdays.cake_sticker":
        if p.get("sticker_path"):
            return call("send_media",
                        {"path": p["sticker_path"],
                         "media_kind": "sticker"})
        if allow_degraded and intent.fallback_text:
            return call("send", {"text": intent.fallback_text},
                        degraded_from=kind)
        raise CapabilityRefusal(
            "cake sticker asset not rendered",
            fallback=intent.fallback_text, seam="sticker_asset")
    raise AdapterError(f"no Discord translation for {kind}")


def _discord_card_text(kind: str, fields: Mapping[str, Any]) -> str:
    if kind == "product":
        prod = fields.get("product") or {}
        return (f"{prod.get('title') or 'Product'}"
                + (f" — {prod.get('description')}"
                   if prod.get("description") else ""))
    if kind == "event":
        return f"📅 {fields.get('name') or 'Event'}" + (
            f"\n{fields.get('description')}"
            if fields.get("description") else "")
    if kind == "template":
        return " ".join(str(x) for x in fields.get("params") or [])
    if kind == "location":
        return (f"📍 {fields.get('name') or ''} "
                f"({fields.get('degreesLatitude')}, "
                f"{fields.get('degreesLongitude')})").strip()
    if kind == "contact":
        return str(fields.get("vcard") or fields.get("displayName")
                   or "")
    return kind


def translate(intent: IntentSpec, route_id: str, *,
              allow_unverified: bool = False,
              allow_degraded: bool = False) -> Envelope:
    """Translate one intent for one route, or refuse honestly.

    Unsupported cells and (without opt-in) unverified cells raise
    :class:`CapabilityRefusal` carrying the remedy -- the caller
    never receives an envelope a route cannot honestly attempt.
    """
    route = route_descriptor(route_id)
    if not route.programmable:
        raise CapabilityRefusal(
            f"{route_id} is a capability reference, not a "
            "programmable route", fallback="a programmable route")
    if not route.available:
        raise CapabilityRefusal(
            f"{route_id} is not provisioned ({route.notes})",
            fallback="provision the route or use a linked-device "
                     "route")
    if intent.chat_kind not in route.chat_kinds:
        raise CapabilityRefusal(
            f"{route_id} cannot serve {intent.chat_kind} chats "
            f"(serves {sorted(route.chat_kinds)})",
            fallback="a route serving this chat kind")
    cell = capability_cell(intent.intent, route_id)
    if cell.support is Support.UNSUPPORTED:
        # A degraded form may still exist (sticker_reaction on
        # Cloud with a fallback emoji is the reactions verb).
        degraded = _degraded_envelope(intent, route, cell) \
            if allow_degraded else None
        if degraded is not None:
            return degraded
        raise CapabilityRefusal(
            f"{intent.intent} is unsupported on {route_id}: "
            f"{cell.evidence}", fallback=cell.remedy)
    if cell.support is Support.UNVERIFIED and not allow_unverified:
        raise CapabilityRefusal(
            f"{intent.intent} on {route_id} is unverified (proof "
            f"owed): {cell.evidence}", fallback=cell.remedy)
    if route.platform == "whatsapp":
        return _translate_wa(intent, route, cell, allow_degraded)
    if route.platform == "telegram":
        return _translate_tg(intent, route, cell, allow_degraded)
    return _translate_discord(intent, route, cell, allow_degraded)


def _degraded_envelope(intent: IntentSpec, route: RouteDescriptor,
                       cell: CapabilityCell) -> Envelope | None:
    """Explicit degraded forms for unsupported cells.  Only forms
    that preserve the user's meaning (labelled) qualify."""
    p = intent.payload
    if route.platform == "whatsapp" \
            and intent.intent == "stickers.sticker_reaction" \
            and intent.fallback_emoji \
            and (p.get("target") or {}).get("message_id"):
        emoji_intent = emoji_reaction_intent(
            tenant_id=intent.tenant_id, chat_id=intent.chat_id,
            message_id=str(p["target"]["message_id"]),
            emoji=intent.fallback_emoji, chat_kind=intent.chat_kind,
            idempotency_key=intent.idempotency_key)
        # Same dedupe unit as the original intent: a retry must not
        # send both the sticker form and the emoji form.
        env = _translate_wa(
            emoji_intent, route,
            capability_cell("stickers.emoji_reaction", route.id),
            False)
        return Envelope(
            **{**env.__dict__, "intent": intent.intent,
               "dedupe_key": intent.dedupe_key,
               "client_message_id": intent.client_message_id,
               "degraded_from": intent.intent,
               "warnings": env.warnings + (
                   f"{route.id} cannot do sticker reactions; "
                   "emoji reaction instead",)})
    if intent.fallback_text and intent.intent in (
            "birthdays.cake_reaction", "birthdays.cake_sticker"):
        text_intent = birthday_text_intent(
            tenant_id=intent.tenant_id, chat_id=intent.chat_id,
            text=intent.fallback_text, chat_kind=intent.chat_kind,
            platform=intent.platform,
            idempotency_key=intent.idempotency_key)
        cell2 = capability_cell("birthdays.wish_text", route.id)
        if cell2.support in (Support.SUPPORTED, Support.PARTIAL):
            fn = {"whatsapp": _translate_wa, "telegram": _translate_tg,
                  "discord": _translate_discord}[route.platform]
            env = fn(text_intent, route, cell2, False)
            return Envelope(
                **{**env.__dict__, "intent": intent.intent,
                   "dedupe_key": intent.dedupe_key,
                   "client_message_id": intent.client_message_id,
                   "degraded_from": intent.intent})
    return None


# ── planning / ranking ────────────────────────────────────────────────

_SUPPORT_RANK = {Support.SUPPORTED: 0, Support.PARTIAL: 1,
                 Support.UNVERIFIED: 2, Support.UNSUPPORTED: 3}
_HEALTH_RANK = {RouteHealth.HEALTHY: 0, RouteHealth.UNKNOWN: 1,
                RouteHealth.DEGRADED: 2, RouteHealth.DOWN: 3}


def _health_of(health: Mapping[str, Any] | None,
               route_id: str) -> RouteHealth:
    raw = (health or {}).get(route_id, RouteHealth.UNKNOWN)
    if isinstance(raw, RouteHealth):
        return raw
    try:
        return RouteHealth(str(raw))
    except ValueError:
        return RouteHealth.UNKNOWN


def plan(intent: IntentSpec, *,
         platforms: Iterable[str] | None = None,
         prefer: Iterable[str] = (),
         health: Mapping[str, Any] | None = None,
         allow_unverified: bool = False,
         allow_degraded: bool = False,
         ) -> tuple[tuple[Envelope, ...], dict[str, str]]:
    """Ranked envelopes + per-route rejection reasons.

    Capability grade beats preference (a supported route outranks a
    preferred partial one); preference, health, cost, latency break
    ties -- the wa_routes picker law, extended across platforms.
    For WhatsApp intents wa_routes owns, its ranking is consulted
    for the WA subset order.
    """
    wanted = tuple(platforms) if platforms is not None \
        else (intent.platform,)
    preference = tuple(prefer)
    pref_index = {rid: i for i, rid in enumerate(preference)}
    envelopes: list[Envelope] = []
    rejected: dict[str, str] = {}
    for route in ROUTES:
        if route.platform not in wanted or not route.programmable:
            continue
        if _health_of(health, route.id) is RouteHealth.DOWN:
            rejected[route.id] = "route down/cooldown"
            continue
        try:
            envelopes.append(translate(
                intent, route.id,
                allow_unverified=allow_unverified,
                allow_degraded=allow_degraded))
        except CapabilityRefusal as exc:
            rejected[route.id] = str(exc)
    envelopes.sort(key=lambda e: (
        _SUPPORT_RANK[e.support],
        1 if e.degraded_from else 0,
        pref_index.get(e.route_id, len(preference) + 1),
        _HEALTH_RANK[_health_of(health, e.route_id)],
        route_descriptor(e.route_id).cost_per_message,
        route_descriptor(e.route_id).base_latency_ms,
        e.route_id))
    return tuple(envelopes), rejected


def explain_plan(intent: IntentSpec, **kwargs: Any) -> dict[str, Any]:
    envelopes, rejected = plan(intent, **kwargs)
    return {
        "intent": intent.intent, "tenant_id": intent.tenant_id,
        "chat": intent.chat_id, "chat_kind": intent.chat_kind,
        "dedupe_key": intent.dedupe_key,
        "ranked": [{"route": e.route_id, "verb": e.verb,
                    "support": e.support.value,
                    "degraded_from": e.degraded_from,
                    "evidence": e.evidence} for e in envelopes],
        "rejected": rejected,
    }


# ── executor: exactly-once + failover over injected transport ────────


class AdapterExecutor:
    """Runs intents over ranked envelopes via injected transport.

    ``transport(envelope) -> SendOutcome | dict`` is the bridge /
    adapter seam.  A dict reply is classified: ``ok`` true is
    success; ``retryable`` / ``delivery_unknown`` flags are honored;
    a bare ``{"ok": false, "error": ...}`` is a definitive refusal
    (bridges refuse in words -- that is not a failover trigger).
    Exceptions classify by their ``retryable`` / ``delivery_unknown``
    attributes, defaulting to retryable (route_router law).
    """

    def __init__(self, transport: Callable[[Envelope], Any], *,
                 ledger: Any = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.transport = transport
        self.ledger = ledger if ledger is not None \
            else InMemoryDedupeLedger(clock=clock)
        self.clock = clock

    def execute(self, intent: IntentSpec, **plan_kwargs: Any
                ) -> RouteResult:
        key = intent.dedupe_key
        claim = self.ledger.claim(key)
        if claim == "done":
            stored = self.ledger.result(key)
            if stored is not None:
                return RouteResult(
                    ok=stored.ok, route_id=stored.route_id,
                    message_id=stored.message_id,
                    attempts=stored.attempts, deduped=True,
                    error=stored.error)
            self.ledger.park_uncertain(key, RouteResult(
                ok=False, uncertain=True,
                error="done key with unreadable stored result"))
            raise DuplicateDeliveryError(
                f"dedupe key {key!r} is done but its stored result "
                "is unreadable: refusing a second send")
        if claim in ("in_flight", "uncertain"):
            raise DuplicateDeliveryError(
                f"dedupe key {key!r} is {claim}: refusing a second "
                "send (reconcile or wait, never duplicate)")
        try:
            envelopes, rejected = plan(intent, **plan_kwargs)
        except Exception:
            self.ledger.release(key)
            raise
        if not envelopes:
            self.ledger.release(key)
            reasons = "; ".join(f"{rid}: {why}"
                                for rid, why in rejected.items())
            raise NoRouteError(
                f"no route for {intent.intent} on "
                f"{intent.platform}/{intent.chat_kind} — {reasons}")
        attempts: list[Attempt] = []
        for envelope in envelopes:
            started = self.clock()
            try:
                outcome = _classify(self.transport(envelope))
            except Exception as exc:  # noqa: BLE001 - classified
                outcome = SendOutcome(
                    ok=False,
                    error=f"{type(exc).__name__}: {exc}",
                    retryable=bool(getattr(exc, "retryable", True)),
                    delivery_unknown=bool(
                        getattr(exc, "delivery_unknown", False)))
            latency_ms = max(0.0, (self.clock() - started) * 1000.0)
            attempts.append(Attempt(envelope.route_id, outcome,
                                    latency_ms))
            if outcome.ok:
                result = RouteResult(
                    ok=True, route_id=envelope.route_id,
                    message_id=outcome.message_id,
                    attempts=tuple(attempts))
                self.ledger.complete(key, result)
                return result
            if outcome.delivery_unknown:
                result = RouteResult(
                    ok=False, route_id=envelope.route_id,
                    attempts=tuple(attempts), uncertain=True,
                    error=(f"delivery unknown via "
                           f"{envelope.route_id}: {outcome.error} "
                           "— failover withheld until "
                           "reconciliation"))
                self.ledger.park_uncertain(key, result)
                return result
            if not outcome.retryable:
                result = RouteResult(
                    ok=False, route_id=envelope.route_id,
                    attempts=tuple(attempts),
                    error=(f"definitive refusal via "
                           f"{envelope.route_id}: {outcome.error} "
                           "— no failover"))
                self.ledger.release(key)
                return result
            # Retryable actual failure: the only failover trigger.
        result = RouteResult(
            ok=False, attempts=tuple(attempts),
            error="all capable routes failed (retryable): "
                  + "; ".join(f"{a.route_id}: {a.outcome.error}"
                              for a in attempts))
        self.ledger.release(key)
        return result


def _classify(raw: Any) -> SendOutcome:
    if isinstance(raw, SendOutcome):
        return raw
    if isinstance(raw, Mapping):
        return SendOutcome(
            ok=bool(raw.get("ok")),
            message_id=str(raw.get("message_id") or ""),
            error=str(raw.get("error") or ""),
            retryable=bool(raw.get("retryable", False)),
            delivery_unknown=bool(raw.get("delivery_unknown", False)))
    return SendOutcome(
        ok=bool(getattr(raw, "ok", False)),
        message_id=str(getattr(raw, "message_id", "") or ""),
        error=str(getattr(raw, "error", "") or ""))


class FakeTransport:
    """Scripted in-memory transport; no real traffic, ever.

    ``script`` maps route id (or verb) -> SendOutcome/dict or a list
    consumed in order.  Unscripted sends succeed with a minted id.
    The fake also dedupes bridge-side on ``dedupe_key`` like the
    wave-26 bridge verbs: a second envelope with a completed key
    returns the first reply without a second effect (``effects``
    counts real sends, ``calls`` counts attempts).
    """

    def __init__(self, script: Mapping[str, Any] | None = None
                 ) -> None:
        self._script: dict[str, list[Any]] = {}
        for key, outcome in (script or {}).items():
            self._script[key] = (list(outcome)
                                 if isinstance(outcome, (list, tuple))
                                 else [outcome])
        self.calls: list[Envelope] = []
        self.effects: list[Envelope] = []
        self._done: dict[str, SendOutcome] = {}

    def __call__(self, envelope: Envelope) -> SendOutcome:
        self.calls.append(envelope)
        if envelope.dedupe_key in self._done:
            return self._done[envelope.dedupe_key]
        queue = self._script.get(envelope.route_id) \
            or self._script.get(envelope.verb)
        if queue:
            outcome = _classify(queue.pop(0))
        else:
            outcome = SendOutcome(
                ok=True,
                message_id=f"fake-{envelope.route_id}-"
                           f"{len(self.effects) + 1}")
        if outcome.ok:
            self.effects.append(envelope)
            self._done[envelope.dedupe_key] = outcome
        return outcome


# ── media materializer seam ───────────────────────────────────────────


class MediaMaterializer(Protocol):
    """Bytes -> path the bridge can upload.  Content-addressed, so
    the same bytes materialize once per tenant."""

    def materialize(self, tenant_id: str, data: bytes, *,
                    suffix: str) -> str:
        ...


class DictMaterializer:
    """In-memory materializer for tests/dry-runs: returns a
    content-addressed pseudo-path, writes nothing."""

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}

    def materialize(self, tenant_id: str, data: bytes, *,
                    suffix: str) -> str:
        digest = hashlib.sha256(
            f"{tenant_id}|".encode() + bytes(data)).hexdigest()[:32]
        path = f"materialized://{tenant_id}/{digest}{suffix}"
        self.store[path] = bytes(data)
        return path


# ── bridge command validation (mirrors the JS/Go verb gates) ─────────

_VERB_REQUIRED: dict[str, tuple[str, ...]] = {
    "send": ("chat", "text"),
    "send_media": ("chat", "path"),
    "react": ("chat", "message_id", "emoji"),
    "channel_react": ("chat", "server_id"),
    "send_poll": ("chat", "question", "options"),
    "send_location": ("chat", "latitude", "longitude"),
    "send_contact": ("chat", "name"),
    "chat_disappear": ("chat", "expiration_seconds"),
    "sticker_react": ("chat", "message_id", "key",
                      "association_type"),
    "chat_theme": ("chat",),
    "richmsg": ("chat", "kind", "proto_field", "fields"),
    "status_send": ("chat",),
    "group_info": ("chat",),
    "group_revoke_invite": ("chat",),
    "group_join_link": ("code",),
    "channel_info": ("chat",),
    "channel_fetch": ("chat",),
    "blocklist": ("jid", "action"),
    "report_contact": ("chat", "reason"),
}


def validate_bridge_cmd(cmd: Mapping[str, Any]) -> tuple[str, ...]:
    """Shape errors for a WA bridge command (empty = well-formed).

    The JS/Go verbs enforce the same gates bridge-side; this is the
    Python-side mirror so a malformed envelope fails before it ever
    reaches a bridge process.
    """
    errors: list[str] = []
    verb = str(cmd.get("cmd") or "")
    if verb not in BRIDGE_VERBS:
        return (f"unknown bridge verb {verb!r}",)
    for field_name in _VERB_REQUIRED[verb]:
        if cmd.get(field_name) in (None, ""):
            errors.append(f"{verb} needs {field_name}")
    if verb == "sticker_react":
        if cmd.get("association_type") != 11:
            errors.append("sticker_react association_type must be 11")
        if not (cmd.get("path") or cmd.get("media_ref")):
            errors.append("sticker_react needs path or media_ref")
        key = cmd.get("key") or {}
        if not (key.get("remoteJid") and key.get("id")):
            errors.append("sticker_react key needs remoteJid and id")
    if verb == "chat_theme" and not (
            cmd.get("wire_hex") or cmd.get("spec")):
        errors.append("chat_theme needs wire_hex or spec")
    if verb == "richmsg" and cmd.get("kind") not in _RICH_PROTO_FIELD:
        errors.append(f"richmsg kind {cmd.get('kind')!r} has no "
                      "proto-gated verb form")
    if verb == "status_send" and not (cmd.get("path")
                                      or cmd.get("text")):
        errors.append("status_send needs path or text")
    if verb == "send_media" and cmd.get("audio_path") \
            and cmd.get("media_kind") != "sticker":
        errors.append("sound audio only rides on a sticker")
    return tuple(errors)


# ── department transport adapters (plug into wave-25 protocols) ──────


def _receipt(result: RouteResult, envelope_hint: str = ""
             ) -> dict[str, Any]:
    if not result.ok:
        raise CapabilityRefusal(
            result.error or "adapter send failed",
            fallback="see route attempts")
    return {"ok": True, "message_id": result.message_id,
            "route": result.route_id, "deduped": result.deduped,
            "attempts": [a.route_id for a in result.attempts]}


class StickerTransportAdapter:
    """``stickers.transport.StickerTransport`` over the executor."""

    def __init__(self, executor: AdapterExecutor, *,
                 tenant_id: str, platform: str = "whatsapp",
                 materializer: MediaMaterializer | None = None,
                 **plan_kwargs: Any) -> None:
        self.executor = executor
        self.tenant_id = tenant_id
        self.platform = platform
        self.materializer = materializer or DictMaterializer()
        self.plan_kwargs = plan_kwargs

    def send_sticker_reaction(self, target: Any,
                              payload: dict[str, Any], data: bytes,
                              *, idempotency_key: str
                              ) -> dict[str, Any]:
        path = self.materializer.materialize(
            self.tenant_id, data, suffix=".webp")
        intent = sticker_reaction_intent(
            tenant_id=self.tenant_id, target=target, payload=payload,
            sticker_path=path, platform=self.platform,
            idempotency_key=idempotency_key)
        return _receipt(self.executor.execute(
            intent, **self.plan_kwargs))

    def send_emoji_reaction(self, target: Any,
                            payload: dict[str, Any], *,
                            idempotency_key: str) -> dict[str, Any]:
        t = _target_fields(target)
        reaction = (payload.get("reactionMessage") or {})
        intent = emoji_reaction_intent(
            tenant_id=self.tenant_id,
            chat_id=t["remote_jid"] or "",
            message_id=str(t["message_id"] or ""),
            emoji=str(reaction.get("text") or ""),
            key=reaction.get("key"),
            chat_kind=_chat_kind_for_jid(t["remote_jid"] or ""),
            platform=self.platform,
            idempotency_key=idempotency_key)
        return _receipt(self.executor.execute(
            intent, **self.plan_kwargs))


class ThemeTransportAdapter:
    """``themes.service.ThemeTransport`` over the executor.

    The department protocol carries only ``chat_id``; the tenant is
    bound at construction (one adapter per tenant surface), which
    is also what keeps dedupe tenant-scoped.
    """

    def __init__(self, executor: AdapterExecutor, *,
                 tenant_id: str, platform: str = "whatsapp",
                 **plan_kwargs: Any) -> None:
        self.executor = executor
        self.tenant_id = tenant_id
        self.platform = platform
        self.plan_kwargs = plan_kwargs

    def send_theme(self, chat_id: str, wire_bytes: bytes,
                   spec: dict[str, Any]) -> str:
        intent = chat_theme_intent(
            tenant_id=self.tenant_id, chat_id=chat_id, spec=spec,
            wire_bytes=wire_bytes, platform=self.platform)
        result = self.executor.execute(intent, **self.plan_kwargs)
        _receipt(result)
        return result.message_id or intent.client_message_id


class AudioStickerTransportAdapter:
    """``audiosticker.service.Transport`` over the executor.

    Materializes the WebP/OGG bytes (the bridges upload files, not
    JSON bytes) and routes the sound-sticker send; the department
    proto bytes ride as a provenance hash only.
    """

    def __init__(self, executor: AdapterExecutor, *,
                 materializer: MediaMaterializer | None = None,
                 platform: str = "whatsapp",
                 audio_seconds: float = 0.0,
                 **plan_kwargs: Any) -> None:
        self.executor = executor
        self.materializer = materializer or DictMaterializer()
        self.platform = platform
        self.audio_seconds = audio_seconds
        self.plan_kwargs = plan_kwargs

    def send_audio_sticker(self, principal: Any, proto_bytes: bytes,
                           sticker_webp: bytes, audio_ogg: bytes,
                           session_id: str) -> str:
        tenant_id = str(principal.tenant_id)
        sticker_path = self.materializer.materialize(
            tenant_id, sticker_webp, suffix=".webp")
        audio_path = self.materializer.materialize(
            tenant_id, audio_ogg, suffix=".ogg")
        intent = sound_sticker_intent(
            tenant_id=tenant_id, chat_id=str(principal.chat_id),
            sticker_path=sticker_path, audio_path=audio_path,
            audio_seconds=self.audio_seconds,
            session_id=session_id,
            proto_sha256=hashlib.sha256(
                bytes(proto_bytes)).hexdigest(),
            platform=self.platform,
            principal_id=str(principal.user_id),
            idempotency_key=f"audiosticker:{session_id}")
        result = self.executor.execute(intent, **self.plan_kwargs)
        _receipt(result)
        return result.message_id or intent.client_message_id


class BirthdayTransportAdapter:
    """``birthdays.transport.BirthdayTransport`` over the executor.

    The wish text is the primary send.  Cake reaction/sticker hooks
    in the outbound intent ride as their own dedupe units derived
    from the wish key, so a retry after a hook failure resumes the
    hook without re-sending the wish (the ledger dedupes the text).
    A hook with no target/asset degrades to its fallback text only
    when the caller opted into ``allow_degraded`` at construction;
    otherwise it raises after the wish landed -- and the retry is
    safe for the same ledger reason.
    """

    def __init__(self, executor: AdapterExecutor, *,
                 platform: str = "whatsapp",
                 chat_resolver: Callable[[Any], str] | None = None,
                 sticker_path: str = "",
                 **plan_kwargs: Any) -> None:
        self.executor = executor
        self.platform = platform
        self.chat_resolver = chat_resolver
        self.sticker_path = sticker_path
        self.plan_kwargs = plan_kwargs

    def _chat_id(self, message: Any) -> str:
        if self.chat_resolver is not None:
            return self.chat_resolver(message)
        channel = str(getattr(message, "channel", "") or "")
        if channel.startswith("group:"):
            return channel.split(":", 1)[1]
        return str(getattr(message, "recipient_id", "") or "")

    def send(self, message: Any) -> str:
        tenant_id = str(message.tenant_id)
        chat_id = self._chat_id(message)
        chat_kind = "group" if str(
            getattr(message, "channel", "")).startswith("group:") \
            else _chat_kind_for_jid(chat_id) \
            if self.platform == "whatsapp" else "dm"
        base_key = str(getattr(message, "idempotency_key", "") or "")
        intent = birthday_text_intent(
            tenant_id=tenant_id, chat_id=chat_id,
            text=str(message.text), chat_kind=chat_kind,
            platform=self.platform,
            birthday_intent=dict(getattr(message, "intent", {}) or {}),
            idempotency_key=base_key)
        result = self.executor.execute(intent, **self.plan_kwargs)
        _receipt(result)
        hooks = dict(getattr(message, "intent", {}) or {})
        reaction = hooks.get("reaction")
        if isinstance(reaction, Mapping):
            hook = birthday_cake_reaction_intent(
                tenant_id=tenant_id, chat_id=chat_id,
                intent=reaction, chat_kind=chat_kind,
                platform=self.platform,
                idempotency_key=f"{base_key}:cake-reaction"
                if base_key else "")
            _receipt(self.executor.execute(hook, **self.plan_kwargs))
        sticker = hooks.get("sticker")
        if isinstance(sticker, Mapping):
            hook = birthday_cake_sticker_intent(
                tenant_id=tenant_id, chat_id=chat_id,
                intent=sticker, sticker_path=self.sticker_path,
                chat_kind=chat_kind, platform=self.platform,
                idempotency_key=f"{base_key}:cake-sticker"
                if base_key else "")
            _receipt(self.executor.execute(hook, **self.plan_kwargs))
        return result.message_id or intent.client_message_id


class RichMsgTransportAdapter:
    """Richmsg spec sender over the executor (tenant-bound)."""

    def __init__(self, executor: AdapterExecutor, *,
                 tenant_id: str, platform: str = "whatsapp",
                 **plan_kwargs: Any) -> None:
        self.executor = executor
        self.tenant_id = tenant_id
        self.platform = platform
        self.plan_kwargs = plan_kwargs

    def send_rich(self, chat_id: str, spec: Mapping[str, Any], *,
                  document_path: str = "",
                  idempotency_key: str = "") -> dict[str, Any]:
        intent = richmsg_intent(
            tenant_id=self.tenant_id, chat_id=chat_id, spec=spec,
            document_path=document_path, platform=self.platform,
            chat_kind=_chat_kind_for_jid(chat_id)
            if self.platform == "whatsapp" else "dm",
            idempotency_key=idempotency_key)
        return _receipt(self.executor.execute(
            intent, **self.plan_kwargs))
