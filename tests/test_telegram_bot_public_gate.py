"""telegram-bot public gate: identity + audience (2026-12-22).

The owner is the owner on EVERY surface, public bot included:
identity authorizes personal controls, the audience decides
privacy. So on ``telegram-bot`` the owner's DM runs owner commands
(/model, /upgrade, /start), a stranger's DM gets the honest
owner-only denial (never the control), game commands pass for
everyone, and an unknown slash gets the helpdesk did-you-mean card
instead of a brain guess. The userbot keeps full powers. (This
replaces the pre-2026-12-22 surface veto this file originally
pinned; see tests/test_surface_gating_pass55.py.)
"""

from __future__ import annotations

import tempfile
import time
import unittest
from typing import Any
from unittest import mock

from nomorals.agents.context import build_context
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


class FakeAdapter(ChatAdapter):
    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list[str] = []
        self._handler = None

    def run(self, handler) -> None:
        self._handler = handler

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons: Any = None, **kwargs: Any) -> SendResult:
        self.sent.append(text)
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


def _make_runtime(platform: str) -> tuple[PartnerRuntime, FakeAdapter,
                                          Any, "tempfile.TemporaryDirectory"]:
    tmp = tempfile.TemporaryDirectory(prefix="nm-test-gate-")
    settings = load_settings(
        overrides={
            "home": tmp.name,
            f"partner.platforms": platform,
        }
    )
    context = build_context(settings, with_executor=False, with_tools=False)
    adapter = FakeAdapter(platform)
    gateway = ChatGateway({platform: adapter}, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    return runtime, adapter, context, tmp


def _msg(platform: str, text: str, *, owner: bool = False) -> ChatMessage:
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id="c1",
                     kind=ChatKind.DM, peer="someone"),
        incoming=True,
        text=text,
        sender="someone",
        meta={"is_owner": True} if owner else {},
    )


