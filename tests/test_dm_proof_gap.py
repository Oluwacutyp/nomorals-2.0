"""The DM double-send's live proof gap (owner screenshot
2026-12-06 ~23:19 MST): /status in the private bot DM answered
by both the bot and the userbot.

Candidate (c): the own-echo's peer-is-a-bot stamp. The stamp is
tri-state (295a8c47) — True is proven bot, False is proven human
(the echo branch executes at once on it), ABSENT is unknown (the
echo defers). But _deliver_owner_echo stamped
``bool(getattr(_peer, "bot", False))`` — a peer entity type that
carries no ``.bot`` attribute stamped False (PROVEN human) on the
getattr default, so the runtime read "not proven a bot" as
"proven human" and executed the echo at once while the bot's own
copy also handled it. False must be stamped only on positive
evidence: the peer entity positively carries a ``.bot``
attribute that is False. A bot-less entity stamps nothing.
"""
from __future__ import annotations

import tempfile
from types import SimpleNamespace

from nomorals.social.chat.telegram import TelegramAdapter

PERSONAL_BOT_ID = "8647356776"


def _echo_event(*, chat=None, chat_id=PERSONAL_BOT_ID):
    """A Telethon-style owner-sent event in the personal bot DM."""
    message = SimpleNamespace(
        action=None, id=11, reply_to=None,
        message="/status", text="/status", date=None)
    return SimpleNamespace(message=message, chat_id=chat_id,
                           chat=chat)


def _deliver(adapter, event):
    seen: list = []
    adapter._deliver_owner_echo(event, seen.append)
    assert len(seen) == 1, seen
    return seen[0]


def test_owner_echo_botless_entity_stamps_nothing():
    """A peer entity that carries no .bot attribute (an entity
    type, not a resolved User) must NOT stamp peer_is_bot=False:
    False is PROVEN human and the echo branch executes at once
    on it. Unknown defers — the echo meta carries no stamp."""
    with tempfile.TemporaryDirectory() as tmp:
        adapter = TelegramAdapter(
            api_id=1, api_hash="hash", media_dir=tmp)
        echo = _deliver(adapter, _echo_event(chat=SimpleNamespace()))
        assert "peer_is_bot" not in echo.meta, echo.meta


def test_owner_echo_human_peer_stamps_false():
    """Guard: a resolved human User (.bot is False) still stamps
    False — proven human, and the Route-1 execute-at-once shape
    for a bot-less DM is preserved."""
    with tempfile.TemporaryDirectory() as tmp:
        adapter = TelegramAdapter(
            api_id=1, api_hash="hash", media_dir=tmp)
        echo = _deliver(
            adapter, _echo_event(chat=SimpleNamespace(bot=False)))
        assert echo.meta.get("peer_is_bot") is False, echo.meta


def test_owner_echo_bot_peer_stamps_true():
    """Guard: a resolved bot User (.bot is True) still stamps
    True — proven bot."""
    with tempfile.TemporaryDirectory() as tmp:
        adapter = TelegramAdapter(
            api_id=1, api_hash="hash", media_dir=tmp)
        echo = _deliver(
            adapter, _echo_event(chat=SimpleNamespace(bot=True)))
        assert echo.meta.get("peer_is_bot") is True, echo.meta


def test_owner_echo_unresolved_peer_companion_stamps_true():
    """Guard: no peer entity at all, but the chat id is in the
    companion set — the fallback still stamps True."""
    with tempfile.TemporaryDirectory() as tmp:
        adapter = TelegramAdapter(
            api_id=1, api_hash="hash", media_dir=tmp,
            companion_bot_ids=(int(PERSONAL_BOT_ID),))
        echo = _deliver(adapter, _echo_event(chat=None))
        assert echo.meta.get("peer_is_bot") is True, echo.meta
