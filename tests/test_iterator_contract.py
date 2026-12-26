import unittest
from nomorals.agents.iterator_contract import scan, check_ratchet

def kinds(src, **kw):
    r = scan({"m.py": src}, **kw)
    return r, [f["kind"] for f in r["findings"]]

class T(unittest.TestCase):
    def test_next_without_iter(self):
        _, k = kinds("class A:\n def __next__(self): return 1\n")
        self.assertEqual(k, ["next_without_iter"])
    def test_anext_without_aiter(self):
        _, k = kinds("class A:\n async def __anext__(self): raise StopAsyncIteration\n")
        self.assertEqual(k, ["next_without_iter"])
    def test_complete_pair_safe(self):
        r, k = kinds("class A:\n def __iter__(self): return self\n def __next__(self): return 1\n")
        self.assertEqual(k, []); self.assertEqual(r["safe"]["complete_pair"], 1); self.assertEqual(r["verdict"], "clean")
    def test_async_pair_safe(self):
        r, k = kinds("class A:\n def __aiter__(self): return self\n async def __anext__(self): raise StopAsyncIteration\n")
        self.assertEqual(k, []); self.assertEqual(r["safe"]["async_pair"], 1)
    def test_iterable_only_safe(self):
        r, k = kinds("class A:\n def __iter__(self): return iter([1])\n")
        self.assertEqual(k, []); self.assertEqual(r["safe"]["iterable_only"], 1)
    def test_iter_self_without_next(self):
        _, k = kinds("class A:\n def __iter__(self): return self\n")
        self.assertEqual(k, ["iter_returns_self_without_next"])
    def test_aiter_self_without_anext(self):
        _, k = kinds("class A:\n def __aiter__(self): return self\n")
        self.assertEqual(k, ["iter_returns_self_without_next"])
    def test_iter_returns_literal(self):
        _, k = kinds("class A:\n def __iter__(self): return 42\n")
        self.assertEqual(k, ["iter_returns_non_iterator"])
    def test_iter_returns_list_literal(self):
        _, k = kinds("class A:\n def __iter__(self): return [1]\n")
        self.assertEqual(k, ["iter_returns_non_iterator"])
    def test_iter_arity_extra(self):
        _, k = kinds("class A:\n def __iter__(self, x): return self\n def __next__(self): return 1\n")
        self.assertIn("iterator_arity", k)
    def test_next_arity_extra(self):
        _, k = kinds("class A:\n def __iter__(self): return self\n def __next__(self, x): return 1\n")
        self.assertIn("iterator_arity", k)
    def test_arity_default_ok(self):
        _, k = kinds("class A:\n def __iter__(self, x=None): return self\n def __next__(self): return 1\n")
        self.assertEqual(k, [])
    def test_arity_varargs_ok(self):
        _, k = kinds("class A:\n def __iter__(self, *a): return self\n def __next__(self): return 1\n")
        self.assertEqual(k, [])
    def test_arity_kwonly_required(self):
        _, k = kinds("class A:\n def __iter__(self, *, x): return self\n def __next__(self): return 1\n")
        self.assertIn("iterator_arity", k)
    def test_arity_no_receiver(self):
        _, k = kinds("class A:\n def __iter__(): return iter([])\n")
        self.assertIn("iterator_arity", k)
    def test_staticmethod_zero_ok(self):
        _, k = kinds("class A:\n @staticmethod\n def __iter__(): return iter([1])\n")
        self.assertEqual(k, [])
    def test_staticmethod_receiver_bad(self):
        _, k = kinds("class A:\n @staticmethod\n def __iter__(self): return iter([1])\n")
        self.assertIn("iterator_arity", k)
    def test_classmethod_ok(self):
        _, k = kinds("class A:\n @classmethod\n def __iter__(cls): return iter([1])\n")
        self.assertEqual(k, [])
    def test_async_iter(self):
        _, k = kinds("class A:\n async def __iter__(self): return self\n def __next__(self): return 1\n")
        self.assertIn("async_iterator", k)
    def test_async_next(self):
        _, k = kinds("class A:\n def __iter__(self): return self\n async def __next__(self): return 1\n")
        self.assertIn("async_iterator", k)
    def test_async_aiter(self):
        _, k = kinds("class A:\n async def __aiter__(self): return self\n async def __anext__(self): raise StopAsyncIteration\n")
        self.assertIn("async_iterator", k)
    def test_plain_anext_not_judged(self):
        _, k = kinds("class A:\n def __aiter__(self): return self\n def __anext__(self): return coro()\n")
        self.assertEqual(k, [])
    def test_duplicate(self):
        _, k = kinds("class A:\n def __iter__(self): return iter([1])\n def __iter__(self): return iter([2])\n")
        self.assertIn("duplicate_iterator", k)
    def test_overwritten_none(self):
        _, k = kinds("class A:\n def __iter__(self): return self\n def __next__(self): return 1\n __next__ = None\n")
        self.assertIn("iterator_overwritten", k)
    def test_overwritten_name_unknown(self):
        r, k = kinds("class A:\n def __iter__(self): return iter([1])\n __next__ = other\n")
        self.assertNotIn("iterator_overwritten", k); self.assertGreater(r["unknown"], 0)
    def test_unknown_base_pair_unknown(self):
        r, k = kinds("class A(Base):\n def __next__(self): return 1\n")
        self.assertEqual(k, []); self.assertGreater(r["unknown"], 0); self.assertEqual(r["verdict"], "unknown")
    def test_object_base_next_without_iter(self):
        _, k = kinds("class A(object):\n def __next__(self): return 1\n")
        self.assertEqual(k, ["next_without_iter"])
    def test_same_source_base_supplies_iter(self):
        src = ("class B:\n def __iter__(self): return self\n def __next__(self): return 1\n"
               "class A(B):\n def __next__(self): return 2\n")
        _, k = kinds(src); self.assertEqual(k, [])
    def test_same_source_base_supplies_next(self):
        src = ("class B:\n def __iter__(self): return self\n def __next__(self): return 1\n"
               "class A(B):\n def __iter__(self): return self\n")
        _, k = kinds(src); self.assertEqual(k, [])
    def test_unknown_decorator_unknown(self):
        r, k = kinds("class A:\n @mystery\n def __iter__(self): return iter([1])\n")
        self.assertGreater(r["unknown"], 0)
    def test_conditional_unknown(self):
        r, k = kinds("class A:\n if FLAG:\n  def __next__(self): return 1\n")
        self.assertGreater(r["unknown"], 0)
    def test_nested_class(self):
        _, k = kinds("class Outer:\n class Inner:\n  def __next__(self): return 1\n")
        self.assertEqual(k, ["next_without_iter"])
    def test_no_sites(self):
        r, _ = kinds("x = 1\n"); self.assertEqual(r["verdict"], "no_sites")
    def test_parse_unknown(self):
        r = scan({"m.py": "class A(:\n"}); self.assertEqual(r["verdict"], "unknown")
    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"m.py": 3})["verdict"], "bad_input")
    def test_empty(self):
        self.assertEqual(scan({})["verdict"], "no_sources")
    def test_identity_line_move_stable(self):
        a = scan({"m.py": "class A:\n def __next__(self): return 1\n"})
        b = scan({"m.py": "\n\nclass A:\n def __next__(self): return 1\n"})
        self.assertEqual(a["findings"][0]["id"], b["findings"][0]["id"])
    def test_duplicates_distinct(self):
        r = scan({"m.py": "class A:\n def __next__(self): return 1\nclass B:\n def __next__(self): return 1\n"})
        self.assertEqual(len({f["id"] for f in r["findings"]}), 2)
    def test_exempt_tests(self):
        r = scan({"tests/test_x.py": "class A:\n def __next__(self): return 1\n"}, exempt_tests=True)
        self.assertEqual(r["exempted"], 1); self.assertEqual(r["findings"], [])
    def test_exclusion_used_and_unused(self):
        src = "class A:\n def __next__(self): return 1\n"
        r = scan({"m.py": src}, exclusions=("m.py:A:next_without_iter", "nope"))
        self.assertEqual(r["findings"], []); self.assertEqual(r["exclusions_unused"], ["nope"])
    def test_findings_block_clean_with_unknown(self):
        r = scan({"m.py": "class A:\n def __next__(self): return 1\n", "n.py": "class B(:\n"})
        self.assertEqual(r["verdict"], "findings"); self.assertGreater(r["unknown"], 0)
    def test_ratchet_ok(self):
        r = scan({"m.py": "class A:\n def __next__(self): return 1\n"})
        out = check_ratchet([r["findings"][0]["id"]], r)
        self.assertTrue(out["passed"])
    def test_ratchet_regression_falling_total(self):
        base = scan({"m.py": "class A:\n def __next__(self): return 1\nclass B:\n def __next__(self): return 1\n"})
        cur = scan({"m.py": "class C:\n def __next__(self): return 1\n"})
        out = check_ratchet([f["id"] for f in base["findings"]], cur)
        self.assertFalse(out["passed"]); self.assertEqual(out["verdict"], "regression")
    def test_ratchet_unknown_scan_cannot_pass(self):
        out = check_ratchet([], scan({"m.py": "class B(:\n"}))
        self.assertFalse(out["passed"])
    def test_denominator_sites(self):
        r = scan({"m.py": "class A:\n def __iter__(self): return iter([])\nclass B:\n pass\n"})
        self.assertEqual(r["sites"], 1)

if __name__ == "__main__":
    unittest.main()
