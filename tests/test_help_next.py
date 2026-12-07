"""Group /help keeps its Next when the command runs slow.

A slow /help posts a working message (b718eec6, 2026-12-03) and
the progress-edit path then answered IN PLACE with the full
7,692-char render — the adapter's edit verb hard-truncates at
the platform cap (telegram.py edit_message [:max_text]) and the
reader route below — the Next — never ran. Owner screenshot
2026-12-06: group /help cut mid-word ("contributions —
substantive posts are wh"), authored buttons only, no Next.

The fix: an over-long render must never ride the plain edit.
The working message is deleted and the long route below owns
the answer (reader intro + Next + authored buttons).

The bot adapter here carries the real TelegramBotAdapter's
edit/delete verbs (edit truncates [:4096], delete lands), so
this test reproduces the LIVE shape the plain rig cannot (its
RecordingAdapter has neither verb, so the edit always fails
and the long route runs anyway). The working message is
seeded deterministically — posted via the gateway, state
pointing at it — instead of waiting on the 2s timer.
"""
from __future__ import annotations

import contextlib
import os
import tempfile
import threading

import pytest

from tests.test_gapfix192_double_reply import (
    _context,
    _runtime,
    _stamp_bot_present,
    _tg_msg,
    shared_claims_file,  # noqa: F401
)
from tests.test_helpdouble_group import (
    ExtTgBotAdapter,
    ExtTgUserAdapter,
    _callback_datas,
)

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None


class LiveLikeBotAdapter(ExtTgBotAdapter):
    """Recording bot adapter + the real edit/delete verbs."""

    def __init__(self) -> None:
        super().__init__()
        self.edits: list[tuple[str, str, object, str]] = []
        self.deletes: list[str] = []

    def edit_message(self, chat, message_id: str, text: str,
                     **kwargs) -> dict:
        # The real TelegramBotAdapter.edit_message slice:
        # text[:for_platform("telegram-bot").max_text] (4096).
        self.edits.append((message_id, text[:4096],
                           kwargs.get("buttons"), kwargs.get("parse_mode", "")))
        return {"ok": True, "result": {"message_id": message_id}}

    def delete_message(self, chat, message_id: str):
        self.deletes.append(message_id)
        return {"ok": True}


def _make_live_pair():
    tmp_bot = tempfile.TemporaryDirectory(prefix="nm-hn-bot-",
                                          dir=_TEST_TMPDIR)
    tmp_user = tempfile.TemporaryDirectory(prefix="nm-hn-user-",
                                           dir=_TEST_TMPDIR)
    ctx_bot = _context(tmp_bot.name)
    ctx_user = _context(tmp_user.name)
    ad_bot = {"telegram-bot": LiveLikeBotAdapter()}
    ad_user = {"telegram": ExtTgUserAdapter()}
    rt_bot = _runtime(ctx_bot, ad_bot)
    rt_user = _runtime(ctx_user, ad_user)
    return ((rt_bot, ad_bot, ctx_bot, tmp_bot),
            (rt_user, ad_user, ctx_user, tmp_user))


def _teardown(pair):
    for _rt, _ad, context, tmp in pair:
        with contextlib.suppress(Exception):
            _rt.stop()
        context.close()
        tmp.cleanup()


@pytest.fixture()
def live_pair(request):
    request.getfixturevalue("shared_claims_file")
    pair = _make_live_pair()
    yield pair
    _teardown(pair)


def _seed_working_message(rt_bot, bot, msg, title: str) -> str:
    """Post the working message the timer would, and seed the
    turn's progress state pointing at it. Deterministic: no
    waiting on the 2s timer, no ticker thread."""
    sent = rt_bot.gateway.send(
        "telegram-bot", msg.chat, f"⏳ {title}…", fresh=True,
        reply_to=str(getattr(msg, "message_id", "") or ""))
    assert sent is not None and getattr(sent, "ok", False), sent
    mid = str(getattr(sent, "message_id", "") or "")
    assert mid, "working message must carry an id"
    chat_key = str(getattr(msg.chat, "key", "") or "")
    assert chat_key, "message must carry a chat key"
    rt_bot._command_progress_turns()[chat_key] = {
        "title": title,
        "message_id": mid,
        "reporter": None,
        "latest": None,
        "done": threading.Event(),
        "timer": None,
    }
    return mid


def _answers(bot):
    """The answer sends — the ⏳ working message is not one."""
    return [s for s in bot.sent if not s[0].startswith("⏳")]


def test_slow_group_help_keeps_next(live_pair):
    """Slow group /help (working message posted): the full help
    still arrives with a working Next — no truncated in-place
    edit, the working message deleted, one reader intro."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = live_pair
    _stamp_bot_present(rt_bot, rt_user)
    bot = ad_bot["telegram-bot"]
    msg = _tg_msg("/help", "h1", platform="telegram-bot")
    mid = _seed_working_message(rt_bot, bot, msg, "help")
    rt_bot._process_inner(msg)
    # No truncating edit: the edit verb's [:4096] slice is exactly
    # 4096 chars; a tick edit is short, a real final edit is the
    # whole render (never 4096).
    assert not any(len(text) == 4096 for _m, text, _b, _p in bot.edits), (
        f"over-long /help rode the truncating edit: "
        f"{[(m, len(t)) for m, t, _b, _p in bot.edits]}")
    # The working message goes away; the answer is fresh.
    assert mid in bot.deletes, (
        f"working message {mid} was not deleted: {bot.deletes}")
    answers = _answers(bot)
    assert len(answers) == 1, (
        f"slow group /help must be one answer, got {len(answers)}: "
        f"{[t[:80] for t, _b, _r, _p in answers]}")
    text, buttons, reply_to, parse_mode = answers[0]
    # No system preamble (owner order 2026-12-07): the intro opens
    # with the content's own first page, not the "control reply —
    # N chars · reading copy below" head line.
    assert "reading copy below" not in text, text[:300]
    assert not text.startswith("📄"), text[:200]
    assert reply_to == "h1", "the intro must quote the command"
    assert parse_mode == "HTML", "the intro must render formatted"
    datas = _callback_datas(buttons)
    assert any(d.startswith("read go ") for d in datas), datas
    assert "rules" in datas and "glog" in datas, datas


def test_slow_short_reply_still_edits_in_place(live_pair):
    """Scope guard: the fix is over-long replies ONLY. A short
    control reply with a working message still edits in place —
    one message for the whole command, no delete, no fresh send."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = live_pair
    _stamp_bot_present(rt_bot, rt_user)
    bot = ad_bot["telegram-bot"]
    msg = _tg_msg("/ping", "p1", platform="telegram-bot")
    mid = _seed_working_message(rt_bot, bot, msg, "ping")
    rt_bot._process_inner(msg)
    assert bot.deletes == [], f"short reply must not delete: {bot.deletes}"
    assert len(_answers(bot)) == 0, (
        f"short reply must not send fresh: "
        f"{[t[:80] for t, _b, _r, _p in _answers(bot)]}")
    assert len(bot.edits) == 1, (
        f"short reply must edit once: "
        f"{[(m, len(t)) for m, t, _b, _p in bot.edits]}")
    edit_mid, edit_text, _b, _p = bot.edits[0]
    assert edit_mid == mid, "the edit must land on the working message"
    assert "pong" in edit_text, edit_text[:200]
