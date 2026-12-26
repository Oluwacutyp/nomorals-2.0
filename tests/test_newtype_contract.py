import unittest

from nomorals.agents.newtype_contract import (
    check_ratchet,
    identities,
    scan_sources,
)

HDR = "from typing import NewType\n"


def scan(src, path="pkg/mod.py", **kw):
    return scan_sources({path: src}, **kw)


def kinds(result):
    return sorted(f["kind"] for f in result["findings"])


class ConstructionTests(unittest.TestCase):
    def test_well_shaped_clean(self):
        r = scan(HDR + "UserId = NewType('UserId', int)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual((r["denominator"], r["safe"]), (1, 1))

    def test_chained_supertype_safe(self):
        r = scan(HDR + "A = NewType('A', int)\nB = NewType('B', A)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"], 2)

    def test_keyword_form_safe(self):
        r = scan(HDR + "A = NewType(name='A', tp=int)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_alias_and_attribute_markers(self):
        r = scan("from typing_extensions import NewType as NT\n"
                 "A = NT('B', int)\n")
        self.assertEqual(kinds(r), ["name_mismatch"])
        r = scan("import typing as t\nA = t.NewType('B', int)\n")
        self.assertEqual(kinds(r), ["name_mismatch"])

    def test_missing_supertype_shape(self):
        r = scan(HDR + "A = NewType('A')\n")
        self.assertEqual(kinds(r), ["construction_shape"])

    def test_extra_positional_shape(self):
        r = scan(HDR + "A = NewType('A', int, str)\n")
        self.assertEqual(kinds(r), ["construction_shape"])

    def test_unknown_keyword_shape(self):
        r = scan(HDR + "A = NewType('A', int, bogus=1)\n")
        self.assertEqual(kinds(r), ["construction_shape"])

    def test_duplicate_argument_shape(self):
        r = scan(HDR + "A = NewType('A', tp=int, name='A')\n")
        self.assertEqual(kinds(r), ["construction_shape"])

    def test_name_not_str(self):
        for src in ("A = NewType(1, int)\n", "A = NewType('', int)\n",
                    "A = NewType(b'A', int)\n", "A = NewType(None, int)\n"):
            self.assertEqual(kinds(scan(HDR + src)), ["name_not_str"], src)

    def test_name_mismatch(self):
        r = scan(HDR + "X = NewType('Y', int)\n")
        self.assertEqual(kinds(r), ["name_mismatch"])
        self.assertEqual(r["findings"][0]["identity"],
                         "name_mismatch:pkg/mod.py:X")

    def test_supertype_not_type(self):
        for src in ("A = NewType('A', 1)\n", "A = NewType('A', None)\n",
                    "A = NewType('A', 'int')\n", "A = NewType('A', [int])\n",
                    "A = NewType('A', lambda x: x)\n"):
            self.assertEqual(kinds(scan(HDR + src)), ["supertype_not_type"], src)

    def test_subscript_supertype_safe(self):
        r = scan(HDR + "A = NewType('A', list[int])\n")
        self.assertEqual(r["verdict"], "clean")

    def test_circular_supertype(self):
        r = scan(HDR + "A = NewType('A', A)\n")
        self.assertEqual(kinds(r), ["circular_supertype"])

    def test_definition_in_function(self):
        r = scan(HDR + "def f():\n    A = NewType('A', int)\n    return A\n")
        self.assertEqual(kinds(r), ["definition_position"])

    def test_definition_in_class(self):
        r = scan(HDR + "class C:\n    A = NewType('A', int)\n")
        self.assertEqual(kinds(r), ["definition_position"])

    def test_unassigned(self):
        r = scan(HDR + "NewType('A', int)\n")
        self.assertEqual(kinds(r), ["definition_target"])

    def test_tuple_target(self):
        r = scan(HDR + "A, B = NewType('A', int), NewType('B', str)\n")
        self.assertIn("definition_target", kinds(r))

    def test_redefinition(self):
        r = scan(HDR + "A = NewType('A', int)\nA = NewType('A', str)\n")
        self.assertEqual(kinds(r), ["newtype_redefinition"])

    def test_annotated_assignment_safe(self):
        r = scan(HDR + "A: object = NewType('A', int)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_dynamic_name_skipped(self):
        r = scan(HDR + "A = NewType(NAME, int)\n")
        self.assertEqual(r["dynamic_skipped"], 1)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["safe"], 0)

    def test_dynamic_supertype_call_skipped(self):
        r = scan(HDR + "A = NewType('A', make_type())\n")
        self.assertEqual(r["dynamic_skipped"], 1)
        self.assertEqual(r["safe"], 0)


class UseSiteTests(unittest.TestCase):
    BASE = HDR + "UserId = NewType('UserId', int)\n"

    def test_subclassed(self):
        r = scan(self.BASE + "class C(UserId):\n    pass\n")
        self.assertEqual(kinds(r), ["newtype_subclassed"])

    def test_isinstance(self):
        r = scan(self.BASE + "ok = isinstance(5, UserId)\n")
        self.assertEqual(kinds(r), ["newtype_isinstance"])

    def test_issubclass_tuple_member(self):
        r = scan(self.BASE + "ok = issubclass(int, (str, UserId))\n")
        self.assertEqual(kinds(r), ["newtype_isinstance"])

    def test_isinstance_plain_type_safe_outside_denominator(self):
        r = scan(self.BASE + "ok = isinstance(5, int)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"], 1)

    def test_call_one_arg_safe(self):
        r = scan(self.BASE + "x = UserId(5)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual((r["denominator"], r["safe"]), (2, 2))

    def test_call_shape(self):
        for src in ("x = UserId()\n", "x = UserId(1, 2)\n", "x = UserId(v=1)\n"):
            self.assertEqual(kinds(scan(self.BASE + src)), ["call_shape"], src)

    def test_annotation_use_not_denominator(self):
        r = scan(self.BASE + "def f(x: UserId) -> UserId:\n    return x\n")
        self.assertEqual(r["denominator"], 1)
        self.assertEqual(r["verdict"], "clean")


class UnknownAndForeignTests(unittest.TestCase):
    def test_foreign_marker_outside_denominator(self):
        r = scan("A = other.NewType('B', 1)\n")
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["denominator"], 0)

    def test_locally_defined_newtype_foreign(self):
        r = scan("class NewType:\n    pass\nA = NewType('B', 1)\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_unimported_unknown_blocks_clean(self):
        r = scan("A = NewType('A', int)\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertTrue(r["unknown"])

    def test_star_import_unknown(self):
        r = scan("from typing import *\nA = NewType('A', int)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_marker_unknown(self):
        r = scan(HDR + "NewType = something\nA = NewType('A', int)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_param_shadowed_call_unknown_or_foreign(self):
        src = (HDR + "UserId = NewType('UserId', int)\n"
               "def f(UserId):\n    return UserId(1, 2)\n")
        r = scan(src)
        self.assertEqual(r["findings"], [])

    def test_conditional_definition_unknown(self):
        src = HDR + "if FLAG:\n    A = NewType('A', int)\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_name_use_unknown(self):
        src = (HDR + "if FLAG:\n    A = NewType('A', int)\n"
               "x = A(1)\n")
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")

    def test_starred_arguments_unknown(self):
        r = scan(HDR + "A = NewType(*ARGS)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_parse_error_unknown(self):
        r = scan("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "parse_error")

    def test_no_sites_never_clean(self):
        r = scan("x = 1\n")
        self.assertEqual(r["verdict"], "no_sites")


class ScanPolicyTests(unittest.TestCase):
    def test_bad_input(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"], "bad_input")
        self.assertEqual(
            scan_sources({"a.py": "x=1\n"}, exclusions=[1])["verdict"],
            "bad_input")

    def test_no_sources(self):
        self.assertEqual(scan_sources({})["verdict"], "no_sources")

    def test_test_files_exempt_by_default(self):
        src = HDR + "X = NewType('Y', int)\n"
        r = scan(src, path="tests/test_thing.py")
        self.assertEqual(r["exempt_sources"], 1)
        self.assertEqual(r["findings"], [])
        r = scan(src, path="tests/test_thing.py", include_tests=True)
        self.assertEqual(kinds(r), ["name_mismatch"])

    def test_exclusions_counted_and_unused_named(self):
        src = HDR + "X = NewType('Y', int)\n"
        ident = "name_mismatch:pkg/mod.py:X"
        r = scan(src, exclusions=[ident, "name_mismatch:pkg/mod.py:Z"])
        self.assertEqual(r["excluded"], 1)
        self.assertEqual(r["unused_exclusions"],
                         ["name_mismatch:pkg/mod.py:Z"])
        self.assertEqual(r["findings"], [])

    def test_identity_line_move_stable(self):
        a = scan(HDR + "X = NewType('Y', int)\n")
        b = scan("\n\n\n" + HDR + "\nX = NewType('Y', int)\n")
        self.assertEqual(identities(a), identities(b))

    def test_duplicate_identities_disambiguated(self):
        src = HDR + "X = NewType('Y', int)\nX = NewType('Z', int)\n"
        r = scan(src)
        ids = identities(r)
        self.assertEqual(len(ids), len(set(ids)))

    def test_no_raw_source_in_findings(self):
        r = scan(HDR + "X = NewType('secret_name', int)\n")
        self.assertNotIn("secret_name", str(r["findings"]))

    def test_counts_by_kind(self):
        src = HDR + "X = NewType('Y', 1)\n"
        r = scan(src)
        self.assertEqual(r["counts"],
                         {"name_mismatch": 1, "supertype_not_type": 1})


class RatchetTests(unittest.TestCase):
    SRC = HDR + "X = NewType('Y', int)\n"

    def test_ratchet_ok_and_resolved(self):
        r = scan(self.SRC)
        out = check_ratchet(identities(r), r)
        self.assertEqual(out["verdict"], "ok")
        clean = scan(HDR + "X = NewType('X', int)\n")
        out = check_ratchet(identities(r), clean)
        self.assertEqual(out["verdict"], "ok")
        self.assertEqual(out["resolved"], identities(r))

    def test_ratchet_regression(self):
        r = scan(self.SRC)
        out = check_ratchet([], r)
        self.assertEqual(out["verdict"], "regression")
        self.assertEqual(out["new"], identities(r))

    def test_ratchet_unknown_cannot_pass(self):
        r = scan("A = NewType('A', int)\n")
        self.assertEqual(check_ratchet([], r)["verdict"], "unknown")

    def test_ratchet_bad_input(self):
        self.assertEqual(check_ratchet("nope", scan(self.SRC))["verdict"],
                         "bad_input")
        self.assertEqual(check_ratchet([], None)["verdict"], "bad_input")


if __name__ == "__main__":
    unittest.main()
