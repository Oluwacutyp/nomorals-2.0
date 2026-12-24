"""Wave 29 live-bug regression: sparks waiting duplicates.

Screenshot shapes (no phone recorded): the same "Sparks waiting"
card multiple times in one minute across group + DM surfaces, a
raw phone exposed in a quoted sparks card, Devon replying
"say that again? i spaced" / "brain's buffering" to her own
system notification, payload threads deferred (immune sampler)
under saturation, and the userbot texting every member itself
because members never started the public bot.

Pins: exactly-once across surfaces/processes (shared ledger by
default, tick election, long claim lease), userbot never bulk-DMs
without explicit opt-in (aggregate + Start deep-link + pending
queue delivered on bot start), ephemeral in-group delivery as the
legit private route for unstarted members, cap/opt-out/audit,
own-notification recognition of the real rendered card, and phone
redaction in quotes/labels/fingerprints.
"""
from __future__ import annotations

import re
import threading
import time
from types import SimpleNamespace

from nomorals.community.economy_jobs import (
    deliver_pending_sparks, run_economy_claim_tick_once)
from nomorals.social.chat.group_surface import (
    GroupStore, GroupSurface)
from nomorals.social.chat.notification_ledger import (
    NotificationLedger, content_fingerprint,
    is_own_system_notification, redact_phones)
from nomorals.social.chat.typography import Card, render_card

NOW = time.time() - (time.time() % 86400) + 12 * 3600
PHONE_RE = re.compile(r"\d{7,}")


def _member(name, **extra):
    row = {"name": name, "username": "", "message_count": 5,
           "last_seen": NOW - 3600, "joined_ts": NOW - 86400,
           "left_ts": None}
    row.update(extra)
    return row


def _surface(tmp_path, keys, members=None):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    for key in keys:
        surface.update_settings(key, economy_enabled=True)
        claim = dict(surface.store.settings(key)["system_claim"])
        claim["designated"] = True
        surface.update_settings(key, system_claim=claim)
        surface.store.group(key)["members"] = members or {
            "111": _member("Ada"), "222": _member("Bola")}
    surface.store.save()
    return surface


class _Send:
    def __init__(self, dm_error=""):
        self.sent = []
        self.dm_error = dm_error

    def __call__(self, platform, chat, text, *, buttons=None,
                 parse_mode="", **kw):
        kind = getattr(chat, "kind", "")
        self.sent.append({
            "platform": platform, "kind": kind,
            "chat": getattr(chat, "chat_id", chat),
            "text": text, "buttons": buttons, "kw": kw})
        if self.dm_error and kind == "dm":
            return SimpleNamespace(ok=False, error=self.dm_error)
        return True

    @property
    def dms(self):
        return [s for s in self.sent if s["kind"] == "dm"]

    @property
    def group(self):
        return [s for s in self.sent if s["kind"] == "group"]


WA = "whatsapp:120363000000000000@g.us"
WA_MEMBERS = {
    "2348011111111@s.whatsapp.net": _member("Ada"),
    "2348022222222@s.whatsapp.net": _member("Bola"),
    "2348033333333@s.whatsapp.net": _member("Chidi"),
}


# ── exactly-once across surfaces / processes ──────────────────

def test_three_telegram_surfaces_one_copy_each(tmp_path):
    """Bot + personal + userbot entries for ONE room, no explicit
    ledger: the store-sibling shared ledger elects one sender.
    (Pre-fix: 9 sends — 3 surfaces x (2 DM + summary).)"""
    surface = _surface(tmp_path, [
        "telegram-bot:-1001", "telegram:-1001",
        "telegram-personal:-1001"])
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    assert summary["ledger"] is True
    assert len(send.dms) == 2
    # wave 63: both reached personally, aggregate echo suppressed
    assert send.group == []
    # sends are marked as system notifications for the gateway
    assert all(s["kw"].get("system_notification")
               for s in send.sent)
    # second tick same minute: nothing re-sends
    again = run_economy_claim_tick_once(
        surface=surface, now=NOW + 30, send=send)
    assert again["dm_nudged"] == 0 and len(send.sent) == 2


