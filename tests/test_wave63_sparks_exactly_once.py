"""Wave 63 live sparks triple/double (2026-12-24 screenshots).

1. DM: detailed "mining ready" card + aggregate "1 member —
   details in your DMs" in the same DM, claim buttons dead
   there ("that's a group command").
2. Group: ephemeral only-visible card with raw HTML tags +
   bot aggregate (17) + userbot duplicate aggregate/actions,
   same minute.

Root causes pinned here: a DM-shaped store entry ticked as a
one-member group; the aggregate echoed events already delivered
personally; aggregate identity was a volatile count digest
(bot/userbot renders differ -> two aggregates); personal claim
identity hashed per-surface identity signals; ephemeral sends
carried no parse_mode/buttons; claim buttons carried no group
scope.  Fix shape: one visible actionable notice per claim
event per person across bot/userbot/ephemeral/DM/aggregate,
distinct events still deliver, DM buttons actually claim.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

from nomorals.community.economy_jobs import (
    run_economy_claim_tick_once)
from nomorals.social.chat.group_surface import (
    GroupStore, GroupSurface)
from nomorals.social.chat.notification_ledger import (
    NotificationLedger)

from tests.frozen_clock import MIDDAY_TS as NOW  # noon anchor; every consumer takes now=
BOT = "telegram-bot:-100111"
USERBOT = "telegram:-100111"
DM = "telegram-bot:111"


def _member(name):
    return {"name": name, "username": name.lower(),
            "message_count": 5, "last_seen": NOW - 3600,
            "joined_ts": NOW - 86400, "left_ts": None}


def _surface(tmp_path, keys_members):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    for key, members in keys_members.items():
        surface.update_settings(key, economy_enabled=True)
        claim = dict(surface.store.settings(key)["system_claim"])
        claim["designated"] = True
        surface.update_settings(key, system_claim=claim)
        entry = surface.store.group(key)
        entry["members"] = members
    surface.store.save()
    return surface


class _Send:
    def __init__(self, dm_error=""):
        self.sent = []
        self.dm_error = dm_error

    def __call__(self, platform, chat, text, *, buttons=None,
                 parse_mode="", **kw):
        kind = getattr(chat, "kind", "")
        kind = getattr(kind, "value", kind)
        self.sent.append({
            "platform": platform, "kind": str(kind),
            "chat": getattr(chat, "chat_id", chat),
            "text": text, "buttons": buttons,
            "parse_mode": parse_mode})
        if self.dm_error and str(kind) == "dm":
            return SimpleNamespace(ok=False, error=self.dm_error)
        return True

    @property
    def group(self):
        return [s for s in self.sent if s["kind"] == "group"]

    @property
    def dms(self):
        return [s for s in self.sent if s["kind"] == "dm"]


def test_dm_shaped_entry_never_ticks_circular_aggregate(tmp_path):
    """Screenshot 1: the DM tenant + the real group, one member.
    Exactly one visible notice (the personal card in DM), no
    aggregate, no "details in your DMs" pointing at itself."""
    surface = _surface(tmp_path, {
        BOT: {"111": _member("Ada")},
        DM: {"111": _member("Ada")},
    })
    send = _Send()
    summary = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send,
        notification_ledger=NotificationLedger(
            str(tmp_path / "l.db")))
    assert summary["dm_skipped"] == 1
    assert len(send.sent) == 1
    assert len(send.dms) == 1 and send.group == []
    card = send.dms[0]
    assert "mining ready" in card["text"]
    assert "details in your DMs" not in card["text"]
    assert "member has sparks" not in card["text"]
    actions = [b[1] for row in card["buttons"] for b in row]
    from nomorals.social.chat.notification_ledger import group_scope_token
    assert f"mine {group_scope_token(BOT)}" in actions
    assert f"daily {group_scope_token(BOT)}" in actions


def test_all_routes_one_visible_actionable(tmp_path):
    """Screenshot 2 simulation: bot tick (ephemeral personal) +
    userbot tick (same room, own stamps) + DM/aggregate routes
    for the SAME claim events -> exactly one visible notice,
    parsed, with working scoped buttons.  A distinct later
    event (next day daily + mining window) delivers again."""
    surface = _surface(tmp_path, {
        BOT: {"111": _member("Ada")},
        USERBOT: {"111": _member("Ada")},
    })
    ledger = NotificationLedger(str(tmp_path / "l.db"))
    ephemeral = []

    class Adapter:
        def send_ephemeral(self, chat, user_id, text, *,
                           parse_mode="", buttons=None):
            ephemeral.append({
                "chat": chat.chat_id, "user": user_id,
                "text": text, "parse_mode": parse_mode,
                "buttons": buttons})
            return {"ok": True}

    send = _Send()
    first = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send,
        notification_ledger=ledger,
        adapters=[("telegram-bot", Adapter())],
        only_groups=[BOT])
    assert first["dm_ephemeral"] == 1
    # userbot view of the same room, same minute: its stamps are
    # empty, so only the single delivery identity can stop it
    second = run_economy_claim_tick_once(
        surface=surface, now=NOW + 30, send=send,
        notification_ledger=ledger, only_groups=[USERBOT])
    assert second["dm_pending"] == 0
    # exactly one visible actionable notice total
    assert len(ephemeral) == 1
    assert send.sent == []
    card = ephemeral[0]
    assert card["parse_mode"] == "HTML"
    actions = [b[1] for row in card["buttons"] for b in row]
    from nomorals.social.chat.notification_ledger import group_scope_token
    assert f"mine {group_scope_token(BOT)}" in actions
    # distinct events are not dropped: next day is a new daily
    # event and a new mining window
    third = run_economy_claim_tick_once(
        surface=surface, now=NOW + 86400, send=send,
        notification_ledger=ledger,
        adapters=[("telegram-bot", Adapter())],
        only_groups=[BOT])
    assert third["dm_ephemeral"] == 1
    assert len(ephemeral) == 2
    assert send.group == []


def test_pending_aggregate_once_across_bot_and_userbot(tmp_path):
    """Aggregate-as-door: members who never started the bot get
    ONE group aggregate between bot and userbot passes (the
    live duplicate aggregate), identity = claim-event set."""
    members = {"111": _member("Ada"), "222": _member("Bola")}
    surface = _surface(tmp_path, {
        BOT: dict(members), USERBOT: dict(members)})
    ledger = NotificationLedger(str(tmp_path / "l.db"))
    send = _Send(dm_error="Forbidden: bot can't initiate "
                          "conversation with a user")
    first = run_economy_claim_tick_once(
        surface=surface, now=NOW, send=send,
        notification_ledger=ledger, only_groups=[BOT])
    assert first["dm_pending"] == 2
    assert len(send.group) == 1
    assert "2 members have sparks ready" in send.group[0]["text"]
    assert "details in your DMs" not in send.group[0]["text"]
    second = run_economy_claim_tick_once(
        surface=surface, now=NOW + 30, send=send,
        notification_ledger=ledger, only_groups=[USERBOT])
    assert second["summary_suppressed"] >= 1
    assert len(send.group) == 1  # still one group message
    # userbot DM'd nobody (the 2 DM rows are the bot's refused
    # attempts that queued pending)
    assert [d for d in send.dms
            if d["platform"] == "telegram"] == []


def test_ephemeral_adapter_parses_and_carries_buttons():
    """The Bot API ephemeral send itself: parse_mode + inline
    keyboard ride the params (raw tags were the live bug)."""
    from nomorals.social.chat.base import ChatKind, ChatRef
    from nomorals.social.chat.telegram import TelegramBotAdapter

    adapter = TelegramBotAdapter(token="1:x", session=object())
    calls = []
    adapter._api = lambda method, **params: calls.append(
        (method, params)) or True
    chat = ChatRef(platform="telegram-bot", chat_id="-100111",
                   kind=ChatKind.GROUP)
    out = adapter.send_ephemeral(
        chat, "111", "✨ <b>Sparks waiting</b>",
        parse_mode="HTML",
        buttons=[[("⛏️ Mine", "mine #12345678")]])
    assert out["ok"]
    method, params = calls[-1]
    assert method == "sendMessage"
    assert params["parse_mode"] == "HTML"
    assert json.loads(
        params["ephemeral_message_parameters"]) == {
            "receiver_user_id": 111}
    keyboard = params["reply_markup"]["inline_keyboard"]
    assert keyboard[0][0]["text"] == "⛏️ Mine"
    assert "callback_data" in keyboard[0][0]


def _rt(surface):
    from nomorals.agents.partner.runtime_group import (
        RuntimeGroupMixin)

    class _RT(RuntimeGroupMixin):
        pass

    rt = _RT()
    rt._group_surface_obj = surface
    return rt


def _dm_msg(sender_id="111"):
    from nomorals.social.chat.base import ChatKind

    return SimpleNamespace(
        chat=SimpleNamespace(key=DM, platform="telegram-bot",
                             kind=ChatKind.DM),
        sender_id=sender_id, sender="Ada",
        sender_username="ada", text="", meta={},
        message_id="1", ts=NOW)


def test_dm_scoped_buttons_actually_claim(tmp_path):
    """The DM card's buttons claim the named group from the DM:
    mining + daily pay into that group's ledger; a non-member
    naming the group moves nothing (tenant isolation); the
    typed/numbered fallback parses as the same command."""
    from nomorals.social.chat.control import parse_control

    surface = _surface(tmp_path, {BOT: {"111": _member("Ada")}})
    surface.economy.verify_member(BOT, "111")
    rt = _rt(surface)
    before = surface.economy.balance(BOT, "111")
    out = rt._control_mine(_dm_msg(), f"in {BOT}")
    assert "group command" not in str(getattr(out, "text", out))
    assert surface.economy.balance(BOT, "111") > before
    mid = surface.economy.balance(BOT, "111")
    out = rt._control_group_daily(_dm_msg(), f"in {BOT}")
    assert "group command" not in str(getattr(out, "text", out))
    assert surface.economy.balance(BOT, "111") > mid
    # bare action in DM still refuses honestly (no group named)
    out = rt._control_mine(_dm_msg(), "")
    assert "group command" in str(getattr(out, "text", out))
    # non-member scoped tap: refused, nothing moves
    stranger_before = surface.economy.balance(BOT, "999")
    out = rt._control_mine(_dm_msg("999"), f"in {BOT}")
    assert "not in" in str(getattr(out, "text", out))
    assert surface.economy.balance(BOT, "999") == stranger_before
    # the actual button action (scope token) resolves in DM too
    from nomorals.social.chat.notification_ledger import (
        group_scope_token)

    out = rt._control_balance(_dm_msg(), group_scope_token(BOT))
    assert "group command" not in str(getattr(out, "text", out))
    out = rt._control_balance(_dm_msg("999"),
                              group_scope_token(BOT))
    # read-only DM listing of their OWN (empty) balances; the
    # named group's card never renders for a non-member
    assert "no balances" in str(getattr(out, "text", out))
    # numbered/typed fallback shape parses with its scope
    cmd = parse_control(f"/mine in {BOT}")
    assert cmd is not None and cmd.kind == "mine"
    assert cmd.tail == f"in {BOT}"
    cmd = parse_control(f"/daily in {BOT}")
    assert cmd is not None and cmd.kind == "daily"


def test_arena_sibling_personal_group_same_destination(tmp_path):
    """Sibling audit: arena personal+group intents for one event
    in a DM-shaped tenant resolve to one destination -> one
    notice; distinct market-news keys both deliver (the "key"
    identity was ignored and distinct events dropped)."""
    from nomorals.arena.binding import deliver_arena_notifications

    ledger = NotificationLedger(str(tmp_path / "l.db"))
    sent = []

    def transport(tenant, member, text, intent):
        sent.append((tenant, member, text))
        return "1"

    intents = [
        {"tenant": DM, "member": "111", "kind": "world_decree",
         "text": "decree: title",
         "event_key": "world:decree:abc"},
        {"tenant": DM, "member": "group", "kind": "world_decree",
         "text": "decree on 111",
         "event_key": "world:decree:abc:group"},
        {"tenant": BOT, "member": "group", "kind": "market_news",
         "text": "news one", "key": "mkt:news:x:1"},
        {"tenant": BOT, "member": "group", "kind": "market_news",
         "text": "news two", "key": "mkt:news:x:2"},
    ]
    out = deliver_arena_notifications(
        intents, ledger=ledger, transport=transport, now=NOW)
    texts = [t for _, _, t in sent]
    assert texts == ["decree: title", "news one", "news two"]
    # replay: exactly-once, nothing re-sends
    deliver_arena_notifications(
        intents, ledger=ledger, transport=transport, now=NOW + 60)
    assert [t for _, _, t in sent] == texts
