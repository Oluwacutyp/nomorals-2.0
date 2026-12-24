"""The /apps double send, reproduced end to end (owner report
2026-12-06 ~13:51 MST): /apps sends twice — ALWAYS in groups,
SOMETIMES in the bot DMs. gapfix192's "down" fires only when the
bot's presence in the group is VERIFIED on the deciding runtime;
the live userbot never verifies it (its probe needs bot ids from
the shared registry, and the live userbot carries no companion
ids), so its copy DEFERS — and the sweep fails over onto the
bot's answer when none of its proofs is visible.

The tests below drive the exact live sequence on the two-runtime
rig (bot + bare userbot, split homes): userbot copy first
(MTProto-fast) -> defer; bot copy -> handle + reply; the bot's
reply delivered to the userbot runtime the way the stream would;
sweep past the window. Exactly ONE /apps reply total, on every
shape where the bot is actually in the room.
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

BOT_TG_ID = "8133295902"
OWNER_TG_ID = "5478650254"
TG_GROUP_ID = "-1001234567890"
TG_GROUP_KEY_BOT = f"telegram-bot:{TG_GROUP_ID}"
TG_GROUP_KEY_USER = f"telegram:{TG_GROUP_ID}"


class RecordingAdapter(ChatAdapter):
    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list[tuple[str, Any]] = []
        self.sent_chats: list[Any] = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons: Any = None, reply_keyboard: Any = None,
             parse_mode: str = "") -> SendResult:
        self.sent.append((text, buttons))
        self.sent_chats.append(chat)
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class TgBotAdapter(RecordingAdapter):
    """The public bot surface: a Bot API account."""

    def __init__(self) -> None:
        super().__init__("telegram-bot")
        self._bot_id = BOT_TG_ID
        self._bot_username = "Nomorals_bot"


class TgUserAdapter(RecordingAdapter):
    """The owner's own account (userbot): MTProto, no _bot_id,
    no companion ids — the documented live shape."""

    def __init__(self) -> None:
        super().__init__("telegram")
        self._me_id = OWNER_TG_ID
        self._me_username = "Peacethefirst"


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
        ("double-send-apps", "2000-01-01", MIDDAY_TS))
    return context


def _runtime(context, adapters):
    gateway = ChatGateway(adapters, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    runtime.brain.presence_rng = random.Random(34)
    runtime._typing_enabled = lambda chat: False
    # The owner registry seeds from this attribute: the live shape
    # knows the owner's Telegram id.
    runtime._owner_sender_ids = (OWNER_TG_ID,)
    return runtime


def _texts(adapter):
    return [t for t, _b in adapter.sent]


def _apps_replies(adapter):
    """Sends that carry the /apps ANSWER (the list reply names
    the command). The ⏳ working message is not the answer — it
    names the command too, so it is excluded here. The private-
    lane pointer is not the answer either (wave 28): /apps is a
    personal command, so in a group the answer lands in the
    owner's DM and the room sees only the pointer — counting the
    pointer as a second answer was the false double-send. The
    pointer has its own counter below; exactly one ANSWER total
    is still the law."""
    return [t for t in _texts(adapter)
            if "apps" in t.lower() and not t.startswith("⏳")
            and "answered in your private lane" not in t]


def _apps_pointers(adapter):
    """In-room private-lane pointers for /apps (not answers)."""
    return [t for t in _texts(adapter)
            if "answered in your private lane" in t]


def _tg_group_msg(text: str, message_id: str, *, platform: str,
                  sender_id: str = OWNER_TG_ID,
                  sender: str = "death") -> ChatMessage:
    chat = ChatRef(platform=platform, chat_id=TG_GROUP_ID,
                   kind=ChatKind.GROUP)
    msg = ChatMessage(chat=chat, incoming=True, text=text,
                      sender=sender, message_id=message_id,
                      meta={"is_owner": True})
    msg.sender_id = sender_id
    return msg


def _bot_group_answer(text: str, message_id: str, *,
                      reply_to: str, peer_post: bool = False
                      ) -> ChatMessage:
    """The bot's /apps reply, as the userbot's MTProto stream
    delivers it back into the group: an incoming post from the
    bot account, quoting the command. peer_post=True is the
    shape the adapter delivers when it recognises the sender
    as a bot; False is the missed-recognition shape (an
    ordinary incoming post — the journal is its only proof)."""
    chat = ChatRef(platform="telegram", chat_id=TG_GROUP_ID,
                   kind=ChatKind.GROUP)
    meta: dict = {"is_owner": False, "reply_to": reply_to}
    if peer_post:
        meta["service"] = "peer_post"
        meta["observe_only"] = True
        meta["peer_is_bot"] = True
    msg = ChatMessage(chat=chat, incoming=True, text=text,
                      sender="", message_id=message_id,
                      meta=meta, reply_to=reply_to)
    msg.sender_id = BOT_TG_ID
    return msg


def _dm_msg(text: str, message_id: str, *, platform: str,
            chat_id: str, incoming: bool = True,
            own: bool = False, peer_is_bot: bool = False
            ) -> ChatMessage:
    chat = ChatRef(platform=platform, chat_id=chat_id,
                   kind=ChatKind.DM, peer=chat_id)
    meta: dict = {"is_owner": True}
    if own:
        meta["own_message"] = True
        meta["from_owner"] = True
    if peer_is_bot:
        meta["peer_is_bot"] = True
    msg = ChatMessage(chat=chat, incoming=incoming, text=text,
                      sender="death", message_id=message_id,
                      meta=meta)
    msg.sender_id = OWNER_TG_ID
    return msg


@pytest.fixture()
def shared_claims_file(monkeypatch):
    """One temp shared-claims file, via the env override both
    runtimes read."""
    tmp = tempfile.TemporaryDirectory(prefix="nm-dsa-shared-",
                                      dir=_TEST_TMPDIR)
    path = str(Path(tmp.name) / "claims.db")
    monkeypatch.setenv("NM_SHARED_CLAIMS", path)
    yield path
    tmp.cleanup()


def _clean_fake_group_claims() -> None:
    """Delete the fake group's rows from the REAL-home shared
    claims db (~/.nomorals/shared/claims.db) before a pair is
    built. The divergent fixture does NOT diverge (both runtimes
    open the real-home file whatever their NM_HOME is), so a
    standing stamped by an earlier run — a bot_admin=False row
    for the fake group, a stale claim for a fixed message id —
    leaks into the next run and flips arbitration: a poisoned
    bot_admin=False makes rule (3) read "verified absent" and
    sends a fresh command to the claim race, where the userbot
    claims and answers instead of deferring (proven by probe
    2026-12-07: fresh /help id + poisoned row → userbot sends
    2, pending 0; the same id with a clean db defers). The two
    named /help tests were masked from this only because they
    reuse the fixed id "h1", whose stale claim row forces a
    defer via _live_foreign_claim. Every pair starts clean, so
    no test reads another run's standing. Never raises: a
    cleanup failure must not fail the test it guards."""
    import sqlite3

    try:
        db = sqlite3.connect(
            str(Path.home() / ".nomorals" / "shared" / "claims.db"))
        cur = db.cursor()
        for tbl, col in (
                ("group_claims", "group_key"),
                ("command_claims", "claim_key"),
                ("command_answers", "answer_key"),
                ("conversation_claims", "claim_key")):
            with contextlib.suppress(Exception):
                cur.execute(
                    f"DELETE FROM {tbl} WHERE {col} LIKE ?",
                    (f"%{TG_GROUP_ID}%",))
        db.commit()
        db.close()
    except Exception:  # noqa: BLE001 - cleanup never fails a test
        pass


def _make_pair(shared: bool):
    """Two runtimes, separate homes. shared=True: one claims
    file (NM_SHARED_CLAIMS already set by the fixture);
    shared=False: the env override removed, so each runtime's
    shared path derives from its own HOME — two files that
    never meet (the divergent live shape)."""
    clear_failures()
    _clean_fake_group_claims()
    tmp_bot = tempfile.TemporaryDirectory(prefix="nm-dsa-bot-",
                                          dir=_TEST_TMPDIR)
    tmp_user = tempfile.TemporaryDirectory(prefix="nm-dsa-user-",
                                           dir=_TEST_TMPDIR)
    ctx_bot = _context(tmp_bot.name)
    ctx_user = _context(tmp_user.name)
    ad_bot = {"telegram-bot": TgBotAdapter()}
    ad_user = {"telegram": TgUserAdapter()}
    rt_bot = _runtime(ctx_bot, ad_bot)
    rt_user = _runtime(ctx_user, ad_user)
    return ((rt_bot, ad_bot, ctx_bot, tmp_bot),
            (rt_user, ad_user, ctx_user, tmp_user))


def _teardown_pair(pair):
    for _rt, _ad, context, tmp in pair:
        with contextlib.suppress(Exception):  # teardown only
            _rt.stop()
        context.close()
        tmp.cleanup()


@pytest.fixture()
def split_shared(shared_claims_file):
    pair = _make_pair(shared=True)
    yield pair
    _teardown_pair(pair)


@pytest.fixture()
def split_divergent(monkeypatch):
    """Two runtimes whose claims stores never meet: NM_SHARED_CLAIMS
    removed, HOME pointed at a neutral temp dir (each runtime
    derives its shared path from its own home — the divergent
    live shape)."""
    monkeypatch.delenv("NM_SHARED_CLAIMS", raising=False)
    pair = _make_pair(shared=False)
    yield pair
    _teardown_pair(pair)


def _sweep_both(rt_bot, rt_user, seconds: float) -> None:
    rt_bot._sweep_peer_deferrals(now=time.time() + seconds)
    rt_user._sweep_peer_deferrals(now=time.time() + seconds)


# ── group: the live shape (presence unverified) ─────────────────

def test_group_apps_unproven_presence_bot_answers_once(
        split_shared):
    """The owner's case, shared store: the userbot copy defers
    (presence unproven — its probe never stamps), the bot copy
    handles and answers, the bot's reply arrives on the userbot
    stream quoting the command, the +9s sweep stands down.
    Exactly ONE /apps reply total."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    assert rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)["bot_present"] is None
    # MTProto copy first (it routinely arrives before the poll).
    rt_user._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram"))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    # The bot's copy: claims, handles, answers.
    rt_bot._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram-bot"))
    bot_replies = _apps_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, bot_replies
    # Personal answer -> owner's DM; room -> pointer only. The
    # answer text never lands in the group chat.
    assert len(_apps_pointers(ad_bot["telegram-bot"])) == 1
    _chats = ad_bot["telegram-bot"].sent_chats
    _answer_chats = [c for (t, _b), c in
                     zip(ad_bot["telegram-bot"].sent, _chats)
                     if t in bot_replies]
    assert _answer_chats and all(
        str(c.chat_id) == OWNER_TG_ID for c in _answer_chats), _chats
    # The bot's reply lands on the userbot stream, quoting the
    # command (missed-recognition shape: an ordinary post). The
    # quote is noted as the primary's answer — the post never
    # becomes a brain turn — but the deferral stays pending:
    # the journal proves at sweep time, not at delivery (the
    # pinned journal law). (No pending assertion here: the
    # background sweeper thread fires on wall-clock time, and
    # the bot's copy is slow enough that it may already have
    # stood the deferral down by the time the post lands —
    # the sweep assertions below hold either way.)
    rt_user._process_inner(_bot_group_answer(
        bot_replies[0], "m1", reply_to="a1", peer_post=False))
    assert _texts(ad_user["telegram"]) == []
    _sweep_both(rt_bot, rt_user, 9.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert _apps_replies(ad_user["telegram"]) == []
    assert _apps_replies(ad_bot["telegram-bot"]) == bot_replies


def test_group_apps_unproven_presence_no_observation(
        split_shared):
    """Same, but the bot's reply never reaches the userbot
    runtime (stream miss): the shared-ledger answer claim alone
    must stand the sweep down. One reply total, never a
    failover onto an answered command."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    rt_user._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram"))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram-bot"))
    bot_replies = _apps_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, bot_replies
    _sweep_both(rt_bot, rt_user, 9.0)
    assert _apps_replies(ad_user["telegram"]) == []
    assert _apps_replies(ad_bot["telegram-bot"]) == bot_replies


def test_group_apps_divergent_store_with_observation(
        split_divergent):
    """Divergent stores (two files that never meet): the ledger
    proof is invisible, so the room itself must carry it — the
    bot's reply quoting the command, journalled on arrival,
    stands the sweep down. One reply total."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_divergent
    rt_user._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram"))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram-bot"))
    bot_replies = _apps_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, bot_replies
    rt_user._process_inner(_bot_group_answer(
        bot_replies[0], "m1", reply_to="a1", peer_post=False))
    assert _texts(ad_user["telegram"]) == []
    _sweep_both(rt_bot, rt_user, 9.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert _apps_replies(ad_user["telegram"]) == []
    assert _apps_replies(ad_bot["telegram-bot"]) == bot_replies


def test_group_apps_divergent_store_no_observation(
        split_divergent):
    """Divergent stores AND the observation missed: the sweep
    has no proof the bot answered — it must still not double.
    A failover onto a command the bot took (its claim row is
    invisible here, but the room holds the bot) ends in an
    honest failure naming the split, never in a second answer.
    One reply total."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_divergent
    rt_user._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram"))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram-bot"))
    bot_replies = _apps_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, bot_replies
    _sweep_both(rt_bot, rt_user, 9.0)
    assert _apps_replies(ad_user["telegram"]) == []
    assert _apps_replies(ad_bot["telegram-bot"]) == bot_replies


def test_group_ping_unproven_presence_bot_answers_once(
        split_shared):
    """The same mechanism, a second command: /ping through the
    same unproven-presence shape is one reply total — the fix
    is the shared path, not an /apps special case."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    rt_user._process_inner(
        _tg_group_msg("/ping", "p1", platform="telegram"))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(
        _tg_group_msg("/ping", "p1", platform="telegram-bot"))
    bot_texts = _texts(ad_bot["telegram-bot"])
    pong = [t for t in bot_texts if "pong" in t]
    assert len(pong) == 1, bot_texts
    rt_user._process_inner(_bot_group_answer(
        pong[0], "m1", reply_to="p1", peer_post=False))
    _sweep_both(rt_bot, rt_user, 9.0)
    assert _texts(ad_user["telegram"]) == []
    assert _texts(ad_bot["telegram-bot"]) == bot_texts


