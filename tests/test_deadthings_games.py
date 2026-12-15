"""Dead-things games revival — targeted tests for every item.

A1 invented games from chat · A2 the seven orphaned support modules
wired to their consumers · A3 laser png sends the picture · A4
tournaments auto-advance · A5 mafia's human minimum · A6
describe_options for the remaining 21 games · B2 /game list shows
pvp/raid with the computed total · B3 list buttons cover the whole
catalogue · B4 CLI leaderboard/tournament/season/ratings · C1 games
tool standings actions · C2 the daily invented-game challenge job ·
C3 the post-game recommendation.

Tmp dirs patch ``invent.invention_dir``, ``tournaments.tournament_dir``,
``ghosts.ghost_dir`` and ``tournaments_seasons.seasons_root`` so no
test writes into the repo or the real ~/.devon.
"""
from __future__ import annotations

import io
import json
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.partner.runtime_games import (
    RuntimeGamesMixin,
    _all_game_names,
    _game_text_for_platform,
    _leaderboard_text,
)
from nomorals.cmdline.commands.game import _cmd_game
from nomorals.games import combat as combat_mod
from nomorals.games import ghosts as ghosts_mod
from nomorals.games import invent as invent_mod
from nomorals.games import tournaments as tourn_mod
from nomorals.games import tournaments_seasons as seasons_mod
from nomorals.games.engine import GameEngine
from nomorals.games.gear import forge_loot, forge_loot_declarative
from nomorals.games.jobs import (
    CHALLENGE_JOB,
    CHALLENGE_TOOL,
    ensure_invented_game_challenge_job,
    run_invented_game_challenge_once,
)
from nomorals.games.players import Player
from nomorals.games.recommender import GAME_CLUSTERS, GameRecommender
from nomorals.games.tournaments import load_tournament, new_tournament
from nomorals.games.tournaments_seasons import record_season_results
from nomorals.games.whatsapp_format import (
    format_game_text,
    render_leaderboard_wa,
)
from nomorals.storage.db import Database
from nomorals.tools import games as games_tool


class Ctx:
    def __init__(self, db: Database) -> None:
        self.db = db


ANA = Player.from_sender("telegram", "u1", "Ana")
BO = Player.from_sender("telegram", "u2", "Bo")
CY = Player.from_sender("telegram", "u3", "Cy")
DE = Player.from_sender("telegram", "u4", "De")

TEST_DESIGN = {
    "name": "test_quest",
    "title": "Test Quest",
    "blurb": "a tiny invented quest for tests",
    "min_players": 1,
    "max_players": 4,
    "setup": "You stand at the test gate.",
    "turn": "Do something brave.",
    "win": "The bravest wins.",
    "examples": ["shout -> the gate opens"],
}


def _make_engine():
    db = Database(":memory:")
    db.migrate()
    sent: list[tuple[str, str]] = []
    media: list[tuple[str, str, str]] = []
    engine = GameEngine(
        Ctx(db), send=lambda c, t: sent.append((c, t)),
        send_media=lambda c, p, cap: media.append((c, p, cap)) or True)
    return engine, db, sent, media


