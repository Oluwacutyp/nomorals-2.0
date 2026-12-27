"""Wave 2 goal execution tests — fixture specs, fake runner."""

from __future__ import annotations

import copy
import json
import unittest
from types import SimpleNamespace

from nomorals.tools import composition as comp
from nomorals.tools import composition_goal as goal


def _spec(name, *, inputs=None, outputs=None, capability="",
          parameters=None, graph_extra=None):
    graph = dict(graph_extra or {})
    if inputs is not None:
        graph["inputs"] = inputs
    if outputs is not None:
        graph["outputs"] = outputs
    return SimpleNamespace(
        name=name, capability=capability, kind="io",
        parameters=parameters or {}, metadata={"graph": graph},
        annotations={}, needs_brain=False, output_schema=None,
        result_protocol="")


def _idem(value):
    return {"idempotency": value, "cost": ["local"],
            "latency": ["local"], "surfaces": ["brain"]}


SPECS = [
    _spec("fetch_text", outputs=["text.raw"],
          parameters={"url": {"type": "str"}},
          graph_extra=_idem("true")),
    _spec("zfetch_text", outputs=["text.raw"],
          parameters={"url": {"type": "str"}},
          graph_extra=_idem("true")),
    _spec("summarize", inputs=["text.raw"],
          outputs=["text.summary"], graph_extra=_idem("true")),
    _spec("publish", inputs=["text.summary"],
          outputs=["social.post"], graph_extra=_idem("false")),
    _spec("archive", inputs=["social.post"],
          outputs=["archive.record"], graph_extra=_idem("true")),
    _spec("image_gen", capability="media.gen",
          parameters={"prompt": {"type": "str"}}),
]
READY = {"allow_non_idempotent": True,
         "allow_unknown_idempotency": True}
CALLER = {"fetch_text": {"url": "https://example.invalid/x"}}
BRAIN = ["fetch_text", "summarize", "publish"]


def _runner(calls, fail_at=None):
    def run(tool, step, artifacts, caller):
        calls.append(tool)
        if tool == fail_at:
            return {"ok": False, "error": "boom"}
        return {"ok": True, "produces": step["produces"]}
    return run


class BrainPlanTests(unittest.TestCase):
    def test_valid_brain_chain_used_as_proposed(self):
        out = goal.plan_goal(SPECS, "social.post",
                             brain_chain="zfetch_text -> summarize"
                                         " -> publish")
        self.assertEqual(out["source"], "brain", out["findings"])
        self.assertEqual(
            [s["tool"] for s in out["plan"]["steps"]],
            ["zfetch_text", "summarize", "publish"])
        self.assertEqual(out["optimal_step_count"], 3)
        self.assertEqual(out["brain_step_count"], 3)
        self.assertTrue(out["found"])

    def test_invalid_brain_chain_named_and_replanned(self):
        out = goal.plan_goal(
            SPECS, "social.post",
            brain_chain=["publish", "summarize", "nope_tool"])
        self.assertEqual(out["source"], "deterministic")
        kinds = {f["kind"] for f in out["findings"]}
        self.assertIn("input_unsupplied", kinds)
        self.assertIn("tool_gone", kinds)
        self.assertIn("goal_not_produced", kinds)
        self.assertTrue(all(f["origin"] == "brain"
                            for f in out["findings"]))
        self.assertTrue(out["found"])

    def test_dead_duplicate_and_post_goal_steps_rejected(self):
        dead = goal.plan_goal(
            SPECS, "text.summary",
            brain_chain=["fetch_text", "zfetch_text", "summarize"])
        self.assertEqual(dead["source"], "deterministic")
        self.assertIn("redundant_step",
                      {f["kind"] for f in dead["findings"]})
        dup = goal.plan_goal(
            SPECS, "social.post",
            brain_chain=["fetch_text", "fetch_text",
                         "summarize", "publish"])
        self.assertIn("duplicate_tool",
                      {f["kind"] for f in dup["findings"]})
        post = goal.plan_goal(
            SPECS, "text.summary",
            brain_chain=["fetch_text", "summarize", "publish"])
        self.assertIn("goal_before_final",
                      {f["kind"] for f in post["findings"]})

    def test_derived_refusal_and_gap_and_garbage(self):
        derived = goal.plan_goal(SPECS, "media.artifact",
                                 brain_chain=["image_gen"],
                                 allow_derived=False)
        self.assertEqual(derived["source"], "deterministic")
        self.assertIn("derived_not_allowed",
                      {f["kind"] for f in derived["findings"]})
        gap = goal.plan_goal(SPECS, "quantum.widget",
                             brain_chain=["fetch_text"])
        self.assertFalse(gap["found"])
        self.assertEqual(gap["source"], "deterministic")
        self.assertEqual(
            goal.plan_goal(SPECS, "social.post",
                           brain_chain=42)["error_kind"],
            "bad_input")
        self.assertEqual(
            goal.plan_goal(SPECS, "")["error_kind"], "bad_input")
        self.assertEqual(
            goal.plan_goal(SPECS, "social.post",
                           max_steps=True)["error_kind"],
            "bad_input")

    def test_widening_brain_chain_only_when_explicit(self):
        refused = goal.plan_goal(
            SPECS, "text.summary", have=["text"],
            brain_chain=["summarize"])
        self.assertEqual(refused["source"], "deterministic")
        self.assertIn("input_unsupplied",
                      {f["kind"] for f in refused["findings"]})
        allowed = goal.plan_goal(
            SPECS, "text.summary", have=["text"],
            brain_chain=["summarize"], allow_widening=True)
        self.assertEqual(allowed["source"], "brain",
                         allowed["findings"])
        self.assertTrue(allowed["plan"]["widening_loss"])

    def test_already_have_brain_chain_redundant(self):
        out = goal.plan_goal(SPECS, "text.raw", have=["text.raw"],
                             brain_chain=["fetch_text"])
        self.assertEqual(out["source"], "already_have")
        self.assertIn("redundant_chain",
                      {f["kind"] for f in out["findings"]})


