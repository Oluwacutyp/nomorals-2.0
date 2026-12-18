"""Implementation slice 39 — three new engine games: UNO, clicker/idle,
guess-the-song (listening-party game).

One class per game plus the wiring (registry, commands, quests,
deepening, party bridge) and a scripted play-through per game —
no game is claimed working without being run.
"""
from __future__ import annotations

import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.games.deepening import (
    clicker_load, clicker_save, jackpot_pot, rivalry_record,
)
from nomorals.games.engine import GameEngine, game_modes
from nomorals.games.game_quests import quests_for
from nomorals.games.games.arcade import (
    CLICKER_UPGRADES, ClickerGame, clicker_upgrade_cost,
)
from nomorals.games.games.cards import (
    UnoGame, build_uno_deck, uno_card_points,
)
from nomorals.games.games.easy import (
    GUESS_SONG_BANK, GuessSongGame, install_guesssong_party_bridge,
)
from nomorals.games import ghosts as ghosts_mod
from nomorals.games import invent as invent_mod
from nomorals.games import tournaments as tourn_mod
from nomorals.games import tournaments_seasons as seasons_mod
from nomorals.games.players import Player
from nomorals.social.chat.control import (
    GAME_ALIASES, GAME_COMMANDS, PUBLIC_GAME_COMMANDS,
)
from nomorals.storage.db import Database

ANA = Player.from_sender("telegram", "u1", "Ana")
BO = Player.from_sender("telegram", "u2", "Bo")
CY = Player.from_sender("telegram", "u3", "Cy")


class Ctx:
    def __init__(self, db: Database) -> None:
        self.db = db


def _make_engine():
    db = Database(":memory:")
    db.migrate()
    sent: list[tuple[str, str]] = []
    engine = GameEngine(Ctx(db), send=lambda c, t: sent.append((c, t)))
    return engine, db, sent


class _EngineCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        for sub in ("ghosts", "seasons", "tournaments", "invent", "async"):
            (self.tmp / sub).mkdir(parents=True, exist_ok=True)
        self._patches = [
            mock.patch.object(ghosts_mod, "ghost_dir",
                              return_value=self.tmp / "ghosts"),
            mock.patch.object(seasons_mod, "seasons_root",
                              return_value=self.tmp / "seasons"),
            mock.patch.object(tourn_mod, "tournament_dir",
                              return_value=self.tmp / "tournaments"),
            mock.patch.object(invent_mod, "invention_dir",
                              return_value=self.tmp / "invent"),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)
        self.engine, self.db, self.sent = _make_engine()

    def tearDown(self):
        try:
            self.engine.shutdown()
        except Exception:  # noqa: BLE001
            pass
        self.db.close()

    def _room(self, game, chat="local:s39", host=ANA, kind="dm", **kw):
        room, _msgs = self.engine.start(chat, game, host, kind=kind, **kw)
        return room

    def _mind(self):
        return self.engine._mind


# ── registry / wiring ──────────────────────────────────────────────────────

class RegistryTests(_EngineCase):
    def test_three_games_registered_and_listed(self):
        for name in ("uno", "clicker", "guesssong"):
            self.assertIn(name, self.engine.games)
        self.assertIn("51 total", self.engine.list_games())
        self.assertIn("uno", self.engine.list_games())
        self.assertIn("clicker", self.engine.list_games())
        self.assertIn("guesssong", self.engine.list_games())

    def test_direct_commands_and_alias(self):
        for name in ("uno", "clicker", "guesssong", "namethetune"):
            self.assertIn(name, GAME_COMMANDS)
        for name in ("uno", "clicker", "guesssong"):
            self.assertIn(name, PUBLIC_GAME_COMMANDS)
        self.assertNotIn("namethetune", PUBLIC_GAME_COMMANDS)
        self.assertEqual(GAME_ALIASES.get("namethetune"), "guesssong")

    def test_game_modes_honest(self):
        modes = {name: game_modes(game)
                 for name, game in self.engine.games.items()}
        self.assertEqual(len(modes), 51)
        self.assertEqual(modes["uno"]["difficulties"],
                         ("easy", "normal", "hard"))
        self.assertIn("stack", modes["uno"]["variants"])
        self.assertIn("fast", modes["uno"]["variants"])
        self.assertIn("quick", modes["guesssong"]["variants"])
        self.assertIn("long", modes["guesssong"]["variants"])
        self.assertFalse(modes["clicker"]["difficulty"])

    def test_bespoke_quests(self):
        for game in ("uno", "clicker", "guesssong"):
            qs = quests_for(game)
            self.assertGreaterEqual(len(qs), 2, game)
            self.assertTrue(all(q["id"].startswith(game) for q in qs),
                            game)
        # a clicker has no winner — its quests must never ask for one.
        kinds = [q["kind"] for q in quests_for("clicker")]
        self.assertNotIn("wins", kinds)


