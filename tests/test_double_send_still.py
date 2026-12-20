"""The double-send that was still there (owner report 2026-12-19 22:10 MST):
/learn answered twice — the bot's inline-button version and the userbot's
plain-text-actions version.

Root cause (census, read-only): the peer-deferral sweep's step (4) fails
over whenever the shared store shows no live claim and no proven answer —
it never asks whether the bot is actually DOWN. A starved-but-alive bot
never claimed (it hadn't started — queued behind the WhatsApp backlog),
so the sweep reads "primary never claimed" and fails over at the 20s
window; the bot answers later. Double.

The fix under test: the sweep consults the down-detector before failing
over and re-arms the deferral while the bot is not proven down; it fails
over only on a proven-down verdict (or when no bot is configured / no
detector exists — fail open, recorded). A bot that stays up but never
answers ends at the claim-window bound in an honest failure, never in a
double, never silent. Control replies also stand down when another
surface already answered, and prefer the bot as sender when it is up.

Rig: the two-runtime pair from test_double_send_apps, with the userbot
runtime's gateway ALSO holding a probeable bot adapter (the live
single-process shape: one gateway sees both adapters), and gateways
built with a zero probe interval so two consecutive failed probe rounds
land at once.
"""
from __future__ import annotations

import os
import random
import tempfile
import time
from pathlib import Path

import pytest

from nomorals.agents.partner.command_claims import (
    claim_build_stamp,
    command_claim_key,
)
from nomorals.agents.partner.failures import clear_failures, recent_failures
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.social.chat.base import (
    ChatKind,
    ChatRef,
)
from nomorals.social.chat.gateway import ChatGateway
from tests.test_double_send_apps import (
    BOT_TG_ID,
    OWNER_TG_ID,
    PERSONAL_BOT_TG_ID,
    TG_GROUP_KEY_USER,
    TgBotAdapter,
    TgUserAdapter,
    _bot_group_answer,
    _clean_fake_group_claims,
    _context,
    _dm_msg,
    _make_pair,
    _seed_bot_presence_user,
    _sweep_both,
    _teardown_pair,
    _texts,
    _tg_group_msg,
    _uniq_id,
    shared_claims_file,
)
from tests.test_double_send_sweep import _bot_dm_answer

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None


class ProbeableBotAdapter(TgBotAdapter):
    """A bot adapter whose liveness/getMe the test controls — the
    detector's two signals. ``started_at`` is stamped so the probe
    runs instead of calling the adapter "never started"."""

    def __init__(self, *, alive: bool = True) -> None:
        super().__init__()
        self._alive = alive
        self.stats["started_at"] = time.time()

    def set_alive(self, alive: bool) -> None:
        self._alive = bool(alive)

    def liveness(self):  # type: ignore[no-untyped-def]
        if self._alive:
            return True, "polls completing"
        return False, "no poll activity"

    def probe_get_me(self):  # type: ignore[no-untyped-def]
        if self._alive:
            return True, "getMe ok"
        return False, "getMe refused"


def _runtime_probe(context, adapters):
    """Like the apps rig's _runtime, but the down-detector probes
    with no interval — every verdict() call is a fresh round, so
    two consecutive failed rounds land at once."""
    gateway = ChatGateway(
        adapters, db=context.db,
        bot_down_probe_interval_s=0.0, bot_down_probes=2)
    runtime = PartnerRuntime(context, gateway=gateway)
    runtime.brain.presence_rng = random.Random(34)
    runtime._typing_enabled = lambda chat: False
    runtime._owner_sender_ids = (OWNER_TG_ID,)
    return runtime


def _make_probe_pair(*, bot_alive: bool = True):
    """Two runtimes, separate homes, one shared claims file (the
    caller sets NM_SHARED_CLAIMS via the fixture). The userbot
    runtime's gateway ALSO holds a probeable bot adapter — the
    live single-process shape, where the sweep's detector can see
    the bot it is waiting on."""
    clear_failures()
    _clean_fake_group_claims()
    tmp_bot = tempfile.TemporaryDirectory(prefix="nm-dss-bot-",
                                          dir=_TEST_TMPDIR)
    tmp_user = tempfile.TemporaryDirectory(prefix="nm-dss-user-",
                                           dir=_TEST_TMPDIR)
    ctx_bot = _context(tmp_bot.name)
    ctx_user = _context(tmp_user.name)
    ad_bot = {"telegram-bot": TgBotAdapter()}
    probe_bot = ProbeableBotAdapter(alive=bot_alive)
    ad_user = {"telegram": TgUserAdapter(), "telegram-bot": probe_bot}
    rt_bot = _runtime_probe(ctx_bot, ad_bot)
    rt_user = _runtime_probe(ctx_user, ad_user)
    pair = ((rt_bot, ad_bot, ctx_bot, tmp_bot),
            (rt_user, ad_user, ctx_user, tmp_user))
    return pair, probe_bot


