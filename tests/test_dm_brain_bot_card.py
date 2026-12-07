"""The brain answers the bot's card in a DM (owner screenshot
2026-12-06 ~23:19 MST — a second defect in the same
recognition-miss shape as the DM double-send).

The late-echo shape (tests/test_double_send_apps.py,
test_dm_status_divergent_store_late_echo_journal_proof): the
bot's /status answer post lands on the userbot stream BEFORE
the echo, unrecognised — no peer_post marker, bot id unknown
(no companion set, no registry, no token), no deferral pending
— and falls through to the conversational path, where the mock
brain replies "Acknowledged. Working on DEVON STATUS STATE …".
The dupfix2 bot-turn law (a bot's own post is an OBSERVATION,
never a turn) fails on unrecognised DM posts.

The fix (runtime.py, DM block, after
_quotes_answered_command): an incoming DM post that is
non-slash-led, quoting (reply_to set), from the DM peer or an
unknown sender, DEFERS briefly instead of answering blind —
the dupfix4-fix-2 shape, applied to DMs. The existing machinery
resolves it: the echo's command deferral supersedes the text
record (one outstanding deferral per chat), so the post is
never answered; with no command ever (a human's quoted reply)
the text stays newest, expires, and fails over to answer once
— delayed by the window, never silenced.
"""
from __future__ import annotations

import tempfile
import time
from pathlib import Path

import pytest

from tests.test_double_send_apps import (
    _TEST_TMPDIR,
    OWNER_TG_ID,
    PERSONAL_BOT_TG_ID,
    _dm_msg,
    _make_personal_pair,
    _status_replies,
    _sweep_both,
    _teardown_pair,
    _texts,
    _uniq_id,
)

HUMAN_TG_ID = "999888777"


@pytest.fixture()
def split_personal_shared(monkeypatch):
    """Personal-bot pair, one shared claims file — the same shape
    as test_double_send_apps.split_personal_shared, defined
    locally so this file stands alone."""
    tmp = tempfile.TemporaryDirectory(prefix="nm-dbbc-shared-",
                                      dir=_TEST_TMPDIR)
    monkeypatch.setenv("NM_SHARED_CLAIMS",
                       str(Path(tmp.name) / "claims.db"))
    pair = _make_personal_pair(shared=True)
    yield pair
    _teardown_pair(pair)
    tmp.cleanup()


@pytest.fixture()
def split_personal_store_down(monkeypatch):
    """Personal-bot pair, TRULY divergent stores: NM_SHARED_CLAIMS
    points under a FILE, so the shared claims db cannot open and
    both runtimes fall back to their per-home stores (the
    production store-down shape) — the same shape as
    test_double_send_apps.split_personal_store_down, defined
    locally so this file stands alone."""
    tmp = tempfile.TemporaryDirectory(prefix="nm-dbbc-block-",
                                      dir=_TEST_TMPDIR)
    blocker = Path(tmp.name) / "blocker"
    blocker.write_text("not a dir", encoding="utf-8")
    monkeypatch.setenv("NM_SHARED_CLAIMS", str(blocker / "claims.db"))
    pair = _make_personal_pair(shared=False)
    yield pair
    _teardown_pair(pair)
    tmp.cleanup()


def _wait_for_texts(adapter, n, timeout_s=10.0):
    """The sweep's failover re-queues through on_message, which is
    per-chat serialised and async — poll the way the group
    failover test does, instead of asserting at once."""
    deadline = time.monotonic() + timeout_s
    while len(_texts(adapter)) < n and time.monotonic() < deadline:
        time.sleep(0.05)
    return _texts(adapter)


def _bot_status_card(rt_bot, ad_bot, uid):
    """The personal bot answers /status; return its one card."""
    rt_bot._process_inner(_dm_msg(
        "/status", uid, platform="telegram-personal",
        chat_id=OWNER_TG_ID))
    bot_replies = _status_replies(ad_bot["telegram-personal"])
    assert len(bot_replies) == 1, _texts(ad_bot["telegram-personal"])
    return bot_replies[0]


def _unrecognised_card_post(card, uid, *, sender_id):
    """The bot's card as the userbot stream delivers it back:
    an ordinary incoming DM post, no peer_post marker, quoting
    the command — the missed-recognition shape."""
    post = _dm_msg(card, "m1", platform="telegram",
                   chat_id=PERSONAL_BOT_TG_ID, incoming=True)
    post.sender_id = sender_id
    post.meta["reply_to"] = uid
    post.meta["is_owner"] = False
    return post


