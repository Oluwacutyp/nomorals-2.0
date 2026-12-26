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

from nomorals.tools.schema_handler_guard import (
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

    def test_nested_shadow_does_not_consume(self):
        # Breaker PR31: inner/lambda parameter shadowing counted
        # the outer **kwargs key consumed and censused clean.
        def handler(action="", **kwargs):
            def inner(kwargs):
                return kwargs.get("secret")
            return inner, (lambda kwargs: kwargs.get("secret"))
        report = schema_handler_report(_spec(handler, {
            "action": {}, "secret": {}}))
        self.assertEqual(report.consumed_kwargs, ())
        self.assertIn(("swallowed_unconsumed", "secret"),
                      _cats(report))

    def test_rebind_and_dead_code_do_not_consume(self):
        def rebound(action="", **kwargs):
            kwargs = {"secret": 1}
            return kwargs.get("secret")
        def dead(action="", **kwargs):
            if False:
                return kwargs.get("secret")
            return None
        def after_return(action="", **kwargs):
            return None
            kwargs.get("secret")  # noqa: unreachable seed
        for handler in (rebound, dead, after_return):
            report = schema_handler_report(_spec(handler, {
                "action": {}, "secret": {}}))
            self.assertEqual(report.consumed_kwargs, ())
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report))

    def test_alias_rebind_does_not_consume(self):
        def handler(**kwargs):
            params = kwargs
            params = {}
            return params.get("secret")
        report = schema_handler_report(_spec(
            handler, {"secret": {}}))
        self.assertIn(("swallowed_unconsumed", "secret"),
                      _cats(report))

    def test_escape_is_unknown_not_clean(self):
        def iterated(**kwargs):
            return [k for k in kwargs]
        def returned(**kwargs):
            return kwargs
        def unpacked(**kwargs):
            return {**kwargs}
        for handler in (iterated, returned, unpacked):
            report = schema_handler_report(_spec(handler, {}))
            self.assertEqual(report.status, "unknown")

    def test_closure_read_is_unknown_not_clean(self):
        def handler(action="", **kwargs):
            def inner():
                return kwargs.get("secret")
            return inner()
        report = schema_handler_report(_spec(handler, {
            "action": {}, "secret": {}}))
        self.assertEqual(report.status, "unknown")
        self.assertEqual(report.consumed_kwargs, ())

    def test_opaque_exemption_is_censused(self):
        def handler(**kwargs):
            return _delegate(**kwargs)
        spec = _spec(handler, {}, metadata={"schema_handler": {
            "opaque_reason": "pure forwarder to the delegate"}})
        report = schema_handler_report(spec)
        self.assertEqual(report.status, "clean")
        self.assertTrue(report.opaque_exempted)
        self.assertEqual(
            [(f.category, f.param) for f in report.exempted],
            [("opaque", "kwargs")])
        census = schema_handler_census([spec])
        self.assertEqual(census["exempted_tools"], 1)
        self.assertEqual(census["opaque_exempted_tools"], 1)
        self.assertEqual(census["opaque_exempted"], ["example"])
        # A stale opaque_reason on a readable handler is refused.
        def readable(x):
            return x
        with self.assertRaises(ValueError):
            schema_handler_report(_spec(
                readable, {"x": {"required": True}},
                metadata={"schema_handler": {
                    "opaque_reason": "stale exemption"}}))

    def test_write_only_subscript_does_not_consume(self):
        # Re-Breaker PR31: kwargs["secret"] = 1 counted consumed
        # and censused clean; kwargs["secret"] += 1 reads, so it
        # does consume and must not be flagged.
        def write_only(**kwargs):
            kwargs["secret"] = 1
            return None
        def augmented(**kwargs):
            kwargs["secret"] += 1
            return None
        def dynamic_write(key="", **kwargs):
            kwargs[key] = 1
            return None
        report = schema_handler_report(_spec(
            write_only, {"secret": {}}))
        self.assertEqual(report.consumed_kwargs, ())
        self.assertIn(("swallowed_unconsumed", "secret"),
                      _cats(report))
        report = schema_handler_report(_spec(
            augmented, {"secret": {}}))
        self.assertEqual(report.status, "clean")
        self.assertEqual(report.consumed_kwargs, ("secret",))
        report = schema_handler_report(_spec(
            dynamic_write, {"key": {}, "secret": {}}))
        self.assertEqual(report.status, "flagged")
        self.assertIn(("swallowed_unconsumed", "secret"),
                      _cats(report))

    def test_match_captures_and_type_alias_rebind(self):
        # Re-Breaker PR31: match captures and type aliases rebound
        # kwargs without invalidating the alias.
        def capture(action="", **kwargs):
            match action:
                case kwargs:
                    return kwargs.get("secret")
        def mapping(action=None, **kwargs):
            match action:
                case {"a": kwargs}:
                    return kwargs.get("secret")
        def star(action=None, **kwargs):
            match action:
                case [*kwargs]:
                    return kwargs.get("secret")
        def rest(action=None, **kwargs):
            match action:
                case {**kwargs}:
                    return kwargs.get("secret")
        def alias(**kwargs):
            type kwargs = int
            return kwargs.get("secret")
        for handler in (capture, mapping, star, rest):
            report = schema_handler_report(_spec(handler, {
                "action": {}, "secret": {}}))
            self.assertEqual(report.consumed_kwargs, ())
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report))
        report = schema_handler_report(_spec(alias, {"secret": {}}))
        self.assertEqual(report.consumed_kwargs, ())
        self.assertIn(("swallowed_unconsumed", "secret"),
                      _cats(report))
        # Reading kwargs to drive the match still consumes.
        def driven(**kwargs):
            match kwargs.get("action"):
                case "search":
                    return kwargs.get("secret")
                case _:
                    return None
        report = schema_handler_report(_spec(driven, {
            "action": {}, "secret": {}}))
        self.assertEqual(report.status, "clean")

    def test_walrus_in_comprehension_rebinds_outer(self):
        # Re-Breaker PR31: a walrus in a comprehension binds the
        # containing scope, generator expressions included.
        def listcomp(**kwargs):
            [(kwargs := {"secret": 1}) for _ in [1]]
            return kwargs.get("secret")
        def genexp(**kwargs):
            gen = ((kwargs := {"secret": 1}) for _ in [1])
            return kwargs.get("secret"), gen
        for handler in (listcomp, genexp):
            report = schema_handler_report(_spec(
                handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, ())
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report))
        # The comprehension target itself does not leak.
        def target_shadow(**kwargs):
            [kwargs.get("other") for kwargs in [{"other": 1}]]
            return kwargs.get("secret")
        report = schema_handler_report(_spec(
            target_shadow, {"secret": {}}))
        self.assertEqual(report.status, "clean")
        self.assertEqual(report.consumed_kwargs, ("secret",))

    def test_locals_vars_eval_escape_is_unknown(self):
        # Re-Breaker PR31: locals()/vars()/eval reach **kwargs
        # without naming it, so a literal get afterwards is not
        # proof of the whole surface.
        def via_locals(**kwargs):
            locals()
            return kwargs.get("secret")
        def via_vars(**kwargs):
            vars()
            return kwargs.get("secret")
        def via_eval(**kwargs):
            eval("1")
            return kwargs.get("secret")
        for handler in (via_locals, via_vars, via_eval):
            report = schema_handler_report(_spec(
                handler, {"secret": {}}))
            self.assertEqual(report.status, "unknown")
        # vars(obj) reads only obj; a shadowed eval is not the
        # builtin. Neither escapes.
        def vars_obj(**kwargs):
            vars(_delegate)
            return kwargs.get("secret")
        def shadowed_eval(**kwargs):
            eval = lambda text: 1  # noqa: E731
            eval("1")
            return kwargs.get("secret")
        for handler in (vars_obj, shadowed_eval):
            report = schema_handler_report(_spec(
                handler, {"secret": {}}))
            self.assertEqual(report.status, "clean")

    def test_const_dead_code_does_not_consume(self):
        # Re-Breaker PR31: assert False, an empty for, and a
        # constant-false comparison prove no consumption.
        def after_assert(**kwargs):
            assert False
            return kwargs.get("secret")
        def empty_for(**kwargs):
            for _ in []:
                return kwargs.get("secret")
            return None
        def const_compare(**kwargs):
            if 1 == 2:
                return kwargs.get("secret")
            return None
        for handler in (after_assert, empty_for, const_compare):
            report = schema_handler_report(_spec(
                handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, ())
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report))
        # The live counterparts still consume: a for-else over an
        # empty iterable runs, and its target never binds.
        def empty_for_else(**kwargs):
            for kwargs in []:
                pass
            else:
                return kwargs.get("secret")
        def const_true(**kwargs):
            assert 1 == 1
            if 1 == 1:
                return kwargs.get("secret")
            return None
        for handler in (empty_for_else, const_true):
            report = schema_handler_report(_spec(
                handler, {"secret": {}}))
            self.assertEqual(report.status, "clean")
            self.assertEqual(report.consumed_kwargs, ("secret",))

    def test_unreachable_after_termination_does_not_consume(self):
        # Re-Breaker2 PR31 (8102991585): a read after a block
        # that always returns/raises is dead code, however the
        # termination is wrapped — if/while/try/match/for/with.
        def if_true(**kwargs):
            if True:
                return 1
            return kwargs.get("secret")
        def try_finally(**kwargs):
            try:
                return 1
            finally:
                pass
            return kwargs.get("secret")
        def while_true(**kwargs):
            while True:
                return 1
            return kwargs.get("secret")
        def try_else_dead(**kwargs):
            try:
                raise ValueError
            except ValueError:
                pass
            else:
                return kwargs.get("secret")
            return None
        def match_miss(**kwargs):
            match 1:
                case 2:
                    return kwargs.get("secret")
            return None
        def match_hit_returns(**kwargs):
            match 1:
                case 1:
                    return 1
            return kwargs.get("secret")
        def for_nonempty_returns(**kwargs):
            for _ in [1]:
                return 1
            else:
                return kwargs.get("secret")
        def except_dead(**kwargs):
            try:
                return 1
            except ValueError:
                return kwargs.get("secret")
        def both_branches_return(action="", **kwargs):
            if action:
                return 1
            else:
                return 2
            return kwargs.get("secret")
        for handler, params in (
                (if_true, {"secret": {}}),
                (try_finally, {"secret": {}}),
                (while_true, {"secret": {}}),
                (try_else_dead, {"secret": {}}),
                (match_miss, {"secret": {}}),
                (match_hit_returns, {"secret": {}}),
                (for_nonempty_returns, {"secret": {}}),
                (except_dead, {"secret": {}}),
                (both_branches_return,
                 {"action": {}, "secret": {}})):
            report = schema_handler_report(_spec(handler, params))
            self.assertEqual(report.consumed_kwargs, ())
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report))

    def test_reachable_after_termination_still_consumes(self):
        # Live counterparts: break, a matching handler, finally,
        # a wildcard case, and a rebind on a returning branch
        # must not suppress a reachable read.
        def while_break(**kwargs):
            while True:
                break
            return kwargs.get("secret")
        def except_live(**kwargs):
            try:
                raise ValueError
            except ValueError:
                return kwargs.get("secret")
        def finally_live(**kwargs):
            try:
                return 1
            finally:
                return kwargs.get("secret")
        def match_wildcard(**kwargs):
            match 1:
                case 2:
                    return 1
                case _:
                    return kwargs.get("secret")
        def for_break(**kwargs):
            for _ in [1]:
                break
            else:
                return 1
            return kwargs.get("secret")
        def branch_rebind_returns(action="", **kwargs):
            if action:
                kwargs = {"secret": 1}
                return 1
            return kwargs.get("secret")
        for handler, params in (
                (while_break, {"secret": {}}),
                (except_live, {"secret": {}}),
                (finally_live, {"secret": {}}),
                (match_wildcard, {"secret": {}}),
                (for_break, {"secret": {}}),
                (branch_rebind_returns,
                 {"action": {}, "secret": {}})):
            report = schema_handler_report(_spec(handler, params))
            self.assertEqual(report.status, "clean")
            self.assertEqual(report.consumed_kwargs, ("secret",))

    def test_dead_reads_rebreaker3_do_not_consume(self):
        # Re-Breaker3 8103063182: empty exit set, eager-comp dead
        # element, function-scope annotation, termination calls,
        # and handlers after a provably safe body.
        def while_true_pass(**kwargs):
            while True:
                pass
            return kwargs.get("secret")
        def while_true_continue(**kwargs):
            while True:
                continue
            return kwargs.get("secret")
        def while_true_assign(**kwargs):
            while True:
                x = 1
            return kwargs.get("secret")
        def comp_empty(**kwargs):
            return [kwargs.get("secret") for _ in []]
        def comp_empty_str(**kwargs):
            return [kwargs.get("secret") for _ in ""]
        def comp_set_range0(**kwargs):
            return {kwargs.get("secret") for _ in range(0)}
        def comp_dict_empty(**kwargs):
            return {kwargs.get("secret"): 1 for _ in []}
        def comp_if_false(**kwargs):
            return [kwargs.get("secret") for _ in [1] if False]
        def comp_nested_empty(**kwargs):
            return [[kwargs.get("secret") for _ in []]
                    for _ in [1]]
        def comp_second_empty(**kwargs):
            return [kwargs.get("secret")
                    for _ in [1] for _ in []]
        def ann_local(**kwargs):
            x: kwargs.get("secret")
            return 1
        def ann_local_value(**kwargs):
            x: kwargs.get("secret") = 1
            return x
        def ann_complex_local(**kwargs):
            d = {}
            d["x"]: kwargs.get("secret") = 1
            return d
        def sys_exit(**kwargs):
            import sys
            sys.exit(1)
            return kwargs.get("secret")
        def os_exit(**kwargs):
            import os
            os._exit(1)
            return kwargs.get("secret")
        def os_abort(**kwargs):
            import os
            os.abort()
            return kwargs.get("secret")
        def builtin_exit(**kwargs):
            exit(1)
            return kwargs.get("secret")
        def builtin_quit(**kwargs):
            quit()
            return kwargs.get("secret")
        def from_sys_exit(**kwargs):
            from sys import exit
            exit(1)
            return kwargs.get("secret")
        def try_const_assign(**kwargs):
            try:
                x = 1
            except Exception:
                return kwargs.get("secret")
            return x
        def try_const_assign2(**kwargs):
            try:
                x = "a"
                y = 2
            except Exception:
                return kwargs.get("secret")
            return x
        def try_sys_exit_except_exception(**kwargs):
            import sys
            try:
                sys.exit(1)
            except Exception:
                return kwargs.get("secret")
            return 1
        def try_os_exit_finally(**kwargs):
            import os
            try:
                os._exit(1)
            finally:
                kwargs.get("secret")
        for handler in (
                while_true_pass, while_true_continue,
                while_true_assign, comp_empty, comp_empty_str,
                comp_set_range0, comp_dict_empty, comp_if_false,
                comp_nested_empty, comp_second_empty, ann_local,
                ann_local_value, ann_complex_local, sys_exit,
                os_exit, os_abort, builtin_exit, builtin_quit,
                from_sys_exit, try_const_assign, try_const_assign2,
                try_sys_exit_except_exception, try_os_exit_finally):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, ())
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report))
        # A class-scope annotation may or may not evaluate
        # (future-annotations), so it is unknown, never clean.
        def ann_class(**kwargs):
            class Inner:
                x: kwargs.get("secret") = 1
            return Inner
        report = schema_handler_report(
            _spec(ann_class, {"secret": {}}))
        self.assertEqual(report.status, "unknown")

    def test_live_counterparts_rebreaker3_still_consume(self):
        def comp_nonempty(**kwargs):
            return [kwargs.get("secret") for _ in [1]]
        def comp_iter_read(**kwargs):
            return [1 for _ in [kwargs.get("secret")]]
        def comp_cond_read(**kwargs):
            return [1 for _ in [1] if kwargs.get("secret")]
        def ann_slice_read(**kwargs):
            d = {}
            d[kwargs.get("secret")]: int = 1
            return d
        def shadowed_exit(exit=None, **kwargs):
            exit(1)
            return kwargs.get("secret")
        def exit_arg_read(**kwargs):
            import sys
            sys.exit(kwargs.get("secret"))
        def conditional_exit(action="", **kwargs):
            import sys
            if action:
                sys.exit(1)
            return kwargs.get("secret")
        def try_call_except(**kwargs):
            try:
                print(1)
            except Exception:
                return kwargs.get("secret")
            return 1
        def try_sys_exit_except_systemexit(**kwargs):
            import sys
            try:
                sys.exit(1)
            except SystemExit:
                return kwargs.get("secret")
            return 1
        def try_sys_exit_finally(**kwargs):
            import sys
            try:
                sys.exit(1)
            finally:
                kwargs.get("secret")
        def walrus_alias_get(**kwargs):
            return (p := kwargs).get("secret")
        for handler, params in (
                (comp_nonempty, {"secret": {}}),
                (comp_iter_read, {"secret": {}}),
                (comp_cond_read, {"secret": {}}),
                (ann_slice_read, {"secret": {}}),
                (shadowed_exit, {"exit": {}, "secret": {}}),
                (exit_arg_read, {"secret": {}}),
                (conditional_exit, {"action": {}, "secret": {}}),
                (try_call_except, {"secret": {}}),
                (try_sys_exit_except_systemexit, {"secret": {}}),
                (try_sys_exit_finally, {"secret": {}}),
                (walrus_alias_get, {"secret": {}})):
            report = schema_handler_report(_spec(handler, params))
            self.assertEqual(report.status, "clean")
            self.assertEqual(report.consumed_kwargs, ("secret",))

    def test_const_env_and_deterministic_raise_do_not_consume(self):
        # Re-Breaker4 8103249284: a const bound to a local did
        # not fold, and deterministic-raise const expressions
        # were not exits, so dead reads censused clean.
        def const_if_false(**kwargs):
            x = False
            if x:
                return kwargs.get("secret")
            return 1
        def const_if_true_return(**kwargs):
            x = True
            if x:
                return 1
            return kwargs.get("secret")
        def const_while_false(**kwargs):
            x = 0
            while x:
                return kwargs.get("secret")
            return 1
        def const_for_empty(**kwargs):
            x = []
            for _ in x:
                return kwargs.get("secret")
            return 1
        def const_comp_empty(**kwargs):
            x = ""
            return [kwargs.get("secret") for _ in x]
        def const_boolop(**kwargs):
            flag = False
            return flag and kwargs.get("secret")
        def const_unpack(**kwargs):
            a, b = False, True
            if a:
                return kwargs.get("secret")
            return 1
        def const_walrus(**kwargs):
            if (x := False):
                return kwargs.get("secret")
            return 1
        def const_augassign(**kwargs):
            x = 1
            x -= 1
            if x:
                return kwargs.get("secret")
            return 1
        def const_copy(**kwargs):
            x = False
            y = x
            if y:
                return kwargs.get("secret")
            return 1
        def const_annassign(**kwargs):
            x: bool = False
            if x:
                return kwargs.get("secret")
            return 1
        def const_for_target(**kwargs):
            for x in [False]:
                if x:
                    return kwargs.get("secret")
            return 1
        def const_match_capture(**kwargs):
            match False:
                case x:
                    if x:
                        return kwargs.get("secret")
            return 1
        def const_while_true(**kwargs):
            x = True
            while x:
                pass
            return kwargs.get("secret")
        def const_branch_merge(**kwargs):
            if kwargs.get("other"):
                x = False
            else:
                x = False
            if x:
                return kwargs.get("secret")
            return 1
        def raise_div_zero(**kwargs):
            x = 1 / 0
            return kwargs.get("secret")
        def raise_mod_zero(**kwargs):
            x = 1 % 0
            return kwargs.get("secret")
        def raise_shift_negative(**kwargs):
            x = 1 << -1
            return kwargs.get("secret")
        def raise_index(**kwargs):
            x = [][0]
            return kwargs.get("secret")
        def raise_key(**kwargs):
            x = {}["k"]
            return kwargs.get("secret")
        def raise_attribute(**kwargs):
            x = None.foo
            return kwargs.get("secret")
        def raise_int_parse(**kwargs):
            x = int("x")
            return kwargs.get("secret")
        def raise_len_type(**kwargs):
            x = len(1)
            return kwargs.get("secret")
        def raise_call_const(**kwargs):
            x = (1)()
            return kwargs.get("secret")
        def raise_add_type(**kwargs):
            x = 1 + "a"
            return kwargs.get("secret")
        def raise_decode(**kwargs):
            x = b"\xff".decode()
            return kwargs.get("secret")
        def raise_unpack_mismatch(**kwargs):
            a, b = [1]
            return kwargs.get("secret")
        def raise_del_undeclared(**kwargs):
            del kwargs["nope"]
            return kwargs.get("secret")
        def raise_in_if_test(**kwargs):
            if 1 / 0:
                return 1
            return kwargs.get("secret")
        def raise_in_list_order(**kwargs):
            x = [1 / 0, kwargs.get("secret")]
            return x
        def raise_handler_mismatch(**kwargs):
            try:
                x = 1 / 0
            except ValueError:
                return kwargs.get("secret")
            return 1
        def raise_unbound_local(**kwargs):
            print(y)
            y = 1
            return kwargs.get("secret")
        for handler in (
                const_if_false, const_if_true_return,
                const_while_false, const_for_empty, const_comp_empty,
                const_boolop, const_unpack, const_walrus,
                const_augassign, const_copy, const_annassign,
                const_for_target, const_match_capture,
                const_while_true, const_branch_merge, raise_div_zero,
                raise_mod_zero, raise_shift_negative, raise_index,
                raise_key, raise_attribute, raise_int_parse,
                raise_len_type, raise_call_const, raise_add_type,
                raise_decode, raise_unpack_mismatch,
                raise_del_undeclared, raise_in_if_test,
                raise_in_list_order, raise_handler_mismatch,
                raise_unbound_local):
            report = schema_handler_report(
                _spec(handler, {"secret": {}, "other": {}}))
            self.assertNotIn("secret", report.consumed_kwargs,
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)

    def test_const_env_live_counterparts_still_consume(self):
        def const_true(**kwargs):
            x = True
            if x:
                return kwargs.get("secret")
            return 1
        def const_rebound(**kwargs):
            x = False
            x = True
            if x:
                return kwargs.get("secret")
            return 1
        def const_branch_rebound(**kwargs):
            x = False
            if print(1):
                x = True
            if x:
                return kwargs.get("secret")
            return 1
        def const_while_rebound(**kwargs):
            x = True
            while x:
                x = False
            else:
                return kwargs.get("secret")
        def const_mutated(**kwargs):
            x = []
            x.append(1)
            if x:
                return kwargs.get("secret")
            return 1
        def raise_matching_handler(**kwargs):
            try:
                x = 1 / 0
            except ZeroDivisionError:
                return kwargs.get("secret")
            return 1
        def raise_finally(**kwargs):
            try:
                x = 1 / 0
            finally:
                kwargs.get("secret")
        def read_before_raise(**kwargs):
            x = [kwargs.get("secret"), 1 / 0]
            return x
        def short_circuit_raise(**kwargs):
            x = False and 1 / 0
            return kwargs.get("secret")
        def shadowed_builtin(**kwargs):
            int = lambda value: 0
            x = int("x")
            return kwargs.get("secret")
        for handler in (
                const_true, const_rebound, const_branch_rebound,
                const_while_rebound, const_mutated,
                raise_matching_handler, raise_finally,
                read_before_raise, short_circuit_raise,
                shadowed_builtin):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, ("secret",),
                             handler.__name__)
        # A nested function / generator may run after the const
        # rebinds, so its read is unknown, never clean.
        def nested_const(**kwargs):
            x = False
            def inner():
                if x:
                    return kwargs.get("secret")
            x = True
            inner()
            return 1
        def genexp_const(**kwargs):
            x = False
            gen = (kwargs.get("secret") for _ in [1] if x)
            x = True
            return list(gen)
        for handler in (nested_const, genexp_const):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "unknown",
                             handler.__name__)

    def test_rebreaker5_dead_reads_do_not_consume(self):
        # Re-Breaker5 8103407734: isinstance/type/identity
        # folds, lazy builtin iterables, with-statement raises,
        # handler-type non-classes, and mutable-const method
        # folds all censused clean with the read unreachable.
        def isinstance_dead(**kwargs):
            if isinstance(1, str):
                return kwargs.get("secret")
            return 1
        def isinstance_tuple_dead(**kwargs):
            if isinstance(True, (str, bytes)):
                return kwargs.get("secret")
            return 1
        def issubclass_dead(**kwargs):
            if issubclass(int, str):
                return kwargs.get("secret")
            return 1
        def type_identity_dead(**kwargs):
            x = 1
            if type(x) is str:
                return kwargs.get("secret")
            return 1
        def identity_dead(**kwargs):
            if [] is []:
                return kwargs.get("secret")
            return 1
        def callable_dead(**kwargs):
            if callable(1):
                return kwargs.get("secret")
            return 1
        def getattr_dead(**kwargs):
            if getattr(1, "nope_xyz", False):
                return kwargs.get("secret")
            return 1
        def complex_dead(**kwargs):
            if complex(0, 0):
                return kwargs.get("secret")
            return 1
        def lazy_empty_dead(**kwargs):
            for _ in reversed([]):
                return kwargs.get("secret")
            return 1
        def lazy_zip_dead(**kwargs):
            for _ in zip([], [1]):
                return kwargs.get("secret")
            return 1
        def lazy_map_dead(**kwargs):
            for _ in map(str, []):
                return kwargs.get("secret")
            return 1
        def next_empty_dead(**kwargs):
            x = next(iter([]), None)
            if x:
                return kwargs.get("secret")
            return 1
        def next_raise_dead(**kwargs):
            x = next(iter([]))
            return kwargs.get("secret")
        def with_const_dead(**kwargs):
            with 1:
                return kwargs.get("secret")
        def suppress_mismatch_dead(**kwargs):
            from contextlib import suppress
            with suppress(ValueError):
                x = 1 / 0
            return kwargs.get("secret")
        def handler_nonclass_dead(**kwargs):
            try:
                raise ValueError
            except 1:
                return kwargs.get("secret")
        def handler_tuple_nonclass_dead(**kwargs):
            try:
                raise ValueError
            except (ValueError, 1):
                return kwargs.get("secret")
        def dict_get_dead(**kwargs):
            d = {"a": False}
            if d.get("a"):
                return kwargs.get("secret")
            return 1
        for handler in (
                isinstance_dead, isinstance_tuple_dead,
                issubclass_dead, type_identity_dead,
                identity_dead, callable_dead, getattr_dead,
                complex_dead, lazy_empty_dead, lazy_zip_dead,
                lazy_map_dead, next_empty_dead, next_raise_dead,
                with_const_dead, suppress_mismatch_dead,
                handler_nonclass_dead,
                handler_tuple_nonclass_dead, dict_get_dead):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)

    def test_rebreaker5_live_counterparts_still_consume(self):
        def isinstance_live(**kwargs):
            if isinstance(1, int):
                return kwargs.get("secret")
            return 1
        def type_live(**kwargs):
            if type(1) is int:
                return kwargs.get("secret")
            return 1
        def callable_live(**kwargs):
            if callable(len):
                return kwargs.get("secret")
            return 1
        def getattr_live(**kwargs):
            if getattr(1, "real", False):
                return kwargs.get("secret")
            return 1
        def complex_live(**kwargs):
            if complex(0, 1):
                return kwargs.get("secret")
            return 1
        def lazy_nonempty_live(**kwargs):
            for _ in reversed([1]):
                return kwargs.get("secret")
            return 1
        def next_live(**kwargs):
            if next(iter([1]), None):
                return kwargs.get("secret")
            return 1
        def suppress_match_live(**kwargs):
            from contextlib import suppress
            with suppress(ZeroDivisionError):
                x = 1 / 0
            return kwargs.get("secret")
        def handler_live(**kwargs):
            try:
                raise ValueError
            except ValueError:
                return kwargs.get("secret")
        def dict_get_live(**kwargs):
            d = {"a": True}
            if d.get("a"):
                return kwargs.get("secret")
            return 1
        def dict_mutated_live(**kwargs):
            d = {"a": False}
            d["a"] = True
            if d.get("a"):
                return kwargs.get("secret")
            return 1
        def shadowed_isinstance_live(**kwargs):
            isinstance = lambda value, kind: True
            if isinstance(1, str):
                return kwargs.get("secret")
            return 1
        for handler in (
                isinstance_live, type_live, callable_live,
                getattr_live, complex_live, lazy_nonempty_live,
                next_live, suppress_match_live, handler_live,
                dict_get_live, dict_mutated_live,
                shadowed_isinstance_live):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs, ("secret",),
                             handler.__name__)

    def test_rebreaker6_dead_reads_do_not_consume(self):
        # Re-Breaker6: binding lifecycle, match class patterns,
        # type-object folds, comprehension raises, call-kwargs
        # raises. Each read is unreachable; census must flag.
        def except_as_after(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                pass
            x = e
            return kwargs.get("secret")
        def del_then_use(**kwargs):
            x = 1
            del x
            y = x
            return kwargs.get("secret")
        def comp_no_leak(**kwargs):
            y = [x for x in [1]]
            z = x
            return kwargs.get("secret")
        def for_last_value(**kwargs):
            for x in [True, False]:
                pass
            if x:
                return kwargs.get("secret")
            return 1
        def unbound_augassign(**kwargs):
            x += kwargs.get("secret")
            return x
        def except_type_dead(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                if type(e) is TypeError:
                    return kwargs.get("secret")
            return 1
        def match_class_dead(**kwargs):
            match 1:
                case str():
                    return kwargs.get("secret")
            return 1
        def match_bool_dead(**kwargs):
            match 1:
                case bool():
                    return kwargs.get("secret")
            return 1
        def isinstance_generic_dead(**kwargs):
            x = isinstance(1, list[int])
            return kwargs.get("secret")
        def type_call_dead(**kwargs):
            if type(1)():
                return kwargs.get("secret")
            return 1
        def dunder_class_dead(**kwargs):
            if (1).__class__.__name__ == "str":
                return kwargs.get("secret")
            return 1
        def fromkeys_dead(**kwargs):
            if dict.fromkeys(["a"], False)["a"]:
                return kwargs.get("secret")
            return 1
        def comp_unpack_dead(**kwargs):
            y = [a for a, b in [(1,)]]
            return kwargs.get("secret")
        def setcomp_unhashable_dead(**kwargs):
            y = {[] for _ in [1]}
            return kwargs.get("secret")
        def genexp_unpack_dead(**kwargs):
            y = list(a for a, b in [(1,)])
            return kwargs.get("secret")
        def dup_kwarg_dead(**kwargs):
            x = dict(a=1, **{"a": 2})
            return kwargs.get("secret")
        def nonmapping_kwarg_dead(**kwargs):
            x = dict(**1)
            return kwargs.get("secret")
        def suppress_invalid_dead(**kwargs):
            from contextlib import suppress
            with suppress(1):
                x = 1 / 0
            return kwargs.get("secret")
        for handler in (
                except_as_after, del_then_use, comp_no_leak,
                for_last_value, unbound_augassign,
                except_type_dead, match_class_dead,
                match_bool_dead, isinstance_generic_dead,
                type_call_dead, dunder_class_dead, fromkeys_dead,
                comp_unpack_dead, setcomp_unhashable_dead,
                genexp_unpack_dead, dup_kwarg_dead,
                nonmapping_kwarg_dead, suppress_invalid_dead):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)

    def test_rebreaker6_live_counterparts_still_consume(self):
        def except_type_live(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                if type(e) is ValueError:
                    return kwargs.get("secret")
            return 1
        def comp_outer_live(**kwargs):
            x = True
            y = [x for x in [1]]
            if x:
                return kwargs.get("secret")
            return 1
        def for_last_live(**kwargs):
            for x in [False, True]:
                pass
            if x:
                return kwargs.get("secret")
            return 1
        def match_int_live(**kwargs):
            match True:
                case int():
                    return kwargs.get("secret")
            return 1
        def isinstance_shortcircuit_live(**kwargs):
            if isinstance(1, (int, list[int])):
                return kwargs.get("secret")
            return 1
        def type_call_live(**kwargs):
            if type(1)(2) == 2:
                return kwargs.get("secret")
            return 1
        def fromkeys_live(**kwargs):
            if dict.fromkeys(["a"], True)["a"]:
                return kwargs.get("secret")
            return 1
        def genexp_unconsumed_live(**kwargs):
            y = (a for a, b in [(1,)])
            return kwargs.get("secret")
        def dup_kwarg_arg_first_live(**kwargs):
            x = dict(a=kwargs.get("secret"), **{"a": 2})
            return x
        def suppress_invalid_no_exc_live(**kwargs):
            from contextlib import suppress
            with suppress(1):
                pass
            return kwargs.get("secret")
        def suppress_partial_match_live(**kwargs):
            from contextlib import suppress
            with suppress(ValueError, 1):
                raise ValueError
            return kwargs.get("secret")
        for handler in (
                except_type_live, comp_outer_live, for_last_live,
                match_int_live, isinstance_shortcircuit_live,
                type_call_live, fromkeys_live,
                genexp_unconsumed_live, dup_kwarg_arg_first_live,
                suppress_invalid_no_exc_live,
                suppress_partial_match_live):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs, ("secret",),
                             handler.__name__)

    def test_rebreaker7_dead_reads_do_not_consume(self):
        # Re-Breaker7: attribute write/delete on const objects,
        # invalid class definitions, unfolded builtin calls,
        # subscript augassign load, consumed-generator element
        # proofs, undefined global names. Each read is
        # unreachable; census must flag, never clean.
        def attr_int(**kwargs):
            x = 1
            x.foo = 2
            return kwargs.get("secret")
        def attr_list(**kwargs):
            x = []
            x.foo = 2
            return kwargs.get("secret")
        def attr_dict(**kwargs):
            x = {}
            x.foo = 2
            return kwargs.get("secret")
        def del_attr(**kwargs):
            x = 1
            del x.foo
            return kwargs.get("secret")
        def aug_attr(**kwargs):
            x = 1
            x.foo += 1
            return kwargs.get("secret")
        def setattr_int(**kwargs):
            setattr(1, "foo", 2)
            return kwargs.get("secret")
        def delattr_int(**kwargs):
            delattr(1, "foo")
            return kwargs.get("secret")
        def for_attr(**kwargs):
            x = 1
            for x.foo in [2]:
                pass
            return kwargs.get("secret")
        def with_attr(**kwargs):
            from contextlib import nullcontext
            x = 1
            with nullcontext(2) as x.foo:
                pass
            return kwargs.get("secret")
        def class_base_int(**kwargs):
            class C(1):
                pass
            return kwargs.get("secret")
        def class_base_str(**kwargs):
            class C("a"):
                pass
            return kwargs.get("secret")
        def class_meta_int(**kwargs):
            class C(metaclass=1):
                pass
            return kwargs.get("secret")
        def class_dup_base(**kwargs):
            class C(int, int):
                pass
            return kwargs.get("secret")
        def class_layout(**kwargs):
            class C(int, str):
                pass
            return kwargs.get("secret")
        def class_bool(**kwargs):
            class C(bool):
                pass
            return kwargs.get("secret")
        def class_kwarg(**kwargs):
            class C(foo=1):
                pass
            return kwargs.get("secret")
        def memoryview_int(**kwargs):
            memoryview(1)
            return kwargs.get("secret")
        def memoryview_str(**kwargs):
            memoryview("a")
            return kwargs.get("secret")
        def object_arg(**kwargs):
            object(1)
            return kwargs.get("secret")
        def super_int(**kwargs):
            super(1)
            return kwargs.get("secret")
        def vars_int(**kwargs):
            vars(1)
            return kwargs.get("secret")
        def compile_syntax(**kwargs):
            compile("x =", "<s>", "exec")
            return kwargs.get("secret")
        def compile_mode(**kwargs):
            compile("1", "<s>", "bogus")
            return kwargs.get("secret")
        def print_file(**kwargs):
            print("a", file=1)
            return kwargs.get("secret")
        def sub_aug_key(**kwargs):
            d = {}
            d["x"] += 1
            return kwargs.get("secret")
        def sum_genexp(**kwargs):
            sum(x for x in [1, "a"])
            return kwargs.get("secret")
        def join_genexp(**kwargs):
            "".join(x for x in [1])
            return kwargs.get("secret")
        def set_genexp(**kwargs):
            set([] for _ in [1])
            return kwargs.get("secret")
        def dict_genexp(**kwargs):
            dict((1,) for _ in [1])
            return kwargs.get("secret")
        def undef_load(**kwargs):
            y = totally_undefined_name_xyz
            return kwargs.get("secret")
        def undef_call(**kwargs):
            totally_undefined_name_xyz()
            return kwargs.get("secret")
        def undef_cond(**kwargs):
            if totally_undefined_name_xyz:
                pass
            return kwargs.get("secret")
        def undef_list(**kwargs):
            y = [totally_undefined_name_xyz]
            return kwargs.get("secret")
        for handler in (
                attr_int, attr_list, attr_dict, del_attr,
                aug_attr, setattr_int, delattr_int, for_attr,
                with_attr, class_base_int, class_base_str,
                class_meta_int, class_dup_base, class_layout,
                class_bool, class_kwarg, memoryview_int,
                memoryview_str, object_arg, super_int, vars_int,
                compile_syntax, compile_mode, print_file,
                sub_aug_key, sum_genexp, join_genexp, set_genexp,
                dict_genexp, undef_load, undef_call, undef_cond,
                undef_list):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)

    def test_rebreaker7_live_counterparts_still_consume(self):
        def attr_func(**kwargs):
            def f():
                pass
            f.foo = 2
            return kwargs.get("secret")
        def attr_class(**kwargs):
            class C:
                pass
            C.foo = 2
            return kwargs.get("secret")
        def class_int_base(**kwargs):
            class C(int):
                pass
            return kwargs.get("secret")
        def class_generic_base(**kwargs):
            class C(list[int]):
                pass
            return kwargs.get("secret")
        def class_body_read_live(**kwargs):
            # Body runs before creation raises: read is truthful.
            class C(1):
                y = kwargs.get("secret")
            return 1
        def memoryview_bytes(**kwargs):
            memoryview(b"a")
            return kwargs.get("secret")
        def object_ok(**kwargs):
            object()
            return kwargs.get("secret")
        def super_type_obj(**kwargs):
            super(int, 1)
            return kwargs.get("secret")
        def vars_type(**kwargs):
            vars(int)
            return kwargs.get("secret")
        def compile_ok(**kwargs):
            compile("1", "<s>", "eval")
            return kwargs.get("secret")
        def print_file_none(**kwargs):
            print("a", file=None)
            return kwargs.get("secret")
        def sub_aug_ok(**kwargs):
            d = {"x": 1}
            d["x"] += 1
            return kwargs.get("secret")
        def sum_genexp_ok(**kwargs):
            sum(x for x in [1, 2])
            return kwargs.get("secret")
        def join_genexp_ok(**kwargs):
            "".join(x for x in ["a"])
            return kwargs.get("secret")
        def global_present(**kwargs):
            y = schema_handler_report
            return kwargs.get("secret")
        def builtin_present(**kwargs):
            y = len
            return kwargs.get("secret")
        def import_then_use(**kwargs):
            import json
            y = json
            return kwargs.get("secret")
        def all_shortcircuit(**kwargs):
            all((1 / 0 if x else x) for x in [0, 1])
            return kwargs.get("secret")
        def genexp_unconsumed(**kwargs):
            y = (x for x in [1, "a"])
            return kwargs.get("secret")
        def annassign_no_value_attr(**kwargs):
            x = 1
            x.foo: int
            return kwargs.get("secret")
        for handler in (
                attr_func, attr_class, class_int_base,
                class_generic_base, class_body_read_live,
                memoryview_bytes, object_ok, super_type_obj,
                vars_type, compile_ok, print_file_none,
                sub_aug_ok, sum_genexp_ok, join_genexp_ok,
                global_present, builtin_present, import_then_use,
                all_shortcircuit, genexp_unconsumed,
                annassign_no_value_attr):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs, ("secret",),
                             handler.__name__)

    def test_rebreaker8_dead_reads_do_not_consume(self):
        # Re-Breaker8: bound method/builtin calls, bytearray/
        # memoryview item write/delete/augassign, class
        # instantiation/creation residuals, mutation during
        # iteration, bound generator exhaustion/protocol,
        # undefined-global augassign, operator residuals,
        # zero-arg super. Each read is unreachable.
        def bound_append(**kwargs):
            f = [].append
            f(1, 2)
            return kwargs.get("secret")
        def bound_join(**kwargs):
            m = "a".join
            m([1])
            return kwargs.get("secret")
        def bound_upper(**kwargs):
            f = "a".upper
            f(1)
            return kwargs.get("secret")
        def bound_get(**kwargs):
            f = {}.get
            f([])
            return kwargs.get("secret")
        def bound_pop_empty(**kwargs):
            f = [].pop
            f()
            return kwargs.get("secret")
        def bound_pop_cleared(**kwargs):
            a = [1]
            f = a.pop
            a.clear()
            f()
            return kwargs.get("secret")
        def bound_from_bytes(**kwargs):
            m = int.from_bytes
            m(b"a", "bogus")
            return kwargs.get("secret")
        def bound_len(**kwargs):
            f = len
            f(1)
            return kwargs.get("secret")
        def bound_dict_pop(**kwargs):
            f = {}.pop
            f("x")
            return kwargs.get("secret")
        def bytearray_oob_store(**kwargs):
            x = bytearray(b"a")
            x[5] = 1
            return kwargs.get("secret")
        def bytearray_str_store(**kwargs):
            x = bytearray(b"a")
            x[0] = "a"
            return kwargs.get("secret")
        def bytearray_del_oob(**kwargs):
            x = bytearray(b"a")
            del x[5]
            return kwargs.get("secret")
        def bytearray_aug_oob(**kwargs):
            x = bytearray(b"a")
            x[5] += 1
            return kwargs.get("secret")
        def bytearray_aug_str(**kwargs):
            x = bytearray(b"a")
            x[0] += "a"
            return kwargs.get("secret")
        def bytearray_slice_mismatch(**kwargs):
            x = bytearray(b"ab")
            x[::2] = b"xyz"
            return kwargs.get("secret")
        def memoryview_readonly_store(**kwargs):
            x = memoryview(b"a")
            x[0] = 1
            return kwargs.get("secret")
        def memoryview_readonly_aug(**kwargs):
            x = memoryview(b"a")
            x[0] += 1
            return kwargs.get("secret")
        def memoryview_del(**kwargs):
            del memoryview(bytearray(b"a"))[0]
            return kwargs.get("secret")
        def class_plain_arg(**kwargs):
            class C:
                pass
            C(1)
            return kwargs.get("secret")
        def class_plain_kwarg(**kwargs):
            class C:
                pass
            C(x=1)
            return kwargs.get("secret")
        def class_int_arg(**kwargs):
            class C(int):
                pass
            C("a")
            return kwargs.get("secret")
        def class_metaclass_conflict(**kwargs):
            class M1(type):
                pass
            class M2(type):
                pass
            class A(metaclass=M1):
                pass
            class B(metaclass=M2):
                pass
            class C(A, B):
                pass
            return kwargs.get("secret")
        def class_slots_conflict(**kwargs):
            class C:
                __slots__ = ("x",)
                x = 1
            return kwargs.get("secret")
        def mutate_dict_store(**kwargs):
            d = {1: 1}
            for k in d:
                d[2] = 2
            return kwargs.get("secret")
        def mutate_dict_del(**kwargs):
            d = {1: 1, 2: 2}
            for k in d:
                del d[2]
            return kwargs.get("secret")
        def mutate_dict_clear(**kwargs):
            d = {1: 1}
            for k in d:
                d.clear()
            return kwargs.get("secret")
        def mutate_set_add(**kwargs):
            s = {1}
            for k in s:
                s.add(2)
            return kwargs.get("secret")
        def mutate_set_discard(**kwargs):
            s = {1, 2}
            for k in s:
                s.discard(2)
            return kwargs.get("secret")
        def mutate_set_clear(**kwargs):
            s = {1}
            for k in s:
                s.clear()
            return kwargs.get("secret")
        def gen_list_next(**kwargs):
            g = (x for x in [1])
            list(g)
            next(g)
            return kwargs.get("secret")
        def gen_next_next(**kwargs):
            g = (x for x in [1])
            next(g)
            next(g)
            return kwargs.get("secret")
        def gen_close_next(**kwargs):
            g = (x for x in [1])
            g.close()
            next(g)
            return kwargs.get("secret")
        def gen_send_just_started(**kwargs):
            g = (x for x in [1])
            g.send(1)
            return kwargs.get("secret")
        def gen_throw(**kwargs):
            g = (x for x in [1])
            g.throw(ValueError)
            return kwargs.get("secret")
        def undef_global_aug_add(**kwargs):
            global totally_undefined_xyz
            totally_undefined_xyz += 1
            return kwargs.get("secret")
        def undef_global_aug_sub(**kwargs):
            global totally_undefined_xyz
            totally_undefined_xyz -= 1
            return kwargs.get("secret")
        def shift_float(**kwargs):
            y = 1 << 1.5
            return kwargs.get("secret")
        def pow_str(**kwargs):
            y = 2 ** "a"
            return kwargs.get("secret")
        def pow_overflow(**kwargs):
            y = 2.0 ** 10000
            return kwargs.get("secret")
        def super_zero_plain(**kwargs):
            super()
            return kwargs.get("secret")
        def super_zero_class_body(**kwargs):
            class C:
                y = super()
            return kwargs.get("secret")
        for handler in (
                bound_append, bound_join, bound_upper, bound_get,
                bound_pop_empty, bound_pop_cleared,
                bound_from_bytes, bound_len, bound_dict_pop,
                bytearray_oob_store, bytearray_str_store,
                bytearray_del_oob, bytearray_aug_oob,
                bytearray_aug_str, bytearray_slice_mismatch,
                memoryview_readonly_store, memoryview_readonly_aug,
                memoryview_del, class_plain_arg, class_plain_kwarg,
                class_int_arg, class_metaclass_conflict,
                class_slots_conflict, mutate_dict_store,
                mutate_dict_del, mutate_dict_clear, mutate_set_add,
                mutate_set_discard, mutate_set_clear, gen_list_next,
                gen_next_next, gen_close_next,
                gen_send_just_started, gen_throw,
                undef_global_aug_add, undef_global_aug_sub,
                shift_float, pow_str, pow_overflow,
                super_zero_plain, super_zero_class_body):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)

    def test_rebreaker8_live_counterparts_still_consume(self):
        def bound_append_ok(**kwargs):
            f = [].append
            f(1)
            return kwargs.get("secret")
        def bound_upper_ok(**kwargs):
            f = "a".upper
            f()
            return kwargs.get("secret")
        def bound_len_ok(**kwargs):
            f = len
            f([1])
            return kwargs.get("secret")
        def bytearray_store_ok(**kwargs):
            x = bytearray(b"a")
            x[0] = 98
            return kwargs.get("secret")
        def memoryview_store_ok(**kwargs):
            x = memoryview(bytearray(b"a"))
            x[0] = 98
            return kwargs.get("secret")
        def class_plain_ok(**kwargs):
            class C:
                pass
            C()
            return kwargs.get("secret")
        def class_str_arg_ok(**kwargs):
            class C(str):
                pass
            C(1)
            return kwargs.get("secret")
        def class_exception_ok(**kwargs):
            class C(ValueError):
                pass
            C("x")
            return kwargs.get("secret")
        def class_slots_ok(**kwargs):
            class C:
                __slots__ = ("x",)
            C()
            return kwargs.get("secret")
        def class_init_ok(**kwargs):
            class C:
                def __init__(self, x):
                    pass
            C(1)
            return kwargs.get("secret")
        def mutate_same_key_ok(**kwargs):
            d = {1: 1}
            for k in d:
                d[1] = 2
            return kwargs.get("secret")
        def mutate_break_ok(**kwargs):
            d = {1: 1}
            for k in d:
                d[2] = 2
                break
            return kwargs.get("secret")
        def mutate_set_existing_ok(**kwargs):
            s = {1}
            for k in s:
                s.add(1)
            return kwargs.get("secret")
        def gen_close_list_ok(**kwargs):
            g = (x for x in [1])
            g.close()
            list(g)
            return kwargs.get("secret")
        def gen_next_ok(**kwargs):
            g = (x for x in [1, 2])
            next(g)
            next(g)
            return kwargs.get("secret")
        def gen_send_none_ok(**kwargs):
            g = (x for x in [1])
            g.send(None)
            return kwargs.get("secret")
        def shift_ok(**kwargs):
            y = 1 << 2
            return kwargs.get("secret")
        def pow_ok(**kwargs):
            y = 2.0 ** 10
            return kwargs.get("secret")
        def super_args_ok(**kwargs):
            super(int, 1)
            return kwargs.get("secret")
        def super_method_ok(**kwargs):
            class C:
                def m(self):
                    return super()
            return kwargs.get("secret")
        for handler in (
                bound_append_ok, bound_upper_ok, bound_len_ok,
                bytearray_store_ok, memoryview_store_ok,
                class_plain_ok, class_str_arg_ok,
                class_exception_ok, class_slots_ok, class_init_ok,
                mutate_same_key_ok, mutate_break_ok,
                mutate_set_existing_ok, gen_close_list_ok,
                gen_next_ok, gen_send_none_ok, shift_ok, pow_ok,
                super_args_ok, super_method_ok):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs, ("secret",),
                             handler.__name__)

    def test_rebreaker9_dead_reads_do_not_consume(self):
        # Re-Breaker9: decorator application, defined-class
        # instance protocol and creation hooks, dir arity,
        # memoryview release / bytearray export, and bound
        # callables through containers/attributes. Each read
        # is unreachable.
        def deco_noncallable(**kwargs):
            @1
            def f():
                pass
            return kwargs.get("secret")
        def deco_len_class(**kwargs):
            @len
            class C:
                pass
            return kwargs.get("secret")
        def deco_instance_no_call(**kwargs):
            class D:
                pass
            @D()
            def f():
                pass
            return kwargs.get("secret")
        def deco_returns_one(**kwargs):
            def deco(f):
                return 1
            @deco
            def f():
                pass
            f()
            return kwargs.get("secret")
        def deco_lambda_raises(**kwargs):
            @(lambda f: 1 / 0)
            def f():
                pass
            return kwargs.get("secret")
        def with_no_protocol(**kwargs):
            class C:
                pass
            with C():
                pass
            return kwargs.get("secret")
        def with_enter_only(**kwargs):
            class C:
                def __enter__(self):
                    return self
            with C():
                pass
            return kwargs.get("secret")
        def with_raising_exit(**kwargs):
            class C:
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    raise ValueError
            with C():
                pass
            return kwargs.get("secret")
        def instance_missing_attr(**kwargs):
            class C:
                __slots__ = ("x",)
            c = C()
            y = c.bogus_xyz
            return kwargs.get("secret")
        def instance_call_missing(**kwargs):
            class C:
                pass
            C()()
            return kwargs.get("secret")
        def instance_call_raises(**kwargs):
            class C:
                def __call__(self):
                    raise ValueError
            C()()
            return kwargs.get("secret")
        def init_raises(**kwargs):
            class C:
                def __init__(self):
                    raise ValueError
            C()
            return kwargs.get("secret")
        def new_raises(**kwargs):
            class C:
                def __new__(cls):
                    raise ValueError
            C()
            return kwargs.get("secret")
        def property_raises(**kwargs):
            class C:
                @property
                def x(self):
                    raise ValueError
            y = C().x
            return kwargs.get("secret")
        def descriptor_raises(**kwargs):
            class Desc:
                def __get__(self, obj, objtype=None):
                    raise ValueError
            class C:
                x = Desc()
            y = C().x
            return kwargs.get("secret")
        def init_subclass_keyword(**kwargs):
            class B:
                def __init_subclass__(cls):
                    pass
            class C(B, foo=1):
                pass
            return kwargs.get("secret")
        def init_subclass_raises(**kwargs):
            class B:
                def __init_subclass__(cls, **kw):
                    raise ValueError
            class C(B):
                pass
            return kwargs.get("secret")
        def metaclass_init_raises(**kwargs):
            class M(type):
                def __init__(cls, name, bases, ns):
                    raise ValueError
            class C(metaclass=M):
                pass
            return kwargs.get("secret")
        def metaclass_call_raises(**kwargs):
            class M(type):
                def __call__(cls, *args, **kw):
                    raise ValueError
            class C(metaclass=M):
                pass
            C()
            return kwargs.get("secret")
        def dir_arity(**kwargs):
            dir(1, 2)
            return kwargs.get("secret")
        def view_released_load(**kwargs):
            mv = memoryview(bytearray(b"a"))
            mv.release()
            x = mv[0]
            return kwargs.get("secret")
        def view_released_len(**kwargs):
            mv = memoryview(bytearray(b"a"))
            f = mv.release
            f()
            x = len(mv)
            return kwargs.get("secret")
        def view_released_alias(**kwargs):
            mv = memoryview(bytearray(b"a"))
            n = mv
            n.release()
            x = mv.tobytes()
            return kwargs.get("secret")
        def bytearray_export_append(**kwargs):
            ba = bytearray(b"a")
            mv = memoryview(ba)
            ba.append(1)
            return kwargs.get("secret")
        def bytearray_export_del(**kwargs):
            ba = bytearray(b"a")
            mv = memoryview(ba)
            del ba[0]
            return kwargs.get("secret")
        def bytearray_export_iadd(**kwargs):
            ba = bytearray(b"a")
            mv = memoryview(ba)
            ba += b"b"
            return kwargs.get("secret")
        def bound_in_list(**kwargs):
            lst = [[].append]
            lst[0](1, 2)
            return kwargs.get("secret")
        def bound_in_nested(**kwargs):
            lst = [[len]]
            lst[0][0](1)
            return kwargs.get("secret")
        def bound_in_dict_get(**kwargs):
            d = {"f": len}
            d.get("f")(1)
            return kwargs.get("secret")
        def bound_in_set_pop(**kwargs):
            s = {[].append}
            s.pop()(1, 2)
            return kwargs.get("secret")
        def bound_instance_attr(**kwargs):
            class C:
                pass
            c = C()
            c.f = [].append
            c.f(1, 2)
            return kwargs.get("secret")
        for handler in (
                deco_noncallable, deco_len_class,
                deco_instance_no_call, deco_returns_one,
                deco_lambda_raises, with_no_protocol,
                with_enter_only, with_raising_exit,
                instance_missing_attr, instance_call_missing,
                instance_call_raises, init_raises, new_raises,
                property_raises, descriptor_raises,
                init_subclass_keyword, init_subclass_raises,
                metaclass_init_raises, metaclass_call_raises,
                dir_arity, view_released_load,
                view_released_len, view_released_alias,
                bytearray_export_append, bytearray_export_del,
                bytearray_export_iadd, bound_in_list,
                bound_in_nested, bound_in_dict_get,
                bound_in_set_pop, bound_instance_attr):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)

    def test_rebreaker9_live_counterparts_still_consume(self):
        def deco_identity_ok(**kwargs):
            def deco(f):
                return f
            @deco
            def f():
                pass
            f()
            return kwargs.get("secret")
        def with_ok(**kwargs):
            class C:
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    return False
            with C():
                pass
            return kwargs.get("secret")
        def instance_ok(**kwargs):
            class C:
                x = 1
                def __init__(self, y):
                    self.y = y
                @property
                def z(self):
                    return 2
                def __call__(self):
                    return 3
            c = C(1)
            a = c.x
            b = c.y
            d = c.z
            e = c()
            return kwargs.get("secret")
        def hooks_ok(**kwargs):
            class B:
                def __init_subclass__(cls, **kw):
                    pass
            class C(B, foo=1):
                pass
            C()
            return kwargs.get("secret")
        def dir_ok(**kwargs):
            dir()
            dir(1)
            return kwargs.get("secret")
        def view_release_ok(**kwargs):
            mv = memoryview(bytearray(b"a"))
            mv.release()
            mv.release()
            ba = bytearray(b"a")
            mv2 = memoryview(ba)
            mv2.release()
            ba.append(1)
            ba[0] = 98
            return kwargs.get("secret")
        def bound_container_ok(**kwargs):
            lst = [[].append]
            lst[0](1)
            d = {"f": len}
            d.get("f")([1])
            class C:
                pass
            c = C()
            c.f = len
            c.f([1])
            return kwargs.get("secret")
        for handler in (
                deco_identity_ok, with_ok, instance_ok,
                hooks_ok, dir_ok, view_release_ok,
                bound_container_ok):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs, ("secret",),
                             handler.__name__)

    def test_rebreaker10_dead_reads_do_not_consume(self):
        # Re-Breaker10: aiter/anext, dict-default bound
        # callable, __build_class__, type(instance) call,
        # __contains__, unhashable display/constructor,
        # f-string protocol, __bool__ contexts, __eq__, and
        # sequence-protocol consumption. Each read is
        # unreachable.
        def aiter_int(**kwargs):
            aiter(1)
            return kwargs.get("secret")
        def aiter_bound(**kwargs):
            f = aiter
            f(1)
            return kwargs.get("secret")
        def aiter_no_protocol(**kwargs):
            class C:
                pass
            aiter(C())
            return kwargs.get("secret")
        def aiter_self_no_anext(**kwargs):
            class C:
                def __aiter__(self):
                    return self
            aiter(C())
            return kwargs.get("secret")
        def aiter_return_int(**kwargs):
            class C:
                def __aiter__(self):
                    return 1
            aiter(C())
            return kwargs.get("secret")
        def anext_int(**kwargs):
            anext(1)
            return kwargs.get("secret")
        def anext_no_protocol(**kwargs):
            class C:
                pass
            anext(C())
            return kwargs.get("secret")
        def anext_arity(**kwargs):
            anext()
            return kwargs.get("secret")
        def aiter_arity(**kwargs):
            aiter(1, 2)
            return kwargs.get("secret")

        def dict_setdefault_len(**kwargs):
            {}.setdefault("k", len)(1, 2)
            return kwargs.get("secret")
        def dict_get_len(**kwargs):
            {}.get("k", len)(1)
            return kwargs.get("secret")
        def dict_pop_len(**kwargs):
            {}.pop("k", len)(1)
            return kwargs.get("secret")
        def dict_get_present_bad(**kwargs):
            {"k": len}.get("k", print)(1)
            return kwargs.get("secret")

        def bc_noncallable(**kwargs):
            __build_class__(1, "X")
            return kwargs.get("secret")
        def bc_lambda_raises(**kwargs):
            __build_class__(lambda: 1 / 0, "X")
            return kwargs.get("secret")
        def bc_name_int(**kwargs):
            __build_class__(lambda: {}, 1)
            return kwargs.get("secret")
        def bc_arity(**kwargs):
            __build_class__(lambda: {})
            return kwargs.get("secret")
        def bc_base_int(**kwargs):
            __build_class__(lambda: {}, "X", 1)
            return kwargs.get("secret")
        def bc_meta_int(**kwargs):
            __build_class__(lambda: {}, "X", metaclass=1)
            return kwargs.get("secret")
        def bc_kwarg(**kwargs):
            __build_class__(lambda: {}, "X", foo=1)
            return kwargs.get("secret")

        def type_instance_bad(**kwargs):
            class C:
                pass
            type(C())(1)
            return kwargs.get("secret")
        def type_instance_bound(**kwargs):
            class C:
                pass
            f = type(C())
            f(x=1)
            return kwargs.get("secret")
        def type_instance_container(**kwargs):
            class C:
                pass
            lst = [type(C())]
            lst[0](1)
            return kwargs.get("secret")
        def type_new_init_required(**kwargs):
            class C:
                def __init__(self, x):
                    pass
            type(C.__new__(C))()
            return kwargs.get("secret")
        def type_new_init_nonnone(**kwargs):
            class C:
                def __init__(self):
                    return 1
            type(C.__new__(C))()
            return kwargs.get("secret")
        def instance_class_attr_bad(**kwargs):
            class C:
                pass
            C().__class__(1)
            return kwargs.get("secret")

        def contains_raises(**kwargs):
            class C:
                def __contains__(self, x):
                    raise ValueError
            y = 1 in C()
            return kwargs.get("secret")
        def not_contains_raises(**kwargs):
            class C:
                def __contains__(self, x):
                    raise ValueError
            y = 1 not in C()
            return kwargs.get("secret")
        def contains_alias(**kwargs):
            class C:
                def __contains__(self, x):
                    raise ValueError
            c = C()
            y = 1 in c
            return kwargs.get("secret")
        def contains_comp_cond(**kwargs):
            class C:
                def __contains__(self, x):
                    raise ValueError
            y = [1 for _ in [1] if 1 in C()]
            return kwargs.get("secret")
        def contains_none(**kwargs):
            class C:
                __contains__ = None
            y = 1 in C()
            return kwargs.get("secret")

        def unhash_set_display(**kwargs):
            class C:
                __hash__ = None
            y = {C()}
            return kwargs.get("secret")
        def unhash_dict_display(**kwargs):
            class C:
                __hash__ = None
            y = {C(): 1}
            return kwargs.get("secret")
        def unhash_set_ctor(**kwargs):
            class C:
                __hash__ = None
            y = set([C()])
            return kwargs.get("secret")
        def unhash_frozenset_ctor(**kwargs):
            class C:
                __hash__ = None
            y = frozenset([C()])
            return kwargs.get("secret")
        def unhash_dict_ctor(**kwargs):
            class C:
                __hash__ = None
            y = dict([(C(), 1)])
            return kwargs.get("secret")
        def unhash_fromkeys(**kwargs):
            class C:
                __hash__ = None
            y = dict.fromkeys([C()])
            return kwargs.get("secret")
        def unhash_union(**kwargs):
            class C:
                __hash__ = None
            y = {1} | {C()}
            return kwargs.get("secret")
        def unhash_eq_defined(**kwargs):
            class C:
                def __eq__(self, o):
                    return True
            y = {C()}
            return kwargs.get("secret")
        def hash_raises_set(**kwargs):
            class C:
                def __hash__(self):
                    raise ValueError
            y = {C()}
            return kwargs.get("secret")
        def hash_return_str_set(**kwargs):
            class C:
                def __hash__(self):
                    return "x"
            y = set([C()])
            return kwargs.get("secret")

        def fstring_format_raises(**kwargs):
            class C:
                def __format__(self, spec):
                    raise ValueError
            y = f"{C()}"
            return kwargs.get("secret")
        def fstring_repr_raises(**kwargs):
            class C:
                def __repr__(self):
                    raise ValueError
            y = f"{C()!r}"
            return kwargs.get("secret")
        def fstring_str_raises(**kwargs):
            class C:
                def __str__(self):
                    raise ValueError
            y = f"{C()!s}"
            return kwargs.get("secret")
        def fstring_ascii_raises(**kwargs):
            class C:
                def __repr__(self):
                    raise ValueError
            y = f"{C()!a}"
            return kwargs.get("secret")
        def fstring_plain_str_raises(**kwargs):
            class C:
                def __str__(self):
                    raise ValueError
            y = f"{C()}"
            return kwargs.get("secret")
        def fstring_format_return_int(**kwargs):
            class C:
                def __format__(self, spec):
                    return 1
            y = f"{C()}"
            return kwargs.get("secret")

        def bool_and(**kwargs):
            class C:
                def __bool__(self):
                    raise ValueError
            y = C() and 1
            return kwargs.get("secret")
        def bool_not(**kwargs):
            class C:
                def __bool__(self):
                    raise ValueError
            y = not C()
            return kwargs.get("secret")
        def bool_if(**kwargs):
            class C:
                def __bool__(self):
                    raise ValueError
            if C():
                pass
            return kwargs.get("secret")
        def bool_assert(**kwargs):
            class C:
                def __bool__(self):
                    raise ValueError
            assert C()
            return kwargs.get("secret")
        def bool_match_guard(**kwargs):
            class C:
                def __bool__(self):
                    raise ValueError
            match 1:
                case _ if C():
                    pass
            return kwargs.get("secret")
        def bool_comp_cond(**kwargs):
            class C:
                def __bool__(self):
                    raise ValueError
            y = [1 for _ in [1] if C()]
            return kwargs.get("secret")
        def bool_ifexp(**kwargs):
            class C:
                def __bool__(self):
                    raise ValueError
            y = 1 if C() else 2
            return kwargs.get("secret")
        def bool_return_int_if(**kwargs):
            class C:
                def __bool__(self):
                    return 1
            if C():
                pass
            return kwargs.get("secret")
        def len_raises_if(**kwargs):
            class C:
                def __len__(self):
                    raise ValueError
            if C():
                pass
            return kwargs.get("secret")

        def eq_raises(**kwargs):
            class C:
                def __eq__(self, o):
                    raise ValueError
            y = C() == 1
            return kwargs.get("secret")
        def eq_reflected(**kwargs):
            class C:
                def __eq__(self, o):
                    raise ValueError
            y = 1 == C()
            return kwargs.get("secret")
        def eq_in_list(**kwargs):
            class C:
                def __eq__(self, o):
                    raise ValueError
            y = C() in [1]
            return kwargs.get("secret")
        def eq_in_list_left(**kwargs):
            class C:
                def __eq__(self, o):
                    raise ValueError
            y = 1 in [C()]
            return kwargs.get("secret")
        def neq_raises(**kwargs):
            class C:
                def __eq__(self, o):
                    raise ValueError
            y = C() != 1
            return kwargs.get("secret")

        def list_getitem_raises(**kwargs):
            class C:
                def __getitem__(self, i):
                    raise ValueError
            y = list(C())
            return kwargs.get("secret")
        def list_iter_raises(**kwargs):
            class C:
                def __iter__(self):
                    raise ValueError
            y = list(C())
            return kwargs.get("secret")
        def for_getitem_raises(**kwargs):
            class C:
                def __getitem__(self, i):
                    raise ValueError
            for _ in C():
                pass
            return kwargs.get("secret")
        for handler in (
        aiter_int, aiter_bound, aiter_no_protocol, aiter_self_no_anext, aiter_return_int, anext_int, anext_no_protocol, anext_arity, aiter_arity, dict_setdefault_len, dict_get_len, dict_pop_len, dict_get_present_bad, bc_noncallable, bc_lambda_raises, bc_name_int, bc_arity, bc_base_int, bc_meta_int, bc_kwarg, type_instance_bad, type_instance_bound, type_instance_container, type_new_init_required, type_new_init_nonnone, instance_class_attr_bad, contains_raises, not_contains_raises, contains_alias, contains_comp_cond, contains_none, unhash_set_display, unhash_dict_display, unhash_set_ctor, unhash_frozenset_ctor, unhash_dict_ctor, unhash_fromkeys, unhash_union, unhash_eq_defined, hash_raises_set, hash_return_str_set, fstring_format_raises, fstring_repr_raises, fstring_str_raises, fstring_ascii_raises, fstring_plain_str_raises, fstring_format_return_int, bool_and, bool_not, bool_if, bool_assert, bool_match_guard, bool_comp_cond, bool_ifexp, bool_return_int_if, len_raises_if, eq_raises, eq_reflected, eq_in_list, eq_in_list_left, neq_raises, list_getitem_raises, list_iter_raises, for_getitem_raises):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)

    def test_rebreaker10_live_counterparts_still_consume(self):
        def aiter_ok(**kwargs):
            class C:
                def __aiter__(self):
                    return self
                async def __anext__(self):
                    raise StopAsyncIteration
            aiter(C())
            anext(C())
            return kwargs.get("secret")
        def dict_default_ok(**kwargs):
            {}.setdefault("k", len)([1])
            {}.get("k", len)([1])
            {"k": len}.get("k", print)([1])
            {}.pop("k", len)([1])
            return kwargs.get("secret")
        def bc_ok(**kwargs):
            __build_class__(lambda: {"x": 1}, "X")
            __build_class__(lambda: {}, "Y", object)
            return kwargs.get("secret")
        def type_instance_ok(**kwargs):
            class C:
                def __init__(self, x=1):
                    pass
            type(C())()
            type(C.__new__(C))(2)
            return kwargs.get("secret")
        def contains_ok(**kwargs):
            class C:
                def __contains__(self, x):
                    return True
            y = 1 in C()
            z = 2 not in C()
            return kwargs.get("secret")
        def hashable_ok(**kwargs):
            class C:
                def __hash__(self):
                    return 7
            y = {C()}
            z = set([C()])
            w = dict.fromkeys([C()])
            return kwargs.get("secret")
        def plain_instance_hash_ok(**kwargs):
            class C:
                pass
            y = {C()}
            return kwargs.get("secret")
        def fstring_ok(**kwargs):
            class C:
                def __format__(self, spec):
                    return "ok"
                def __repr__(self):
                    return "C()"
                def __str__(self):
                    return "c"
            y = f"{C()} {C()!r} {C()!s} {C()!a}"
            return kwargs.get("secret")
        def bool_ok(**kwargs):
            class C:
                def __bool__(self):
                    return True
            y = C() and 1
            if C():
                pass
            assert C()
            z = not C()
            return kwargs.get("secret")
        def bool_last_operand_ok(**kwargs):
            class C:
                def __bool__(self):
                    raise ValueError
            y = 1 and C()
            return kwargs.get("secret")
        def eq_ok(**kwargs):
            class C:
                def __eq__(self, o):
                    return True
                def __hash__(self):
                    return 3
            y = C() == 1
            z = C() in [1]
            return kwargs.get("secret")
        def eq_identity_in_list_ok(**kwargs):
            class C:
                def __eq__(self, o):
                    raise ValueError
            c = C()
            y = c in [c]
            return kwargs.get("secret")
        def list_iter_ok(**kwargs):
            class C:
                def __iter__(self):
                    return iter([1, 2])
            y = list(C())
            return kwargs.get("secret")
        for handler in (
        aiter_ok, dict_default_ok, bc_ok, type_instance_ok, contains_ok, hashable_ok, plain_instance_hash_ok, fstring_ok, bool_ok, bool_last_operand_ok, eq_ok, eq_identity_in_list_ok, list_iter_ok):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs, ("secret",),
                             handler.__name__)

    def test_prior_rebind_controls_still_hold(self):
        # Controls from the first Breaker round: del, class and
        # comprehension shadowing, nonlocal, except-as, and a
        # branch rebind must keep their verdicts.
        def deleted(**kwargs):
            del kwargs
            return kwargs.get("secret")
        def class_shadow(**kwargs):
            class Inner:
                kwargs = {"secret": 1}
                value = kwargs.get("secret")
            return Inner
        def comp_shadow(**kwargs):
            return [kwargs.get("secret")
                    for kwargs in [{"secret": 1}]]
        def except_as(**kwargs):
            try:
                raise ValueError
            except ValueError as kwargs:
                return kwargs.get("secret")
        def branch_rebind(action="", **kwargs):
            if action:
                kwargs = {"secret": 1}
            return kwargs.get("secret")
        for handler, params in (
                (deleted, {"secret": {}}),
                (class_shadow, {"secret": {}}),
                (comp_shadow, {"secret": {}}),
                (except_as, {"secret": {}}),
                (branch_rebind, {"action": {}, "secret": {}})):
            report = schema_handler_report(_spec(handler, params))
            self.assertEqual(report.consumed_kwargs, ())
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report))
        def nonlocal_rebind(**kwargs):
            def inner():
                nonlocal kwargs
                kwargs = {}
            inner()
            return kwargs.get("secret")
        report = schema_handler_report(_spec(
            nonlocal_rebind, {"secret": {}}))
        self.assertEqual(report.status, "unknown")


def _delegate(**kwargs):
    return kwargs


class _Builtin:
    __signature__ = None

    def __call__(self, **kwargs):
        return kwargs


if __name__ == "__main__":
    unittest.main()
