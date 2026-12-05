"""Own-echo replies (live defect, owner screenshot 2026-12-05 ~02:40 MST).

In a Telegram DM with Precious the owner sent "yeah sorry, got buried
in a bug. what's up?" at 2:32; at 2:39 a message FROM HIS OWN ACCOUNT
appeared, quoting his own 2:32 message, with the brain's abstention
text. Devon-as-him answered his own outgoing message.

The echo's shape (telegram.py ``_deliver_owner_echo``): incoming=False,
``own_message`` + ``from_owner`` meta, reply_to = the message he
answered. The runtime records it in the owner-reply ledger and defers
slash echoes — but a non-command echo flows on to the brain seam, which
calls ``handle_message`` unconditionally (the brain's step-0 guard only
no-ops it), and the delayed half ``deliver_reply`` has no own-message
guard at all. An own-echo is ledger bookkeeping (+ the slash deferral)
ONLY — never a turn, never a brain call, never a send.

Rig copied from tests/test_cmdsilence_owner_commands.py: one userbot
runtime, a capture adapter, the sweeper never started (tests drive
``_process_inner`` directly).
"""

import contextlib
import json
import os
import random
import tempfile
import time
from pathlib import Path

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

_TEST_TMPDIR = (os.environ.get("NM_TEST_TMPDIR")
                or os.environ.get("TMPDIR")
                or os.path.expanduser("~/workspace/own-echo-reply-verify"))

OWNER_ID = "5478650254"
PRECIOUS_ID = "8101548727"
GROUP_ID = "-1004381594376"
ECHO_TEXT = "yeah sorry, got buried in a bug. what's up?"
YH_ID = "991"


class CaptureAdapter(ChatAdapter):
    """Records every send as (text, reply_to)."""

    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons=None, reply_keyboard=None,
             parse_mode: str = "") -> SendResult:
        self.sent.append((text, reply_to))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")

    def reply(self, message, text: str, **kwargs) -> SendResult:
        self.sent.append((text, kwargs.get("reply_to", "")))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class UserbotAdapter(CaptureAdapter):
    """The live userbot shape: its own account is the OWNER's id."""

    _me_id = int(OWNER_ID)


