"""Group commands: only the public bot answers (gapfix192, owner
order 2026-12-01 04:20 MST — the double reply is STILL an issue in
groups: "in group the public bot should be the only one that reply
commands and all in groups they both are in on telegram").

The 1b8b6abd repair staggered the two surfaces by role (the bot
fails over fast, the owner waits and observes) — but the failover
still FIRES on unproven absence, and its proofs (the shared-claims
ledger and the IN-MEMORY room observation) live only inside one
runtime. A second runtime, or a missed observation, cannot see
the bot's answer, so the failover answers anyway: that is the
doubling vector, and no stagger can close it. The owner's rule
closes it instead: in a group where the bot is VERIFIED present,
a non-bot surface returns "down" — it stands down silently, NO
deferral is armed, NO failover exists. The public bot owns group
commands, full stop.

The law pinned here (all in _command_arbitration, no second
decider):

* Bot-present Telegram group, member's /help, /ping, or
  /help@Nomorals_bot: the userbot verdict is "down", the bot
  verdict is "handle" — exactly ONE answer total, from the bot
  adapter only, and the +9s sweep (past the old 8s window)
  adds nothing. No late failover.
* /game with no live room in a bot-present group: the userbot
  verdict is "down"; the bot defers and fails over at +4s —
  one game list (the room is claimed, so no §33 refusal) from
  the bot only.
* /game with a live room in the BOT runtime's engine: the bot
  answers at once, the userbot stands down — one answer, bot
  only. (Rule (1.5) kept: the live-room owner answers at once;
  a non-owner in a bot-present group stands down rather than
  deferring a game command it cannot end.)
* A command addressed to the userbot itself (/ping@Peacethefirst)
  is NOT stood down — a member naming the owner's own account
  wants the userbot, not the bot.
* A bot-less group still gets its answer: unproven standing
  defers, and the +9s sweep answers exactly once. Verified
  absent goes through the claim race ("handle"). No silence
  traded for the double.
* WhatsApp groups follow the same rule by the same
  verified-present state, with the bot decided by ACCOUNT
  (bot JID vs owner JID), never by platform name — both
  WhatsApp runtimes are platform "whatsapp", so the name test
  would stand the WhatsApp BOT runtime down too and silence
  the group. Unseeded registry fails closed: both defer, never
  silent.
* _operates_public_bot is ground (c) of _is_owner_surface as a
  tri-state, without the sender ground: True = provably the
  bot, False = provably not the bot, None = cannot be told.
  None fails toward defer, never toward a stand-down.
* GAME/SYSTEM POSTS (owner live report 2026-12-01 ~09:01 MST:
  "Even game messages and stuffs like that"): the same rule
  at the post seam, not the command seam. _claim_system_send
  is the single exactly-once gate every group system post
  rides (notices, conflict feed incl. supply drops, proposal
  feed, math closes, ask answers, action notices) — a
  non-bot copy in a bot-present room returns False at once,
  no claim, no bot-first wait. The generation gate
  (may_open_events, runtime -> handle_message ->
  conflict_cycle) keeps that copy from opening a drop/score
  its own store owns. A bot-less room still gets its post.
"""
from __future__ import annotations

import contextlib
import json
import os
import random
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nomorals.agents.context import build_context
from nomorals.agents.partner.failures import clear_failures
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.games.games.base import MultiGame
from nomorals.games.players import Player
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway
from tests.frozen_clock import MIDDAY_TS

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None

# Telegram identities (the live ids, from the owner's account).
BOT_TG_ID = "8133295902"
OWNER_TG_ID = "5478650254"
MEMBER_TG_ID = "111222333"
TG_GROUP_ID = "-1001234567890"
TG_GROUP_KEY_BOT = f"telegram-bot:{TG_GROUP_ID}"
TG_GROUP_KEY_USER = f"telegram:{TG_GROUP_ID}"

# WhatsApp identities (the groupdup rig's).
OWNER_JID = "2348065574087@s.whatsapp.net"
OWNER_DIGITS = "2348065574087"
BOT_JID = "2348000000001@s.whatsapp.net"
WA_GROUP_JID = "120363123456789@g.us"
WA_GROUP_KEY = f"whatsapp:{WA_GROUP_JID}"