# ── UNO ────────────────────────────────────────────────────────────────────

class UnoDeckTests(unittest.TestCase):
    def test_deck_is_108_with_standard_composition(self):
        deck = build_uno_deck()
        self.assertEqual(len(deck), 108)
        self.assertEqual(deck.count("red 0"), 1)
        self.assertEqual(deck.count("red 1"), 2)
        self.assertEqual(deck.count("blue skip"), 2)
        self.assertEqual(deck.count("green draw2"), 2)
        self.assertEqual(deck.count("wild"), 4)
        self.assertEqual(deck.count("wild draw4"), 4)

    def test_card_points(self):
        self.assertEqual(uno_card_points("red 7"), 7)
        self.assertEqual(uno_card_points("blue skip"), 20)
        self.assertEqual(uno_card_points("yellow reverse"), 20)
        self.assertEqual(uno_card_points("green draw2"), 20)
        self.assertEqual(uno_card_points("wild"), 50)
        self.assertEqual(uno_card_points("wild draw4"), 50)


class UnoRulesTests(_EngineCase):
    def _uno_room(self, chat="local:uno1", kind="dm", **kw):
        return self._room("uno", chat, kind=kind, **kw)

    def _set_table(self, room, hands, top, color=None, pending=0,
                   stack_kind=None, draw=None):
        s = room.state
        s["hands"] = dict(hands)
        s["discard"] = [top]
        s["color"] = color or top.split(None, 1)[0]
        s["pending"] = pending
        s["stack_kind"] = stack_kind
        if draw is not None:
            # slice 71: rig the draw pile too — tests whose pin
            # depends on what the next seat draws must not inherit
            # setup's entropy-shuffled pile (see test_skip_jumps_a_seat).
            s["draw"] = list(draw)
        room.turn = 0

    def test_setup_deals_seven_and_flips_a_number(self):
        room = self._uno_room()
        s = room.state
        self.assertEqual(len(s["hands"][ANA.key]), 7)
        self.assertTrue(s["discard"][-1].split(None, 1)[1].isdigit())
        self.assertEqual(len(s["draw"]), 108 - 7 * 3 - 1)

    def test_fast_variant_deals_five(self):
        room = self._uno_room("local:uno-fast", variant="fast")
        self.assertEqual(len(room.state["hands"][ANA.key]), 5)

    def test_matching_colour_and_face_play(self):
        room = self._uno_room()
        ai1 = room.players[1]
        self._set_table(room, {ANA.key: ["red 5", "blue 3"],
                               ai1.key: ["yellow 1"]},
                        "red 9")
        out = self.engine.move("local:uno1", "red 5 uno", ANA)
        self.assertTrue(any("red 5" in o for o in out))
        self.assertEqual(room.state["hands"][ANA.key], ["blue 3"])

    def test_non_matching_card_rejected(self):
        room = self._uno_room()
        self._set_table(room, {ANA.key: ["blue 3", "green 4"]}, "red 9")
        out = self.engine.move("local:uno1", "blue 3", ANA)
        self.assertTrue(any("doesn't play" in o for o in out))
        self.assertEqual(len(room.state["hands"][ANA.key]), 2)

    def test_card_not_held_rejected(self):
        room = self._uno_room()
        self._set_table(room, {ANA.key: ["blue 3"]}, "red 9")
        out = self.engine.move("local:uno1", "red 5", ANA)
        self.assertTrue(any("don't hold" in o for o in out))

    def test_wild_needs_a_colour_then_sets_it(self):
        room = self._uno_room()
        self._set_table(room, {ANA.key: ["wild", "blue 3"]}, "red 9")
        out = self.engine.move("local:uno1", "wild", ANA)
        self.assertTrue(any("needs a colour" in o for o in out))
        out = self.engine.move("local:uno1", "wild blue uno", ANA)
        # the play itself names the colour it sets; the table
        # colour afterwards is the next seat's to change (a house
        # wild drawn during the pump may recolour it), so the
        # move's own message — not post-pump state — is the proof.
        self.assertTrue(any("wild** → blue" in o for o in out))

    def test_forgot_uno_costs_two(self):
        room = self._uno_room()
        self._set_table(room, {ANA.key: ["red 5", "blue 3"]}, "red 9")
        out = self.engine.move("local:uno1", "red 5", ANA)
        self.assertTrue(any("forgot to call UNO" in o for o in out))
        self.assertEqual(len(room.state["hands"][ANA.key]), 3)

    def test_uno_call_avoids_penalty(self):
        room = self._uno_room()
        self._set_table(room, {ANA.key: ["red 5", "blue 3"]}, "red 9")
        out = self.engine.move("local:uno1", "red 5 uno", ANA)
        self.assertTrue(any("UNO!" in o for o in out))
        self.assertEqual(len(room.state["hands"][ANA.key]), 1)

    def test_skip_jumps_a_seat(self):
        room = self._uno_room()
        h1, h2 = room.players[1], room.players[2]
        # slice 71: the draw pile is rigged too, not just the hands.
        # _set_table used to leave setup's entropy-shuffled pile in
        # place, and this test's pin — House 1 never acts — only
        # holds when the card House 2 draws does NOT play. A drawn
        # skip/reverse plays at once and legitimately brings House 1
        # in: the baseline probe found seeds 6, 9, 16, 23, 54 failing
        # exactly that way (seed 6: House 2 drew 'yellow skip',
        # played it, House 1 played 'yellow 1'). Cards pop from the
        # end of the pile: the first two go to Ana's forgotten-UNO
        # penalty, the third is House 2's draw — all three
        # unplayable against top 'red skip' (not red, not a skip,
        # not wild), so House 2 just draws and the turn passes back.
        self._set_table(room, {ANA.key: ["red skip", "blue 3"],
                               h1.key: ["yellow 1"],
                               h2.key: ["green 2"]},
                        "red 9",
                        draw=["blue 3", "green 4", "yellow 5",
                              "blue 7", "green 8"])
        out = self.engine.move("local:uno1", "red skip", ANA)
        # the skipped seat never acts; the seat after it draws (its
        # only card doesn't match) instead.
        self.assertFalse(any("House 1" in o for o in out))
        self.assertTrue(any("House 2 draws a card" in o for o in out))

    def test_reverse_flips_direction(self):
        room = self._uno_room()
        self._set_table(room, {ANA.key: ["red reverse", "blue 3"]},
                        "red 9")
        self.engine.move("local:uno1", "red reverse", ANA)
        self.assertEqual(room.state["direction"], -1)

    def test_reverse_is_skip_with_two_players(self):
        room = self._uno_room()
        # drop one AI seat: a 2-player table.
        room.players = room.players[:2]
        room.turn = 0
        self._set_table(room, {ANA.key: ["red reverse", "blue 3"],
                               room.players[1].key: ["yellow 1"]},
                        "red 9")
        out = self.engine.move("local:uno1", "red reverse", ANA)
        self.assertEqual(room.state["direction"], -1)
        # the mover goes again — no AI play in the reply.
        self.assertFalse(any("plays" in o and "House" in o for o in out))
        self.assertEqual(room.current.key, ANA.key)

    def test_draw2_pends_and_next_draws(self):
        room = self._uno_room()
        h1 = room.players[1]
        self._set_table(room, {ANA.key: ["red draw2", "blue 3"],
                               h1.key: ["yellow 1"]},
                        "red 9")
        out = self.engine.move("local:uno1", "red draw2", ANA)
        self.assertTrue(any("owes 2" in o for o in out))
        self.assertTrue(any("draws the 2 owed" in o for o in out))
        self.assertEqual(len(room.state["hands"][h1.key]), 3)

    def test_wild_draw4_pends_four_and_sets_colour(self):
        room = self._uno_room()
        h1 = room.players[1]
        self._set_table(room, {ANA.key: ["wild draw4", "blue 3"],
                               h1.key: ["yellow 1"]},
                        "red 9")
        out = self.engine.move("local:uno1", "wild draw4 green", ANA)
        self.assertEqual(room.state["color"], "green")
        self.assertTrue(any("draws the 4 owed" in o for o in out))
        self.assertEqual(len(room.state["hands"][h1.key]), 5)

    def test_stack_variant_stacks_draw2(self):
        room = self._uno_room("local:uno-stack", variant="stack")
        self._set_table(room, {ANA.key: ["blue draw2", "green 4"]},
                        "red draw2", pending=2, stack_kind="draw2")
        out = self.engine.move("local:uno-stack", "blue draw2", ANA)
        # the pile grows to 4 on Ana's play (the next seat then
        # takes or stacks it during the AI pump).
        self.assertTrue(any("owes 4" in o for o in out))

    def test_classic_variant_cannot_stack(self):
        room = self._uno_room()
        self._set_table(room, {ANA.key: ["blue draw2", "green 4"]},
                        "red draw2", pending=2, stack_kind="draw2")
        out = self.engine.move("local:uno1", "blue draw2", ANA)
        # rejected: the owed pile stands, and the turn passes (the
        # engine advances after every move, valid or not) so the
        # next seat takes the 2.
        self.assertTrue(any("you owe 2" in o for o in out))

    def test_draw_takes_pending_and_ends_turn(self):
        room = self._uno_room()
        self._set_table(room, {ANA.key: ["blue 3", "green 4"]},
                        "red draw2", pending=2, stack_kind="draw2")
        out = self.engine.move("local:uno1", "draw", ANA)
        self.assertTrue(any("draws the 2 owed" in o for o in out))
        self.assertEqual(len(room.state["hands"][ANA.key]), 4)
        self.assertEqual(room.state["pending"], 0)

    def test_hands_are_secret(self):
        room = self._uno_room()
        game = self.engine.games["uno"]
        shared = game.view_state(room)
        self.assertNotIn("hands", shared)
        mine = game.view_state(room, viewer_key=ANA.key)
        self.assertEqual(set(mine["hands"]), {ANA.key})

    def test_describe_options_are_all_playable(self):
        room = self._uno_room()
        game = self.engine.games["uno"]
        self._set_table(room, {ANA.key: ["red 5", "blue 3", "wild"]},
                        "red 9")
        for opt in game.describe_options(room):
            if opt == "draw":
                continue
            kind, card, colour, _u = game._parse_move(opt)
            self.assertEqual(kind, "card")
            self.assertTrue(game._playable(room, card), opt)

    def test_group_win_sets_deepening_markers_and_pays(self):
        room, _ = self.engine.start(
            "local:uno-win", "uno", ANA, kind="group", players=[BO])
        h1, h2 = room.players[2], room.players[3]
        self._set_table(room, {ANA.key: ["red 5"],
                               BO.key: ["blue 7", "green 3"],
                               h1.key: ["yellow 1", "red 2"],
                               h2.key: ["blue 9", "green 8"]},
                        "red 9")
        # slice 47: the match is a race (default 500), so a 30-point
        # hand alone no longer ends it — pin the target at the
        # hand's own value so this hand still closes the match.
        room.state["points_target"] = 30
        before = self.engine.store.get_for(ANA).coins
        out = self.engine.move("local:uno-win", "red 5 uno", ANA)
        self.assertTrue(room.state["done"])
        self.assertEqual(room.state["winner_key"], ANA.key)
        self.assertTrue(room.state.get("ladder"))
        self.assertEqual(room.state.get("jackpot_contrib"), 5)
        self.assertTrue(room.state.get("jackpot_win"))
        self.assertEqual(room.state.get("rivalry", {}).get("a"), ANA.key)
        self.assertEqual(room.state.get("rivalry", {}).get("b"), BO.key)
        # hand points: Bo 10 + H1 3 + H2 17 = 30.
        self.assertEqual(room.state["scores"][ANA.key], 30)
        rec = rivalry_record(self.db, "local:uno-win", "uno",
                             ANA.key, BO.key)
        self.assertEqual(rec["a_wins"], 1)
        self.assertEqual(jackpot_pot(self.db, "local:uno-win", "uno"), 0)
        after = self.engine.store.get_for(ANA).coins
        self.assertGreater(after, before)
        self.assertTrue(any("wins UNO" in o for o in out))

    def test_full_game_playthrough(self):
        room = self._uno_room("local:uno-full")
        room._rng_instance = random.Random(39)
        game = self.engine.games["uno"]
        for _ in range(600):
            if room.status == "finished":
                break
            self.assertIsNotNone(room.current)
            opts = game.describe_options(room)
            self.assertTrue(opts)
            self.engine.move("local:uno-full", opts[0], room.current)
        self.assertEqual(room.status, "finished")
        self.assertTrue(room.state["done"])
        self.assertIsNotNone(room.state.get("winner_key"))


