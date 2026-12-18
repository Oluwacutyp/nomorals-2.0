"""Implementation slice 1 — games fixes (feat/games-classes-improve).

One test class per census fix, in census order:
1. scavenger proof validated · 2. casino starter coins + earn path ·
3. move buttons for the 7 button-less games · 4. score-bonus cap knob ·
5. daily/timed/difficulty honesty · 6. duel/arena disambiguation ·
7. stale-room reclaim · 8. world records its victor · 9. mafia lobby
nudge · 10. per-game season quests bridge + group bingo.
"""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games import ghosts as ghosts_mod
from nomorals.games import invent as invent_mod
from nomorals.games import tournaments as tourn_mod
from nomorals.games import tournaments_seasons as seasons_mod
from nomorals.games.economy import GameEconomy
from nomorals.games.engine import GameEngine, game_modes
from nomorals.games.game_quests import (
    quest_status_text, quests_for, record_game_finish,
)
from nomorals.games.players import Player
from nomorals.games.tournaments_seasons import ScavengerHuntGame
from nomorals.social.chat.control import (
    COMMAND_DETAILS, GAME_ALIASES, GAME_COMMANDS,
)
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

    def _control(self, tail: str, chat: str, player=ANA,
                 kind: str = "dm"):
        stub = SimpleNamespace(
            context=SimpleNamespace(
                settings=SimpleNamespace(
                    community_dir=str(self.tmp))))
        stub._game_engine = lambda: self.engine
        # group-kind paths call these mixin helpers — bind the real
        # ones onto the stub so a group verb behaves like the live
        # runtime instead of AttributeErroring on the stub.
        stub._group_system_blocked = lambda chat_key: False
        stub._group_games_name = lambda player: (
            RuntimeGamesMixin._group_games_name(stub, player))
        stub._group_games_home_rows = lambda: (
            RuntimeGamesMixin._group_games_home_rows(stub))
        stub._async_rows = lambda game, live: (
            RuntimeGamesMixin._async_rows(stub, game, live))
        stub._control_async_game = lambda game, parts, chat_key, **kw: (
            RuntimeGamesMixin._control_async_game(
                stub, game, parts, chat_key, **kw))
        out = RuntimeGamesMixin._control_game(
            stub, tail, chat, player=player, kind=kind)
        return getattr(out, "text", out)

    def _options(self, game: str, chat: str = "local:opts",
                 player: Player = ANA, **kw):
        room, _ = self.engine.start(chat, game, player, kind="dm", **kw)
        return room, self.engine.games[game].describe_options(room)


# ── 1. scavenger proof ─────────────────────────────────────────────────────

class ScavengerProofTests(unittest.TestCase):
    def _hunt(self):
        return ScavengerHuntGame("g1", ["Ana"])

    def test_empty_proof_rejected(self):
        hunt = self._hunt()
        ok, msg = hunt.submit("Ana", "a photo of a cat")
        self.assertFalse(ok)
        self.assertIn("no proof", msg)

    def test_generic_proof_rejected(self):
        hunt = self._hunt()
        for generic in ("found it", "done", "yes", "got it"):
            ok, msg = hunt.submit("Ana", "a photo of a cat",
                                  proof=generic)
            self.assertFalse(ok, generic)
            self.assertIn("doesn't evidence", msg)

    def test_proof_naming_the_item_accepted_and_recorded(self):
        hunt = self._hunt()
        ok, msg = hunt.submit("Ana", "a photo of a cat",
                              proof="my cat on the sofa at noon")
        self.assertTrue(ok, msg)
        self.assertIn("cat", hunt.state.state["proofs"]["Ana"]
                      ["a photo of a cat"]["proof"])

    def test_media_proof_accepted_without_text(self):
        # Slice 41: a photo find needs the photo itself — the attachment
        # id is what makes this media proof, not descriptive text.
        hunt = self._hunt()
        ok, msg = hunt.submit("Ana", "a local proverb",
                              proof="", proof_kind="photo",
                              photo_file_id="tg-photo-1")
        self.assertTrue(ok, msg)

    def test_runtime_found_parses_proof_after_item(self):
        case = _EngineCase()
        case.setUp()
        try:
            self.assertIn("hunt is on", case._control(
                "hunt start", "tg:-900", kind="group"))
            out = case._control(
                "hunt found a photo of a cat my cat on the sofa",
                "tg:-900", kind="group")
            self.assertIn("found 'a photo of a cat'", out)
            out2 = case._control(
                "hunt found a local proverb found it",
                "tg:-900", kind="group")
            self.assertIn("doesn't evidence", out2)
        finally:
            case.tearDown()