def test_dm_bot_card_late_echo_is_not_a_brain_turn(
        split_personal_store_down):
    """The defect: the bot's /status answer post lands on the
    userbot stream BEFORE the echo, unrecognised — and the brain
    must NOT answer it. The post defers (pending 1); the echo's
    command deferral supersedes it (pending 1, the command);
    the +21s sweep stands the command down on the journal proof.
    No brain reply at arrival or ever. FAILS on pristine: the
    mock brain acknowledges the card at once."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_store_down
    card = _bot_status_card(rt_bot, ad_bot, _uid)
    rt_user._process_inner(_unrecognised_card_post(
        card, _uid, sender_id=PERSONAL_BOT_TG_ID))
    # The unrecognised post defers — it is not a turn.
    assert _texts(ad_user["telegram"]) == [], \
        _texts(ad_user["telegram"])
    assert rt_user._peer_deferral().pending_count() == 1
    # The echo arrives late: it defers (rule 2), superseding the
    # text record — one outstanding deferral per chat.
    rt_user._process_inner(_dm_msg(
        "/status", _uid, platform="telegram",
        chat_id=PERSONAL_BOT_TG_ID, incoming=False, own=True,
        peer_is_bot=True))
    assert rt_user._peer_deferral().pending_count() == 1
    _sweep_both(rt_bot, rt_user, 21.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert _status_replies(ad_user["telegram"]) == []
    assert _texts(ad_user["telegram"]) == []
    assert _status_replies(ad_bot["telegram-personal"]) == [card]


def test_dm_bot_card_unresolved_sender_is_not_a_brain_turn(
        split_personal_store_down):
    """Same defect, the unresolvable-sender shape: the bot's card
    lands with NO sender id (Telethon never resolved it), so no
    recognition ground can fire — and the brain must still not
    answer it. FAILS on pristine: the mock brain acknowledges
    the card at once."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_store_down
    card = _bot_status_card(rt_bot, ad_bot, _uid)
    rt_user._process_inner(_unrecognised_card_post(
        card, _uid, sender_id=""))
    assert _texts(ad_user["telegram"]) == [], \
        _texts(ad_user["telegram"])
    assert rt_user._peer_deferral().pending_count() == 1
    rt_user._process_inner(_dm_msg(
        "/status", _uid, platform="telegram",
        chat_id=PERSONAL_BOT_TG_ID, incoming=False, own=True,
        peer_is_bot=True))
    assert rt_user._peer_deferral().pending_count() == 1
    _sweep_both(rt_bot, rt_user, 21.0)
    assert rt_user._peer_deferral().pending_count() == 0
    assert _status_replies(ad_user["telegram"]) == []
    assert _texts(ad_user["telegram"]) == []
    assert _status_replies(ad_bot["telegram-personal"]) == [card]


def test_dm_human_quote_answers_once_after_window(
        split_personal_shared):
    """Guard: a human's quoted reply in a DM is a real turn —
    delayed by the text window, never silenced. No reply at
    arrival (it defers); after the window the failover answers
    exactly once. The failover re-queue carries the bypass flag
    and never re-defers."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_shared
    post = _dm_msg("that looks great", "h1", platform="telegram",
                   chat_id=HUMAN_TG_ID, incoming=True)
    post.sender_id = HUMAN_TG_ID
    post.meta["reply_to"] = "q1"
    post.meta["is_owner"] = False
    rt_user._process_inner(post)
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    assert len(_wait_for_texts(ad_user["telegram"], 1)) == 1
    assert rt_user._peer_deferral().pending_count() == 0
    assert _status_replies(ad_user["telegram"]) == []


def test_dm_plain_post_answers_at_once(split_personal_shared):
    """Guard: an ordinary (non-quoting) DM post is not deferred
    — no quote to wait on, so it answers at once, as today."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_shared
    post = _dm_msg("hello there", "h2", platform="telegram",
                   chat_id=HUMAN_TG_ID, incoming=True)
    post.sender_id = HUMAN_TG_ID
    post.meta["is_owner"] = False
    rt_user._process_inner(post)
    assert len(_texts(ad_user["telegram"])) == 1
    assert rt_user._peer_deferral().pending_count() == 0
    assert _status_replies(ad_user["telegram"]) == []


def test_dm_slash_quoting_post_reaches_arbitration(
        split_personal_shared):
    """Guard: a slash-led quoting post is a command — it must
    reach arbitration, never defer as a text turn. No text
    record is registered for it."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_shared
    post = _dm_msg("/status", "s1", platform="telegram",
                   chat_id=PERSONAL_BOT_TG_ID, incoming=True)
    post.sender_id = PERSONAL_BOT_TG_ID
    post.meta["reply_to"] = _uniq_id()
    post.meta["is_owner"] = False
    rt_user._process_inner(post)
    assert not any(
        r.get("turn_kind") == "text"
        for r in rt_user._peer_deferral()._pending.values())


def test_dm_bot_card_echo_lost_answers_once_after_window(
        split_personal_store_down):
    """Documented trade, not the fix's bar: the bot's card
    arrives and the echo NEVER arrives, so no command deferral
    ever appears to supersede the text record — after the window
    it fails over and the brain acks the card once. The same
    trade as the group text deferral: a post with no command to
    wait on is a turn after the window."""
    _uid = _uniq_id()
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = \
        split_personal_store_down
    card = _bot_status_card(rt_bot, ad_bot, _uid)
    rt_user._process_inner(_unrecognised_card_post(
        card, _uid, sender_id=PERSONAL_BOT_TG_ID))
    assert _texts(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    assert len(_wait_for_texts(ad_user["telegram"], 1)) == 1
    assert rt_user._peer_deferral().pending_count() == 0
    assert _status_replies(ad_user["telegram"]) == []
