"""Max-capability rung pins (2026-12-25 audit).

A tool declares its MAXIMUM capability; ``action_capabilities``
narrows lesser shapes. The audit found maximum actions riding
lesser grants because the gate only keyed on ``action=``:

* commerce ``pay sub=charge|refund`` (and invoice pay, subscribe
  create/cancel, dunning_tick) moved money under ``net.out``;
* make_short / animato_spark ``publish=...`` and the autopost /
  shorts-publish sweeps posted publicly under ``media.gen`` /
  ``net.out``;
* plan_goal shopping goals drove cart/checkout under
  ``agent.plan``;
* cognition ``proposal_approve`` applied a fix and handed it to
  the upgrade queue under ``mem.read``.

The key grammar now covers ``action:sub``, ``@param``,
``@param~regex`` and a ``*`` fallback narrowing; unmatched shapes
need the declared maximum. These tests pin the grammar and the
named tools' rungs by registering each tool into a bare registry
and reading ``capability_for`` — the exact value dispatch gates
on. No handler runs.
"""

from __future__ import annotations

import unittest

from nomorals.tools.registry import ToolRegistry, ToolSpec


def _spec(name, capability, action_capabilities=None):
    return ToolSpec(name=name, fn=lambda: {}, capability=capability,
                    action_capabilities=action_capabilities or {})


class RungGrammarTests(unittest.TestCase):
    def test_action_sub_beats_action(self):
        spec = _spec("t", "finance", {"pay": "net.out",
                                      "pay:charge": "finance"})
        self.assertEqual(spec.capability_for(
            {"action": "pay", "sub": "charge"}), "finance")
        self.assertEqual(spec.capability_for(
            {"action": "pay", "sub": "list"}), "net.out")
        self.assertEqual(spec.capability_for(
            {"action": "PAY", "sub": "Charge"}), "finance")

    def test_unknown_shape_needs_maximum(self):
        spec = _spec("t", "finance", {"pay": "net.out"})
        self.assertEqual(spec.capability_for(
            {"action": "mystery"}), "finance")
        self.assertEqual(spec.capability_for({}), "finance")
        self.assertEqual(spec.capability_for(None), "finance")

    def test_param_truthy_and_fallback(self):
        spec = _spec("t", "social.post",
                     {"@publish": "social.post", "*": "media.gen"})
        self.assertEqual(spec.capability_for(
            {"publish": "youtube"}), "social.post")
        self.assertEqual(spec.capability_for(
            {"publish": ""}), "media.gen")
        self.assertEqual(spec.capability_for({}), "media.gen")
        self.assertEqual(spec.capability_for(
            {"publish": "false"}), "media.gen")

    def test_param_pattern_declaration_order(self):
        spec = _spec("t", "finance",
                     {"@goal~shop|buy|checkout": "finance",
                      "*": "agent.plan"})
        self.assertEqual(spec.capability_for(
            {"goal": "Buy milk and checkout"}), "finance")
        self.assertEqual(spec.capability_for(
            {"goal": "plan a dinner party"}), "agent.plan")

    def test_mixed_action_and_param_keys_refused(self):
        from nomorals.core.errors import ValidationError
        for bad in ({"pay": "net.out", "@publish": "social.post"},
                    {"pay:charge": "finance",
                     "@goal~shop": "finance"},
                    {"pay": "net.out", "@publish": "social.post",
                     "*": "media.gen"}):
            with self.assertRaises(ValidationError):
                _spec("t", "finance", bad)
        # "*" fallback may accompany either dimension alone.
        _spec("t", "social.post",
              {"@publish": "social.post", "*": "media.gen"})
        _spec("t", "finance", {"pay": "net.out", "*": "fs.read"})

    def test_malformed_keys_refused(self):
        from nomorals.core.errors import ValidationError
        for bad in ({"@": "fs.read"}, {"@goal~": "fs.read"},
                    {"@goal~[": "fs.read"}):
            with self.assertRaises(ValidationError):
                _spec("t", "fs.read", bad)


