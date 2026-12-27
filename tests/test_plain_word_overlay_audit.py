"""Plain-word overlay audit tests (PR130 successor).

Deterministic audit receipt over the 195-tool curated
overlay: shape, diversity flags, cross-tool collisions as
hashes, caps refuse named, verify re-derives. No census
credit is claimed by the audit.
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.tools.plain_word_examples import (  # noqa: E402
    PLAIN_WORD_EXAMPLES, overlay_audit, verify_overlay_audit)


class OverlayAuditTests(unittest.TestCase):
    def test_live_overlay_shape(self):
        out = overlay_audit()
        self.assertEqual(out["tools"], 195)
        self.assertEqual(out["tools"], len(PLAIN_WORD_EXAMPLES))
        self.assertEqual(
            out["utterances"],
            sum(len(v) for v in PLAIN_WORD_EXAMPLES.values()))
        self.assertEqual(
            sum(out["forms"].values()), out["utterances"])
        self.assertEqual(out["invalid_entries"], 0)
        self.assertEqual(
            out["census_credit"], "none_overlay_audit_only")
        self.assertFalse(out["external_send_performed"])
        self.assertEqual(len(out["audit_id"]), 64)

    def test_deterministic_and_verify_roundtrip(self):
        first, second = overlay_audit(), overlay_audit()
        self.assertEqual(first, second)
        checked = verify_overlay_audit(first)
        self.assertTrue(checked["ok"], checked)
        self.assertEqual(checked["audit_id"], first["audit_id"])

    def test_collision_reported_as_hash(self):
        out = overlay_audit({
            "alpha": ("open the thing please now",
                      "can you open that thing"),
            "beta": ("open the thing please now",
                     "how do i open this thing")})
        self.assertEqual(out["status"], "attention")
        self.assertEqual(out["collision_count"], 1)
        self.assertEqual(
            out["collisions"][0]["tools"], ["alpha", "beta"])
        self.assertNotIn("open the thing",
                         str(out["collisions"]))

    def test_single_form_flagged(self):
        out = overlay_audit({"alpha": ("open it now please",
                                       "open it again please")})
        self.assertEqual(out["flagged_tool_count"], 1)
        self.assertIn("single_form",
                      out["flagged_tools"][0]["flags"])
        self.assertFalse(out["ok"])

    def test_caps_refuse_named_never_clamp(self):
        self.assertEqual(
            overlay_audit(max_tools=0)["error_kind"],
            "audit_cap_not_positive_int")
        self.assertEqual(
            overlay_audit(max_tools=True)["error_kind"],
            "audit_cap_not_positive_int")
        self.assertEqual(
            overlay_audit(max_tools=99999)["error_kind"],
            "max_tools_cap_exceeded")
        self.assertEqual(
            overlay_audit(max_tools=3)["error_kind"],
            "tool_count_cap_exceeded")
        self.assertEqual(
            overlay_audit({"a": tuple("x%d y" % i
                                      for i in range(5))},
                          max_utterances_per_tool=4)["error_kind"],
            "utterances_per_tool_cap_exceeded")
        self.assertEqual(
            overlay_audit(examples=[("a",)])["error_kind"],
            "examples_not_mapping")

    def test_invalid_entries_counted_not_hidden(self):
        out = overlay_audit({"good": ("open it please now",
                                      "can you open it"),
                             "bad": "not-a-tuple",
                             "empty": ()})
        self.assertEqual(out["invalid_entries"], 2)
        self.assertEqual(out["status"], "attention")

    def test_verify_tamper_matrix(self):
        out = overlay_audit()
        for mutate in (
                lambda r: r.update(tools=1),
                lambda r: r.update(flagged_tools=[{"tool": "x", "flags": ["single_form"]}]),
                lambda r: r.update(census_credit="full"),
                lambda r: r.update(external_send_performed=True),
                lambda r: r.update(audit_id="0" * 64),
                lambda r: r.update(surprise="x")):
            forged = copy.deepcopy(out)
            mutate(forged)
            self.assertFalse(
                verify_overlay_audit(forged)["ok"], forged)
        self.assertFalse(verify_overlay_audit("nope")["ok"])

    def test_verify_stale_against_changed_overlay(self):
        before = overlay_audit({"a": ("open it please now",
                                      "can you open it")})
        checked = verify_overlay_audit(
            before, examples={"a": ("close it please now",
                                    "can you close it"),
                              "b": ("open that please now",
                                    "can you open that")})
        self.assertFalse(checked["ok"])

    def test_worst_overlap_bounded_sorted(self):
        out = overlay_audit()
        worst = out["worst_overlap"]
        self.assertLessEqual(len(worst), 10)
        values = [r["mean_pairwise_overlap"] for r in worst]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertIsNotNone(out["mean_overlap"])

    def test_audit_does_not_mutate_overlay(self):
        before = {k: tuple(v)
                  for k, v in PLAIN_WORD_EXAMPLES.items()}
        overlay_audit()
        self.assertEqual(
            {k: tuple(v) for k, v in PLAIN_WORD_EXAMPLES.items()},
            before)


if __name__ == "__main__":
    unittest.main()
