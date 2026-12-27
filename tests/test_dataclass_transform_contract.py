import unittest

from nomorals.agents.dataclass_transform_contract import KINDS, check_ratchet, scan

H = "from typing import dataclass_transform\n"
HE = "from typing_extensions import dataclass_transform\n"

def one(src, **kw):
    return scan({"a.py": src}, **kw)

def kinds(r):
    return [v["kind"] for v in r["violations"]]

class DataclassTransformContract(unittest.TestCase):
    def test_kinds(self): self.assertEqual(len(KINDS), 8)
    def test_safe_class(self):
        r = one(H + "@dataclass_transform()\nclass A: pass\n")
        self.assertEqual((r["verdict"], r["denominator"], r["safe"]), ("clean", 1, 1))
    def test_safe_function(self):
        self.assertEqual(one(H + "@dataclass_transform(eq_default=True)\ndef deco(cls): return cls\n")["verdict"], "clean")
    def test_safe_extensions(self):
        self.assertEqual(one(HE + "@dataclass_transform()\nclass A: pass\n")["verdict"], "clean")
    def test_safe_alias(self):
        self.assertEqual(one("from typing import dataclass_transform as dt\n@dt(frozen_default=True)\nclass A: pass\n")["verdict"], "clean")
    def test_safe_attribute(self):
        self.assertEqual(one("import typing\n@typing.dataclass_transform(kw_only_default=False)\nclass A: pass\n")["verdict"], "clean")
    def test_safe_local_alias(self):
        self.assertEqual(one(H + "dt = dataclass_transform\n@dt(order_default=True)\nclass A: pass\n")["verdict"], "clean")
    def test_safe_all_bool_kwargs(self):
        src = H + "@dataclass_transform(eq_default=True, order_default=False, kw_only_default=True, frozen_default=False)\nclass A: pass\n"
        self.assertEqual(one(src)["verdict"], "clean")
    def test_safe_field_specifiers(self):
        src = H + "def field(): pass\n@dataclass_transform(field_specifiers=(field,))\nclass A: pass\n"
        self.assertEqual(one(src)["verdict"], "clean")
    def test_safe_field_specifiers_empty(self):
        self.assertEqual(one(H + "@dataclass_transform(field_specifiers=())\nclass A: pass\n")["verdict"], "clean")
    def test_safe_extra_keyword(self):
        self.assertEqual(one(H + "@dataclass_transform(custom_option=True)\nclass A: pass\n")["verdict"], "clean")
    def test_safe_factory_assignment(self):
        r = one(H + "deco = dataclass_transform(eq_default=True)\n")
        self.assertEqual((r["verdict"], r["safe"]), ("clean", 1))
    def test_safe_manual_apply(self):
        self.assertEqual(one(H + "class A: pass\nB = dataclass_transform()(A)\n")["verdict"], "clean")
    def test_safe_method_decorator(self):
        self.assertEqual(one(H + "class A:\n    @dataclass_transform()\n    def deco(self, cls): return cls\n")["verdict"], "clean")
    def test_bare_decorator_class(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform\nclass A: pass\n")), ["dataclass_transform_bare_decorator"])
    def test_bare_decorator_function(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform\ndef deco(cls): return cls\n")), ["dataclass_transform_bare_decorator"])
    def test_call_positional_decorator(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform(A)\nclass A: pass\n")), ["dataclass_transform_call"])
    def test_call_positional_factory(self):
        self.assertEqual(kinds(one(H + "dataclass_transform(1)\n")), ["dataclass_transform_call"])
    def test_call_positional_and_shape(self):
        r = one(H + "@dataclass_transform(1, eq_default=1)\nclass A: pass\n")
        self.assertEqual(kinds(r), ["dataclass_transform_call", "dataclass_transform_shape"])
        self.assertEqual(r["denominator"], 1)
    def test_shape_eq_int(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform(eq_default=1)\nclass A: pass\n")), ["dataclass_transform_shape"])
    def test_shape_order_str(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform(order_default='yes')\nclass A: pass\n")), ["dataclass_transform_shape"])
    def test_shape_kw_only_none(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform(kw_only_default=None)\nclass A: pass\n")), ["dataclass_transform_shape"])
    def test_shape_frozen_int(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform(frozen_default=0)\nclass A: pass\n")), ["dataclass_transform_shape"])
    def test_dynamic_specifiers_name(self):
        # Name value is dynamic, not provably wrong:
        r = one(H + "@dataclass_transform(field_specifiers=SPECS)\nclass A: pass\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"]), (1, 0))
    def test_shape_specifiers_list(self):
        self.assertEqual(kinds(one(H + "def field(): pass\n@dataclass_transform(field_specifiers=[field])\nclass A: pass\n")), ["dataclass_transform_shape"])
    def test_shape_specifiers_constant(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform(field_specifiers='field')\nclass A: pass\n")), ["dataclass_transform_shape"])
    def test_shape_specifier_literal_element(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform(field_specifiers=(1,))\nclass A: pass\n")), ["dataclass_transform_shape"])
    def test_shape_specifier_none_element(self):
        self.assertEqual(kinds(one(H + "@dataclass_transform(field_specifiers=(None,))\nclass A: pass\n")), ["dataclass_transform_shape"])
    def test_dynamic_bool_name(self):
        r = one(H + "@dataclass_transform(eq_default=FLAG)\nclass A: pass\n")
        self.assertEqual((r["verdict"], r["dynamic_skipped"], r["safe"]), ("clean", 1, 0))
    def test_dynamic_starred(self):
        r = one(H + "@dataclass_transform(*ARGS)\nclass A: pass\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"]), (1, 0))
    def test_dynamic_kwargs(self):
        r = one(H + "@dataclass_transform(**OPTS)\nclass A: pass\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"]), (1, 0))
    def test_dynamic_specifier_starred(self):
        r = one(H + "@dataclass_transform(field_specifiers=(*SPECS,))\nclass A: pass\n")
        self.assertEqual((r["dynamic_skipped"], r["safe"]), (1, 0))
    def test_subscript(self):
        self.assertEqual(kinds(one(H + "X = dataclass_transform[int]\n")), ["dataclass_transform_subscript"])
    def test_annotation_param(self):
        self.assertEqual(kinds(one(H + "def f(x: dataclass_transform): pass\n")), ["dataclass_transform_annotation"])
    def test_annotation_return(self):
        self.assertEqual(kinds(one(H + "def f() -> dataclass_transform: pass\n")), ["dataclass_transform_annotation"])
    def test_annotation_var(self):
        self.assertEqual(kinds(one(H + "x: dataclass_transform = 1\n")), ["dataclass_transform_annotation"])
    def test_annotation_string(self):
        self.assertEqual(kinds(one(H + "def f(x: 'dataclass_transform'): pass\n")), ["dataclass_transform_annotation"])
    def test_annotation_nested(self):
        self.assertEqual(kinds(one(H + "def f(x: list[dataclass_transform]): pass\n")), ["dataclass_transform_annotation"])
    def test_annotation_call(self):
        self.assertEqual(kinds(one(H + "def f(x: dataclass_transform()): pass\n")), ["dataclass_transform_annotation"])
    def test_as_base(self):
        self.assertEqual(kinds(one(H + "class A(dataclass_transform): pass\n")), ["dataclass_transform_as_base"])
    def test_isinstance(self):
        self.assertEqual(kinds(one(H + "isinstance(1, dataclass_transform)\n")), ["dataclass_transform_isinstance"])
    def test_issubclass_tuple(self):
        self.assertEqual(kinds(one(H + "issubclass(int, (dataclass_transform,))\n")), ["dataclass_transform_isinstance"])
    def test_bare(self):
        self.assertEqual(kinds(one(H + "x = [dataclass_transform]\n")), ["bare_dataclass_transform"])
    def test_alias_assignment_not_bare(self):
        self.assertEqual(one(H + "dt = dataclass_transform\n@dt()\nclass A: pass\n")["verdict"], "clean")
    def test_foreign_outside_denominator(self):
        r = one("from elsewhere import dataclass_transform\n@dataclass_transform\nclass A: pass\n")
        self.assertEqual((r["verdict"], r["denominator"], r["foreign_markers"]), ("no_sites", 0, 1))
    def test_unimported_unknown(self):
        self.assertEqual(one("@dataclass_transform()\nclass A: pass\n")["verdict"], "unknown")
    def test_star_unknown(self):
        self.assertEqual(one("from typing import *\n@dataclass_transform()\nclass A: pass\n")["verdict"], "unknown")
    def test_conditional_import_unknown(self):
        self.assertEqual(one("if True:\n    from typing import dataclass_transform\n@dataclass_transform()\nclass A: pass\n")["verdict"], "unknown")
    def test_shadowed_unknown(self):
        self.assertEqual(one(H + "def dataclass_transform(): pass\n@dataclass_transform()\nclass A: pass\n")["verdict"], "unknown")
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
        a = one(H + "@dataclass_transform\nclass A: pass\n")["violations"][0]["identity"]
        b = one("\n\n" + H + "@dataclass_transform\nclass A: pass\n")["violations"][0]["identity"]
        self.assertEqual(a, b)
    def test_no_raw_source_in_identity(self):
        r = one(H + "secret_name = [dataclass_transform]\n")
        self.assertNotIn("secret_name", r["violations"][0]["identity"])
    def test_test_exempt_and_opt_in(self):
        src = H + "@dataclass_transform\nclass A: pass\n"
        r = scan({"tests/test_a.py": src})
        self.assertEqual((r["test_exempt"], r["denominator"]), (1, 0))
        self.assertEqual(scan({"tests/test_a.py": src}, include_tests=True)["verdict"], "violations")
    def test_exclusions_counted_unused_named(self):
        r = scan({"gen/a.py": H + "@dataclass_transform\nclass A: pass\n"}, exclusions=("gen", "nope"))
        self.assertEqual((r["excluded"], r["unused_exclusions"]), (1, ["nope"]))
    def test_denominator_mixed(self):
        r = one(H + "@dataclass_transform()\nclass A: pass\n@dataclass_transform\nclass B: pass\n")
        self.assertEqual((r["denominator"], r["safe"], len(r["violations"])), (2, 1, 1))
    def test_ratchet_ok(self):
        r = one(H + "@dataclass_transform\nclass A: pass\n")
        ids = [v["identity"] for v in r["violations"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
    def test_ratchet_regression(self):
        r = one(H + "@dataclass_transform\nclass A: pass\n")
        out = check_ratchet(r, [])
        self.assertEqual(out["verdict"], "regression"); self.assertEqual(len(out["regressions"]), 1)
    def test_ratchet_stale_named(self):
        r = one(H + "@dataclass_transform()\nclass A: pass\n")
        self.assertEqual(check_ratchet(r, ["old:id"])["stale_baseline"], ["old:id"])
    def test_ratchet_unknown_cannot_pass(self):
        self.assertEqual(check_ratchet(one("@dataclass_transform()\nclass A: pass\n"), [])["verdict"], "unknown")
    def test_ratchet_bad_input(self):
        self.assertEqual(check_ratchet(None, [])["verdict"], "bad_input")
        self.assertEqual(check_ratchet({"verdict": "clean"}, "x")["verdict"], "bad_input")

if __name__ == "__main__":
    unittest.main()