class FakeTickGame(MultiGame):
    """A clock-driven game with no AI seats and no model calls:
    the timeout path is pure engine, so the live-room test
    measures arbitration, not the brain."""

    name = "faketick"
    move_timeout = 60.0
    stall_limit = 3


class RecordingAdapter(ChatAdapter):
    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list[tuple[str, Any]] = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons: Any = None, reply_keyboard: Any = None,
             parse_mode: str = "") -> SendResult:
        self.sent.append((text, buttons))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class TgBotAdapter(RecordingAdapter):
    """The public bot surface: a Bot API account."""

    def __init__(self) -> None:
        super().__init__("telegram-bot")
        self._bot_id = BOT_TG_ID
        self._bot_username = "Nomorals_bot"


class TgUserAdapter(RecordingAdapter):
    """The owner's own account (userbot): MTProto, no _bot_id."""

    def __init__(self) -> None:
        super().__init__("telegram")
        self._me_id = OWNER_TG_ID
        self._me_username = "Peacethefirst"


class WAAdapter(RecordingAdapter):
    """A WhatsApp surface: its own account JID plus a canned
    group roster (the bot is an admin; the owner is an admin)."""

    def __init__(self, name: str, user_jid: str) -> None:
        super().__init__(name)
        self.user_jid = user_jid
        self.user_lid = ""

    def group_participants(self, chat) -> list[dict[str, Any]]:
        return [
            {"jid": BOT_JID, "name": "Nomorals-2.0 Devon",
             "role": "admin"},
            {"jid": OWNER_JID, "name": "death", "role": "admin"},
        ]

    def admin_member(self, chat, user_id: str) -> dict[str, Any]:
        for row in self.group_participants(chat):
            if row["jid"] == user_id:
                return {"ok": True, "status": "administrator",
                        "role": row["role"], "jid": row["jid"],
                        "name": row["name"]}
        return {"ok": False, "error": "member not in the group roster"}


