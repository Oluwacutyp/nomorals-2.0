"""OCR/capability slice2: deterministic_review + capability_gap
reachable through merge_gate (PR676/PR736 wiring)."""
import json
import unittest

from nomorals.tools.merge_gate import MERGE_GATE_ACTIONS, merge_gate

HEAD = "b" * 40
BASE = "a" * 40


def changeset(**over):
    req = {
        "base_sha": BASE, "head_sha": HEAD,
        "current_head_sha": HEAD,
        "files": [
            {"path": "src/a.py", "status": "modified",
             "additions": 3, "deletions": 1,
             "hunks": [{"new_start": 10,
                        "lines": ["x = 1", "y = compute(x)",
                                  "return y"]}]},
            {"path": "data/blob.xyz", "status": "added",
             "additions": 5, "deletions": 0},
        ],
        "rules": [{"id": "py", "pattern": "*.py",
                   "text": "python rules"}],
    }
    req.update(over)
    return json.dumps(req)


class ReviewPlanTests(unittest.TestCase):
    def test_actions_registered(self):
        for action in ("review_plan", "review_anchor",
                       "capability_solve", "capability_ledger"):
            self.assertIn(action, MERGE_GATE_ACTIONS)
        status = merge_gate(action="status")
        self.assertIn("deterministic_review", status["organs"])
        self.assertIn("capability_gap", status["organs"])

    def test_plan_partial_no_rule_named(self):
        out = merge_gate(action="review_plan", request=changeset())
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["status"], "partial")
        self.assertEqual(out["result"]["no_rule_match"],
                         ["data/blob.xyz"])

    def test_plan_stale_head_zero_packets(self):
        out = merge_gate(
            action="review_plan",
            request=changeset(current_head_sha="c" * 40))
        self.assertFalse(out["ok"])
        self.assertEqual(out["result"]["status"], "stale_head")
        self.assertEqual(out["result"]["packets"], [])

    def test_anchor_and_sibling_refused(self):
        plan = merge_gate(action="review_plan",
                          request=changeset())["result"]
        key = plan["packets"][0]["group_key"]
        comments = json.dumps([
            {"group_key": key, "path": "src/a.py",
             "existing_code": "y = compute(x)",
             "content": "check"}])
        out = merge_gate(action="review_anchor",
                         plan=json.dumps(plan), comments=comments,
                         head_sha=HEAD)
        self.assertTrue(out["ok"])
        self.assertEqual(
            out["result"]["anchored"][0]["start_line"], 11)
        sibling = json.dumps([
            {"group_key": key, "path": "src/a.py",
             "existing_code": "sibling only line",
             "content": "check"}])
        refused = merge_gate(action="review_anchor",
                             plan=json.dumps(plan),
                             comments=sibling, head_sha=HEAD)
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["result"]["refused"][0]["reason"],
                         "anchor_not_found_in_packet")


class CapabilityTests(unittest.TestCase):
    REQ = json.dumps({"capability": "voice_room",
                      "needs": ["audio_mix", "presence"]})

    def test_solve_build_then_compose_via_adapter(self):
        inv = json.dumps({"tool_names": ["mixer"],
                          "provides": {"mixer": ["audio_mix"]}})
        out = merge_gate(action="capability_solve",
                         request=self.REQ, inventory=inv)
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["verdict"],
                         "build_new_organ")
        self.assertEqual(out["result"]["missing_needs"],
                         ["presence"])
        inv2 = json.dumps({
            "tool_names": ["mixer", "presence_tool"],
            "provides": {"mixer": ["audio_mix"],
                         "presence_tool": ["presence"]}})
        out2 = merge_gate(action="capability_solve",
                          request=self.REQ, inventory=inv2)
        self.assertEqual(out2["result"]["verdict"],
                         "compose_from_existing")

    def test_solve_credential_honest_blocker(self):
        inv = json.dumps([
            {"name": "mixer", "provides": ["audio_mix", "presence"],
             "state": "registered", "trust": "trusted",
             "health": "ok", "credential": "missing"}])
        out = merge_gate(action="capability_solve",
                         request=self.REQ, inventory=inv)
        self.assertEqual(out["result"]["verdict"],
                         "honest_blocker")
        self.assertEqual(out["result"]["blocker"]["kind"],
                         "credential_missing")

    def test_ledger_regression_named(self):
        out = merge_gate(
            action="capability_ledger",
            baseline=json.dumps({"x": "compose_from_existing"}),
            current=json.dumps({"x": "honest_blocker"}))
        self.assertFalse(out["ok"])
        self.assertEqual(out["result"]["verdict"],
                         "ledger_regression")
        ok = merge_gate(
            action="capability_ledger",
            baseline=json.dumps({"x": "build_new_organ"}),
            current=json.dumps({"x": "compose_from_existing"}))
        self.assertTrue(ok["ok"])

    def test_garbage_by_field_secret_not_echoed(self):
        secret = "sk-live-1234567890abcdef"
        out = merge_gate(action="capability_solve",
                         request=self.REQ,
                         inventory='{"tool_names": ["' + secret)
        self.assertFalse(out["ok"])
        self.assertEqual(out["field"], "inventory")
        self.assertNotIn(secret, json.dumps(out))
        bad = merge_gate(action="review_plan", request="[]")
        self.assertEqual(bad["field"], "request")
        adapter = merge_gate(
            action="capability_solve", request=self.REQ,
            inventory=json.dumps(
                {"tool_names": ["mixer"],
                 "provides": {"ghost": ["audio_mix"]}}))
        self.assertEqual(adapter["field"], "inventory")


if __name__ == "__main__":
    unittest.main()
