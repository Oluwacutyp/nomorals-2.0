import unittest

from nomorals.agents.implicit_concat import ratchet, scan


def src(body):
    return {"mod.py": body}


def kinds(result):
    return [f["kind"] for f in result["findings"]]


SEED_RED = 'NAMES = ["alpha" "beta", "gamma"]\n'
SEED_GREEN = 'NAMES = ["alpha", "beta", "gamma"]\n'


class TestImplicitConcat(unittest.TestCase):
    def test_seed_red_collection(self):
        r = scan(src(SEED_RED))
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds(r),
                         ["implicit_concat_in_collection"])
        self.assertIn("list:2_literals:",
                      r["findings"][0]["detail"])
        self.assertNotIn("alpha", r["findings"][0]["detail"])

    def test_seed_green_commas(self):
        r = scan(src(SEED_GREEN))
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["sites"], 3)
        self.assertEqual(r["counts"]["safe"], 3)

    def test_call_trap(self):
        r = scan(src('send("alpha" "beta", urgent)\n'))
        self.assertEqual(kinds(r), ["implicit_concat_in_call"])

    def test_tuple_set_dict(self):
        for body in ('x = ("a" "b", "c")\n',
                     'x = {"a" "b", "c"}\n',
                     'x = {"a" "b": 1, "c": 2}\n',
                     'x = {"k": "a" "b", "c": 2}\n'):
            self.assertEqual(
                kinds(scan(src(body))),
                ["implicit_concat_in_collection"], body)

    def test_literal_subscript(self):
        r = scan(src('x: Literal["a" "b"]\n'))
        self.assertEqual(kinds(r),
                         ["implicit_concat_in_collection"])
        self.assertIn("literal:", r["findings"][0]["detail"])

    def test_match_sequence(self):
        r = scan(src('match v:\n    case ["a" "b", "c"]:\n'
                     '        pass\n'))
        self.assertEqual(kinds(r),
                         ["implicit_concat_in_collection"])

    def test_fstring_and_bytes_and_raw(self):
        for body in ('x = [f"a{v}" "b", "c"]\n',
                     'x = [b"a" b"b", b"c"]\n',
                     'x = [r"a" "b", "c"]\n',
                     'x = ["a" f"b{v}", "c"]\n'):
            self.assertEqual(len(scan(src(body))["findings"]), 1,
                             body)

    def test_three_literals_one_finding(self):
        r = scan(src('x = ["a" "b" "c", "d"]\n'))
        self.assertEqual(len(r["findings"]), 1)
        self.assertIn("3_literals", r["findings"][0]["detail"])

    def test_multiline_comment_between(self):
        r = scan(src('x = [\n    "a"  # note\n    "b",\n'
                     '    "c"]\n'))
        self.assertEqual(len(r["findings"]), 1)

    def test_single_element_deliberate(self):
        r = scan(src('x = ["long " "text"]\n'))
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["deliberate"], 1)

    def test_single_call_arg_deliberate(self):
        r = scan(src('log("long " "text")\n'))
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["deliberate"], 1)

    def test_assignment_and_return_deliberate(self):
        r = scan(src('x = "long " "text"\n'
                     'def f():\n    return "a" "b"\n'
                     'y = ["p", "q"]\n'))
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["deliberate"], 2)

    def test_parenthesised_deliberate(self):
        r = scan(src('x = [("a" "b"), "c"]\n'))
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["deliberate"], 1)

    def test_keyword_value_deliberate(self):
        r = scan(src('f(a="x" "y", b=1)\ng("p", "q")\n'))
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["deliberate"], 1)

    def test_subscript_key_deliberate(self):
        r = scan(src('x = d["a" "b"]\ny = ["p", "q"]\n'))
        self.assertEqual(r["status"], "clean")

    def test_nested_expression_deliberate(self):
        r = scan(src('x = ["a" "b" + suffix, "c"]\n'))
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["deliberate"], 1)

    def test_plus_concat_not_a_site_finding(self):
        r = scan(src('x = ["a" + "b", "c"]\n'))
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["deliberate"], 0)

    def test_mixed_str_bytes_unknown(self):
        r = scan(src('x = ["a" b"b", "c"]\n'))
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_parse_error_unknown(self):
        r = scan(src('x = ["a",\n'))
        self.assertEqual(r["status"], "unknown")

    def test_no_sites_never_clean(self):
        r = scan(src('x = 1 + 2\n'))
        self.assertEqual(r["status"], "no_sites")

    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"m.py": 3})["status"], "bad_input")
        self.assertEqual(
            scan(src(SEED_GREEN), exclusions="x")["status"],
            "bad_input")

    def test_identity_stable_across_line_moves(self):
        a = scan(src(SEED_RED))["findings"][0]["identity"]
        b = scan(src("\n\n\n" + SEED_RED))["findings"][0]["identity"]
        self.assertEqual(a, b)

    def test_duplicates_distinct(self):
        r = scan(src('x = ["a" "b", "c"]\ny = ["a" "b", "c"]\n'))
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_qualname_recorded(self):
        r = scan(src('class C:\n    def m(self):\n'
                     '        return ["a" "b", "c"]\n'))
        self.assertEqual(r["findings"][0]["qualname"], "C.m")

    def test_exempt_tests_opt_in(self):
        sources = {"tests/test_x.py": SEED_RED, "mod.py": SEED_GREEN}
        r = scan(sources, exempt_tests=True)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(scan(sources)["status"], "findings")

    def test_exclusions_counted_and_unused_named(self):
        ident = scan(src(SEED_RED))["findings"][0]["identity"]
        r = scan(src(SEED_RED), exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])

    def test_ratchet_ok_and_stale(self):
        ident = scan(src(SEED_RED))["findings"][0]["identity"]
        r = ratchet(scan(src(SEED_RED)), [ident, "stale00000"])
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["stale"], ["stale00000"])

    def test_ratchet_regression(self):
        r = ratchet(scan(src(SEED_RED)), [])
        self.assertEqual(r["status"], "regression")
        self.assertEqual(len(r["new"]), 1)

    def test_ratchet_falling_total_still_regression(self):
        two = scan(src('x = ["a" "b", "c"]\ny = ["d" "e", "f"]\n'))
        baseline = [f["identity"] for f in two["findings"]]
        one_new = scan(src('z = ["g" "h", "i"]\n'))
        r = ratchet(one_new, baseline)
        self.assertEqual(r["status"], "regression")
        self.assertLess(r["live"], r["baseline"])

    def test_ratchet_unknown_cannot_pass(self):
        r = ratchet(scan(src('x = ["a" b"b", "c"]\n')), [])
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(ratchet(scan(src(SEED_GREEN)), "x")
                         ["status"], "bad_input")

    def test_denominator_named_counts(self):
        r = scan(src('x = ["a" "b", "c", other, 3]\n'))
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 1)


if __name__ == "__main__":
    unittest.main()
