"""Group /help must arrive as ONE message (helpdouble, owner report
2026-12-02 ~15:45 MST: "The help command in group still sends
double only it now").

Cause, proven by the probe: the 192 arbitration holds — the userbot
never answers, stamped or unstamped — but the bot's own group-help
reply is ~7,529 chars, over Telegram's 4096 cap, and the Doc-16
route in _send_control_reply refuses it twice over (it carries
buttons AND markup), so it falls to the gateway's (i/n)-labelled
chunker and arrives as TWO messages, "(1/2)" + "(2/2)". Every other
group command fits one message, so only /help still reads as a
double.

The fix routes long buttoned/markup control replies through the
reader instead: one introduction message carrying the first page,
the authored buttons, the command quote (the 192 proof) and the
HTML parse mode — the full text one tap away in the reading
session. These tests pin exactly one bot send, the intro shape,
and that the userbot still sends nothing (stamped and unstamped,
past the +9s sweep).
"""
from __future__ import annotations

import contextlib
import os
import re
import tempfile
import time
from typing import Any

import pytest

from nomorals.social.chat.base import (
    ChatAdapter,
    ChatRef,
    SendResult,
)
from tests.test_gapfix192_double_reply import (
    BOT_TG_ID,
    OWNER_TG_ID,
    _context,
    _runtime,
    _stamp_bot_present,
    _tg_msg,
    shared_claims_file,  # noqa: F401  (fixture: sets NM_SHARED_CLAIMS)
)

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None


class ExtRecordingAdapter(ChatAdapter):
    """Like the 192 RecordingAdapter, but also records reply_to and
    parse_mode per send — the routed intro must quote the command
    (the 192 proof) and render as HTML."""

    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list[tuple[str, Any, str, str]] = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons: Any = None, reply_keyboard: Any = None,
             parse_mode: str = "") -> SendResult:
        self.sent.append((text, buttons, reply_to, parse_mode))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class ExtTgBotAdapter(ExtRecordingAdapter):
    def __init__(self) -> None:
        super().__init__("telegram-bot")
        self._bot_id = BOT_TG_ID
        self._bot_username = "Nomorals_bot"


class ExtTgUserAdapter(ExtRecordingAdapter):
    def __init__(self) -> None:
        super().__init__("telegram")
        self._me_id = OWNER_TG_ID
        self._me_username = "Peacethefirst"


def _make_split_ext():
    tmp_bot = tempfile.TemporaryDirectory(prefix="nm-hd-bot-",
                                          dir=_TEST_TMPDIR)
    tmp_user = tempfile.TemporaryDirectory(prefix="nm-hd-user-",
                                           dir=_TEST_TMPDIR)
    ctx_bot = _context(tmp_bot.name)
    ctx_user = _context(tmp_user.name)
    ad_bot = {"telegram-bot": ExtTgBotAdapter()}
    ad_user = {"telegram": ExtTgUserAdapter()}
    rt_bot = _runtime(ctx_bot, ad_bot)
    rt_user = _runtime(ctx_user, ad_user)
    return ((rt_bot, ad_bot, ctx_bot, tmp_bot),
            (rt_user, ad_user, ctx_user, tmp_user))


def _teardown_split_ext(pair):
    for _rt, _ad, context, tmp in pair:
        with contextlib.suppress(Exception):  # teardown only
            _rt.stop()
        context.close()
        tmp.cleanup()


@pytest.fixture()
def split_telegram_ext(request):
    # The shared-claims file the two runtimes read comes from the
    # 192 module's fixture (imported above so pytest sees it); pull
    # it by name so no parameter shadows the imported fixture.
    request.getfixturevalue("shared_claims_file")
    pair = _make_split_ext()
    yield pair
    _teardown_split_ext(pair)


def _callback_datas(buttons) -> list[str]:
    """Every callback-data string on a recorded keyboard, whatever
    normal form the gateway left it in (tuple row or dict row)."""
    datas: list[str] = []
    for row in buttons or []:
        for btn in row or []:
            if isinstance(btn, dict):
                data = (btn.get("data") or btn.get("callback_data")
                        or btn.get("command") or "")
            elif isinstance(btn, (tuple, list)) and len(btn) >= 2:
                data = btn[1]
            else:
                data = ""
            if data:
                datas.append(str(data))
    return datas


