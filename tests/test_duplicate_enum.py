import unittest

from nomorals.agents.duplicate_enum import ratchet, scan

IMP = "from enum import Enum, IntEnum, StrEnum, Flag, auto, unique\n"

def one(src, **kw):
    return scan({"m.py": src}, **kw)
def kinds(src, **kw):
    return sorted(f["kind"] for f in one(src, **kw)["findings"])

class DuplicateEnum(unittest.TestCase):
    def test_seed_red_alias(self):
        src = IMP + "class Colour(Enum):\n    RED = 1\n    CRIMSON = 1\n"
        r = one(src)
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds(src), ["alias_member"])
        self.assertIn("CRIMSON->RED", r["findings"][0]["detail"])
    def test_seed_green(self):
        src = IMP + "class Colour(Enum):\n    RED = 1\n    BLUE = 2\n"
        r = one(src)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["sites"], 1)
    def test_bool_int_float_equality(self):
        for dup in ("True", "1.0"):
            src = IMP + f"class A(Enum):\n    X = 1\n    Y = {dup}\n"
            self.assertEqual(kinds(src), ["alias_member"], dup)
    def test_string_and_bytes_distinct(self):
        src = IMP + "class A(Enum):\n    X = 'a'\n    Y = b'a'\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_tuple_and_list_values(self):
        for val in ("(1, 'a')", "[1, 2]"):
            src = IMP + f"class A(Enum):\n    X = {val}\n    Y = {val}\n"
            self.assertEqual(kinds(src), ["alias_member"], val)
    def test_string_concat_folded(self):
        src = IMP + "class A(Enum):\n    X = 'ab'\n    Y = 'a' + 'b'\n"
        self.assertEqual(kinds(src), ["alias_member"])
    def test_module_constant_value(self):
        src = IMP + "ONE = 1\nclass A(Enum):\n    X = ONE\n    Y = 1\n"
        self.assertEqual(kinds(src), ["alias_member"])
    def test_unique_duplicate_is_error_kind(self):
        src = IMP + "@unique\nclass A(Enum):\n    X = 1\n    Y = 1\n"
        self.assertEqual(kinds(src), ["unique_duplicate_value"])
    def test_unique_distinct_safe(self):
        src = IMP + "@unique\nclass A(Enum):\n    X = 1\n    Y = 2\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_unknown_decorator_duplicate_unknown(self):
        src = IMP + "@mystery\nclass A(Enum):\n    X = 1\n    Y = 1\n"
        r = one(src)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["status"], "unknown")
    def test_duplicate_member_name(self):
        src = IMP + "class A(Enum):\n    X = 1\n    X = 2\n"
        self.assertEqual(kinds(src), ["duplicate_member_name"])
    def test_member_method_name_collision(self):
        for body in ("    X = 1\n    def X(self): pass\n",
                     "    def X(self): pass\n    X = 1\n"):
            self.assertEqual(kinds(IMP + "class A(Enum):\n" + body),
                             ["duplicate_member_name"], body)
    def test_annotation_only_then_member_safe(self):
        src = IMP + "class A(Enum):\n    X: int\n    X = 1\n    Y = 2\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_reserved_sunder_and_mro(self):
        for name in ("_y_", "mro"):
            src = IMP + f"class A(Enum):\n    {name} = 1\n    W = 2\n"
            self.assertEqual(kinds(src), ["reserved_member_name"], name)
    def test_single_underscore_is_member(self):
        src = IMP + "class A(Enum):\n    _x = 1\n    W = 1\n"
        self.assertEqual(kinds(src), ["alias_member"])
    def test_dunder_not_member(self):
        src = IMP + "class A(Enum):\n    __x__ = 1\n    W = 1\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_ignore_names_excluded(self):
        src = IMP + ("class A(Enum):\n    _ignore_ = 'Q R'\n"
                     "    Q = 1\n    R = 1\n    W = 2\n")
        self.assertEqual(one(src)["status"], "clean")
    def test_dynamic_ignore_unknown(self):
        src = IMP + ("class A(Enum):\n    _ignore_ = NAMES\n"
                     "    Q = 1\n    W = 2\n")
        self.assertEqual(one(src)["status"], "unknown")
    def test_auto_collision_explicit_after(self):
        src = IMP + "class A(Enum):\n    X = auto()\n    Y = 1\n"
        self.assertEqual(kinds(src), ["alias_member"])
    def test_auto_after_explicit_collision(self):
        src = IMP + ("class A(Enum):\n    X = 5\n    Y = auto()\n"
                     "    Z = 6\n")
        self.assertEqual(kinds(src), ["alias_member"])
    def test_auto_distinct_safe(self):
        src = IMP + "class A(Enum):\n    X = auto()\n    Y = auto()\n"
        self.assertEqual(one(src)["status"], "clean")
    def test_flag_auto_powers(self):
        src = IMP + ("class A(Flag):\n    X = 3\n    Y = auto()\n"
                     "    Z = 4\n")
        self.assertEqual(kinds(src), ["alias_member"])
    def test_flag_composite_not_judged(self):
        src = IMP + ("class A(Flag):\n    X = 1\n    Y = 2\n"
                     "    W = 3\n")
        self.assertEqual(one(src)["status"], "clean")
    def test_strenum_auto_name(self):
        src = IMP + "class A(StrEnum):\n    X = auto()\n    Y = 'x'\n"
        self.assertEqual(kinds(src), ["alias_member"])
    def test_intenum_alias(self):
        src = IMP + "class A(IntEnum):\n    X = 1\n    Y = 1\n"
        self.assertEqual(kinds(src), ["alias_member"])
    def test_import_aliases(self):
        src = ("from enum import Enum as E, unique as u\n"
               "@u\nclass A(E):\n    X = 1\n    Y = 1\n")
        self.assertEqual(kinds(src), ["unique_duplicate_value"])
    def test_module_attribute_base(self):
        src = ("import enum\nclass A(enum.Enum):\n"
               "    X = 1\n    Y = 1\n")
        self.assertEqual(kinds(src), ["alias_member"])
    def test_unimported_enum_not_site(self):
        src = "class A(Enum):\n    X = 1\n    Y = 1\n"
        r = one(src)
        self.assertEqual(r["status"], "no_sites")
        self.assertEqual(r["counts"]["sites"], 0)
    def test_shadowed_enum_unknown(self):
        src = IMP + ("Enum = object\nclass A(Enum):\n"
                     "    X = 1\n    Y = 1\n")
        r = one(src)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["status"], "unknown")
    def test_mixin_base_recognised(self):
        src = IMP + "class A(str, Enum):\n    X = 'a'\n    Y = 'a'\n"
        self.assertEqual(kinds(src), ["alias_member"])
    def test_metaclass_recognised(self):
        src = ("from enum import EnumType\n"
               "class A(metaclass=EnumType):\n    X = 1\n    Y = 1\n")
        self.assertEqual(kinds(src), ["alias_member"])
    def test_extending_membered_enum(self):
        src = IMP + ("class A(Enum):\n    X = 1\n"
                     "class B(A):\n    Y = 2\n")
        self.assertEqual(kinds(src),
                         ["extending_enum_with_members"])
    def test_subclass_of_memberless_enum(self):
        src = IMP + ("class A(Enum):\n    def label(self): pass\n"
                     "class B(A):\n    X = 1\n    Y = 1\n")
        self.assertEqual(kinds(src), ["alias_member"])
    def test_dynamic_value_skipped_not_safe(self):
        src = IMP + "class A(Enum):\n    X = compute()\n    Y = 1\n"
        r = one(src)
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["counts"]["safe"], 0)
        self.assertEqual(r["findings"], [])
    def test_dynamic_plus_provable_alias(self):
        src = IMP + ("class A(Enum):\n    X = compute()\n"
                     "    Y = 1\n    Z = 1\n")
        self.assertEqual(kinds(src), ["alias_member"])
    def test_new_transform_duplicate_unknown(self):
        src = IMP + ("class A(Enum):\n    X = 1\n    Y = 1\n"
                     "    def __new__(cls, v):\n"
                     "        obj = object.__new__(cls)\n"
                     "        obj._value_ = v\n"
                     "        return obj\n")
        r = one(src)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["status"], "unknown")
    def test_conditional_body_unknown(self):
        src = IMP + ("class A(Enum):\n    X = 1\n"
                     "    if FLAG:\n        Y = 2\n")
        self.assertEqual(one(src)["status"], "unknown")
    def test_descriptor_assignment_not_member(self):
        src = IMP + ("class A(Enum):\n    X = 1\n"
                     "    label = property(lambda self: 'x')\n")
        self.assertEqual(one(src)["status"], "clean")
    def test_functional_string_duplicate_name(self):
        src = IMP + "A = Enum('A', 'X Y X')\n"
        self.assertEqual(kinds(src), ["duplicate_member_name"])
    def test_functional_pairs_alias(self):
        src = IMP + "A = Enum('A', [('X', 1), ('Y', 1)])\n"
        self.assertEqual(kinds(src), ["alias_member"])
    def test_functional_dict_duplicate_key(self):
        src = IMP + "A = Enum('A', {'X': 1, 'X': 2})\n"
        self.assertEqual(kinds(src), ["duplicate_member_name"])
    def test_functional_safe(self):
        src = IMP + "A = Enum('A', 'X Y Z')\n"
        r = one(src)
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["safe"], 1)
    def test_functional_dynamic_skipped(self):
        src = IMP + "A = Enum('A', NAMES)\n"
        r = one(src)
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)
        self.assertEqual(r["findings"], [])
    def test_invalid_enum_call(self):
        for call in ("Enum()", "Enum('A', 'X', 'mod', 'qual')",
                     "Enum('A', 'X', bogus=1)"):
            self.assertEqual(kinds(IMP + f"A = {call}\n"),
                             ["invalid_enum_call"], call)
    def test_no_sites_never_clean(self):
        r = one("x = 1\n")
        self.assertEqual(r["status"], "no_sites")
    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"m.py": 3})["status"], "bad_input")
    def test_parse_error_unknown(self):
        r = one("class A(:\n")
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)
    def test_identity_stable_across_line_moves(self):
        a = IMP + "class A(Enum):\n    X = 1\n    Y = 1\n"
        b = IMP + "\n\n\nclass A(Enum):\n    X = 1\n    Y = 1\n"
        self.assertEqual(one(a)["findings"][0]["identity"],
                         one(b)["findings"][0]["identity"])
    def test_no_raw_value_in_detail(self):
        src = IMP + ("class A(Enum):\n    X = 'secret-value'\n"
                     "    Y = 'secret-value'\n")
        self.assertNotIn("secret-value",
                         one(src)["findings"][0]["detail"])
    def test_duplicates_distinct(self):
        src = IMP + ("class A(Enum):\n    X = 1\n    Y = 1\n"
                     "class B(Enum):\n    X = 1\n    Y = 1\n")
        ids = [f["identity"] for f in one(src)["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)
    def test_qualname_nested(self):
        src = IMP + ("class Outer:\n    class A(Enum):\n"
                     "        X = 1\n        Y = 1\n")
        self.assertEqual(one(src)["findings"][0]["qualname"],
                         "Outer.A")
    def test_exempt_tests_opt_in(self):
        src = IMP + "class A(Enum):\n    X = 1\n    Y = 1\n"
        r = scan({"tests/test_a.py": src}, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])
        r2 = scan({"tests/test_a.py": src})
        self.assertEqual(len(r2["findings"]), 1)
    def test_exclusions_named(self):
        src = IMP + "class A(Enum):\n    X = 1\n    Y = 1\n"
        identity = one(src)["findings"][0]["identity"]
        r = one(src, exclusions=[identity, "deadbeef00"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])
    def test_ratchet_ok_stale_regression(self):
        src = IMP + "class A(Enum):\n    X = 1\n    Y = 1\n"
        result = one(src)
        identity = result["findings"][0]["identity"]
        self.assertEqual(ratchet(result, [identity])["status"], "ok")
        stale = ratchet(result, [identity, "0123456789"])
        self.assertEqual(stale["status"], "ok")
        self.assertEqual(stale["stale"], ["0123456789"])
        self.assertEqual(ratchet(result, [])["status"],
                         "regression")
    def test_ratchet_falling_total_regression(self):
        two = IMP + ("class A(Enum):\n    X = 1\n    Y = 1\n"
                     "class B(Enum):\n    X = 1\n    Y = 1\n")
        baseline = [f["identity"] for f in one(two)["findings"]]
        changed = IMP + "class C(Enum):\n    X = 1\n    Y = 1\n"
        result = one(changed)
        self.assertLess(len(result["findings"]), len(baseline))
        self.assertEqual(ratchet(result, baseline)["status"],
                         "regression")
    def test_ratchet_unknown_cannot_pass(self):
        self.assertEqual(ratchet(one("x = 1\n"), [])["status"],
                         "unknown")
        self.assertEqual(ratchet({"nope": 1}, [])["status"],
                         "bad_input")
    def test_denominator_counts(self):
        src = IMP + ("class A(Enum):\n    X = 1\n    Y = 2\n"
                     "class B(Enum):\n    X = compute()\n"
                     "class C:\n    X = 1\n    Y = 1\n")
        r = one(src)
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["dynamic_skipped"], 1)

if __name__ == "__main__":
    unittest.main()
