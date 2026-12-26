import unittest

from nomorals.agents.slots_contract import KINDS, check_ratchet, scan_sources


def scan(src, **kw):
    return scan_sources({"pkg/mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class SlotsContractTests(unittest.TestCase):
    def test_valid_tuple_clean(self):
        r = scan("class A:\n    __slots__ = ('x', 'y')\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["denominator"], 1)

    def test_string_is_one_slot(self):
        r = scan("class A:\n    __slots__ = 'name'\n")
        self.assertEqual(r["verdict"], "clean")

    def test_empty_tuple_clean(self):
        r = scan("class A:\n    __slots__ = ()\n")
        self.assertEqual(r["verdict"], "clean")

    def test_duplicate_slot(self):
        r = scan("class A:\n    __slots__ = ('x', 'x')\n")
        self.assertEqual(kinds(r), ["duplicate_slot"])
        self.assertIn("slot=x", r["findings"][0]["detail"])

    def test_duplicate_in_list_and_set(self):
        r = scan("class A:\n    __slots__ = ['x', 'x']\n"
                 "class B:\n    __slots__ = {'y', 'y'}\n")
        self.assertEqual(kinds(r), ["duplicate_slot", "duplicate_slot"])

    def test_duplicate_weakref_special(self):
        r = scan("class A:\n    __slots__ = ('__weakref__', '__weakref__')\n")
        self.assertEqual(kinds(r), ["duplicate_slot"])
        self.assertIn("special=1", r["findings"][0]["detail"])

    def test_special_slots_counted_not_flagged(self):
        r = scan("class A:\n    __slots__ = ('x', '__dict__', '__weakref__')\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["special_slots"], 2)

    def test_private_slot_counted_not_flagged(self):
        r = scan("class A:\n    __slots__ = ('__x',)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["private_slots"], 1)

    def test_conflict_class_variable(self):
        r = scan("class A:\n    __slots__ = ('x',)\n    x = 1\n")
        self.assertEqual(kinds(r), ["slot_conflicts_class_variable"])

    def test_conflict_method(self):
        r = scan("class A:\n    __slots__ = ('x',)\n"
                 "    def x(self):\n        pass\n")
        self.assertEqual(kinds(r), ["slot_conflicts_class_variable"])

    def test_conflict_slots_itself(self):
        r = scan("class A:\n    __slots__ = ('__slots__',)\n")
        self.assertEqual(kinds(r), ["slot_conflicts_class_variable"])

    def test_annotated_only_is_safe(self):
        r = scan("class A:\n    __slots__ = ('x',)\n    x: int\n")
        self.assertEqual(r["verdict"], "clean")

    def test_annotated_with_value_conflicts(self):
        r = scan("class A:\n    __slots__ = ('x',)\n    x: int = 1\n")
        self.assertEqual(kinds(r), ["slot_conflicts_class_variable"])

    def test_non_string_slot(self):
        r = scan("class A:\n    __slots__ = (1,)\n")
        self.assertEqual(kinds(r), ["non_string_slot"])
        self.assertIn("item_type=int", r["findings"][0]["detail"])

    def test_non_string_negative_and_bytes(self):
        r = scan("class A:\n    __slots__ = (-1, b'x')\n")
        self.assertEqual(kinds(r), ["non_string_slot", "non_string_slot"])

    def test_invalid_identifier(self):
        r = scan("class A:\n    __slots__ = ('not valid',)\n")
        self.assertEqual(kinds(r), ["invalid_slot_identifier"])

    def test_empty_string_slot_invalid(self):
        r = scan("class A:\n    __slots__ = ''\n")
        self.assertEqual(kinds(r), ["invalid_slot_identifier"])

    def test_keyword_slot_is_legal(self):
        r = scan("class A:\n    __slots__ = ('class',)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_not_iterable(self):
        r = scan("class A:\n    __slots__ = 5\n")
        self.assertEqual(kinds(r), ["slots_not_iterable"])
        self.assertIn("value_type=int", r["findings"][0]["detail"])

    def test_not_iterable_none(self):
        r = scan("class A:\n    __slots__ = None\n")
        self.assertEqual(kinds(r), ["slots_not_iterable"])

    def test_redeclared_base_slot(self):
        r = scan("class A:\n    __slots__ = ('x',)\n"
                 "class B(A):\n    __slots__ = ('x', 'y')\n")
        self.assertEqual(kinds(r), ["redeclared_base_slot"])
        self.assertEqual(r["findings"][0]["qualname"], "B")

    def test_redeclared_transitive(self):
        r = scan("class A:\n    __slots__ = ('x',)\n"
                 "class B(A):\n    __slots__ = ('y',)\n"
                 "class C(B):\n    __slots__ = ('x',)\n")
        self.assertEqual(kinds(r), ["redeclared_base_slot"])

    def test_new_subclass_slot_clean(self):
        r = scan("class A:\n    __slots__ = ('x',)\n"
                 "class B(A):\n    __slots__ = ('y',)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["safe"], 2)

    def test_unknown_base_not_guessed(self):
        r = scan("class B(External):\n    __slots__ = ('x',)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_multiple_assignments(self):
        r = scan("class A:\n    __slots__ = ('x',)\n"
                 "    __slots__ = ('y',)\n")
        self.assertEqual(kinds(r), ["multiple_slots_assignment"])
        self.assertEqual(r["counts"]["safe"], 0)

    def test_dynamic_skipped(self):
        r = scan("class A:\n    __slots__ = NAMES\n")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["verdict"], "unknown")

    def test_dynamic_beside_judged(self):
        r = scan("class A:\n    __slots__ = NAMES\n"
                 "class B:\n    __slots__ = ('x',)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

    def test_partial_literal_unknown(self):
        r = scan("class A:\n    __slots__ = ('x', OTHER)\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "partial_literal_slots")

    def test_starred_unknown(self):
        r = scan("class A:\n    __slots__ = ('x', *REST)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_dict_literal_keys_judged(self):
        # Duplicate keys collapse before CPython sees the dict.
        r = scan("class A:\n    __slots__ = {'x': 1, 'x': 2}\n")
        self.assertEqual(r["verdict"], "clean")
        r = scan("class A:\n    __slots__ = {'not valid': 1}\n")
        self.assertEqual(kinds(r), ["invalid_slot_identifier"])

    def test_no_slots_no_sites(self):
        r = scan("class A:\n    pass\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_nested_class_qualname(self):
        r = scan("class Outer:\n    class Inner:\n"
                 "        __slots__ = ('x', 'x')\n")
        self.assertEqual(r["findings"][0]["qualname"], "Outer.Inner")

    def test_identity_line_move_stable(self):
        a = scan("class A:\n    __slots__ = ('x', 'x')\n")
        b = scan("\n\n\nclass A:\n    __slots__ = ('x', 'x')\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])

    def test_parse_error_unknown(self):
        r = scan("class A(:\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "parse_error")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"], "bad_input")

    def test_test_exemption(self):
        r = scan_sources({"tests/test_x.py":
                          "class A:\n    __slots__ = ('x', 'x')\n"},
                         exempt_tests=True)
        self.assertEqual(r["counts"]["test_exempt"], 1)
        self.assertEqual(r["findings"], [])

    def test_exclusions_counted_and_unused_named(self):
        r = scan_sources({"pkg/mod.py":
                          "class A:\n    __slots__ = ('x',)\n"},
                         exclusions=("pkg/mod.py", "pkg/gone.py"))
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["pkg/gone.py"])

    def test_denominator_judged_only(self):
        r = scan("class A:\n    __slots__ = NAMES\n"
                 "class B:\n    __slots__ = ('x', 'x')\n"
                 "class C:\n    pass\n")
        self.assertEqual(r["denominator"], 1)
        self.assertEqual(r["counts"]["sites"], 2)

    def test_ratchet_ok_and_tighten(self):
        r = scan("class A:\n    __slots__ = ('x', 'x')\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
        clean = scan("class A:\n    __slots__ = ('x',)\n")
        out = check_ratchet(clean, ids)
        self.assertEqual(out["verdict"], "ok")
        self.assertEqual(out["removed"], 1)

    def test_ratchet_regression_falling_total(self):
        before = scan("class A:\n    __slots__ = ('x', 'x')\n"
                      "class B:\n    __slots__ = ('y', 'y')\n")
        after = scan("class A:\n    __slots__ = ('z', 'z')\n")
        out = check_ratchet(after,
                            [f["identity"] for f in before["findings"]])
        self.assertEqual(out["verdict"], "regression")

    def test_ratchet_unknown_never_passes(self):
        r = scan("class A:\n    __slots__ = NAMES\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")

    def test_kinds_complete(self):
        self.assertEqual(len(KINDS), 7)


if __name__ == "__main__":
    unittest.main()
