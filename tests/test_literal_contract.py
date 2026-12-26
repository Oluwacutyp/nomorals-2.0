import unittest

from nomorals.agents.literal_contract import (
    KINDS, check_ratchet, identities, scan_sources)

HDR = "from typing import Literal, Final\n"


def scan(src, **kw):
    return scan_sources({"pkg/mod.py": HDR + src}, **kw)


def kinds(src, **kw):
    return [f["kind"] for f in scan(src, **kw)["findings"]]


class LiteralContractTest(unittest.TestCase):
    def test_clean_basic(self):
        r = scan("x: Literal[1, 'a', None, b'b', -2]\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["safe"], 1)
        self.assertEqual(r["denominator"], 1)

    def test_alias_and_attribute_marker(self):
        r = scan_sources({"pkg/mod.py":
            "import typing\nX = typing.Literal['a', 'b']\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_alias_import_name(self):
        r = scan_sources({"pkg/mod.py":
            "from typing import Literal as Lit\nx: Lit[1]\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_duplicate(self):
        self.assertEqual(kinds("x: Literal[1, 1]\n"), ["duplicate_literal"])

    def test_duplicate_bool_int(self):
        self.assertEqual(kinds("x: Literal[1, True]\n"),
                         ["duplicate_literal"])

    def test_duplicate_nested(self):
        self.assertEqual(kinds("x: Literal[Literal[1], 1]\n"),
                         ["duplicate_literal"])

    def test_nested_clean(self):
        self.assertEqual(scan("x: Literal[Literal[1], 2]\n")["verdict"],
                         "clean")

    def test_non_literal_expr(self):
        self.assertEqual(kinds("x: Literal[1 + 2]\n"),
                         ["non_literal_argument"])

    def test_non_literal_call(self):
        self.assertEqual(kinds("x: Literal[len('a')]\n"),
                         ["non_literal_argument"])

    def test_non_literal_collection(self):
        self.assertEqual(kinds("x: Literal[[1]]\n"),
                         ["non_literal_argument"])

    def test_non_literal_variable(self):
        self.assertEqual(kinds("v = 1\nx: Literal[v]\n"),
                         ["non_literal_argument"])

    def test_non_literal_param(self):
        self.assertEqual(kinds("def f(v):\n    x: Literal[v]\n"),
                         ["non_literal_argument"])

    def test_non_literal_class_name(self):
        self.assertEqual(kinds("class C:\n    pass\nx: Literal[C]\n"),
                         ["non_literal_argument"])

    def test_final_const_safe_and_duplicate(self):
        self.assertEqual(scan("V: Final = 1\nx: Literal[V, 2]\n")["verdict"],
                         "clean")
        self.assertIn("duplicate_literal",
                      kinds("V: Final = 1\nx: Literal[V, 1]\n"))

    def test_imported_name_dynamic(self):
        r = scan("from other import V\nx: Literal[V]\n")
        self.assertEqual(r["dynamic_skipped"], 1)
        self.assertEqual(r["findings"], []); self.assertEqual(r["safe"], 0)

    def test_float_unsupported(self):
        self.assertEqual(kinds("x: Literal[1.5]\n"),
                         ["unsupported_literal_type"])

    def test_ellipsis_unsupported(self):
        self.assertEqual(kinds("x: Literal[...]\n"),
                         ["unsupported_literal_type"])

    def test_enum_member_safe(self):
        src = ("from enum import Enum\nclass Colour(Enum):\n    RED = 1\n"
               "x: Literal[Colour.RED]\n")
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_enum_member_missing(self):
        src = ("from enum import Enum\nclass Colour(Enum):\n    RED = 1\n"
               "x: Literal[Colour.PURPLE]\n")
        self.assertEqual(kinds(src), ["enum_member_missing"])

    def test_enum_duplicate(self):
        src = ("from enum import Enum\nclass Colour(Enum):\n    RED = 1\n"
               "x: Literal[Colour.RED, Colour.RED]\n")
        self.assertEqual(kinds(src), ["duplicate_literal"])

    def test_bare_literal_annotation(self):
        self.assertEqual(kinds("x: Literal\n"), ["bare_literal"])

    def test_bare_literal_alias(self):
        self.assertEqual(kinds("X = Literal\n"), ["bare_literal"])

    def test_call_form(self):
        self.assertEqual(kinds("x = Literal(1)\n"), ["literal_call_form"])

    def test_as_base(self):
        self.assertEqual(kinds("class C(Literal[1]):\n    pass\n"),
                         ["literal_as_base"])

    def test_isinstance(self):
        self.assertIn("literal_isinstance",
                      kinds("y = isinstance(1, Literal[1])\n"))

    def test_issubclass(self):
        self.assertIn("literal_isinstance",
                      kinds("y = issubclass(int, Literal[1])\n"))

    def test_string_annotation_judged(self):
        self.assertEqual(kinds("x: 'Literal[1, 1]'\n"),
                         ["duplicate_literal"])

    def test_string_annotation_clean(self):
        self.assertEqual(scan("x: 'Literal[1, 2]'\n")["verdict"], "clean")

    def test_return_annotation(self):
        self.assertEqual(kinds("def f() -> Literal[1, 1]:\n    return 1\n"),
                         ["duplicate_literal"])

    def test_foreign_marker_outside_denominator(self):
        r = scan_sources({"pkg/mod.py": "x: Literal[1, 1]\n"})
        self.assertEqual(r["verdict"], "unknown")  # unimported, not foreign

    def test_shadowed_unknown(self):
        r = scan("Literal = int\nx: Literal[1]\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_star_import_unknown(self):
        r = scan_sources({"pkg/mod.py":
            "from typing import *\nx: Literal[1]\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = scan("x: int = 1\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_bad_input_and_no_sources(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"], "bad_input")

    def test_parse_error_unknown(self):
        r = scan_sources({"pkg/mod.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_test_path_exempt_opt_in(self):
        src = {"tests/test_x.py": HDR + "x: Literal[1, 1]\n"}
        self.assertEqual(scan_sources(src)["exempt_sources"], 1)
        self.assertEqual(scan_sources(src, include_tests=True)["verdict"],
                         "findings")

    def test_exclusions_counted_unused_named(self):
        r = scan("x: Literal[1, 1]\n",
                 exclusions=["pkg/mod.py:x:duplicate_literal", "nope"])
        self.assertEqual(r["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["nope"])

    def test_identity_line_move_stable(self):
        a = identities(scan("\n\nx: Literal[1, 1]\n"))
        b = identities(scan("x: Literal[1, 1]\n"))
        self.assertEqual(a, b)

    def test_ratchet_ok_regression_unknown(self):
        clean = scan("x: Literal[1]\n")
        self.assertEqual(check_ratchet([], clean)["verdict"], "ok")
        bad = scan("x: Literal[1, 1]\n")
        self.assertEqual(check_ratchet([], bad)["verdict"], "regression")
        self.assertEqual(check_ratchet(identities(bad), bad)["verdict"],
                         "ok")
        unk = scan_sources({"pkg/mod.py": "x: Literal[1]\n"})
        self.assertEqual(check_ratchet([], unk)["verdict"], "unknown")
        self.assertEqual(check_ratchet("x", clean)["verdict"], "bad_input")

    def test_kinds_complete(self):
        self.assertEqual(len(KINDS), 8)


if __name__ == "__main__":
    unittest.main()