# ── 2. casino onboarding ───────────────────────────────────────────────────

class CasinoOnboardingTests(_EngineCase):
    def test_first_timer_gets_starter_coins_and_plays(self):
        p = Player.from_sender("telegram", "u9", "New")
        room, msgs = self.engine.start("local:bj", "blackjack", p,
                                       kind="dm")
        self.assertEqual(room.status, "active")
        self.assertTrue(any("starter" in m.lower() for m in msgs))
        # 200 starter − 10 stake escrowed
        self.assertEqual(self.engine.store.get_for(p).coins, 190)
        row = self.db.query_one(
            "SELECT player_key FROM starter_coins_granted "
            "WHERE player_key = ?", (p.key,))
        self.assertIsNotNone(row)

    def test_repeat_player_refusal_names_an_earn_path(self):
        # starter grant disabled for this test, so the refusal itself
        # is what a broke repeat player meets.
        p = Player.from_sender("telegram", "u8", "Played")
        old = GameEconomy.STARTER_COINS
        try:
            GameEconomy.STARTER_COINS = 0
            for game in ("blackjack", "craps", "poker"):
                with self.assertRaises(ValueError, msg=game) as ctx:
                    self.engine.start(f"local:{game}x", game, p,
                                      kind="dm")
                self.assertIn("/game rps", str(ctx.exception), game)
                self.assertIn("bingo", str(ctx.exception), game)
        finally:
            GameEconomy.STARTER_COINS = old


# ── 3. move buttons ────────────────────────────────────────────────────────

