"""Plain-word recovery delivery audit + audit-watch tests.

Audit and audit-watch over the PR261 audit-watch
delivery receipts: hash-verified receipts, fixture
never live, ack/watch never fixed, secret refusal
no echo, caps refuse named never clamp. Real scratch
persist/snapshot/diagnose/corrupt/recover chain.
Stacked on PR261.
"""
import copy
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from nomorals.tools.plain_word import (
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery,
    diagnose_learned_store,
    execute_learned_recovery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    learned_store_fingerprint, persist_learned_store,
    plan_learned_recovery_audit_watch_delivery,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    recover_learned_store,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    snapshot_learned_store,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    watch_learned_recovery_audit,
    watch_learned_recovery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class RecoveryDeliveryAuditWatchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(
            prefix="learned-watch-delivery-audit-watch-delivery-")
        self.path = os.path.join(self.dir, "learned.json")
        self.backup = os.path.join(self.dir, "backup.json")
        self.store = [entry()]
        self.fp = learned_store_fingerprint(self.store)
        self._chain = None

    def chain(self):
        if self._chain is not None:
            return self._chain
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
        plan = plan_learned_recovery_audit_watch_delivery(
            watch, authorize=True, channel="telegram",
            recipient_ref="ops-secret-recipient",
            chunk_chars=256)
        watch2 = watch_learned_recovery_audit_watch_delivery_audit(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = plan_learned_recovery_audit_watch_delivery_audit_watch_delivery(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = execute_learned_recovery_audit_watch_delivery_audit_watch_delivery(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery(
            [], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_host_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.chain3()
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["resolved"])
        self.assertFalse(audit["external_send_performed"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["host_acknowledged"], 1)
        self.assertEqual(
            audit["acknowledged_chunks_total"],
            plan["chunk_count"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, [receipt], plan, watch)["ok"])
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        self.assertEqual(out["events"], ["baseline"])
        self.assertFalse(out["fixed"])
        self.assertFalse(out["resolved"])
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(out, None, [receipt], plan,
                         watch)["ok"])

    def test_fixture_only_never_live_never_host(self):
        watch, plan, _r = self.chain3()
        fixture = self.execute3(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(fixture["status"],
                         "fixture_delivered")
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertEqual(audit["fixture_delivered"], 1)
        self.assertEqual(audit["host_acknowledged"], 0)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [fixture], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("host_acknowledged_missing",
                      out["events"])
        relaxed = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [fixture], plan, watch,
            require_host_acknowledged=False)
        self.assertNotEqual(relaxed["status"], "alert")

    def test_tampered_receipt_critical_no_echo(self):
        watch, plan, receipt = self.chain3()
        forged = dict(receipt, fixed=True,
                      token="secret-marker-value")
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([forged], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertIn("ack_claimed_fixed", audit["findings"])
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertEqual(audit["tampered"], 1)
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [forged], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("critical_finding_present",
                      out["events"])
        self.assertIn("tampered_threshold_exceeded",
                      out["events"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_duplicate_cooldown_and_ack_replay(self):
        watch, plan, receipt = self.chain3()
        again = self.execute3(
            plan, watch, lambda t, i, c: "ack",
            now=10100.0)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt, again], plan, watch)
        for finding in (
                "duplicate_host_acknowledged_delivery",
                "duplicate_ack_hash_set",
                "multiple_host_attempts",
                "cooldown_violation"):
            self.assertIn(finding, audit["findings"])
            self.assertIn(finding,
                          audit["critical_findings"]
                          if finding !=
                          "multiple_host_attempts"
                          else audit["findings"])
        same = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      same["findings"])

    def test_partial_chunk_gap_host_and_fixture(self):
        watch, plan, _r = self.chain3()
        self.assertGreater(plan["chunk_count"], 1)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret-marker")
            return "ack-0"

        partial = self.execute3(plan, watch, sender)
        self.assertEqual(partial["status"], "partial")
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([partial], plan, watch)
        self.assertIn("partial_delivery_present",
                      audit["findings"])
        self.assertIn("acknowledged_chunk_gap",
                      audit["findings"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        fixture_partial = self.execute3(
            plan, watch, sender, kind="fixture")
        self.assertEqual(fixture_partial["status"],
                         "fixture_partial")
        audit2 = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([fixture_partial], plan, watch)
        self.assertIn("acknowledged_chunk_gap",
                      audit2["findings"])
        self.assertNotIn("partial_delivery_present",
                         audit2["findings"])

    def test_caps_and_refusals_named_never_clamped(self):
        watch, plan, receipt = self.chain3()
        self.assertEqual(
            audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery("nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(
            audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        forged_plan = dict(plan, fixed=True)
        self.assertEqual(
            audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], forged_plan,
                  watch)["error_kind"], "plan_tampered")
        for overrides, kind in [
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded")]:
            out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch,
                        **overrides)
            self.assertEqual(out["error_kind"], kind,
                             overrides)
            self.assertFalse(out["external_send_performed"])
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_verify_tamper_matrix_no_echo(self):
        watch, plan, receipt = self.chain3()
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        for mutate in (
                lambda a: a.update(findings=["receipt_tampered"]),
                lambda a: a.update(status="attention",
                                   ok=False),
                lambda a: a.update(fixed=True),
                lambda a: a.update(host_acknowledged=0),
                lambda a: a.update(extra_key="secret-marker")):
            forged = copy.deepcopy(audit)
            mutate(forged)
            checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                forged, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker",
                             json.dumps(checked))
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch)
        for mutate in (
                lambda w: w.update(status="alert", ok=False),
                lambda w: w.update(events=[]),
                lambda w: w.update(fixed=True),
                lambda w: w.update(extra_key="secret-marker"),
                lambda w: w["current_audit"].update(
                    findings=[], status="clean", ok=True,
                    host_acknowledged=99)):
            forged = copy.deepcopy(out)
            mutate(forged)
            checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                forged, None, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_watch_changed_resolved_and_critical_cleared(self):
        watch, plan, receipt = self.chain3()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        self.assertEqual(prev["status"], "attention")
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        self.assertIn("host_acknowledged_gained",
                      out["events"])
        self.assertIn("resolved_finding", out["events"])
        self.assertIn("no_host_acknowledged_delivery",
                      out["resolved_findings"])
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(out, prev, [receipt], plan,
                         watch)["ok"])
        forged = dict(receipt, fixed=True)
        prev_critical = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([forged], plan, watch)
        self.assertTrue(prev_critical["critical_findings"])
        cleared = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev_critical, [receipt], plan,
                        watch)
        self.assertIn("critical_finding_cleared",
                      cleared["events"])
        self.assertNotIn("critical_finding_present",
                         cleared["events"])
        quiet = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(out["current_audit"], [receipt],
                      plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertEqual(quiet["events"], ["no_change"])


if __name__ == "__main__":
    unittest.main()
