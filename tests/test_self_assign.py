import unittest

from nomorals.agents.self_assign import KINDS, check_ratchet, scan_sources


def scan(src, **kw):
    return scan_sources({"mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class SelfAssignTests(unittest.TestCase):
    def test_name_self_assign_red(self):
        r = scan("x = x\n")
        self.assertEqual(r["verdict"], "findings")
        self.assertEqual(kinds(r), ["self_assign_name"])
        self.assertEqual(r["denominator"], 1)

    def test_different_name_green(self):
        r = scan("x = y\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)

    def test_attribute_self_assign(self):
        r = scan("class C:\n    def m(self):\n        self.x = self.x\n")
        self.assertEqual(kinds(r), ["self_assign_attribute"])
        self.assertEqual(r["findings"][0]["detail"], "target=self.x")
        self.assertEqual(r["findings"][0]["qualname"], "C.m")

    def test_attribute_different_green(self):
        r = scan("obj.x = obj.y\n")
        self.assertEqual(r["verdict"], "clean")

    def test_deep_attribute_chain(self):
        r = scan("a.b.c = a.b.c\n")
        self.assertEqual(kinds(r), ["self_assign_attribute"])

    def test_impure_attribute_base_unknown(self):
        r = scan("get_obj().x = get_obj().x\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "impure_attribute_base")
        self.assertEqual(r["findings"], [])

    def test_subscript_constant_key(self):
        r = scan("d['k'] = d['k']\n")
        self.assertEqual(kinds(r), ["self_assign_subscript"])
        self.assertNotIn("'k'", r["findings"][0]["detail"])

    def test_subscript_name_index(self):
        r = scan("a[i] = a[i]\n")
        self.assertEqual(kinds(r), ["self_assign_subscript"])

    def test_subscript_different_index_green(self):
        r = scan("a[i] = a[j]\n")
        self.assertEqual(r["verdict"], "clean")

    def test_impure_subscript_index_unknown(self):
        r = scan("a[f()] = a[f()]\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "impure_subscript")

    def test_binop_index_unknown_not_guessed(self):
        r = scan("a[i + 1] = a[i + 1]\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_tuple_both_components(self):
        r = scan("a, b = a, b\n")
        self.assertEqual(kinds(r), ["self_assign_component"] * 2)

    def test_tuple_partial_component(self):
        r = scan("a, b = a, c\n")
        self.assertEqual(kinds(r), ["self_assign_component"])
        self.assertEqual(r["findings"][0]["detail"], "target=a")

    def test_swap_is_safe_and_counted(self):
        r = scan("a, b = b, a\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["swaps"], 1)

    def test_rotation_is_safe(self):
        r = scan("a, b, c = b, c, a\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["swaps"], 1)

    def test_nested_unpack_component(self):
        r = scan("(a, (b, c)) = (a, (b, d))\n")
        self.assertEqual(kinds(r), ["self_assign_component"] * 2)

    def test_list_target_unpack(self):
        r = scan("[a, b] = [a, b]\n")
        self.assertEqual(kinds(r), ["self_assign_component"] * 2)

    def test_unpack_from_call_safe(self):
        r = scan("a, b = f()\n")
        self.assertEqual(r["verdict"], "clean")

    def test_starred_unpack_unknown(self):
        r = scan("a, *b = a, b\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "starred_unpack")

    def test_arity_mismatch_unknown(self):
        r = scan("a, b = (a,)\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "unpack_arity_mismatch")

    def test_chained_target_component(self):
        r = scan("x = y = x\n")
        self.assertEqual(kinds(r), ["self_assign_component"])
        self.assertIn("chained=1", r["findings"][0]["detail"])

    def test_chained_both_self_distinct_identities(self):
        r = scan("x = x = x\n")
        self.assertEqual(len(r["findings"]), 2)
        self.assertNotEqual(r["findings"][0]["identity"],
                            r["findings"][1]["identity"])

    def test_annotated_self_assign(self):
        r = scan("x: int = x\n")
        self.assertEqual(kinds(r), ["self_assign_name"])

    def test_annotated_only_not_a_site(self):
        r = scan("x: int\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_walrus_self_assign(self):
        r = scan("if (x := x):\n    pass\n")
        self.assertEqual(kinds(r), ["self_assign_walrus"])

    def test_walrus_different_safe(self):
        r = scan("if (x := y):\n    pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_augassign_counted_not_judged(self):
        r = scan("x += 0\n")
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["counts"]["augassign_not_judged"], 1)

    def test_conversion_not_self_assign(self):
        r = scan("x = int(x)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_identity_arithmetic_residual_safe(self):
        r = scan("x = x + 0\n")
        self.assertEqual(r["verdict"], "clean")

    def test_no_assignments_no_sites_never_clean(self):
        r = scan("print(x)\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_parse_error_unknown(self):
        r = scan("x = =\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "parse_error")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")

    def test_identity_line_move_stable(self):
        a = scan("x = x\n")["findings"][0]["identity"]
        b = scan("\n\n\nx = x\n")["findings"][0]["identity"]
        self.assertEqual(a, b)

    def test_duplicate_sites_distinct(self):
        r = scan("x = x\nx = x\n")
        self.assertEqual(len({f["identity"] for f in r["findings"]}), 2)

    def test_test_exemption_opt_in(self):
        src = {"tests/test_m.py": "x = x\n"}
        self.assertEqual(scan_sources(src)["verdict"], "findings")
        r = scan_sources(src, exempt_tests=True)
        self.assertEqual(r["counts"]["test_exempt"], 1)
        self.assertEqual(r["verdict"], "no_sites")

    def test_exclusions_counted_and_unused_named(self):
        r = scan_sources({"a.py": "x = x\n", "b.py": "y = y\n"},
                         exclusions=("a.py", "gone.py"))
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["gone.py"])
        self.assertEqual(len(r["findings"]), 1)

    def test_denominator_counts_judged_sites(self):
        r = scan("x = x\ny = z\nobj.a = obj.a\n")
        self.assertEqual(r["denominator"], 3)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(len(r["findings"]), 2)

    def test_findings_plus_unknown_blocks_clean(self):
        r = scan("x = x\nget().a = get().a\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(len(r["findings"]), 1)

    def test_kinds_complete(self):
        self.assertEqual(set(KINDS), {
            "self_assign_name", "self_assign_attribute",
            "self_assign_subscript", "self_assign_component",
            "self_assign_walrus"})

    def test_ratchet_ok_and_tighten(self):
        r = scan("x = x\n")
        base = [f["identity"] for f in r["findings"]]
        self.assertEqual(check_ratchet(r, base)["verdict"], "ok")
        clean = scan("x = y\n")
        out = check_ratchet(clean, base)
        self.assertEqual(out["verdict"], "ok")
        self.assertEqual(out["removed"], 1)

    def test_ratchet_regression_despite_falling_total(self):
        base = [f["identity"] for f in scan("x = x\ny = y\n")["findings"]]
        r = scan("z = z\n")
        out = check_ratchet(r, base)
        self.assertEqual(out["verdict"], "regression")
        self.assertEqual(out["current"], 1)
        self.assertEqual(out["baseline"], 2)

    def test_ratchet_unknown_never_passes(self):
        r = scan("get().a = get().a\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")
        self.assertEqual(check_ratchet("nope", [])["verdict"], "bad_input")


if __name__ == "__main__":
    unittest.main()
