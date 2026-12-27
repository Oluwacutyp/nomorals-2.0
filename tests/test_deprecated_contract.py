import unittest

from nomorals.agents.deprecated_contract import KINDS, check_ratchet, scan

H = "from typing_extensions import deprecated\n"
HW = "from warnings import deprecated\n"

def one(src, **kw):
    return scan({"a.py": src}, **kw)

def kinds(r):
    return [v["kind"] for v in r["violations"]]

class DeprecatedContract(unittest.TestCase):
    def test_kinds(self): self.assertEqual(len(KINDS), 8)
    def test_safe_class(self):
        r = one(H + "@deprecated('use B')\nclass A: pass\n")
        self.assertEqual((r["verdict"], r["denominator"], r["safe"]), ("clean", 1, 1))
    def test_safe_function(self):
        self.assertEqual(one(H + "@deprecated('use g')\ndef f(): pass\n")["verdict"], "clean")
    def test_safe_async(self):
        self.assertEqual(one(H + "@deprecated('x')\nasync def f(): pass\n")["verdict"], "clean")
    def test_safe_warnings(self):
        self.assertEqual(one(HW + "@deprecated('x')\nclass A: pass\n")["verdict"], "clean")
    def test_safe_alias(self):
        self.assertEqual(one("from typing_extensions import deprecated as dep\n@dep('x')\nclass A: pass\n")["verdict"], "clean")
    def test_safe_attribute(self):
        self.assertEqual(one("import warnings\n@warnings.deprecated('x')\nclass A: pass\n")["verdict"], "clean")
    def test_safe_attribute_extensions(self):
        self.assertEqual(one("import typing_extensions\n@typing_extensions.deprecated('x')\nclass A: pass\n")["verdict"], "clean")
    def test_safe_local_alias(self):
        self.assertEqual(one(H + "dep = deprecated\n@dep('x')\nclass A: pass\n")["verdict"], "clean")
    def test_safe_message_kwarg(self):
        self.assertEqual(one(H + "@deprecated(message='x')\nclass A: pass\n")["verdict"], "clean")
    def test_safe_fstring_message(self):
        self.assertEqual(one(H + "@deprecated(f'use {B}')\nclass A: pass\n")["verdict"], "clean")
    def test_safe_category(self):
        self.assertEqual(one(H + "@deprecated('x', category=DeprecationWarning)\nclass A: pass\n")["verdict"], "clean")
    def test_safe_category_attribute(self):
        self.assertEqual(one(H + "@deprecated('x', category=warnings.FutureWarning)\nclass A: pass\n")["verdict"], "clean")
    def test_safe_stacklevel(self):
        self.assertEqual(one(H + "@deprecated('x', stacklevel=2)\nclass A: pass\n")["verdict"], "clean")
    def test_safe_factory_assignment(self):
        r = one(H + "deco = deprecated('x')\n")
        self.assertEqual((r["verdict"], r["safe"]), ("clean", 1))
    def test_safe_manual_apply(self):
        self.assertEqual(one(H + "class A: pass\nB = deprecated('x')(A)\n")["verdict"], "clean")
    def test_safe_method(self):
        self.assertEqual(one(H + "class A:\n    @deprecated('x')\n    def f(self): pass\n")["verdict"], "clean")
    def test_bare_decorator_class(self):
        self.assertEqual(kinds(one(H + "@deprecated\nclass A: pass\n")), ["deprecated_bare_decorator"])
    def test_bare_decorator_function(self):
        self.assertEqual(kinds(one(H + "@deprecated\ndef f(): pass\n")), ["deprecated_bare_decorator"])
    def test_call_empty(self):
        self.assertEqual(kinds(one(H + "@deprecated()\nclass A: pass\n")), ["deprecated_call"])
    def test_call_extra_positional(self):
        self.assertEqual(kinds(one(H + "@deprecated('x', DeprecationWarning)\nclass A: pass\n")), ["deprecated_call"])
    def test_shape_message_int(self):
        self.assertEqual(kinds(one(H + "@deprecated(1)\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_message_bytes(self):
        self.assertEqual(kinds(one(H + "@deprecated(b'x')\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_message_none(self):
        self.assertEqual(kinds(one(H + "@deprecated(None)\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_message_list(self):
        self.assertEqual(kinds(one(H + "@deprecated(['x'])\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_duplicate_message(self):
        self.assertEqual(kinds(one(H + "@deprecated('x', message='y')\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_category_value_error(self):
        self.assertEqual(kinds(one(H + "@deprecated('x', category=ValueError)\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_category_literal(self):
        self.assertEqual(kinds(one(H + "@deprecated('x', category=1)\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_category_int_type(self):
        self.assertEqual(kinds(one(H + "@deprecated('x', category=int)\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_stacklevel_str(self):
        self.assertEqual(kinds(one(H + "@deprecated('x', stacklevel='2')\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_stacklevel_bool(self):
        self.assertEqual(kinds(one(H + "@deprecated('x', stacklevel=True)\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_stacklevel_float(self):
        self.assertEqual(kinds(one(H + "@deprecated('x', stacklevel=1.5)\nclass A: pass\n")), ["deprecated_shape"])
    def test_shape_unknown_keyword(self):
        self.assertEqual(kinds(one(H + "@deprecated('x', foo=1)\nclass A: pass\n")), ["deprecated_shape"])
    def test_call_and_shape_denominator(self):
        r = one(H + "@deprecated(1, 2)\nclass A: pass\n")
        self.assertEqual(kinds(r), ["deprecated_call", "deprecated_shape"])
        self.assertEqual(r["denominator"], 1)
    def test_dynamic_message_name(self):
        r = one(H + "@deprecated(MSG)\nclass A: pass\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"]), (1, 0))
    def test_dynamic_category_name(self):
        r = one(H + "@deprecated('x', category=MyWarning)\nclass A: pass\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"]), (1, 0))
    def test_dynamic_stacklevel_name(self):
        r = one(H + "@deprecated('x', stacklevel=LEVEL)\nclass A: pass\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"]), (1, 0))
    def test_dynamic_starred(self):
        r = one(H + "@deprecated(*ARGS)\nclass A: pass\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"]), (1, 0))
    def test_dynamic_kwargs(self):
        r = one(H + "@deprecated('x', **OPTS)\nclass A: pass\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"]), (1, 0))
    def test_subscript(self):
        self.assertEqual(kinds(one(H + "X = deprecated[int]\n")), ["deprecated_subscript"])
    def test_annotation_param(self):
        self.assertEqual(kinds(one(H + "def f(x: deprecated): pass\n")), ["deprecated_annotation"])
    def test_annotation_return(self):
        self.assertEqual(kinds(one(H + "def f() -> deprecated: pass\n")), ["deprecated_annotation"])
    def test_annotation_var(self):
        self.assertEqual(kinds(one(H + "x: deprecated = 1\n")), ["deprecated_annotation"])
    def test_annotation_string(self):
        self.assertEqual(kinds(one(H + "def f(x: 'deprecated'): pass\n")), ["deprecated_annotation"])
    def test_annotation_nested(self):
        self.assertEqual(kinds(one(H + "def f(x: list[deprecated]): pass\n")), ["deprecated_annotation"])
    def test_annotation_call(self):
        self.assertEqual(kinds(one(H + "def f(x: deprecated('x')): pass\n")), ["deprecated_annotation"])
    def test_as_base(self):
        self.assertEqual(kinds(one(H + "class A(deprecated): pass\n")), ["deprecated_as_base"])
    def test_isinstance(self):
        self.assertEqual(kinds(one(H + "isinstance(1, deprecated)\n")), ["deprecated_isinstance"])
    def test_issubclass_tuple(self):
        self.assertEqual(kinds(one(H + "issubclass(int, (deprecated,))\n")), ["deprecated_isinstance"])
    def test_bare(self):
        self.assertEqual(kinds(one(H + "x = [deprecated]\n")), ["bare_deprecated"])
    def test_alias_assignment_not_bare(self):
        self.assertEqual(one(H + "dep = deprecated\n@dep('x')\nclass A: pass\n")["verdict"], "clean")
    def test_foreign_outside_denominator(self):
        r = one("from elsewhere import deprecated\n@deprecated\nclass A: pass\n")
        self.assertEqual((r["verdict"], r["denominator"], r["foreign_markers"]), ("no_sites", 0, 1))
    def test_typing_foreign(self):
        r = one("from typing import deprecated\n@deprecated\nclass A: pass\n")
        self.assertEqual((r["verdict"], r["denominator"]), ("no_sites", 0))
    def test_unimported_unknown(self):
        self.assertEqual(one("@deprecated('x')\nclass A: pass\n")["verdict"], "unknown")
    def test_star_unknown(self):
        self.assertEqual(one("from typing_extensions import *\n@deprecated('x')\nclass A: pass\n")["verdict"], "unknown")
    def test_conditional_import_unknown(self):
        self.assertEqual(one("if True:\n    from typing_extensions import deprecated\n@deprecated('x')\nclass A: pass\n")["verdict"], "unknown")
    def test_shadowed_unknown(self):
        self.assertEqual(one(H + "def deprecated(): pass\n@deprecated('x')\nclass A: pass\n")["verdict"], "unknown")
    def test_parse_error_unknown(self):
        self.assertEqual(one("def broken(:\n")["verdict"], "unknown")
    def test_no_sites_never_clean(self):
        self.assertEqual(one("x = 1\n")["verdict"], "no_sites")
    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"a.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan({"a.py": "x=1"}, exclusions="a.py")["verdict"], "bad_input")
    def test_no_sources(self):
        self.assertEqual(scan({})["verdict"], "no_sources")
    def test_identity_line_move_stable(self):
        a = one(H + "@deprecated\nclass A: pass\n")["violations"][0]["identity"]
        b = one("\n\n" + H + "@deprecated\nclass A: pass\n")["violations"][0]["identity"]
        self.assertEqual(a, b)
    def test_no_raw_source_in_identity(self):
        r = one(H + "secret_name = [deprecated]\n")
        self.assertNotIn("secret_name", r["violations"][0]["identity"])
    def test_test_exempt_and_opt_in(self):
        src = H + "@deprecated\nclass A: pass\n"
        r = scan({"tests/test_a.py": src})
        self.assertEqual((r["test_exempt"], r["denominator"]), (1, 0))
        self.assertEqual(scan({"tests/test_a.py": src}, include_tests=True)["verdict"], "violations")
    def test_exclusions_counted_unused_named(self):
        r = scan({"gen/a.py": H + "@deprecated\nclass A: pass\n"}, exclusions=("gen", "nope"))
        self.assertEqual((r["excluded"], r["unused_exclusions"]), (1, ["nope"]))
    def test_denominator_mixed(self):
        r = one(H + "@deprecated('x')\nclass A: pass\n@deprecated\nclass B: pass\n")
        self.assertEqual((r["denominator"], r["safe"], len(r["violations"])), (2, 1, 1))
    def test_ratchet_ok(self):
        r = one(H + "@deprecated\nclass A: pass\n")
        ids = [v["identity"] for v in r["violations"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
    def test_ratchet_regression(self):
        r = one(H + "@deprecated\nclass A: pass\n")
        out = check_ratchet(r, [])
        self.assertEqual(out["verdict"], "regression"); self.assertEqual(len(out["regressions"]), 1)
    def test_ratchet_stale_named(self):
        r = one(H + "@deprecated('x')\nclass A: pass\n")
        self.assertEqual(check_ratchet(r, ["old:id"])["stale_baseline"], ["old:id"])
    def test_ratchet_unknown_cannot_pass(self):
        self.assertEqual(check_ratchet(one("@deprecated('x')\nclass A: pass\n"), [])["verdict"], "unknown")
    def test_ratchet_bad_input(self):
        self.assertEqual(check_ratchet(None, [])["verdict"], "bad_input")
        self.assertEqual(check_ratchet({"verdict": "clean"}, "x")["verdict"], "bad_input")

if __name__ == "__main__":
    unittest.main()
