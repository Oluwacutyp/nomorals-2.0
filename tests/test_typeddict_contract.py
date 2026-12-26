import unittest

from nomorals.agents.typeddict_contract import check_ratchet, scan

HDR = "from typing import TypedDict, Required, NotRequired, Generic, TypeVar\n"


def run(src, **kw):
    return scan({"mod.py": HDR + src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class TypedDictContractTests(unittest.TestCase):
    def test_plain_clean(self):
        r = run("class P(TypedDict):\n    x: int\n    y: NotRequired[str]\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["typeddict_class"], 1)
        self.assertEqual(r["sites"], 1)

    def test_total_false_clean(self):
        r = run("class P(TypedDict, total=False):\n    x: Required[int]\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["total_false_typeddict"], 1)

    def test_alias_and_attribute_markers(self):
        r = scan({"m.py": "import typing as t\n"
                          "class P(t.TypedDict):\n    x: int\n"})
        self.assertEqual(r["verdict"], "clean")
        r = scan({"m.py": "from typing import TypedDict as TD\n"
                          "class P(TD):\n    x: int\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_generic_base_safe(self):
        r = run("T = TypeVar('T')\n"
                "class P(TypedDict, Generic[T]):\n    x: T\n")
        self.assertEqual(r["verdict"], "clean")

    def test_multiple_typeddict_bases_safe(self):
        r = run("class A(TypedDict):\n    x: int\n"
                "class B(TypedDict):\n    y: int\n"
                "class C(A, B):\n    z: int\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["typeddict_class"], 3)

    def test_non_typeddict_builtin_base(self):
        r = run("class P(TypedDict, dict):\n    x: int\n")
        self.assertEqual(kinds(r), ["typeddict_non_typeddict_base"])

    def test_non_typeddict_plain_base(self):
        r = run("class Plain:\n    pass\n"
                "class P(Plain, TypedDict):\n    x: int\n")
        self.assertEqual(kinds(r), ["typeddict_non_typeddict_base"])

    def test_unknown_keyword(self):
        r = run("class P(TypedDict, foo=1):\n    x: int\n")
        self.assertEqual(kinds(r), ["typeddict_unknown_keyword"])

    def test_total_not_bool(self):
        for lit in ("1", "'no'", "None"):
            r = run(f"class P(TypedDict, total={lit}):\n    x: int\n")
            self.assertEqual(kinds(r), ["total_not_bool"], lit)

    def test_nonliteral_total_unknown(self):
        r = run("FLAG = True\nclass P(TypedDict, total=FLAG):\n    x: int\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_version_keyword_unknown(self):
        r = run("class P(TypedDict, closed=True):\n    x: int\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_method_member(self):
        r = run("class P(TypedDict):\n    x: int\n"
                "    def f(self):\n        return 1\n")
        self.assertEqual(kinds(r), ["typeddict_method_member"])

    def test_async_method_member(self):
        r = run("class P(TypedDict):\n    x: int\n"
                "    async def f(self):\n        return 1\n")
        self.assertEqual(kinds(r), ["typeddict_method_member"])

    def test_value_assignment_annotated(self):
        r = run("class P(TypedDict):\n    x: int = 1\n")
        self.assertEqual(kinds(r), ["typeddict_value_assignment"])

    def test_value_assignment_plain(self):
        r = run("class P(TypedDict):\n    x = 1\n")
        self.assertEqual(kinds(r), ["typeddict_value_assignment"])

    def test_duplicate_key(self):
        r = run("class P(TypedDict):\n    x: int\n    x: str\n")
        self.assertEqual(kinds(r), ["duplicate_typeddict_key"])

    def test_inherited_same_key_safe(self):
        r = run("class A(TypedDict):\n    x: int\n"
                "class B(A):\n    x: int\n    y: str\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["inherited_key_match"], 1)

    def test_inherited_annotation_conflict(self):
        r = run("class A(TypedDict):\n    x: int\n"
                "class B(A):\n    x: str\n")
        self.assertEqual(kinds(r), ["inherited_key_conflict"])
        self.assertIn("annotation", r["findings"][0]["detail"])

    def test_inherited_requiredness_conflict(self):
        r = run("class A(TypedDict):\n    x: int\n"
                "class B(A):\n    x: NotRequired[int]\n")
        self.assertEqual(kinds(r), ["inherited_key_conflict"])
        self.assertIn("requiredness", r["findings"][0]["detail"])

    def test_nested_required(self):
        r = run("class P(TypedDict):\n    x: NotRequired[Required[int]]\n")
        self.assertEqual(kinds(r), ["required_shape"])

    def test_deep_nested_required(self):
        r = run("class P(TypedDict):\n    x: list[NotRequired[int]]\n")
        self.assertEqual(kinds(r), ["required_shape"])

    def test_string_annotation_required(self):
        r = run("class P(TypedDict):\n    x: 'NotRequired[int]'\n")
        self.assertEqual(r["verdict"], "clean")
        r = run("def f(x: 'Required[int]'):\n    pass\n")
        self.assertEqual(kinds(r), ["required_outside_typeddict"])

    def test_functional_ancestor_key_conflict(self):
        r = run("A = TypedDict('A', {'x': int})\n"
                "class B(A):\n    x: str\n")
        self.assertEqual(kinds(r), ["inherited_key_conflict"])

    def test_bare_required(self):
        r = run("class P(TypedDict):\n    x: NotRequired\n")
        self.assertEqual(kinds(r), ["required_shape"])

    def test_required_outside_plain_class(self):
        r = run("class Plain:\n    x: NotRequired[int]\n")
        self.assertEqual(kinds(r), ["required_outside_typeddict"])

    def test_required_outside_function(self):
        r = run("def f(x: Required[int]) -> NotRequired[str]:\n"
                "    return 'a'\n")
        self.assertEqual(kinds(r), ["required_outside_typeddict"] * 2)

    def test_required_outside_module_var(self):
        r = run("x: NotRequired[int] = 1\n")
        self.assertEqual(kinds(r), ["required_outside_typeddict"])

    def test_functional_clean(self):
        r = run("P = TypedDict('P', {'x': int, 'y': NotRequired[str]})\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["functional_typeddict"], 1)

    def test_functional_total_false_clean(self):
        r = run("P = TypedDict('P', {'x': int}, total=False)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_functional_nonstring_key(self):
        r = run("P = TypedDict('P', {1: int})\n")
        self.assertEqual(kinds(r), ["typeddict_functional_key"])

    def test_functional_duplicate_key(self):
        r = run("P = TypedDict('P', {'x': int, 'x': str})\n")
        self.assertEqual(kinds(r), ["duplicate_typeddict_key"])

    def test_functional_name_mismatch(self):
        r = run("P = TypedDict('Q', {'x': int})\n")
        self.assertEqual(kinds(r), ["typeddict_functional_name_mismatch"])

    def test_functional_kwargs_deprecated(self):
        r = run("P = TypedDict('P', x=int)\n")
        self.assertEqual(kinds(r), ["typeddict_functional_kwargs"])

    def test_functional_bad_arity(self):
        r = run("P = TypedDict()\n")
        self.assertEqual(kinds(r), ["typeddict_functional_shape"])
        r = run("P = TypedDict('P', {'x': int}, False)\n")
        self.assertEqual(kinds(r), ["typeddict_functional_shape"])

    def test_functional_total_not_bool(self):
        r = run("P = TypedDict('P', {'x': int}, total=1)\n")
        self.assertEqual(kinds(r), ["total_not_bool"])
        self.assertEqual(r["findings"][0]["qualname"], "P")

    def test_runtime_check_isinstance(self):
        r = run("class P(TypedDict):\n    x: int\n"
                "ok = isinstance({}, P)\n")
        self.assertEqual(kinds(r), ["typeddict_runtime_check"])

    def test_runtime_check_issubclass_tuple(self):
        r = run("class P(TypedDict):\n    x: int\n"
                "ok = issubclass(dict, (int, P))\n")
        self.assertEqual(kinds(r), ["typeddict_runtime_check"])

    def test_runtime_check_functional(self):
        r = run("P = TypedDict('P', {'x': int})\nok = isinstance({}, P)\n")
        self.assertEqual(kinds(r), ["typeddict_runtime_check"])

    def test_runtime_check_plain_class_not_site(self):
        r = run("class Plain:\n    pass\nok = isinstance({}, Plain)\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_foreign_base_unknown(self):
        r = run("class P(TypedDict, Foreign):\n    x: int\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_unproven_marker_unknown(self):
        r = scan({"m.py": "class P(TypedDict):\n    x: int\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_foreign_marker_unknown(self):
        r = scan({"m.py": "from foo import TypedDict\n"
                          "class P(TypedDict):\n    x: int\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_marker_unknown(self):
        r = run("class TypedDict:\n    pass\n"
                "class P(TypedDict):\n    x: int\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_decorated_unknown(self):
        r = run("def dec(c):\n    return c\n@dec\n"
                "class P(TypedDict):\n    x: int\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_nested_typeddict_unknown(self):
        r = run("class Outer:\n    class P(TypedDict):\n        x: int\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_member_unknown(self):
        r = run("class P(TypedDict):\n    x: int\n"
                "    if True:\n        y: str\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = scan({"m.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["sites"], 0)

    def test_bad_input_and_empty(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"m.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")

    def test_parse_error_unknown(self):
        r = scan({"m.py": "class P(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_identity_line_move_stable(self):
        a = run("class P(TypedDict, dict):\n    x: int\n")
        b = run("\n\n\nclass P(TypedDict, dict):\n    x: int\n")
        self.assertEqual(a["findings"][0]["id"], b["findings"][0]["id"])

    def test_no_raw_source_in_findings(self):
        r = run("class P(TypedDict):\n    secret_key: int = 42\n")
        self.assertNotIn("42", str(r["findings"]))

    def test_test_exempt_and_opt_in(self):
        src = HDR + "class P(TypedDict, dict):\n    x: int\n"
        r = scan({"tests/test_mod.py": src})
        self.assertEqual(r["exempted"], 1)
        self.assertEqual(r["verdict"], "no_sites")
        r = scan({"tests/test_mod.py": src}, include_tests=True)
        self.assertEqual(kinds(r), ["typeddict_non_typeddict_base"])

    def test_exclusions_counted_and_unused_named(self):
        src = HDR + "class P(TypedDict, dict):\n    x: int\n"
        first = scan({"mod.py": src})
        fid = first["findings"][0]["id"]
        r = scan({"mod.py": src}, exclusions=(fid, "deadbeefdeadbeef"))
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["exclusions_used"], [fid])
        self.assertEqual(r["exclusions_unused"], ["deadbeefdeadbeef"])

    def test_ratchet_ok_and_regression(self):
        clean = run("class P(TypedDict):\n    x: int\n")
        self.assertTrue(check_ratchet([], clean)["passed"])
        bad = run("class P(TypedDict, dict):\n    x: int\n")
        r = check_ratchet([], bad)
        self.assertEqual(r["verdict"], "regression")
        self.assertFalse(r["passed"])
        ids = [f["id"] for f in bad["findings"]]
        self.assertTrue(check_ratchet(ids, bad)["passed"])
        fixed = check_ratchet(ids, clean)
        self.assertTrue(fixed["passed"])
        self.assertEqual(fixed["fixed"], ids)

    def test_ratchet_unknown_scan_cannot_pass(self):
        r = run("class P(TypedDict, Foreign):\n    x: int\n")
        self.assertEqual(check_ratchet([], r)["verdict"], "unknown_scan")
        self.assertEqual(check_ratchet("x", r)["verdict"], "bad_input")

    def test_denominator_counts_definitions_and_references(self):
        r = run("class P(TypedDict):\n    x: int\n"
                "Q = TypedDict('Q', {'y': int})\n"
                "ok = isinstance({}, P)\n")
        self.assertEqual(r["sites"], 3)


if __name__ == "__main__":
    unittest.main()
