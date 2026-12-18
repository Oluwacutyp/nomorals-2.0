"""Implementation slice 15 — remaining per-game deepenings
(feat/games-classes-improve-slice15).

One class per deepened area: the shared deepening hook, the new
games (party, predict), every per-game deepening, the standalone
wiring (hunt chains, season pass, daily quiz, mystery rating,
pledges), and regressions for the bugs fixed along the way.
"""
from __future__ import annotations

import json
import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.games import ghosts as ghosts_mod
from nomorals.games import invent as invent_mod
from nomorals.games import tournaments as tourn_mod
from nomorals.games import tournaments_seasons as seasons_mod
from nomorals.games.daily_quiz import (
    QUIZ_WEEKDAY_CATEGORIES, deal_quiz_question, quiz_category_for,
)
from nomorals.games.deepening import (
    belt_holder, daily_streak, duel_rating, hunt_chain_info,
    jackpot_pot, liar_of_week, pledges_for, record_deepening_finish,
    record_mystery_win, reign_holder, season_pass_tiers,
    trivia_champion, weekly_boss, weekly_boss_kills,
)
from nomorals.games.economy import GEM_SHOP, GameEconomy
from nomorals.games.engine import GameEngine, game_modes
from nomorals.games.game_quests import quests_for
from nomorals.games.games.arcade import (
    ConnectFourGame, SnakeGame, TwentyFortyEightGame,
)
from nomorals.games.games.casino import BlackjackGame, RouletteGame
from nomorals.games.games.easy import PartyGame, PredictGame, WordChainGame
from nomorals.games.games.inbox import ReversiGame, _reversi_flips
from nomorals.games.games.inbox import _reversi_legal as _rev_legal
from nomorals.games.games.inbox import _reversi_count as _rev_count
from nomorals.games.games.medium import (
    KingOfHillGame, MafiaGame, MarketGame, QuizDuelGame,
)
from nomorals.games.games.pvp import DuelGame
from nomorals.games.games.puzzles import SudokuGame
from nomorals.games.games.wild import (
    BingoGame, CrapsGame, TicTacToeGame, WordleGame,
)
from nomorals.games.players import Player
from nomorals.storage.db import Database

ANA = Player.from_sender("telegram", "u1", "Ana")
BO = Player.from_sender("telegram", "u2", "Bo")
CY = Player.from_sender("telegram", "u3", "Cy")
DE = Player.from_sender("telegram", "u4", "De")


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

    def _room(self, game, chat="local:s15", host=ANA, kind="dm", **kw):
        room, _msgs = self.engine.start(chat, game, host, kind=kind, **kw)
        return room

    def _mind(self):
        return self.engine._mind


# ── shared deepening hook ──────────────────────────────────────────────────

class DeepeningHookTests(_EngineCase):
    def _fake_room(self, state, chat="tg:-1"):
        room = SimpleNamespace(
            state=dict(state), chat_key=chat,
            players=[ANA, BO], humans=[ANA, BO])
        room.player = lambda k: ANA if k == ANA.key else (
            BO if k == BO.key else None)
        return room

    def test_belt_records_and_reads_back_with_name_alias(self):
        room = self._fake_room({"belt_match": True})
        lines = record_deepening_finish(
            self.db, self.engine.store, room, "rps", ANA)
        self.assertTrue(any("belt" in ln.lower() for ln in lines), lines)
        holder = belt_holder(self.db, "tg:-1", "rps")
        self.assertEqual(holder["key"], ANA.key)
        self.assertEqual(holder["name"], "Ana")
        self.assertEqual(holder["defenses"], 0)

    def test_reign_takeover_and_defense(self):
        room = self._fake_room({"reign_takeover": True})
        record_deepening_finish(self.db, self.engine.store, room,
                                "king", BO)
        holder = reign_holder(self.db, "tg:-1", "king")
        self.assertEqual(holder["name"], "Bo")
        room2 = self._fake_room({"reign_defense": True})
        record_deepening_finish(self.db, self.engine.store, room2,
                                "king", BO)
        self.assertEqual(reign_holder(self.db, "tg:-1", "king")
                         ["defenses"], 1)

    def test_champion_records(self):
        room = self._fake_room({"champion_match": True})
        record_deepening_finish(self.db, self.engine.store, room,
                                "trivia", ANA)
        champ = trivia_champion(self.db, "tg:-1")
        self.assertEqual(champ["name"], "Ana")
        self.assertEqual(champ["wins"], 1)

    def test_liar_of_week_records(self):
        room = self._fake_room(
            {"liar_week_candidate": {"key": BO.key, "name": "Bo",
                                     "fooled": 2}})
        record_deepening_finish(self.db, self.engine.store, room,
                                "two_truths", ANA)
        liar = liar_of_week(self.db, "tg:-1")
        self.assertEqual(liar.get("holder_name"), "Bo")

    def test_jackpot_contrib_and_pay(self):
        room = self._fake_room({"jackpot_contrib": 10})
        record_deepening_finish(self.db, self.engine.store, room,
                                "bingo", ANA)
        self.assertEqual(jackpot_pot(self.db, "tg:-1", "bingo"), 10)
        room2 = self._fake_room({"jackpot_win": True})
        before = self.engine.store.get_for(ANA).coins
        record_deepening_finish(self.db, self.engine.store, room2,
                                "bingo", ANA)
        self.assertEqual(jackpot_pot(self.db, "tg:-1", "bingo"), 0)
        self.assertGreater(self.engine.store.get_for(ANA).coins, before)

    def test_daily_streak_records_only_on_win(self):
        room = self._fake_room({"daily": True, "daily_day": "2026-12-14"})
        record_deepening_finish(self.db, self.engine.store, room,
                                "digits", ANA)
        self.assertEqual(daily_streak(self.db, ANA.key, "digits")
                         ["streak"], 1)
        room2 = self._fake_room({"daily": True,
                                 "daily_day": "2026-12-14"})
        # a loss must not extend the streak
        record_deepening_finish(self.db, self.engine.store, room2,
                                "digits", None)
        self.assertEqual(daily_streak(self.db, ANA.key, "digits")
                         ["streak"], 1)

    def test_rivalry_and_rating_solo(self):
        room = self._fake_room(
            {"rivalry": {"a": ANA.key, "b": BO.key, "a_name": "Ana",
                         "b_name": "Bo"}, "ladder": True})
        record_deepening_finish(self.db, self.engine.store, room,
                                "duel", ANA)
        self.assertEqual(duel_rating(self.db, ANA.key, "duel")
                         ["rating"], 1016)

    def test_boss_week_kill_records(self):
        room = self._fake_room(
            {"weekly_boss_kill": {"week": "2026-W51", "boss": "Test Boss"}})
        record_deepening_finish(self.db, self.engine.store, room,
                                "raid", ANA)
        self.assertEqual(weekly_boss_kills(self.db, "tg:-1", "2026-W51",
                                           "raid"), 1)

    def test_submissions_and_pledges_persist(self):
        room = self._fake_room(
            {"submitted": [{"kind": "case",
                            "payload": {"story": "x", "suspects": ["a"],
                                        "culprit": "a"},
                            "author_key": ANA.key,
                            "author_name": "Ana"}],
             "pledges": [{"mayor_key": ANA.key, "mayor_name": "Ana",
                          "pledge": "free pizza fridays"}]})
        record_deepening_finish(self.db, self.engine.store, room,
                                "political", ANA)
        rows = pledges_for(self.db, "tg:-1")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["pledge"], "free pizza fridays")


