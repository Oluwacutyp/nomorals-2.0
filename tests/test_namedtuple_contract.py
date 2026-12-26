import unittest

from nomorals.agents.namedtuple_contract import check_ratchet, scan

HDR = "from typing import NamedTuple, Generic, TypeVar\n"
CHDR = "from collections import namedtuple\n"


def kinds(src, **kw):
    r = scan({"a.py": src}, **kw)
    return r, [f["kind"] for f in r["findings"]]


class NamedTupleContractTest(unittest.TestCase):
    def test_plain_clean(self):
        r, k = kinds(HDR + "class P(NamedTuple):\n x: int\n y: int = 2\n")
        self.assertEqual((r["verdict"], k, r["sites"]), ("clean", [], 1))
        self.assertEqual(r["safe"]["namedtuple_class"], 1)

    def test_generic_clean(self):
        r, k = kinds(HDR + "T = TypeVar('T')\nclass P(NamedTuple, Generic[T]):\n x: T\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["generic_namedtuple"], 1)

    def test_non_namedtuple_base(self):
        _, k = kinds(HDR + "class P(NamedTuple, dict):\n x: int\n")
        self.assertEqual(k, ["namedtuple_non_namedtuple_base"])
        _, k = kinds(HDR + "class P(NamedTuple, tuple):\n x: int\n")
        self.assertEqual(k, ["namedtuple_non_namedtuple_base"])

    def test_plain_class_base_beside(self):
        _, k = kinds(HDR + "class Q:\n pass\nclass P(NamedTuple, Q):\n x: int\n")
        self.assertEqual(k, ["namedtuple_non_namedtuple_base"])

    def test_concrete_beside_namedtuple(self):
        src = HDR + "class A(NamedTuple):\n x: int\nclass B(A, NamedTuple):\n y: int\n"
        _, k = kinds(src)
        self.assertEqual(k, ["namedtuple_non_namedtuple_base"])

    def test_unknown_keyword(self):
        _, k = kinds(HDR + "class P(NamedTuple, total=False):\n x: int\n")
        self.assertEqual(k, ["namedtuple_unknown_keyword"])

    def test_field_ordering(self):
        _, k = kinds(HDR + "class P(NamedTuple):\n x: int = 1\n y: int\n")
        self.assertEqual(k, ["field_ordering"])

    def test_duplicate_field(self):
        _, k = kinds(HDR + "class P(NamedTuple):\n x: int\n x: str\n")
        self.assertEqual(k, ["duplicate_field"])

    def test_underscore_field(self):
        _, k = kinds(HDR + "class P(NamedTuple):\n _x: int\n")
        self.assertEqual(k, ["invalid_field_name"])

    def test_method_property_attribute_safe(self):
        src = HDR + ("class P(NamedTuple):\n x: int\n z = 5\n"
                     " def m(self):\n  return self.x\n"
                     " @property\n def d(self):\n  return self.x * 2\n")
        r, k = kinds(src)
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["member"], 3)

    def test_subclass_field_ignored(self):
        src = HDR + "class A(NamedTuple):\n x: int\nclass B(A):\n y: int\n"
        r, k = kinds(src)
        self.assertEqual(k, ["subclass_field_ignored"])
        self.assertEqual(r["sites"], 2)

    def test_subclass_method_safe(self):
        src = HDR + ("class A(NamedTuple):\n x: int\nclass B(A):\n"
                     " def m(self):\n  return 1\n")
        r, k = kinds(src)
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["concrete_subclass"], 1)

    def test_subclass_of_functional_field_ignored(self):
        src = CHDR + "A = namedtuple('A', ['x'])\nclass B(A):\n y: int\n"
        _, k = kinds(src)
        self.assertEqual(k, ["subclass_field_ignored"])

    def test_functional_clean(self):
        r, k = kinds(HDR + "P = NamedTuple('P', [('x', int), ('y', str)])\n")
        self.assertEqual((k, r["safe"]["functional_namedtuple"]), ([], 1))

    def test_functional_kwargs_clean(self):
        _, k = kinds(HDR + "P = NamedTuple('P', x=int)\n")
        self.assertEqual(k, [])

    def test_functional_duplicate(self):
        _, k = kinds(HDR + "P = NamedTuple('P', [('x', int), ('x', str)])\n")
        self.assertEqual(k, ["duplicate_field"])

    def test_functional_invalid_fields(self):
        for field in ("_x", "x-y", "class"):
            _, k = kinds(HDR + f"P = NamedTuple('P', [({field!r}, int)])\n")
            self.assertEqual(k, ["invalid_field_name"], field)

    def test_functional_name_mismatch(self):
        _, k = kinds(HDR + "P = NamedTuple('Q', [('x', int)])\n")
        self.assertEqual(k, ["functional_name_mismatch"])

    def test_invalid_typename(self):
        _, k = kinds(HDR + "P = NamedTuple('x-y', [('x', int)])\n")
        self.assertEqual(k, ["invalid_typename"])
        _, k = kinds(CHDR + "P = namedtuple('class', ['x'])\n")
        self.assertEqual(k, ["invalid_typename"])

    def test_functional_shape(self):
        _, k = kinds(HDR + "P = NamedTuple('P', [('x',)])\n")
        self.assertEqual(k, ["functional_shape"])
        _, k = kinds(HDR + "P = NamedTuple('P', [(1, int)])\n")
        self.assertEqual(k, ["functional_shape"])
        _, k = kinds(HDR + "P = NamedTuple('P')\n")
        self.assertEqual(k, ["functional_shape"])
        _, k = kinds(HDR + "P = NamedTuple('P', [('x', int)], y=int)\n")
        self.assertIn("functional_shape", k)

    def test_collections_clean_forms(self):
        for fields in ("['x', 'y']", "('x', 'y')", "'x y'", "'x, y'"):
            r, k = kinds(CHDR + f"P = namedtuple('P', {fields})\n")
            self.assertEqual(k, [], fields)
            self.assertEqual(r["safe"]["collections_namedtuple"], 1)

    def test_collections_duplicate_and_invalid(self):
        _, k = kinds(CHDR + "P = namedtuple('P', ['x', 'x'])\n")
        self.assertEqual(k, ["duplicate_field"])
        _, k = kinds(CHDR + "P = namedtuple('P', ['_x'])\n")
        self.assertEqual(k, ["invalid_field_name"])

    def test_rename_legalises(self):
        r, k = kinds(CHDR + "P = namedtuple('P', ['x', 'x', '_y', 'class'], rename=True)\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["rename_namedtuple"], 1)

    def test_rename_not_bool(self):
        _, k = kinds(CHDR + "P = namedtuple('P', ['x', 'x'], rename=1)\n")
        self.assertEqual(k, ["rename_not_bool"])

    def test_defaults(self):
        _, k = kinds(CHDR + "P = namedtuple('P', ['x', 'y'], defaults=[2])\n")
        self.assertEqual(k, [])
        _, k = kinds(CHDR + "P = namedtuple('P', ['x'], defaults=[1, 2])\n")
        self.assertEqual(k, ["defaults_overflow"])
        _, k = kinds(CHDR + "P = namedtuple('P', ['x'], defaults=1)\n")
        self.assertEqual(k, ["defaults_not_iterable"])

    def test_functional_unknown_keyword(self):
        _, k = kinds(CHDR + "P = namedtuple('P', ['x'], bogus=1)\n")
        self.assertEqual(k, ["functional_unknown_keyword"])

    def test_alias_and_attribute_markers(self):
        _, k = kinds("from typing import NamedTuple as NT\nclass P(NT):\n x: int = 1\n y: int\n")
        self.assertEqual(k, ["field_ordering"])
        _, k = kinds("import typing\nP = typing.NamedTuple('P', [('x', int), ('x', int)])\n")
        self.assertEqual(k, ["duplicate_field"])
        _, k = kinds("import collections\nP = collections.namedtuple('P', ['x', 'x'])\n")
        self.assertEqual(k, ["duplicate_field"])

    def test_foreign_marker_unknown(self):
        r, k = kinds("from foo import NamedTuple\nclass P(NamedTuple):\n x: int\n")
        self.assertEqual((k, r["verdict"]), ([], "unknown"))
        self.assertGreaterEqual(r["unknown"], 1)

    def test_shadowed_marker_unknown(self):
        r, k = kinds(HDR + "NamedTuple = object\nclass P(NamedTuple):\n x: int\n")
        self.assertEqual(k, [])
        self.assertEqual(r["verdict"], "unknown")

    def test_decorated_and_nested_unknown(self):
        r, _ = kinds(HDR + "@dec\nclass P(NamedTuple):\n x: int\n")
        self.assertEqual(r["verdict"], "unknown")
        r, _ = kinds(HDR + "def f():\n class P(NamedTuple):\n  x: int\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_dynamic_fields_unknown(self):
        r, k = kinds(CHDR + "P = namedtuple('P', FIELDS)\n")
        self.assertEqual(k, [])
        self.assertGreaterEqual(r["unknown"], 1)
        r, _ = kinds(CHDR + "P = namedtuple('P', ['x'], defaults=DEFS)\n")
        self.assertGreaterEqual(r["unknown"], 1)
        r, _ = kinds(CHDR + "P = namedtuple('P', ['x'], rename=FLAG)\n")
        self.assertGreaterEqual(r["unknown"], 1)

    def test_no_sites_never_clean(self):
        r = scan({"a.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")

    def test_parse_unknown(self):
        r = scan({"a.py": "class P(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"a.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")

    def test_identity_line_move_stable(self):
        src = HDR + "class P(NamedTuple):\n x: int = 1\n y: int\n"
        a = scan({"a.py": src})["findings"][0]["id"]
        b = scan({"a.py": "\n\n" + src})["findings"][0]["id"]
        self.assertEqual(a, b)

    def test_test_exempt_and_opt_in(self):
        src = HDR + "class P(NamedTuple):\n x: int = 1\n y: int\n"
        r = scan({"tests/test_a.py": src})
        self.assertEqual((r["exempted"], r["findings"]), (1, []))
        r = scan({"tests/test_a.py": src}, include_tests=True)
        self.assertEqual(len(r["findings"]), 1)

    def test_exclusions(self):
        src = HDR + "class P(NamedTuple):\n x: int = 1\n y: int\n"
        fid = scan({"a.py": src})["findings"][0]["id"]
        r = scan({"a.py": src}, exclusions=[fid, "deadbeef"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["exclusions_used"], [fid])
        self.assertEqual(r["exclusions_unused"], ["deadbeef"])

    def test_ratchet(self):
        src = HDR + "class P(NamedTuple):\n x: int = 1\n y: int\n"
        r = scan({"a.py": src})
        fid = r["findings"][0]["id"]
        self.assertTrue(check_ratchet([fid], r)["passed"])
        bad = check_ratchet([], r)
        self.assertEqual(bad["verdict"], "regression")
        self.assertFalse(bad["passed"])
        clean = scan({"a.py": HDR + "class P(NamedTuple):\n x: int\n"})
        ok = check_ratchet([fid], clean)
        self.assertTrue(ok["passed"])
        self.assertEqual(ok["fixed"], [fid])
        self.assertEqual(check_ratchet([], scan({}))["verdict"],
                         "unknown_scan")
        self.assertEqual(check_ratchet("x", r)["verdict"], "bad_input")

    def test_denominator_counts_definitions(self):
        src = HDR + CHDR + ("class P(NamedTuple):\n x: int\n"
                            "Q = NamedTuple('Q', [('a', int)])\n"
                            "R = namedtuple('R', ['b'])\n")
        r = scan({"a.py": src})
        self.assertEqual((r["sites"], r["verdict"]), (3, "clean"))


if __name__ == "__main__":
    unittest.main()
