"""Plain-word learned-chain promotion/retirement proposals."""
import unittest

from nomorals.tools.plain_word import (
    compile_intent, learned_chain_lifecycle, plain_word)
from tests.test_plain_word import SPECS
from tests.test_plain_word_learned_audit import WORDS, entry

AS_OF = "2026-12-26T00:00:00Z"
FRESH = "2026-12-20T00:00:00Z"


class LearnedLifecycleTests(unittest.TestCase):
    def plan(self):
        return compile_intent(WORDS, SPECS)

    def lifecycle(self, store, **kw):
        kw.setdefault("have", ["text.query"])
        kw.setdefault("authorize", True)
        kw.setdefault("as_of", AS_OF)
        return learned_chain_lifecycle(
            self.plan(), SPECS, learned_store=store, **kw)

    def decision(self, out, index=0):
        return out["decisions"][index]["decision"]

    def kinds(self, out, index=0):
        return {r["kind"] for r in out["decisions"][index]["reasons"]}

    def test_promotion_earned_but_never_applied_or_authorized(self):
        out = self.lifecycle([entry(last_success_at=FRESH)])
        self.assertEqual(out["status"], "proposal_ready")
        self.assertEqual(self.decision(out), "promote_preferred")
        self.assertTrue(out["authorized_for_applier"])
        self.assertTrue(out["approval_required"])
        self.assertFalse(out["applied"])
        self.assertFalse(out["store_mutated"])
        self.assertFalse(out["promotion_authorized"])
        self.assertFalse(out["reuse_authorized"])
        self.assertFalse(out["executed"])
        self.assertEqual(out["invoked"], [])

    def test_preview_without_authorize_is_not_actionable(self):
        out = self.lifecycle([entry(last_success_at=FRESH)],
                             authorize=False)
        self.assertEqual(out["status"], "proposal_preview")
        self.assertFalse(out["decisions"][0]["actionable"])
        self.assertFalse(out["decisions"][0]["applied"])

    def test_below_threshold_and_freshness_unproven_keep(self):
        out = self.lifecycle([entry(successes=2,
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "keep_candidate")
        self.assertIn("below_promotion_threshold", self.kinds(out))
        out = self.lifecycle([entry()])
        self.assertEqual(self.decision(out), "keep_candidate")
        self.assertIn("freshness_unproven", self.kinds(out))
        out = self.lifecycle([entry(last_success_at=FRESH)],
                             as_of=None)
        self.assertIn("freshness_unproven", self.kinds(out))

    def test_spec_drift_and_stale_retire(self):
        out = self.lifecycle([entry(spec_fingerprint="old",
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "retire")
        self.assertIn("spec_drift", self.kinds(out))
        out = self.lifecycle([entry(
            last_success_at="2025-01-01T00:00:00Z")])
        self.assertEqual(self.decision(out), "retire")
        self.assertIn("stale", self.kinds(out))

    def test_failure_record_retires_or_quarantines(self):
        out = self.lifecycle([entry(successes=5, failures=2,
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "retire")
        self.assertIn("failure_record", self.kinds(out))
        out = self.lifecycle([entry(successes=2, failures=2,
                                    last_success_at=FRESH)],
                             policy={"retire_min_failures": 9})
        self.assertEqual(self.decision(out), "retire")
        out = self.lifecycle([entry(successes=5, failures=1,
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "quarantine")
        self.assertIn("failure_recorded", self.kinds(out))

    def test_values_duplicate_provenance_quarantine_withheld(self):
        out = self.lifecycle([entry(
            caller_inputs={"q": "secret-ish-value"},
            last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "quarantine")
        self.assertNotIn("secret-ish-value", repr(out))
        out = self.lifecycle([entry(last_success_at=FRESH),
                              entry(last_success_at=FRESH)])
        self.assertEqual(out["decision_counts"], {"quarantine": 2})
        out = self.lifecycle([entry(plan_id=None,
                                    last_success_at=FRESH)])
        self.assertIn("provenance_missing", self.kinds(out))

    def test_plan_mismatch_is_not_global_retirement(self):
        out = self.lifecycle([entry(chain=["card_arena"],
                                    goal="game.card",
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "not_applicable")
        self.assertIn("plan_mismatch", self.kinds(out))
        self.assertFalse(out["retirement_authorized"])

    def test_future_and_malformed_timestamps_quarantine(self):
        out = self.lifecycle([entry(
            last_success_at="2027-01-01T00:00:00Z")])
        self.assertEqual(self.decision(out), "quarantine")
        self.assertIn("timestamp_future", self.kinds(out))
        out = self.lifecycle([entry(last_success_at="soon")])
        self.assertIn("timestamp_malformed", self.kinds(out))
        out = self.lifecycle([entry(last_success_at=FRESH)],
                             as_of="2026-12-26")
        self.assertFalse(out["ok"])

    def test_policy_and_authorize_strict(self):
        for policy in ({"unknown": 1},
                       {"promote_min_successes": True},
                       {"promote_min_successes": 0},
                       {"max_failure_rate": 2},
                       {"max_failure_rate": "0.5"}, []):
            out = self.lifecycle([entry(last_success_at=FRESH)],
                                 policy=policy)
            self.assertFalse(out["ok"], policy)
        out = self.lifecycle([entry(last_success_at=FRESH)],
                             authorize="true")
        self.assertFalse(out["ok"])
        out = self.lifecycle([entry(successes=2,
                                    last_success_at=FRESH)],
                             policy={"promote_min_successes": 2})
        self.assertEqual(self.decision(out), "promote_preferred")

    def test_action_deterministic_and_blocked_plan_no_promotion(self):
        kw = dict(action="learned_lifecycle", text=WORDS,
                  specs=SPECS, have=["text.query"], authorize=True,
                  as_of=AS_OF,
                  learned_store=[entry(last_success_at=FRESH)])
        out = plain_word(**kw)
        self.assertEqual(self.decision(out), "promote_preferred")
        self.assertEqual(out["lifecycle_id"],
                         plain_word(**kw)["lifecycle_id"])
        plan = self.plan()
        plan["steps"][0]["tool"] = "card_arena"
        out = learned_chain_lifecycle(
            plan, SPECS, learned_store=[entry(
                last_success_at=FRESH)],
            have=["text.query"], authorize=True, as_of=AS_OF)
        self.assertEqual(out["status"], "blocked_plan")
        self.assertNotEqual(self.decision(out), "promote_preferred")
        self.assertEqual(self.lifecycle(None)["status"],
                         "store_absent")


if __name__ == "__main__":
    unittest.main()
