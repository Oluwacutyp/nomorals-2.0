import unittest

from nomorals.agents.redundant_else import ratchet, scan


def kinds(src, path="pkg/mod.py", **kw):
    result = scan({path: src}, **kw)
    return result, [f["kind"] for f in result["findings"]]


class RedundantElseTests(unittest.TestCase):
    def test_seed_red_else_after_return(self):
        result, found = kinds(
            "def f(c):\n    if c:\n        return 1\n"
            "    else:\n        return 2\n")
        self.assertEqual(found, ["else_after_return"])
        self.assertEqual(result["status"], "findings")

    def test_seed_green_no_else(self):
        result, found = kinds(
            "def f(c):\n    if c:\n        return 1\n    return 2\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "no_sites")

    def test_elif_after_return(self):
        result, found = kinds(
            "def f(c, d):\n    if c:\n        return 1\n"
            "    elif d:\n        return 2\n    return 3\n")
        self.assertEqual(found, ["else_after_return"])
        self.assertEqual(result["findings"][0]["detail"], "elif")

    def test_else_after_raise(self):
        _, found = kinds(
            "def f(c):\n    if c:\n        raise ValueError\n"
            "    else:\n        x = 1\n    return x\n")
        self.assertEqual(found, ["else_after_raise"])

    def test_else_after_break_and_continue(self):
        _, found = kinds(
            "def f(xs):\n    for x in xs:\n        if x:\n"
            "            break\n        else:\n            y = 1\n"
            "        if y:\n            continue\n"
            "        else:\n            z = 2\n")
        self.assertEqual(sorted(found),
                         ["else_after_break", "else_after_continue"])

    def test_conditional_return_safe(self):
        result, found = kinds(
            "def f(c, d):\n    if c:\n        if d:\n"
            "            return 1\n    else:\n        return 2\n"
            "    return 3\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "clean")
        self.assertEqual(result["counts"]["safe"], 1)

    def test_both_arms_terminate_mixed(self):
        result, found = kinds(
            "def f(c, d):\n    if c:\n        if d:\n"
            "            return 1\n        else:\n"
            "            raise ValueError\n    else:\n"
            "        return 2\n")
        self.assertIn("else_after_return", found)
        details = [f["detail"] for f in result["findings"]]
        self.assertTrue(any("mixed" in d for d in details))

    def test_loop_else_unreachable_break(self):
        _, found = kinds(
            "def f(xs):\n    for x in xs:\n        break\n"
            "    else:\n        y = 1\n    return y\n")
        self.assertEqual(found, ["loop_else_unreachable"])

    def test_loop_else_safe_normal_and_continue(self):
        result, found = kinds(
            "def f(xs):\n    for x in xs:\n        print(x)\n"
            "    else:\n        y = 1\n"
            "    for x in xs:\n        continue\n"
            "    else:\n        z = 2\n    return y\n")
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["safe"], 2)

    def test_loop_else_mixed_break_continue_safe(self):
        result, found = kinds(
            "def f(xs, c):\n    for x in xs:\n        if c:\n"
            "            break\n        else:\n"
            "            continue\n    else:\n        y = 1\n")
        self.assertNotIn("loop_else_unreachable", found)
        self.assertEqual(result["counts"]["safe"], 1)

    def test_try_else_unreachable(self):
        _, found = kinds(
            "def f():\n    try:\n        return 1\n"
            "    except ValueError:\n        return 2\n"
            "    else:\n        return 3\n")
        self.assertEqual(found, ["try_else_unreachable"])

    def test_try_else_safe(self):
        result, found = kinds(
            "def f():\n    try:\n        x = g()\n"
            "    except ValueError:\n        x = 2\n"
            "    else:\n        x = 3\n    return x\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "clean")

    def test_with_and_try_termination(self):
        _, found = kinds(
            "def f(c):\n    if c:\n        with open('x') as fh:\n"
            "            return fh.read()\n    else:\n"
            "        return ''\n")
        self.assertEqual(found, ["else_after_return"])

    def test_match_wildcard_terminates(self):
        _, found = kinds(
            "def f(c, v):\n    if c:\n        match v:\n"
            "            case 1:\n                return 1\n"
            "            case _:\n                return 2\n"
            "    else:\n        return 3\n")
        self.assertEqual(found, ["else_after_return"])

    def test_match_no_wildcard_safe(self):
        result, found = kinds(
            "def f(c, v):\n    if c:\n        match v:\n"
            "            case 1:\n                return 1\n"
            "    else:\n        return 3\n    return 4\n")
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["safe"], 1)

    def test_nested_def_does_not_terminate(self):
        result, found = kinds(
            "def f(c):\n    if c:\n        def g():\n"
            "            return 1\n    else:\n        return 2\n"
            "    return g()\n")
        self.assertEqual(found, [])
        self.assertEqual(result["counts"]["safe"], 1)

    def test_exit_call_unknown(self):
        result, found = kinds(
            "import sys\ndef f(c):\n    if c:\n        sys.exit(1)\n"
            "    else:\n        return 2\n")
        self.assertEqual(found, [])
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["counts"]["unknown"], 1)

    def test_assert_false_unknown(self):
        result, _ = kinds(
            "def f(c):\n    if c:\n        assert False\n"
            "    else:\n        return 2\n")
        self.assertEqual(result["status"], "unknown")

    def test_identity_stable_across_line_moves(self):
        src = ("def f(c):\n    if c:\n        return 1\n"
               "    else:\n        return 2\n")
        a = scan({"pkg/mod.py": src})["findings"][0]["identity"]
        b = scan({"pkg/mod.py": "\n\n\n" + src})["findings"][0][
            "identity"]
        self.assertEqual(a, b)

    def test_duplicates_distinct(self):
        src = ("def f(c):\n    if c:\n        return 1\n"
               "    else:\n        x = 1\n"
               "    if c:\n        return 2\n"
               "    else:\n        x = 2\n    return x\n")
        result = scan({"pkg/mod.py": src})
        ids = [f["identity"] for f in result["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_bad_input_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"a.py": 3})["status"], "bad_input")
        self.assertEqual(
            scan({"a.py": "x=1\n"}, exclusions="x")["status"],
            "bad_input")

    def test_parse_error_unknown(self):
        result = scan({"pkg/mod.py": "def f(:\n"})
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["counts"]["unknown"], 1)

    def test_exempt_tests_opt_in(self):
        src = ("def test_f(c):\n    if c:\n        return 1\n"
               "    else:\n        return 2\n")
        plain = scan({"tests/test_x.py": src})
        self.assertEqual(len(plain["findings"]), 1)
        exempt = scan({"tests/test_x.py": src}, exempt_tests=True)
        self.assertEqual(exempt["counts"]["exempt_tests"], 1)
        self.assertEqual(exempt["status"], "unknown")

    def test_exclusions_counted_unused_named(self):
        src = ("def f(c):\n    if c:\n        return 1\n"
               "    else:\n        return 2\n")
        identity = scan({"pkg/mod.py": src})["findings"][0][
            "identity"]
        result = scan({"pkg/mod.py": src},
                      exclusions=[identity, "deadbeef00"])
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["counts"]["excluded"], 1)
        self.assertEqual(result["unused_exclusions"], ["deadbeef00"])
        self.assertEqual(result["status"], "clean")

    def test_ratchet_ok_and_regression(self):
        src = ("def f(c):\n    if c:\n        return 1\n"
               "    else:\n        return 2\n")
        result = scan({"pkg/mod.py": src})
        identity = result["findings"][0]["identity"]
        self.assertEqual(ratchet(result, [identity])["status"], "ok")
        self.assertEqual(ratchet(result, [])["status"],
                         "regression")

    def test_ratchet_falling_total_still_regression(self):
        two = ("def f(c):\n    if c:\n        return 1\n"
               "    else:\n        x = 1\n"
               "    if c:\n        return 2\n"
               "    else:\n        x = 2\n    return x\n")
        baseline = [f["identity"]
                    for f in scan({"pkg/mod.py": two})["findings"]]
        one_new = ("def g(c):\n    if c:\n        return 9\n"
                   "    else:\n        return 8\n")
        result = scan({"pkg/mod.py": one_new})
        verdict = ratchet(result, baseline)
        self.assertEqual(verdict["status"], "regression")
        self.assertEqual(len(verdict["stale"]), 2)

    def test_ratchet_unknown_cannot_pass(self):
        result = scan({"pkg/mod.py": "def f(:\n"})
        self.assertEqual(ratchet(result, [])["status"], "unknown")
        self.assertEqual(ratchet(result, "x")["status"],
                         "bad_input")
        self.assertEqual(ratchet({}, [])["status"], "bad_input")

    def test_denominator_counts_sites(self):
        result, _ = kinds(
            "def f(c, d):\n    if c:\n        return 1\n"
            "    else:\n        x = 1\n"
            "    if d:\n        x = 2\n    else:\n        x = 3\n"
            "    return x\n")
        self.assertEqual(result["counts"]["sites"], 2)
        self.assertEqual(result["counts"]["safe"], 1)
        self.assertEqual(result["by_kind"],
                         {"else_after_return": 1})


if __name__ == "__main__":
    unittest.main()
