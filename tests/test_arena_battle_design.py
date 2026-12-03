"""Arena live battle output wears the settled design system.

The per-move narration (hit lines, skill unleashes, fury/vitals lines),
the status line and the stall/pass notices render through
``nomorals.social.chat.design`` — story in italic serif, names in
script, key numbers in double-struck digits — while the numbers stay
the real numbers and the move list / commands stay plain ASCII.

Failing-first: on pristine these lines are plain text (``you lands``,
``stall 1/3``), so the styled assertions fail there and pass here.
"""

from __future__ import annotations

import unittest

from nomorals.games.engine import GameEngine
from nomorals.games.games.ambitious import BattleArenaGame
from nomorals.games.players import Player
from nomorals.social.chat.design import name as styled_name
from nomorals.social.chat.design import number as styled_number
from nomorals.social.chat.design import story as styled_story
from nomorals.storage.db import Database

CLEAN_NARRATION = (
    "The gate groans open and dust pours from the dark. "
    "Ada steps through, blade low and ready."
)

ADA = Player.from_sender("telegram", "111", "Ada")


def make_engine(suggest=None):
    db = Database(":memory:")
    db.migrate()
    sent: list[str] = []
    engine = GameEngine(
        type("Ctx", (), {"db": db})(),
        send=lambda chat, text: sent.append((chat, text)),
        suggest=suggest)
    return engine, db, sent


def start_arena(engine, key="test:battle-design"):
    room, _ = engine.start(key, "arena", ADA, kind="dm")
    return room


class HitLineTests(unittest.TestCase):
    def test_hit_line_is_story_with_real_numbers(self):
        engine, _, _ = make_engine(
            suggest=lambda prompt: CLEAN_NARRATION)
        room = start_arena(engine)
        pre_hp = int(room.state["house"]["hp"])
        msgs = engine.move("test:battle-design", "attack", ADA, kind="dm")
        joined = "\n".join(msgs)
        dealt = pre_hp - int(room.state["house"]["hp"])
        house_hp = int(room.state["house"]["hp"])
        # the narration is story (italic serif), the numbers are the
        # real numbers in double-struck digits — never restyled into
        # different values.
        self.assertIn("𝑙𝑎𝑛𝑑𝑠", joined, joined)
        self.assertIn(styled_number(dealt), joined, joined)
        self.assertIn(styled_number(house_hp), joined, joined)
        self.assertNotIn("you lands", joined, joined)
        engine.shutdown()

    def test_fury_spent_line_is_styled(self):
        engine, _, _ = make_engine(
            suggest=lambda prompt: CLEAN_NARRATION)
        start_arena(engine)
        msgs = engine.move("test:battle-design", "fury", ADA, kind="dm")
        joined = "\n".join(msgs)
        self.assertIn(
            styled_story("you're spent — fury warms up ")
            + styled_number(2) + styled_story(" turns."), joined, joined)
        # two fury strikes from the player — the house answers with
        # its own hit line too, so count the player's seat word.
        self.assertEqual(joined.count("𝑦𝑜𝑢 𝑙𝑎𝑛𝑑𝑠"), 2, joined)
        engine.shutdown()

    def test_your_turn_vitals_are_styled_numbers(self):
        engine, _, _ = make_engine(
            suggest=lambda prompt: CLEAN_NARRATION)
        room = start_arena(engine)
        msgs = engine.move("test:battle-design", "attack", ADA, kind="dm")
        joined = "\n".join(msgs)
        you = room.state["you"]
        self.assertIn("𝑦𝑜𝑢𝑟 𝑡𝑢𝑟𝑛 —", joined, joined)
        self.assertIn(
            styled_number(f"{you['hp']}/{you['max_hp']}"), joined, joined)
        if "max_mana" in you:
            self.assertIn(
                styled_number(f"{int(you.get('mana', 0))}/"
                              f"{int(you['max_mana'])}"), joined, joined)
        self.assertNotIn("your turn —", joined, joined)
        engine.shutdown()

    def test_skill_unleash_head_is_styled(self):
        engine, _, _ = make_engine(
            suggest=lambda prompt: CLEAN_NARRATION)
        room = start_arena(engine)
        from nomorals.games.skills import resolve_skill
        defn = resolve_skill("dragon_punch")
        self.assertIsNotNone(defn)
        room.state.setdefault("skills", {})[ADA.key] = ["dragon_punch"]
        room.state["you"]["max_mana"] = 100
        room.state["you"]["mana"] = 100
        msgs = engine.move("test:battle-design", "skill dragon_punch",
                           ADA, kind="dm")
        joined = "\n".join(msgs)
        # _cast_skill names the caster by seat word ("you"), not by
        # display name — the head styles that word.
        head = ("🥋 " + styled_name("you")
                + styled_story(" unleashes ")
                + styled_name(defn.name) + "!")
        self.assertIn(head, joined, joined)
        engine.shutdown()

    def test_move_list_stays_plain_ascii(self):
        # The command list is something the reader must type back —
        # the design system never styles commands.
        engine, _, _ = make_engine(
            suggest=lambda prompt: CLEAN_NARRATION)
        start_arena(engine)
        msgs = engine.move("test:battle-design", "dance", ADA, kind="dm")
        joined = "\n".join(msgs)
        self.assertIn(
            "attack · focus · fury · defend · potion · skill <name> · "
            "item <gear>.", joined, joined)
        engine.shutdown()