# ── new games: party + predict ─────────────────────────────────────────────

class PartyGameTests(_EngineCase):
    def test_party_plays_ten_prompts_and_scores(self):
        room = self._room("party", "local:party1")
        game = self.engine.games["party"]
        self.assertEqual(len(room.state["prompts"]), 10)
        for _ in range(10):
            out = game.on_move(room, ANA, "I did it, twice", self._mind())
            self.assertTrue(out)
        self.assertTrue(room.state.get("done"))
        self.assertEqual(game.score(room, ANA), 100)
        self.assertEqual(game.winner(room), ANA)

    def test_party_skip_advances_without_points(self):
        room = self._room("party", "local:party2")
        game = self.engine.games["party"]
        game.on_move(room, ANA, "skip", self._mind())
        self.assertEqual(room.state["idx"], 1)
        self.assertEqual(game.score(room, ANA), 0)

    def test_party_variants_filter_prompts(self):
        room = self._room("party", "local:party3", variant="truth")
        # prompts are (kind, text) pairs — a truth-only table deals
        # truth prompts only.
        kinds = {p[0] if isinstance(p, tuple) else p
                 for p in room.state["prompts"]}
        self.assertEqual(kinds, {"truth"})
        texts = [p[1] if isinstance(p, tuple) else p
                 for p in room.state["prompts"]]
        self.assertTrue(all("?" in t for t in texts), texts)


class PredictGameTests(_EngineCase):
    def test_predict_full_cycle_splits_pot(self):
        room = self._room("predict", "local:pred1",
                          players=[ANA, BO])
        game = self.engine.games["predict"]
        out = game.on_move(room, ANA, "ask Will it rain? | yes | no",
                           None)
        self.assertEqual(room.state.get("phase"), "open")
        game.on_move(room, ANA, "yes", self._mind())
        game.on_move(room, BO, "yes", self._mind())
        out = game.on_move(room, ANA, "resolve yes", self._mind())
        self.assertTrue(room.state.get("done"))
        self.assertEqual(game.score(room, ANA), 10)
        self.assertEqual(game.score(room, BO), 10)

    def test_predict_repicks_never_double_stakes(self):
        room = self._room("predict", "local:pred2",
                          players=[ANA, BO])
        game = self.engine.games["predict"]
        game.on_move(room, ANA, "ask Pick one | a | b", self._mind())
        game.on_move(room, ANA, "a", self._mind())
        game.on_move(room, ANA, "b", self._mind())  # change of mind
        game.on_move(room, BO, "a", self._mind())
        game.on_move(room, ANA, "resolve a", self._mind())
        # Ana staked 10 once (moved, not paid twice); Bo wins the pot
        self.assertEqual(game.score(room, BO), 20)
        self.assertEqual(game.score(room, ANA), 0)

    def test_predict_options_are_real_moves_not_placeholders(self):
        room = self._room("predict", "local:pred3")
        game = self.engine.games["predict"]
        self.assertIn("ask Will it rain tomorrow? | yes | no",
                      game.describe_options(room))
        game.on_move(room, ANA, "ask Will it rain? | yes | no", self._mind())
        opts = game.describe_options(room)
        self.assertIn("yes", opts)
        self.assertIn("no", opts)
        self.assertIn("cancel", opts)
        self.assertNotIn("resolve...", opts)


