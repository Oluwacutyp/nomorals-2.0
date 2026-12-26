import unittest

from nomorals.agents.return_shape import check_ratchet, scan_return_shape


def scan(src, path="pkg/mod.py", **kw):
    return scan_return_shape({path: src}, **kw)


def kinds(result):
    return [s["kind"] for s in result["sites"]]


class ReturnShapeTests(unittest.TestCase):
    def test_mixed_bare_value_red_all_value_green(self):
        bad = scan("def f(x):\n    if x:\n        return 1\n    return\n")
        self.assertEqual(kinds(bad), ["mixed_bare_value"])
        good = scan("def f(x):\n    if x:\n        return 1\n    return 0\n")
        self.assertEqual(good["verdict"], "consistent")
        self.assertTrue(good["ok"])

    def test_implicit_fallthrough(self):
        r = scan("def f(x):\n    if x:\n        return 1\n")
        self.assertEqual(kinds(r), ["implicit_none_fallthrough"])

    def test_explicit_none_idiom_safe(self):
        r = scan("def f(x):\n    if x:\n        return 1\n    return None\n")
        self.assertEqual(r["verdict"], "consistent")

    def test_optional_annotation_safe(self):
        for ann in ("int | None", "Optional[int]", "'int | None'"):
            r = scan(f"def f(x) -> {ann}:\n    if x:\n        return 1\n")
            self.assertEqual(r["verdict"], "consistent", ann)

    def test_annotated_bare_none_fallthrough(self):
        self.assertEqual(kinds(scan(
            "def f(x) -> int:\n    if x:\n        return 1\n    return\n")),
            ["annotated_bare_return"])
        self.assertEqual(kinds(scan(
            "def f(x) -> int:\n    if x:\n        return 1\n    return None\n")),
            ["annotated_none_return"])
        self.assertEqual(kinds(scan(
            "def f(x) -> int:\n    if x:\n        return 1\n")),
            ["annotated_fallthrough"])

    def test_value_in_none_annotated(self):
        r = scan("def f() -> None:\n    return 1\n")
        self.assertEqual(kinds(r), ["value_in_none_annotated"])

    def test_procedure_and_raise_only_safe(self):
        r = scan("def f(x):\n    if x:\n        return\n    print(x)\n"
                 "def g() -> int:\n    raise ValueError\n")
        self.assertEqual(r["verdict"], "consistent")
        self.assertEqual(r["functions"], 2)

    def test_generator_value_return_bare_safe(self):
        bad = scan("def f():\n    yield 1\n    return 2\n")
        self.assertEqual(kinds(bad), ["generator_value_return"])
        good = scan("def f():\n    yield 1\n    return\n")
        self.assertEqual(good["verdict"], "consistent")

    def test_init_value_new_safe(self):
        bad = scan("class C:\n    def __init__(self):\n        return 1\n")
        self.assertEqual(kinds(bad), ["init_value_return"])
        good = scan("class C:\n    def __new__(cls):\n        return object.__new__(cls)\n")
        self.assertEqual(good["verdict"], "consistent")

    def test_mixed_tuple_arity(self):
        r = scan("def f(x):\n    if x:\n        return 1, 2\n    return 1,\n")
        self.assertEqual(kinds(r), ["mixed_tuple_arity"])
        same = scan("def f(x):\n    if x:\n        return 1, 2\n    return 3, 4\n")
        self.assertEqual(same["verdict"], "consistent")

    def test_nested_scopes_separate(self):
        r = scan("def outer():\n    def inner(x):\n        if x:\n            return 1\n"
                 "    return inner\n")
        self.assertEqual([s["qualname"] for s in r["sites"]], ["outer.inner"])

    def test_exhaustive_branches_no_fallthrough(self):
        src = ("def f(x):\n    if x:\n        return 1\n    else:\n        return 0\n"
               "def g(x):\n    match x:\n        case 1:\n            return 1\n"
               "        case _:\n            return 0\n"
               "def h():\n    while True:\n        return 1\n")
        self.assertEqual(scan(src)["verdict"], "consistent")

    def test_while_true_break_falls_through(self):
        r = scan("def f(x):\n    while True:\n        if x:\n            break\n        return 1\n")
        self.assertEqual(kinds(r), ["implicit_none_fallthrough"])

    def test_try_handlers_exit(self):
        src = ("def f():\n    try:\n        return 1\n    except ValueError:\n"
               "        return 0\n")
        self.assertEqual(scan(src)["verdict"], "consistent")

    def test_async_function(self):
        r = scan("async def f(x):\n    if x:\n        return 1\n")
        self.assertEqual(kinds(r), ["implicit_none_fallthrough"])

    def test_overload_and_stub_unknown_not_clean(self):
        r = scan("from typing import overload\n@overload\ndef f(x: int) -> int: ...\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "overload_signature")
        stub = scan("def f() -> int:\n    ...\n")
        self.assertEqual(stub["verdict"], "unknown")

    def test_any_annotation_generic_rules(self):
        r = scan("def f(x) -> Any:\n    if x:\n        return 1\n    return\n")
        self.assertEqual(kinds(r), ["mixed_bare_value"])
        self.assertEqual(r["sites"][0]["annotation"], "any")

    def test_identity_stable_across_line_moves(self):
        a = scan("def f(x):\n    if x:\n        return 1\n    return\n")
        b = scan("\n\n\ndef f(x):\n    if x:\n        return 1\n    return\n")
        self.assertEqual(a["sites"][0]["identity"], b["sites"][0]["identity"])
        self.assertNotEqual(a["sites"][0]["line"], b["sites"][0]["line"])

    def test_redefinition_occurrence_suffix(self):
        src = ("def f(x):\n    if x:\n        return 1\n    return\n"
               "def f(x):\n    if x:\n        return 2\n    return\n")
        ids = [s["identity"] for s in scan(src)["sites"]]
        self.assertEqual(len(set(ids)), 2)
        self.assertTrue(ids[1].endswith("#2"))

    def test_test_exemption_opt_in(self):
        src = {"tests/test_mod.py": "def f(x):\n    if x:\n        return 1\n    return\n",
               "pkg/mod.py": "def g():\n    return 1\n"}
        self.assertEqual(len(scan_return_shape(src)["sites"]), 1)
        r = scan_return_shape(src, exempt_tests=True)
        self.assertEqual(r["verdict"], "consistent")
        self.assertEqual(r["exempt"], ["tests/test_mod.py"])

    def test_garbage_empty_parse_no_functions(self):
        self.assertEqual(scan_return_shape("nope")["verdict"], "bad_input")
        self.assertEqual(scan_return_shape({"a.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan_return_shape({})["verdict"], "no_sources")
        self.assertEqual(scan("def f(:\n")["verdict"], "unknown")
        self.assertEqual(scan("X = 1\n")["verdict"], "no_functions")
        self.assertFalse(scan("X = 1\n")["ok"])

    def test_exclusions_counted_unused_named(self):
        src = {"pkg/a.py": "def f(x):\n    if x:\n        return 1\n    return\n",
               "pkg/b.py": "def g():\n    return 1\n"}
        r = scan_return_shape(src, exclusions=["pkg/a.py", "pkg/zzz.py"])
        self.assertEqual(r["verdict"], "consistent")
        self.assertEqual(r["unused_exclusions"], ["pkg/zzz.py"])
        all_ex = scan_return_shape(src, exclusions=["pkg/a.py", "pkg/b.py"])
        self.assertEqual(all_ex["verdict"], "unknown")

    def test_ratchet_tighten_falling_total_stale_unknown(self):
        bad = scan("def f(x):\n    if x:\n        return 1\n    return\n")
        ident = bad["sites"][0]["identity"]
        self.assertTrue(check_ratchet([ident], bad)["ok"])
        self.assertEqual(check_ratchet([], bad)["verdict"], "regression")
        # Falling total hides nothing: baseline has 2, current 1 new.
        other = scan("def g(x):\n    if x:\n        return 1\n    return\n")
        r = check_ratchet([ident, "pkg/mod.py:old:mixed_bare_value"], other)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["stale"]), 2)
        clean = scan("def f():\n    return 1\n")
        ok = check_ratchet([ident], clean)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["stale"], [ident])
        self.assertEqual(check_ratchet([], scan("def f(:\n"))["verdict"], "unknown")
        self.assertEqual(check_ratchet("nope", clean)["verdict"], "bad_input")
        self.assertTrue(check_ratchet({"identities": [ident]}, bad)["ok"])


if __name__ == "__main__":
    unittest.main()
