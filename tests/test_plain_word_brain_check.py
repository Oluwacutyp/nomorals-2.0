"""Plain-word brain validate + dry-run integration (PR35 seam)."""
import unittest
from types import SimpleNamespace

from nomorals.tools.plain_word import (brain_validate_dry_run,
                                       compile_intent, plain_word)
from tests.test_plain_word import SPECS

WORDS = "search memory for tide charts then summarise the results"


def composition(chain=("search_memory", "summarise_text"),
                found=True):
    def plan_chain(specs, goal, have=(), max_steps=6,
                   allow_derived=False, allow_widening=False):
        if not found:
            return {"ok": True, "found": False, "goal": goal,
                    "have": list(have), "gap": "no chain named"}
        return {"ok": True, "found": True, "goal": goal,
                "have": list(have), "plan_id": "plan-1",
                "steps": [{"tool": tool} for tool in chain]}
    return SimpleNamespace(plan_chain=plan_chain)


def execution(valid=True, ready=True, calls=None):
    def validate_receipt(receipt, specs):
        if calls is not None:
            calls.append("validate")
        return {"ok": True, "valid": valid,
                "plan_id": receipt["plan_id"],
                "findings": [] if valid else [{"kind": "drift"}],
                "text": "valid" if valid else "INVALID drift"}

    def dry_run(receipt, specs, caller_inputs=None, **policy):
        if calls is not None:
            calls.append("dry_run")
        return {"ok": True, "ready": ready,
                "dry_run_id": "dry-1", "invoked": [],
                "caller_input_names": {
                    tool: sorted(values)
                    for tool, values in caller_inputs.items()},
                "blockers": [] if ready else [
                    {"kind": "step_blocked",
                     "detail": "missing caller input"}],
                "policy": policy}
    return SimpleNamespace(validate_receipt=validate_receipt,
                           dry_run=dry_run)


class BrainCheckTests(unittest.TestCase):
    def plan(self):
        return compile_intent(WORDS, SPECS)

    def check(self, **kw):
        kw.setdefault("authorize", True)
        kw.setdefault("have", ["text.query"])
        kw.setdefault("composition_module", composition())
        kw.setdefault("execution_module", execution())
        return brain_validate_dry_run(self.plan(), SPECS, **kw)

    def test_ready_validate_then_dry_never_executes(self):
        calls = []
        out = self.check(execution_module=execution(calls=calls))
        self.assertEqual(out["status"],
                         "ready_for_brain_execution")
        self.assertEqual(calls, ["validate", "dry_run"])
        self.assertFalse(out["executed"])
        self.assertEqual(out["invoked"], [])
        self.assertEqual(out["goal"], "text.summary")
        self.assertTrue(out["brain_check_id"])

    def test_authorization_required_and_strict(self):
        out = self.check(authorize=False)
        self.assertEqual(out["status"], "awaiting_authorization")
        self.assertIsNone(out["validation"])
        self.assertFalse(self.check(authorize="yes")["ok"])

    def test_absent_composition_named_not_simulated(self):
        out = brain_validate_dry_run(
            self.plan(), SPECS, authorize=True,
            have=["text.query"],
            composition_module=SimpleNamespace(),
            execution_module=execution())
        # Injected empty module has no plan_chain: AttributeError
        # would be a defect, so absent means module None path.
        self.assertEqual(out["status"], "blocked")

    def test_chain_mismatch_refused_never_swapped(self):
        out = self.check(
            composition_module=composition(chain=("card_arena",)))
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(out["blockers"][0]["kind"],
                         "chain_mismatch")
        self.assertIsNone(out["validation"])

    def test_invalid_validation_skips_dry_run(self):
        calls = []
        out = self.check(execution_module=execution(
            valid=False, calls=calls))
        self.assertEqual(out["status"], "blocked_validation")
        self.assertEqual(calls, ["validate"])
        self.assertIsNone(out["dry_run"])

    def test_dry_run_blockers_named(self):
        out = self.check(execution_module=execution(ready=False))
        self.assertEqual(out["status"], "blocked_dry_run")
        self.assertEqual(out["blockers"][0]["kind"], "step_blocked")
        self.assertFalse(out["executed"])

    def test_policy_strict_and_unknown_refused(self):
        self.assertFalse(self.check(
            policy={"allow_money_cost": "yes"})["ok"])
        self.assertFalse(self.check(policy={"surprise": True})["ok"])
        out = self.check(policy={"allow_missing_caller_inputs": True})
        self.assertTrue(out["policy"]["allow_missing_caller_inputs"])

    def test_caller_values_not_echoed(self):
        plan = compile_intent(
            WORDS, SPECS, answers={"query": "secret-ish-value"})
        out = brain_validate_dry_run(
            plan, SPECS, authorize=True, have=["text.query"],
            composition_module=composition(),
            execution_module=execution())
        self.assertNotIn("secret-ish-value", repr(out))
        self.assertIn("query",
                      out["caller_input_names"]["search_memory"])

    def test_action_brain_check_absent_on_stack(self):
        out = plain_word(action="brain_check", text=WORDS,
                         specs=SPECS, authorize=True,
                         have=["text.query"])
        self.assertTrue(out["ok"])
        self.assertIn(out["status"],
                      {"blocked", "ready_for_brain_execution"})
        self.assertFalse(out["executed"])


if __name__ == "__main__":
    unittest.main()