# ── easy deepenings ────────────────────────────────────────────────────────

class EasyDeepeningTests(_EngineCase):
    def test_wordchain_food_theme_enforced(self):
        room = self._room("wordchain", "local:wc1", variant="food")
        game = self.engine.games["wordchain"]
        self.assertEqual(room.state.get("theme"), "food")
        from nomorals.games.games.easy import _THEME_WORDS
        self.assertIn(room.state["last"], _THEME_WORDS["food"])

    def test_wordchain_breaker_works_once(self):
        room = self._room("wordchain", "local:wc2")
        game = self.engine.games["wordchain"]
        before = len(room.state["used"])
        out = game.on_move(room, ANA, "break apple", self._mind())
        self.assertTrue(any("break" in o.lower() for o in out), out)
        self.assertEqual(len(room.state["used"]), before + 1)
        out2 = game.on_move(room, ANA, "break mango", self._mind())
        self.assertTrue(any("chain-breaker" in o.lower() for o in out2),
                        out2)

    def test_hangman_pack_variant(self):
        room = self._room("hangman", "local:hm1",
                          variant="pack:apple,banana,cherry")
        self.assertEqual(room.state.get("category"), "pack")
        self.assertIn(room.state["word"], ("apple", "banana", "cherry"))

    def test_numberguess_wide_and_blitz(self):
        wide = self._room("numberguess", "local:ng1", variant="wide")
        self.assertEqual(wide.state["hi"], 1000)
        self.assertEqual(wide.state["max_rounds"], 12)
        blitz = self._room("numberguess", "local:ng2", variant="blitz")
        self.assertEqual(blitz.state["hi"], 100)
        self.assertEqual(blitz.state["max_rounds"], 5)

    def test_numberguess_hint_is_warm_cold_only(self):
        room = self._room("numberguess", "local:ng3")
        game = self.engine.games["numberguess"]
        game.on_move(room, ANA, "37", self._mind())
        # The house number is a fresh entropy draw (GameMind.rng is
        # unseeded by design, ai.py:67) — rig it so the leak check is
        # exact. 42 appears in neither the guess-first text (its only
        # number is the 15-point cost) nor the warm/cold hint (guess
        # 10, window 11–100, cost 15). The old test never guessed at
        # all — "50" was consumed as the pick — so it only ever hit
        # the guess-first branch, whose "15" fails assertNotIn
        # whenever the secret is 1, 5 or 15 (probe: 11/300).
        room.state["a_secret"] = 42
        out = game.on_move(room, ANA, "hint", self._mind())
        text = " ".join(out)
        self.assertIn("guess first", text.lower())
        self.assertNotIn("42", text)
        game.on_move(room, ANA, "10", self._mind())
        out = game.on_move(room, ANA, "hint", self._mind())
        text = " ".join(out)
        self.assertTrue("warm" in text.lower() or "cold" in text.lower(),
                        text)
        self.assertNotIn("42", text)

    def test_trivia_category_variants(self):
        room = self._room("trivia", "local:tr1", variant="science")
        self.assertEqual(room.state.get("category"), "science")
        from nomorals.games.games.easy import _trivia_category
        cats = {_trivia_category(q) for q, _a in room.state["questions"]}
        self.assertIn("science", cats)

    def test_trivia_multiplier_rounds_are_the_humans(self):
        # Q4/Q8 are house questions — a multiplier there only ever
        # paid the house, which outscored a perfect player. The
        # multiplier rounds are the human's questions (Q3/Q7), and
        # the house scores base streak points, never multiplied.
        from nomorals.games.games.easy import TriviaRoyaleGame
        game = TriviaRoyaleGame()
        room = self._room("trivia", "local:tr2")
        self.assertEqual(room.state.get("mult_rounds"), [2, 6])
        room.state["round"] = 2
        room.state["streak"] = {ANA.key: 2}
        self.assertEqual(game._pts(room, ANA.key), 30)  # (10+5)*2
        self.assertEqual(game._house_pts(room, ANA.key), 15)

    def test_trivia_perfect_player_wins(self):
        room, _ = self.engine.start("local:tr3", "trivia", ANA,
                                    kind="dm")
        for _ in range(12):
            live = self.engine.live("local:tr3")
            if live is None or live.status != "active":
                break
            self.engine.move("local:tr3", live.state["a"], ANA)
        prof = self.engine.store.get(ANA.key)
        self.assertGreaterEqual(prof.points, 50)

    def test_digits_daily_is_deterministic(self):
        r1 = self._room("digits", "local:dg1", daily=True)
        r2 = self._room("digits", "local:dg2", daily=True)
        self.assertEqual(r1.state["number"], r2.state["number"])
        self.assertTrue(r1.state.get("daily"))

    def test_rps_lizard_and_belt_match(self):
        room = self._room("rps", "local:rps1", variant="lizard")
        self.assertEqual(room.state.get("variant"), "lizard")
        self.assertIn("lizard", self.engine.games["rps"]
                      .describe_options(room))
        room7 = self._room("rps", "local:rps2", variant="bestof7")
        self.assertEqual(room7.state.get("target"), 4)

    def test_20q_reverse_variant(self):
        room = self._room("20q", "local:q1", variant="reverse")
        self.assertEqual(room.state.get("variant"), "reverse")
        self.assertEqual(room.state.get("phase"), "ask")
        game = self.engine.games["20q"]
        out = game.on_move(room, ANA, "yes", self._mind())
        self.assertTrue(out)


