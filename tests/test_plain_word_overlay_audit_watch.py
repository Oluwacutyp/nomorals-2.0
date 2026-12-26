"""Plain-word overlay audit watch tests (PR148 successor).

Previous audit receipt hash-verified, fresh audit re-derived,
closed movement events, alert/changed/quiet, verify
re-derives. No census credit, no external send.
"""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.tools.plain_word_examples import (  # noqa: E402
    PLAIN_WORD_EXAMPLES, overlay_audit, overlay_audit_watch,
    verify_overlay_audit_watch)

CLEAN = {"alpha_tool": ("open the alpha panel now please",
                        "can you show alpha settings today",
                        "alpha dashboard overview request"),
         "beta_tool": ("start the beta export job tonight",
                       "how do i run beta reports weekly",
                       "beta summary download please now")}


class OverlayAuditWatchTests(unittest.TestCase):
    def test_live_overlay_quiet_and_verify(self):
        prev = overlay_audit()
        out = overlay_audit_watch(prev)
        self.assertEqual(out["status"], "quiet", out)
        self.assertTrue(out["ok"])
        self.assertEqual(out["events"], [])
        self.assertEqual(out["previous_audit_id"],
                         prev["audit_id"])
        self.assertEqual(out["current_audit_id"],
                         prev["audit_id"])
        self.assertFalse(out["fixed"])
        self.assertEqual(out["census_credit"],
                         "none_overlay_audit_only")
        self.assertTrue(verify_overlay_audit_watch(
            out, prev)["ok"])

    def test_new_collision_alerts_hash_only(self):
        prev = overlay_audit(CLEAN)
        moved = copy.deepcopy(CLEAN)
        moved["beta_tool"] = moved["beta_tool"] + (
            CLEAN["alpha_tool"][0],)
        out = overlay_audit_watch(prev, moved)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("new_collision", out["events"])
        self.assertEqual(len(out["new_collision_hashes"]), 1)
        blob = json.dumps(out)
        self.assertNotIn(CLEAN["alpha_tool"][0], blob)
        self.assertTrue(verify_overlay_audit_watch(
            out, prev, moved)["ok"])

    def test_resolved_and_count_change_is_changed(self):
        collided = copy.deepcopy(CLEAN)
        collided["beta_tool"] = collided["beta_tool"] + (
            CLEAN["alpha_tool"][0],)
        prev = overlay_audit(collided)
        out = overlay_audit_watch(prev, CLEAN)
        self.assertEqual(out["status"], "changed", out)
        self.assertIn("resolved_collision", out["events"])
        self.assertIn("utterance_count_changed", out["events"])
        self.assertFalse(out["resolved"])

    def test_new_flagged_tool_alerts(self):
        prev = overlay_audit(CLEAN)
        moved = copy.deepcopy(CLEAN)
        moved["gamma_tool"] = ("same words here now",
                               "same words here now")
        out = overlay_audit_watch(prev, moved)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("new_flagged_tool", out["events"])
        self.assertEqual(out["new_flagged_tools"],
                         ["gamma_tool"])

    def test_tampered_previous_refused_no_echo(self):
        prev = overlay_audit(CLEAN)
        for mutate in (
                lambda r: r.update(tools=999),
                lambda r: r.update(census_credit="full"),
                lambda r: r.update(
                    external_send_performed=True),
                lambda r: r.update(
                    secret_token="hunter2-secret-value"),
                lambda r: r.update(audit_id="0" * 64)):
            forged = dict(prev)
            mutate(forged)
            out = overlay_audit_watch(forged, CLEAN)
            self.assertEqual(out["status"], "refused", out)
            self.assertEqual(
                out["error_kind"], "previous_receipt_tampered")
            self.assertNotIn("hunter2-secret-value",
                             json.dumps(out))
        self.assertEqual(overlay_audit_watch(
            "nope", CLEAN)["error_kind"],
            "previous_receipt_tampered")

    def test_threshold_caps_refuse_named(self):
        prev = overlay_audit(CLEAN)
        for bad, kind in (
                (-0.1, "overlap_threshold_negative"),
                (True, "overlap_threshold_not_finite_number"),
                (float("inf"),
                 "overlap_threshold_not_finite_number"),
                (2, "overlap_threshold_cap_exceeded")):
            out = overlay_audit_watch(
                prev, CLEAN, overlap_worsen_threshold=bad)
            self.assertEqual(out["error_kind"], kind, bad)
            self.assertFalse(out["external_send_performed"])

    def test_verify_tamper_matrix(self):
        prev = overlay_audit(CLEAN)
        moved = copy.deepcopy(CLEAN)
        moved["beta_tool"] = moved["beta_tool"] + (
            CLEAN["alpha_tool"][0],)
        out = overlay_audit_watch(prev, moved)
        for mutate in (
                lambda r: r.update(events=[]),
                lambda r: r.update(status="quiet"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(resolved=True),
                lambda r: r.update(census_credit="full"),
                lambda r: r.update(
                    external_send_performed=True),
                lambda r: r.update(watch_id="0" * 64),
                lambda r: r.update(surprise=1)):
            forged = dict(out)
            mutate(forged)
            self.assertFalse(verify_overlay_audit_watch(
                forged, prev, moved)["ok"], forged)
        self.assertFalse(verify_overlay_audit_watch(
            out, prev, CLEAN)["ok"])
        self.assertFalse(verify_overlay_audit_watch(
            "nope", prev, moved)["ok"])

    def test_deterministic_and_read_only(self):
        prev = overlay_audit()
        before = {k: tuple(v)
                  for k, v in PLAIN_WORD_EXAMPLES.items()}
        first = overlay_audit_watch(prev)
        second = overlay_audit_watch(prev)
        self.assertEqual(first, second)
        self.assertEqual(
            {k: tuple(v) for k, v in
             PLAIN_WORD_EXAMPLES.items()}, before)


if __name__ == "__main__":
    unittest.main()
