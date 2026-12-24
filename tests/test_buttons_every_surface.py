"""Buttons on every surface (owner live report 2026-12-08: the
userbot still has no buttons, WhatsApp has none either; owner rule
2026-12-07: buttons everywhere, no surface without them, dynamic
and content-correlated).

Trace on base 4f0beb81 (measured, not guessed):

* Derivation covered ~53 of 721 commands: ``personal_buttons_for``
  (36 table kinds + bespoke branches) and the adaptive kind strips
  left 668 commands buttonless on a plain reply — on the userbot
  and WhatsApp exactly as on the personal bot.
* The gateway STRIPPED authored buttons for platforms whose
  descriptor says ``supports_buttons=False`` (telegram userbot,
  sms, web, local) instead of degrading them: a drafts board's
  per-item Approve/Discard (ids no derivation can reproduce) was
  silently lost on the userbot.
* Discord rendered authored buttons but never derived any, and
  its send declared no origin/kind seam for the gateway to thread.
* SMS/web/local dropped authored buttons outright.

The fix pinned here: one shared content derivation
(``content_buttons_for`` — commands the reply itself names, the
origin command's bare-runnable usage verbs, its related commands,
Home) as the final rung on every owner surface; the gateway
forwards authored buttons to any adapter that declares them and
each adapter renders its own honest form (native keyboard, view,
interactive/list, or tappable action lines). Plain chat with no
origin and no named command still ships plain — no filler.
"""

from __future__ import annotations

import asyncio
import io
import unittest
from types import SimpleNamespace

from nomorals.social.chat import ChatKind, ChatRef


def _flat(kb):
    return [data for row in (kb or []) for _label, data in row]


class ContentButtonsTest(unittest.TestCase):
    def test_every_command_origin_earns_a_strip(self):
        from nomorals.social.chat.content_buttons import content_buttons_for
        from nomorals.social.chat.control import CONTROL_COMMANDS

        missing = [c for c in CONTROL_COMMANDS
                   if not content_buttons_for(
                       "done — here is the result", f"/{c}")]
        self.assertEqual(missing, [])

    def test_strip_is_the_commands_own_next_actions(self):
        from nomorals.social.chat.content_buttons import content_buttons_for

        kb = content_buttons_for("2 monitors watching", "/monitor list")
        datas = _flat(kb)
        # monitor's bare-runnable usage verbs + related + Home;
        # verbs needing an argument (add <target>) never ride.
        self.assertIn("monitor list", datas)
        self.assertIn("schedule", datas)
        self.assertIn("menu", datas)
        self.assertNotIn("monitor add", datas)

    def test_mentioned_commands_win_with_exact_args(self):
        from nomorals.social.chat.content_buttons import content_buttons_for

        text = ("Draft 3 is ready.\n"
                "Post it — `/drafts post 3`\n"
                "Or discard — `/drafts discard 3`")
        datas = _flat(content_buttons_for(text, "/drafts"))
        self.assertIn("drafts post 3", datas)
        self.assertIn("drafts discard 3", datas)

    def test_placeholder_mentions_never_ride(self):
        from nomorals.social.chat.content_buttons import content_buttons_for

        text = "usage: `/monitor add <target>` then `/monitor list`"
        datas = _flat(content_buttons_for(text, ""))
        self.assertIn("monitor list", datas)
        self.assertFalse(any("<" in d for d in datas))

    def test_plain_chat_stays_plain(self):
        from nomorals.social.chat.content_buttons import content_buttons_for

        self.assertIsNone(content_buttons_for(
            "morning — slept well, coffee first", ""))
        self.assertIsNone(content_buttons_for("", ""))

    def test_unknown_origin_without_mentions_is_none(self):
        from nomorals.social.chat.content_buttons import content_buttons_for

        self.assertIsNone(content_buttons_for(
            "result", "/notacommand"))


class _FakeClient:
    def __init__(self):
        self.sends = []

    async def send_message(self, entity, body, **kwargs):
        self.sends.append({"body": body, "kwargs": kwargs})
        return SimpleNamespace(id=99)


def _userbot():
    from nomorals.social.chat.telegram import TelegramAdapter

    ub = TelegramAdapter(api_id=12345, api_hash="x" * 32,
                         session_path="/tmp/nope.session")
    client = _FakeClient()
    ub._client = client
    ub._resolve = lambda chat: _awaitable(chat.chat_id)
    ub._input_entity_cache = {}
    ub._run_on_loop = lambda coro, timeout=60.0: asyncio.run(coro)
    return ub, client


async def _awaitable(value):
    return value


