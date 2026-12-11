"""Hash-chained journal/audit rows (halo-record port).

The chain mechanism is the bughunter evidence-pack digest
(:mod:`nomorals.security.evidence`), ported to the general records:
``tool_calls`` (every tool invocation, single writer in
``ToolRegistry._audit``) and ``audit_log`` (security decisions, written
through the DB-agent inbox with a direct-execute fallback).

Each row commits to the previous row's hash; ``verify_table`` re-derives
the chain and names the first broken row. Rows written before the chain
existed (empty prev/hash) are counted as an unchained prefix, never
faked as verified.
"""
from __future__ import annotations

import threading
import unittest
from contextlib import suppress
from types import SimpleNamespace

from nomorals.agents.db_agent import DbAgent, stop_db_agent
from nomorals.security.evidence import EvidenceChain, Finding
from nomorals.storage.db import Database
from nomorals.storage.hashchain import (
    CHAINED_TABLES,
    GENESIS,
    append_chained,
    chain_digest,
    verify_rows,
    verify_table,
)
from nomorals.storage.migrations import MIGRATIONS
from nomorals.storage.schema import MigrationRunner
from nomorals.tools.registry import ToolRegistry


def _db() -> Database:
    db = Database(":memory:")
    MigrationRunner(db).apply_all(MIGRATIONS)
    return db


def _tool_fields(n: int) -> dict[str, object]:
    return {
        "id": f"call-{n}",
        "actor": "test",
        "tool": "echo",
        "capability": "",
        "decision": "allow",
        "args_digest": "aabbcc",
        "status": "ok",
        "duration_ms": 1.0,
        "error": "",
        "created_at": 1700000000.0 + n,
    }


def _audit_fields(n: int) -> dict[str, object]:
    return {
        "id": f"audit-{n}",
        "ts": 1700000000.0 + n,
        "actor": "test",
        "action": "vault.unlock",
        "capability": "credential-vault",
        "decision": "allow",
        "detail": "{}",
    }


class ChainDigestTests(unittest.TestCase):
    def test_digest_is_stable_and_prev_sensitive(self) -> None:
        row = {"id": "x", "tool": "echo", "status": "ok"}
        self.assertEqual(chain_digest(row, GENESIS),
                         chain_digest(row, GENESIS))
        self.assertNotEqual(chain_digest(row, GENESIS),
                            chain_digest(row, "f" * 64))
        changed = dict(row, status="error")
        self.assertNotEqual(chain_digest(row, GENESIS),
                            chain_digest(changed, GENESIS))

    def test_chained_tables_are_the_two_audit_records(self) -> None:
        self.assertEqual(tuple(sorted(CHAINED_TABLES)),
                         ("audit_log", "tool_calls"))


class AppendChainedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _db()

    def tearDown(self) -> None:
        self.db.close()

    def test_links_rows_head_to_tail(self) -> None:
        prev = GENESIS
        for n in range(3):
            stored = append_chained(self.db, "tool_calls", _tool_fields(n))
            self.assertEqual(stored["prev"], prev)
            self.assertEqual(stored["hash"],
                             chain_digest({k: v for k, v in stored.items()
                                          if k != "hash"}, prev))
            prev = stored["hash"]
        out = verify_table(self.db, "tool_calls")
        self.assertEqual(out["state"], "intact")
        self.assertEqual(out["records"], 3)
        self.assertEqual(out["chained"], 3)
        self.assertEqual(out["unchained"], 0)
        self.assertEqual(out["head"], prev)

    def test_verify_names_tampered_row(self) -> None:
        for n in range(3):
            append_chained(self.db, "tool_calls", _tool_fields(n))
        self.db.execute(
            "UPDATE tool_calls SET status = 'denied' WHERE id = 'call-1'")
        out = verify_table(self.db, "tool_calls")
        self.assertEqual(out["state"], "broken")
        self.assertEqual(out["broken_at"], 2)
        self.assertIn("hash mismatch", out["why"])

    def test_verify_names_deleted_row(self) -> None:
        for n in range(3):
            append_chained(self.db, "tool_calls", _tool_fields(n))
        self.db.execute("DELETE FROM tool_calls WHERE id = 'call-1'")
        out = verify_table(self.db, "tool_calls")
        self.assertEqual(out["state"], "broken")
        self.assertEqual(out["broken_at"], 2)
        self.assertIn("prev", out["why"])

    def test_legacy_prefix_is_counted_not_faked(self) -> None:
        for n in range(2):
            self.db.insert("tool_calls", _tool_fields(n))
        for n in range(2, 5):
            append_chained(self.db, "tool_calls", _tool_fields(n))
        out = verify_table(self.db, "tool_calls")
        self.assertEqual(out["state"], "intact")
        self.assertEqual(out["records"], 5)
        self.assertEqual(out["unchained"], 2)
        self.assertEqual(out["unchained_prefix"], 2)
        self.assertEqual(out["chained"], 3)

    def test_unmigrated_table_degrades_to_plain_insert(self) -> None:
        raw = Database(":memory:")
        try:
            raw.execute(
                "CREATE TABLE tool_calls (id TEXT PRIMARY KEY, actor TEXT,"
                " tool TEXT, capability TEXT, decision TEXT, args_digest"
                " TEXT, status TEXT, duration_ms REAL, error TEXT,"
                " created_at REAL)")
            stored = append_chained(raw, "tool_calls", _tool_fields(0))
            self.assertNotIn("hash", stored)
            self.assertNotIn("prev", stored)
            rows = raw.query("SELECT * FROM tool_calls")
            self.assertEqual(len(rows), 1)
            out = verify_table(raw, "tool_calls")
            self.assertEqual(out["state"], "intact")
            self.assertEqual(out["chained"], 0)
            self.assertEqual(out["unchained"], 1)
        finally:
            raw.close()

    def test_concurrent_appends_do_not_fork(self) -> None:
        errors: list[BaseException] = []

        def worker(base: int) -> None:
            try:
                for n in range(base, base + 20):
                    append_chained(self.db, "tool_calls", _tool_fields(n))
            except BaseException as exc:  # noqa: BLE001 - collected, asserted below
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(t * 100,))
                   for t in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        out = verify_table(self.db, "tool_calls")
        self.assertEqual(out["state"], "intact")
        self.assertEqual(out["records"], 120)
        self.assertEqual(out["chained"], 120)

    def test_verify_rows_is_table_agnostic(self) -> None:
        rows = [
            {"id": "a", "prev": GENESIS, "hash": ""},
            {"id": "b", "prev": "", "hash": ""},
        ]
        rows[0]["hash"] = chain_digest(
            {k: v for k, v in rows[0].items() if k != "hash"}, GENESIS)
        out = verify_rows(rows)
        self.assertEqual(out["state"], "intact")
        self.assertEqual(out["chained"], 1)


class RegistryAuditChainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _db()
        self.reg = ToolRegistry(SimpleNamespace(db=self.db), enforce=False)

        # Registry contract (CR-7): empty capability is rejected; a
        # genuinely public read-only tool declares capability="none".
        @self.reg.register("chain_echo", description="echo for chain test",
                           capability="none",
                           annotations={"read_only": True})
        def _echo(text: str = "") -> dict[str, str]:
            return {"echo": text}

    def tearDown(self) -> None:
        self.db.close()

    def test_real_tool_calls_chain(self) -> None:
        self.reg.call("chain_echo", text="one")
        self.reg.call("chain_echo", text="two")
        rows = self.db.query(
            "SELECT * FROM tool_calls ORDER BY rowid")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["prev"], GENESIS)
        self.assertEqual(rows[1]["prev"], rows[0]["hash"])
        out = verify_table(self.db, "tool_calls")
        self.assertEqual(out["state"], "intact")
        self.assertEqual(out["chained"], 2)


class AuditLogChainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _db()
        self.agent = DbAgent(database=self.db, profile="termux")

    def tearDown(self) -> None:
        with suppress(Exception):  # noqa: BLE001 - teardown must not mask failures
            self.agent.close()
        stop_db_agent()
        self.db.close()

    def test_inbox_drop_chains_audit_log(self) -> None:
        for n in range(3):
            self.agent.drop("vault", {"table": "audit_log",
                                      "fields": _audit_fields(n)},
                            db=self.db)
        # The drops are fire-and-forget: drain before asserting they
        # landed. (On the old FIFO actor the read queued behind the
        # writes and saw them without a drain; the agents' space
        # claims by availability, so a read can overtake a pending
        # chained write — drain() is the contract for visibility.)
        self.assertTrue(self.agent.drain(timeout=5.0))
        rows = self.db.query("SELECT * FROM audit_log ORDER BY rowid")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["prev"], GENESIS)
        self.assertEqual(rows[1]["prev"], rows[0]["hash"])
        self.assertEqual(rows[2]["prev"], rows[1]["hash"])
        out = verify_table(self.db, "audit_log")
        self.assertEqual(out["state"], "intact")
        self.assertEqual(out["chained"], 3)

    def test_direct_append_chains_audit_log(self) -> None:
        for n in range(2):
            append_chained(self.db, "audit_log", _audit_fields(n))
        out = verify_table(self.db, "audit_log")
        self.assertEqual(out["state"], "intact")
        self.assertEqual(out["chained"], 2)


class AuditVerifyToolTests(unittest.TestCase):
    """The verify verb on the real audit surface (tools/security.py)."""

    def setUp(self) -> None:
        self.db = _db()
        self.reg = ToolRegistry(SimpleNamespace(db=self.db), enforce=False)
        from nomorals.tools.security import register as register_security

        register_security(self.reg)

    def tearDown(self) -> None:
        self.db.close()

    def test_audit_verify_registered_and_reports(self) -> None:
        out = self.reg.call("audit_verify", table="tool_calls")
        self.assertTrue(out.ok)
        result = out.value
        self.assertEqual(result["state"], "intact")
        self.assertEqual(result["records"], 0)
        # Calling the tool audits the call itself: one chained row now.
        out = self.reg.call("audit_verify", table="tool_calls")
        self.assertTrue(out.ok)
        self.assertEqual(out.value["records"], 1)
        self.assertEqual(out.value["chained"], 1)

    def test_audit_verify_rejects_unknown_table(self) -> None:
        out = self.reg.call("audit_verify", table="kv_store")
        self.assertTrue(out.ok)
        self.assertFalse(out.value["ok"])
        self.assertIn("unknown chained table", out.value["error"])


class EvidencePackUnchangedTests(unittest.TestCase):
    def test_evidence_chain_still_verifies(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            chain = EvidenceChain(tmp, "chain-test")
            chain.add(Finding(module="m", target="t", verdict="ok",
                              request={}, response={}, detail={}))
            chain.add(Finding(module="m", target="t", verdict="ok",
                              request={}, response={}, detail={}))
            out = chain.verify()
            self.assertEqual(out["state"], "intact")
            self.assertEqual(out["records"], 2)


if __name__ == "__main__":
    unittest.main()