# ── clicker ────────────────────────────────────────────────────────────────

class ClickerTests(_EngineCase):
    def _clicker_room(self, chat="local:click1"):
        return self._room("clicker", chat)

    def test_tap_earns_and_combo_builds(self):
        room = self._clicker_room()
        for _ in range(3):
            self.engine.move("local:click1", "tap", ANA)
        self.assertEqual(room.state["bank"][ANA.key], 3)
        self.assertEqual(room.state["taps"][ANA.key], 3)

    def test_fast_combo_pays_more_per_tap(self):
        room = self._clicker_room()
        import time as _time
        # a tap inside the window keeps the combo going: power
        # 1 × (1 + 0.05×21) = 2.05 → 2 coins.
        room.state["combo"][ANA.key] = {"n": 20, "at": _time.time()}
        out = self.engine.move("local:click1", "tap", ANA)
        self.assertTrue(any("+2" in o for o in out))

    def test_buy_upgrades_with_bank(self):
        room = self._clicker_room()
        s = room.state
        s["bank"][ANA.key] = 100
        s["last_accrue"][ANA.key] = 9999999999.0
        out = self.engine.move("local:click1", "buy autoclicker", ANA)
        self.assertTrue(any("autoclicker" in o for o in out))
        self.assertEqual(s["upgrades"][ANA.key]["autoclicker"], 1)
        self.assertEqual(s["bank"][ANA.key], 0)

    def test_buy_without_bank_refused(self):
        room = self._clicker_room()
        out = self.engine.move("local:click1", "buy mine", ANA)
        self.assertTrue(any("not enough" in o for o in out))
        self.assertNotIn("mine", room.state["upgrades"].get(ANA.key, {}))

    def test_buy_max_spends_what_it_can(self):
        room = self._clicker_room()
        s = room.state
        s["bank"][ANA.key] = 1000
        s["last_accrue"][ANA.key] = 9999999999.0
        out = self.engine.move("local:click1", "buy max autoclicker", ANA)
        # 100 + 160 + 256 + 409 = 925 for 4 levels, 75 left.
        self.assertEqual(s["upgrades"][ANA.key]["autoclicker"], 4)
        self.assertEqual(s["bank"][ANA.key], 75)
        self.assertTrue(any("×4" in o for o in out))

    def test_upgrade_costs_grow(self):
        self.assertEqual(clicker_upgrade_cost("finger", 0), 50)
        self.assertEqual(clicker_upgrade_cost("finger", 1), 80)
        self.assertEqual(clicker_upgrade_cost("mine", 0), 10000)
        self.assertIn("mine", CLICKER_UPGRADES)

    def test_idle_income_accrues_on_collect(self):
        room = self._clicker_room()
        s = room.state
        s["upgrades"][ANA.key] = {"autoclicker": 1}
        import time as _time
        s["last_accrue"][ANA.key] = _time.time() - 100
        out = self.engine.move("local:click1", "collect", ANA)
        self.assertEqual(s["bank"][ANA.key], 100)
        self.assertTrue(any("100" in o for o in out))

    def test_prestige_needs_bank_and_resets(self):
        room = self._clicker_room()
        s = room.state
        s["bank"][ANA.key] = 500
        out = self.engine.move("local:click1", "prestige", ANA)
        self.assertTrue(any("needs" in o for o in out))
        s["bank"][ANA.key] = 10000
        s["upgrades"][ANA.key] = {"finger": 3}
        s["last_accrue"][ANA.key] = 9999999999.0
        out = self.engine.move("local:click1", "prestige", ANA)
        self.assertTrue(any("prestiges to level 1" in o for o in out))
        self.assertEqual(s["prestige"][ANA.key], 1)
        self.assertEqual(s["bank"][ANA.key], 0)
        self.assertEqual(s["upgrades"][ANA.key], {})

    def test_cashout_pays_bank_once_and_persists(self):
        room = self._clicker_room()
        s = room.state
        s["bank"][ANA.key] = 500
        s["taps"][ANA.key] = 42
        s["upgrades"][ANA.key] = {"finger": 2}
        s["last_accrue"][ANA.key] = 9999999999.0
        before = self.engine.store.get_for(ANA).coins
        out = self.engine.move("local:click1", "cashout", ANA)
        self.assertEqual(room.status, "finished")
        after = self.engine.store.get_for(ANA).coins
        self.assertGreaterEqual(after - before, 500)
        # the bank paid out once: the saved row holds an empty bank
        # with the upgrades and taps carried on.
        saved = clicker_load(self.db, "local:click1", ANA.key)
        self.assertIsNotNone(saved)
        self.assertEqual(saved["bank"], 0)
        self.assertEqual(saved["taps"], 42)
        self.assertEqual(saved["upgrades"], {"finger": 2})
        self.assertTrue(any("cashes out" in o for o in out))

    def test_persistence_roundtrip_and_offline_income(self):
        import time as _time
        now = _time.time()
        clicker_save(self.db, "local:click2", ANA.key, {
            "bank": 100, "taps": 10, "upgrades": {"autoclicker": 1},
            "prestige": 0, "last_seen": now - 3600})
        room, msgs = self.engine.start(
            "local:click2", "clicker", ANA, kind="dm")
        # restored bank 100 + 3600s × 1/sec offline income.
        self.assertEqual(room.state["bank"][ANA.key], 3700)
        self.assertEqual(room.state["offline_gains"][ANA.key], 3600)
        self.assertEqual(room.state["upgrades"][ANA.key],
                         {"autoclicker": 1})
        self.assertTrue(any("while away" in m for m in msgs))

    def test_offline_hours_knob_caps_accrual(self):
        import os
        import time as _time
        now = _time.time()
        clicker_save(self.db, "local:click3", ANA.key, {
            "bank": 100, "taps": 0, "upgrades": {"autoclicker": 1},
            "prestige": 0, "last_seen": now - 7200})
        with mock.patch.dict(os.environ,
                             {"NM_GAMES_CLICKER_OFFLINE_HOURS": "1"}):
            room = self._clicker_room("local:click3")
        # 1h cap: 100 + 3600, not 100 + 7200.
        self.assertEqual(room.state["bank"][ANA.key], 3700)

    def test_quit_also_cashes_out(self):
        room = self._clicker_room("local:click4")
        s = room.state
        s["bank"][ANA.key] = 250
        s["last_accrue"][ANA.key] = 9999999999.0
        before = self.engine.store.get_for(ANA).coins
        self.engine.quit("local:click4")
        self.assertEqual(room.status, "finished")
        self.assertGreaterEqual(
            self.engine.store.get_for(ANA).coins - before, 250)


