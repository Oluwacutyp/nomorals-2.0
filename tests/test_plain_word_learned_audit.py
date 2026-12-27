"""Plain-word learned-chain reuse audit (PR41 seam)."""
import copy
import unittest
from types import SimpleNamespace

from nomorals.tools.plain_word import (
    compile_intent, learned_chain_reuse_audit, plain_word,
    plain_chain_spec_fingerprint)
from tests.test_plain_word import SPECS, spec

WORDS = "search memory for tide charts then summarise the results"
CHAIN = ["search_memory", "summarise_text"]


def entry(**overrides):
    row = {
        "learned_id": "learned-1", "chain": list(CHAIN),
        "goal": "text.summary", "have": ["text.query"],
        "status": "completed", "goal_reached": True,
        "successes": 3, "failures": 0,
        "goal_execution_id": "goal-exec-1",
        "execution_id": "exec-1", "plan_id": "plan-1",
        "spec_fingerprint": plain_chain_spec_fingerprint(
            SPECS, CHAIN),
    }
    row.update(overrides)
    return row


class LearnedAuditTests(unittest.TestCase):
    def plan(self):
        return compile_intent(WORDS, SPECS)

    def audit(self, store, **kw):
        kw.setdefault("have", ["text.query"])
        return learned_chain_reuse_audit(
            self.plan(), SPECS, learned_store=store, **kw)

    def kinds(self, out, index=0):
        return {b["kind"] for b in
                out["candidates"][index]["blockers"]}

    def test_exact_completed_candidate_reusable_for_brain_check(self):
        out = self.audit({"entries": [entry()]})
        self.assertEqual(out["status"], "reusable_candidate")
        self.assertEqual(out["reusable_learned_ids"], ["learned-1"])
        self.assertTrue(out["candidates"][0]["reusable"])
        self.assertFalse(out["executed"])
        self.assertFalse(out["reuse_authorized"])
        self.assertEqual(out["invoked"], [])

    def test_spec_drift_and_missing_fingerprint_block(self):
        drift = self.audit([entry(spec_fingerprint="old")])
        self.assertIn("spec_drift", self.kinds(drift))
        missing = entry()
        del missing["spec_fingerprint"]
        out = self.audit([missing])
        self.assertIn("spec_drift_unproven", self.kinds(out))
        changed = copy.deepcopy(SPECS)
        changed[0]["parameters"]["limit"] = "int"
        out = learned_chain_reuse_audit(
            self.plan(), changed, learned_store=[entry()],
            have=["text.query"])
        self.assertIn("spec_drift", self.kinds(out))

    def test_chain_goal_have_mismatch_never_swapped(self):
        out = self.audit([entry(chain=["card_arena"],
                                goal="game.card",
                                have=["game.player"])])
        self.assertTrue({"chain_mismatch", "goal_mismatch",
                         "have_not_satisfied"} <= self.kinds(out))
        self.assertEqual(out["status"], "no_reusable_candidate")

    def test_only_completed_goal_reached_clean_record_teaches(self):
        for overrides, kind in (
                ({"status": "failed"}, "not_completed_goal_reached"),
                ({"goal_reached": False},
                 "not_completed_goal_reached"),
                ({"successes": 0}, "success_record_invalid"),
                ({"successes": True}, "success_record_invalid"),
                ({"failures": 1}, "failure_recorded"),
                ({"failures": -1}, "failure_record_invalid")):
            out = self.audit([entry(**overrides)])
            self.assertIn(kind, self.kinds(out), overrides)
            self.assertFalse(out["candidates"][0]["reusable"])

    def test_provenance_and_duplicate_identity_block(self):
        out = self.audit([entry(plan_id=None)])
        self.assertIn("provenance_missing", self.kinds(out))
        out = self.audit([entry(), entry()])
        self.assertEqual(out["reusable_count"], 0)
        self.assertIn("learned_id_duplicate", self.kinds(out))
        self.assertIn("learned_id_duplicate", self.kinds(out, 1))

    def test_stored_values_and_secrets_withheld_and_refused(self):
        out = self.audit([entry(caller_inputs={
            "search_memory": {"query": "secret-ish-value"}})])
        self.assertIn("values_present", self.kinds(out))
        self.assertNotIn("secret-ish-value", repr(out))
        out = self.audit([entry(metadata={"token": "abc123"})])
        self.assertIn("values_present", self.kinds(out))
        self.assertNotIn("abc123", repr(out))

    def test_store_shapes_absent_malformed_and_cap(self):
        self.assertEqual(self.audit(None)["status"], "store_absent")
        self.assertEqual(self.audit("junk")["status"],
                         "store_malformed")
        store = SimpleNamespace(snapshot=lambda: {"chains": [entry()]})
        self.assertEqual(self.audit(store)["status"],
                         "reusable_candidate")
        out = self.audit([entry(learned_id=f"l-{i}")
                          for i in range(501)])
        self.assertFalse(out["ok"])
        self.assertIn("cap 500", out["error"])

    def test_tampered_or_ambiguous_plan_blocks_reuse(self):
        plan = self.plan()
        plan["steps"][0]["tool"] = "card_arena"
        out = learned_chain_reuse_audit(
            plan, SPECS, learned_store=[entry()],
            have=["text.query"])
        self.assertEqual(out["status"], "blocked_plan")
        self.assertEqual(out["reusable_count"], 0)
        specs = [spec("alpha", "alpha things", {"query": "str"},
                      inputs=["text.query"],
                      outputs=["a.one", "a.two"])]
        plan = compile_intent("alpha things", specs)
        out = learned_chain_reuse_audit(
            plan, specs, learned_store=[], have=["text.query"])
        self.assertIn("goal_ambiguous",
                      {b["kind"] for b in out["plan_blockers"]})

    def test_action_learned_audit_never_executes_or_authorizes(self):
        out = plain_word(action="learned_audit", text=WORDS,
                         specs=SPECS, have=["text.query"],
                         learned_store=[entry()])
        self.assertEqual(out["status"], "reusable_candidate")
        self.assertFalse(out["executed"])
        self.assertFalse(out["reuse_authorized"])
        again = plain_word(action="learned_audit", text=WORDS,
                           specs=SPECS, have=["text.query"],
                           learned_store=[entry()])
        self.assertEqual(out["audit_id"], again["audit_id"])
        self.assertFalse(plain_word(action="reuse",
                                    specs=SPECS)["ok"])

    def test_near_candidates_ranked_with_named_blockers(self):
        out = self.audit([
            entry(learned_id="near", failures=2),
            entry(learned_id="exact")])
        self.assertEqual(out["entries_considered"], 2)
        self.assertEqual(out["reusable_learned_ids"], ["exact"])
        self.assertIn("failure_recorded", self.kinds(out))
        self.assertTrue(out["spec_fingerprint"])
        self.assertTrue(out["audit_id"])


if __name__ == "__main__":
    unittest.main()
