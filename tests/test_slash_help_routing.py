"""Slash commands must reach the static control dispatch on ALL adapters.

Regression: /help worked on the gated first bot (``telegram-bot``) but on
the personal bot (``telegram-personal``) and the userbot (``telegram``)
it fell through to the brain and came back as a lexicon fallback phrase
("brain's buffering, one sec"). Root cause was owner recognition, not
the LLM: ``parse_chat_keys`` silently dropped a bare owner id
(``NM_PARTNER_OWNER_CHATS=5478650254``), so ``_is_operator`` was False
and the control-command branch never ran. /help is static — it must
work with no LLM configured.

These tests drive /help through ``PartnerRuntime._process`` with a fake
gateway/adapter on each of the three platforms and assert the reply is
the static help catalog, never a fallback phrase.
"""

from __future__ import annotations

import re
import tempfile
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
    is_owner_chat,
)
from nomorals.social.chat.gateway import ChatGateway, parse_chat_keys

OWNER_ID = "5478650254"
FALLBACK_PHRASES = (
    "brain's buffering, one sec",
    "say that again? i spaced",
    "i'm here, just glitching a little",
)


class FakeAdapter(ChatAdapter):
    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list[str] = []
        self.edits: list[tuple[str, str]] = []
        self._handler = None

    def run(self, handler) -> None:
        self._handler = handler

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons: Any = None, **kwargs: Any) -> SendResult:
        self.sent.append(text)
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")

    def edit_message(self, chat: ChatRef, message_id: str, text: str,
                     *, origin_command: str = "",
                     buttons: Any = None,
                     parse_mode: str = "") -> dict[str, Any] | None:
        # The real Telegram adapter's edit verb, modelled in place:
        # the funnel's working message (⏳) is EDITED into the final
        # answer, not followed by a second message — so an edit
        # replaces the recorded send at its message id and the chat
        # still holds exactly one visible message.
        if not message_id.startswith("m"):
            return None
        try:
            idx = int(message_id[1:]) - 1
        except ValueError:
            return None
        if idx < 0 or idx >= len(self.sent):
            return None
        self.sent[idx] = text
        self.edits.append((message_id, text))
        return {"ok": True, "message_id": message_id}


def _make_runtime(platform: str):
    tmp = tempfile.TemporaryDirectory(prefix="nm-test-help-routing-")
    settings = load_settings(
        overrides={
            "home": tmp.name,
            "partner.platforms": platform,
            # Owner configured the way the owner actually did: bare id,
            # no platform prefix — plus the sender-id allowlist.
            "partner.owner_chats": OWNER_ID,
            "partner.owner_sender_ids": OWNER_ID,
        }
    )
    context = build_context(settings, with_executor=False, with_tools=False)
    adapter = FakeAdapter(platform)
    gateway = ChatGateway({platform: adapter}, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    return runtime, adapter, context, tmp


def _owner_msg(platform: str, text: str) -> ChatMessage:
    # DM from the owner: chat id == sender id == the configured owner id.
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id=OWNER_ID,
                     kind=ChatKind.DM, peer="owner"),
        incoming=True,
        text=text,
        sender="owner",
        sender_id=OWNER_ID,
        meta={},
    )


def _menu_total(reply: str) -> int:
    """The menu's "total commands: <styled digits>" as an int.

    Decoded through the design system's own inverse
    (:func:`design.plain`), never a hand-copied digit table: the
    help surface renders negative-circled digits, whose zero is
    ⓿ (U+24FF), not circled ⓪ — the hand table silently truncated
    the total at the first zero once the catalog crossed 1,000
    commands (1015 read back as 1; wave 70).
    """
    from nomorals.social.chat.design import plain

    match = re.search(r"total commands: (\S+)", reply)
    assert match, f"no total in menu reply: {reply[:200]!r}"
    digits = plain(match.group(1))
    assert digits.isdigit(), f"undecodable menu total: {match.group(1)!r}"
    return int(digits)


class BareOwnerIdTest(unittest.TestCase):
    def test_parse_chat_keys_keeps_bare_id(self) -> None:
        self.assertIn(OWNER_ID, parse_chat_keys(OWNER_ID))
        self.assertIn(OWNER_ID, parse_chat_keys(f" {OWNER_ID} , "))
        self.assertIn("telegram:123", parse_chat_keys("telegram:123"))

    def test_is_owner_chat_matches_bare_id_on_any_platform(self) -> None:
        for platform in ("telegram", "telegram-bot", "telegram-personal"):
            chat = ChatRef(platform=platform, chat_id=OWNER_ID,
                           kind=ChatKind.DM)
            self.assertTrue(
                is_owner_chat(chat, owner_chats={OWNER_ID}),
                f"bare owner id must match {platform}",
            )
        stranger = ChatRef(platform="telegram-personal", chat_id="999",
                           kind=ChatKind.DM)
        self.assertFalse(is_owner_chat(stranger, owner_chats={OWNER_ID}))


