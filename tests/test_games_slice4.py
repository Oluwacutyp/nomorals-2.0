"""Implementation slice 4 — onboarding XP-cap ruling (feat/games-classes-improve-slice4).

Census item #3: the onboarding daily boosted-bonus cap
(``daily_boost_cap_xp``: 1,000 XP day 1 decaying to 400 day 7) vs the
user's standing rule — no hard caps, any limit that remains must be
user-configurable with unlimited as the default. Ruling: the cap is
an opt-in knob (env ``NM_GAMES_ONBOARDING_BOOST_CAP_XP`` /
``NM_GAMES_ONBOARDING_BOOST_CAP_COINS``), unlimited by default, with
the old schedule kept as the ``decay`` preset. The boost itself is
now wired into the engine settle (it had no production caller), the
tutorial chain teaches the earn paths (starter coins, daily quiz),
and the status view is honest on chat, brain tool, and CLI.
"""
from __future__ import annotations

import argparse
import io
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games import ghosts as ghosts_mod
from nomorals.games import invent as invent_mod
from nomorals.games import onboarding
from nomorals.games import tournaments as tourn_mod
from nomorals.games import tournaments_seasons as seasons_mod
from nomorals.games.engine import GameEngine
from nomorals.games.players import Player
from nomorals.storage.db import Database

ANA = Player.from_sender("telegram", "u1", "Ana")
BO = Player.from_sender("telegram", "u2", "Bo")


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

    def _complete_steps(self, player, *step_ids):
        for step_id in step_ids:
            res = onboarding.complete_tutorial_step(
                self.db, player.key, step_id,
                self.engine._onboarding_reward_fn(player))
            self.assertTrue(res["ok"], step_id)

    def _finish_world(self, chat: str, player: Player) -> list[str]:
        room, _ = self.engine.start(chat, "world", player, kind="dm")
        self.assertEqual(room.status, "active")
        return list(self.engine.move(chat, "retire", player))


# ── engine: the boost actually pays, uncapped by default ───────────────────

class EngineBoostTests(_EngineCase):
    def setUp(self):
        super().setUp()
        # Pin the season out: these tests measure the boost alone,
        # not the week's rotating multiplier (Harvest would ×1.5
        # the world table and move the expected totals).
        from nomorals.games import seasons as seasons_mod
        self._season_patch = mock.patch.object(
            seasons_mod, "apply_event",
            lambda db, game, kind, amount, now=None: (amount, ""))
        self._season_patch.start()
        self.addCleanup(self._season_patch.stop)

    def test_boosted_finish_pays_double_xp_and_half_more_coins(self):
        # Two identical finishes: ANA unboosted, BO boosted.
        pre_ana_xp = self.engine.store.get_for(ANA).xp
        pre_ana_coins = self.engine.store.get_for(ANA).coins
        msgs_ana = self._finish_world("local:w-ana", ANA)
        self.assertFalse(any("new-player boost" in m for m in msgs_ana))
        ana_xp = self.engine.store.get_for(ANA).xp - pre_ana_xp
        ana_coins = self.engine.store.get_for(ANA).coins - pre_ana_coins
        self.assertGreater(ana_xp, 0)

        onboarding.start_boost(self.db, BO.key)
        pre_bo_xp = self.engine.store.get_for(BO).xp
        pre_bo_coins = self.engine.store.get_for(BO).coins
        msgs_bo = self._finish_world("local:w-bo", BO)
        bo_xp = self.engine.store.get_for(BO).xp - pre_bo_xp
        bo_coins = self.engine.store.get_for(BO).coins - pre_bo_coins
        # x2 on XP exactly, no truncation.
        self.assertEqual(bo_xp, 2 * ana_xp)
        self.assertTrue(any("new-player boost x2" in m for m in msgs_bo))
        # Coins: the boost pays x1.5 on the BASE coins only (novelty
        # and streak pay on top, unboosted) — so the delta between
        # the two identical finishes is exactly the named bonus.
        boost_line = next(m for m in msgs_bo if "+ boost" in m)
        claimed = int(re.search(r"\+ boost (\d+)", boost_line).group(1))
        self.assertGreater(claimed, 0)
        self.assertEqual(bo_coins - ana_coins, claimed)
        # The bonus is in the ledger, auditable.
        kinds = [e["kind"] for e in onboarding.ledger_entries(self.db, BO.key)]
        self.assertIn("boost_bonus", kinds)

    def test_opted_in_cap_holds_back_and_names_it(self):
        onboarding.start_boost(self.db, BO.key)
        pre_xp = self.engine.store.get_for(BO).xp
        with mock.patch.dict(
                os.environ,
                {"NM_GAMES_ONBOARDING_BOOST_CAP_XP": "10"}):
            msgs = self._finish_world("local:w-cap", BO)
        gained = self.engine.store.get_for(BO).xp - pre_xp
        # Base XP for the world win is 30; the cap holds the bonus
        # to 10, so the total is 40 — and the reply says what was held.
        self.assertEqual(gained, 40)
        self.assertTrue(any("held back 20 XP" in m for m in msgs))

    def test_unboosted_finish_is_untouched_by_the_knob(self):
        # Even with a cap opted in, a player with no boost gets
        # exactly the base — the knob never touches base earnings.
        pre_xp = self.engine.store.get_for(ANA).xp
        with mock.patch.dict(
                os.environ,
                {"NM_GAMES_ONBOARDING_BOOST_CAP_XP": "10"}):
            self._finish_world("local:w-noboost", ANA)
        self.assertEqual(self.engine.store.get_for(ANA).xp - pre_xp, 30)


