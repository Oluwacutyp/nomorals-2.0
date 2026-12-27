"""Plain-word learned-store recovery (PR109 successor).

Real filesystem proof in a scratch dir: read-only diagnose,
verified snapshot, quarantine-then-restore recovery, drift
and approval gates. Local filesystem evidence only — not a
production host claim.
"""
import hashlib
import json
import os
import stat
import tempfile
import unittest
from unittest import mock

from nomorals.tools.plain_word import (
    diagnose_learned_store, learned_store_fingerprint,
    load_learned_store, persist_learned_store, plain_word,
    recover_learned_store, snapshot_learned_store,
    verify_learned_recovery_receipt,
    verify_learned_snapshot_receipt)
from tests.test_plain_word_learned_audit import WORDS, entry


class LearnedRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="learned-recovery-")
        self.path = os.path.join(self.dir, "learned.json")
        self.backup = os.path.join(self.dir, "backup.json")
        self.store = [entry()]
        self.fp = learned_store_fingerprint(self.store)

    def persist(self, store=None, path=None):
        store = self.store if store is None else store
        out = persist_learned_store(
            store, path or self.path, authorize=True,
            dry_run=False,
            approval={"approved": True, "approver": "host-brain",
                      "store_fingerprint":
                          learned_store_fingerprint(store)})
        self.assertEqual(out["status"], "persisted", out)
        return out

    def approval(self, fp=None, **extra):
        approval = {"approved": True, "approver": "host-brain",
                    "source_fingerprint": fp or self.fp}
        approval.update(extra)
        return approval

    def snapshot(self, **kw):
        kw.setdefault("authorize", True)
        kw.setdefault("dry_run", False)
        return snapshot_learned_store(
            self.path, self.backup, **kw)

    def recover(self, **kw):
        kw.setdefault("backup_path", self.backup)
        kw.setdefault("authorize", True)
        kw.setdefault("approval", self.approval())
        kw.setdefault("dry_run", False)
        return recover_learned_store(self.path, **kw)

    def kinds(self, out):
        return {b["kind"] for b in out["blockers"]}

    def read(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def write(self, path, data):
        with open(path, "wb") as fh:
            fh.write(data)

    def test_diagnose_ok_and_missing_writes_nothing(self):
        out = diagnose_learned_store(self.path)
        self.assertEqual(out["state"], "missing")
        self.assertFalse(out["writes_performed"])
        self.assertEqual(os.listdir(self.dir), [])
        self.persist()
        before = sorted(os.listdir(self.dir))
        out = diagnose_learned_store(self.path)
        self.assertEqual(out["state"], "ok", out)
        self.assertTrue(out["ok"])
        self.assertEqual(out["fingerprint"], self.fp)
        self.assertEqual(out["entry_count"], 1)
        self.assertEqual(out["mode"], "0600")
        self.assertGreater(out["size_bytes"], 0)
        self.assertEqual(out["lockfile_state"],
                         "present_regular")
        self.assertIn("lockfile_present_regular",
                      out["findings"])
        self.assertNotIn(self.path, json.dumps(out))
        self.assertNotIn("learned-1", json.dumps(out))
        self.assertEqual(sorted(os.listdir(self.dir)), before)

    def test_diagnose_corrupt_tampered_symlink_not_regular(self):
        self.write(self.path, b'{"schema": torn')
        out = diagnose_learned_store(self.path)
        self.assertEqual(out["state"], "corrupt")
        self.assertEqual(
            out["content_hash"],
            hashlib.sha256(b'{"schema": torn').hexdigest())
        os.unlink(self.path)
        self.persist()
        envelope = json.loads(self.read(self.path))
        envelope["entries"][0]["successes"] = 999
        self.write(self.path, json.dumps(envelope).encode())
        out = diagnose_learned_store(self.path)
        self.assertEqual(out["state"], "tampered")
        self.assertIsNone(out["fingerprint"])
        os.unlink(self.path)
        target = os.path.join(self.dir, "elsewhere.json")
        self.write(target, b"{}")
        os.symlink(target, self.path)
        out = diagnose_learned_store(self.path)
        self.assertEqual(out["state"], "symlink_refused")
        os.unlink(self.path)
        os.mkdir(self.path)
        out = diagnose_learned_store(self.path)
        self.assertEqual(out["state"], "not_regular")

    def test_diagnose_unreadable_and_orphan_tmp_named(self):
        self.persist()
        self.write(os.path.join(
            self.dir, ".learned.json.tmp-1-deadbeef"),
            b"partial")
        out = diagnose_learned_store(self.path)
        self.assertEqual(out["state"], "ok")
        self.assertEqual(out["orphan_tmp_count"], 1)
        self.assertIn("orphan_tmp_present_never_promoted",
                      out["findings"])
        self.assertNotIn("deadbeef", json.dumps(out))
        real_open = os.open

        def guarded(name, flags, *args, **kw):
            if name == "learned.json":
                raise PermissionError("denied")
            return real_open(name, flags, *args, **kw)

        with mock.patch("nomorals.tools.plain_word.os.open",
                        side_effect=guarded):
            out = diagnose_learned_store(self.path)
        self.assertEqual(out["state"], "unreadable")

    def test_snapshot_dry_run_writes_nothing(self):
        self.persist()
        before = sorted(os.listdir(self.dir))
        out = self.snapshot(dry_run=True)
        self.assertEqual(out["status"], "dry_run_ready")
        self.assertFalse(out["snapshot_written"])
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        out = snapshot_learned_store(
            self.path, self.backup, authorize=True)
        self.assertEqual(out["status"], "dry_run_ready")
        self.assertEqual(sorted(os.listdir(self.dir)), before)

    def test_snapshot_round_trip_idempotent_verify(self):
        self.persist()
        out = self.snapshot()
        self.assertEqual(out["status"], "snapshot_created", out)
        self.assertEqual(out["fingerprint"], self.fp)
        self.assertEqual(
            stat.S_IMODE(os.stat(self.backup).st_mode), 0o600)
        self.assertEqual(self.read(self.backup),
                         self.read(self.path))
        self.assertNotIn(self.path, json.dumps(out))
        self.assertNotIn("learned-1", json.dumps(out))
        verdict = verify_learned_snapshot_receipt(
            out, path=self.path, backup_path=self.backup)
        self.assertTrue(verdict["ok"], verdict)
        again = self.snapshot()
        self.assertEqual(again["status"], "already_snapshot")
        self.assertEqual(load_learned_store(self.backup)
                         ["fingerprint"], self.fp)

    def test_snapshot_refuses_differing_corrupt_symlink_gates(self):
        self.persist()
        other = [entry(successes=7)]
        self.persist(other, path=self.backup)
        before = self.read(self.backup)
        out = self.snapshot()
        self.assertEqual(out["status"], "blocked")
        self.assertIn("backup_exists_differing", self.kinds(out))
        self.assertEqual(self.read(self.backup), before)
        os.unlink(self.backup)
        self.write(self.backup, b"torn")
        out = self.snapshot()
        self.assertIn("backup_exists_corrupt", self.kinds(out))
        self.assertEqual(self.read(self.backup), b"torn")
        os.unlink(self.backup)
        os.symlink(self.path, self.backup)
        out = self.snapshot()
        self.assertIn("backup_exists_symlink_refused",
                      self.kinds(out))
        out = self.snapshot(authorize="true")
        self.assertIn("not_authorized", self.kinds(out))
        out = snapshot_learned_store(
            self.path, self.path, authorize=True, dry_run=False)
        self.assertIn("snapshot_same_path", self.kinds(out))
        # Corrupt source never snapshots.
        os.unlink(self.backup)
        self.write(self.path, b"torn")
        out = self.snapshot()
        self.assertIn("source_not_ok_corrupt", self.kinds(out))
        self.assertFalse(os.path.exists(self.backup))

    def test_recover_corrupt_quarantines_then_restores(self):
        self.persist()
        self.assertEqual(self.snapshot()["status"],
                         "snapshot_created")
        corrupt = b'{"schema": torn-bytes'
        self.write(self.path, corrupt)
        out = self.recover()
        self.assertEqual(out["status"], "recovered", out)
        self.assertEqual(out["before_state"], "corrupt")
        self.assertEqual(
            out["quarantine_content_hash"],
            hashlib.sha256(corrupt).hexdigest())
        self.assertEqual(out["quarantine_state"], "quarantined")
        quarantine = os.path.join(
            self.dir, "learned.json.quarantine-"
            + hashlib.sha256(corrupt).hexdigest())
        self.assertEqual(self.read(quarantine), corrupt)
        self.assertEqual(load_learned_store(self.path)
                         ["fingerprint"], self.fp)
        self.assertNotIn(self.path, json.dumps(out))
        self.assertNotIn("learned-1", json.dumps(out))
        verdict = verify_learned_recovery_receipt(
            out, path=self.path)
        self.assertTrue(verdict["ok"], verdict)
        diag = diagnose_learned_store(self.path)
        self.assertEqual(diag["quarantine_count"], 1)

    def test_recover_missing_and_from_caller_store(self):
        self.persist()
        self.snapshot()
        os.unlink(self.path)
        out = self.recover()
        self.assertEqual(out["status"], "recovered")
        self.assertEqual(out["before_state"], "missing")
        self.assertIsNone(out["quarantine_content_hash"])
        os.unlink(self.path)
        out = recover_learned_store(
            self.path, store=self.store, authorize=True,
            approval=self.approval(), dry_run=False)
        self.assertEqual(out["status"], "recovered", out)
        self.assertEqual(out["source_kind"], "store")
        self.assertIsNone(out["source_path_hash"])
        again = recover_learned_store(
            self.path, store=self.store, authorize=True,
            approval=self.approval(), dry_run=False)
        self.assertEqual(again["status"], "already_recovered")

    def test_recover_drift_refusal_and_bound_current(self):
        self.persist()
        self.snapshot()
        drifted = [entry(successes=7)]
        drift_fp = learned_store_fingerprint(drifted)
        os.unlink(self.path)
        self.persist(drifted)
        out = self.recover()
        self.assertEqual(out["status"], "blocked")
        self.assertIn("target_drifted_approval_stale",
                      self.kinds(out))
        self.assertEqual(load_learned_store(self.path)
                         ["fingerprint"], drift_fp)
        out = self.recover(approval=self.approval(
            current_fingerprint=drift_fp))
        self.assertEqual(out["status"], "recovered", out)
        self.assertEqual(out["before_state"], "ok")
        self.assertEqual(out["before_fingerprint"], drift_fp)
        quarantines = [n for n in os.listdir(self.dir)
                       if ".quarantine-" in n]
        self.assertEqual(len(quarantines), 1)
        self.assertEqual(
            load_learned_store(os.path.join(
                self.dir, quarantines[0]))["fingerprint"],
            drift_fp)
        self.assertEqual(load_learned_store(self.path)
                         ["fingerprint"], self.fp)

    def test_recover_gates_and_dry_run_writes_nothing(self):
        self.persist()
        self.snapshot()
        corrupt = b"torn"
        self.write(self.path, corrupt)
        before = sorted(os.listdir(self.dir))
        out = self.recover(dry_run=True)
        self.assertEqual(out["status"], "dry_run_ready")
        self.assertEqual(out["before_state"], "corrupt")
        self.assertEqual(out["quarantine_state"],
                         "would_quarantine")
        self.assertEqual(self.read(self.path), corrupt)
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        out = self.recover(authorize=False)
        self.assertIn("not_authorized", self.kinds(out))
        out = self.recover(approval=self.approval(fp="0" * 64))
        self.assertIn("approval_source_mismatch",
                      self.kinds(out))
        bad = self.approval()
        bad["approver"] = "  "
        out = self.recover(approval=bad)
        self.assertIn("approver_invalid", self.kinds(out))
        out = recover_learned_store(
            self.path, backup_path=self.backup,
            store=self.store, authorize=True,
            approval=self.approval(), dry_run=False)
        self.assertIn("source_ambiguous_or_absent",
                      self.kinds(out))
        out = recover_learned_store(
            self.path, authorize=True,
            approval=self.approval(), dry_run=False)
        self.assertIn("source_ambiguous_or_absent",
                      self.kinds(out))
        self.assertEqual(self.read(self.path), corrupt)
        # Tool surface gains no recovery/path action.
        out = plain_word(action="learned_recovery", text=WORDS)
        self.assertFalse(out["ok"])

    def test_recover_symlink_target_and_backup_refused(self):
        self.persist()
        self.snapshot()
        target = os.path.join(self.dir, "elsewhere.json")
        self.write(target, b"{}")
        os.unlink(self.path)
        os.symlink(target, self.path)
        out = self.recover()
        self.assertIn("target_symlink_refused", self.kinds(out))
        self.assertEqual(self.read(target).decode(), "{}")
        self.assertTrue(os.path.islink(self.path))
        os.unlink(self.path)
        self.write(self.path, b"torn")
        os.unlink(self.backup)
        os.symlink(target, self.backup)
        out = self.recover()
        self.assertIn("backup_not_ok_symlink_refused",
                      self.kinds(out))
        self.assertEqual(self.read(self.path), b"torn")

    def test_quarantine_target_differing_refuses_identical_ok(self):
        self.persist()
        self.snapshot()
        corrupt = b"torn-again"
        self.write(self.path, corrupt)
        quarantine = os.path.join(
            self.dir, "learned.json.quarantine-"
            + hashlib.sha256(corrupt).hexdigest())
        self.write(quarantine, b"different-bytes")
        out = self.recover()
        self.assertEqual(out["status"], "blocked")
        self.assertIn("quarantine_target_exists_differing",
                      self.kinds(out))
        self.assertEqual(self.read(self.path), corrupt)
        self.assertEqual(self.read(quarantine),
                         b"different-bytes")
        self.write(quarantine, corrupt)
        out = self.recover()
        self.assertEqual(out["status"], "recovered", out)
        self.assertEqual(out["quarantine_state"],
                         "already_quarantined_identical")
        self.assertEqual(self.read(quarantine), corrupt)
        self.assertEqual(load_learned_store(self.path)
                         ["fingerprint"], self.fp)

    def test_orphan_tmp_named_never_promoted_in_recovery(self):
        self.persist()
        self.snapshot()
        os.unlink(self.path)
        orphan = os.path.join(
            self.dir, ".learned.json.tmp-9-cafef00d")
        self.write(orphan, b"partial-never-promoted")
        out = self.recover(dry_run=True)
        self.assertEqual(out["status"], "dry_run_ready")
        self.assertEqual(out["orphan_tmp_count"], 1)
        self.assertIn("orphan_tmp_present_never_promoted",
                      self.kinds(out))
        self.assertFalse(os.path.exists(self.path))
        out = self.recover()
        self.assertEqual(out["status"], "recovered")
        self.assertEqual(out["orphan_tmp_count"], 1)
        self.assertEqual(self.read(orphan),
                         b"partial-never-promoted")
        self.assertEqual(load_learned_store(self.path)
                         ["fingerprint"], self.fp)
        verdict = verify_learned_recovery_receipt(
            out, path=self.path)
        self.assertTrue(verdict["ok"], verdict)

    def test_receipt_tamper_named(self):
        self.persist()
        snap = self.snapshot()
        forged = dict(snap, fingerprint="0" * 64)
        self.assertFalse(verify_learned_snapshot_receipt(
            forged, backup_path=self.backup)["ok"])
        forged = dict(snap, executed=True)
        self.assertIn("forged_authority_claim",
                      verify_learned_snapshot_receipt(forged)
                      ["findings"])
        self.write(self.path, b"torn")
        out = self.recover()
        self.assertEqual(out["status"], "recovered")
        forged = dict(out, approver="someone-else")
        self.assertIn("recovery_id_mismatch",
                      verify_learned_recovery_receipt(forged)
                      ["findings"])
        forged = dict(out, quarantine_content_hash=None)
        findings = verify_learned_recovery_receipt(
            forged)["findings"]
        self.assertIn("quarantine_not_bound", findings)
        forged = dict(out, status="blocked")
        self.assertIn("recovered_flag_inconsistent",
                      verify_learned_recovery_receipt(forged)
                      ["findings"])
        other = os.path.join(self.dir, "other.json")
        self.assertIn("path_hash_mismatch",
                      verify_learned_recovery_receipt(
                          out, path=other)["findings"])


if __name__ == "__main__":
    unittest.main()