class MoveButtonTests(_EngineCase):
    def test_all_seven_return_options_on_a_fresh_room(self):
        cases = [
            ("duel", "local:b-duel", "dm", {}),
            ("king", "local:b-king", "dm", {}),
            ("spy", "local:b-spy", "dm", {}),
            ("story", "local:b-story", "dm", {}),
            ("trivia", "local:b-trivia", "dm", {}),
            ("two_truths", "local:b-tt", "dm", {}),
        ]
        for game, chat, kind, kw in cases:
            room, opts = self._options(game, chat, **kw)
            self.assertTrue(opts, game)
            self.engine.quit(chat)
        # mafia: group, 3 humans — fresh room is the night phase,
        # whose button lets the night pass.
        room, _ = self.engine.start(
            "tg:b-mafia", "mafia", ANA, kind="group",
            players=[BO, CY])
        opts = self.engine.games["mafia"].describe_options(room)
        self.assertTrue(opts)

    def test_trivia_skip_is_a_real_move(self):
        room, _ = self.engine.start("local:s-trivia", "trivia", ANA,
                                    kind="dm")
        lives = dict(room.state["lives"])
        out = self.engine.move("local:s-trivia", "skip", ANA)
        self.assertTrue(any("skips" in o for o in out))
        # slice 71: only the SKIPPER's lives are the skip's business.
        # The old whole-table comparison also pinned the house seat,
        # which plays its own pumped turn after the skip and fumbles
        # it 20% of the time by design (the 80% answer handicap in
        # TriviaRoyaleGame.ai_turn, on the entropy-seeded mind rng)
        # — baseline: 4/12 solo runs failed with the house at 2
        # lives while Ana stayed at 3. The skip itself never touches
        # lives (on_move's skip branch only resets the streak and
        # deals the next question), so the house's luck is not the
        # skip's guarantee.
        self.assertEqual(room.state["lives"][ANA.key],
                         lives[ANA.key])  # no life lost
        self.assertGreaterEqual(room.state["round"], 1)

    def test_duel_and_king_skip_advance_without_points(self):
        for game, chat in (("duel", "local:s-duel"),
                           ("king", "local:s-king")):
            room, _ = self.engine.start(chat, game, ANA, kind="dm")
            out = self.engine.move(chat, "skip", ANA)
            self.assertTrue(any("skip" in o.lower() for o in out), game)
            # the skip itself scores nothing (the house may score on
            # its own pumped turn — that is not the skip paying)
            self.assertEqual(room.state["points"].get(ANA.key, 0), 0, game)

    def test_story_chip_and_two_truths_sample_are_legal_moves(self):
        room, opts = self._options("story", "local:s-story")
        self.assertTrue(opts)
        self.engine.move("local:s-story", opts[0], ANA)
        self.assertGreaterEqual(room.state["line_count"], 1)
        room, opts = self._options("two_truths", "local:s-tt")
        self.assertTrue(opts)
        self.engine.move("local:s-tt", opts[0], ANA)
        # the post opens voting; the house seat votes at once, so by
        # the time the move returns the table may already be waiting
        # on the poster's reveal.
        self.assertIn(room.state["phase"], ("voting", "reveal"))

    def test_spy_button_is_a_one_word_guess(self):
        room, opts = self._options("spy", "local:s-spy")
        self.assertTrue(opts)
        for opt in opts:
            self.assertEqual(len(opt.split()), 1, opt)
        self.engine.move("local:s-spy", opts[0], ANA)
        self.assertEqual(room.state["round"], 1)

    def test_mafia_talk_chip_is_a_real_talk_move(self):
        room, _ = self.engine.start("tg:m-talk", "mafia", ANA,
                                    kind="group", players=[BO, CY])
        # drive the night: every seat lets it pass until the house
        # kills and the talk phase opens.
        for _ in range(10):
            if room.state.get("phase") == "talk":
                break
            cur = room.current
            self.engine.move("tg:m-talk", "🌙 let the night pass", cur)
        self.assertEqual(room.state.get("phase"), "talk")
        opts = self.engine.games["mafia"].describe_options(room)
        self.assertTrue(opts)
        cur = room.current
        self.engine.move("tg:m-talk", opts[0], cur)
        self.assertIn(cur.key, room.state["spoke"])


# ── 4. score-bonus cap knob ────────────────────────────────────────────────

class ScoreBonusCapTests(unittest.TestCase):
    def test_default_is_unlimited(self):
        self.assertIsNone(GameEconomy.SCORE_BONUS_CAP)
        total, why = GameEconomy.coin_breakdown(True, score=100)
        self.assertEqual(total, 240)  # (40 + 100×2) × 1.0
        self.assertIn("score +200", why)

    def test_cap_can_be_reimposed_deliberately(self):
        old = GameEconomy.SCORE_BONUS_CAP
        try:
            GameEconomy.SCORE_BONUS_CAP = 40
            total, why = GameEconomy.coin_breakdown(True, score=100)
            self.assertEqual(total, 120)
            self.assertIn("score +80", why)
        finally:
            GameEconomy.SCORE_BONUS_CAP = old


# ── 5. flag honesty ────────────────────────────────────────────────────────

class FlagHonestyTests(_EngineCase):
    def test_game_modes(self):
        games = self.engine.games
        self.assertTrue(game_modes(games["hangman"])["daily"])
        self.assertFalse(game_modes(games["hangman"])["timed"])
        self.assertTrue(game_modes(games["case"])["timed"])
        self.assertFalse(game_modes(games["case"])["daily"])
        self.assertFalse(game_modes(games["ttt"])["daily"])
        self.assertFalse(game_modes(games["ttt"])["timed"])
        # laser takes **kw and ignores both flags — **kw alone
        # must not count as support.
        self.assertFalse(game_modes(games["laser"])["daily"])
        self.assertFalse(game_modes(games["laser"])["timed"])
        self.assertTrue(game_modes(games["duel"])["difficulty"])
        self.assertFalse(game_modes(games["trivia"])["difficulty"])

    def test_chat_says_so_for_unsupported_flags(self):
        out = self._control("ttt daily", "local:f-ttt")
        self.assertIn("isn't a mode for ttt", out)
        self.assertIn("hangman daily", out)
        out = self._control("hangman daily", "local:f-hang")
        self.assertIn("📅 daily", out)
        self.assertNotIn("isn't a mode", out)
        out = self._control("case timed", "local:f-case")
        self.assertIn("⏱️ timed", out)
        self.assertNotIn("isn't a mode", out)


