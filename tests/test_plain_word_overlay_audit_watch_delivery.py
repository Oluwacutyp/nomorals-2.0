"""Plain-word overlay audit watch delivery tests (PR165 successor).

Verified watch -> strict authorize plan (dedupe/cooldown) ->
injected sender only execution, ack hashes, fixture never
live proof, ack is not fixed, no census credit, verify binds
receipt to plan without re-sending.
"""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.tools.plain_word_examples import (  # noqa: E402
    execute_overlay_audit_watch_delivery, overlay_audit,
    overlay_audit_watch, plan_overlay_audit_watch_delivery,
    render_overlay_audit_watch_digest,
    verify_overlay_audit_watch_delivery,
    verify_overlay_audit_watch_delivery_receipt)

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


class OverlayAuditWatchDeliveryTests(unittest.TestCase):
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

    def test_host_ack_all_chunks_ack_not_fixed(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["census_credit"],
                         "none_overlay_audit_only")
        self.assertNotIn("ops-secret-recipient",
                         json.dumps(plan))
        seen = []

        def sender(text, index, count):
            seen.append((index, count, text))
            return {"ack_ref": f"ack-secret-{index}"}

        out = execute_overlay_audit_watch_delivery(
            plan, watch, authorize=True, sender=sender,
            sender_kind="host", now=10000.0)
        self.assertEqual(out["status"], "sender_acknowledged")
        self.assertTrue(out["external_send_performed"])
        self.assertFalse(out["fixed"])
        self.assertEqual(
            "".join(t for _i, _c, t in seen),
            render_overlay_audit_watch_digest(watch))
        self.assertNotIn("ack-secret", json.dumps(out))
        checked = verify_overlay_audit_watch_delivery_receipt(
            out, plan, watch)
        self.assertTrue(checked["ok"], checked)

    def test_fixture_sender_never_live_proof(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        out = execute_overlay_audit_watch_delivery(
            plan, watch, authorize=True,
            sender=lambda t, i, c: "fixture-ack",
            sender_kind="fixture", now=10000.0)
        self.assertEqual(out["status"], "fixture_delivered")
        self.assertEqual(out["proof_level"], "fixture")
        self.assertFalse(out["external_send_performed"])
        forged = dict(out, proof_level="sender_acknowledged",
                      external_send_performed=True)
        checked = verify_overlay_audit_watch_delivery_receipt(
            forged, plan, watch)
        self.assertFalse(checked["ok"])

    def test_strict_authorize_channel_caps(self):
        watch = self.alert_watch()
        for overrides, kind in [
                (dict(authorize=1), "authorize_must_be_bool"),
                (dict(authorize=False),
                 "delivery_not_authorized"),
                (dict(channel="sms"), "unknown_channel"),
                (dict(recipient_ref=""), "recipient_ref_invalid"),
                (dict(chunk_chars=8), "chunk_cap_below_minimum"),
                (dict(chunk_chars=2000), "chunk_cap_exceeded"),
                (dict(cooldown_s=-1), "cooldown_negative"),
                (dict(cooldown_s=90000), "cooldown_cap_exceeded"),
                (dict(deliver_statuses=("quiet",)),
                 "watch_status_not_deliverable")]:
            out = self.plan(watch, **overrides)
            self.assertEqual(out["error_kind"], kind, overrides)
            self.assertFalse(out["external_send_performed"])

    def test_dedupe_and_cooldown(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = execute_overlay_audit_watch_delivery(
            plan, watch, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        dup = plan_overlay_audit_watch_delivery(
            watch, receipt, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            now=20000.0)
        self.assertEqual(dup["error_kind"], "duplicate_delivery")
        # Different watch inside cooldown refuses; after, plans.
        prev = overlay_audit(COLLIDING)
        watch2 = overlay_audit_watch(prev, CLEAN)
        cool = plan_overlay_audit_watch_delivery(
            watch2, receipt, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            cooldown_s=3600.0, now=11000.0)
        self.assertEqual(cool["error_kind"],
                         "delivery_cooldown_active")
        later = plan_overlay_audit_watch_delivery(
            watch2, receipt, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            cooldown_s=3600.0, now=20000.0)
        self.assertEqual(later["status"], "planned")
        tampered = dict(receipt, fixed=True)
        out = plan_overlay_audit_watch_delivery(
            watch2, tampered, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient", now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("ops-secret", json.dumps(out))

    def test_tampered_watch_and_plan_sender_never_called(self):
        watch = self.alert_watch()
        forged = copy.deepcopy(watch)
        forged["events"] = []
        forged["api_key"] = "sk-secret-value"
        out = self.plan(forged)
        self.assertEqual(out["error_kind"],
                         "watch_receipt_tampered")
        self.assertNotIn("sk-secret", json.dumps(out))
        self.assertEqual(
            render_overlay_audit_watch_digest(forged), "")
        plan = self.plan(watch)
        bad_plan = copy.deepcopy(plan)
        bad_plan["event_count"] = 0
        calls = []
        out = execute_overlay_audit_watch_delivery(
            bad_plan, watch, authorize=True,
            sender=lambda t, i, c: calls.append(i) or "ack",
            sender_kind="host")
        self.assertEqual(out["error_kind"], "plan_tampered")
        self.assertEqual(calls, [])

    def test_sender_raise_partial_no_raw_error_echo(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        self.assertGreater(plan["chunk_count"], 1)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret-detail")
            return "ack-0"

        out = execute_overlay_audit_watch_delivery(
            plan, watch, authorize=True, sender=sender,
            sender_kind="host", now=10000.0)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["error_kind"], "sender_raised")
        self.assertEqual(out["proof_level"], "encoded")
        self.assertNotIn("boom-secret", json.dumps(out))
        checked = verify_overlay_audit_watch_delivery_receipt(
            out, plan, watch)
        self.assertTrue(checked["ok"], checked)

    def test_ack_shape_invalid_stops_no_echo(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        out = execute_overlay_audit_watch_delivery(
            plan, watch, authorize=True,
            sender=lambda t, i, c: {"ack_ref": "x",
                                    "token": "sk-secret"},
            sender_kind="host")
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["error_kind"], "ack_shape_invalid")
        self.assertNotIn("sk-secret", json.dumps(out))

    def test_verify_tamper_matrix(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        self.assertTrue(verify_overlay_audit_watch_delivery(
            plan, watch)["ok"])
        receipt = execute_overlay_audit_watch_delivery(
            plan, watch, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        for mutate in (
                lambda r: r.update(fixed=True),
                lambda r: r.update(event_count=0),
                lambda r: r.update(status="fixture_delivered"),
                lambda r: r.update(extra_key="sk-secret"),
                lambda r: r.update(
                    census_credit="full_credit")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = \
                verify_overlay_audit_watch_delivery_receipt(
                    forged, plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("sk-secret", json.dumps(checked))


if __name__ == "__main__":
    unittest.main()
