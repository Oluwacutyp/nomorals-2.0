"""Telegram userbot buttons degrade to text action lines (owner live
report 2026-12-10: the userbot shows NO buttons under any push or
reply, while the bot does).

Root cause (verified against Telethon 1.46, read-only): the
in-process path is correct — a push reaches TelegramAdapter.send()
with buttons and builds a valid ReplyInlineMarkup. The break is
Telegram itself: inline keyboards are BOT-ONLY. The userbot is a
regular user account (api_id/api_hash + phone session); Telegram
accepts the markup and official clients silently don't render it.
No error anywhere. The same restriction covers reply keyboards, so
swapping inline -> reply keyboard would NOT fix it, and the
CallbackQuery handler is dead code live for the same reason.

The fix, pinned here (failing-first: on base c6ad5fb the userbot
sends carry a ``buttons`` kwarg with a real inline matrix and no
action lines, the gateway forwards the matrix to platform
"telegram", and the Notifier drops output_kind/output_meta):

* the userbot adapter derives the same contextual buttons and
  appends them as tappable command lines (``label — /command``,
  the WhatsApp text-fallback shape) — never an inline matrix;
* ``for_platform("telegram").supports_buttons`` is False (no
  native keyboard renders), so the adapter renders authored and
  derived buttons as action lines — the gateway forwards them
  instead of stripping (2026-12-12: the strip lost authored
  per-item actions);
* the Notifier threads output_kind/output_meta through
  gateway.send, so a push that loses its explicit buttons still
  derives a fallback (keyboard on the bot, action lines here).

The bot adapter is untouched: the same input still earns a real
inline keyboard there.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import types
import unittest
from types import SimpleNamespace

from nomorals.social.chat import ChatKind, ChatRef
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.telegram import TelegramAdapter, TelegramBotAdapter

UB_CHAT_ID = "5478650254"
MISSION_ID = "01K9X8ZQWERTYUIOPASDFGHJKL"


class _StubButton:
    def __init__(self, kind, text, data, style=None):
        self.kind, self.text, self.data, self.style = (
            kind, text, data, style)

    def __repr__(self):  # pragma: no cover - debugging aid
        return (f"Button.{self.kind}({self.text!r}, {self.data!r}, "
                f"{self.style!r})")


class _StubButtonFactory:
    @staticmethod
    def inline(text, data, style=None):
        return _StubButton("inline", text, data, style)

    @staticmethod
    def url(text, url):
        return _StubButton("url", text, url)


def _install_telethon_stub():
    mod = types.ModuleType("telethon")
    mod.Button = _StubButtonFactory
    sys.modules["telethon"] = mod
    return mod


async def _awaitable(value):
    return value


class _FakeTelethonMessage:
    def __init__(self, mid):
        self.id = mid


class _FakeClient:
    """Records exactly what the userbot adapter puts on the wire."""

    def __init__(self):
        self.sends: list = []
        self.edits: list = []
        self.files: list = []

    async def send_message(self, entity, body, **kwargs):
        self.sends.append({"entity": entity, "body": body,
                           "kwargs": kwargs})
        return _FakeTelethonMessage(4242)

    async def edit_message(self, entity, mid, text, **kwargs):
        self.edits.append({"entity": entity, "mid": mid, "text": text,
                           "kwargs": kwargs})

    async def send_file(self, entity, path, caption=None, **kwargs):
        self.files.append({"entity": entity, "path": path,
                           "caption": caption, "kwargs": kwargs})
        return _FakeTelethonMessage(4243)


def _userbot(adapter_kwargs=None):
    """A real userbot adapter driving a fake Telethon client."""
    ub = TelegramAdapter(api_id=12345, api_hash="x" * 32,
                         session_path="/tmp/nope.session")
    client = _FakeClient()
    ub._client = client
    ub._resolve = lambda chat: _awaitable(chat.chat_id)
    ub._input_entity_cache = {}
    ub._run_on_loop = lambda coro, timeout=60.0: asyncio.run(coro)
    ub._admin = lambda coro, what, timeout=30.0: (
        asyncio.run(coro) or {"ok": True})
    return ub, client


class UserbotButtonsLiveTests(unittest.TestCase):
    def setUp(self):
        self._saved_telethon = sys.modules.get("telethon")
        _install_telethon_stub()

    def tearDown(self):
        if self._saved_telethon is None:
            sys.modules.pop("telethon", None)
        else:
            sys.modules["telethon"] = self._saved_telethon

    # ── end to end: Notifier push to a bare owner id ─────────────────

    def test_price_alert_push_to_bare_owner_id_has_no_inline_matrix(self):
        """A price-alert push to a bare owner id: no attempt targets
        platform "telegram" with an inline button matrix; the
        userbot-bound message carries the actions as text lines and
        send_message is called WITHOUT a buttons kwarg. On base
        the same push carries a real inline matrix the clients
        never render."""
        from nomorals.agents.notifier import Notifier

        ub, client = _userbot()
        gateway = ChatGateway({"telegram": ub})
        partner = SimpleNamespace(owner_chats=UB_CHAT_ID)
        ctx = SimpleNamespace(
            settings=SimpleNamespace(partner=partner), db=None)
        n = Notifier(ctx, gateway=gateway)
        out = n._deliver("price_alert", "🔔 BTC above 90,000",
                         "BTC is now 91,000.50")
        self.assertTrue(out.attempts)
        sent = [a for a in out.attempts if a.get("state") == "sent"]
        self.assertEqual(len(sent), 1, f"attempts: {out.attempts!r}")
        self.assertEqual(sent[0]["platform"], "telegram")
        self.assertEqual(len(client.sends), 1)
        wire = client.sends[0]
        self.assertNotIn("buttons", wire["kwargs"],
                         "userbot send_message carried an inline matrix")
        body = wire["body"]
        self.assertIn("/finance quote BTC", body)
        self.assertIn("/finance signal BTC", body)
        self.assertIn("/menu", body)
        self.assertIn("── actions ──", body)
        self.assertIn("BTC is now 91,000.50", body)

    # ── Notifier -> gateway contract ─────────────────────────────────

    def test_deliver_threads_output_kind_and_meta_to_gateway(self):
        """_deliver("mission", ..., output_kind="mission",
        output_meta={...}) calls gateway.send with
        output_kind="mission", output_meta={...}. On base the send
        passes only buttons=, so a push that loses its explicit
        buttons ships plain instead of deriving a fallback."""
        from nomorals.agents.notifier import Notifier

        sent = []

        class _GW:
            def status(self):
                return {"telegram": {"running_in_session": True}}

            def send(self, platform, chat, text, **kwargs):
                sent.append({"platform": platform, "text": text,
                             **kwargs})
                return SimpleNamespace(ok=True, message_id="m1")

        partner = SimpleNamespace(owner_chats="telegram:123")
        ctx = SimpleNamespace(
            settings=SimpleNamespace(partner=partner), db=None)
        n = Notifier(ctx, gateway=_GW())
        meta = {"mission_id": MISSION_ID, "mission_name": "build x",
                "status": "stalled"}
        n._deliver("mission", "mission stalled [blocked]: build x",
                   "status text",
                   output_kind="mission", output_meta=meta)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].get("output_kind"), "mission")
        self.assertEqual(sent[0].get("output_meta"), meta)
        # The explicit buttons still ride along too.
        datas = [data for row in (sent[0].get("buttons") or [])
                 for _label, data in row]
        self.assertIn(f"mission resume {MISSION_ID}", datas)

    def test_deliver_doc_path_threads_output_kind_and_meta(self):
        """The Doc path carries the classification too."""
        from nomorals.agents.notifier import Notifier
        from nomorals.social.chat.present import Doc

        sent = []

        class _GW:
            def status(self):
                return {"telegram": {"running_in_session": True}}

            def send(self, platform, chat, text, **kwargs):
                sent.append({"platform": platform, "text": text,
                             **kwargs})
                return SimpleNamespace(ok=True, message_id="m1")

        partner = SimpleNamespace(owner_chats="telegram:123")
        ctx = SimpleNamespace(
            settings=SimpleNamespace(partner=partner), db=None)
        n = Notifier(ctx, gateway=_GW())
        doc = Doc(title="build x", summary="mission stalled")
        meta = {"mission_id": MISSION_ID, "status": "stalled"}
        n._deliver("mission", "mission stalled [blocked]: build x",
                   "status text", doc=doc,
                   output_kind="mission", output_meta=meta)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].get("output_kind"), "mission")
        self.assertEqual(sent[0].get("output_meta"), meta)

    def test_deliver_survives_a_gateway_without_kind_kwargs(self):
        """A minimal gateway whose send() predates output_kind /
        output_meta still delivers (the kwargs are an enhancement,
        never a delivery requirement)."""
        from nomorals.agents.notifier import Notifier

        sent = []

        class _GW:
            def status(self):
                return {"telegram": {"running_in_session": True}}

            def send(self, platform, chat, text, buttons=None):
                sent.append({"platform": platform, "text": text,
                             "buttons": buttons})
                return SimpleNamespace(ok=True, message_id="m1")

        partner = SimpleNamespace(owner_chats="telegram:123")
        ctx = SimpleNamespace(
            settings=SimpleNamespace(partner=partner), db=None)
        n = Notifier(ctx, gateway=_GW())
        out = n._deliver("mission", "mission stalled: build x",
                         "status text",
                         output_kind="mission",
                         output_meta={"mission_id": MISSION_ID,
                                      "status": "stalled"})
        self.assertEqual(len(sent), 1)
        self.assertTrue(out.attempts)
        self.assertEqual(out.attempts[0]["state"], "sent")

    # ── adapter level: userbot vs bot ────────────────────────────────

    def test_userbot_send_derives_action_lines_not_markup(self):
        """TelegramAdapter.send with derived buttons produces a send
        with no inline markup and the actions as text lines; the
        derivation chain is unchanged (same strip the bot gets)."""
        ub, client = _userbot()
        chat = ChatRef(platform="telegram", chat_id=UB_CHAT_ID,
                       kind=ChatKind.DM)
        out = ub.send(chat, "Devon — status\nEngine: RUNNING",
                      origin_command="/status")
        self.assertTrue(out.ok)
        self.assertEqual(len(client.sends), 1)
        wire = client.sends[0]
        self.assertNotIn("buttons", wire["kwargs"])
        body = wire["body"]
        self.assertIn("⚡ Power status — `/power status`", body)
        self.assertIn("📊 Providers — `/providers`", body)
        self.assertIn("── actions ──", body)

    def test_userbot_send_explicit_buttons_become_lines(self):
        """Explicit buttons degrade the same way — and the Home
        button becomes a /menu line."""
        ub, client = _userbot()
        chat = ChatRef(platform="telegram", chat_id=UB_CHAT_ID,
                       kind=ChatKind.DM)
        buttons = [[("📊 Quote", "finance quote BTC"),
                    ("📈 Signal", "finance signal BTC")],
                   [("🏠 Home", "menu")]]
        out = ub.send(chat, "BTC is now 91,000.50", buttons=buttons)
        self.assertTrue(out.ok)
        wire = client.sends[0]
        self.assertNotIn("buttons", wire["kwargs"])
        self.assertIn("📊 Quote — `/finance quote BTC`", wire["body"])
        self.assertIn("🏠 Home — `/menu`", wire["body"])

    def test_userbot_edit_keeps_action_lines(self):
        """An edit must not silently drop the action lines: editing
        the message re-derives them onto the new text."""
        ub, client = _userbot()
        chat = ChatRef(platform="telegram", chat_id=UB_CHAT_ID,
                       kind=ChatKind.DM)
        out = ub.edit_message(chat, "777", "Devon — status\nEngine: RUNNING",
                              buttons=None, origin_command="/status")
        self.assertTrue(out.get("ok"))
        self.assertEqual(len(client.edits), 1)
        wire = client.edits[0]
        self.assertNotIn("buttons", wire["kwargs"])
        self.assertIn("⚡ Power status — `/power status`", wire["text"])
        self.assertIn("📊 Providers — `/providers`", wire["text"])

    def test_userbot_media_caption_carries_action_lines(self):
        """A media-headed send carries the actions in its caption,
        never as markup."""
        import tempfile
        from pathlib import Path

        from nomorals.social.chat.base import MediaRef

        ub, client = _userbot()
        chat = ChatRef(platform="telegram", chat_id=UB_CHAT_ID,
                       kind=ChatKind.DM)
        tmp = tempfile.mkdtemp(prefix="ubbtn-media-")
        path = str(Path(tmp) / "shot.png")
        Path(path).write_bytes(bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000"
            "001f15c4890000000a49444154789c6360000000020001e221bc3300"
            "00000049454e44ae426082"))
        out = ub.send_media(chat, MediaRef(path=path, kind="image"),
                            caption="BTC chart",
                            buttons=[[("📊 Quote", "finance quote BTC")],
                                     [("🏠 Home", "menu")]])
        self.assertTrue(out.ok)
        self.assertEqual(len(client.files), 1)
        wire = client.files[0]
        self.assertNotIn("buttons", wire["kwargs"])
        self.assertIn("📊 Quote — `/finance quote BTC`", wire["caption"])
        self.assertIn("🏠 Home — `/menu`", wire["caption"])

    def test_bot_send_keeps_real_inline_keyboard(self):
        """Guard: the same input on the Bot API adapter still
        attaches a REAL inline keyboard — the degrade is
        userbot-only."""
        tmp = tempfile.mkdtemp(prefix="ubbtn-bot-")
        adapter = TelegramBotAdapter(
            token="x",
            adapter_name="telegram-personal",
            owner_only=True,
            lock_path=os.path.join(tmp, "bot.lock"),
            media_dir=os.path.join(tmp, "media"),
        )
        calls: list = []
        adapter._api_calls = calls  # type: ignore[attr-defined]

        def fake_api(method: str, **params):
            calls.append((method, params))
            return {"ok": True, "result": {"message_id": 777}}

        adapter._api = fake_api  # type: ignore[method-assign]
        chat = ChatRef(platform="telegram-personal", chat_id=UB_CHAT_ID,
                       kind=ChatKind.DM)
        buttons = [[("📊 Quote", "finance quote BTC")],
                   [("🏠 Home", "menu")]]
        out = adapter.send(chat, "BTC is now 91,000.50",
                           buttons=buttons)
        self.assertTrue(out.ok)
        sends = [p for m, p in calls if m == "sendMessage"]
        self.assertEqual(len(sends), 1)
        markup = sends[0].get("reply_markup")
        self.assertIsNotNone(markup, "bot send lost its keyboard")
        keyboard = markup.get("inline_keyboard")
        self.assertTrue(keyboard)
        flat = [b.get("callback_data", "") for row in keyboard
                for b in row]
        self.assertTrue(any("finance quote BTC" in d for d in flat),
                        f"keyboard lost the quote action: {flat!r}")
        # ... and the body stays clean: no action lines on the bot.
        self.assertNotIn("── actions ──", sends[0].get("text", ""))

    def test_gateway_forwards_authored_buttons_for_telegram(self):
        """The descriptor says no NATIVE keyboard renders for the
        user account — but authored buttons are never stripped
        (buttons everywhere, 2026-12-12: the strip silently lost
        per-item actions derivation cannot reproduce). They reach
        the adapter and render as action lines, never markup.
        With no authored buttons the adapter still derives its
        lines from output_kind/output_meta."""
        from nomorals.social.chat.platform_limits import for_platform

        self.assertFalse(for_platform("telegram").supports_buttons)
        self.assertTrue(for_platform("telegram-bot").supports_buttons)
        ub, client = _userbot()
        gateway = ChatGateway({"telegram": ub})
        chat = ChatRef(platform="telegram", chat_id=UB_CHAT_ID,
                       kind=ChatKind.DM)
        out = gateway.send(
            "telegram", chat, "BTC is now 91,000.50",
            buttons=[[("📊 Quote", "finance quote BTC")]],
            output_kind="finance",
            output_meta={"symbol": "BTC"})
        self.assertTrue(out.ok)
        self.assertEqual(len(client.sends), 1)
        wire = client.sends[0]
        self.assertNotIn("buttons", wire["kwargs"])
        self.assertIn("/finance quote BTC", wire["body"])
        # Authored wins: no derived strip stapled underneath.
        self.assertNotIn("/finance signal BTC", wire["body"])
        # Undeclared: derivation still earns the full strip.
        # (Price differs: an identical unsolicited output_kind
        # push is exactly-once suppressed by the gateway —
        # wave-17 notification ledger — and rightly never
        # reaches the adapter a second time.)
        out = gateway.send(
            "telegram", chat, "BTC is now 91,001.25",
            output_kind="finance",
            output_meta={"symbol": "BTC"})
        self.assertTrue(out.ok)
        wire = client.sends[1]
        self.assertIn("/finance quote BTC", wire["body"])
        self.assertIn("/finance signal BTC", wire["body"])
        self.assertIn("/menu", wire["body"])


if __name__ == "__main__":
    unittest.main()
