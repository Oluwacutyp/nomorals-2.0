"""Implementation slice 40 — math/film leagues, invented game jam,
tournament staked entry (coins + gems, honest refunds) and spectator
predictions.

One class per system plus the wiring (registry, list_games, /game
jam|league|tournament predict, /math league) and a scripted
play-through per system — no system is claimed working without
being run.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.games import game_jam as jam_mod
from nomorals.games import invent as invent_mod
from nomorals.games import leagues as leagues_mod
from nomorals.games import tournament_predictions as pred_mod
from nomorals.games import tournaments as tourn_mod
from nomorals.games import tournaments_seasons as seasons_mod
from nomorals.games.economy import gem_balance, grant_gems
from nomorals.games.engine import GameEngine
from nomorals.games.game_jam import new_jam
from nomorals.games.leagues import QuestionBank, new_film_league, new_math_league
from nomorals.games.math_commands import MathCommandHandler
from nomorals.games.players import Player
from nomorals.games.tournament_predictions import (
    book_for,
    place_prediction,
    predictor_standings,
    refund_open,
    resolve_match,
)
from nomorals.games.tournaments import (
    cancel_tournament,
    new_tournament,
)
from nomorals.storage.db import Database

ANA = Player.from_sender("telegram", "u1", "Ana")
BO = Player.from_sender("telegram", "u2", "Bo")
CY = Player.from_sender("telegram", "u3", "Cy")
ZED = Player.from_sender("telegram", "u9", "Zed")

GOOD_DESIGN = {
    "name": "wordrace", "title": "Word Race",
    "blurb": "race to shout the word",
    "min_players": 2, "max_players": 4,
    "setup": "a word is whispered to the table",
    "turn": "shout a word starting with the last letter",
    "win": "first to 10 points",
}


class Ctx:
    def __init__(self, db: Database) -> None:
        self.db = db


def _make_engine():
    db = Database(":memory:")
    db.migrate()
    sent: list[tuple[str, str]] = []
    engine = GameEngine(Ctx(db), send=lambda c, t: sent.append((c, t)))
    return engine, db, sent


def _fund(store, player, coins=1000):
    store.add_coins(player, coins)


class _Slice40Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        for sub in ("leagues", "jams", "tournaments", "predictions",
                    "invent", "seasons"):
            (self.tmp / sub).mkdir(parents=True, exist_ok=True)
        self._patches = [
            mock.patch.object(leagues_mod, "leagues_root",
                              return_value=self.tmp / "leagues"),
            mock.patch.object(jam_mod, "jams_root",
                              return_value=self.tmp / "jams"),
            mock.patch.object(tourn_mod, "tournament_dir",
                              return_value=self.tmp / "tournaments"),
            mock.patch.object(pred_mod, "prediction_dir",
                              return_value=self.tmp / "predictions"),
            mock.patch.object(invent_mod, "invention_dir",
                              return_value=self.tmp / "invent"),
            mock.patch.object(seasons_mod, "seasons_root",
                              return_value=self.tmp / "seasons"),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)
        self.engine, self.db, self.sent = _make_engine()
        for p in (ANA, BO, CY, ZED):
            _fund(self.engine.store, p)


# ── question banks ──────────────────────────────────────────────────────────

class TestQuestionBank(_Slice40Case):
    def test_draw_per_topic_never_repeats(self):
        bank = QuestionBank("easy", "arithmetic", seed=7)
        problems = bank.draw(10)
        self.assertEqual(len(problems), 10)
        self.assertEqual(len({p.question for p in problems}), 10)
        self.assertTrue(all(p.topic == "arithmetic" for p in problems))
        self.assertTrue(all(p.tier == "easy" for p in problems))

    def test_same_seed_same_stream(self):
        a = QuestionBank("easy", "fractions", seed=42).draw(5)
        b = QuestionBank("easy", "fractions", seed=42).draw(5)
        self.assertEqual([p.question for p in a], [p.question for p in b])

    def test_topics_differ(self):
        arith = QuestionBank("easy", "arithmetic", seed=1).draw(3)
        fractions = QuestionBank("easy", "fractions", seed=1).draw(3)
        self.assertNotEqual([p.question for p in arith],
                            [p.question for p in fractions])

    def test_build_zero_is_lazy_unlimited(self):
        bank = QuestionBank("easy", "percentages", seed=3)
        self.assertEqual(bank.build(0), [])
        self.assertEqual(len(bank.draw(4)), 4)


# ── math league ─────────────────────────────────────────────────────────────

def _league_answers(fixture):
    return [str(p.get("answer_text", "")) for p in fixture["problems"]]


def _play_fixture(league, fixture, *, wrong_for=None):
    """Both sides submit; ``wrong_for`` names the player who answers
    everything wrong."""
    for player in (fixture["a"], fixture["b"]):
        answers = _league_answers(fixture)
        if player == wrong_for:
            answers = ["zzz-not-a-number"] * len(answers)
        ok, msg = league.submit(fixture["id"], player, answers)
        assert ok, msg


class TestMathLeague(_Slice40Case):
    def test_full_season_three_players(self):
        league = new_math_league("group:test", "medium")
        for name in ("Ana", "Bo", "Cy"):
            ok, _ = league.join(name)
            self.assertTrue(ok)
        ok, _ = league.begin()
        self.assertTrue(ok)
        self.assertEqual(league.status, "playing")
        # 3 players → round robin, 3 rounds, 1 fixture per round
        # (+ a bye each round); the topic rotates per round.
        played_rounds = 0
        while league.status == "playing":
            played_rounds += 1
            self.assertLessEqual(played_rounds, 5)
            for f in list(league.round_fixtures()):
                if f.get("settled"):
                    continue
                # "a" wins the first two rounds; the last draws.
                _play_fixture(league, f,
                              wrong_for=f["b"] if played_rounds < 3 else None)
                ok, msgs = league.settle_fixture(f["id"])
                self.assertTrue(ok, msgs)
        self.assertEqual(played_rounds, 3)
        self.assertEqual(league.status, "finished")
        topics = [f["topic"] for f in league.fixtures]
        self.assertEqual(len(set(topics)), 3)  # topic rotates per round
        self.assertTrue(all(t in ("algebra", "geometry", "ratios",
                                  "word_problems", "percent_change", "speed")
                            for t in topics))
        # Every fixture shares its problems between both players.
        for f in league.fixtures:
            self.assertEqual(len(f["problems"]), 5)
        board = league._board_obj()
        rows = board.standings()
        self.assertEqual(rows[0]["player"], "Ana")
        self.assertGreater(rows[0]["points"], rows[-1]["points"])
        # Per-topic stats recorded.
        self.assertTrue(any(league.topic_stats.get(p) for p in
                            ("Ana", "Bo", "Cy")))
        # Close pays the fake ledger.
        paid: list[tuple[str, int]] = []

        def ledger(player, amount, reason):
            paid.append((player, amount))
            return True

        payouts = league.close(ledger)
        self.assertEqual(payouts[0]["player"], "Ana")
        self.assertEqual(payouts[0]["amount"], 500)
        self.assertEqual(paid[0], ("Ana", 500))

    def test_submit_refuses_second_submission_and_wrong_count(self):
        league = new_math_league("group:test", "easy")
        league.join("Ana")
        league.join("Bo")
        league.begin()
        f = league.fixtures[0]
        ok, _ = league.submit(f["id"], f["a"], _league_answers(f))
        self.assertTrue(ok)
        ok, msg = league.submit(f["id"], f["a"], _league_answers(f))
        self.assertFalse(ok)
        self.assertIn("already submitted", msg)
        ok, msg = league.submit(f["id"], f["b"], ["1"])
        self.assertFalse(ok)
        self.assertIn("need 5 answers", msg)

    def test_force_settle_forfeits_absent_side(self):
        league = new_math_league("group:test", "easy")
        league.join("Ana")
        league.join("Bo")
        league.begin()
        f = league.fixtures[0]
        league.submit(f["id"], f["a"], _league_answers(f))
        ok, msgs = league.settle_fixture(f["id"])
        self.assertFalse(ok)
        self.assertIn("waiting on", msgs[0])
        ok, msgs = league.settle_fixture(f["id"], force=True)
        self.assertTrue(ok, msgs)
        self.assertTrue(f["settled"])
        self.assertEqual(f["winner"], f["a"])

    def test_season_results_fold_shape(self):
        league = new_math_league("group:test", "easy")
        league.join("Ana", "telegram:u1")
        league.join("Bo", "telegram:u2")
        league.begin()
        f = league.fixtures[0]
        _play_fixture(league, f, wrong_for=f["b"])
        league.settle_fixture(f["id"])
        rows = league.season_results()
        self.assertEqual(rows[0][0], "Ana")
        self.assertEqual(rows[0][1], "telegram:u1")
        self.assertTrue(rows[0][3])  # champion first

    def test_persistence_round_trip(self):
        from nomorals.games.leagues import (
            LeagueStore,
            load_math_league,
            save_math_league,
        )
        store = LeagueStore(self.tmp / "leagues")
        league = new_math_league("group:test", "medium")
        league.join("Ana")
        league.join("Bo")
        league.begin()
        save_math_league(store, league)
        again = load_math_league(store, "group:test")
        self.assertIsNotNone(again)
        self.assertEqual(again.id, league.id)
        self.assertEqual(len(again.fixtures), len(league.fixtures))
        self.assertEqual(again.fixtures[0]["problems"][0]["question"],
                         league.fixtures[0]["problems"][0]["question"])


# ── film league ─────────────────────────────────────────────────────────────

class TestFilmLeague(_Slice40Case):
    def test_weekly_win_by_votes(self):
        league = new_film_league("group:test", weeks=2)
        ok, _ = league.submit_clip("Ana", "vod-1", "valorant",
                                   mistakes=5, highlights=2,
                                   member_id="telegram:u1")
        self.assertTrue(ok)
        league.submit_clip("Bo", "vod-2", "valorant",
                           mistakes=4, highlights=3,
                           member_id="telegram:u2")
        ok, msg = league.vote("Cy", "Ana")
        self.assertTrue(ok, msg)
        ok, msg = league.vote("Ana", "Ana")
        self.assertFalse(ok)
        self.assertIn("own clip", msg)
        ok, msgs = league.settle_week()
        self.assertTrue(ok, msgs)
        self.assertEqual(league.weekly_winners["1"], "Ana")
        self.assertEqual(league._board_obj().points.get("Ana"), 3)

    def test_improvement_breaks_a_voteless_tie(self):
        league = new_film_league("group:test", weeks=2)
        # Week 1: both submit, no votes — improvement is 0 for both
        # (baselines), so the tie breaks by name.
        league.submit_clip("Ana", "vod-1", "lol", mistakes=6, highlights=1)
        league.submit_clip("Bo", "vod-2", "lol", mistakes=6, highlights=1)
        league.settle_week()
        self.assertEqual(league.weekly_winners["1"], "Ana")
        # Week 2: Bo improved a lot (6→1 mistakes), Ana got worse.
        league.submit_clip("Ana", "vod-3", "lol", mistakes=7, highlights=1)
        league.submit_clip("Bo", "vod-4", "lol", mistakes=1, highlights=4)
        league.settle_week()
        self.assertEqual(league.weekly_winners["2"], "Bo")

    def test_season_finishes_and_pays(self):
        league = new_film_league("group:test", weeks=1)
        league.submit_clip("Ana", "vod-1", "sport", member_id="telegram:u1")
        league.submit_clip("Bo", "vod-2", "sport", member_id="telegram:u2")
        league.vote("Cy", "Bo")
        ok, msgs = league.settle_week()
        self.assertTrue(ok, msgs)
        self.assertEqual(league.status, "finished")
        paid: list[tuple[str, int]] = []

        def ledger(player, amount, reason):
            paid.append((player, amount))
            return True

        payouts = league.close(ledger)
        self.assertEqual(payouts[0]["player"], "Bo")
        # Rank 2 pays too — the shared SeasonPrize table pays by
        # rank, and Ana is on the board (0 pts) as rank 2.
        self.assertEqual(paid, [("Bo", 500), ("Ana", 250)])

    def test_persistence_round_trip(self):
        from nomorals.games.leagues import (
            LeagueStore,
            load_film_league,
            save_film_league,
        )
        store = LeagueStore(self.tmp / "leagues")
        league = new_film_league("group:test", weeks=2)
        league.submit_clip("Ana", "vod-1", "valorant")
        save_film_league(store, league)
        again = load_film_league(store, "group:test")
        self.assertIsNotNone(again)
        self.assertEqual(again.entries["1"]["Ana"]["clip_ref"], "vod-1")


# ── game jam ────────────────────────────────────────────────────────────────

class TestGameJam(_Slice40Case):
    def _jam_with_entries(self):
        jam = new_jam("group:test", "words")
        ok, _ = jam.submit("Ana", dict(GOOD_DESIGN), author_key="telegram:u1")
        self.assertTrue(ok)
        design2 = dict(GOOD_DESIGN, name="numdash", title="Number Dash",
                       blurb="dash through numbers")
        ok, _ = jam.submit("Bo", design2, author_key="telegram:u2")
        self.assertTrue(ok)
        return jam

    def test_bad_design_refused_with_reasons(self):
        jam = new_jam("group:test")
        ok, msg = jam.submit("Ana", {"name": "x"})
        self.assertFalse(ok)
        self.assertIn("missing 'title'", msg)

    def test_full_jam_to_promotion(self):
        jam = self._jam_with_entries()
        ok, msg = jam.start_voting()
        self.assertTrue(ok, msg)
        ok, msg = jam.vote("telegram:u9", "wordrace", member_name="Zed")
        self.assertTrue(ok, msg)
        ok, msg = jam.vote("telegram:u3", "wordrace", member_name="Cy")
        self.assertTrue(ok, msg)
        # Own entry cannot be voted for.
        ok, msg = jam.vote("telegram:u1", "wordrace", member_name="Ana")
        self.assertFalse(ok)
        # Re-vote moves the vote.
        ok, msg = jam.vote("telegram:u3", "numdash", member_name="Cy")
        self.assertTrue(ok, msg)
        self.assertEqual(jam.vote_count("wordrace"), 1)
        self.assertEqual(jam.vote_count("numdash"), 1)
        # Play-test: entries register on the engine and play.
        ok, msg = jam.start_playtest(self.engine)
        self.assertTrue(ok, msg)
        self.assertIn("wordrace", self.engine.games)
        self.assertIn("numdash", self.engine.games)
        ok, msg = jam.record_playtest("wordrace", "Zed", 5,
                                      player_key="telegram:u9",
                                      note="fast and fun")
        self.assertTrue(ok, msg)
        ok, msg = jam.record_playtest("wordrace", "Cy", 4,
                                      player_key="telegram:u3")
        self.assertTrue(ok, msg)
        self.assertAlmostEqual(jam.avg_stars("wordrace"), 4.5)
        ok, msg = jam.record_playtest("wordrace", "Zed", 0)
        self.assertFalse(ok)  # stars out of range (0) — refused
        self.assertIn("1–5", msg)
        # Winner: wordrace (1 vote + 4.5★) beats numdash (1 vote + 0★).
        self.assertEqual(jam.winner()["design"]["name"], "wordrace")
        before = self.engine.store.get_for(ANA).coins
        ok, msgs = jam.promote(self.engine.store, platform="telegram")
        self.assertTrue(ok, msgs)
        self.assertEqual(jam.status, "closed")
        self.assertIn("wordrace", jam.promoted)
        saved = [p for p in (self.tmp / "invent").glob("*.json")]
        self.assertEqual(len(saved), 1)
        import json
        design = json.loads(saved[0].read_text(encoding="utf-8"))
        self.assertTrue(design.get("promoted"))
        self.assertEqual(design.get("jam"), jam.id)
        # The author banked the prize.
        self.assertEqual(self.engine.store.get_for(ANA).coins,
                         before + 500)
        # The promoted game loads as a real engine game on a fresh
        # engine (the catalogue, not a dead list).
        engine2, _, _ = _make_engine()
        self.assertIn("wordrace", engine2.games)

    def test_jam_with_no_votes_promotes_nothing(self):
        jam = self._jam_with_entries()
        jam.start_voting()
        jam.start_playtest(self.engine)
        ok, msgs = jam.promote(self.engine.store, platform="telegram")
        self.assertTrue(ok, msgs)
        self.assertEqual(jam.promoted, [])
        self.assertIn("nothing promoted", "\n".join(msgs))

    def test_persistence_round_trip(self):
        from nomorals.games.game_jam import JamStore, load_jam, save_jam
        store = JamStore(self.tmp / "jams")
        jam = self._jam_with_entries()
        save_jam(store, jam)
        again = load_jam(store, "group:test")
        self.assertIsNotNone(again)
        self.assertEqual(again.id, jam.id)
        self.assertEqual(len(again.entries), 2)


# ── staked entry: coins, gems, refunds ─────────────────────────────────────

def _tournament(store, players, stake=0, currency="coins", rounds=1):
    # Tournament players are display names: collect_antes keys them
    # as telegram:<name>, so fund those exact profiles.
    for name in players:
        store.add_coins(Player.from_sender("telegram", name), 1000)
    t = new_tournament("cup", ["trivia"], [], rounds=rounds,
                       stake=stake, format="points",
                       group_id="telegram:g1", stake_currency=currency)
    for name in players:
        ok, msg = t.join(name)
        assert ok, msg
    return t


class TestStakedEntry(_Slice40Case):
    def test_coins_stake_collect_pay(self):
        t = _tournament(self.engine.store, ["Ana", "Bo"], stake=100)
        self.assertEqual(t.pot, 200)
        problems = t.collect_antes(self.engine.store, "telegram")
        self.assertEqual(problems, [])
        self.assertTrue(t.antes_collected)
        ana = Player.from_sender("telegram", "Ana")
        bo = Player.from_sender("telegram", "Bo")
        self.assertEqual(self.engine.store.get_for(ana).coins, 900)
        self.assertEqual(self.engine.store.get_for(bo).coins, 900)
        t.begin()
        t.record_result_for("Ana")
        self.assertEqual(t.status, "finished")
        paid = t.pay_pot(self.engine.store, "telegram")
        self.assertIn("200", paid)
        self.assertEqual(self.engine.store.get_for(ana).coins, 1100)

    def test_cancel_running_refunds_antes(self):
        t = _tournament(self.engine.store, ["Ana", "Bo"], stake=100)
        t.collect_antes(self.engine.store, "telegram")
        t.begin()
        ok, msgs = cancel_tournament(t.id, self.engine.store, "telegram")
        self.assertTrue(ok, msgs)
        ana = Player.from_sender("telegram", "Ana")
        bo = Player.from_sender("telegram", "Bo")
        self.assertEqual(self.engine.store.get_for(ana).coins, 1000)
        self.assertEqual(self.engine.store.get_for(bo).coins, 1000)
        self.assertIsNone(tourn_mod.load_tournament(t.id))

    def test_cancel_signup_without_antes_is_clean(self):
        t = _tournament(self.engine.store, ["Ana", "Bo"], stake=100)
        ok, msgs = cancel_tournament(t.id, self.engine.store, "telegram")
        self.assertTrue(ok, msgs)
        ana = Player.from_sender("telegram", "Ana")
        self.assertEqual(self.engine.store.get_for(ana).coins, 1000)
        self.assertFalse(any("refund" in m for m in msgs))

    def test_cancel_finished_refuses(self):
        t = _tournament(self.engine.store, ["Ana", "Bo"], stake=100)
        t.collect_antes(self.engine.store, "telegram")
        t.begin()
        t.record_result_for("Ana")
        ok, msgs = cancel_tournament(t.id, self.engine.store, "telegram")
        self.assertFalse(ok)
        self.assertIn("already finished", msgs[0])
        self.assertIsNotNone(tourn_mod.load_tournament(t.id))

    def test_gems_stake_collect_pay_refund(self):
        ana_key = Player.from_sender("telegram", "Ana").key
        bo_key = Player.from_sender("telegram", "Bo").key
        grant_gems(self.db, ana_key, 50, "test")
        grant_gems(self.db, bo_key, 50, "test")
        t = _tournament(self.engine.store, ["Ana", "Bo"], stake=10,
                        currency="gems")
        problems = t.collect_antes(self.engine.store, "telegram")
        self.assertEqual(problems, [])
        self.assertEqual(gem_balance(self.db, ana_key), 40)
        t.begin()
        t.record_result_for("Bo")
        paid = t.pay_pot(self.engine.store, "telegram")
        self.assertIn("20", paid)
        self.assertEqual(gem_balance(self.db, bo_key), 60)

    def test_gems_stake_without_db_refuses(self):
        store = SimpleNamespace(db=None, get_for=self.engine.store.get_for,
                                record_outcome=self.engine.store.record_outcome)
        t = _tournament(self.engine.store, ["Ana", "Bo"], stake=10,
                        currency="gems")
        problems = t.collect_antes(store, "telegram")
        self.assertTrue(problems)
        self.assertIn("database", problems[0])
        self.assertFalse(t.antes_collected)

    def test_insufficient_coins_blocks_start(self):
        poor = Player.from_sender("telegram", "u7", "Poor")
        t = new_tournament("cup", ["trivia"], [], rounds=1, stake=100,
                           group_id="telegram:g1")
        t.join("Poor")
        t.join("Ana")
        problems = t.collect_antes(self.engine.store, "telegram")
        self.assertTrue(problems)
        self.assertIn("Poor", problems[0])
        self.assertFalse(t.antes_collected)

    def test_legacy_tournament_loads_with_defaults(self):
        t = new_tournament("cup", ["trivia"], ["Ana"], rounds=1)
        raw = t.to_dict()
        raw.pop("stake_currency")
        raw.pop("antes_collected")
        again = tourn_mod.Tournament.from_dict(raw)
        self.assertEqual(again.stake_currency, "coins")
        self.assertFalse(again.antes_collected)


# ── spectator predictions ───────────────────────────────────────────────────

def _running_tournament(store, players=("Ana", "Bo", "Cy"), rounds=3):
    t = new_tournament("cup", ["trivia"], [], rounds=rounds,
                       stake=0, format="points", group_id="telegram:g1")
    for name in players:
        t.join(name)
    t.begin()
    return t


class TestSpectatorPredictions(_Slice40Case):
    def test_predict_win_pays_parimutuel(self):
        t = _running_tournament(self.engine.store)
        book = book_for(t)
        opened = pred_mod.ensure_open_markets(book, t)
        self.assertTrue(opened)
        # Round 1 pairings (round robin, 3 players): one fixture + bye.
        pairing = [p for p in t.pair_round() if p[1] is not None][0]
        winner, loser = pairing
        ok, msg = place_prediction(book, self.engine.store, "telegram", t,
                                   ZED.key, "Zed", winner, 100)
        self.assertTrue(ok, msg)
        self.assertEqual(self.engine.store.get_for(ZED).coins, 900)
        ok, msg = place_prediction(book, self.engine.store, "telegram", t,
                                   CY.key, "Cy", loser, 100)
        self.assertTrue(ok, msg)
        # The match is recorded: winner takes the pool (200 on 100).
        match = {"round": t.current_round, "players": list(pairing),
                 "winner": winner}
        msgs = resolve_match(book, self.engine.store, "telegram", t, match)
        self.assertTrue(msgs)
        self.assertEqual(self.engine.store.get_for(ZED).coins, 1100)
        self.assertEqual(self.engine.store.get_for(CY).coins, 900)
        rows = predictor_standings(book)
        self.assertEqual(rows[0]["name"], "Zed")
        self.assertEqual(rows[0]["profit"], 100)
        self.assertEqual(rows[1]["profit"], -100)

    def test_predict_draw_pays_draw_picks(self):
        t = _running_tournament(self.engine.store)
        book = book_for(t)
        pairing = [p for p in t.pair_round() if p[1] is not None][0]
        a, b = pairing
        place_prediction(book, self.engine.store, "telegram", t,
                         ZED.key, "Zed", "draw", 50, vs=a)
        place_prediction(book, self.engine.store, "telegram", t,
                         CY.key, "Cy", a, 50)
        msgs = resolve_match(book, self.engine.store, "telegram", t,
                             {"round": t.current_round,
                              "players": list(pairing), "winner": None})
        self.assertTrue(msgs)
        # The whole 100 pool goes to the draw pick.
        self.assertEqual(self.engine.store.get_for(ZED).coins, 1050)
        self.assertEqual(self.engine.store.get_for(CY).coins, 950)

    def test_predict_refuses_unknown_pick_and_broke_spectator(self):
        t = _running_tournament(self.engine.store)
        book = book_for(t)
        ok, msg = place_prediction(book, self.engine.store, "telegram", t,
                                   ZED.key, "Zed", "Nobody", 10)
        self.assertFalse(ok)
        self.assertIn("isn't playing", msg)
        broke = Player.from_sender("telegram", "u8", "Broke")
        pairing = [p for p in t.pair_round() if p[1] is not None][0]
        ok, msg = place_prediction(book, self.engine.store, "telegram", t,
                                   broke.key, "Broke", pairing[0], 10)
        self.assertFalse(ok)
        self.assertIn("🪙 0", msg)

    def test_predict_after_match_closed_refuses(self):
        t = _running_tournament(self.engine.store)
        book = book_for(t)
        pairing = [p for p in t.pair_round() if p[1] is not None][0]
        pred_mod.ensure_open_markets(book, t)
        resolve_match(book, self.engine.store, "telegram", t,
                      {"round": t.current_round, "players": list(pairing),
                       "winner": pairing[0]})
        ok, msg = place_prediction(book, self.engine.store, "telegram", t,
                                   ZED.key, "Zed", pairing[0], 10)
        self.assertFalse(ok)

    def test_cancel_refunds_open_bets(self):
        t = _running_tournament(self.engine.store)
        book = book_for(t)
        pairing = [p for p in t.pair_round() if p[1] is not None][0]
        place_prediction(book, self.engine.store, "telegram", t,
                         ZED.key, "Zed", pairing[0], 100)
        self.assertEqual(self.engine.store.get_for(ZED).coins, 900)
        msgs = refund_open(book, self.engine.store, "telegram")
        self.assertTrue(msgs)
        self.assertIn("100", msgs[0])
        self.assertEqual(self.engine.store.get_for(ZED).coins, 1000)
        # Refunded markets never resolve.
        msgs = resolve_match(book, self.engine.store, "telegram", t,
                             {"round": t.current_round,
                              "players": list(pairing),
                              "winner": pairing[0]})
        self.assertEqual(msgs, [])

    def test_book_text_shows_odds_and_board(self):
        t = _running_tournament(self.engine.store)
        book = book_for(t)
        pairing = [p for p in t.pair_round() if p[1] is not None][0]
        place_prediction(book, self.engine.store, "telegram", t,
                         ZED.key, "Zed", pairing[0], 100)
        text = pred_mod.book_text(book, t)
        self.assertIn("pool", text)
        self.assertIn("odds", text)
        self.assertIn("Zed", text)

    def test_gems_predictions(self):
        grant_gems(self.db, ZED.key, 100, "test")
        t = _running_tournament(self.engine.store)
        book = book_for(t, currency="gems")
        pairing = [p for p in t.pair_round() if p[1] is not None][0]
        ok, msg = place_prediction(book, self.engine.store, "telegram", t,
                                   ZED.key, "Zed", pairing[0], 40)
        self.assertTrue(ok, msg)
        self.assertEqual(gem_balance(self.db, ZED.key), 60)
        resolve_match(book, self.engine.store, "telegram", t,
                      {"round": t.current_round, "players": list(pairing),
                       "winner": pairing[0]})
        self.assertEqual(gem_balance(self.db, ZED.key), 100)


# ── math handler league flow ────────────────────────────────────────────────

class TestMathLeagueHandler(_Slice40Case):
    def _handler(self):
        handler = MathCommandHandler()
        handler.league_store_root = self.tmp / "leagues"
        return handler

    def test_handler_full_flow(self):
        handler = self._handler()
        room = "telegram:g1"
        res = handler.handle("/math league new medium", ANA.key, room=room)
        self.assertTrue(res.get("ok"), res)
        res = handler.handle("/math league join", BO.key, room=room)
        self.assertTrue(res.get("ok"), res)
        res = handler.handle("/math league begin", ANA.key, room=room)
        self.assertTrue(res.get("ok"), res)
        self.assertIn("round 1", res.get("text", ""))
        # Fixtures list the shared problems.
        res = handler.handle("/math league fixtures", ANA.key, room=room)
        self.assertTrue(res.get("ok"), res)
        # Play the first fixture through the handler: Ana answers
        # everything right, Bo everything wrong.
        from nomorals.games.leagues import (
            LeagueStore,
            load_math_league,
        )
        league = load_math_league(LeagueStore(self.tmp / "leagues"), room)
        f = league.fixtures[0]
        answers = [str(p.get("answer_text", "")) for p in f["problems"]]
        # Answers with spaces cannot ride a space-split command —
        # the fixture must be all single-token answers for the
        # handler path; skip tokens are asserted single here.
        self.assertTrue(all(" " not in a for a in answers), answers)
        opponent = f["b"] if f["a"] == ANA.key else f["a"]
        res = handler.handle(
            f"/math league answer {opponent} " + " ".join(answers),
            ANA.key, room=room)
        self.assertTrue(res.get("ok"), res)
        res = handler.handle(
            f"/math league answer {f['a']} " + " ".join(["0"] * len(answers)),
            BO.key, room=room)
        self.assertTrue(res.get("ok"), res)
        res = handler.handle(f"/math league settle {f['a']}",
                             ANA.key, room=room)
        self.assertTrue(res.get("ok"), res)
        res = handler.handle("/math league standings", ANA.key, room=room)
        self.assertTrue(res.get("ok"), res)
        self.assertIn(ANA.key, res.get("text", ""))

    def test_handler_league_needs_a_room(self):
        handler = self._handler()
        res = handler.handle("/math league new", ANA.key)
        self.assertFalse(res.get("ok"))
        self.assertIn("group", res.get("message", ""))


# ── wiring: list_games, engine tournament hooks ─────────────────────────────

class TestWiring(_Slice40Case):
    def test_list_games_mentions_new_systems(self):
        text = self.engine.list_games()
        self.assertIn("/game jam", text)
        self.assertIn("/game league", text)
        self.assertIn("tournament predict", text)

    def test_promoted_jam_game_flagged_in_list(self):
        from nomorals.games.invent import save_design
        design = dict(GOOD_DESIGN, promoted=True, jam="jam-1")
        save_design(design)
        self.engine.load_invented_designs()
        text = self.engine.list_games()
        self.assertIn("jam winner", text)

    def test_engine_tournament_hook_resolves_predictions(self):
        # A tournament whose round game finishes in the engine must
        # settle the spectator market for that match.
        t = new_tournament("cup", ["trivia"], [], rounds=1,
                           stake=0, format="points", group_id="telegram:g1")
        for name in ("Ana", "Bo"):
            t.join(name)
        t.begin()
        book = book_for(t)
        pairing = [p for p in t.pair_round() if p[1] is not None][0]
        place_prediction(book, self.engine.store, "telegram", t,
                         ZED.key, "Zed", pairing[0], 100)
        match = {"room_id": "room-1", "round": 1,
                 "players": list(pairing), "winner": pairing[0],
                 "game": "trivia", "at": 0.0}
        t.matches.append(match)
        lines = self.engine._resolve_tournament_predictions(t, match)
        self.assertTrue(lines)
        self.assertEqual(self.engine.store.get_for(ZED).coins, 1000)


if __name__ == "__main__":
    unittest.main()