# ── guess-the-song ─────────────────────────────────────────────────────────

class _FakeBridge:
    """A live party with two queued tracks, capturing fold-ins."""

    def __init__(self):
        self.recorded: dict[str, int] | None = None
        self.tracks = [{"title": "Party Anthem", "artist": "DJ Test"},
                       {"title": "Second Song", "artist": "DJ Test"}]

    def live_tracks(self, chat_key):
        return list(self.tracks)

    def record_scores(self, chat_key, scores):
        self.recorded = dict(scores)


class GuessSongTests(_EngineCase):
    def setUp(self):
        super().setUp()
        self._bridge = _FakeBridge()
        install_guesssong_party_bridge(self._bridge)
        self.addCleanup(lambda: install_guesssong_party_bridge(None))

    def _guess_room(self, chat="local:gs1", **kw):
        return self._room("guesssong", chat, **kw)

    def _mute_ai(self, room):
        """Sit the AI seats out for the round: their pumps then
        pass without ending rounds, so single-round tests are
        deterministic."""
        for p in room.players:
            if p.is_ai:
                room.state.setdefault("out", []).append(p.key)

    def _answer(self, room):
        song = room.state["songs"][int(room.state["round"] or 0)]
        return song["title"]

    def test_setup_is_five_bank_rounds(self):
        install_guesssong_party_bridge(None)
        room = self._guess_room()
        s = room.state
        self.assertEqual(s["rounds"], 5)
        self.assertEqual(len(s["songs"]), 5)
        self.assertFalse(s["party_live"])
        self.assertEqual(len({x["title"] for x in s["songs"]}), 5)

    def test_clue_shows_mask_initials_year_genre(self):
        install_guesssong_party_bridge(None)
        room = self._guess_room()
        game = self.engine.games["guesssong"]
        clue = game._clue_text(room)
        song = room.state["songs"][0]
        self.assertIn("_", clue)
        self.assertIn(str(song["year"]), clue)
        self.assertIn(song["genre"], clue)

    def test_title_scores_100_plus_speed(self):
        room = self._guess_room()
        self._mute_ai(room)
        out = self.engine.move("local:gs1", self._answer(room), ANA)
        pts = room.state["scores"][ANA.key]
        self.assertGreaterEqual(pts, 100)
        self.assertLessEqual(pts, 150)
        self.assertTrue(any("got the title" in o for o in out))

    def test_artist_scores_40_plus_speed(self):
        room = self._guess_room()
        self._mute_ai(room)
        song = room.state["songs"][0]
        artist = song["artist"].split(" ft.")[0]
        self.engine.move("local:gs1", artist, ANA)
        pts = room.state["scores"][ANA.key]
        self.assertGreaterEqual(pts, 40)
        self.assertLessEqual(pts, 90)

    def test_title_and_artist_scores_150_plus_speed(self):
        room = self._guess_room()
        self._mute_ai(room)
        song = room.state["songs"][0]
        guess = f"{song['title']} {song['artist'].split(' ft.')[0]}"
        self.engine.move("local:gs1", guess, ANA)
        pts = room.state["scores"][ANA.key]
        self.assertGreaterEqual(pts, 150)

    def test_wrong_guesses_sit_you_out(self):
        room = self._guess_room()
        self._mute_ai(room)
        self.engine.move("local:gs1", "definitely not a song", ANA)
        self.assertEqual(room.state["attempts"][ANA.key], 1)
        out = self.engine.move("local:gs1", "still not a song", ANA)
        # two misses: Ana sits the round out — and with nobody left
        # the round reveals and advances, resetting the per-round
        # lists, so the message (not the reset state) is the proof.
        self.assertTrue(any("two misses" in o for o in out))
        self.assertGreaterEqual(int(room.state["round"]), 1)

    def test_hint_reveals_and_discounts(self):
        room = self._guess_room()
        self._mute_ai(room)
        out = self.engine.move("local:gs1", "hint", ANA)
        self.assertEqual(room.state["tier"], 1)
        self.assertTrue(any("first letters" in o for o in out))
        self.engine.move("local:gs1", self._answer(room), ANA)
        pts = room.state["scores"][ANA.key]
        # one hint: (100 + speed ≤ 50) × 0.75 ≤ 112.
        self.assertLessEqual(pts, 112)
        self.assertGreaterEqual(pts, 75)

    def test_pass_sits_round_out(self):
        # a group table: Ana passes while Bo is still active, so
        # the round goes on and her pass stays on the record. (In
        # a DM the pass would leave nobody active and the round
        # would end — that's test_round_ends_when_everyone_out.)
        room, _ = self.engine.start(
            "local:gs-pass", "guesssong", ANA, kind="group",
            players=[BO])
        self._mute_ai(room)
        out = self.engine.move("local:gs-pass", "pass", ANA)
        self.assertIn(ANA.key, room.state["passed"])
        self.assertTrue(any("sits this round out" in o for o in out))

    def test_round_ends_when_everyone_out(self):
        room = self._guess_room()
        self._mute_ai(room)
        self.engine.move("local:gs1", "wrong one", ANA)
        out = self.engine.move("local:gs1", "wrong two", ANA)
        # Ana is out and the AI seats are muted: nobody left, so
        # the round reveals and advances (the AI pump may end the
        # next round too, so the round is at least 1).
        self.assertTrue(any("it was" in o for o in out))
        self.assertGreaterEqual(int(room.state["round"]), 1)

    def test_party_tracks_seed_rounds(self):
        room = self._guess_room()
        s = room.state
        self.assertTrue(s["party_live"])
        self.assertEqual(s["songs"][0]["title"], "Party Anthem")
        self.assertEqual(s["songs"][0]["source"], "party")
        self.assertEqual(s["songs"][1]["title"], "Second Song")
        self.assertEqual(len(s["songs"]), 5)

    def test_full_game_playthrough_and_party_foldin(self):
        room, _ = self.engine.start(
            "local:gs-full", "guesssong", ANA, kind="group",
            players=[BO])
        game = self.engine.games["guesssong"]
        for _ in range(60):
            if room.status == "finished":
                break
            cur = room.current
            self.assertIsNotNone(cur)
            song = room.state["songs"][int(room.state["round"] or 0)]
            self.engine.move("local:gs-full", song["title"], cur)
        self.assertEqual(room.status, "finished")
        self.assertTrue(room.state["done"])
        self.assertEqual(int(room.state["round"]), 5)
        total = sum(room.state["scores"].values())
        self.assertGreater(total, 0)
        # the humans' scores folded into the live party's ledger
        # (the AI seat's points stay at the table, not the party).
        humans_total = sum(
            int(room.state["scores"].get(p.key, 0))
            for p in room.players if not p.is_ai)
        self.assertIsNotNone(self._bridge.recorded)
        self.assertEqual(sum(self._bridge.recorded.values()),
                         humans_total)
        self.assertTrue(room.state.get("ladder"))

    def test_streak_bonus_grows(self):
        room = self._guess_room()
        self._mute_ai(room)
        # win two rounds in a row; the second pays a streak bonus.
        self.engine.move("local:gs1", self._answer(room), ANA)
        self.assertEqual(room.state["streaks"][ANA.key], 1)
        pts1 = room.state["scores"][ANA.key]
        self.engine.move("local:gs1", self._answer(room), ANA)
        self.assertEqual(room.state["streaks"][ANA.key], 2)
        pts2 = room.state["scores"][ANA.key]
        # second win: 100 + speed + 10 streak bonus, so ≥ 110.
        self.assertGreaterEqual(pts2 - pts1, 110)


if __name__ == "__main__":
    unittest.main()
