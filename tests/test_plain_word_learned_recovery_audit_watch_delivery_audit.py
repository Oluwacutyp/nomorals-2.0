"""Plain-word watch delivery audit tests (PR169 successor).

Read-only audit over execution receipts: closed findings,
fixture never live, ack is not fixed, verify re-derives.
Real scratch-filesystem persist/snapshot/diagnose/recover/
watch/plan/execute chain, as in the PR169 execute suite.
"""
import copy
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from nomorals.tools.plain_word import (
    audit_learned_recovery_audit_watch_delivery,
    diagnose_learned_store,
    execute_learned_recovery_audit_watch_delivery,
    learned_store_fingerprint, persist_learned_store,
    plan_learned_recovery_audit_watch_delivery,
    recover_learned_store, snapshot_learned_store,
    verify_learned_recovery_audit_watch_delivery_audit,
    watch_learned_recovery_audit)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class WatchDeliveryAuditTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="learned-watch-audit-")
        self.path = os.path.join(self.dir, "learned.json")
        self.backup = os.path.join(self.dir, "backup.json")
        self.store = [entry()]
        self.fp = learned_store_fingerprint(self.store)

    def alert_watch(self):
        out = persist_learned_store(
            self.store, self.path, authorize=True,
            dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "store_fingerprint": self.fp})
        self.assertEqual(out["status"], "persisted", out)
        snap = snapshot_learned_store(
            self.path, self.backup, authorize=True,
            dry_run=False)
        diag = diagnose_learned_store(self.path)
        with open(self.path, "wb") as fh:
            fh.write(b'{"schema": torn')
        rec = recover_learned_store(
            self.path, backup_path=self.backup, authorize=True,
            dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "source_fingerprint": self.fp})
        kw = {"backup_path": self.backup, "as_of": NOW,
              "spec": {"max_backup_age_seconds": 86400},
              "diagnose_receipt": diag,
              "snapshot_receipt": snap,
              "recovery_receipt": rec}
        first = watch_learned_recovery_audit(self.path, **kw)
        with open(self.path, "wb") as fh:
            fh.write(b'{"schema": torn')
        watch = watch_learned_recovery_audit(
            self.path, previous_audit_receipt=first[
                "current_audit_receipt"],
            previous_watch_receipt=first,
            as_of=NOW + timedelta(seconds=60),
            **{k: v for k, v in kw.items() if k != "as_of"})
        self.assertEqual(watch["status"], "alert", watch)
        return watch

    def plan(self, watch):
        return plan_learned_recovery_audit_watch_delivery(
            watch, authorize=True, channel="telegram",
            recipient_ref="chat-998877-secret",
            chunk_chars=256)

    def execute(self, plan, watch, sender, kind="host"):
        return execute_learned_recovery_audit_watch_delivery(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind)

    def test_clean_host_ack_audit_and_verify(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.execute(
            plan, watch, lambda t, i, c: {"ack_ref": "ack-x"})
        audit = audit_learned_recovery_audit_watch_delivery(
            [receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("chat-998877", json.dumps(audit))
        checked = \
            verify_learned_recovery_audit_watch_delivery_audit(
                audit, [receipt], plan, watch)
        self.assertTrue(checked["ok"], checked)

    def test_fixture_only_is_attention_not_live(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.execute(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = audit_learned_recovery_audit_watch_delivery(
            [receipt], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])

    def test_fixture_claimed_live_finding_no_echo(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.execute(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        forged = dict(receipt,
                      proof_level="sender_acknowledged",
                      external_send_performed=True,
                      api_key="sk-secret-value")
        audit = audit_learned_recovery_audit_watch_delivery(
            [forged], plan, watch)
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertIn("fixture_claimed_live", audit["findings"])
        self.assertNotIn("sk-secret", json.dumps(audit))

    def test_partial_and_failed_findings(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        self.assertGreater(plan["chunk_count"], 1)

        def flaky(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret-detail")
            return "ack-0"

        partial = self.execute(plan, watch, flaky)
        audit = audit_learned_recovery_audit_watch_delivery(
            [partial], plan, watch)
        self.assertIn("partial_delivery_present",
                      audit["findings"])
        self.assertNotIn("boom-secret", json.dumps(audit))
        failed = self.execute(
            plan, watch,
            lambda t, i, c: (_ for _ in ()).throw(
                RuntimeError("down")))
        audit = audit_learned_recovery_audit_watch_delivery(
            [failed], plan, watch)
        self.assertIn("failed_delivery_present",
                      audit["findings"])

    def test_duplicate_and_multiple_attempts(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.execute(
            plan, watch, lambda t, i, c: "ack")
        audit = audit_learned_recovery_audit_watch_delivery(
            [receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id", audit["findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        self.assertEqual(audit["status"], "attention")

    def test_empty_receipts_attention(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        audit = audit_learned_recovery_audit_watch_delivery(
            [], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertEqual(audit["receipts"], 0)
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])

    def test_caps_and_tampered_plan_refuse_named(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        out = audit_learned_recovery_audit_watch_delivery(
            [{}] * 65, plan, watch)
        self.assertEqual(out["error_kind"],
                         "receipt_count_cap_exceeded")
        out = audit_learned_recovery_audit_watch_delivery(
            "nope", plan, watch)
        self.assertEqual(out["error_kind"],
                         "receipts_not_a_list")
        bad_plan = copy.deepcopy(plan)
        bad_plan["alert_count"] = 0
        out = audit_learned_recovery_audit_watch_delivery(
            [], bad_plan, watch)
        self.assertEqual(out["error_kind"], "plan_tampered")

    def test_verify_tamper_matrix(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.execute(
            plan, watch, lambda t, i, c: "ack")
        audit = audit_learned_recovery_audit_watch_delivery(
            [receipt], plan, watch)
        for mutate in (
                lambda a: a.update(findings=["surprise"]),
                lambda a: a.update(fixed=True),
                lambda a: a.update(status="attention"),
                lambda a: a.update(extra_key="sk-secret"),
                lambda a: a.update(host_acknowledged=0)):
            forged = copy.deepcopy(audit)
            mutate(forged)
            checked = \
                verify_learned_recovery_audit_watch_delivery_audit(
                    forged, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("sk-secret", json.dumps(checked))


if __name__ == "__main__":
    unittest.main()