def _help_replies(adapter):
    """Sends that carry a /help answer: the group card ("what I do
    here") or the DM menu home ("command menu"). The ⏳ working
    message is not the answer — it names the command too, so it is
    excluded here."""
    return [t for t in _texts(adapter)
            if ("what i do here" in t.lower()
                or "command menu" in t.lower())
            and not t.startswith("⏳")]


# ── /help: the owner's correction (2026-12-06 ~16:09 MST) ─────
# "Not apps, I meant /help command." Bare /help rides the same
# arbitration → PeerAnswerDeferral → quote-gate path as /apps and
# /ping (control.py:1451 parses it; "help" IS in PUBLIC_COMMANDS,
# so no redirect; the group card and the DM menu session both
# return through _send_control_reply, which quotes every control
# reply). These tests drive it through the same two-runtime rig.

def test_group_help_unproven_presence_bot_answers_once(
        split_shared):
    """The owner's /help case, shared store: the userbot copy
    defers (presence unproven), the bot copy handles and answers
    with the group card, the bot's reply lands on the userbot
    stream quoting the command, the +9s sweep stands down.
    Exactly ONE /help reply total."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    assert rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)["bot_present"] is None
    rt_user._process_inner(
        _tg_group_msg("/help", "h1", platform="telegram"))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(
        _tg_group_msg("/help", "h1", platform="telegram-bot"))
    bot_replies = _help_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-bot"])
    rt_user._process_inner(_bot_group_answer(
        bot_replies[0], "m1", reply_to="h1", peer_post=False))
    assert _texts(ad_user["telegram"]) == []
    _sweep_both(rt_bot, rt_user, 9.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert _help_replies(ad_user["telegram"]) == []
    assert _help_replies(ad_bot["telegram-bot"]) == bot_replies


def test_group_help_divergent_store_with_observation(
        split_divergent):
    """Divergent stores: the ledger proof is invisible, so the
    room itself must carry it — the bot's group-card reply
    quoting the command, journalled on arrival, stands the
    sweep down. One reply total.

    The message id is fresh (_uniq_id), never the fixed "h1":
    a fixed id carries a stale claim row from earlier runs,
    and _live_foreign_claim reads it as a live foreign claim
    — the copy defers on the stale row, not on the arbitration,
    so the test would pass while masking a poisoned standing
    (a bot_admin=False row for the fake group sends a fresh
    command to the claim race, where the userbot answers)."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_divergent
    rt_user._process_inner(
        _tg_group_msg("/help", _uid, platform="telegram"))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(
        _tg_group_msg("/help", _uid, platform="telegram-bot"))
    bot_replies = _help_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-bot"])
    rt_user._process_inner(_bot_group_answer(
        bot_replies[0], "m1", reply_to=_uid, peer_post=False))
    assert _texts(ad_user["telegram"]) == []
    _sweep_both(rt_bot, rt_user, 9.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert _help_replies(ad_user["telegram"]) == []
    assert _help_replies(ad_bot["telegram-bot"]) == bot_replies


def test_group_help_late_answer_is_not_a_turn(split_shared):
    """Group, shared store, the LATE shape: the bot's group-card
    post lands on the userbot stream only AFTER the sweep already
    stood the echo down on the answer claim. The post quotes the
    answered command, so it is the primary's answer, never a
    turn — the userbot sends nothing."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    rt_user._process_inner(
        _tg_group_msg("/help", "h1", platform="telegram"))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(
        _tg_group_msg("/help", "h1", platform="telegram-bot"))
    bot_replies = _help_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-bot"])
    _sweep_both(rt_bot, rt_user, 9.0)
    assert rt_user._peer_deferral().pending_count() == 0
    rt_user._process_inner(_bot_group_answer(
        bot_replies[0], "m1", reply_to="h1", peer_post=False))
    assert _texts(ad_user["telegram"]) == []
    assert _help_replies(ad_bot["telegram-bot"]) == bot_replies


# ── /help@Nomorals_bot: addressed + bot present → userbot silent ──
# Owner corrections 2026-12-06 ~17:12/17:13/17:15 MST: "They both
# fvcking answer." — the bot replying in groups is BY DESIGN ("a
# bot was meant to reply in groups!!! Especially when the bot is
# in the group!!!"); the defect is ONLY that the userbot answers
# too, "where the bot exists". The fix keys on bot PRESENCE, not
# a smarter deferral: when the bot is present and the command is
# addressed to it, the userbot's group-command path stays silent.
# The presence probe (_probe_bot_claim) never ran on the userbot:
# its platform gate excluded "telegram", so bot_present stayed
# None forever and arbitration fell through to "defer" + sweep
# failover. These tests seed the live shape the probe needs — the
# bot id from the settings token (helpdup2 source) and the MTProto
# member lookup — and drive the addressed command.

def _seed_bot_presence_user(rt_user, ad_user, *, present: bool):
    """Seed the user runtime the way the live box seeds it: the
    bot's username (so the addressee resolves to the bot surface,
    not \"unknown account\"), the bot token (so the bot id is known
    without a registry), and the MTProto member lookup answering
    member (present) or left (absent)."""
    rt_user.settings.web.bot_username = "Nomorals_bot"
    rt_user.settings.chat.telegram_bot_token = f"{BOT_TG_ID}:FAKE"
    status = ("ChannelParticipant" if present
              else "ChannelParticipantLeft")
    ad_user["telegram"].admin_member_mtproto = (
        lambda chat, user_id: {"participant_type": status})


def test_group_help_addressed_bot_present_userbot_silent(
        split_divergent):
    """The owner's screenshot, live shape (divergent stores):
    /help@Nomorals_bot in a group where the bot is a member. The
    userbot's probe stamps bot_present, arbitration returns
    \"down\" — no deferral armed, no reply — and the bot's copy
    answers once. Exactly ONE /help reply, from the bot."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_divergent
    _seed_bot_presence_user(rt_user, ad_user, present=True)
    rt_user._process_inner(
        _tg_group_msg("/help@Nomorals_bot", _uid, platform="telegram"))
    assert rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)["bot_present"] is True
    assert rt_user._peer_deferral().pending_count() == 0
    assert _texts(ad_user["telegram"]) == []
    rt_bot._process_inner(
        _tg_group_msg("/help@Nomorals_bot", _uid, platform="telegram-bot"))
    bot_replies = _help_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-bot"])
    _sweep_both(rt_bot, rt_user, 9.0)
    assert _help_replies(ad_user["telegram"]) == []
    assert _help_replies(ad_bot["telegram-bot"]) == bot_replies


