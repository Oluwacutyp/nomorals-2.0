"""Scheduler wedge defects — live incident 2026-12-04.

Four stuck shapes, one file, failing-first per shape:

(a) ghost-live re-fire: a job whose worker was abandoned (still a live
    thread) must never start a second worker — under ANY overlap policy,
    and not through the missed-fire path either. (cognitive loop 1→2→3.)
(b) import-lock wedge: the cognitive tick's lazy imports must be warmed
    on the main thread at startup, so a worker never waits on the
    import lock for them. (8:40 `_path_join`, 8:41/8:42 `_ModuleLock`.)
(c) triple mission start: concurrent `SelfImprovementJob.run()` calls
    must create exactly ONE automatic-training mission. (8:36 ×3.)
(d) unbounded news title scan: the poll's 14-day title read must be
    chunked — no single `fetchall()` materializes the window.
    (8:29 news poll `timed out after 300s in db.py:1038 query_rows`.)
(e) shared-db close: closing a child / non-owning context must never
    close the database it shares. (`core.trust`: `database is closed`,
    every second.)
(f) restart re-exec: a failed `execv` after `stop()` must exit, never
    leave a half-stopped process serving with a closed db.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.scheduler import Scheduler
from nomorals.storage.db import Database

# ── shared harness (same shape as test_pass71_scheduler_truth) ────────

class _Tools:
    """Duck-typed tool registry: per-tool canned Outcomes."""

    def __init__(self, outcomes):
        self._outcomes = outcomes

    def call(self, tool, capabilities=None, **args):
        outcome = self._outcomes[tool]
        if callable(outcome):
            return outcome(**args)
        return outcome


def _ok(value):
    return SimpleNamespace(ok=True, value=value, error=None)


def _ctx(tools=None):
    db = Database(":memory:")
    db.migrate()
    if tools is None:
        tools = _Tools({"echo": _ok({"ok": True, "said": "hi"})})
    return SimpleNamespace(db=db, tools=tools,
                           settings=SimpleNamespace(), extras={})


class _Notifier:
    def __init__(self):
        self.calls = []

    def publish(self, kind, title, body="", **kw):
        self.calls.append({"kind": kind, "title": title, "body": body})
        return {"delivered": True, "channel": "test"}


def _sched(ctx):
    sched = Scheduler(ctx)
    sched.notifier = _Notifier()
    return sched


def _job(sched, name):
    rows = [j for j in sched.list_jobs() if j.get("name") == name]
    assert len(rows) == 1, f"expected one job named {name!r}, got {rows}"
    return rows[0]


def _plant_ghost(sched, job_id, stop_event):
    """Record a LIVE abandoned worker for the job; returns its thread."""
    ghost = threading.Thread(target=stop_event.wait, args=(60,),
                             daemon=True, name="sched-stuck-ghost")
    ghost.start()
    assert ghost.is_alive()
    sched._record_abandoned(
        job_id, ghost, "db.py:1038:Database.query_rows", 300.0)
    return ghost


def _counting_echo(calls):
    def _run(**kwargs):
        calls.append(1)
        return _ok({"ok": True})
    return _run


# ── (a) ghost-live re-fire ─────────────────────────────────────────────

class GhostGateTests(unittest.TestCase):

    def test_live_ghost_blocks_refire_under_concurrent_policy(self):
        calls = []
        ctx = _ctx(_Tools({"echo": _counting_echo(calls)}))
        sched = _sched(ctx)
        job = sched.add("cog-test", "every 1h", "tool", {"tool": "echo"},
                        overlap_policy="concurrent")
        stop = threading.Event()
        ghost = _plant_ghost(sched, job["id"], stop)
        try:
            # Due but not stale: 10s late, inside the 300s missed-fire
            # grace — the overlap branch (not missed-fire) decides.
            ctx.db.execute(
                "UPDATE schedule_jobs SET next_run=? WHERE id=?",
                (time.time() - 10, job["id"]))
            before = time.time()
            sched.tick()
            self.assertEqual(
                calls, [],
                "a live ghost must block a re-fire under ANY policy — "
                "concurrent must not run a second worker beside it")
            row = _job(sched, "cog-test")
            delay = float(row["next_run"]) - before
            self.assertGreater(delay, 30.0)
            self.assertLess(delay, 120.0)
            runs = ctx.db.query(
                "SELECT * FROM schedule_runs WHERE job_id=? "
                "ORDER BY started_at DESC",
                (job["id"],))
            self.assertTrue(runs and runs[0]["status"] == "skipped",
                            "ghost defer must record a skipped run, "
                            "not a failure")
            self.assertFalse(
                [c for c in sched.notifier.calls
                 if c["kind"] == "schedule"],
                "a ghost defer must not page the owner")
        finally:
            stop.set()
            ghost.join(timeout=5)

    def test_live_ghost_blocks_missed_fire_path(self):
        calls = []
        ctx = _ctx(_Tools({"echo": _counting_echo(calls)}))
        sched = _sched(ctx)
        job = sched.add("cog-test", "every 1h", "tool", {"tool": "echo"},
                        overlap_policy="concurrent")
        stop = threading.Event()
        ghost = _plant_ghost(sched, job["id"], stop)
        try:
            # Stale past the 300s missed-fire grace: the missed-fire
            # branch fires `fire_now` directly today, bypassing the
            # tick's ghost gate entirely.
            ctx.db.execute(
                "UPDATE schedule_jobs SET next_run=? WHERE id=?",
                (time.time() - 400, job["id"]))
            sched.tick()
            self.assertEqual(
                calls, [],
                "a live ghost must block the missed-fire re-fire too — "
                "fire_now must not run a second worker beside it")
        finally:
            stop.set()
            ghost.join(timeout=5)

    def test_ghost_gate_lifts_once_the_ghost_thread_dies(self):
        calls = []
        ctx = _ctx(_Tools({"echo": _counting_echo(calls)}))
        sched = _sched(ctx)
        job = sched.add("cog-test", "every 1h", "tool", {"tool": "echo"},
                        overlap_policy="concurrent")
        stop = threading.Event()
        ghost = _plant_ghost(sched, job["id"], stop)
        ctx.db.execute(
            "UPDATE schedule_jobs SET next_run=? WHERE id=?",
            (time.time() - 10, job["id"]))
        sched.tick()
        self.assertEqual(calls, [], "ghost must block while alive")
        # The ghost unwinds: the gate must lift (abandoned_count prunes
        # dead threads) and the job must run on the next tick once due.
        stop.set()
        ghost.join(timeout=5)
        self.assertFalse(ghost.is_alive())
        ctx.db.execute(
            "UPDATE schedule_jobs SET next_run=? WHERE id=?",
            (time.time() - 10, job["id"]))
        sched.tick()
        self.assertEqual(len(calls), 1,
                         "once the ghost thread is dead the job runs again")


# ── (b) import-lock wedge ──────────────────────────────────────────────

#: Every module the cognitive tick imports lazily, on the worker thread
#: (cognition.py) — the set `warm_tick_imports()` must cover.
_TICK_LAZY_MODULES = (
    "nomorals.core.events",
    "nomorals.agents.watchers",
    "nomorals.agents.mission",
    "nomorals.agents.goals",
    "nomorals.agents.improvement",
    "nomorals.agents.projects",
    "nomorals.self_improvement",
    "nomorals.cognition.thinking",
    "nomorals.cognition.trajectories",
    "nomorals.agents.autonomy_ledger",
    "nomorals.training.backends",
)


class ImportWarmTests(unittest.TestCase):

    def test_warm_tick_imports_covers_lazy_set(self):
        from nomorals.agents.cognition import warm_tick_imports

        warm_tick_imports()
        missing = [m for m in _TICK_LAZY_MODULES if m not in sys.modules]
        self.assertEqual(
            missing, [],
            "every module the tick imports lazily must be warmed at "
            "startup, or a worker still waits on the import lock for it")

    def test_warmed_imports_do_not_block_on_import_lock(self):
        from nomorals.agents.cognition import warm_tick_imports

        warm_tick_imports()
        tmp = tempfile.mkdtemp(prefix="sched-stuck-slowmod-")
        sys.path.insert(0, tmp)
        try:
            with open(os.path.join(tmp, "sched_stuck_slowmod.py"),
                      "w", encoding="utf-8") as fh:
                fh.write("import time\ntime.sleep(3)\nVALUE = 1\n")
            started = threading.Event()

            def _holder():
                started.set()
                import sched_stuck_slowmod  # noqa: F401

            holder = threading.Thread(target=_holder, daemon=True)
            holder.start()
            self.assertTrue(started.wait(timeout=5))
            time.sleep(0.5)  # let the holder enter the slow import
            self.assertTrue(
                holder.is_alive(),
                "holder must still be importing (holding the lock) "
                "while the warmed set is re-imported")
            t0 = time.monotonic()
            warm_tick_imports()
            elapsed = time.monotonic() - t0
            self.assertLess(
                elapsed, 2.0,
                f"warmed imports blocked {elapsed:.1f}s on the import "
                "lock — the set was not actually warm")
            holder.join(timeout=5)
        finally:
            sys.path.remove(tmp)
            sys.modules.pop("sched_stuck_slowmod", None)
            shutil.rmtree(tmp, ignore_errors=True)


# ── (c) triple mission start ───────────────────────────────────────────

class TripleMissionTests(unittest.TestCase):

    def test_three_concurrent_training_starts_create_one_mission(self):
        from nomorals.agents.context import build_context
        from nomorals.core.config import Settings
        from nomorals.missions.mission import MissionStore
        from nomorals.self_improvement import SelfImprovementJob
        from nomorals.training.policy import RetrainingPolicy

        tmp = tempfile.mkdtemp(prefix="sched-stuck-mission-")
        try:
            context = build_context(
                Settings(home=tmp),
                with_executor=False, with_router=False,
                with_memory=False, with_tools=False)
            context.__enter__()
            try:
                for index in range(8):
                    context.db.insert("memories", {
                        "id": f"memory-{index}", "kind": "episode",
                        "content": "A durable training example with a "
                                   f"distinct useful topic {index}.",
                        "created_at": float(index + 1),
                        "updated_at": float(index + 1)})
                context.settings.training.epochs = 1
                context.settings.training.eval_split = 0.2
                barrier = threading.Barrier(3)
                results = []
                # Widen the check→create window so the race is
                # deterministic: every thread's liveness check lands
                # while the first thread is still inside create_new.
                # The fix must close the window no matter how wide it
                # is — a lock, not a faster check.
                orig_create = MissionStore.create_new

                def _slow_create(self, *args, **kwargs):
                    time.sleep(1.0)
                    return orig_create(self, *args, **kwargs)

                def _run_one():
                    job = SelfImprovementJob(
                        context,
                        policy=RetrainingPolicy(
                            dataset_growth_threshold=1,
                            interval_seconds=0))
                    barrier.wait(timeout=30)
                    results.append(job.run(
                        force=True, backend="native",
                        max_iterations=8))

                with mock.patch.object(MissionStore, "create_new",
                                       _slow_create):
                    threads = [threading.Thread(target=_run_one,
                                                daemon=True)
                               for _ in range(3)]
                    for t in threads:
                        t.start()
                    for t in threads:
                        t.join(timeout=300)
                self.assertFalse(
                    any(t.is_alive() for t in threads),
                    "training threads hung")
                self.assertEqual(len(results), 3)
                store = SelfImprovementJob(context).store
                missions = [
                    m for m in store.list(active_only=False, limit=50)
                    if (m.metadata or {}).get("pipeline")
                    == "collect-curate-train-evaluate-promote"]
                self.assertEqual(
                    len(missions), 1,
                    "three concurrent run() calls created "
                    f"{len(missions)} automatic-training missions — "
                    "exactly one may exist")
                skipped = [r for r in results if r.skipped]
                self.assertEqual(
                    len(skipped), 2,
                    "the two losers must return skipped, not drive a "
                    "second pipeline")
            finally:
                context.__exit__(None, None, None)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ── (d) unbounded news title scan ──────────────────────────────────────

def _xml(items):
    body = "".join(
        f"<item><title>{t}</title><link>{u}</link>"
        f"<description>{s}</description>"
        f"<pubDate>Wed, 21 Oct 2026 10:00:00 GMT</pubDate></item>"
        for t, u, s in items)
    return ('<?xml version="1.0"?><rss version="2.0"><channel>'
            + body + "</channel></rss>")


def _feed_items(n, prefix="Story"):
    return [(f"{prefix} {i}", f"https://feed.example.com/{prefix}{i}",
             f"Body of {prefix} {i}.") for i in range(n)]


_FEED = ("Test Feed", "https://feed.example.com/rss")


def _news_ctx(test):
    tmp = tempfile.mkdtemp(prefix="sched-stuck-news-")
    test.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    db = Database(os.path.join(tmp, "test.db"))
    db.migrate()
    settings = SimpleNamespace(
        news=SimpleNamespace(feeds=""),
        tools=SimpleNamespace())
    return SimpleNamespace(db=db, settings=settings, extras={})


class _ChunkCountingDb:
    """Wraps a Database, counting chunked title-scan reads."""

    def __init__(self, db):
        self.db = db
        self.title_scan_chunks = 0
        self.title_scan_rows = 0

    def __getattr__(self, name):
        return getattr(self.db, name)

    def iter_query_rows(self, sql, params=(), *, chunk=1000):
        for rows in self.db.iter_query_rows(sql, params, chunk=chunk):
            if "FROM news_items" in sql and "created_at" in sql:
                self.title_scan_chunks += 1
                self.title_scan_rows += len(rows)
            yield rows


class TitleScanTests(unittest.TestCase):

    def test_iter_query_rows_chunks_and_matches_query_rows(self):
        tmp = tempfile.mkdtemp(prefix="sched-stuck-iter-")
        try:
            db = Database(os.path.join(tmp, "t.db"))
            db.execute(
                "CREATE TABLE probe (id INTEGER PRIMARY KEY, v TEXT)")
            for i in range(2500):
                db.execute("INSERT INTO probe (id, v) VALUES (?, ?)",
                           (i, f"v{i}"))
            chunks = list(db.iter_query_rows(
                "SELECT id, v FROM probe ORDER BY id", (), chunk=1000))
            self.assertEqual([len(c) for c in chunks], [1000, 1000, 500])
            rows = [r for c in chunks for r in c]
            self.assertEqual(
                rows,
                db.query_rows("SELECT id, v FROM probe ORDER BY id"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_news_title_scan_is_chunked(self):
        from nomorals.agents.news import NewsAgent

        ctx = _news_ctx(self)
        now = time.time()
        for i in range(2500):
            ctx.db.insert("news_items", {
                "id": f"seed-{i}", "source": "Test",
                "title": f"Seed story {i}",
                "url": f"https://example.com/seed/{i}",
                "summary": "", "published": "",
                "created_at": now - 3600})
        counting = _ChunkCountingDb(ctx.db)
        ctx.db = counting
        agent = NewsAgent(ctx)
        feed = (_feed_items(5)
                + [("Seed story 0", "https://example.com/seed/0",
                    "already known")])
        with mock.patch.object(agent, "_feeds",
                               return_value=[_FEED]), \
                mock.patch.object(agent, "_client") as client:
            client.get.return_value = SimpleNamespace(text=_xml(feed))
            report = agent.poll()
        self.assertGreaterEqual(
            counting.title_scan_chunks, 2,
            "the 14-day title scan must read in chunks, never one "
            "fetchall over the whole window")
        self.assertEqual(counting.title_scan_rows, 2500,
                         "chunking must not drop titles — dedup needs "
                         "the whole 14-day window")
        self.assertEqual(report["polled"], 5,
                         "only the 5 genuinely new stories store; the "
                         "seeded title dedupes")


# ── (e) shared-db close ────────────────────────────────────────────────

class SharedDbCloseTests(unittest.TestCase):

    def test_child_close_does_not_close_shared_db(self):
        from nomorals.agents.context import build_context
        from nomorals.core.config import Settings

        tmp = tempfile.mkdtemp(prefix="sched-stuck-ctx-")
        try:
            parent = build_context(
                Settings(home=os.path.join(tmp, "p")),
                with_db_agent=False, with_executor=False,
                with_router=False, with_memory=False, with_tools=False)
            try:
                child = parent.child(actor="probe")
                child.close()
                self.assertEqual(
                    parent.db.query_one("SELECT 1 AS one")["one"], 1,
                    "closing a child context closed the parent's "
                    "shared database")
            finally:
                parent.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_build_context_with_explicit_db_does_not_own_it(self):
        from nomorals.agents.context import build_context
        from nomorals.core.config import Settings

        tmp = tempfile.mkdtemp(prefix="sched-stuck-ctx2-")
        try:
            parent = build_context(
                Settings(home=os.path.join(tmp, "p")),
                with_db_agent=False, with_executor=False,
                with_router=False, with_memory=False, with_tools=False)
            try:
                scoped = build_context(
                    Settings(home=os.path.join(tmp, "s")),
                    db=parent.db,
                    with_db_agent=False, with_executor=False,
                    with_router=False, with_memory=False,
                    with_tools=False)
                scoped.close()
                self.assertEqual(
                    parent.db.query_one("SELECT 1 AS one")["one"], 1,
                    "closing a scoped context closed a database it "
                    "was handed, not one it opened")
            finally:
                parent.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ── (f) restart re-exec ────────────────────────────────────────────────

class ReexecTests(unittest.TestCase):

    def test_failed_execv_exits_instead_of_zombie(self):
        from nomorals.agents.partner import runtime as rt

        calls = {}
        with mock.patch("os.execv",
                        side_effect=OSError("no such file")), \
                mock.patch("os._exit",
                           side_effect=lambda code: calls.setdefault(
                               "code", code)):
            rt._reexec_or_exit()
        self.assertEqual(calls.get("code"), 1,
                         "a failed re-exec must exit the process — "
                         "never serve on with a closed database")
