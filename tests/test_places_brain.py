"""Places slice 3: brain tool registration over places_query.

Fixture/stub only — no network, no provider.  The brain door
must delegate to the slice-1 composition (identical answers by
construction, same as the #428 HTTP door), declare the
sports/streaming parity shape (read-only ``net.out``,
needs_brain=False, idempotent), and refuse garbage, unknown
arguments, provider injection, booking and policy-off search
by name instead of faking rows.
"""

import inspect
import os
import unittest
from unittest import mock

from nomorals.tools import places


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

    places.register(FakeRegistry())
    return captured


class RegistrationTests(unittest.TestCase):
    def test_one_places_tool_with_parity_declarations(self):
        captured = _registered()
        self.assertEqual(sorted(captured), ["places"])
        spec = captured["places"]
        # Capability.NET_OUT — the maximum this tool exercises.
        self.assertEqual(spec["capability"], "net.out")
        self.assertIs(spec["needs_brain"], False)
        self.assertTrue(spec["read_only"])
        self.assertIs(spec["annotations"]["idempotent"], True)
        self.assertIs(spec["annotations"]["open_world"], True)
        self.assertTrue(spec["examples"])

    def test_schema_truth_declared_params_match_handler(self):
        spec = _registered()["places"]
        handler_params = set(inspect.signature(
            spec["handler"]).parameters) - {"unknown"}
        self.assertEqual(set(spec["parameters"]), handler_params)
        # provider is a trusted in-process seam, never a
        # brain-suppliable parameter.
        self.assertNotIn("provider", spec["parameters"])

    def test_description_names_policy_spend_gate_and_unknowns(self):
        description = _registered()["places"]["description"]
        self.assertIn("NM_MAPS_GEOCODE_FEDERATION", description)
        self.assertIn("spend_gate", description)
        self.assertIn("unknown", description)
        self.assertIn("No silent default city", description)


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.handler = _registered()["places"]["handler"]

    def test_dispatch_delegates_identically(self):
        sentinel = {"ok": True, "action": "food", "rows": []}
        seen = {}

        def fake_query(action, **kwargs):
            seen["action"] = action
            seen.update(kwargs)
            return sentinel

        with mock.patch.object(places, "places_query", fake_query):
            out = self.handler(action="food", near="Lekki",
                               limit=5, offset=10)
        self.assertIs(out, sentinel)
        self.assertEqual(seen, {"action": "food", "query": "",
                                "category": "", "near": "Lekki",
                                "limit": 5, "offset": 10})

    def test_status_touches_no_network(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            out = self.handler()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "status")
        self.assertFalse(out["federation_permitted"])
        self.assertIn("hotel", out["categories"])

    def test_booking_refuses_spend_gate(self):
        for action in ("book", "reserve", "order"):
            out = self.handler(action=action, near="Lagos")
            self.assertFalse(out["ok"], action)
            self.assertEqual(out["error_kind"], "spend_gate")

    def test_policy_off_is_not_configured_by_name(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            out = self.handler(action="food", near="Lekki")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_configured")
        self.assertIn("NM_MAPS_GEOCODE_FEDERATION", out["error"])

    def test_unknown_arguments_named_including_provider(self):
        for kwargs in ({"bogus": 1},
                       {"provider": object()},
                       {"provider": object(), "bogus": 1}):
            out = self.handler(action="food", near="Lekki",
                               **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input")
            for name in kwargs:
                self.assertIn(name, out["error"])

    def test_garbage_and_no_default_city_refuse(self):
        for kwargs in ({"action": "food", "near": "Lekki",
                        "limit": True},
                       {"action": "food", "near": "Lekki",
                        "limit": 0},
                       {"action": "food", "near": "Lekki",
                        "offset": -1},
                       {"action": "dance"},
                       {"action": "search",
                        "category": "spaceship", "near": "Lagos"}):
            out = self.handler(**kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input")
        out = self.handler(action="hotel")
        self.assertFalse(out["ok"])
        self.assertIn("no silent default city", out["error"])


class CensusInvariantTests(unittest.TestCase):
    def test_census_arithmetic_holds(self):
        # No hardcoded census literal here (stale-numbers gate):
        # the ratchet invariant is what this claim must keep —
        # one more declared-False tool, undeclared ceiling
        # unchanged, needs-brain census unmoved by places.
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
        self.assertGreaterEqual(GRAPH_DECLARED["idempotency"], 1)


if __name__ == "__main__":
    unittest.main()