class PublicBotGateTest(unittest.TestCase):
    def tearDown(self) -> None:
        try:
            self.runtime.stop()
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
        self.context.close()
        self.tmp.cleanup()

    def _setup(self, platform: str) -> None:
        self.runtime, self.adapter, self.context, self.tmp = _make_runtime(platform)

    # ── telegram-bot: owner identity runs, stranger denied ─────
    def test_owner_model_runs_on_telegram_bot(self) -> None:
        self._setup("telegram-bot")
        with mock.patch.object(self.runtime, "handle_control",
                               return_value="mocked control") as hc:
            self.runtime._process(_msg("telegram-bot", "/model", owner=True))
        hc.assert_called_once()
        self.assertEqual(self.adapter.sent,
                         ["mocked control\n<i>𝗣𝗼𝘄𝗲𝗿𝗲𝗱 𝗯𝘆 𝗽𝗲𝗮𝗰𝗲𝘁𝗵𝗲𝗳𝗶𝗿𝘀𝘁</i>"])

    def test_owner_upgrade_runs_on_telegram_bot(self) -> None:
        self._setup("telegram-bot")
        with mock.patch.object(self.runtime, "handle_control",
                               return_value="mocked control") as hc:
            self.runtime._process(_msg("telegram-bot", "/upgrade", owner=True))
        hc.assert_called_once()
        self.assertEqual(len(self.adapter.sent), 1)
        self.assertIn("mocked control", self.adapter.sent[0])

    def test_stranger_model_denied_on_telegram_bot(self) -> None:
        self._setup("telegram-bot")
        with mock.patch.object(self.runtime, "handle_control") as hc:
            self.runtime._process(_msg("telegram-bot", "/model"))
        hc.assert_not_called()
        self.assertEqual(len(self.adapter.sent), 1)
        self.assertIn("just for the owner", self.adapter.sent[0])

    def test_start_runs_for_owner_on_telegram_bot(self) -> None:
        # /start is a platform control (start_platform), not a
        # greeting — and identity authorizes it on the public bot.
        self._setup("telegram-bot")
        with mock.patch.object(self.runtime, "handle_control",
                               return_value="mocked control") as hc:
            self.runtime._process(_msg("telegram-bot", "/start local",
                                       owner=True))
        hc.assert_called_once()
        self.assertEqual(len(self.adapter.sent), 1)

    def test_stranger_start_denied_on_telegram_bot(self) -> None:
        self._setup("telegram-bot")
        with mock.patch.object(self.runtime, "handle_control") as hc:
            self.runtime._process(_msg("telegram-bot", "/start local"))
        hc.assert_not_called()
        self.assertEqual(len(self.adapter.sent), 1)
        self.assertIn("just for the owner", self.adapter.sent[0])

    # ── telegram-bot: allowed ──────────────────────────────────────────
    def test_game_command_passes_gate_on_telegram_bot(self) -> None:
        self._setup("telegram-bot")
        with mock.patch.object(self.runtime, "_control_game",
                               return_value="mocked game") as cg:
            self.runtime._process(_msg("telegram-bot", "/duel"))
        cg.assert_called_once()
        # the gate's redirect must NOT have been sent; the game reply was
        self.assertEqual(self.adapter.sent,
                         ["mocked game\n<i>𝗣𝗼𝘄𝗲𝗿𝗲𝗱 𝗯𝘆 𝗽𝗲𝗮𝗰𝗲𝘁𝗵𝗲𝗳𝗶𝗿𝘀𝘁</i>"])

    def test_gift_passes_gate_on_telegram_bot(self) -> None:
        self._setup("telegram-bot")
        with mock.patch.object(self.runtime, "_control_gift",
                               return_value="mocked gift") as cg:
            self.runtime._process(_msg("telegram-bot", "/gift @x 10"))
        cg.assert_called_once()
        self.assertEqual(self.adapter.sent,
                         ["mocked gift\n<i>𝗣𝗼𝘄𝗲𝗿𝗲𝗱 𝗯𝘆 𝗽𝗲𝗮𝗰𝗲𝘁𝗵𝗲𝗳𝗶𝗿𝘀𝘁</i>"])

    def test_unknown_slash_gets_helpdesk_card_not_chat(self) -> None:
        # Unknown slashes get the helpdesk did-you-mean card
        # (wave: help bot) — never handle_control, never a brain
        # guess. The example must be genuinely unregistered —
        # "/shrug" was used here until the reaction commands
        # landed (it is a real command now), so the runtime
        # correctly routed it to handle_control.
        self._setup("telegram-bot")
        outcome = mock.Mock()
        outcome.parts = []
        outcome.presence.delay_seconds = 0
        with mock.patch.object(self.runtime, "handle_control") as hc:
            with mock.patch.object(self.runtime.brain, "handle_message",
                                   return_value=outcome) as bm:
                self.runtime._process(_msg("telegram-bot", "/frobnicate"))
        hc.assert_not_called()
        bm.assert_not_called()
        self.assertEqual(len(self.adapter.sent), 1)
        self.assertIn("UNKNOWN COMMAND /FROBNICATE",
                      self.adapter.sent[0])
        self.assertIn("did you mean:", self.adapter.sent[0])

    # ── userbot untouched ──────────────────────────────────────────────
    def test_owner_model_runs_on_userbot(self) -> None:
        self._setup("telegram")
        with mock.patch.object(self.runtime, "handle_control",
                               return_value="mocked control") as hc:
            self.runtime._process(_msg("telegram", "/model", owner=True))
        hc.assert_called_once()
        self.assertEqual(self.adapter.sent,
                         ["mocked control\n<i>𝗣𝗼𝘄𝗲𝗿𝗲𝗱 𝗯𝘆 𝗽𝗲𝗮𝗰𝗲𝘁𝗵𝗲𝗳𝗶𝗿𝘀𝘁</i>"])

    def test_game_command_still_works_on_userbot(self) -> None:
        self._setup("telegram")
        with mock.patch.object(self.runtime, "_control_game",
                               return_value="mocked game") as cg:
            self.runtime._process(_msg("telegram", "/duel", owner=True))
        cg.assert_called_once()
        self.assertEqual(self.adapter.sent,
                         ["mocked game\n<i>𝗣𝗼𝘄𝗲𝗿𝗲𝗱 𝗯𝘆 𝗽𝗲𝗮𝗰𝗲𝘁𝗵𝗲𝗳𝗶𝗿𝘀𝘁</i>"])


if __name__ == "__main__":
    unittest.main()