def _registered(module_path):
    import importlib
    reg = ToolRegistry(needs_brain_cache=False)
    module = importlib.import_module(module_path)
    module.register(reg)
    return reg


class NamedToolRungTests(unittest.TestCase):
    def test_commerce_money_rungs(self):
        spec = _registered("nomorals.tools.commerce").get("commerce")
        self.assertEqual(spec.capability, "finance")
        for sub in ("charge", "refund", "dispute", "resolve",
                    "record"):
            self.assertEqual(spec.capability_for(
                {"action": "pay", "sub": sub}), "finance", sub)
        for sub in ("providers", "quote", "list"):
            self.assertEqual(spec.capability_for(
                {"action": "pay", "sub": sub}), "net.out", sub)
        self.assertEqual(spec.capability_for(
            {"action": "invoice", "sub": "pay"}), "finance")
        self.assertEqual(spec.capability_for(
            {"action": "subscribe", "sub": "create"}), "finance")
        self.assertEqual(spec.capability_for(
            {"action": "dunning_tick"}), "finance")
        self.assertEqual(spec.capability_for(
            {"action": "provision"}), "sys.config")
        self.assertEqual(spec.capability_for(
            {"action": "run_due_steps"}), "social.dm")
        self.assertEqual(spec.capability_for(
            {"action": "stores"}), "net.out")
        self.assertEqual(spec.capability_for(
            {"action": "mystery"}), "finance")

    def test_publish_rungs(self):
        spec = _registered("nomorals.tools.shorts").get("make_short")
        self.assertEqual(spec.capability, "social.post")
        self.assertEqual(spec.capability_for(
            {"topic": "x", "publish": "tiktok"}), "social.post")
        self.assertEqual(spec.capability_for(
            {"topic": "x"}), "media.gen")

        reg = _registered("nomorals.tools.animato")
        spark = reg.get("animato_spark")
        self.assertEqual(spark.capability_for(
            {"idea": "x", "publish": "youtube"}), "social.post")
        self.assertEqual(spark.capability_for(
            {"idea": "x"}), "media.gen")
        autopost = reg.get("animato_autopost")
        self.assertEqual(autopost.capability_for(
            {"action": "run"}), "social.post")
        self.assertEqual(autopost.capability_for(
            {"action": "status"}), "fs.read")
        self.assertEqual(autopost.capability_for(
            {"action": "start"}), "sched.write")

        pub = _registered(
            "nomorals.agents.shorts_publisher").get("shorts_publish")
        self.assertEqual(pub.capability_for(
            {"action": "run"}), "social.post")
        self.assertEqual(pub.capability_for(
            {"action": "status"}), "fs.read")

    def test_plan_goal_checkout_rung(self):
        spec = _registered("nomorals.agents.planner").get("plan_goal")
        self.assertEqual(spec.capability, "finance")
        self.assertEqual(spec.capability_for(
            {"goal": "buy groceries and checkout"}), "finance")
        self.assertEqual(spec.capability_for(
            {"goal": "plan a dinner party for 6"}), "agent.plan")

    def test_cognition_approve_rung(self):
        spec = _registered(
            "nomorals.cognition.surfaces").get("cognition")
        self.assertEqual(spec.capability, "sys.config")
        self.assertEqual(spec.capability_for(
            {"action": "proposal_approve"}), "sys.config")
        self.assertEqual(spec.capability_for(
            {"action": "weakness_approve"}), "sys.config")
        self.assertEqual(spec.capability_for(
            {"action": "proposals"}), "mem.read")
        self.assertEqual(spec.capability_for(
            {"action": "overview"}), "mem.read")
        self.assertEqual(spec.capability_for(
            {"action": "mystery"}), "sys.config")


if __name__ == "__main__":
    unittest.main()