# ── medium deepenings ──────────────────────────────────────────────────────

class MediumDeepeningTests(_EngineCase):
    def test_mafia_roles_night_actions(self):
        # The night kill may claim the detective or the doctor
        # before the talk phase — retry fresh tables until both
        # role-holders survive night one (a new seed each time).
        room = None
        for i in range(8):
            room = self._room("mafia", f"local:mf1-{i}", kind="group",
                              players=[ANA, BO, CY, DE], variant="roles")
            game = self.engine.games["mafia"]
            mafia_keys = room.state.get("mafia", [])
            room.turn = next(j for j, p in enumerate(room.players)
                             if p.key in mafia_keys)
            game.ai_turn(room, self._mind())
            roles = room.state["roles"]
            det = next(k for k, v in roles.items() if v == "detective")
            doc = next(k for k, v in roles.items() if v == "doctor")
            if det in room.state["alive"] and doc in room.state["alive"]:
                break
            room = None
        self.assertIsNotNone(room, "detective/doctor never both "
                                   "survived night one in 8 tables")
        self.assertEqual(room.state.get("phase"), "talk")
        roles = room.state["roles"]
        det = next(k for k, v in roles.items() if v == "detective")
        doc = next(k for k, v in roles.items() if v == "doctor")
        det_p = next(p for p in (ANA, BO, CY, DE) if p.key == det)
        # the detective investigates; the doctor protects — the
        # night may already have claimed someone, so both name a
        # seat that is still living.
        living = [p for p in (ANA, BO, CY, DE)
                  if p.key in room.state["alive"] and p.key != det]
        out = game.on_move(room, det_p, f"investigate {living[0].name}",
                           self._mind())
        self.assertTrue(any("files a investigate" in o for o in out), out)
        doc_p = next(p for p in (ANA, BO, CY, DE) if p.key == doc)
        guard = next(p for p in living if p.key != doc)
        out = game.on_move(room, doc_p, f"protect {guard.name}",
                           self._mind())
        self.assertTrue(any("files a protect" in o for o in out), out)

    def test_mafia_role_buttons_exist_in_talk(self):
        room = self._room("mafia", "local:mf2", kind="group",
                          players=[ANA, BO, CY], variant="roles")
        game = self.engine.games["mafia"]
        mafia_keys = room.state.get("mafia", [])
        room.turn = next(i for i, p in enumerate(room.players)
                         if p.key in mafia_keys)
        game.ai_turn(room, self._mind())
        self.assertEqual(room.state.get("phase"), "talk")
        opts = game.describe_options(room)
        self.assertTrue(any(o.startswith("investigate ") for o in opts),
                        opts)
        self.assertTrue(any(o.startswith("protect ") for o in opts), opts)

    def test_king_reign_markers(self):
        room = self._room("king", "local:kg1", kind="group",
                          players=[ANA, BO])
        game = self.engine.games["king"]
        room.state["reign"] = {"key": ANA.key, "name": "Ana",
                               "defenses": 2}
        room.state["done"] = True
        room.state["points"] = {ANA.key: 10, BO.key: 3}
        w = game.winner(room)
        self.assertEqual(w, ANA)
        self.assertTrue(room.state.get("reign_defense"))

    def test_market_wallet_moves_on_buy_and_sell(self):
        room = self._room("market", "local:mk1")
        game = self.engine.games["market"]
        s = room.state
        s["wallets"][ANA.key] = 1000  # every good is affordable
        before = int(s["wallets"][ANA.key])
        name, price = s["market"][0]
        out = game.on_move(room, ANA, "buy 1", self._mind())
        self.assertTrue(any("bought" in o for o in out), out)
        self.assertEqual(int(s["wallets"][ANA.key]), before - price)
        # the buyers' board offers the same good back
        s["buyers"][0] = (name, price)
        out = game.on_move(room, ANA, "sell 1", self._mind())
        self.assertTrue(any("sold" in o for o in out), out)
        self.assertEqual(int(s["wallets"][ANA.key]), before)

    def test_market_tip_is_free_on_tip_event(self):
        room = self._room("market", "local:mk2", variant="events")
        game = self.engine.games["market"]
        s = room.state
        s["event"] = "tip"
        s["tip"] = s["market"][0][0]
        out = game.on_move(room, ANA, "tip", self._mind())
        self.assertTrue(any("tip" in o.lower() for o in out), out)

    def test_quiz_duel_rating_state(self):
        room = self._room("duel", "local:qd1")
        self.assertIn("rating", room.state)

    def test_case_submit_and_bank(self):
        room = self._room("case", "local:cs1")
        game = self.engine.games["case"]
        out = game.on_move(
            room, ANA,
            "submit the vase broke at midnight | ana, bo, cy, de | ana",
            self._mind())
        self.assertTrue(any("pool" in o.lower() for o in out), out)
        subs = [s for s in room.state.get("submitted", [])
                if s.get("kind") == "case"]
        self.assertEqual(len(subs), 1)
        self.assertEqual(subs[0]["payload"]["culprit"], "ana")


