"""Plain-word learned recovery audit (PR117 successor).

Real filesystem proof in a scratch dir: read-only audit over
diagnose/snapshot/recover receipts plus store, quarantine
and backup siblings. Local filesystem evidence only — not a
production host claim.
"""
import copy
import hashlib
import json
import os
import tempfile
import time
import unittest

from nomorals.tools.plain_word import (
    audit_learned_recovery, diagnose_learned_store,
    learned_store_fingerprint, persist_learned_store,
    plain_word, recover_learned_store,
    render_learned_recovery_audit_digest,
    snapshot_learned_store,
    verify_learned_recovery_audit_receipt)
from tests.test_plain_word_learned_audit import entry


class LearnedRecoveryAuditTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="learned-audit-")
        self.path = os.path.join(self.dir, "learned.json")
        self.backup = os.path.join(self.dir, "backup.json")
        self.store = [entry()]
        self.fp = learned_store_fingerprint(self.store)

    def persist(self, store=None, path=None):
        store = self.store if store is None else store
        out = persist_learned_store(
            store, path or self.path, authorize=True,
            dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "store_fingerprint":
                          learned_store_fingerprint(store)})
        self.assertEqual(out["status"], "persisted", out)
        return out

    def snapshot(self):
        out = snapshot_learned_store(
            self.path, self.backup, authorize=True,
            dry_run=False)
        self.assertEqual(out["status"], "snapshot_created",
                         out)
        return out

    def recover(self, backup=None, fp=None):
        out = recover_learned_store(
            self.path, backup_path=backup or self.backup,
            authorize=True, dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "source_fingerprint": fp or self.fp})
        self.assertEqual(out["status"], "recovered", out)
        return out

    def chain(self):
        """persist -> snapshot -> diagnose ok -> corrupt ->
        recover; returns the three chain receipts."""
        self.persist()
        snap = self.snapshot()
        diag = diagnose_learned_store(self.path)
        self.assertEqual(diag["state"], "ok")
        self.write(self.path, b'{"schema": torn')
        rec = self.recover()
        return diag, snap, rec

    def audit(self, **kw):
        kw.setdefault("backup_path", self.backup)
        kw.setdefault("max_backup_age_seconds", 86400)
        return audit_learned_recovery(self.path, **kw)

    def kinds(self, out):
        return {f["kind"] for f in out["findings"]}

    def severities(self, out):
        return {f["kind"]: f["severity"]
                for f in out["findings"]}

    def read(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def write(self, path, data):
        with open(path, "wb") as fh:
            fh.write(data)

    def listing(self):
        return {name: self.read(os.path.join(self.dir, name))
                for name in sorted(os.listdir(self.dir))
                if os.path.isfile(os.path.join(self.dir, name))
                and not os.path.islink(
                    os.path.join(self.dir, name))}

    def quarantine_path(self):
        names = [n for n in os.listdir(self.dir)
                 if ".quarantine-" in n]
        self.assertEqual(len(names), 1, names)
        return os.path.join(self.dir, names[0])

    def test_clean_chain_audit_writes_nothing(self):
        diag, snap, rec = self.chain()
        before = self.listing()
        out = self.audit(diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.assertEqual(out["status"], "clean", out)
        self.assertTrue(out["ok"])
        self.assertFalse(out["writes_performed"])
        self.assertFalse(out["promoted"])
        self.assertFalse(out["deleted"])
        self.assertEqual(out["store"]["state"], "ok")
        self.assertEqual(out["store"]["fingerprint"], self.fp)
        self.assertEqual(out["backup"]["fingerprint"], self.fp)
        self.assertFalse(out["backup"]["stale"])
        self.assertIsInstance(out["backup"]["age_seconds"],
                              int)
        self.assertEqual(out["quarantine_count"], 1)
        self.assertTrue(out["quarantines"][0]
                        ["name_binds_content_hash"])
        self.assertEqual(out["chain"]["snapshot"]["verified"],
                         True)
        self.assertEqual(out["chain"]["recovery"]["verified"],
                         True)
        self.assertIn("quarantine_present", self.kinds(out))
        self.assertIn("diagnose_receipt_not_self_bound",
                      self.kinds(out))
        self.assertTrue(all(
            f["severity"] == "info" for f in out["findings"]))
        self.assertNotIn(self.path, json.dumps(out))
        self.assertNotIn(self.backup, json.dumps(out))
        self.assertNotIn("learned-1", json.dumps(out))
        self.assertEqual(self.listing(), before)
        verified = verify_learned_recovery_audit_receipt(
            out, path=self.path, backup_path=self.backup)
        self.assertTrue(verified["ok"], verified)
        self.assertIn("status=clean", out["digest"])
        self.assertIn("backup_age_seconds=", out["digest"])

    def test_missing_store_no_receipts_named(self):
        out = audit_learned_recovery(self.path)
        self.assertEqual(out["status"], "attention", out)
        self.assertIn("store_missing", self.kinds(out))
        self.assertIn("receipts_absent_chain_unverified",
                      self.kinds(out))
        self.assertEqual(os.listdir(self.dir), [])
        self.assertTrue(
            verify_learned_recovery_audit_receipt(out)["ok"])

    def test_orphan_tmp_and_stale_backup_age_named(self):
        self.persist()
        self.snapshot()
        self.write(os.path.join(
            self.dir, ".learned.json.tmp-1-deadbeef"),
            b"partial")
        self.write(os.path.join(
            self.dir, ".backup.json.tmp-1-cafef00d"),
            b"partial")
        old = 1_700_000_000
        os.utime(self.backup, (old, old))
        out = self.audit(as_of=old + 90000,
                         max_backup_age_seconds=86400)
        self.assertEqual(out["status"], "attention", out)
        self.assertIn("orphan_tmp_present", self.kinds(out))
        self.assertIn("backup_orphan_tmp_present",
                      self.kinds(out))
        self.assertIn("backup_stale", self.kinds(out))
        self.assertEqual(out["backup"]["age_seconds"], 90000)
        self.assertTrue(out["backup"]["stale"])
        self.assertIn("backup_age_seconds=90000",
                      out["digest"])
        self.assertIn("backup_stale=true", out["digest"])
        # Orphans named by hash, never promoted or deleted.
        self.assertNotIn("deadbeef", json.dumps(out))
        self.assertTrue(os.path.exists(os.path.join(
            self.dir, ".learned.json.tmp-1-deadbeef")))

    def test_backup_age_unjudged_without_bound(self):
        self.persist()
        self.snapshot()
        out = audit_learned_recovery(
            self.path, backup_path=self.backup,
            as_of=time.time() + 5)
        self.assertIn("backup_staleness_unjudged",
                      self.kinds(out))
        self.assertIsNone(out["backup"]["stale"])
        self.assertIn("backup_stale=unjudged", out["digest"])
        future = audit_learned_recovery(
            self.path, backup_path=self.backup, as_of=1)
        self.assertIn("backup_mtime_in_future",
                      self.kinds(future))
        self.assertLess(future["backup"]["age_seconds"], 0)

    def test_tampered_store_and_corrupt_backup_failed(self):
        self.persist()
        self.snapshot()
        envelope = json.loads(self.read(self.path))
        envelope["entries"][0]["successes"] = 999
        self.write(self.path, json.dumps(envelope).encode())
        self.write(self.backup, b"torn")
        out = self.audit()
        self.assertEqual(out["status"], "failed", out)
        self.assertFalse(out["ok"])
        self.assertEqual(self.severities(out)["store_tampered"],
                         "critical")
        self.assertEqual(self.severities(out)["backup_corrupt"],
                         "error")
        self.assertTrue(
            verify_learned_recovery_audit_receipt(out)["ok"])

    def test_quarantine_tamper_named_never_deleted(self):
        diag, snap, rec = self.chain()
        qpath = self.quarantine_path()
        self.write(qpath, b"forged quarantine bytes")
        out = self.audit(diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.assertEqual(out["status"], "failed", out)
        self.assertIn("quarantine_name_content_mismatch",
                      self.kinds(out))
        self.assertIn("quarantine_content_hash_mismatch",
                      self.kinds(out))
        self.assertEqual(self.read(qpath),
                         b"forged quarantine bytes")

    def test_quarantine_missing_after_recovery(self):
        diag, snap, rec = self.chain()
        os.unlink(self.quarantine_path())
        out = self.audit(snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.assertEqual(out["status"], "failed", out)
        self.assertIn("quarantine_missing_after_recovery",
                      self.kinds(out))

    def test_quarantine_malformed_and_symlink_named(self):
        self.persist()
        self.write(os.path.join(
            self.dir, "learned.json.quarantine-junk"), b"x")
        target = os.path.join(self.dir, "elsewhere.json")
        self.write(target, b"{}")
        os.symlink(target, os.path.join(
            self.dir,
            "learned.json.quarantine-" + "a" * 64))
        out = audit_learned_recovery(self.path)
        self.assertIn("quarantine_name_malformed",
                      self.kinds(out))
        self.assertIn("quarantine_symlink_refused",
                      self.kinds(out))
        self.assertEqual(out["status"], "failed", out)

    def test_receipt_tamper_and_forgery_named(self):
        diag, snap, rec = self.chain()
        forged_snap = copy.deepcopy(snap)
        forged_snap["fingerprint"] = "b" * 64
        out = self.audit(snapshot_receipt=forged_snap,
                         recovery_receipt=rec)
        self.assertIn("snapshot_receipt_tampered",
                      self.kinds(out))
        self.assertEqual(
            self.severities(out)["snapshot_receipt_tampered"],
            "critical")
        forged_rec = copy.deepcopy(rec)
        forged_rec["executed"] = True
        out = self.audit(snapshot_receipt=snap,
                         recovery_receipt=forged_rec)
        self.assertIn("recovery_receipt_tampered",
                      self.kinds(out))
        forged_diag = copy.deepcopy(diag)
        forged_diag["writes_performed"] = True
        out = self.audit(diagnose_receipt=forged_diag)
        self.assertIn("diagnose_receipt_forged_authority",
                      self.kinds(out))

    def test_receipt_values_and_path_echo_named(self):
        diag, snap, rec = self.chain()
        echo_diag = copy.deepcopy(diag)
        echo_diag["entries"] = self.store
        out = self.audit(diagnose_receipt=echo_diag)
        self.assertIn("diagnose_receipt_values_echoed",
                      self.kinds(out))
        echo_rec = copy.deepcopy(rec)
        echo_rec["approver"] = self.path
        out = self.audit(recovery_receipt=echo_rec)
        self.assertIn("recovery_receipt_path_echoed",
                      self.kinds(out))
        self.assertNotIn(self.path, json.dumps(out))

    def test_drift_since_receipts_named(self):
        diag, snap, rec = self.chain()
        other = [entry(successes=4)]
        self.persist(other)
        out = self.audit(diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.assertEqual(out["status"], "attention", out)
        self.assertIn("store_drifted_since_recovery",
                      self.kinds(out))
        self.assertIn("store_drifted_since_diagnose",
                      self.kinds(out))
        self.assertIn("backup_diverges_from_store",
                      self.kinds(out))
        # The backup itself still binds the snapshot.
        self.assertNotIn("backup_drifted_since_snapshot",
                         self.kinds(out))

    def test_backup_drifted_and_missing_after_snapshot(self):
        diag, snap, rec = self.chain()
        other = [entry(successes=5)]
        os.unlink(self.backup)
        self.persist(other, path=self.backup)
        out = self.audit(snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.assertIn("backup_drifted_since_snapshot",
                      self.kinds(out))
        os.unlink(self.backup)
        out = self.audit(snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.assertIn("backup_missing", self.kinds(out))
        self.assertIn("backup_missing_after_snapshot",
                      self.kinds(out))
        self.assertEqual(out["status"], "failed", out)

    def test_snapshot_recovery_fingerprint_mismatch(self):
        self.persist()
        snap = self.snapshot()
        other = [entry(successes=6)]
        other_fp = learned_store_fingerprint(other)
        backup2 = os.path.join(self.dir, "backup2.json")
        self.persist(other, path=backup2)
        self.write(self.path, b"torn")
        rec = self.recover(backup=backup2, fp=other_fp)
        out = self.audit(snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.assertIn(
            "snapshot_recovery_fingerprint_mismatch",
            self.kinds(out))
        self.assertIn("recovery_source_path_mismatch",
                      self.kinds(out))

    def test_diagnose_corrupt_chain_consistent(self):
        self.persist()
        snap = self.snapshot()
        self.write(self.path, b'{"schema": torn')
        diag = diagnose_learned_store(self.path)
        self.assertEqual(diag["state"], "corrupt")
        rec = self.recover()
        out = self.audit(diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.assertNotIn(
            "diagnose_recovery_before_state_mismatch",
            self.kinds(out))
        self.assertNotIn("diagnose_recovery_content_mismatch",
                         self.kinds(out))
        self.assertTrue(out["ok"], out)
        # A diagnose receipt from a different store is named.
        other_diag = copy.deepcopy(diag)
        other_diag["path_hash"] = hashlib.sha256(
            b"elsewhere").hexdigest()
        out = self.audit(diagnose_receipt=other_diag)
        self.assertIn("diagnose_receipt_path_mismatch",
                      self.kinds(out))

    def test_verify_audit_receipt_tamper_named(self):
        diag, snap, rec = self.chain()
        out = self.audit(diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec)
        for mutate, finding in (
                (lambda r: r.update(status="failed"),
                 "status_mismatch"),
                (lambda r: r.update(writes_performed=True),
                 "forged_authority_claim"),
                (lambda r: r.update(digest="clean trust me"),
                 "digest_mismatch"),
                (lambda r: r["findings"].append(
                    {"kind": "all_good", "severity": "info",
                     "subject": "store"}),
                 "finding_kind_unknown"),
                (lambda r: r["findings"][0].update(
                    severity="critical"),
                 "finding_severity_mismatch")):
            forged = copy.deepcopy(out)
            mutate(forged)
            verified = verify_learned_recovery_audit_receipt(
                forged)
            self.assertFalse(verified["ok"], verified)
            self.assertIn(finding, verified["findings"])
        # Drift after the audit fails a path-bound verify.
        self.persist([entry(successes=7)])
        verified = verify_learned_recovery_audit_receipt(
            out, path=self.path)
        self.assertIn("store_drifted_since_audit",
                      verified["findings"])

    def test_digest_render_never_echoes_forged_fields(self):
        forged = {
            "status": self.path, "audit_id": self.path,
            "store": {"state": self.path,
                      "fingerprint": "learned-1"},
            "backup": None, "severity_counts": {},
            "quarantine_count": self.path,
            "orphan_tmp_count": 0,
            "lockfile_state": self.path,
            "findings": [{"kind": self.path,
                          "severity": self.path,
                          "subject": self.path}]}
        digest = render_learned_recovery_audit_digest(forged)
        self.assertNotIn(self.path, digest)
        self.assertNotIn("learned-1", digest)
        self.assertIn("status=unknown", digest)
        self.assertIn("kind=unknown_finding", digest)
        self.assertEqual(
            render_learned_recovery_audit_digest(None),
            "learned_recovery_audit status=invalid")

    def test_invalid_inputs_and_mode_named(self):
        out = audit_learned_recovery(
            None, backup_path=None, as_of="not-a-time",
            max_backup_age_seconds=-1)
        self.assertEqual(out["status"], "failed", out)
        self.assertIn("path_invalid", self.kinds(out))
        self.assertIn("as_of_invalid", self.kinds(out))
        self.assertIn("max_backup_age_invalid",
                      self.kinds(out))
        self.assertTrue(
            verify_learned_recovery_audit_receipt(out)["ok"])
        self.persist()
        out = audit_learned_recovery(
            self.path, backup_path=self.path)
        self.assertIn("backup_same_path_as_store",
                      self.kinds(out))
        os.chmod(self.path, 0o644)
        out = audit_learned_recovery(self.path)
        self.assertIn("store_mode_not_0600", self.kinds(out))

    def test_tool_surface_unchanged(self):
        out = plain_word(action="learned_recovery_audit",
                         text="audit the learned store")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")
        status = plain_word(action="status")
        self.assertTrue(status["ok"])


if __name__ == "__main__":
    unittest.main()
