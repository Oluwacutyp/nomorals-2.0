"""Dump-3 defect 1: GearStore has no `loadout` — /stats records a failure
on every view and shows zero gear bonuses.

``_control_stats`` calls ``gs.loadout(player.key)`` but GearStore never
had the method (it arrived in the dual-cast/RPG commit against a method
that was never built). The except swallows it, so the sheet renders —
with the bonuses stuck at zero and a failure logged each time.
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games.engine import GameEngine
from nomorals.games.gear import GearStore
from nomorals.games.players import Player
from nomorals.games.stats import gear_stat_bonuses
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


def _player(engine, uid="456", name="Ada"):
    return Player.from_sender("telegram", uid, name)


def _text(reply):
    return getattr(reply, "text", reply) or ""


class GearLoadoutTests(unittest.TestCase):
    def test_loadout_returns_stat_shape(self):
        # Warlord's Belt (rare) carries +4 strength in the catalog.
        engine, _, _ = _make()
        p = _player(engine)
        gs = GearStore(engine.db)
        inst = gs.grant(p.key, "warlord_belt_rare")
        ok, _ = gs.equip(p.key, inst.id)
        self.assertTrue(ok, "equip must land")
        loadout = gs.loadout(p.key)
        self.assertEqual(loadout["trinket"]["stat_strength"], 4)
        self.assertEqual(loadout["trinket"]["stat_stamina"], 0)
        self.assertEqual(gear_stat_bonuses(loadout)["strength"], 4)

    def test_loadout_empty_when_nothing_equipped(self):
        engine, _, _ = _make()
        p = _player(engine)
        gs = GearStore(engine.db)
        self.assertEqual(gs.loadout(p.key), {})
        self.assertEqual(
            gear_stat_bonuses(gs.loadout(p.key)),
            {"strength": 0, "stamina": 0, "mana": 0, "intelligence": 0})

    def test_loadout_ignores_unequipped_and_broken(self):
        engine, _, _ = _make()
        p = _player(engine)
        gs = GearStore(engine.db)
        gs.grant(p.key, "warlord_belt_rare")  # owned, never worn
        self.assertEqual(gs.loadout(p.key), {})

    def test_control_stats_shows_gear_bonus(self):
        engine, _, stub = _make()
        p = _player(engine)
        gs = GearStore(engine.db)
        inst = gs.grant(p.key, "warlord_belt_rare")
        ok, _ = gs.equip(p.key, inst.id)
        self.assertTrue(ok)
        text = _text(RuntimeGamesMixin._control_stats(stub, "", player=p))
        self.assertIn("gear", text)
        self.assertNotIn("games are off", text)

    def test_mirror_carries_stat_keys(self):
        # The battle mirror must carry the same stat_* keys, or the
        # fighter setup folds zero gear bonuses into every fight.
        engine, _, _ = _make()
        p = _player(engine)
        gs = GearStore(engine.db)
        inst = gs.grant(p.key, "warlord_belt_rare")
        ok, _ = gs.equip(p.key, inst.id)
        self.assertTrue(ok)
        room = SimpleNamespace(humans=[p], state={})
        engine._mirror_player(room, p)
        worn = room.state["loadout"][p.key]
        self.assertEqual(worn["trinket"]["stat_strength"], 4)
        self.assertEqual(gear_stat_bonuses(worn)["strength"], 4)