class ExecuteGoalTests(unittest.TestCase):
    def test_brain_goal_executes_and_learns(self):
        store = goal.LearnedChainStore()
        calls = []
        out = goal.execute_goal(
            SPECS, "social.post", runner=_runner(calls),
            brain_chain=BRAIN, store=store, caller_inputs=CALLER,
            **READY)
        self.assertEqual(out["status"], "completed", out)
        self.assertEqual(out["source"], "brain")
        self.assertEqual(calls, BRAIN)
        self.assertEqual(out["learned"]["chain"], BRAIN)
        self.assertEqual(out["learned"]["successes"], 1)
        self.assertEqual(len(out["goal_execution_id"]), 64)

    def test_learned_chain_reused_from_store(self):
        store = goal.LearnedChainStore()
        first = goal.execute_goal(
            SPECS, "social.post", runner=_runner([]),
            brain_chain=BRAIN, store=store, caller_inputs=CALLER,
            **READY)
        self.assertEqual(first["status"], "completed")
        calls = []
        second = goal.execute_goal(
            SPECS, "social.post", runner=_runner(calls),
            store=store, caller_inputs=CALLER, **READY)
        self.assertEqual(second["source"], "learned",
                         second["findings"])
        self.assertEqual(second["status"], "completed")
        self.assertEqual(second["learned"]["successes"], 2)
        self.assertEqual(calls, BRAIN)

    def test_blocked_and_gap_never_call_runner_or_learn(self):
        store = goal.LearnedChainStore()
        calls = []
        blocked = goal.execute_goal(
            SPECS, "social.post", runner=_runner(calls),
            brain_chain=BRAIN, store=store,
            caller_inputs=CALLER)
        self.assertEqual(blocked["status"], "blocked")
        gap = goal.execute_goal(
            SPECS, "quantum.widget", runner=_runner(calls),
            store=store)
        self.assertEqual(gap["status"], "gap")
        self.assertEqual(calls, [])
        self.assertEqual(store.snapshot()["entries"], [])

    def test_failure_counts_against_chain_then_not_reused(self):
        store = goal.LearnedChainStore()
        ok = goal.execute_goal(
            SPECS, "social.post", runner=_runner([]),
            brain_chain=BRAIN, store=store, caller_inputs=CALLER,
            **READY)
        self.assertEqual(ok["status"], "completed")
        failed = goal.execute_goal(
            SPECS, "social.post",
            runner=_runner([], fail_at="summarize"),
            store=store, caller_inputs=CALLER, **READY)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["learned"]["failures"], 1)
        planned = goal.plan_goal(SPECS, "social.post", store=store)
        self.assertEqual(planned["source"], "deterministic")
        self.assertIn(
            "failures_caught_successes",
            {f["kind"] for f in planned["findings"]})

    def test_secret_caller_value_never_echoed(self):
        secret = {"fetch_text": {"url": "https://x/?k=SECRET"}}
        out = goal.execute_goal(
            SPECS, "social.post", runner=_runner([]),
            brain_chain=BRAIN, store=goal.LearnedChainStore(),
            caller_inputs=secret, **READY)
        self.assertEqual(out["status"], "completed")
        self.assertNotIn("SECRET", json.dumps(out))

    def test_execute_goal_requires_runner(self):
        self.assertEqual(
            goal.execute_goal(SPECS, "social.post")["error_kind"],
            "bad_input")