def _context(home: str):
    settings = load_settings(overrides={
        "home": home,
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.enabled": "false",
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)
    ws = Path(context.settings.workspace_dir)
    for marker in ("pulse_last_run.json",
                   "pulse_last_run_afternoon.json",
                   "pulse_last_run_evening.json",
                   "pulse_last_run_midnight.json"):
        (ws / marker).write_text(
            json.dumps({"ts": MIDDAY_TS, "delivered_text": True}),
            encoding="utf-8")
    context.db.execute(
        "INSERT OR REPLACE INTO briefings (id, date, sections_json,"
        " generated_at) VALUES (?, ?, '[]', ?)",
        ("gapfix192", "2000-01-01", MIDDAY_TS))
    return context


def _runtime(context, adapters):
    gateway = ChatGateway(adapters, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    runtime.brain.presence_rng = random.Random(34)
    runtime._typing_enabled = lambda chat: False
    return runtime


def _seed_owner_wa(runtime) -> None:
    """The owner registry knows the owner's WhatsApp identity
    (the §15 pairing registry seeds it on the live box) — the
    proof the WhatsApp bot-account check needs."""
    runtime._owner_registry().seed(accounts=[
        SimpleNamespace(platform="whatsapp",
                        identity=OWNER_DIGITS),
    ])


def _texts(adapter):
    return [t for t, _b in adapter.sent]


def _tg_chat(platform: str) -> ChatRef:
    return ChatRef(platform=platform, chat_id=TG_GROUP_ID,
                   kind=ChatKind.GROUP)


def _tg_msg(text: str, message_id: str, *, platform: str,
            sender_id: str = MEMBER_TG_ID, sender: str = "member",
            is_owner: bool = False) -> ChatMessage:
    msg = ChatMessage(chat=_tg_chat(platform), incoming=True,
                      text=text, sender=sender,
                      message_id=message_id,
                      meta={"is_owner": is_owner})
    msg.sender_id = sender_id
    return msg


def _wa_chat() -> ChatRef:
    return ChatRef(platform="whatsapp", chat_id=WA_GROUP_JID,
                   kind=ChatKind.GROUP)


def _wa_msg(text: str, message_id: str, *,
            sender_id: str = "2348099999999@s.whatsapp.net",
            sender: str = "member",
            is_owner: bool = False) -> ChatMessage:
    msg = ChatMessage(chat=_wa_chat(), incoming=True,
                      text=text, sender=sender,
                      message_id=message_id,
                      meta={"is_owner": is_owner})
    msg.sender_id = sender_id
    return msg


def _arbitrate(runtime, message) -> str:
    from nomorals.social.chat.control import parse_control

    command = parse_control(message.text)
    assert command is not None, message.text
    return runtime._command_arbitration(message, command)


def _stamp_bot_present(rt_bot, rt_user) -> None:
    """The bot is verified present, as each runtime's own probe
    would record it: the bot runtime stamps its own key, the
    userbot runtime stamps its own key. (The stamp is per-key:
    the durable store reads the exact key, and the family merge
    in _claim_facts covers only one runtime's LOCAL store — so
    in the two-runtime rig each runtime stamps the key it reads.
    Live, the single-runtime mixed gateway merges the stamp
    across the family in its local store; see SURVEY.md for the
    split-shape probe remainder.)"""
    rt_bot._group_surface().note_bot_admin(
        TG_GROUP_KEY_BOT, True, bot_jid=BOT_TG_ID)
    rt_user._group_surface().note_bot_admin(
        TG_GROUP_KEY_USER, True, bot_jid=BOT_TG_ID)
    assert rt_bot._group_surface().claim_state(
        TG_GROUP_KEY_BOT)["bot_admin"] is True
    state = rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)
    assert state["bot_admin"] is True, state


def _stamp_bot_present_wa(rt_bot, rt_user) -> None:
    rt_bot._group_surface().note_bot_admin(
        WA_GROUP_KEY, True, bot_jid=BOT_JID)
    state = rt_user._group_surface().claim_state(WA_GROUP_KEY)
    assert state["bot_admin"] is True, state


@pytest.fixture()
def shared_claims_file(monkeypatch):
    """One temp shared-claims file for the test, via the env
    override both runtimes read — the per-test isolation the
    shared store needs."""
    tmp = tempfile.TemporaryDirectory(prefix="nm-g192-shared-",
                                      dir=_TEST_TMPDIR)
    path = str(Path(tmp.name) / "claims.db")
    monkeypatch.setenv("NM_SHARED_CLAIMS", path)
    yield path
    tmp.cleanup()


def _make_split_telegram(shared_claims_file):
    clear_failures()
    tmp_bot = tempfile.TemporaryDirectory(prefix="nm-g192-bot-",
                                          dir=_TEST_TMPDIR)
    tmp_user = tempfile.TemporaryDirectory(prefix="nm-g192-user-",
                                           dir=_TEST_TMPDIR)
    ctx_bot = _context(tmp_bot.name)
    ctx_user = _context(tmp_user.name)
    ad_bot = {"telegram-bot": TgBotAdapter()}
    ad_user = {"telegram": TgUserAdapter()}
    rt_bot = _runtime(ctx_bot, ad_bot)
    rt_user = _runtime(ctx_user, ad_user)
    return ((rt_bot, ad_bot, ctx_bot, tmp_bot),
            (rt_user, ad_user, ctx_user, tmp_user))


def _teardown_split(pair):
    for _rt, _ad, context, tmp in pair:
        with contextlib.suppress(Exception):  # teardown only
            _rt.stop()
        context.close()
        tmp.cleanup()


@pytest.fixture()
def split_telegram(shared_claims_file):
    pair = _make_split_telegram(shared_claims_file)
    yield pair
    _teardown_split(pair)


def _make_split_whatsapp(*, seed: bool):
    clear_failures()
    tmp_bot = tempfile.TemporaryDirectory(prefix="nm-g192-wbot-",
                                          dir=_TEST_TMPDIR)
    tmp_user = tempfile.TemporaryDirectory(prefix="nm-g192-wuser-",
                                           dir=_TEST_TMPDIR)
    ctx_bot = _context(tmp_bot.name)
    ctx_user = _context(tmp_user.name)
    ad_bot = {"whatsapp": WAAdapter("whatsapp", BOT_JID)}
    ad_user = {"whatsapp": WAAdapter("whatsapp", OWNER_JID)}
    rt_bot = _runtime(ctx_bot, ad_bot)
    rt_user = _runtime(ctx_user, ad_user)
    if seed:
        _seed_owner_wa(rt_bot)
        _seed_owner_wa(rt_user)
    return ((rt_bot, ad_bot, ctx_bot, tmp_bot),
            (rt_user, ad_user, ctx_user, tmp_user))


@pytest.fixture()
def split_whatsapp(shared_claims_file):
    pair = _make_split_whatsapp(seed=True)
    yield pair
    _teardown_split(pair)


@pytest.fixture()
def split_whatsapp_unseeded(shared_claims_file):
    pair = _make_split_whatsapp(seed=False)
    yield pair
    _teardown_split(pair)


def _start_room(runtime, key: str) -> Any:
    """A live room in the BOT runtime's engine (setup, not the
    behaviour under test)."""
    engine = runtime._game_engine()
    engine.register(FakeTickGame())
    host = Player.from_sender("telegram", OWNER_TG_ID, "death")
    room, _msgs = engine.start(key, "faketick", host,
                               kind="group")
    assert engine.live(key) is not None
    return room


# ── the predicate ─────────────────────────────────────────────

def test_operates_public_bot_telegram(split_telegram):
    """The tri-state, Telegram shapes: _bot_id proves the bot,
    _me_id without _bot_id proves the userbot."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_telegram
    assert rt_bot._operates_public_bot("telegram-bot") is True
    assert rt_user._operates_public_bot("telegram") is False
    # A surface with no adapter at all is unproven, never the bot.
    assert rt_bot._operates_public_bot("discord") is None


def test_operates_public_bot_whatsapp(split_whatsapp):
    """WhatsApp shapes, registry seeded: the bot JID proves the
    bot, the owner JID proves NOT the bot."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_whatsapp
    assert rt_bot._operates_public_bot("whatsapp") is True
    assert rt_user._operates_public_bot("whatsapp") is False


def test_operates_public_bot_whatsapp_unseeded(
        split_whatsapp_unseeded):
    """WhatsApp shapes, registry UNSEEDED: neither copy can be
    told — both None, so both fail toward defer, never toward
    a stand-down that would silence the group."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_whatsapp_unseeded
    assert rt_bot._operates_public_bot("whatsapp") is None
    assert rt_user._operates_public_bot("whatsapp") is None


# ── verdicts: bot-present Telegram group ──────────────────────

def test_bot_present_help_userbot_down_bot_handles(split_telegram):
    """The owner's case, verdict level: a member's /help in a
    bot-present group — userbot "down", bot "handle"."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    assert _arbitrate(
        rt_user, _tg_msg("/help", "h1", platform="telegram")) \
        == "down"
    assert _arbitrate(
        rt_bot, _tg_msg("/help", "h1", platform="telegram-bot")) \
        == "handle"


