import unittest

from nomorals.agents.loop_concat import ratchet, scan


def one(src, **kw):
    return scan({"m.py": src}, **kw)


class LoopConcatTests(unittest.TestCase):
    # seed faults: red, then green when fixed
    def test_seed_string_augassign_red(self):
        r = one("s = ''\nfor x in xs:\n    s += x\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(r["by_kind"],
                         {"string_concat_in_loop": 1})

    def test_seed_join_fix_green(self):
        r = one("parts = []\nfor x in xs:\n"
                "    parts.append(x)\ns = ''.join(parts)\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_bytes_red(self):
        r = one("b = b''\nwhile xs:\n    b += xs.pop()\n")
        self.assertEqual(r["by_kind"],
                         {"bytes_concat_in_loop": 1})

    def test_tuple_red(self):
        r = one("t = ()\nfor x in xs:\n    t += (x,)\n")
        self.assertEqual(r["by_kind"],
                         {"tuple_concat_in_loop": 1})

    def test_self_assign_red(self):
        r = one("s = ''\nfor x in xs:\n    s = s + x\n")
        self.assertEqual(r["findings"][0]["detail"],
                         "s:self_assign:depth1")

    def test_prepend_red(self):
        r = one("s = ''\nfor x in xs:\n    s = x + s\n")
        self.assertEqual(r["findings"][0]["detail"],
                         "s:prepend_assign:depth1")

    def test_async_for_red(self):
        r = one("async def f():\n    s = ''\n"
                "    async for x in xs:\n        s += x\n")
        self.assertEqual(r["by_kind"],
                         {"string_concat_in_loop": 1})

    def test_nested_depth_named(self):
        r = one("s = ''\nfor a in xs:\n    for b in ys:\n"
                "        s += b\n")
        self.assertTrue(r["findings"][0]["detail"]
                        .endswith("depth2"))

    def test_constructor_init_red(self):
        r = one("s = str()\nfor x in xs:\n    s += x\n")
        self.assertEqual(r["status"], "findings")

    def test_join_init_red(self):
        r = one("s = ','.join(xs)\nfor x in ys:\n    s += x\n")
        self.assertEqual(r["status"], "findings")

    def test_annotated_param_red(self):
        r = one("def f(s: str):\n    for x in xs:\n"
                "        s += x\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(r["findings"][0]["qualname"], "f")

    def test_annotated_assign_red(self):
        r = one("s: bytes = b''\nfor x in xs:\n    s += x\n")
        self.assertEqual(r["by_kind"],
                         {"bytes_concat_in_loop": 1})

    def test_fstring_init_red(self):
        r = one("s = f'{y}'\nfor x in xs:\n    s += x\n")
        self.assertEqual(r["status"], "findings")

    # safe shapes counted, not findings
    def test_list_augassign_safe(self):
        r = one("p = []\nfor x in xs:\n    p += [x]\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_bytearray_augassign_safe(self):
        r = one("b = bytearray()\nfor x in xs:\n    b += x\n")
        self.assertEqual(r["status"], "clean")

    def test_extend_safe(self):
        r = one("p = list()\nfor x in xs:\n    p.extend(x)\n")
        self.assertEqual(r["status"], "clean")

    def test_listcomp_init_append_safe(self):
        r = one("p = [y for y in ys]\nfor x in xs:\n"
                "    p.append(x)\n")
        self.assertEqual(r["status"], "clean")

    def test_reset_in_loop_safe(self):
        r = one("for x in xs:\n    s = ''\n    s += x\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_reset_in_same_branch_safe(self):
        r = one("s = ''\nfor x in xs:\n    if x:\n"
                "        s = ''\n        s += x\n")
        self.assertEqual(r["status"], "clean")

    def test_conditional_reset_still_red(self):
        r = one("s = ''\nfor x in xs:\n    if x:\n"
                "        s = ''\n    s += x\n")
        self.assertEqual(r["status"], "findings")

    def test_concat_outside_loop_not_site(self):
        r = one("s = ''\ns += x\ns = s + y\n")
        self.assertEqual(r["status"], "no_sites")

    def test_numeric_augassign_not_site(self):
        r = one("n = 0\nfor x in xs:\n    n += x\n")
        self.assertEqual(r["status"], "no_sites")

    def test_append_outside_loop_not_site(self):
        r = one("p = []\np.append(x)\n")
        self.assertEqual(r["status"], "no_sites")

    # unknown, never guessed
    def test_unproven_accumulator_literal_rhs_unknown(self):
        r = one("def f(s):\n    for x in xs:\n"
                "        s += 'x'\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["findings"], [])

    def test_unproven_accumulator_dynamic_rhs_not_site(self):
        r = one("def f(s):\n    for x in xs:\n"
                "        s += x\n")
        self.assertEqual(r["status"], "no_sites")

    def test_global_accumulator_unknown(self):
        r = one("s = ''\ndef f():\n    global s\n"
                "    for x in xs:\n        s += x\n")
        self.assertEqual(r["status"], "unknown")

    def test_shadowed_constructor_unknown(self):
        r = one("def f(str):\n    s = str()\n"
                "    for x in xs:\n        s += 'x'\n")
        self.assertEqual(r["status"], "unknown")

    def test_rebound_type_loses_proof(self):
        r = one("s = ''\ns = make()\nfor x in xs:\n"
                "    s += 'x'\n")
        self.assertEqual(r["status"], "unknown")

    def test_branch_disagreement_loses_proof(self):
        r = one("if c:\n    s = ''\nelse:\n    s = make()\n"
                "for x in xs:\n    s += 'x'\n")
        self.assertEqual(r["status"], "unknown")

    def test_branch_agreement_keeps_proof(self):
        r = one("if c:\n    s = ''\nelse:\n    s = 'x'\n"
                "for x in xs:\n    s += x\n")
        self.assertEqual(r["status"], "findings")

    def test_loop_target_kills_proof(self):
        r = one("s = ''\nfor s in xs:\n    s += 'x'\n")
        self.assertEqual(r["status"], "unknown")

    def test_parse_error_unknown(self):
        r = one("def broken(:\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_unknown_blocks_clean(self):
        r = one("p = []\nfor x in xs:\n    p.append(x)\n"
                "def f(s):\n    for y in ys:\n"
                "        s += 'z'\n")
        self.assertEqual(r["status"], "unknown")

    # verdict / identity / ratchet honesty
    def test_no_sites_never_clean(self):
        self.assertEqual(one("x = 1\n")["status"], "no_sites")

    def test_garbage_bad_input(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({1: "x"})["status"], "bad_input")
        self.assertEqual(scan({"m.py": 3})["status"],
                         "bad_input")

    def test_empty_no_sources(self):
        self.assertEqual(scan({})["status"], "no_sources")

    def test_identity_stable_across_line_moves(self):
        a = one("s = ''\nfor x in xs:\n    s += x\n")
        b = one("\n\n\ns = ''\nfor x in xs:\n    s += x\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertNotEqual(a["findings"][0]["line"],
                            b["findings"][0]["line"])

    def test_duplicates_distinct(self):
        r = one("s = ''\nfor x in xs:\n    s += x\n"
                "    s += x\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_no_raw_source_in_finding(self):
        r = one("s = 'secret-marker'\nfor x in xs:\n"
                "    s += 'secret-marker'\n")
        self.assertNotIn("secret-marker", str(r["findings"]))

    def test_denominator_counts_sites(self):
        r = one("s = ''\np = []\nfor x in xs:\n    s += x\n"
                "    p.append(x)\n")
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(len(r["findings"]), 1)

    def test_exempt_tests_opt_in(self):
        src = {"tests/test_m.py":
               "s = ''\nfor x in xs:\n    s += x\n"}
        self.assertEqual(scan(src)["status"], "findings")
        r = scan(src, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])

    def test_exclusions_counted_and_unused_named(self):
        src = "s = ''\nfor x in xs:\n    s += x\n"
        ident = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"],
                         ["deadbeef00"])
        self.assertEqual(r["status"], "clean")

    def test_bad_exclusions(self):
        self.assertEqual(one("x=1\n", exclusions="abc")
                         ["status"], "bad_input")

    def test_ratchet_ok(self):
        src = "s = ''\nfor x in xs:\n    s += x\n"
        ident = one(src)["findings"][0]["identity"]
        self.assertEqual(ratchet(one(src), [ident])["status"],
                         "ok")

    def test_ratchet_regression_falling_total(self):
        two = one("s = ''\nt = ''\nfor x in xs:\n    s += x\n"
                  "    t += x\n")
        baseline = [f["identity"] for f in two["findings"]]
        one_new = one("u = ''\nfor x in xs:\n    u += x\n")
        r = ratchet(one_new, baseline)
        self.assertEqual(r["status"], "regression")
        self.assertEqual(len(r["stale"]), 2)

    def test_ratchet_unknown_cannot_pass(self):
        r = ratchet(one("def broken(:\n"), [])
        self.assertEqual(r["status"], "unknown")

    def test_ratchet_no_sites_cannot_pass(self):
        self.assertEqual(ratchet(one("x = 1\n"), [])["status"],
                         "unknown")

    def test_ratchet_bad_input(self):
        self.assertEqual(ratchet("nope", [])["status"],
                         "bad_input")
        self.assertEqual(ratchet(one("x=1\n"), "abc")
                         ["status"], "bad_input")

    def test_finding_plus_unknown(self):
        r = one("s = ''\nfor x in xs:\n    s += x\n"
                "def f(t):\n    for y in ys:\n"
                "        t += 'z'\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(r["counts"]["unknown"], 1)


if __name__ == "__main__":
    unittest.main()