def _context(home: str):
    settings = load_settings(overrides={
        "home": home,
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.enabled": "false",
        "web.bot_username": "Nomorals_bot",
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)
    ws = Path(context.settings.workspace_dir)
    for marker in ("pulse_last_run.json",
                   "pulse_last_run_afternoon.json",
                   "pulse_last_run_evening.json",
                   "pulse_last_run_midnight.json"):
        (ws / marker).write_text(
            json.dumps({"ts": time.time(), "delivered_text": True}),
            encoding="utf-8")
    context.db.execute(
        "INSERT OR REPLACE INTO briefings (id, date, sections_json,"
        " generated_at) VALUES (?, ?, '[]', ?)",
        ("own-echo-reply", "2000-01-01", time.time()))
    return context


def _runtime(context, adapters):
    gateway = ChatGateway(adapters, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    runtime.brain.presence_rng = random.Random(34)
    runtime._typing_enabled = lambda chat: False
    return runtime


def _msg(platform, *, chat_id, text, incoming, message_id,
         sender_id=OWNER_ID, own=False, reply_to="",
         peer_is_bot=False, kind=ChatKind.DM):
    chat = ChatRef(platform=platform, chat_id=chat_id, kind=kind,
                   peer=chat_id)
    meta: dict = {"is_owner": True}
    if own:
        meta["own_message"] = True
        meta["from_owner"] = True
        if reply_to:
            meta["reply_to"] = reply_to
    if peer_is_bot:
        meta["peer_is_bot"] = True
    msg = ChatMessage(chat=chat, incoming=incoming, text=text,
                      sender="death", message_id=message_id,
                      reply_to=reply_to, meta=meta)
    msg.sender_id = sender_id
    return msg


def _echo(text, message_id, *, chat_id=PRECIOUS_ID, reply_to=YH_ID,
          kind=ChatKind.DM):
    """The MTProto own-echo view of the owner's own message."""
    return _msg("telegram", chat_id=chat_id, text=text,
                incoming=False, message_id=message_id, own=True,
                reply_to=reply_to, kind=kind)


@pytest.fixture
def runtime_tmp(monkeypatch):
    clear_failures()
    home_tmp = tempfile.TemporaryDirectory(prefix="nm-oe-home-",
                                           dir=_TEST_TMPDIR)
    monkeypatch.setenv("HOME", home_tmp.name)
    tmp = tempfile.TemporaryDirectory(prefix="nm-oe-", dir=_TEST_TMPDIR)
    yield tmp.name
    for t in (tmp, home_tmp):
        with contextlib.suppress(Exception):
            t.cleanup()


def _make_runtime(home):
    adapter = UserbotAdapter("telegram")
    ctx = _context(home)
    runtime = _runtime(ctx, {"telegram": adapter})
    calls = []
    orig_handle = runtime.brain.handle_message

    def _recording_handle(message):
        calls.append(message)
        return orig_handle(message)

    runtime.brain.handle_message = _recording_handle  # type: ignore[method-assign]
    return runtime, adapter, calls


def test_own_echo_dm_text_never_reaches_brain(runtime_tmp):
    runtime, adapter, calls = _make_runtime(runtime_tmp)
    runtime._process_inner(_echo(ECHO_TEXT, "1001"))
    assert calls == [], "own-echo reached the brain as a turn"
    assert adapter.sent == [], "own-echo produced a send"


def test_own_echo_group_text_never_reaches_brain(runtime_tmp):
    runtime, adapter, calls = _make_runtime(runtime_tmp)
    runtime._process_inner(
        _echo(ECHO_TEXT, "1002", chat_id=GROUP_ID, reply_to="",
              kind=ChatKind.GROUP))
    assert calls == [], "own-echo reached the brain as a turn"
    assert adapter.sent == [], "own-echo produced a send"


def test_genuine_inbound_dm_still_reaches_brain(runtime_tmp):
    runtime, adapter, calls = _make_runtime(runtime_tmp)
    runtime._process_inner(_msg(
        "telegram", chat_id=PRECIOUS_ID, text="Yh", incoming=True,
        message_id=YH_ID, sender_id=PRECIOUS_ID))
    assert len(calls) == 1, "genuine inbound DM never reached the brain"


def test_slash_echo_still_defers(runtime_tmp):
    runtime, adapter, calls = _make_runtime(runtime_tmp)
    runtime._process_inner(_echo("/play lose my mind by ti blaze",
                                 "1003"))
    assert calls == [], "slash echo reached the brain as a turn"
    assert adapter.sent == [], "slash echo produced an immediate send"
    assert runtime._peer_deferral().pending_count() == 1, (
        "slash echo did not register its deferral")


def test_ledger_still_records_echo(runtime_tmp):
    runtime, adapter, calls = _make_runtime(runtime_tmp)
    runtime._process_inner(_echo(ECHO_TEXT, "1001"))
    why = runtime.brain.owner_reply_ledger().owner_answered(
        f"telegram:{PRECIOUS_ID}", YH_ID)
    assert why, "own-echo was not recorded in the owner-reply ledger"


def test_self_chat_still_a_turn(runtime_tmp):
    runtime, adapter, calls = _make_runtime(runtime_tmp)
    # Saved Messages: _handle_inbound builds incoming=True with NO
    # own_message meta — the owner texting himself IS a turn.
    runtime._process_inner(_msg(
        "telegram", chat_id=OWNER_ID, text="remind me at 6 to call mum",
        incoming=True, message_id="2001"))
    assert len(calls) == 1, "self-chat turn never reached the brain"


def test_deliver_reply_never_generates_for_own_echo(runtime_tmp):
    runtime, adapter, calls = _make_runtime(runtime_tmp)
    outcome = runtime.brain.deliver_reply(_echo(ECHO_TEXT, "1001"))
    assert outcome.parts == [], (
        "deliver_reply generated a reply to the owner's own message")