def test_bot_present_ping_and_addressed_help(split_telegram):
    """The same stand-down for a control command (/ping) and
    for a command addressed to the bot (/help@Nomorals_bot) —
    the Telegram group menu inserts the @BotName, and that
    copy must stand down too."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    assert _arbitrate(
        rt_user, _tg_msg("/ping", "p1", platform="telegram")) \
        == "down"
    assert _arbitrate(
        rt_bot, _tg_msg("/ping", "p1", platform="telegram-bot")) \
        == "handle"
    assert _arbitrate(
        rt_user,
        _tg_msg("/help@Nomorals_bot", "h2",
                platform="telegram")) == "down"
    assert _arbitrate(
        rt_bot,
        _tg_msg("/help@Nomorals_bot", "h2",
                platform="telegram-bot")) == "handle"


def test_bot_present_addressed_to_userbot_not_stood_down(
        split_telegram):
    """The carve-out: a command addressed to the owner's OWN
    account (/ping@Peacethefirst) is not the bot's to own —
    the userbot verdict is NOT "down"."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    assert _arbitrate(
        rt_user,
        _tg_msg("/ping@Peacethefirst", "p9",
                platform="telegram")) != "down"


def test_bot_present_game_no_room_userbot_down(split_telegram):
    """Rule (1.5), no live room: the userbot copy of /game in
    a bot-present group stands down instead of deferring a
    game command it cannot end. The bot copy defers (and fails
    over, as before)."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    assert _arbitrate(
        rt_user, _tg_msg("/game", "g1", platform="telegram")) \
        == "down"
    assert _arbitrate(
        rt_bot, _tg_msg("/game", "g1", platform="telegram-bot")) \
        == "defer"


def test_bot_present_game_live_room_bot_handles(split_telegram):
    """Rule (1.5) kept: the live-room owner answers at once.
    The room lives in the BOT runtime's engine, so the bot
    copy handles and the userbot copy (no room in its engine)
    stands down."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    _start_room(rt_bot, TG_GROUP_KEY_BOT)
    assert rt_user._game_engine().live(TG_GROUP_KEY_USER) is None
    assert _arbitrate(
        rt_bot, _tg_msg("/game", "g2", platform="telegram-bot")) \
        == "handle"
    assert _arbitrate(
        rt_user, _tg_msg("/game", "g2", platform="telegram")) \
        == "down"


