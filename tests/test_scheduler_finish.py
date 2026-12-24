"""Devon scheduler finish lane: the two stuck jobs actually FINISH.

The owner rejected the last ship's premise (2026-12-09): making
abandonment honest and survivable is not a fix — abandonment itself
is the flaw. A job runs until it finishes. These tests pin the fix:

* pumpdesk study — the store is indexed once per tick (no more
  O(file) read per grade / per launch / per creator) and grading is
  a bounded batch with the scored-flag cursor, so a tick finishes
  at any history size and the backlog drains tick over tick;
* agency-shift — one shared turn allowance (22 turns) across the
  core and expansion cycles, and sourcehealth verifies at most 10
  sources per turn, stalest-first, so a shift finishes.

Failing-first: on base eca1b03e every test here fails —
``score_due`` has no batch bound (it grades everything),
``run_cycle``/``work_shift`` take no ``max_turns`` (TypeError),
``verify_all`` takes no ``limit`` (TypeError), and the drain test's
tick takes ~2 minutes (past the 30s bound). The L-size drain test
is the one exception to running on base: the pre-fix L tick was
measured at ~9,900s (2.75h) and observed running past 8 minutes
without finishing, so running it on base is not a test, it is a
2.75-hour wait — the M-size drain test is the runnable failing-first
for the same property, and the L test is the fixed proof.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest

from nomorals.agency.expansion import ExpansionSystems
from nomorals.agency.initiatives import Initiative, InitiativeStore
from nomorals.agency.sourcehealth import (
    FetchResult,
    SourceHealth,
    SourceSpec,
)
from nomorals.agency.systems import SYSTEM_NAMES, ActiveSystems
from nomorals.agents.pumpdesk.calls import CallEngine, PumpCall
from nomorals.agents.pumpdesk.desk import PumpDesk
from nomorals.agents.pumpdesk.store import PumpStore
from nomorals.core.progress import current_worker_abandoned
from nomorals.storage.db import Database

# ── pumpdesk fixture ─────────────────────────────────────────────

def _build_store(desk_dir: str, n_calls: int, n_due: int,
                 n_launches: int, n_obs: int, n_trades: int,
                 all_obs: bool = True) -> tuple[PumpStore, CallEngine]:
    """A desk store. Observations fall INSIDE the due calls' grading
    window [published_at, expires_at] (as the live watch records
    them); ``all_obs`` spreads them over every mint (the realistic
    mix — the desk watches what it dossiers), otherwise over even
    mints only."""
    os.makedirs(desk_dir, exist_ok=True)
    now = time.time()
    store = PumpStore(desk_dir)
    with open(os.path.join(desk_dir, "launches.jsonl"), "w") as fh:
        for i in range(n_launches):
            fh.write(json.dumps({
                "mint": f"mint{i:06d}", "creator": f"dev{i % 200}",
                "slot": i, "name": f"tok{i}"}) + "\n")
    with open(os.path.join(desk_dir, "observations.jsonl"), "w") as fh:
        for i in range(n_obs):
            mint_i = (i if all_obs else i * 2) % max(1, n_launches)
            fh.write(json.dumps({
                "mint": f"mint{mint_i:06d}",
                "ts": now - 8 * 3600 + (i % (6 * 3600)),
                "price": 100 + i % 50, "mc": 10_000_000_000 + i,
                "curve_pct": 50.0, "source": "watch"}) + "\n")
    with open(os.path.join(desk_dir, "trades.jsonl"), "w") as fh:
        for i in range(n_trades):
            fh.write(json.dumps({
                "mint": f"mint{i % max(1, n_launches // 2):06d}",
                "user": f"wallet{i % 500}", "sol_amount": 1,
                "timestamp": now - 3600 + (i % 3600)}) + "\n")
    engine = CallEngine(desk_dir)
    calls = []
    for i in range(n_calls):
        due = i < n_due
        calls.append(PumpCall(
            mint=f"mint{i:06d}", symbol=f"T{i}", name=f"tok{i}",
            published_at=now - 8 * 3600,
            expires_at=now - 2 * 3600 if due else now + 4 * 3600,
            entry_price_sol=0.01, entry_mc_sol=10.0,
            entry_curve_pct=50.0, target_mc_sol=20.0,
            invalidation_mc_sol=5.5, composite=0.7,
            call_id=f"pump-mint{i:06d}-{int(now)}",
            scored=None if due else False))
    with open(os.path.join(desk_dir, "pump_calls.jsonl"), "w") as fh:
        for c in calls:
            fh.write(json.dumps(c.to_dict()) + "\n")
    return store, engine


def _snap_stub(mint: str) -> dict:
    return {"dex": "pumpfun", "price_native": 0.02}


class PumpdeskFinishTest(unittest.TestCase):
    def test_store_index_reads_match_plain_semantics(self):
        """The index changes cost, not answers: launch / launches by
        creator / observations in a window / trades by mint return
        the same rows the plain file scans returned."""
        tmp = tempfile.mkdtemp(prefix="finish-index-")
        store, _ = _build_store(tmp, 10, 5, 50, 200, 40)
        launch = store.launch("mint000001")
        self.assertIsNotNone(launch)
        self.assertEqual(launch["creator"], "dev1")
        by_creator = store.launches_by_creator("dev1")
        self.assertTrue(all(r["creator"] == "dev1"
                            for r in by_creator))
        self.assertEqual(len(by_creator), 1)  # 50 launches, 200 devs
        obs = store.observations("mint000002")
        self.assertTrue(len(obs) >= 1)
        self.assertTrue(all(r["mint"] == "mint000002" for r in obs))
        self.assertEqual([r["ts"] for r in obs],
                         sorted(r["ts"] for r in obs))
        trades = store.trades("mint000003")
        self.assertTrue(all(r["mint"] == "mint000003" for r in trades))
        self.assertEqual(len(store.trades()), 40)
        # A mutation invalidates the index: the next read sees it.
        store.record_observation("mint000002", time.time(), 1.0, 1.0,
                                 50.0, "watch")
        self.assertEqual(len(store.observations("mint000002")),
                         len(obs) + 1)

    def test_score_due_grades_bounded_batch(self):
        """600 due obs-backed calls: one tick grades at most 500 and
        records the 100 left due — the scored flags are the cursor,
        so the next tick resumes them."""
        tmp = tempfile.mkdtemp(prefix="finish-batch-")
        store, engine = _build_store(tmp, 600, 600, 600, 6000, 0)
        out = engine.score_due(store, snapshot_fn=_snap_stub)
        self.assertEqual(out["scored_now"], 500)
        self.assertEqual(out["due_remaining"], 100)
        out2 = engine.score_due(store, snapshot_fn=_snap_stub)
        self.assertEqual(out2["scored_now"], 100)
        self.assertEqual(out2["due_remaining"], 0)

    def test_score_due_snapshot_cap(self):
        """10 due calls with no observations: at most 5 take the
        snapshot path per tick; the rest stay due (not graded as a
        miss, not eating the wall)."""
        tmp = tempfile.mkdtemp(prefix="finish-snap-")
        store, engine = _build_store(tmp, 10, 10, 10, 0, 0)
        out = engine.score_due(store, snapshot_fn=_snap_stub)
        self.assertEqual(out["snapshots_now"], 5)
        self.assertEqual(out["scored_now"], 5)
        self.assertEqual(out["due_remaining"], 5)
        out2 = engine.score_due(store, snapshot_fn=_snap_stub)
        self.assertEqual(out2["scored_now"], 5)
        self.assertEqual(out2["due_remaining"], 0)

    def test_study_tick_drains_backlog(self):
        """M-size history (100 due, 2k launches, 10k obs): one study
        tick finishes inside 30s and drains the backlog to zero —
        on base this tick takes ~2 minutes (the refresh alone is
        O(creators x launches x obs))."""
        tmp = tempfile.mkdtemp(prefix="finish-drain-m-")
        store, engine = _build_store(tmp, 200, 100, 2000, 20000, 2000)
        desk = PumpDesk(desk_dir=tmp, store=store)
        desk._dex_snapshot = _snap_stub
        t0 = time.perf_counter()
        out = desk.study_cycle()
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 30.0,
                        f"study tick took {elapsed:.1f}s")
        self.assertEqual(out["scoring"]["due_remaining"], 0)
        self.assertFalse(current_worker_abandoned())

    def test_study_tick_drains_large_backlog(self):
        """L-size history (1000 due, 20k launches, 100k obs, 20k
        trades): tick 1 grades 500 and records 500 due; tick 2
        drains it to zero. Each tick finishes in seconds — the
        pre-fix L tick ran ~9,900s and never finished."""
        tmp = tempfile.mkdtemp(prefix="finish-drain-l-")
        store, engine = _build_store(tmp, 2000, 1000, 20000, 100000,
                                     20000)
        desk = PumpDesk(desk_dir=tmp, store=store)
        desk._dex_snapshot = _snap_stub
        t0 = time.perf_counter()
        out1 = desk.study_cycle()
        e1 = time.perf_counter() - t0
        self.assertLess(e1, 60.0, f"tick 1 took {e1:.1f}s")
        self.assertEqual(out1["scoring"]["scored_now"], 500)
        self.assertEqual(out1["scoring"]["due_remaining"], 500)
        t0 = time.perf_counter()
        out2 = desk.study_cycle()
        e2 = time.perf_counter() - t0
        self.assertLess(e2, 60.0, f"tick 2 took {e2:.1f}s")
        self.assertEqual(out2["scoring"]["due_remaining"], 0)
        self.assertFalse(current_worker_abandoned())


# ── agency fixture ───────────────────────────────────────────────

class _SleepAdapter:
    """A domain adapter whose tick work sleeps (a slow turn)."""

    def __init__(self, sleep_s: float):
        self.sleep_s = sleep_s

    def tick(self, **kwargs):
        time.sleep(self.sleep_s)
        return {"ingested": 0}


def _agency_systems(adapters=None):
    tmp = tempfile.mkdtemp(prefix="finish-agency-")
    db = Database(os.path.join(tmp, "t.db"))
    store = InitiativeStore(db)
    return (ActiveSystems(db=db, store=store, adapters=adapters or {}),
            store, db)


def _seed_triggers(store, now):
    for name in SYSTEM_NAMES:
        store.create(Initiative(
            outcome=f"{name} trigger", kind="evidence_opportunity",
            objective=name, evidence="e", next_action="work",
            next_review_at=now + 3600, dedupe_key=f"trig:{name}",
            priority=0.9))


class AgencyFinishTest(unittest.TestCase):
    def test_core_cycle_max_turns(self):
        """run_cycle(max_turns=3) runs exactly 3 turns and reports
        them, even though all 11 systems have work."""
        systems, store, _ = _agency_systems()
        now = time.time()
        _seed_triggers(store, now)
        out = systems.run_cycle(budget_s=600.0, now=now, max_turns=3)
        self.assertEqual(out["turns"], 3)
        self.assertLessEqual(out["systems_run"], 3)
        self.assertIn("systems_with_work", out)

    def test_shared_allowance_core_plus_expansion(self):
        """One 22-turn allowance shared by both cycles: the core and
        expansion turns together never exceed 22, whatever each
        cycle would run alone."""
        systems, store, db = _agency_systems()
        now = time.time()
        _seed_triggers(store, now)
        core = systems.run_cycle(budget_s=600.0, now=now, max_turns=22)
        # 0 means unlimited in run_cycle; a spent allowance is
        # passed as -1 (zero turns), never 0.
        remaining = 22 - core["turns"]
        exp_cap = remaining if remaining > 0 else -1
        expansion = ExpansionSystems(
            db=db, source_health=SourceHealth(db),
            registry_collect=lambda: [])
        expansion.seed_initiatives(now=now)
        exp = expansion.run_cycle(budget_s=600.0, now=now,
                                  max_turns=exp_cap)
        self.assertLessEqual(core["turns"], 22)
        self.assertLessEqual(exp["turns"], max(0, remaining))
        self.assertLessEqual(core["turns"] + exp["turns"], 22)

    def test_work_shift_reports_turns_and_remaining_work(self):
        """work_shift(max_turns=22) runs at most 22 turns and reports
        how many systems still have work — the drain number the run
        result carries."""
        systems, store, _ = _agency_systems(
            adapters={n: _SleepAdapter(0.05) for n in SYSTEM_NAMES})
        now = time.time()
        _seed_triggers(store, now)
        shift = systems.work_shift(max_turns=22)
        cycle = shift["cycle"]
        self.assertLessEqual(cycle["turns"], 22)
        self.assertIn("systems_with_work", cycle)
        self.assertFalse(current_worker_abandoned())

    def test_verify_all_limit_stalest_first(self):
        """25 sources, 15 checked long ago, 10 never checked:
        verify_all(limit=10) checks the 10 never-checked ones and
        defers the other 15 — the cursor is the persisted
        last_checked."""
        tmp = tempfile.mkdtemp(prefix="finish-sourcehealth-")
        db = Database(os.path.join(tmp, "t.db"))
        sh = SourceHealth(db)

        def stub(url, headers=None):
            return FetchResult(status=200, body=b"ok")

        specs = [SourceSpec(key=f"src{i:02d}", category="test",
                            name=f"Source {i}",
                            url=f"https://example.invalid/{i}")
                 for i in range(25)]
        for i, spec in enumerate(specs[:15]):
            sh.verify(spec, fetcher=stub, now=1000.0 + i)
        summary = sh.verify_all(specs, fetcher=stub, now=2000.0,
                                limit=10)
        self.assertEqual(summary["checked"], 10)
        self.assertEqual(summary["deferred"], 15)
        for spec in specs[15:]:
            self.assertEqual(sh.record(spec.key).last_checked, 2000.0)
        for i, spec in enumerate(specs[:15]):
            self.assertEqual(sh.record(spec.key).last_checked,
                             1000.0 + i)

    def test_verify_all_default_limit_is_ten(self):
        """The default bound is 10 per turn: a full 50-source
        registry is covered over successive turns, never in one."""
        tmp = tempfile.mkdtemp(prefix="finish-sourcehealth-dflt-")
        db = Database(os.path.join(tmp, "t.db"))
        sh = SourceHealth(db)

        def stub(url, headers=None):
            return FetchResult(status=200, body=b"ok")

        specs = [SourceSpec(key=f"s{i:02d}", category="test",
                            name=f"S{i}", url=f"https://example.invalid/{i}")
                 for i in range(50)]
        summary = sh.verify_all(specs, fetcher=stub, now=3000.0)
        self.assertEqual(summary["checked"], 10)
        self.assertEqual(summary["deferred"], 40)


if __name__ == "__main__":
    unittest.main()