# ── wild deepenings ────────────────────────────────────────────────────────

class WildDeepeningTests(_EngineCase):
    def test_poker_odds_and_history_are_free_moves(self):
        room = self._room("poker", "local:pk1")
        game = self.engine.games["poker"]
        out = game.on_move(room, ANA, "odds", self._mind())
        self.assertTrue(any("%" in o for o in out), out)
        out = game.on_move(room, ANA, "history", self._mind())
        self.assertTrue(out)

    def test_ttt_4x4_and_misere(self):
        room = self._room("ttt", "local:tt1", variant="4x4")
        self.assertEqual(len(room.state["board"]), 16)
        room2 = self._room("ttt", "local:tt2", variant="misere")
        self.assertEqual(room2.state.get("variant"), "misere")

    def test_ttt_series_draw_replays_board(self):
        room = self._room("ttt", "local:tt3", variant="series")
        game = self.engine.games["ttt"]
        # fill a drawn board: X O X / X O O / O X X is a draw
        room.state["board"] = ["X", "O", "X", "X", "O", "O",
                               "O", "X", "X"]
        room.state["moves"] = 9
        room.state["series"] = {"X": 1, "O": 0, "round": 1, "target": 2}
        out = game._finish(room)
        self.assertTrue(out)
        self.assertFalse(room.state.get("done"))
        self.assertEqual(room.state["board"], [""] * 9)

    def test_bulls_daily_is_deterministic(self):
        r1 = self._room("bulls", "local:bl1", daily=True)
        r2 = self._room("bulls", "local:bl2", daily=True)
        self.assertEqual(r1.state["house_code"], r2.state["house_code"])
        self.assertTrue(r1.state.get("daily"))

    def test_craps_field_bet(self):
        room = self._room("craps", "local:cr1", variant="side")
        game = self.engine.games["craps"]
        before = int(room.state["bank"][ANA.key])
        out = game.on_move(room, ANA, "field 7", self._mind())
        self.assertEqual(int(room.state["bank"][ANA.key]), before - 5)
        self.assertIn(ANA.key, room.state.get("field", {}))

    def test_memory_themes_and_face(self):
        for variant in ("animals", "numbers", "words"):
            room = self._room("memory", f"local:mm-{variant}",
                              variant=variant)
            game = self.engine.games["memory"]
            # _face was deleted by an earlier edit — setup must render
            text = game._face(room)
            self.assertIn("▫", text)
            self.assertEqual(room.state.get("variant"), variant)

    def test_mines_state_is_json_serializable(self):
        room = self._room("mines", "local:mn1", variant="big")
        game = self.engine.games["mines"]
        game.on_move(room, ANA, "open 1 1", self._mind())
        game.on_move(room, ANA, "flag 2 2", self._mind())
        blob = json.dumps(room.state)
        self.assertIn("mines", blob)
        self.assertIsInstance(room.state["mines"], list)
        self.assertIsInstance(room.state["open"], list)
        self.assertIsInstance(room.state["flag"], list)
        self.assertEqual(room.state.get("n"), 10)

    def test_wordle_hard_mode_enforces_revealed_letters(self):
        room = self._room("wordle", "local:wd1", variant="hard")
        game = self.engine.games["wordle"]
        room.state["secret"] = "apple"
        out = game.on_move(room, ANA, "apply", self._mind())
        self.assertEqual(len(room.state["guesses"]), 1)
        # "stone" ignores every revealed green — refused, not spent
        out = game.on_move(room, ANA, "stone", self._mind())
        self.assertTrue(any("hard mode" in o.lower() for o in out), out)
        self.assertEqual(len(room.state["guesses"]), 1)

    def test_bingo_blackout_and_x_patterns(self):
        room = self._room("bingo", "local:bg1", variant="blackout")
        game = self.engine.games["bingo"]
        self.assertEqual(room.state.get("variant"), "blackout")
        self.assertEqual(room.state.get("jackpot_contrib"), 10)
        roomx = self._room("bingo", "local:bg2", variant="x")
        self.assertEqual(roomx.state.get("variant"), "x")

    def test_bingo_ai_shouts_only_on_pattern(self):
        room = self._room("bingo", "local:bg3", variant="blackout")
        game = self.engine.games["bingo"]
        # AI with one line marked must NOT shout in blackout mode
        s = room.state
        ai = next(p for p in room.players if p.is_ai)
        card = s["cards"][ai.key]
        drawn = set()
        # mark one full row on the AI card
        for v in card[0]:
            if v is not None:
                drawn.add(v)
        s["drawn"] = sorted(drawn)
        room.turn = room.players.index(ai)
        out = game.ai_turn(room, self._mind())
        self.assertFalse(any("bingo" in o.lower() and "!" in o
                             for o in out), out)


# ── arcade deepenings ──────────────────────────────────────────────────────

