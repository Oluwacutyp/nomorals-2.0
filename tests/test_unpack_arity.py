import unittest

from nomorals.agents.unpack_arity import ratchet, scan


def kinds(src, path="pkg/mod.py", **kw):
    result = scan({path: src}, **kw)
    return result, [f["kind"] for f in result["findings"]]


class UnpackArityTests(unittest.TestCase):
    def test_seed_too_many_red(self):
        result, found = kinds("a, b = (1, 2, 3)\n")
        self.assertEqual(result["status"], "findings")
        self.assertEqual(found, ["unpack_too_many_values"])

    def test_seed_exact_green(self):
        result, found = kinds("a, b = (1, 2)\n")
        self.assertEqual(result["status"], "clean")
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["safe"], 1)
        self.assertEqual(result["counts"]["sites"], 1)

    def test_too_few_and_single_target(self):
        _, found = kinds("a, b = (1,)\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        _, found = kinds("a, = (1, 2)\n")
        self.assertEqual(found, ["unpack_too_many_values"])

    def test_starred_target_minimum(self):
        result, found = kinds("a, *b, c = (1, 2)\n")
        self.assertEqual(result["status"], "clean")
        self.assertEqual(result["counts"]["starred"], 1)
        _, found = kinds("a, *b, c = (1,)\n")
        self.assertEqual(found, ["unpack_too_few_values"])

    def test_starred_rhs_bounds(self):
        _, found = kinds("a, b = (*x, 1, 2, 3)\n")
        self.assertEqual(found, ["unpack_too_many_values"])
        result, found = kinds("a, b = (*x, 1)\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["counts"]["unknown"], 1)

    def test_string_bytes_dict_set_literals(self):
        _, found = kinds("a, b = 'xyz'\n")
        self.assertEqual(found, ["unpack_too_many_values"])
        result, _ = kinds("a, b = b'xy'\n")
        self.assertEqual(result["status"], "clean")
        # Duplicate keys/elements shrink the provable length.
        _, found = kinds("a, b = {1: 'x', 1: 'y'}\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        _, found = kinds("a, b = {1, 1}\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        result, _ = kinds("a, b = {'x': 1, 'y': 2}\n")
        self.assertEqual(result["status"], "clean")

    def test_non_literal_keys_unknown(self):
        result, found = kinds("a, b = {x, y}\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "unknown")
        result, _ = kinds("a, b = {**d, 'x': 1}\n")
        self.assertEqual(result["status"], "unknown")

    def test_non_iterable_literal(self):
        _, found = kinds("a, b = 1\n")
        self.assertEqual(found, ["unpack_non_iterable_literal"])
        _, found = kinds("a, b = None\n")
        self.assertEqual(found, ["unpack_non_iterable_literal"])
        _, found = kinds("for a, b in [1, (2, 3)]:\n    pass\n")
        self.assertEqual(found, ["unpack_non_iterable_literal"])

    def test_nested_targets(self):
        result, found = kinds("a, (b, c) = (1, (2,))\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        self.assertEqual(result["counts"]["nested"], 1)
        result, _ = kinds("a, (b, c) = (1, (2, 3))\n")
        self.assertEqual(result["status"], "clean")
        self.assertEqual(result["counts"]["safe"], 1)
        _, found = kinds("a, (b, c) = (1, 2)\n")
        self.assertEqual(found, ["unpack_non_iterable_literal"])

    def test_for_literal_elements(self):
        result, found = kinds(
            "for a, b in [(1, 2), (3,)]:\n    pass\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        self.assertEqual(result["counts"]["sites"], 2)
        self.assertEqual(result["counts"]["safe"], 1)
        result, _ = kinds("for a, b in []:\n    pass\n")
        self.assertEqual(result["status"], "clean")
        self.assertEqual(result["counts"]["sites"], 1)

    def test_comprehension_target(self):
        _, found = kinds("x = [a for a, b in [(1, 2, 3)]]\n")
        self.assertEqual(found, ["unpack_too_many_values"])
        result, _ = kinds("x = [a for a, b in [(1, 2)]]\n")
        self.assertEqual(result["status"], "clean")

    def test_range_and_shadowed_builtin(self):
        _, found = kinds("a, b = range(3)\n")
        self.assertEqual(found, ["unpack_too_many_values"])
        result, _ = kinds("a, b = range(10, 0, -5)\n")
        self.assertEqual(result["status"], "clean")
        result, found = kinds(
            "def f(range):\n    a, b = range(3)\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "unknown")

    def test_enumerate_zip_homogeneous(self):
        result, _ = kinds("for i, v in enumerate(xs):\n    pass\n")
        self.assertEqual(result["status"], "clean")
        _, found = kinds("for a, b, c in zip(xs, ys):\n    pass\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        _, found = kinds("a, b, c = zip((1, 2), xs)\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        result, _ = kinds("a, b = zip((1, 2), (3, 4, 5))\n")
        self.assertEqual(result["status"], "clean")

    def test_concat_repeat_and_conversions(self):
        _, found = kinds("a, b = (1,) + (2, 3)\n")
        self.assertEqual(found, ["unpack_too_many_values"])
        _, found = kinds("a, b = (1,) * 3\n")
        self.assertEqual(found, ["unpack_too_many_values"])
        _, found = kinds("a, b = list((1, 2, 3))\n")
        self.assertEqual(found, ["unpack_too_many_values"])
        _, found = kinds("a, b = set((1, 1))\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        result, _ = kinds("a, b = sorted((2, 1))\n")
        self.assertEqual(result["status"], "clean")

    def test_dict_views_and_split(self):
        _, found = kinds("a, b = {'x': 1}.items()\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        result, _ = kinds(
            "for k, v in {'x': 1, 'y': 2}.items():\n    pass\n")
        self.assertEqual(result["status"], "clean")
        _, found = kinds("a, b, c = 'x,y'.split(',')\n")
        self.assertEqual(found, ["unpack_too_few_values"])
        result, _ = kinds("a, b = 'x,y'.split(',')\n")
        self.assertEqual(result["status"], "clean")

    def test_unprovable_rhs_is_not_a_site(self):
        result, found = kinds("a, b = f()\nc, d = pair\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "no_sites")
        self.assertEqual(result["counts"]["sites"], 0)
        result, _ = kinds("a, b = b, a\n")
        self.assertEqual(result["status"], "clean")

    def test_conditional_branches(self):
        result, found = kinds("a, b = (1, 2) if c else (1,)\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "unknown")
        result, _ = kinds("a, b = (1, 2) if c else (3, 4)\n")
        self.assertEqual(result["status"], "clean")

    def test_multiple_targets_and_qualname(self):
        result, found = kinds(
            "def f():\n    a, b = c, d = (1,)\n")
        self.assertEqual(found, ["unpack_too_few_values"] * 2)
        self.assertEqual(result["counts"]["sites"], 2)
        self.assertTrue(all(
            f["qualname"] == "f" for f in result["findings"]))

    def test_identity_stable_across_line_moves(self):
        first, _ = kinds("a, b = (1, 2, 3)\n")
        second, _ = kinds("\n\n\na, b = (1, 2, 3)\n")
        self.assertEqual(first["findings"][0]["identity"],
                         second["findings"][0]["identity"])
        dup, _ = kinds("a, b = (1, 2, 3)\na, b = (1, 2, 3)\n")
        identities = [f["identity"] for f in dup["findings"]]
        self.assertEqual(len(set(identities)), 2)

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({"a.py": 1})["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        result, _ = kinds("a, b = (\n")
        self.assertEqual(result["status"], "unknown")
        result, _ = kinds("x = 1\n")
        self.assertEqual(result["status"], "no_sites")

    def test_exempt_tests_opt_in(self):
        src = "a, b = (1, 2, 3)\n"
        result, found = kinds(src, path="tests/test_x.py")
        self.assertEqual(found, ["unpack_too_many_values"])
        result, found = kinds(src, path="tests/test_x.py",
                              exempt_tests=True)
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["exempt_tests"], 1)

    def test_exclusions_counted_and_unused_named(self):
        src = "a, b = (1, 2, 3)\n"
        first, _ = kinds(src)
        identity = first["findings"][0]["identity"]
        result, found = kinds(src, exclusions=[identity, "bogus"])
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["excluded"], 1)
        self.assertEqual(result["unused_exclusions"], ["bogus"])

    def test_ratchet_pass_and_regression(self):
        clean, _ = kinds("a, b = (1, 2)\n")
        self.assertEqual(ratchet(clean, [])["status"], "ok")
        bad, _ = kinds("a, b = (1, 2, 3)\n")
        identity = bad["findings"][0]["identity"]
        self.assertEqual(ratchet(bad, [identity])["status"], "ok")
        self.assertEqual(ratchet(bad, [])["status"], "regression")

    def test_ratchet_falling_total_still_regression(self):
        before, _ = kinds("a, b = (1, 2, 3)\nc, d = (1,)\n")
        baseline = [f["identity"] for f in before["findings"]]
        after, _ = kinds("e, f = (1, 2, 3)\n")
        result = ratchet(after, baseline)
        self.assertEqual(result["status"], "regression")
        self.assertEqual(len(result["new"]), 1)
        self.assertEqual(len(result["stale"]), 2)

    def test_ratchet_unknown_and_bad_baseline(self):
        unknown, _ = kinds("a, b = (*x, 1)\n")
        self.assertEqual(ratchet(unknown, [])["status"], "unknown")
        clean, _ = kinds("a, b = (1, 2)\n")
        self.assertEqual(ratchet(clean, "nope")["status"],
                         "bad_input")
        self.assertEqual(ratchet("nope", [])["status"], "bad_input")

    def test_denominator_counts(self):
        result, _ = kinds(
            "a, b = (1, 2)\nc, d = (1,)\ne, f = g()\n"
            "for h, i in [(1, 2), (3, 4)]:\n    pass\n")
        self.assertEqual(result["counts"]["sites"], 4)
        self.assertEqual(result["counts"]["safe"], 3)
        self.assertEqual(result["by_kind"],
                         {"unpack_too_few_values": 1})


if __name__ == "__main__":
    unittest.main()
