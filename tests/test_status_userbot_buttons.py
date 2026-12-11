"""The /status card gets buttons; the userbot gets buttons too (owner report
2026-12-07 ~04:53 MST): a /status reply in the private bot DM renders the
full DEVON — STATUS card with NO buttons under it, and the userbot's replies
carry none either.

The trace (see ../devon-status-userbot-buttons-verify/WORKLOG.md):
* Part 1 — the builder works (personal_buttons_for("/status", card) returns
  the strip) and the fresh-send path derives it, but EVERY edit path
  suppresses derivation: _send_control_reply passes ``btn_rows or []`` to
  _edit_command_progress / _try_session_edit / _send_reply_media_head, and
  TelegramBotAdapter.edit_message treats a non-None ``buttons`` (including
  ``[]``) as explicit. Any control reply that lands as an edit — a slow
  command whose working message posted, a live-session render, a tap answer
  — arrives with no adapter-derived buttons. The live card fits the edit
  shape (one message, no working message beside it).
* Part 2 — the userbot's transport CAN carry inline buttons (_send_async +
  _inline_markup, taps route via _handle_callback_query), but
  TelegramAdapter.send never derives: buttons=None -> plain. It has no
  origin tracking at all, and its edit leaves the keyboard untouched.
* Part 2b (2026-12-10) — the "transport CAN carry" premise was false
  at rendering: inline keyboards are BOT-ONLY. Telegram accepts the
  markup from a user account and official clients silently show
  nothing (verified against Telethon 1.46), so the userbot's strip
  now rides the message as tappable command lines (``label —
  /command``), never a ``buttons`` kwarg. The Part 2 tests below pin
  THAT: no markup on the wire, the actions as text lines. The
  Telethon verification note in the old paragraph (CallbackQuery.build
  matches UpdateBotCallbackQuery with no account-type check) is still
  true of the library — the server simply never delivers taps to a
  user account, which is why the handler is dead code live.
* Telethon verification (wheel 1.46.0, read from source): CallbackQuery.build
  matches UpdateBotCallbackQuery with no account-type check; answer() uses
  SetBotCallbackAnswerRequest. The library path is account-agnostic; server
  delivery to a user account is proven only live.

Failing-first: on base aed47075 the edit-path tests fail (buttons=[] / no
origin threaded) and the userbot tests fail (buttons=None, no derivation).
On base c6ad5fb the userbot Part 2 tests below fail the other way: the
send carries a real inline matrix (``buttons`` non-None) and no action
lines — the matrix clients never render.
"""
from __future__ import annotations

import asyncio
import os
import random
import tempfile
import unittest
from types import SimpleNamespace
from typing import Any