class ArcadeDeepeningTests(_EngineCase):
    def test_2048_tier_bonus_in_score(self):
        room = self._room("2048", "local:ft1", variant="endless")
        game = self.engine.games["2048"]
        room.state["score"] = 500
        room.state["tier_bonus"] = 1000
        room.state["tiles_4096"] = True
        self.assertEqual(game.score(room, ANA), 1500)

    def test_snake_variants(self):
        fast = self._room("snake", "local:sn1", variant="fast")
        self.assertEqual(fast.state.get("food_pts"), 20)
        self.assertEqual(fast.state.get("win_line"), 100)
        insane = self._room("snake", "local:sn2", variant="insane")
        self.assertEqual(insane.state.get("food_pts"), 30)
        self.assertEqual(insane.state.get("win_line"), 150)

    def test_connect4_power_and_undo(self):
        room = self._room("connect4", "local:c41")
        game = self.engine.games["connect4"]
        # string keys after a JSON round-trip still resolve
        room.state["power"] = {"1": {"bomb": 1, "block": 1},
                               "2": {"bomb": 1, "block": 1}}
        room.state["board"][5][3] = 2
        out = game.on_move(room, ANA, "bomb 4", self._mind())
        self.assertTrue(any("bomb" in o.lower() for o in out), out)
        self.assertEqual(game._power_for(room.state, 1)["bomb"], 0)
        # undo restores the bomb
        room.state["inventory"] = {ANA.key: {"second_chance": 1}}
        room.state["consumed"] = {}
        out = game.on_move(room, ANA, "undo", self._mind())
        self.assertEqual(game._power_for(room.state, 1)["bomb"], 1)

    def test_battleship_presets_and_fog(self):
        for preset in ("harbor", "wall", "cross"):
            room = self._room("battleship", f"local:bs-{preset}",
                              variant=f"preset:{preset}")
            self.assertEqual(room.state.get("preset"), preset)
            # 5 ships: 5+4+3+3+2 = 17 cells on the AI board
            cells = sum(sum(row) for row in room.state["ai"])
            self.assertEqual(cells, 17, preset)
        fog = self._room("battleship", "local:bs-fog", variant="fog")
        self.assertTrue(fog.state.get("fog"))


# ── casino deepenings ──────────────────────────────────────────────────────

class CasinoDeepeningTests(_EngineCase):
    def test_blackjack_trainer_count(self):
        room = self._room("blackjack", "local:bj1", variant="trainer")
        game = self.engine.games["blackjack"]
        self.assertIn("count", room.state)
        out = game.on_move(room, ANA,
                           f"count {room.state['count']}", self._mind())
        self.assertTrue(any("10" in o for o in out), out)

    def test_blackjack_pairs_side_stake(self):
        room = self._room("blackjack", "local:bj2", variant="pairs")
        self.assertIn("side_stake", room.state)

    def test_roulette_night_settle_is_idempotent(self):
        room = self._room("roulette", "local:rl1", variant="night",
                          players=[ANA, BO])
        game = self.engine.games["roulette"]
        game.on_move(room, ANA, "red 10", self._mind())
        game.on_move(room, BO, "black 10", self._mind())
        game.on_move(room, ANA, "spin", self._mind())
        first = game.wager_settle(room, ANA)
        second = game.wager_settle(room, ANA)
        self.assertIsNotNone(first)
        # the second settle must not credit again
        self.assertEqual(first[0], second[0])
        self.assertIn(ANA.key, room.state.get("night_settled", []))

    def test_slots_themes_and_jackpot(self):
        for variant, theme in (("music", "music"), ("space", "space")):
            room = self._room("slots", f"local:sl-{variant}",
                              variant=variant)
            self.assertEqual(room.state.get("theme"), theme)
            self.assertEqual(room.state.get("jackpot_contrib"), 0)
        room = self._room("slots", "local:sl3")
        game = self.engine.games["slots"]
        self.engine.store.add_coins(ANA, 200, "slice15 test stake")
        out = game.on_move(room, ANA, "bet 10", self._mind())
        out = game.on_move(room, ANA, "spin", self._mind())
        self.assertTrue(room.state.get("jackpot_contrib", 0) >= 1)


# ── inbox / puzzles deepenings ─────────────────────────────────────────────

