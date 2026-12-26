"""Schema-vs-handler guard: advertised schema must be dispatchable.

Probed defects (2026-12-25): declared parameters the handler rejects,
handler parameters the schema hides, _infer_parameters advertising
required ``args``/``kwargs``, positional-only parameters dispatch
cannot pass. The action-verb ``**kwargs`` pattern is legitimate:
literal consumption is the real surface and must be declared.
"""

from __future__ import annotations

import functools
import unittest
from types import SimpleNamespace

from nomorals.tools.registry import ToolSpec
from nomorals.tools.schema_handler_guard import (
    NO_DEFAULT,
    delegated_parameter_specs,
    schema_handler_census,
    schema_handler_report,
)


def _spec(fn, parameters, **overrides):
    base = {"name": "example", "fn": fn, "parameters": parameters,
            "metadata": {}}
    base.update(overrides)
    return SimpleNamespace(**base)


def _cats(report):
    return {(f.category, f.param) for f in report.findings}


class SchemaHandlerGuardTests(unittest.TestCase):
    def test_clean_exact_match(self):
        def handler(url, limit=10):
            return url, limit
        report = schema_handler_report(_spec(handler, {
            "url": {"type": "string", "required": True},
            "limit": {"type": "integer"}}))
        self.assertEqual(report.status, "clean")
        self.assertEqual(report.findings, ())

    def test_declared_ghost_param_rejected(self):
        def handler(x):
            return x
        report = schema_handler_report(_spec(handler, {
            "x": {"required": True}, "ghost": {"type": "string"}}))
        self.assertEqual(report.status, "flagged")
        self.assertIn(("rejected", "ghost"), _cats(report))

    def test_undeclared_handler_param_hidden(self):
        def handler(url, token):
            return url, token
        report = schema_handler_report(_spec(
            handler, {"url": {"required": True}}))
        self.assertIn(("undeclared_accepted", "token"), _cats(report))
        detail = [f.detail for f in report.findings
                  if f.param == "token"][0]
        self.assertIn("requires", detail)

    def test_required_mismatch_both_directions(self):
        def handler(a, b=1):
            return a, b
        report = schema_handler_report(_spec(handler, {
            "a": {"type": "string"},
            "b": {"type": "integer", "required": True}}))
        self.assertEqual(_cats(report), {
            ("required_mismatch", "a"), ("required_mismatch", "b")})


    def test_toolspec_reconciles_handler_required_upward(self):
        def handler(slug, chapters=6):
            return slug, chapters
        spec = ToolSpec(
            name="example", fn=handler, capability="fs.read",
            parameters={
                "slug": "str — the story slug",
                "chapters": "int (optional, 6) — chapter count",
            })
        self.assertTrue(spec.parameters["slug"]["required"])
        self.assertNotIn("required", spec.parameters["chapters"])
        self.assertEqual(
            spec.schema()["parameters"]["required"], ["slug"])
        report = schema_handler_report(spec)
        self.assertEqual(report.status, "clean")

    def test_toolspec_preserves_semantic_required_with_default(self):
        def handler(action=""):
            return action
        spec = ToolSpec(
            name="example", fn=handler, capability="fs.read",
            parameters={"action": {"type": "string",
                                   "required": True}})
        # Upward only: the author's semantic requirement stands and
        # the guard keeps censusing the mismatch for argument.
        self.assertTrue(spec.parameters["action"]["required"])
        report = schema_handler_report(spec)
        self.assertEqual(_cats(report),
                         {("required_mismatch", "action")})

    def test_toolspec_reconciliation_leaves_undeclared_alone(self):
        def handler(url, token):
            return url, token
        spec = ToolSpec(
            name="example", fn=handler, capability="net.out",
            parameters={"url": "str — the url"})
        self.assertTrue(spec.parameters["url"]["required"])
        self.assertNotIn("token", spec.parameters)
        report = schema_handler_report(spec)
        self.assertEqual(_cats(report),
                         {("undeclared_accepted", "token")})

    def test_variadic_names_in_schema_flagged(self):
        def handler(action="", *args, **kwargs):
            return kwargs.get("query")
        report = schema_handler_report(_spec(handler, {
            "action": {}, "args": {"required": True},
            "kwargs": {"required": True}, "query": {}}))
        self.assertIn(("variadic_schema", "args"), _cats(report))
        self.assertIn(("variadic_schema", "kwargs"), _cats(report))
        self.assertNotIn(("swallowed_unconsumed", "query"),
                         _cats(report))

    def test_positional_only_rejected_and_unreachable(self):
        def handler(a, /, b=1):
            return a, b
        declared = schema_handler_report(_spec(handler, {
            "a": {"required": True}, "b": {}}))
        self.assertIn(("rejected", "a"), _cats(declared))
        hidden = schema_handler_report(_spec(handler, {"b": {}}))
        self.assertIn(("unreachable_required", "a"), _cats(hidden))

    def test_action_verb_consumed_keys_are_surface(self):
        def handler(action="", **kwargs):
            if action == "search":
                return kwargs.get("query"), kwargs["limit"]
            return "preset" in kwargs
        clean = schema_handler_report(_spec(handler, {
            "action": {}, "query": {}, "limit": {}, "preset": {}}))
        self.assertEqual(clean.status, "clean")
        self.assertEqual(clean.consumed_kwargs,
                         ("limit", "preset", "query"))
        hidden = schema_handler_report(_spec(handler, {"action": {}}))
        self.assertEqual(_cats(hidden), {
            ("undeclared_consumed", "limit"),
            ("undeclared_consumed", "preset"),
            ("undeclared_consumed", "query")})

    def test_swallowed_unconsumed_schema_param(self):
        def handler(action="", **kwargs):
            return kwargs.get("query")
        report = schema_handler_report(_spec(handler, {
            "action": {}, "query": {}, "ghost": {}}))
        self.assertEqual(_cats(report),
                         {("swallowed_unconsumed", "ghost")})

    def test_kwargs_alias_consumption_tracked(self):
        def handler(**kwargs):
            params = kwargs
            return params.get("query")
        report = schema_handler_report(_spec(handler, {"query": {}}))
        self.assertEqual(report.status, "clean")

    def test_opaque_forwarding_is_unknown_not_clean(self):
        def handler(action="", **kwargs):
            return _delegate(**kwargs)
        report = schema_handler_report(_spec(handler, {
            "action": {}, "anything": {}}))
        self.assertEqual(report.status, "unknown")
        self.assertIn("forwards", report.unknown_reason)
        # Swallowed cannot be proven under opaque forwarding.
        self.assertEqual(report.findings, ())


    def test_sync_wrapper_forwarding_to_delegate_enumerated(self):
        def impl(action, query="", **kwargs):
            return query, kwargs.get("limit")
        def handler(action, **kwargs):
            return impl(action, **kwargs)
        # impl is a closure cell of handler: resolvable one hop.
        clean = schema_handler_report(_spec(handler, {
            "action": {"required": True}, "query": {}, "limit": {}}))
        self.assertEqual(clean.status, "clean")
        self.assertEqual(clean.consumed_kwargs, ("limit", "query"))
        hidden = schema_handler_report(_spec(handler, {
            "action": {"required": True}}))
        self.assertEqual(_cats(hidden), {
            ("undeclared_delegated", "limit"),
            ("undeclared_delegated", "query")})

    def test_forwarding_cycle_stays_unknown(self):
        def handler(action="", **kwargs):
            return handler(action, **kwargs)
        report = schema_handler_report(_spec(handler, {
            "action": {}, "anything": {}}))
        self.assertEqual(report.status, "unknown")

    def test_delegated_specs_carry_signature_metadata(self):
        def impl(action, query: str = "", limit: int = 10, **kwargs):
            return query, limit, kwargs.get("cursor")
        def handler(action, **kwargs):
            return impl(action, **kwargs)
        specs = delegated_parameter_specs(handler)
        self.assertEqual(set(specs), {"query", "limit", "cursor"})
        self.assertEqual(specs["limit"]["default"], 10)
        self.assertFalse(specs["limit"]["delegate_required"])
        self.assertTrue(specs["cursor"]["literal"])
        self.assertIs(specs["cursor"]["default"], NO_DEFAULT)

    def test_toolspec_declares_delegated_surface(self):
        def impl(action, query: str = "", limit: int = 10, **kwargs):
            return query, limit, kwargs.get("cursor")
        def handler(action, **kwargs):
            return impl(action, **kwargs)
        spec = ToolSpec(
            name="example", fn=handler, capability="net.out",
            parameters={"action": "str — the action"})
        self.assertEqual(spec.parameters["limit"]["type"], "integer")
        self.assertEqual(spec.parameters["limit"]["default"], 10)
        self.assertEqual(spec.parameters["query"]["type"], "string")
        self.assertEqual(spec.parameters["cursor"]["type"], "any")
        # Declared delegated parameters are never required: they may
        # belong to one action or one forwarding branch only.
        for name in ("query", "limit", "cursor"):
            self.assertNotIn("required", spec.parameters[name])
        report = schema_handler_report(spec)
        self.assertEqual(report.status, "clean")

    def test_toolspec_delegated_explicit_declaration_wins(self):
        def impl(action, limit=10):
            return limit
        def handler(action, **kwargs):
            return impl(action, **kwargs)
        spec = ToolSpec(
            name="example", fn=handler, capability="net.out",
            parameters={
                "action": {"required": True},
                "limit": {"type": "integer",
                          "description": "author wording"}})
        self.assertEqual(
            spec.parameters["limit"]["description"], "author wording")
        self.assertNotIn("default", spec.parameters["limit"])

    def test_toolspec_never_auto_declares_sensitive_delegated(self):
        def impl(action, query="", token="", api_key="",
                 confirm="", context=None, _df=None):
            return query
        def handler(action, **kwargs):
            return impl(action, **kwargs)
        spec = ToolSpec(
            name="example", fn=handler, capability="net.out",
            parameters={"action": {"required": True}})
        self.assertIn("query", spec.parameters)
        for name in ("token", "api_key", "confirm", "context", "_df"):
            self.assertNotIn(name, spec.parameters)
        # The residual stays censused, not silently absorbed: the
        # author declares it explicitly or exempts it with a reason.
        report = schema_handler_report(spec)
        self.assertEqual(_cats(report), {
            ("undeclared_delegated", name)
            for name in ("token", "api_key", "confirm", "context",
                         "_df")})

    def test_toolspec_branch_union_and_conflicting_defaults(self):
        def impl_a(action, mode="fast", only_a=""):
            return mode, only_a
        def impl_b(action, mode="slow", only_b=""):
            return mode, only_b
        def handler(action, **kwargs):
            if action == "a":
                return impl_a(action, **kwargs)
            return impl_b(action, **kwargs)
        spec = ToolSpec(
            name="example", fn=handler, capability="net.out",
            parameters={"action": {"required": True}})
        self.assertIn("only_a", spec.parameters)
        self.assertIn("only_b", spec.parameters)
        # Branches disagree on the default: advertise none rather
        # than a default only one branch honours.
        self.assertNotIn("default", spec.parameters["mode"])
        report = schema_handler_report(spec)
        self.assertEqual(report.status, "clean")

    def test_toolspec_opaque_forwarding_declares_nothing(self):
        def handler(action="", **kwargs):
            return _delegate(**kwargs)
        spec = ToolSpec(
            name="example", fn=handler, capability="net.out",
            parameters={"action": {}})
        self.assertEqual(set(spec.parameters), {"action"})
        report = schema_handler_report(spec)
        self.assertEqual(report.status, "unknown")

    def test_toolspec_delegate_required_described_not_required(self):
        def impl(action, slug):
            return slug
        def handler(action, **kwargs):
            return impl(action, **kwargs)
        spec = ToolSpec(
            name="example", fn=handler, capability="net.out",
            parameters={"action": {"required": True}})
        self.assertIn("slug", spec.parameters)
        self.assertNotIn("required", spec.parameters["slug"])
        self.assertIn("requires it",
                      spec.parameters["slug"]["description"])
        self.assertEqual(schema_handler_report(spec).status, "clean")

    def test_dynamic_key_is_unknown(self):
        def handler(key="", **kwargs):
            return kwargs.get(key)
        report = schema_handler_report(_spec(handler, {"key": {}}))
        self.assertEqual(report.status, "unknown")

    def test_partial_preset_param_rejected(self):
        def handler(url, token):
            return url, token
        bound = functools.partial(handler, token="preset")
        report = schema_handler_report(_spec(bound, {
            "url": {"required": True}, "token": {}}))
        self.assertIn(("rejected", "token"), _cats(report))
        clean = schema_handler_report(_spec(
            bound, {"url": {"required": True}}))
        self.assertEqual(clean.status, "clean")

    def test_exemption_needs_reason_and_must_match(self):
        def handler(x):
            return x
        exempt = schema_handler_report(_spec(
            handler, {"x": {"required": True}, "ghost": {}},
            metadata={"schema_handler": {"exempt_params": {
                "ghost": "legacy alias stripped by the caller"}}}))
        self.assertEqual(exempt.status, "clean")
        self.assertEqual(len(exempt.exempted), 1)
        with self.assertRaises(ValueError):
            schema_handler_report(_spec(
                handler, {"x": {"required": True}, "ghost": {}},
                metadata={"schema_handler": {
                    "exempt_params": {"ghost": "  "}}}))
        with self.assertRaises(ValueError):
            schema_handler_report(_spec(
                handler, {"x": {"required": True}},
                metadata={"schema_handler": {"exempt_params": {
                    "ghost": "stale exemption"}}}))
        with self.assertRaises(ValueError):
            schema_handler_report(_spec(
                handler, {"x": {"required": True}},
                metadata={"schema_handler": {"exempt": {}}}))

    def test_opaque_reason_exempts_unknown(self):
        def handler(**kwargs):
            return _delegate(**kwargs)
        report = schema_handler_report(_spec(
            handler, {}, metadata={"schema_handler": {
                "opaque_reason": "pure forwarder to the delegate "
                                 "tool, whose schema is the surface"}}))
        self.assertEqual(report.status, "clean")

    def test_unreadable_signature_is_unknown(self):
        report = schema_handler_report(_spec(
            _Builtin(), {}))
        self.assertIn(report.status, ("clean", "unknown"))

    def test_census_counts_tools_and_params(self):
        def clean_fn(x):
            return x

        def ghost_fn(x):
            return x
        census = schema_handler_census([
            _spec(clean_fn, {"x": {"required": True}}, name="clean"),
            _spec(ghost_fn, {"x": {"required": True}, "g1": {},
                             "g2": {}}, name="ghost"),
        ])
        self.assertEqual(census["tools"], 2)
        self.assertEqual(census["status"],
                         {"clean": 1, "flagged": 1, "unknown": 0})
        self.assertEqual(census["category_tools"]["rejected"], 1)
        self.assertEqual(census["category_params"]["rejected"], 2)
        self.assertEqual(census["findings"],
                         ["ghost:rejected:g1", "ghost:rejected:g2"])


def _delegate(**kwargs):
    return kwargs


class _Builtin:
    __signature__ = None

    def __call__(self, **kwargs):
        return kwargs


if __name__ == "__main__":
    unittest.main()