# ── end to end: one answer, bot only, no late failover ────────

def test_bot_present_help_exactly_one_reply_bot_only(
        split_telegram):
    """The owner's case, end to end: a member's /help on both
    surfaces — exactly ONE answer, from the bot adapter only,
    and the +9s sweep (past the old 8s window) adds nothing.
    No late failover."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    assert rt_user._peer_deferral().pending_count() == 0
    rt_bot._process_inner(
        _tg_msg("/help", "h1", platform="telegram-bot"))
    rt_user._process_inner(
        _tg_msg("/help", "h1", platform="telegram"))
    assert _texts(ad_user["telegram"]) == []
    # The long group help arrives as ONE reader introduction
    # (helpdouble, 2026-12-02: the (i/n)-chunked two-message help
    # was the last command still reading as a double — long
    # buttoned/markup control replies now ride the reader) — one
    # reply, from the bot only.
    bot_texts = _texts(ad_bot["telegram-bot"])
    assert len(bot_texts) >= 1, bot_texts
    assert "what I do here" in " ".join(bot_texts), bot_texts
    # The userbot armed NO deferral (verdict "down"), so there
    # is nothing for any sweep to re-arm or fail over.
    assert rt_user._peer_deferral().pending_count() == 0
    assert rt_bot._peer_deferral().pending_count() == 0
    rt_bot._sweep_peer_deferrals(now=time.time() + 9.0)
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    assert _texts(ad_user["telegram"]) == []
    assert _texts(ad_bot["telegram-bot"]) == bot_texts


def test_bot_present_ping_exactly_one_reply_bot_only(
        split_telegram):
    """The same, for a control command: /ping gets one "pong",
    from the bot only, and the +9s sweep adds nothing."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    rt_bot._process_inner(
        _tg_msg("/ping", "p1", platform="telegram-bot"))
    rt_user._process_inner(
        _tg_msg("/ping", "p1", platform="telegram"))
    assert _texts(ad_user["telegram"]) == []
    # /ping answers with the journey text ("🏓 pong — ..."),
    # one send.
    bot_texts = _texts(ad_bot["telegram-bot"])
    assert len(bot_texts) == 1, bot_texts
    assert "pong" in bot_texts[0]
    rt_bot._sweep_peer_deferrals(now=time.time() + 9.0)
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    assert _texts(ad_user["telegram"]) == []
    assert _texts(ad_bot["telegram-bot"]) == bot_texts