def test_cross_process_ledger_file_elects_one(tmp_path):
    """Two ledger instances on one file = two processes: one
    claim wins, the other is told already/in-flight, and a
    delivered event never re-claims."""
    path = str(tmp_path / "ledger.db")
    a, b = NotificationLedger(path), NotificationLedger(path)
    first = a.claim(person="p", event_key="id:e1",
                    surface="telegram-bot", now=NOW)
    second = b.claim(person="p", event_key="id:e1",
                     surface="telegram", now=NOW)
    assert first.claimed and not second.claimed
    assert second.reason == "in_flight"
    a.mark_delivered(first, surface="telegram-bot", now=NOW)
    third = b.claim(person="p", event_key="id:e1",
                    surface="whatsapp", now=NOW + 60)
    assert not third.claimed
    assert third.reason == "already_delivered"


def test_concurrent_ticks_elect_one(tmp_path):
    """Thread saturation shape: a slow tick still sending while
    the retry fires.  Tick election means one pass fans out."""
    surface = _surface(tmp_path, ["telegram-bot:-1001"])
    ledger = NotificationLedger(str(tmp_path / "l.db"))
    started = threading.Event()
    release = threading.Event()

    class SlowSend(_Send):
        def __call__(self, *a, **kw):
            started.set()
            release.wait(5)
            return super().__call__(*a, **kw)

    slow, fast = SlowSend(), _Send()
    results = {}

    def run(name, send):
        results[name] = run_economy_claim_tick_once(
            surface=surface, now=NOW, send=send,
            notification_ledger=ledger)

    t = threading.Thread(target=run, args=("slow", slow))
    t.start()
    assert started.wait(5)
    run("fast", fast)  # retry while slow tick still in flight
    release.set()
    t.join(5)
    assert results["fast"]["tick_suppressed"] == 1
    assert fast.sent == []
    assert len(slow.dms) == 2 and slow.group == []


# ── userbot never bulk-DMs; pending + aggregate + deep link ──

def test_whatsapp_userbot_never_bulk_dms_by_default(tmp_path):
    surface = _surface(tmp_path, [WA], WA_MEMBERS)
    cfg = dict(surface.economy_claim_cfg(WA))
    cfg["public_bot_username"] = "DevonPublicBot"
    surface.update_settings(WA, economy_claims=cfg)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    assert send.dms == []  # userbot texted nobody
    assert summary["dm_pending"] == 3
    assert len(send.group) == 1  # ONE aggregate
    group = send.group[0]
    assert "3 members have sparks ready" in group["text"]
    assert "queued" in group["text"]
    assert not PHONE_RE.search(group["text"])
    actions = [b[1] for row in group["buttons"] for b in row]
    assert any(a.startswith(
        "https://t.me/DevonPublicBot?start=sparks")
        for a in actions)
    # fanout audit names trigger/surface/basis
    kinds = [a["kind"] for a in
             surface.store.group(WA)["audit"]]
    assert "economy_dm_fanout" in kinds
    assert kinds.count("economy_dm_pending") == 3
    # repeat tick: no second summary, no re-queue spam
    again = run_economy_claim_tick_once(
        surface=surface, now=NOW + 60, send=send)
    assert again["dm_pending"] == 0 and len(send.group) == 1


def test_userbot_dm_only_with_explicit_opt_in(tmp_path):
    surface = _surface(tmp_path, [WA], WA_MEMBERS)
    cfg = dict(surface.economy_claim_cfg(WA))
    cfg["allow_userbot_dm"] = True
    cfg["dm_max_per_pass"] = 2  # cap: third queues pending
    surface.update_settings(WA, economy_claims=cfg)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    assert len(send.dms) == 2
    assert summary["dm_capped"] == 1
    assert summary["dm_pending"] == 1
    audit = [a for a in surface.store.group(WA)["audit"]
             if a["kind"] == "economy_dm_fanout"]
    assert audit and audit[-1]["basis"] == "userbot-opt-in"


