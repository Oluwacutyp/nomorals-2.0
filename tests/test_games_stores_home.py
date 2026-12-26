"""The six other games stores must never write into the repo tree
(slice 56 — the slice-55 leftover #1).

Slice 57 adds the seasons store (``tournaments_seasons``), which
never lived in the repo tree at all: it defaulted to
``~/.devon/community/seasons`` — the community family's home,
genuine production data (the ``community_dir`` override is the
runtime mechanism, and it is never assigned in production code, so
the ``~/.devon`` default always applied) but a second home
convention that ignores ``$NM_HOME`` entirely, has no env knob,
and has no pytest isolation (a bare ``SeasonStore()`` mkdirs and
writes into the real user home). Slice 57 re-roots it the same
way: ``$NM_SEASONS_DIR`` → pytest temp dir → ``$NM_HOME/community/seasons``
(``community``, not ``games`` — the store is defined as the
community dir's ``seasons`` folder, and its tick touches sibling
community stores). The old ``~/.devon/community/seasons`` location
is read-only legacy: loads still read it, the first new record
migrates it into the live store. The async-game sibling in the
same module (``~/.devon/community/async_games``) moves the same
way under ``$NM_ASYNC_GAMES_DIR`` → ``$NM_HOME/community/async_games``.

Slice 58 adds the daily-quiz store (``daily_quiz``), the last games
store outside the pattern: it defaulted to
``~/.devon/community/daily_quiz`` — same defect class as seasons
(no env knob, no pytest isolation, ``quiz_root()`` mirrors
``seasons_root()`` including the ``community_dir`` override). It
moves the same way: ``$NM_DAILY_QUIZ_DIR`` → pytest temp dir →
``$NM_HOME/community/daily_quiz`` (``community``, like seasons —
the store is the community dir's folder, consumed by
``agents/partner/runtime_games.py`` via ``quiz_root(context)``).
The old ``~/.devon/community/daily_quiz`` location is read-only
legacy with the slice-57 pytest guard applied from the start.

Reproduce (pristine base, every slice-58 test here fails except the
``community_dir``-still-wins one, which asserts preserved behaviour):
    TMPDIR=~/workspace/cap-sweep-scratch/s58/tmp \
      ~/.venv-s10/bin/python -m pytest tests/test_games_stores_home.py -q
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nomorals.games import daily_quiz as quiz_mod
from nomorals.games import game_jam as jam_mod
from nomorals.games import gamemaster as gm_mod
from nomorals.games import invent as invent_mod
from nomorals.games import leagues as leagues_mod
from nomorals.games import tournament_predictions as pred_mod
from nomorals.games import tournaments as tourn_mod
from nomorals.games import tournaments_seasons as seasons_mod
from nomorals.games.daily_quiz import DailyQuizStore, quiz_root
from nomorals.games.game_jam import JamStore, jams_root
from nomorals.games.invent import load_designs, save_design
from nomorals.games.leagues import LeagueStore, leagues_root
from nomorals.games.tournament_predictions import (
    PredictionBook,
    load_book,
    prediction_dir,
    save_book,
)
from nomorals.games.tournaments import (
    list_tournaments,
    load_tournament,
    new_tournament,
    tournament_dir,
)
from nomorals.games.tournaments_seasons import (
    AsyncGameStore,
    MurderMysteryGame,
    SeasonStore,
    async_store,
    record_season_results,
    seasons_root,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA = REPO_ROOT / "nomorals" / "games" / "data"

LEGACY = {
    "tournaments": DATA / "tournaments",
    "invented": DATA / "invented",
    "leagues": DATA / "leagues",
    "game_jams": DATA / "game_jams",
    "quests": DATA / "quests",
    "tournament_predictions": DATA / "tournament_predictions",
}

#: The pre-slice-57 seasons/async homes (read-only legacy after the
#: move). Computed live — ``Path.home()`` is the real home here,
#: which is exactly why the move matters.
LEGACY_SEASONS = Path.home() / ".devon" / "community" / "seasons"
LEGACY_ASYNC = Path.home() / ".devon" / "community" / "async_games"
LEGACY_QUIZ = Path.home() / ".devon" / "community" / "daily_quiz"

VALID_DESIGN = {
    "name": "s56_probe_game", "title": "S56 Probe Game",
    "blurb": "a probe", "min_players": 2, "max_players": 4,
    "setup": "start", "turn": "play", "win": "win",
    "examples": ["a -> b"],
}


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _no_pytest(self):
        """Patch the shared pytest detector off (production mode).

        Imported lazily: on the pristine base ``store_home`` does
        not exist yet, and the test must fail, not error at import.
        """
        from nomorals.games import store_home
        return mock.patch.object(store_home, "_under_pytest",
                                 return_value=False)

    def _nm_home(self, home: Path):
        return mock.patch.dict(os.environ, {"NM_HOME": str(home)})


class TournamentHomeTests(_Base):
    def test_tournament_dir_is_outside_repo_tree(self):
        d = tournament_dir()
        self.assertNotEqual(d, LEGACY["tournaments"])
        self.assertNotIn(REPO_ROOT, d.parents,
                         f"tournament_dir() still points into the repo: {d}")
        self.assertTrue(d.is_dir())

    def test_new_tournament_writes_nothing_under_repo_tree(self):
        t = new_tournament("S56 Probe Cup", ["anagram"], [], rounds=1)
        self.assertTrue((tournament_dir() / f"{t.id}.json").exists())
        self.assertIsNotNone(load_tournament(t.id))
        self.assertFalse(
            (LEGACY["tournaments"] / f"{t.id}.json").exists(),
            "new tournament landed in the repo-tree dir")

    def test_nm_tournaments_dir_override_is_honoured(self):
        override = self.tmp / "my-tournaments"
        with mock.patch.dict(os.environ,
                             {"NM_TOURNAMENTS_DIR": str(override)}):
            t = new_tournament("S56 Override Cup", ["anagram"], [],
                               rounds=1)
            self.assertTrue((override / f"{t.id}.json").exists())
            self.assertIsNotNone(load_tournament(t.id))
        self.assertFalse((LEGACY["tournaments"] / f"{t.id}.json").exists())

    def test_production_default_is_nm_home(self):
        home = self.tmp / "home"
        with self._no_pytest(), self._nm_home(home):
            os.environ.pop("NM_TOURNAMENTS_DIR", None)
            self.assertEqual(tournament_dir(), home / "games" / "tournaments")

    def test_legacy_tournament_still_loads_and_migrates(self):
        legacy = self.tmp / "legacy-tournaments"
        legacy.mkdir()
        tid = "s56legacyt"
        (legacy / f"{tid}.json").write_text(json.dumps({
            "id": tid, "name": "Legacy Cup", "games": ["anagram"],
            "players": ["a", "b"], "rounds": 1, "current_round": 1,
            "points": {"a": 0, "b": 0}, "matches": [], "stake": 0,
            "stake_currency": "coins", "antes_collected": False,
            "pot": 0, "status": "open", "winner": None,
            "format": "points", "created_at": 1.0, "group_id": "",
            "members": {},
        }), encoding="utf-8")
        with mock.patch.object(tourn_mod, "_legacy_tournament_dir",
                               return_value=legacy, create=True):
            t = load_tournament(tid)
            self.assertIsNotNone(t)
            assert t is not None
            self.assertEqual(t.name, "Legacy Cup")
            # listed from the legacy location too
            self.assertIn(tid, [x.id for x in list_tournaments(
                active_only=False)])
            # the first new save migrates it into the live store
            t.save()
            self.assertTrue((tournament_dir() / f"{tid}.json").exists())
            self.assertFalse((legacy / f"{tid}.json").exists())
            self.assertEqual(load_tournament(tid).name, "Legacy Cup")
        self.assertFalse((LEGACY["tournaments"] / f"{tid}.json").exists())


class InventHomeTests(_Base):
    def test_invention_dir_is_outside_repo_tree(self):
        from nomorals.games.invent import invention_dir
        d = invention_dir()
        self.assertNotEqual(d, LEGACY["invented"])
        self.assertNotIn(REPO_ROOT, d.parents,
                         f"invention_dir() still points into the repo: {d}")
        self.assertTrue(d.is_dir())

    def test_save_design_writes_nothing_under_repo_tree(self):
        from nomorals.games.invent import invention_dir
        p = save_design(dict(VALID_DESIGN))
        self.assertTrue(p.exists())
        self.assertEqual(p.parent, invention_dir())
        self.assertIn("s56_probe_game",
                      [d["name"] for d in load_designs()])
        self.assertFalse(
            (LEGACY["invented"] / "s56_probe_game.json").exists(),
            "save_design landed in the repo-tree dir")

    def test_nm_invented_dir_override_is_honoured(self):
        override = self.tmp / "my-invented"
        with mock.patch.dict(os.environ,
                             {"NM_INVENTED_DIR": str(override)}):
            p = save_design(dict(VALID_DESIGN))
            self.assertTrue((override / "s56_probe_game.json").exists())
            self.assertEqual(p.parent, override)
        self.assertFalse(
            (LEGACY["invented"] / "s56_probe_game.json").exists())

    def test_production_default_is_nm_home(self):
        from nomorals.games.invent import invention_dir
        home = self.tmp / "home"
        with self._no_pytest(), self._nm_home(home):
            os.environ.pop("NM_INVENTED_DIR", None)
            self.assertEqual(invention_dir(), home / "games" / "invented")

    def test_legacy_design_still_loads_and_migrates(self):
        legacy = self.tmp / "legacy-invented"
        legacy.mkdir()
        (legacy / "s56_legacy_game.json").write_text(json.dumps({
            **VALID_DESIGN, "name": "s56_legacy_game",
            "title": "Legacy Game",
        }), encoding="utf-8")
        with mock.patch.object(invent_mod, "_legacy_invention_dir",
                               return_value=legacy, create=True):
            self.assertIn("s56_legacy_game",
                          [d["name"] for d in load_designs()])
            # saving the same design migrates it into the live store
            save_design({**VALID_DESIGN, "name": "s56_legacy_game",
                         "title": "Legacy Game"})
            self.assertTrue(
                (invent_mod.invention_dir()
                 / "s56_legacy_game.json").exists())
            self.assertFalse((legacy / "s56_legacy_game.json").exists())
        self.assertFalse(
            (LEGACY["invented"] / "s56_legacy_game.json").exists())


class LeagueHomeTests(_Base):
    def test_leagues_root_is_outside_repo_tree(self):
        d = leagues_root()
        self.assertNotEqual(d, LEGACY["leagues"])
        self.assertNotIn(REPO_ROOT, d.parents,
                         f"leagues_root() still points into the repo: {d}")
        self.assertTrue(d.is_dir())

    def test_league_save_writes_nothing_under_repo_tree(self):
        store = LeagueStore()
        store.save("s56-probe", {"group_id": "s56-probe", "math": None,
                                 "film": None, "archive": []})
        self.assertTrue((store.root / "s56-probe.json").exists())
        self.assertEqual(store.load("s56-probe")["group_id"], "s56-probe")
        self.assertFalse(
            (LEGACY["leagues"] / "s56-probe.json").exists(),
            "league save landed in the repo-tree dir")

    def test_nm_leagues_dir_override_is_honoured(self):
        override = self.tmp / "my-leagues"
        with mock.patch.dict(os.environ,
                             {"NM_LEAGUES_DIR": str(override)}):
            store = LeagueStore()
            self.assertEqual(store.root, override)
            store.save("s56-probe", {"group_id": "s56-probe", "math": None,
                                     "film": None, "archive": []})
            self.assertTrue((override / "s56-probe.json").exists())
        self.assertFalse((LEGACY["leagues"] / "s56-probe.json").exists())

    def test_production_default_is_nm_home(self):
        home = self.tmp / "home"
        with self._no_pytest(), self._nm_home(home):
            os.environ.pop("NM_LEAGUES_DIR", None)
            self.assertEqual(leagues_root(), home / "games" / "leagues")

    def test_community_dir_still_wins_over_the_default(self):
        from types import SimpleNamespace
        ctx = SimpleNamespace(settings=SimpleNamespace(
            community_dir=str(self.tmp / "community")))
        self.assertEqual(leagues_root(ctx),
                         self.tmp / "community" / "leagues")

    def test_legacy_league_still_loads_and_migrates(self):
        legacy = self.tmp / "legacy-leagues"
        legacy.mkdir()
        (legacy / "s56-legacy.json").write_text(json.dumps({
            "group_id": "s56-legacy", "math": None, "film": None,
            "archive": [],
        }), encoding="utf-8")
        with mock.patch.object(leagues_mod, "_legacy_leagues_root",
                               return_value=legacy, create=True):
            store = LeagueStore()
            data = store.load("s56-legacy")
            self.assertEqual(data["group_id"], "s56-legacy")
            store.save("s56-legacy", {**data, "math": {"season": "x"}})
            self.assertTrue((store.root / "s56-legacy.json").exists())
            self.assertFalse((legacy / "s56-legacy.json").exists())
            self.assertEqual(store.load("s56-legacy")["math"],
                             {"season": "x"})
        self.assertFalse((LEGACY["leagues"] / "s56-legacy.json").exists())


class JamHomeTests(_Base):
    def test_jams_root_is_outside_repo_tree(self):
        d = jams_root()
        self.assertNotEqual(d, LEGACY["game_jams"])
        self.assertNotIn(REPO_ROOT, d.parents,
                         f"jams_root() still points into the repo: {d}")
        self.assertTrue(d.is_dir())

    def test_jam_save_writes_nothing_under_repo_tree(self):
        store = JamStore()
        store.save_all("s56-probe", [{"id": "jam1",
                                      "group_id": "s56-probe"}])
        self.assertTrue((store.root / "s56-probe.json").exists())
        self.assertEqual(store.load_all("s56-probe")[0]["id"], "jam1")
        self.assertFalse(
            (LEGACY["game_jams"] / "s56-probe.json").exists(),
            "jam save landed in the repo-tree dir")

    def test_nm_game_jams_dir_override_is_honoured(self):
        override = self.tmp / "my-jams"
        with mock.patch.dict(os.environ,
                             {"NM_GAME_JAMS_DIR": str(override)}):
            store = JamStore()
            self.assertEqual(store.root, override)
            store.save_all("s56-probe", [{"id": "jam1"}])
            self.assertTrue((override / "s56-probe.json").exists())
        self.assertFalse((LEGACY["game_jams"] / "s56-probe.json").exists())

    def test_production_default_is_nm_home(self):
        home = self.tmp / "home"
        with self._no_pytest(), self._nm_home(home):
            os.environ.pop("NM_GAME_JAMS_DIR", None)
            self.assertEqual(jams_root(), home / "games" / "game_jams")

    def test_community_dir_still_wins_over_the_default(self):
        from types import SimpleNamespace
        ctx = SimpleNamespace(settings=SimpleNamespace(
            community_dir=str(self.tmp / "community")))
        self.assertEqual(jams_root(ctx),
                         self.tmp / "community" / "game_jams")

    def test_legacy_jam_still_loads_and_migrates(self):
        legacy = self.tmp / "legacy-jams"
        legacy.mkdir()
        (legacy / "s56-legacy.json").write_text(json.dumps([
            {"id": "jam-old", "group_id": "s56-legacy"},
        ]), encoding="utf-8")
        with mock.patch.object(jam_mod, "_legacy_jams_root",
                               return_value=legacy, create=True):
            store = JamStore()
            self.assertEqual(store.load_all("s56-legacy")[0]["id"],
                             "jam-old")
            store.save_all("s56-legacy", [
                {"id": "jam-old", "group_id": "s56-legacy"},
                {"id": "jam-new", "group_id": "s56-legacy"}])
            self.assertTrue((store.root / "s56-legacy.json").exists())
            self.assertFalse((legacy / "s56-legacy.json").exists())
            self.assertEqual(
                [j["id"] for j in store.load_all("s56-legacy")],
                ["jam-old", "jam-new"])
        self.assertFalse(
            (LEGACY["game_jams"] / "s56-legacy.json").exists())


class QuestHomeTests(_Base):
    def test_quest_default_dir_is_outside_repo_tree(self):
        qb = gm_mod.QuestBoard(seed=0)
        self.assertNotEqual(qb.data_dir, LEGACY["quests"])
        self.assertNotIn(REPO_ROOT, qb.data_dir.parents,
                         f"QuestBoard default still points into the repo: "
                         f"{qb.data_dir}")
        self.assertTrue(qb.data_dir.is_dir())

    def test_quest_post_writes_nothing_under_repo_tree(self):
        qb = gm_mod.QuestBoard(seed=0)
        q = qb.post("s56-probe", "Probe Quest", "Do the probe")
        self.assertTrue((qb.data_dir / "s56-probe.json").exists())
        self.assertEqual(qb.active("s56-probe")[0]["id"], q["id"])
        self.assertFalse(
            (LEGACY["quests"] / "s56-probe.json").exists(),
            "quest post landed in the repo-tree dir")

    def test_nm_quests_dir_override_is_honoured(self):
        override = self.tmp / "my-quests"
        with mock.patch.dict(os.environ,
                             {"NM_QUESTS_DIR": str(override)}):
            qb = gm_mod.QuestBoard(seed=0)
            self.assertEqual(qb.data_dir, override)
            qb.post("s56-probe", "Probe Quest", "Do the probe")
            self.assertTrue((override / "s56-probe.json").exists())
        self.assertFalse((LEGACY["quests"] / "s56-probe.json").exists())

    def test_production_default_is_nm_home(self):
        home = self.tmp / "home"
        with self._no_pytest(), self._nm_home(home):
            os.environ.pop("NM_QUESTS_DIR", None)
            qb = gm_mod.QuestBoard(seed=0)
            self.assertEqual(qb.data_dir, home / "games" / "quests")

    def test_legacy_quests_still_load_and_migrate(self):
        legacy = self.tmp / "legacy-quests"
        legacy.mkdir()
        (legacy / "s56-legacy.json").write_text(json.dumps({
            "quests": [{"id": "qold", "title": "Old Quest",
                        "objective": "old", "beats": [], "beats_done": 0,
                        "twist": "", "twist_revealed": False,
                        "reward_xp": 50, "reward_coins": 25,
                        "difficulty": 2, "status": "active",
                        "posted_at": 1.0}],
            "continuity": ["old fact"],
        }), encoding="utf-8")
        with mock.patch.object(gm_mod, "_legacy_quests_dir",
                               return_value=legacy, create=True):
            qb = gm_mod.QuestBoard(seed=0)
            self.assertEqual(
                [q["id"] for q in qb.active("s56-legacy")], ["qold"])
            self.assertEqual(qb.continuity("s56-legacy"), ["old fact"])
            qb.post("s56-legacy", "New Quest", "Do the new thing")
            self.assertTrue((qb.data_dir / "s56-legacy.json").exists())
            self.assertFalse((legacy / "s56-legacy.json").exists())
            self.assertEqual(
                [q["title"] for q in qb.active("s56-legacy")],
                ["Old Quest", "New Quest"])
            self.assertEqual(qb.continuity("s56-legacy"), ["old fact"])
        self.assertFalse((LEGACY["quests"] / "s56-legacy.json").exists())


class PredictionHomeTests(_Base):
    def test_prediction_dir_is_outside_repo_tree(self):
        d = prediction_dir()
        self.assertNotEqual(d, LEGACY["tournament_predictions"])
        self.assertNotIn(REPO_ROOT, d.parents,
                         f"prediction_dir() still points into the repo: {d}")
        self.assertTrue(d.is_dir())

    def test_save_book_writes_nothing_under_repo_tree(self):
        book = PredictionBook(tournament_id="s56-probe", created_at=1.0)
        p = save_book(book)
        self.assertTrue(p.exists())
        self.assertEqual(p.parent, prediction_dir())
        self.assertIsNotNone(load_book("s56-probe"))
        self.assertFalse(
            (LEGACY["tournament_predictions"] / "s56-probe.json").exists(),
            "save_book landed in the repo-tree dir")

    def test_nm_tournament_predictions_dir_override_is_honoured(self):
        override = self.tmp / "my-predictions"
        with mock.patch.dict(
                os.environ,
                {"NM_TOURNAMENT_PREDICTIONS_DIR": str(override)}):
            p = save_book(PredictionBook(tournament_id="s56-probe",
                                         created_at=1.0))
            self.assertEqual(p.parent, override)
            self.assertTrue((override / "s56-probe.json").exists())
        self.assertFalse(
            (LEGACY["tournament_predictions"] / "s56-probe.json").exists())

    def test_production_default_is_nm_home(self):
        home = self.tmp / "home"
        with self._no_pytest(), self._nm_home(home):
            os.environ.pop("NM_TOURNAMENT_PREDICTIONS_DIR", None)
            self.assertEqual(prediction_dir(),
                             home / "games" / "tournament_predictions")

    def test_legacy_book_still_loads_and_migrates(self):
        legacy = self.tmp / "legacy-predictions"
        legacy.mkdir()
        (legacy / "s56-legacy.json").write_text(json.dumps({
            "tournament_id": "s56-legacy", "group_id": "",
            "currency": "coins", "markets": {}, "seq": 3,
            "leaderboard": {}, "created_at": 1.0,
        }), encoding="utf-8")
        with mock.patch.object(pred_mod, "_legacy_prediction_dir",
                               return_value=legacy, create=True):
            book = load_book("s56-legacy")
            self.assertIsNotNone(book)
            assert book is not None
            self.assertEqual(book.seq, 3)
            save_book(book)
            self.assertTrue(
                (prediction_dir() / "s56-legacy.json").exists())
            self.assertFalse((legacy / "s56-legacy.json").exists())
            self.assertEqual(load_book("s56-legacy").seq, 3)
        self.assertFalse(
            (LEGACY["tournament_predictions"] / "s56-legacy.json").exists())


class SeasonHomeTests(_Base):
    """Slice 57: the seasons store out of ~/.devon (see module docstring)."""

    def test_seasons_root_is_outside_the_old_devon_home(self):
        d = seasons_root()
        self.assertNotEqual(d, LEGACY_SEASONS)
        self.assertNotIn(Path.home() / ".devon", d.parents,
                         f"seasons_root() still points into ~/.devon: {d}")
        self.assertNotIn(REPO_ROOT, d.parents,
                         f"seasons_root() points into the repo: {d}")
        self.assertTrue(d.is_dir())

    def test_season_write_lands_outside_the_old_devon_home(self):
        gid = "s57-probe-group"
        # even on pristine code this probe must not leave a file in
        # the real home behind: remove it if the write landed there
        self.addCleanup(lambda: (LEGACY_SEASONS / f"{gid}.json").unlink(
            missing_ok=True))
        out = record_season_results(gid, "anagram",
                                    [("Alice", "m-alice", 10, True)],
                                    now=1760000000.0)
        self.assertEqual(out["recorded"], 1)
        self.assertTrue((seasons_root() / f"{gid}.json").exists())
        self.assertFalse(
            (LEGACY_SEASONS / f"{gid}.json").exists(),
            "season write landed in the old ~/.devon home")

    def test_nm_seasons_dir_override_is_honoured(self):
        override = self.tmp / "my-seasons"
        with mock.patch.dict(os.environ,
                             {"NM_SEASONS_DIR": str(override)}):
            self.assertEqual(seasons_root(), override)
            self.assertEqual(SeasonStore().root, override)
            out = record_season_results(
                "s57-probe-group", "anagram",
                [("Alice", "m-alice", 10, True)], now=1760000000.0)
            self.assertEqual(out["recorded"], 1)
            self.assertTrue((override / "s57-probe-group.json").exists())
        self.assertFalse(
            (LEGACY_SEASONS / "s57-probe-group.json").exists())

    def test_production_default_is_nm_home_community(self):
        home = self.tmp / "home"
        with self._no_pytest(), self._nm_home(home):
            os.environ.pop("NM_SEASONS_DIR", None)
            self.assertEqual(seasons_root(),
                             home / "community" / "seasons")
            self.assertEqual(SeasonStore().root,
                             home / "community" / "seasons")

    def test_community_dir_still_wins_over_the_default(self):
        from types import SimpleNamespace
        ctx = SimpleNamespace(settings=SimpleNamespace(
            community_dir=str(self.tmp / "community")))
        self.assertEqual(seasons_root(ctx),
                         self.tmp / "community" / "seasons")

    def test_real_devon_home_is_never_consulted_under_pytest(self):
        # The guard itself: with the real (unpatched) legacy root,
        # disabled under pytest — a test run must never read,
        # migrate, or delete the user's real season data. With a
        # patched (test-controlled) legacy root, enabled.
        self.assertFalse(seasons_mod._legacy_seasons_enabled())
        with mock.patch.object(seasons_mod, "_legacy_seasons_root",
                               return_value=self.tmp / "legacy",
                               create=True):
            self.assertTrue(seasons_mod._legacy_seasons_enabled())

    def test_legacy_season_still_loads_and_migrates(self):
        legacy = self.tmp / "legacy-seasons"
        legacy.mkdir()
        gid = "s57-legacy"
        (legacy / f"{gid}.json").write_text(json.dumps({
            "group_id": gid,
            "season": {"id": "2025-Q4", "group_id": gid,
                       "name": "Season 2025-Q4", "starts_at": 1.0,
                       "ends_at": 2.0, "status": "active"},
            "board": {"season_id": "2025-Q4", "group_id": gid,
                      "points": {"Alice": 10}, "wins": {"Alice": 1},
                      "games": {"Alice": 1}, "history": []},
            "members": {"Alice": "m-alice"}, "archive": [],
        }), encoding="utf-8")
        with mock.patch.object(seasons_mod, "_legacy_seasons_root",
                               return_value=legacy, create=True):
            store = SeasonStore()
            # listed from the legacy location too (live wins on clash)
            self.assertIn(gid, store.group_ids())
            data = store.load(gid)
            self.assertEqual(data["board"]["points"], {"Alice": 10})
            # the first new save migrates it into the live store
            store.save(gid, {**data, "members": {"Alice": "m-alice",
                                                 "Bob": "m-bob"}})
            self.assertTrue((store.root / f"{gid}.json").exists())
            self.assertFalse((legacy / f"{gid}.json").exists())
            self.assertEqual(store.load(gid)["members"],
                             {"Alice": "m-alice", "Bob": "m-bob"})
            self.assertIn(gid, store.group_ids())
        self.assertFalse((LEGACY_SEASONS / f"{gid}.json").exists())


class AsyncGameHomeTests(_Base):
    """Slice 57: the async-game sibling in the same module."""

    def test_async_root_is_outside_the_old_devon_home(self):
        d = async_store(None).root
        self.assertNotEqual(d, LEGACY_ASYNC)
        self.assertNotIn(Path.home() / ".devon", d.parents,
                         f"async store still points into ~/.devon: {d}")
        self.assertNotIn(REPO_ROOT, d.parents,
                         f"async store points into the repo: {d}")
        self.assertTrue(d.is_dir())

    def test_async_save_lands_outside_the_old_devon_home(self):
        gid = "s57-probe-group"
        self.addCleanup(lambda: (LEGACY_ASYNC / f"{gid}.json").unlink(
            missing_ok=True))
        store = async_store(None)
        game = MurderMysteryGame(gid, ["Alice", "Bob"], seed=1)
        store.save(game.state)
        self.assertTrue((store.root / f"{gid}.json").exists())
        self.assertIsNotNone(store.load(gid, game.state.id))
        self.assertFalse(
            (LEGACY_ASYNC / f"{gid}.json").exists(),
            "async save landed in the old ~/.devon home")

    def test_nm_async_games_dir_override_is_honoured(self):
        override = self.tmp / "my-async"
        with mock.patch.dict(os.environ,
                             {"NM_ASYNC_GAMES_DIR": str(override)}):
            store = async_store(None)
            self.assertEqual(store.root, override)
            game = MurderMysteryGame("s57-probe-group", ["Alice", "Bob"],
                                    seed=1)
            store.save(game.state)
            self.assertTrue((override / "s57-probe-group.json").exists())
        self.assertFalse(
            (LEGACY_ASYNC / "s57-probe-group.json").exists())

    def test_production_default_is_nm_home_community(self):
        home = self.tmp / "home"
        with self._no_pytest(), self._nm_home(home):
            os.environ.pop("NM_ASYNC_GAMES_DIR", None)
            self.assertEqual(async_store(None).root,
                             home / "community" / "async_games")
            self.assertEqual(AsyncGameStore().root,
                             home / "community" / "async_games")

    def test_community_dir_still_wins_over_the_default(self):
        from types import SimpleNamespace
        ctx = SimpleNamespace(settings=SimpleNamespace(
            community_dir=str(self.tmp / "community")))
        self.assertEqual(async_store(ctx).root,
                         self.tmp / "community" / "async_games")

    def test_real_devon_home_is_never_consulted_under_pytest(self):
        # The guard itself (async twin of the seasons guard).
        self.assertFalse(seasons_mod._legacy_async_enabled())
        with mock.patch.object(seasons_mod, "_legacy_async_root",
                               return_value=self.tmp / "legacy",
                               create=True):
            self.assertTrue(seasons_mod._legacy_async_enabled())

    def test_legacy_async_game_still_loads_and_migrates(self):
        legacy = self.tmp / "legacy-async"
        legacy.mkdir()
        gid = "s57-legacy"
        (legacy / f"{gid}.json").write_text(json.dumps([{
            "id": "g1", "game": "murder_mystery", "group_id": gid,
            "players": ["Alice", "Bob"], "phase": "investigating",
            "state": {"culprit": "Bob", "clues": [], "revealed": [],
                      "accusations": {}, "solved_by": None},
            "members": {}, "created_ts": 1.0, "updated_ts": 1.0,
            "deadline_ts": None,
        }]), encoding="utf-8")
        with mock.patch.object(seasons_mod, "_legacy_async_root",
                               return_value=legacy, create=True):
            store = AsyncGameStore()
            games = store.load_all(gid)
            self.assertEqual([g.id for g in games], ["g1"])
            # re-saving the same game migrates it into the live store
            store.save(games[0])
            self.assertTrue((store.root / f"{gid}.json").exists())
            self.assertFalse((legacy / f"{gid}.json").exists())
            self.assertEqual([g.id for g in store.load_all(gid)], ["g1"])
        self.assertFalse((LEGACY_ASYNC / f"{gid}.json").exists())


class DailyQuizHomeTests(_Base):
    """Slice 58: the daily-quiz store out of ~/.devon (see module docstring)."""

    def test_quiz_root_is_outside_the_old_devon_home(self):
        d = quiz_root()
        self.assertNotEqual(d, LEGACY_QUIZ)
        self.assertNotIn(Path.home() / ".devon", d.parents,
                         f"quiz_root() still points into ~/.devon: {d}")
        self.assertNotIn(REPO_ROOT, d.parents,
                         f"quiz_root() points into the repo: {d}")
        self.assertTrue(d.is_dir())

    def test_quiz_write_lands_outside_the_old_devon_home(self):
        gid = "s58-probe-group"
        # even on pristine code this probe must not leave a file in
        # the real home behind: remove it if the write landed there
        self.addCleanup(lambda: (LEGACY_QUIZ / f"{gid}.json").unlink(
            missing_ok=True))
        store = DailyQuizStore()
        store.save(gid, {"group_id": gid, "enabled": True, "hour_utc": 9,
                         "round": None, "members": {}, "last_posted_date": ""})
        self.assertTrue((store.root / f"{gid}.json").exists())
        self.assertEqual(store.load(gid)["enabled"], True)
        self.assertFalse(
            (LEGACY_QUIZ / f"{gid}.json").exists(),
            "quiz write landed in the old ~/.devon home")

    def test_nm_daily_quiz_dir_override_is_honoured(self):
        override = self.tmp / "my-quiz"
        with mock.patch.dict(os.environ,
                             {"NM_DAILY_QUIZ_DIR": str(override)}):
            self.assertEqual(quiz_root(), override)
            self.assertEqual(DailyQuizStore().root, override)
            store = DailyQuizStore()
            store.save("s58-probe-group",
                       {"group_id": "s58-probe-group", "enabled": True,
                        "hour_utc": 9, "round": None, "members": {},
                        "last_posted_date": ""})
            self.assertTrue((override / "s58-probe-group.json").exists())
            # the env knob wins over a context community_dir too
            from types import SimpleNamespace
            ctx = SimpleNamespace(settings=SimpleNamespace(
                community_dir=str(self.tmp / "community")))
            self.assertEqual(quiz_root(ctx), override)
        self.assertFalse(
            (LEGACY_QUIZ / "s58-probe-group.json").exists())

    def test_production_default_is_nm_home_community(self):
        home = self.tmp / "home"
        with self._no_pytest(), self._nm_home(home):
            os.environ.pop("NM_DAILY_QUIZ_DIR", None)
            self.assertEqual(quiz_root(),
                             home / "community" / "daily_quiz")
            self.assertEqual(DailyQuizStore().root,
                             home / "community" / "daily_quiz")

    def test_community_dir_still_wins_over_the_default(self):
        from types import SimpleNamespace
        ctx = SimpleNamespace(settings=SimpleNamespace(
            community_dir=str(self.tmp / "community")))
        self.assertEqual(quiz_root(ctx),
                         self.tmp / "community" / "daily_quiz")

    def test_real_devon_home_is_never_consulted_under_pytest(self):
        # The guard itself: with the real (unpatched) legacy root,
        # disabled under pytest — a test run must never read,
        # migrate, or delete the user's real quiz data. With a
        # patched (test-controlled) legacy root, enabled.
        self.assertFalse(quiz_mod._legacy_quiz_enabled())
        with mock.patch.object(quiz_mod, "_legacy_quiz_root",
                               return_value=self.tmp / "legacy",
                               create=True):
            self.assertTrue(quiz_mod._legacy_quiz_enabled())

    def test_legacy_quiz_still_loads_and_migrates(self):
        legacy = self.tmp / "legacy-quiz"
        legacy.mkdir()
        gid = "s58-legacy"
        (legacy / f"{gid}.json").write_text(json.dumps({
            "group_id": gid, "enabled": True, "hour_utc": 18,
            "round": None, "members": {"Ada": "telegram:111"},
            "last_posted_date": "2026-12-15",
        }), encoding="utf-8")
        with mock.patch.object(quiz_mod, "_legacy_quiz_root",
                               return_value=legacy, create=True):
            store = DailyQuizStore()
            # listed from the legacy location too (live wins on clash)
            self.assertIn(gid, store.group_ids())
            data = store.load(gid)
            self.assertTrue(data["enabled"])
            self.assertEqual(data["hour_utc"], 18)
            self.assertEqual(data["members"], {"Ada": "telegram:111"})
            # the first new save migrates it into the live store
            store.save(gid, {**data, "members": {"Ada": "telegram:111",
                                                 "Bob": "telegram:222"}})
            self.assertTrue((store.root / f"{gid}.json").exists())
            self.assertFalse((legacy / f"{gid}.json").exists())
            self.assertEqual(store.load(gid)["members"],
                             {"Ada": "telegram:111", "Bob": "telegram:222"})
            self.assertIn(gid, store.group_ids())
        self.assertFalse((LEGACY_QUIZ / f"{gid}.json").exists())

    def test_real_home_marker_survives_a_store_run(self):
        # The slice-57 data-loss guard, pinned for the quiz store:
        # a file sitting in the real legacy home must be untouched
        # by a run that loads and saves the same group id through
        # a live (temp) store — the guard keeps the legacy location
        # off-limits under pytest unless a test patches it. The
        # test plants its own marker and removes it afterwards, so
        # it needs no pre-existing state in the real home.
        gid = "s58-test-marker"
        marker = LEGACY_QUIZ / f"{gid}.json"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({
            "group_id": gid, "enabled": True, "hour_utc": 9,
            "round": None, "members": {"Ada": "telegram:111"},
            "last_posted_date": "2026-12-15",
        }), encoding="utf-8")
        self.addCleanup(lambda: marker.unlink(missing_ok=True))
        before = marker.read_bytes()
        store = DailyQuizStore()
        # the real-home group must be invisible to the live store…
        self.assertNotIn(gid, store.group_ids())
        self.assertFalse(store.load(gid)["enabled"])
        # …and a save of the same group id must not migrate it away
        store.save(gid, {"group_id": gid, "enabled": False,
                         "hour_utc": 9, "round": None, "members": {},
                         "last_posted_date": ""})
        self.assertTrue(marker.exists())
        self.assertEqual(marker.read_bytes(), before)
        self.assertTrue((store.root / f"{gid}.json").exists())