def test_bot_present_game_no_room_one_reply_bot_only(
        split_telegram):
    """The game command with no live room, end to end: the
    userbot stands down; the bot defers and fails over at +4s
    — one game list (the room is claimed, so no §33 refusal),
    from the bot only, and the +9s sweep adds nothing.

    Re-pinned (slice 230): the old pin asserted the literal
    "games — start one with /game", which no current render
    contains — list_games() now heads the list "games — 51
    total, start one with /game <name>:" (the computed total,
    pinned by test_games_slice1.py / test_deadthings_games.py),
    and the delivered reply rides the reader (the 7k-char
    list paginates to a 4-page document, the same long-reply
    treatment the /help test in this file documents), so
    "/game <name>" arrives HTML-escaped inside <code> tags.
    The failover DOES answer with the game list — page 1 of
    the document IS the list — so the pin is re-aimed at the
    markers the current render actually carries, at the same
    strength: the total header and a real game row, plus the
    exactly-one-reply shape unchanged."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    rt_bot._process_inner(
        _tg_msg("/game", "g1", platform="telegram-bot"))
    rt_user._process_inner(
        _tg_msg("/game", "g1", platform="telegram"))
    assert _texts(ad_user["telegram"]) == []
    assert _texts(ad_bot["telegram-bot"]) == []
    assert rt_user._peer_deferral().pending_count() == 0
    assert rt_bot._peer_deferral().pending_count() == 1
    rt_bot._sweep_peer_deferrals(now=time.time() + 4.0)
    rt_user._sweep_peer_deferrals(now=time.time() + 4.0)
    bot_texts = _texts(ad_bot["telegram-bot"])
    assert _texts(ad_user["telegram"]) == []
    assert len(bot_texts) >= 1, bot_texts
    joined = " ".join(bot_texts)
    # The game list, as the reader renders it: the computed-total
    # header and a real game row, both on page 1 of the document.
    assert "total, start one with" in joined, bot_texts
    assert "/game wordchain" in joined, bot_texts
    assert "— easy —" in joined, bot_texts
    rt_bot._sweep_peer_deferrals(now=time.time() + 9.0)
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    assert _texts(ad_user["telegram"]) == []
    assert _texts(ad_bot["telegram-bot"]) == bot_texts


def test_bot_present_game_no_room_list_header_raw(split_telegram):
    """Negative control for the re-pin above: the list the
    failover serves, at the unit level — _control_game("") on
    the bot runtime returns the game list headed, literally,
    "games — 51 total, start one with /game <name>:". If
    production ever stopped serving a list (or dropped the
    total header), this fails while the re-pinned end-to-end
    test above would still be meaningful — the re-pin is not
    vacuous."""
    (rt_bot, _ad_b, _c_b, _t_b), (_rt_u, _ad_u, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, _rt_u)
    reply = rt_bot._control_game("", TG_GROUP_KEY_BOT,
                                 kind="group")
    text = reply.text if hasattr(reply, "text") else str(reply)
    assert text.startswith(
        "games — 51 total, start one with /game <name>:"), \
        text[:200]
    assert "/game wordchain" in text
    assert "/game mafia" in text


def test_bot_present_game_live_room_one_reply_bot_only(
        split_telegram):
    """The live-room game command, end to end: the bot answers
    at once (it owns the room); the userbot sends nothing, and
    the +9s sweep adds nothing."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    _start_room(rt_bot, TG_GROUP_KEY_BOT)
    rt_bot._process_inner(
        _tg_msg("/game", "g2", platform="telegram-bot"))
    rt_user._process_inner(
        _tg_msg("/game", "g2", platform="telegram"))
    assert _texts(ad_user["telegram"]) == []
    assert len(_texts(ad_bot["telegram-bot"])) >= 1, \
        _texts(ad_bot["telegram-bot"])
    bot_n = len(_texts(ad_bot["telegram-bot"]))
    rt_bot._sweep_peer_deferrals(now=time.time() + 9.0)
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    assert _texts(ad_user["telegram"]) == []
    assert len(_texts(ad_bot["telegram-bot"])) == bot_n


# ── bot-less groups still get their answer ────────────────────

def test_botless_group_defers_then_answers_once(split_telegram):
    """No silence traded: unproven standing defers, and the
    +9s sweep answers exactly once — the userbot still serves
    a group the bot is not verified in."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_telegram
    assert rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)["bot_admin"] is None
    assert _arbitrate(
        rt_user, _tg_msg("/ping", "p1", platform="telegram")) \
        == "defer"
    rt_user._process_inner(
        _tg_msg("/ping", "p1", platform="telegram"))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    user_texts = _texts(ad_user["telegram"])
    assert len(user_texts) == 1, user_texts
    assert "pong" in user_texts[0]


def test_verified_absent_group_claim_race(split_telegram):
    """Verified ABSENT (the probe found the bot is not a member
    at all): no bot copy is coming, so the claim race decides
    — the userbot handles at once, as before. Absence is the
    PRESENCE fact: a bare admin=False stamp proves only "not an
    admin" (a member bot stamps exactly that), so the departure
    stamp — presence False — is what settles it."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_telegram
    rt_bot._group_surface().note_bot_admin(
        TG_GROUP_KEY_BOT, False, bot_jid=BOT_TG_ID)
    rt_user._group_surface().note_bot_admin(
        TG_GROUP_KEY_USER, False, bot_jid=BOT_TG_ID)
    rt_bot._group_surface().note_bot_presence(
        TG_GROUP_KEY_BOT, False, bot_jid=BOT_TG_ID)
    rt_user._group_surface().note_bot_presence(
        TG_GROUP_KEY_USER, False, bot_jid=BOT_TG_ID)
    state = rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)
    assert state["bot_admin"] is False, state
    assert state["bot_present"] is False, state
    assert _arbitrate(
        rt_user, _tg_msg("/ping", "p1", platform="telegram")) \
        == "handle"


