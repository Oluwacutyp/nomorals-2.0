import unittest

from nomorals.agents.recursion_guard import ratchet, scan


def kinds(src, path="pkg/mod.py", **kw):
    result = scan({path: src}, **kw)
    return result, [f["kind"] for f in result["findings"]]


class RecursionGuardTests(unittest.TestCase):
    def test_seed_identical_args_red(self):
        result, found = kinds("def f(x):\n    return f(x)\n")
        self.assertEqual(result["status"], "findings")
        self.assertEqual(found, ["identical_args_self_recursion"])

    def test_seed_guarded_decreasing_green(self):
        result, found = kinds(
            "def f(x):\n    if x <= 0:\n        return 0\n"
            "    return f(x - 1)\n")
        self.assertEqual(result["status"], "clean")
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["safe"], 1)

    def test_guarded_identical_still_red(self):
        _, found = kinds(
            "def f(x):\n    if x:\n        return f(x)\n    return 0\n")
        self.assertEqual(found, ["identical_args_self_recursion"])

    def test_unguarded_decreasing_red(self):
        _, found = kinds("def f(x):\n    return f(x - 1)\n")
        self.assertEqual(found, ["unguarded_self_recursion"])

    def test_preceding_base_guard_green(self):
        result, _ = kinds(
            "def f(x):\n    if x == 0:\n        raise ValueError\n"
            "    return f(x - 1)\n")
        self.assertEqual(result["status"], "clean")

    def test_assert_guard_green(self):
        result, _ = kinds(
            "def f(x):\n    assert x > 0\n    if x == 1:\n"
            "        return 1\n    return f(x - 1)\n")
        self.assertEqual(result["status"], "clean")

    def test_no_base_case_if_else_red(self):
        _, found = kinds(
            "def f(x):\n    if x:\n        return f(x - 1)\n"
            "    return f(x - 2)\n")
        # Second call is base-guarded by the if-exit but the function
        # still has no non-recursive exit.
        self.assertEqual(found, ["no_base_case_self_recursion"] * 2)

    def test_fallthrough_base_green(self):
        result, _ = kinds(
            "def f(x):\n    if x:\n        f(x - 1)\n")
        self.assertEqual(result["status"], "clean")

    def test_ifexp_base_green(self):
        result, _ = kinds(
            "def f(x):\n    return f(x - 1) if x else 0\n")
        self.assertEqual(result["status"], "clean")

    def test_method_self_identical_red(self):
        _, found = kinds(
            "class C:\n    def m(self, x):\n        return self.m(x)\n")
        self.assertEqual(found, ["identical_args_self_recursion"])

    def test_method_guarded_green_and_other_receiver_unknown(self):
        result, found = kinds(
            "class C:\n    def walk(self, n):\n"
            "        if n:\n            self.walk(n - 1)\n"
            "        for c in self.children:\n            c.walk(n)\n")
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["safe"], 1)
        self.assertEqual(result["counts"]["unknown"], 1)
        self.assertEqual(result["status"], "unknown")

    def test_cls_and_classname_receivers(self):
        _, found = kinds(
            "class C:\n    @classmethod\n    def m(cls, x):\n"
            "        return cls.m(x)\n"
            "    @staticmethod\n    def s(x):\n        return C.s(x)\n")
        self.assertEqual(found, ["identical_args_self_recursion"] * 2)

    def test_keyword_and_star_identical(self):
        _, found = kinds(
            "def f(x, *, y):\n    return f(x, y=y)\n"
            "def g(*args, **kw):\n    return g(*args, **kw)\n")
        self.assertEqual(found, ["identical_args_self_recursion"] * 2)

    def test_rebound_param_defeats_identical(self):
        result, found = kinds(
            "def f(x):\n    x = x - 1\n    if x:\n"
            "        return f(x)\n    return 0\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "clean")

    def test_shadowed_name_unknown(self):
        result, found = kinds(
            "def f(x, f=None):\n    return f(x)\n")
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["unknown"], 1)

    def test_duplicate_definition_unknown(self):
        result, _ = kinds(
            "def f(x):\n    return f(x)\n"
            "def f(x):\n    return x\n")
        self.assertEqual(result["counts"]["unknown"], 1)
        self.assertEqual(result["findings"], [])

    def test_dynamic_getattr_unknown(self):
        result, _ = kinds(
            "class C:\n    def m(self, x):\n"
            "        return getattr(self, 'm')(x)\n")
        self.assertEqual(result["counts"]["unknown"], 1)

    def test_lambda_self_call_unknown(self):
        result, _ = kinds("f = lambda x: f(x - 1) if x else 0\n")
        self.assertEqual(result["counts"]["sites"], 1)
        self.assertEqual(result["counts"]["unknown"], 1)

    def test_recursion_error_guard_safe_counted(self):
        result, found = kinds(
            "def f(x):\n    try:\n        return f(x)\n"
            "    except RecursionError:\n        return 0\n")
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["recursion_error_guard"], 1)
        self.assertEqual(result["status"], "clean")

    def test_memoized_safe_counted_not_rescue(self):
        result, _ = kinds(
            "from functools import lru_cache\n@lru_cache\n"
            "def f(x):\n    return f(x - 1) if x else 0\n")
        self.assertEqual(result["counts"]["memoized"], 1)
        _, found = kinds(
            "from functools import cache\n@cache\n"
            "def f(x):\n    return f(x)\n")
        self.assertEqual(found, ["identical_args_self_recursion"])

    def test_async_and_nested_and_generator(self):
        result, found = kinds(
            "async def f(x):\n    return await f(x)\n"
            "def outer():\n    def inner(x):\n"
            "        return inner(x - 1) if x else 0\n"
            "    return inner\n"
            "def gen(x):\n    if x:\n        yield from gen(x - 1)\n")
        self.assertEqual(found, ["identical_args_self_recursion"])
        self.assertEqual(result["counts"]["functions"], 4)
        self.assertEqual(result["counts"]["recursive_functions"], 3)
        self.assertEqual(result["counts"]["safe"], 2)

    def test_identity_stable_across_line_moves(self):
        a, _ = kinds("def f(x):\n    return f(x)\n")
        b, _ = kinds("\n\n\ndef f(x):\n    return f(x)\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertNotEqual(a["findings"][0]["line"],
                            b["findings"][0]["line"])

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"a.py": "def f(:\n"})["status"],
                         "unknown")
        result, _ = kinds("def f(x):\n    return x + 1\n")
        self.assertEqual(result["status"], "no_sites")
        self.assertEqual(result["counts"]["functions"], 1)

    def test_exempt_tests_and_exclusions(self):
        src = "def f(x):\n    return f(x)\n"
        result = scan({"tests/test_x.py": src}, exempt_tests=True)
        self.assertEqual(result["counts"]["exempt_tests"], 1)
        self.assertEqual(result["status"], "unknown")
        first, _ = kinds(src)
        identity = first["findings"][0]["identity"]
        excluded, _ = kinds(src, exclusions=[identity, "unused:id"])
        self.assertEqual(excluded["findings"], [])
        self.assertEqual(excluded["counts"]["excluded"], 1)
        self.assertEqual(excluded["unused_exclusions"], ["unused:id"])

    def test_ratchet_tighten_only(self):
        result, _ = kinds("def f(x):\n    return f(x)\n")
        identity = result["findings"][0]["identity"]
        self.assertEqual(ratchet(result, [identity])["status"], "ok")
        regression = ratchet(result, ["stale:one", "stale:two"])
        self.assertEqual(regression["status"], "regression")
        self.assertEqual(regression["new"], [identity])
        unknown, _ = kinds("def f(x, f=None):\n    return f(x)\n")
        self.assertEqual(ratchet(unknown, [])["status"], "unknown")
        self.assertEqual(ratchet(result, "bad")["status"], "bad_input")


if __name__ == "__main__":
    unittest.main()
