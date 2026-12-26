import unittest

from nomorals.agents.always_raises import check_ratchet, scan_sources


def scan(src, **kw):
    return scan_sources({"pkg/mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class AlwaysRaises(unittest.TestCase):
    def test_seed_red_unannotated(self):
        r = scan("def fail():\n    raise ValueError('x')\n")
        self.assertEqual(kinds(r), ["always_raises_unannotated"])
        self.assertEqual(r["findings"][0]["detail"], "annotation=missing")

    def test_seed_green_annotated(self):
        r = scan("from typing import NoReturn\n"
                 "def fail() -> NoReturn:\n    raise ValueError('x')\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"], 1)

    def test_never_spellings(self):
        for ann in ("Never", "typing.NoReturn", "'NoReturn'"):
            r = scan(f"def fail() -> {ann}:\n    raise ValueError\n")
            self.assertEqual(r["verdict"], "clean", ann)

    def test_wrong_annotation_named(self):
        r = scan("def fail() -> int:\n    raise ValueError\n")
        self.assertEqual(r["findings"][0]["detail"], "annotation=int")

    def test_violated_never_return(self):
        r = scan("def fail() -> NoReturn:\n    return 1\n")
        self.assertEqual(kinds(r), ["never_annotation_violated"])
        self.assertIn("return", r["findings"][0]["detail"])

    def test_violated_never_fallthrough(self):
        r = scan("def fail(c) -> Never:\n    if c:\n        raise ValueError\n")
        self.assertEqual(kinds(r), ["never_annotation_violated"])

    def test_conditional_raise_safe(self):
        r = scan("def f(c):\n    if c:\n        raise ValueError\n    return 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_if_else_both_raise(self):
        r = scan("def f(c):\n    if c:\n        raise ValueError\n"
                 "    else:\n        raise KeyError\n")
        self.assertEqual(kinds(r), ["always_raises_unannotated"])

    def test_sys_exit_and_os_exit(self):
        r = scan("import sys, os\n"
                 "def a():\n    sys.exit(1)\n"
                 "def b():\n    os._exit(1)\n")
        self.assertEqual(len(r["findings"]), 2)

    def test_shadowed_sys_not_never(self):
        r = scan("def a(sys):\n    sys.exit(1)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_same_source_never_call_fixpoint(self):
        r = scan("def fail():\n    raise ValueError\n"
                 "def wrapper():\n    fail()\n"
                 "def top():\n    return wrapper()\n")
        self.assertEqual([f["qualname"] for f in r["findings"]],
                         ["fail", "wrapper", "top"])

    def test_shadowed_never_name(self):
        r = scan("def fail():\n    raise ValueError\n"
                 "def wrapper(fail):\n    fail()\n")
        self.assertEqual([f["qualname"] for f in r["findings"]], ["fail"])

    def test_method_never_call(self):
        r = scan("class C:\n"
                 "    def fail(self):\n        raise ValueError\n"
                 "    def go(self):\n        self.fail()\n")
        self.assertEqual([f["qualname"] for f in r["findings"]],
                         ["C.fail", "C.go"])

    def test_try_handlers_all_raise(self):
        r = scan("def f():\n    try:\n        raise ValueError\n"
                 "    except ValueError:\n        raise KeyError\n")
        self.assertEqual(kinds(r), ["always_raises_unannotated"])

    def test_try_handler_returns_safe(self):
        r = scan("def f():\n    try:\n        raise ValueError\n"
                 "    except ValueError:\n        return 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_with_may_suppress_not_claimed(self):
        r = scan("def f(ctx):\n    with ctx:\n        raise ValueError\n")
        self.assertEqual(r["verdict"], "clean")

    def test_match_exhaustive(self):
        r = scan("def f(x):\n    match x:\n"
                 "        case 1:\n            raise ValueError\n"
                 "        case _:\n            raise KeyError\n")
        self.assertEqual(kinds(r), ["always_raises_unannotated"])

    def test_match_not_exhaustive(self):
        r = scan("def f(x):\n    match x:\n"
                 "        case 1:\n            raise ValueError\n")
        self.assertEqual(r["verdict"], "clean")

    def test_while_true_raise_and_loop(self):
        r = scan("def f():\n    while True:\n        raise ValueError\n"
                 "def g():\n    while True:\n        continue\n")
        self.assertEqual([f["qualname"] for f in r["findings"]], ["f"])

    def test_assert_false(self):
        r = scan("def f():\n    assert False, 'no'\n")
        self.assertEqual(kinds(r), ["always_raises_unannotated"])

    def test_generator_skipped_counted(self):
        r = scan("def f():\n    yield 1\n    raise ValueError\n")
        self.assertEqual(r["counts"]["generator_skipped"], 1)
        self.assertEqual(r["verdict"], "no_sites")

    def test_abstract_and_overload_skipped(self):
        r = scan("from abc import abstractmethod\n"
                 "class C:\n"
                 "    @abstractmethod\n"
                 "    def f(self):\n        raise NotImplementedError\n")
        self.assertEqual(r["counts"]["abstract_skipped"], 1)
        self.assertEqual(r["findings"], [])

    def test_init_dunder_not_flagged(self):
        r = scan("class C:\n    def __init__(self):\n        raise ValueError\n")
        self.assertEqual(r["verdict"], "clean")

    def test_unknown_decorator_unknown(self):
        r = scan("@retry\ndef f():\n    raise ValueError\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "unknown_decorator")

    def test_known_decorator_judged(self):
        r = scan("class C:\n    @staticmethod\n"
                 "    def f():\n        raise ValueError\n")
        self.assertEqual(kinds(r), ["always_raises_unannotated"])

    def test_async_always_raises(self):
        r = scan("async def f():\n    raise ValueError\n")
        self.assertEqual(kinds(r), ["always_raises_unannotated"])
        self.assertTrue(r["findings"][0]["async"])

    def test_nested_separate_site(self):
        r = scan("def outer():\n    def inner():\n        raise ValueError\n"
                 "    return inner\n")
        self.assertEqual([f["qualname"] for f in r["findings"]],
                         ["outer.inner"])

    def test_identity_line_move_stable(self):
        a = scan("def fail():\n    raise ValueError\n")
        b = scan("\n\n\ndef fail():\n    raise ValueError\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])

    def test_no_raw_source(self):
        r = scan("def fail():\n    raise ValueError('secret-token')\n")
        self.assertNotIn("secret-token", repr(r))

    def test_parse_error_unknown_blocks_clean(self):
        r = scan_sources({"a.py": "def f(:\n", "b.py": "def g():\n    return 1\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_sites")

    def test_test_exempt_opt_in(self):
        src = {"tests/test_x.py": "def f():\n    raise ValueError\n"}
        self.assertEqual(scan_sources(src)["verdict"], "findings")
        r = scan_sources(src, exempt_tests=True)
        self.assertEqual(r["counts"]["test_exempt"], 1)
        self.assertEqual(r["findings"], [])

    def test_exclusions_counted_unused_named(self):
        r = scan_sources({"a.py": "def f():\n    raise ValueError\n"},
                         exclusions=("a.py", "gone.py"))
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["gone.py"])

    def test_denominator_counts_safe_beside(self):
        r = scan("def f():\n    raise ValueError\n"
                 "def g():\n    return 1\n"
                 "def h() -> NoReturn:\n    raise KeyError\n")
        self.assertEqual(r["denominator"], 3)
        self.assertEqual(r["counts"]["safe"], 2)

    def test_ratchet_ok_and_tighten(self):
        r = scan("def f():\n    raise ValueError\n")
        ident = r["findings"][0]["identity"]
        self.assertEqual(check_ratchet(r, [ident])["verdict"], "ok")
        clean = scan("def f() -> NoReturn:\n    raise ValueError\n")
        out = check_ratchet(clean, [ident])
        self.assertEqual((out["verdict"], out["removed"]), ("ok", 1))

    def test_ratchet_regression_falling_total(self):
        r = scan("def g():\n    raise KeyError\n")
        out = check_ratchet(r, ["old1", "old2", "old3"])
        self.assertEqual(out["verdict"], "regression")
        self.assertEqual(len(out["new_identities"]), 1)

    def test_ratchet_unknown_cannot_pass(self):
        r = scan("@retry\ndef f():\n    raise ValueError\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")
        self.assertEqual(check_ratchet("junk", [])["verdict"], "bad_input")


if __name__ == "__main__":
    unittest.main()
