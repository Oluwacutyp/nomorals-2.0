"""Wave-37 deeper-ten partial department.

The next ten ``partial`` parity rows that had no department of
their own yet, wired code-side over the shared fake-able transport
seam and kept **honestly partial**: every row names the leg code
alone cannot close (native metadata unprobed, a bridge verb that
does not exist yet, a real Stars spend, a userbot-only act, bot
provisioning).  Nothing is promoted, no equivalent is relabelled
native, absence stays ``None``, and no spend moves without an
explicit ``confirm_spend=True`` plus a caller-stated ceiling.

    wa.sticker_maker       pack manifest parity-checked + send plan
    wa.view_once_receive   open-once intake guard: never persist,
                           never re-forward, hash-only audit
    wa.broadcast_lists     labelled fan-out equivalent w/ receipts,
                           opt-out, pacing; native list unprobed
    wa.voice_transcription Devon STT surfaced inline, labelled,
                           with button affordances
    tg.gifts               available-gifts parse, spend-guarded
                           sendGift, received-gift intake
    tg.boosts              boost update/user-boost parse, perk
                           gate; giving a boost is userbot-only
    tg.view_once_ttl       TTL media send shape + receive guard
                           that never persists past the timer
    tg.translation         one-tap translate affordance, Devon vs
                           native labelled, protected tokens kept
    dc.voice_transcription voice-message intake + transcript
                           surface with component buttons
    dc.new_member_welcome  generated welcome flow parity: seeded
                           copy, buttons, raid-burst throttle

Multi-tenant law: every ledger/guard/cache here is keyed by
``tenant_id`` first; one tenant's open-once record, opt-out,
spend ledger or translation cache can never answer for another.
Validation refuses malformed shapes before any transport traffic;
a response without an id is ``proven=False``, never invented
success.  Buttons are declared data (platform-shaped rows) -- the
caller renders them on whichever route it owns.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from .common import (FakeTransport, GapError, GapTransport,
                     require_id, require_text)

__all__ = [
    "DEEPER_FEATURES", "DEEPER_WIRING", "DeeperWiring",
    "DeeperServices", "build_deeper_services",
    "WhatsAppDeeperService", "TelegramDeeperService",
    "DiscordDeeperService", "validate_sticker_pack",
    "parse_available_gift", "parse_received_gift",
    "parse_chat_boost", "parse_voice_message",
    "welcome_copy", "FakeTransport",
]

#: feature_id -> (why it stays partial, live proof still owed).
DEEPER_FEATURES: dict[str, tuple[str, str]] = {
    "wa.sticker_maker": (
        "pack manifest is parity-checked Devon-side; native maker "
        "metadata acceptance on the bridges is unprobed",
        "native-maker pack metadata + bridge pack send proof"),
    "wa.view_once_receive": (
        "open-once guard is Devon-side law; bridge inbound shape "
        "for view-once on both bridges is unprobed live",
        "view-once receive on both bridges, no-persist audit"),
    "wa.broadcast_lists": (
        "no bridge verb creates/sends a native broadcast list; "
        "fan-out is the labelled equivalent, never native",
        "native broadcast-list create/send probe on both bridges"),
    "wa.voice_transcription": (
        "transcription is Devon STT, labelled as such; native "
        "WhatsApp transcription availability is account-rolling",
        "inline transcript surface on a live voice note"),
    "tg.gifts": (
        "sending a gift spends real Stars behind the owner guard; "
        "only the fake route has ever run",
        "owner-approved live gift send + received-gift intake"),
    "tg.boosts": (
        "reading boosts is Bot API; giving a boost is a user "
        "account act no bot route can perform",
        "live boost update intake + userbot give-boost probe"),
    "tg.view_once_ttl": (
        "TTL send shape is route-dependent (userbot native, bot "
        "labelled); receive guard is Devon-side law",
        "TTL send/receive proof per route, no-persist audit"),
    "tg.translation": (
        "translation is Devon-side, labelled; native Premium "
        "translation is a client feature Devon cannot invoke",
        "one-tap translate affordance on the live bot surface"),
    "dc.voice_transcription": (
        "transcript surface is Devon STT over voice-message "
        "intake; no bot account is provisioned",
        "voice-message transcript in a live guild"),
    "dc.new_member_welcome": (
        "welcome flow is Devon-generated over the bot route; "
        "member-join gateway leg + bot provisioning are owed",
        "join-triggered welcome + buttons in a live guild"),
}


@dataclass(frozen=True)
class DeeperWiring:
    feature_id: str
    platform: str
    methods: tuple[str, ...]
    status: str = "partial"      # honest: see DEEPER_FEATURES
    live_owed: str = ""


_PLATFORM = {"wa": "whatsapp", "tg": "telegram", "dc": "discord"}
DEEPER_WIRING: tuple[DeeperWiring, ...] = tuple(
    DeeperWiring(fid, _PLATFORM[fid.split(".")[0]], methods,
                 live_owed=DEEPER_FEATURES[fid][1])
    for fid, methods in (
        ("wa.sticker_maker", ("wa.send_media",)),
        ("wa.view_once_receive", ()),
        ("wa.broadcast_lists", ("wa.send_text",)),
        ("wa.voice_transcription", ("wa.send_text",)),
        ("tg.gifts", ("getAvailableGifts", "sendGift")),
        ("tg.boosts", ("getUserChatBoosts",)),
        ("tg.view_once_ttl", ("sendPhoto", "sendVideo")),
        ("tg.translation", ("sendMessage", "editMessageText")),
        ("dc.voice_transcription",
         ("POST /channels/{id}/messages",)),
        ("dc.new_member_welcome",
         ("POST /channels/{id}/messages",)),
    ))


def _result(resp: Any) -> dict[str, Any]:
    if isinstance(resp, dict):
        inner = resp.get("result")
        if isinstance(inner, dict):
            return inner
        return resp
    return {}


def _tenant(value: Any) -> str:
    return require_text(value, "tenant_id", max_len=128)


def _int(value: Any, name: str, *, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise GapError(f"{name} must be an integer")
    if not lo <= value <= hi:
        raise GapError(f"{name} must be {lo}..{hi}, got {value}")
    return value


def _hash(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:24]


# ================================================================ WhatsApp

_USER_JID = re.compile(r"^\d{5,15}@s\.whatsapp\.net$")
_CHAT_JID = re.compile(
    r"^[\d-]+@(s\.whatsapp\.net|g\.us|newsletter|lid)$")


def _user_jid(value: Any) -> str:
    text = require_text(value, "jid", max_len=128)
    if not _USER_JID.match(text):
        raise GapError(f"expected a user JID, got {text!r}")
    return text


#: Native sticker-pack law (WhatsApp sticker packs): 3..30
#: stickers, square 512px webp, tray icon, publisher + name.
PACK_MIN, PACK_MAX, PACK_PX = 3, 30, 512


def validate_sticker_pack(manifest: Any) -> dict[str, Any]:
    """Parity-check a sticker-pack manifest against native law.

    Returns the normalised pack plus every defect by name; a pack
    with defects is data, not an exception -- the maker surface
    shows the maker exactly what to fix.  ``native_metadata`` is
    False: bridge acceptance of this metadata is the partial leg.
    """
    if not isinstance(manifest, Mapping):
        raise GapError("sticker pack manifest must be an object")
    defects: list[str] = []
    name = str(manifest.get("name") or "").strip()
    publisher = str(manifest.get("publisher") or "").strip()
    if not name:
        defects.append("pack name missing")
    if len(name) > 128:
        defects.append("pack name exceeds 128 chars")
    if not publisher:
        defects.append("publisher missing (native packs carry one)")
    tray = str(manifest.get("tray_icon") or "").strip()
    if not tray:
        defects.append("tray icon missing")
    stickers_in = manifest.get("stickers")
    if not isinstance(stickers_in, (list, tuple)):
        raise GapError("manifest stickers must be a list")
    stickers: list[dict[str, Any]] = []
    animated = 0
    for i, row in enumerate(stickers_in):
        if not isinstance(row, Mapping):
            defects.append(f"sticker {i} is not an object")
            continue
        path = str(row.get("path") or "").strip()
        if not path:
            defects.append(f"sticker {i} has no path")
        if not path.lower().endswith(".webp"):
            defects.append(f"sticker {i} is not webp")
        w, h = row.get("width"), row.get("height")
        if (w, h) != (PACK_PX, PACK_PX):
            defects.append(
                f"sticker {i} is {w}x{h}, native packs are "
                f"{PACK_PX}x{PACK_PX}")
        emojis = row.get("emojis") or []
        if not isinstance(emojis, (list, tuple)) or not emojis:
            defects.append(f"sticker {i} has no emoji tags")
        if row.get("animated"):
            animated += 1
        stickers.append({
            "path": path, "width": w, "height": h,
            "emojis": [str(e) for e in (emojis or [])][:3],
            "animated": bool(row.get("animated")),
            "accessibility_text":
                str(row.get("accessibility_text") or "")[:128]})
    if not PACK_MIN <= len(stickers) <= PACK_MAX:
        defects.append(
            f"pack has {len(stickers)} stickers, native packs "
            f"carry {PACK_MIN}..{PACK_MAX}")
    return {"name": name, "publisher": publisher,
            "tray_icon": tray, "stickers": stickers,
            "sticker_count": len(stickers),
            "animated_count": animated,
            "defects": defects, "valid": not defects,
            "native_metadata": False,
            "pack_fingerprint": _hash(name, publisher,
                                      *[s["path"]
                                        for s in stickers])}


class _OpenOnceGuard:
    """Open-once / TTL receive law, shared by wa + tg rows.

    The media itself is never stored here -- only a hash of
    (tenant, message) plus state.  First open wins; a second open,
    a save, or a forward is refused by name.  Tenants are sealed
    from each other by construction (tenant is in every key).
    """

    def __init__(self) -> None:
        self._records: dict[str, dict[str, Any]] = {}

    def note(self, tenant: str, message_id: str, *,
             ttl_seconds: Optional[int] = None,
             now: Optional[float] = None) -> dict[str, Any]:
        key = _hash(tenant, message_id)
        if key in self._records:
            return {"ok": True, "state":
                    self._records[key]["state"], "duplicate": True}
        stamp = time.time() if now is None else float(now)
        self._records[key] = {
            "state": "sealed", "noted_at": stamp,
            "expires_at": (stamp + ttl_seconds
                           if ttl_seconds else None),
            "opens": 0}
        return {"ok": True, "state": "sealed", "duplicate": False,
                "persisted": False}

    def open(self, tenant: str, message_id: str, *,
             now: Optional[float] = None) -> dict[str, Any]:
        key = _hash(tenant, message_id)
        rec = self._records.get(key)
        if rec is None:
            return {"ok": False, "reason": "unknown_message",
                    "detail": "no sealed record for this tenant"}
        stamp = time.time() if now is None else float(now)
        if rec["expires_at"] is not None and stamp > rec["expires_at"]:
            rec["state"] = "expired"
            return {"ok": False, "reason": "expired",
                    "state": "expired", "persisted": False}
        if rec["state"] != "sealed":
            return {"ok": False, "reason": "already_opened",
                    "state": rec["state"], "persisted": False}
        rec["state"] = "opened"
        rec["opens"] += 1
        return {"ok": True, "state": "opened", "opens": rec["opens"],
                "persisted": False, "reforwardable": False}

    def refuse(self, tenant: str, message_id: str,
               act: str) -> dict[str, Any]:
        """Save / forward / download of sealed media: always no."""
        return {"ok": False, "reason": f"{act}_refused",
                "detail": "view-once/TTL media is never persisted "
                          "or re-forwarded beyond the one open",
                "known": _hash(tenant, message_id)
                in self._records}

    def audit(self) -> dict[str, Any]:
        states: dict[str, int] = {}
        for rec in self._records.values():
            states[rec["state"]] = states.get(rec["state"], 0) + 1
        return {"records": len(self._records), "states": states,
                "media_persisted": 0}


class WhatsAppDeeperService:
    """wa.sticker_maker / view_once_receive / broadcast_lists /
    voice_transcription over the bridge seam."""

    def __init__(self, transport: Optional[GapTransport] = None
                 ) -> None:
        self.transport = transport or FakeTransport()
        self.guard = _OpenOnceGuard()
        self._opt_out: set[str] = set()          # tenant\x1fjid
        self._broadcasts: list[dict[str, Any]] = []
        self._transcripts = 0

    # -- sticker maker ------------------------------------------------
    def send_sticker_pack(self, tenant_id: str, chat_id: str,
                          manifest: Any) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        chat = require_text(chat_id, "chat_id", max_len=128)
        if not _CHAT_JID.match(chat):
            raise GapError(f"expected a chat JID, got {chat!r}")
        pack = validate_sticker_pack(manifest)
        if not pack["valid"]:
            return {"ok": False, "reason": "pack_defects",
                    "defects": pack["defects"], "pack": pack,
                    "sent": False}
        resp = _result(self.transport.request("wa.send_media", {
            "chat_id": chat, "tenant_id": tenant,
            "media_kind": "sticker_pack",
            "path": pack["stickers"][0]["path"],
            "caption": pack["name"],
            "sticker_pack": {k: pack[k] for k in (
                "name", "publisher", "tray_icon",
                "pack_fingerprint")},
            "stickers": pack["stickers"]}))
        proven = bool(resp.get("message_id") or resp.get("id"))
        return {"ok": resp.get("ok") is not False and proven,
                "proven": proven, "pack": pack,
                "native_metadata": False}

    # -- view-once receive --------------------------------------------
    def note_view_once(self, tenant_id: str, message_id: str,
                       **kw: Any) -> dict[str, Any]:
        return self.guard.note(_tenant(tenant_id),
                               require_id(message_id, "message_id"),
                               **kw)

    def open_view_once(self, tenant_id: str, message_id: str,
                       **kw: Any) -> dict[str, Any]:
        return self.guard.open(_tenant(tenant_id),
                               require_id(message_id, "message_id"),
                               **kw)

    def refuse_view_once(self, tenant_id: str, message_id: str,
                         act: str = "save") -> dict[str, Any]:
        if act not in ("save", "forward", "download"):
            raise GapError(f"unknown act {act!r}")
        return self.guard.refuse(_tenant(tenant_id),
                                 require_id(message_id,
                                            "message_id"), act)

    # -- broadcast lists (labelled fan-out equivalent) ----------------
    def broadcast_opt_out(self, tenant_id: str, jid: str,
                          *, opt_out: bool = True) -> dict[str, Any]:
        key = f"{_tenant(tenant_id)}\x1f{_user_jid(jid)}"
        if opt_out:
            self._opt_out.add(key)
        else:
            self._opt_out.discard(key)
        return {"ok": True, "opted_out": opt_out}

    def broadcast_send(self, tenant_id: str, recipients: Any,
                       text: str, *, pace_seconds: float = 1.0,
                       confirm_fanout: bool = False
                       ) -> dict[str, Any]:
        """Fan-out equivalent of a broadcast list, labelled.

        Native lists are one send the bridges cannot express, so
        this refuses without ``confirm_fanout`` (the caller knows
        it is N sends), skips opt-outs, paces by declaration, and
        ledgers a receipt per recipient.  A mid-fan-out failure
        stops and names who already got it -- never a silent
        partial that reads as complete.
        """
        tenant = _tenant(tenant_id)
        body = require_text(text, "text")
        if not isinstance(recipients, (list, tuple)) \
                or not recipients:
            raise GapError("recipients must be a non-empty list")
        if len(recipients) > 256:
            raise GapError("broadcast fan-out caps at 256 "
                           "recipients per send")
        jids = [_user_jid(r) for r in recipients]
        if len(set(jids)) != len(jids):
            raise GapError("duplicate recipients in broadcast")
        if pace_seconds < 0:
            raise GapError("pace_seconds must be >= 0")
        if not confirm_fanout:
            raise GapError(
                "broadcast_send needs confirm_fanout=True: no "
                "bridge verb sends a native broadcast list, this "
                "is a labelled per-recipient fan-out")
        receipts: list[dict[str, Any]] = []
        skipped: list[str] = []
        failed_at: Optional[str] = None
        for jid in jids:
            if f"{tenant}\x1f{jid}" in self._opt_out:
                skipped.append(jid)
                continue
            try:
                resp = _result(self.transport.request(
                    "wa.send_text",
                    {"chat_id": jid, "tenant_id": tenant,
                     "text": body,
                     "broadcast_fanout": True}))
            except Exception as exc:  # stop, name the boundary
                failed_at = jid
                receipts.append({"jid": jid, "ok": False,
                                 "error": type(exc).__name__})
                break
            ok = resp.get("ok") is not False
            receipts.append({"jid": jid, "ok": ok,
                             "proven": bool(
                                 resp.get("message_id")
                                 or resp.get("id"))})
            if not ok:
                failed_at = jid
                break
        entry = {"tenant_id": tenant, "native_broadcast": False,
                 "receipts": receipts, "skipped_opt_out": skipped,
                 "failed_at": failed_at,
                 "pace_seconds": pace_seconds,
                 "complete": failed_at is None}
        self._broadcasts.append(entry)
        return {"ok": failed_at is None, **entry}

    # -- voice transcription ------------------------------------------
    def surface_transcript(self, tenant_id: str, chat_id: str, *,
                           transcript: str,
                           language: str = "",
                           confidence: Optional[float] = None,
                           duration_s: Optional[float] = None,
                           message_id: str = ""
                           ) -> dict[str, Any]:
        """Surface a Devon STT transcript inline, labelled.

        Never dressed as native transcription; buttons offer the
        follow-ups (full text / translate / summarise) as declared
        actions for the caller's renderer.
        """
        tenant = _tenant(tenant_id)
        chat = require_text(chat_id, "chat_id", max_len=128)
        text = require_text(transcript, "transcript",
                            max_len=8000)
        if confidence is not None and not 0.0 <= confidence <= 1.0:
            raise GapError("confidence must be 0..1")
        label = "📝 Devon transcript"
        if language:
            label += f" ({language})"
        if confidence is not None:
            label += f" · {round(confidence * 100)}% sure"
        body = f"{label}\n{text}"
        resp = _result(self.transport.request("wa.send_text", {
            "chat_id": chat, "tenant_id": tenant, "text": body,
            "reply_to": message_id or None,
            "transcript_of": message_id or None}))
        self._transcripts += 1
        return {"ok": resp.get("ok") is not False,
                "proven": bool(resp.get("message_id")
                               or resp.get("id")),
                "native_transcription": False,
                "engine": "devon_stt", "language": language or None,
                "confidence": confidence,
                "duration_s": duration_s,
                "buttons": [
                    {"label": "Full text",
                     "action": "wa_transcript_full"},
                    {"label": "Translate",
                     "action": "wa_transcript_translate"},
                    {"label": "Summarise",
                     "action": "wa_transcript_summarise"}]}

    def snapshot(self) -> dict[str, Any]:
        return {"platform": "whatsapp",
                "features": ["wa.sticker_maker",
                             "wa.view_once_receive",
                             "wa.broadcast_lists",
                             "wa.voice_transcription"],
                "status": "partial",
                "view_once_audit": self.guard.audit(),
                "broadcasts": len(self._broadcasts),
                "opt_outs": len(self._opt_out),
                "transcripts": self._transcripts}


# ================================================================ Telegram

def parse_available_gift(row: Any) -> Optional[dict[str, Any]]:
    """One Bot API ``Gift`` row -> normalised dict, or None.

    Malformed rows are dropped, never repaired into a gift that
    could be bought by mistake.
    """
    if not isinstance(row, Mapping) or not row.get("id"):
        return None
    stars = row.get("star_count")
    if isinstance(stars, bool) or not isinstance(stars, int) \
            or stars <= 0:
        return None
    return {"id": str(row["id"]), "star_count": stars,
            "upgrade_star_count":
                row.get("upgrade_star_count")
                if isinstance(row.get("upgrade_star_count"), int)
                else None,
            "total_count": row.get("total_count")
            if isinstance(row.get("total_count"), int) else None,
            "remaining_count": row.get("remaining_count")
            if isinstance(row.get("remaining_count"), int)
            else None,
            "is_premium": bool(row.get("is_premium"))}


def parse_received_gift(message: Any) -> Optional[dict[str, Any]]:
    """A ``gift`` service message -> intake dict; else None.

    An ordinary message is never upgraded into a gift receipt.
    """
    if not isinstance(message, Mapping):
        return None
    gift = message.get("gift")
    if not isinstance(gift, Mapping):
        return None
    parsed = parse_available_gift(gift.get("gift") or gift)
    if parsed is None:
        return None
    return {"gift": parsed,
            "owned_gift_id": str(gift.get("owned_gift_id") or "")
            or None,
            "convert_star_count":
                gift.get("convert_star_count")
                if isinstance(gift.get("convert_star_count"), int)
                else None,
            "is_private": bool(gift.get("is_private")),
            "text": str(gift.get("text") or "")[:255]}


def parse_chat_boost(row: Any) -> Optional[dict[str, Any]]:
    """One ``ChatBoost`` row -> normalised dict, or None."""
    if not isinstance(row, Mapping) or not row.get("boost_id"):
        return None
    source = row.get("source") if isinstance(
        row.get("source"), Mapping) else {}
    return {"boost_id": str(row["boost_id"]),
            "add_date": row.get("add_date"),
            "expiration_date": row.get("expiration_date"),
            "source": str(source.get("source") or "") or None,
            "user_id": str((source.get("user") or {}).get("id")
                           or "") or None}


_PROTECTED = re.compile(
    r"(@[\w]+|https?://\S+|/[\w]+|#[\w]+|\$[\w]+)")


class TelegramDeeperService:
    """tg.gifts / boosts / view_once_ttl / translation."""

    def __init__(self, transport: Optional[GapTransport] = None
                 ) -> None:
        self.transport = transport or FakeTransport()
        self.guard = _OpenOnceGuard()
        self._spend: list[dict[str, Any]] = []
        self._translations: dict[str, str] = {}

    # -- gifts ---------------------------------------------------------
    def available_gifts(self) -> dict[str, Any]:
        resp = self.transport.request("getAvailableGifts", {})
        rows = resp.get("result") if isinstance(resp, dict) \
            else None
        gifts = []
        if isinstance(rows, Mapping):
            rows = rows.get("gifts")
        for row in (rows or []):
            parsed = parse_available_gift(row)
            if parsed is not None:
                gifts.append(parsed)
        return {"ok": True, "gifts": gifts, "count": len(gifts)}

    def send_gift(self, tenant_id: str, user_id: Any, gift_id: str,
                  *, star_count: int,
                  confirm_spend: bool = False,
                  max_gift_stars: Optional[int] = None,
                  text: str = "", pay_for_upgrade: bool = False
                  ) -> dict[str, Any]:
        """sendGift behind the owner-spend guard (Stars are real)."""
        tenant = _tenant(tenant_id)
        uid = require_id(user_id, "user_id")
        gid = require_id(gift_id, "gift_id")
        stars = _int(star_count, "star_count", lo=1, hi=100000)
        if not confirm_spend:
            raise GapError(
                "send_gift needs confirm_spend=True: a gift "
                "spends real Stars")
        if max_gift_stars is None:
            raise GapError(
                "send_gift needs a max_gift_stars ceiling stated "
                "by the caller; the price is never guessed")
        if stars > max_gift_stars:
            raise GapError(
                f"gift costs {stars} Stars, above the stated "
                f"ceiling {max_gift_stars}")
        payload: dict[str, Any] = {"user_id": uid, "gift_id": gid,
                                   "tenant_id": tenant}
        if text:
            payload["text"] = require_text(text, "text",
                                           max_len=255)
        if pay_for_upgrade:
            payload["pay_for_upgrade"] = True
        resp = _result(self.transport.request("sendGift", payload))
        ok = resp.get("ok") is not False
        proven = ok and bool(resp.get("message_id")
                             or resp.get("id") or resp is not None
                             and resp.get("ok") is True)
        entry = {"tenant_id": tenant, "user_id": uid,
                 "gift_id": gid, "star_count": stars, "ok": ok}
        self._spend.append(entry)
        return {"ok": ok, "proven": bool(proven), **entry}

    # -- boosts --------------------------------------------------------
    def user_boosts(self, chat_id: Any, user_id: Any
                    ) -> dict[str, Any]:
        resp = self.transport.request("getUserChatBoosts", {
            "chat_id": require_id(chat_id, "chat_id"),
            "user_id": require_id(user_id, "user_id")})
        inner = _result(resp)
        rows = inner.get("boosts") if isinstance(inner, Mapping) \
            else None
        boosts = [b for b in (parse_chat_boost(r)
                              for r in (rows or [])) if b]
        return {"ok": True, "boosts": boosts,
                "count": len(boosts),
                "can_give_boost": False,
                "give_boost_route": "userbot_only_unprobed"}

    @staticmethod
    def perk_gate(boost_count: int, *, required: int) -> dict:
        """Boost-gated perk verdict; counts are the caller's read."""
        if isinstance(boost_count, bool) \
                or not isinstance(boost_count, int) \
                or boost_count < 0:
            raise GapError("boost_count must be a count >= 0")
        req = _int(required, "required", lo=1, hi=10000)
        return {"unlocked": boost_count >= req,
                "boost_count": boost_count, "required": req,
                "missing": max(0, req - boost_count)}

    @staticmethod
    def parse_boost_update(update: Any) -> Optional[dict]:
        if not isinstance(update, Mapping):
            return None
        for key in ("chat_boost", "removed_chat_boost"):
            row = update.get(key)
            if isinstance(row, Mapping):
                boost = parse_chat_boost(row.get("boost") or row)
                if boost is None:
                    return None
                return {"kind": key, "boost": boost,
                        "chat_id": str((row.get("chat") or {})
                                       .get("id") or "") or None}
        return None

    # -- view-once TTL --------------------------------------------------
    def send_ttl_media(self, tenant_id: str, chat_id: Any, *,
                       kind: str = "photo", media: str,
                       ttl_seconds: int, route: str = "bot"
                       ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        if kind not in ("photo", "video"):
            raise GapError("ttl media kind must be photo or video")
        ttl = _int(ttl_seconds, "ttl_seconds", lo=1, hi=86400)
        if route not in ("bot", "userbot"):
            raise GapError("route must be bot or userbot")
        method = "sendPhoto" if kind == "photo" else "sendVideo"
        resp = _result(self.transport.request(method, {
            "chat_id": require_id(chat_id, "chat_id"),
            "tenant_id": tenant, kind: require_id(media, "media"),
            "ttl_seconds": ttl, "has_spoiler": False}))
        msg_id = str(resp.get("message_id") or resp.get("id")
                     or "")
        if msg_id:
            self.guard.note(tenant, msg_id, ttl_seconds=ttl)
        return {"ok": resp.get("ok") is not False,
                "proven": bool(msg_id), "message_id": msg_id or None,
                "ttl_seconds": ttl,
                "native_ttl": route == "userbot",
                "route": route}

    def note_ttl_received(self, tenant_id: str, message_id: str,
                          *, ttl_seconds: int, **kw: Any) -> dict:
        return self.guard.note(
            _tenant(tenant_id),
            require_id(message_id, "message_id"),
            ttl_seconds=_int(ttl_seconds, "ttl_seconds",
                             lo=1, hi=86400), **kw)

    def open_ttl(self, tenant_id: str, message_id: str,
                 **kw: Any) -> dict[str, Any]:
        return self.guard.open(_tenant(tenant_id),
                               require_id(message_id, "message_id"),
                               **kw)

    # -- translation ----------------------------------------------------
    def translate_affordance(self, tenant_id: str, chat_id: Any,
                             message_id: Any, *,
                             target_language: str) -> dict[str, Any]:
        """One-tap translate button row, Devon-labelled."""
        tenant = _tenant(tenant_id)
        lang = require_text(target_language, "target_language",
                            max_len=16)
        return {"ok": True, "native_translation": False,
                "engine": "devon",
                "buttons": [[{
                    "label": f"🌐 Translate ({lang})",
                    "action": "tg_translate",
                    "callback_data":
                        f"tg_translate:{tenant}:"
                        f"{require_id(message_id, 'message_id')}:"
                        f"{lang}"}]],
                "chat_id": require_id(chat_id, "chat_id")}

    def translate_text(self, tenant_id: str, text: str, *,
                       target_language: str,
                       translator: Any = None) -> dict[str, Any]:
        """Translate via the injected translator, tokens preserved.

        Protected tokens (mentions, URLs, commands, hashtags,
        $tickers) are masked before translation and restored
        after, so a translation can never break a tag or a link.
        Cache is per tenant.  Without a translator this refuses
        by name -- it never echoes the source as a translation.
        """
        tenant = _tenant(tenant_id)
        body = require_text(text, "text", max_len=8000)
        lang = require_text(target_language, "target_language",
                            max_len=16)
        key = _hash(tenant, lang, body)
        if key in self._translations:
            return {"ok": True, "text": self._translations[key],
                    "cached": True, "native_translation": False,
                    "engine": "devon", "target_language": lang}
        if translator is None or not callable(translator):
            raise GapError(
                "translate_text needs an injected translator; "
                "Devon translation is labelled and never faked "
                "by echoing the source")
        tokens: list[str] = []

        def mask(match: re.Match) -> str:
            tokens.append(match.group(0))
            return f"\x00{len(tokens) - 1}\x00"

        masked = _PROTECTED.sub(mask, body)
        out = translator(masked, lang)
        if not isinstance(out, str) or not out.strip():
            raise GapError("translator returned no text")
        for i, token in enumerate(tokens):
            out = out.replace(f"\x00{i}\x00", token)
        self._translations[key] = out
        return {"ok": True, "text": out, "cached": False,
                "native_translation": False, "engine": "devon",
                "target_language": lang,
                "protected_tokens": len(tokens)}

    def snapshot(self) -> dict[str, Any]:
        return {"platform": "telegram",
                "features": ["tg.gifts", "tg.boosts",
                             "tg.view_once_ttl", "tg.translation"],
                "status": "partial",
                "spend_ledger": list(self._spend),
                "ttl_audit": self.guard.audit(),
                "translation_cache": len(self._translations)}


# ================================================================ Discord

_SNOWFLAKE = re.compile(r"^\d{5,25}$")


def _snowflake(value: Any, name: str) -> str:
    text = require_id(value, name)
    if not _SNOWFLAKE.match(text):
        raise GapError(f"{name} must be a Discord snowflake")
    return text


def parse_voice_message(message: Any) -> Optional[dict[str, Any]]:
    """A Discord voice message (flag 8192 / waveform attachment).

    An ordinary audio attachment is never upgraded to a voice
    message; absence of waveform/duration stays ``None``.
    """
    if not isinstance(message, Mapping):
        return None
    flags = message.get("flags") or 0
    attachments = message.get("attachments") or []
    voice = None
    for att in attachments:
        if isinstance(att, Mapping) and att.get("waveform"):
            voice = att
            break
    if not (isinstance(flags, int) and flags & 8192) and not voice:
        return None
    att = voice or (attachments[0] if attachments
                    and isinstance(attachments[0], Mapping)
                    else {})
    duration = att.get("duration_secs")
    return {"message_id": str(message.get("id") or "") or None,
            "channel_id": str(message.get("channel_id") or "")
            or None,
            "author_id": str((message.get("author") or {})
                             .get("id") or "") or None,
            "duration_secs": duration
            if isinstance(duration, (int, float))
            and not isinstance(duration, bool) else None,
            "has_waveform": bool(att.get("waveform")),
            "transcript": None}


_WELCOME_OPENERS = (
    "Welcome to the arena", "A new legend enters",
    "The gates swing open", "Fresh energy just landed",
    "The empire grows", "A new challenger appears")
_WELCOME_LINES = (
    "check the rules, grab your intro, and jump into today's game",
    "your streak starts today -- day one is the loudest",
    "say hi, pick a side, and let the season know your name",
    "the board is live and your name is not on it yet",
    "introduce yourself and claim your first quest")


def welcome_copy(tenant_id: str, member_id: str, *,
                 guild_name: str = "", day: str = ""
                 ) -> dict[str, Any]:
    """Generated welcome copy: same tenant+member+day, same words
    on every surface; different tenants get different worlds."""
    tenant = _tenant(tenant_id)
    member = require_id(member_id, "member_id")
    seed = int(_hash(tenant, member, day)[:8], 16)
    opener = _WELCOME_OPENERS[seed % len(_WELCOME_OPENERS)]
    line = _WELCOME_LINES[(seed // 7) % len(_WELCOME_LINES)]
    where = f" {guild_name}" if guild_name else ""
    text = (f"🎉 {opener}{where}, <@{member}>! "
            f"{line.capitalize()}.")
    return {"text": text, "plain": text.replace(f"<@{member}>",
                                                f"@{member}"),
            "fingerprint": _hash(tenant, member, day, text)}


class DiscordDeeperService:
    """dc.voice_transcription + dc.new_member_welcome."""

    def __init__(self, transport: Optional[GapTransport] = None
                 ) -> None:
        self.transport = transport or FakeTransport()
        self._welcomes: list[dict[str, Any]] = []
        self._join_window: dict[str, list[float]] = {}
        self._transcripts = 0

    def surface_transcript(self, tenant_id: str, channel_id: Any,
                           message: Any, *, transcript: str,
                           language: str = "",
                           confidence: Optional[float] = None
                           ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        channel = _snowflake(channel_id, "channel_id")
        voice = parse_voice_message(message)
        if voice is None:
            raise GapError(
                "message is not a Discord voice message; a plain "
                "attachment is never upgraded")
        text = require_text(transcript, "transcript",
                            max_len=8000)
        if confidence is not None and not 0.0 <= confidence <= 1.0:
            raise GapError("confidence must be 0..1")
        label = "📝 Devon transcript"
        if language:
            label += f" ({language})"
        resp = self.transport.request(
            f"POST /channels/{channel}/messages", {
                "content": f"{label}\n{text}",
                "tenant_id": tenant,
                "message_reference":
                    {"message_id": voice["message_id"]}
                if voice["message_id"] else None,
                "components": [{"type": 1, "components": [
                    {"type": 2, "style": 2,
                     "label": "Full text",
                     "custom_id": "dc_transcript_full"},
                    {"type": 2, "style": 2,
                     "label": "Translate",
                     "custom_id": "dc_transcript_translate"},
                    {"type": 2, "style": 2,
                     "label": "Summarise",
                     "custom_id": "dc_transcript_summarise"}]}]})
        inner = _result(resp)
        self._transcripts += 1
        return {"ok": inner.get("ok") is not False,
                "proven": bool(inner.get("id")),
                "native_transcription": False,
                "engine": "devon_stt", "voice": voice,
                "confidence": confidence}

    def welcome_member(self, tenant_id: str, channel_id: Any,
                       member_id: Any, *, guild_name: str = "",
                       day: str = "", now: Optional[float] = None,
                       raid_burst_limit: int = 20,
                       raid_window_seconds: float = 60.0
                       ) -> dict[str, Any]:
        """Generated welcome with buttons; raid bursts throttle.

        Join-flood (raid) protection: past ``raid_burst_limit``
        welcomes in the window for one tenant, welcomes batch
        into a held queue instead of spamming the channel -- the
        member is named held, never silently dropped.
        """
        tenant = _tenant(tenant_id)
        channel = _snowflake(channel_id, "channel_id")
        member = _snowflake(member_id, "member_id")
        limit = _int(raid_burst_limit, "raid_burst_limit",
                     lo=1, hi=10000)
        stamp = time.time() if now is None else float(now)
        window = [t for t in self._join_window.get(tenant, [])
                  if stamp - t < raid_window_seconds]
        copy = welcome_copy(tenant, member,
                            guild_name=guild_name, day=day)
        if len(window) >= limit:
            self._join_window[tenant] = window
            held = {"ok": False, "reason": "raid_burst_held",
                    "held": True, "member_id": member,
                    "tenant_id": tenant, "copy": copy,
                    "detail": "welcome held in the raid queue; "
                              "release when the burst passes"}
            self._welcomes.append(held)
            return held
        window.append(stamp)
        self._join_window[tenant] = window
        resp = self.transport.request(
            f"POST /channels/{channel}/messages", {
                "content": copy["text"], "tenant_id": tenant,
                "allowed_mentions": {"users": [member]},
                "components": [{"type": 1, "components": [
                    {"type": 2, "style": 1, "label": "📜 Rules",
                     "custom_id": "dc_welcome_rules"},
                    {"type": 2, "style": 2,
                     "label": "👋 Introduce me",
                     "custom_id": "dc_welcome_intro"},
                    {"type": 2, "style": 3,
                     "label": "🎮 Today's game",
                     "custom_id": "dc_welcome_game"}]}]})
        inner = _result(resp)
        out = {"ok": inner.get("ok") is not False,
               "proven": bool(inner.get("id")), "held": False,
               "member_id": member, "tenant_id": tenant,
               "copy": copy,
               "buttons": ["dc_welcome_rules", "dc_welcome_intro",
                           "dc_welcome_game"]}
        self._welcomes.append(out)
        return out

    def snapshot(self) -> dict[str, Any]:
        return {"platform": "discord",
                "features": ["dc.voice_transcription",
                             "dc.new_member_welcome"],
                "status": "partial",
                "welcomes": len(self._welcomes),
                "held": sum(1 for w in self._welcomes
                            if w.get("held")),
                "transcripts": self._transcripts}


# ================================================================ wiring

@dataclass
class DeeperServices:
    whatsapp: Optional[WhatsAppDeeperService] = None
    telegram: Optional[TelegramDeeperService] = None
    discord: Optional[DiscordDeeperService] = None
    wiring: tuple[DeeperWiring, ...] = DEEPER_WIRING
    missing_platforms: tuple[str, ...] = ()

    def describe(self) -> dict[str, Any]:
        return {
            "missing_platforms": list(self.missing_platforms),
            "wiring": [{"feature": w.feature_id,
                        "platform": w.platform,
                        "methods": list(w.methods),
                        "status": w.status,
                        "why_partial":
                            DEEPER_FEATURES[w.feature_id][0],
                        "live_owed": w.live_owed}
                       for w in self.wiring]}


def build_deeper_services(
        pool: Any = None, *,
        transports: Optional[Mapping[str, GapTransport]] = None,
        partial: bool = False) -> DeeperServices:
    """Construct the departments; fake by default, no traffic."""
    resolved: dict[str, GapTransport] = {}
    if transports is not None:
        resolved = dict(transports)
    elif pool is not None:
        gap_transport = getattr(pool, "gap_transport", None)
        if gap_transport is None:
            raise GapError(
                "pool must expose gap_transport(platform) "
                "(transport-seams pool shape)")
        present = getattr(pool, "transports", None)
        platforms = ("whatsapp", "telegram", "discord")
        if isinstance(present, Mapping):
            route_platform = {"wa": "whatsapp", "tg": "telegram",
                              "discord": "discord"}
            have = {route_platform.get(str(r).split("-")[0])
                    for r in present}
            platforms = tuple(p for p in platforms if p in have)
        for platform in platforms:
            resolved[platform] = gap_transport(platform)
    else:
        resolved = {p: FakeTransport()
                    for p in ("whatsapp", "telegram", "discord")}
    missing = tuple(p for p in ("whatsapp", "telegram", "discord")
                    if p not in resolved)
    if missing and not partial:
        raise GapError(
            "deeper-ten services need a transport per platform; "
            "missing: " + ", ".join(missing)
            + " (pass partial=True to construct what exists)")
    return DeeperServices(
        whatsapp=(WhatsAppDeeperService(resolved["whatsapp"])
                  if "whatsapp" in resolved else None),
        telegram=(TelegramDeeperService(resolved["telegram"])
                  if "telegram" in resolved else None),
        discord=(DiscordDeeperService(resolved["discord"])
                 if "discord" in resolved else None),
        missing_platforms=missing)
