"""Plain-word recovery audit-watch delivery tests.

Delivery of audit-watch receipts over the PR247
audit-watch: hash-verified watch, closed digest,
dedupe/cooldown, fixture never live, ack never fixed,
secret refusal no echo. Real scratch persist/snapshot/
diagnose/corrupt/recover/watch/plan/execute/audit/watch/
plan/execute chain. Stacked on PR247.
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
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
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

    def test_plan_host_execute_verify_not_fixed(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["status"], "planned")
        self.assertFalse(plan["fixed"])
        self.assertFalse(plan["external_send_performed"])
        self.assertEqual(plan["proof_level"], "encoded")
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertIn("not fixed", render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)["ok"])
        receipt = self.execute2(plan, watch,
                                lambda t, i, c: "ack-ref")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged")
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-ref", json.dumps(receipt))
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])

    def test_fixture_labelled_never_live(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute2(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"], "fixture_delivered")
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True, fixed=True)
        checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(forged, plan, watch)
        self.assertFalse(checked["ok"])

    def test_partial_failed_and_ack_shape_no_echo(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        self.assertGreater(plan["chunk_count"], 1)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret-marker")
            return "ack-0"

        partial = self.execute2(plan, watch, sender)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["error_kind"], "sender_raised")
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(partial, plan, watch)["ok"])
        bad_ack = self.execute2(
            plan, watch,
            lambda t, i, c: {"ack_ref": "x",
                             "token": "secret-marker-value"})
        self.assertEqual(bad_ack["status"], "failed")
        self.assertEqual(bad_ack["error_kind"],
                         "ack_shape_invalid")
        self.assertNotIn("secret-marker-value",
                         json.dumps(bad_ack))

    def test_dedupe_cooldown_and_tampered_previous(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute2(plan, watch,
                                lambda t, i, c: "ack")
        dup = self.plan2(watch, previous=receipt, now=20000.0)
        self.assertEqual(dup["error_kind"], "duplicate_delivery")
        changed = self.audit_watch_changed()
        cooled = self.plan2(changed, previous=receipt,
                            now=11000.0)
        self.assertEqual(cooled["error_kind"],
                         "delivery_cooldown_active")
        later = self.plan2(changed, previous=receipt,
                           now=20000.0)
        self.assertTrue(later["ok"], later)
        forged = dict(receipt, token="secret-marker-value")
        out = self.plan2(changed, previous=forged, now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value", json.dumps(out))

    def test_caps_authorize_channel_and_status_gate(self):
        watch = self.audit_watch_alert()
        for overrides, kind in [
                (dict(authorize=1), "authorize_must_be_bool"),
                (dict(authorize=False), "delivery_not_authorized"),
                (dict(channel="sms"), "unknown_channel"),
                (dict(recipient_ref=""), "recipient_ref_invalid"),
                (dict(chunk_chars=15), "chunk_cap_below_minimum"),
                (dict(chunk_chars=1001), "chunk_cap_exceeded"),
                (dict(chunk_chars=True), "chunk_chars_not_int"),
                (dict(cooldown_s=-1), "cooldown_negative"),
                (dict(cooldown_s=90000), "cooldown_cap_exceeded"),
                (dict(deliver_statuses=("loud",)),
                 "deliver_statuses_invalid"),
                (dict(deliver_statuses=()),
                 "deliver_statuses_invalid")]:
            out = self.plan2(watch, **overrides)
            self.assertEqual(out["error_kind"], kind, overrides)
            self.assertFalse(out["external_send_performed"])
        quiet = self.audit_watch_quiet()
        out = self.plan2(quiet)
        self.assertEqual(
            out["error_kind"],
            "audit_watch_status_not_deliverable")
        planned = self.plan2(quiet, deliver_statuses=("quiet",))
        self.assertTrue(planned["ok"], planned)

    def test_tampered_audit_watch_refused_no_echo(self):
        watch = self.audit_watch_alert()
        for mutate in (
                lambda w: w.update(status="quiet", ok=True),
                lambda w: w.update(events=[]),
                lambda w: w.update(fixed=True),
                lambda w: w.update(token="secret-marker-value"),
                lambda w: w["current_audit"].update(
                    findings=[], status="clean", ok=True),
                lambda w: w.update(thresholds={
                    "max_tampered": 64,
                    "require_host_acknowledged": False})):
            forged = copy.deepcopy(watch)
            mutate(forged)
            out = self.plan2(forged)
            self.assertEqual(
                out["error_kind"],
                "audit_watch_receipt_tampered")
            self.assertNotIn("secret-marker-value",
                             json.dumps(out))
            self.assertEqual(render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged), "")

    def test_verify_plan_and_receipt_tamper_matrix(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute2(plan, watch,
                                lambda t, i, c: "ack")
        for mutate in (
                lambda p: p.update(event_count=0),
                lambda p: p.update(fixed=True),
                lambda p: p.update(proof_level="live"),
                lambda p: p.update(channel="sms"),
                lambda p: p.update(extra_key="secret-marker"),
                lambda p: p["chunks"][0].update(text="softened")):
            forged = copy.deepcopy(plan)
            mutate(forged)
            checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(forged, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker", json.dumps(checked))
            out = self.execute2(forged, watch,
                                lambda t, i, c: "ack")
            self.assertEqual(out["error_kind"], "plan_tampered")
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(acknowledged_chunks=0),
                lambda r: r.update(fixed=True),
                lambda r: r.update(extra_key="secret-marker")):
            forged = dict(receipt)
            mutate(forged)
            checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(forged, plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker", json.dumps(checked))

    def test_changed_watch_delivery_digest_closed(self):
        watch = self.audit_watch_changed()
        self.assertEqual(watch["status"], "changed")
        plan = self.plan2(watch)
        self.assertTrue(plan["ok"], plan)
        digest = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
        self.assertIn("host_acknowledged_gained", digest)
        self.assertNotIn("ops-secret", digest)
        receipt = self.execute2(
            plan, watch, lambda t, i, c: {"ack_ref": "ack-x"})
        self.assertEqual(receipt["status"],
                         "sender_acknowledged")
        self.assertFalse(receipt["resolved"])


if __name__ == "__main__":
    unittest.main()
