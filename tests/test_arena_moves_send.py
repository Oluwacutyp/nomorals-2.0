"""Arena move delivery (owner-reported 2026-12-02): typed moves had
to be repeated before Devon answered, and the bot stalled the owner
a minute after his valid Fury move.

Covers:
- ``_handle_timeout`` re-validates the deadline: a valid move
  landing between the sweep selecting a room as due and the timeout
  running does NOT stall the player whose new turn only just began
  (connect4 shape + the arena shape itself).
- ``BattleArenaGame.move_timeout`` is 120s — the clock starts at
  advance_turn, before the reply is even sent, let alone read.
- ``_game_send_failed``: a rights failure (Telegram 400 "not enough
  rights") WARNs, marks the chat send-blocked, and pages the owner
  naming the chat and the missing right; a non-rights failure WARNs
  only. A successful send clears the block.
- ``DurableConversationClaimLedger.release``: a released claim can
  be claimed again — a re-typed move is a fresh turn, not a
  duplicate held as "already answered".
- ``_route_game_move`` delivery-based dedupe: an identical re-type
  after a FAILED send replays the stored reply without playing the
  turn twice; the same move after a DELIVERED reply is a new turn.
- A send-blocked room's turn clock never ticks (the sweep skips it)
  and its emissions are suppressed — the game pauses, it does not
  punish the player for the bot's own silence.
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.partner.command_claims import (
    DurableConversationClaimLedger,
)
from nomorals.agents.partner.reply_claims import reply_content_key
from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games.engine import GameEngine
from nomorals.games.games.ambitious import BattleArenaGame
from nomorals.games.players import Player
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef, SendResult
from nomorals.storage.db import Database

GROUP_KEY = "telegram:-1004381594376"
GROUP_CHAT_ID = "-1004381594376"
OWNER = Player.from_sender("telegram", "5478650254", "Peacethefirst")
TG_ADA = Player.from_sender("telegram", "111", "Ada")
TG_BOB = Player.from_sender("telegram", "222", "Bob")

RIGHTS_ERR = ("HTTP 400 from https://api.telegram.org/bot8133295902:xxx"
              "/sendMessage: {\"ok\":false,\"error_code\":400,"
              "\"description\":\"Bad Request: not enough rights to send "
              "text messages to the chat\"}")


def group_message(text: str = "Attack") -> ChatMessage:
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id=GROUP_CHAT_ID,
                     kind=ChatKind.GROUP),
        incoming=True, text=text,
        sender="Peacethefirst", sender_id="5478650254")


class Ctx:
    def __init__(self, db):
        self.db = db


def _engine(send_blocked=None):
    db = Database(":memory:")
    db.migrate()
    sent: list[tuple[str, str]] = []
    engine = GameEngine(Ctx(db),
                        send=lambda chat, text: sent.append((chat, text)),
                        send_blocked=send_blocked)
    return engine, db, sent


class FakeNotifier:
    published: list[dict] = []

    def __init__(self, *a, **k):
        pass

    def publish(self, kind, title="", body="", **kw):
        FakeNotifier.published.append({"kind": kind, "title": title,
                                       "body": body, "kw": kw})
        return {"ok": True}


class FakeGateway:
    def __init__(self, result):
        self._result = result

    def send(self, platform, ref, text, **kw):
        return self._result


def _mixin_with_gateway(result):
    mixin = RuntimeGamesMixin()
    mixin.context = SimpleNamespace()
    mixin.gateway = FakeGateway(result)
    mixin._group_system_blocked = lambda chat_key: False
    return mixin


# ── stall race ────────────────────────────────────────────────────────────

class StallRaceTests(unittest.TestCase):
    def test_valid_move_between_selection_and_timeout_stalls_nobody(self):
        engine, _db, _sent = _engine()
        try:
            room, _ = engine.start("telegram:g1", "connect4", TG_ADA,
                                   kind="group")
            engine.join("telegram:g1", TG_BOB)
            room.turn_started = 0.0  # the sweep would select this room
            engine.move("telegram:g1", "4", TG_ADA)  # a valid move lands
            self.assertEqual(room.current.key, TG_BOB.key)
            engine._handle_timeout(room)  # the stale selection runs
            self.assertNotIn(TG_BOB.key, room.state.get("_stalls", {}))
        finally:
            engine.shutdown()

    def test_arena_valid_move_between_selection_and_timeout_stalls_nobody(self):
        engine, _db, _sent = _engine()
        try:
            room, _ = engine.start(GROUP_KEY, "arena", OWNER, kind="group")
            self.assertEqual(room.current.key, OWNER.key)
            room.turn_started = 0.0
            out = engine.move(GROUP_KEY, "attack", OWNER, kind="group")
            self.assertTrue(out)
            self.assertEqual(room.current.key, OWNER.key)
            engine._handle_timeout(room)
            self.assertNotIn(OWNER.key, room.state.get("_stalls", {}))
        finally:
            engine.shutdown()

    def test_arena_timeout_is_120(self):
        self.assertEqual(BattleArenaGame.move_timeout, 120)


# ── send-blocked pause ────────────────────────────────────────────────────

class SendBlockedPauseTests(unittest.TestCase):
    def test_sweep_skips_a_send_blocked_room_and_emit_suppresses(self):
        engine, _db, sent = _engine(
            send_blocked=lambda chat_key: True)
        try:
            room, _ = engine.start("telegram:g1", "connect4", TG_ADA,
                                   kind="group")
            engine.join("telegram:g1", TG_BOB)
            room.turn_started = 0.0
            engine._sweep_timeouts()
            self.assertNotIn(TG_ADA.key, room.state.get("_stalls", {}))
            self.assertIsNotNone(engine.live("telegram:g1"))
            engine._emit(room, "house moves")
            self.assertEqual(sent, [])
        finally:
            engine.shutdown()

    def test_rights_failure_marks_blocked_and_pages_the_owner(self):
        mixin = _mixin_with_gateway(SendResult(
            ok=False, platform="telegram", error=RIGHTS_ERR))
        FakeNotifier.published = []
        with mock.patch("nomorals.agents.partner.runtime_games.Notifier",
                        FakeNotifier):
            mixin._game_send(GROUP_KEY, "you lands 19 — house at 112 HP.")
        self.assertTrue(mixin._is_send_blocked(GROUP_KEY))
        self.assertEqual(len(FakeNotifier.published), 1)
        page = FakeNotifier.published[0]
        self.assertIn(GROUP_KEY, page["title"])
        self.assertIn("not enough rights", page["body"].lower())
        self.assertEqual(page["kw"].get("alert_subject"), GROUP_KEY)

    def test_non_rights_failure_warns_only(self):
        mixin = _mixin_with_gateway(SendResult(
            ok=False, platform="telegram", error="timeout"))
        FakeNotifier.published = []
        with mock.patch("nomorals.agents.partner.runtime_games.Notifier",
                        FakeNotifier):
            mixin._game_send(GROUP_KEY, "you lands 19 — house at 112 HP.")
        self.assertFalse(mixin._is_send_blocked(GROUP_KEY))
        self.assertEqual(FakeNotifier.published, [])

    def test_successful_send_clears_the_block(self):
        mixin = _mixin_with_gateway(SendResult(
            ok=False, platform="telegram", error=RIGHTS_ERR))
        with mock.patch("nomorals.agents.partner.runtime_games.Notifier",
                        FakeNotifier):
            mixin._game_send(GROUP_KEY, "first try")
        self.assertTrue(mixin._is_send_blocked(GROUP_KEY))
        mixin.gateway = FakeGateway(SendResult(
            ok=True, platform="telegram", message_id=7))
        mixin._game_send(GROUP_KEY, "second try")
        self.assertFalse(mixin._is_send_blocked(GROUP_KEY))


# ── claim release ─────────────────────────────────────────────────────────

class ClaimReleaseTests(unittest.TestCase):
    def test_release_frees_the_turn_for_a_retype(self):
        db = Database(":memory:")
        db.migrate()
        ledger = DurableConversationClaimLedger(db)
        msg = group_message("Attack")
        key = reply_content_key(msg)
        self.assertTrue(key)
        self.assertTrue(ledger.claim(key, "telegram-bot"))
        self.assertFalse(ledger.claim(key, "telegram-bot"))
        ledger.release(key)
        self.assertTrue(ledger.claim(key, "telegram-bot"))

    def test_send_failure_releases_the_claim_for_that_message(self):
        db = Database(":memory:")
        db.migrate()
        ledger = DurableConversationClaimLedger(db)
        msg = group_message("Attack")
        key = reply_content_key(msg)
        self.assertTrue(ledger.claim(key, "telegram-bot"))
        mixin = _mixin_with_gateway(SendResult(
            ok=False, platform="telegram", error=RIGHTS_ERR))
        mixin._shared_conversation_claims = lambda: ledger
        with mock.patch("nomorals.agents.partner.runtime_games.Notifier",
                        FakeNotifier):
            mixin._game_send_failed(GROUP_KEY, RIGHTS_ERR, message=msg)
        self.assertTrue(ledger.claim(key, "telegram-bot"))


# ── re-typed move dedupe ──────────────────────────────────────────────────

class FakeRoom:
    kind = "group"
    id = "room-1"

    def player(self, key):
        return OWNER if key == OWNER.key else None


class FakeEngine:
    def __init__(self):
        self.moves: list[str] = []

    def live(self, chat_key):
        return FakeRoom()

    def move(self, chat_key, text, player, kind="group"):
        self.moves.append(text)
        return ["you lands 19 — house at 112 HP."]


class RetypedMoveTests(unittest.TestCase):
    def _mixin(self):
        mixin = RuntimeGamesMixin()
        mixin.context = SimpleNamespace()
        mixin.gateway = FakeGateway(SendResult(
            ok=True, platform="telegram", message_id=1))
        mixin._group_system_blocked = lambda chat_key: False
        mixin._game_relay = lambda: SimpleNamespace(
            get_relay_for_chat=lambda chat_key: None)
        self.engine = FakeEngine()
        mixin._game_engine = lambda: self.engine
        return mixin

    def test_retype_after_failed_send_replays_without_replaying_the_turn(self):
        mixin = self._mixin()
        reply1 = mixin._route_game_move(GROUP_KEY, "Attack", player=OWNER,
                                        kind="group")
        self.assertIn("112 HP", reply1)
        self.assertEqual(self.engine.moves, ["Attack"])
        mixin._game_note_move_delivered(GROUP_KEY, False)  # the send failed
        reply2 = mixin._route_game_move(GROUP_KEY, "Attack", player=OWNER,
                                        kind="group")
        self.assertEqual(reply2, reply1)
        self.assertEqual(self.engine.moves, ["Attack"])

    def test_same_move_after_delivered_reply_is_a_new_turn(self):
        mixin = self._mixin()
        reply1 = mixin._route_game_move(GROUP_KEY, "Attack", player=OWNER,
                                        kind="group")
        mixin._game_note_move_delivered(GROUP_KEY, False)
        reply2 = mixin._route_game_move(GROUP_KEY, "Attack", player=OWNER,
                                        kind="group")
        self.assertEqual(reply2, reply1)
        mixin._game_note_move_delivered(GROUP_KEY, True)  # the replay landed
        reply3 = mixin._route_game_move(GROUP_KEY, "Attack", player=OWNER,
                                        kind="group")
        self.assertEqual(reply3, reply1)
        self.assertEqual(self.engine.moves, ["Attack", "Attack"])

    def test_retype_with_different_casing_and_spacing_still_dedupes(self):
        mixin = self._mixin()
        reply1 = mixin._route_game_move(GROUP_KEY, "Attack", player=OWNER,
                                        kind="group")
        mixin._game_note_move_delivered(GROUP_KEY, False)
        reply2 = mixin._route_game_move(GROUP_KEY, "  attack  ",
                                        player=OWNER, kind="group")
        self.assertEqual(reply2, reply1)
        self.assertEqual(self.engine.moves, ["Attack"])


if __name__ == "__main__":
    unittest.main()
