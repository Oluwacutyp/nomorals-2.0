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
        # A class-scope annotation under this module's
        # future-annotations is a string and never evaluates:
        # the handler code object's flag proves it, so the
        # read there is dead, not unknown (re-Breaker11).
        def ann_class(**kwargs):
            class Inner:
                x: kwargs.get("secret") = 1
            return Inner
        report = schema_handler_report(
            _spec(ann_class, {"secret": {}}))
        self.assertEqual(report.consumed_kwargs, ())
        self.assertIn(("swallowed_unconsumed", "secret"),
                      _cats(report))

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

    def test_rebreaker11_dead_reads_do_not_consume(self):
        # Re-Breaker11 (comment 8104815316): 18 classes where a
        # defined protocol / builtin invocation provably raises
        # before the kwargs read, censused clean at 084a1670.
        def round_raise(**kwargs):
            class C:
                def __round__(self, *a):
                    raise ValueError
            round(C())
            return kwargs.get("secret")
        def abs_bound_raise(**kwargs):
            class C:
                def __abs__(self):
                    raise ValueError
            f = abs
            f(C())
            return kwargs.get("secret")
        def divmod_rraise(**kwargs):
            class C:
                def __rdivmod__(self, o):
                    raise ValueError
            divmod(2, C())
            return kwargs.get("secret")
        def pow_mod_raise(**kwargs):
            class C:
                def __pow__(self, o, m=None):
                    raise ValueError
            pow(C(), 2, 3)
            return kwargs.get("secret")
        def setitem_raise(**kwargs):
            class C:
                def __setitem__(self, k, v):
                    raise ValueError
            x = C()
            x[0] = 1
            return kwargs.get("secret")
        def delitem_raise(**kwargs):
            class C:
                def __delitem__(self, k):
                    raise ValueError
            x = C()
            del x[0]
            return kwargs.get("secret")
        def setitem_for_target(**kwargs):
            class C:
                def __setitem__(self, k, v):
                    raise ValueError
            x = C()
            for x[0] in [1]:
                pass
            return kwargs.get("secret")
        def property_setter_raise(**kwargs):
            class C:
                @property
                def x(self):
                    return 1
                @x.setter
                def x(self, v):
                    raise ValueError
            c = C()
            c.x = 1
            return kwargs.get("secret")
        def property_setter_setattr(**kwargs):
            class C:
                @property
                def x(self):
                    return 1
                @x.setter
                def x(self, v):
                    raise ValueError
            setattr(C(), "x", 1)
            return kwargs.get("secret")
        def getattr_default_raise(**kwargs):
            class C:
                def __getattr__(self, n):
                    raise ValueError
            getattr(C(), "x", None)
            return kwargs.get("secret")
        def hasattr_raise(**kwargs):
            class C:
                def __getattribute__(self, n):
                    raise ValueError
            hasattr(C(), "x")
            return kwargs.get("secret")
        def setattr_hook_raise(**kwargs):
            class C:
                def __setattr__(self, n, v):
                    raise ValueError
            setattr(C(), "x", 1)
            return kwargs.get("secret")
        def dir_raise(**kwargs):
            class C:
                def __dir__(self):
                    raise ValueError
            dir(C())
            return kwargs.get("secret")
        def dir_metaclass_raise(**kwargs):
            class M(type):
                def __dir__(cls):
                    raise ValueError
            class C(metaclass=M):
                pass
            dir(C)
            return kwargs.get("secret")
        def vars_dict_property_raise(**kwargs):
            class C:
                @property
                def __dict__(self):
                    raise ValueError
            vars(C())
            return kwargs.get("secret")
        def instancecheck_raise(**kwargs):
            class M(type):
                def __instancecheck__(cls, o):
                    raise ValueError
            class C(metaclass=M):
                pass
            isinstance(1, C)
            return kwargs.get("secret")
        def subclasscheck_tuple_raise(**kwargs):
            class M(type):
                def __subclasscheck__(cls, o):
                    raise ValueError
            class C(metaclass=M):
                pass
            issubclass(int, (str, C))
            return kwargs.get("secret")
        def instancecheck_bool_raise(**kwargs):
            class M(type):
                def __instancecheck__(cls, o):
                    class B:
                        def __bool__(self):
                            raise ValueError
                    return B()
            class C(metaclass=M):
                pass
            if isinstance(1, C):
                pass
            return kwargs.get("secret")
        def anext_sync_raise(**kwargs):
            class C:
                def __anext__(self):
                    raise ValueError
            anext(C())
            return kwargs.get("secret")
        def anext_aiter_raise(**kwargs):
            class C:
                def __aiter__(self):
                    return self
                def __anext__(self):
                    raise ValueError
            anext(aiter(C()))
            return kwargs.get("secret")
        def excgroup_nonseq(**kwargs):
            ExceptionGroup("g", 1)
            return kwargs.get("secret")
        def excgroup_empty(**kwargs):
            ExceptionGroup("g", [])
            return kwargs.get("secret")
        def excgroup_str_elem(**kwargs):
            BaseExceptionGroup("g", ["x"])
            return kwargs.get("secret")
        def iadd_fallback_raise(**kwargs):
            class C:
                def __add__(self, o):
                    raise ValueError
            x = C()
            x += 1
            return kwargs.get("secret")
        def iadd_reflected_raise(**kwargs):
            class C:
                def __radd__(self, o):
                    raise ValueError
            x = 1
            x += C()
            return kwargs.get("secret")
        def next_raise_for(**kwargs):
            class C:
                def __iter__(self):
                    return self
                def __next__(self):
                    raise ValueError
            for _i in C():
                pass
            return kwargs.get("secret")
        def next_raise_list(**kwargs):
            class C:
                def __iter__(self):
                    return self
                def __next__(self):
                    raise ValueError
            list(C())
            return kwargs.get("secret")
        def hint_raise_list(**kwargs):
            class C:
                def __iter__(self):
                    return iter([1])
                def __length_hint__(self):
                    raise ValueError
            list(C())
            return kwargs.get("secret")
        def hint_negative_sorted(**kwargs):
            class C:
                def __iter__(self):
                    return iter([1])
                def __length_hint__(self):
                    return -1
            sorted(C())
            return kwargs.get("secret")
        def print_str_raise(**kwargs):
            class C:
                def __str__(self):
                    raise ValueError
            print(C())
            return kwargs.get("secret")
        def print_str_non_str(**kwargs):
            class C:
                def __str__(self):
                    return 1
            print(C())
            return kwargs.get("secret")
        def print_file_write_raise(**kwargs):
            class F:
                def write(self, s):
                    raise ValueError
            print("a", file=F())
            return kwargs.get("secret")
        def join_element_type(**kwargs):
            "".join([object()])
            return kwargs.get("secret")
        def join_bytes_element_type(**kwargs):
            b"".join([object()])
            return kwargs.get("secret")
        def sorted_key_lambda_raise(**kwargs):
            sorted([1], key=lambda x: 1 / 0)
            return kwargs.get("secret")
        def min_key_defined_raise(**kwargs):
            class K:
                def __call__(self, x):
                    raise ValueError
            min([1], key=K())
            return kwargs.get("secret")
        def list_sort_key_raise(**kwargs):
            x = [2, 1]
            x.sort(key=lambda v: 1 / 0)
            return kwargs.get("secret")
        def map_lambda_raise(**kwargs):
            list(map(lambda v: 1 / 0, [1]))
            return kwargs.get("secret")
        def filter_defined_raise(**kwargs):
            class K:
                def __call__(self, x):
                    raise ValueError
            list(filter(K(), [1]))
            return kwargs.get("secret")
        def iter_sentinel_raise(**kwargs):
            def f():
                raise ValueError
            next(iter(f, None))
            return kwargs.get("secret")
        def exc_args_bound_raise(**kwargs):
            try:
                raise ValueError(len)
            except ValueError as e:
                e.args[0](1, 2)
            return kwargs.get("secret")
        def format_attr_raise(**kwargs):
            class C:
                @property
                def x(self):
                    raise ValueError
            "{0.x}".format(C())
            return kwargs.get("secret")
        def format_item_raise(**kwargs):
            class C:
                def __getitem__(self, k):
                    raise ValueError
            "{0[0]}".format(C())
            return kwargs.get("secret")
        def percent_mapping_raise(**kwargs):
            class C:
                def __getitem__(self, k):
                    raise ValueError
            "%(k)s" % C()
            return kwargs.get("secret")
        def class_setattr_metaclass_raise(**kwargs):
            class M(type):
                def __setattr__(cls, n, v):
                    raise ValueError
            class C(metaclass=M):
                pass
            C.x = 1
            return kwargs.get("secret")
        def hash_tuple_elem_raise(**kwargs):
            class C:
                def __hash__(self):
                    raise ValueError
            hash((C(),))
            return kwargs.get("secret")
        def count_eq_raise(**kwargs):
            class C:
                def __eq__(self, o):
                    raise ValueError
                __hash__ = object.__hash__
            [1].count(C())
            return kwargs.get("secret")
        def add_note_type(**kwargs):
            ValueError().add_note(1)
            return kwargs.get("secret")
        def dict_keys_or_int(**kwargs):
            {}.keys() | 1
            return kwargs.get("secret")
        for handler in (
                round_raise, abs_bound_raise, divmod_rraise,
                pow_mod_raise, setitem_raise, delitem_raise,
                setitem_for_target, property_setter_raise,
                property_setter_setattr, getattr_default_raise,
                hasattr_raise, setattr_hook_raise, dir_raise,
                dir_metaclass_raise, vars_dict_property_raise,
                instancecheck_raise, subclasscheck_tuple_raise,
                instancecheck_bool_raise, anext_sync_raise,
                anext_aiter_raise, excgroup_nonseq,
                excgroup_empty, excgroup_str_elem,
                iadd_fallback_raise, iadd_reflected_raise,
                next_raise_for, next_raise_list, hint_raise_list,
                hint_negative_sorted, print_str_raise,
                print_str_non_str, print_file_write_raise,
                join_element_type, join_bytes_element_type,
                sorted_key_lambda_raise, min_key_defined_raise,
                list_sort_key_raise, map_lambda_raise,
                filter_defined_raise, iter_sentinel_raise,
                exc_args_bound_raise, format_attr_raise,
                format_item_raise, percent_mapping_raise,
                class_setattr_metaclass_raise,
                hash_tuple_elem_raise, count_eq_raise,
                add_note_type, dict_keys_or_int):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)
        # Nested annotations evaluate in a module without
        # future-annotations (this test module has it, so the
        # handler is compiled from a real temp file): an
        # undefined annotation name raises NameError at
        # definition time, before the read.
        import os
        import tempfile
        source = (
            "def handler(**kwargs):\n"
            "    def inner(x: UndefinedNameXYZ):\n"
            "        pass\n"
            "    return kwargs.get('secret')\n")
        with tempfile.NamedTemporaryFile(
                "w", suffix=".py", delete=False) as handle:
            handle.write(source)
            path = handle.name
        try:
            namespace = {}
            exec(compile(source, path, "exec",
                         dont_inherit=True), namespace)
            report = schema_handler_report(
                _spec(namespace["handler"], {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, ())
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report))
        finally:
            os.unlink(path)

    def test_rebreaker11_live_counterparts_still_consume(self):
        def round_ret_str(**kwargs):
            class C:
                def __round__(self, *a):
                    return "x"
            round(C())
            return kwargs.get("secret")
        def getattr_default_attrerror(**kwargs):
            class C:
                def __getattr__(self, n):
                    raise AttributeError
            getattr(C(), "x", None)
            return kwargs.get("secret")
        def hasattr_missing(**kwargs):
            class C:
                pass
            hasattr(C(), "x")
            return kwargs.get("secret")
        def isinstance_tuple_match_first(**kwargs):
            class M(type):
                def __instancecheck__(cls, o):
                    raise ValueError
            class C(metaclass=M):
                pass
            isinstance(1, (int, C))
            return kwargs.get("secret")
        def anext_async(**kwargs):
            class C:
                async def __anext__(self):
                    raise ValueError
            anext(C())
            return kwargs.get("secret")
        def excgroup_ok(**kwargs):
            ExceptionGroup("g", [ValueError()])
            return kwargs.get("secret")
        def iadd_defined(**kwargs):
            class C:
                def __iadd__(self, o):
                    return self
            x = C()
            x += 1
            return kwargs.get("secret")
        def add_fallback_ok(**kwargs):
            class C:
                def __add__(self, o):
                    return 3
            x = C()
            x += 1
            return kwargs.get("secret")
        def next_stopiteration(**kwargs):
            class C:
                def __iter__(self):
                    return self
                def __next__(self):
                    raise StopIteration
            list(C())
            return kwargs.get("secret")
        def hint_set_ignored(**kwargs):
            class C:
                def __iter__(self):
                    return iter([1])
                def __length_hint__(self):
                    raise ValueError
            set(C())
            return kwargs.get("secret")
        def print_ok(**kwargs):
            class C:
                def __str__(self):
                    return "x"
            print(C())
            return kwargs.get("secret")
        def join_strs(**kwargs):
            "".join(["a", "b"])
            return kwargs.get("secret")
        def sorted_key_empty(**kwargs):
            sorted([], key=lambda x: 1 / 0)
            return kwargs.get("secret")
        def map_empty(**kwargs):
            list(map(lambda x: 1 / 0, []))
            return kwargs.get("secret")
        def exc_args_ok(**kwargs):
            try:
                raise ValueError(len)
            except ValueError as e:
                e.args[0]([1])
            return kwargs.get("secret")
        def percent_ok(**kwargs):
            "%(k)s" % {"k": "v"}
            return kwargs.get("secret")
        def count_identity(**kwargs):
            class C:
                def __eq__(self, o):
                    raise ValueError
                __hash__ = object.__hash__
            c = C()
            [c].count(c)
            return kwargs.get("secret")
        def add_note_str(**kwargs):
            ValueError().add_note("x")
            return kwargs.get("secret")
        def keys_or_set(**kwargs):
            {}.keys() | {1}
            return kwargs.get("secret")
        def property_setter_ok(**kwargs):
            class C:
                @property
                def x(self):
                    return 1
                @x.setter
                def x(self, v):
                    pass
            c = C()
            c.x = 1
            return kwargs.get("secret")
        def local_annotation(**kwargs):
            x: UndefinedNameXYZ = 1
            return kwargs.get("secret")
        for handler in (
                round_ret_str, getattr_default_attrerror,
                hasattr_missing, isinstance_tuple_match_first,
                anext_async, excgroup_ok, iadd_defined,
                add_fallback_ok, next_stopiteration,
                hint_set_ignored, print_ok, join_strs,
                sorted_key_empty, map_empty, exc_args_ok,
                percent_ok, count_identity, add_note_str,
                keys_or_set, property_setter_ok,
                local_annotation):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs, ("secret",),
                             handler.__name__)
        # The same nested annotation under future-annotations
        # is a string: definition succeeds, read is live.
        import os
        import tempfile
        source = (
            "from __future__ import annotations\n"
            "def handler(**kwargs):\n"
            "    def inner(x: UndefinedNameXYZ):\n"
            "        pass\n"
            "    return kwargs.get('secret')\n")
        with tempfile.NamedTemporaryFile(
                "w", suffix=".py", delete=False) as handle:
            handle.write(source)
            path = handle.name
        try:
            namespace = {}
            exec(compile(source, path, "exec",
                         dont_inherit=True), namespace)
            report = schema_handler_report(
                _spec(namespace["handler"], {"secret": {}}))
            self.assertEqual(report.status, "clean")
            self.assertEqual(report.consumed_kwargs, ("secret",))
        finally:
            os.unlink(path)

    def test_rebreaker12_dead_reads_do_not_consume(self):
        # Re-Breaker12 (comment 8105320018): special-attribute
        # assignment, match equality protocol, and for/else
        # termination provably raise/return before the kwargs
        # read, censused clean at 50152445.
        def fn_defaults_int(**kwargs):
            def inner(): pass
            inner.__defaults__ = 1
            return kwargs.get("secret")
        def fn_kwdefaults_int(**kwargs):
            def inner(): pass
            inner.__kwdefaults__ = 1
            return kwargs.get("secret")
        def fn_annotations_int(**kwargs):
            def inner(): pass
            inner.__annotations__ = 1
            return kwargs.get("secret")
        def fn_name_int(**kwargs):
            def inner(): pass
            inner.__name__ = 1
            return kwargs.get("secret")
        def fn_qualname_int(**kwargs):
            def inner(): pass
            inner.__qualname__ = 1
            return kwargs.get("secret")
        def fn_dict_int(**kwargs):
            def inner(): pass
            inner.__dict__ = 1
            return kwargs.get("secret")
        def fn_code_int(**kwargs):
            def inner(): pass
            inner.__code__ = 1
            return kwargs.get("secret")
        def fn_closure_assign(**kwargs):
            def inner(): pass
            inner.__closure__ = ()
            return kwargs.get("secret")
        def fn_globals_assign(**kwargs):
            def inner(): pass
            inner.__globals__ = {}
            return kwargs.get("secret")
        def lambda_defaults_int(**kwargs):
            f = lambda: 1
            f.__defaults__ = 1
            return kwargs.get("secret")
        def genfn_defaults_int(**kwargs):
            def inner():
                yield 1
            inner.__defaults__ = 1
            return kwargs.get("secret")
        def setattr_fn_defaults(**kwargs):
            def inner(): pass
            setattr(inner, "__defaults__", 1)
            return kwargs.get("secret")
        def del_fn_name(**kwargs):
            def inner(): pass
            del inner.__name__
            return kwargs.get("secret")
        def class_bases_int(**kwargs):
            class C: pass
            C.__bases__ = 1
            return kwargs.get("secret")
        def class_bases_nonclass(**kwargs):
            class C: pass
            C.__bases__ = (1,)
            return kwargs.get("secret")
        def class_bases_layout(**kwargs):
            class C: pass
            C.__bases__ = (int,)
            return kwargs.get("secret")
        def class_mro_assign(**kwargs):
            class C: pass
            C.__mro__ = ()
            return kwargs.get("secret")
        def class_dict_assign(**kwargs):
            class C: pass
            C.__dict__ = {}
            return kwargs.get("secret")
        def class_name_int(**kwargs):
            class C: pass
            C.__name__ = 1
            return kwargs.get("secret")
        def class_qualname_int(**kwargs):
            class C: pass
            C.__qualname__ = 1
            return kwargs.get("secret")
        def inst_class_int(**kwargs):
            class C: pass
            c = C()
            c.__class__ = 1
            return kwargs.get("secret")
        def inst_class_layout(**kwargs):
            class C: pass
            class S:
                __slots__ = ("x",)
            c = C()
            c.__class__ = S
            return kwargs.get("secret")
        def setattr_inst_class(**kwargs):
            class C: pass
            setattr(C(), "__class__", 1)
            return kwargs.get("secret")
        def inst_dict_int(**kwargs):
            class C: pass
            c = C()
            c.__dict__ = 1
            return kwargs.get("secret")
        def slots_inst_dict(**kwargs):
            class S:
                __slots__ = ("x",)
            c = S()
            c.__dict__ = {}
            return kwargs.get("secret")
        def exc_cause_int(**kwargs):
            e = ValueError()
            e.__cause__ = 1
            return kwargs.get("secret")
        def exc_context_int(**kwargs):
            e = ValueError()
            e.__context__ = 1
            return kwargs.get("secret")
        def exc_traceback_int(**kwargs):
            e = ValueError()
            e.__traceback__ = 1
            return kwargs.get("secret")
        def exc_with_traceback_int(**kwargs):
            e = ValueError()
            e.with_traceback(1)
            return kwargs.get("secret")
        def exc_with_traceback_bound(**kwargs):
            e = ValueError()
            f = e.with_traceback
            f(1)
            return kwargs.get("secret")
        def match_dotted_eq(**kwargs):
            class Eq:
                def __eq__(self, o): raise ValueError
            class K: V = Eq()
            match 1:
                case K.V: pass
            return kwargs.get("secret")
        def match_or_eq(**kwargs):
            class Eq:
                def __eq__(self, o): raise ValueError
            class K: V = Eq()
            match 1:
                case 2 | K.V: pass
            return kwargs.get("secret")
        def match_nested_eq(**kwargs):
            class Eq:
                def __eq__(self, o): raise ValueError
            class K: V = Eq()
            match [1]:
                case [K.V]: pass
            return kwargs.get("secret")
        def match_same_object_eq(**kwargs):
            class Eq:
                def __eq__(self, o): raise ValueError
            v = Eq()
            class K: V = v
            match v:
                case K.V: pass
            return kwargs.get("secret")
        def match_literal_defined(**kwargs):
            class Eq:
                def __eq__(self, o): raise ValueError
            match Eq():
                case 1: pass
            return kwargs.get("secret")
        def match_literal_str_subclass(**kwargs):
            class S(str):
                def __eq__(self, o): raise ValueError
            match S("a"):
                case "a": pass
            return kwargs.get("secret")
        def for_else_raise(**kwargs):
            for i in [1, 2]: pass
            else: raise ValueError
            return kwargs.get("secret")
        def for_else_return(**kwargs):
            for i in [1, 2]: continue
            else: return None
            return kwargs.get("secret")
        def for_target_later_invalid(**kwargs):
            class C: pass
            class D: pass
            c = C()
            for c.__class__ in [D, 1]:
                pass
            return kwargs.get("secret")
        for handler in (
                fn_defaults_int, fn_kwdefaults_int,
                fn_annotations_int, fn_name_int,
                fn_qualname_int, fn_dict_int, fn_code_int,
                fn_closure_assign, fn_globals_assign,
                lambda_defaults_int, genfn_defaults_int,
                setattr_fn_defaults, del_fn_name,
                class_bases_int, class_bases_nonclass,
                class_bases_layout, class_mro_assign,
                class_dict_assign, class_name_int,
                class_qualname_int, inst_class_int,
                inst_class_layout, setattr_inst_class,
                inst_dict_int, slots_inst_dict, exc_cause_int,
                exc_context_int, exc_traceback_int,
                exc_with_traceback_int,
                exc_with_traceback_bound, match_dotted_eq,
                match_or_eq, match_nested_eq,
                match_same_object_eq, match_literal_defined,
                match_literal_str_subclass, for_else_raise,
                for_else_return, for_target_later_invalid):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)

    def test_rebreaker12_live_counterparts_still_consume(self):
        def fn_defaults_tuple(**kwargs):
            def inner(a=1): pass
            inner.__defaults__ = (2,)
            return kwargs.get("secret")
        def fn_name_str(**kwargs):
            def inner(): pass
            inner.__name__ = "x"
            return kwargs.get("secret")
        def fn_module_int(**kwargs):
            def inner(): pass
            inner.__module__ = 1
            return kwargs.get("secret")
        def fn_doc_int(**kwargs):
            def inner(): pass
            inner.__doc__ = 1
            return kwargs.get("secret")
        def del_fn_defaults(**kwargs):
            def inner(): pass
            del inner.__defaults__
            return kwargs.get("secret")
        def class_name_str(**kwargs):
            class C: pass
            C.__name__ = "X"
            return kwargs.get("secret")
        def class_bases_object(**kwargs):
            class C: pass
            C.__bases__ = (object,)
            return kwargs.get("secret")
        def class_int_bases_int(**kwargs):
            class C(int): pass
            C.__bases__ = (int,)
            return kwargs.get("secret")
        def inst_class_compatible(**kwargs):
            class C: pass
            class D: pass
            c = C()
            c.__class__ = D
            return kwargs.get("secret")
        def inst_dict_dict(**kwargs):
            class C: pass
            c = C()
            c.__dict__ = {}
            return kwargs.get("secret")
        def exc_cause_exc(**kwargs):
            e = ValueError()
            e.__cause__ = TypeError()
            return kwargs.get("secret")
        def exc_cause_none(**kwargs):
            e = ValueError()
            e.__cause__ = None
            return kwargs.get("secret")
        def exc_with_traceback_none(**kwargs):
            e = ValueError()
            e.with_traceback(None)
            return kwargs.get("secret")
        def match_plain_value(**kwargs):
            class K: V = 1
            match 1:
                case K.V: pass
            return kwargs.get("secret")
        def match_or_first_hits(**kwargs):
            class Eq:
                def __eq__(self, o): raise ValueError
            class K: V = Eq()
            match 2:
                case 2 | K.V: pass
            return kwargs.get("secret")
        def match_singleton_defined(**kwargs):
            class Eq:
                def __eq__(self, o): raise ValueError
            match Eq():
                case None: pass
            return kwargs.get("secret")
        def for_else_break(**kwargs):
            for i in [1, 2]: break
            else: raise ValueError
            return kwargs.get("secret")
        def for_else_pass(**kwargs):
            for i in [1, 2]: pass
            else: pass
            return kwargs.get("secret")
        def while_else_break(**kwargs):
            while True: break
            else: raise ValueError
            return kwargs.get("secret")
        for handler in (
                fn_defaults_tuple, fn_name_str, fn_module_int,
                fn_doc_int, del_fn_defaults, class_name_str,
                class_bases_object, class_int_bases_int,
                inst_class_compatible, inst_dict_dict,
                exc_cause_exc, exc_cause_none,
                exc_with_traceback_none, match_plain_value,
                match_or_first_hits, match_singleton_defined,
                for_else_break, for_else_pass,
                while_else_break):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker13_dead_reads_do_not_consume(self):
        # Re-Breaker13: descriptor-object calls, metaclass
        # protocol in context, all/any element __bool__,
        # dict keys() protocol, __ne__, nested f-string spec,
        # class-body scope, PEP 695 lazy access,
        # NotImplemented fallthrough, super() protocol,
        # type.__call__, range containment __eq__, code
        # object validation. Each raises before the read.
        def static_noncallable(**kwargs):
            class C: x = staticmethod(1)
            C.x()
            return kwargs.get("secret")
        def static_bound(**kwargs):
            class C: x = staticmethod(1)
            f = C.x
            f()
            return kwargs.get("secret")
        def static_instance(**kwargs):
            class C: x = staticmethod(1)
            C().x()
            return kwargs.get("secret")
        def static_len_badargs(**kwargs):
            class C: x = staticmethod(len)
            C.x(1, 2)
            return kwargs.get("secret")
        def class_len_badargs(**kwargs):
            class C: x = classmethod(len)
            C.x(1, 2)
            return kwargs.get("secret")
        def static_object_noncallable(**kwargs):
            staticmethod(1)()
            return kwargs.get("secret")
        def class_object_call(**kwargs):
            classmethod(len)()
            return kwargs.get("secret")
        def meta_bool_if(**kwargs):
            class M(type):
                def __bool__(cls): raise ValueError
            class C(metaclass=M): pass
            if C: pass
            return kwargs.get("secret")
        def meta_bool_not(**kwargs):
            class M(type):
                def __bool__(cls): raise ValueError
            class C(metaclass=M): pass
            x = not C
            return kwargs.get("secret")
        def meta_bool_all(**kwargs):
            class M(type):
                def __bool__(cls): raise ValueError
            class C(metaclass=M): pass
            all([C])
            return kwargs.get("secret")
        def meta_len_bool_fallback(**kwargs):
            class M(type):
                def __len__(cls): raise ValueError
            class C(metaclass=M): pass
            if C: pass
            return kwargs.get("secret")
        def meta_contains(**kwargs):
            class M(type):
                def __contains__(cls, item): raise ValueError
            class C(metaclass=M): pass
            x = 1 in C
            return kwargs.get("secret")
        def meta_eq(**kwargs):
            class M(type):
                def __eq__(cls, other): raise ValueError
            class C(metaclass=M): pass
            x = C == 1
            return kwargs.get("secret")
        def meta_ne(**kwargs):
            class M(type):
                def __ne__(cls, other): raise ValueError
            class C(metaclass=M): pass
            x = C != 1
            return kwargs.get("secret")
        def meta_lt(**kwargs):
            class M(type):
                def __lt__(cls, other): raise ValueError
            class C(metaclass=M): pass
            x = C < 1
            return kwargs.get("secret")
        def all_bool(**kwargs):
            class C:
                def __bool__(self): raise ValueError
            all([C()])
            return kwargs.get("secret")
        def any_bool(**kwargs):
            class C:
                def __bool__(self): raise ValueError
            any([C()])
            return kwargs.get("secret")
        def all_genexp_bool(**kwargs):
            class C:
                def __bool__(self): raise ValueError
            all(x for x in [C()])
            return kwargs.get("secret")
        def all_later_bool(**kwargs):
            class C:
                def __bool__(self): raise ValueError
            all([True, C()])
            return kwargs.get("secret")
        def all_bound_bool(**kwargs):
            class C:
                def __bool__(self): raise ValueError
            f = all
            f([C()])
            return kwargs.get("secret")
        def dict_keys_raise(**kwargs):
            class C:
                def keys(self): raise ValueError
            dict(C())
            return kwargs.get("secret")
        def dict_keys_noniterable(**kwargs):
            class C:
                def keys(self): return 1
            dict(C())
            return kwargs.get("secret")
        def dict_keys_unhashable(**kwargs):
            class C:
                def keys(self): return [[]]
            dict(C())
            return kwargs.get("secret")
        def dict_keys_gen_raise(**kwargs):
            class C:
                def keys(self):
                    yield "a"
                    raise ValueError
                def __getitem__(self, key): return 1
            dict(C())
            return kwargs.get("secret")
        def ne_raise(**kwargs):
            class C:
                def __ne__(self, other): raise ValueError
            x = C() != 1
            return kwargs.get("secret")
        def ne_reflected(**kwargs):
            class C:
                def __ne__(self, other): raise ValueError
            x = 1 != C()
            return kwargs.get("secret")
        def ne_chained(**kwargs):
            class C:
                def __ne__(self, other): raise ValueError
            x = 1 == 1 != C()
            return kwargs.get("secret")
        def fstring_spec_defined(**kwargs):
            class C: pass
            x = f"{1:{C()}}"
            return kwargs.get("secret")
        def class_body_comp_scope(**kwargs):
            class C:
                x = [1]
                y = [x for i in [1]]
            return kwargs.get("secret")
        def class_body_dictcomp_scope(**kwargs):
            class C:
                x = 1
                y = {i: x for i in [1]}
            return kwargs.get("secret")
        def class_body_genexp_scope(**kwargs):
            class C:
                x = 1
                y = list(x for i in [1])
            return kwargs.get("secret")
        def class_body_nested_scope(**kwargs):
            class Outer:
                x = 1
                class Inner:
                    y = x
            return kwargs.get("secret")
        def alias_value_undefined(**kwargs):
            type Alias = UndefinedNameXYZ
            Alias.__value__
            return kwargs.get("secret")
        def alias_value_divzero(**kwargs):
            type Alias = 1 / 0
            Alias.__value__
            return kwargs.get("secret")
        def alias_call(**kwargs):
            type Alias = int
            Alias("x")
            return kwargs.get("secret")
        def alias_isinstance(**kwargs):
            type Alias = int
            isinstance(1, Alias)
            return kwargs.get("secret")
        def alias_value_assign(**kwargs):
            type Alias = int
            Alias.__value__ = str
            return kwargs.get("secret")
        def generic_bound_access(**kwargs):
            class C[T: UndefinedNameXYZ]: pass
            C.__type_params__[0].__bound__
            return kwargs.get("secret")
        def generic_def_bound_access(**kwargs):
            def inner[T: UndefinedNameXYZ](): pass
            inner.__type_params__[0].__bound__
            return kwargs.get("secret")
        def type_params_oob(**kwargs):
            class C[T]: pass
            C.__type_params__[5]
            return kwargs.get("secret")
        def ni_lt(**kwargs):
            class C:
                def __lt__(self, other): return NotImplemented
            x = C() < 1
            return kwargs.get("secret")
        def ni_add(**kwargs):
            class C:
                def __add__(self, other): return NotImplemented
            x = C() + 1
            return kwargs.get("secret")
        def ni_mul_str(**kwargs):
            class C:
                def __mul__(self, other): return NotImplemented
            x = C() * "a"
            return kwargs.get("secret")
        def super_call(**kwargs):
            class C: pass
            super(C, C())()
            return kwargs.get("secret")
        def super_init_excess(**kwargs):
            class C: pass
            super(C, C()).__init__(1)
            return kwargs.get("secret")
        def super_missing(**kwargs):
            class C: pass
            super(C, C()).missing
            return kwargs.get("secret")
        def super_getattr_missing(**kwargs):
            class C: pass
            getattr(super(C, C()), "missing")
            return kwargs.get("secret")
        def type_call_badinit(**kwargs):
            class C:
                def __init__(self, needed): pass
            type.__call__(C)
            return kwargs.get("secret")
        def range_contains_eq(**kwargs):
            class C:
                __hash__ = object.__hash__
                def __eq__(self, other): raise ValueError
            x = C() in range(3)
            return kwargs.get("secret")
        def code_replace_bad_name(**kwargs):
            def inner(): pass
            inner.__code__.replace(co_name=1)
            return kwargs.get("secret")
        def code_replace_bad_argcount(**kwargs):
            def inner(): pass
            inner.__code__.replace(co_argcount=-1)
            return kwargs.get("secret")
        def fn_code_closure_mismatch(**kwargs):
            y = 1
            def inner(): return y
            def other(): pass
            inner.__code__ = other.__code__
            return kwargs.get("secret")
        for handler in (
                static_noncallable, static_bound,
                static_instance, static_len_badargs,
                class_len_badargs, static_object_noncallable,
                class_object_call, meta_bool_if, meta_bool_not,
                meta_bool_all, meta_len_bool_fallback,
                meta_contains, meta_eq, meta_ne, meta_lt,
                all_bool, any_bool, all_genexp_bool,
                all_later_bool, all_bound_bool, dict_keys_raise,
                dict_keys_noniterable, dict_keys_unhashable,
                dict_keys_gen_raise, ne_raise, ne_reflected,
                ne_chained, fstring_spec_defined,
                class_body_comp_scope, class_body_dictcomp_scope,
                class_body_genexp_scope,
                class_body_nested_scope, alias_value_undefined,
                alias_value_divzero, alias_call, alias_isinstance,
                alias_value_assign, generic_bound_access,
                generic_def_bound_access, type_params_oob,
                ni_lt, ni_add, ni_mul_str, super_call,
                super_init_excess, super_missing,
                super_getattr_missing, type_call_badinit,
                range_contains_eq, code_replace_bad_name,
                code_replace_bad_argcount,
                fn_code_closure_mismatch):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertNotEqual(report.status, "clean",
                                handler.__name__)
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)

    def test_rebreaker13_live_counterparts_still_consume(self):
        def live_staticmethod(**kwargs):
            class C: x = staticmethod(len)
            C.x([1])
            return kwargs.get("secret")
        def live_static_object(**kwargs):
            staticmethod(len)([1])
            return kwargs.get("secret")
        def live_classmethod_access(**kwargs):
            class C: x = classmethod(1)
            f = C.x
            return kwargs.get("secret")
        def live_meta_bool(**kwargs):
            class M(type):
                def __bool__(cls): return True
            class C(metaclass=M): pass
            if C: pass
            return kwargs.get("secret")
        def live_meta_len(**kwargs):
            class M(type):
                def __len__(cls): return 3
            class C(metaclass=M): pass
            len(C)
            if C: pass
            return kwargs.get("secret")
        def live_all_short_circuit(**kwargs):
            class C:
                def __bool__(self): raise ValueError
            all([False, C()])
            any([True, C()])
            return kwargs.get("secret")
        def live_dict_keys(**kwargs):
            class C:
                def keys(self): return ["a"]
                def __getitem__(self, key): return 1
            dict(C())
            return kwargs.get("secret")
        def live_ne(**kwargs):
            class C:
                def __ne__(self, other): return True
            x = C() != 1
            return kwargs.get("secret")
        def live_fstring_spec(**kwargs):
            x = f"{1:{2}}"
            return kwargs.get("secret")
        def live_class_body_outer_iter(**kwargs):
            class C:
                x = [1, 2]
                y = [i for i in x]
            return kwargs.get("secret")
        def live_alias_value(**kwargs):
            type Alias = int
            Alias.__value__
            return kwargs.get("secret")
        def live_alias_union(**kwargs):
            type Alias = UndefinedNameXYZ
            x = Alias | int
            return kwargs.get("secret")
        def live_generic_lazy_bound(**kwargs):
            class C[T: UndefinedNameXYZ]: pass
            return kwargs.get("secret")
        def live_eq_notimplemented(**kwargs):
            class C:
                def __eq__(self, other): return NotImplemented
            x = C() == 1
            return kwargs.get("secret")
        def live_super_init(**kwargs):
            class C: pass
            super(C, C()).__init__()
            return kwargs.get("secret")
        def live_type_call(**kwargs):
            class C: pass
            type.__call__(C)
            return kwargs.get("secret")
        def live_range_contains(**kwargs):
            x = 1 in range(3)
            return kwargs.get("secret")
        def live_code_replace(**kwargs):
            def inner(): pass
            inner.__code__.replace(co_name="renamed")
            return kwargs.get("secret")
        for handler in (
                live_staticmethod, live_static_object,
                live_classmethod_access, live_meta_bool,
                live_meta_len, live_all_short_circuit,
                live_dict_keys, live_ne, live_fstring_spec,
                live_class_body_outer_iter, live_alias_value,
                live_alias_union, live_generic_lazy_bound,
                live_eq_notimplemented, live_super_init,
                live_type_call, live_range_contains,
                live_code_replace):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker14_dead_reads_do_not_consume(self):
        # Re-Breaker14: match sequence/mapping subclass
        # __len__, metaclass creation return, hash-collision
        # __eq__ in set/dict operations and displays,
        # container repr element protocol, function
        # descriptor/method unwrap call arity, raise-from
        # cause validation in try. Each raises before the
        # read.
        def match_list_sub_len(**kwargs):
            class C(list):
                def __len__(self): raise ValueError
            match C([1]):
                case [x]: pass
                case _: pass
            return kwargs.get("secret")
        def match_tuple_sub_len(**kwargs):
            class C(tuple):
                def __len__(self): raise ValueError
            match C((1,)):
                case [x]: pass
                case _: pass
            return kwargs.get("secret")
        def match_dict_sub_len_rest(**kwargs):
            class C(dict):
                def __len__(self): raise ValueError
            match C(a=1):
                case {"a": x, **rest}: pass
                case _: pass
            return kwargs.get("secret")
        def match_list_sub_star_len(**kwargs):
            class C(list):
                def __len__(self): raise ValueError
            match C([1, 2]):
                case [x, *rest]: pass
                case _: pass
            return kwargs.get("secret")
        def match_list_sub_guard_len(**kwargs):
            class C(list):
                def __len__(self): raise ValueError
            match C([1]):
                case [x] if True: pass
                case _: pass
            return kwargs.get("secret")
        def meta_new_return_nonclass(**kwargs):
            class M(type):
                def __new__(mcls, n, b, ns): return 1
            class C(metaclass=M): pass
            x = C()
            return kwargs.get("secret")
        def meta_init_return(**kwargs):
            class M(type):
                def __init__(cls, n, b, ns): return 1
            class C(metaclass=M): pass
            return kwargs.get("secret")
        def set_union_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1} | {C()}
            return kwargs.get("secret")
        def set_difference_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1} - {C()}
            return kwargs.get("secret")
        def set_symdiff_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1} ^ {C()}
            return kwargs.get("secret")
        def set_intersection_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1} & {C()}
            return kwargs.get("secret")
        def frozenset_intersection_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = frozenset([1]) & frozenset([C()])
            return kwargs.get("secret")
        def set_isdisjoint_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1}.isdisjoint([C()])
            return kwargs.get("secret")
        def set_intersection_method_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1}.intersection([C()])
            return kwargs.get("secret")
        def set_update_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1}
            x.update([C()])
            return kwargs.get("secret")
        def dictview_union_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1: 2}.keys() | {C()}
            return kwargs.get("secret")
        def dictview_intersection_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1: 2}.keys() & {C()}
            return kwargs.get("secret")
        def dictview_difference_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1: 2}.keys() - {C()}
            return kwargs.get("secret")
        def dictview_isdisjoint_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1: 2}.keys().isdisjoint([C()])
            return kwargs.get("secret")
        def dict_setitem_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1: 2}
            x[C()] = 3
            return kwargs.get("secret")
        def dict_literal_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1: 2, C(): 3}
            return kwargs.get("secret")
        def set_literal_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1, C()}
            return kwargs.get("secret")
        def setcomp_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {i for i in [1, C()]}
            return kwargs.get("secret")
        def dictcomp_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {i: 1 for i in [1, C()]}
            return kwargs.get("secret")
        def container_repr_elem(**kwargs):
            class C:
                def __repr__(self): raise ValueError
            x = repr([C()])
            return kwargs.get("secret")
        def container_str_elem(**kwargs):
            class C:
                def __repr__(self): raise ValueError
            x = str({"a": C()})
            return kwargs.get("secret")
        def print_container_repr(**kwargs):
            class C:
                def __repr__(self): raise ValueError
            print([C()])
            return kwargs.get("secret")
        def function_get_call_bad(**kwargs):
            class C:
                def m(self, x): pass
            f = C.m.__get__(C())
            f()
            return kwargs.get("secret")
        def method_func_call_bad(**kwargs):
            class C:
                def m(self, x): pass
            C().m.__func__(C())
            return kwargs.get("secret")
        def raise_from_nonclass_try(**kwargs):
            try:
                raise ValueError from 1
            except ValueError:
                pass
            return kwargs.get("secret")
        for handler in (
                match_list_sub_len, match_tuple_sub_len,
                match_dict_sub_len_rest,
                match_list_sub_star_len,
                match_list_sub_guard_len,
                meta_new_return_nonclass, meta_init_return,
                set_union_eq, set_difference_eq,
                set_symdiff_eq, set_intersection_eq,
                frozenset_intersection_eq, set_isdisjoint_eq,
                set_intersection_method_eq, set_update_eq,
                dictview_union_eq, dictview_intersection_eq,
                dictview_difference_eq,
                dictview_isdisjoint_eq, dict_setitem_eq,
                dict_literal_eq, set_literal_eq, setcomp_eq,
                dictcomp_eq, container_repr_elem,
                container_str_elem, print_container_repr,
                function_get_call_bad, method_func_call_bad,
                raise_from_nonclass_try):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertNotEqual(report.status, "clean",
                                handler.__name__)
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)

    def test_rebreaker14_live_counterparts_still_consume(self):
        def live_match_list_sub(**kwargs):
            class C(list): pass
            match C([1]):
                case [x]: pass
                case _: pass
            return kwargs.get("secret")
        def live_match_dict_sub(**kwargs):
            class C(dict): pass
            match C(a=1):
                case {"a": x, **rest}: pass
                case _: pass
            return kwargs.get("secret")
        def live_match_str_sub_len(**kwargs):
            class C(str):
                def __len__(self): raise ValueError
            match C("a"):
                case [x]: pass
                case _: pass
            return kwargs.get("secret")
        def live_meta_new_return_value(**kwargs):
            class M(type):
                def __new__(mcls, n, b, ns): return 1
            class C(metaclass=M): pass
            x = C
            return kwargs.get("secret")
        def live_meta_init_none(**kwargs):
            class M(type):
                def __init__(cls, n, b, ns): return None
            class C(metaclass=M): pass
            return kwargs.get("secret")
        def live_set_no_collision(**kwargs):
            class C:
                def __hash__(self): return hash(2)
                def __eq__(self, other): raise ValueError
            x = {1} | {C()}
            return kwargs.get("secret")
        def live_set_eq_true(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): return True
            x = {1, C()}
            return kwargs.get("secret")
        def live_set_identity(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            c = C()
            x = {c, c}
            return kwargs.get("secret")
        def live_container_repr(**kwargs):
            class C:
                def __repr__(self): return "C"
            x = repr([C()])
            return kwargs.get("secret")
        def live_function_get_call(**kwargs):
            class C:
                def m(self, x): pass
            C.m.__get__(C())(1)
            return kwargs.get("secret")
        def live_method_func_call(**kwargs):
            class C:
                def m(self, x): pass
            C().m.__func__(C(), 1)
            return kwargs.get("secret")
        def live_raise_from_typeerror_caught(**kwargs):
            try:
                raise ValueError from 1
            except TypeError:
                pass
            return kwargs.get("secret")
        def live_raise_from_exc(**kwargs):
            try:
                raise ValueError from TypeError()
            except ValueError:
                pass
            return kwargs.get("secret")
        for handler in (
                live_match_list_sub, live_match_dict_sub,
                live_match_str_sub_len,
                live_meta_new_return_value,
                live_meta_init_none, live_set_no_collision,
                live_set_eq_true, live_set_identity,
                live_container_repr, live_function_get_call,
                live_method_func_call,
                live_raise_from_typeerror_caught,
                live_raise_from_exc):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker15_dead_reads_do_not_consume(self):
        # Re-Breaker15: except* group remainder, set/dict-view
        # subset/superset eq/hash, sentinel iter equality,
        # str.translate mapping, bytes/dict defined-iter
        # element validation, numeric parse of known defined
        # str/repr, object.__new__ bypassing __init__, and
        # range.count element eq. Each raises before the read.
        def except_star_nonmatching(**kwargs):
            try:
                raise ExceptionGroup("g", [ValueError()])
            except* TypeError:
                pass
            return kwargs.get("secret")
        def except_star_partial(**kwargs):
            try:
                raise ExceptionGroup(
                    "g", [ValueError(), TypeError()])
            except* ValueError:
                pass
            return kwargs.get("secret")
        def except_star_base(**kwargs):
            try:
                raise BaseExceptionGroup(
                    "g", [KeyboardInterrupt()])
            except* ValueError:
                pass
            return kwargs.get("secret")
        def except_star_nested(**kwargs):
            try:
                raise ExceptionGroup(
                    "g", [ExceptionGroup("h", [ValueError()])])
            except* TypeError:
                pass
            return kwargs.get("secret")
        def except_star_tuple(**kwargs):
            try:
                raise ExceptionGroup("g", [ValueError()])
            except* (TypeError, KeyError):
                pass
            return kwargs.get("secret")
        def set_issubset_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1}.issubset({C()})
            return kwargs.get("secret")
        def set_issubset_hash(**kwargs):
            class C:
                def __hash__(self): raise ValueError
            x = {1}.issubset([C()])
            return kwargs.get("secret")
        def set_issuperset_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1}.issuperset([C()])
            return kwargs.get("secret")
        def set_le_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1} <= {C(), 2}
            return kwargs.get("secret")
        def frozenset_ge_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = frozenset([1]) >= frozenset([C()])
            return kwargs.get("secret")
        def dictview_le_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1: 2}.keys() <= {C()}
            return kwargs.get("secret")
        def dict_items_le_eq(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1: C()}.items() <= {(1, 1)}
            return kwargs.get("secret")
        def sentinel_iter_eq(**kwargs):
            class C:
                def __eq__(self, other): raise ValueError
            it = iter(lambda: C(), C())
            x = next(it)
            return kwargs.get("secret")
        def sentinel_iter_list_eq(**kwargs):
            class C:
                def __eq__(self, other): raise ValueError
            x = list(iter(lambda: C(), C()))
            return kwargs.get("secret")
        def translate_getitem_raise(**kwargs):
            class M:
                def __getitem__(self, key): raise ValueError
            x = "a".translate(M())
            return kwargs.get("secret")
        def translate_bad_return(**kwargs):
            class M:
                def __getitem__(self, key): return []
            x = "a".translate(M())
            return kwargs.get("secret")
        def bytes_defined_iter_str(**kwargs):
            class C:
                def __iter__(self): yield "a"
            x = bytes(C())
            return kwargs.get("secret")
        def bytearray_defined_iter_float(**kwargs):
            class C:
                def __iter__(self): yield 1.5
            x = bytearray(C())
            return kwargs.get("secret")
        def dict_defined_iter_nonpair(**kwargs):
            class C:
                def __iter__(self): yield 1
            x = dict(C())
            return kwargs.get("secret")
        def dict_defined_iter_triple(**kwargs):
            class C:
                def __iter__(self): yield (1, 2, 3)
            x = dict(C())
            return kwargs.get("secret")
        def dict_defined_iter_str_pair(**kwargs):
            class C:
                def __iter__(self): yield "c"
            x = dict(C())
            return kwargs.get("secret")
        def int_defined_str(**kwargs):
            class C:
                def __str__(self): return "x"
            x = int(str(C()))
            return kwargs.get("secret")
        def int_defined_str_base(**kwargs):
            class C:
                def __str__(self): return "x"
            x = int(str(C()), 16)
            return kwargs.get("secret")
        def float_defined_repr(**kwargs):
            class C:
                def __repr__(self): return "x"
            x = float(repr(C()))
            return kwargs.get("secret")
        def complex_defined_str(**kwargs):
            class C:
                def __str__(self): return "x"
            x = complex(str(C()))
            return kwargs.get("secret")
        def object_new_slot(**kwargs):
            class C:
                __slots__ = ("a",)
                def __init__(self): self.a = 1
            x = object.__new__(C).a
            return kwargs.get("secret")
        def object_new_init_attr(**kwargs):
            class C:
                def __init__(self): self.a = 1
            x = object.__new__(C).a
            return kwargs.get("secret")
        def object_new_builtin_base(**kwargs):
            class C(list):
                pass
            x = object.__new__(C)
            return kwargs.get("secret")
        def range_count_eq(**kwargs):
            class C:
                def __eq__(self, other): raise ValueError
            x = range(3).count(C())
            return kwargs.get("secret")
        for handler in (
                except_star_nonmatching, except_star_partial,
                except_star_base, except_star_nested,
                except_star_tuple, set_issubset_eq,
                set_issubset_hash, set_issuperset_eq, set_le_eq,
                frozenset_ge_eq, dictview_le_eq,
                dict_items_le_eq, sentinel_iter_eq,
                sentinel_iter_list_eq, translate_getitem_raise,
                translate_bad_return, bytes_defined_iter_str,
                bytearray_defined_iter_float,
                dict_defined_iter_nonpair,
                dict_defined_iter_triple,
                dict_defined_iter_str_pair, int_defined_str,
                int_defined_str_base, float_defined_repr,
                complex_defined_str, object_new_slot,
                object_new_init_attr, object_new_builtin_base,
                range_count_eq):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertNotEqual(report.status, "clean",
                                handler.__name__)
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)

    def test_rebreaker15_live_counterparts_still_consume(self):
        def live_except_star_full(**kwargs):
            try:
                raise ExceptionGroup("g", [ValueError()])
            except* ValueError:
                pass
            return kwargs.get("secret")
        def live_except_star_second(**kwargs):
            try:
                raise ExceptionGroup(
                    "g", [ValueError(), TypeError()])
            except* ValueError:
                pass
            except* TypeError:
                pass
            return kwargs.get("secret")
        def live_except_star_subclass(**kwargs):
            class MyErr(ValueError):
                pass
            try:
                raise ExceptionGroup("g", [MyErr()])
            except* ValueError:
                pass
            return kwargs.get("secret")
        def live_set_no_collision(**kwargs):
            class C:
                def __hash__(self): return hash(2)
                def __eq__(self, other): raise ValueError
            x = {1}.issubset({C()})
            return kwargs.get("secret")
        def live_set_size_decides(**kwargs):
            class C:
                def __hash__(self): return hash(1)
                def __eq__(self, other): raise ValueError
            x = {1, 2} <= {C()}
            return kwargs.get("secret")
        def live_sentinel_equal(**kwargs):
            x = list(iter(lambda: 1, 1))
            return kwargs.get("secret")
        def live_translate_keyerror(**kwargs):
            class M:
                def __getitem__(self, key): raise KeyError
            x = "a".translate(M())
            return kwargs.get("secret")
        def live_translate_mapping(**kwargs):
            class M:
                def __getitem__(self, key): return "b"
            x = "a".translate(M())
            return kwargs.get("secret")
        def live_bytes_defined_iter(**kwargs):
            class C:
                def __iter__(self): yield 97
            x = bytes(C())
            return kwargs.get("secret")
        def live_dict_defined_iter(**kwargs):
            class C:
                def __iter__(self): yield "ab"
            x = dict(C())
            return kwargs.get("secret")
        def live_int_defined_str(**kwargs):
            class C:
                def __str__(self): return "3"
            x = int(str(C()))
            return kwargs.get("secret")
        def live_object_new_class_attr(**kwargs):
            class C:
                a = 1
            x = object.__new__(C).a
            return kwargs.get("secret")
        def live_object_new_store(**kwargs):
            class C:
                def __init__(self): self.a = 1
            c = object.__new__(C)
            c.a = 2
            x = c.a
            return kwargs.get("secret")
        def live_range_count(**kwargs):
            x = range(3).count(1)
            return kwargs.get("secret")
        for handler in (
                live_except_star_full, live_except_star_second,
                live_except_star_subclass, live_set_no_collision,
                live_set_size_decides, live_sentinel_equal,
                live_translate_keyerror, live_translate_mapping,
                live_bytes_defined_iter, live_dict_defined_iter,
                live_int_defined_str, live_object_new_class_attr,
                live_object_new_store, live_range_count):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker16_dead_reads_do_not_consume(self):
        # Re-Breaker16: AugAssign in-place container ops,
        # class __base__ assignment, dict equality value
        # protocol, isdisjoint hash/eq, and private name
        # mangling outside the class. Each raises before
        # the read.
        def list_iadd_iter_raise(**kwargs):
            class C:
                def __iter__(self):
                    yield 1
                    raise ValueError
            x = []
            x += C()
            return kwargs.get("secret")
        def bytearray_iadd_bad_element(**kwargs):
            class C:
                def __iter__(self):
                    yield 256
            x = bytearray()
            x += C()
            return kwargs.get("secret")
        def dict_ior_keys_raise(**kwargs):
            class M:
                def keys(self):
                    raise ValueError
            x = {}
            x |= M()
            return kwargs.get("secret")
        def set_ior_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            x = {1}
            x |= C()
            return kwargs.get("secret")
        def set_iand_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 1
            x = {1}
            x &= C()
            return kwargs.get("secret")
        def set_isub_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 1
            x = {1}
            x -= C()
            return kwargs.get("secret")
        def set_ixor_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            x = {1}
            x ^= C()
            return kwargs.get("secret")
        def list_imul_index_raise(**kwargs):
            class C:
                def __index__(self):
                    raise ValueError
            x = [1]
            x *= C()
            return kwargs.get("secret")
        def bytearray_imul_index_raise(**kwargs):
            class C:
                def __index__(self):
                    raise ValueError
            x = bytearray(b"a")
            x *= C()
            return kwargs.get("secret")
        def class_base_assign_int(**kwargs):
            class C:
                pass
            C.__base__ = 1
            return kwargs.get("secret")
        def class_base_assign_none(**kwargs):
            class C:
                pass
            C.__base__ = None
            return kwargs.get("secret")
        def dict_eq_value(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = {"a": C()} == {"a": 1}
            return kwargs.get("secret")
        def dict_ne_value(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = {"a": C()} != {"a": 1}
            return kwargs.get("secret")
        def dict_eq_nested_list(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = {"a": [C()]} == {"a": [1]}
            return kwargs.get("secret")
        def dict_eq_nested_dict(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = {"a": {"b": C()}} == {"a": {"b": 1}}
            return kwargs.get("secret")
        def list_dict_eq_value(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = [{"a": C()}] == [{"a": 1}]
            return kwargs.get("secret")
        def keys_isdisjoint_hash(**kwargs):
            class C:
                def __hash__(self):
                    raise ValueError
            x = {1: 2}.keys().isdisjoint([C()])
            return kwargs.get("secret")
        def items_isdisjoint_value_eq(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = {1: C()}.items().isdisjoint([(1, 1)])
            return kwargs.get("secret")
        def set_isdisjoint_hash(**kwargs):
            class C:
                def __hash__(self):
                    raise ValueError
            x = {1}.isdisjoint([C()])
            return kwargs.get("secret")
        def frozenset_isdisjoint_hash(**kwargs):
            class C:
                def __hash__(self):
                    raise ValueError
            x = frozenset({1}).isdisjoint([C()])
            return kwargs.get("secret")
        def private_instance_attr(**kwargs):
            class C:
                def __init__(self):
                    self.__x = 1
            x = C().__x
            return kwargs.get("secret")
        def private_class_attr(**kwargs):
            class C:
                __x = 1
            x = C.__x
            return kwargs.get("secret")
        def private_method(**kwargs):
            class C:
                def __m(self):
                    return 1
            x = C().__m()
            return kwargs.get("secret")
        for handler in (
                list_iadd_iter_raise,
                bytearray_iadd_bad_element, dict_ior_keys_raise,
                set_ior_iterable, set_iand_iterable,
                set_isub_iterable, set_ixor_iterable,
                list_imul_index_raise,
                bytearray_imul_index_raise,
                class_base_assign_int, class_base_assign_none,
                dict_eq_value, dict_ne_value,
                dict_eq_nested_list, dict_eq_nested_dict,
                list_dict_eq_value, keys_isdisjoint_hash,
                items_isdisjoint_value_eq, set_isdisjoint_hash,
                frozenset_isdisjoint_hash,
                private_instance_attr, private_class_attr,
                private_method):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertNotEqual(report.status, "clean",
                                handler.__name__)
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)

    def test_rebreaker16_live_counterparts_still_consume(self):
        def live_list_iadd_defined_iter(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            x = []
            x += C()
            return kwargs.get("secret")
        def live_list_iadd_str(**kwargs):
            x = []
            x += "ab"
            return kwargs.get("secret")
        def live_dict_ior_pairs(**kwargs):
            x = {}
            x |= [("a", 1)]
            return kwargs.get("secret")
        def live_dict_ior_mapping(**kwargs):
            class M:
                def keys(self):
                    return ["a"]
                def __getitem__(self, key):
                    return 1
            x = {}
            x |= M()
            return kwargs.get("secret")
        def live_list_imul_index(**kwargs):
            class C:
                def __index__(self):
                    return 2
            x = [1]
            x *= C()
            return kwargs.get("secret")
        def live_set_ior_set(**kwargs):
            x = {1}
            x |= {2}
            return kwargs.get("secret")
        def live_set_ior_keys_view(**kwargs):
            x = {1}
            x |= {2: 3}.keys()
            return kwargs.get("secret")
        def live_list_iadd_radd(**kwargs):
            class C:
                def __radd__(self, other):
                    return [9]
            x = []
            x += C()
            return kwargs.get("secret")
        def live_set_ior_ror(**kwargs):
            class C:
                def __ror__(self, other):
                    return {9}
            x = {1}
            x |= C()
            return kwargs.get("secret")
        def live_dict_eq_missing_key(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = {"a": C()} == {"b": 1}
            return kwargs.get("secret")
        def live_dict_eq_identity_value(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            c = C()
            x = {"a": c} == {"a": c}
            return kwargs.get("secret")
        def live_isdisjoint_common_first(**kwargs):
            class C:
                def __hash__(self):
                    raise ValueError
            x = {1}.isdisjoint([1, C()])
            return kwargs.get("secret")
        def live_private_mangled_instance(**kwargs):
            class C:
                def __init__(self):
                    self.__x = 1
            x = C()._C__x
            return kwargs.get("secret")
        def live_private_mangled_class(**kwargs):
            class C:
                __x = 1
            x = C._C__x
            return kwargs.get("secret")
        def live_private_mangled_method(**kwargs):
            class C:
                def __m(self):
                    return 1
            x = C()._C__m()
            return kwargs.get("secret")
        def live_private_literal_store(**kwargs):
            class C:
                pass
            c = C()
            c.__x = 1
            x = c.__x
            return kwargs.get("secret")
        for handler in (
                live_list_iadd_defined_iter, live_list_iadd_str,
                live_dict_ior_pairs, live_dict_ior_mapping,
                live_list_imul_index, live_set_ior_set,
                live_set_ior_keys_view, live_list_iadd_radd,
                live_set_ior_ror, live_dict_eq_missing_key,
                live_dict_eq_identity_value,
                live_isdisjoint_common_first,
                live_private_mangled_instance,
                live_private_mangled_class,
                live_private_mangled_method,
                live_private_literal_store):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker17_dead_reads_do_not_consume(self):
        # Re-Breaker17: plain set/dict/sequence binop with a
        # defined non-container operand, nested unpack
        # arity, items-view contains value eq, metaclass
        # union ops, comprehension eq collision, and
        # sequence-protocol unpack (census must terminate;
        # conservative flagged, never clean). Each raises
        # before the read, except the sequence-protocol
        # shapes, whose arity is unproven.
        def set_or_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            x = {1} | C()
            return kwargs.get("secret")
        def set_and_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 1
            x = {1} & C()
            return kwargs.get("secret")
        def set_sub_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 1
            x = {1} - C()
            return kwargs.get("secret")
        def set_xor_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            x = {1} ^ C()
            return kwargs.get("secret")
        def frozenset_or_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            x = frozenset({1}) | C()
            return kwargs.get("secret")
        def frozenset_and_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 1
            x = frozenset({1}) & C()
            return kwargs.get("secret")
        def set_subclass_or_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            class S(set):
                pass
            x = S({1}) | C()
            return kwargs.get("secret")
        def dict_or_mapping(**kwargs):
            class M:
                def keys(self):
                    return ["a"]
                def __getitem__(self, key):
                    raise ValueError
            x = {} | M()
            return kwargs.get("secret")
        def mapping_or_dict(**kwargs):
            class M:
                def keys(self):
                    return ["a"]
                def __getitem__(self, key):
                    return 1
            x = M() | {}
            return kwargs.get("secret")
        def list_add_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            x = [1] + C()
            return kwargs.get("secret")
        def tuple_add_iterable(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            x = (1,) + C()
            return kwargs.get("secret")
        def nested_unpack_short(**kwargs):
            (a, (b, c)) = (1, (2,))
            return kwargs.get("secret")
        def nested_unpack_list(**kwargs):
            [a, [b, c]] = [1, [2]]
            return kwargs.get("secret")
        def nested_unpack_noniter(**kwargs):
            (a, (b, c)) = (1, 2)
            return kwargs.get("secret")
        def nested_unpack_left(**kwargs):
            ((a, b), c) = ((1,), 2)
            return kwargs.get("secret")
        def nested_unpack_dict(**kwargs):
            (a, (b, c)) = (1, {"x": 1})
            return kwargs.get("secret")
        def nested_unpack_str(**kwargs):
            (a, (b, c)) = (1, "x")
            return kwargs.get("secret")
        def nested_unpack_defined(**kwargs):
            class C:
                def __iter__(self):
                    yield 2
            (a, (b, c)) = (1, C())
            return kwargs.get("secret")
        def items_contains_value(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = ("a", C()) in {"a": 1}.items()
            return kwargs.get("secret")
        def items_contains_reflected(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = ("a", 1) in {"a": C()}.items()
            return kwargs.get("secret")
        def metaclass_or(**kwargs):
            class M(type):
                def __or__(cls, other):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = C | int
            return kwargs.get("secret")
        def metaclass_ror(**kwargs):
            class M(type):
                def __ror__(cls, other):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = int | C
            return kwargs.get("secret")
        def metaclass_or_isinstance(**kwargs):
            class M(type):
                def __or__(cls, other):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = isinstance(1, C | int)
            return kwargs.get("secret")
        def metaclass_or_chain(**kwargs):
            class M(type):
                def __or__(cls, other):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = C | int | str
            return kwargs.get("secret")
        def dictcomp_duplicate_eq(**kwargs):
            class C:
                def __hash__(self):
                    return 1
                def __eq__(self, other):
                    raise ValueError
            x = {C(): i for i in [1, 2]}
            return kwargs.get("secret")
        def setcomp_duplicate_eq(**kwargs):
            class C:
                def __hash__(self):
                    return 1
                def __eq__(self, other):
                    raise ValueError
            x = {C() for _ in [1, 2]}
            return kwargs.get("secret")
        def comp_condition_items_eq(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = [k for k, v in {"a": C()}.items() if v == 1]
            return kwargs.get("secret")
        def seq_unpack_two(**kwargs):
            class C:
                def __getitem__(self, index):
                    if index < 2:
                        return index
                    raise IndexError
            a, b = C()
            return kwargs.get("secret")
        def seq_unpack_one(**kwargs):
            class C:
                def __getitem__(self, index):
                    if index < 1:
                        return index
                    raise IndexError
            a, = C()
            return kwargs.get("secret")
        def seq_unpack_star(**kwargs):
            class C:
                def __getitem__(self, index):
                    if index < 2:
                        return index
                    raise IndexError
            *a, = C()
            return kwargs.get("secret")
        def seq_unpack_head_star(**kwargs):
            class C:
                def __getitem__(self, index):
                    if index < 2:
                        return index
                    raise IndexError
            a, *b = C()
            return kwargs.get("secret")
        def seq_unpack_raise(**kwargs):
            class C:
                def __getitem__(self, index):
                    raise ValueError
            a, b = C()
            return kwargs.get("secret")
        def seq_unpack_len(**kwargs):
            class C:
                def __len__(self):
                    return 2
                def __getitem__(self, index):
                    if index < 2:
                        return index
                    raise IndexError
            a, b = C()
            return kwargs.get("secret")
        for handler in (
                set_or_iterable, set_and_iterable,
                set_sub_iterable, set_xor_iterable,
                frozenset_or_iterable,
                frozenset_and_iterable,
                set_subclass_or_iterable, dict_or_mapping,
                mapping_or_dict, list_add_iterable,
                tuple_add_iterable, nested_unpack_short,
                nested_unpack_list, nested_unpack_noniter,
                nested_unpack_left, nested_unpack_dict,
                nested_unpack_str, nested_unpack_defined,
                items_contains_value,
                items_contains_reflected, metaclass_or,
                metaclass_ror, metaclass_or_isinstance,
                metaclass_or_chain, dictcomp_duplicate_eq,
                setcomp_duplicate_eq,
                comp_condition_items_eq, seq_unpack_two,
                seq_unpack_one, seq_unpack_star,
                seq_unpack_head_star, seq_unpack_raise,
                seq_unpack_len):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertNotEqual(report.status, "clean",
                                handler.__name__)
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)

    def test_rebreaker17_live_counterparts_still_consume(self):
        def live_set_or_set(**kwargs):
            x = {1} | {2}
            return kwargs.get("secret")
        def live_set_or_keys(**kwargs):
            x = {1} | {2: 3}.keys()
            return kwargs.get("secret")
        def live_set_or_ror(**kwargs):
            class C:
                def __ror__(self, other):
                    return {9}
            x = {1} | C()
            return kwargs.get("secret")
        def live_dict_or_dict(**kwargs):
            x = {"a": 1} | {"b": 2}
            return kwargs.get("secret")
        def live_list_add_radd(**kwargs):
            class C:
                def __radd__(self, other):
                    return [9]
            x = [1] + C()
            return kwargs.get("secret")
        def live_nested_unpack(**kwargs):
            (a, (b, c)) = (1, (2, 3))
            return kwargs.get("secret")
        def live_nested_unpack_star(**kwargs):
            (a, (b, *c)) = (1, (2,))
            return kwargs.get("secret")
        def live_items_contains_missing(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            x = ("b", C()) in {"a": 1}.items()
            return kwargs.get("secret")
        def live_items_contains_identity(**kwargs):
            class C:
                def __eq__(self, other):
                    raise ValueError
            c = C()
            x = ("a", c) in {"a": c}.items()
            return kwargs.get("secret")
        def live_items_contains_nonpair(**kwargs):
            x = 1 in {"a": 1}.items()
            return kwargs.get("secret")
        def live_plain_union(**kwargs):
            class C:
                pass
            x = C | int
            return kwargs.get("secret")
        def live_metaclass_or(**kwargs):
            class M(type):
                def __or__(cls, other):
                    return int
            class C(metaclass=M):
                pass
            x = C | int
            return kwargs.get("secret")
        def live_union_chain(**kwargs):
            class M(type):
                def __ror__(cls, other):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = int | str | C
            return kwargs.get("secret")
        def live_dictcomp_single(**kwargs):
            class C:
                def __hash__(self):
                    return 1
                def __eq__(self, other):
                    raise ValueError
            x = {C(): i for i in [1]}
            return kwargs.get("secret")
        def live_setcomp_name_identity(**kwargs):
            class C:
                def __hash__(self):
                    return 1
                def __eq__(self, other):
                    raise ValueError
            c = C()
            x = {c for _ in [1, 2]}
            return kwargs.get("secret")
        def live_comp_items(**kwargs):
            x = [k for k, v in {"a": 1}.items() if v == 1]
            return kwargs.get("secret")
        for handler in (
                live_set_or_set, live_set_or_keys,
                live_set_or_ror, live_dict_or_dict,
                live_list_add_radd, live_nested_unpack,
                live_nested_unpack_star,
                live_items_contains_missing,
                live_items_contains_identity,
                live_items_contains_nonpair, live_plain_union,
                live_metaclass_or, live_union_chain,
                live_dictcomp_single,
                live_setcomp_name_identity, live_comp_items):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker18_dead_reads_do_not_consume(self):
        # Re-Breaker18: __len__ returning > sys.maxsize
        # (OverflowError in len/bool/truth contexts, metaclass
        # and list-subclass forms, length-hint consumers) and
        # vars(Class) mappingproxy mutation (item store/del,
        # update/setdefault/pop/clear, metaclass/builtin/
        # type()-created classes). Each raises before the read.
        def len_huge(**kwargs):
            class C:
                def __len__(self):
                    return 2**63
            x = len(C())
            return kwargs.get("secret")
        def bool_huge(**kwargs):
            class C:
                def __len__(self):
                    return 2**63
            x = bool(C())
            return kwargs.get("secret")
        def if_huge(**kwargs):
            class C:
                def __len__(self):
                    return 2**63
            if C():
                pass
            return kwargs.get("secret")
        def not_huge(**kwargs):
            class C:
                def __len__(self):
                    return 2**63
            x = not C()
            return kwargs.get("secret")
        def all_huge(**kwargs):
            class C:
                def __len__(self):
                    return 2**63
            x = all([C()])
            return kwargs.get("secret")
        def meta_bool_huge(**kwargs):
            class M(type):
                def __len__(cls):
                    return 2**63
            class C(metaclass=M):
                pass
            x = bool(C)
            return kwargs.get("secret")
        def meta_len_huge(**kwargs):
            class M(type):
                def __len__(cls):
                    return 2**63
            class C(metaclass=M):
                pass
            x = len(C)
            return kwargs.get("secret")
        def list_sub_len_huge(**kwargs):
            class S(list):
                def __len__(self):
                    return 2**63
            x = len(S())
            return kwargs.get("secret")
        def list_consume_huge(**kwargs):
            class C:
                def __len__(self):
                    return 2**63
                def __iter__(self):
                    yield 1
            x = list(C())
            return kwargs.get("secret")
        def hint_huge(**kwargs):
            class C:
                def __length_hint__(self):
                    return 2**63
                def __iter__(self):
                    yield 1
            x = list(C())
            return kwargs.get("secret")
        def vars_store(**kwargs):
            class C:
                x = 1
            vars(C)["a"] = 1
            return kwargs.get("secret")
        def vars_del(**kwargs):
            class C:
                x = 1
            del vars(C)["x"]
            return kwargs.get("secret")
        def vars_update(**kwargs):
            class C:
                x = 1
            vars(C).update(a=1)
            return kwargs.get("secret")
        def vars_setdefault(**kwargs):
            class C:
                x = 1
            vars(C).setdefault("a", 1)
            return kwargs.get("secret")
        def vars_pop(**kwargs):
            class C:
                x = 1
            vars(C).pop("x")
            return kwargs.get("secret")
        def vars_clear(**kwargs):
            class C:
                x = 1
            vars(C).clear()
            return kwargs.get("secret")
        def vars_meta(**kwargs):
            class M(type):
                pass
            class C(metaclass=M):
                x = 1
            vars(C)["a"] = 1
            return kwargs.get("secret")
        def vars_builtin(**kwargs):
            vars(int)["a"] = 1
            return kwargs.get("secret")
        def vars_type_call(**kwargs):
            vars(type("C", (), {}))["a"] = 1
            return kwargs.get("secret")
        def vars_bound_store(**kwargs):
            class C:
                x = 1
            d = vars(C)
            d["a"] = 1
            return kwargs.get("secret")
        def vars_aug_or(**kwargs):
            class C:
                x = 1
            d = vars(C)
            d |= {"a": 1}
            return kwargs.get("secret")
        for handler in (
                len_huge, bool_huge, if_huge, not_huge,
                all_huge, meta_bool_huge, meta_len_huge,
                list_sub_len_huge, list_consume_huge,
                hint_huge, vars_store, vars_del, vars_update,
                vars_setdefault, vars_pop, vars_clear,
                vars_meta, vars_builtin, vars_type_call,
                vars_bound_store, vars_aug_or):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(
                ("swallowed_unconsumed", "secret"),
                _cats(report), handler.__name__)

    def test_rebreaker18_live_counterparts_still_consume(self):
        def len_max(**kwargs):
            class C:
                def __len__(self):
                    return 2**63 - 1
            x = len(C())
            return kwargs.get("secret")
        def bool_max(**kwargs):
            class C:
                def __len__(self):
                    return 2**63 - 1
            x = bool(C())
            return kwargs.get("secret")
        def bool_override_huge_len(**kwargs):
            class C:
                def __bool__(self):
                    return True
                def __len__(self):
                    return 2**63
            x = bool(C())
            return kwargs.get("secret")
        def vars_get(**kwargs):
            class C:
                x = 1
            x = vars(C).get("x")
            return kwargs.get("secret")
        def vars_getitem(**kwargs):
            class C:
                x = 1
            x = vars(C)["x"]
            return kwargs.get("secret")
        def vars_keys(**kwargs):
            class C:
                x = 1
            x = list(vars(C).keys())
            return kwargs.get("secret")
        def vars_unpack(**kwargs):
            class C:
                x = 1
            x = {**vars(C)}
            return kwargs.get("secret")
        def vars_or_dict(**kwargs):
            class C:
                x = 1
            x = vars(C) | {}
            return kwargs.get("secret")
        def vars_inst_store(**kwargs):
            class C:
                pass
            vars(C())["a"] = 1
            return kwargs.get("secret")
        for handler in (
                len_max, bool_max, bool_override_huge_len,
                vars_get, vars_getitem, vars_keys,
                vars_unpack, vars_or_dict, vars_inst_store):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)


    def test_rebreaker19_dead_reads_do_not_consume(self):
        # Re-Breaker19: __iter__ returning a non-iterator
        # container, next() on a non-iterator, traceback /
        # frame / code readonly assignment via the exception
        # chain, super() proxy missing attribute on builtin /
        # unbound forms, classmethod/staticmethod __func__
        # readonly. Each raises before the read.
        def iter_ret_list(**kwargs):
            class C:
                def __iter__(self):
                    return [1]
            x = list(C())
            return kwargs.get("secret")
        def iter_ret_tuple(**kwargs):
            class C:
                def __iter__(self):
                    return (1,)
            x = list(C())
            return kwargs.get("secret")
        def iter_ret_dict(**kwargs):
            class C:
                def __iter__(self):
                    return {"a": 1}
            x = list(C())
            return kwargs.get("secret")
        def iter_ret_set(**kwargs):
            class C:
                def __iter__(self):
                    return {1}
            x = list(C())
            return kwargs.get("secret")
        def iter_ret_str(**kwargs):
            class C:
                def __iter__(self):
                    return "ab"
            x = list(C())
            return kwargs.get("secret")
        def iter_ret_range(**kwargs):
            class C:
                def __iter__(self):
                    return range(2)
            x = list(C())
            return kwargs.get("secret")
        def iter_ret_bytes(**kwargs):
            class C:
                def __iter__(self):
                    return b"ab"
            x = list(C())
            return kwargs.get("secret")
        def for_iter_ret(**kwargs):
            class C:
                def __iter__(self):
                    return [1]
            for i in C():
                pass
            return kwargs.get("secret")
        def unpack_iter_ret(**kwargs):
            class C:
                def __iter__(self):
                    return [1]
            a, = C()
            return kwargs.get("secret")
        def sum_iter_ret(**kwargs):
            class C:
                def __iter__(self):
                    return [1]
            x = sum(C())
            return kwargs.get("secret")
        def next_list(**kwargs):
            x = next([1])
            return kwargs.get("secret")
        def next_tuple(**kwargs):
            x = next((1,))
            return kwargs.get("secret")
        def next_dict(**kwargs):
            x = next({"a": 1})
            return kwargs.get("secret")
        def next_set(**kwargs):
            x = next({1})
            return kwargs.get("secret")
        def next_str(**kwargs):
            x = next("ab")
            return kwargs.get("secret")
        def next_range(**kwargs):
            x = next(range(2))
            return kwargs.get("secret")
        def next_bytes(**kwargs):
            x = next(b"ab")
            return kwargs.get("secret")
        def next_default(**kwargs):
            x = next([1], 2)
            return kwargs.get("secret")
        def next_iterable(**kwargs):
            class C:
                def __iter__(self):
                    return iter([1])
            x = next(C())
            return kwargs.get("secret")
        def tb_lineno_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                e.__traceback__.tb_lineno = 1
            return kwargs.get("secret")
        def tb_frame_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame = 1
            return kwargs.get("secret")
        def tb_lasti_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_lasti = 1
            return kwargs.get("secret")
        def frame_f_code_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_code = 1
            return kwargs.get("secret")
        def frame_f_globals_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_globals = 1
            return kwargs.get("secret")
        def frame_f_builtins_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_builtins = 1
            return kwargs.get("secret")
        def frame_f_locals_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_locals = 1
            return kwargs.get("secret")
        def frame_f_back_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_back = 1
            return kwargs.get("secret")
        def frame_f_lineno_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_lineno = 1
            return kwargs.get("secret")
        def code_co_filename_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_code.co_filename = 1
            return kwargs.get("secret")
        def code_co_name_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_code.co_name = 1
            return kwargs.get("secret")
        def code_co_consts_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_code.co_consts = 1
            return kwargs.get("secret")
        def super_int_missing(**kwargs):
            x = super(int, 1).missing
            return kwargs.get("secret")
        def super_str_missing(**kwargs):
            x = super(str, "a").missing
            return kwargs.get("secret")
        def super_list_missing(**kwargs):
            x = super(list, []).missing
            return kwargs.get("secret")
        def super_dict_missing(**kwargs):
            x = super(dict, {}).missing
            return kwargs.get("secret")
        def super_getattr_missing(**kwargs):
            x = getattr(super(int, 1), "missing")
            return kwargs.get("secret")
        def super_unbound_missing(**kwargs):
            class C:
                pass
            x = super(C).missing
            return kwargs.get("secret")
        def super_int_bit_length(**kwargs):
            x = super(int, 1).bit_length()
            return kwargs.get("secret")
        def cm_func_store(**kwargs):
            x = classmethod(lambda cls: 1)
            x.__func__ = None
            return kwargs.get("secret")
        def sm_func_store(**kwargs):
            x = staticmethod(lambda: 1)
            x.__func__ = None
            return kwargs.get("secret")
        for handler in (
                iter_ret_list, iter_ret_tuple, iter_ret_dict,
                iter_ret_set, iter_ret_str, iter_ret_range,
                iter_ret_bytes, for_iter_ret, unpack_iter_ret,
                sum_iter_ret, next_list, next_tuple, next_dict,
                next_set, next_str, next_range, next_bytes,
                next_default, next_iterable, tb_lineno_store,
                tb_frame_store, tb_lasti_store,
                frame_f_code_store, frame_f_globals_store,
                frame_f_builtins_store, frame_f_locals_store,
                frame_f_back_store, frame_f_lineno_store,
                code_co_filename_store, code_co_name_store,
                code_co_consts_store, super_int_missing,
                super_str_missing, super_list_missing,
                super_dict_missing, super_getattr_missing,
                super_unbound_missing, super_int_bit_length,
                cm_func_store, sm_func_store):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(
                ("swallowed_unconsumed", "secret"),
                _cats(report), handler.__name__)

    def test_rebreaker19_live_counterparts_still_consume(self):
        def iter_ret_iter(**kwargs):
            class C:
                def __iter__(self):
                    return iter([1])
            x = list(C())
            return kwargs.get("secret")
        def iter_ret_gen(**kwargs):
            class C:
                def __iter__(self):
                    yield 1
            x = list(C())
            return kwargs.get("secret")
        def next_iter(**kwargs):
            x = next(iter([1]))
            return kwargs.get("secret")
        def next_defined_iterator(**kwargs):
            class C:
                def __iter__(self):
                    return self
                def __next__(self):
                    return 1
            x = next(C())
            return kwargs.get("secret")
        def tb_next_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                e.__traceback__.tb_next = None
            return kwargs.get("secret")
        def frame_f_trace_store(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                tb.tb_frame.f_trace = None
            return kwargs.get("secret")
        def tb_read(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                x = e.__traceback__.tb_lineno
            return kwargs.get("secret")
        def frame_read(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                tb = e.__traceback__
                x = tb.tb_frame.f_code.co_name
            return kwargs.get("secret")
        def super_bool_bit_length(**kwargs):
            x = super(bool, True).bit_length()
            return kwargs.get("secret")
        def super_missing_default(**kwargs):
            x = getattr(super(int, 1), "missing", 2)
            return kwargs.get("secret")
        def super_unbound_self(**kwargs):
            x = super(int).__self__
            return kwargs.get("secret")
        def cm_func_read(**kwargs):
            x = classmethod(lambda cls: 1).__func__
            return kwargs.get("secret")
        def sm_func_call(**kwargs):
            x = staticmethod(lambda: 1).__func__()
            return kwargs.get("secret")
        for handler in (
                iter_ret_iter, iter_ret_gen, next_iter,
                next_defined_iterator, tb_next_store,
                frame_f_trace_store, tb_read, frame_read,
                super_bool_bit_length, super_missing_default,
                super_unbound_self, cm_func_read,
                sm_func_call):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)


    def test_rebreaker20_dead_reads_do_not_consume(self):
        # Re-Breaker20: instantiating a folded type object
        # (type(fn)(), type(iter([]))(), type(len)(), dict
        # view / descriptor / generic-alias / union / super
        # type objects), metaclass unary protocol, reversed
        # protocol raising or returning a non-iterable that
        # consumption then rejects, readonly class layout
        # attributes, and calling a function after its
        # __code__ was swapped for a different arity. Each
        # raises before the read.
        def type_lambda(**kwargs):
            x = type(lambda: 1)()
            return kwargs.get("secret")
        def type_method(**kwargs):
            class C:
                def m(self):
                    return 1
            x = type(C().m)()
            return kwargs.get("secret")
        def type_len(**kwargs):
            x = type(len)()
            return kwargs.get("secret")
        def type_append(**kwargs):
            x = type([].append)()
            return kwargs.get("secret")
        def type_iter_list(**kwargs):
            x = type(iter([]))()
            return kwargs.get("secret")
        def type_iter_dictkey(**kwargs):
            x = type(iter({}))()
            return kwargs.get("secret")
        def type_iter_range(**kwargs):
            x = type(iter(range(2)))()
            return kwargs.get("secret")
        def type_iter_str(**kwargs):
            x = type(iter("ab"))()
            return kwargs.get("secret")
        def type_reversed(**kwargs):
            x = type(reversed([1]))()
            return kwargs.get("secret")
        def type_enumerate_bad(**kwargs):
            x = type(enumerate([]))(1)
            return kwargs.get("secret")
        def type_zip_bad(**kwargs):
            x = type(zip([]))(1)
            return kwargs.get("secret")
        def type_map_bad(**kwargs):
            x = type(map(len, []))(1)
            return kwargs.get("secret")
        def type_filter_bad(**kwargs):
            x = type(filter(None, []))(1)
            return kwargs.get("secret")
        def type_code(**kwargs):
            x = type((lambda: 1).__code__)()
            return kwargs.get("secret")
        def type_frame(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                x = type(e.__traceback__.tb_frame)()
            return kwargs.get("secret")
        def type_traceback(**kwargs):
            try:
                raise ValueError
            except ValueError as e:
                x = type(e.__traceback__)()
            return kwargs.get("secret")
        def type_mappingproxy(**kwargs):
            class C:
                pass
            x = type(vars(C))()
            return kwargs.get("secret")
        def type_keys(**kwargs):
            x = type({}.keys())()
            return kwargs.get("secret")
        def type_keys_arg(**kwargs):
            x = type({}.keys())({})
            return kwargs.get("secret")
        def type_wrapper(**kwargs):
            x = type(str.__len__)()
            return kwargs.get("secret")
        def type_method_desc(**kwargs):
            x = type(str.join)()
            return kwargs.get("secret")
        def type_getset(**kwargs):
            x = type(object.__dict__)()
            return kwargs.get("secret")
        def type_classmethod(**kwargs):
            x = type(classmethod(lambda cls: 1))()
            return kwargs.get("secret")
        def type_staticmethod(**kwargs):
            x = type(staticmethod(lambda: 1))()
            return kwargs.get("secret")
        def type_property_excess(**kwargs):
            x = type(property())(1, 2, 3, 4, 5)
            return kwargs.get("secret")
        def type_bound_join(**kwargs):
            x = type("".join)()
            return kwargs.get("secret")
        def type_bound_get(**kwargs):
            x = type({}.get)()
            return kwargs.get("secret")
        def type_bound_len(**kwargs):
            x = type([].__len__)()
            return kwargs.get("secret")
        def type_generic(**kwargs):
            x = type(list[int])()
            return kwargs.get("secret")
        def type_union(**kwargs):
            x = type(int | str)()
            return kwargs.get("secret")
        def type_super_bad(**kwargs):
            x = type(super(int, 1))(1, 2)
            return kwargs.get("secret")
        def class_lambda(**kwargs):
            x = (lambda: 1).__class__()
            return kwargs.get("secret")
        def class_keys(**kwargs):
            x = {}.keys().__class__()
            return kwargs.get("secret")
        def class_vars(**kwargs):
            x = vars(int).__class__()
            return kwargs.get("secret")
        def meta_neg(**kwargs):
            class M(type):
                def __neg__(cls):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = -C
            return kwargs.get("secret")
        def meta_pos(**kwargs):
            class M(type):
                def __pos__(cls):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = +C
            return kwargs.get("secret")
        def meta_invert(**kwargs):
            class M(type):
                def __invert__(cls):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = ~C
            return kwargs.get("secret")
        def meta_abs(**kwargs):
            class M(type):
                def __abs__(cls):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = abs(C)
            return kwargs.get("secret")
        def meta_round(**kwargs):
            class M(type):
                def __round__(cls):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = round(C)
            return kwargs.get("secret")
        def rev_raise(**kwargs):
            class C:
                def __reversed__(self):
                    raise ValueError
            x = reversed(C())
            return kwargs.get("secret")
        def rev_meta_raise(**kwargs):
            class M(type):
                def __reversed__(cls):
                    raise ValueError
            class C(metaclass=M):
                pass
            x = reversed(C)
            return kwargs.get("secret")
        def rev_bad_ret(**kwargs):
            class C:
                def __reversed__(self):
                    return 1
            x = list(reversed(C()))
            return kwargs.get("secret")
        def rev_meta_bad_ret(**kwargs):
            class M(type):
                def __reversed__(cls):
                    return 1
            class C(metaclass=M):
                pass
            x = list(reversed(C))
            return kwargs.get("secret")
        def rev_bound_bad(**kwargs):
            class C:
                def __reversed__(self):
                    return 1
            r = reversed(C())
            x = list(r)
            return kwargs.get("secret")
        def rev_next_bad(**kwargs):
            class C:
                def __reversed__(self):
                    return 1
            x = next(reversed(C()))
            return kwargs.get("secret")
        def rev_unpack_bad(**kwargs):
            class C:
                def __reversed__(self):
                    return 1
            a, = reversed(C())
            return kwargs.get("secret")
        def flags_store(**kwargs):
            class C:
                pass
            C.__flags__ = 1
            return kwargs.get("secret")
        def basicsize_store(**kwargs):
            class C:
                pass
            C.__basicsize__ = 1
            return kwargs.get("secret")
        def itemsize_store(**kwargs):
            class C:
                pass
            C.__itemsize__ = 1
            return kwargs.get("secret")
        def dictoffset_store(**kwargs):
            class C:
                pass
            C.__dictoffset__ = 1
            return kwargs.get("secret")
        def weakrefoffset_store(**kwargs):
            class C:
                pass
            C.__weakrefoffset__ = 1
            return kwargs.get("secret")
        def flags_setattr(**kwargs):
            class C:
                pass
            setattr(C, "__flags__", 1)
            return kwargs.get("secret")
        def flags_delete(**kwargs):
            class C:
                pass
            del C.__flags__
            return kwargs.get("secret")
        def code_swap(**kwargs):
            def f(a):
                return a
            def g():
                return 1
            f.__code__ = g.__code__
            x = f(1)
            return kwargs.get("secret")
        def code_swap_kwonly(**kwargs):
            def f(a):
                return a
            def g(*, b):
                return b
            f.__code__ = g.__code__
            x = f(1)
            return kwargs.get("secret")
        def code_swap_bound(**kwargs):
            def f(a):
                return a
            def g():
                return 1
            h = f
            f.__code__ = g.__code__
            x = h(1)
            return kwargs.get("secret")
        def code_swap_setattr(**kwargs):
            def f(a):
                return a
            def g():
                return 1
            setattr(f, "__code__", g.__code__)
            x = f(1)
            return kwargs.get("secret")
        def code_swap_raise(**kwargs):
            def f():
                return 1
            def g():
                raise ValueError
            f.__code__ = g.__code__
            x = f()
            return kwargs.get("secret")
        def code_replace_swap(**kwargs):
            def f(a):
                return a
            f.__code__ = f.__code__.replace(co_argcount=0)
            x = f(1)
            return kwargs.get("secret")
        def defaults_clear(**kwargs):
            def f(a=1):
                return a
            f.__defaults__ = None
            x = f()
            return kwargs.get("secret")
        def kwdefaults_clear(**kwargs):
            def f(*, b=1):
                return b
            f.__kwdefaults__ = {}
            x = f()
            return kwargs.get("secret")
        for handler in (
                type_lambda, type_method, type_len,
                type_append, type_iter_list,
                type_iter_dictkey, type_iter_range,
                type_iter_str, type_reversed,
                type_enumerate_bad, type_zip_bad,
                type_map_bad, type_filter_bad, type_code,
                type_frame, type_traceback,
                type_mappingproxy, type_keys,
                type_keys_arg, type_wrapper,
                type_method_desc, type_getset,
                type_classmethod, type_staticmethod,
                type_property_excess, type_bound_join,
                type_bound_get, type_bound_len,
                type_generic, type_union, type_super_bad,
                class_lambda, class_keys, class_vars,
                meta_neg, meta_pos, meta_invert, meta_abs,
                meta_round, rev_raise, rev_meta_raise,
                rev_bad_ret, rev_meta_bad_ret,
                rev_bound_bad, rev_next_bad,
                rev_unpack_bad, flags_store,
                basicsize_store, itemsize_store,
                dictoffset_store, weakrefoffset_store,
                flags_setattr, flags_delete, code_swap,
                code_swap_kwonly, code_swap_bound,
                code_swap_setattr, code_swap_raise,
                code_replace_swap, defaults_clear,
                kwdefaults_clear):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(
                ("swallowed_unconsumed", "secret"),
                _cats(report), handler.__name__)

    def test_rebreaker20_live_counterparts_still_consume(self):
        def type_none(**kwargs):
            x = type(None)()
            return kwargs.get("secret")
        def type_enumerate_good(**kwargs):
            x = type(enumerate([]))([1])
            return kwargs.get("secret")
        def type_mappingproxy_good(**kwargs):
            class C:
                pass
            x = type(vars(C))({})
            return kwargs.get("secret")
        def type_classmethod_good(**kwargs):
            x = type(classmethod(lambda cls: 1))(
                lambda cls: 1)
            return kwargs.get("secret")
        def type_property_good(**kwargs):
            x = type(property())(lambda s: 1)
            return kwargs.get("secret")
        def type_super_good(**kwargs):
            x = type(super(int, 1))(int, 1)
            return kwargs.get("secret")
        def generic_alias_call(**kwargs):
            x = list[int]([1])
            return kwargs.get("secret")
        def meta_neg_live(**kwargs):
            class M(type):
                def __neg__(cls):
                    return 1
            class C(metaclass=M):
                pass
            x = -C
            return kwargs.get("secret")
        def meta_abs_live(**kwargs):
            class M(type):
                def __abs__(cls):
                    return 1
            class C(metaclass=M):
                pass
            x = abs(C)
            return kwargs.get("secret")
        def rev_list_live(**kwargs):
            class C:
                def __reversed__(self):
                    return [1]
            x = list(reversed(C()))
            return kwargs.get("secret")
        def rev_iter_live(**kwargs):
            class C:
                def __reversed__(self):
                    return iter([1])
            x = list(reversed(C()))
            return kwargs.get("secret")
        def rev_plain_live(**kwargs):
            x = list(reversed([1, 2]))
            return kwargs.get("secret")
        def layout_loads(**kwargs):
            class C:
                pass
            x = (C.__flags__, C.__basicsize__, C.__mro__,
                 C.__base__, C.__bases__, C.__dict__)
            return kwargs.get("secret")
        def subclasses_live(**kwargs):
            class C:
                pass
            x = C.__subclasses__()
            return kwargs.get("secret")
        def code_swap_live(**kwargs):
            def f(a):
                return a
            def g(a):
                return a
            f.__code__ = g.__code__
            x = f(1)
            return kwargs.get("secret")
        def code_swap_defaults_live(**kwargs):
            def f(a=1):
                return a
            def g():
                return 1
            f.__code__ = g.__code__
            x = f()
            return kwargs.get("secret")
        def code_swap_vararg_live(**kwargs):
            def f(a):
                return a
            def g(*args):
                return 1
            f.__code__ = g.__code__
            x = f(1, 2)
            return kwargs.get("secret")
        def defaults_set_live(**kwargs):
            def f(a):
                return a
            f.__defaults__ = (1,)
            x = f()
            return kwargs.get("secret")
        for handler in (
                type_none, type_enumerate_good,
                type_mappingproxy_good,
                type_classmethod_good, type_property_good,
                type_super_good, generic_alias_call,
                meta_neg_live, meta_abs_live, rev_list_live,
                rev_iter_live, rev_plain_live, layout_loads,
                subclasses_live, code_swap_live,
                code_swap_defaults_live,
                code_swap_vararg_live, defaults_set_live):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker21_dead_reads_do_not_consume(self):
        # Re-Breaker21: a non-empty format spec on a defined
        # object/class (object.__format__ / type.__format__
        # reject it, a builtin base applies its own), huge
        # plain-constant resource bounds (repeat / bytes /
        # lshift past sys.maxsize), direct descriptor-type
        # constructors with a bad shape, slot member
        # descriptor __get__/__set__/__delete__ on an unset
        # slot or wrong-type receiver, a method descriptor
        # bound through __get__ then called with bad args,
        # and unbound container contains/eq/count scanning
        # elements with a raising __eq__. Each raises before
        # the read.
        def dead_fmt_inst(**kwargs):
            class C: pass
            x=format(C(),'x')
            return kwargs.get("secret")
        def dead_fmt_class(**kwargs):
            class C: pass
            x=format(C,'x')
            return kwargs.get("secret")
        def dead_fmt_meta(**kwargs):
            class M(type): pass
            class C(metaclass=M): pass
            x=format(M,'x')
            return kwargs.get("secret")
        def dead_fmt_list_sub(**kwargs):
            class C(list): pass
            x=format(C(),'x')
            return kwargs.get("secret")
        def dead_fmt_str_sub(**kwargs):
            class C(str): pass
            x=format(C(),'x')
            return kwargs.get("secret")
        def dead_fmt_exc_sub(**kwargs):
            class C(Exception): pass
            x=format(C(),'x')
            return kwargs.get("secret")
        def dead_fmt_space(**kwargs):
            class C: pass
            x=format(C(),' 10')
            return kwargs.get("secret")
        def dead_fmt_align(**kwargs):
            class C: pass
            x=format(C(),'>10')
            return kwargs.get("secret")
        def dead_fmt_fill(**kwargs):
            class C: pass
            x=format(C(),'*^10')
            return kwargs.get("secret")
        def dead_repeat_str(**kwargs):
            x='a'*2**63
            return kwargs.get("secret")
        def dead_repeat_list(**kwargs):
            x=[1]*2**63
            return kwargs.get("secret")
        def dead_repeat_tuple(**kwargs):
            x=(1,)*2**63
            return kwargs.get("secret")
        def dead_repeat_bytes(**kwargs):
            x=b'a'*2**63
            return kwargs.get("secret")
        def dead_repeat_bytearray(**kwargs):
            x=bytearray(b'a')*2**63
            return kwargs.get("secret")
        def dead_bytes_huge(**kwargs):
            x=bytes(2**63)
            return kwargs.get("secret")
        def dead_bytearray_huge(**kwargs):
            x=bytearray(2**63)
            return kwargs.get("secret")
        def dead_lshift_huge(**kwargs):
            x=1<<2**63
            return kwargs.get("secret")
        def dead_prop_excess(**kwargs):
            def f(): pass
            x=property(f,f,f,'d',5)
            return kwargs.get("secret")
        def dead_prop_badkw(**kwargs):
            x=property(foo=1)
            return kwargs.get("secret")
        def dead_prop_fn_badkw(**kwargs):
            def f(): pass
            x=property(f,foo=1)
            return kwargs.get("secret")
        def dead_cm_noarg(**kwargs):
            x=classmethod()
            return kwargs.get("secret")
        def dead_sm_noarg(**kwargs):
            x=staticmethod()
            return kwargs.get("secret")
        def dead_cm_excess(**kwargs):
            def f(): pass
            x=classmethod(f,f)
            return kwargs.get("secret")
        def dead_sm_excess(**kwargs):
            def f(): pass
            x=staticmethod(f,f)
            return kwargs.get("secret")
        def dead_cm_badkw(**kwargs):
            def f(): pass
            x=classmethod(f,foo=1)
            return kwargs.get("secret")
        def dead_sm_badkw(**kwargs):
            def f(): pass
            x=staticmethod(f,foo=1)
            return kwargs.get("secret")
        def dead_slot_get_unset(**kwargs):
            class C:
             __slots__=('x',)
            x=C.x.__get__(C())
            return kwargs.get("secret")
        def dead_slot_del_unset(**kwargs):
            class C:
             __slots__=('x',)
            C.x.__delete__(C())
            return kwargs.get("secret")
        def dead_slot_get_wrong(**kwargs):
            class C:
             __slots__=('x',)
            x=C.x.__get__(1)
            return kwargs.get("secret")
        def dead_slot_set_wrong(**kwargs):
            class C:
             __slots__=('x',)
            C.x.__set__(1,2)
            return kwargs.get("secret")
        def dead_slot_del_bound(**kwargs):
            class C:
             __slots__=('x',)
            d=C.x.__delete__
            d(C())
            return kwargs.get("secret")
        def dead_join_get_bad(**kwargs):
            x=str.join.__get__('a')()
            return kwargs.get("secret")
        def dead_split_get_bad(**kwargs):
            x=str.split.__get__('a b')(1)
            return kwargs.get("secret")
        def dead_list_contains_unbound(**kwargs):
            class C:
             def __eq__(self,o): raise ValueError
            x=list.__contains__([C()],1)
            return kwargs.get("secret")
        def dead_tuple_contains_unbound(**kwargs):
            class C:
             def __eq__(self,o): raise ValueError
            x=tuple.__contains__((C(),),1)
            return kwargs.get("secret")
        def dead_list_eq_unbound(**kwargs):
            class C:
             def __eq__(self,o): raise ValueError
            x=list.__eq__([C()],[1])
            return kwargs.get("secret")
        def dead_tuple_eq_unbound(**kwargs):
            class C:
             def __eq__(self,o): raise ValueError
            x=tuple.__eq__((C(),),(1,))
            return kwargs.get("secret")
        def dead_list_count_unbound(**kwargs):
            class C:
             def __eq__(self,o): raise ValueError
            x=list.count([C()],1)
            return kwargs.get("secret")
        def dead_tuple_count_unbound(**kwargs):
            class C:
             def __eq__(self,o): raise ValueError
            x=tuple.count((C(),),1)
            return kwargs.get("secret")
        def dead_set_contains_unbound(**kwargs):
            class C:
             def __hash__(self): return hash(1)
             def __eq__(self,o): raise ValueError
            x=set.__contains__({C()},1)
            return kwargs.get("secret")
        for handler in (
                dead_fmt_inst, dead_fmt_class, dead_fmt_meta,
                dead_fmt_list_sub, dead_fmt_str_sub, dead_fmt_exc_sub,
                dead_fmt_space, dead_fmt_align, dead_fmt_fill,
                dead_repeat_str, dead_repeat_list, dead_repeat_tuple,
                dead_repeat_bytes, dead_repeat_bytearray, dead_bytes_huge,
                dead_bytearray_huge, dead_lshift_huge, dead_prop_excess,
                dead_prop_badkw, dead_prop_fn_badkw, dead_cm_noarg,
                dead_sm_noarg, dead_cm_excess, dead_sm_excess,
                dead_cm_badkw, dead_sm_badkw, dead_slot_get_unset,
                dead_slot_del_unset, dead_slot_get_wrong, dead_slot_set_wrong,
                dead_slot_del_bound, dead_join_get_bad, dead_split_get_bad,
                dead_list_contains_unbound, dead_tuple_contains_unbound, dead_list_eq_unbound,
                dead_tuple_eq_unbound, dead_list_count_unbound, dead_tuple_count_unbound,
                dead_set_contains_unbound,
                ):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(
                ("swallowed_unconsumed", "secret"),
                _cats(report), handler.__name__)

    def test_rebreaker21_live_counterparts_still_consume(self):
        def live_fmt_empty(**kwargs):
            class C: pass
            x=format(C(),'')
            return kwargs.get("secret")
        def live_fmt_defined(**kwargs):
            class C:
             def __format__(self,s): return 'ok'
            x=format(C(),'x')
            return kwargs.get("secret")
        def live_fmt_int_sub(**kwargs):
            class C(int): pass
            x=format(C(3),'x')
            return kwargs.get("secret")
        def live_repeat_small(**kwargs):
            x='a'*3
            return kwargs.get("secret")
        def live_repeat_neg(**kwargs):
            x='a'*-1
            return kwargs.get("secret")
        def live_bytes_small(**kwargs):
            x=bytes(3)
            return kwargs.get("secret")
        def live_lshift_small(**kwargs):
            x=1<<10
            return kwargs.get("secret")
        def live_pow_mod(**kwargs):
            x=pow(2,2**63,7)
            return kwargs.get("secret")
        def live_prop_good(**kwargs):
            def f(): pass
            x=property(f)
            return kwargs.get("secret")
        def live_cm_good(**kwargs):
            def f(): pass
            x=classmethod(f)
            return kwargs.get("secret")
        def live_slot_owner_get(**kwargs):
            class C:
             __slots__=('x',)
            x=C.x.__get__(None,C)
            return kwargs.get("secret")
        def live_slot_set_get(**kwargs):
            class C:
             __slots__=('x',)
            c=C()
            C.x.__set__(c,1)
            x=C.x.__get__(c)
            return kwargs.get("secret")
        def live_join_get_good(**kwargs):
            x=str.join.__get__('a')(['b'])
            return kwargs.get("secret")
        def live_list_contains_live(**kwargs):
            x=list.__contains__([1],1)
            return kwargs.get("secret")
        for handler in (
                live_fmt_empty, live_fmt_defined, live_fmt_int_sub,
                live_repeat_small, live_repeat_neg, live_bytes_small,
                live_lshift_small, live_pow_mod, live_prop_good,
                live_cm_good, live_slot_owner_get, live_slot_set_get,
                live_join_get_good, live_list_contains_live,
                ):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker22_dead_reads_do_not_consume(self):
        # Re-Breaker22: ordering dunder returning
        # NotImplemented on both sides (object's slot is
        # also NI; a real builtin base slot handles it),
        # census-clean nontermination (sentinel callable
        # never yielding the sentinel, stateless __next__
        # returning a value forever), getset/member
        # descriptor __get__/__set__/__delete__ direct,
        # dict-view .mapping mappingproxy mutation, and
        # iterator __setstate__ past the end / absent.
        # Each raises or never returns before the read.
        def dead_ord_lt(**kwargs):
            class C:
             def __lt__(s,o): return NotImplemented
            x=C()<C()
            return kwargs.get("secret")
        def dead_ord_gt(**kwargs):
            class C:
             def __gt__(s,o): return NotImplemented
            x=C()>C()
            return kwargs.get("secret")
        def dead_ord_le(**kwargs):
            class C:
             def __le__(s,o): return NotImplemented
            x=C()<=C()
            return kwargs.get("secret")
        def dead_ord_ge(**kwargs):
            class C:
             def __ge__(s,o): return NotImplemented
            x=C()>=C()
            return kwargs.get("secret")
        def dead_ord_bound(**kwargs):
            class C:
             def __lt__(s,o): return NotImplemented
            a=C();b=C();x=a<b
            return kwargs.get("secret")
        def dead_ord_inh(**kwargs):
            class C:
             def __lt__(s,o): return NotImplemented
            class D(C): pass
            x=D()<D()
            return kwargs.get("secret")
        def dead_ord_mix(**kwargs):
            class C:
             def __lt__(s,o): return NotImplemented
            class D(C): pass
            x=C()<D()
            return kwargs.get("secret")
        def dead_ord_meta(**kwargs):
            class M(type):
             def __lt__(s,o): return NotImplemented
            class C(metaclass=M): pass
            class D(metaclass=M): pass
            x=C<D
            return kwargs.get("secret")
        def dead_ord_meta_self(**kwargs):
            class M(type):
             def __lt__(s,o): return NotImplemented
            class C(metaclass=M): pass
            x=C<C
            return kwargs.get("secret")
        def dead_ord_chain(**kwargs):
            class C:
             def __lt__(s,o): return NotImplemented
            x=C()<C()<C()
            return kwargs.get("secret")
        def dead_ord_if(**kwargs):
            class C:
             def __lt__(s,o): return NotImplemented
            if C()<C(): pass
            return kwargs.get("secret")
        def dead_nonterm_sentinel(**kwargs):
            for v in iter(lambda: 1,2): pass
            return kwargs.get("secret")
        def dead_nonterm_next_ni(**kwargs):
            class C:
             def __iter__(s): return s
             def __next__(s): return NotImplemented
            x=list(C())
            return kwargs.get("secret")
        def dead_getset_get(**kwargs):
            x=int.real.__get__('a')
            return kwargs.get("secret")
        def dead_getset_set(**kwargs):
            x=int.real.__set__(1,2)
            return kwargs.get("secret")
        def dead_getset_del(**kwargs):
            x=int.real.__delete__(1)
            return kwargs.get("secret")
        def dead_getset_arity(**kwargs):
            x=int.real.__get__()
            return kwargs.get("secret")
        def dead_getset_bound(**kwargs):
            d=int.real;x=d.__get__('a')
            return kwargs.get("secret")
        def dead_getset_float(**kwargs):
            x=float.real.__get__('a')
            return kwargs.get("secret")
        def dead_getset_complex_set(**kwargs):
            x=complex.imag.__set__(1j,2)
            return kwargs.get("secret")
        def dead_getset_exc(**kwargs):
            x=BaseException.args.__get__(1)
            return kwargs.get("secret")
        def dead_mapping_keys(**kwargs):
            {'a':1}.keys().mapping['b']=2
            return kwargs.get("secret")
        def dead_mapping_items(**kwargs):
            {'a':1}.items().mapping['b']=2
            return kwargs.get("secret")
        def dead_mapping_values(**kwargs):
            {'a':1}.values().mapping['b']=2
            return kwargs.get("secret")
        def dead_mapping_del(**kwargs):
            del {'a':1}.keys().mapping['a']
            return kwargs.get("secret")
        def dead_mapping_bound(**kwargs):
            m={'a':1}.keys().mapping;m['b']=2
            return kwargs.get("secret")
        def dead_setstate_list(**kwargs):
            it=iter([1]);it.__setstate__(5);x=next(it)
            return kwargs.get("secret")
        def dead_setstate_tuple(**kwargs):
            it=iter((1,));it.__setstate__(5);x=next(it)
            return kwargs.get("secret")
        def dead_setstate_str(**kwargs):
            it=iter('a');it.__setstate__(5);x=next(it)
            return kwargs.get("secret")
        def dead_setstate_range(**kwargs):
            it=iter(range(1));it.__setstate__(5);x=next(it)
            return kwargs.get("secret")
        def dead_setstate_dict(**kwargs):
            it=iter({'a':1});it.__setstate__(5)
            return kwargs.get("secret")
        for handler in (dead_ord_lt, dead_ord_gt, dead_ord_le, dead_ord_ge, dead_ord_bound, dead_ord_inh, dead_ord_mix, dead_ord_meta, dead_ord_meta_self, dead_ord_chain, dead_ord_if, dead_nonterm_sentinel, dead_nonterm_next_ni, dead_getset_get, dead_getset_set, dead_getset_del, dead_getset_arity, dead_getset_bound, dead_getset_float, dead_getset_complex_set, dead_getset_exc, dead_mapping_keys, dead_mapping_items, dead_mapping_values, dead_mapping_del, dead_mapping_bound, dead_setstate_list, dead_setstate_tuple, dead_setstate_str, dead_setstate_range, dead_setstate_dict):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(
                ("swallowed_unconsumed", "secret"),
                _cats(report), handler.__name__)
        # Stateful defined protocol: succeeds once, raises
        # on second use. Dynamic, so unknown, never clean.
        def dead_state_bool(**kwargs):
            class C:
             def __init__(s): s.n=0
             def __bool__(s):
              s.n+=1
              if s.n>1: raise ValueError
              return True
            c=C();x=bool(c);y=bool(c)
            return kwargs.get("secret")
        def dead_state_len(**kwargs):
            class C:
             def __init__(s): s.n=0
             def __len__(s):
              s.n+=1
              if s.n>1: raise ValueError
              return 1
            c=C();x=len(c);y=len(c)
            return kwargs.get("secret")
        def dead_state_hash(**kwargs):
            class C:
             def __init__(s): s.n=0
             def __hash__(s):
              s.n+=1
              if s.n>1: raise ValueError
              return 1
            c=C();x=hash(c);y=hash(c)
            return kwargs.get("secret")
        def dead_state_str(**kwargs):
            class C:
             def __init__(s): s.n=0
             def __str__(s):
              s.n+=1
              if s.n>1: raise ValueError
              return 'x'
            c=C();x=str(c);y=str(c)
            return kwargs.get("secret")
        def dead_state_eq(**kwargs):
            class C:
             def __init__(s): s.n=0
             def __eq__(s,o):
              s.n+=1
              if s.n>1: raise ValueError
              return True
            c=C();x=c==1;y=c==1
            return kwargs.get("secret")
        def dead_state_iter(**kwargs):
            class C:
             def __init__(s): s.n=0
             def __iter__(s):
              s.n+=1
              if s.n>1: raise ValueError
              return iter([1])
            c=C();x=list(c);y=list(c)
            return kwargs.get("secret")
        def dead_state_getitem(**kwargs):
            class C:
             def __init__(s): s.n=0
             def __getitem__(s,k):
              s.n+=1
              if s.n>1: raise ValueError
              return 1
            c=C();x=c[0];y=c[0]
            return kwargs.get("secret")
        def dead_state_prop(**kwargs):
            class C:
             def __init__(s): s.n=0
             @property
             def p(s):
              s.n+=1
              if s.n>1: raise ValueError
              return 1
            c=C();x=c.p;y=c.p
            return kwargs.get("secret")
        def dead_state_desc(**kwargs):
            class D:
             def __init__(s): s.n=0
             def __get__(s,o,t=None):
              s.n+=1
              if s.n>1: raise ValueError
              return 1
            class C:
             p=D()
            c=C();x=c.p;y=c.p
            return kwargs.get("secret")
        for handler in (dead_state_bool, dead_state_len, dead_state_hash, dead_state_str, dead_state_eq, dead_state_iter, dead_state_getitem, dead_state_prop, dead_state_desc):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertNotEqual(report.status, "clean",
                                handler.__name__)

    def test_rebreaker22_live_counterparts_still_consume(self):
        def live_ord_eq_ni(**kwargs):
            class C:
             def __eq__(s,o): return NotImplemented
            x=C()==C()
            return kwargs.get("secret")
        def live_ord_reflected(**kwargs):
            class C:
             def __lt__(s,o): return NotImplemented
            class D(C):
             def __gt__(s,o): return True
            x=C()<D()
            return kwargs.get("secret")
        def live_ord_int_sub(**kwargs):
            class C(int):
             def __lt__(s,o): return NotImplemented
            x=C(1)<C(2)
            return kwargs.get("secret")
        def live_sentinel_equal(**kwargs):
            for v in iter(lambda: 2,2): pass
            return kwargs.get("secret")
        def live_next_stop(**kwargs):
            class C:
             def __iter__(s): return s
             def __next__(s): raise StopIteration
            x=list(C())
            return kwargs.get("secret")
        def live_state_bool_stateless(**kwargs):
            class C:
             def __bool__(s): return True
            c=C();x=bool(c);y=bool(c)
            return kwargs.get("secret")
        def live_state_len_stateless(**kwargs):
            class C:
             def __len__(s): return 1
            c=C();x=len(c);y=len(c)
            return kwargs.get("secret")
        def live_getset_good(**kwargs):
            x=int.real.__get__(1)
            return kwargs.get("secret")
        def live_getset_owner(**kwargs):
            x=int.real.__get__(None,int)
            return kwargs.get("secret")
        def live_mapping_read(**kwargs):
            x={'a':1}.keys().mapping['a']
            return kwargs.get("secret")
        def live_setstate_in_range(**kwargs):
            it=iter([1,2]);it.__setstate__(1);x=next(it)
            return kwargs.get("secret")
        def live_setstate_negative(**kwargs):
            it=iter([1]);it.__setstate__(-1);x=next(it)
            return kwargs.get("secret")
        def live_nonterm_any_decides(**kwargs):
            x=any(iter(lambda: 1,2))
            return kwargs.get("secret")
        def live_nonterm_for_break(**kwargs):
            for v in iter(lambda: 1,2): break
            return kwargs.get("secret")
        for handler in (live_ord_eq_ni, live_ord_reflected, live_ord_int_sub, live_sentinel_equal, live_next_stop, live_state_bool_stateless, live_state_len_stateless, live_getset_good, live_getset_owner, live_mapping_read, live_setstate_in_range, live_setstate_negative, live_nonterm_any_decides, live_nonterm_for_break):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker23_dead_reads_do_not_consume(self):
        # Re-Breaker23: metaclass data-descriptor precedence,
        # reversed sequence protocol, divmod/pow builtin
        # NotImplemented, subscript augassign fallback, and
        # iteration beyond the first element. Every handler
        # raises before the secret read.
        def dead_metaclass_data_desc_vs_class_attr(**kwargs):
            class D:
             def __get__(s,o,t=None): raise ValueError
             def __set__(s,o,v): raise ValueError
            class M(type):
             x=D()
            class C(metaclass=M):
             x=1
            y=C.x
            return kwargs.get("secret")
        def dead_meta_data_desc_bound(**kwargs):
            class D:
             def __get__(s,o,t=None): raise ValueError
             def __set__(s,o,v): raise ValueError
            class M(type): x=D()
            class C(metaclass=M): x=1
            c=C; y=c.x
            return kwargs.get("secret")
        def dead_meta_data_desc_subclass(**kwargs):
            class D:
             def __get__(s,o,t=None): raise ValueError
             def __set__(s,o,v): raise ValueError
            class M(type): x=D()
            class C(metaclass=M): x=1
            class E(C): x=2
            y=E.x
            return kwargs.get("secret")
        def dead_meta_property_vs_class_attr(**kwargs):
            class M(type):
             @property
             def x(s): raise ValueError
            class C(metaclass=M): x=1
            y=C.x
            return kwargs.get("secret")
        def dead_reversed_seq_len_bad(**kwargs):
            class C:
             def __len__(s): return 'a'
             def __getitem__(s,i): return i
            x=list(reversed(C()))
            return kwargs.get("secret")
        def dead_reversed_seq_getitem_raise(**kwargs):
            class C:
             def __len__(s): return 2
             def __getitem__(s,i): raise ValueError
            x=list(reversed(C()))
            return kwargs.get("secret")
        def dead_rev_seq_len_float(**kwargs):
            class C:
             def __len__(s): return 1.5
             def __getitem__(s,i): return i
            x=list(reversed(C()))
            return kwargs.get("secret")
        def dead_rev_seq_len_negative(**kwargs):
            class C:
             def __len__(s): return -1
             def __getitem__(s,i): return i
            x=list(reversed(C()))
            return kwargs.get("secret")
        def dead_rev_seq_len_raise(**kwargs):
            class C:
             def __len__(s): raise ValueError
             def __getitem__(s,i): return i
            x=list(reversed(C()))
            return kwargs.get("secret")
        def dead_rev_seq_len_huge(**kwargs):
            class C:
             def __len__(s): return 2**63
             def __getitem__(s,i): return i
            x=next(reversed(C()))
            return kwargs.get("secret")
        def dead_rev_seq_next_single(**kwargs):
            class C:
             def __len__(s): return 2
             def __getitem__(s,i): raise ValueError
            x=next(reversed(C()))
            return kwargs.get("secret")
        def dead_rev_seq_for(**kwargs):
            class C:
             def __len__(s): return 2
             def __getitem__(s,i): raise ValueError
            for v in reversed(C()): pass
            return kwargs.get("secret")
        def dead_rev_seq_bound(**kwargs):
            class C:
             def __len__(s): return 'a'
             def __getitem__(s,i): return i
            c=C(); x=list(reversed(c))
            return kwargs.get("secret")
        def dead_divmod_ni_both(**kwargs):
            class C:
             def __divmod__(s,o): return NotImplemented
             def __rdivmod__(s,o): return NotImplemented
            x=divmod(C(),C())
            return kwargs.get("secret")
        def dead_divmod_ni_vs_int(**kwargs):
            class C:
             def __divmod__(s,o): return NotImplemented
            x=divmod(C(),1)
            return kwargs.get("secret")
        def dead_divmod_rni_vs_int(**kwargs):
            class C:
             def __rdivmod__(s,o): return NotImplemented
            x=divmod(1,C())
            return kwargs.get("secret")
        def dead_divmod_bound(**kwargs):
            class C:
             def __divmod__(s,o): return NotImplemented
             def __rdivmod__(s,o): return NotImplemented
            a=C();b=C();x=divmod(a,b)
            return kwargs.get("secret")
        def dead_pow_builtin_ni_both(**kwargs):
            class C:
             def __pow__(s,o,m=None): return NotImplemented
             def __rpow__(s,o): return NotImplemented
            x=pow(C(),C())
            return kwargs.get("secret")
        def dead_pow_builtin_vs_int_ni(**kwargs):
            class C:
             def __pow__(s,o,m=None): return NotImplemented
            x=pow(C(),2)
            return kwargs.get("secret")
        def dead_pow_builtin_rni(**kwargs):
            class C:
             def __rpow__(s,o): return NotImplemented
            x=pow(2,C())
            return kwargs.get("secret")
        def dead_pow_builtin_ternary_ni(**kwargs):
            class C:
             def __pow__(s,o,m=None): return NotImplemented
            x=pow(C(),2,3)
            return kwargs.get("secret")
        def dead_aug_subscript_iadd_ni(**kwargs):
            class C:
             def __iadd__(s,o): return NotImplemented
             def __add__(s,o): return NotImplemented
            d={'a':C()}; d['a']+=1
            return kwargs.get("secret")
        def dead_aug_subscript_isub_ni(**kwargs):
            class C:
             def __isub__(s,o): return NotImplemented
             def __sub__(s,o): return NotImplemented
            d={'a':C()}; d['a']-=1
            return kwargs.get("secret")
        def dead_aug_list_subscript_iadd_ni(**kwargs):
            class C:
             def __iadd__(s,o): return NotImplemented
             def __add__(s,o): return NotImplemented
            l=[C()]; l[0]+=1
            return kwargs.get("secret")
        def dead_aug_subscript_imul_ni(**kwargs):
            class C:
             def __imul__(s,o): return NotImplemented
             def __mul__(s,o): return NotImplemented
            d={'a':C()}; d['a']*=2
            return kwargs.get("secret")
        def dead_aug_subscript_imatmul_ni(**kwargs):
            class C:
             def __imatmul__(s,o): return NotImplemented
             def __matmul__(s,o): return NotImplemented
            d={'a':C()}; d['a']@=1
            return kwargs.get("secret")
        def dead_aug_subscript_ipow_ni(**kwargs):
            class C:
             def __ipow__(s,o): return NotImplemented
             def __pow__(s,o,m=None): return NotImplemented
            d={'a':C()}; d['a']**=2
            return kwargs.get("secret")
        def dead_map_defined_second_raise(**kwargs):
            class C:
             def __iter__(s): return iter([1,2])
            def f(v):
             if v==2: raise ValueError
             return v
            x=list(map(f,C()))
            return kwargs.get("secret")
        def dead_map_lambda_second_raise(**kwargs):
            x=list(map(lambda v: 1/0 if v==2 else v,[1,2]))
            return kwargs.get("secret")
        def dead_filter_lambda_second_raise(**kwargs):
            x=list(filter(lambda v: 1/0 if v==2 else True,[1,2]))
            return kwargs.get("secret")
        def dead_genexp_second_raise(**kwargs):
            x=list(1/0 if v==2 else v for v in [1,2])
            return kwargs.get("secret")
        def dead_listcomp_second_raise(**kwargs):
            x=[1/0 if v==2 else v for v in [1,2]]
            return kwargs.get("secret")
        def dead_map_defined_callable_second(**kwargs):
            class F:
             def __call__(s,v):
              if v==2: raise ValueError
              return v
            x=list(map(F(),[1,2]))
            return kwargs.get("secret")
        def dead_map_two_iters_second(**kwargs):
            def f(a,b):
             if b==2: raise ValueError
             return a
            x=list(map(f,[1,1],[1,2]))
            return kwargs.get("secret")
        def dead_join_genexp_second(**kwargs):
            x=','.join('a' if v==1 else 1/0 for v in [1,2])
            return kwargs.get("secret")
        def dead_sum_genexp_second(**kwargs):
            x=sum(v if v==1 else 1/0 for v in [1,2])
            return kwargs.get("secret")
        def dead_any_genexp_second(**kwargs):
            x=any(v==1 and False or (1/0 if v==2 else False) for v in [1,2])
            return kwargs.get("secret")
        def dead_for_second_raise(**kwargs):
            for v in [1,2]:
             if v==2: raise ValueError
            return kwargs.get("secret")
        def dead_while_counter_raise(**kwargs):
            i=0
            while i<2:
             i+=1
             if i==2: raise ValueError
            return kwargs.get("secret")
        def dead_listcomp_cond_second(**kwargs):
            x=[v for v in [1,2] if v==1 or 1/0]
            return kwargs.get("secret")
        def dead_listcomp_if_stmt_like(**kwargs):
            x=[v for v in [1,2] if v<2]
            y=x[1]
            return kwargs.get("secret")
        def dead_dictcomp_second_raise(**kwargs):
            x={v:(1/0 if v==2 else v) for v in [1,2]}
            return kwargs.get("secret")
        def dead_setcomp_second_raise(**kwargs):
            x={1/0 if v==2 else v for v in [1,2]}
            return kwargs.get("secret")
        def dead_genexp_list_second(**kwargs):
            x=list(v if v==1 else 1/0 for v in [1,2])
            return kwargs.get("secret")
        def dead_map_second_value_only(**kwargs):
            x=list(map(lambda v: 1/0 if v==2 else v,[2]))
            return kwargs.get("secret")
        def dead_comp_nested_second(**kwargs):
            x=[w for v in [1,2] for w in [v,2] if w==2 and v==2 and 1/0]
            return kwargs.get("secret")
        def dead_comp_two_for_second(**kwargs):
            x=[1/0 if w==2 else w for v in [1] for w in [1,2]]
            return kwargs.get("secret")
        def dead_for_tuple_unpack_second(**kwargs):
            for a,b in [(1,2),(3,)]:
             pass
            return kwargs.get("secret")
        for handler in (dead_metaclass_data_desc_vs_class_attr, dead_meta_data_desc_bound, dead_meta_data_desc_subclass, dead_meta_property_vs_class_attr, dead_reversed_seq_len_bad, dead_reversed_seq_getitem_raise, dead_rev_seq_len_float, dead_rev_seq_len_negative, dead_rev_seq_len_raise, dead_rev_seq_len_huge, dead_rev_seq_next_single, dead_rev_seq_for, dead_rev_seq_bound, dead_divmod_ni_both, dead_divmod_ni_vs_int, dead_divmod_rni_vs_int, dead_divmod_bound, dead_pow_builtin_ni_both, dead_pow_builtin_vs_int_ni, dead_pow_builtin_rni, dead_pow_builtin_ternary_ni, dead_aug_subscript_iadd_ni, dead_aug_subscript_isub_ni, dead_aug_list_subscript_iadd_ni, dead_aug_subscript_imul_ni, dead_aug_subscript_imatmul_ni, dead_aug_subscript_ipow_ni, dead_map_defined_second_raise, dead_map_lambda_second_raise, dead_filter_lambda_second_raise, dead_genexp_second_raise, dead_listcomp_second_raise, dead_map_defined_callable_second, dead_map_two_iters_second, dead_join_genexp_second, dead_sum_genexp_second, dead_any_genexp_second, dead_for_second_raise, dead_while_counter_raise, dead_listcomp_cond_second, dead_listcomp_if_stmt_like, dead_dictcomp_second_raise, dead_setcomp_second_raise, dead_genexp_list_second, dead_map_second_value_only, dead_comp_nested_second, dead_comp_two_for_second, dead_for_tuple_unpack_second):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)

    def test_rebreaker23_live_counterparts_still_consume(self):
        def live_meta_nondata_live(**kwargs):
            class D:
             def __get__(s,o,t=None): raise ValueError
            class M(type):
             x=D()
            class C(metaclass=M):
             x=1
            y=C.x
            return kwargs.get("secret")
        def live_meta_desc_instance_live(**kwargs):
            class D:
             def __get__(s,o,t=None): raise ValueError
             def __set__(s,o,v): pass
            class M(type):
             x=D()
            class C(metaclass=M):
             x=1
            y=C().x
            return kwargs.get("secret")
        def live_rev_seq_live(**kwargs):
            class C:
             def __len__(s): return 2
             def __getitem__(s,i):
              if i<2: return i
              raise IndexError
            x=list(reversed(C()))
            return kwargs.get("secret")
        def live_divmod_live_defined(**kwargs):
            class C:
             def __divmod__(s,o): return (1,2)
            x=divmod(C(),1)
            return kwargs.get("secret")
        def live_aug_dict_live(**kwargs):
            class C:
             def __iadd__(s,o): return 5
            d={'a':C()}
            d['a']+=1
            return kwargs.get("secret")
        def live_for_break_live(**kwargs):
            for v in [1,2]:
             if v==1: break
             if v==2: raise ValueError
            return kwargs.get("secret")
        def live_while_break_live(**kwargs):
            i=0
            while i<3:
             i+=1
             if i==1: break
             if i==2: raise ValueError
            return kwargs.get("secret")
        def live_any_map_short_live(**kwargs):
            x=any(map(lambda v: True if v==1 else 1/0,[1,2]))
            return kwargs.get("secret")
        def live_rev_len_zero_getitem_raise_live(**kwargs):
            class C:
             def __len__(s): return 0
             def __getitem__(s,i): raise ValueError
            x=list(reversed(C()))
            return kwargs.get("secret")
        def live_rev_len_bool_live(**kwargs):
            class C:
             def __len__(s): return True
             def __getitem__(s,i): return i
            x=list(reversed(C()))
            return kwargs.get("secret")
        def live_rev_meta_seq_live(**kwargs):
            class M(type):
             def __len__(s): return 2
             def __getitem__(s,i): return i
            class C(metaclass=M): pass
            x=list(reversed(C))
            return kwargs.get("secret")
        def live_divmod_value_live(**kwargs):
            class C:
             def __divmod__(s,o): return NotImplemented if o==1 else (1,0)
            x=divmod(C(),2)
            return kwargs.get("secret")
        def live_pow_int_sub_ternary_live(**kwargs):
            class C(int): pass
            x=pow(2,C(3),5)
            return kwargs.get("secret")
        def live_divmod_int_sub_live(**kwargs):
            class C(int): pass
            x=divmod(7,C(2))
            return kwargs.get("secret")
        def live_bound_map_mutated_live(**kwargs):
            lst=[1,2]
            r=map(lambda v: 1/0 if v==2 else v,lst)
            lst.pop()
            x=list(r)
            return kwargs.get("secret")
        def live_closure_rebind_live(**kwargs):
            y=2
            f=lambda v: 1/0 if v==y else v
            y=3
            x=list(map(f,[2]))
            return kwargs.get("secret")
        def live_method_outer_rebind_live(**kwargs):
            class B:
             def __bool__(s): raise ValueError
            class C:
             def __eq__(s,o): return B()
            B=object
            if C()==C(): pass
            return kwargs.get("secret")
        def live_list_then_list_map_live(**kwargs):
            r=map(lambda v: v,[1,2])
            a=list(r)
            x=list(r)
            return kwargs.get("secret")
        for handler in (live_meta_nondata_live, live_meta_desc_instance_live, live_rev_seq_live, live_divmod_live_defined, live_aug_dict_live, live_for_break_live, live_while_break_live, live_any_map_short_live, live_rev_len_zero_getitem_raise_live, live_rev_len_bool_live, live_rev_meta_seq_live, live_divmod_value_live, live_pow_int_sub_ternary_live, live_divmod_int_sub_live, live_bound_map_mutated_live, live_closure_rebind_live, live_method_outer_rebind_live, live_list_then_list_map_live):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)

    def test_rebreaker24_dead_reads_do_not_consume(self):
        def dead_d1(**kwargs):
            a,*b=[1,2,3]
            x=1/0 if b[1]==3 else 1
            return kwargs.get("secret")
        def dead_d1b(**kwargs):
            *a,b=[1,2,3]
            x=1/0 if len(a)==2 else 1
            return kwargs.get("secret")
        def dead_d1c(**kwargs):
            a,*b,c='abcd'
            x=1/0 if b==['b','c'] else 1
            return kwargs.get("secret")
        def dead_d1d(**kwargs):
            (a,*b),c=([1,2],3)
            x=1/0 if b[0]==2 else 1
            return kwargs.get("secret")
        def dead_d1e(**kwargs):
            a,*b=range(3)
            for v in b:
                if v==2: raise ValueError
            return kwargs.get("secret")
        def dead_d2(**kwargs):
            i=0
            while (i:=i+1)<3:
                if i==2: raise ValueError
            return kwargs.get("secret")
        def dead_d2b(**kwargs):
            x=[y for v in [1,2] if (y:=v) and (v<2 or 1/0)]
            return kwargs.get("secret")
        def dead_d2c(**kwargs):
            x=[(y:=v) if v<2 else 1/0 for v in [1,2]]
            return kwargs.get("secret")
        def dead_d2d(**kwargs):
            x={v:(y:=v) if v<2 else 1/0 for v in [1,2]}
            return kwargs.get("secret")
        def dead_d2e(**kwargs):
            x=list((y:=v) if v<2 else 1/0 for v in [1,2])
            return kwargs.get("secret")
        def dead_d3(**kwargs):
            class D:
                def __set_name__(s,o,n):
                    if n=='x': raise ValueError
            class C:
                x=D()
            return kwargs.get("secret")
        def dead_d3b(**kwargs):
            class D:
                def __set_name__(s,o,n):
                    if o.__name__=='C': raise ValueError
            class C:
                x=D()
            return kwargs.get("secret")
        def dead_d3c(**kwargs):
            class C:
                def __init_subclass__(cls, **kw):
                    if cls.__name__=='E': raise ValueError
            class E(C): pass
            return kwargs.get("secret")
        def dead_d3d(**kwargs):
            class C:
                def __init_subclass__(cls, flag=0):
                    if flag==2: raise ValueError
            class E(C, flag=2): pass
            return kwargs.get("secret")
        def dead_d3e(**kwargs):
            class C:
                def __init_subclass__(cls):
                    if len(cls.__bases__)==1: raise ValueError
            class E(C): pass
            return kwargs.get("secret")
        def dead_d4(**kwargs):
            class C:
                def __init__(s,v):
                    if v==2: raise ValueError
            c=C(2)
            return kwargs.get("secret")
        def dead_d4b(**kwargs):
            class C:
                @classmethod
                def m(cls,v):
                    if v==2: raise ValueError
            C.m(2)
            return kwargs.get("secret")
        def dead_d4c(**kwargs):
            class C:
                def __init__(s): s.v=2
                @property
                def x(s):
                    if s.v==2: raise ValueError
                    return 1
            y=C().x
            return kwargs.get("secret")
        def dead_d4d(**kwargs):
            class C:
                def __getattr__(s,n):
                    if n=='x': raise ValueError
                    return 1
            y=C().x
            return kwargs.get("secret")
        def dead_d4e(**kwargs):
            class C:
                def __getitem__(s,k):
                    if k=='a': raise ValueError
                    return 1
            y=C()['a']
            return kwargs.get("secret")
        def dead_d4f(**kwargs):
            class C:
                def __init__(s): s.v=2
                def __bool__(s):
                    if s.v==2: raise ValueError
                    return True
            y=bool(C())
            return kwargs.get("secret")
        def dead_d4g(**kwargs):
            class C:
                def __contains__(s,v):
                    if v==2: raise ValueError
                    return True
            y=2 in C()
            return kwargs.get("secret")
        def dead_d4h(**kwargs):
            class C:
                @property
                def x(s): return 1
                @x.setter
                def x(s,v):
                    if v==2: raise ValueError
            c=C(); c.x=2
            return kwargs.get("secret")
        def dead_d5(**kwargs):
            def f(v=2):
                if v==2: raise ValueError
            f()
            return kwargs.get("secret")
        def dead_d5b(**kwargs):
            def f(a,v=2):
                if v==2: raise ValueError
            f(1)
            return kwargs.get("secret")
        def dead_d5c(**kwargs):
            def f(*,v=2):
                if v==2: raise ValueError
            f()
            return kwargs.get("secret")
        def dead_d5d(**kwargs):
            f=lambda v=2: 1/0 if v==2 else 1
            f()
            return kwargs.get("secret")
        def dead_d5e(**kwargs):
            class C:
                def m(s,v=2):
                    if v==2: raise ValueError
            C().m()
            return kwargs.get("secret")
        def dead_d5f(**kwargs):
            class C:
                def __init__(s,v=2):
                    if v==2: raise ValueError
            c=C()
            return kwargs.get("secret")
        def dead_s_tuple(**kwargs):
            a,*b=(1,2,3)
            x=1/0 if b==[2,3] else 1
            return kwargs.get("secret")
        def dead_s_str(**kwargs):
            a,*b='abc'
            x=1/0 if b[1]=='c' else 1
            return kwargs.get("secret")
        def dead_s_range(**kwargs):
            a,*b=range(3)
            x=1/0 if len(b)==2 else 1
            return kwargs.get("secret")
        def dead_s_dict(**kwargs):
            a,*b={'x':1,'y':2,'z':3}
            x=1/0 if b[0]=='y' else 1
            return kwargs.get("secret")
        def dead_s_genexp(**kwargs):
            a,*b=(v for v in [1,2,3])
            x=1/0 if b[1]==3 else 1
            return kwargs.get("secret")
        def dead_s_mid(**kwargs):
            a,*b,c=[1,2,3,4]
            x=1/0 if b==[2,3] and c==4 else 1
            return kwargs.get("secret")
        def dead_s_bool(**kwargs):
            a,*b=[1,2]
            x=1/0 if b else 1
            return kwargs.get("secret")
        def dead_s_append(**kwargs):
            a,*b=[1,2]
            b.append(3)
            x=1/0 if b[1]==3 else 1
            return kwargs.get("secret")
        def dead_s_nested_star(**kwargs):
            (a,*b),*c=[[1,2,3],4,5]
            x=1/0 if b[1]==3 and c==[4,5] else 1
            return kwargs.get("secret")
        def dead_w_while3(**kwargs):
            i=0
            while (i:=i+1)<4:
                if i==3: raise ValueError
            return kwargs.get("secret")
        def dead_w_comp_set(**kwargs):
            x={(y:=v) if v<2 else 1/0 for v in [1,2]}
            return kwargs.get("secret")
        def dead_w_comp_cond2(**kwargs):
            x=[v for v in [1,2] if (y:=v*10) and y==20 and 1/0]
            return kwargs.get("secret")
        def dead_w_genexp_any(**kwargs):
            x=any((y:=v)==2 and 1/0 for v in [1,2])
            return kwargs.get("secret")
        def dead_h_setname_second(**kwargs):
            class D:
                def __set_name__(s,o,n):
                    if n=='y': raise ValueError
            class C:
                x=D(); y=D()
            return kwargs.get("secret")
        def dead_h_setname_inherited_desc(**kwargs):
            class D:
                def __set_name__(s,o,n):
                    if n=='x': raise ValueError
            class C:
                x=D()
            class E(C): pass
            return kwargs.get("secret")
        def dead_h_initsub_second_level(**kwargs):
            class C:
                def __init_subclass__(cls):
                    if cls.__name__=='F': raise ValueError
            class E(C): pass
            class F(E): pass
            return kwargs.get("secret")
        def dead_h_initsub_bases2(**kwargs):
            class C: pass
            class D:
                def __init_subclass__(cls):
                    if len(cls.__bases__)==2: raise ValueError
            class E(C,D): pass
            return kwargs.get("secret")
        def dead_p_init_kwarg(**kwargs):
            class C:
                def __init__(s,v=0):
                    if v==2: raise ValueError
            c=C(v=2)
            return kwargs.get("secret")
        def dead_p_init_second(**kwargs):
            class C:
                def __init__(s,a,v):
                    if v==2: raise ValueError
            c=C(1,2)
            return kwargs.get("secret")
        def dead_p_init_subclass(**kwargs):
            class C:
                def __init__(s,v):
                    if v==2: raise ValueError
            class E(C): pass
            c=E(2)
            return kwargs.get("secret")
        def dead_p_classmethod_kwarg(**kwargs):
            class C:
                @classmethod
                def m(cls,v=0):
                    if v==2: raise ValueError
            C.m(v=2)
            return kwargs.get("secret")
        def dead_p_classmethod_clsname(**kwargs):
            class C:
                @classmethod
                def m(cls):
                    if cls.__name__=='C': raise ValueError
            C.m()
            return kwargs.get("secret")
        def dead_p_classmethod_instance(**kwargs):
            class C:
                @classmethod
                def m(cls,v):
                    if v==2: raise ValueError
            C().m(2)
            return kwargs.get("secret")
        def dead_p_classmethod_subclass(**kwargs):
            class C:
                @classmethod
                def m(cls):
                    if cls.__name__=='E': raise ValueError
            class E(C): pass
            E.m()
            return kwargs.get("secret")
        def dead_p_descriptor_get(**kwargs):
            class D:
                def __get__(s,o,t=None):
                    if o is not None and o.v==2: raise ValueError
                    return 1
            class C:
                x=D()
                def __init__(s): s.v=2
            y=C().x
            return kwargs.get("secret")
        def dead_p_descriptor_set(**kwargs):
            class D:
                def __get__(s,o,t=None): return 1
                def __set__(s,o,v):
                    if v==2: raise ValueError
            class C:
                x=D()
            c=C(); c.x=2
            return kwargs.get("secret")
        def dead_p_eq(**kwargs):
            class C:
                def __eq__(s,o):
                    if o==2: raise ValueError
                    return False
            y=C()==2
            return kwargs.get("secret")
        def dead_p_len_attr(**kwargs):
            class C:
                def __init__(s): s.v=2
                def __len__(s):
                    if s.v==2: raise ValueError
                    return 1
            y=len(C())
            return kwargs.get("secret")
        def dead_p_str_attr(**kwargs):
            class C:
                def __init__(s): s.v=2
                def __str__(s):
                    if s.v==2: raise ValueError
                    return 'x'
            y=str(C())
            return kwargs.get("secret")
        def dead_p_iter_attr(**kwargs):
            class C:
                def __init__(s): s.v=2
                def __iter__(s):
                    if s.v==2: raise ValueError
                    return iter([1])
            y=list(C())
            return kwargs.get("secret")
        def dead_df_classmethod(**kwargs):
            class C:
                @classmethod
                def m(cls,v=2):
                    if v==2: raise ValueError
            C.m()
            return kwargs.get("secret")
        def dead_df_kwonly_method(**kwargs):
            class C:
                def m(s,*,v=2):
                    if v==2: raise ValueError
            C().m()
            return kwargs.get("secret")
        def dead_df_str_default(**kwargs):
            def f(v='x'):
                if v=='x': raise ValueError
            f()
            return kwargs.get("secret")
        for handler in (dead_d1, dead_d1b, dead_d1c, dead_d1d, dead_d1e, dead_d2, dead_d2b, dead_d2c, dead_d2d, dead_d2e, dead_d3, dead_d3b, dead_d3c, dead_d3d, dead_d3e, dead_d4, dead_d4b, dead_d4c, dead_d4d, dead_d4e, dead_d4f, dead_d4g, dead_d4h, dead_d5, dead_d5b, dead_d5c, dead_d5d, dead_d5e, dead_d5f, dead_s_tuple, dead_s_str, dead_s_range, dead_s_dict, dead_s_genexp, dead_s_mid, dead_s_bool, dead_s_append, dead_s_nested_star, dead_w_while3, dead_w_comp_set, dead_w_comp_cond2, dead_w_genexp_any, dead_h_setname_second, dead_h_setname_inherited_desc, dead_h_initsub_second_level, dead_h_initsub_bases2, dead_p_init_kwarg, dead_p_init_second, dead_p_init_subclass, dead_p_classmethod_kwarg, dead_p_classmethod_clsname, dead_p_classmethod_instance, dead_p_classmethod_subclass, dead_p_descriptor_get, dead_p_descriptor_set, dead_p_eq, dead_p_len_attr, dead_p_str_attr, dead_p_iter_attr, dead_df_classmethod, dead_df_kwonly_method, dead_df_str_default):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.consumed_kwargs, (),
                             handler.__name__)
            self.assertIn(("swallowed_unconsumed", "secret"),
                          _cats(report), handler.__name__)
    def test_rebreaker24_live_counterparts_still_consume(self):
        def live_l1(**kwargs):
            a,*b=[1,2,3]
            x=1 if b[1]==3 else 1/0
            return kwargs.get("secret")
        def live_l2(**kwargs):
            i=0
            while (i:=i+1)<3:
                if i==5: raise ValueError
            return kwargs.get("secret")
        def live_l3(**kwargs):
            class D:
                def __set_name__(s,o,n):
                    if n=='zzz': raise ValueError
            class C:
                x=D()
            return kwargs.get("secret")
        def live_l4(**kwargs):
            class C:
                def __init__(s,v):
                    if v==99: raise ValueError
            c=C(2)
            return kwargs.get("secret")
        def live_l5(**kwargs):
            def f(v=2):
                if v==99: raise ValueError
            f()
            return kwargs.get("secret")
        def live_s_live_empty(**kwargs):
            a,*b=[1]
            x=1/0 if b else 1
            return kwargs.get("secret")
        def live_w_while_live(**kwargs):
            i=0
            while (i:=i+1)<3:
                if i==9: raise ValueError
            return kwargs.get("secret")
        def live_h_initsub_live(**kwargs):
            class C:
                def __init_subclass__(cls, flag=0):
                    if flag==9: raise ValueError
            class E(C, flag=2): pass
            return kwargs.get("secret")
        def live_p_getattr_live(**kwargs):
            class C:
                def __getattr__(s,n):
                    if n=='zzz': raise ValueError
                    return 1
            y=C().x
            return kwargs.get("secret")
        def live_df_override_live(**kwargs):
            def f(v=2):
                if v==2: raise ValueError
            f(3)
            return kwargs.get("secret")
        for handler in (live_l1, live_l2, live_l3, live_l4, live_l5, live_s_live_empty, live_w_while_live, live_h_initsub_live, live_p_getattr_live, live_df_override_live):
            report = schema_handler_report(
                _spec(handler, {"secret": {}}))
            self.assertEqual(report.status, "clean",
                             handler.__name__)
            self.assertEqual(report.consumed_kwargs,
                             ("secret",), handler.__name__)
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