# ── engine: tutorial steps complete themselves as you play ─────────────────

class EngineTutorialHookTests(_EngineCase):
    def test_duel_finish_completes_duel_step_when_next(self):
        self._complete_steps(ANA, "tutorial_math", "tutorial_mix")
        pre_xp = self.engine.store.get_for(ANA).xp
        room, _ = self.engine.start("local:duel", "duel", ANA, kind="dm")
        msgs: list[str] = []
        # Answer the live question from the room state until the
        # duel finishes (win or lose — the step fires either way).
        for _ in range(25):
            if room.status == "finished":
                break
            state = room.state
            idx = int(state.get("idx") or 0)
            questions = state.get("questions") or []
            if idx >= len(questions):
                break
            answer = str(questions[idx][1])
            msgs.extend(self.engine.move("local:duel", answer, ANA))
        self.assertEqual(room.status, "finished")
        progress = onboarding.tutorial_progress(self.db, ANA.key)
        self.assertIn("tutorial_duel", progress["completed"])
        self.assertEqual(progress["next_step_id"], "tutorial_party")
        self.assertTrue(any("tutorial_duel done" in m for m in msgs))
        # The step paid out through the engine stores.
        self.assertGreater(self.engine.store.get_for(ANA).xp - pre_xp, 0)

    def test_duel_finish_does_nothing_when_not_next(self):
        # No prior steps: the duel step is not next, so the finish
        # completes nothing and pays nothing.
        room, _ = self.engine.start("local:duel2", "duel", ANA, kind="dm")
        for _ in range(25):
            if room.status == "finished":
                break
            state = room.state
            idx = int(state.get("idx") or 0)
            questions = state.get("questions") or []
            if idx >= len(questions):
                break
            self.engine.move("local:duel2",
                             str(questions[idx][1]), ANA)
        self.assertEqual(room.status, "finished")
        progress = onboarding.tutorial_progress(self.db, ANA.key)
        self.assertEqual(progress["completed"], [])

    def test_starter_coins_grant_completes_its_step_when_next(self):
        # Steps 1-5 pay coins — completing them for the newbie
        # through the engine wallet would leave them holding coins,
        # and the starter grant only fires at 0 coins. So the
        # earlier steps complete with a recording no-op reward here;
        # the step under test still pays through the engine.
        recorded: list[tuple[str, int, int, str]] = []

        def _record(key: str, xp: int, coins: int, reason: str) -> None:
            recorded.append((key, xp, coins, reason))

        newbie = Player.from_sender("telegram", "u9", "New")
        for step_id in ("tutorial_math", "tutorial_mix", "tutorial_duel",
                        "tutorial_party", "tutorial_quest"):
            res = onboarding.complete_tutorial_step(
                self.db, newbie.key, step_id, _record)
            self.assertTrue(res["ok"], step_id)
        self.assertEqual(self.engine.store.get_for(newbie).coins, 0)
        room, msgs = self.engine.start("local:bj9", "blackjack", newbie,
                                       kind="dm")
        self.assertEqual(room.status, "active")
        self.assertTrue(any("starter" in m.lower() for m in msgs))
        progress = onboarding.tutorial_progress(self.db, newbie.key)
        self.assertIn("tutorial_starter_coins", progress["completed"])
        self.assertTrue(any("tutorial_starter_coins done" in m
                            for m in msgs))


