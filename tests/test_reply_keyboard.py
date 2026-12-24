"""Part 2c: reply_keyboard plumbing — base -> gateway -> every adapter.

* The Bot API adapter renders a persistent bottom keyboard
  (resize + one_time=False + is_persistent) with Bot API 9.4
  cell styles derived from the cell text.
* One keyboard per message, and the message's OWN inline
  buttons win (owner order 2026-12-06); a reply keyboard
  carries the live game action menu / remove verb, and the
  empty remove verb wins outright.
* Non-Telegram adapters accept the param and ignore it.
* The gateway passes it through to the adapter.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.social.chat.base import ChatRef
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.telegram import TelegramBotAdapter

KEYBOARD = [["/help", "/search"], ["/game"]]


def _bot_adapter():
    adapter = TelegramBotAdapter.__new__(TelegramBotAdapter)
    adapter.token = "test-token"
    adapter.stats = {"sent": 0, "send_errors": 0}
    adapter.chat_allow = set()
    # The __init__ state send() consults, at its real defaults: the
    # screen-stack nav-edit marker (Bot Hub ship — send() pops it on
    # every send), the origin-command freshness pair send() reads when
    # deriving inline buttons, and owner_only (default: the gated bot).
    # The weave-refusal ledger send() consults for the button weave
    # (empty at __init__).
    adapter.owner_only = False
    adapter._weave_refused = {}
    # The custom-emoji weave provider send() consults (None at
    # __init__ — no provider wired).
    adapter.custom_emoji_weave_source = None
    adapter._last_command = {}
    adapter._last_inbound_was_command = {}
    adapter._nav_edit = {}
    return adapter


class BotApiReplyKeyboardTests(unittest.TestCase):
    def test_reply_keyboard_rendered_persistent(self):
        adapter = _bot_adapter()
        seen = {}

        def fake_api(method, **params):
            seen.update(params)
            return {"message_id": 1}

        adapter._api = fake_api
        res = adapter.send(ChatRef(platform="telegram-bot", chat_id="123"),
                           "menu", reply_keyboard=KEYBOARD)
        self.assertTrue(res.ok)
        markup = seen.get("reply_markup")
        self.assertIsNotNone(markup)
        # Bot API 9.4 cell styles ride the reply keyboard too,
        # derived from each cell's action verb (design.button_style).
        self.assertEqual(markup["keyboard"],
                         [[{"text": "/help", "style": "primary"},
                           {"text": "/search", "style": "primary"}],
                          [{"text": "/game", "style": "primary"}]])
        self.assertTrue(markup["resize_keyboard"])
        self.assertFalse(markup["one_time_keyboard"])
        self.assertTrue(markup["is_persistent"])

    def test_inline_buttons_win_over_reply_keyboard(self):
        # One keyboard per message, and the message's OWN inline
        # buttons win (owner order 2026-12-06): they attach to
        # the bubble; a reply keyboard only carries the live
        # game action menu or the remove verb.
        adapter = _bot_adapter()
        seen = {}

        def fake_api(method, **params):
            seen.update(params)
            return {"message_id": 1}

        adapter._api = fake_api
        res = adapter.send(
            ChatRef(platform="telegram-bot", chat_id="123"),
            "modes & mastery\n/game <name> — start",
            buttons=[[("Join", "game join")]],
            reply_keyboard=KEYBOARD)
        self.assertTrue(res.ok)
        self.assertIn("inline_keyboard", seen["reply_markup"])
        self.assertNotIn("keyboard", seen["reply_markup"])

    def test_remove_verb_wins_over_inline_buttons(self):
        # The empty reply_keyboard is the remove verb: a removal
        # carrier carries no actions of its own, so it wins
        # outright over inline buttons.
        adapter = _bot_adapter()
        seen = {}

        def fake_api(method, **params):
            seen.update(params)
            return {"message_id": 1}

        adapter._api = fake_api
        res = adapter.send(
            ChatRef(platform="telegram-bot", chat_id="123"),
            "menu closed",
            buttons=[[("Join", "game join")]],
            reply_keyboard=[])
        self.assertTrue(res.ok)
        self.assertEqual(seen["reply_markup"],
                         {"remove_keyboard": True})

    def test_no_keyboard_when_none_passed(self):
        adapter = _bot_adapter()
        seen = {}

        def fake_api(method, **params):
            seen.update(params)
            return {"message_id": 1}

        adapter._api = fake_api
        adapter.send(ChatRef(platform="telegram-bot", chat_id="123"),
                     "plain text")
        self.assertNotIn("reply_markup", seen)


class GatewayPassthroughTests(unittest.TestCase):
    def test_gateway_forwards_reply_keyboard(self):
        # The gateway forwards a reply keyboard only to platforms whose
        # limits descriptor supports buttons — a platform declares that
        # in its limits row (register_limits is how a platform lands).
        # Register the fake platform as button-capable, the way a real
        # button platform's row reads.
        from nomorals.social.chat.platform_limits import (
            PlatformLimits,
            register_limits,
        )
        register_limits(PlatformLimits(
            platform="fake-kb", max_text=2000, max_caption=1024,
            max_file_mb=0, supports_buttons=True, supports_html=False,
            supports_media_edit=False, rate_per_hour=0, cost_model="free"))
        gw = ChatGateway.__new__(ChatGateway)
        gw.dry_run = False
        # The __init__ defaults send() consults: durable-outbox routing
        # OFF with no outbox (sends go direct) and the default (None)
        # retry policy _send_one_chunk hands to send_with_retry.
        gw.durable_outbox = False
        gw.outbox = None
        gw.retry_policy = None
        # Outbox-lane state send() consults (wave-15 lanes), at
        # its __init__ defaults.
        import threading as _threading
        gw._outbox_lane_workers = None
        gw._outbox_lane_lock = _threading.Lock()
        gw._outbox_lane_local = _threading.local()
        gw._outbox_executor = None
        gw._outbox_seen = {}
        gw._outbox_seen_order = []
        gw._outbox_lane_stats = {"submitted": 0, "sent": 0,
                                 "deduped": 0, "retries": 0,
                                 "fallbacks": 0, "failed": 0}
        gw._adapters = {}
        # Observer state send() consults after a verdict (wave-15+),
        # at its __init__ defaults.
        gw._inbound_observers = []
        gw._outbound_observers = []
        gw._observers_lock = _threading.Lock()
        captured = {}

        class _FakeAdapter:
            name = "fake-kb"

            def send(self, chat, text, *, reply_to="",
                     buttons=None, reply_keyboard=None, parse_mode=""):
                captured["reply_keyboard"] = reply_keyboard
                from nomorals.social.chat.base import SendResult
                return SendResult(ok=True, platform="fake-kb")

        gw._adapters["fake-kb"] = _FakeAdapter()
        # _adapter_for + touch + lock helpers: stub the minimal surface.
        gw._adapter_for = lambda platform: _FakeAdapter()
        gw.touch = lambda chat: None
        import threading
        gw._locks = {}
        gw._lock_for = lambda chat: threading.Lock()
        gw._bump = lambda *a, **k: None
        gw.send("fake-kb", ChatRef(platform="fake-kb", chat_id="1"), "hi",
                reply_keyboard=KEYBOARD)
        self.assertEqual(captured["reply_keyboard"], KEYBOARD)
