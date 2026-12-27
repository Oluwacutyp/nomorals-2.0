"""Plain-word recovery delivery audit-watch tests.

Audit-watch over delivery-audit receipts: previous
receipt hash-verified, closed events, sealed
thresholds, receipt-only, verify re-derives. Real
scratch persist/snapshot/diagnose/recover/watch/plan/
execute/audit chain. Stacked on PR195.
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
    verify_learned_recovery_audit_watch_delivery_audit_watch,
    watch_learned_recovery_audit,
    watch_learned_recovery_audit_watch_delivery_audit)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class WatchDeliveryAuditWatchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(
            prefix="learned-watch-audit-watch-")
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
            self.path, backup_path=self.backup,
            authorize=True, dry_run=False,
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

    def host_receipt(self, plan, watch):
        return self.execute(
            plan, watch, lambda t, i, c: {"ack_ref": "ack-x"})

    def test_baseline_alert_then_gained_changed(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        base = watch_learned_recovery_audit_watch_delivery_audit(
            None, [], plan, watch)
        self.assertEqual(base["status"], "alert")
        self.assertIn("baseline", base["events"])
        self.assertIn("host_acknowledged_missing",
                      base["events"])
        self.assertFalse(base["fixed"])
        self.assertFalse(base["external_send_performed"])
        self.assertEqual(base["delivery"],
                         "receipt_only_no_external_send")
        prev = audit_learned_recovery_audit_watch_delivery(
            [], plan, watch)
        gained = \
            watch_learned_recovery_audit_watch_delivery_audit(
                prev, [receipt], plan, watch)
        self.assertEqual(gained["status"], "changed", gained)
        self.assertIn("host_acknowledged_gained",
                      gained["events"])
        self.assertIn("resolved_finding", gained["events"])
        self.assertNotIn("chat-998877", json.dumps(gained))
        checked = \
            verify_learned_recovery_audit_watch_delivery_audit_watch(
                gained, prev, [receipt], plan, watch)
        self.assertTrue(checked["ok"], checked)

    def test_quiet_no_change_and_verify(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        audit = audit_learned_recovery_audit_watch_delivery(
            [receipt], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit(
            audit, [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        self.assertEqual(out["events"], ["no_change"])
        self.assertTrue(out["ok"])
        checked = \
            verify_learned_recovery_audit_watch_delivery_audit_watch(
                out, audit, [receipt], plan, watch)
        self.assertTrue(checked["ok"], checked)

    def test_fixture_only_alert_not_live(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        fixture = self.execute(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        out = watch_learned_recovery_audit_watch_delivery_audit(
            None, [fixture], plan, watch)
        self.assertEqual(out["status"], "alert")
        self.assertIn("host_acknowledged_missing",
                      out["events"])
        self.assertIn("only_fixture_delivery",
                      out["new_findings"])

    def test_critical_finding_and_tampered_threshold(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        fixture = self.execute(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True,
                      api_key="sk-secret-value")
        out = watch_learned_recovery_audit_watch_delivery_audit(
            None, [forged], plan, watch)
        self.assertEqual(out["status"], "alert")
        self.assertIn("critical_finding_present",
                      out["events"])
        self.assertIn("tampered_threshold_exceeded",
                      out["events"])
        self.assertNotIn("sk-secret", json.dumps(out))
        # Sealed threshold can allow the tamper count, but
        # critical fixture-claimed-live still alerts.
        out2 = \
            watch_learned_recovery_audit_watch_delivery_audit(
                None, [forged], plan, watch, max_tampered=1)
        self.assertNotIn("tampered_threshold_exceeded",
                         out2["events"])
        self.assertEqual(out2["status"], "alert")

    def test_previous_tampered_refused_no_echo(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        audit = audit_learned_recovery_audit_watch_delivery(
            [receipt], plan, watch)
        for mutate in (
                lambda a: a.update(findings=["receipt_tampered"]),
                lambda a: a.update(fixed=True),
                lambda a: a.update(token="sk-secret-value"),
                lambda a: a.update(status="attention")):
            forged = copy.deepcopy(audit)
            mutate(forged)
            out = \
                watch_learned_recovery_audit_watch_delivery_audit(
                    forged, [receipt], plan, watch)
            self.assertEqual(out["error_kind"],
                             "previous_audit_tampered")
            self.assertNotIn("sk-secret", json.dumps(out))

    def test_threshold_validation_named(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        for overrides, kind in [
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool")]:
            out = \
                watch_learned_recovery_audit_watch_delivery_audit(
                    None, [], plan, watch, **overrides)
            self.assertEqual(out["error_kind"], kind)

    def test_verify_tamper_matrix(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        audit = audit_learned_recovery_audit_watch_delivery(
            [receipt], plan, watch)
        good = watch_learned_recovery_audit_watch_delivery_audit(
            audit, [receipt], plan, watch)
        for mutate in (
                lambda r: r.update(status="alert"),
                lambda r: r.update(events=[]),
                lambda r: r.update(fixed=True),
                lambda r: r.update(extra_key="sk-secret"),
                lambda r: r.update(thresholds={
                    "max_tampered": 64,
                    "require_host_acknowledged": False})):
            forged = copy.deepcopy(good)
            mutate(forged)
            checked = \
                verify_learned_recovery_audit_watch_delivery_audit_watch(
                    forged, audit, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("sk-secret", json.dumps(checked))

    def test_lost_host_acknowledged_alerts(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        prev = audit_learned_recovery_audit_watch_delivery(
            [receipt], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit(
            prev, [], plan, watch)
        self.assertEqual(out["status"], "alert")
        self.assertIn("host_acknowledged_lost", out["events"])
        self.assertIn("new_finding", out["events"])


if __name__ == "__main__":
    unittest.main()