@pytest.fixture()
def probe_pair_shared(monkeypatch):
    """Probe pair on one shared claims file."""
    tmp = tempfile.TemporaryDirectory(prefix="nm-dss-shared-",
                                      dir=_TEST_TMPDIR)
    path = str(Path(tmp.name) / "claims.db")
    monkeypatch.setenv("NM_SHARED_CLAIMS", path)
    pair, probe_bot = _make_probe_pair(bot_alive=True)
    yield pair, probe_bot
    _teardown_pair(pair)
    tmp.cleanup()


@pytest.fixture()
def probe_pair_down_shared(monkeypatch):
    """Probe pair with the bot adapter dead on both signals."""
    tmp = tempfile.TemporaryDirectory(prefix="nm-dss-shared-",
                                      dir=_TEST_TMPDIR)
    path = str(Path(tmp.name) / "claims.db")
    monkeypatch.setenv("NM_SHARED_CLAIMS", path)
    pair, probe_bot = _make_probe_pair(bot_alive=False)
    yield pair, probe_bot
    _teardown_pair(pair)
    tmp.cleanup()


def _sends(adapter) -> list[str]:
    """Answer sends: everything the adapter sent except the ⏳
    working message (not the answer)."""
    return [t for t in _texts(adapter) if not t.startswith("⏳")]


def _stats(runtime) -> dict:
    return runtime._stats_snapshot()


# ── (1) slow-but-alive bot, DM ──────────────────────────────────────

