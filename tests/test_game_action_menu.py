"""Game action menu (owner order 2026-12-03): the bottom reply
keyboard during a combat game shows ONLY the current player's own
moves — basics, learnt active skills, known combos — as plain move
texts, so a tap flows through the same typed-move path as typing.

Covers:
- the menu is exactly the player's own learnt set (actives only;
  passives never appear; unlearnt skills and their combos never
  appear) plus the basics and /pass;
- no menu for a non-combat game, no live room, or a non-human turn;
- the menu tracks the turn (still the owner's after a move);
- the combo enumeration stays shared with the inline cast buttons
  (``_live_combo_pairs`` unchanged in what it offers);
- the move-reply keyboard decision: menu on Telegram, nothing on
  WhatsApp, hide when the game just ended.
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.agents.partner.runtime_games import (
    RuntimeGamesMixin,
    _game_action_menu,
    _live_combo_pairs,
)
from nomorals.games.engine import GameEngine
from nomorals.games.players import Player
from nomorals.games.skills import SkillStore
from nomorals.social.chat.base import ChatRef
from nomorals.storage.db import Database

DM_KEY = "telegram:5478650254"
OWNER = Player.from_sender("telegram", "5478650254", "Peacethefirst")

ACTIVE = ("war_cry", "dragon_punch", "shadow_step")
PASSIVE = "iron_skin"
UNLEARNT = "whirlwind"


class Ctx:
    def __init__(self, db):
        self.db = db


def _engine():
    db = Database(":memory:")
    db.migrate()
    sent: list[tuple[str, str]] = []
    engine = GameEngine(Ctx(db),
                        send=lambda chat, text: sent.append((chat, text)))
    return engine, db, sent


def _learned_engine():
    engine, db, sent = _engine()
    store = SkillStore(db)
    for slug in (*ACTIVE, PASSIVE):
        assert store.learn(OWNER.key, slug), slug
    room, _msgs = engine.start(DM_KEY, "arena", OWNER, kind="dm")
    return engine, db, sent, room


def _mixin(engine):
    mixin = RuntimeGamesMixin()
    mixin.context = SimpleNamespace(db=engine.db)
    mixin._game_engine_obj = engine
    mixin._group_system_blocked = lambda chat_key: False
    return mixin


class MenuContentTests(unittest.TestCase):
    def test_menu_is_exactly_the_players_own_moves(self):
        engine, _db, _sent, _room = _learned_engine()
        try:
            menu = _game_action_menu(engine, DM_KEY)
            flat = [cell for row in menu for cell in row]
            for verb in ("attack", "fury", "defend", "focus", "potion",
                         "/pass"):
                self.assertIn(verb, flat, verb)
            for slug in ACTIVE:
                self.assertIn(f"skill {slug}", flat, slug)
            self.assertIn("combo war_cry + dragon_punch", flat)
            self.assertIn("combo shadow_step + dragon_punch", flat)
            # Unlearnt never appears — neither the skill nor a combo
            # built from it (Storm's Fury needs whirlwind).
            self.assertNotIn(f"skill {UNLEARNT}", flat)
            self.assertNotIn("combo war_cry + whirlwind", flat)
            self.assertNotIn("combo whirlwind + dragon_punch", flat)
            # A passive is always on, never cast — no key for it.
            self.assertNotIn(f"skill {PASSIVE}", flat)
            # Nothing else: basics (5) + /pass + 3 skills + 2 combos.
            self.assertEqual(len(flat), 5 + 1 + 3 + 2)
        finally:
            engine.shutdown()

    def test_menu_matches_learned_store_exactly(self):
        engine, db, _sent, _room = _learned_engine()
        try:
            store = SkillStore(db)
            menu = _game_action_menu(engine, DM_KEY)
            flat = [cell for row in menu for cell in row]
            offered = sorted(c[6:] for c in flat
                             if c.startswith("skill "))
            from nomorals.games.skills import SKILL_CATALOG
            self.assertEqual(offered, sorted(
                s for s in store.learned(OWNER.key)
                if SKILL_CATALOG.get(s) is not None
                and SKILL_CATALOG[s].kind == "active"))
        finally:
            engine.shutdown()

    def test_no_menu_without_a_live_room(self):
        engine, _db, _sent = _engine()
        try:
            self.assertIsNone(_game_action_menu(engine, DM_KEY))
        finally:
            engine.shutdown()

    def test_no_menu_for_a_non_combat_game(self):
        engine, _db, _sent = _engine()
        try:
            engine.start("telegram:-1001", "connect4", OWNER, kind="group")
            self.assertIsNone(_game_action_menu(engine, "telegram:-1001"))
        finally:
            engine.shutdown()

    def test_menu_survives_a_move(self):
        engine, _db, _sent, room = _learned_engine()
        try:
            before = _game_action_menu(engine, DM_KEY)
            self.assertIsNotNone(before)
            out = engine.move(DM_KEY, "attack", OWNER, kind="dm")
            self.assertTrue(out)
            self.assertEqual(room.current.key, OWNER.key)
            after = _game_action_menu(engine, DM_KEY)
            self.assertEqual(after, before)
        finally:
            engine.shutdown()

    def test_menu_text_is_a_real_move(self):
        engine, _db, _sent, room = _learned_engine()
        try:
            menu = _game_action_menu(engine, DM_KEY)
            flat = [cell for row in menu for cell in row]
            skill_text = next(c for c in flat
                              if c == "skill dragon_punch")
            hp_before = int(room.state["house"]["hp"])
            out = engine.move(DM_KEY, skill_text, OWNER, kind="dm")
            self.assertTrue(out)
            joined = "\n".join(out)
            # The cast landed, not refused: no "you don't know", and
            # the 1.8× strike took house HP. (The reply renders the
            # skill name in styled script, so the HP drop — not a
            # name substring — is the proof the cast executed.)
            self.assertNotIn("you don't know", joined)
            self.assertLess(int(room.state["house"]["hp"]), hp_before)
        finally:
            engine.shutdown()

    def test_combo_pairs_share_the_menu_rule(self):
        engine, _db, _sent, _room = _learned_engine()
        try:
            store = SkillStore(engine.db)
            learned = store.learned(OWNER.key)
            pairs = _live_combo_pairs(engine, DM_KEY, learned)
            moves = [cb.split(" ", 3)[3] for _label, cb in pairs]
            menu = _game_action_menu(engine, DM_KEY)
            flat = [cell for row in menu for cell in row]
            offered = sorted(c for c in flat if c.startswith("combo "))
            self.assertEqual(sorted(moves), offered)
            labels = sorted(label for label, _cb in pairs)
            self.assertEqual(labels, ["⚡ Cast Dragon's Roar",
                                      "⚡ Cast Phantom Strike"])
        finally:
            engine.shutdown()


class MoveReplyKeyboardTests(unittest.TestCase):
    def test_telegram_move_gets_the_menu(self):
        engine, _db, _sent, _room = _learned_engine()
        try:
            mixin = _mixin(engine)
            chat = ChatRef(platform="telegram", chat_id="5478650254",
                           kind="dm")
            kb = mixin._game_move_reply_keyboard(chat)
            self.assertEqual(kb, _game_action_menu(engine, DM_KEY))
        finally:
            engine.shutdown()

    def test_whatsapp_move_gets_nothing(self):
        engine, _db, _sent, _room = _learned_engine()
        try:
            mixin = _mixin(engine)
            chat = ChatRef(platform="whatsapp", chat_id="2347030000000",
                           kind="dm")
            self.assertIsNone(mixin._game_move_reply_keyboard(chat))
        finally:
            engine.shutdown()

    def test_ended_game_hides_the_menu(self):
        engine, _db, _sent, _room = _learned_engine()
        try:
            mixin = _mixin(engine)
            chat = ChatRef(platform="telegram", chat_id="5478650254",
                           kind="dm")
            self.assertIsNotNone(mixin._game_move_reply_keyboard(chat))
            engine.quit(DM_KEY)
            self.assertIsNone(engine.live(DM_KEY))
            self.assertEqual(mixin._game_move_reply_keyboard(chat), [])
        finally:
            engine.shutdown()

    def test_command_reply_hides_on_quit_only_when_plain(self):
        engine, _db, _sent, _room = _learned_engine()
        try:
            mixin = _mixin(engine)
            chat = ChatRef(platform="telegram", chat_id="5478650254",
                           kind="dm")
            message = SimpleNamespace(chat=chat)
            quit_cmd = SimpleNamespace(kind="game", tail="quit", arg="")
            engine.quit(DM_KEY)
            self.assertEqual(
                mixin._game_command_reply_keyboard(
                    message, "game over.", quit_cmd), [])
            # A buttoned reply never carries the keyboard — the
            # buttons win the one-keyboard rule.
            from nomorals.social.chat.tgbot_buttons import actionable
            self.assertIsNone(mixin._game_command_reply_keyboard(
                message, actionable("game over.", [[("x", "y")]]),
                quit_cmd))
            # A non-game command with no live room leaves it alone.
            other = SimpleNamespace(kind="skill", tail="", arg="")
            self.assertIsNone(mixin._game_command_reply_keyboard(
                message, "skills…", other))
        finally:
            engine.shutdown()


if __name__ == "__main__":
    unittest.main()
