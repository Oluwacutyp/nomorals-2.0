import unittest

from nomorals.agents.cache_contract import (
    KINDS, check_ratchet, identities, scan_sources)

IMP = "from functools import cache, lru_cache, cached_property\n"


def scan(src, path="mod.py", **kw):
    return scan_sources({path: src}, **kw)


def kinds(result):
    return sorted(f["kind"] for f in result["findings"])


class SafeTests(unittest.TestCase):
    def test_plain_cache(self):
        r = scan(IMP + "@cache\ndef f(x):\n    return x\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["safe"], 1)

    def test_lru_forms(self):
        r = scan(IMP + "@lru_cache\ndef a(x): return x\n"
                       "@lru_cache()\ndef b(x): return x\n"
                       "@lru_cache(maxsize=128, typed=True)\ndef c(x): return x\n"
                       "@lru_cache(None)\ndef d(x): return x\n"
                       "@lru_cache(0)\ndef e(x): return x\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["safe"], 5)

    def test_alias_and_attribute(self):
        r = scan("import functools\nfrom functools import cache as memo\n"
                 "@memo\ndef f(x): return x\n"
                 "@functools.lru_cache(maxsize=8)\ndef g(x): return x\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["safe"], 2)

    def test_cached_property_normal_and_dict_slots(self):
        r = scan(IMP + "class A:\n    @cached_property\n    def y(self): return 1\n"
                       "class B:\n    __slots__ = ('__dict__',)\n"
                       "    @cached_property\n    def y(self): return 2\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["safe"], 2)

    def test_cache_on_class_and_methods(self):
        r = scan(IMP + "@cache\nclass A:\n    def __init__(self, x): self.x = x\n"
                       "class B:\n    @staticmethod\n    @cache\n"
                       "    def m(x): return x\n")
        self.assertEqual(r["verdict"], "clean")

    def test_manual_forms(self):
        r = scan(IMP + "def f(x): return x\n"
                       "g = cache(f)\nh = lru_cache(maxsize=4)(f)\n"
                       "class A:\n    y = cached_property(lambda self: 1)\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["safe"], 3)

    def test_foreign_outside_denominator(self):
        r = scan("import other\n@other.cache\ndef f(x): return x\n")
        self.assertEqual(r["verdict"], "no_sites"); self.assertEqual(r["denominator"], 0)

    def test_hashable_annotations(self):
        r = scan(IMP + "@cache\ndef f(x: int, y: tuple[int, ...], z: str): return x\n")
        self.assertEqual(r["verdict"], "clean")


class FindingTests(unittest.TestCase):
    def test_cache_call_form(self):
        for src in ("@cache()\ndef f(x): return x\n", "@cache(128)\ndef f(x): return x\n"):
            r = scan(IMP + src)
            self.assertEqual(kinds(r), ["decorator_shape"], src)

    def test_lru_shape(self):
        for src in ("@lru_cache(foo=1)\ndef f(x): return x\n",
                    "@lru_cache(1, True, 3)\ndef f(x): return x\n",
                    "@lru_cache(128, maxsize=64)\ndef f(x): return x\n"):
            r = scan(IMP + src)
            self.assertIn("decorator_shape", kinds(r), src)

    def test_maxsize_shape(self):
        for val in ("1.5", "'big'", "True", "-1", "[128]"):
            r = scan(IMP + f"@lru_cache(maxsize={val})\ndef f(x): return x\n")
            self.assertEqual(kinds(r), ["maxsize_shape"], val)

    def test_typed_shape(self):
        for val in ("1", "'yes'", "None"):
            r = scan(IMP + f"@lru_cache(typed={val})\ndef f(x): return x\n")
            self.assertEqual(kinds(r), ["typed_shape"], val)

    def test_async_cached(self):
        r = scan(IMP + "@cache\nasync def f(x): return x\n")
        self.assertEqual(kinds(r), ["async_cached"])
        r = scan(IMP + "class A:\n    @cached_property\n    async def y(self): return 1\n")
        self.assertEqual(kinds(r), ["async_cached"])

    def test_generator_cached(self):
        r = scan(IMP + "@lru_cache()\ndef f(x):\n    yield x\n")
        self.assertEqual(kinds(r), ["generator_cached"])

    def test_nested_yield_not_generator(self):
        r = scan(IMP + "@cache\ndef f(x):\n    def g():\n        yield x\n    return x\n")
        self.assertEqual(r["verdict"], "clean")

    def test_unhashable_annotation(self):
        for ann in ("list", "list[int]", "dict[str, int]", "set[int]", "bytearray"):
            r = scan(IMP + f"@cache\ndef f(x: {ann}): return 1\n")
            self.assertEqual(kinds(r), ["unhashable_annotation"], ann)

    def test_stacked(self):
        r = scan(IMP + "@cache\n@lru_cache()\ndef f(x): return x\n")
        self.assertEqual(kinds(r), ["stacked_cache"])

    def test_cached_property_slots(self):
        r = scan(IMP + "class A:\n    __slots__ = ('x',)\n"
                       "    @cached_property\n    def y(self): return 1\n")
        self.assertEqual(kinds(r), ["cached_property_slots"])

    def test_cached_property_slots_inherited_nodict(self):
        r = scan(IMP + "class A:\n    __slots__ = ()\n"
                       "class B(A):\n    __slots__ = ()\n"
                       "    @cached_property\n    def y(self): return 1\n")
        self.assertEqual(kinds(r), ["cached_property_slots"])

    def test_cached_property_slots_inherited_dict_safe(self):
        r = scan(IMP + "class A:\n    pass\n"
                       "class B(A):\n    __slots__ = ()\n"
                       "    @cached_property\n    def y(self): return 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_cached_property_arity_position(self):
        r = scan(IMP + "class A:\n    @cached_property\n    def y(self, x): return x\n")
        self.assertEqual(kinds(r), ["cached_property_arity"])
        r = scan(IMP + "@cached_property\ndef y(self): return 1\n")
        self.assertEqual(kinds(r), ["cached_property_position"])
        r = scan(IMP + "@cached_property\nclass A:\n    pass\n")
        self.assertEqual(kinds(r), ["cached_property_position"])

    def test_cached_property_call_form(self):
        r = scan(IMP + "class A:\n    @cached_property()\n    def y(self): return 1\n")
        self.assertEqual(kinds(r), ["decorator_shape"])

    def test_cached_property_alias(self):
        r = scan(IMP + "class A:\n    @cached_property\n    def y(self): return 1\n    z = y\n")
        self.assertEqual(kinds(r), ["cached_property_alias"])

    def test_cached_property_setter(self):
        r = scan(IMP + "class A:\n    @cached_property\n    def y(self): return 1\n"
                       "    @y.setter\n    def y(self, v): pass\n")
        self.assertEqual(kinds(r), ["cached_property_setter"])

    def test_manual_non_callable_and_shape(self):
        r = scan(IMP + "g = cache(1)\n")
        self.assertEqual(kinds(r), ["non_callable_target"])
        r = scan(IMP + "g = lru_cache(maxsize=4)(1)\n")
        self.assertEqual(kinds(r), ["non_callable_target"])
        r = scan(IMP + "g = cache()\n")
        self.assertEqual(kinds(r), ["decorator_shape"])
        r = scan(IMP + "class A:\n    y = cached_property(1)\n")
        self.assertEqual(kinds(r), ["non_callable_target"])


class UnknownTests(unittest.TestCase):
    def test_shadowed(self):
        r = scan(IMP + "def cache(fn): return fn\n@cache\ndef f(x): return x\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_unimported_and_star(self):
        r = scan("@cache\ndef f(x): return x\n")
        self.assertEqual(r["verdict"], "unknown")
        r = scan("from functools import *\n@cache\ndef f(x): return x\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional(self):
        r = scan(IMP + "if True:\n    @cache\n    def f(x): return x\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_starred_args(self):
        r = scan(IMP + "@lru_cache(*ARGS)\ndef f(x): return x\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_unknown_slots_base(self):
        r = scan(IMP + "class B(External):\n    __slots__ = ()\n"
                       "    @cached_property\n    def y(self): return 1\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_dynamic_maxsize_skipped(self):
        r = scan(IMP + "@lru_cache(maxsize=SIZE, typed=FLAG)\ndef f(x): return x\n")
        self.assertEqual(r["dynamic_skipped"], 2)
        self.assertEqual(r["findings"], [])

    def test_parse_error(self):
        r = scan("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")


class ContractTests(unittest.TestCase):
    def test_bad_input_and_empty(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"], "bad_input")

    def test_no_sites_never_clean(self):
        self.assertEqual(scan("x = 1\n")["verdict"], "no_sites")

    def test_test_exempt_opt_in(self):
        src = IMP + "@cache()\ndef f(x): return x\n"
        r = scan(src, path="tests/test_x.py")
        self.assertEqual(r["exempt_sources"], 1); self.assertEqual(r["verdict"], "no_sites")
        r = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(kinds(r), ["decorator_shape"])

    def test_identity_line_move_stable(self):
        a = scan(IMP + "@cache()\ndef f(x): return x\n")
        b = scan("\n\n\n" + IMP + "@cache()\ndef f(x): return x\n")
        self.assertEqual(identities(a), identities(b))

    def test_exclusions(self):
        src = IMP + "@cache()\ndef f(x): return x\n"
        ident = identities(scan(src))[0]
        r = scan(src, exclusions=[ident, "unused:thing"])
        self.assertEqual(r["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["unused:thing"])
        self.assertEqual(r["findings"], [])

    def test_ratchet(self):
        src = IMP + "@cache()\ndef f(x): return x\n"
        r = scan(src)
        self.assertEqual(check_ratchet([], r)["verdict"], "regression")
        self.assertEqual(check_ratchet(identities(r), r)["verdict"], "ok")
        unknown = scan("@cache\ndef f(x): return x\n")
        self.assertEqual(check_ratchet([], unknown)["verdict"], "unknown")
        self.assertEqual(check_ratchet("nope", r)["verdict"], "bad_input")

    def test_kinds_pinned(self):
        self.assertIn("async_cached", KINDS)
        self.assertEqual(len(KINDS), len(set(KINDS)))


if __name__ == "__main__":
    unittest.main()
