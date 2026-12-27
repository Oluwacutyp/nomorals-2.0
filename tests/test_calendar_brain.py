"""Calendar slice 3: brain tool registration over calendar_query.

Fixture/stub only — no vault, no network.  The brain door
must delegate to the slice-1 composition (identical answers
by construction, same as the #437 HTTP door), declare the
narrow ``sched.read`` rung (personal events, not net.out),
needs_brain=False, idempotent, and refuse garbage, unknown
arguments, seam injection and writes by name.
"""

import inspect
import unittest
from unittest import mock

from nomorals.tools import calendar_query as cq


def _registered(context=None):
    captured = {}

    class FakeRegistry:
        def register(self, name, **kwargs):
            captured[name] = kwargs

            def deco(fn):
                captured[name]["handler"] = fn
                return fn

            return deco

    registry = FakeRegistry()
    registry.context = context
    cq.register(registry)
    return captured, registry


class RegistrationTests(unittest.TestCase):
    def test_one_tool_with_narrow_declarations(self):
        captured, _ = _registered()
        self.assertEqual(sorted(captured), ["personal_calendar"])
        spec = captured["personal_calendar"]
        # sched.read, never net.out: owner's events must not
        # widen to every net.out role preset.
        self.assertEqual(spec["capability"], "sched.read")
        self.assertIs(spec["needs_brain"], False)
        self.assertTrue(spec["read_only"])
        self.assertIs(spec["annotations"]["idempotent"], True)
        self.assertIs(spec["annotations"]["open_world"], True)
        self.assertTrue(spec["examples"])
        # sched.read derives no outputs/cost/latency graph
        # dimension, so the author declares them — unknown
        # ceilings must not rise for this tool.
        graph = spec["metadata"]["graph"]
        self.assertEqual(graph["outputs"], "calendar.event")
        self.assertEqual(graph["cost"], "external")
        self.assertEqual(graph["latency"], "network")

    def test_schema_truth_declared_params_match_handler(self):
        spec = _registered()[0]["personal_calendar"]
        handler_params = set(inspect.signature(
            spec["handler"]).parameters) - {"unknown"}
        self.assertEqual(set(spec["parameters"]), handler_params)
        # Trusted in-process seams, never brain-suppliable.
        for seam in ("connector", "context", "now"):
            self.assertNotIn(seam, spec["parameters"])

    def test_description_names_stacks_gates_and_privacy(self):
        description = _registered()[0][
            "personal_calendar"]["description"]
        self.assertIn("write_gate", description)
        self.assertIn("not_configured", description)
        self.assertIn("CONTENT", description)
        self.assertIn("count", description)


class DispatchTests(unittest.TestCase):
    def test_dispatch_delegates_identically_with_context(self):
        sentinel = {"ok": True, "action": "agenda", "rows": []}
        seen = {}
        ctx = object()
        captured, _ = _registered(context=ctx)
        handler = captured["personal_calendar"]["handler"]

        def fake_query(action, **kwargs):
            seen["action"] = action
            seen.update(kwargs)
            return sentinel

        with mock.patch.object(cq, "calendar_query", fake_query):
            out = handler(action="agenda", days=3, limit=5)
        self.assertIs(out, sentinel)
        # Only provided parameters pass through; context is the
        # registry's per-call context, read in the handler.
        self.assertEqual(seen, {"action": "agenda",
                                "context": ctx,
                                "days": 3, "limit": 5})

    def test_context_read_per_call_not_captured(self):
        captured, registry = _registered(context="first")
        handler = captured["personal_calendar"]["handler"]
        seen = []
        with mock.patch.object(
                cq, "calendar_query",
                lambda action, **kw: seen.append(kw["context"])):
            handler()
            registry.context = "second"
            handler()
        self.assertEqual(seen, ["first", "second"])

    def test_status_touches_nothing_and_names_brain_door(self):
        handler = _registered()[0]["personal_calendar"]["handler"]
        out = handler()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "status")
        self.assertIn("personal_calendar", out["doors"])
        gcal = [s for s in out["stacks"]
                if s["id"] == "gcalendar"][0]
        self.assertIn("brain tool personal_calendar",
                      gcal["doors"])

    def test_status_with_args_refuses_not_laundered(self):
        handler = _registered()[0]["personal_calendar"]["handler"]
        out = handler(action="status", days=3)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")

    def test_writes_refuse_write_gate(self):
        handler = _registered()[0]["personal_calendar"]["handler"]
        for action in ("add", "create", "update", "delete"):
            out = handler(action=action)
            self.assertFalse(out["ok"], action)
            self.assertEqual(out["error_kind"], "write_gate")

    def test_unknown_and_seam_injection_named(self):
        handler = _registered()[0]["personal_calendar"]["handler"]
        for kwargs in ({"bogus": 1},
                       {"connector": object()},
                       {"context": object()},
                       {"now": object()},
                       {"connector": object(), "bogus": 1}):
            out = handler(action="agenda", **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input")
            for name in kwargs:
                self.assertIn(name, out["error"])

    def test_garbage_refuses_before_connector(self):
        handler = _registered()[0]["personal_calendar"]["handler"]
        for kwargs in ({"action": "agenda", "days": True},
                       {"action": "agenda", "days": 0},
                       {"action": "agenda", "days": 32},
                       {"action": "agenda", "limit": 0},
                       {"action": "agenda", "offset": -1},
                       {"action": "search"},
                       {"action": "get"},
                       {"action": "dance"},
                       {"action": 7}):
            out = handler(**kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input")


class CensusInvariantTests(unittest.TestCase):
    def test_census_arithmetic_holds(self):
        # No hardcoded census literal here (stale-numbers
        # gate): one more declared-False tool, undeclared
        # ceiling unchanged, needs-brain census unmoved.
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
        self.assertGreaterEqual(GRAPH_DECLARED["outputs"], 1)
        self.assertGreaterEqual(GRAPH_DECLARED["idempotency"], 1)


if __name__ == "__main__":
    unittest.main()
