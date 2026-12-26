"""Group games: daily quiz, tournaments, per-group leaderboards,
async games (murder mystery / scavenger hunt / election) and their
/game command wiring. Deterministic, no network, no owner data.
"""
from __future__ import annotations

import json
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games.daily_quiz import (
    QUIZ_POINTS_CORRECT,
    QUIZ_POINTS_FIRST_BONUS,
    DailyQuizStore,
    QuizRound,
    answer_round,
    close_round,
    deal_quiz_question,
    ensure_daily_quiz_job,
    quiz_root,
    run_daily_quiz_tick_once,
)
from nomorals.games.players import Player
from nomorals.games.tournaments import (
    list_tournaments,
    load_tournament,
    new_tournament,
)
from nomorals.games.tournaments_seasons import (
    ElectionGame,
    MurderMysteryGame,
    ScavengerHuntGame,
    active_async_game,
    async_settle_results,
    async_store,
    current_all_time,
    current_season,
    record_season_results,
    rehydrate_async_game,
    run_season_tick_once,
    save_async_game,
)
from nomorals.social.chat.base import ChatKind

DAY1_09 = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc).timestamp()
DAY2_09 = DAY1_09 + 86400
G1 = "telegram:-1001"
G2 = "telegram:-1002"


def _ctx(tmp: Path):
    return types.SimpleNamespace(
        db=None,
        settings=types.SimpleNamespace(community_dir=str(tmp)))


def _text(out):
    return getattr(out, "text", out)


# ── daily quiz ──────────────────────────────────────────────────────────────

class QuizDealTests(unittest.TestCase):
    def test_deal_has_four_real_options(self):
        for seed in (1, 2, 3, 4, 5):
            q = deal_quiz_question(seed=seed)
            self.assertEqual(len(q["options"]), 4)
            self.assertIn(q["answer"], q["options"])
            self.assertEqual(q["options"][ord(q["answer_letter"]) - 65],
                             q["answer"])
            self.assertEqual(len(set(q["options"])), 4)
            self.assertFalse(any(o.startswith("none of these")
                                 for o in q["options"]))


