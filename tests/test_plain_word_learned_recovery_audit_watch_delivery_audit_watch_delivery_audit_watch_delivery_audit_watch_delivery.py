"""Plain-word recovery audit-watch delivery tests.

Audit-watch delivery over the PR279 delivery audit +
audit-watch receipts: injected sender only, strict-bool
authorize, sealed spec, hash-verified previous receipt,
dedupe/cooldown, bounded retry/dead-letter, hashed
recipient, secret refusal no echo, fixture never live,
ack/watch/cleared never fixed. Real scratch chain.
Stacked on PR279.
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
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class RecoveryAuditWatchDeliveryTests(unittest.TestCase):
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

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["fixed"])
        self.assertFalse(plan["external_send_performed"])
        self.assertEqual(plan["max_attempts"], 3)
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)["ok"])
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertFalse(receipt["fixed"])
        self.assertFalse(receipt["resolved"])
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"])
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])
        spec = learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_never_live_never_host(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered")
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])

    def test_strict_bool_and_caps_refuse_named(self):
        watch = self.audit_watch2_alert()
        for overrides, kind in [
                (dict(authorize=1), "authorize_must_be_bool"),
                (dict(authorize=False),
                 "delivery_not_authorized"),
                (dict(channel="sms"), "unknown_channel"),
                (dict(chunk_chars=15),
                 "chunk_cap_below_minimum"),
                (dict(chunk_chars=1001), "chunk_cap_exceeded"),
                (dict(max_attempts=True),
                 "max_attempts_not_int"),
                (dict(max_attempts=0),
                 "max_attempts_below_minimum"),
                (dict(max_attempts=4),
                 "max_attempts_cap_exceeded"),
                (dict(cooldown_s=86401),
                 "cooldown_cap_exceeded"),
                (dict(recipient_ref=""),
                 "recipient_ref_invalid")]:
            out = self.plan3(watch, **overrides)
            self.assertEqual(out["error_kind"], kind,
                             overrides)
            self.assertFalse(out["external_send_performed"])
        plan = self.plan3(watch)
        out = self.execute4(plan, watch, None)
        self.assertEqual(out["error_kind"],
                         "sender_not_callable")
        out = self.execute4(plan, watch,
                            lambda t, i, c: "ack",
                            authorize=1)
        self.assertEqual(out["error_kind"],
                         "authorize_must_be_bool")

    def test_tamper_dedupe_cooldown_no_echo(self):
        watch = self.audit_watch2_alert()
        forged = dict(watch, fixed=True,
                      token="secret-marker-value")
        out = self.plan3(forged)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        plan = self.plan3(watch)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack")
        dup = self.plan3(watch, previous=receipt)
        self.assertEqual(dup["error_kind"],
                         "duplicate_delivery")
        changed = self.audit_watch2_changed()
        cool = self.plan3(changed, previous=receipt,
                          now=10100.0)
        self.assertEqual(cool["error_kind"],
                         "delivery_cooldown_active")
        forged_prev = dict(receipt,
                           token="secret-marker-value")
        out = self.plan3(changed, previous=forged_prev,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_bounded_retry_then_ack(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch, chunk_chars=1000,
                          max_attempts=3)
        self.assertEqual(plan["chunk_count"], 1)
        calls = [0]

        def flaky(text, index, count):
            calls[0] += 1
            if calls[0] < 3:
                raise RuntimeError("boom-secret-marker")
            return "ack"

        receipt = self.execute4(plan, watch, flaky)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"], 3)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])

    def test_dead_letter_after_retry_exhausted(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch, chunk_chars=1000,
                          max_attempts=2)

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        receipt = self.execute4(plan, watch, always_fail)
        self.assertEqual(receipt["status"], "failed")
        self.assertEqual(receipt["attempts_total"], 2)
        self.assertEqual(receipt["dead_letter_chunks"], [0])
        self.assertEqual(receipt["error_kind"],
                         "sender_raised")
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])
        fixture = self.execute4(plan, watch, always_fail,
                                kind="fixture")
        self.assertEqual(fixture["status"],
                         "fixture_failed")
        self.assertFalse(fixture["external_send_performed"])

    def test_verify_tamper_matrix_no_echo(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack")
        for mutate in (
                lambda p: p.update(max_attempts=99),
                lambda p: p.update(fixed=True),
                lambda p: p.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(plan)
            mutate(forged)
            checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(forged, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker",
                             json.dumps(checked))
        for mutate in (
                lambda r: r.update(dead_letter_chunks=[0]),
                lambda r: r.update(attempts_total=999),
                lambda r: r.update(max_attempts=1),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(
                forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_quiet_not_deliverable_by_default(self):
        watch = self.audit_watch2_quiet()
        out = self.plan3(watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_status_not_deliverable")
        plan = self.plan3(
            watch, deliver_statuses=("quiet",))
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged")
        self.assertFalse(receipt["fixed"])


if __name__ == "__main__":
    unittest.main()