class StatusLineTests(unittest.TestCase):
    def test_describe_state_is_styled_with_real_numbers(self):
        game = BattleArenaGame()
        engine, _, _ = make_engine(
            suggest=lambda prompt: CLEAN_NARRATION)
        room = start_arena(engine)
        s = room.state
        expected = (
            styled_name("you") + " " + styled_number(s["you"]["hp"])
            + " HP · " + styled_name(s.get("house_name", "the house"))
            + " " + styled_number(s["house"]["hp"]) + " HP")
        if s.get("player_power") and s.get("house_power"):
            expected += (" · ⚡" + styled_number(s["player_power"])
                         + " vs " + styled_number(s["house_power"]))
        self.assertEqual(game.describe_state(room), expected)
        engine.shutdown()


class StallNoticeTests(unittest.TestCase):
    def test_stall_notice_styles_count_and_name(self):
        engine, _, sent = make_engine(
            suggest=lambda prompt: CLEAN_NARRATION)
        room = start_arena(engine)
        room.turn_started = 0.0
        engine._handle_timeout(room)
        texts = " ".join(t for _, t in sent)
        # the count is the same count, in double-struck digits; the
        # name is script. The plain "stall 1/3" is gone.
        self.assertIn("stall " + styled_number("1/3"), texts, texts)
        self.assertIn(styled_name("Ada"), texts, texts)
        self.assertNotIn("stall 1/3", texts, texts)
        # the notice words stay plain so the line still scans
        self.assertIn("turn passes", texts, texts)
        engine.shutdown()


class TickNoteTests(unittest.TestCase):
    def test_poison_burn_note_is_styled(self):
        # the start-of-turn tick notes ride the same battle output
        # (combat.tick_fighter) — story, with the real damage number.
        engine, _, _ = make_engine(
            suggest=lambda prompt: CLEAN_NARRATION)
        room = start_arena(engine)
        room.state["you"]["poison"] = {"turns": 2, "dmg": 3}
        msgs = engine.move("test:battle-design", "attack", ADA, kind="dm")
        joined = "\n".join(msgs)
        self.assertIn(styled_story("☠️ poison burns — ")
                      + styled_number(3)
                      + styled_story(" damage."), joined, joined)
        self.assertNotIn("poison burns — 3 damage", joined, joined)
        engine.shutdown()


if __name__ == "__main__":
    unittest.main()