class InboxPuzzleDeepeningTests(_EngineCase):
    def test_gomoku_move_of_the_day(self):
        room = self._room("gomoku", "local:gm1")
        game = self.engine.games["gomoku"]
        # two black stones in a row; the third makes a run of 3
        room.state["grid"] = [[""] * 15 for _ in range(15)]
        room.state["grid"][7][7] = "B"
        room.state["grid"][7][8] = "B"
        out = game.on_move(room, ANA, "j8", self._mind())
        vals = room.state.get("move_values", [])
        self.assertTrue(any(v.get("run", 0) >= 3 for v in vals), vals)

    def test_reversi_puzzles_are_solvable(self):
        for rows, target in ReversiGame.REVERSI_PUZZLES:
            grid = [[ch if ch in "BW" else "" for ch in row]
                    for row in rows]
            best = [-99]

            def search(g, depth):
                b, w = _rev_count(g)
                best[0] = max(best[0], b - w)
                if depth == 3:
                    return
                for (r, c, _n) in _rev_legal(g, "B"):
                    flips = _reversi_flips(g, r, c, "B")
                    g2 = [row[:] for row in g]
                    g2[r][c] = "B"
                    for fr, fc in flips:
                        g2[fr][fc] = "B"
                    search(g2, depth + 1)

            search(grid, 0)
            self.assertGreaterEqual(best[0], target,
                                    f"puzzle target {target} unreachable")

    def test_checkers_pool_kings_slide(self):
        from nomorals.games.games.inbox import CheckersGame
        game = CheckersGame()
        pool = game.new_state(random.Random(1), variant="pool",
                              mastery=2)
        self.assertEqual(pool.get("variant"), "pool")
        killer = game.new_state(random.Random(1), variant="killer",
                                mastery=3)
        self.assertEqual(killer.get("variant"), "killer")
        # without the mastery tier the variant locks to standard
        locked = game.new_state(random.Random(1), variant="pool")
        self.assertEqual(locked.get("variant"), "")
        self.assertEqual(locked.get("locked"), "pool")

    def test_sudoku_supports_daily(self):
        self.assertTrue(SudokuGame.supports_daily)
        room = self._room("sudoku", "local:sd1", daily=True)
        self.assertTrue(room.state.get("daily"))

    def test_anagram_themes_and_blitz(self):
        for variant in ("music", "lore", "sport"):
            room = self._room("anagram", f"local:an-{variant}",
                              variant=variant)
            self.assertEqual(room.state.get("variant"), variant)
            self.assertTrue(room.state.get("words"))
        blitz = self._room("anagram", "local:an-blitz", variant="blitz")
        self.assertTrue(blitz.state.get("blitz"))

    def test_cryptogram_submit_banks_quote(self):
        room = self._room("cryptogram", "local:cg1")
        game = self.engine.games["cryptogram"]
        out = game.on_move(
            room, ANA,
            "submit the quick brown fox jumps over the lazy dog",
            self._mind())
        self.assertTrue(any("pool" in o.lower() for o in out), out)
        subs = [s for s in room.state.get("submitted", [])
                if s.get("kind") == "quote"]
        self.assertEqual(len(subs), 1)


# ── pvp / ambitious deepenings ─────────────────────────────────────────────

class PvpAmbitiousTests(_EngineCase):
    def test_duel_weight_classes(self):
        self.assertEqual(DuelGame._weight_class(3), "Feather")
        self.assertEqual(DuelGame._weight_class(7), "Light")
        self.assertEqual(DuelGame._weight_class(15), "Middle")
        self.assertEqual(DuelGame._weight_class(25), "Heavy")

    def test_raid_weekly_variant(self):
        room = self._room("raid", "local:rd1", kind="group",
                          players=[ANA, BO], variant="weekly")
        self.assertEqual(room.state.get("variant"), "weekly")
        self.assertIn("weekly_boss", room.state)

    def test_world_rival_trade_and_stance(self):
        room = self._room("world", "local:wd1")
        game = self.engine.games["world"]
        self.assertIn("rival", room.state)
        self.assertIn(room.state["rival"]["name"],
                      ("Millbrook", "Oakhaven", "Stonebridge",
                       "Ravenford", "Emberfall", "Thistledown"))
        out = game.on_move(room, ANA, "ally", self._mind())
        self.assertEqual(room.state["rival"]["stance"], "ally")
        out = game.on_move(room, ANA, "rival", self._mind())
        self.assertEqual(room.state["rival"]["stance"], "rival")

    def test_arena_house_power_cap_knob(self):
        from nomorals.games.limits import arena_house_power_cap
        import os
        self.assertAlmostEqual(arena_house_power_cap(), 0.35)
        os.environ["NM_GAMES_ARENA_HOUSE_POWER_CAP"] = "0"
        try:
            self.assertEqual(arena_house_power_cap(), 0)
        finally:
            del os.environ["NM_GAMES_ARENA_HOUSE_POWER_CAP"]

    def test_escape_authoring_builds_room(self):
        room = self._room("escape", "local:es1", variant="build")
        game = self.engine.games["escape"]
        self.assertTrue(room.state.get("authoring"))
        for i in range(6):
            out = game.on_move(
                room, ANA,
                f"lock the door is locked {i} | key{i} | try the mat",
                None)
        self.assertFalse(room.state.get("authoring"))
        subs = [s for s in room.state.get("submitted", [])
                if s.get("kind") == "escape_room"]
        self.assertEqual(len(subs), 1)
        self.assertEqual(len(subs[0]["payload"]["locks"]), 6)

    def test_political_pledges_become_group_quests(self):
        room = self._room("political", "local:pl1", kind="group",
                          players=[ANA, BO, CY])
        game = self.engine.games["political"]
        game.on_move(room, ANA, "pledge 1", self._mind())
        self.assertTrue(room.state.get("all_pledges", {}).get(ANA.key))


# ── laser ──────────────────────────────────────────────────────────────────