# ── chat: /game onboarding ─────────────────────────────────────────────────

class ChatOnboardingTests(_EngineCase):
    def test_status_start_done_flow(self):
        out = self._control("onboarding", "local:c1", player=ANA)
        self.assertIn("No new-player boost yet", out)
        self.assertIn("tutorial 0/7", out)
        out = self._control("onboarding start", "local:c1", player=ANA)
        self.assertIn("7-day new-player boost is on", out)
        self.assertIn("Day 1/7 boost", out)
        out = self._control("onboarding done math", "local:c1", player=ANA)
        self.assertIn("tutorial_math done", out)
        self.assertIn("next: Learn /mix", out)
        out = self._control("onboarding done duel", "local:c1", player=ANA)
        self.assertIn("complete tutorial_mix first", out)
        # Done again: already completed, honestly.
        out = self._control("onboarding done math", "local:c1", player=ANA)
        self.assertIn("already done", out)
        # The payout landed in the wallet.
        self.assertGreater(self.engine.store.get_for(ANA).xp, 0)
        self.assertGreater(self.engine.store.get_for(ANA).coins, 0)


# ── brain tool: games onboarding ────────────────────────────────────────────

class _FakeRegistry:
    def __init__(self, context):
        self.context = context
        self.tools: dict[str, object] = {}

    def register(self, name, description="", capability=None,
                 confirm=False):
        def deco(fn):
            self.tools[name] = fn
            return fn
        return deco


class BrainToolOnboardingTests(_EngineCase):
    def _games_tool(self):
        from nomorals.tools import games as games_tool
        reg = _FakeRegistry(Ctx(self.db))
        games_tool.register(reg)
        # Warm the engine on this registry so the tool uses our db.
        eng = games_tool._engine(reg)
        return reg.tools["games"], eng

    def test_tool_status_start_complete(self):
        fn, eng = self._games_tool()
        eng.store.get_for(ANA)
        res = fn("onboarding", sub="status", name="ana")
        self.assertTrue(res["ok"])
        self.assertIn("No new-player boost yet", res["note"])
        res = fn("onboarding", sub="start", name="ana")
        self.assertTrue(res["ok"])
        self.assertIn("Day 1/7 boost", res["note"])
        res = fn("onboarding", sub="complete", name="ana", step="math")
        self.assertTrue(res["ok"])
        self.assertEqual(res["step"], "tutorial_math")
        self.assertEqual(res["xp"], 20)
        # Out of order is refused with the expected step named.
        res = fn("onboarding", sub="complete", name="ana", step="duel")
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "out_of_order")
        self.assertEqual(res["expected"], "tutorial_mix")
        # Unknown player is an honest refusal, not a crash.
        res = fn("onboarding", sub="status", name="nobody-here")
        self.assertFalse(res["ok"])


# ── CLI: nm game onboarding ────────────────────────────────────────────────

class CliOnboardingTests(_EngineCase):
    def _run_cli(self, *argv):
        from nomorals.cmdline.commands.game import _cmd_game
        args = argparse.Namespace(
            game_action=argv[0] if argv else "status",
            onboarding_action=argv[1] if len(argv) > 1 else "status",
            onboarding_step=argv[2] if len(argv) > 2 else "",
            game_name="", game_move=[], png="", tournament_id="",
            season_group="", json=False)
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            code = _cmd_game(args, Ctx(self.db))
        return code, out_buf.getvalue() + err_buf.getvalue()

    def test_cli_status_start_done(self):
        code, out = self._run_cli("onboarding", "status")
        self.assertEqual(code, 0)
        self.assertIn("No new-player boost yet", out)
        code, out = self._run_cli("onboarding", "start")
        self.assertEqual(code, 0)
        self.assertIn("Day 1/7 boost", out)
        code, out = self._run_cli("onboarding", "done", "math")
        self.assertEqual(code, 0)
        self.assertIn("tutorial_math done", out)
        code, out = self._run_cli("onboarding", "done", "duel")
        self.assertEqual(code, 1)
        self.assertIn("out_of_order", out)
        # Unknown action is a usage error, not a crash.
        code, out = self._run_cli("onboarding", "explode")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
