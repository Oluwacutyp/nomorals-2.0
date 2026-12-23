"""Skill-learned message carries its own buttons (arena-skill-buttons).

After ``/skill learn``, the reply's keyboard must be the message's own
next-actions — Upgrade / Cast in Arena / Title / My skills — never the
generic Rematch / Next / Leaderboard strip the game fallback pastes on
every game output. The fight-result keyboard is unchanged, and the
adaptive ``game`` handler renders a payload's declared actions when
one is present (the shared seam: any game message can carry its own
actions the same way).
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games.engine import GameEngine
from nomorals.games.players import Player
from nomorals.games.titles import TitleStore
from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for
from nomorals.social.chat.tgbot_buttons import buttons_for_text
from nomorals.storage.db import Database


class Ctx:
    def __init__(self, db: Database) -> None:
        self.db = db


def _make():
    db = Database(":memory:")
    db.migrate()
    engine = GameEngine(Ctx(db), send=lambda chat, text: None)
    stub = SimpleNamespace(context=SimpleNamespace())
    stub._game_engine = lambda: engine
    return engine, db, stub


def _player(engine, uid="456", name="Ada", coins=0, xp=0):
    p = Player.from_sender("telegram", uid, name)
    if coins:
        engine.store.add_coins(p, coins, "test")
    if xp:
        engine.store.add_xp(p.key, xp)
    return p


def _learn(stub, engine, slug, coins, xp):
    p = _player(engine, coins=coins, xp=xp)
    reply = RuntimeGamesMixin._control_skills(
        stub, f"learn {slug}", player=p)
    return p, reply


def _labels(reply):
    kb = getattr(reply, "buttons", None) or []
    return [label for row in kb for label, _ in row]


def _callbacks(reply):
    kb = getattr(reply, "buttons", None) or []
    return [data for row in kb for _, data in row]


class SkillLearnButtonsTests(unittest.TestCase):
    def test_slaying_force_keyboard_exact(self):
        engine, _, stub = _make()
        _, reply = _learn(stub, engine, "slaying_force", 5375, 2700)
        self.assertIn("learned 𝒮𝓁𝒶𝓎𝒾𝓃ℊ ℱℴ𝓇𝒸ℯ!", reply.text)
        # coins render 🪙 (owner order 2026-12-03) — the "375c"
        # form is the replaced state, not the format.
        self.assertIn("🪙 𝟛𝟟𝟝 left", reply.text)
        self.assertEqual(getattr(reply, "buttons", None), [
            [("⬆️ Upgrade Slaying Force (🪙 9000)",
              "skill upgrade slaying_force"),
             ("⚔️ Cast in Arena", "game arena")],
            [("👑 Cutyp's Heir", "title set cutyps_heir"),
             ("🥋 My skills", "skill")],
        ])

    def test_learn_keyboard_has_no_generic_strip(self):
        engine, _, stub = _make()
        _, reply = _learn(stub, engine, "slaying_force", 5375, 2700)
        labels = _labels(reply)
        # Non-vacuous: the keyboard must exist first — an empty
        # keyboard would pass the absence checks for nothing.
        self.assertTrue(labels, "learn reply carries no keyboard at all")
        self.assertFalse(any("Rematch" in lb for lb in labels),
                         labels)
        self.assertNotIn("Next", labels)
        self.assertNotIn("Leaderboard", labels)

    def test_dragon_punch_learn_has_no_title_button(self):
        engine, _, stub = _make()
        _, reply = _learn(stub, engine, "dragon_punch", 500, 200)
        # coin amounts wear 🪙 (owner order 2026-12-03) — "(1500c)"
        # is the replaced form, not the format.
        self.assertEqual(getattr(reply, "buttons", None), [
            [("⬆️ Upgrade Dragon Punch (🪙 1500)",
              "skill upgrade dragon_punch"),
             ("⚔️ Cast in Arena", "game arena")],
            [("🥋 My skills", "skill")],
        ])

    def test_passive_learn_has_only_my_skills(self):
        engine, _, stub = _make()
        _, reply = _learn(stub, engine, "iron_skin", 400, 60)
        self.assertIn("learned ℐ𝓇ℴ𝓃 𝒮𝓀𝒾𝓃!", reply.text)
        self.assertEqual(getattr(reply, "buttons", None), [
            [("🥋 My skills", "skill")],
        ])


class SkillLearnButtonFlowTests(unittest.TestCase):
    def test_upgrade_button_fails_honestly_when_broke(self):
        engine, _, stub = _make()
        # Level 13 (4680 XP) so the failure is the purse, not the
        # level gate: the tap must say what it costs and what he has.
        p, _ = _learn(stub, engine, "slaying_force", 5375, 4680)
        out = RuntimeGamesMixin._control_skills(
            stub, "upgrade slaying_force", player=p)
        # coin amounts wear 🪙 (owner order 2026-12-03); key
        # numbers render double-struck per the font map (format
        # sweep) — the cost is the same 9000, the purse the same 375.
        self.assertIn("🪙 𝟡𝟘𝟘𝟘", str(out))
        self.assertIn("🪙 𝟛𝟟𝟝", str(out))
        self.assertEqual(engine.store.get_for(p).coins, 375)

    def test_upgrade_button_succeeds_when_affordable(self):
        engine, _, stub = _make()
        # level 13 (4680 XP) + 5000 learn + 9000 upgrade.
        p, _ = _learn(stub, engine, "slaying_force", 14000, 4680)
        out = RuntimeGamesMixin._control_skills(
            stub, "upgrade slaying_force", player=p)
        self.assertIn("𝒮𝓁𝒶𝓎𝒾𝓃ℊ ℱℴ𝓇𝒸ℯ: 𝒮ℯ𝓋ℯ𝓇", str(out))

    def test_cast_button_starts_an_arena_fight(self):
        engine, _, stub = _make()
        p, _ = _learn(stub, engine, "slaying_force", 5375, 2700)
        out = RuntimeGamesMixin._control_game(
            stub, "arena", "local:arena1", player=p, kind="dm")
        live = engine.live("local:arena1")
        self.assertIsNotNone(live)
        self.assertEqual(live.game, "arena")
        self.assertIsNotNone(str(out))
        engine.quit("local:arena1")

    def test_title_button_equips_the_unlocked_title(self):
        engine, _, stub = _make()
        p, _ = _learn(stub, engine, "slaying_force", 5375, 2700)
        out = RuntimeGamesMixin._control_titles(
            stub, "set cutyps_heir", player=p)
        # the equip reply opens with the centered block — the title
        # BOLD on its own line — so the assertion reads the bold
        # form from the full text, not the truncated repr.
        from nomorals.social.chat.design import bold as _bold
        text = out.text if hasattr(out, "text") else str(out)
        self.assertIn(_bold("Cutyp's Heir"), text)
        self.assertEqual(TitleStore(engine.db).active(p.key),
                         "Cutyp's Heir")

    def test_my_skills_button_lists_the_learned_skill(self):
        engine, _, stub = _make()
        p, _ = _learn(stub, engine, "slaying_force", 5375, 2700)
        out = RuntimeGamesMixin._control_skills(stub, "", player=p)
        # The list reply is an ActionableMessage now (its Learn /
        # Upgrade buttons ride it) — str() truncates its text to
        # 40 chars, so read the full text, not the repr.
        text = out.text if hasattr(out, "text") else out
        self.assertIn("𝒮𝓁𝒶𝓎𝒾𝓃ℊ ℱℴ𝓇𝒸ℯ", text)


class GameFallbackUnchangedTests(unittest.TestCase):
    def test_fight_result_keyboard_unchanged(self):
        # Hardcoded-buttons S2 fix: the settle strip is Rematch /
        # Leaderboard — Next / Arena / Expert were filler. No card
        # head here, so the rematch is plain. The strip gained a
        # Profile row (game-UX lane 2026-12-03, ask #2: the arena
        # final carries a Profile button) and an Analysis row
        # (analysis-chart ship, from:final backs to the game
        # menu) — those rows are the change, the Rematch /
        # Leaderboard pair is untouched.
        kb = buttons_for_text(
            "The House wins! 50 points and coins credited.")
        self.assertEqual(kb, [[("🔁 Rematch", "game rematch"),
                               ("🏆 Leaderboard", "game leaderboard")],
                              [("👤 Profile", "game profile"),
                               ("📊 Analysis",
                                "game analysis from:final")]])

    def test_adaptive_game_fallback_is_family_strip(self):
        # Hardcoded-buttons S1 fix: no Rematch {game} / Next /
        # Leaderboard generic strip. A game output with no
        # declared actions earns its family's own navigation
        # (arena: Arena / Proposals) plus the universal Home
        # row — never stranded, never generic.
        kb = adaptive_buttons_for(
            output_kind="game", payload={"game": "arena"})
        self.assertEqual(kb, [
            [("🏟️ Arena", "arena"), ("📋 Proposals", "proposals")],
            [("🏠 Home", "menu")],
        ])

    def test_adaptive_game_renders_declared_actions(self):
        kb = adaptive_buttons_for(
            output_kind="game",
            payload={"game": "skill", "actions": [
                ("⬆️ Upgrade Slaying Force (9000c)",
                 "skill upgrade slaying_force"),
                ("⚔️ Cast in Arena", "game arena"),
                ("👑 Cutyp's Heir", "title set cutyps_heir"),
                ("🥋 My skills", "skill"),
            ]})
        # Declared actions render in order, plus the universal
        # Home row every pushed screen carries.
        self.assertEqual(kb, [
            [("⬆️ Upgrade Slaying Force (9000c)",
              "skill upgrade slaying_force"),
             ("⚔️ Cast in Arena", "game arena")],
            [("👑 Cutyp's Heir", "title set cutyps_heir"),
             ("🥋 My skills", "skill")],
            [("🏠 Home", "menu")],
        ])


if __name__ == "__main__":
    unittest.main()