class LaserTests(_EngineCase):
    def test_laser_coop_alternates_pilots(self):
        room = self._room("laser", "local:lz1", kind="group",
                          players=[ANA, BO], variant="coop")
        game = self.engine.games["laser"]
        self.assertTrue(game._pilot_turn(room, ANA))
        self.assertFalse(game._pilot_turn(room, ANA))
        self.assertTrue(game._pilot_turn(room, BO))
        note = game._pilot_note(room, ANA)
        self.assertIn("Bo", note)

    def test_laser_upgrade_is_a_real_move(self):
        room = self._room("laser", "local:lz2")
        game = self.engine.games["laser"]
        self.assertTrue(game.is_move_text("upgrade shield"))
        self.assertTrue(game.is_move_text("upgrade laser"))
        self.assertTrue(game.is_move_text("upgrade speed"))
        self.assertFalse(game.is_move_text("upgrade warp"))
        self.assertIn("upgrade shield", game.describe_options(room))

    def test_laser_upgrade_item_in_gem_shop(self):
        slugs = [slug for slug, _d, _c in GEM_SHOP]
        self.assertIn("laser_upgrade", slugs)
        cost = dict((s, c) for s, _d, c in GEM_SHOP)["laser_upgrade"]
        self.assertEqual(cost, 10)

    def test_laser_upgrade_spends_item(self):
        room = self._room("laser", "local:lz3")
        game = self.engine.games["laser"]
        room.state["inventory"] = {ANA.key: {"laser_upgrade": 1}}
        room.state["consumed"] = {}
        out = game.on_move(room, ANA, "upgrade shield", self._mind())
        self.assertTrue(any("shield" in o.lower() for o in out), out)
        self.assertEqual(room.state["upgrades"]["shield"], 1)


# ── standalone wiring ──────────────────────────────────────────────────────

class StandaloneWiringTests(_EngineCase):
    def test_hunt_chain_info_rungs(self):
        info = hunt_chain_info(self.db, ANA.key)
        self.assertEqual(info["chain"], 0)
        self.assertEqual(info["next_rung"][0], 3)
        # three consecutive hunt days
        from datetime import date, timedelta
        today = date.today()
        for i in range(3):
            day = (today - timedelta(days=i)).isoformat()
            self.db.execute(
                "INSERT OR IGNORE INTO daily_hunts "
                "(player_key, hunt_date, completed_at) VALUES (?, ?, ?)",
                (ANA.key, day, 0))
        info = hunt_chain_info(self.db, ANA.key)
        self.assertEqual(info["chain"], 3)
        self.assertEqual(info["next_rung"][0], 5)

    def test_season_pass_tiers(self):
        info = season_pass_tiers(120)
        self.assertEqual(len(info["reached"]), 2)
        self.assertEqual(info["next"][0], 150)
        info = season_pass_tiers(2000)
        self.assertIsNone(info["next"])
        self.assertEqual(len(info["reached"]), 7)

    def test_quiz_weekday_categories(self):
        # 2026-12-14 is a Monday
        self.assertEqual(quiz_category_for("2026-12-14"), "science")
        self.assertEqual(quiz_category_for("2026-12-18"), "music")
        self.assertEqual(quiz_category_for("2026-12-20"), "mixed")
        self.assertEqual(set(QUIZ_WEEKDAY_CATEGORIES.values()),
                         {"science", "history", "geo", "sport",
                          "music", "tech", "mixed"})

    def test_quiz_submitted_question_dealt_first(self):
        from nomorals.games.deepening import save_submission
        save_submission(self.db, "quiz_question", "tg:-5", ANA.key,
                        "Ana", {"question": "What colour is the sky?",
                                "options": ["blue", "red", "green",
                                            "black"],
                                "answer": "blue"})
        dealt = deal_quiz_question(db=self.db, group_id="tg:-5",
                                   date="2026-12-14")
        self.assertEqual(dealt["question"], "What colour is the sky?")
        self.assertEqual(dealt["answer"], "blue")
        self.assertEqual(dealt["category"], "submitted")

    def test_quiz_deal_carries_weekday_category(self):
        dealt = deal_quiz_question(db=self.db, date="2026-12-14",
                                   seed=7)
        self.assertEqual(dealt["category"], "science")

    def test_mystery_rating_records_and_ranks(self):
        det = record_mystery_win(self.db, ANA.key)
        self.assertEqual(det["rating"], 1016)
        self.assertEqual(det["wins"], 1)
        self.assertEqual(det["rank"], "Rookie Sleuth")
        det = duel_rating(self.db, ANA.key, "mystery")
        self.assertEqual(det["wins"], 1)

    def test_weekly_boss_rotation(self):
        info = weekly_boss()
        self.assertIn("name", info)
        self.assertIn("affix", info)
        self.assertIn(info["affix"], ("molten", "frozen", "storm"))

    def test_game_quests_bespoke_for_deepened_games(self):
        for game in ("wordle", "bingo", "arena", "sudoku", "party",
                     "predict"):
            qs = quests_for(game)
            self.assertGreaterEqual(len(qs), 2, game)
            self.assertTrue(all(q["id"].startswith(game) for q in qs),
                            game)

    def test_game_modes_honest_for_51_games(self):
        modes = {name: game_modes(game)
                 for name, game in self.engine.games.items()}
        self.assertEqual(len(modes), 51)
        self.assertTrue(modes["sudoku"]["daily"])
        self.assertTrue(modes["party"]["variants"])
        self.assertIn("predict", modes)


if __name__ == "__main__":
    unittest.main()
