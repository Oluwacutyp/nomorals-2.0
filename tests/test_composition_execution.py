"""Composition execution tests — fixture specs, fake runner."""

from __future__ import annotations

import copy
import json
import unittest
from types import SimpleNamespace

from nomorals.tools import composition as comp
from nomorals.tools import composition_execution as exe


def _spec(name, *, inputs=None, outputs=None, capability="",
          parameters=None, annotations=None, graph_extra=None):
    graph = dict(graph_extra or {})
    if inputs is not None:
        graph["inputs"] = inputs
    if outputs is not None:
        graph["outputs"] = outputs
    return SimpleNamespace(
        name=name, capability=capability, kind="io",
        parameters=parameters or {}, metadata={"graph": graph},
        annotations=annotations or {}, needs_brain=False,
        output_schema=None, result_protocol="")


def _idem(value):
    return {"idempotency": value, "cost": ["local"],
            "latency": ["local"], "surfaces": ["brain"]}


SPECS = [
    _spec("fetch_text", outputs=["text.raw"],
          parameters={"url": {"type": "str"}},
          graph_extra=_idem("true")),
    _spec("summarize", inputs=["text.raw"],
          outputs=["text.summary"], graph_extra=_idem("true")),
    _spec("publish", inputs=["text.summary"],
          outputs=["social.post"], graph_extra=_idem("false")),
    _spec("image_gen", capability="media.gen",
          parameters={"prompt": {"type": "str"}}),
]
ORACLE = _spec("oracle", outputs=["text.summary"])

READY = {"allow_non_idempotent": True,
         "allow_unknown_idempotency": True}
CALLER = {"fetch_text": {"url": "https://example.invalid/x"}}


def _plan(**kwargs):
    out = comp.plan_chain(SPECS, "social.post", **kwargs)
    assert out["found"], out
    return out


class ValidateTests(unittest.TestCase):
    def test_fresh_receipt_validates(self):
        out = exe.validate_receipt(_plan(), SPECS)
        self.assertTrue(out["valid"], out["findings"])
        self.assertEqual(out["step_count"], 3)

    def test_tampered_receipt_breaks_plan_id(self):
        plan = _plan()
        plan["steps"][0]["produces"] = ["text.raw", "admin.token"]
        out = exe.validate_receipt(plan, SPECS)
        self.assertFalse(out["valid"])
        kinds = {f["kind"] for f in out["findings"]}
        self.assertIn("plan_id_mismatch", kinds)
        self.assertIn("graph_drift", kinds)

    def test_graph_drift_named_per_field(self):
        plan = _plan()
        drifted = [
            _spec("fetch_text", outputs=["text.other"],
                  parameters={"url": {"type": "str"}},
                  graph_extra=_idem("true")),
            *SPECS[1:],
        ]
        out = exe.validate_receipt(plan, drifted)
        self.assertFalse(out["valid"])
        self.assertTrue(any(
            f["kind"] == "graph_drift" and "produces" in f["detail"]
            for f in out["findings"]))

    def test_tool_gone_and_gap_receipt_refused(self):
        out = exe.validate_receipt(_plan(), SPECS[1:])
        self.assertFalse(out["valid"])
        self.assertIn("tool_gone",
                      {f["kind"] for f in out["findings"]})
        gap = comp.plan_chain(SPECS, "quantum.widget")
        out = exe.validate_receipt(gap, SPECS)
        self.assertFalse(out["valid"])
        self.assertIn("not_a_plan",
                      {f["kind"] for f in out["findings"]})

    def test_derived_edge_refusable_at_validate_time(self):
        plan = comp.plan_chain(SPECS, "media.artifact")
        self.assertTrue(exe.validate_receipt(plan, SPECS)["valid"])
        refused = exe.validate_receipt(plan, SPECS,
                                       allow_derived=False)
        self.assertFalse(refused["valid"])
        self.assertIn("derived_refused",
                      {f["kind"] for f in refused["findings"]})
        bad = exe.validate_receipt(plan, SPECS, allow_derived="yes")
        self.assertEqual(bad["error_kind"], "bad_input")

    def test_widening_receipt_validates_silent_widening_fails(self):
        plan = comp.plan_chain(SPECS, "text.summary", have=["text"],
                               allow_widening=True)
        self.assertTrue(exe.validate_receipt(plan, SPECS)["valid"])
        forged = copy.deepcopy(plan)
        forged["allow_widening"] = False
        out = exe.validate_receipt(forged, SPECS)
        self.assertFalse(out["valid"])
        self.assertIn("silent_widening",
                      {f["kind"] for f in out["findings"]})

    def test_already_have_and_bad_receipt(self):
        plan = comp.plan_chain(SPECS, "text.raw", have=["text.raw"])
        self.assertTrue(exe.validate_receipt(plan, SPECS)["valid"])
        self.assertEqual(exe.validate_receipt("nope", SPECS)
                         ["error_kind"], "bad_input")
        self.assertFalse(exe.validate_receipt({}, SPECS)["valid"])