# ── WhatsApp shape ────────────────────────────────────────────

def test_whatsapp_bot_present_bot_handles_userbot_down(
        split_whatsapp):
    """The same rule on WhatsApp, decided by ACCOUNT: the bot
    runtime handles, the owner runtime stands down — and the
    bot is not silenced by the platform-name test (both are
    platform "whatsapp")."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_whatsapp
    _stamp_bot_present_wa(rt_bot, rt_user)
    assert _arbitrate(rt_user, _wa_msg("/ping", "p1")) == "down"
    assert _arbitrate(rt_bot, _wa_msg("/ping", "p1")) == "handle"


# ── game/system POSTS: one post, bot only ─────────────────────
# (owner live report 2026-12-01 ~09:01 MST: "Even game
# messages and stuffs like that" — supply drops and the like
# also arrive twice. Same rule as commands, at the post
# seam: the drain gate in _claim_system_send stands a
# non-bot copy down at once when the bot is verified
# present, and the generation gate (may_open_events) keeps
# that copy from opening a drop/score its own store owns.
# The seam: surface.handle_message -> conflict_cycle opens
# the drop -> conflict_feed -> runtime _post_conflict_feed
# -> _sysdrop_render -> _claim_system_send -> _send.)

class _Rng:
    """The test's dice: random() returns the chosen roll."""

    def __init__(self, roll: float = 0.0) -> None:
        self.roll = roll

    def random(self) -> float:
        return self.roll

    def uniform(self, a: float, b: float) -> float:
        return 1.0

    def randint(self, a: int, b: int) -> int:
        return a

    def choice(self, seq):
        return list(seq)[0]


def _mode_drops(runtime, key: str) -> None:
    """The group's conflict config: mode on, one drop a day,
    drop_chance 1.0 — every cycle opens a drop (the runtime's
    cycle rolls an unseeded Random, and any roll is < 1.0)."""
    surface = runtime._group_surface()
    cfg = dict(surface.store.settings(key)["conflict"])
    cfg["mode"] = "crime"
    cfg["drops_per_day"] = 1
    cfg["drop_chance"] = 1.0
    surface.update_settings(key, conflict=cfg)


def _open_drops(runtime, key: str) -> int:
    state = runtime._group_surface().conflict._load_state(key)
    return sum(1 for d in (state.get("drops") or {}).values()
               if d.get("status") == "open")


def _drop_posts(adapter) -> list[str]:
    return [t for t in _texts(adapter) if "Supply drop" in t]


def _plain_msg(message_id: str, *, platform: str) -> ChatMessage:
    return _tg_msg("hello group", message_id, platform=platform)


def test_posts_bot_present_one_drop_post_bot_only(
        split_telegram):
    """The owner's live case, end to end: a plain message on
    both surfaces in a bot-present group — exactly ONE supply
    drop post, from the bot adapter only. The userbot copy
    opens no drop in its own store (generation gate) and
    posts nothing (drain gate), even processed FIRST."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    _mode_drops(rt_bot, TG_GROUP_KEY_BOT)
    _mode_drops(rt_user, TG_GROUP_KEY_USER)
    rt_user._process_inner(
        _plain_msg("d1", platform="telegram"))
    rt_bot._process_inner(
        _plain_msg("d1", platform="telegram-bot"))
    assert _drop_posts(ad_user["telegram"]) == []
    bot_drops = _drop_posts(ad_bot["telegram-bot"])
    assert len(bot_drops) == 1, bot_drops
    # The stood-down copy opened nothing: no orphaned drop
    # sits unfunded in its store, expiring unannounced.
    assert _open_drops(rt_user, TG_GROUP_KEY_USER) == 0
    assert _open_drops(rt_bot, TG_GROUP_KEY_BOT) == 1
    feed = rt_user._group_surface()._extras(
        TG_GROUP_KEY_USER).get("conflict_feed") or []
    assert feed == []


def test_posts_drain_gate_stands_down_at_once(split_telegram):
    """The drain gate, unit level: in a bot-present room a
    non-bot copy's _claim_system_send returns False at once
    (no claim, no bot-first wait); the bot copy claims and
    sends. The gate is the single seam every system post
    rides — notices, feeds, closes, asks."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(rt_bot, rt_user)
    chat_user = _tg_chat("telegram")
    chat_bot = _tg_chat("telegram-bot")
    surf_user = rt_user._group_surface()
    surf_bot = rt_bot._group_surface()
    assert rt_user._claim_system_send(
        chat_user, "notice", "test notice gapfix192",
        surface=surf_user, group_key=TG_GROUP_KEY_USER) is False
    assert rt_bot._claim_system_send(
        chat_bot, "notice", "test notice gapfix192",
        surface=surf_bot, group_key=TG_GROUP_KEY_BOT) is True


