"""Shared death/restart scenarios for the write-agents pool (slice 67).

``test_write_agents.py`` and ``test_writer_actor.py`` each carry an
``AgentsDeathTests`` class proving the same four behaviours against the
pool (dead-agents inline restart, the restart-rate guard, the queued
waiter getting the death error, a mid-transaction restart failing
loudly). Slice 53 re-targeted the actor file's copies at the pool and
noted they mirror the canonical pool suite nearly verbatim; the two
classes were in fact byte-identical apart from the slice-53 history
comment on the actor side — no real behavioural difference anywhere
(see docs/CAPS_SWEEP_SLICE67.md for the diff table).

The shared mechanics live here: the pool-kill seam
(``kill_write_agents``) and one scenario function per test, each
running the full scenario — db fixture setup, thread scaffolding,
waits and EVERY assertion the original tests made. Each file's
``AgentsDeathTests`` keeps its own four ``test_*`` methods as thin
wrappers calling these, so the test names and the coverage stay put
in both files and nothing is dropped.

The scenario functions take the calling ``TestCase`` (``tc``) and use
``tc.make_db()`` for the file-backed db plus ``tc.assert*`` for the
checks, so they work from either file's ``_FileDbTest`` (both define
the same ``make_db``).
"""

from __future__ import annotations

import threading
import time
import unittest

from nomorals.core.errors import StorageError
from nomorals.storage.db import Database


def kill_write_agents(tc: unittest.TestCase, db: Database) -> None:
    """Kill the write-agents pool for real.

    Patch the space's claim so the FIRST claim after the patch still
    returns the trigger job (so the trigger is applied, proving the
    pool was alive and working), and the next idle claim raises inside
    _agent_run, which marks the pool dead and fails waiters. The
    trigger is a SELECT submitted straight to the agents (no visible
    side effect). While a transaction is open only its owner's jobs
    are claimable, so the trigger carries the transaction owner's
    ident and the owning agent claims it.
    """
    from nomorals.storage.db import _WriteJob

    agents = db._ensure_write_agents()
    orig_claim = agents._space.claim
    claimed = [0]

    def _claim_once(ident, txn_owner, txn_agent):
        job = orig_claim(ident, txn_owner, txn_agent)
        if job is not None:
            claimed[0] += 1
            return job
        if claimed[0] > 0:
            raise RuntimeError("simulated agents death")
        return None

    agents._space.claim = _claim_once  # type: ignore[method-assign]
    owner = agents.txn_owner
    if owner is None:
        owner = threading.get_ident()
    job = _WriteJob("stmt", "SELECT 1", (), owner,
                    "test", agents.generation)
    agents.enqueue(job)
    tc.assertTrue(job.event.wait(5))
    for _ in range(100):
        if not agents.is_alive():
            break
        time.sleep(0.05)
    tc.assertFalse(agents.is_alive())


def check_dead_agents_restart_inline(tc: unittest.TestCase) -> None:
    # Reliability sweep: dead agents no longer fail every write
    # until the db-agent's next poll — the write path restarts them
    # inline (the same explicit restart, triggered by demand).
    # The loud failure survives only past the restart-rate guard.
    db = tc.make_db()
    db.execute("CREATE TABLE t (a INTEGER)")
    db.insert("t", {"a": 1})
    tc.assertFalse(db.restart_write_agents())  # alive: nothing to do
    kill_write_agents(tc, db)
    db.insert("t", {"a": 2})
    tc.assertEqual(
        db.query("SELECT COUNT(*) c FROM t")[0]["c"], 2)
    tc.assertEqual(db.stats.get("writer_inline_restarts", 0), 1)


def check_inline_restart_guard(tc: unittest.TestCase) -> None:
    # Reliability sweep: past the guard (3 inline restarts in
    # 60s) the write path goes loud again — rapidly-dying agents
    # mean a poisoned database, and a hot restart loop is worse
    # than a loud failure. The operator restart still recovers.
    db = tc.make_db()
    db.execute("CREATE TABLE t (a INTEGER)")
    for i in range(3):
        kill_write_agents(tc, db)
        db.insert("t", {"a": i})
    kill_write_agents(tc, db)
    with tc.assertRaises(StorageError) as cm:
        db.insert("t", {"a": 99})
    tc.assertIn("write agents are dead", str(cm.exception))
    tc.assertIn("inline restart refused", str(cm.exception))
    tc.assertTrue(db.restart_write_agents())
    db.insert("t", {"a": 99})
    tc.assertEqual(
        db.query("SELECT COUNT(*) c FROM t")[0]["c"], 4)


def check_space_waiter_death(tc: unittest.TestCase) -> None:
    db = tc.make_db()
    db.execute("CREATE TABLE t (a INTEGER)")
    entered = threading.Event()
    release = threading.Event()

    def holder() -> None:
        with db.transaction():
            entered.set()
            release.wait(30)

    t = threading.Thread(target=holder, name="writer-death-holder",
                         daemon=True)
    t.start()
    tc.assertTrue(entered.wait(10))
    outcome: list[str] = []

    def waiter() -> None:
        try:
            with db.transaction():
                pass
        except BaseException as exc:  # noqa: BLE001 - outcome asserted
            outcome.append(str(exc))

    w = threading.Thread(target=waiter, daemon=True)
    w.start()
    time.sleep(0.5)  # let the waiter's begin reach the space
    try:
        kill_write_agents(tc, db)
    finally:
        release.set()
        t.join(timeout=10)
    w.join(timeout=10)
    tc.assertFalse(w.is_alive())
    tc.assertTrue(
        any("write agents died" in o for o in outcome),
        f"expected death error in {outcome}")


def check_restart_mid_transaction(tc: unittest.TestCase) -> None:
    db = tc.make_db()
    db.execute("CREATE TABLE t (a INTEGER)")
    entered = threading.Event()
    outcome: list[str] = []

    def holder() -> None:
        try:
            with db.transaction():
                db.execute("INSERT INTO t VALUES (1)")
                entered.set()  # the first row has LANDED on the writer
                time.sleep(2.0)  # the restart lands mid-transaction
                # The next routed call must fail LOUDLY: the transaction
                # is gone, and continuing outside one would be silent
                # de-transactionalization.
                try:
                    db.execute("INSERT INTO t VALUES (2)")
                except StorageError as exc:
                    outcome.append(str(exc))
                else:
                    outcome.append("NO ERROR — silently de-transactionalized")
        except BaseException as exc:  # noqa: BLE001 - outcome asserted
            outcome.append(f"UNEXPECTED {exc!r}")

    t = threading.Thread(target=holder, daemon=True)
    t.start()
    tc.assertTrue(entered.wait(10))
    time.sleep(0.3)
    kill_write_agents(tc, db)
    tc.assertTrue(db.restart_write_agents())
    t.join(timeout=10)
    tc.assertFalse(t.is_alive())
    tc.assertTrue(
        any("transaction was lost" in o for o in outcome),
        f"expected 'transaction was lost' in {outcome}")
    # The lost transaction's row never landed; a fresh transaction
    # works normally afterwards.
    tc.assertEqual(
        db.query("SELECT COUNT(*) c FROM t")[0]["c"], 0)
    with db.transaction():
        db.execute("INSERT INTO t VALUES (3)")
    tc.assertEqual(
        db.query("SELECT COUNT(*) c FROM t")[0]["c"], 1)