class DryRunTests(unittest.TestCase):
    def test_ready_dry_run_invokes_nothing(self):
        out = exe.dry_run(_plan(), SPECS, caller_inputs=CALLER,
                          **READY)
        self.assertTrue(out["ready"], out["blockers"])
        self.assertEqual(out["invoked"], [])
        self.assertTrue(out["goal_reached_simulated"])
        self.assertEqual([s["status"] for s in out["steps"]],
                         ["would_run"] * 3)
        self.assertIn("social.post",
                      out["steps"][-1]["artifacts_after"])
        again = exe.dry_run(_plan(), SPECS, caller_inputs=CALLER,
                            **READY)
        self.assertEqual(out["dry_run_id"], again["dry_run_id"])

    def test_blockers_named_and_values_never_echoed(self):
        secret = {"fetch_text": {"url": "https://x/?k=SECRET"}}
        out = exe.dry_run(_plan(), SPECS, caller_inputs=secret)
        self.assertFalse(out["ready"])
        details = " ".join(b["detail"] for b in out["blockers"])
        self.assertIn("non-idempotent", details)
        self.assertNotIn("SECRET", json.dumps(out))
        missing = exe.dry_run(_plan(), SPECS, **READY)
        self.assertFalse(missing["ready"])
        self.assertEqual(
            missing["steps"][0]["caller_inputs_missing"], ["url"])

    def test_unknown_inputs_and_money_block_by_default(self):
        plan = comp.plan_chain(SPECS, "text.summary",
                               have=["text.raw"])
        # summarize is declared; oracle path: force unknown step
        oracle_plan = comp.plan_chain([ORACLE], "text.summary")
        out = exe.dry_run(oracle_plan, [ORACLE],
                          allow_unknown_idempotency=True)
        self.assertFalse(out["ready"])
        self.assertIn("unknown", out["blockers"][0]["detail"])
        allowed = exe.dry_run(oracle_plan, [ORACLE],
                              allow_unknown_idempotency=True,
                              allow_unknown_inputs=True)
        self.assertTrue(allowed["ready"], allowed["blockers"])
        self.assertTrue(plan["found"])

    def test_invalid_receipt_dry_run_blocked(self):
        plan = _plan()
        plan["goal"] = "admin.token"
        out = exe.dry_run(plan, SPECS, caller_inputs=CALLER, **READY)
        self.assertFalse(out["ready"])
        self.assertEqual(out["blockers"][0]["kind"],
                         "invalid_receipt")

    def test_policy_garbage_is_bad_input(self):
        out = exe.dry_run(_plan(), SPECS,
                          allow_non_idempotent="yes")
        self.assertEqual(out["error_kind"], "bad_input")