def test_bot_not_started_queues_pending_then_start_delivers(
        tmp_path):
    surface = _surface(tmp_path, ["telegram-bot:-1001"])
    ledger = NotificationLedger(str(tmp_path / "l.db"))
    send = _Send(dm_error="Forbidden: bot can't initiate "
                          "conversation with a user")
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send,
        notification_ledger=ledger)
    # no failover mark (that is how the userbot got copies),
    # both cards queued, one aggregate summary
    assert summary["dm_failed"] == 0
    assert summary["dm_pending"] == 2
    assert len(send.group) == 1
    # member starts the bot: queued card delivers exactly once
    deliver = _Send()
    out = deliver_pending_sparks(
        ledger, dm_id="111", send=deliver, now=NOW + 60)
    assert out["delivered"] == 1 and len(deliver.dms) == 1
    assert "daily unclaimed" in deliver.dms[0]["text"]
    out = deliver_pending_sparks(
        ledger, dm_id="111", send=deliver, now=NOW + 120)
    assert out["delivered"] == 0 and len(deliver.dms) == 1
    # the other member's card is still queued for their start
    assert ledger.pending_count(now=NOW + 120) == 1


def test_ephemeral_in_group_is_legit_private_route(tmp_path):
    """Admin-bot ephemeral: private to the member inside the
    group, no start needed, no DM, no userbot."""
    surface = _surface(tmp_path, ["telegram-bot:-1001"])
    ephemeral = []

    class Adapter:
        def send_ephemeral(self, chat, user_id, text):
            ephemeral.append((chat.chat_id, user_id, text))
            return {"ok": True}

    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send,
        adapters=[("telegram-bot", Adapter())])
    assert summary["dm_ephemeral"] == 2
    assert send.dms == []
    assert {u for _, u, _ in ephemeral} == {"111", "222"}
    # wave 63: ephemeral covered everyone; no aggregate echo,
    # and the legacy adapter got tag-stripped text (no raw HTML)
    assert send.group == []
    assert all("<b>" not in t and "<code>" not in t
               for _, _, t in ephemeral)


def test_dm_opt_out_is_absolute(tmp_path):
    surface = _surface(tmp_path, ["telegram-bot:-1001"])
    cfg = dict(surface.economy_claim_cfg("telegram-bot:-1001"))
    cfg["dm_opt_out_ids"] = ["111"]
    surface.update_settings(
        "telegram-bot:-1001", economy_claims=cfg)
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    assert summary["dm_opted_out"] == 1
    assert [d["chat"] for d in send.dms] == ["222"]


# ── own-notification suppression ──────────────────────────────

def _card(platform, lines, title="Sparks waiting"):
    card = Card("economy", title=title, icon="✨")
    card.block_lines(lines)
    return render_card(card, platform=platform).text


def test_real_sparks_card_is_own_notification():
    """The exact rendered card (styled stamp with markup) read
    as conversation pre-fix on both surfaces."""
    for platform in ("whatsapp", "telegram"):
        summary = _card(platform, [
            "✨ 2 members have sparks ready to claim.",
            "Claim yours: /daily · /mine — your details are "
            "in your DMs."])
        assert is_own_system_notification(
            {"text": summary, "sender_id": "999", "meta": {}})
        dm = _card(platform, [
            "🌅 Ada — daily unclaimed: /daily",
            "⛏️ Ada — mining ready (+50): /mine"])
        assert is_own_system_notification(
            {"text": dm, "sender_id": "999", "meta": {}})