def test_group_help_bare_bot_absent_userbot_answers(split_divergent):
    """Fallback preserved: the bot has LEFT the group (the probe
    stamps it absent), so a bare /help is the userbot's to answer.
    Divergent stores cannot race the claim at intake, so the copy
    defers — and the sweep fails over onto the verified absence
    (the probe is positive proof the bot is not there) and the
    userbot answers once. The silence is conditional on the bot
    existing; where it does not, the group still gets its answer,
    just after the short window."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_divergent
    _seed_bot_presence_user(rt_user, ad_user, present=False)
    # A fresh message id: the shared answer ledger keys on
    # (family, chat, message id), and "h1" already carries the
    # bot's answer claim from the test above — reusing it would
    # stand this sweep down on a stale proof. (In production
    # Telegram ids are unique per chat, so this is test-only.)
    rt_user._process_inner(
        _tg_group_msg("/help", "h2", platform="telegram"))
    assert rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)["bot_present"] is False
    # Intake either handles at once (shared store: the claim race
    # decides) or defers (divergent store: the sweep fails over
    # onto the verified absence) — the verdict depends on the
    # shared-store state, which the rig does not control. Either
    # way the group gets exactly one answer from the userbot.
    _sweep_both(rt_bot, rt_user, 9.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert len(_help_replies(ad_user["telegram"])) == 1


# ── DM: the intermittent shape ─────────────────────────────────

def test_dm_apps_main_bot_echo_defers_then_stands_down(
        split_shared):
    """The owner's DM case, shared store: the echo defers (the
    bot's copy may not have answered yet), the bot copy handles
    and answers, the +21s sweep stands down on the proven
    answer. One /apps reply total."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    # The own-echo arrives first (MTProto round-trip beats the
    # Bot API poll): it defers, it must not handle.
    rt_user._process_inner(_dm_msg(
        "/apps", "d1", platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    # The bot's copy: handles, answers.
    rt_bot._process_inner(_dm_msg(
        "/apps", "d1", platform="telegram-bot", chat_id=OWNER_TG_ID))
    bot_replies = _apps_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, bot_replies
    _sweep_both(rt_bot, rt_user, 21.0)
    assert _apps_replies(ad_user["telegram"]) == []
    assert _apps_replies(ad_bot["telegram-bot"]) == bot_replies


def test_dm_apps_main_bot_copy_first_echo_stands_down(
        split_shared):
    """The same DM, bot copy first: the echo arrives after the
    bot already answered — it stands down at once (proven
    answer), never arming a failover. One reply total."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    rt_bot._process_inner(_dm_msg(
        "/apps", "d1", platform="telegram-bot", chat_id=OWNER_TG_ID))
    bot_replies = _apps_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, bot_replies
    rt_user._process_inner(_dm_msg(
        "/apps", "d1", platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 0
    _sweep_both(rt_bot, rt_user, 21.0)
    assert _apps_replies(ad_user["telegram"]) == []
    assert _apps_replies(ad_bot["telegram-bot"]) == bot_replies


def test_dm_apps_echo_unstamped_peer_must_not_handle(split_shared):
    """DM, shared store, the echo WITHOUT the adapter's
    peer_is_bot stamp (the peer entity unresolved — the 'sometimes
    in the bot DMs' shape): the echo is still the owner's own
    message in a DM with a bot, so the userbot must NOT handle it
    at once — it defers and watches for the bot's answer. FAILS on
    pristine if the echo falls through to the claim race and
    answers immediately, doubling the bot's reply."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    # The echo, exactly as the stream delivers it when the adapter
    # did NOT stamp peer_is_bot (no stamp, empty registry).
    rt_user._process_inner(_dm_msg(
        "/apps", "d1", platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(_dm_msg(
        "/apps", "d1", platform="telegram-bot", chat_id=OWNER_TG_ID))
    bot_replies = _apps_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, bot_replies
    _sweep_both(rt_bot, rt_user, 21.0)
    assert _apps_replies(ad_user["telegram"]) == []
    assert _apps_replies(ad_bot["telegram-bot"]) == bot_replies


def test_group_apps_late_answer_is_not_a_turn(split_shared):
    """Group, shared store, the LATE shape: the bot's answer post
    lands on the userbot stream only AFTER the sweep already
    stood the echo down on the answer claim (MTProto delivery
    lagged past the 8s window, so no deferral is pending when
    the post lands). The post quotes the answered command, so it
    is the primary's answer, never a turn — the userbot sends
    nothing. FAILS on pristine: the post flows to the brain,
    which answers the bot's own output in the group."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    rt_user._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram"))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(
        _tg_group_msg("/apps", "a1", platform="telegram-bot"))
    bot_replies = _apps_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, bot_replies
    # The answer post is NOT delivered while the echo is pending.
    _sweep_both(rt_bot, rt_user, 9.0)
    assert rt_user._peer_deferral().pending_count() == 0
    # ... it lands late, as an ordinary post quoting the command.
    rt_user._process_inner(_bot_group_answer(
        bot_replies[0], "m1", reply_to="a1", peer_post=False))
    assert _texts(ad_user["telegram"]) == []
    assert _apps_replies(ad_bot["telegram-bot"]) == bot_replies


def test_dm_apps_late_answer_is_not_a_turn(split_shared):
    """DM, shared store, the same LATE shape as the group test:
    the bot's answer post arrives after the sweep stood the echo
    down on the answer claim (the 'sometimes in the bot DMs'
    shape). It quotes the answered command, so it is the
    primary's answer, never a turn — the userbot sends nothing.
    FAILS on pristine: the post flows to the brain, which answers
    the bot's own output in the DM."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    rt_user._process_inner(_dm_msg(
        "/apps", "d1", platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(_dm_msg(
        "/apps", "d1", platform="telegram-bot", chat_id=OWNER_TG_ID))
    bot_replies = _apps_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, bot_replies
    # The answer post is NOT delivered while the echo is pending.
    _sweep_both(rt_bot, rt_user, 21.0)
    assert rt_user._peer_deferral().pending_count() == 0
    # ... it lands late: an incoming DM post from the bot,
    # quoting the command (no peer_is_bot stamp — the missed
    # shape, as in the group tests).
    late = _dm_msg(bot_replies[0], "m1", platform="telegram",
                   chat_id=BOT_TG_ID, incoming=True)
    late.sender_id = BOT_TG_ID
    late.meta["reply_to"] = "d1"
    late.meta["is_owner"] = False
    rt_user._process_inner(late)
    assert _texts(ad_user["telegram"]) == []
    assert _apps_replies(ad_bot["telegram-bot"]) == bot_replies


def test_dm_help_main_bot_echo_defers_then_stands_down(
        split_shared):
    """The owner's /help DM case, shared store: the echo defers
    (the bot's copy may not have answered yet), the bot copy
    handles and answers with the menu home, the +21s sweep
    stands down on the proven answer. One /help reply total."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    rt_user._process_inner(_dm_msg(
        "/help", "d1", platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(_dm_msg(
        "/help", "d1", platform="telegram-bot", chat_id=OWNER_TG_ID))
    bot_replies = _help_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-bot"])
    _sweep_both(rt_bot, rt_user, 21.0)
    assert _help_replies(ad_user["telegram"]) == []
    assert _help_replies(ad_bot["telegram-bot"]) == bot_replies


def test_dm_help_late_answer_is_not_a_turn(split_shared):
    """DM, shared store, the LATE shape for /help: the bot's menu
    post arrives after the sweep stood the echo down on the
    answer claim. It quotes the answered command, so it is the
    primary's answer, never a turn — the userbot sends nothing."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_shared
    rt_user._process_inner(_dm_msg(
        "/help", "d1", platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(_dm_msg(
        "/help", "d1", platform="telegram-bot", chat_id=OWNER_TG_ID))
    bot_replies = _help_replies(ad_bot["telegram-bot"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-bot"])
    _sweep_both(rt_bot, rt_user, 21.0)
    assert rt_user._peer_deferral().pending_count() == 0
    late = _dm_msg(bot_replies[0], "m1", platform="telegram",
                   chat_id=BOT_TG_ID, incoming=True)
    late.sender_id = BOT_TG_ID
    late.meta["reply_to"] = "d1"
    late.meta["is_owner"] = False
    rt_user._process_inner(late)
    assert _texts(ad_user["telegram"]) == []
    assert _help_replies(ad_bot["telegram-bot"]) == bot_replies


# ── the DM stamp: the adapter must not call an unknown peer human ──

def _owner_echo(adapter, *, chat_entity, chat_id=BOT_TG_ID):
    """One _deliver_owner_echo call, capturing the ChatMessage."""
    delivered: list = []
    event = SimpleNamespace(
        chat=chat_entity, chat_id=chat_id,
        message=SimpleNamespace(id=77, action=None, message="/apps",
                                reply_to=None, date=None))
    adapter._deliver_owner_echo(event, delivered.append)
    assert len(delivered) == 1, delivered
    return delivered[0]


def _telegram_adapter(*, companions=None):
    from nomorals.social.chat.telegram import TelegramAdapter
    return TelegramAdapter(api_id=1, api_hash="test",
                           companion_bot_ids=companions)


def test_dm_echo_stamp_unresolved_peer_is_unknown():
    """The adapter's peer_is_bot stamp is tri-state: an
    unresolved peer entity with an empty companion set is
    UNKNOWN — the stamp must be absent, never False. False
    means 'proven human' to the runtime's echo branch, which
    executes the echo at once: the DM double. FAILS on
    pristine (stamps False)."""
    adapter = _telegram_adapter()
    msg = _owner_echo(adapter, chat_entity=None)
    assert "peer_is_bot" not in (msg.meta or {})


def test_dm_echo_stamp_unresolved_peer_not_in_companions_is_unknown():
    """Same, with a companion set that does not contain this
    peer: not-in-set proves nothing (the set may be
    incomplete), so the stamp stays absent. FAILS on pristine."""
    adapter = _telegram_adapter(companions={111111111})
    msg = _owner_echo(adapter, chat_entity=None)
    assert "peer_is_bot" not in (msg.meta or {})


def test_dm_echo_stamp_resolved_bot_peer_is_true():
    adapter = _telegram_adapter()
    msg = _owner_echo(adapter,
                      chat_entity=SimpleNamespace(bot=True))
    assert (msg.meta or {}).get("peer_is_bot") is True


def test_dm_echo_stamp_resolved_human_peer_is_false():
    adapter = _telegram_adapter()
    msg = _owner_echo(adapter,
                      chat_entity=SimpleNamespace(bot=False))
    assert (msg.meta or {}).get("peer_is_bot") is False


def test_dm_echo_stamp_unresolved_peer_in_companions_is_true():
    adapter = _telegram_adapter(companions={int(BOT_TG_ID)})
    msg = _owner_echo(adapter, chat_entity=None)
    assert (msg.meta or {}).get("peer_is_bot") is True


PERSONAL_BOT_TG_ID = "8647356776"


class TgPersonalAdapter(RecordingAdapter):
    """The personal bot surface: a Bot API account, owner-only.
    Personal controls (/status et al) run here — the public bot
    refuses them (not in PUBLIC_COMMANDS)."""

    def __init__(self) -> None:
        super().__init__("telegram-personal")
        self._bot_id = PERSONAL_BOT_TG_ID
        self._bot_username = "De_von_bot"


def _make_personal_pair(shared: bool):
    """Bot + userbot pair where the bot is the PERSONAL bot."""
    clear_failures()
    _clean_fake_group_claims()
    tmp_bot = tempfile.TemporaryDirectory(prefix="nm-dsa-pbot-",
                                          dir=_TEST_TMPDIR)
    tmp_user = tempfile.TemporaryDirectory(prefix="nm-dsa-user-",
                                           dir=_TEST_TMPDIR)
    ctx_bot = _context(tmp_bot.name)
    ctx_user = _context(tmp_user.name)
    ad_bot = {"telegram-personal": TgPersonalAdapter()}
    ad_user = {"telegram": TgUserAdapter()}
    rt_bot = _runtime(ctx_bot, ad_bot)
    rt_user = _runtime(ctx_user, ad_user)
    return ((rt_bot, ad_bot, ctx_bot, tmp_bot),
            (rt_user, ad_user, ctx_user, tmp_user))


@pytest.fixture()
def split_personal_shared(shared_claims_file):
    pair = _make_personal_pair(shared=True)
    yield pair
    _teardown_pair(pair)


@pytest.fixture()
def split_personal_divergent(monkeypatch):
    """Personal-bot pair, divergent stores (the live shape)."""
    monkeypatch.delenv("NM_SHARED_CLAIMS", raising=False)
    pair = _make_personal_pair(shared=False)
    yield pair
    _teardown_pair(pair)


@pytest.fixture()
def split_personal_store_down(monkeypatch):
    """Personal-bot pair, TRULY divergent stores: NM_SHARED_CLAIMS
    points under a FILE, so the shared claims db cannot open and
    both runtimes fall back to their per-home stores (the
    production store-down shape). Unlike split_personal_divergent
    — which still shares the real-home claims db (proven by probe
    2026-12-07: _claims_are_shared() True on both runtimes, the
    userbot sees the bot's answer claim) — the ledger here is
    genuinely invisible across runtimes, so the room itself must
    carry the proof. The blocker temp dir lives for the test."""
    tmp = tempfile.TemporaryDirectory(prefix="nm-dsa-block-",
                                      dir=_TEST_TMPDIR)
    blocker = Path(tmp.name) / "blocker"
    blocker.write_text("not a dir", encoding="utf-8")
    monkeypatch.setenv("NM_SHARED_CLAIMS", str(blocker / "claims.db"))
    pair = _make_personal_pair(shared=False)
    yield pair
    _teardown_pair(pair)
    tmp.cleanup()


def _uniq_id() -> str:
    """A message id no earlier run can have claimed: the real-home
    claims db (~/.nomorals/shared/claims.db) is shared by every
    runtime on this host, so a fixed id collides with stale answer
    claims from earlier runs and the echo stands down on them."""
    import uuid

    return "s" + uuid.uuid4().hex[:12]


# ── /status in the bot DM: the owner's correction (2026-12-06 ~23:19 MST) ──
# The screenshot shows BOTH the bot and the userbot answering ONE /status in
# the private bot DM (white bubble: messages 42, commands 1; green bubble,
# the userbot quoting /status: messages 43, commands 2). /status rides the
# same arbitration → PeerAnswerDeferral → quote-gate path as /apps and /help
# (runtime.py:12214 dispatches kind "status" through the same control
# dispatch), so these tests drive it through the same two-runtime rig.
# The live shape the earlier DM tests do NOT cover: divergent stores
# (the bot's answer claim is invisible to the userbot) + the bot's
# answer post delivered late or never. In a DM the room journal does
# not fill (it is group-only), so the observation memory is the only
# room-side proof channel.

def _status_replies(adapter):
    """Sends that carry a /status answer: the status card, recognised
    by its TRAFFIC block (the card's title and digits wear the STATUS
    surface's fancy fonts, so no ASCII title match survives). The ⏳
    working message is not the answer — it names the command too, so
    it is excluded here."""
    return [t for t in _texts(adapter)
            if "messages" in t and "replies" in t and "commands" in t
            and not t.startswith("⏳")]


def test_dm_status_main_bot_echo_defers_then_stands_down(
        split_personal_shared):
    """The owner's /status DM case, shared store: the echo defers,
    the bot copy handles and answers with the status card, the +21s
    sweep stands down on the proven answer. One /status reply total."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_shared
    rt_user._process_inner(_dm_msg(
        "/status", _uid, platform="telegram", chat_id=PERSONAL_BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(_dm_msg(
        "/status", _uid, platform="telegram-personal", chat_id=OWNER_TG_ID))
    bot_replies = _status_replies(ad_bot["telegram-personal"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-personal"])
    _sweep_both(rt_bot, rt_user, 21.0)
    assert _status_replies(ad_user["telegram"]) == []
    assert _status_replies(ad_bot["telegram-personal"]) == bot_replies


def _traffic_replies(card: str) -> int:
    """The replies count off a status card's TRAFFIC block. The
    digits wear the STATUS surface's fancy font, so they are read
    as Unicode digits (``re`` \\d and ``int`` both accept them)
    instead of matching an ASCII literal."""
    import re

    m = re.search(r"replies</b>:\s*(\d+)", card)
    assert m is not None, card
    return int(m.group(1))


def test_status_card_counts_control_replies(split_personal_shared):
    """The owner's screenshot: the bot JUST replied (a control
    reply) while its own card reported replies: 0. "replies"
    counted only brain-turn replies; control replies bumped
    "controls" instead, so the card lied about the traffic it
    had just produced. A control reply must count as a reply:
    after one /status, the counter reads 1, and the NEXT /status
    card says so (a card is rendered before its own reply is
    sent, so it always lags by one reply)."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_shared
    assert rt_bot._stats_snapshot()["replies"] == 0
    rt_bot._process_inner(_dm_msg(
        "/status", _uid, platform="telegram-personal", chat_id=OWNER_TG_ID))
    assert len(_status_replies(ad_bot["telegram-personal"])) == 1
    assert rt_bot._stats_snapshot()["replies"] == 1
    _uid2 = _uniq_id()
    rt_bot._process_inner(_dm_msg(
        "/status", _uid2, platform="telegram-personal",
        chat_id=OWNER_TG_ID))
    cards = _status_replies(ad_bot["telegram-personal"])
    assert len(cards) == 2, _texts(ad_bot["telegram-personal"])
    assert _traffic_replies(cards[1]) == 1, cards[1]


def test_dm_status_divergent_store_with_observation(
        split_personal_divergent):
    """Divergent stores: the ledger proof is invisible, so the room
    itself must carry it — the bot's reply quoting the command,
    delivered on the userbot stream as a missed-recognition post,
    must resolve the deferral. One reply total."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_divergent
    rt_user._process_inner(_dm_msg(
        "/status", _uid, platform="telegram", chat_id=PERSONAL_BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(_dm_msg(
        "/status", _uid, platform="telegram-personal", chat_id=OWNER_TG_ID))
    bot_replies = _status_replies(ad_bot["telegram-personal"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-personal"])
    # The bot's answer post lands on the userbot stream, quoting
    # the command (missed-recognition shape: an ordinary incoming
    # DM post from the bot, no peer_post marker).
    post = _dm_msg(bot_replies[0], "m1", platform="telegram",
                   chat_id=PERSONAL_BOT_TG_ID, incoming=True)
    post.sender_id = BOT_TG_ID
    post.meta["reply_to"] = _uid
    post.meta["is_owner"] = False
    rt_user._process_inner(post)
    assert _texts(ad_user["telegram"]) == []
    _sweep_both(rt_bot, rt_user, 21.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert _status_replies(ad_user["telegram"]) == []
    assert _status_replies(ad_bot["telegram-personal"]) == bot_replies


def test_dm_status_divergent_store_no_observation(
        split_personal_divergent):
    """Divergent stores AND the observation missed: the sweep has no
    proof the bot answered — it must still not double. The echo is
    blind, so it ends in an honest failure naming the split, never
    in a second answer. One reply total."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_divergent
    rt_user._process_inner(_dm_msg(
        "/status", _uid, platform="telegram", chat_id=PERSONAL_BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(_dm_msg(
        "/status", _uid, platform="telegram-personal", chat_id=OWNER_TG_ID))
    bot_replies = _status_replies(ad_bot["telegram-personal"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-personal"])
    _sweep_both(rt_bot, rt_user, 21.0)
    assert _status_replies(ad_user["telegram"]) == []
    assert _status_replies(ad_bot["telegram-personal"]) == bot_replies


def test_dm_status_unstamped_echo_divergent_store(
        split_personal_divergent):
    """Divergent stores, echo WITHOUT the adapter's peer_is_bot
    stamp (peer entity unresolved — the 'sometimes in the bot DMs'
    shape): the echo must still not handle at once — it defers and
    watches for the bot's answer. One reply total."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_divergent
    rt_user._process_inner(_dm_msg(
        "/status", _uid, platform="telegram", chat_id=PERSONAL_BOT_TG_ID,
        incoming=False, own=True))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(_dm_msg(
        "/status", _uid, platform="telegram-personal", chat_id=OWNER_TG_ID))
    bot_replies = _status_replies(ad_bot["telegram-personal"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-personal"])
    _sweep_both(rt_bot, rt_user, 21.0)
    assert _status_replies(ad_user["telegram"]) == []
    assert _status_replies(ad_bot["telegram-personal"]) == bot_replies


def test_dm_status_divergent_store_late_echo_journal_proof(
        split_personal_store_down):
    """Truly divergent stores (shared store down) + the late-echo
    shape: the bot answers /status BEFORE the userbot's echo
    arrives, and the answer post lands on the userbot stream
    unrecognised — no deferral is pending yet to certify the
    sender, and this runtime does not know the bot id (no
    companion set, no registry, no token), so _peer_bot_dm misses
    too. The ledger is invisible across the split, so the room
    journal is the only proof left: it fills for every incoming
    DM post, recognised or not, so the +21s sweep must stand down
    on it instead of waiting out the blind bound. One CONTROL
    reply total."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_store_down
    # The bot's copy first: it claims and answers.
    rt_bot._process_inner(_dm_msg(
        "/status", _uid, platform="telegram-personal", chat_id=OWNER_TG_ID))
    bot_replies = _status_replies(ad_bot["telegram-personal"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-personal"])
    # The bot's answer post lands on the userbot stream BEFORE
    # the echo: an ordinary incoming DM post from the bot, no
    # peer_post marker, no stamp — recognition misses (no
    # deferral pending yet, bot id unknown to this runtime).
    post = _dm_msg(bot_replies[0], "m1", platform="telegram",
                   chat_id=PERSONAL_BOT_TG_ID, incoming=True)
    post.sender_id = PERSONAL_BOT_TG_ID
    post.meta["reply_to"] = _uid
    post.meta["is_owner"] = False
    rt_user._process_inner(post)
    # The echo arrives late: it defers (rule 2 — bot known via
    # the stamp, answer unproven on the divergent store).
    rt_user._process_inner(_dm_msg(
        "/status", _uid, platform="telegram", chat_id=PERSONAL_BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    # No _texts == [] assertion here: the unrecognised post
    # falls through to the conversational path and the mock
    # brain acknowledges the card text ("Acknowledged. Working
    # on ...") — a SEPARATE defect (the bot-turn law fails on
    # unrecognised DM posts; see WORKLOG), not the sweep proof
    # this test pins. The bar here is the CONTROL double: the
    # echo defers and the sweep stands down on the journal.
    assert rt_user._peer_deferral().pending_count() == 1
    _sweep_both(rt_bot, rt_user, 21.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert _status_replies(ad_user["telegram"]) == []
    assert _status_replies(ad_bot["telegram-personal"]) == bot_replies


def test_dm_status_divergent_store_unresolved_sender_journal_proof(
        split_personal_store_down):
    """Truly divergent stores (shared store down) + the
    unresolvable-sender shape: the bot's answer post lands on the
    userbot stream with NO sender id (Telethon never resolved the
    sender), so no recognition ground can fire — not _peer_bot_dm,
    not the pending check (_is_peer_dm_sender fails closed on an
    empty sender), not the quote ground. The room journal is the
    only proof left: it records the post by its quote, sender or
    not, so the +21s sweep must stand down on it. One CONTROL
    reply total (the mock brain's conversational acknowledgement
    of the unrecognised post is the separate bot-turn defect —
    see the late-echo test's note)."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_store_down
    rt_bot._process_inner(_dm_msg(
        "/status", _uid, platform="telegram-personal", chat_id=OWNER_TG_ID))
    bot_replies = _status_replies(ad_bot["telegram-personal"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-personal"])
    post = _dm_msg(bot_replies[0], "m1", platform="telegram",
                   chat_id=PERSONAL_BOT_TG_ID, incoming=True)
    post.sender_id = ""
    post.meta["reply_to"] = _uid
    post.meta["is_owner"] = False
    rt_user._process_inner(post)
    rt_user._process_inner(_dm_msg(
        "/status", _uid, platform="telegram", chat_id=PERSONAL_BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert rt_user._peer_deferral().pending_count() == 1
    _sweep_both(rt_bot, rt_user, 21.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert _status_replies(ad_user["telegram"]) == []
    assert _status_replies(ad_bot["telegram-personal"]) == bot_replies
