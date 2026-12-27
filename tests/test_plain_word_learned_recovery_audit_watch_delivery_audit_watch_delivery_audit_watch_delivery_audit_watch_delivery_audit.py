"""Plain-word recovery delivery audit + audit-watch tests.

Delivery audit + audit-watch over the PR294 audit-watch
delivery receipts: hash-chain/envelope recomputation,
ack/partial/dead-letter completeness, dedupe/cooldown/
ack-replay, fixture-as-live/ack-as-fixed critical, secret
refusal no echo, caps refuse named, closed findings/
events, receipt-only. Stacked on PR294.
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
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec)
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


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_baseline_not_fixed(self):
        watch, plan, receipt = self.clean_chain()
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["host_acknowledged"], 1)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertEqual(audit["max_attempts"], 3)
        self.assertEqual(audit["attempts_total"],
                         plan["chunk_count"])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            audit, [receipt], plan, watch)["ok"])
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        self.assertEqual(out["events"], ["baseline"])
        self.assertFalse(out["fixed"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            out, None, [receipt], plan, watch)["ok"])
        spec = learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("dead_letter_present",
                      spec["watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_only_and_fixture_claimed_live(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("host_acknowledged_missing",
                      out["events"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit2 = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit2["critical_findings"])
        self.assertIn("receipt_tampered", audit2["findings"])

    def test_ack_claimed_fixed_and_secret_no_echo(self):
        watch, plan, receipt = self.clean_chain()
        forged = dict(receipt, fixed=True,
                      token="secret-marker-value")
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([forged], plan, watch)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [forged], plan, watch)
        self.assertEqual(out["status"], "alert")
        self.assertIn("critical_finding_present",
                      out["events"])
        self.assertIn("tampered_threshold_exceeded",
                      out["events"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_duplicate_ack_replay_cooldown(self):
        watch, plan, receipt = self.clean_chain()
        second = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10100.0)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt, second], plan, watch)
        for finding in (
                "duplicate_host_acknowledged_delivery",
                "duplicate_ack_hash_set",
                "multiple_host_attempts",
                "cooldown_violation"):
            self.assertIn(finding, audit["findings"], audit)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])

    def test_partial_dead_letter_completeness(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch, chunk_chars=128,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def flaky(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        receipt = self.execute4(plan, watch, flaky)
        self.assertEqual(receipt["status"], "partial", receipt)
        self.assertEqual(receipt["dead_letter_chunks"], [1])
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        for finding in ("partial_delivery_present",
                        "acknowledged_chunk_gap",
                        "dead_letter_present",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"], audit)
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])
        relaxed = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [receipt], plan, watch,
            require_host_acknowledged=False,
            require_no_dead_letter=False)
        self.assertNotEqual(relaxed["status"], "alert",
                            relaxed)
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            relaxed, None, [receipt], plan, watch)["ok"])

    def test_caps_and_thresholds_refuse_named(self):
        watch, plan, receipt = self.clean_chain()
        self.assertEqual(audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        forged_plan = dict(plan, fixed=True)
        self.assertEqual(audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            [receipt], forged_plan, watch)["error_kind"],
            "plan_tampered")
        for kwargs, kind in [
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool"),
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded")]:
            out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_verify_tamper_matrix_no_echo(self):
        watch, plan, receipt = self.clean_chain()
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        for mutate in (
                lambda a: a.update(findings=["receipt_tampered"]),
                lambda a: a.update(status="attention"),
                lambda a: a.update(fixed=True),
                lambda a: a.update(
                    dead_letter_chunks_total=9),
                lambda a: a.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(audit)
            mutate(forged)
            checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                forged, [receipt], plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch)
        for mutate in (
                lambda w: w.update(status="alert"),
                lambda w: w.update(events=["no_change"]),
                lambda w: w.update(fixed=True),
                lambda w: w.update(
                    thresholds={"max_tampered": 0}),
                lambda w: w.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(out)
            mutate(forged)
            checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                forged, None, [receipt], plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))
        tampered_prev = dict(audit,
                             token="secret-marker-value")
        out2 = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(tampered_prev, [receipt], plan, watch)
        self.assertEqual(out2["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out2))

    def test_changed_resolved_findings_watch(self):
        watch, plan, receipt = self.clean_chain()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        self.assertEqual(prev["status"], "attention")
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        self.assertIn("resolved_finding", out["events"])
        self.assertIn("host_acknowledged_gained",
                      out["events"])
        self.assertIn("no_host_acknowledged_delivery",
                      out["resolved_findings"])
        self.assertFalse(out["fixed"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            out, prev, [receipt], plan, watch)["ok"])
        quiet = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(out["current_audit"], [receipt],
                          plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertEqual(quiet["events"], ["no_change"])


if __name__ == "__main__":
    unittest.main()
