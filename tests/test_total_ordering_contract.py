import unittest

from nomorals.agents.total_ordering_contract import (
    check_ratchet,
    identities,
    scan_sources,
)

HDR = "from functools import total_ordering\n"


def scan(src, path="pkg/mod.py", **kw):
    return scan_sources({path: src}, **kw)


def kinds(result):
    return sorted(f["kind"] for f in result["findings"])


LT = "    def __lt__(self, other):\n        return True\n"


class RootTests(unittest.TestCase):
    def test_well_shaped_clean(self):
        r = scan(HDR + "@total_ordering\nclass A:\n" + LT)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual((r["denominator"], r["safe"]), (1, 1))

    def test_each_root_safe(self):
        for root in ("__lt__", "__le__", "__gt__", "__ge__"):
            src = HDR + "@total_ordering\nclass A:\n" \
                  f"    def {root}(self, other):\n        return True\n"
            self.assertEqual(scan(src)["verdict"], "clean", root)

    def test_no_root(self):
        r = scan(HDR + "@total_ordering\nclass A:\n    pass\n")
        self.assertEqual(kinds(r), ["no_ordering_root"])
        self.assertEqual(r["findings"][0]["identity"],
                         "no_ordering_root:pkg/mod.py:A")

    def test_eq_alone_is_not_root(self):
        src = HDR + "@total_ordering\nclass A:\n" \
              "    def __eq__(self, other):\n        return True\n"
        self.assertEqual(kinds(scan(src)), ["no_ordering_root"])

    def test_inherited_root_safe(self):
        src = HDR + "class B:\n" + LT + "@total_ordering\nclass A(B):\n    pass\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"], 1)

    def test_inherited_no_root(self):
        src = HDR + "class B:\n    pass\n@total_ordering\nclass A(B):\n    pass\n"
        self.assertEqual(kinds(scan(src)), ["no_ordering_root"])

    def test_object_base_no_root(self):
        src = HDR + "@total_ordering\nclass A(object):\n    pass\n"
        self.assertEqual(kinds(scan(src)), ["no_ordering_root"])

    def test_builtin_base_root_safe(self):
        src = HDR + "@total_ordering\nclass A(int):\n    pass\n"
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_unknown_base_no_own_root_unknown(self):
        src = HDR + "@total_ordering\nclass A(Imported):\n    pass\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["denominator"], 0)

    def test_own_root_unknown_base_safe(self):
        src = HDR + "@total_ordering\nclass A(Imported):\n" + LT
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_root_overwritten_none(self):
        src = HDR + "@total_ordering\nclass A:\n" + LT + "    __lt__ = None\n"
        self.assertEqual(kinds(scan(src)), ["root_not_callable"])

    def test_root_none_literal(self):
        for val in ("None", "1", "'x'", "[]"):
            src = HDR + f"@total_ordering\nclass A:\n    __lt__ = {val}\n"
            self.assertEqual(kinds(scan(src)), ["root_not_callable"], val)

    def test_root_async(self):
        src = HDR + "@total_ordering\nclass A:\n" \
              "    async def __lt__(self, other):\n        return True\n"
        self.assertEqual(kinds(scan(src)), ["root_async"])

    def test_root_property_and_classmethod(self):
        for dec in ("property", "classmethod"):
            src = HDR + "@total_ordering\nclass A:\n" \
                  f"    @{dec}\n    def __lt__(self, other):\n        return True\n"
            self.assertEqual(kinds(scan(src)), ["root_descriptor"], dec)

    def test_root_staticmethod_safe(self):
        src = HDR + "@total_ordering\nclass A:\n" \
              "    @staticmethod\n    def __lt__(a, b):\n        return True\n"
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_root_arity(self):
        for sig in ("(self)", "(self, other, extra)", "()"):
            src = HDR + "@total_ordering\nclass A:\n" \
                  f"    def __lt__{sig}:\n        return True\n"
            self.assertEqual(kinds(scan(src)), ["root_arity"], sig)

    def test_root_default_and_vararg_safe(self):
        for sig in ("(self, other=None)", "(self, *args)"):
            src = HDR + "@total_ordering\nclass A:\n" \
                  f"    def __lt__{sig}:\n        return True\n"
            self.assertEqual(scan(src)["verdict"], "clean", sig)

    def test_root_lambda(self):
        src = HDR + "@total_ordering\nclass A:\n    __lt__ = lambda s, o: True\n"
        self.assertEqual(scan(src)["verdict"], "clean")
        src = HDR + "@total_ordering\nclass A:\n    __lt__ = lambda s: True\n"
        self.assertEqual(kinds(scan(src)), ["root_arity"])

    def test_root_dynamic_assignment_skipped(self):
        src = HDR + "@total_ordering\nclass A:\n    __lt__ = imported_lt\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual((r["denominator"], r["safe"], r["dynamic_skipped"]),
                         (1, 0, 1))

    def test_bad_second_root_judged(self):
        src = HDR + "@total_ordering\nclass A:\n" + LT + \
              "    async def __le__(self, other):\n        return True\n"
        self.assertEqual(kinds(scan(src)), ["root_async"])

    def test_inherited_bad_root_judged(self):
        src = HDR + "class B:\n    __lt__ = None\n" \
              "@total_ordering\nclass A(B):\n    pass\n"
        self.assertEqual(kinds(scan(src)), ["root_not_callable"])


