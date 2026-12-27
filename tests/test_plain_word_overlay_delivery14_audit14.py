"""Plain-word overlay delivery14 audit14 tests.

Delivery audit + audit-watch recount over PR752
delivery14 outputs/receipts, stacked on PR752.
Preserves census_credit none_overlay_audit_only
(overlay is NOT census credit), unknown never
zero-filled, present-or-null totals, envelope keys
re-derived, duplicate keys counted, forged claims
critical, sealed zero thresholds, fixed_claimed
False, ack != fixed, fixture != live, and
host_zero_ack present-or-null semantics. Library
dispatcher/spec only: not a registered census tool,
not claimed wired HTTP; delivery POST-only names
sender_not_injected over plain words.
"""
import copy
import importlib.util
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.tools.plain_word_examples import (  # noqa: E402
    ov14_audit, ov14_audit_spec, ov14_dispatch, ov14_watch,
    verify_ov14_audit, verify_ov14_watch)


def _delivery_case():
    path = Path(__file__).with_name(
        "test_plain_word_overlay_audit_watch_delivery14.py")
    spec = importlib.util.spec_from_file_location(
        "ov14_delivery14_helpers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cls = [v for k, v in vars(module).items()
           if k.endswith("Tests")][0]
    return cls()


class Ov14AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = _delivery_case()

    def chain(self):
        return self.case.delivery_chain10()

    def test_clean_audit_verify_spec_dispatch(self):
        watch, plan, receipt = self.chain()
        audit = ov14_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["census_credit"],
                         "none_overlay_audit_only")
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["ack_is_fixed"])
        self.assertFalse(audit["fixture_is_live"])
        self.assertIs(audit["host_zero_ack_present"], False)
        self.assertEqual(
            audit["host_zero_ack_receipts_total"], 0)
        self.assertEqual(audit["duplicate_receipt_id_total"], 0)
        self.assertEqual(
            audit["envelope_keys"]["receipt"],
            sorted(receipt))
        self.assertEqual(audit["envelope_keys"]["plan"],
                         sorted(plan))
        self.assertEqual(audit["envelope_keys"]["watch"],
                         sorted(watch))
        self.assertTrue(verify_ov14_audit(
            audit, [receipt], plan, watch)["ok"])
        spec = ov14_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["sealed_zero_thresholds"]
                         ["max_tampered"], 0)
        self.assertTrue(all(
            v for k, v in spec["sealed_zero_thresholds"].items()
            if k != "max_tampered"))
        out = ov14_dispatch(
            "audit overlay delivery14 receipts",
            receipts=[receipt], plan=plan, watch=watch)
        self.assertEqual(out["audit_id"], audit["audit_id"])
        self.assertNotIn("ops-secret-recipient",
                         json.dumps(audit))

    def test_empty_present_or_null_never_zero(self):
        watch, plan, _receipt = self.chain()
        audit = ov14_audit([], plan, watch)
        self.assertEqual(audit["status"], "attention")
        for key in ("acknowledged_chunks_total",
                    "attempts_total", "retry_attempts_total",
                    "dead_letter_chunks_total",
                    "nack_receipts_total",
                    "partial_receipts_total",
                    "ack_replay_receipts_total",
                    "unattempted_chunks_total",
                    "zero_ack_present", "zero_ack_receipts_total",
                    "host_zero_ack_present",
                    "host_zero_ack_receipts_total",
                    "duplicate_ack_hash_set_total",
                    "duplicate_host_acknowledged_total"):
            self.assertIsNone(audit[key], key)
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        watch_out = ov14_watch(None, [], plan, watch)
        self.assertEqual(watch_out["status"], "alert")
        self.assertEqual(
            watch_out["thresholds"]["max_tampered"], 0)
        self.assertTrue(verify_ov14_watch(
            watch_out, None, [], plan, watch)["ok"])

    def test_fixture_never_live(self):
        watch, plan, _receipt = self.chain()
        fixture = self.case.execute14(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            kind="fixture")
        self.assertEqual(fixture["status"],
                         "fixture_delivered", fixture)
        audit = ov14_audit([fixture], plan, watch)
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertFalse(audit["fixture_is_live"])
        # Fixture zero-ack semantics: verified fixture is
        # not host zero-ack.
        self.assertIs(audit["host_zero_ack_present"], False)
        out = ov14_watch(None, [fixture], plan, watch)
        self.assertEqual(out["status"], "alert")
        self.assertIn("fixture_delivery_present",
                      out["events"])

    def test_forged_claims_critical_envelope_no_echo(self):
        watch, plan, receipt = self.chain()
        forged = copy.deepcopy(receipt)
        forged["fixed"] = True
        forged["secret_token_marker"] = "boom-secret-marker"
        audit = ov14_audit([forged, forged], plan, watch)
        self.assertIn("ack_claimed_fixed", audit["findings"])
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])
        self.assertIn("envelope_keys_mismatch",
                      audit["critical_findings"])
        self.assertEqual(audit["fixed_claims_total"], 2)
        self.assertEqual(audit["envelope_mismatch_total"], 2)
        self.assertEqual(audit["duplicate_receipt_id_total"], 1)
        self.assertTrue(audit["forged_claims_present"])
        self.assertFalse(audit["fixed_claimed"])
        blob = json.dumps(audit)
        self.assertNotIn("boom-secret-marker", blob)
        self.assertNotIn("secret_token_marker", blob)
        fixture_forged = copy.deepcopy(receipt)
        fixture_forged["sender_kind"] = "fixture"
        audit2 = ov14_audit([fixture_forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit2["critical_findings"])
        self.assertEqual(
            audit2["fixture_live_claims_total"], 1)

    def test_duplicate_ack_and_host_counted(self):
        watch, plan, receipt = self.chain()
        replay = self.case.execute14(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        audit = ov14_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertGreaterEqual(
            audit["duplicate_ack_hash_set_total"], 1)
        self.assertEqual(
            audit["duplicate_host_acknowledged_total"], 1)
        out = ov14_watch(None, [receipt, replay], plan, watch)
        self.assertEqual(out["status"], "alert")

    def test_tamper_softened_verify_refuses(self):
        watch, plan, receipt = self.chain()
        audit = ov14_audit([receipt], plan, watch)
        softened = copy.deepcopy(audit)
        softened["host_zero_ack_present"] = None
        out = verify_ov14_audit(
            softened, [receipt], plan, watch)
        self.assertFalse(out["ok"])
        self.assertIn("host_zero_ack_present_mismatch",
                      out["reasons"])
        extra = copy.deepcopy(audit)
        extra["unknown_secret_key"] = "boom-secret-marker"
        out2 = verify_ov14_audit(extra, [receipt], plan, watch)
        self.assertFalse(out2["ok"])
        self.assertNotIn("boom-secret-marker", json.dumps(out2))
        self.assertNotIn("unknown_secret_key",
                         json.dumps(out2))
        tampered = copy.deepcopy(receipt)
        tampered["acknowledged_chunks"] = 0
        audit3 = ov14_audit([tampered], plan, watch)
        self.assertIn("receipt_tampered",
                      audit3["critical_findings"])
        self.assertIsNone(audit3["zero_ack_present"])

    def test_watch_changed_quiet_forged_quiet(self):
        watch, plan, receipt = self.chain()
        prev = ov14_audit([], plan, watch)
        changed = ov14_watch(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed",
                         changed)
        self.assertTrue(verify_ov14_watch(
            changed, prev, [receipt], plan, watch)["ok"])
        quiet = ov14_watch(changed["current_audit"],
                           [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed_claimed"])
        forged = copy.deepcopy(changed)
        forged["status"] = "quiet"
        forged["events"] = ["no_change"]
        out = verify_ov14_watch(
            forged, prev, [receipt], plan, watch)
        self.assertFalse(out["ok"])
        bad_prev = copy.deepcopy(prev)
        bad_prev["fixed_claimed"] = True
        refused = ov14_watch(bad_prev, [receipt], plan, watch)
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(refused["error_kind"],
                         "previous_audit_tampered")

    def test_thresholds_strict_named(self):
        watch, plan, receipt = self.chain()
        for kwargs, kind in (
                ({"max_tampered": True},
                 "max_tampered_not_int"),
                ({"max_tampered": -1},
                 "max_tampered_negative"),
                ({"max_tampered": 999},
                 "max_tampered_cap_exceeded"),
                ({"require_no_zero_ack_delivery": 1},
                 "require_no_zero_ack_delivery_must_be_bool"),
                ({"require_no_host_zero_ack_delivery": 0},
                 "require_no_host_zero_ack_delivery"
                 "_must_be_bool")):
            out = ov14_watch(None, [receipt], plan, watch,
                             **kwargs)
            self.assertEqual(out["status"], "refused", out)
            self.assertEqual(out["error_kind"], kind)
        capped = ov14_audit([receipt] * 65, plan, watch)
        self.assertEqual(capped["error_kind"],
                         "receipt_count_cap_exceeded")

    def test_zero_ack_unattempted_nack_dead_letter(self):
        watch, plan, _receipt = self.chain()

        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")

        failed = self.case.execute14(plan, watch, raiser)
        audit = ov14_audit([failed], plan, watch)
        self.assertTrue(audit["zero_ack_present"])
        self.assertTrue(audit["host_zero_ack_present"])
        self.assertEqual(
            audit["host_zero_ack_receipts_total"], 1)
        self.assertIn("nack_present", audit["findings"])
        if failed["chunk_count"] > failed["attempted_chunks"]:
            self.assertIn("unattempted_chunks_present",
                          audit["findings"])
            self.assertEqual(
                audit["unattempted_chunks_total"],
                failed["chunk_count"]
                - failed["attempted_chunks"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = ov14_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert")
        self.assertIn("host_zero_ack_present", out["events"])

    def test_dispatch_register_endpoint_honesty(self):
        spec = ov14_dispatch("overlay delivery14 audit spec")
        self.assertEqual(spec["register"],
                         "not_registered_no_census_credit")
        self.assertEqual(spec["endpoint_wiring"],
                         "library_only_not_wired_http")
        self.assertEqual(spec["endpoints"]["POST delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["census_credit"],
                         "none_overlay_audit_only")
        self.assertFalse(spec["fixed_claimed"])
        delivery = ov14_dispatch("deliver overlay delivery14")
        self.assertEqual(delivery["error_kind"],
                         "sender_not_injected")
        self.assertFalse(delivery["external_send_performed"])
        unknown = ov14_dispatch("boom-secret-marker phrase")
        self.assertEqual(unknown["error_kind"],
                         "unknown_plain_word")
        self.assertNotIn("boom-secret-marker",
                         json.dumps(unknown))
        missing = ov14_dispatch(
            "audit overlay delivery14 receipts")
        self.assertEqual(missing["error_kind"],
                         "dispatch_inputs_missing")


if __name__ == "__main__":
    unittest.main()