# ── 6. name collisions ─────────────────────────────────────────────────────

class CollisionTests(_EngineCase):
    def test_alias_and_help_name_each_duel(self):
        self.assertEqual(GAME_ALIASES.get("quizduel"), "duel")
        duel = COMMAND_DETAILS["duel"]["what"]
        self.assertIn("/pvp", duel)
        self.assertIn("/math duel", duel)
        arena = COMMAND_DETAILS["arena"]["what"]
        self.assertIn("/game arena", arena)
        self.assertIn("/arena challenge", arena)
        self.assertIn("bingo", GAME_COMMANDS)

    def test_game_list_names_the_collisions(self):
        out = self._control("list", "local:c-list")
        self.assertIn("/duel = quiz duel", out)
        self.assertIn("/pvp = combat duel", out)
        self.assertIn("/game arena = combat arena", out)


# ── 7. stale reclaim ───────────────────────────────────────────────────────

class ReclaimTests(_EngineCase):
    def test_fresh_table_refuses_honestly(self):
        self.engine.start("local:r-fresh", "rps", ANA, kind="dm")
        out = self.engine.reclaim("local:r-fresh", BO)
        self.assertIn("only 0m idle", out[0])
        self.assertIn("reclaim opens after", out[0])
        self.assertIsNotNone(self.engine.live("local:r-fresh"))

    def test_creator_reclaims_a_stale_table(self):
        room, _ = self.engine.start("local:r-stale", "rps", ANA,
                                    kind="dm")
        room.last_activity = time.time() - 2000
        out = self.engine.reclaim("local:r-stale", ANA)
        self.assertTrue(any("reclaimed" in o for o in out))
        self.assertEqual(room.status, "finished")

    def test_creator_reclaims_a_stale_lobby(self):
        room, _ = self.engine.start("tg:r-lobby", "mafia", ANA,
                                    kind="group")
        self.assertEqual(room.status, "waiting")
        room.last_activity = time.time() - 2000
        out = self.engine.reclaim("tg:r-lobby", ANA)
        self.assertTrue(any("lobby sat idle" in o for o in out))
        self.assertIsNone(self.engine.live("tg:r-lobby"))

    def test_status_card_names_the_way_out(self):
        room, _ = self.engine.start("local:r-status", "rps", ANA,
                                    kind="dm")
        room.last_activity = time.time() - 2000
        self.assertIn("/game reclaim", self.engine.describe(room))


# ── 8. world victor ────────────────────────────────────────────────────────

class WorldVictorTests(_EngineCase):
    def test_retire_names_the_mayor_as_winner(self):
        room, _ = self.engine.start("local:w", "world", ANA, kind="dm")
        game = self.engine.games["world"]
        self.assertIsNone(game.winner(room))  # town still going
        self.engine.move("local:w", "retire", ANA)
        self.assertEqual(room.status, "finished")
        winner = game.winner(room)
        self.assertIsNotNone(winner)
        self.assertEqual(getattr(winner, "key", winner), ANA.key)


# ── 9. mafia lobby nudge ───────────────────────────────────────────────────

class LobbyNudgeTests(_EngineCase):
    def test_waiting_lobby_nudge_names_the_gap(self):
        self.engine.start("tg:n-lobby", "mafia", ANA, kind="group")
        nudge = self.engine.lobby_nudge("tg:n-lobby")
        self.assertIsNotNone(nudge)
        self.assertIn("1/3", nudge[0])
        self.assertIn("/game join", nudge[0])
        self.assertIn("Ana", nudge[0])

    def test_no_lobby_no_nudge(self):
        self.assertIsNone(self.engine.lobby_nudge("local:n-none"))
        out = self._control("nudge", "local:n-none")
        self.assertIn("no lobby is waiting", out)