class QuizRoundTests(unittest.TestCase):
    def _open_round(self, store):
        data = store.load(G1)
        data["enabled"] = True
        data["hour_utc"] = 9
        q = deal_quiz_question(seed=11)
        data["round"] = QuizRound(
            id="r1", group_id=G1, date="2026-12-10",
            question=q["question"], options=q["options"],
            answer=q["answer"], answer_letter=q["answer_letter"],
            posted_at=DAY1_09).to_dict()
        store.save(G1, data)
        return q

    def test_answer_scoring_first_bonus_and_once_only(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            store = DailyQuizStore(quiz_root(ctx))
            q = self._open_round(store)
            ok, msg = answer_round(store, G1, "Ada", q["answer_letter"],
                                   member_id="telegram:111")
            self.assertTrue(ok)
            self.assertIn(f"+{QUIZ_POINTS_CORRECT + QUIZ_POINTS_FIRST_BONUS}",
                          msg)
            wrong = "A" if q["answer_letter"] != "A" else "B"
            ok, msg = answer_round(store, G1, "Bob", wrong,
                                   member_id="telegram:222")
            self.assertTrue(ok)
            self.assertIn("not this time", msg)
            ok, msg = answer_round(store, G1, "Ada", q["answer_letter"],
                                   member_id="telegram:111")
            self.assertFalse(ok)
            self.assertIn("already answered", msg)
            ok, msg = answer_round(store, G1, "Cid", "Z")
            self.assertFalse(ok)

    def test_close_folds_into_season_and_all_time(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            store = DailyQuizStore(quiz_root(ctx))
            q = self._open_round(store)
            answer_round(store, G1, "Ada", q["answer_letter"],
                         member_id="telegram:111")
            res = close_round(store, G1, context=ctx)
            self.assertTrue(res["closed"])
            self.assertEqual(res["folded"], 1)
            self.assertEqual(res["winner"], "Ada")
            season, board = current_season(G1, context=ctx)
            self.assertEqual(board.standings()[0]["player"], "Ada")
            self.assertEqual(board.standings()[0]["points"],
                             QUIZ_POINTS_CORRECT + QUIZ_POINTS_FIRST_BONUS)
            self.assertEqual(current_all_time(G1, context=ctx)
                             .standings()[0]["player"], "Ada")
            # Second close is a no-op — never pays twice.
            res2 = close_round(store, G1, context=ctx)
            self.assertFalse(res2["closed"])
            self.assertEqual(
                current_all_time(G1, context=ctx).standings()[0]["points"],
                QUIZ_POINTS_CORRECT + QUIZ_POINTS_FIRST_BONUS)

    def test_close_fold_failure_leaves_round_open_to_retry(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            store = DailyQuizStore(quiz_root(ctx))
            q = self._open_round(store)
            answer_round(store, G1, "Ada", q["answer_letter"],
                         member_id="telegram:111")
            import nomorals.games.daily_quiz as _dq

            real = _dq.record_season_results

            def _boom(*a, **k):
                raise RuntimeError("board disk full")

            _dq.record_season_results = _boom
            try:
                res = close_round(store, G1, context=ctx)
            finally:
                _dq.record_season_results = real
            # Not closed, points not folded, reason says why.
            self.assertFalse(res["closed"])
            self.assertIn("season board write failed", res["reason"])
            self.assertEqual(
                current_all_time(G1, context=ctx).standings(), [])
            data = store.load(G1)
            self.assertFalse(QuizRound.from_dict(data["round"]).closed)
            # Retry folds exactly once.
            res = close_round(store, G1, context=ctx)
            self.assertTrue(res["closed"])
            self.assertEqual(res["folded"], 1)
            self.assertEqual(
                current_all_time(G1, context=ctx).standings()[0]["points"],
                QUIZ_POINTS_CORRECT + QUIZ_POINTS_FIRST_BONUS)


class QuizTickTests(unittest.TestCase):
    def _opt_in(self, store, group, hour):
        data = store.load(group)
        data["enabled"] = True
        data["hour_utc"] = hour
        store.save(group, data)

    def _run(self, ctx, now, sent):
        class _R:
            ok = True

        def send(platform, chat, text, *, buttons=None, parse_mode=""):
            sent.append((platform, str(chat), text, buttons))
            return _R()

        return run_daily_quiz_tick_once(
            context=ctx, now=now, send=send,
            adapters=[("telegram", object())])

    def test_tick_posts_only_due_groups_once_per_day(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            store = DailyQuizStore(quiz_root(ctx))
            self._opt_in(store, G1, 9)
            self._opt_in(store, G2, 18)
            sent: list = []
            res = self._run(ctx, DAY1_09, sent)
            self.assertEqual(res["posted"], 1)
            self.assertEqual(sent[0][1], G1)
            self.assertIn("daily quiz", sent[0][2])
            # Same day again: nothing reposts.
            res = self._run(ctx, DAY1_09 + 60, sent)
            self.assertEqual(res["posted"], 0)
            self.assertEqual(len(sent), 1)
            # Next day at 09:00: posts again, closing yesterday.
            res = self._run(ctx, DAY2_09, sent)
            self.assertEqual(res["posted"], 1)
            self.assertEqual(len(sent), 2)
            self.assertIn("yesterday's answer", sent[1][2])

    def test_tick_skips_disabled_and_adapterless_groups(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            store = DailyQuizStore(quiz_root(ctx))
            self._opt_in(store, G1, 9)
            data = store.load(G2)
            data["enabled"] = False
            store.save(G2, data)
            sent: list = []
            res = self._run(ctx, DAY1_09, sent)
            self.assertEqual(res["posted"], 1)
            self.assertEqual(res["skipped"], 1)
            # No adapter for the platform: skipped, never consumed —
            # the due group and the disabled group both count.
            sent.clear()
            res = run_daily_quiz_tick_once(
                context=ctx, now=DAY2_09, send=lambda *a, **k: None,
                adapters=[("whatsapp", object())])
            self.assertEqual(res["posted"], 0)
            self.assertEqual(res["skipped"], 2)

    def test_tick_skips_posting_when_yesterday_close_fails(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            store = DailyQuizStore(quiz_root(ctx))
            self._opt_in(store, G1, 9)
            # Yesterday's round, answered, still open.
            q = deal_quiz_question(seed=11)
            data = store.load(G1)
            data["round"] = QuizRound(
                id="r1", group_id=G1, date="2026-12-10",
                question=q["question"], options=q["options"],
                answer=q["answer"], answer_letter=q["answer_letter"],
                posted_at=DAY1_09).to_dict()
            data["last_posted_date"] = "2026-12-10"
            store.save(G1, data)
            answer_round(store, G1, "Ada", q["answer_letter"],
                         member_id="telegram:111")
            import nomorals.games.daily_quiz as _dq

            real = _dq.record_season_results

            def _boom(*a, **k):
                raise RuntimeError("board disk full")

            _dq.record_season_results = _boom
            sent: list = []
            try:
                res = self._run(ctx, DAY2_09, sent)
            finally:
                _dq.record_season_results = real
            # Nothing posted, yesterday's round NOT overwritten.
            self.assertEqual(res["posted"], 0)
            self.assertEqual(len(sent), 0)
            self.assertEqual(len(res["failed"]), 1)
            self.assertIn("would not close", res["failed"][0]["error"])
            old = QuizRound.from_dict(store.load(G1)["round"])
            self.assertEqual(old.id, "r1")
            self.assertFalse(old.closed)
            # Next hour, with the board back, it posts and closes.
            res = self._run(ctx, DAY2_09, sent)
            self.assertEqual(res["posted"], 1)
            self.assertIn("yesterday's answer", sent[0][2])


class QuizJobTests(unittest.TestCase):
    def test_ensure_daily_quiz_job_idempotent(self):
        class _FakeScheduler:
            def __init__(self):
                self.jobs = []

            def list_jobs(self):
                return list(self.jobs)

            def add(self, name, spec, kind, payload, routine=False):
                job = {"id": f"j{len(self.jobs)}", "name": name,
                       "spec": spec}
                self.jobs.append(job)
                return job

            def remove(self, job_id):
                self.jobs = [j for j in self.jobs if j["id"] != job_id]

        sched = _FakeScheduler()
        self.assertIsNone(ensure_daily_quiz_job(None))
        first = ensure_daily_quiz_job(sched)
        second = ensure_daily_quiz_job(sched)
        # ensure_job promises a status dict, not the stored object:
        # the canonical scheduler builds a fresh dict on every call
        # and the duck path returns a copy on create, so identity can
        # never hold. Idempotence is same id + 'unchanged' status.
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["status"], "unchanged")
        self.assertEqual(len(sched.jobs), 1)
        self.assertEqual(sched.jobs[0]["spec"], "every 1h")
        self.assertEqual(sched.jobs[0]["name"], "daily quiz")


# ── tournaments ─────────────────────────────────────────────────────────────

class TournamentFlowTests(unittest.TestCase):
    def test_signup_begin_bracket_result_finish(self):
        with tempfile.TemporaryDirectory() as d:
            import nomorals.games.tournaments as _t

            old = _t.tournament_dir
            _t.tournament_dir = lambda: Path(d)  # noqa: E731
            try:
                t = new_tournament("friday", ["trivia", "wordchain"], [],
                                   rounds=1, format="elimination",
                                   group_id=G1)
                self.assertEqual(t.status, "signup")
                ok, _ = t.begin()
                self.assertFalse(ok)  # fewer than 2
                self.assertTrue(t.join("Ada", "telegram:111")[0])
                self.assertTrue(t.join("Bob", "telegram:222")[0])
                self.assertFalse(t.join("Ada")[0])  # dup
                self.assertEqual(t.members["Ada"], "telegram:111")
                ok, msg = t.begin()
                self.assertTrue(ok)
                self.assertEqual(t.status, "running")
                pairs = t.pair_round()
                self.assertEqual(len(pairs), 1)
                self.assertEqual(set(pairs[0]), {"Ada", "Bob"})
                ok, msgs = t.record_result_for("Ada")
                self.assertTrue(ok)
                self.assertEqual(t.status, "finished")
                self.assertEqual(t.winner, "Ada")
                self.assertEqual(t.points["Ada"], 3)
                # Group scoping: only this group sees it.
                self.assertEqual(len(list_tournaments(group_id=G1)), 0)
                self.assertEqual(len(list_tournaments(active_only=False,
                                                      group_id=G1)), 1)
                self.assertEqual(list_tournaments(active_only=False,
                                                  group_id=G2), [])
            finally:
                _t.tournament_dir = old

    def test_swiss_four_players_full_arc(self):
        with tempfile.TemporaryDirectory() as d:
            import nomorals.games.tournaments as _t

            old = _t.tournament_dir
            _t.tournament_dir = lambda: Path(d)  # noqa: E731
            try:
                t = new_tournament("swiss night", ["trivia"], [],
                                   rounds=2, format="swiss", group_id=G1)
                for name in ("Ada", "Bob", "Cid", "Dee"):
                    self.assertTrue(t.join(name)[0])
                self.assertTrue(t.begin()[0])
                # Two rounds of two matches each; winners alternate.
                for rnd in range(2):
                    for a, b in t.pair_round():
                        if b is None:
                            continue
                        ok, _ = t.record_result_for(a)
                        self.assertTrue(ok)
                self.assertEqual(t.status, "finished")
                self.assertIsNotNone(t.winner)
                self.assertEqual(t.current_round, 3)
            finally:
                _t.tournament_dir = old

    def test_legacy_file_without_group_fields_loads(self):
        with tempfile.TemporaryDirectory() as d:
            import nomorals.games.tournaments as _t

            old = _t.tournament_dir
            _t.tournament_dir = lambda: Path(d)  # noqa: E731
            try:
                legacy = {"id": "tlegacy1", "name": "old",
                          "games": ["trivia"], "players": ["Ada"],
                          "rounds": 1, "current_round": 1, "points": {},
                          "matches": [], "stake": 0, "pot": 0,
                          "status": "open", "winner": None,
                          "format": "points", "created_at": 0.0}
                (Path(d) / "tlegacy1.json").write_text(
                    json.dumps(legacy), encoding="utf-8")
                t = load_tournament("tlegacy1")
                self.assertIsNotNone(t)
                self.assertEqual(t.group_id, "")
                self.assertEqual(t.members, {})
            finally:
                _t.tournament_dir = old


# ── per-group leaderboards ──────────────────────────────────────────────────

class GroupLeaderboardTests(unittest.TestCase):
    def test_boards_are_per_group_and_all_time_survives_rollover(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            root = Path(d) / "seasons"
            record_season_results(G1, "trivia", [("Ada", "telegram:111", 30, True)],
                                  context=ctx, root=root,
                                  now=DAY1_09)
            record_season_results(G2, "trivia", [("Bob", "telegram:222", 40, True)],
                                  context=ctx, root=root,
                                  now=DAY1_09)
            self.assertEqual([r["player"] for r in
                              current_all_time(G1, context=ctx, root=root)
                              .standings()], ["Ada"])
            self.assertEqual([r["player"] for r in
                              current_all_time(G2, context=ctx, root=root)
                              .standings()], ["Bob"])
            # Next quarter: the season board resets, the all-time
            # board keeps both groups' history separately.
            q2 = datetime(2026, 4, 2, tzinfo=timezone.utc).timestamp()
            record_season_results(G1, "trivia", [("Cid", "telegram:333", 5, False)],
                                  context=ctx, root=root, now=q2)
            _, board = current_season(G1, context=ctx, root=root, now=q2)
            self.assertEqual([r["player"] for r in board.standings()],
                             ["Cid"])
            all_time = current_all_time(G1, context=ctx, root=root)
            self.assertEqual(
                {r["player"]: r["points"] for r in all_time.standings()},
                {"Ada": 30, "Cid": 5})


# ── async games ─────────────────────────────────────────────────────────────

class AsyncGameFlowTests(unittest.TestCase):
    def test_mystery_full_arc_settles(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            store = async_store(ctx)
            game = MurderMysteryGame(G1, [])
            self.assertEqual(game.state.phase, "setup")
            self.assertFalse(game.begin()[0])  # need 2 players
            self.assertTrue(game.add_player("Ada", "telegram:111")[0])
            self.assertTrue(game.add_player("Bob", "telegram:222")[0])
            self.assertFalse(game.add_player("Ada", "telegram:111")[0])
            ok, _ = game.begin(seed=7)
            self.assertTrue(ok)
            save_async_game(store, game)
            # Rehydrate from disk: the culprit survives.
            state = active_async_game(store, G1, "murder_mystery")
            self.assertIsNotNone(state)
            again = rehydrate_async_game(state)
            self.assertEqual(again.state.state["culprit"],
                             game.state.state["culprit"])
            culprit = game.state.state["culprit"]
            wrong = "Bob" if culprit == "Ada" else "Ada"
            ok, _ = again.accuse("Ada", wrong)
            self.assertFalse(ok)
            self.assertEqual(again.state.phase, "investigating")
            ok, msg = again.accuse("Ada", culprit)
            self.assertTrue(ok)
            self.assertEqual(again.state.phase, "solved")
            self.assertIn("solved it", msg)
            save_async_game(store, again)
            self.assertIsNone(active_async_game(store, G1, "murder_mystery"))
            # The winner settles WITH a member id from the game's
            # own records — no engine-game history needed.
            self.assertEqual(again.state.members,
                             {"Ada": "telegram:111",
                              "Bob": "telegram:222"})
            results = async_settle_results(again)
            self.assertEqual(results, [("Ada", "telegram:111", 25, True)])

    def test_hunt_full_arc(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            store = async_store(ctx)
            hunt = ScavengerHuntGame(G1, ["Ada", "Bob"], items=["cat", "proverb"],
                                     members={"Ada": "telegram:111",
                                              "Bob": "telegram:222"})
            save_async_game(store, hunt)
            again = rehydrate_async_game(
                active_async_game(store, G1, "scavenger_hunt"))
            self.assertFalse(again.submit("Ada", "nope")[0])
            self.assertTrue(again.submit(
                "Ada", "cat", proof="a photo of my cat")[0])
            self.assertFalse(again.submit(
                "Ada", "cat", proof="a photo of my cat")[0])  # dup
            ok, msg = again.submit(
                "Ada", "proverb",
                proof="a local proverb my grandmother told me")
            self.assertTrue(ok)
            self.assertEqual(again.state.phase, "finished")
            self.assertEqual(async_settle_results(again),
                             [("Ada", "telegram:111", 25, True)])

    def test_election_full_arc_and_illegal_moves(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            store = async_store(ctx)
            elect = ElectionGame(G1, ["Ada", "Bob"], office="mayor",
                                 members={"Ada": "telegram:111",
                                          "Bob": "telegram:222"})
            save_async_game(store, elect)
            again = rehydrate_async_game(
                active_async_game(store, G1, "election"))
            self.assertFalse(again.vote("Ada", "Bob")[0])  # not open
            self.assertTrue(again.nominate("Ada", "Bob")[0])
            self.assertTrue(again.nominate("Bob", "Cid")[0])
            self.assertTrue(again.open_voting()[0])
            self.assertFalse(again.nominate("Ada", "Dee")[0])
            self.assertTrue(again.vote("Ada", "Bob")[0])
            self.assertFalse(again.vote("Ada", "Cid")[0])  # already voted
            self.assertTrue(again.vote("Bob", "Bob")[0])
            ok, msg = again.close()
            self.assertTrue(ok)
            self.assertIn("Bob wins mayor", msg)
            self.assertEqual(async_settle_results(again),
                             [("Bob", "telegram:222", 15, True)])
            save_async_game(store, again)
            self.assertIsNone(active_async_game(store, G1, "election"))


# ── /game command wiring ────────────────────────────────────────────────────

class _FakeSurface:
    def __init__(self):
        self.store = types.SimpleNamespace(data={})


class _FakeBoard:
    def render(self, limit=10, *, game="", name_overrides=None):
        return "global board (dm view)"


class _FakeEngine:
    def __init__(self):
        self.games = {"trivia": object(), "wordchain": object()}
        self.db = None
        self.store = None
        self.board = _FakeBoard()

    def live(self, chat_key):
        return None


class _Harness(RuntimeGamesMixin):
    def __init__(self, tmp: Path):
        self.context = _ctx(tmp)
        self._engine = _FakeEngine()
        self._surface = _FakeSurface()
        # Tournaments persist to the repo data dir by default —
        # point them at the test tmp dir instead.
        import nomorals.games.tournaments as _t

        self._t_dir = tmp / "tournaments"
        self._t_dir.mkdir(parents=True, exist_ok=True)
        self._t_old = _t.tournament_dir
        _t.tournament_dir = lambda: self._t_dir  # noqa: E731

    def restore(self):
        import nomorals.games.tournaments as _t

        _t.tournament_dir = self._t_old

    def _game_engine(self):
        return self._engine

    def _group_surface(self):
        return self._surface


def _player(name, key):
    return Player.from_sender("telegram", key, name)


class ControlGameTests(unittest.TestCase):
    def _harness(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        h = _Harness(Path(tmp))
        self.addCleanup(h.restore)
        return h

    def test_quiz_command_flow(self):
        h = self._harness()
        ada = _player("Ada", "111")
        out = _text(h._control_game("quiz on 9", G1, player=ada, kind="group"))
        self.assertIn("daily quiz is on", out)
        self.assertIn("09:00 UTC", out)
        out = h._control_game("quiz now", G1, player=ada, kind="group")
        text = _text(out)
        self.assertIn("daily quiz", text)
        self.assertIn("A.", text)
        buttons = getattr(out, "buttons", [])
        self.assertTrue(any("game quiz answer" in str(b)
                            for row in buttons for b in row))
        # Answer with the real letter from the stored round.
        from nomorals.games.daily_quiz import DailyQuizStore, QuizRound, quiz_root

        store = DailyQuizStore(quiz_root(h.context))
        rnd = QuizRound.from_dict(store.load(G1)["round"])
        out = _text(h._control_game(
            f"quiz answer {rnd.answer_letter}", G1, player=ada, kind="group"))
        self.assertIn("correct", out)
        out = _text(h._control_game(
            f"quiz answer {rnd.answer_letter}", G1, player=ada, kind="group"))
        self.assertIn("already answered", out)
        out = _text(h._control_game("quiz close", G1, player=ada, kind="group"))
        self.assertIn("quiz closed", out)
        self.assertIn("folded into the season board", out)
        out = _text(h._control_game("quiz off", G1, player=ada, kind="group"))
        self.assertIn("daily quiz is off", out)

    def test_tournament_command_flow(self):
        h = self._harness()
        ada = _player("Ada", "111")
        bob = _player("Bob", "222")
        out = _text(h._control_game(
            "tournament create friday trivia swiss rounds 1", G1,
            player=ada, kind="group"))
        self.assertIn("open for signups", out)
        tid = out.split("\n")[1].strip()
        self.assertTrue(tid.startswith("t"))
        out = _text(h._control_game(f"tournament join {tid}", G1,
                                    player=bob, kind="group"))
        self.assertIn("joined", out)
        out = _text(h._control_game(f"tournament start {tid}", G1,
                                    player=ada, kind="group"))
        self.assertIn("round 1/1", out)
        self.assertIn("Ada", out)
        self.assertIn("Bob", out)
        self.assertIn("vs", out)
        out = _text(h._control_game(f"tournament result {tid} Ada", G1,
                                    player=ada, kind="group"))
        self.assertIn("champion", out)
        self.assertIn("Ada", out)
        t = load_tournament(tid)
        self.assertIsNotNone(t)
        self.assertEqual(t.status, "finished")
        self.assertEqual(t.winner, "Ada")
        # The win folded into the group's season board.
        _, board = current_season(G1, context=h.context)
        self.assertEqual(board.standings()[0]["player"], "Ada")

    def test_tournament_create_rejects_unknown_game(self):
        h = self._harness()
        ada = _player("Ada", "111")
        out = _text(h._control_game(
            "tournament create friday nosuchgame", G1,
            player=ada, kind="group"))
        self.assertIn("no such game", out)

    def test_mystery_command_flow(self):
        h = self._harness()
        ada = _player("Ada", "111")
        bob = _player("Bob", "222")
        out = _text(h._control_game("mystery start", G1, player=ada,
                                    kind="group"))
        self.assertIn("open for signups", out)
        status = h._control_game("mystery status", G1, player=ada,
                                 kind="group")
        self.assertIn("murder mystery", _text(status))
        self.assertTrue(any(label == "🏠 Home"
                            for row in getattr(status, "buttons", [])
                            for label, _cmd in row))
        out = _text(h._control_game("mystery join", G1, player=ada,
                                    kind="group"))
        self.assertIn("joined the mystery", out)
        out = _text(h._control_game("mystery join", G1, player=bob,
                                    kind="group"))
        self.assertIn("joined the mystery", out)
        out = _text(h._control_game("mystery begin", G1, player=ada,
                                    kind="group"))
        self.assertIn("the mystery begins", out)
        out = _text(h._control_game("mystery clue", G1, player=ada,
                                    kind="group"))
        self.assertIn("clue:", out)
        # Accuse the real culprit (read from the store, as a test may).
        from nomorals.games.tournaments_seasons import active_async_game

        state = active_async_game(async_store(h.context), G1, "murder_mystery")
        culprit = state.state["culprit"]
        out = _text(h._control_game(f"mystery accuse {culprit}", G1,
                                    player=ada, kind="group"))
        self.assertIn("solved it", out)
        self.assertIn("season pts", out)

    def test_hunt_and_election_command_flows(self):
        h = self._harness()
        ada = _player("Ada", "111")
        out = _text(h._control_game("hunt start cat, proverb", G1,
                                    player=ada, kind="group"))
        self.assertIn("scavenger hunt is on", out)
        out = _text(h._control_game("hunt found cat my cat on the sofa",
                                    G1, player=ada,
                                    kind="group"))
        self.assertIn("found 'cat'", out)
        out = _text(h._control_game(
            "hunt found proverb the old proverb about rain", G1,
            player=ada, kind="group"))
        self.assertIn("hunt complete", out)
        out = _text(h._control_game("election start captain", G1,
                                    player=ada, kind="group"))
        self.assertIn("election for captain", out)
        out = _text(h._control_game("election nominate Bob", G1,
                                    player=ada, kind="group"))
        self.assertIn("nominated Bob", out)
        out = _text(h._control_game("election open", G1, player=ada,
                                    kind="group"))
        self.assertIn("voting open", out)
        out = _text(h._control_game("election vote Bob", G1, player=ada,
                                    kind="group"))
        self.assertIn("voted for Bob", out)
        out = _text(h._control_game("election close", G1, player=ada,
                                    kind="group"))
        self.assertIn("Bob wins captain", out)

    def test_group_leaderboard_is_group_scoped(self):
        h = self._harness()
        ada = _player("Ada", "111")
        record_season_results(G1, "trivia", [("Ada", "telegram:111", 30, True)],
                              context=h.context)
        record_season_results(G2, "trivia", [("Bob", "telegram:222", 40, True)],
                              context=h.context)
        out = _text(h._control_game("leaderboard", G1, player=ada,
                                    kind="group"))
        self.assertIn("this group's leaderboard", out)
        self.assertIn("Ada", out)
        self.assertNotIn("Bob", out)
        out = _text(h._control_game("leaderboard", "telegram:999",
                                    player=ada, kind="dm"))
        self.assertIn("global board", out)


# ── quiz admin gate (caveat 1) ────────────────────────────────────────────

class QuizAdminGateTests(unittest.TestCase):
    def _harness(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        h = _Harness(Path(tmp))
        self.addCleanup(h.restore)
        return h

    def test_non_admin_config_refused_admin_and_owner_work(self):
        h = self._harness()
        ada = _player("Ada", "111")
        # Every config verb refuses a non-admin, loudly.
        for tail in ("quiz on 9", "quiz off", "quiz hour 18",
                     "quiz now", "quiz close"):
            out = _text(h._control_game(
                tail, G1, player=ada, kind="group",
                is_owner=False, is_group_admin=False))
            self.assertIn("only a group admin", out, tail)
        # Unprovable admin status refuses too — never a silent no-op.
        out = _text(h._control_game(
            "quiz on 9", G1, player=ada, kind="group",
            is_owner=False, is_group_admin=None))
        self.assertIn("only a group admin", out)
        # A group admin's config lands.
        out = _text(h._control_game(
            "quiz on 9", G1, player=ada, kind="group",
            is_owner=False, is_group_admin=True))
        self.assertIn("daily quiz is on", out)
        self.assertIn("09:00 UTC", out)
        out = _text(h._control_game(
            "quiz hour 18", G1, player=ada, kind="group",
            is_owner=False, is_group_admin=True))
        self.assertIn("18:00 UTC", out)
        # The owner needs no admin proof.
        out = _text(h._control_game(
            "quiz off", G1, player=ada, kind="group",
            is_owner=True, is_group_admin=False))
        self.assertIn("daily quiz is off", out)

    def test_answering_and_status_stay_open_to_non_admins(self):
        h = self._harness()
        ada = _player("Ada", "111")
        bob = _player("Bob", "222")
        h._control_game("quiz on 9", G1, player=ada, kind="group",
                        is_owner=False, is_group_admin=True)
        h._control_game("quiz now", G1, player=ada, kind="group",
                        is_owner=False, is_group_admin=True)
        from nomorals.games.daily_quiz import DailyQuizStore, QuizRound, quiz_root

        store = DailyQuizStore(quiz_root(h.context))
        rnd = QuizRound.from_dict(store.load(G1)["round"])
        # A non-admin member answers and scores.
        out = _text(h._control_game(
            f"quiz answer {rnd.answer_letter}", G1, player=bob,
            kind="group", is_owner=False, is_group_admin=False))
        self.assertIn("correct", out)
        # Status reads fine — but carries no config buttons.
        status = h._control_game("quiz", G1, player=bob, kind="group",
                                 is_owner=False, is_group_admin=False)
        self.assertIn("daily quiz", _text(status))
        self.assertFalse(any("game quiz on" in str(b)
                             for row in getattr(status, "buttons", [])
                             for b in row))
        self.assertFalse(any("game quiz off" in str(b)
                             for row in getattr(status, "buttons", [])
                             for b in row))


# ── async-game season payout (caveat 2) ────────────────────────────────────

def _strict_ledger_for(paid):
    """A ledger that pays only when the winner has a member id —
    the production rule. ``paid`` collects (group, player, amount,
    member_id)."""

    def ledger_for(group_id, members):
        def ledger(player, amount, reason):
            if not members.get(player):
                return False
            paid.append((group_id, player, amount, members[player]))
            return True

        return ledger

    return ledger_for


NEXT_QUARTER = datetime(2027, 1, 5, tzinfo=timezone.utc).timestamp()


class AsyncSeasonPayoutTests(unittest.TestCase):
    def _settle_and_tick(self, ctx, root, results):
        record_season_results(G1, "async", results, context=ctx,
                              root=root, now=DAY1_09)
        paid: list = []
        summary = run_season_tick_once(
            context=ctx, root=root,
            ledger_for=_strict_ledger_for(paid), now=NEXT_QUARTER)
        return paid, summary

    def test_mystery_winner_with_no_engine_history_is_paid(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            root = Path(d) / "seasons"
            game = MurderMysteryGame(G1, [])
            game.add_player("Ada", "telegram:111")
            game.add_player("Bob", "telegram:222")
            game.begin(seed=7)
            culprit = game.state.state["culprit"]
            game.accuse("Ada", culprit, member_id="telegram:111")
            self.assertEqual(game.state.phase, "solved")
            paid, summary = self._settle_and_tick(
                ctx, root, async_settle_results(game))
            self.assertEqual(summary["unpaid"], [])
            self.assertEqual(paid, [(G1, "Ada", 500, "telegram:111")])

    def test_hunt_winner_with_no_engine_history_is_paid(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            root = Path(d) / "seasons"
            hunt = ScavengerHuntGame(
                G1, ["Ada", "Bob"], items=["cat", "proverb"],
                members={"Ada": "telegram:111", "Bob": "telegram:222"})
            hunt.submit("Ada", "cat", proof="a photo of my cat",
                        member_id="telegram:111")
            hunt.submit("Ada", "proverb",
                        proof="the old proverb about rain",
                        member_id="telegram:111")
            self.assertEqual(hunt.state.phase, "finished")
            paid, summary = self._settle_and_tick(
                ctx, root, async_settle_results(hunt))
            self.assertEqual(summary["unpaid"], [])
            self.assertEqual(paid, [(G1, "Ada", 500, "telegram:111")])

    def test_election_winner_with_no_engine_history_is_paid(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = _ctx(Path(d))
            root = Path(d) / "seasons"
            elect = ElectionGame(
                G1, ["Ada", "Bob"], office="mayor",
                members={"Ada": "telegram:111", "Bob": "telegram:222"})
            elect.nominate("Ada", "Bob", member_id="telegram:111")
            elect.open_voting()
            elect.vote("Ada", "Bob", member_id="telegram:111")
            elect.vote("Bob", "Bob", member_id="telegram:222")
            elect.close()
            self.assertEqual(elect.state.phase, "closed")
            paid, summary = self._settle_and_tick(
                ctx, root, async_settle_results(elect))
            self.assertEqual(summary["unpaid"], [])
            self.assertEqual(paid, [(G1, "Bob", 500, "telegram:222")])

    def test_mystery_command_flow_settles_paid(self):
        h = _Harness(Path(tempfile.mkdtemp()))
        self.addCleanup(lambda: __import__("shutil").rmtree(
            str(h.context.settings.community_dir), True))
        self.addCleanup(h.restore)
        ada = _player("Ada", "111")
        bob = _player("Bob", "222")
        h._control_game("mystery start", G1, player=ada, kind="group")
        h._control_game("mystery join", G1, player=ada, kind="group")
        h._control_game("mystery join", G1, player=bob, kind="group")
        h._control_game("mystery begin", G1, player=ada, kind="group")
        from nomorals.games.tournaments_seasons import active_async_game

        state = active_async_game(async_store(h.context), G1, "murder_mystery")
        culprit = state.state["culprit"]
        out = _text(h._control_game(f"mystery accuse {culprit}", G1,
                                    player=ada, kind="group"))
        self.assertIn("solved it", out)
        self.assertIn("season pts", out)
        # The winner's member id reached the season store through
        # the game alone — Ada never played an engine game.
        from nomorals.games.tournaments_seasons import (
            SeasonStore,
            seasons_root,
        )

        data = SeasonStore(seasons_root(h.context)).load(G1)
        self.assertEqual(data["members"].get("Ada"), "telegram:111")
        paid: list = []
        summary = run_season_tick_once(
            context=h.context,
            ledger_for=_strict_ledger_for(paid), now=NEXT_QUARTER)
        self.assertEqual(summary["unpaid"], [])
        self.assertTrue(any(p["player"] == "Ada"
                            for p in summary["paid"]))

    def test_election_winner_never_seen_fails_loudly_at_settle(self):
        h = _Harness(Path(tempfile.mkdtemp()))
        self.addCleanup(lambda: __import__("shutil").rmtree(
            str(h.context.settings.community_dir), True))
        self.addCleanup(h.restore)
        ada = _player("Ada", "111")
        h._control_game("election start captain", G1, player=ada,
                        kind="group")
        # Bob is nominated but never joins, votes, or acts — the
        # game holds no member id for him anywhere.
        h._control_game("election nominate Bob", G1, player=ada,
                        kind="group")
        h._control_game("election open", G1, player=ada, kind="group")
        h._control_game("election vote Bob", G1, player=ada, kind="group")
        out = _text(h._control_game("election close", G1, player=ada,
                                    kind="group"))
        self.assertIn("Bob wins captain", out)
        self.assertIn("no member id on file", out)
        # And the tick names the reason instead of a bare unpaid line.
        paid: list = []
        summary = run_season_tick_once(
            context=h.context,
            ledger_for=_strict_ledger_for(paid), now=NEXT_QUARTER)
        self.assertEqual(len(summary["unpaid"]), 1)
        self.assertEqual(summary["unpaid"][0]["player"], "Bob")
        self.assertEqual(summary["unpaid"][0]["reason"],
                         "no member id on file")


# ── tournament pot ──────────────────────────────────────────────────────────

class _FakeCoinStore:
    def __init__(self, coins):
        self._coins = dict(coins)

    def get_for(self, player):
        return types.SimpleNamespace(coins=self._coins.get(player.key, 0))

    def record_outcome(self, player, won=None, game="", coins=0):
        self._coins[player.key] = self._coins.get(player.key, 0) + coins

    def coins(self, key):
        return self._coins.get(key, 0)


class TournamentPotTests(unittest.TestCase):
    def test_staked_tournament_collects_and_pays_the_pot(self):
        with tempfile.TemporaryDirectory() as d:
            import nomorals.games.tournaments as _t

            old = _t.tournament_dir
            _t.tournament_dir = lambda: Path(d)  # noqa: E731
            try:
                t = new_tournament("staked", ["trivia"], [], rounds=1,
                                   stake=100, format="elimination",
                                   group_id=G1)
                self.assertEqual(t.pot, 0)
                t.join("Ada", "telegram:111")
                t.join("Bob", "telegram:222")
                self.assertEqual(t.pot, 200)
                store = _FakeCoinStore({"spine:Ada": 500,
                                        "spine:Bob": 500})
                self.assertEqual(t.collect_antes(store, "spine"), [])
                self.assertEqual(t.pot, 200)
                self.assertEqual(store.coins("spine:Ada"), 400)
                self.assertEqual(store.coins("spine:Bob"), 400)
                ok, _ = t.begin()
                self.assertTrue(ok)
                ok, msgs = t.record_result_for("Ada")
                self.assertTrue(ok)
                self.assertEqual(t.status, "finished")
                self.assertEqual(t.winner, "Ada")
                paid = t.pay_pot(store, "spine")
                self.assertIn("banks 🪙 200", paid)
                self.assertEqual(store.coins("spine:Ada"), 600)
                self.assertEqual(store.coins("spine:Bob"), 400)
            finally:
                _t.tournament_dir = old

    def test_legacy_zero_pot_file_still_pays_stake_times_players(self):
        with tempfile.TemporaryDirectory() as d:
            import nomorals.games.tournaments as _t

            old = _t.tournament_dir
            _t.tournament_dir = lambda: Path(d)  # noqa: E731
            try:
                t = new_tournament("old", ["trivia"], ["Ada", "Bob"],
                                   rounds=1, stake=100, format="points",
                                   group_id=G1)
                t.status = "finished"
                t.winner = "Ada"
                t.pot = 0  # an older file that never recorded the pot
                store = _FakeCoinStore({"spine:Ada": 0, "spine:Bob": 0})
                paid = t.pay_pot(store, "spine")
                self.assertIn("banks 🪙 200", paid)
                self.assertEqual(store.coins("spine:Ada"), 200)
            finally:
                _t.tournament_dir = old


if __name__ == "__main__":
    unittest.main()
