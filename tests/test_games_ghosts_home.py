"""Ghost-run storage must never write into the repo tree (slice 55).

Slice 48 noted that running the games tests writes ghost-run JSON
into ``nomorals/games/data/ghosts/`` in the worktree and had to
remove the files before committing. The cause: ``ghost_dir()``
hardcoded ``Path(__file__).parent / "data" / "ghosts"`` — a path
under the repo tree — with no env knob and no test guard, and
``GameEngine._finish_inner`` records every finished human run
there. Eleven games test files pollute it (see
docs/CAPS_SWEEP_SLICE55.md for the full attribution).

The store now resolves as: ``$NM_GHOSTS_DIR`` override, else a
per-process temp dir while running under pytest, else
``$NM_HOME/games/ghosts`` in production. The old repo-tree location
is read-only legacy: loads still read it so existing recorded runs
keep ranking, but nothing new is ever written there.

Reproduce (pristine base, every test here fails):
    TMPDIR=~/workspace/cap-sweep-scratch/s55/tmp \
      ~/.venv-s10/bin/python -m pytest tests/test_games_ghosts_home.py -q
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nomorals.games import ghosts as ghosts_mod
from nomorals.games.engine import GameEngine
from nomorals.games.ghosts import (
    GhostRun, ghost_dir, load_ghost_runs, record_ghost_run,
)
from nomorals.games.players import Player
from nomorals.storage.db import Database

REPO_ROOT = Path(__file__).resolve().parents[1]
LEGACY_DIR = REPO_ROOT / "nomorals" / "games" / "data" / "ghosts"


class Ctx:
    def __init__(self, db: Database) -> None:
        self.db = db


def make_engine():
    db = Database(":memory:")
    db.migrate()
    sent: list[str] = []
    engine = GameEngine(Ctx(db), send=lambda chat, text: sent.append(text))
    return engine, db, sent


ADA = Player.from_sender("telegram", "456", "Ada")


def _finish_anagram(engine: GameEngine):
    """Play a full easy anagram match as Ada until it closes — the
    same path that used to write ``anagram.json`` into the repo."""
    room, _ = engine.start("t:gh1", "anagram", ADA, difficulty="easy")
    for _ in range(60):
        if room.state.get("over"):
            break
        s = room.state
        cur = room.current
        if cur is not None and not cur.is_ai:
            engine.move("t:gh1", s["words"][s["round"]], cur)
        else:
            engine.move("t:gh1", "zzzzz", ADA)
    return room


class GhostHomeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_ghost_dir_is_outside_repo_tree(self):
        d = ghost_dir()
        self.assertNotEqual(d, LEGACY_DIR)
        self.assertNotIn(REPO_ROOT, d.parents,
                         f"ghost_dir() still points into the repo: {d}")
        self.assertTrue(d.is_dir())

    def test_engine_finish_writes_nothing_under_repo_tree(self):
        before = len(load_ghost_runs("anagram"))
        engine, db, _sent = make_engine()
        try:
            room = _finish_anagram(engine)
            self.assertTrue(room.state.get("over"),
                            "anagram match did not close")
        finally:
            engine.shutdown()
            db.close()
        # the finish recorded the run — just not under the repo tree
        self.assertGreater(len(load_ghost_runs("anagram")), before)
        self.assertFalse(LEGACY_DIR.exists(),
                         "engine finish recreated the repo-tree ghosts dir")

    def test_nm_ghosts_dir_override_is_honoured(self):
        override = self.tmp / "my-ghosts"
        with mock.patch.dict(os.environ,
                             {"NM_GHOSTS_DIR": str(override)}):
            self.assertTrue(record_ghost_run(
                "override-game",
                GhostRun(player="Ada", build="override-game",
                         score=42, duration_s=1.0)))
            self.assertTrue((override / "override-game.json").exists())
            runs = load_ghost_runs("override-game")
        self.assertEqual([r.score for r in runs], [42])
        self.assertFalse(LEGACY_DIR.exists())

    def test_production_default_is_nm_home(self):
        home = self.tmp / "home"
        with mock.patch.dict(os.environ, {"NM_HOME": str(home)}), \
                mock.patch.object(ghosts_mod, "_under_pytest",
                                  return_value=False, create=True):
            os.environ.pop("NM_GHOSTS_DIR", None)
            self.assertEqual(ghost_dir(), home / "games" / "ghosts")

    def test_legacy_runs_still_rank(self):
        legacy = self.tmp / "legacy-ghosts"
        legacy.mkdir()
        (legacy / "old-game.json").write_text(json.dumps([{
            "player": "Old", "build": "old-game", "score": 99,
            "duration_s": 5.0, "moves": [], "recorded_at": 1.0,
        }]), encoding="utf-8")
        with mock.patch.object(ghosts_mod, "_legacy_ghost_dir",
                               return_value=legacy, create=True):
            runs = load_ghost_runs("old-game")
            self.assertEqual([(r.player, r.score) for r in runs],
                             [("Old", 99)])
            # recording a new run migrates the legacy population
            # into the live store instead of stranding it
            self.assertTrue(record_ghost_run(
                "old-game",
                GhostRun(player="New", build="old-game",
                         score=7, duration_s=1.0)))
            self.assertEqual(
                [(r.player, r.score) for r in load_ghost_runs("old-game")],
                [("Old", 99), ("New", 7)])
        self.assertFalse(LEGACY_DIR.exists())