class GatewayAuthoredButtonsTest(unittest.TestCase):
    def test_authored_per_item_buttons_reach_userbot_as_lines(self):
        """The drafts shape: authored Approve/Discard with ids the
        derivation cannot reproduce must survive the gateway."""
        from nomorals.social.chat.gateway import ChatGateway

        ub, client = _userbot()
        gateway = ChatGateway({"telegram": ub})
        chat = ChatRef(platform="telegram", chat_id="5478650254",
                       kind=ChatKind.DM)
        out = gateway.send(
            "telegram", chat, "Draft 3 — morning post",
            buttons=[[("✅ Approve", "drafts post 3"),
                      ("🗑 Discard", "drafts discard 3")],
                     [("🏠 Home", "menu")]])
        self.assertTrue(out.ok)
        body = client.sends[0]["body"]
        self.assertIn("`/drafts post 3`", body)
        self.assertIn("`/drafts discard 3`", body)
        self.assertNotIn("buttons", client.sends[0]["kwargs"])

    def test_userbot_plain_command_reply_carries_actions(self):
        ub, client = _userbot()
        chat = ChatRef(platform="telegram", chat_id="5478650254",
                       kind=ChatKind.DM)
        out = ub.send(chat, "2 monitors watching",
                      origin_command="/monitor list")
        self.assertTrue(out.ok)
        self.assertIn("── actions ──", client.sends[0]["body"])
        self.assertIn("`/schedule`", client.sends[0]["body"])


class WhatsAppDerivationTest(unittest.TestCase):
    def test_whatsapp_plain_command_reply_derives(self):
        from nomorals.social.chat.whatsapp import WhatsAppAdapter

        adapter = WhatsAppAdapter.__new__(WhatsAppAdapter)
        adapter._last_command = {}
        adapter._last_inbound_was_command = {}
        chat = ChatRef(platform="whatsapp", chat_id="2348000000000",
                       kind=ChatKind.DM)
        kb = adapter._derive_buttons(
            chat, "2 monitors watching",
            origin_command="/monitor list")
        self.assertIn("schedule", _flat(kb))


class DiscordDerivationTest(unittest.TestCase):
    def test_discord_send_declares_origin_and_derives(self):
        import inspect

        from nomorals.social.chat.discord import DiscordAdapter

        params = inspect.signature(DiscordAdapter.send).parameters
        self.assertIn("origin_command", params)
        self.assertIn("output_kind", params)
        adapter = DiscordAdapter.__new__(DiscordAdapter)
        adapter._last_command = {}
        adapter._last_inbound_was_command = {}
        chat = ChatRef(platform="discord", chat_id="123",
                       kind=ChatKind.DM)
        kb = adapter._derive_buttons(
            chat, "here is that anime",
            origin_command="/anime")
        self.assertIn("manga", _flat(kb))
        # Public surface: an owner command earns nothing here —
        # its verbs/related never leak onto a public reply.
        self.assertIsNone(adapter._derive_buttons(
            chat, "2 monitors watching",
            origin_command="/monitor list"))


class DegradeSurfacesTest(unittest.TestCase):
    def test_web_and_local_render_authored_as_numbered(self):
        from nomorals.social.chat.local import LocalAdapter
        from nomorals.social.chat.web import WebAdapter

        buttons = [[("✅ Approve", "drafts post 3")]]
        web = WebAdapter.__new__(WebAdapter)
        import threading
        web._lock = threading.Lock()
        web._parts = {}
        web._last_send = {}
        web.stats = {"sent": 0, "send_errors": 0}
        web.name = "web"
        chat = ChatRef(platform="web", chat_id="c1", kind=ChatKind.DM)
        web.send(chat, "Draft 3", buttons=buttons)
        # Wave 64: numbered action, never copyable command text;
        # replying "1" resolves to the command exactly once.
        self.assertIn("1. ✅ Approve", web._parts[chat.key][0])
        self.assertNotIn("/drafts post 3", web._parts[chat.key][0])
        from nomorals.social.chat.numbered_actions import (
            resolve_numbered)
        self.assertEqual(resolve_numbered(chat.key, "1"),
                         "/drafts post 3")

        out = io.StringIO()
        local = LocalAdapter.__new__(LocalAdapter)
        local.mood_label_provider = None
        local._out = out
        local.stats = {"sent": 0, "send_errors": 0}
        local.name = "local"
        local.send(chat, "Draft 3", buttons=buttons)
        self.assertIn("1. ✅ Approve", out.getvalue())
        self.assertNotIn("/drafts post 3", out.getvalue())

    def test_sms_renders_authored_as_numbered(self):
        from nomorals.social.chat.sms import SMSAdapter

        sent = []
        adapter = SMSAdapter.__new__(SMSAdapter)
        adapter._twilio = SimpleNamespace(
            send_sms=lambda to, body, from_number="", confirmed=False:
                sent.append(body) or {"sid": "SM1"})
        adapter.from_number = "+10000000000"
        adapter.stats = {"sent": 0, "send_errors": 0}
        adapter.name = "sms"
        chat = ChatRef(platform="sms", chat_id="+2348000000000",
                       kind=ChatKind.DM)
        out = adapter.send(
            chat, "Draft 3",
            buttons=[[("✅ Approve", "drafts post 3")]])
        self.assertTrue(out.ok)
        # Wave 64: numbered, not copyable.
        self.assertIn("1. ✅ Approve", "".join(sent))
        self.assertNotIn("/drafts post 3", "".join(sent))


if __name__ == "__main__":
    unittest.main()