class ExecuteTests(unittest.TestCase):
    def _runner(self, calls, fail_at=None, produces=None):
        def run(tool, step, artifacts, caller):
            calls.append((tool, sorted(artifacts), caller))
            if tool == fail_at:
                return {"ok": False, "error": "boom"}
            return {"ok": True,
                    "produces": (produces or {}).get(
                        tool, step["produces"])}
        return run

    def test_execute_happy_path_hash_chained(self):
        calls = []
        out = exe.execute(_plan(), SPECS,
                          runner=self._runner(calls),
                          caller_inputs=CALLER, **READY)
        self.assertEqual(out["status"], "completed", out)
        self.assertTrue(out["goal_reached"])
        self.assertEqual(out["executed"],
                         ["fetch_text", "summarize", "publish"])
        self.assertEqual(calls[0][2], CALLER["fetch_text"])
        for prev, step in zip(out["steps"], out["steps"][1:], strict=False):
            self.assertEqual(step["prev_hash"], prev["step_hash"])
        self.assertEqual(len(out["execution_id"]), 64)

    def test_blocked_never_calls_runner(self):
        calls = []
        out = exe.execute(_plan(), SPECS,
                          runner=self._runner(calls))
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(calls, [])

    def test_failure_stops_and_skips_named(self):
        calls = []
        out = exe.execute(_plan(), SPECS,
                          runner=self._runner(calls,
                                              fail_at="summarize"),
                          caller_inputs=CALLER, **READY)
        self.assertEqual(out["status"], "failed")
        self.assertEqual([s["status"] for s in out["steps"]],
                         ["completed", "failed", "skipped"])
        self.assertFalse(out["goal_reached"])

    def test_runner_exception_is_data(self):
        def boom(tool, step, artifacts, caller):
            raise RuntimeError("kaput")
        out = exe.execute(_plan(), SPECS, runner=boom,
                          caller_inputs=CALLER, **READY)
        self.assertEqual(out["status"], "failed")
        self.assertIn("RuntimeError", out["steps"][0]["error"])

    def test_contract_violation_undeclared_and_missing(self):
        calls = []
        out = exe.execute(
            _plan(), SPECS, runner=self._runner(
                calls, produces={"fetch_text": ["admin.token"]}),
            caller_inputs=CALLER, **READY)
        self.assertEqual(out["status"], "contract_violation")
        self.assertEqual(out["steps"][0]["undeclared_produced"],
                         ["admin.token"])
        self.assertEqual(out["executed"], [])
        calls = []
        out = exe.execute(
            _plan(), SPECS, runner=self._runner(
                calls, produces={"summarize": []}),
            caller_inputs=CALLER, **READY)
        self.assertEqual(out["status"], "contract_violation")
        self.assertEqual(out["steps"][1]["missing_needed"],
                         ["text.summary"])

    def test_subtype_produced_satisfies_declared(self):
        calls = []
        out = exe.execute(
            _plan(), SPECS, runner=self._runner(
                calls,
                produces={"fetch_text": ["text.raw.v2"]}),
            caller_inputs=CALLER, **READY)
        self.assertEqual(out["status"], "completed", out)

    def test_replay_refused_for_non_idempotent(self):
        calls = []
        plan = _plan()
        first = exe.execute(plan, SPECS, runner=self._runner(calls),
                            caller_inputs=CALLER, **READY)
        self.assertEqual(first["status"], "completed")
        calls.clear()
        again = exe.execute(plan, SPECS, runner=self._runner(calls),
                            caller_inputs=CALLER,
                            prior_execution=first, **READY)
        self.assertEqual(again["status"], "replay_refused")
        self.assertEqual(calls, [])
        allowed = exe.execute(plan, SPECS,
                              runner=self._runner(calls),
                              caller_inputs=CALLER,
                              prior_execution=first,
                              allow_replay=True, **READY)
        self.assertEqual(allowed["status"], "completed")

    def test_execute_requires_runner_and_already_have(self):
        self.assertEqual(exe.execute(_plan(), SPECS)
                         ["error_kind"], "bad_input")
        plan = comp.plan_chain(SPECS, "text.raw", have=["text.raw"])
        calls = []
        out = exe.execute(plan, SPECS, runner=self._runner(calls))
        self.assertEqual(out["status"], "already_have")
        self.assertEqual(calls, [])


class ToolSurfaceTests(unittest.TestCase):
    def test_validate_and_dry_run_actions(self):
        plan = _plan()
        out = comp.composition(action="validate",
                               receipt=json.dumps(plan), specs=SPECS)
        self.assertTrue(out["valid"])
        out = comp.composition(
            action="dry_run", goal="social.post",
            caller_inputs=json.dumps(CALLER),
            allow_non_idempotent="true", specs=SPECS)
        self.assertTrue(out["ready"], out["blockers"])
        gap = comp.composition(action="dry_run",
                               goal="quantum.widget", specs=SPECS)
        self.assertFalse(gap["ready"])
        self.assertIn("dry_run blocked", gap["text"])

    def test_execute_is_not_a_tool_action(self):
        out = comp.composition(action="execute", goal="social.post",
                               specs=SPECS)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("brain-layer", out["error"])

    def test_bad_receipt_json_and_policy_garbage(self):
        out = comp.composition(action="validate", receipt="{nope",
                               specs=SPECS)
        self.assertEqual(out["error_kind"], "bad_input")
        out = comp.composition(action="dry_run", goal="social.post",
                               allow_money_cost="banana", specs=SPECS)
        self.assertEqual(out["error_kind"], "bad_input")
        out = comp.composition(action="validate", specs=SPECS)
        self.assertEqual(out["error_kind"], "bad_input")


if __name__ == "__main__":
    unittest.main()