def _answers(sends):
    """The answer sends — the ⏳ working message is not one (the
    same scoping as _apps_replies: whether the timer fires is
    command latency, not the answer; a slow command legitimately
    posts one)."""
    return [s for s in sends if not s[0].startswith("⏳")]


def _bot_help(rt_bot, ad_bot):
    rt_bot._process_inner(
        _tg_msg("/help", "h1", platform="telegram-bot"))
    return ad_bot["telegram-bot"].sent


def test_bot_present_help_one_message_bot_only(split_telegram_ext):
    """Stamped: the bot's /help is ONE reader introduction — first
    page + authored buttons + command quote + HTML — and the
    userbot sends nothing, before and after the +9s sweep."""
    (rt_bot, ad_bot, ctx_bot, _t_b), (rt_user, ad_user, _c_u, _t_u) = (
        split_telegram_ext)
    _stamp_bot_present(rt_bot, rt_user)
    assert rt_user._peer_deferral().pending_count() == 0
    bot_sends = _bot_help(rt_bot, ad_bot)
    rt_user._process_inner(_tg_msg("/help", "h1", platform="telegram"))
    assert ad_user["telegram"].sent == []
    answers = _answers(bot_sends)
    assert len(answers) == 1, (
        f"group /help must be one message, got {len(answers)}")
    text, buttons, reply_to, parse_mode = answers[0]
    # No system preamble (owner order 2026-12-07): the intro opens
    # with the content's own first page, not the "control reply —
    # N chars · reading copy below" head line.
    assert "reading copy below" not in text, text[:300]
    assert not text.startswith("📄"), text[:200]
    assert "what I do here" in text, text[:300]
    assert "for everyone" in text
    assert reply_to == "h1", "the intro must quote the command (192 proof)"
    assert parse_mode == "HTML", "the intro must render formatted"
    datas = _callback_datas(buttons)
    assert any(d.startswith("read go ") for d in datas), datas
    assert "rules" in datas and "glog" in datas, datas
    # The full help survives in the reading session: walk every
    # page and the admin tail is all there.
    token = re.search(r"read go (\S+) n", text)
    assert token, text
    token = token.group(1)
    pages = [text]
    for _ in range(5):
        page = rt_bot._live_reader().read(token, "n")
        assert page.status == "ok", page
        pages.append(page.text)
        view = page.view
        if view is None:
            break
        # Each navigation rotates the token — the next step uses
        # the fresh one from the page just read.
        token = view.token
        if not view.has_next_page and not view.has_next_segment:
            break
    joined = "\n".join(pages)
    assert "for admins" in joined, joined
    assert "§16 kit" in joined, joined
    assert rt_user._peer_deferral().pending_count() == 0
    assert rt_bot._peer_deferral().pending_count() == 0
    rt_bot._sweep_peer_deferrals(now=time.time() + 9.0)
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    assert ad_user["telegram"].sent == []
    assert ad_bot["telegram-bot"].sent == bot_sends


def test_unstamped_help_one_message_no_failover(split_telegram_ext):
    """Unstamped (probe-gap shape): the bot's /help is still ONE
    message, the userbot defers, and the +9s sweep adds nothing —
    the quoted intro proves the answer even where the ledger is
    the only other proof."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = (
        split_telegram_ext)
    bot_sends = _bot_help(rt_bot, ad_bot)
    rt_user._process_inner(_tg_msg("/help", "h1", platform="telegram"))
    assert ad_user["telegram"].sent == []
    answers = _answers(bot_sends)
    assert len(answers) == 1, (
        f"group /help must be one message, got {len(answers)}")
    assert answers[0][2] == "h1"
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._sweep_peer_deferrals(now=time.time() + 9.0)
    rt_user._sweep_peer_deferrals(now=time.time() + 9.0)
    assert ad_user["telegram"].sent == []
    assert ad_bot["telegram-bot"].sent == bot_sends


def test_ping_still_one_short_send(split_telegram_ext):
    """Regression guard for the shared-seam change: a short control
    reply never routes — /ping is still exactly one plain send."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = (
        split_telegram_ext)
    _stamp_bot_present(rt_bot, rt_user)
    rt_bot._process_inner(
        _tg_msg("/ping", "p1", platform="telegram-bot"))
    rt_user._process_inner(
        _tg_msg("/ping", "p1", platform="telegram"))
    assert ad_user["telegram"].sent == []
    bot_sends = ad_bot["telegram-bot"].sent
    assert len(bot_sends) == 1, bot_sends
    assert "pong" in bot_sends[0][0]
