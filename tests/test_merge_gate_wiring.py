"""536/545/558 wiring: organs reachable through merge_gate tool."""

import json
import unittest

from nomorals.tools.merge_gate import MERGE_GATE_ACTIONS, merge_gate

HEAD = "a" * 40


def packet(verdicts, **over):
    base = {"repo": "Oluwacutyp/nomorals-2.0", "pr": 536,
            "author": "striker", "base_sha": "b" * 40,
            "head_sha": HEAD, "current_head_sha": HEAD,
            "files": ["nomorals/tools/merge_gate.py"],
            "test_command": "python3 -m unittest "
                            "tests.test_merge_gate_wiring",
            "tests_passed": 8, "tests_total": 8, "gate": True,
            "seed_fault_red": True, "ci_state": "queued",
            "claimed_level": "sandboxed",
            "live_proof_script": "merge_gate packet, expect eligible",
            "residuals": [], "verdicts": verdicts}
    base.update(over)
    return base


def verdict(seat, reviewer, grade):
    return {"seat": seat, "reviewer": reviewer, "grade": grade,
            "head_sha": HEAD}


class MergeGateWiringTests(unittest.TestCase):
    def test_status_names_organs_and_honesty_pins(self):
        r = merge_gate("status")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["actions"], list(MERGE_GATE_ACTIONS))
        self.assertFalse(r["merges"])
        self.assertFalse(r["gating_authorized"])
        self.assertFalse(r["live_proven"])

    def test_verdict_synthesis_author_excluded(self):
        ballots = json.dumps([
            {"seat": "author", "choice": "clear",
             "evidence": ["mine"]},
            {"seat": "seam", "choice": "clear",
             "evidence": ["packet"]},
            {"seat": "surface", "choice": "clear",
             "evidence": ["diff"]}])
        r = merge_gate("verdict", ballots=ballots,
                       author_seat="author", subject="wiring")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["result"]["verdict"], "decided")
        self.assertEqual(r["result"]["winner"], "clear")

    def test_packet_eligible_asserted_only(self):
        r = merge_gate("packet", packet=json.dumps(packet([
            verdict("seam", "Merlin", "clear"),
            verdict("surface", "Vrede", "clear")])))
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["result"]["eligible"], r)
        self.assertEqual(r["verified_facts"],
                         "not_supplied_asserted_only")
        self.assertEqual(r["result"]["max_level"], "sandboxed")

    def test_packet_live_claim_capped_without_verified(self):
        r = merge_gate("packet", packet=json.dumps(packet(
            [verdict("seam", "Merlin", "clear"),
             verdict("surface", "Vrede", "clear")],
            claimed_level="live_proven")))
        self.assertFalse(r["result"]["eligible"], r)

    def test_semantic_merge_disjoint_and_conflict(self):
        base = "def a():\n    return 1\n\n\ndef b():\n    return 2\n"
        ours = base.replace("return 1", "return 10")
        theirs = base.replace("return 2", "return 20")
        r = merge_gate("semantic_merge", base=base, ours=ours,
                       theirs=theirs)
        self.assertTrue(r["ok"], r)
        self.assertIn("return 10", r["result"]["merged"])
        self.assertIn("return 20", r["result"]["merged"])
        self.assertIsNone(r["written"])
        clash = merge_gate("semantic_merge", base=base, ours=ours,
                           theirs=base.replace("return 1",
                                               "return 99"))
        self.assertFalse(clash["ok"], clash)
        self.assertIsNone(clash["result"]["merged"])

    def test_debt_scan_and_ratchet(self):
        sources = json.dumps(
            {"a.py": "# TODO(@striker #536) wire it\nx = 1\n",
             "b.py": "# FIXME nobody owns this\ny = 2\n"})
        r = merge_gate("debt", sources=sources, today="2026-12-27")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["result"]["verdict"], "debt_found")
        self.assertEqual(
            r["result"]["denominator"]["markers_total"], 2)
        baseline = json.dumps({"ids": [], "recorded_at":
                               "2026-12-27", "exclusions": []})
        ratchet = merge_gate("debt_ratchet", sources=sources,
                             baseline=baseline,
                             today="2026-12-27")
        self.assertFalse(ratchet["ok"], ratchet)
        self.assertEqual(ratchet["result"]["verdict"],
                         "regression")

    def test_garbage_refused_by_field_never_echoed(self):
        secret = "token=supersecretvalue123"
        for kwargs, field in (
                ({"action": "nope"}, "action"),
                ({"action": "verdict", "ballots": secret},
                 "ballots"),
                ({"action": "packet", "packet": "[1]"}, "packet"),
                ({"action": "debt", "sources": "[]"}, "sources"),
                ({"action": "debt_ratchet", "sources": "{}",
                  "baseline": "junk"}, "baseline"),
                ({"action": 7}, "action")):
            r = merge_gate(**kwargs)
            self.assertFalse(r["ok"], r)
            self.assertEqual(r["field"], field, r)
            self.assertNotIn("supersecretvalue123", json.dumps(r))

    def test_registered_tool_reachable(self):
        from nomorals.tools.registry import ToolRegistry
        registry = ToolRegistry()
        registry.register_builtins()
        names = registry.names()
        self.assertIn("merge_gate", names)
        self.assertEqual(names.count("merge_gate"), 1)


if __name__ == "__main__":
    unittest.main()
