"""Composition planner tests — fixture specs, no registry build."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.tools import composition as comp


def _spec(name, *, inputs=None, outputs=None, capability="",
          parameters=None, kind="io", annotations=None):
    graph = {}
    if inputs is not None:
        graph["inputs"] = inputs
    if outputs is not None:
        graph["outputs"] = outputs
    return SimpleNamespace(
        name=name, capability=capability, kind=kind,
        parameters=parameters or {}, metadata={"graph": graph},
        annotations=annotations or {}, needs_brain=False,
        output_schema=None, result_protocol="")


SPECS = [
    _spec("fetch_text", outputs=["text.raw"],
          parameters={"url": {"type": "str"}}),
    _spec("summarize", inputs=["text.raw"], outputs=["text.summary"]),
    _spec("publish", inputs=["text.summary"], outputs=["social.post"]),
    _spec("image_gen", capability="media.gen",
          parameters={"prompt": {"type": "str"}}),
    _spec("mystery"),
]


class CompositionTests(unittest.TestCase):
    def test_chain_declared_inputs_supplied_by_steps(self):
        out = comp.plan_chain(SPECS, "social.post")
        self.assertTrue(out["found"])
        self.assertEqual([s["tool"] for s in out["steps"]],
                         ["fetch_text", "summarize", "publish"])
        self.assertEqual(out["steps"][1]["consumes"],
                         {"text.raw": "step:0:fetch_text"})
        self.assertEqual(out["steps"][0]["caller_inputs"], ["url:str"])

    def test_have_shortens_chain_and_already_have(self):
        out = comp.plan_chain(SPECS, "social.post",
                              have="text.summary")
        self.assertEqual([s["tool"] for s in out["steps"]],
                         ["publish"])
        self.assertEqual(out["steps"][0]["consumes"],
                         {"text.summary": "have"})
        done = comp.plan_chain(SPECS, "text.raw", have=["text.raw"])
        self.assertTrue(done["found"])
        self.assertTrue(done["already_have"])
        self.assertEqual(done["step_count"], 0)

    def test_derived_edge_carries_rule_and_can_be_refused(self):
        out = comp.plan_chain(SPECS, "media.artifact")
        self.assertTrue(out["found"])
        self.assertEqual(out["steps"][0]["tool"], "image_gen")
        self.assertEqual(out["steps"][0]["outputs_status"], "derived")
        self.assertEqual(out["steps"][0]["outputs_rule"],
                         "derived:capability-artifact")
        refused = comp.plan_chain(SPECS, "media.artifact",
                                  allow_derived=False)
        self.assertFalse(refused["found"])
        self.assertIn("derived edges refused", refused["gap"])

    def test_subtype_goal_matches(self):
        out = comp.plan_chain(SPECS, "media")
        self.assertTrue(out["found"])

    def test_unknown_never_chained_and_named(self):
        out = comp.plan_chain(SPECS, "text.summary")
        self.assertTrue(out["found"])
        self.assertNotIn("mystery",
                         [s["tool"] for s in out["steps"]])
        self.assertGreater(out["unknown_dimensions"], 0)
        for step in out["steps"]:
            self.assertIn("idempotency", step["unknown_dimensions"])

    def test_no_producer_gap_named(self):
        out = comp.plan_chain(SPECS, "quantum.widget")
        self.assertTrue(out["ok"])
        self.assertFalse(out["found"])
        self.assertIn("no tool is known to produce", out["gap"])

    def test_blocked_producer_gap_names_missing_inputs(self):
        specs = [_spec("publish", inputs=["text.summary"],
                       outputs=["social.post"])]
        out = comp.plan_chain(specs, "social.post")
        self.assertFalse(out["found"])
        self.assertEqual(out["blocked_producers"][0]
                         ["missing_declared_inputs"], ["text.summary"])

    def test_max_steps_bound(self):
        out = comp.plan_chain(SPECS, "social.post", max_steps=2)
        self.assertFalse(out["found"])
        bad = comp.plan_chain(SPECS, "social.post", max_steps=99)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error_kind"], "bad_input")

    def test_deterministic_plan_id(self):
        a = comp.plan_chain(SPECS, "social.post")
        b = comp.plan_chain(list(reversed(SPECS)), "social.post")
        self.assertEqual(a["plan_id"], b["plan_id"])
        self.assertEqual(len(a["plan_id"]), 64)

    def test_shorter_chain_wins_over_cheaper_longer(self):
        specs = SPECS + [_spec("direct_post", outputs=["social.post"])]
        out = comp.plan_chain(specs, "social.post")
        self.assertEqual([s["tool"] for s in out["steps"]],
                         ["direct_post"])

    def test_explain_and_graph_actions(self):
        out = comp.composition(action="explain", tool="summarize",
                               specs=SPECS)
        self.assertEqual(out["dimensions"]["inputs"]["status"],
                         "declared")
        missing = comp.composition(action="explain", tool="nope",
                                   specs=SPECS)
        self.assertEqual(missing["error_kind"], "not_found")
        graph = comp.composition(action="graph", goal="social.post",
                                 specs=SPECS)
        self.assertEqual(graph["tools"], len(SPECS))
        self.assertEqual([p["tool"] for p in graph["producers"]],
                         ["publish"])
        self.assertIn("text.raw",
                      graph["declared_dead_end_outputs"] + ["text.raw"])

    def test_bad_action_and_empty_goal(self):
        self.assertEqual(comp.composition(action="run", specs=SPECS)
                         ["error_kind"], "bad_input")
        self.assertEqual(comp.plan_chain(SPECS, "")["error_kind"],
                         "bad_input")

    def test_register_declares_all_graph_dimensions(self):
        captured = {}

        class FakeRegistry:
            _tools = {}

            def register(self, name, **kwargs):
                captured[name] = kwargs

                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco

        comp.register(FakeRegistry())
        graph = captured["composition"]["metadata"]["graph"]
        self.assertEqual(set(graph), {"inputs", "outputs", "cost",
                                      "latency", "idempotency",
                                      "surfaces"})
        self.assertFalse(captured["composition"]["needs_brain"])


class BreakerRegressionTests(unittest.TestCase):
    def test_subtype_producer_satisfies_declared_input(self):
        specs = [
            _spec("fetch_v2", outputs=["text.raw.v2"],
                  parameters={"url": {"type": "str"}}),
            _spec("summarize", inputs=["text.raw"],
                  outputs=["text.summary"]),
        ]
        out = comp.plan_chain(specs, "text.summary")
        self.assertTrue(out["found"])
        self.assertEqual(out["steps"][1]["consumes"],
                         {"text.raw": "step:0:fetch_v2"})

    def test_supertype_have_does_not_silently_widen(self):
        # F4 directional: broader held never satisfies narrower
        # wanted by default; the fetch step is still required.
        out = comp.plan_chain(SPECS, "text.summary", have=["text"])
        self.assertTrue(out["found"])
        self.assertEqual([s["tool"] for s in out["steps"]],
                         ["fetch_text", "summarize"])
        self.assertEqual(out["widening_loss"], [])
        self.assertFalse(out["allow_widening"])

    def test_explicit_widening_names_specificity_loss(self):
        out = comp.plan_chain(SPECS, "text.summary", have=["text"],
                              allow_widening=True)
        self.assertTrue(out["found"])
        self.assertEqual([s["tool"] for s in out["steps"]],
                         ["summarize"])
        self.assertEqual(out["steps"][0]["consumes"],
                         {"text.raw": "have"})
        widened = out["steps"][0]["widened_inputs"]
        self.assertEqual(len(widened), 1)
        self.assertEqual(widened[0]["held"], "text")
        self.assertEqual(widened[0]["wanted"], "text.raw")
        self.assertIn("specificity loss", widened[0]["loss"])
        self.assertEqual(out["widened_steps"], ["summarize"])
        self.assertEqual(out["widening_loss"][0]["tool"],
                         "summarize")

    def test_supertype_producer_does_not_satisfy_subtype_input(self):
        specs = [
            _spec("fetch_broad", outputs=["text"]),
            _spec("summarize", inputs=["text.raw"],
                  outputs=["text.summary"]),
        ]
        out = comp.plan_chain(specs, "text.summary")
        self.assertFalse(out["found"])
        self.assertEqual(out["blocked_producers"][0]
                         ["truly_missing_inputs"], ["text.raw"])
        widened = comp.plan_chain(specs, "text.summary",
                                  allow_widening=True)
        self.assertTrue(widened["found"])
        self.assertEqual(widened["widened_steps"], ["summarize"])
        self.assertIn("specificity loss",
                      widened["widening_loss"][0]["loss"])

    def test_allow_widening_garbage_is_bad_input(self):
        for bad in ("banana", "", 1, None):
            out = comp.composition(
                action="plan", goal="text.summary",
                allow_widening=bad, specs=SPECS)
            self.assertEqual(out["error_kind"], "bad_input", bad)
        self.assertEqual(
            comp.plan_chain(SPECS, "text.summary",
                            allow_widening="yes")["error_kind"],
            "bad_input")

    def test_already_have_never_widening(self):
        out = comp.plan_chain(SPECS, "text.raw", have=["text"],
                              allow_widening=True)
        self.assertTrue(out["found"])
        self.assertFalse(out["already_have"])
        self.assertEqual([s["tool"] for s in out["steps"]],
                         ["fetch_text"])

    def test_prune_keeps_subtype_intermediate_no_false_gap(self):
        # F2: prune must use the same directional satisfaction as
        # chaining — a subtype intermediate advances the chain,
        # a supertype goal producer does not silently count.
        specs = [
            _spec("fetch_v2", outputs=["text.raw.v2"]),
            _spec("summarize", inputs=["text.raw"],
                  outputs=["text.summary"]),
            _spec("publish", inputs=["text.summary"],
                  outputs=["social.post"]),
        ]
        out = comp.plan_chain(specs, "social.post")
        self.assertTrue(out["found"])
        self.assertEqual([s["tool"] for s in out["steps"]],
                         ["fetch_v2", "summarize", "publish"])
        broad = [_spec("broad", outputs=["media"])]
        gap = comp.plan_chain(broad, "media.artifact")
        self.assertFalse(gap["found"])
        self.assertIn("no tool is known to produce", gap["gap"])
        widened = comp.plan_chain(broad, "media.artifact",
                                  allow_widening=True)
        self.assertFalse(widened["found"])

    def test_reachable_beyond_cap_named_not_overclaimed(self):
        # F3: closure-reachable ignoring bound is not a chain
        # within cap; the gap must say so.
        specs = [_spec("step0", outputs=["a0"])]
        for i in range(1, 14):
            specs.append(_spec(f"step{i}", inputs=[f"a{i - 1}"],
                               outputs=[f"a{i}"]))
        specs.append(_spec("finish", inputs=["a13"],
                           outputs=["goal"]))
        out = comp.plan_chain(specs, "goal", max_steps=12)
        self.assertFalse(out["found"])
        self.assertFalse(out["bound_limited"])
        blocked = out["blocked_producers"][0]
        self.assertEqual(blocked["producible_ignoring_bound"],
                         ["a13"])
        self.assertEqual(blocked["producible_beyond_cap"], ["a13"])
        self.assertEqual(blocked["truly_missing_inputs"], [])
        self.assertIn("ignoring the step bound", out["gap"])

    def test_declared_inputs_keep_parameter_caller_inputs(self):
        specs = [
            _spec("fetch_text", outputs=["text.raw"],
                  parameters={"url": {"type": "str"}}),
            _spec("summarize", inputs=["text.raw"],
                  outputs=["text.summary"],
                  parameters={"api_key": {"type": "str"}}),
        ]
        out = comp.plan_chain(specs, "text.summary")
        self.assertTrue(out["found"])
        self.assertEqual(out["steps"][1]["caller_inputs"],
                         ["api_key:str"])
        self.assertEqual(out["steps"][1]["inputs_status"], "declared")

    def test_unknown_inputs_labelled_requirement_on_receipt(self):
        specs = [_spec("oracle", outputs=["text.summary"])]
        out = comp.plan_chain(specs, "text.summary")
        self.assertTrue(out["found"])
        self.assertTrue(out["steps"][0]["unknown_inputs"])
        self.assertEqual(out["steps"][0]["inputs_status"], "unknown")
        self.assertEqual(out["unknown_input_steps"], ["oracle"])

    def test_allow_derived_garbage_is_bad_input(self):
        for bad in ("banana", "", 1, None):
            out = comp.composition(action="plan", goal="media.artifact",
                                   allow_derived=bad, specs=SPECS)
            self.assertEqual(out["error_kind"], "bad_input", bad)
        self.assertEqual(
            comp.plan_chain(SPECS, "media.artifact",
                            allow_derived="banana")["error_kind"],
            "bad_input")
        ok = comp.composition(action="plan", goal="media.artifact",
                              allow_derived="false", specs=SPECS)
        self.assertFalse(ok["found"])

    def test_blocked_gap_distinguishes_bound_from_missing(self):
        out = comp.plan_chain(SPECS, "social.post", max_steps=2)
        self.assertFalse(out["found"])
        self.assertTrue(out["bound_limited"])
        self.assertEqual(out["min_steps_needed"], 3)
        blocked = out["blocked_producers"][0]
        self.assertEqual(blocked["producible_inputs"], ["text.summary"])
        self.assertEqual(blocked["truly_missing_inputs"], [])
        specs = [_spec("publish", inputs=["text.summary"],
                       outputs=["social.post"])]
        missing = comp.plan_chain(specs, "social.post")
        self.assertFalse(missing["bound_limited"])
        self.assertEqual(missing["blocked_producers"][0]
                         ["truly_missing_inputs"], ["text.summary"])

    def test_explain_case_insensitive(self):
        out = comp.composition(action="explain", tool="SUMMARIZE",
                               specs=SPECS)
        self.assertTrue(out["ok"])
        self.assertEqual(out["tool"], "summarize")

    def test_surfaces_status_on_receipt(self):
        out = comp.plan_chain(SPECS, "social.post")
        for step in out["steps"]:
            self.assertIn("surfaces_status", step)
            self.assertIn(step["surfaces_status"],
                          {"declared", "derived", "unknown"})

    def test_default_specs_cache_expires(self):
        old_cache = comp._DEFAULT_SPECS_CACHE
        old_build = comp._build_default_specs
        builds = []

        def fake_build():
            builds.append(1)
            return [f"spec{len(builds)}"]

        try:
            comp._build_default_specs = fake_build
            comp._DEFAULT_SPECS_CACHE = None
            self.assertEqual(comp._default_specs(now=100.0), ["spec1"])
            self.assertEqual(comp._default_specs(now=110.0), ["spec1"])
            expired = 100.0 + comp._DEFAULT_SPECS_TTL_SECONDS
            self.assertEqual(comp._default_specs(now=expired),
                             ["spec2"])
        finally:
            comp._DEFAULT_SPECS_CACHE = old_cache
            comp._build_default_specs = old_build


if __name__ == "__main__":
    unittest.main()