from nomorals.agents.context import build_context
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.social.chat.base import (
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.control import parse_control
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.telegram import TelegramAdapter, TelegramBotAdapter
from nomorals.social.chat.tgbot_buttons import actionable

OWNER_TG_ID = "5478650254"
DM_CHAT_ID = "8101548727"

#: The live card's shape (owner screenshot 2026-12-07): the failures block
#: is what earns the All-errors button — the strip must reflect it.
STATUS_CARD = (
    "⚙️ DEVON — STATUS\n\nSTATE\nmood: calm (affection 57, energy 53, "
    "frustration 17)\nmodel: no model is answering — groq is down (rate "
    "limited)\n\nTRAFFIC\nmessages: 331\nreplies: 2\nerrors: 0\ncommands: 1\n\n"
    "⚠️ partner failures (931 total, showing 5 newest):\n• 12-07 11:50 "
    "runtime.PartnerRuntime._send_reply:braingate ×11: personal replies "
    "held — brain degraded\n\nPowered by peacethefirst"
)

SEARCH_TEXT = "search results for cats — 3 hits"


def _flat(kb: Any) -> list[str]:
    """Callback payloads in a keyboard — tuple pairs or Bot API dicts.

    The bot adapter HMAC-signs callback data (``data|<16 hex>``);
    the signature is stripped so assertions read the payload the
    button was authored with."""
    import re as _re

    out: list[str] = []
    for row in (kb or []):
        for item in row:
            if isinstance(item, dict):
                data = item.get("callback_data")
            else:
                _label, data = item
            if data:
                data = _re.sub(r"\|[0-9a-f]{16}$", "", str(data))
                out.append(data)
    return out


def _context(home: str):
    settings = load_settings(overrides={
        "home": home,
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.enabled": "false",
    })
    return build_context(settings, with_executor=False, with_tools=False)


def _runtime(context, adapters):
    gateway = ChatGateway(adapters, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    runtime.brain.presence_rng = random.Random(34)
    runtime._typing_enabled = lambda chat: False
    runtime._owner_sender_ids = (OWNER_TG_ID,)
    return runtime


def _dm_msg(text: str, platform: str = "telegram-personal",
            message_id: str = "100") -> ChatMessage:
    chat = ChatRef(platform=platform, chat_id=DM_CHAT_ID, kind=ChatKind.DM)
    msg = ChatMessage(chat=chat, incoming=True, text=text,
                      sender="death", message_id=message_id,
                      meta={"is_owner": True})
    msg.sender_id = OWNER_TG_ID
    return msg


class _RecordingBot:
    """A fake personal-bot adapter recording every edit verb's kwargs."""

    def __init__(self, name: str = "telegram-personal") -> None:
        self.name = name
        self.sent: list = []
        self.edits: list = []
        self.queued: list = []

    def send(self, chat, text, *, reply_to="", buttons=None,
             reply_keyboard=None, parse_mode="", fresh=False,
             output_kind=None, output_meta=None,
             mentions=None) -> SendResult:
        self.sent.append((text, buttons))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")

    def queue_live_edit(self, chat, message_id, text, **kwargs) -> bool:
        self.queued.append({"chat": chat, "message_id": message_id,
                            "text": text, **kwargs})
        return True

    def edit_message(self, chat, message_id, text, *,
                     buttons=None, parse_mode="",
                     origin_command="") -> dict:
        self.edits.append({"chat": chat, "message_id": message_id,
                           "text": text, "buttons": buttons,
                           "parse_mode": parse_mode,
                           "origin_command": origin_command})
        return {"ok": True}


# ── Part 1: the funnel's edit paths ──────────────────────────────────────


class TestFunnelEdit(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-statusbtn-")
        self.ctx = _context(self.tmp.name)
        self.bot = _RecordingBot()
        self.runtime = _runtime(self.ctx, {"telegram-personal": self.bot})
        self.msg = _dm_msg("/status")
        self.chat_key = self.msg.chat.key

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _arm_posted_working_message(self) -> dict:
        cmd = parse_control("/status")
        assert cmd is not None
        state = self.runtime._begin_command_progress(
            self.msg, self.chat_key, cmd)
        assert state is not None
        # The timer would post the ⏳ at 2.0s; the turn is answered
        # well inside that, so simulate the posted working message
        # directly instead of sleeping for it.
        state["message_id"] = "777"
        return state

    def test_working_message_edit_carries_status_strip(self) -> None:
        """The live defect: a /status reply that lands as a working-
        message edit carries NO buttons on base (the funnel passes
        buttons=[] and no origin). After the fix the edit carries the
        derived strip (buttons=None + origin_command=/status)."""
        state = self._arm_posted_working_message()
        try:
            self.runtime._send_control_reply(
                self.msg, STATUS_CARD, command_kind="status")
        finally:
            timer = state.get("timer")
            if timer is not None:
                timer.cancel()
        assert self.bot.queued, "expected the working-message edit"
        edit = self.bot.queued[0]
        assert edit.get("buttons") is None, (
            f"edit must derive buttons, got {edit.get('buttons')!r}")
        assert edit.get("origin_command") == "/status", (
            f"edit must carry the origin, got "
            f"{edit.get('origin_command')!r}")

    def test_session_edit_carries_status_strip(self) -> None:
        """A live-session render with no authored buttons derives the
        strip on edit, the way the fresh send does."""
        self.runtime._live_session_registry().record(
            self.chat_key, "status", "555")
        reply = actionable(STATUS_CARD, [], session="status",
                           session_edit=True)
        self.runtime._send_control_reply(
            self.msg, reply, command_kind="status")
        assert self.bot.edits, "expected the session edit"
        edit = self.bot.edits[0]
        assert edit.get("buttons") is None, (
            f"edit must derive buttons, got {edit.get('buttons')!r}")
        assert edit.get("origin_command") == "/status", (
            f"edit must carry the origin, got "
            f"{edit.get('origin_command')!r}")


# ── Part 1: the real bot adapter's edit verb ─────────────────────────────


def _real_bot(*, owner_only: bool, name: str) -> TelegramBotAdapter:
    tmp = tempfile.mkdtemp(prefix="nm-statusbtn-bot-")
    adapter = TelegramBotAdapter(
        token="x",
        adapter_name=name,
        owner_only=owner_only,
        lock_path=os.path.join(tmp, "bot.lock"),
        media_dir=os.path.join(tmp, "media"),
    )
    calls: list = []
    adapter._api_calls = calls  # type: ignore[attr-defined]

    def fake_api(method: str, **params: Any) -> dict:
        calls.append((method, params))
        return {"ok": True, "result": {"message_id": 777}}

    adapter._api = fake_api  # type: ignore[method-assign]
    return adapter


def _markup_for(adapter: TelegramBotAdapter, method: str = "editMessageText"
                ) -> dict | None:
    for m, params in adapter._api_calls:  # type: ignore[attr-defined]
        if m == method:
            return params.get("reply_markup")
    return None


class TestBotAdapterEdit(unittest.TestCase):
    def test_personal_edit_derives_status_strip(self) -> None:
        """Guard: the adapter already derives when buttons is None and
        the origin is given — the funnel just never passes them."""
        adapter = _real_bot(owner_only=True, name="telegram-personal")
        chat = ChatRef(platform="telegram-personal", chat_id=DM_CHAT_ID,
                       kind=ChatKind.DM)
        out = adapter.edit_message(chat, "777", STATUS_CARD, buttons=None,
                                   origin_command="/status")
        assert out is not None
        markup = _markup_for(adapter)
        assert markup is not None, "expected a keyboard on the edit"
        flat = _flat(markup.get("inline_keyboard"))
        assert "power status" in flat
        assert "providers" in flat
        assert "status errors" in flat

    def test_gated_edit_derives_public_strip(self) -> None:
        """The gated bot's edits miss the rich keyboards its sends
        attach (edit_message derives adaptive-only, never
        _public_rich_buttons). A search result edited in place must
        earn its deepen/save/re-run strip."""
        adapter = _real_bot(owner_only=False, name="telegram-bot")
        chat = ChatRef(platform="telegram-bot", chat_id=DM_CHAT_ID,
                       kind=ChatKind.DM)
        out = adapter.edit_message(chat, "777", SEARCH_TEXT, buttons=None,
                                   origin_command="/search cats")
        assert out is not None
        markup = _markup_for(adapter)
        assert markup is not None, "expected a keyboard on the edit"
        flat = _flat(markup.get("inline_keyboard"))
        assert "search cats" in flat
        assert "searchdeep cats" in flat

    def test_authored_buttons_win_on_edit(self) -> None:
        """Guard: explicit buttons still win over derivation on edit."""
        adapter = _real_bot(owner_only=True, name="telegram-personal")
        chat = ChatRef(platform="telegram-personal", chat_id=DM_CHAT_ID,
                       kind=ChatKind.DM)
        authored = [[("📊 Providers", "providers")]]
        out = adapter.edit_message(chat, "777", STATUS_CARD,
                                   buttons=authored,
                                   origin_command="/status")
        assert out is not None
        markup = _markup_for(adapter)
        assert markup is not None
        assert _flat(markup.get("inline_keyboard")) == ["providers"]

    def test_queued_final_render_derives(self) -> None:
        """The live-edit queue's final render threads the origin to
        the edit verb, so a queued render carries the strip too."""
        adapter = _real_bot(owner_only=True, name="telegram-personal")
        chat = ChatRef(platform="telegram-personal", chat_id=DM_CHAT_ID,
                       kind=ChatKind.DM)
        ok = adapter.queue_live_edit(chat, "777", STATUS_CARD, buttons=None,
                                     parse_mode="HTML",
                                     origin_command="/status")
        assert ok
        assert adapter._live_edit.flush(timeout=5.0)
        markup = _markup_for(adapter)
        assert markup is not None, "expected a keyboard on the edit"
        flat = _flat(markup.get("inline_keyboard"))
        assert "power status" in flat
        assert "status errors" in flat


# ── Part 2: the userbot ──────────────────────────────────────────────────


class _FakeCallbackEvent:
    def __init__(self, data: bytes, chat_id: str = DM_CHAT_ID,
                 sender_id: str = OWNER_TG_ID) -> None:
        self.data = data
        self.chat_id = chat_id
        self.sender_id = sender_id
        self.message_id = 7

    async def answer(self) -> None:
        return None

    async def get_chat(self) -> None:
        return None

    async def get_sender(self) -> None:
        return None


def _stub_userbot(adapter: TelegramAdapter) -> list:
    """Drive the userbot's send/edit offline: a stub client + a
    run_on_loop that drives coroutines + a recording _send_async.

    The driver runs the coroutine on a worker thread: a tap test
    drives _handle_callback_query under asyncio.run, so a plain
    asyncio.run here would nest inside the running loop and raise
    (the send would then fail silently inside send()'s except).
    The fake coroutine only records kwargs, so a thread is safe."""
    import threading

    recorded: list = []
    adapter._client = object()

    def _drive(coro: Any, timeout: float = 60.0) -> Any:
        box: dict = {}

        def _go() -> None:
            try:
                box["out"] = asyncio.run(coro)
            except Exception as exc:  # noqa: BLE001
                box["err"] = exc

        t = threading.Thread(target=_go, daemon=True)
        t.start()
        t.join(timeout=timeout)
        if "err" in box:
            raise box["err"]
        return box.get("out")

    adapter._run_on_loop = _drive  # type: ignore[method-assign]

    async def fake_send_async(client: Any, chat: Any, text: str,
                              reply_to: str, parse_mode: str = "",
                              reply_keyboard: Any = None,
                              buttons: Any = None,
                              schedule: Any = None) -> Any:
        recorded.append({"chat": chat, "text": text,
                         "buttons": buttons,
                         "reply_keyboard": reply_keyboard})
        return SimpleNamespace(id=99, views=None)

    adapter._send_async = fake_send_async  # type: ignore[method-assign]
    return recorded


class TestUserbotSend(unittest.TestCase):
    def test_userbot_send_derives_status_strip(self) -> None:
        """The userbot's send never derives on base (buttons=None ->
        plain). After the fix it attaches the same strip the bot
        would for the same origin — as tappable command lines in
        the text, never an inline matrix (a user account cannot
        render one)."""
        adapter = TelegramAdapter(api_id=123, api_hash="x",
                                  session_path=":memory:")
        recorded = _stub_userbot(adapter)
        # The origin the inbound intake records for a /status turn.
        adapter._last_command = {DM_CHAT_ID: "/status"}  # type: ignore[attr-defined]
        adapter._last_inbound_was_command = {DM_CHAT_ID: True}  # type: ignore[attr-defined]
        chat = ChatRef(platform="telegram", chat_id=DM_CHAT_ID,
                       kind=ChatKind.DM)
        out = adapter.send(chat, STATUS_CARD)
        assert out.ok
        assert recorded, "expected a send"
        assert recorded[0]["buttons"] is None, (
            "userbot send carried an inline matrix clients never render")
        text = recorded[0]["text"]
        assert "/power status" in text
        assert "/providers" in text
        assert "/status errors" in text
        assert "── actions ──" in text

    def test_userbot_edit_derives_status_strip(self) -> None:
        """The userbot's edit leaves the keyboard untouched on base
        (buttons falsy -> no markup kwarg). After the fix a None
        edit derives the strip from the tracked origin — the same
        origin its send uses — as action lines on the edited text,
        so the edit never silently drops the actions."""
        adapter = TelegramAdapter(api_id=123, api_hash="x",
                                  session_path=":memory:")
        adapter._last_command = {DM_CHAT_ID: "/status"}  # type: ignore[attr-defined]
        adapter._last_inbound_was_command = {DM_CHAT_ID: True}  # type: ignore[attr-defined]
        recorded: list = []

        async def fake_edit_coro(chat: Any, message_id: str, text: str,
                                 buttons: Any = None,
                                 parse_mode: str = "") -> None:
            recorded.append({"text": text, "buttons": buttons})

        adapter._edit_coro = fake_edit_coro  # type: ignore[method-assign]
        adapter._admin = (  # type: ignore[method-assign]
            lambda coro, *a: asyncio.run(coro) or {"ok": True})
        chat = ChatRef(platform="telegram", chat_id=DM_CHAT_ID,
                       kind=ChatKind.DM)
        out = adapter.edit_message(chat, "777", STATUS_CARD, buttons=None)
        assert out.get("ok")
        assert recorded, "expected the edit"
        assert recorded[0]["buttons"] is None, (
            "userbot edit carried an inline matrix clients never render")
        text = recorded[0]["text"]
        assert "/power status" in text
        assert "/providers" in text


class TestUserbotTap(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-statusbtn-ub-")
        self.ctx = _context(self.tmp.name)
        self.adapter = TelegramAdapter(api_id=123, api_hash="x",
                                       session_path=":memory:")
        self.recorded = _stub_userbot(self.adapter)
        self.runtime = _runtime(self.ctx, {"telegram": self.adapter})
        self.received: list = []

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_tap_sets_origin_and_answer_carries_buttons(self) -> None:
        """A tap on a userbot button routes as the command AND records
        The tap handler does what _process_inner does with a
        returned control reply (runtime.py:9026-9071):
        handle_control returns the reply string, the funnel
        sends it. On base the command routes but no origin is
        recorded, so the answer goes out plain."""
        def handler(msg: Any) -> None:
            self.received.append(msg)
            reply = self.runtime.handle_control(
                msg.text, msg.chat.key, message=msg)
            if reply:
                self.runtime._send_control_reply(
                    msg, reply, command_kind="status")

        event = _FakeCallbackEvent(b"status")
        asyncio.run(self.adapter._handle_callback_query(event, handler))
        assert len(self.received) == 1
        assert self.received[0].text == "/status"
        assert getattr(self.adapter, "_last_command", {}).get(
            DM_CHAT_ID) == "/status"
        assert self.recorded, "expected the tap's answer send"
        # The tap's answer carries the strip as action lines, never
        # an inline matrix (a user account cannot render one).
        assert self.recorded[0]["buttons"] is None, (
            "userbot send carried an inline matrix clients never render")
        text = self.recorded[0]["text"]
        assert "/power status" in text
        assert "/providers" in text
