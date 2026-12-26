import unittest

from nomorals.agents.overload_contract import check_ratchet, scan

HEAD = "from typing import overload, get_overloads, clear_overloads\n"


def run(body, head=HEAD, path="m.py"):
    return scan({path: head + body})


def kinds(result):
    return [f["kind"] for f in result["findings"]]


GOOD = ("@overload\ndef f(x: int) -> int: ...\n"
        "@overload\ndef f(x: str) -> str: ...\n"
        "def f(x):\n    return x\n")


class OverloadContractTests(unittest.TestCase):
    def test_clean_group(self):
        r = run(GOOD)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["overload"], 2)
        self.assertEqual(r["safe"]["implementation"], 1)
        self.assertEqual(r["sites"], 3)

    def test_no_implementation(self):
        r = run("@overload\ndef f(x: int) -> int: ...\n")
        self.assertEqual(kinds(r), ["overload_without_implementation"])

    def test_no_implementation_rebound(self):
        r = run("@overload\ndef f(x: int) -> int: ...\nf = len\n")
        self.assertEqual(kinds(r), ["overload_without_implementation"])
        self.assertEqual(r["findings"][0]["detail"], "rebound")

    def test_stub_no_implementation_safe(self):
        r = run("@overload\ndef f(x: int) -> int: ...\n"
                "@overload\ndef f(x: str) -> str: ...\n", path="m.pyi")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["stub_overload"], 2)

    def test_stub_implementation(self):
        r = run(GOOD, path="m.pyi")
        self.assertEqual(kinds(r), ["implementation_in_stub"])

    def test_protocol_no_implementation_safe(self):
        r = run("from typing import Protocol\n"
                "class P(Protocol):\n"
                "    @overload\n"
                "    def f(self, x: int) -> int: ...\n"
                "    @overload\n"
                "    def f(self, x: str) -> str: ...\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["protocol_overload"], 2)

    def test_abstract_no_implementation_safe(self):
        r = run("from abc import ABC, abstractmethod\n"
                "class C(ABC):\n"
                "    @abstractmethod\n"
                "    @overload\n"
                "    def f(self, x: int) -> int: ...\n"
                "    @abstractmethod\n"
                "    @overload\n"
                "    def f(self, x: str) -> str: ...\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["abstract_overload"], 2)

    def test_overload_after_implementation(self):
        r = run("def f(x):\n    return x\n"
                "@overload\ndef f(x: int) -> int: ...\n")
        self.assertEqual(kinds(r), ["overload_after_implementation",
                                     "overload_without_implementation"])

    def test_overload_after_group_then_impl(self):
        r = run(GOOD + "@overload\ndef f(x: bytes) -> bytes: ...\n"
                "def f(x):\n    return x\n")
        self.assertEqual(kinds(r), ["overload_after_implementation"])

    def test_duplicate_signature(self):
        r = run("@overload\ndef f(x: int) -> int: ...\n"
                "@overload\ndef f(x: int) -> str: ...\n"
                "def f(x):\n    return x\n")
        self.assertEqual(kinds(r), ["duplicate_overload_signature"])

    def test_distinct_kwonly_not_duplicate(self):
        r = run("@overload\ndef f(x: int, *, flag: bool) -> int: ...\n"
                "@overload\ndef f(x: int, *, other: bool) -> int: ...\n"
                "def f(x, *, flag=False, other=False):\n    return x\n")
        self.assertEqual(r["verdict"], "clean")

    def test_body_not_ellipsis(self):
        r = run("@overload\ndef f(x: int) -> int:\n    return 99\n"
                "@overload\ndef f(x: str) -> str: ...\n"
                "def f(x):\n    return x\n")
        self.assertEqual(kinds(r), ["overload_body_not_ellipsis"])

    def test_body_docstring_ellipsis_and_pass_safe(self):
        r = run("@overload\ndef f(x: int) -> int:\n"
                "    'doc'\n    ...\n"
                "@overload\ndef f(x: str) -> str:\n    pass\n"
                "def f(x):\n    return x\n")
        self.assertEqual(r["verdict"], "clean")

    def test_call_form(self):
        r = run("@overload()\ndef f(x: int) -> int: ...\n"
                "def f(x):\n    return x\n")
        self.assertEqual(kinds(r), ["overload_call_form"])

    def test_on_class(self):
        r = run("@overload\nclass C:\n    pass\n")
        self.assertEqual(kinds(r), ["overload_on_class"])

    def test_async_mismatch_impl_sync(self):
        r = run("@overload\nasync def f(x: int) -> int: ...\n"
                "@overload\nasync def f(x: str) -> str: ...\n"
                "def f(x):\n    return x\n")
        self.assertEqual(kinds(r), ["async_mismatch"])

    def test_async_group_clean(self):
        r = run("@overload\nasync def f(x: int) -> int: ...\n"
                "@overload\nasync def f(x: str) -> str: ...\n"
                "async def f(x):\n    return x\n")
        self.assertEqual(r["verdict"], "clean")

    def test_mixed_async_variants(self):
        r = run("@overload\nasync def f(x: int) -> int: ...\n"
                "@overload\ndef f(x: str) -> str: ...\n"
                "async def f(x):\n    return x\n")
        self.assertEqual(kinds(r), ["async_mismatch"])

    def test_descriptor_mismatch_static_impl_plain(self):
        r = run("class C:\n"
                "    @staticmethod\n"
                "    @overload\n"
                "    def s(x: int) -> int: ...\n"
                "    @staticmethod\n"
                "    @overload\n"
                "    def s(x: str) -> str: ...\n"
                "    def s(x):\n"
                "        return x\n")
        self.assertEqual(kinds(r), ["descriptor_mismatch"])

    def test_descriptor_static_clean(self):
        r = run("class C:\n"
                "    @staticmethod\n"
                "    @overload\n"
                "    def s(x: int) -> int: ...\n"
                "    @staticmethod\n"
                "    @overload\n"
                "    def s(x: str) -> str: ...\n"
                "    @staticmethod\n"
                "    def s(x):\n"
                "        return x\n")
        self.assertEqual(r["verdict"], "clean")

    def test_classmethod_clean(self):
        r = run("class C:\n"
                "    @classmethod\n"
                "    @overload\n"
                "    def s(cls, x: int) -> int: ...\n"
                "    @classmethod\n"
                "    @overload\n"
                "    def s(cls, x: str) -> str: ...\n"
                "    @classmethod\n"
                "    def s(cls, x):\n"
                "        return x\n")
        self.assertEqual(r["verdict"], "clean")

    def test_method_group_clean(self):
        r = run("class C:\n"
                "    @overload\n"
                "    def f(self, x: int) -> int: ...\n"
                "    @overload\n"
                "    def f(self, x: str) -> str: ...\n"
                "    def f(self, x):\n"
                "        return x\n")
        self.assertEqual(r["verdict"], "clean")

    def test_impl_requires_more_positional(self):
        r = run("@overload\ndef f(x: int, y: int = 1) -> int: ...\n"
                "@overload\ndef f(x: str, y: str = 'a') -> str: ...\n"
                "def f(x, y):\n    return x\n")
        self.assertEqual(kinds(r),
                         ["implementation_signature_mismatch"] * 2)

    def test_impl_accepts_fewer_positional(self):
        r = run("@overload\ndef f(x: int, y: int) -> int: ...\n"
                "@overload\ndef f(x: str) -> str: ...\n"
                "def f(x):\n    return x\n")
        self.assertEqual(kinds(r), ["implementation_signature_mismatch"])

    def test_impl_missing_vararg(self):
        r = run("@overload\ndef f(*args: int) -> int: ...\n"
                "@overload\ndef f(x: str) -> str: ...\n"
                "def f(x=None):\n    return x\n")
        self.assertIn("implementation_signature_mismatch", kinds(r))

    def test_impl_vararg_kwargs_clean(self):
        r = run("@overload\ndef f(x: int, y: int) -> int: ...\n"
                "@overload\ndef f(*, flag: bool) -> int: ...\n"
                "def f(*args, **kwargs):\n    return 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_impl_kwonly_not_guaranteed(self):
        r = run("@overload\ndef f(*, flag: bool) -> int: ...\n"
                "@overload\ndef f(x: str) -> str: ...\n"
                "def f(x=None, *, flag=False, extra=1):\n"
                "    return 1\n")
        # extra has a default: clean; now required extra variant
        self.assertEqual(r["verdict"], "clean")
        r2 = run("@overload\ndef f(*, flag: bool) -> int: ...\n"
                 "@overload\ndef f(*, other: bool) -> int: ...\n"
                 "def f(*, flag=False, other=False, extra):\n"
                 "    return 1\n")
        self.assertEqual(kinds(r2),
                         ["implementation_signature_mismatch"] * 2)

    def test_impl_kwonly_not_accepted(self):
        r = run("@overload\ndef f(*, flag: bool) -> int: ...\n"
                "@overload\ndef f(*, other: bool) -> int: ...\n"
                "def f(*, flag):\n    return 1\n")
        self.assertEqual(kinds(r), ["implementation_signature_mismatch"])

    def test_impl_renamed_parameter(self):
        r = run("@overload\ndef f(value: int) -> int: ...\n"
                "@overload\ndef f(value: str) -> str: ...\n"
                "def f(val):\n    return val\n")
        self.assertEqual(kinds(r),
                         ["implementation_signature_mismatch"] * 2)
        self.assertIn("renamed:value", r["findings"][0]["detail"])

    def test_impl_renamed_with_kwargs_clean(self):
        r = run("@overload\ndef f(value: int) -> int: ...\n"
                "@overload\ndef f(value: str) -> str: ...\n"
                "def f(val=None, **kwargs):\n    return val\n")
        self.assertEqual(r["verdict"], "clean")

    def test_posonly_renamed_clean(self):
        r = run("@overload\ndef f(value: int, /) -> int: ...\n"
                "@overload\ndef f(value: str, /) -> str: ...\n"
                "def f(val, /):\n    return val\n")
        self.assertEqual(r["verdict"], "clean")

    def test_alias_and_attribute_markers(self):
        r = scan({"m.py": "import typing\n"
                          "from typing import overload as ov\n"
                          "@ov\ndef f(x: int) -> int: ...\n"
                          "@typing.overload\n"
                          "def f(x: str) -> str: ...\n"
                          "def f(x):\n    return x\n"})
        self.assertEqual(r["verdict"], "clean")

    def test_typing_extensions_marker(self):
        r = scan({"m.py": "from typing_extensions import overload\n"
                          + GOOD})
        self.assertEqual(r["verdict"], "clean")

    def test_foreign_overload_outside_denominator(self):
        r = scan({"m.py": "from other import overload\n" + GOOD})
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["sites"], 0)

    def test_unimported_overload_unknown(self):
        r = scan({"m.py": GOOD})
        self.assertEqual(r["verdict"], "unknown")
        self.assertGreater(r["unknown"], 0)

    def test_shadowed_overload_unknown(self):
        r = run("overload = lambda f: f\n" + GOOD)
        self.assertEqual(r["verdict"], "unknown")

    def test_unknown_decorator_blocks_clean(self):
        r = run("@mystery\n@overload\ndef f(x: int) -> int: ...\n"
                "@overload\ndef f(x: str) -> str: ...\n"
                "def f(x):\n    return x\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_conditional_overload_unknown(self):
        r = run("import sys\nif sys.version_info > (3, 10):\n"
                "    @overload\n"
                "    def f(x: int) -> int: ...\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_nested_function_group_clean(self):
        r = run("def outer():\n"
                "    @overload\n"
                "    def f(x: int) -> int: ...\n"
                "    @overload\n"
                "    def f(x: str) -> str: ...\n"
                "    def f(x):\n"
                "        return x\n"
                "    return f\n")
        self.assertEqual(r["verdict"], "clean")

    def test_nested_no_implementation(self):
        r = run("def outer():\n"
                "    @overload\n"
                "    def f(x: int) -> int: ...\n")
        self.assertEqual(kinds(r), ["overload_without_implementation"])
        self.assertEqual(r["findings"][0]["qualname"], "outer.f")

    def test_registry_calls_clean(self):
        r = run(GOOD + "variants = get_overloads(f)\nclear_overloads()\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["get_overloads"], 1)
        self.assertEqual(r["safe"]["clear_overloads"], 1)

    def test_registry_call_shape(self):
        r = run("a = get_overloads()\nb = get_overloads(f, g)\n"
                "c = clear_overloads(f)\nd = get_overloads(func=f)\n")
        self.assertEqual(kinds(r), ["registry_call_shape"] * 4)

    def test_manual_registration_unknown(self):
        r = run("def f(x):\n    return x\noverload(f)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = run("x = 1\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"m.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")

    def test_parse_error_unknown(self):
        r = scan({"m.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_test_path_exempt_and_opt_in(self):
        src = {"tests/test_m.py": HEAD + "@overload\n"
               "def f(x: int) -> int: ...\n"}
        r = scan(src)
        self.assertEqual(r["exempted"], 1)
        self.assertEqual(r["verdict"], "no_sites")
        r2 = scan(src, include_tests=True)
        self.assertEqual(kinds(r2), ["overload_without_implementation"])

    def test_identity_line_move_stable(self):
        body = "@overload\ndef f(x: int) -> int: ...\n"
        a = run(body)
        b = run("\n\n\n" + body)
        self.assertEqual(a["findings"][0]["id"], b["findings"][0]["id"])

    def test_exclusions_counted_and_unused_named(self):
        body = "@overload\ndef f(x: int) -> int: ...\n"
        fid = run(body)["findings"][0]["id"]
        r = scan({"m.py": HEAD + body}, exclusions=(fid, "deadbeef"))
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["exclusions_used"], [fid])
        self.assertEqual(r["exclusions_unused"], ["deadbeef"])

    def test_ratchet_ok_regression_unknown(self):
        body = "@overload\ndef f(x: int) -> int: ...\n"
        r = run(body)
        fid = r["findings"][0]["id"]
        self.assertTrue(check_ratchet([fid], r)["passed"])
        reg = check_ratchet([], r)
        self.assertEqual(reg["verdict"], "regression")
        self.assertFalse(reg["passed"])
        self.assertEqual(check_ratchet([], scan({}))["verdict"],
                         "unknown_scan")
        self.assertEqual(check_ratchet("x", r)["verdict"], "bad_input")

    def test_denominator_counts_sites(self):
        r = run(GOOD + "@overload\ndef g(x: int) -> int: ...\n")
        self.assertEqual(r["sites"], 4)
        self.assertEqual(kinds(r), ["overload_without_implementation"])


if __name__ == "__main__":
    unittest.main()
