import unittest
from nomorals.agents.identical_branch import scan, ratchet

def one(src, **kw):
    return scan({"m.py": src}, **kw)
def kinds(src, **kw):
    return sorted(f["kind"] for f in one(src, **kw)["findings"])

class IdenticalBranch(unittest.TestCase):
    def test_seed_red_if_else(self):
        src = "def f(c):\n    if c:\n        return 1\n    else:\n        return 1\n"
        r = one(src)
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds(src), ["identical_if_arms"])
        self.assertIn("arms=0,1", r["findings"][0]["detail"])
        self.assertIn("condition_effect=pure",
                      r["findings"][0]["detail"])
    def test_seed_green(self):
        src = "def f(c):\n    if c:\n        return 1\n    else:\n        return 2\n"
        r = one(src)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["sites"], 1)
    def test_elif_duplicate_arm_indices(self):
        src = ("def f(c, d):\n    if c:\n        return 1\n"
               "    elif d:\n        return 2\n"
               "    else:\n        return 1\n")
        r = one(src)
        self.assertEqual(kinds(src), ["identical_if_arms"])
        self.assertIn("arms=0,2", r["findings"][0]["detail"])
    def test_all_three_arms_one_group(self):
        src = ("def f(c, d):\n    if c:\n        x = 1\n"
               "    elif d:\n        x = 1\n"
               "    else:\n        x = 1\n")
        r = one(src)
        self.assertEqual(len(r["findings"]), 1)
        self.assertIn("arms=0,1,2", r["findings"][0]["detail"])
    def test_two_duplicate_groups(self):
        src = ("def f(c, d, e):\n    if c:\n        x = 1\n"
               "    elif d:\n        x = 2\n"
               "    elif e:\n        x = 1\n"
               "    else:\n        x = 2\n")
        self.assertEqual(len(one(src)["findings"]), 2)
    def test_if_without_else_not_site(self):
        src = "def f(c):\n    if c:\n        return 1\n"
        r = one(src)
        self.assertEqual(r["status"], "no_sites")
        self.assertEqual(r["counts"]["sites"], 0)
    def test_elif_without_else_is_site(self):
        src = ("def f(c, d):\n    if c:\n        return 1\n"
               "    elif d:\n        return 1\n")
        self.assertEqual(kinds(src), ["identical_if_arms"])
    def test_condition_call_effect_named(self):
        src = ("def f():\n    if check():\n        return 1\n"
               "    else:\n        return 1\n")
        r = one(src)
        self.assertIn("condition_effect=possible",
                      r["findings"][0]["detail"])
    def test_condition_walrus_effect_named(self):
        src = ("def f(g):\n    if (x := g):\n        return 1\n"
               "    else:\n        return 1\n")
        self.assertIn("condition_effect=possible",
                      one(src)["findings"][0]["detail"])
    def test_pass_and_docstring_same_noop(self):
        src = ("def f(c):\n    if c:\n        pass\n"
               "    else:\n        'later'\n")
        self.assertEqual(kinds(src), ["identical_if_arms"])
    def test_noop_vs_real_safe(self):
        src = ("def f(c):\n    if c:\n        pass\n"
               "    else:\n        x = 1\n")
        self.assertEqual(one(src)["status"], "clean")
    def test_semantically_equal_syntactically_diff_safe(self):
        src = ("def f(c):\n    if c:\n        return 1\n"
               "    else:\n        return True\n")
        self.assertEqual(one(src)["status"], "clean")
    def test_multi_statement_body(self):
        src = ("def f(c):\n    if c:\n        x = 1\n        y = 2\n"
               "    else:\n        x = 1\n        y = 2\n")
        self.assertEqual(kinds(src), ["identical_if_arms"])
    def test_reordered_statements_safe(self):
        src = ("def f(c):\n    if c:\n        x = 1\n        y = 2\n"
               "    else:\n        y = 2\n        x = 1\n")
        self.assertEqual(one(src)["status"], "clean")
    def test_nested_if_counted_separately(self):
        src = ("def f(c, d):\n    if c:\n"
               "        if d:\n            return 1\n"
               "        else:\n            return 1\n"
               "    else:\n        return 2\n")
        r = one(src)
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(kinds(src), ["identical_if_arms"])
    def test_ternary_red(self):
        src = "def f(c):\n    return 1 if c else 1\n"
        self.assertEqual(kinds(src), ["identical_ternary_arms"])
    def test_ternary_green(self):
        src = "def f(c):\n    return 1 if c else 2\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_ternary_call_condition_effect(self):
        src = "def f():\n    return 'a' if check() else 'a'\n"
        self.assertIn("condition_effect=possible",
                      one(src)["findings"][0]["detail"])
    def test_nested_ternary(self):
        src = "x = (1 if a else 1) if b else 2\n"
        r = one(src)
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(kinds(src), ["identical_ternary_arms"])
    def test_match_red(self):
        src = ("def f(v):\n    match v:\n"
               "        case 1:\n            return 'a'\n"
               "        case 2:\n            return 'a'\n"
               "        case _:\n            return 'b'\n")
        r = one(src)
        self.assertEqual(kinds(src), ["identical_match_arms"])
        self.assertIn("arms=0,1", r["findings"][0]["detail"])
    def test_match_green(self):
        src = ("def f(v):\n    match v:\n"
               "        case 1:\n            return 'a'\n"
               "        case _:\n            return 'b'\n")
        self.assertEqual(one(src)["status"], "clean")
    def test_match_single_case_not_site(self):
        src = ("def f(v):\n    match v:\n"
               "        case _:\n            return 'a'\n")
        self.assertEqual(one(src)["status"], "no_sites")
    def test_match_capture_body_unknown(self):
        src = ("def f(v):\n    match v:\n"
               "        case [x]:\n            return x\n"
               "        case {'k': x}:\n            return x\n")
        r = one(src)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["status"], "unknown")
    def test_match_capture_unused_body_red(self):
        src = ("def f(v):\n    match v:\n"
               "        case [x]:\n            return 1\n"
               "        case (y,):\n            return 1\n")
        self.assertEqual(kinds(src), ["identical_match_arms"])
    def test_match_identical_pattern_capture_red(self):
        src = ("def f(v):\n    match v:\n"
               "        case [x]:\n            return x\n"
               "        case [x]:\n            return x\n")
        self.assertEqual(kinds(src), ["identical_match_arms"])
    def test_match_guard_walrus_unknown(self):
        src = ("def f(v):\n    match v:\n"
               "        case 1 if (x := v):\n            return x\n"
               "        case 2 if (x := v):\n            return x\n")
        # patterns differ, body reads guard-bound name
        self.assertEqual(one(src)["status"], "unknown")
    def test_except_red(self):
        src = ("def f():\n    try:\n        g()\n"
               "    except ValueError:\n        return None\n"
               "    except KeyError:\n        return None\n")
        self.assertEqual(kinds(src),
                         ["identical_except_handlers"])
    def test_except_green(self):
        src = ("def f():\n    try:\n        g()\n"
               "    except ValueError:\n        return 1\n"
               "    except KeyError:\n        return 2\n")
        self.assertEqual(one(src)["status"], "clean")
    def test_except_single_handler_not_site(self):
        src = ("def f():\n    try:\n        g()\n"
               "    except ValueError:\n        return 1\n")
        self.assertEqual(one(src)["status"], "no_sites")
    def test_except_bound_name_body_unknown(self):
        src = ("def f():\n    try:\n        g()\n"
               "    except ValueError as e:\n        return str(e)\n"
               "    except KeyError as e:\n        return str(e)\n")
        r = one(src)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["status"], "unknown")
    def test_except_bound_name_unused_red(self):
        src = ("def f():\n    try:\n        g()\n"
               "    except ValueError as e:\n        return None\n"
               "    except KeyError as e:\n        return None\n")
        self.assertEqual(kinds(src),
                         ["identical_except_handlers"])
    def test_except_identical_handler_bound_red(self):
        src = ("def f():\n    try:\n        g()\n"
               "    except ValueError as e:\n        return str(e)\n"
               "    except ValueError as e:\n        return str(e)\n")
        self.assertEqual(kinds(src),
                         ["identical_except_handlers"])
    def test_try_star_handlers(self):
        src = ("def f():\n    try:\n        g()\n"
               "    except* ValueError:\n        return None\n"
               "    except* KeyError:\n        return None\n")
        self.assertEqual(kinds(src),
                         ["identical_except_handlers"])
    def test_no_sites_never_clean(self):
        r = one("x = 1\n")
        self.assertEqual(r["status"], "no_sites")
    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"m.py": 3})["status"], "bad_input")
        self.assertEqual(
            one("x = 1 if a else 1\n", exclusions="abc")["status"],
            "bad_input")
    def test_parse_error_unknown(self):
        r = one("def f(:\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)
    def test_identity_stable_across_line_moves(self):
        a = "def f(c):\n    return 1 if c else 1\n"
        b = "\n\n\ndef f(c):\n    return 1 if c else 1\n"
        self.assertEqual(one(a)["findings"][0]["identity"],
                         one(b)["findings"][0]["identity"])
    def test_no_raw_source_in_finding(self):
        src = "def f(c):\n    return 'secret-value' if c else 'secret-value'\n"
        self.assertNotIn("secret-value", str(one(src)["findings"]))
    def test_duplicates_distinct_identities(self):
        src = ("def f(c):\n    return 1 if c else 1\n"
               "def g(c):\n    return 1 if c else 1\n")
        ids = [f["identity"] for f in one(src)["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)
    def test_same_function_twice_distinct(self):
        src = ("def f(c):\n    x = 1 if c else 1\n"
               "    y = 1 if c else 1\n    return x\n")
        ids = [f["identity"] for f in one(src)["findings"]]
        self.assertEqual(len(set(ids)), 2)
    def test_qualname(self):
        src = ("class A:\n    def m(self, c):\n"
               "        return 1 if c else 1\n")
        self.assertEqual(one(src)["findings"][0]["qualname"],
                         "A.m")
    def test_exempt_tests(self):
        src = "def f(c):\n    return 1 if c else 1\n"
        r = scan({"tests/test_x.py": src}, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["status"], "unknown")
        r2 = scan({"tests/test_x.py": src})
        self.assertEqual(r2["status"], "findings")
    def test_exclusions_counted_unused_named(self):
        src = "def f(c):\n    return 1 if c else 1\n"
        ident = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])
    def test_ratchet_ok_and_stale(self):
        src = "def f(c):\n    return 1 if c else 1\n"
        ident = one(src)["findings"][0]["identity"]
        r = ratchet(one(src), [ident, "stale00000"])
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["stale"], ["stale00000"])
    def test_ratchet_regression_falling_total(self):
        two = ("def f(c):\n    return 1 if c else 1\n"
               "def g(c):\n    return 2 if c else 2\n")
        base = [f["identity"] for f in one(two)["findings"]]
        changed = ("def f(c):\n    return 1 if c else 2\n"
                   "def g(c):\n    return 3 if c else 3\n")
        r = ratchet(one(changed), base)
        self.assertEqual(r["status"], "regression")
        self.assertEqual(len(r["new"]), 1)
    def test_ratchet_unknown_cannot_pass(self):
        self.assertEqual(ratchet(one("def f(:\n"), [])["status"],
                         "unknown")
        self.assertEqual(ratchet(one("x = 1\n"), [])["status"],
                         "unknown")
    def test_ratchet_bad_input(self):
        self.assertEqual(ratchet("nope", [])["status"], "bad_input")
        self.assertEqual(ratchet(one("x=1\n"), "abc")["status"],
                         "bad_input")
    def test_denominator_counts(self):
        src = ("def f(c, d):\n    x = 1 if c else 2\n"
               "    if d:\n        return 1\n"
               "    else:\n        return 1\n")
        r = one(src)
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["by_kind"], {"identical_if_arms": 1})
    def test_finding_plus_unknown_status_findings(self):
        src = ("def f(v, c):\n    x = 1 if c else 1\n"
               "    match v:\n"
               "        case [y]:\n            return y\n"
               "        case {'k': y}:\n            return y\n")
        r = one(src)
        self.assertEqual(r["status"], "findings")
        self.assertEqual(r["counts"]["unknown"], 1)

if __name__ == "__main__":
    unittest.main()
