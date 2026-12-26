"""Plain-word overlay delivery audit + audit-watch tests.

Read-only audit over execute receipts (envelope/hash
recomputation, dedupe/cooldown, fixture-as-live and
ack-as-fixed critical, closed findings, secret refusal
no echo, census_credit none) plus audit-watch over
audit receipts with sealed thresholds; verify
re-derives exactly. Stacked on PR192.
"""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.tools.plain_word_examples import (  # noqa: E402
    audit_overlay_audit_watch_delivery,
    execute_overlay_audit_watch_delivery, overlay_audit,
    overlay_audit_watch, plan_overlay_audit_watch_delivery,
    verify_overlay_audit_watch_delivery_audit,
    verify_overlay_audit_watch_delivery_audit_watch,
    watch_overlay_audit_watch_delivery_audit)

CLEAN = {"alpha_tool": ("open the alpha panel now please",
                        "can you show alpha settings today",
                        "alpha dashboard overview request"),
         "beta_tool": ("start the beta export job tonight",
                       "how do i run beta reports weekly",
                       "beta summary download please now")}
COLLIDING = dict(CLEAN)
COLLIDING["gamma_tool"] = ("open the alpha panel now please",
                           "gamma unique phrasing here today",
                           "gamma other distinct request words")


class OverlayDeliveryAuditWatchTests(unittest.TestCase):
    def alert_watch(self):
        prev = overlay_audit(CLEAN)
        watch = overlay_audit_watch(prev, COLLIDING)
        self.assertEqual(watch["status"], "alert")
        return watch

    def plan(self, watch, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=64, now=10000.0)
        kwargs.update(overrides)
        return plan_overlay_audit_watch_delivery(
            watch, **kwargs)

    def host_receipt(self, plan, watch, now=10000.0,
                     ack="ack"):
        return execute_overlay_audit_watch_delivery(
            plan, watch, authorize=True,
            sender=lambda t, i, c: ack, sender_kind="host",
            now=now)

    def test_audit_clean_host_ack_not_fixed(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        audit = audit_overlay_audit_watch_delivery(
            [receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertEqual(audit["census_credit"],
                         "none_overlay_audit_only")
        self.assertEqual(audit["findings"], [])
        self.assertNotIn("ops-secret", json.dumps(audit))
        checked = verify_overlay_audit_watch_delivery_audit(
            audit, [receipt], plan, watch)
        self.assertTrue(checked["ok"], checked)

    def test_audit_fixture_only_and_claimed_live_critical(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        fixture = execute_overlay_audit_watch_delivery(
            plan, watch, authorize=True,
            sender=lambda t, i, c: "fixture-ack",
            sender_kind="fixture", now=10000.0)
        audit = audit_overlay_audit_watch_delivery(
            [fixture], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True,
                      fixed=True, api_key="sk-secret-value")
        audit = audit_overlay_audit_watch_delivery(
            [forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertNotIn("sk-secret", json.dumps(audit))

    def test_audit_partial_failed_and_empty(self):
        watch = self.alert_watch()
        plan = self.plan(watch)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret")
            return "ack-0"

        partial = execute_overlay_audit_watch_delivery(
            plan, watch, authorize=True, sender=sender,
            sender_kind="host", now=10000.0)
        audit = audit_overlay_audit_watch_delivery(
            [partial], plan, watch)
        self.assertIn("partial_delivery_present",
                      audit["findings"])
        self.assertNotIn("boom-secret", json.dumps(audit))
        empty = audit_overlay_audit_watch_delivery(
            [], plan, watch)
        self.assertEqual(empty["status"], "attention")
        self.assertIn("no_host_acknowledged_delivery",
                      empty["findings"])

    def test_audit_duplicate_and_cooldown_violation(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        first = self.host_receipt(plan, watch, ack="ack-a")
        second = self.host_receipt(
            plan, watch, now=11000.0, ack="ack-b")
        audit = audit_overlay_audit_watch_delivery(
            [first, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        dup = audit_overlay_audit_watch_delivery(
            [first, first], plan, watch)
        self.assertIn("duplicate_receipt_id", dup["findings"])

    def test_audit_caps_and_tampered_plan_refuse(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        out = audit_overlay_audit_watch_delivery(
            [{}] * 65, plan, watch)
        self.assertEqual(out["error_kind"],
                         "receipt_count_cap_exceeded")
        out = audit_overlay_audit_watch_delivery(
            "nope", plan, watch)
        self.assertEqual(out["error_kind"],
                         "receipts_not_a_list")
        bad = dict(plan, event_count=0)
        out = audit_overlay_audit_watch_delivery(
            [], bad, watch)
        self.assertEqual(out["error_kind"], "plan_tampered")
        self.assertEqual(out["census_credit"],
                         "none_overlay_audit_only")

    def test_audit_verify_tamper_matrix(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        audit = audit_overlay_audit_watch_delivery(
            [receipt], plan, watch)
        for mutate in (
                lambda a: a.update(status="attention"),
                lambda a: a.update(findings=["receipt_tampered"]),
                lambda a: a.update(fixed=True),
                lambda a: a.update(extra_key="sk-secret"),
                lambda a: a.update(
                    census_credit="full_credit")):
            forged = copy.deepcopy(audit)
            mutate(forged)
            checked = \
                verify_overlay_audit_watch_delivery_audit(
                    forged, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("sk-secret", json.dumps(checked))

    def test_audit_watch_baseline_change_and_alert(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        base = watch_overlay_audit_watch_delivery_audit(
            None, [], plan, watch)
        self.assertEqual(base["status"], "alert")
        self.assertIn("baseline", base["events"])
        self.assertIn("host_acknowledged_missing",
                      base["events"])
        self.assertEqual(base["census_credit"],
                         "none_overlay_audit_only")
        prev_audit = audit_overlay_audit_watch_delivery(
            [], plan, watch)
        gained = watch_overlay_audit_watch_delivery_audit(
            prev_audit, [receipt], plan, watch)
        self.assertEqual(gained["status"], "changed", gained)
        self.assertIn("host_acknowledged_gained",
                      gained["events"])
        checked = \
            verify_overlay_audit_watch_delivery_audit_watch(
                gained, prev_audit, [receipt], plan, watch)
        self.assertTrue(checked["ok"], checked)
        quiet = watch_overlay_audit_watch_delivery_audit(
            gained["current_audit"], [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet")
        self.assertEqual(quiet["events"], ["no_change"])

    def test_audit_watch_tampered_previous_and_thresholds(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        audit = audit_overlay_audit_watch_delivery(
            [receipt], plan, watch)
        forged = dict(audit, token="sk-secret-value")
        out = watch_overlay_audit_watch_delivery_audit(
            forged, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("sk-secret", json.dumps(out))
        for overrides, kind in [
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(max_tampered=True), "max_tampered_not_int"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool")]:
            out = watch_overlay_audit_watch_delivery_audit(
                audit, [receipt], plan, watch, **overrides)
            self.assertEqual(out["error_kind"], kind)
        good = watch_overlay_audit_watch_delivery_audit(
            audit, [receipt], plan, watch)
        softened = dict(good, status="alert",
                        thresholds={
                            "max_tampered": 64,
                            "require_host_acknowledged": False})
        checked = \
            verify_overlay_audit_watch_delivery_audit_watch(
                softened, audit, [receipt], plan, watch)
        self.assertFalse(checked["ok"])


if __name__ == "__main__":
    unittest.main()