class HelpRoutingTest(unittest.TestCase):
    def tearDown(self) -> None:
        try:
            self.runtime.stop()
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
        self.context.close()
        self.tmp.cleanup()

    def _setup(self, platform: str) -> None:
        self.runtime, self.adapter, self.context, self.tmp = _make_runtime(platform)

    def _help_reply(self, platform: str) -> str:
        self._setup(platform)
        # No LLM anywhere in this path: if /help reaches the brain,
        # the test fails on the fallback assertion, not on a model call.
        with mock.patch.object(self.runtime.brain, "handle_message",
                               side_effect=AssertionError("brain must not see /help")):
            self.runtime._process(_owner_msg(platform, "/help"))
        self.assertEqual(len(self.adapter.sent), 1,
                         f"expected exactly one reply on {platform}")
        return self.adapter.sent[0]

    def test_help_on_gated_first_bot_is_public_catalog(self) -> None:
        # Audience law (2026-12-22): identity + audience, never
        # surface alone. The owner's DM on the public bot is a
        # private audience and gets the full catalog; a stranger
        # on that same bot gets the public catalog only.
        reply = self._help_reply("telegram-bot")
        self.assertIn("Devon — command menu", reply)
        self.assertIn("mode: owner-gated", reply)
        for phrase in FALLBACK_PHRASES:
            self.assertNotIn(phrase, reply)
        self.tearDown()
        self._setup("telegram-bot")
        stranger = ChatMessage(
            chat=ChatRef(platform="telegram-bot", chat_id="999",
                         kind=ChatKind.DM, peer="stranger"),
            incoming=True, text="/help", sender="stranger",
            sender_id="999", meta={})
        with mock.patch.object(
                self.runtime.brain, "handle_message",
                side_effect=AssertionError("brain must not see /help")):
            self.runtime._process(stranger)
        self.assertEqual(len(self.adapter.sent), 1)
        public_reply = self.adapter.sent[0]
        self.assertIn("mode: public", public_reply)
        self.assertNotIn("owner-gated", public_reply)

    def test_help_on_personal_bot(self) -> None:
        reply = self._help_reply("telegram-personal")
        self.assertIn("Devon — command menu", reply)
        self.assertIn("mode: owner-gated", reply)
        self.assertNotIn("mode: public", reply)
        for phrase in FALLBACK_PHRASES:
            self.assertNotIn(phrase, reply)

    def test_public_menu_is_smaller_than_full_menu(self) -> None:
        # The mode line is not just a label: the public menu lists
        # fewer commands than the full one (owner-only commands are
        # not advertised on the gated bot). Totals ride the menu as
        # circled digits — decode them, don't pin the counts.
        self._setup("telegram-bot")
        stranger = ChatMessage(
            chat=ChatRef(platform="telegram-bot", chat_id="999",
                         kind=ChatKind.DM, peer="stranger"),
            incoming=True, text="/help", sender="stranger",
            sender_id="999", meta={})
        with mock.patch.object(
                self.runtime.brain, "handle_message",
                side_effect=AssertionError("brain must not see /help")):
            self.runtime._process(stranger)
        bot_reply = self.adapter.sent[0]
        self.tearDown()
        personal_reply = self._help_reply("telegram-personal")
        self.assertLess(_menu_total(bot_reply),
                        _menu_total(personal_reply))

    def test_help_on_userbot(self) -> None:
        reply = self._help_reply("telegram")
        self.assertIn("full catalog", reply)
        for phrase in FALLBACK_PHRASES:
            self.assertNotIn(phrase, reply)

    def test_stranger_is_not_operator_on_personal_bot(self) -> None:
        self._setup("telegram-personal")
        stranger = ChatMessage(
            chat=ChatRef(platform="telegram-personal", chat_id="999",
                         kind=ChatKind.DM, peer="stranger"),
            incoming=True, text="/help", sender="stranger", sender_id="999",
            meta={},
        )
        self.assertFalse(self.runtime._is_operator(stranger))


if __name__ == "__main__":
    unittest.main()
