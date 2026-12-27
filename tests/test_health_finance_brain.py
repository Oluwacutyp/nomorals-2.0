"""6b health/finance brain doors over personal_query.

Fixture/stub only — no organ/store touched. The brain doors must
delegate to the #442 composition (identical answers by
construction, same as the HTTP doors), declare narrow personal
capabilities (health.read / finance, never db.read/net.out),
needs_brain=False, read-only idempotent, and refuse writes,
spend, garbage and unknown/seam arguments by name.
"""

import inspect
import unittest
from unittest import mock

from nomorals.tools import personal_query


def _registered():
    captured = {}

    class FakeRegistry:
        context = None

        def register(self, name, **kwargs):
            captured[name] = kwargs

            def deco(fn):
                captured[name]["handler"] = fn
                return fn

            return deco

    personal_query.register(FakeRegistry())
    return captured


class RegistrationTests(unittest.TestCase):
    def test_two_tools_narrow_capabilities(self):
        captured = _registered()
        self.assertEqual(sorted(captured),
                         ["personal_finance", "personal_health"])
        health = captured["personal_health"]
        finance = captured["personal_finance"]
        self.assertEqual(health["capability"], "health.read")
        self.assertEqual(finance["capability"], "finance")
        for spec in (health, finance):
            self.assertIs(spec["needs_brain"], False)
            self.assertTrue(spec["read_only"])
            self.assertIs(spec["annotations"]["idempotent"], True)
            self.assertIs(spec["annotations"]["open_world"], False)
            self.assertTrue(spec["examples"])
            self.assertEqual(
                set(spec["metadata"]["graph"]),
                {"outputs", "cost", "latency"})

    def test_health_read_in_all_no_preset_widened(self):
        from nomorals.core.policy import Capability, ROLE_PRESETS

        self.assertIn("health.read", Capability.ALL)
        self.assertEqual(Capability.HEALTH_READ, "health.read")
        for role, caps in ROLE_PRESETS.items():
            if role in ("owner", "orchestrator"):
                self.assertIn("health.read", caps, role)
            else:
                self.assertNotIn("health.read", caps, role)
                self.assertNotIn("finance", caps, role)

    def test_schema_truth_declared_params_match_handlers(self):
        for name, spec in _registered().items():
            params = set(inspect.signature(
                spec["handler"]).parameters) - {"unknown"}
            self.assertEqual(set(spec["parameters"]), params, name)
            for seam in ("path", "exercise", "context", "connector"):
                self.assertNotIn(seam, spec["parameters"], name)

    def test_descriptions_name_gates_and_distinctions(self):
        captured = _registered()
        health = captured["personal_health"]["description"]
        finance = captured["personal_finance"]["description"]
        self.assertIn("write_gate", health)
        self.assertIn("never diagnosis", health)
        self.assertIn("liveness", health)
        self.assertIn("write_gate", finance)
        self.assertIn("spend_gate", finance)
        self.assertIn("market", finance)


class DispatchTests(unittest.TestCase):
    def setUp(self):
        captured = _registered()
        self.health = captured["personal_health"]["handler"]
        self.finance = captured["personal_finance"]["handler"]

    def test_health_delegates_identically_only_provided(self):
        sentinel = {"ok": True, "action": "summary"}
        seen = {}

        def fake(action, **kwargs):
            seen["action"] = action
            seen.update(kwargs)
            return sentinel

        with mock.patch.object(personal_query, "health_query", fake):
            out = self.health(action="summary", days=7)
        self.assertIs(out, sentinel)
        self.assertEqual(seen, {"action": "summary", "days": 7})

    def test_finance_delegates_identically_only_provided(self):
        sentinel = {"ok": True, "action": "budgets"}
        seen = {}

        def fake(action, **kwargs):
            seen["action"] = action
            seen.update(kwargs)
            return sentinel

        with mock.patch.object(
                personal_query, "personal_finance_query", fake):
            out = self.finance(action="search", query="fuel",
                               limit=5)
        self.assertIs(out, sentinel)
        self.assertEqual(seen, {"action": "search",
                                "query": "fuel", "limit": 5})

    def test_health_writes_refuse_write_gate_untouched(self):
        with mock.patch.object(
                personal_query, "_health_action",
                side_effect=AssertionError("organ touched")):
            for action in ("log", "meal", "form", "route",
                           "visited", "exercise", "gait", "proof"):
                out = self.health(action=action, text="x")
                self.assertFalse(out["ok"], action)
                self.assertEqual(out["error_kind"], "write_gate")

    def test_finance_writes_and_spend_refuse_untouched(self):
        with mock.patch.object(
                personal_query, "_finance_tools",
                side_effect=AssertionError("store touched")):
            for action in ("log", "set", "import", "cancel",
                           "check", "digest", "balances",
                           "sync_alerts"):
                out = self.finance(action=action)
                self.assertEqual(out["error_kind"], "write_gate",
                                 action)
            for action in ("send", "confirm_send", "trade",
                           "unlock", "issue"):
                out = self.finance(action=action)
                self.assertEqual(out["error_kind"], "spend_gate",
                                 action)

    def test_unknown_and_seam_arguments_named(self):
        for handler, kwargs in (
                (self.health, {"path": "/tmp/x.jpg"}),
                (self.health, {"exercise": "squat"}),
                (self.health, {"bogus": 1}),
                (self.finance, {"context": object()}),
                (self.finance, {"connector": object(), "bogus": 1})):
            out = handler(**kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input")
            for name in kwargs:
                self.assertIn(name, out["error"])

    def test_garbage_refuses_before_touch(self):
        with mock.patch.object(
                personal_query, "_health_action",
                side_effect=AssertionError("organ touched")), \
             mock.patch.object(
                personal_query, "_finance_tools",
                side_effect=AssertionError("store touched")):
            cases = [
                (self.health, {"action": "summary", "days": True}),
                (self.health, {"action": "summary", "limit": -1}),
                (self.health, {"action": "dance"}),
                (self.health, {"action": "search"}),
                (self.finance, {"action": "insights", "days": 0}),
                (self.finance, {"action": "search"}),
                (self.finance, {"action": "mandate"}),
                (self.finance, {"action": "dance"}),
            ]
            for handler, kwargs in cases:
                out = handler(**kwargs)
                self.assertFalse(out["ok"], kwargs)
                self.assertEqual(out["error_kind"], "bad_input",
                                 kwargs)


class CensusInvariantTests(unittest.TestCase):
    def test_census_arithmetic_holds(self):
        from tests.registry_census import (
            GRAPH_DECLARED,
            NEEDS_BRAIN_DECLARED_FALSE,
            NEEDS_BRAIN_DECLARED_TRUE,
            NEEDS_BRAIN_UNDECLARED_CEILING,
            TOOL_CENSUS,
        )

        # Ceiling, not equality: main carries one slack
        # (1204 - 9 - 29 = 1166 under the 1167 ceiling).
        self.assertLessEqual(
            TOOL_CENSUS - NEEDS_BRAIN_DECLARED_TRUE
            - NEEDS_BRAIN_DECLARED_FALSE,
            NEEDS_BRAIN_UNDECLARED_CEILING)
        self.assertGreaterEqual(GRAPH_DECLARED["outputs"], 2)
        self.assertGreaterEqual(GRAPH_DECLARED["idempotency"], 2)


if __name__ == "__main__":
    unittest.main()
