"""Tests for the DB-agent collection inbox (BRIEF-inbox).

Agents drop messy writings with their identity; the agent arranges them
(schema-checked, mapped, owner-tagged) and writes them itself through
the writer actor. The drop returns at once — no agent waits for another's
write. A payload that cannot be arranged is dead-lettered with owner +
reason and reported, never dropped silently, never faked as written.

The arranging rung is profile-picked (agents/runtime_profile envelope):
a list drop on a workstation/pc fans the arranging out to subordinate
_arranger agents; on termux/vps/embedded (and for single drops) it runs
the light inline rung. Both rungs give the same rows, the same owners,
the same dead letters.
"""

from __future__ import annotations

import threading
import time
import unittest
from contextlib import suppress
from types import SimpleNamespace

from nomorals.agents.base import Budget
from nomorals.agents.db_agent import DbAgent, set_db_agent, stop_db_agent
from nomorals.agents.failures import clear_failures, recent_failures
from nomorals.storage.db import Database


def _db() -> Database:
    from nomorals.storage.migrations import MIGRATIONS
    from nomorals.storage.schema import MigrationRunner

    db = Database(":memory:")
    MigrationRunner(db).apply_all(MIGRATIONS)
    return db


def _audit_fields(**over: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "id": "ulid-test-1",
        "ts": 1700000000.0,
        "action": "vault.unlock",
        "capability": "credential-vault",
        "decision": "allow",
        "detail": {"via": "password"},
    }
    fields.update(over)
    return fields


def _agent(db: Database, profile: str = "termux",
           budget: Budget | None = None) -> DbAgent:
    kw: dict[str, object] = {"profile": profile}
    if budget is not None:
        kw["budget"] = budget
    return DbAgent(database=db, **kw)  # type: ignore[arg-type]


class InboxDropTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_failures()
        self.db = _db()
        self.agent = _agent(self.db, "termux")

    def tearDown(self) -> None:
        with suppress(Exception):  # noqa: BLE001 - teardown must not mask failures
            self.agent.close()
        stop_db_agent()

    def test_drop_messy_record_lands_clean_with_owner(self) -> None:
        """Extra keys dropped (but journaled), nested detail JSON-encoded,
        missing optional columns defaulted, actor filled from the owner."""
        receipt = self.agent.drop("vault", {
            "table": "audit_log",
            "fields": _audit_fields(
                bogus_key="not a column",
                detail={"via": "password", "nested": {"a": 1}},
            ),
        })
        self.assertIsInstance(receipt, str)
        self.assertTrue(self.agent.drain(timeout=5.0))
        rows = self.db.query(
            "SELECT id, actor, action, detail FROM audit_log WHERE id = ?",
            ("ulid-test-1",))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["actor"], "vault")
        self.assertEqual(rows[0]["action"], "vault.unlock")
        self.assertIn('"nested"', rows[0]["detail"])
        status = self.agent.receipt_status(receipt)
        self.assertEqual(status["status"], "accepted")
        journal = self.db.query(
            "SELECT owner, table_name, row_key, status, dropped"
            " FROM db_agent_inbox_journal WHERE receipt = ?", (receipt,))
        self.assertEqual(len(journal), 1)
        self.assertEqual(journal[0]["owner"], "vault")
        self.assertEqual(journal[0]["table_name"], "audit_log")
        self.assertEqual(journal[0]["row_key"], "ulid-test-1")
        self.assertIn("bogus_key", journal[0]["dropped"])

    def test_drop_returns_at_once_while_writer_busy(self) -> None:
        """The drop never waits behind a slow write already on the actor."""
        self.db.execute("CREATE TABLE slowpoke (x INTEGER)")
        # Warm the schema cache so the timed drop does no actor work.
        warm = self.agent.drop("vault", {
            "table": "audit_log", "fields": _audit_fields(id="ulid-warm")})
        self.assertTrue(self.agent.drain(timeout=5.0))
        self.assertEqual(
            self.agent.receipt_status(warm)["status"], "accepted")

        slow_done = threading.Event()

        def slow_write() -> None:
            try:
                self.db.execute(
                    "INSERT INTO slowpoke WITH RECURSIVE cnt(x) AS "
                    "(SELECT 1 UNION ALL SELECT x+1 FROM cnt WHERE x < 3000000)"
                    " SELECT x FROM cnt")
            finally:
                slow_done.set()

        thread = threading.Thread(target=slow_write, daemon=True)
        thread.start()
        time.sleep(0.2)  # let the slow write reach the actor
        started = time.perf_counter()
        receipt = self.agent.drop("vault", {
            "table": "audit_log",
            "fields": _audit_fields(id="ulid-fast")})
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 1.0, "drop waited behind the slow write")
        self.assertFalse(slow_done.is_set(),
                         "slow write finished before the drop returned")
        thread.join(timeout=30.0)
        self.assertTrue(self.agent.drain(timeout=5.0))
        rows = self.db.query(
            "SELECT id FROM audit_log WHERE id = ?", ("ulid-fast",))
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            self.agent.receipt_status(receipt)["status"], "accepted")

    def test_concurrent_drops_all_land_with_owners(self) -> None:
        """8 agents drop 5 messy writes each at once; every one lands
        clean with its owner attached, and no drop waited on another."""
        owners = [f"agent-{i}" for i in range(8)]
        worst: list[float] = []
        errors: list[str] = []

        def worker(owner: str) -> None:
            try:
                for n in range(5):
                    started = time.perf_counter()
                    self.agent.drop(owner, {
                        "table": "audit_log",
                        "fields": _audit_fields(
                            id=f"ulid-{owner}-{n}",
                            detail={"n": n, "messy": [1, 2]}),
                    })
                    worst.append(time.perf_counter() - started)
            except Exception as exc:  # noqa: BLE001 - collected, asserted below
                errors.append(f"{owner}: {exc}")

        threads = [threading.Thread(target=worker, args=(o,), daemon=True)
                   for o in owners]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30.0)
        self.assertEqual(errors, [])
        self.assertLess(max(worst), 1.0, "a drop waited on another's write")
        self.assertTrue(self.agent.drain(timeout=10.0))
        rows = self.db.query(
            "SELECT actor, COUNT(*) AS n FROM audit_log GROUP BY actor")
        got = {r["actor"]: r["n"] for r in rows}
        for owner in owners:
            self.assertEqual(got.get(owner), 5, f"{owner} lost writings")

    def test_missing_owner_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.agent.drop("", {"table": "audit_log",
                                 "fields": _audit_fields()})
        with self.assertRaises(ValueError):
            self.agent.drop(None, {"table": "audit_log",  # type: ignore[arg-type]
                                   "fields": _audit_fields()})


class InboxRungTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_failures()
        self.db = _db()

    def tearDown(self) -> None:
        stop_db_agent()

    def _batch(self, n: int = 6) -> list[dict[str, object]]:
        return [{"table": "audit_log",
                 "fields": _audit_fields(id=f"ulid-batch-{i}")}
                for i in range(n)]

    def test_workstation_batch_fans_out(self) -> None:
        agent = _agent(self.db, "workstation")
        try:
            receipts = agent.drop("vault", self._batch())
            self.assertEqual(len(receipts), 6)
            self.assertGreaterEqual(
                agent.inbox_stats["fanned_out_batches"], 1)
            self.assertTrue(agent.drain(timeout=10.0))
            rows = self.db.query(
                "SELECT COUNT(*) AS n FROM audit_log"
                " WHERE id LIKE 'ulid-batch-%'")
            self.assertEqual(rows[0]["n"], 6)
        finally:
            agent.close()

    def test_termux_batch_arranges_inline(self) -> None:
        agent = _agent(self.db, "termux")
        try:
            agent.drop("vault", self._batch())
            self.assertEqual(agent.inbox_stats["fanned_out_batches"], 0)
            self.assertTrue(agent.drain(timeout=10.0))
            rows = self.db.query(
                "SELECT COUNT(*) AS n FROM audit_log"
                " WHERE id LIKE 'ulid-batch-%'")
            self.assertEqual(rows[0]["n"], 6)
        finally:
            agent.close()

    def test_vps_batch_arranges_inline(self) -> None:
        """The 2GB EC2 detects as vps — it runs the light inline rung,
        never the fan-out."""
        agent = _agent(self.db, "vps")
        try:
            agent.drop("vault", self._batch())
            self.assertEqual(agent.inbox_stats["fanned_out_batches"], 0)
            self.assertTrue(agent.drain(timeout=10.0))
            rows = self.db.query(
                "SELECT COUNT(*) AS n FROM audit_log"
                " WHERE id LIKE 'ulid-batch-%'")
            self.assertEqual(rows[0]["n"], 6)
        finally:
            agent.close()

    def test_fanned_out_batch_dead_letter_keeps_others(self) -> None:
        """One bad item in a fanned-out batch is dead-lettered with its
        owner + reason; the good items still land."""
        agent = _agent(self.db, "workstation")
        try:
            batch = self._batch(4)
            batch.append({"table": "no_such_table",
                          "fields": {"id": "ulid-bad"}})
            receipts = agent.drop("vault", batch)
            self.assertEqual(len(receipts), 5)
            self.assertTrue(agent.drain(timeout=10.0))
            rows = self.db.query(
                "SELECT COUNT(*) AS n FROM audit_log"
                " WHERE id LIKE 'ulid-batch-%'")
            self.assertEqual(rows[0]["n"], 4)
            dead = [d for d in agent.dead_letters
                    if d["table"] == "no_such_table"]
            self.assertEqual(len(dead), 1)
            self.assertEqual(dead[0]["owner"], "vault")
            self.assertIn("no_such_table", dead[0]["reason"])
        finally:
            agent.close()

    def test_budget_exhaustion_falls_back_inline(self) -> None:
        """When the agent cannot spawn arrangers (child budget spent),
        the batch arranges inline with identical results — capability
        adapts, never deleted."""
        agent = _agent(self.db, "workstation",
                       budget=Budget(children=1))
        try:
            agent.drop("vault", self._batch(4))
            self.assertGreaterEqual(
                agent.inbox_stats["fallback_inline"], 1)
            self.assertTrue(agent.drain(timeout=10.0))
            rows = self.db.query(
                "SELECT COUNT(*) AS n FROM audit_log"
                " WHERE id LIKE 'ulid-batch-%'")
            self.assertEqual(rows[0]["n"], 4)
        finally:
            agent.close()


class InboxDeadLetterTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_failures()
        self.db = _db()
        self.agent = _agent(self.db, "termux")

    def tearDown(self) -> None:
        with suppress(Exception):  # noqa: BLE001 - teardown must not mask failures
            self.agent.close()
        stop_db_agent()

    def test_unknown_table_dead_lettered_and_reported(self) -> None:
        receipt = self.agent.drop("vault", {
            "table": "no_such_table", "fields": {"id": "x"}})
        self.assertEqual(
            self.agent.receipt_status(receipt)["status"], "dead")
        dead = [d for d in self.agent.dead_letters
                if d["receipt"] == receipt]
        self.assertEqual(len(dead), 1)
        self.assertEqual(dead[0]["owner"], "vault")
        self.assertIn("no_such_table", dead[0]["reason"])
        reported = [f for f in recent_failures()
                    if f.site == "db_agent.inbox.dead_letter"]
        self.assertTrue(reported, "dead letter never reported back")
        self.assertIn("vault", reported[-1].message)
        journal = self.db.query(
            "SELECT status, reason FROM db_agent_inbox_journal"
            " WHERE receipt = ?", (receipt,))
        self.assertEqual(len(journal), 1)
        self.assertEqual(journal[0]["status"], "dead")
        # Never faked as written: no row anywhere for it.
        self.assertEqual(
            self.db.query(
                "SELECT COUNT(*) AS n FROM db_agent_inbox_journal"
                " WHERE receipt = ? AND status = 'accepted'",
                (receipt,))[0]["n"], 0)

    def test_missing_required_column_dead_lettered(self) -> None:
        fields = _audit_fields()
        del fields["action"]  # NOT NULL, no default
        receipt = self.agent.drop("vault", {
            "table": "audit_log", "fields": fields})
        self.assertEqual(
            self.agent.receipt_status(receipt)["status"], "dead")
        dead = [d for d in self.agent.dead_letters
                if d["receipt"] == receipt]
        self.assertEqual(len(dead), 1)
        self.assertIn("action", dead[0]["reason"])
        rows = self.db.query(
            "SELECT COUNT(*) AS n FROM audit_log WHERE id = ?",
            ("ulid-test-1",))
        self.assertEqual(rows[0]["n"], 0)

    def test_raw_sql_drop_lands_and_select_is_dead(self) -> None:
        receipt = self.agent.drop("vault", (
            "INSERT INTO audit_log (id, ts, actor, action) "
            "VALUES (?, ?, ?, ?)",
            ("ulid-raw-1", 1700000000.0, "vault", "vault.unlock")))
        self.assertTrue(self.agent.drain(timeout=5.0))
        self.assertEqual(
            self.agent.receipt_status(receipt)["status"], "accepted")
        rows = self.db.query(
            "SELECT actor FROM audit_log WHERE id = ?", ("ulid-raw-1",))
        self.assertEqual(len(rows), 1)
        bad = self.agent.drop(
            "vault", ("SELECT * FROM audit_log", ()))
        self.assertEqual(
            self.agent.receipt_status(bad)["status"], "dead")
        dead = [d for d in self.agent.dead_letters
                if d["receipt"] == bad]
        self.assertEqual(len(dead), 1)
        self.assertIn("not a write", dead[0]["reason"].lower())


class InboxMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_failures()
        self.db = _db()

    def tearDown(self) -> None:
        stop_db_agent()

    def test_vault_audit_uses_inbox_when_injected(self) -> None:
        from nomorals.accounts.vault import CredentialVault

        agent = _agent(self.db, "termux")
        try:
            vault = CredentialVault(
                self.db, master_passphrase="test-pass", inbox=agent)
            vault._audit_unlock("tester", via="password", ok=True)
            self.assertTrue(agent.drain(timeout=5.0))
            rows = self.db.query(
                "SELECT actor, action, decision FROM audit_log"
                " WHERE action = 'vault.unlock'")
            self.assertEqual(len(rows), 1)
            # The row's actor stays the event subject ("tester" unlocked);
            # the inbox must not overwrite it — the writing owner ("vault")
            # is what the journal records.
            self.assertEqual(rows[0]["actor"], "tester")
            self.assertEqual(rows[0]["decision"], "allow")
            journal = self.db.query(
                "SELECT owner FROM db_agent_inbox_journal"
                " WHERE table_name = 'audit_log' AND status = 'accepted'")
            self.assertTrue(any(j["owner"] == "vault" for j in journal))
        finally:
            agent.close()

    def test_vault_audit_falls_back_without_inbox(self) -> None:
        from nomorals.accounts.vault import CredentialVault

        vault = CredentialVault(self.db, master_passphrase="test-pass")
        vault._audit_unlock("tester", via="password", ok=True)
        rows = self.db.query(
            "SELECT actor, action FROM audit_log WHERE action = 'vault.unlock'")
        self.assertEqual(len(rows), 1)

    def test_power_audit_uses_inbox_when_agent_published(self) -> None:
        from nomorals.agents.power import PowerMode

        agent = _agent(self.db, "termux")
        set_db_agent(agent)
        try:
            pm = PowerMode(SimpleNamespace(db=self.db))
            pm._audit("power.unlock", {"via": "test"})
            self.assertTrue(agent.drain(timeout=5.0))
            rows = self.db.query(
                "SELECT actor, action FROM audit_log"
                " WHERE action = 'power.unlock'")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["actor"], "power-mode")
        finally:
            stop_db_agent()
            agent.close()

    def test_power_audit_falls_back_without_agent(self) -> None:
        from nomorals.agents.power import PowerMode

        pm = PowerMode(SimpleNamespace(db=self.db))
        pm._audit("power.unlock", {"via": "test"})
        rows = self.db.query(
            "SELECT actor, action FROM audit_log"
            " WHERE action = 'power.unlock'")
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
