import unittest

from nomorals.agents.self_contract import KINDS, check_ratchet, scan

IMP = "from typing import Self\n"


def kinds(src, **kw):
    r = scan({"m.py": src}, **kw)
    return r, [v["kind"] for v in r["violations"]]


class SelfContract(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(len(KINDS), 10)

    def test_safe_method_return_param(self):
        src = IMP + "class C:\n    def f(self, x: Self) -> Self: return x\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["denominator"], r["safe"], k),
                         ("clean", 2, 2, []))

    def test_safe_nested_union_type_of(self):
        src = IMP + "class C:\n    def f(self, x: list[Self], y: Self | None) -> type[Self]: pass\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 3, []))

    def test_safe_class_attribute(self):
        src = IMP + "class C:\n    x: Self\n    ys: list[Self]\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 2, []))

    def test_safe_classmethod_and_new(self):
        src = IMP + "class C:\n    @classmethod\n    def make(cls) -> Self: pass\n    def __new__(cls) -> Self: pass\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 2, []))

    def test_safe_property_and_local_in_method(self):
        src = IMP + "class C:\n    @property\n    def me(self) -> Self: pass\n    def f(self):\n        x: Self = self\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 2, []))

    def test_safe_nested_class_and_local_class(self):
        src = IMP + "class C:\n    class D:\n        def f(self) -> Self: pass\ndef g():\n    class E:\n        def f(self) -> Self: pass\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 2, []))

    def test_outside_module_function(self):
        _, k = kinds(IMP + "def f(x: Self) -> Self: pass\n")
        self.assertEqual(k, ["self_outside_class", "self_outside_class"])

    def test_outside_module_variable(self):
        _, k = kinds(IMP + "x: Self\n")
        self.assertEqual(k, ["self_outside_class"])

    def test_outside_function_local(self):
        _, k = kinds(IMP + "def f():\n    x: Self\n")
        self.assertEqual(k, ["self_outside_class"])

    def test_outside_nested_generic(self):
        _, k = kinds(IMP + "def f(x: list[Self]): pass\n")
        self.assertEqual(k, ["self_outside_class"])

    def test_staticmethod(self):
        src = IMP + "class C:\n    @staticmethod\n    def f(x: Self) -> Self: pass\n"
        _, k = kinds(src)
        self.assertEqual(k, ["self_in_staticmethod"] * 2)

    def test_nested_function_in_method(self):
        src = IMP + "class C:\n    def f(self):\n        def g(x: Self) -> Self: pass\n"
        _, k = kinds(src)
        self.assertEqual(k, ["self_in_nested_function"] * 2)

    def test_receiver_annotation(self):
        _, k = kinds(IMP + "class C:\n    def f(self: Self): pass\n")
        self.assertEqual(k, ["self_receiver_annotation"])
        _, k = kinds(IMP + "class C:\n    @classmethod\n    def f(cls: Self): pass\n")
        self.assertEqual(k, ["self_receiver_annotation"])

    def test_receiver_type_of_safe(self):
        r, k = kinds(IMP + "class C:\n    @classmethod\n    def f(cls: type[Self]) -> Self: pass\n")
        self.assertEqual((r["verdict"], k), ("clean", []))

    def test_init_return(self):
        _, k = kinds(IMP + "class C:\n    def __init__(self) -> Self: pass\n")
        self.assertEqual(k, ["self_init_return"])

    def test_subscript(self):
        _, k = kinds(IMP + "class C:\n    def f(self, x: Self[int]): pass\n")
        self.assertEqual(k, ["self_subscript"])
        _, k = kinds(IMP + "x = Self[int]\n")
        self.assertEqual(k, ["self_subscript"])

    def test_call_form(self):
        _, k = kinds(IMP + "x = Self()\n")
        self.assertEqual(k, ["self_call_form"])

    def test_as_base(self):
        _, k = kinds(IMP + "class C(Self): pass\n")
        self.assertEqual(k, ["self_as_base"])
        _, k = kinds(IMP + "class C(list[Self]): pass\n")
        self.assertEqual(k, ["self_as_base"])

    def test_isinstance_issubclass(self):
        _, k = kinds(IMP + "y = isinstance(1, Self)\n")
        self.assertEqual(k, ["self_isinstance"])
        _, k = kinds(IMP + "y = issubclass(int, (str, Self))\n")
        self.assertEqual(k, ["self_isinstance"])

    def test_bare_value(self):
        _, k = kinds(IMP + "print(Self)\n")
        self.assertEqual(k, ["bare_self"])
        _, k = kinds(IMP + "class C:\n    def f(self): return Self\n")
        self.assertEqual(k, ["bare_self"])

    def test_alias_marker(self):
        src = IMP + "S = Self\nclass C:\n    def f(self) -> S: pass\ndef g(x: S): pass\n"
        r, k = kinds(src)
        self.assertEqual(k, ["self_outside_class"])
        self.assertEqual((r["denominator"], r["safe"]), (2, 1))

    def test_import_alias_and_attribute_marker(self):
        src = "from typing import Self as S\nclass C:\n    def f(self) -> S: pass\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"]), ("clean", 1))
        src = "import typing\nclass C:\n    def f(self) -> typing.Self: pass\ndef g(x: typing.Self): pass\n"
        r, k = kinds(src)
        self.assertEqual(k, ["self_outside_class"])
        self.assertEqual(r["safe"], 1)

    def test_string_annotations(self):
        src = IMP + "class C:\n    def f(self, x: 'Self') -> 'list[Self]': pass\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"], k), ("clean", 2, []))
        _, k = kinds(IMP + "def f(x: 'Self'): pass\n")
        self.assertEqual(k, ["self_outside_class"])

    def test_foreign_outside_denominator(self):
        r, k = kinds("from other import Self\ndef f(x: Self): pass\n")
        self.assertEqual((r["denominator"], r["foreign_markers"], k),
                         (0, 1, []))
        self.assertEqual(r["verdict"], "no_sites")

    def test_unimported_unknown(self):
        r, _ = kinds("class C:\n    def f(self) -> Self: pass\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_star_unknown(self):
        r, _ = kinds("from typing import *\nclass C:\n    def f(self) -> Self: pass\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_unknown(self):
        r, _ = kinds(IMP + "Self = int\nclass C:\n    def f(self) -> Self: pass\n")
        self.assertEqual(r["verdict"], "unknown")
        r, _ = kinds(IMP + "class Self: pass\nclass C:\n    def f(self) -> Self: pass\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_import_unknown(self):
        r, _ = kinds("if True:\n    from typing import Self\n"
                     "class C:\n    def f(self) -> Self: pass\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_parse_error_unknown(self):
        r = scan({"m.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = scan({"m.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")

    def test_bad_input_and_no_sources(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")
        self.assertEqual(scan({"m.py": 1})["verdict"], "bad_input")

    def test_identity_line_move_stable(self):
        a, _ = kinds(IMP + "def f(x: Self): pass\n")
        b, _ = kinds("\n\n" + IMP + "def f(x: Self): pass\n")
        self.assertEqual(a["violations"][0]["identity"],
                         b["violations"][0]["identity"])

    def test_test_exempt_and_opt_in(self):
        src = IMP + "def f(x: Self): pass\n"
        r = scan({"tests/test_m.py": src})
        self.assertEqual((r["test_exempt"], r["denominator"]), (1, 0))
        r = scan({"tests/test_m.py": src}, include_tests=True)
        self.assertEqual(len(r["violations"]), 1)

    def test_exclusions_counted_unused_named(self):
        src = IMP + "def f(x: Self): pass\n"
        r = scan({"pkg/m.py": src}, exclusions=("pkg", "nope"))
        self.assertEqual(r["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["nope"])

    def test_ratchet_ok_regression_stale_unknown(self):
        r, _ = kinds(IMP + "def f(x: Self): pass\n")
        ids = [v["identity"] for v in r["violations"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
        self.assertEqual(check_ratchet(r, [])["verdict"], "regression")
        self.assertEqual(check_ratchet(r, ids + ["stale"])["stale_baseline"],
                         ["stale"])
        u = scan({"m.py": "def f(x: Self): pass\n"})
        self.assertEqual(check_ratchet(u, [])["verdict"], "unknown")

    def test_typing_extensions(self):
        src = "from typing_extensions import Self\nclass C:\n    def f(self) -> Self: pass\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"]), ("clean", 1))

    def test_async_method_safe(self):
        src = IMP + "class C:\n    async def f(self) -> Self: pass\n"
        r, k = kinds(src)
        self.assertEqual((r["verdict"], r["safe"]), ("clean", 1))


if __name__ == "__main__":
    unittest.main()
