import unittest

from nomorals.agents.comprehension_side import KINDS, ratchet, scan


def one(src, **kw):
    return scan({"mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class DiscardedTests(unittest.TestCase):
    def test_seed_discarded_listcomp_red(self):
        r = one("[print(x) for x in xs]\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds(r), ["discarded_comprehension"])

    def test_seed_loop_green(self):
        r = one("out = [x * 2 for x in xs]\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_discarded_setcomp(self):
        r = one("{f(x) for x in xs}\n")
        self.assertEqual(kinds(r), ["discarded_comprehension"])
        self.assertEqual(r["findings"][0]["detail"], "setcomp")

    def test_discarded_dictcomp(self):
        r = one("{x: f(x) for x in xs}\n")
        self.assertEqual(kinds(r), ["discarded_comprehension"])
        self.assertEqual(r["findings"][0]["detail"], "dictcomp")

    def test_discarded_generator_never_runs(self):
        r = one("(print(x) for x in xs)\n")
        self.assertEqual(kinds(r), ["discarded_generator"])

    def test_generator_consumed_safe(self):
        r = one("total = sum(x for x in xs)\n")
        self.assertEqual(r["status"], "clean")

    def test_discarded_pure_still_finding(self):
        r = one("[x * 2 for x in xs]\n")
        self.assertEqual(kinds(r), ["discarded_comprehension"])

    def test_deliberate_underscore_safe(self):
        r = one("_ = [f(x) for x in xs]\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_returned_safe(self):
        r = one("def f(xs):\n    return [x for x in xs]\n")
        self.assertEqual(r["status"], "clean")

    def test_call_argument_used_safe(self):
        r = one("print([x for x in xs])\n")
        self.assertEqual(r["status"], "clean")

    def test_discarded_in_function(self):
        r = one("def f(xs):\n    [g(x) for x in xs]\n")
        self.assertEqual(kinds(r), ["discarded_comprehension"])
        self.assertEqual(r["findings"][0]["qualname"], "f")

    def test_async_discarded(self):
        r = one("async def f(xs):\n"
                "    [g(x) async for x in xs]\n")
        self.assertEqual(kinds(r), ["discarded_comprehension"])

    def test_conditional_discarded_unknown(self):
        r = one("[f(x) for x in xs] if c else []\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_boolean_discarded_unknown(self):
        r = one("c and [f(x) for x in xs]\n")
        self.assertEqual(r["status"], "unknown")


class MutatingTests(unittest.TestCase):
    def test_seed_mutating_list(self):
        r = one("seen = []\n"
                "out = [seen.append(x) for x in xs]\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])
        self.assertEqual(r["findings"][0]["detail"],
                         "listcomp:seen.append")

    def test_mutating_set_condition(self):
        r = one("seen = set()\n"
                "out = [x for x in xs if seen.add(x) is None]\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])

    def test_mutating_dict_update(self):
        r = one("d = {}\n"
                "out = [d.update(x) for x in xs]\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])

    def test_mutating_dictcomp_value(self):
        r = one("seen = []\n"
                "out = {x: seen.append(x) for x in xs}\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])

    def test_mutating_genexp_consumed(self):
        r = one("seen = []\n"
                "n = sum(1 for x in xs if seen.append(x))\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])

    def test_annotation_proof(self):
        r = one("def f(seen: list, xs):\n"
                "    return [seen.append(x) for x in xs]\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])

    def test_subscript_annotation_proof(self):
        r = one("def f(seen: set[int], xs):\n"
                "    return [seen.add(x) for x in xs]\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])

    def test_constructor_proof(self):
        r = one("seen = list()\n"
                "out = [seen.extend(x) for x in xs]\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])

    def test_comprehension_init_proof(self):
        r = one("seen = [y for y in ys]\n"
                "out = [seen.append(x) for x in xs]\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])
        self.assertEqual(r["counts"]["sites"], 2)

    def test_plain_call_safe(self):
        r = one("out = [transform(x) for x in xs]\n")
        self.assertEqual(r["status"], "clean")

    def test_pure_method_safe(self):
        r = one("out = [x.strip() for x in xs]\n")
        self.assertEqual(r["status"], "clean")

    def test_get_safe(self):
        r = one("d = {}\n"
                "out = [d.get(x) for x in xs]\n")
        self.assertEqual(r["status"], "clean")

    def test_unproven_receiver_unknown(self):
        r = one("def f(seen, xs):\n"
                "    return [seen.add(x) for x in xs]\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_wrong_mutator_for_type_unknown(self):
        r = one("seen = []\n"
                "out = [seen.add(x) for x in xs]\n")
        self.assertEqual(r["status"], "unknown")

    def test_attribute_receiver_unknown(self):
        r = one("class C:\n"
                "    def f(self, xs):\n"
                "        return [self.seen.add(x) "
                "for x in xs]\n")
        self.assertEqual(r["status"], "unknown")

    def test_global_receiver_unknown(self):
        r = one("seen = []\n"
                "def f(xs):\n"
                "    global seen\n"
                "    return [seen.append(x) for x in xs]\n")
        self.assertEqual(r["status"], "unknown")

    def test_shadowed_constructor_unknown(self):
        r = one("def list(x):\n    return x\n"
                "seen = list()\n"
                "out = [seen.append(x) for x in xs]\n")
        self.assertEqual(r["status"], "unknown")

    def test_rebound_receiver_unknown(self):
        r = one("seen = []\n"
                "seen = load()\n"
                "out = [seen.append(x) for x in xs]\n")
        self.assertEqual(r["status"], "unknown")

    def test_branch_disagreement_unknown(self):
        r = one("seen = []\n"
                "if c:\n"
                "    seen = load()\n"
                "out = [seen.append(x) for x in xs]\n")
        self.assertEqual(r["status"], "unknown")

    def test_branch_agreement_proven(self):
        r = one("if c:\n"
                "    seen = []\n"
                "else:\n"
                "    seen = []\n"
                "out = [seen.append(x) for x in xs]\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])

    def test_target_shadows_proof(self):
        r = one("seen = []\n"
                "out = [seen.append(1) for seen in xss]\n")
        self.assertEqual(r["status"], "unknown")

    def test_lambda_body_not_judged(self):
        r = one("seen = []\n"
                "out = [lambda: seen.append(x) for x in xs]\n")
        self.assertEqual(r["status"], "clean")

    def test_discarded_takes_precedence(self):
        r = one("seen = []\n"
                "[seen.append(x) for x in xs]\n")
        self.assertEqual(kinds(r), ["discarded_comprehension"])

    def test_nested_comprehension_sites(self):
        r = one("out = [[y for y in x] for x in xs]\n")
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 2)

    def test_nested_mutating_inner(self):
        r = one("seen = []\n"
                "out = [[seen.append(y) for y in x] "
                "for x in xs]\n")
        self.assertEqual(kinds(r), ["mutating_comprehension"])


class VerdictTests(unittest.TestCase):
    def test_no_sites_never_clean(self):
        r = one("x = 1\n")
        self.assertEqual(r["status"], "no_sites")

    def test_garbage_bad_input(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({"a.py": 3})["status"],
                         "bad_input")

    def test_empty_no_sources(self):
        self.assertEqual(scan({})["status"], "no_sources")

    def test_parse_error_unknown(self):
        r = one("def broken(:\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_unknown_blocks_clean(self):
        r = one("out = [x for x in xs]\n"
                "def f(seen, ys):\n"
                "    return [seen.add(y) for y in ys]\n")
        self.assertEqual(r["status"], "unknown")

    def test_finding_plus_unknown(self):
        r = one("[f(x) for x in xs]\n"
                "def g(seen, ys):\n"
                "    return [seen.add(y) for y in ys]\n")
        self.assertEqual(r["status"], "findings")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_denominator_named(self):
        r = one("a = [x for x in xs]\n"
                "[f(x) for x in xs]\n"
                "(g(x) for x in xs)\n")
        self.assertEqual(r["counts"]["sites"], 3)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(len(r["findings"]), 2)
        self.assertEqual(r["by_kind"],
                         {"discarded_comprehension": 1,
                          "discarded_generator": 1})

    def test_identity_stable_across_line_moves(self):
        a = one("[f(x) for x in xs]\n")
        b = one("\n\n\n[f(x) for x in xs]\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertNotEqual(a["findings"][0]["line"],
                            b["findings"][0]["line"])

    def test_duplicates_distinct(self):
        r = one("[f(x) for x in xs]\n[f(x) for x in xs]\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(set(ids)), 2)

    def test_no_raw_source(self):
        r = one("[secret_token_value(x) for x in xs]\n")
        self.assertNotIn("secret_token_value",
                         str(r["findings"]))

    def test_kinds_exported(self):
        self.assertEqual(set(KINDS),
                         {"discarded_comprehension",
                          "discarded_generator",
                          "mutating_comprehension"})


class RatchetTests(unittest.TestCase):
    def test_exempt_tests_counted(self):
        r = scan({"tests/test_x.py": "[f(x) for x in xs]\n",
                  "mod.py": "out = [x for x in xs]\n"},
                 exempt_tests=True)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["exempt_tests"], 1)

    def test_exclusions_counted_and_unused_named(self):
        src = "[f(x) for x in xs]\n"
        identity = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[identity, "deadbeef00"])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])
        self.assertEqual(r["status"], "clean")

    def test_ratchet_ok(self):
        r = one("[f(x) for x in xs]\n")
        base = [f["identity"] for f in r["findings"]]
        self.assertEqual(ratchet(r, base)["status"], "ok")

    def test_ratchet_regression_falling_total(self):
        before = one("[f(x) for x in xs]\n"
                     "[g(x) for x in xs]\n")
        base = [f["identity"] for f in before["findings"]]
        after = one("(h(x) for x in xs)\n")
        verdict = ratchet(after, base)
        self.assertEqual(verdict["status"], "regression")
        self.assertEqual(len(verdict["new"]), 1)

    def test_ratchet_unknown_cannot_pass(self):
        r = one("def f(seen, xs):\n"
                "    return [seen.add(x) for x in xs]\n")
        self.assertEqual(ratchet(r, [])["status"], "unknown")

    def test_ratchet_no_sites_cannot_pass(self):
        self.assertEqual(ratchet(one("x = 1\n"), [])["status"],
                         "unknown")

    def test_ratchet_bad_input(self):
        self.assertEqual(ratchet("nope", [])["status"],
                         "bad_input")
        self.assertEqual(ratchet(one("x = 1\n"), "nope")
                         ["status"], "bad_input")


if __name__ == "__main__":
    unittest.main()