def test_slow_bot_dm_one_reply_from_bot(probe_pair_shared):
    """The reported shape, DM: the bot is alive (both probe signals
    healthy) but its answer lands after the 20s window — the userbot
    must NOT fail over onto its unstarted work. Exactly one reply,
    from the bot."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u), \
        probe_bot = (*probe_pair_shared[0], probe_pair_shared[1])
    uid = _uniq_id()
    # Echo first (MTProto-fast): the userbot defers.
    rt_user._process_inner(_dm_msg(
        "/help", uid, platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert _sends(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    # The window expires with the bot still working: re-arm, no answer.
    rt_user._sweep_peer_deferrals(now=time.time() + 21.0)
    assert rt_user._peer_deferral().pending_count() == 1
    assert _sends(ad_user["telegram"]) == []
    assert _stats(rt_user).get("deferral_rearm", 0) >= 1
    # The bot answers late.
    rt_bot._process_inner(_dm_msg(
        "/help", uid, platform="telegram-bot", chat_id=OWNER_TG_ID))
    bot_sends = _sends(ad_bot["telegram-bot"])
    assert len(bot_sends) == 1, bot_sends
    # Its reply post resolves the userbot's deferral.
    rt_user._process_inner(_bot_dm_answer(
        bot_sends[0], "m1", reply_to=uid, bot_id=BOT_TG_ID))
    assert _sends(ad_user["telegram"]) == []
    _sweep_both(rt_bot, rt_user, 30.0)
    assert _sends(ad_user["telegram"]) == []
    assert _sends(ad_bot["telegram-bot"]) == bot_sends


# ── (2) really-down bot, DM ─────────────────────────────────────────

def test_really_down_bot_dm_userbot_answers_once(probe_pair_down_shared):
    """Both probe signals failing, two rounds: the bot is proven
    down, so the userbot fails over and answers exactly once."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u), \
        probe_bot = (*probe_pair_down_shared[0], probe_pair_down_shared[1])
    uid = _uniq_id()
    rt_user._process_inner(_dm_msg(
        "/help", uid, platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert _sends(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    # Two sweep firings. The first may only reach "suspect" (one
    # failed round) and re-arm the deferral to the next probe
    # interval (+30s); the second sweep is past that re-arm due,
    # so by then the verdict is down and the failover runs. Either
    # way the outcome is one reply.
    rt_user._sweep_peer_deferrals(now=time.time() + 21.0)
    rt_user._sweep_peer_deferrals(now=time.time() + 65.0)
    assert rt_user.gateway.bot_down.verdict("telegram-bot") == "down"
    assert len(_sends(ad_user["telegram"])) == 1
    assert _sends(ad_bot["telegram-bot"]) == []
    assert _stats(rt_user).get("deferral_failover", 0) >= 1
    # A later sweep never adds a second answer.
    _sweep_both(rt_bot, rt_user, 60.0)
    assert len(_sends(ad_user["telegram"])) == 1


# ── (3) slow-but-alive bot, group ───────────────────────────────────

def test_slow_bot_group_one_reply_from_bot(probe_pair_shared):
    """The reported shape, group: the bot is alive but slow — the
    userbot's 8s window expires with no claim and no answer, and
    it must still not fail over. Exactly one reply, from the bot."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u), \
        probe_bot = (*probe_pair_shared[0], probe_pair_shared[1])
    uid = _uniq_id()
    rt_user._process_inner(
        _tg_group_msg("/help", uid, platform="telegram"))
    assert _sends(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    assert rt_user._peer_deferral().pending_count() == 1
    assert _sends(ad_user["telegram"]) == []
    rt_bot._process_inner(
        _tg_group_msg("/help", uid, platform="telegram-bot"))
    bot_sends = _sends(ad_bot["telegram-bot"])
    assert len(bot_sends) == 1, bot_sends
    rt_user._process_inner(_bot_group_answer(
        bot_sends[0], "m1", reply_to=uid, peer_post=False))
    assert _sends(ad_user["telegram"]) == []
    _sweep_both(rt_bot, rt_user, 18.0)
    assert _sends(ad_user["telegram"]) == []
    assert _sends(ad_bot["telegram-bot"]) == bot_sends


# ── alive but never answers: the bound ─────────────────────────────

def test_alive_but_silent_bot_ends_honest_not_double(probe_pair_shared):
    """The bot stays up (probes pass) but never answers: the
    re-arms end at the claim-window bound in an honest failure —
    never a double, never silent. The owner hears why, in the
    owner's DM (an owner destination); the triggering chat gets
    no answer."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u), \
        probe_bot = (*probe_pair_shared[0], probe_pair_shared[1])
    uid = _uniq_id()
    rt_user._process_inner(_dm_msg(
        "/help", uid, platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    assert rt_user._peer_deferral().pending_count() == 1
    rt_user._sweep_peer_deferrals(now=time.time() + 21.0)
    assert rt_user._peer_deferral().pending_count() == 1
    assert _sends(ad_user["telegram"]) == []
    # Past the claim-window bound: the honest failure, not a failover.
    rt_user._sweep_peer_deferrals(now=time.time() + 700.0)
    assert rt_user._peer_deferral().pending_count() == 0
    sends = _sends(ad_user["telegram"])
    assert sends == [] or all(
        s.startswith("⚠️") for s in sends), sends
    assert _stats(rt_user).get("deferral_honest_failure", 0) >= 1
    assert any("honest_failure" in f.site
               for f in recent_failures(limit=50))


# ── gate boundary: the primary TOOK the command ─────────────────

def test_stamped_claim_expired_still_fails_over(probe_pair_shared):
    """The gate's boundary: the bot is ALIVE, but it TOOK the
    command (a current-build claim row, seeded 595s back so it
    expires 5s in) and never answered. The claim's expiry is the
    designed handover — the gate must NOT hold this shape past
    it, or a command the primary took and dropped would go
    unanswered. Exactly one reply, from the userbot. (/ping: the
    short deterministic shape — bare /help's session render is a
    separate path.)"""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u), \
        probe_bot = (*probe_pair_shared[0], probe_pair_shared[1])
    uid = _uniq_id()
    base = time.time()
    echo = _dm_msg("/ping", uid, platform="telegram",
                   chat_id=BOT_TG_ID, incoming=False, own=True,
                   peer_is_bot=True)
    key = command_claim_key(echo, own_account_id=OWNER_TG_ID)
    assert rt_user._command_claims().claim(
        key, f"telegram-bot:{BOT_TG_ID}", now=base - 595.0,
        build_stamp=claim_build_stamp())
    rt_user._process_inner(echo)
    assert _sends(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    # The background sweeper (1s wall-clock thread) races the
    # injected sweeps below on real time — stop it so only the
    # injected firings run; the existing dupfix6 test pins the
    # same shape with real sleeps, this one pins the gate.
    _stop = (getattr(rt_user, "_stopped", None)
             or getattr(rt_user, "_peer_deferral_stop", None))
    if _stop is not None:
        _stop.set()
    time.sleep(1.2)
    # Short window: the claim is live in real time — wait, never
    # answer. (The claim expires ~5s after the test started.)
    rt_user._sweep_peer_deferrals(now=base + 25.0)
    assert _sends(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    # Past claim expiry: the handover runs, even though the bot
    # is alive — it took the command and dropped it. The bot is
    # up, so the preferred-sender redirect puts the answer on the
    # bot adapter (one sender per chat): exactly one reply in
    # the room, from the bot, none from the userbot.
    time.sleep(6.5)
    rt_user._sweep_peer_deferrals(now=base + 25.0)
    assert _sends(ad_user["telegram"]) == []
    bot_sends = _sends(ad_user["telegram-bot"])
    assert len(bot_sends) == 1, bot_sends
    assert "pong" in bot_sends[0]
    assert rt_user._peer_deferral().pending_count() == 0


# ── no bot configured: fail over as before ─────────────────────────

def test_no_bot_configured_fails_over_as_before(shared_claims_file):
    """The edge case: this gateway holds no bot adapter at all, so
    the userbot is the only sender — the sweep fails over at the
    window exactly as before (the original two-runtime rig)."""
    pair = _make_pair(shared=True)
    try:
        (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = pair
        uid = _uniq_id()
        rt_user._process_inner(_dm_msg(
            "/help", uid, platform="telegram", chat_id=BOT_TG_ID,
            incoming=False, own=True, peer_is_bot=True))
        assert rt_user._peer_deferral().pending_count() == 1
        rt_user._sweep_peer_deferrals(now=time.time() + 21.0)
        assert len(_sends(ad_user["telegram"])) == 1
        assert _sends(ad_bot["telegram-bot"]) == []
    finally:
        _teardown_pair(pair)


# ── (b) control-reply suppress + preferred sender ──────────────────

def test_control_reply_stands_down_on_foreign_answer(probe_pair_shared):
    """Belt-and-braces: the bot already answered (its answer claim
    is in the shared ledger) and the userbot's control reply for
    the same command must not go out — recorded as stood-down,
    never silent (the answer exists)."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u), \
        probe_bot = (*probe_pair_shared[0], probe_pair_shared[1])
    uid = _uniq_id()
    rt_user._process_inner(_dm_msg(
        "/help", uid, platform="telegram", chat_id=BOT_TG_ID,
        incoming=False, own=True, peer_is_bot=True))
    rt_bot._process_inner(_dm_msg(
        "/help", uid, platform="telegram-bot", chat_id=OWNER_TG_ID))
    assert len(_sends(ad_bot["telegram-bot"])) == 1
    # The userbot's turn runs _send_control_reply for the same
    # command — without any observation of the bot's post.
    msg = _dm_msg("/help", uid, platform="telegram",
                  chat_id=BOT_TG_ID, incoming=False, own=True,
                  peer_is_bot=True)
    result = rt_user._send_control_reply(msg, "a second answer")
    assert result is None
    assert _sends(ad_user["telegram"]) == []
    assert _stats(rt_user).get("control_reply_stood_down", 0) >= 1


def test_control_reply_redirects_to_bot_when_up(probe_pair_shared):
    """The bot is up and running in this gateway: a control reply
    composed on the userbot surface goes out on the bot instead —
    one sender for the chat."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u), \
        probe_bot = (*probe_pair_shared[0], probe_pair_shared[1])
    uid = _uniq_id()
    msg = _dm_msg("/help", uid, platform="telegram",
                  chat_id=BOT_TG_ID, incoming=False, own=True,
                  peer_is_bot=True)
    result = rt_user._send_control_reply(msg, "hello from here")
    assert result is not None and getattr(result, "ok", False)
    assert _sends(ad_user["telegram"]) == []
    bot_sends = _sends(ad_user["telegram-bot"])
    assert len(bot_sends) == 1, bot_sends
    assert "hello from here" in bot_sends[0]
    assert _stats(rt_user).get("preferred_sender_redirect", 0) >= 1


def test_control_reply_group_redirects_when_bot_present(
        probe_pair_shared):
    """Group, bot present in the room (probe-stamped): the reply
    goes out on the bot, not the userbot."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u), \
        probe_bot = (*probe_pair_shared[0], probe_pair_shared[1])
    _seed_bot_presence_user(rt_user, ad_user, present=True)
    uid = _uniq_id()
    msg = _tg_group_msg("/help", uid, platform="telegram")
    # The seed only wires the member lookup; the probe stamps the
    # room's bot standing onto the surface (as intake does live).
    rt_user._probe_bot_claim(
        rt_user._group_surface(), TG_GROUP_KEY_USER, msg)
    assert rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)["bot_present"] is True
    result = rt_user._send_control_reply(msg, "group hello")
    assert result is not None and getattr(result, "ok", False)
    assert _sends(ad_user["telegram"]) == []
    bot_sends = _sends(ad_user["telegram-bot"])
    assert len(bot_sends) == 1, bot_sends
    assert "group hello" in bot_sends[0]


def test_control_reply_no_redirect_when_bot_absent(
        probe_pair_shared):
    """Group, bot provably absent: the userbot is the sender —
    no redirect onto a bot that cannot reach the room."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u), \
        probe_bot = (*probe_pair_shared[0], probe_pair_shared[1])
    _seed_bot_presence_user(rt_user, ad_user, present=False)
    uid = _uniq_id()
    msg = _tg_group_msg("/help", uid, platform="telegram")
    rt_user._probe_bot_claim(
        rt_user._group_surface(), TG_GROUP_KEY_USER, msg)
    assert rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)["bot_present"] is False
    result = rt_user._send_control_reply(msg, "group hello")
    assert result is not None and getattr(result, "ok", False)
    assert _sends(ad_user["telegram-bot"]) == []
    user_sends = _sends(ad_user["telegram"])
    assert len(user_sends) == 1, user_sends
    assert "group hello" in user_sends[0]


# ── (b) gateway helper, unit level ─────────────────────────────────

def test_preferred_telegram_sender():
    """Bot-first among running adapters; the userbot covers only
    when the bots are proven down; non-Telegram has no opinion;
    the NM_TELEGRAM_BOT_FIRST kill-switch turns it off."""
    from nomorals.social.chat.base import ChatRef as _CR

    bot = ProbeableBotAdapter(alive=True)
    user = TgUserAdapter()
    gw = ChatGateway({"telegram-bot": bot, "telegram": user},
                     bot_down_probe_interval_s=0.0, bot_down_probes=2)
    dm = _CR(platform="telegram", chat_id=BOT_TG_ID,
             kind=ChatKind.DM)
    assert gw.preferred_telegram_sender(dm) == "telegram-bot"
    assert gw.preferred_telegram_sender(
        _CR(platform="telegram-bot", chat_id=BOT_TG_ID,
            kind=ChatKind.DM)) == "telegram-bot"
    assert gw.preferred_telegram_sender(
        _CR(platform="whatsapp", chat_id="123",
            kind=ChatKind.DM)) is None
    # Userbot-only gateway: the userbot is the sender.
    gw2 = ChatGateway({"telegram": TgUserAdapter()},
                      bot_down_probe_interval_s=0.0)
    assert gw2.preferred_telegram_sender(dm) == "telegram"
    # Bots proven down: the userbot covers (two failed rounds:
    # the first only reaches "suspect").
    bot.set_alive(False)
    assert gw.bot_down.bots_down() is False
    assert gw.bot_down.bots_down() is True
    assert gw.preferred_telegram_sender(dm) == "telegram"
    # Kill-switch off: no opinion, the caller keeps the platform.
    gw3 = ChatGateway({"telegram-bot": ProbeableBotAdapter(alive=True),
                       "telegram": TgUserAdapter()},
                      bot_first=False,
                      bot_down_probe_interval_s=0.0)
    assert gw3.preferred_telegram_sender(dm) is None


def test_detector_has_bots():
    """has_bots: False with no bot adapter configured, True with one."""
    from nomorals.social.chat.bot_down import BotDownDetector

    empty = BotDownDetector(lambda: {"telegram": TgUserAdapter()})
    assert empty.has_bots() is False
    assert empty.bots_down() is False
    full = BotDownDetector(
        lambda: {"telegram-bot": ProbeableBotAdapter(alive=True)})
    assert full.has_bots() is True
    assert full.bots_down() is False
