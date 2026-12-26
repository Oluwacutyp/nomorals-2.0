import unittest

from nomorals.agents.match_shadow import ratchet, scan


def src(body):
    return {"m.py": body}


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class MatchShadowTests(unittest.TestCase):
    def test_seed_duplicate_red_distinct_green(self):
        red = scan(src("match x:\n case 1:\n  pass\n case 1:\n  pass\n"))
        self.assertEqual(kinds(red), ["duplicate_case_pattern"])
        green = scan(src("match x:\n case 1:\n  pass\n case 2:\n  pass\n"))
        self.assertEqual(green["status"], "clean")
        self.assertEqual(green["counts"]["sites"], 2)

    def test_numeric_equality_shadows_bool(self):
        r = scan(src("match x:\n case 1:\n  pass\n case True:\n  pass\n"))
        self.assertEqual(kinds(r), ["shadowed_case_pattern"])

    def test_bool_first_does_not_shadow_int(self):
        r = scan(src("match x:\n case True:\n  pass\n case 1:\n  pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_negative_and_string_literals(self):
        r = scan(src("match x:\n case -1:\n  pass\n case -1:\n  pass\n"
                     " case 'a':\n  pass\n case 'a':\n  pass\n"))
        self.assertEqual(kinds(r), ["duplicate_case_pattern"] * 2)

    def test_or_alternative_shadows(self):
        r = scan(src("match x:\n case 1 | 2:\n  pass\n case 2:\n  pass\n"))
        self.assertEqual(kinds(r), ["shadowed_case_pattern"])

    def test_partially_shadowed_or_named(self):
        r = scan(src("match x:\n case 1:\n  pass\n case 1 | 2:\n  pass\n"))
        self.assertEqual(kinds(r), ["partially_shadowed_case"])
        self.assertIn("1", r["findings"][0]["detail"])

    def test_fully_shadowed_or(self):
        r = scan(src("match x:\n case 1:\n  pass\n case 2:\n  pass\n"
                     " case 1 | 2:\n  pass\n"))
        self.assertEqual(kinds(r), ["shadowed_case_pattern"])

    def test_duplicate_or_alternative(self):
        r = scan(src("match x:\n case 1 | 1:\n  pass\n case 2:\n  pass\n"))
        self.assertEqual(kinds(r), ["duplicate_or_alternative"])

    def test_bare_class_shadows_specific(self):
        r = scan(src("match x:\n case Point():\n  pass\n"
                     " case Point(x=1):\n  pass\n"))
        self.assertEqual(kinds(r), ["shadowed_case_pattern"])

    def test_specific_class_first_unknown(self):
        r = scan(src("match x:\n case Point(x=1):\n  pass\n"
                     " case Point():\n  pass\n"))
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_builtin_class_shadows_literal(self):
        r = scan(src("match x:\n case int():\n  pass\n case 1:\n  pass\n"))
        self.assertEqual(kinds(r), ["shadowed_case_pattern"])

    def test_builtin_class_disjoint_literal(self):
        r = scan(src("match x:\n case str():\n  pass\n case 1:\n  pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_different_classes_unknown(self):
        r = scan(src("match x:\n case Point():\n  pass\n"
                     " case Circle():\n  pass\n"))
        self.assertEqual(r["status"], "unknown")

    def test_value_pattern_duplicate_and_distinct_unknown(self):
        r = scan(src("match x:\n case Color.RED:\n  pass\n"
                     " case Color.RED:\n  pass\n"))
        self.assertEqual(kinds(r), ["duplicate_case_pattern"])
        r2 = scan(src("match x:\n case Color.RED:\n  pass\n"
                      " case Color.BLUE:\n  pass\n"))
        self.assertEqual(r2["status"], "unknown")

    def test_mapping_subset_shadows(self):
        r = scan(src("match x:\n case {'a': _}:\n  pass\n"
                     " case {'a': 1, 'b': 2}:\n  pass\n"))
        self.assertEqual(kinds(r), ["shadowed_case_pattern"])

    def test_mapping_superset_first_safe(self):
        r = scan(src("match x:\n case {'a': 1, 'b': 2}:\n  pass\n"
                     " case {'a': _}:\n  pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_sequence_wildcards_shadow(self):
        r = scan(src("match x:\n case [_, _]:\n  pass\n"
                     " case [1, 2]:\n  pass\n"))
        self.assertEqual(kinds(r), ["shadowed_case_pattern"])
        r2 = scan(src("match x:\n case [*_]:\n  pass\n"
                      " case [1, 2, 3]:\n  pass\n"))
        self.assertEqual(kinds(r2), ["shadowed_case_pattern"])

    def test_sequence_length_mismatch_safe(self):
        r = scan(src("match x:\n case [_, _]:\n  pass\n"
                     " case [1]:\n  pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_literal_vs_sequence_disjoint(self):
        r = scan(src("match x:\n case 'ab':\n  pass\n"
                     " case [1, 2]:\n  pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_guarded_earlier_never_shadows(self):
        r = scan(src("match x:\n case 1 if ready:\n  pass\n"
                     " case 1:\n  pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_constant_truthy_guard_shadows(self):
        r = scan(src("match x:\n case 1 if True:\n  pass\n"
                     " case 1:\n  pass\n"))
        self.assertEqual(kinds(r), ["duplicate_case_pattern"])

    def test_constant_falsy_guard_unreachable(self):
        r = scan(src("match x:\n case 1 if False:\n  pass\n"
                     " case 1:\n  pass\n"))
        self.assertEqual(kinds(r), ["unreachable_guarded_case"])

    def test_guarded_wildcard_safe(self):
        r = scan(src("match x:\n case _ if ready:\n  pass\n"
                     " case 1:\n  pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_wildcard_last_safe(self):
        r = scan(src("match x:\n case 1:\n  pass\n case _:\n  pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_case_after_wildcard_named(self):
        # ast.parse accepts this; compile() rejects it. Either
        # way the later case is dead and named, not hidden.
        r = scan(src("match x:\n case _:\n  pass\n case 1:\n  pass\n"))
        self.assertEqual(kinds(r), ["case_after_wildcard"])
        r2 = scan(src("match x:\n case y:\n  pass\n case 1:\n  pass\n"))
        self.assertEqual(kinds(r2), ["case_after_wildcard"])

    def test_parse_error_unknown_blocks_clean(self):
        r = scan({"a.py": "match x:\n case 1:\n  pass\n case 2:\n  pass\n",
                  "b.py": "def broken(:\n"})
        self.assertEqual(r["status"], "unknown")

    def test_single_case_not_a_site(self):
        r = scan(src("match x:\n case 1:\n  pass\n"))
        self.assertEqual(r["status"], "no_sites")
        self.assertEqual(r["counts"]["sites"], 0)

    def test_no_match_no_sites_never_clean(self):
        self.assertEqual(scan(src("x = 1\n"))["status"], "no_sites")

    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({"m.py": 3})["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan(src("x=1\n"), exclusions="id")["status"],
                         "bad_input")

    def test_identity_stable_across_line_moves(self):
        a = scan(src("match x:\n case 1:\n  pass\n case 1:\n  pass\n"))
        b = scan(src("\n\n\nmatch x:\n case 1:\n  pass\n case 1:\n  pass\n"))
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertNotEqual(a["findings"][0]["line"],
                            b["findings"][0]["line"])

    def test_duplicates_distinct_identities(self):
        r = scan(src("match x:\n case 1:\n  pass\n case 1:\n  pass\n"
                     " case 1:\n  pass\n"))
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_qualname_nested(self):
        r = scan(src("def f():\n match x:\n  case 1:\n   pass\n"
                     "  case 1:\n   pass\n"))
        self.assertEqual(r["findings"][0]["qualname"], "f")

    def test_exempt_tests_opt_in_counted(self):
        sources = {"tests/test_m.py":
                   "match x:\n case 1:\n  pass\n case 1:\n  pass\n",
                   "m.py": "match x:\n case 1:\n  pass\n case 2:\n  pass\n"}
        r = scan(sources, exempt_tests=True)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        r2 = scan(sources)
        self.assertEqual(r2["status"], "findings")

    def test_exclusions_counted_unused_named(self):
        body = "match x:\n case 1:\n  pass\n case 1:\n  pass\n"
        first = scan(src(body))
        ident = first["findings"][0]["identity"]
        r = scan(src(body), exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])

    def test_ratchet_ok_stale_regression(self):
        body = "match x:\n case 1:\n  pass\n case 1:\n  pass\n"
        r = scan(src(body))
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet(r, [ident])["status"], "ok")
        self.assertEqual(ratchet(r, [])["status"], "regression")
        stale = ratchet(scan(src(
            "match x:\n case 1:\n  pass\n case 2:\n  pass\n")), [ident])
        self.assertEqual(stale["status"], "ok")
        self.assertEqual(stale["stale"], [ident])

    def test_ratchet_falling_total_still_regression(self):
        two = scan(src("match x:\n case 1:\n  pass\n case 1:\n  pass\n"
                       " case 2:\n  pass\n case 2:\n  pass\n"))
        one_new = scan(src("match x:\n case 3:\n  pass\n case 3:\n  pass\n"))
        baseline = [f["identity"] for f in two["findings"]]
        self.assertEqual(ratchet(one_new, baseline)["status"],
                         "regression")

    def test_ratchet_unknown_cannot_pass(self):
        r = scan(src("match x:\n case Point():\n  pass\n"
                     " case Circle():\n  pass\n"))
        self.assertEqual(ratchet(r, [])["status"], "unknown")
        self.assertEqual(ratchet(scan({}), [])["status"], "unknown")
        self.assertEqual(ratchet("junk", [])["status"], "bad_input")
        self.assertEqual(ratchet(r, "ident")["status"], "bad_input")

    def test_denominator_counts_cases(self):
        r = scan(src("match x:\n case 1:\n  pass\n case 2:\n  pass\n"
                     " case 3:\n  pass\n"))
        self.assertEqual(r["counts"]["sites"], 3)
        self.assertEqual(r["counts"]["safe"], 3)


if __name__ == "__main__":
    unittest.main()
