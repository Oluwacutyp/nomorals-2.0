import unittest

from nomorals.agents.singledispatch_contract import check_ratchet, scan

HDR = "from functools import singledispatch, singledispatchmethod\n"
GEN = HDR + "@singledispatch\ndef f(x):\n return 'base'\n"


def kinds(src, **kw):
    r = scan({"a.py": src}, **kw)
    return r, [f["kind"] for f in r["findings"]]


class SingledispatchContractTest(unittest.TestCase):
    def test_plain_clean(self):
        r, k = kinds(GEN + "@f.register(int)\ndef _(x):\n return 1\n")
        self.assertEqual((r["verdict"], k, r["sites"]), ("clean", [], 2))
        self.assertEqual(r["safe"]["generic"], 1)
        self.assertEqual(r["safe"]["register"], 1)

    def test_bare_register_clean(self):
        r, k = kinds(GEN + "@f.register\ndef _(x: int):\n return 1\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["bare_register"], 1)

    def test_union_register_clean(self):
        r, k = kinds(GEN + "@f.register(int | str)\ndef _(x):\n return 1\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["union_register"], 1)
        r, k = kinds("from typing import Union\n" + GEN +
                     "@f.register(Union[int, str])\ndef _(x):\n return 1\n")
        self.assertEqual(k, [])

    def test_optional_bare_clean(self):
        src = ("from typing import Optional\n" + GEN +
               "@f.register\ndef _(x: Optional[int]):\n return 1\n")
        r, k = kinds(src)
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["union_register"], 1)

    def test_string_annotation_clean(self):
        _, k = kinds(GEN + "@f.register\ndef _(x: 'int'):\n return 1\n")
        self.assertEqual(k, [])

    def test_method_generic_clean(self):
        src = (HDR + "class C:\n @singledispatchmethod\n"
               " def m(self, x):\n  return 'base'\n"
               " @m.register(int)\n def _(self, x):\n  return 1\n"
               " @m.register\n def _(self, x: str):\n  return 2\n")
        r, k = kinds(src)
        self.assertEqual((r["verdict"], k), ("clean", []))
        self.assertEqual(r["safe"]["method_generic"], 1)

    def test_attribute_marker_clean(self):
        src = ("import functools\n@functools.singledispatch\n"
               "def f(x):\n return 1\n@f.register(int)\n"
               "def _(x):\n return 2\n")
        _, k = kinds(src)
        self.assertEqual(k, [])

    def test_alias_marker_clean(self):
        src = ("from functools import singledispatch as sd\n@sd\n"
               "def f(x):\n return 1\n@f.register(int)\n"
               "def _(x):\n return 2\n")
        _, k = kinds(src)
        self.assertEqual(k, [])

    def test_assignment_generic_clean(self):
        src = HDR + "def base(x):\n return 1\nf = singledispatch(base)\n" \
              "f.register(int, lambda x: 2)\n"
        r, k = kinds(src)
        self.assertEqual((k, r["sites"]), ([], 2))

    def test_register_non_type_literal(self):
        for arg in ("1", "'int'", "None", "(int, str)", "list[int]"):
            _, k = kinds(GEN + f"@f.register({arg})\ndef _(x):\n return 1\n")
            self.assertEqual(k, ["register_non_type"], arg)

    def test_register_non_type_function(self):
        src = GEN + "def impl(x):\n return 1\n" \
              "f.register(impl)\n"
        # bare-by-name form: impl has no annotation
        _, k = kinds(src)
        self.assertEqual(k, ["register_no_annotation"])

    def test_register_no_annotation(self):
        _, k = kinds(GEN + "@f.register\ndef _(x):\n return 1\n")
        self.assertEqual(k, ["register_no_annotation"])

    def test_register_annotation_non_type(self):
        for ann in ("1", "list[int]", "'list[int]'"):
            _, k = kinds(GEN + f"@f.register\ndef _(x: {ann}):\n return 1\n")
            self.assertEqual(k, ["register_annotation_non_type"], ann)

    def test_duplicate_register(self):
        src = GEN + "@f.register(int)\ndef _(x):\n return 1\n" \
              "@f.register(int)\ndef _(x):\n return 2\n"
        _, k = kinds(src)
        self.assertEqual(k, ["duplicate_register"])

    def test_duplicate_union_component(self):
        src = GEN + "@f.register(int | str)\ndef _(x):\n return 1\n" \
              "@f.register(int)\ndef _(x):\n return 2\n"
        _, k = kinds(src)
        self.assertEqual(k, ["duplicate_register"])

    def test_duplicate_bare_and_explicit(self):
        src = GEN + "@f.register\ndef _(x: int):\n return 1\n" \
              "@f.register(int)\ndef _(x):\n return 2\n"
        _, k = kinds(src)
        self.assertEqual(k, ["duplicate_register"])

    def test_stacked_register_same_impl_clean(self):
        src = GEN + "@f.register(int)\n@f.register(str)\n" \
              "def _(x):\n return 1\n"
        r, k = kinds(src)
        self.assertEqual((k, r["sites"]), ([], 3))

    def test_singledispatch_in_class(self):
        src = (HDR + "class C:\n @singledispatch\n"
               " def m(self, x):\n  return 'base'\n"
               " @m.register(int)\n def _(self, x):\n  return 1\n")
        _, k = kinds(src)
        self.assertEqual(k, ["singledispatch_in_class"])

    def test_singledispatchmethod_outside_class(self):
        src = HDR + "@singledispatchmethod\ndef f(x):\n return 1\n"
        _, k = kinds(src)
        self.assertEqual(k, ["singledispatchmethod_outside_class"])

    def test_async_mismatch_both_ways(self):
        src = (HDR + "@singledispatch\nasync def f(x):\n return 1\n"
               "@f.register(int)\ndef _(x):\n return 2\n")
        _, k = kinds(src)
        self.assertEqual(k, ["async_mismatch"])
        src = GEN + "@f.register(int)\nasync def _(x):\n return 2\n"
        _, k = kinds(src)
        self.assertEqual(k, ["async_mismatch"])

    def test_async_matched_clean(self):
        src = (HDR + "@singledispatch\nasync def f(x):\n return 1\n"
               "@f.register(int)\nasync def _(x):\n return 2\n")
        r, k = kinds(src)
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["async_generic"], 1)

    def test_impl_arity_mismatch(self):
        src = (HDR + "@singledispatch\ndef f(x, y):\n return 1\n"
               "@f.register(int)\ndef _(x):\n return 2\n")
        _, k = kinds(src)
        self.assertEqual(k, ["impl_arity_mismatch"])
        src = (HDR + "@singledispatch\ndef f(x, y):\n return 1\n"
               "@f.register(int)\ndef _(x, *rest):\n return 2\n")
        _, k = kinds(src)
        self.assertEqual(k, [])

    def test_shape_call_form(self):
        _, k = kinds(HDR + "f = singledispatch()\n")
        self.assertEqual(k, ["singledispatch_shape"])
        _, k = kinds(HDR + "def b(x):\n return 1\n"
                     "f = singledispatch(b, b)\n")
        self.assertEqual(k, ["singledispatch_shape"])

    def test_shape_decorator_call(self):
        _, k = kinds(HDR + "@singledispatch()\ndef f(x):\n return 1\n")
        self.assertEqual(k, ["singledispatch_shape"])

    def test_shape_no_dispatch_param(self):
        _, k = kinds(HDR + "@singledispatch\ndef f():\n return 1\n")
        self.assertEqual(k, ["singledispatch_shape"])
        _, k = kinds(HDR + "@singledispatch\ndef f(*args):\n return 1\n")
        self.assertEqual(k, [])

    def test_register_shape(self):
        _, k = kinds(GEN + "f.register()\n")
        self.assertEqual(k, ["register_shape"])
        _, k = kinds(GEN + "@f.register(int, str)\ndef _(x):\n return 1\n")
        self.assertEqual(k, ["register_shape"])

    def test_register_non_callable_impl(self):
        _, k = kinds(GEN + "f.register(int, 1)\n")
        self.assertEqual(k, ["register_non_callable_impl"])

    def test_register_lambda_no_annotation(self):
        _, k = kinds(GEN + "f.register(lambda x: 1)\n")
        self.assertEqual(k, ["register_no_annotation"])

    def test_generic_overwritten(self):
        _, k = kinds(GEN + "def f(x):\n return 2\n")
        self.assertEqual(k, ["generic_overwritten"])
        _, k = kinds(GEN + "@singledispatch\ndef f(x):\n return 2\n")
        self.assertEqual(k, ["generic_overwritten"])
        _, k = kinds(GEN + "f = 3\n")
        self.assertEqual(k, ["generic_overwritten"])

    def test_foreign_register_outside_denominator(self):
        r, k = kinds("import atexit\natexit.register(lambda: 1)\n")
        self.assertEqual((r["verdict"], k, r["sites"]), ("no_sites", [], 0))

    def test_unproven_marker_unknown(self):
        r, k = kinds("@singledispatch\ndef f(x):\n return 1\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))
        self.assertGreaterEqual(r["unknown"], 1)

    def test_shadowed_marker_unknown(self):
        src = HDR + "def singledispatch(fn):\n return fn\n" \
              "@singledispatch\ndef f(x):\n return 1\n"
        r, k = kinds(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(k, [])

    def test_stacked_generic_unknown(self):
        src = HDR + "def wrap(fn):\n return fn\n@wrap\n@singledispatch\n" \
              "def f(x):\n return 1\n"
        r, k = kinds(src)
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_generic_unknown(self):
        src = HDR + "if True:\n @singledispatch\n def f(x):\n  return 1\n"
        r, k = kinds(src)
        self.assertEqual(r["verdict"], "unknown")

    def test_nested_generic_unknown(self):
        src = HDR + "def outer():\n @singledispatch\n" \
              " def f(x):\n  return 1\n return f\n"
        r, k = kinds(src)
        self.assertEqual(r["verdict"], "unknown")

    def test_string_annotation_unknown_name(self):
        r, k = kinds(GEN + "@f.register\ndef _(x: 'Nope'):\n return 1\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(k, [])

    def test_no_sites_never_clean(self):
        r, k = kinds("x = 1\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_parse_unknown(self):
        r, k = kinds("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"], 1)

    def test_bad_input_and_empty(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")
        self.assertEqual(scan({"a.py": 3})["verdict"], "bad_input")

    def test_identity_line_move_stable(self):
        src = GEN + "@f.register(1)\ndef _(x):\n return 1\n"
        r1, _ = kinds(src)
        r2, _ = kinds("\n\n\n" + src)
        self.assertEqual([f["id"] for f in r1["findings"]],
                         [f["id"] for f in r2["findings"]])

    def test_test_exempt_and_opt_in(self):
        src = GEN + "@f.register(1)\ndef _(x):\n return 1\n"
        r = scan({"tests/test_a.py": src})
        self.assertEqual((r["verdict"], r["exempted"]), ("no_sites", 1))
        r = scan({"tests/test_a.py": src}, include_tests=True)
        self.assertEqual(r["verdict"], "findings")

    def test_exclusions_counted_unused_named(self):
        src = GEN + "@f.register(1)\ndef _(x):\n return 1\n"
        r1, _ = kinds(src)
        fid = r1["findings"][0]["id"]
        r2 = scan({"a.py": src}, exclusions=(fid, "deadbeef"))
        self.assertEqual(r2["findings"], [])
        self.assertEqual(r2["exclusions_used"], [fid])
        self.assertEqual(r2["exclusions_unused"], ["deadbeef"])

    def test_ratchet(self):
        src = GEN + "@f.register(1)\ndef _(x):\n return 1\n"
        r, _ = kinds(src)
        fid = r["findings"][0]["id"]
        self.assertTrue(check_ratchet([fid], r)["passed"])
        self.assertEqual(check_ratchet([], r)["verdict"], "regression")
        clean, _ = kinds(GEN)
        out = check_ratchet([fid], clean)
        self.assertTrue(out["passed"])
        self.assertEqual(out["fixed"], [fid])

    def test_ratchet_unknown_scan_cannot_pass(self):
        r, _ = kinds("@singledispatch\ndef f(x):\n return 1\n")
        out = check_ratchet([], r)
        self.assertEqual(out["verdict"], "unknown_scan")
        self.assertFalse(out["passed"])
        self.assertEqual(check_ratchet("x", r)["verdict"], "bad_input")

    def test_denominator_counts_sites(self):
        src = GEN + "@f.register(int)\ndef _(x):\n return 1\n" \
              "@f.register(str)\ndef _(x):\n return 2\n"
        r, k = kinds(src)
        self.assertEqual(r["sites"], 3)
        self.assertEqual(r["safe"]["register"], 2)


if __name__ == "__main__":
    unittest.main()
