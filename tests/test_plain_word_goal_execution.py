"""Plain-word authorized goal execution receipt (PR41 seam)."""
import unittest
from types import SimpleNamespace

from nomorals.tools.plain_word import (authorized_goal_execution,
                                       compile_intent, plain_word)
from tests.test_plain_word import SPECS
from tests.test_plain_word_brain_check import composition, execution

WORDS = "search memory for tide charts then summarise the results"
CHAIN = ["search_memory", "summarise_text"]


def goal_module(source="brain", status="completed", malformed=False,
                raises=False, seen=None):
    def plan_goal(specs, goal, have=(), brain_chain=None,
                  max_steps=6, allow_derived=False,
                  allow_widening=False):
        chain = list(brain_chain or []) if source == "brain" \
            else ["card_arena"]
        return {"ok": True, "found": True, "goal": goal,
                "source": source, "goal_plan_id": "goal-plan-1",
                "findings": [],
                "plan": {"plan_id": "plan-1",
                         "steps": [{"tool": t} for t in chain]}}

    def execute_goal(specs, goal, runner=None, have=(),
                     brain_chain=None, store=None,
                     caller_inputs=None, prior_execution=None,
                     allow_replay=False, max_steps=6,
                     allow_derived=False, allow_widening=False,
                     **policy):
        if seen is not None:
            seen.update({"caller_inputs": caller_inputs,
                         "policy": policy, "chain": brain_chain})
        executed = []
        for tool in brain_chain:
            runner(tool, {"tool": tool}, frozenset(have),
                   (caller_inputs or {}).get(tool) or {})
            executed.append(tool)
            if status == "failed":
                break
        if raises:
            raise RuntimeError("boom secret-ish-value")
        out = {"ok": True, "status": status, "goal": goal,
               "source": source, "goal_plan_id": "goal-plan-1",
               "plan_id": "plan-1",
               "goal_execution_id": "goal-exec-1",
               "execution_id": "exec-1",
               "executed": executed,
               "goal_reached": status == "completed",
               "artifacts": list(have) + ["text.summary"],
               "learned": {"learned_id": "learned-1"},
               "findings": [],
               "plan": {"plan_id": "plan-1", "steps": [
                   {"tool": t} for t in brain_chain]}}
        if malformed:
            out["goal_execution_id"] = None
        return out

    return SimpleNamespace(plan_goal=plan_goal,
                           execute_goal=execute_goal)


class GoalExecutionTests(unittest.TestCase):
    def plan(self, **kw):
        return compile_intent(WORDS, SPECS, **kw)

    def run_goal(self, runner=None, calls=None, **kw):
        if runner is None:
            def runner(tool, step, artifacts, inputs):
                if calls is not None:
                    calls.append(tool)
                return {"ok": True, "output": "secret-ish-value"}
        kw.setdefault("authorize", True)
        kw.setdefault("have", ["text.query"])
        kw.setdefault("composition_module", composition())
        kw.setdefault("execution_module", execution())
        kw.setdefault("goal_module", goal_module())
        return authorized_goal_execution(
            self.plan(), SPECS, runner=runner, **kw)

    def test_ready_executes_exact_chain_receipt_bound(self):
        calls, seen = [], {}
        out = self.run_goal(
            calls=calls, goal_module=goal_module(seen=seen),
            policy={"allow_missing_caller_inputs": True})
        self.assertEqual(out["status"], "completed")
        self.assertEqual(calls, CHAIN)
        self.assertEqual(out["runner_calls"], CHAIN)
        self.assertEqual(out["executed_tools"], CHAIN)
        self.assertTrue(out["executed"])
        self.assertTrue(out["goal_reached"])
        self.assertEqual(out["goal_execution_id"], "goal-exec-1")
        self.assertEqual(out["learned_id"], "learned-1")
        self.assertTrue(out["goal_receipt_id"])
        self.assertTrue(out["brain_check_id"])
        self.assertEqual(seen["chain"], CHAIN)
        self.assertTrue(
            seen["policy"]["allow_missing_caller_inputs"])
        self.assertNotIn("secret-ish-value", repr(out))

    def test_authorization_required_and_strict(self):
        calls = []
        out = self.run_goal(calls=calls, authorize=False)
        self.assertEqual(out["status"], "awaiting_authorization")
        self.assertEqual(calls, [])
        self.assertFalse(out["runner_called"])
        self.assertFalse(self.run_goal(authorize="yes")["ok"])
        self.assertFalse(self.run_goal(allow_replay="yes")["ok"])

    def test_no_runner_awaits_brain_never_executes(self):
        out = authorized_goal_execution(
            self.plan(), SPECS, runner=None, authorize=True,
            have=["text.query"],
            composition_module=composition(),
            execution_module=execution(),
            goal_module=goal_module())
        self.assertEqual(out["status"], "awaiting_brain_runner")
        self.assertEqual(out["blockers"][0]["kind"],
                         "runner_required")
        self.assertFalse(out["executed"])

    def test_brain_check_blocked_runner_never_called(self):
        calls = []
        out = self.run_goal(
            calls=calls, execution_module=execution(ready=False))
        self.assertEqual(out["status"], "blocked_dry_run")
        self.assertEqual(calls, [])

    def test_goal_module_absent_runner_never_called(self):
        calls = []
        out = self.run_goal(calls=calls,
                            goal_module=SimpleNamespace())
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(out["blockers"][0]["kind"],
                         "composition_goal_absent")
        self.assertEqual(calls, [])

    def test_deterministic_replan_refused_before_runner(self):
        calls = []
        out = self.run_goal(
            calls=calls,
            goal_module=goal_module(source="deterministic"))
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(out["blockers"][0]["kind"],
                         "goal_chain_not_exact")
        self.assertEqual(calls, [])
        self.assertFalse(out["runner_called"])

    def test_failed_execution_named_not_completed(self):
        out = self.run_goal(
            goal_module=goal_module(status="failed"))
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["executed_tools"], ["search_memory"])
        self.assertFalse(out["goal_reached"])
        self.assertEqual(out["blockers"][0]["kind"],
                         "goal_not_completed")

    def test_execution_error_message_withheld(self):
        out = self.run_goal(goal_module=goal_module(raises=True))
        self.assertEqual(out["status"], "execution_error")
        self.assertTrue(out["runner_called"])
        self.assertNotIn("secret-ish-value", repr(out))
        self.assertIn("RuntimeError",
                      out["blockers"][0]["detail"])

    def test_malformed_receipt_success_not_claimed(self):
        out = self.run_goal(
            goal_module=goal_module(malformed=True))
        self.assertEqual(out["status"],
                         "blocked_malformed_receipt")
        self.assertTrue(out["runner_called"])
        self.assertFalse(out["goal_reached"])
        self.assertIsNone(out["goal_execution_id"])

    def test_action_goal_execution_never_executes_on_stack(self):
        out = plain_word(action="goal_execution", text=WORDS,
                         specs=SPECS, authorize=True,
                         have=["text.query"])
        self.assertTrue(out["ok"])
        self.assertIn(out["status"],
                      {"blocked", "awaiting_brain_runner"})
        self.assertFalse(out["executed"])
        self.assertFalse(out["runner_called"])
        self.assertFalse(plain_word(action="execute",
                                    specs=SPECS)["ok"])
        again = plain_word(action="goal_execution", text=WORDS,
                           specs=SPECS, authorize=True,
                           have=["text.query"])
        self.assertEqual(out["goal_receipt_id"],
                         again["goal_receipt_id"])


if __name__ == "__main__":
    unittest.main()