def _designate_no_bot(runtime, key: str) -> None:
    """The room the owner claimed for Devon but the bot never
    joined: designated, bot standing UNPROVEN (bot_admin /
    bot_present None). The theatre gate (system_output_allowed)
    passes on designation alone, so the cycle runs — but the
    drain gate's verified-present check stays False, so the
    userbot still posts. This is the real bot-less shape; an
    undesignated userbot-platform room is §33-suppressed and
    posts nothing by design (see test_drops_suppressed_in_an_
    unclaimed_room)."""
    surface = runtime._group_surface()
    surface.store.data[key].setdefault(
        "settings", {})["system_claim"] = {"designated": True}
    state = surface.claim_state(key)
    assert state["designated"] is True, state
    assert state["bot_admin"] is None, state
    assert state["bot_present"] is None, state


def test_posts_botless_userbot_still_posts(split_telegram):
    """No silence traded for posts either: in a group the bot
    is NOT verified in, the userbot opens the drop and posts
    it — one drop post, from the userbot adapter."""
    (_rt_bot, _ad_b, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_telegram
    _mode_drops(rt_user, TG_GROUP_KEY_USER)
    _designate_no_bot(rt_user, TG_GROUP_KEY_USER)
    rt_user._process_inner(
        _plain_msg("d2", platform="telegram"))
    user_drops = _drop_posts(ad_user["telegram"])
    assert len(user_drops) == 1, user_drops
    assert _open_drops(rt_user, TG_GROUP_KEY_USER) == 1


def test_posts_generation_gate_surface_level(split_telegram):
    """The generation gate, surface level: may_open_events
    False opens no drop and queues no feed entry (the roll
    would open one — rng 0.0 < drop_chance); None keeps the
    old behaviour and opens exactly one."""
    (_rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_telegram
    _stamp_bot_present(_rt_bot, rt_user)
    _mode_drops(rt_user, TG_GROUP_KEY_USER)
    surface = rt_user._group_surface()
    surface.conflict_cycle(
        TG_GROUP_KEY_USER, rng=_Rng(0.0), now=time.time(),
        may_open_events=False)
    assert _open_drops(rt_user, TG_GROUP_KEY_USER) == 0
    feed = surface._extras(TG_GROUP_KEY_USER).get(
        "conflict_feed") or []
    assert feed == []
    surface.conflict_cycle(
        TG_GROUP_KEY_USER, rng=_Rng(0.0), now=time.time(),
        may_open_events=None)
    assert _open_drops(rt_user, TG_GROUP_KEY_USER) == 1
    feed = surface._extras(TG_GROUP_KEY_USER).get(
        "conflict_feed") or []
    assert len(feed) == 1 and feed[0]["kind"] == "sysdrop"


def test_whatsapp_unseeded_both_defer(split_whatsapp_unseeded):
    """WhatsApp, registry unseeded: neither copy can be told
    from the other, so BOTH defer — the failover still serves
    the group, never silence."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = \
        split_whatsapp_unseeded
    _stamp_bot_present_wa(rt_bot, rt_user)
    assert _arbitrate(rt_user, _wa_msg("/ping", "p1")) == "defer"
    assert _arbitrate(rt_bot, _wa_msg("/ping", "p1")) == "defer"
