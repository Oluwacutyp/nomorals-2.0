"""Wave-38 further-ten partial department.

The last ten ``partial`` parity rows that had no department of
their own (their evidence pointed at shared chat code), wired
code-side over the shared fake-able transport seam and kept
**honestly partial**: every row names the leg code alone cannot
close (per-account interactive rendering, native remind/Meta-AI
rollout, Premium transcription, userbot-only profile/privacy
writes, native giveaway creation, Fragment bidding, Discord
user-client flags).  Nothing is promoted, no equivalent is
relabelled native, absence stays ``None``, and no asset moves
without an explicit owner guard -- which still refuses the
native bid by name, because a guard is not a route.

    wa.list_messages        interactive list shape + tap intake,
                            learned per-tenant fallback verdict
    wa.buttons              NativeFlow quick-reply/CTA shape +
                            ack learning (unacked -> fallback)
    wa.reminders            Devon reminder ledger, labelled
                            native=False, due/snooze/cancel
    wa.ai_summary_translate Devon summary/translate surface,
                            injected model, protected tokens
    tg.voice_transcription  voice intake + Devon STT surface,
                            labelled vs Premium native
    tg.profile              bot profile read/write (Bot API);
                            userbot own-profile named unbound
    tg.privacy              privacy read/write split per
                            category; writes userbot-only
    tg.giveaways            native giveaway intake + labelled
                            Devon draw equivalent, seeded
    tg.collectible_usernames collectible parse + watch ledger;
                            bids refused (owner-asset guard)
    dc.markdown_spoiler_silent spoiler/silent compose + send
                            shape, formatting parity audit

Multi-tenant law: every ledger/guard/cache/learning counter is
keyed by ``tenant_id`` first; one tenant's unacked buttons,
reminders, entrants or watchlist can never answer for another.
Validation refuses malformed shapes before any transport
traffic; a response without an id is ``proven=False``, never
invented success.  Buttons are declared data -- the caller
renders them on whichever route it owns.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence

from .common import (FakeTransport, GapError, GapTransport,
                     require_id, require_text)

__all__ = [
    "FURTHER_FEATURES", "FURTHER_WIRING", "FurtherWiring",
    "FurtherServices", "build_further_services",
    "WhatsAppFurtherService", "TelegramFurtherService",
    "DiscordFurtherService", "validate_list_message",
    "validate_buttons", "parse_giveaway", "parse_collectible",
    "parse_privacy_rules", "compose_discord_markdown",
    "PRIVACY_CATEGORIES", "FakeTransport",
]

#: feature_id -> (why it stays partial, live proof still owed).
FURTHER_FEATURES: dict[str, tuple[str, str]] = {
    "wa.list_messages": (
        "list shape is parity-checked Devon-side; rendering + tap "
        "return are per-account/per-bridge and unverified live",
        "list rendering + tap return per bridge/account"),
    "wa.buttons": (
        "NativeFlow quick-reply/CTA shape is Devon-side; whether "
        "an account renders it is learned from taps, not assumed",
        "quick-reply + CTA url/call/copy rendering per account"),
    "wa.reminders": (
        "reminders are Devon-scheduled, labelled; native remind "
        "app-state sync is account-rolling and unprobed",
        "native remind probe; Devon reminder fire live"),
    "wa.ai_summary_translate": (
        "summary/translation is Devon AI, labelled; native Meta "
        "AI is a client surface Devon cannot invoke",
        "inline summary/translate surface on a live chat"),
    "tg.voice_transcription": (
        "transcription is Devon STT, labelled; native Premium "
        "transcription is a client feature Devon cannot invoke",
        "inline transcript on receipt on the live bot"),
    "tg.profile": (
        "bot profile is Bot API; userbot own-profile set "
        "(name/bio/photo) has no bound MTProto route here",
        "userbot own-profile set proof, or bot-only label live"),
    "tg.privacy": (
        "privacy rules are MTProto user-account state; the bot "
        "route can neither read nor write them",
        "privacy read/write per category on the userbot route"),
    "tg.giveaways": (
        "native giveaway creation is a channel-owner client act; "
        "Devon draws are the labelled equivalent, never native",
        "native giveaway create/results intake live"),
    "tg.collectible_usernames": (
        "collectibles trade on Fragment/TON; Devon watches and "
        "values, it does not bid with the owner's assets",
        "read-only valuation/watch live; bid stays owner-gated"),
    "dc.markdown_spoiler_silent": (
        "spoiler/silent are user-client message shapes; the bot "
        "route send is code-side only, guild unprovisioned",
        "spoiler + silent send in a live guild"),
}


@dataclass(frozen=True)
class FurtherWiring:
    feature_id: str
    platform: str
    methods: tuple[str, ...]
    status: str = "partial"      # honest: see FURTHER_FEATURES
    live_owed: str = ""


_PLATFORM = {"wa": "whatsapp", "tg": "telegram", "dc": "discord"}
FURTHER_WIRING: tuple[FurtherWiring, ...] = tuple(
    FurtherWiring(fid, _PLATFORM[fid.split(".")[0]], methods,
                  live_owed=FURTHER_FEATURES[fid][1])
    for fid, methods in (
        ("wa.list_messages", ("wa.send_text",)),
        ("wa.buttons", ("wa.send_text",)),
        ("wa.reminders", ("wa.send_text",)),
        ("wa.ai_summary_translate", ("wa.send_text",)),
        ("tg.voice_transcription",
         ("sendMessage", "editMessageText")),
        ("tg.profile", ("getMe", "setMyName",
                        "setMyDescription",
                        "setMyShortDescription")),
        ("tg.privacy", ()),
        ("tg.giveaways", ("sendMessage",)),
        ("tg.collectible_usernames", ()),
        ("dc.markdown_spoiler_silent",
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


def _hash(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:24]


_CHAT_JID = re.compile(
    r"^[\d-]+@(s\.whatsapp\.net|g\.us|newsletter|lid)$")


def _chat_jid(value: Any) -> str:
    chat = require_text(value, "chat_id", max_len=128)
    if not _CHAT_JID.match(chat):
        raise GapError(f"expected a chat JID, got {chat!r}")
    return chat


# ================================================================ WhatsApp

#: Native interactive law (WhatsApp list/button messages):
#: lists carry <=10 rows total across sections, row titles
#: <=24 chars; quick-reply buttons <=3, titles <=20 chars.
LIST_MAX_ROWS, LIST_ROW_TITLE = 10, 24
BUTTON_MAX, BUTTON_TITLE = 3, 20
_CTA_KINDS = ("url", "call", "copy_code")


def validate_list_message(spec: Any) -> dict[str, Any]:
    """Parity-check an interactive list spec; defects are data."""
    if not isinstance(spec, Mapping):
        raise GapError("list spec must be an object")
    defects: list[str] = []
    body = str(spec.get("body") or "").strip()
    button_text = str(spec.get("button_text") or "").strip()
    if not body:
        defects.append("list body missing")
    if not button_text:
        defects.append("list button_text missing")
    if len(button_text) > BUTTON_TITLE:
        defects.append("list button_text exceeds 20 chars")
    sections_in = spec.get("sections")
    if not isinstance(sections_in, (list, tuple)) or not sections_in:
        raise GapError("list sections must be a non-empty list")
    sections: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    total = 0
    for si, section in enumerate(sections_in):
        if not isinstance(section, Mapping):
            defects.append(f"section {si} is not an object")
            continue
        rows: list[dict[str, Any]] = []
        for ri, row in enumerate(section.get("rows") or []):
            if not isinstance(row, Mapping):
                defects.append(f"row {si}.{ri} is not an object")
                continue
            row_id = str(row.get("id") or "").strip()
            title = str(row.get("title") or "").strip()
            if not row_id:
                defects.append(f"row {si}.{ri} has no id")
            if row_id in seen_ids:
                defects.append(f"duplicate row id {row_id!r}")
            seen_ids.add(row_id)
            if not title:
                defects.append(f"row {si}.{ri} has no title")
            if len(title) > LIST_ROW_TITLE:
                defects.append(
                    f"row {row_id!r} title exceeds 24 chars")
            rows.append({"id": row_id, "title": title,
                         "description": str(
                             row.get("description") or "")[:72]})
            total += 1
        if not rows:
            defects.append(f"section {si} has no rows")
        sections.append({"title": str(
            section.get("title") or "")[:24], "rows": rows})
    if total > LIST_MAX_ROWS:
        defects.append(
            f"list has {total} rows, native lists carry "
            f"<= {LIST_MAX_ROWS}")
    return {"body": body, "button_text": button_text,
            "sections": sections, "row_count": total,
            "defects": defects, "valid": not defects,
            "rendering_proven": False}


def validate_buttons(buttons: Any) -> dict[str, Any]:
    """Parity-check quick-reply / CTA buttons; defects are data."""
    if not isinstance(buttons, (list, tuple)) or not buttons:
        raise GapError("buttons must be a non-empty list")
    defects: list[str] = []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, btn in enumerate(buttons):
        if not isinstance(btn, Mapping):
            defects.append(f"button {i} is not an object")
            continue
        kind = str(btn.get("kind") or "quick_reply")
        title = str(btn.get("title") or "").strip()
        bid = str(btn.get("id") or title).strip()
        if kind not in ("quick_reply",) + _CTA_KINDS:
            defects.append(f"button {i} kind {kind!r} unknown")
        if not title:
            defects.append(f"button {i} has no title")
        if len(title) > BUTTON_TITLE:
            defects.append(f"button {bid!r} title exceeds 20 chars")
        if bid in seen:
            defects.append(f"duplicate button id {bid!r}")
        seen.add(bid)
        entry: dict[str, Any] = {"id": bid, "title": title,
                                 "kind": kind}
        if kind == "url":
            url = str(btn.get("url") or "")
            if not url.startswith("https://"):
                defects.append(f"button {bid!r} url must be https")
            entry["url"] = url
        elif kind == "call":
            phone = str(btn.get("phone") or "")
            if not re.fullmatch(r"\+?\d{5,15}", phone):
                defects.append(f"button {bid!r} phone malformed")
            entry["phone"] = phone
        elif kind == "copy_code":
            code = str(btn.get("code") or "")
            if not code:
                defects.append(f"button {bid!r} copy code missing")
            entry["code"] = code[:64]
        out.append(entry)
    quick = [b for b in out if b["kind"] == "quick_reply"]
    if len(quick) > BUTTON_MAX:
        defects.append(
            f"{len(quick)} quick-reply buttons, native carries "
            f"<= {BUTTON_MAX}")
    return {"buttons": out, "defects": defects,
            "valid": not defects, "rendering_proven": False}


class _AckLearning:
    """Per-tenant interactive-rendering evidence.

    A send the bridge calls interactive with no tap coming back
    is evidence the account did not render it.  After
    ``threshold`` consecutive unacked sends the verdict flips to
    the numbered-text fallback -- learned, never assumed, and
    a single real tap proves rendering and resets the count.
    Tenants never share counters.
    """

    def __init__(self, threshold: int = 3) -> None:
        self.threshold = threshold
        self._state: dict[str, dict[str, Any]] = {}

    def _rec(self, tenant: str, form: str) -> dict[str, Any]:
        return self._state.setdefault(
            f"{tenant}\x1f{form}",
            {"unacked": 0, "taps": 0, "sends": 0})

    def note_send(self, tenant: str, form: str) -> dict[str, Any]:
        rec = self._rec(tenant, form)
        rec["sends"] += 1
        rec["unacked"] += 1
        return self.verdict(tenant, form)

    def note_tap(self, tenant: str, form: str) -> dict[str, Any]:
        rec = self._rec(tenant, form)
        rec["taps"] += 1
        rec["unacked"] = 0
        return self.verdict(tenant, form)

    def verdict(self, tenant: str, form: str) -> dict[str, Any]:
        rec = self._rec(tenant, form)
        proven = rec["taps"] > 0
        fallback = (not proven
                    and rec["unacked"] >= self.threshold)
        return {"form": form, "sends": rec["sends"],
                "taps": rec["taps"], "unacked": rec["unacked"],
                "rendering_proven": proven,
                "use_text_fallback": fallback}


_PROTECTED = re.compile(
    r"(@[\w.]+|https?://\S+|/[\w]+|#[\w]+|\$[A-Z]{2,10}\b)")


def _protect(text: str) -> tuple[str, list[str]]:
    tokens: list[str] = []

    def sub(m: re.Match) -> str:
        tokens.append(m.group(0))
        return f"\x00{len(tokens) - 1}\x00"
    return _PROTECTED.sub(sub, text), tokens


def _restore(text: str, tokens: Sequence[str]) -> str:
    for i, tok in enumerate(tokens):
        text = text.replace(f"\x00{i}\x00", tok)
    return text


class WhatsAppFurtherService:
    """wa.list_messages / buttons / reminders /
    ai_summary_translate over the bridge seam."""

    def __init__(self, transport: Optional[GapTransport] = None,
                 *, summarizer: Optional[Callable] = None,
                 translator: Optional[Callable] = None) -> None:
        self.transport = transport or FakeTransport()
        self.summarizer = summarizer
        self.translator = translator
        self.acks = _AckLearning()
        self._reminders: dict[str, dict[str, Any]] = {}
        self._reminder_seq = 0

    # -- interactive lists + buttons ----------------------------------
    def _send_interactive(self, tenant: str, chat: str,
                          form: str, payload: Mapping[str, Any],
                          fallback_text: str) -> dict[str, Any]:
        verdict = self.acks.verdict(tenant, form)
        if verdict["use_text_fallback"]:
            resp = _result(self.transport.request("wa.send_text", {
                "chat_id": chat, "tenant_id": tenant,
                "text": fallback_text,
                "interactive_fallback_for": form}))
            return {"ok": resp.get("ok") is not False,
                    "proven": bool(resp.get("message_id")
                                   or resp.get("id")),
                    "form_sent": "text_fallback",
                    "learning": verdict}
        resp = _result(self.transport.request("wa.send_text", {
            "chat_id": chat, "tenant_id": tenant,
            "text": str(payload.get("body") or ""),
            "interactive": {"form": form, **dict(payload)}}))
        proven = bool(resp.get("message_id") or resp.get("id"))
        return {"ok": resp.get("ok") is not False and proven,
                "proven": proven, "form_sent": form,
                "rendering_proven": verdict["rendering_proven"],
                "learning": self.acks.note_send(tenant, form)}

    def send_list(self, tenant_id: str, chat_id: str,
                  spec: Any) -> dict[str, Any]:
        tenant, chat = _tenant(tenant_id), _chat_jid(chat_id)
        checked = validate_list_message(spec)
        if not checked["valid"]:
            return {"ok": False, "reason": "list_defects",
                    "defects": checked["defects"], "sent": False}
        lines = [checked["body"]]
        n = 0
        for section in checked["sections"]:
            if section["title"]:
                lines.append(section["title"])
            for row in section["rows"]:
                n += 1
                lines.append(f"{n}. {row['title']}")
        out = self._send_interactive(
            tenant, chat, "list",
            {"body": checked["body"],
             "button_text": checked["button_text"],
             "sections": checked["sections"]},
            "\n".join(lines))
        out["list"] = checked
        return out

    def send_buttons(self, tenant_id: str, chat_id: str,
                     body: str, buttons: Any) -> dict[str, Any]:
        tenant, chat = _tenant(tenant_id), _chat_jid(chat_id)
        text = require_text(body, "body")
        checked = validate_buttons(buttons)
        if not checked["valid"]:
            return {"ok": False, "reason": "button_defects",
                    "defects": checked["defects"], "sent": False}
        fallback = "\n".join(
            [text] + [f"{i + 1}. {b['title']}"
                      for i, b in enumerate(checked["buttons"])])
        out = self._send_interactive(
            tenant, chat, "quick_reply",
            {"body": text, "buttons": checked["buttons"]},
            fallback)
        out["buttons"] = checked
        return out

    def note_tap(self, tenant_id: str, form: str,
                 button_id: str) -> dict[str, Any]:
        if form not in ("list", "quick_reply"):
            raise GapError(f"unknown interactive form {form!r}")
        require_id(button_id, "button_id")
        return {"ok": True, "learning": self.acks.note_tap(
            _tenant(tenant_id), form)}

    # -- reminders (Devon ledger, labelled) ----------------------------
    def set_reminder(self, tenant_id: str, chat_id: str,
                     text: str, *, due_at: float,
                     message_id: Optional[str] = None,
                     now: Optional[float] = None) -> dict[str, Any]:
        tenant, chat = _tenant(tenant_id), _chat_jid(chat_id)
        body = require_text(text, "text", max_len=512)
        stamp = time.time() if now is None else float(now)
        if float(due_at) <= stamp:
            raise GapError("reminder due_at must be in the future")
        self._reminder_seq += 1
        rid = f"rem-{_hash(tenant, self._reminder_seq)}"
        self._reminders[rid] = {
            "id": rid, "tenant_id": tenant, "chat_id": chat,
            "text": body, "due_at": float(due_at),
            "message_id": message_id, "state": "pending",
            "native": False}
        return {"ok": True, "reminder": dict(self._reminders[rid]),
                "native_remind": False,
                "label": "Devon reminder (not native WhatsApp)"}

    def _own_reminder(self, tenant: str,
                      reminder_id: str) -> dict[str, Any]:
        rec = self._reminders.get(require_id(reminder_id,
                                             "reminder_id"))
        if rec is None or rec["tenant_id"] != tenant:
            raise GapError("unknown reminder for this tenant")
        return rec

    def snooze_reminder(self, tenant_id: str, reminder_id: str,
                        *, seconds: float) -> dict[str, Any]:
        rec = self._own_reminder(_tenant(tenant_id), reminder_id)
        if rec["state"] != "pending":
            return {"ok": False, "reason": f"state_{rec['state']}"}
        if seconds <= 0:
            raise GapError("snooze seconds must be > 0")
        rec["due_at"] += float(seconds)
        return {"ok": True, "reminder": dict(rec)}

    def cancel_reminder(self, tenant_id: str,
                        reminder_id: str) -> dict[str, Any]:
        rec = self._own_reminder(_tenant(tenant_id), reminder_id)
        rec["state"] = "cancelled"
        return {"ok": True, "reminder": dict(rec)}

    def due_reminders(self, tenant_id: str, *,
                      now: Optional[float] = None,
                      fire: bool = False) -> dict[str, Any]:
        """Due reminders for one tenant; ``fire=True`` sends each
        once over the seam and marks it fired (never twice)."""
        tenant = _tenant(tenant_id)
        stamp = time.time() if now is None else float(now)
        due = [r for r in self._reminders.values()
               if r["tenant_id"] == tenant
               and r["state"] == "pending"
               and r["due_at"] <= stamp]
        due.sort(key=lambda r: r["due_at"])
        fired: list[dict[str, Any]] = []
        if fire:
            for rec in due:
                resp = _result(self.transport.request(
                    "wa.send_text", {
                        "chat_id": rec["chat_id"],
                        "tenant_id": tenant,
                        "text": f"Reminder: {rec['text']}",
                        "reminder_id": rec["id"]}))
                rec["state"] = "fired"
                fired.append({
                    "id": rec["id"],
                    "proven": bool(resp.get("message_id")
                                   or resp.get("id"))})
        return {"ok": True, "due": [dict(r) for r in due],
                "fired": fired, "native_remind": False}

    # -- AI summary / translate (Devon, labelled) ----------------------
    def summarise(self, tenant_id: str, messages: Any, *,
                  chat_id: Optional[str] = None) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        if not isinstance(messages, (list, tuple)) or not messages:
            raise GapError("messages must be a non-empty list")
        texts = [require_text(m, "message") for m in messages]
        if self.summarizer is None:
            return {"ok": False, "reason": "summarizer_unbound",
                    "detail": "bind a Devon summarizer; never "
                              "echo the chat as its summary",
                    "native_meta_ai": False}
        summary = require_text(str(self.summarizer(texts)),
                               "summary")
        out: dict[str, Any] = {
            "ok": True, "summary": summary,
            "message_count": len(texts), "native_meta_ai": False,
            "label": "Devon AI summary (not Meta AI)",
            "buttons": [{"id": "full", "title": "Full chat"},
                        {"id": "translate", "title": "Translate"}]}
        if chat_id:
            resp = _result(self.transport.request("wa.send_text", {
                "chat_id": _chat_jid(chat_id), "tenant_id": tenant,
                "text": summary, "ai_summary_of": len(texts)}))
            out["proven"] = bool(resp.get("message_id")
                                 or resp.get("id"))
        return out

    def translate(self, tenant_id: str, text: str, *,
                  target_lang: str) -> dict[str, Any]:
        _tenant(tenant_id)
        body = require_text(text, "text")
        lang = require_text(target_lang, "target_lang", max_len=16)
        if self.translator is None:
            return {"ok": False, "reason": "translator_unbound",
                    "detail": "bind a Devon translator; never "
                              "echo source as translation",
                    "native_meta_ai": False}
        masked, tokens = _protect(body)
        translated = _restore(
            str(self.translator(masked, lang)), tokens)
        return {"ok": True, "translated": translated,
                "target_lang": lang, "native_meta_ai": False,
                "label": "Devon translation (not Meta AI)",
                "protected_tokens": len(tokens)}


# ================================================================ Telegram

PRIVACY_CATEGORIES = (
    "status", "profile_photo", "forwards", "calls", "groups",
    "bio", "birth_date", "phone", "last_seen", "voice_messages")
_PRIVACY_LEVELS = ("everybody", "contacts", "nobody")


def parse_privacy_rules(payload: Any) -> dict[str, Any]:
    """Parse MTProto privacy rules into the read/write split.

    Malformed rows are dropped, never repaired; a category with
    no rule reads ``None`` (absence is not a default we invent).
    """
    rules: dict[str, Any] = {c: None for c in PRIVACY_CATEGORIES}
    dropped = 0
    rows = payload if isinstance(payload, (list, tuple)) else []
    for row in rows:
        if not isinstance(row, Mapping):
            dropped += 1
            continue
        category = str(row.get("category") or "")
        level = str(row.get("level") or "")
        if category not in rules or level not in _PRIVACY_LEVELS:
            dropped += 1
            continue
        rules[category] = {
            "level": level,
            "allow": [str(x) for x in (row.get("allow") or [])],
            "disallow": [str(x)
                         for x in (row.get("disallow") or [])]}
    return {"rules": rules, "dropped": dropped,
            "read_route": "tg-userbot", "write_route": "tg-userbot",
            "bot_can_read": False, "bot_can_write": False}


def parse_giveaway(message: Any) -> Optional[dict[str, Any]]:
    """Recognise a native giveaway message; ordinary messages
    are never upgraded into one."""
    if not isinstance(message, Mapping):
        return None
    giveaway = message.get("giveaway")
    if not isinstance(giveaway, Mapping):
        return None
    chats = giveaway.get("chats")
    if not isinstance(chats, (list, tuple)) or not chats:
        return None
    return {
        "chats": [str(c) for c in chats],
        "winners_selection_date":
            giveaway.get("winners_selection_date"),
        "winner_count": giveaway.get("winner_count"),
        "only_new_members": bool(
            giveaway.get("only_new_members")),
        "has_public_winners": bool(
            giveaway.get("has_public_winners")),
        "prize_description": str(
            giveaway.get("prize_description") or "")[:256],
        "native": True}


def parse_collectible(payload: Any) -> Optional[dict[str, Any]]:
    """Recognise a collectible-username record; malformed rows
    return ``None``, never a repaired valuation."""
    if not isinstance(payload, Mapping):
        return None
    username = str(payload.get("username") or "").lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{4,32}", username):
        return None
    price = payload.get("price_ton")
    if price is not None and (isinstance(price, bool)
                              or not isinstance(price, (int, float))
                              or price < 0):
        return None
    return {"username": username,
            "price_ton": (float(price)
                          if price is not None else None),
            "owner": (str(payload["owner"])
                      if payload.get("owner") else None),
            "marketplace": str(payload.get("marketplace")
                               or "fragment")}


class TelegramFurtherService:
    """tg.voice_transcription / profile / privacy / giveaways /
    collectible_usernames over the Bot API seam."""

    def __init__(self, transport: Optional[GapTransport] = None,
                 *, transcriber: Optional[Callable] = None
                 ) -> None:
        self.transport = transport or FakeTransport()
        self.transcriber = transcriber
        self._draws: dict[str, dict[str, Any]] = {}
        self._watch: dict[str, dict[str, Any]] = {}

    # -- voice transcription (Devon STT, labelled) ---------------------
    def surface_transcript(self, tenant_id: str, chat_id: Any,
                           voice: Any) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        chat = require_id(chat_id, "chat_id")
        if not isinstance(voice, Mapping) \
                or not voice.get("file_id"):
            raise GapError("voice message needs a file_id")
        if self.transcriber is None:
            return {"ok": False, "reason": "transcriber_unbound",
                    "detail": "bind Devon STT; never invent a "
                              "transcript",
                    "native_premium": False}
        heard = self.transcriber(str(voice["file_id"]))
        if isinstance(heard, Mapping):
            text = require_text(str(heard.get("text") or ""),
                                "transcript")
            language = heard.get("language")
            confidence = heard.get("confidence")
        else:
            text = require_text(str(heard), "transcript")
            language = confidence = None
        resp = _result(self.transport.request("sendMessage", {
            "chat_id": chat, "tenant_id": tenant,
            "text": text,
            "reply_markup": {"inline_keyboard": [[
                {"text": "Full text",
                 "callback_data": "stt:full"},
                {"text": "Translate",
                 "callback_data": "stt:translate"}]]}}))
        return {"ok": resp.get("ok") is not False,
                "proven": bool(resp.get("message_id")
                               or resp.get("id")),
                "transcript": text, "language": language,
                "confidence": confidence,
                "native_premium": False,
                "label": "Devon STT (not Premium native)"}

    # -- profile ---------------------------------------------------------
    def bot_profile(self, tenant_id: str) -> dict[str, Any]:
        _tenant(tenant_id)
        resp = _result(self.transport.request("getMe", {}))
        return {"ok": bool(resp), "profile": resp or None,
                "route": "tg-bot"}

    def set_bot_profile(self, tenant_id: str, *,
                        name: Optional[str] = None,
                        description: Optional[str] = None,
                        short_description: Optional[str] = None
                        ) -> dict[str, Any]:
        """Bot profile writes, Bot API limits enforced pre-send
        (name <=64, description <=512, short <=120)."""
        _tenant(tenant_id)
        plan = (("setMyName", "name", name, 64),
                ("setMyDescription", "description",
                 description, 512),
                ("setMyShortDescription", "short_description",
                 short_description, 120))
        chosen = [(m, k, v) for m, k, v, cap in plan
                  if v is not None]
        if not chosen:
            raise GapError("nothing to set on the bot profile")
        for method, key, value in chosen:
            cap = dict((p[0], p[3]) for p in plan)[method]
            if len(str(value)) > cap:
                raise GapError(
                    f"{key} exceeds {cap} chars (Bot API law)")
        results = {}
        for method, key, value in chosen:
            resp = _result(self.transport.request(
                method, {key: str(value)}))
            results[method] = resp.get("ok") is not False
        return {"ok": all(results.values()), "results": results,
                "route": "tg-bot"}

    def set_user_profile(self, tenant_id: str, **fields: Any
                         ) -> dict[str, Any]:
        """Userbot own-profile set: named unbound, never faked
        through the bot route (the bot cannot wear the user)."""
        _tenant(tenant_id)
        return {"ok": False, "reason": "userbot_route_unbound",
                "detail": "own-profile name/bio/photo is an "
                          "MTProto user act; bind the userbot "
                          "route, the bot route cannot do it",
                "fields_requested": sorted(fields),
                "bot_only_label": True}

    # -- privacy ---------------------------------------------------------
    def privacy_audit(self, tenant_id: str,
                      rules_payload: Any = None
                      ) -> dict[str, Any]:
        """The read/write split, named per category.  With no
        userbot payload every category reads ``None`` -- the
        bot route's blindness is the finding, not a default."""
        _tenant(tenant_id)
        parsed = parse_privacy_rules(rules_payload or [])
        parsed["ok"] = True
        parsed["known_categories"] = [
            c for c, v in parsed["rules"].items() if v is not None]
        return parsed

    def set_privacy(self, tenant_id: str, category: str,
                    level: str) -> dict[str, Any]:
        _tenant(tenant_id)
        if category not in PRIVACY_CATEGORIES:
            raise GapError(f"unknown privacy category {category!r}")
        if level not in _PRIVACY_LEVELS:
            raise GapError(f"unknown privacy level {level!r}")
        return {"ok": False, "reason": "userbot_route_unbound",
                "detail": "privacy writes are MTProto user acts; "
                          "the bot route cannot write them",
                "category": category, "level": level,
                "write_route": "tg-userbot"}

    # -- giveaways ---------------------------------------------------------
    def note_native_giveaway(self, tenant_id: str,
                             message: Any) -> dict[str, Any]:
        _tenant(tenant_id)
        parsed = parse_giveaway(message)
        if parsed is None:
            return {"ok": False, "reason": "not_a_giveaway"}
        return {"ok": True, "giveaway": parsed, "native": True}

    def open_draw(self, tenant_id: str, prize: str, *,
                  winner_count: int = 1) -> dict[str, Any]:
        """Labelled Devon draw equivalent (native=False)."""
        tenant = _tenant(tenant_id)
        label = require_text(prize, "prize", max_len=256)
        if isinstance(winner_count, bool) \
                or not isinstance(winner_count, int) \
                or not 1 <= winner_count <= 100:
            raise GapError("winner_count must be 1..100")
        draw_id = f"draw-{_hash(tenant, label, len(self._draws))}"
        self._draws[draw_id] = {
            "id": draw_id, "tenant_id": tenant, "prize": label,
            "winner_count": winner_count, "entrants": [],
            "state": "open", "native": False}
        return {"ok": True, "draw": self._draw_view(draw_id),
                "native_giveaway": False,
                "label": "Devon draw (not a native giveaway)",
                "buttons": [{"id": "enter", "title": "Enter"}]}

    def _draw_view(self, draw_id: str) -> dict[str, Any]:
        rec = self._draws[draw_id]
        return {**rec, "entrants": list(rec["entrants"]),
                "entrant_count": len(rec["entrants"])}

    def _own_draw(self, tenant: str,
                  draw_id: str) -> dict[str, Any]:
        rec = self._draws.get(require_id(draw_id, "draw_id"))
        if rec is None or rec["tenant_id"] != tenant:
            raise GapError("unknown draw for this tenant")
        return rec

    def enter_draw(self, tenant_id: str, draw_id: str,
                   member_id: Any) -> dict[str, Any]:
        rec = self._own_draw(_tenant(tenant_id), draw_id)
        member = require_id(member_id, "member_id")
        if rec["state"] != "open":
            return {"ok": False, "reason": f"state_{rec['state']}"}
        if member in rec["entrants"]:
            return {"ok": True, "duplicate": True,
                    "entrant_count": len(rec["entrants"])}
        rec["entrants"].append(member)
        return {"ok": True, "duplicate": False,
                "entrant_count": len(rec["entrants"])}

    def close_draw(self, tenant_id: str, draw_id: str, *,
                   seed: str = "") -> dict[str, Any]:
        """Seeded, reproducible winner pick: same entrants +
        seed, same winners, on every surface.  Fewer entrants
        than prizes names the shortfall, never phantom winners."""
        tenant = _tenant(tenant_id)
        rec = self._own_draw(tenant, draw_id)
        if rec["state"] != "open":
            return {"ok": False, "reason": f"state_{rec['state']}"}
        ranked = sorted(
            rec["entrants"],
            key=lambda m: _hash(tenant, draw_id, seed, m))
        winners = ranked[:rec["winner_count"]]
        rec["state"] = "closed"
        rec["winners"] = winners
        return {"ok": True, "winners": winners,
                "entrant_count": len(rec["entrants"]),
                "shortfall": max(0, rec["winner_count"]
                                 - len(winners)),
                "native_giveaway": False}

    # -- collectible usernames -------------------------------------------
    def watch_collectible(self, tenant_id: str,
                          payload: Any) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        parsed = parse_collectible(payload)
        if parsed is None:
            return {"ok": False, "reason": "not_a_collectible"}
        key = f"{tenant}\x1f{parsed['username'].lower()}"
        self._watch[key] = {**parsed, "tenant_id": tenant,
                            "watched_at": time.time()}
        return {"ok": True, "watching": dict(self._watch[key]),
                "read_only": True}

    def collectible_watchlist(self, tenant_id: str
                              ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        rows = [dict(v) for v in self._watch.values()
                if v["tenant_id"] == tenant]
        rows.sort(key=lambda r: r["username"].lower())
        return {"ok": True, "watchlist": rows, "read_only": True}

    def bid_collectible(self, tenant_id: str, username: str, *,
                        amount_ton: float,
                        confirm_spend: bool = False,
                        ceiling_ton: Optional[float] = None
                        ) -> dict[str, Any]:
        """Owner-asset guard: even a confirmed, ceilinged bid is
        refused by name -- Devon has no Fragment route and a
        guard is not a route.  Nothing moves."""
        _tenant(tenant_id)
        name = require_text(username, "username", max_len=64)
        if amount_ton <= 0:
            raise GapError("amount_ton must be > 0")
        if not confirm_spend or ceiling_ton is None:
            return {"ok": False, "reason": "owner_guard",
                    "detail": "bidding spends the owner's TON; "
                              "needs confirm_spend=True and a "
                              "stated ceiling_ton",
                    "moved": 0}
        if amount_ton > ceiling_ton:
            return {"ok": False, "reason": "over_ceiling",
                    "moved": 0}
        return {"ok": False, "reason": "fragment_route_unbound",
                "detail": f"no Fragment/TON route is bound; "
                          f"@{name.lstrip('@')} stays watched, "
                          "the owner bids in their own client",
                "moved": 0}


# ================================================================ Discord

#: Discord message flags: SUPPRESS_NOTIFICATIONS (silent).
FLAG_SUPPRESS_NOTIFICATIONS = 1 << 12
_MD_SPECIALS = re.compile(r"([\\`*_~|>#\[\]()])")


def compose_discord_markdown(text: str, *, spoiler: bool = False,
                             silent: bool = False,
                             escape: bool = False) -> dict[str, Any]:
    """Compose spoiler/silent markdown with a plain twin.

    ``escape=True`` neutralises markdown in user text before any
    wrapping, so a member's ``||`` cannot break out of (or fake)
    a spoiler.  The audit names which formatting actually rode.
    """
    body = require_text(text, "text", max_len=2000)
    plain = body
    content = _MD_SPECIALS.sub(r"\\\1", body) if escape else body
    if spoiler:
        content = f"||{content}||"
    flags = FLAG_SUPPRESS_NOTIFICATIONS if silent else 0
    return {"content": content, "plain_twin": plain,
            "flags": flags, "spoiler": spoiler, "silent": silent,
            "escaped": escape,
            "audit": {"spoiler_wrapped": spoiler,
                      "silent_flag": bool(flags),
                      "length": len(content),
                      "within_2000": len(content) <= 2000}}


class DiscordFurtherService:
    """dc.markdown_spoiler_silent over the bot REST seam."""

    def __init__(self, transport: Optional[GapTransport] = None
                 ) -> None:
        self.transport = transport or FakeTransport()

    def send_formatted(self, tenant_id: str, channel_id: Any,
                       text: str, *, spoiler: bool = False,
                       silent: bool = False,
                       escape: bool = False) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        channel = require_id(channel_id, "channel_id")
        composed = compose_discord_markdown(
            text, spoiler=spoiler, silent=silent, escape=escape)
        if not composed["audit"]["within_2000"]:
            raise GapError("composed content exceeds 2000 chars")
        resp = _result(self.transport.request(
            "POST /channels/{id}/messages", {
                "channel_id": channel, "tenant_id": tenant,
                "content": composed["content"],
                "flags": composed["flags"],
                "allowed_mentions": {"parse": []}}))
        return {"ok": resp.get("ok") is not False,
                "proven": bool(resp.get("id")
                               or resp.get("message_id")),
                **composed}


# ================================================================ assembly

@dataclass
class FurtherServices:
    whatsapp: WhatsAppFurtherService
    telegram: TelegramFurtherService
    discord: DiscordFurtherService
    wiring: tuple[FurtherWiring, ...] = FURTHER_WIRING


def build_further_services(
        whatsapp: Optional[GapTransport] = None,
        telegram: Optional[GapTransport] = None,
        discord: Optional[GapTransport] = None,
        **ports: Any) -> FurtherServices:
    """Fake by default: constructing/exercising sends nothing."""
    return FurtherServices(
        whatsapp=WhatsAppFurtherService(
            whatsapp, summarizer=ports.get("summarizer"),
            translator=ports.get("translator")),
        telegram=TelegramFurtherService(
            telegram, transcriber=ports.get("transcriber")),
        discord=DiscordFurtherService(discord))