def test_quoted_own_card_echo_suppressed_human_quote_not():
    quoted = _card("whatsapp", [
        "✨ 2 members have sparks ready to claim."])
    # Devon (own account) replying to her own card: the loop
    assert is_own_system_notification({
        "text": "say that again? i spaced", "sender_id": "1",
        "meta": {"own_message": True, "quoted_text": quoted}})
    assert is_own_system_notification({
        "text": "brain's buffering, one sec", "sender_id": "1",
        "meta": {"self_chat": True, "quoted_text": quoted}})
    # a human quoting the card with a question: conversation
    assert not is_own_system_notification({
        "text": "why do I have sparks ready?", "sender_id": "5",
        "meta": {"quoted_text": quoted}})
    # a human talking about sparks: conversation
    assert not is_own_system_notification({
        "text": "I claimed 50 sparks yesterday lol",
        "sender_id": "5", "meta": {}})


# ── phone redaction in quotes / labels / fingerprints ────────

def test_phone_redaction_quotes_and_fingerprint():
    leaked = ("✨ Sparks waiting\nAda +234 (802) 222-2222 "
              "2348022222222@s.whatsapp.net 998877665544@lid "
              "+50 sparks streak 3")
    clean = redact_phones(leaked)
    assert not PHONE_RE.search(clean)
    assert "+50 sparks" in clean and "streak 3" in clean
    # quoted copy carrying the phone fingerprints as the original
    original = "✨ Sparks waiting Ada daily unclaimed"
    quoted = ("✨ Sparks waiting Ada +234 (802) 222-2222 "
              "daily unclaimed")
    assert content_fingerprint("outbound", redact_phones(quoted)) \
        != content_fingerprint("outbound", original)  # sanity
    assert content_fingerprint(
        "outbound", quoted.replace(
            " +234 (802) 222-2222", "")) == content_fingerprint(
                "outbound", original)
    # normalize itself redacts: same card ± phone = one event
    assert content_fingerprint("outbound", quoted) == \
        content_fingerprint(
            "outbound",
            "✨ Sparks waiting Ada [number hidden] "
            "daily unclaimed")


def test_phone_shaped_labels_never_ride_cards(tmp_path):
    members = {
        "111": _member("+234 (802) 222-2222"),
        "222": _member("0802.333.3333"),
        "333": _member("Ada"),
    }
    surface = _surface(tmp_path, ["telegram-bot:-1001"], members)
    send = _Send()
    run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send)
    blob = "\n".join(s["text"] for s in send.sent)
    assert not PHONE_RE.search(blob)
    assert "802" not in blob


def test_gateway_bot_start_delivers_pending_once(tmp_path):
    """End-to-end door: /start sparks in a bot DM delivers the
    queued card through the gateway, then the menu turn still
    dispatches; a second /start re-sends nothing."""
    from nomorals.social.chat.base import (
        ChatAdapter, ChatMessage, ChatRef, SendResult)
    from nomorals.social.chat.gateway import ChatGateway

    class Adapter(ChatAdapter):
        def __init__(self):
            super().__init__(media_dir=str(tmp_path))
            self.sent = []

        def run(self, handler):
            pass

        def send(self, chat, text, *, reply_to="", buttons=None,
                 **kw):
            self.sent.append(text)
            return SendResult(ok=True, platform="telegram-bot",
                              message_id=f"m{len(self.sent)}")

    adapter = Adapter()
    gateway = ChatGateway({"telegram-bot": adapter})
    gateway.notification_ledger.queue_pending(
        person_key="p111", dm_id="111",
        group_scope="telegram:-1001",
        event_keys=["id:economy:telegram:-1001:nudge:daily:x"],
        text="✨ Sparks waiting — daily unclaimed: /daily",
        buttons=[[("🌅 Claim daily", "daily")]], now=NOW)
    handled = []
    gateway._inbound = handled.append
    msg = ChatMessage(
        chat=ChatRef(platform="telegram-bot", chat_id="111",
                     kind="dm", peer="111"),
        incoming=True, text="/start sparks", sender="Ada",
        sender_id="111")
    gateway._on_inbound(msg)
    assert len(adapter.sent) == 1
    assert "Sparks waiting" in adapter.sent[0]
    assert handled == [msg]  # menu turn still dispatched
    gateway._on_inbound(msg)
    assert len(adapter.sent) == 1  # exactly once