# ── 10a. per-game season quests ────────────────────────────────────────────

class GameQuestTests(_EngineCase):
    def test_bespoke_and_generic_quests(self):
        self.assertEqual(
            [q["id"] for q in quests_for("trivia")],
            ["trivia-plays-3", "trivia-wins-2", "trivia-score-100"])
        self.assertEqual(len(quests_for("rps")), 2)
        self.assertEqual(len(quests_for("hangman")), 3)
        generic = quests_for("ttt")
        self.assertTrue(all(q["id"].startswith("ttt-") for q in generic))

    def test_quest_completes_and_pays_once(self):
        before = self.engine.store.get_for(ANA).coins
        lines: list[str] = []
        for _ in range(3):
            lines = record_game_finish(
                self.db, self.engine.store, "local:q", "trivia", ANA,
                False, 10)
        self.assertTrue(any("Quiz Night Regular" in line for line in lines))
        self.assertEqual(
            self.engine.store.get_for(ANA).coins, before + 60)
        # a fourth finish pays nothing more for the same quest
        lines = record_game_finish(
            self.db, self.engine.store, "local:q", "trivia", ANA,
            False, 10)
        self.assertFalse(any("Quiz Night Regular" in line
                             for line in lines))

    def test_score_quest_uses_best_single_game(self):
        lines = record_game_finish(
            self.db, self.engine.store, "local:q2", "trivia", ANA,
            True, 150)
        self.assertTrue(any("Century Brain" in line for line in lines))

    def test_engine_finish_feeds_quests(self):
        # numberguess finishes in two moves (see the dead-things
        # helper pattern) and carries the generic quests — three
        # finishes in the SAME chat (one quest scope) complete
        # "Table Regular".
        found = False
        chat = "local:qe"
        for _ in range(3):
            room, _ = self.engine.start(chat, "numberguess", ANA,
                                        kind="dm")
            self.engine.move(chat, "42", ANA)
            out = self.engine.move(chat, str(room.state["a_secret"]),
                                   ANA)
            self.assertEqual(room.status, "finished")
            if any("Table Regular" in o for o in out):
                found = True
        self.assertTrue(found)

    def test_quests_verb(self):
        out = self._control("quests trivia", "local:qv")
        self.assertIn("Quiz Night Regular", out)
        self.assertIn("season", out)


# ── 10b. group bingo ───────────────────────────────────────────────────────

class BingoTests(_EngineCase):
    def test_bingo_is_registered_and_listed(self):
        self.assertIn("bingo", self.engine.games)
        self.assertIn("51 total", self.engine.list_games())
        self.assertIn("bingo", GAME_COMMANDS)

    def test_bingo_buttons_and_draw(self):
        room, opts = self._options("bingo", "local:bingo1")
        self.assertEqual(opts, ["draw", "bingo", "card", "numbers"])
        out = self.engine.move("local:bingo1", "card", ANA)
        self.assertTrue(any("card" in o for o in out))
        out = self.engine.move("local:bingo1", "draw", ANA)
        self.assertGreaterEqual(len(room.state["drawn"]), 2)

    def test_false_bingo_loses_the_turn_then_true_bingo_wins(self):
        room, _ = self.engine.start("local:bingo2", "bingo", ANA,
                                    kind="dm")
        game = self.engine.games["bingo"]
        out = self.engine.move("local:bingo2", "bingo", ANA)
        self.assertTrue(any("no full line" in o for o in out))
        self.assertFalse(room.state.get("done"))
        # force a full first row for the host, then shout for real.
        card = room.state["cards"][ANA.key]
        drawn = {c for c in card[0] if c is not None}
        room.state["drawn"] = sorted(drawn)
        out = self.engine.move("local:bingo2", "bingo", ANA)
        self.assertEqual(room.status, "finished")
        self.assertTrue(any("BINGO" in o for o in out))
        winner = game.winner(room)
        self.assertEqual(getattr(winner, "key", winner), ANA.key)
        self.assertGreater(game.score(room, ANA), 0)


if __name__ == "__main__":
    unittest.main()