class _EngineCase(unittest.TestCase):
    """One engine per test, with the disk-backed game stores pointed
    at tmp dirs so finishes never write into the repo or ~/.devon."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        # registered FIRST so it runs LAST (addCleanup is LIFO):
        # the patch stops run before the dir is deleted.
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        # the patched store roots must EXIST — the real ones mkdir
        # themselves, the patched lambdas just return a path.
        for sub in ("ghosts", "seasons", "tournaments", "invent"):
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
            # addCleanup runs even when setUp fails mid-way (a
            # watchdog-reaped db.migrate() here used to leak the
            # patchers: the tmp dir was then GC-deleted while the
            # leaked tournament_dir patch still pointed at it, and
            # a later test file's new_tournament died with
            # FileNotFoundError on the dead tmp path).
            self.addCleanup(p.stop)
        self.engine, self.db, self.sent, self.media = _make_engine()

    def tearDown(self):
        # only the engine shutdown lives here — the patch stops and
        # the tmp cleanup are addCleanup registrations (setUp), which
        # run after tearDown AND when setUp itself fails, so a patch
        # can never leak past this test. (Stopping a patch twice
        # raises, so tearDown must not stop what addCleanup stops.)
        try:
            self.engine.shutdown()
        except Exception:  # noqa: BLE001 - shutdown must not mask the test
            pass
        # Close the db too: shutdown alone leaks its write-agent
        # pool (4 agents + watchdog per db) — hundreds of threads
        # across a suite starve the box and flake unrelated tests.
        self.db.close()

    def _win_numberguess(self, chat: str, player: Player, **start_kw):
        """Finish a numberguess the player wins; returns (room, move output)."""
        room, _ = self.engine.start(chat, "numberguess", player,
                                    kind=start_kw.get("kind", "dm"),
                                    **{k: v for k, v in start_kw.items()
                                       if k != "kind"})
        self.engine.move(chat, "42", player)
        out = self.engine.move(chat, str(room.state["a_secret"]), player)
        return room, out


# ── A1: invented games playable from chat ──────────────────────────────────

class InventedGameTests(_EngineCase):
    def _install_design(self):
        patcher = mock.patch.object(
            invent_mod, "invention_dir", return_value=self.tmp / "invent")
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.tmp / "invent").mkdir(parents=True, exist_ok=True)
        from nomorals.games.invent import save_design
        save_design(dict(TEST_DESIGN))

    def test_invented_game_startable_from_engine_like_any_game(self):
        self._install_design()
        # the engine loads designs at build (A1) — a fresh engine
        # already has the invented name on its roster.
        engine, _db, _sent, _media = _make_engine()
        try:
            self.assertIn("test_quest", engine.games)
            room, msgs = engine.start("local:a1", "test_quest", ANA,
                                      kind="dm")
            self.assertEqual(room.status, "active")
            self.assertTrue(any("Test Quest" in m for m in msgs))
            game = engine.games["test_quest"]
            opts = game.describe_options(room)
            self.assertEqual(len(opts), 1)
            self.assertIn("brave", opts[0])
            # a move runs through the referee fallback (no model
            # here) without erroring, and the room stays live.
            out = engine.move("local:a1", "I charge the gate!", ANA)
            self.assertTrue(out)
            self.assertEqual(engine.live("local:a1").status, "active")
        finally:
            engine.shutdown()
            _db.close()

    def test_invented_game_winner_and_score_feed_the_settle(self):
        self._install_design()
        engine, _db, _sent, _media = _make_engine()
        try:
            room, _ = engine.start("local:a1b", "test_quest", ANA,
                                   kind="dm")
            game = engine.games["test_quest"]
            room.state["winner"] = "Ana"
            room.state["scores"] = {"Ana": 7}
            self.assertIs(game.winner(room), ANA)
            self.assertEqual(game.score(room, ANA), 7)
            self.assertEqual(game.score(room, BO), 0)
            # the settle path reads winner()/score() — no invented
            # name, no settle.
            engine._finish(room)
            self.assertEqual(room.status, "finished")
        finally:
            engine.shutdown()
            _db.close()

    def test_unknown_invented_name_still_refuses_honestly(self):
        with self.assertRaises(ValueError):
            self.engine.start("local:a1c", "no_such_invention", ANA,
                              kind="dm")


# ── A2: the seven orphaned support modules ─────────────────────────────────

class CountersTellsTests(unittest.TestCase):
    def test_codex_and_grammar_validate(self):
        self.assertEqual(combat_mod.codex_problems(), [])
        self.assertEqual(combat_mod.grammar_problems(), [])

    def test_boss_attack_kinds_and_tells(self):
        self.assertEqual(combat_mod.boss_attack_kind("slam"),
                         "heavy_strike")
        self.assertEqual(combat_mod.boss_attack_kind("cleave"), "frenzy")
        self.assertEqual(combat_mod.boss_attack_kind("nope"), "")
        tell = combat_mod.boss_attack_tell("heavy_strike")
        self.assertTrue(tell)
        self.assertEqual(combat_mod.boss_attack_tell(""), "")

    def test_counter_hint_only_when_known(self):
        self.assertEqual(combat_mod.counter_hint([], "heavy_strike"), "")
        hint = combat_mod.counter_hint(["sidestep"], "heavy_strike")
        self.assertIn("counter", hint.lower())
        self.assertIn("sidestep", hint.lower())

    def test_discovery_records_the_counter(self):
        known: list[str] = []
        found = combat_mod.discover_counter_for(known, "heavy_strike")
        self.assertIsNotNone(found)
        self.assertEqual(found.slug, "sidestep")
        self.assertIn(found.slug, known)
        # discovering twice is a no-op, not a duplicate
        again = combat_mod.discover_counter_for(known, "heavy_strike")
        self.assertIsNotNone(again)
        self.assertEqual(len(known), 1)
        self.assertIsNone(combat_mod.discover_counter_for([], "nope"))


class DeclarativeTests(unittest.TestCase):
    def test_declarative_forge_is_a_real_loot_item(self):
        rng = random.Random(7)
        piece = forge_loot_declarative("broadsword_common", 40, rng=rng)
        self.assertIsNotNone(piece)
        assert piece is not None
        self.assertTrue(piece.slug.startswith("loot:broadsword_common:"))
        self.assertTrue(piece.affixes)
        self.assertIn(piece.rarity, ("magic", "rare", "unique"))
        # mods are the catalog's own mods — every affix name is a
        # real declarative affix, not a second roll table.
        from nomorals.games.declarative import AFFIX_CATALOG
        catalog_names = {d.name for d in AFFIX_CATALOG}
        self.assertTrue(all(n in catalog_names for n, _ in piece.affixes))
        self.assertEqual(piece, piece)  # grantable: describe works
        from nomorals.games.gear import describe_loot
        self.assertIn("broadsword", describe_loot(piece).lower())

    def test_declarative_forge_refuses_raid_only_and_unknown(self):
        rng = random.Random(7)
        self.assertIsNone(forge_loot_declarative("nope", 10, rng=rng))
        from nomorals.games.gear import GEAR_CATALOG
        raid_only = [s for s, d in GEAR_CATALOG.items() if d.raid_only]
        if raid_only:
            self.assertIsNone(
                forge_loot_declarative(raid_only[0], 10, rng=rng))

    def test_forge_loot_still_behaves(self):
        # the pinned forge is untouched by the declarative path.
        piece = forge_loot("broadsword_common", 40, rng=random.Random(7))
        self.assertIsNotNone(piece)
        assert piece is not None
        self.assertTrue(piece.slug.startswith("loot:broadsword_common:"))

    def test_roll_enemy_role_shapes_stats(self):
        from nomorals.games.enemies import roll_enemy
        tank = roll_enemy(random.Random(3), 0, role="tank")
        self.assertEqual(tank["role"], "tank")
        dps = roll_enemy(random.Random(3), 0, role="dps")
        self.assertEqual(dps["role"], "dps")
        # tank: hp 1.6x, dps: atk 1.4x — the role's multipliers,
        # not the archetype's, shaping the foe base.
        self.assertGreater(tank["shaped_base"]["max_hp"],
                           dps["shaped_base"]["max_hp"])
        self.assertGreater(dps["shaped_base"]["atk"],
                           tank["shaped_base"]["atk"])
        plain = roll_enemy(random.Random(3), 0)
        self.assertEqual(plain["role"], "")
        self.assertEqual(
            roll_enemy(random.Random(3), 0, role="not_a_role")["role"], "")


class GhostsTests(_EngineCase):
    def test_ghost_store_round_trips(self):
        from nomorals.games.ghosts import (
            GhostRun,
            best_ghost_for,
            load_ghost_runs,
            rank_vs_ghosts,
            record_ghost_run,
        )
        self.assertEqual(load_ghost_runs("wordchain"), [])
        self.assertTrue(record_ghost_run(
            "wordchain", GhostRun(player="Ana", build="wordchain",
                                  score=50, duration_s=30)))
        self.assertTrue(record_ghost_run(
            "wordchain", GhostRun(player="Bo", build="wordchain",
                                  score=80, duration_s=25)))
        runs = load_ghost_runs("wordchain")
        self.assertEqual(len(runs), 2)
        self.assertEqual(best_ghost_for("wordchain").score, 80)
        pct = rank_vs_ghosts(60, runs)
        self.assertIsNotNone(pct)
        assert pct is not None
        self.assertGreater(pct, 0)

    def test_finish_records_a_ghost_run_and_reports_it(self):
        _room, out = self._win_numberguess("local:ghost", ANA)
        text = "\n".join(out)
        self.assertIn("👻", text)
        from nomorals.games.ghosts import load_ghost_runs
        runs = load_ghost_runs("numberguess")
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].player, "Ana")
        self.assertGreater(runs[0].score, 0)


class NoveltyTests(_EngineCase):
    def test_first_win_pays_novelty_once(self):
        _room, out1 = self._win_numberguess("local:nov1", ANA)
        self.assertIn("novelty", "\n".join(out1).lower())
        _room, out2 = self._win_numberguess("local:nov2", ANA)
        self.assertNotIn("novelty", "\n".join(out2).lower())


class RecommenderTests(_EngineCase):
    def test_clusters_name_only_real_games(self):
        phantoms = {"chess", "twentyquestions", "quizduel", "tictactoe",
                    "minesweeper", "bullscows", "concentration",
                    "digitmemory", "storychain", "escaperoom",
                    "kingofhill", "investigation", "shop"}
        names = {n for cluster in GAME_CLUSTERS.values() for n in cluster}
        self.assertFalse(names & phantoms)
        # every cluster entry is a live engine game — except
        # "market", the games-economy rename of "shop", which stays
        # inert until that rename lands on this branch.
        self.assertTrue(all(n in self.engine.games or n == "market"
                            for n in names))
        self.assertIn("market", names)

    def test_recommender_picks_a_real_game(self):
        rec = GameRecommender(self.db)
        prof = self.engine.store.get_for(ANA)
        pick = rec.recommend(prof, sorted(self.engine.games),
                             player_key=ANA.key)
        self.assertIsNotNone(pick)
        assert pick is not None
        self.assertIn(pick["game"], self.engine.games)

    def test_finish_appends_a_post_game_suggestion(self):
        _room, out = self._win_numberguess("local:rec", ANA)
        text = "\n".join(out)
        self.assertIn("💡", text)
        line = next(l for l in text.split("\n") if "💡" in l)
        suggested = line.split("try")[-1].split("—")[0].strip()
        self.assertIn(suggested, self.engine.games)


class WhatsappFormatTests(_EngineCase):
    def test_format_game_text_is_platform_shaped(self):
        self.assertEqual(format_game_text("**bold** text", "tg:1"),
                         "**bold** text")
        self.assertEqual(format_game_text("**bold** text", "wa:1"),
                         "*bold* text")
        self.assertEqual(format_game_text("plain", "wa:1"), "plain")

    def test_leaderboard_wa_renderer(self):
        text = render_leaderboard_wa(
            "leaderboard", [("Ana", 50), ("Bo", 30)])
        self.assertIn("*🏆 leaderboard*", text)
        self.assertIn("*Ana* — 50", text)

    def test_leaderboard_text_uses_wa_renderer_on_whatsapp(self):
        self.engine.store.record_outcome(
            ANA, won=True, game="wordchain", points=25, coins=0, score=25)
        wa = _leaderboard_text(self.engine, "", None, "wa:99")
        self.assertIn("*🏆 leaderboard*", wa)
        self.assertIn("Ana", wa)
        # the Telegram render styles the name (script unicode), so
        # the assertion is on the score line, not the plain name.
        tg = _leaderboard_text(self.engine, "", None, "tg:99")
        self.assertNotIn("*🏆 leaderboard*", tg)
        self.assertIn("pts", tg)

    def test_game_text_for_platform(self):
        self.assertEqual(_game_text_for_platform("**x**", "wa:1"), "*x*")
        self.assertEqual(_game_text_for_platform("**x**", "tg:1"), "**x**")


class RaidBossTellTests(_EngineCase):
    def test_boss_turn_telegraphs_and_discovers_the_counter(self):
        room, _ = self.engine.start("local:raid", "raid", ANA, kind="dm")
        # one hunter: one "defend" completes the round and the boss
        # slams the defending hunter — the counter visibly works.
        out = self.engine.move("local:raid", "defend", ANA)
        text = "\n".join(out)
        self.assertIn("SLAMS", text)
        self.assertIn("discovers the counter", text)
        known = room.state.get("counters_known", {}).get(ANA.key, [])
        self.assertTrue(known)
        # next round the hunter KNOWS the counter — the hint shows.
        out2 = self.engine.move("local:raid", "attack", ANA)
        self.assertIn("you know the counter", "\n".join(out2))


# ── A3: laser png sends the picture ────────────────────────────────────────

class LaserPngTests(_EngineCase):
    def test_png_move_sends_media_not_a_temp_path(self):
        room, _ = self.engine.start("local:laser", "laser", ANA, kind="dm")
        out = self.engine.move("local:laser", "png", ANA)
        text = "\n".join(out)
        self.assertNotIn("/tmp", text)
        self.assertNotIn("frame saved to", text)
        self.assertEqual(len(self.media), 1)
        chat, path, caption = self.media[0]
        self.assertEqual(chat, "local:laser")
        self.assertTrue(path.endswith(".png"))
        self.assertTrue(Path(path).exists())
        self.assertIn("laser", caption)
        self.assertIn("🖼️ frame sent", text)

    def test_png_without_a_media_callback_names_the_file(self):
        db = Database(":memory:")
        self.addCleanup(db.close)
        db.migrate()
        engine = GameEngine(Ctx(db), send=lambda c, t: None)
        try:
            _room, _ = engine.start("local:laser2", "laser", ANA,
                                    kind="dm")
            out = engine.move("local:laser2", "png", ANA)
            text = "\n".join(out)
            self.assertIn("frame saved to", text)
            self.assertTrue(Path(
                text.split("frame saved to ")[1].split()[0]).exists())
        finally:
            engine.shutdown()
            db.close()


# ── A4: tournaments auto-advance ───────────────────────────────────────────

class TournamentTests(_EngineCase):
    def _tournament(self):
        return new_tournament("Cup", ["numberguess"], ["Ana", "Bo"],
                              rounds=1)

    def test_explicit_tournament_id_advances_the_bracket(self):
        t = self._tournament()
        room, _ = self.engine.start(
            "tg:-100", "numberguess", ANA, kind="group",
            tournament_id=t.id)
        self.engine.move("tg:-100", "42", ANA)
        out = self.engine.move("tg:-100", str(room.state["a_secret"]), ANA)
        self.assertIn("🏅", "\n".join(out))
        t2 = load_tournament(t.id)
        assert t2 is not None
        self.assertEqual(len(t2.matches), 1)
        self.assertEqual(t2.points.get("Ana"), 3)
        self.assertEqual(t2.status, "finished")
        self.assertEqual(t2.winner, "Ana")

    def test_group_game_auto_matches_its_tournament(self):
        t = self._tournament()
        room, _ = self.engine.start("tg:-101", "numberguess", ANA,
                                    kind="group")
        self.engine.move("tg:-101", "42", ANA)
        self.engine.move("tg:-101", str(room.state["a_secret"]), ANA)
        t2 = load_tournament(t.id)
        assert t2 is not None
        self.assertEqual(len(t2.matches), 1)
        self.assertEqual(t2.status, "finished")

    def test_finished_game_records_exactly_once(self):
        t = self._tournament()
        room, _ = self.engine.start(
            "tg:-102", "numberguess", ANA, kind="group",
            tournament_id=t.id)
        self.engine.move("tg:-102", "42", ANA)
        self.engine.move("tg:-102", str(room.state["a_secret"]), ANA)
        # a re-finish (the settlement ledger replays it as applied)
        # must not record the match a second time.
        self.engine._finish(room)
        t2 = load_tournament(t.id)
        assert t2 is not None
        self.assertEqual(len(t2.matches), 1)


# ── A5: mafia's human minimum ──────────────────────────────────────────────

class MafiaLobbyTests(_EngineCase):
    CHAT = "tg:-200"

    def test_one_human_opens_a_lobby_not_a_table(self):
        room, msgs = self.engine.start(self.CHAT, "mafia", ANA,
                                       kind="group")
        self.assertEqual(room.status, "waiting")
        self.assertIn("needs 3 humans", "\n".join(msgs))
        self.assertIsNotNone(self.engine.lobby(self.CHAT))
        self.assertIsNone(self.engine.live(self.CHAT))

    def test_lobby_activates_on_the_third_human(self):
        room, _ = self.engine.start(self.CHAT, "mafia", ANA, kind="group")
        self.engine.join(self.CHAT, BO)
        self.assertEqual(room.status, "waiting")
        msgs = self.engine.join(self.CHAT, CY)
        self.assertEqual(room.status, "active")
        self.assertEqual(len(room.humans), 3)
        self.assertTrue(any("mafia" in m.lower() for m in msgs))
        self.assertIsNone(self.engine.lobby(self.CHAT))

    def test_three_humans_up_front_opens_immediately(self):
        room, msgs = self.engine.start(
            self.CHAT, "mafia", ANA, kind="group",
            players=[ANA, BO, CY])
        self.assertEqual(room.status, "active")
        self.assertNotIn("needs 3 humans", "\n".join(msgs))

    def test_restart_while_waiting_restates_the_lobby(self):
        room, _ = self.engine.start(self.CHAT, "mafia", ANA, kind="group")
        room2, msgs = self.engine.start(self.CHAT, "mafia", ANA,
                                        kind="group")
        self.assertIs(room2, room)
        self.assertIn("needs 3 humans", "\n".join(msgs))

    def test_quit_closes_a_lobby_without_settling(self):
        room, _ = self.engine.start(self.CHAT, "mafia", ANA, kind="group")
        out = self.engine.quit(self.CHAT)
        self.assertIn("lobby is closed", "\n".join(out))
        self.assertIsNone(self.engine.lobby(self.CHAT))

    def test_political_still_plays_with_one_human(self):
        # political is NOT social-deduction: the house fields
        # candidates too, so one human is a real table.
        room, _ = self.engine.start(self.CHAT, "political", ANA,
                                    kind="group")
        self.assertEqual(room.status, "active")


# ── A6: describe_options for the remaining 21 ──────────────────────────────

class DescribeOptionsTests(_EngineCase):
    #: game -> (chat kind, free-text game with no buttons?)
    FREE_TEXT = {"spy", "trivia", "king", "story", "duel"}

    def _options(self, game: str, chat: str = "local:opts"):
        room, _ = self.engine.start(chat, game, ANA, kind="dm")
        return room, self.engine.games[game].describe_options(room)

    def test_free_text_games_offer_real_move_buttons(self):
        # slice 1: a free-text answer is not buttonable, but every one
        # of these games has a real move that is — skip for the
        # answer games, plausible guesses for spy, sentence starters
        # for story. An empty row is no longer the honest answer.
        for game in sorted(self.FREE_TEXT):
            _room, opts = self._options(game, f"local:opts-{game}")
            self.assertTrue(opts, game)
        for game in ("trivia", "king", "duel"):
            _room, opts = self._options(game, f"local:skip-{game}")
            self.assertIn("skip", opts, game)
        _room, opts = self._options("spy", "local:skip-spy")
        self.assertTrue(all(len(o.split()) == 1 for o in opts))
        _room, opts = self._options("story", "local:skip-story")
        self.assertTrue(all(len(o) >= 8 for o in opts))

    def test_wordchain_offers_words_starting_with_the_letter(self):
        _room, opts = self._options("wordchain")
        self.assertTrue(opts)
        self.assertTrue(all(o.startswith("y") for o in opts))
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(out)

    def test_hangman_offers_unguessed_letters(self):
        _room, opts = self._options("hangman")
        self.assertTrue(opts)
        self.assertTrue(all(len(o) == 1 and o.isalpha() for o in opts))
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(out)

    def test_numberguess_offers_the_bisection(self):
        _room, opts = self._options("numberguess")
        self.assertEqual(opts, ["50"])
        out = self.engine.move("local:opts", "50", ANA)
        self.assertTrue(out)
        room = self.engine.live("local:opts")
        opts2 = self.engine.games["numberguess"].describe_options(room)
        self.assertTrue(opts2)
        self.assertTrue(all(o.isdigit() for o in opts2))

    def test_20q_offers_yes_no_questions(self):
        _room, opts = self._options("20q")
        self.assertTrue(opts)
        self.assertTrue(all(o.endswith("?") for o in opts))
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(out)

    def test_digits_offers_the_shown_number(self):
        room, opts = self._options("digits")
        self.assertEqual(opts, [room.state["number"]])
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(any("correct" in o for o in out))

    def test_rpg_offers_the_ways_in(self):
        _room, opts = self._options("rpg")
        self.assertEqual(opts, ["1", "2", "3", "d"])
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(out)

    def test_case_offers_clue_hint_and_interviews(self):
        _room, opts = self._options("case")
        self.assertIn("clue", opts)
        self.assertIn("hint", opts)
        self.assertTrue(any(o.startswith("ask ") for o in opts))
        out = self.engine.move("local:opts", "clue", ANA)
        self.assertTrue(any("clue" in o.lower() for o in out))

    def test_bulls_offers_codes_and_the_lock_move(self):
        _room, opts = self._options("bulls")
        self.assertIn("set 1234", opts)
        codes = [o for o in opts if o.isdigit()]
        self.assertTrue(codes)
        self.assertTrue(all(len(c) == 4 and len(set(c)) == 4
                            for c in codes))
        out = self.engine.move("local:opts", codes[0], ANA)
        self.assertTrue(any("bulls" in o for o in out))

    def test_memory_offers_two_card_flips(self):
        _room, opts = self._options("memory")
        self.assertTrue(opts)
        self.assertTrue(all(o.startswith("flip ") for o in opts))
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(out)

    def test_mines_offers_unopened_squares(self):
        _room, opts = self._options("mines")
        self.assertTrue(opts)
        self.assertTrue(all(o.startswith("open ") for o in opts))
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(any("opened" in o for o in out))

    def test_wordle_offers_five_letter_words(self):
        _room, opts = self._options("wordle")
        self.assertTrue(opts)
        self.assertTrue(all(len(o) == 5 for o in opts))
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(out)

    def test_battleship_offers_unfired_coordinates(self):
        _room, opts = self._options("battleship")
        self.assertTrue(opts)
        self.assertTrue(all(len(o) >= 2 and o[0].isalpha()
                            and o[1:].isdigit() for o in opts))
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(any("fire at" in o for o in out))

    def test_roulette_offers_bets_then_the_spin(self):
        # the bet escrows 10 coins from the games wallet (the
        # profile's coins) — fund the player first, or the bet
        # refuses for insufficient balance and no spin ever opens.
        self.engine.store.add_coins(ANA, 500, reason="test")
        _room, opts = self._options("roulette")
        self.assertIn("bet red", opts)
        self.assertIn("bet black", opts)
        out = self.engine.move("local:opts", "bet red", ANA)
        self.assertTrue(out)
        room = self.engine.live("local:opts")
        opts2 = self.engine.games["roulette"].describe_options(room)
        self.assertEqual(opts2, ["spin"])
        out2 = self.engine.move("local:opts", "spin", ANA)
        self.assertTrue(any("wheel spins" in o for o in out2))

    def test_gomoku_offers_squares_beside_stones(self):
        _room, opts = self._options("gomoku")
        self.assertEqual(opts, ["h8"])
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(out)

    def test_reversi_offers_legal_squares(self):
        _room, opts = self._options("reversi")
        self.assertEqual(set(opts), {"d3", "c4", "f5", "e6"})
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(out)

    def test_checkers_offers_legal_paths(self):
        _room, opts = self._options("checkers")
        self.assertTrue(opts)
        self.assertTrue(all("-" in o for o in opts))
        out = self.engine.move("local:opts", opts[0], ANA)
        self.assertTrue(any("you play" in o for o in out))


# ── B2/B3: the list, and its buttons ────────────────────────────────────────

class ListTests(_EngineCase):
    def test_list_games_shows_pvp_raid_and_the_computed_total(self):
        text = self.engine.list_games()
        self.assertIn("/game pvp", text)
        self.assertIn("/game raid", text)
        self.assertIn("48 total", text)
        self.assertIn("/game roulette", text)
        self.assertIn("/game gomoku", text)
        self.assertIn("/game sudoku", text)

    def test_all_game_names_covers_the_whole_catalogue(self):
        names = _all_game_names(self.engine)
        self.assertEqual(len(names), 48)
        self.assertEqual(len(set(names)), 48)
        for want in ("wordchain", "mafia", "arena", "poker", "laser",
                     "blackjack", "gomoku", "sudoku", "pvp", "raid"):
            self.assertIn(want, names)

    def test_all_game_names_appends_invented_games(self):
        with mock.patch.object(invent_mod, "invention_dir",
                               return_value=self.tmp / "invent"):
            from nomorals.games.invent import save_design
            save_design(dict(TEST_DESIGN))
            engine, _db, _s, _m = _make_engine()
            try:
                names = _all_game_names(engine)
                self.assertIn("test_quest", names)
                self.assertEqual(len(names), 49)
            finally:
                engine.shutdown()
                _db.close()

    def _list_reply(self, chat: str, kind: str = "dm"):
        stub = SimpleNamespace(context=SimpleNamespace())
        stub._game_engine = lambda: self.engine
        return RuntimeGamesMixin._control_game(
            stub, "list", chat, player=ANA, kind=kind)

    def test_list_buttons_cover_the_whole_catalogue(self):
        out = self._list_reply("local:list")
        commands = [cmd for row in out.buttons
                    for (_label, cmd) in row]
        for want in ("game wordchain", "game mafia", "game arena",
                     "game poker", "game laser", "game roulette",
                     "game gomoku", "game reversi", "game checkers",
                     "game sudoku", "game pvp", "game raid"):
            self.assertIn(want, commands, want)
        self.assertIn("game leaderboard", commands)

    def test_list_names_a_waiting_lobby(self):
        self.engine.start("tg:-200", "mafia", ANA, kind="group")
        out = self._list_reply("tg:-200")
        self.assertIn("needs 3 humans", out.text)


# ── B4: CLI standings surfaces ─────────────────────────────────────────────

class CliTests(unittest.TestCase):
    def _args(self, **kw):
        args = SimpleNamespace(
            game_action="", game_name="", game_move=[], png="",
            json=False, tournament_id="", season_group="")
        for key, value in kw.items():
            setattr(args, key, value)
        return args

    def test_parser_builds_the_new_subcommands(self):
        from nomorals.cmdline.parser import _parser
        parser = _parser()
        args = parser.parse_args(["game", "leaderboard"])
        self.assertEqual(args.game_action, "leaderboard")
        args = parser.parse_args(["game", "leaderboard", "wordchain"])
        self.assertEqual(args.game_name, "wordchain")
        args = parser.parse_args(["game", "tournament"])
        self.assertEqual(args.game_action, "tournament")
        args = parser.parse_args(["game", "tournament", "cup-1"])
        self.assertEqual(args.tournament_id, "cup-1")
        args = parser.parse_args(["game", "season"])
        self.assertEqual(args.game_action, "season")
        args = parser.parse_args(["game", "season", "tg:-1"])
        self.assertEqual(args.season_group, "tg:-1")
        args = parser.parse_args(["game", "ratings"])
        self.assertEqual(args.game_action, "ratings")

    def test_parser_has_no_quiz_subcommand(self):
        from nomorals.cmdline.parser import _parser
        parser = _parser()
        # the daily-quiz store lives only on feat/group-games — no
        # same store to reuse here, so no `nm game quiz` (the one
        # reported gap). argparse refuses it outright.
        with self.assertRaises(SystemExit):
            parser.parse_args(["game", "quiz"])

    def test_cli_leaderboard_empty_then_seeded(self):
        db = Database(":memory:")
        self.addCleanup(db.close)
        db.migrate()
        ctx = Ctx(db)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _cmd_game(self._args(game_action="leaderboard"), ctx)
        self.assertEqual(rc, 0)
        self.assertIn("board is empty", buf.getvalue())
        db2 = Database(":memory:")
        self.addCleanup(db2.close)
        db2.migrate()
        ctx2 = Ctx(db2)
        eng = GameEngine(ctx2, send=lambda c, t: None)
        try:
            eng.store.record_outcome(ANA, won=True, game="wordchain",
                                     points=25, coins=0, score=25)
        finally:
            eng.shutdown()
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _cmd_game(self._args(game_action="leaderboard"), ctx2)
        self.assertEqual(rc, 0)
        # the board render styles the name (script unicode) — the
        # score line is the stable assertion.
        self.assertIn("pts", buf.getvalue())

    def test_cli_tournament_lists_and_shows(self):
        tmp = Path(tempfile.mkdtemp())
        db = Database(":memory:")
        self.addCleanup(db.close)
        db.migrate()
        ctx = Ctx(db)
        with mock.patch.object(tourn_mod, "tournament_dir",
                               return_value=tmp):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = _cmd_game(self._args(game_action="tournament"), ctx)
            self.assertEqual(rc, 0)
            self.assertIn("no tournaments yet", buf.getvalue())
            t = new_tournament("Cup", ["wordchain"], ["Ana"], rounds=1)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = _cmd_game(self._args(game_action="tournament"), ctx)
            self.assertEqual(rc, 0)
            self.assertIn("Cup", buf.getvalue())
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = _cmd_game(self._args(game_action="tournament",
                                         tournament_id=t.id), ctx)
            self.assertEqual(rc, 0)
            self.assertIn("Cup", buf.getvalue())
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = _cmd_game(self._args(game_action="tournament",
                                         tournament_id="nope"), ctx)
            self.assertEqual(rc, 1)

    def test_cli_season_empty_then_seeded(self):
        from contextlib import redirect_stderr
        tmp = Path(tempfile.mkdtemp())
        db = Database(":memory:")
        self.addCleanup(db.close)
        db.migrate()
        ctx = Ctx(db)
        with mock.patch.object(seasons_mod, "seasons_root",
                               return_value=tmp):
            buf = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(buf), redirect_stderr(err):
                rc = _cmd_game(self._args(game_action="season"), ctx)
            self.assertEqual(rc, 1)
            self.assertIn("no seasons yet", err.getvalue())
            record_season_results("tg:-1", "wordchain",
                                  [("Ana", "telegram:u1", 10, True)],
                                  context=ctx)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = _cmd_game(self._args(game_action="season",
                                         season_group="tg:-1"), ctx)
            self.assertEqual(rc, 0)
            self.assertIn("Ana", buf.getvalue())

    def test_cli_ratings_empty(self):
        db = Database(":memory:")
        self.addCleanup(db.close)
        db.migrate()
        ctx = Ctx(db)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _cmd_game(self._args(game_action="ratings"), ctx)
        self.assertEqual(rc, 0)
        self.assertIn("no rated players yet", buf.getvalue())


# ── C1: games tool standings actions ────────────────────────────────────────

class _FakeRegistry:
    def __init__(self, ctx):
        self.context = ctx
        self.fns: dict[str, object] = {}

    def register(self, name, description="", capability=None,
                 confirm=False):
        def deco(fn):
            self.fns[name] = fn
            return fn
        return deco


class ToolsStandingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self._patches = [
            mock.patch.object(invent_mod, "invention_dir",
                              return_value=self.tmp / "invent"),
            mock.patch.object(seasons_mod, "seasons_root",
                              return_value=self.tmp / "seasons"),
        ]
        for p in self._patches:
            p.start()
            # addCleanup: a setUp failure (watchdog-reaped migrate)
            # must not leak the patches (see _EngineCase.setUp).
            self.addCleanup(p.stop)
        db = Database(":memory:")
        self.addCleanup(db.close)
        db.migrate()
        self.db = db
        self.reg = _FakeRegistry(Ctx(db))
        games_tool.register(self.reg)
        self.games = self.reg.fns["games"]

    def tearDown(self):
        eng = getattr(self.reg, "_games_engine", None)
        if eng is not None:
            try:
                eng.shutdown()
            except Exception:  # noqa: BLE001 - shutdown must not mask the test
                pass
        self.db.close()

    def test_leaderboard_action(self):
        out = self.games(action="leaderboard")
        self.assertTrue(out["ok"])
        self.assertEqual(out["entries"], [])
        eng = self.reg._games_engine
        eng.store.record_outcome(ANA, won=True, game="wordchain",
                                 points=25, coins=0, score=25)
        out = self.games(action="leaderboard", game="wordchain")
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["entries"]), 1)
        self.assertEqual(out["entries"][0]["name"], "Ana")

    def test_season_action(self):
        record_season_results("tg:-1", "wordchain",
                              [("Ana", "telegram:u1", 10, True)],
                              context=self.reg.context)
        out = self.games(action="season", chat="tg:-1")
        self.assertTrue(out["ok"])
        self.assertEqual(out["standings"][0]["player"], "Ana")
        self.assertEqual(out["standings"][0]["points"], 10)

    def test_ratings_action(self):
        out = self.games(action="ratings")
        self.assertTrue(out["ok"])
        self.assertIn("no rated players yet", out["note"])

    def test_profile_action(self):
        eng = games_tool._engine(self.reg)
        eng.store.record_outcome(ANA, won=True, game="wordchain",
                                 points=25, coins=0, score=25)
        out = self.games(action="profile", name="Ana")
        self.assertTrue(out["ok"])
        self.assertEqual(out["name"], "Ana")
        self.assertEqual(out["wins"], 1)
        # the profile render styles the name (script unicode) — the
        # wallet line ("25 points") is the stable assertion.
        self.assertIn("points", out["note"])
        missing = self.games(action="profile", name="Nobody Here")
        self.assertFalse(missing["ok"])

    def test_start_accepts_a_tournament_link(self):
        out = self.games(action="start", game="wordchain",
                         players="Ana", tournament="cup-9")
        self.assertTrue(out["ok"])
        eng = self.reg._games_engine
        room = eng._rooms.get("spine")
        assert room is not None
        self.assertEqual(room.state.get("_tournament_id"), "cup-9")


# ── C2: the daily invented-game challenge job ───────────────────────────────

class _FakeChallengeEngine:
    def __init__(self, live_room=None):
        self.live_room = live_room
        self.started: list[tuple[str, str]] = []

    def live(self, chat_key):
        return self.live_room

    def start(self, chat_key, game, host, kind="group"):
        self.started.append((chat_key, game))
        return SimpleNamespace(id="r1"), [f"{game} opens — join in!"]


class ChallengeJobTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _install_design(self):
        patcher = mock.patch.object(
            invent_mod, "invention_dir", return_value=self.tmp / "invent")
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.tmp / "invent").mkdir(parents=True, exist_ok=True)
        from nomorals.games.invent import save_design
        save_design(dict(TEST_DESIGN))

    def test_challenge_posts_the_design_to_each_group(self):
        self._install_design()
        posted: list[tuple[str, str]] = []
        eng = _FakeChallengeEngine()
        out = run_invented_game_challenge_once(
            engine=eng, send=lambda c, t: posted.append((c, t)),
            groups=["tg:-1", "tg:-2"], design_name="test_quest")
        self.assertTrue(out["ok"])
        self.assertEqual(out["design"], "test_quest")
        self.assertEqual(out["posted"], ["tg:-1", "tg:-2"])
        self.assertEqual(len(posted), 2)
        self.assertIn("Test Quest", posted[0][1])

    def test_challenge_skips_groups_with_a_live_game(self):
        self._install_design()
        posted: list[tuple[str, str]] = []
        eng = _FakeChallengeEngine(live_room=object())
        out = run_invented_game_challenge_once(
            engine=eng, send=lambda c, t: posted.append((c, t)),
            groups=["tg:-1"], design_name="test_quest")
        self.assertTrue(out["ok"])
        self.assertEqual(out["posted"], [])
        self.assertEqual(out["skipped"], ["tg:-1"])
        self.assertEqual(posted, [])

    def test_challenge_with_no_designs_and_no_model_skips_honestly(self):
        with mock.patch.object(invent_mod, "invention_dir",
                               return_value=self.tmp / "empty"):
            out = run_invented_game_challenge_once(
                engine=_FakeChallengeEngine(),
                send=lambda c, t: None, groups=["tg:-1"])
        self.assertFalse(out["ok"])
        self.assertIn("no invented games", out["reason"])

    def test_challenge_invents_when_the_shelf_is_empty(self):
        design = dict(TEST_DESIGN)
        suggest = lambda prompt: json.dumps(design)  # noqa: E731
        ctx = SimpleNamespace(suggest=suggest)
        posted: list[tuple[str, str]] = []
        (self.tmp / "invent").mkdir(parents=True, exist_ok=True)
        with mock.patch.object(invent_mod, "invention_dir",
                               return_value=self.tmp / "invent"):
            out = run_invented_game_challenge_once(
                context=ctx, engine=_FakeChallengeEngine(),
                send=lambda c, t: posted.append((c, t)),
                groups=["tg:-1"])
        self.assertTrue(out["ok"])
        self.assertEqual(out["design"], "test_quest")
        self.assertEqual(out["posted"], ["tg:-1"])
        self.assertTrue((self.tmp / "invent").exists())
        self.assertTrue(list((self.tmp / "invent").glob("*.json")))

    def test_challenge_with_no_groups_skips_honestly(self):
        self._install_design()
        with mock.patch.object(seasons_mod, "seasons_root",
                               return_value=self.tmp / "seasons"):
            out = run_invented_game_challenge_once(
                context=SimpleNamespace(),
                engine=_FakeChallengeEngine(),
                send=lambda c, t: None)
        self.assertFalse(out["ok"])
        self.assertIn("no game-active groups", out["reason"])

    def test_ensure_job_is_idempotent(self):
        class _Sched:
            def __init__(self):
                self.jobs: list[dict] = []

            def list_jobs(self):
                return self.jobs

            def add(self, name, spec, kind, payload, routine=False):
                job = {"id": "1", "name": name, "spec": spec,
                       "kind": kind, "payload": payload,
                       "routine": routine}
                self.jobs.append(job)
                return job

            def remove(self, jid):
                self.jobs = [j for j in self.jobs if j["id"] != jid]

        sched = _Sched()
        job1 = ensure_invented_game_challenge_job(sched)
        job2 = ensure_invented_game_challenge_job(sched)
        self.assertIs(job1, job2)
        self.assertEqual(len(sched.jobs), 1)
        self.assertEqual(job1["name"], CHALLENGE_JOB)
        self.assertEqual(job1["payload"]["tool"], CHALLENGE_TOOL)
        self.assertTrue(job1["routine"])
        self.assertIsNone(ensure_invented_game_challenge_job(None))


if __name__ == "__main__":
    unittest.main()