class LearnedStoreTests(unittest.TestCase):
    def _learned(self):
        store = goal.LearnedChainStore()
        out = goal.execute_goal(
            SPECS, "social.post", runner=_runner([]),
            brain_chain=BRAIN, store=store, caller_inputs=CALLER,
            **READY)
        assert out["status"] == "completed", out
        return store, out

    def test_tampered_entry_rejected_and_replanned(self):
        store, _ = self._learned()
        entry = copy.deepcopy(store.lookup("social.post")[0])
        entry["chain"] = ["zfetch_text", "summarize", "publish"]
        verdict = goal.validate_learned(entry, SPECS)
        self.assertFalse(verdict["valid"])
        self.assertIn("learned_id_mismatch",
                      {f["kind"] for f in verdict["findings"]})
        planned = goal.plan_goal(SPECS, "social.post",
                                 learned=entry)
        self.assertEqual(planned["source"], "deterministic")

    def test_graph_drift_rejects_learned_chain(self):
        store, _ = self._learned()
        entry = store.lookup("social.post")[0]
        drifted = [s for s in SPECS if s.name != "summarize"]
        verdict = goal.validate_learned(entry, drifted)
        self.assertFalse(verdict["valid"])
        self.assertIn("tool_gone",
                      {f["kind"] for f in verdict["findings"]})
        planned = goal.plan_goal(drifted, "social.post",
                                 learned=entry)
        self.assertFalse(planned["found"])

    def test_learned_chain_redundant_under_superset_have(self):
        store, _ = self._learned()
        planned = goal.plan_goal(SPECS, "social.post",
                                 have=["text.raw"], store=store)
        self.assertEqual(planned["source"], "deterministic")
        self.assertIn("redundant_step",
                      {f["kind"] for f in planned["findings"]})
        self.assertEqual(planned["step_count"], 2)

    def test_snapshot_restore_round_trip_and_tamper_refused(self):
        store, _ = self._learned()
        snapshot = json.loads(json.dumps(store.snapshot()))
        restored = goal.LearnedChainStore.restore(snapshot)
        self.assertEqual(restored.lookup("social.post"),
                         store.lookup("social.post"))
        snapshot["entries"][0]["successes"] = "many"
        with self.assertRaises(ValueError):
            goal.LearnedChainStore.restore(snapshot)
        snapshot = store.snapshot()
        snapshot["entries"][0]["chain"] = ["publish"]
        with self.assertRaises(ValueError):
            goal.LearnedChainStore.restore(snapshot)

    def test_learn_chain_refusals(self):
        store, out = self._learned()
        plan = out["plan"]
        blocked = dict(out["execution"], status="blocked")
        self.assertEqual(goal.learn_chain(plan, blocked)
                         ["error_kind"], "not_learnable")
        mismatched = dict(out["execution"], plan_id="0" * 64)
        self.assertEqual(goal.learn_chain(plan, mismatched)
                         ["error_kind"], "not_learnable")
        self.assertEqual(
            store.record_failure(plan, blocked)["error_kind"],
            "not_learnable")


class ExecuteGoalsTests(unittest.TestCase):
    def test_sequential_goals_carry_artifacts(self):
        calls = []
        out = goal.execute_goals(
            SPECS, ["social.post", "archive.record"],
            runner=_runner(calls), caller_inputs=CALLER, **READY)
        self.assertEqual(out["status"], "completed", out)
        self.assertEqual(calls, [*BRAIN, "archive"])
        self.assertIn("archive.record", out["artifacts"])
        receipts = out["receipts"]
        self.assertEqual(receipts[1]["prev_hash"],
                         receipts[0]["goal_hash"])
        self.assertEqual(len(out["goals_execution_id"]), 64)

    def test_failure_stops_and_skips_named(self):
        calls = []
        out = goal.execute_goals(
            SPECS, ["social.post", "archive.record"],
            runner=_runner(calls, fail_at="publish"),
            caller_inputs=CALLER, **READY)
        self.assertEqual(out["status"], "failed")
        self.assertEqual([r["status"] for r in out["receipts"]],
                         ["failed", "skipped"])
        self.assertNotIn("archive", calls)

    def test_goals_garbage_refused(self):
        self.assertEqual(
            goal.execute_goals(SPECS, [], runner=_runner([]))
            ["error_kind"], "bad_input")
        self.assertEqual(
            goal.execute_goals(SPECS, ["x"] * 13,
                               runner=_runner([]))["error_kind"],
            "bad_input")
        self.assertEqual(
            goal.execute_goals(SPECS, ["social.post"],
                               runner=_runner([]),
                               brain_chains=["nope"])["error_kind"],
            "bad_input")


class ToolSurfaceTests(unittest.TestCase):
    def test_goal_plan_action(self):
        out = comp.composition(
            action="goal_plan", goal="social.post",
            brain_chain="fetch_text -> summarize -> publish",
            specs=SPECS)
        self.assertEqual(out["source"], "brain", out)
        bad = comp.composition(
            action="goal_plan", goal="social.post",
            brain_chain="publish", specs=SPECS)
        self.assertEqual(bad["source"], "deterministic")
        self.assertTrue(bad["findings"])

    def test_execute_goal_is_not_a_tool_action(self):
        out = comp.composition(action="execute_goal",
                               goal="social.post", specs=SPECS)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("brain-layer", out["error"])


if __name__ == "__main__":
    unittest.main()