class EqTests(unittest.TestCase):
    def test_eq_well_shaped_safe(self):
        src = HDR + "@total_ordering\nclass A:\n" + LT + \
              "    def __eq__(self, other):\n        return True\n"
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_eq_async(self):
        src = HDR + "@total_ordering\nclass A:\n" + LT + \
              "    async def __eq__(self, other):\n        return True\n"
        self.assertEqual(kinds(scan(src)), ["eq_shape"])

    def test_eq_none_and_arity(self):
        src = HDR + "@total_ordering\nclass A:\n" + LT + "    __eq__ = None\n"
        self.assertEqual(kinds(scan(src)), ["eq_shape"])
        src = HDR + "@total_ordering\nclass A:\n" + LT + \
              "    def __eq__(self):\n        return True\n"
        self.assertEqual(kinds(scan(src)), ["eq_shape"])


class DecoratorFormTests(unittest.TestCase):
    def test_call_form(self):
        src = HDR + "@total_ordering()\nclass A:\n" + LT
        self.assertEqual(kinds(scan(src)), ["decorator_call_form"])

    def test_call_form_with_arg(self):
        src = HDR + "@total_ordering(A)\nclass A:\n" + LT
        self.assertEqual(kinds(scan(src)), ["decorator_call_form"])

    def test_on_function(self):
        src = HDR + "@total_ordering\ndef f(x):\n    return x\n"
        self.assertEqual(kinds(scan(src)), ["decorator_on_function"])

    def test_alias_and_attribute_markers(self):
        src = "from functools import total_ordering as to\n@to\nclass A:\n    pass\n"
        self.assertEqual(kinds(scan(src)), ["no_ordering_root"])
        src = "import functools as ft\n@ft.total_ordering\nclass A:\n    pass\n"
        self.assertEqual(kinds(scan(src)), ["no_ordering_root"])

    def test_foreign_marker_outside_denominator(self):
        src = "import other\n@other.total_ordering\nclass A:\n    pass\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["denominator"], 0)

    def test_unimported_unknown(self):
        r = scan("@total_ordering\nclass A:\n    pass\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_unknown(self):
        src = HDR + "total_ordering = lambda c: c\n@total_ordering\nclass A:\n    pass\n"
        self.assertEqual(scan(src)["verdict"], "unknown")

    def test_conditional_class_unknown(self):
        src = HDR + "if True:\n    @total_ordering\n    class A:\n        pass\n"
        self.assertEqual(scan(src)["verdict"], "unknown")

    def test_conditional_root_unknown(self):
        src = HDR + "@total_ordering\nclass A:\n    if True:\n" \
              "        def __lt__(self, other):\n            return True\n"
        self.assertEqual(scan(src)["verdict"], "unknown")


class ManualCallTests(unittest.TestCase):
    def test_manual_same_source_class_safe(self):
        src = HDR + "class A:\n" + LT + "A = total_ordering(A)\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"], 1)

    def test_manual_no_root(self):
        src = HDR + "class A:\n    pass\nA = total_ordering(A)\n"
        self.assertEqual(kinds(scan(src)), ["no_ordering_root"])

    def test_manual_shape(self):
        for call in ("total_ordering()", "total_ordering(A, B)",
                     "total_ordering(cls=A)"):
            self.assertEqual(kinds(scan(HDR + call + "\n")),
                             ["manual_call_shape"], call)

    def test_manual_non_class(self):
        for arg in ("1", "'A'", "[]", "None", "lambda x: x"):
            self.assertEqual(kinds(scan(HDR + f"total_ordering({arg})\n")),
                             ["manual_non_class"], arg)

    def test_manual_unknown_arg_dynamic(self):
        r = scan(HDR + "total_ordering(Imported)\n")
        self.assertEqual((r["denominator"], r["dynamic_skipped"]), (1, 1))
        self.assertEqual(r["verdict"], "clean")

    def test_manual_starred_unknown(self):
        r = scan(HDR + "total_ordering(*args)\n")
        self.assertEqual(r["verdict"], "unknown")


class ScanShapeTests(unittest.TestCase):
    def test_no_sites_never_clean(self):
        r = scan("x = 1\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_bad_input_and_no_sources(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"], "bad_input")

    def test_parse_error_unknown(self):
        r = scan("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_test_exempt_and_opt_in(self):
        src = HDR + "@total_ordering\nclass A:\n    pass\n"
        r = scan(src, path="tests/test_x.py")
        self.assertEqual((r["verdict"], r["exempt_sources"]), ("no_sites", 1))
        r = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(kinds(r), ["no_ordering_root"])

    def test_identity_line_move_stable(self):
        a = scan(HDR + "@total_ordering\nclass A:\n    pass\n")
        b = scan("\n\n" + HDR + "@total_ordering\nclass A:\n    pass\n")
        self.assertEqual(identities(a), identities(b))

    def test_exclusions_counted_unused_named(self):
        src = HDR + "@total_ordering\nclass A:\n    pass\n"
        r = scan(src, exclusions=["no_ordering_root:pkg/mod.py:A", "bogus:x"])
        self.assertEqual((r["verdict"], r["excluded"]), ("clean", 1))
        self.assertEqual(r["unused_exclusions"], ["bogus:x"])

    def test_ratchet(self):
        src = HDR + "@total_ordering\nclass A:\n    pass\n"
        r = scan(src)
        self.assertEqual(check_ratchet(identities(r), r)["verdict"], "ok")
        self.assertEqual(check_ratchet([], r)["verdict"], "regression")
        unknown = scan("@total_ordering\nclass A:\n    pass\n")
        self.assertEqual(check_ratchet([], unknown)["verdict"], "unknown")
        self.assertEqual(check_ratchet("x", r)["verdict"], "bad_input")

    def test_counts_and_denominator(self):
        src = HDR + "@total_ordering\nclass A:\n    pass\n" \
              "@total_ordering\nclass B:\n" + LT
        r = scan(src)
        self.assertEqual(r["denominator"], 2)
        self.assertEqual(r["counts"], {"no_ordering_root": 1})
        self.assertEqual(r["safe"], 1)


if __name__ == "__main__":
    unittest.main()
