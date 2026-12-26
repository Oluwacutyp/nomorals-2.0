import unittest
from nomorals.agents.runtime_checkable_contract import scan, check_ratchet, KINDS

H = "from typing import runtime_checkable, Protocol\n"
HE = "from typing_extensions import runtime_checkable, Protocol\n"
P = "class P(Protocol):\n    def f(self): ...\n"

def one(src, **kw):
    return scan({"a.py": src}, **kw)

def kinds(r):
    return [v["kind"] for v in r["violations"]]

class RuntimeCheckableContract(unittest.TestCase):
    def test_kinds(self): self.assertEqual(len(KINDS), 8)
    def test_safe_protocol(self):
        r = one(H + "@runtime_checkable\n" + P)
        self.assertEqual((r["verdict"], r["denominator"], r["safe"]), ("clean", 1, 1))
    def test_safe_extensions(self):
        self.assertEqual(one(HE + "@runtime_checkable\n" + P)["verdict"], "clean")
    def test_safe_alias(self):
        r = one("from typing import runtime_checkable as rc, Protocol\n@rc\n" + P)
        self.assertEqual(r["verdict"], "clean")
    def test_safe_attribute(self):
        r = one("import typing\n@typing.runtime_checkable\nclass P(typing.Protocol): pass\n")
        self.assertEqual(r["verdict"], "clean")
    def test_safe_protocol_subscript(self):
        r = one(H + "from typing import TypeVar\nT=TypeVar('T')\n@runtime_checkable\nclass P(Protocol[T]): pass\n")
        self.assertEqual(r["verdict"], "clean")
    def test_safe_protocol_alias_base(self):
        r = one(H + "Pr = Protocol\n@runtime_checkable\nclass P(Pr): pass\n")
        self.assertEqual(r["verdict"], "clean")
    def test_safe_local_alias_decorator(self):
        r = one(H + "rc = runtime_checkable\n@rc\n" + P)
        self.assertEqual(r["verdict"], "clean")
    def test_non_protocol_no_base(self):
        r = one(H + "@runtime_checkable\nclass A: pass\n")
        self.assertEqual(kinds(r), ["runtime_checkable_non_protocol"])
    def test_non_protocol_object(self):
        r = one(H + "@runtime_checkable\nclass A(object): pass\n")
        self.assertEqual(kinds(r), ["runtime_checkable_non_protocol"])
    def test_non_protocol_same_source(self):
        r = one(H + "class B: pass\n@runtime_checkable\nclass A(B): pass\n")
        self.assertEqual(kinds(r), ["runtime_checkable_non_protocol"])
    def test_non_protocol_protocol_subclass(self):
        r = one(H + P + "@runtime_checkable\nclass Q(P): pass\n")
        self.assertEqual(kinds(r), ["runtime_checkable_non_protocol"])
    def test_unknown_base(self):
        r = one(H + "@runtime_checkable\nclass A(Somewhere): pass\n")
        self.assertEqual(r["verdict"], "unknown"); self.assertEqual(r["denominator"], 0)
    def test_unknown_attribute_base(self):
        r = one(H + "import x\n@runtime_checkable\nclass A(x.Base): pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_on_function(self):
        r = one(H + "@runtime_checkable\ndef f(): pass\n")
        self.assertEqual(kinds(r), ["runtime_checkable_on_function"])
    def test_on_async_function(self):
        r = one(H + "@runtime_checkable\nasync def f(): pass\n")
        self.assertEqual(kinds(r), ["runtime_checkable_on_function"])
    def test_on_method(self):
        r = one(H + "class A:\n    @runtime_checkable\n    def f(self): pass\n")
        self.assertEqual(kinds(r), ["runtime_checkable_on_function"])
    def test_call_decorator_empty(self):
        r = one(H + "@runtime_checkable()\n" + P)
        self.assertEqual(kinds(r), ["runtime_checkable_call"])
    def test_call_decorator_arg(self):
        r = one(H + "@runtime_checkable(P)\n" + P)
        self.assertEqual(kinds(r), ["runtime_checkable_call"])
    def test_call_zero(self):
        self.assertEqual(kinds(one(H + "runtime_checkable()\n")), ["runtime_checkable_call"])
    def test_call_two(self):
        self.assertEqual(kinds(one(H + "runtime_checkable(A, B)\n")), ["runtime_checkable_call"])
    def test_call_keyword(self):
        self.assertEqual(kinds(one(H + "runtime_checkable(cls=A)\n")), ["runtime_checkable_call"])
    def test_call_starred(self):
        self.assertEqual(kinds(one(H + "runtime_checkable(*A)\n")), ["runtime_checkable_call"])
    def test_manual_call_dynamic(self):
        r = one(H + P + "Q = runtime_checkable(P)\n")
        self.assertEqual((r["verdict"], r["dynamic_skipped"], r["safe"]), ("clean", 1, 0))
    def test_subscript(self):
        self.assertEqual(kinds(one(H + "X = runtime_checkable[int]\n")), ["runtime_checkable_subscript"])
    def test_annotation_param(self):
        self.assertEqual(kinds(one(H + "def f(x: runtime_checkable): pass\n")), ["runtime_checkable_annotation"])
    def test_annotation_return(self):
        self.assertEqual(kinds(one(H + "def f() -> runtime_checkable: pass\n")), ["runtime_checkable_annotation"])
    def test_annotation_var(self):
        self.assertEqual(kinds(one(H + "x: runtime_checkable = 1\n")), ["runtime_checkable_annotation"])
    def test_annotation_string(self):
        self.assertEqual(kinds(one(H + "def f(x: 'runtime_checkable'): pass\n")), ["runtime_checkable_annotation"])
    def test_annotation_nested(self):
        self.assertEqual(kinds(one(H + "def f(x: list[runtime_checkable]): pass\n")), ["runtime_checkable_annotation"])
    def test_as_base(self):
        self.assertEqual(kinds(one(H + "class A(runtime_checkable): pass\n")), ["runtime_checkable_as_base"])
    def test_isinstance(self):
        self.assertEqual(kinds(one(H + "isinstance(1, runtime_checkable)\n")), ["runtime_checkable_isinstance"])
    def test_issubclass_tuple(self):
        self.assertEqual(kinds(one(H + "issubclass(int, (runtime_checkable,))\n")), ["runtime_checkable_isinstance"])
    def test_bare(self):
        self.assertEqual(kinds(one(H + "x = [runtime_checkable]\n")), ["bare_runtime_checkable"])
    def test_alias_assignment_not_bare(self):
        r = one(H + "rc = runtime_checkable\n@rc\n" + P)
        self.assertEqual(r["verdict"], "clean")
    def test_foreign_outside_denominator(self):
        r = one("from elsewhere import runtime_checkable\n@runtime_checkable\nclass A: pass\n")
        self.assertEqual((r["verdict"], r["denominator"], r["foreign_markers"]), ("no_sites", 0, 1))
    def test_unimported_unknown(self):
        r = one("@runtime_checkable\nclass A: pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_star_unknown(self):
        r = one("from typing import *\n@runtime_checkable\nclass A: pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_conditional_import_unknown(self):
        r = one("if True:\n    from typing import runtime_checkable\n@runtime_checkable\nclass A: pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_shadowed_unknown(self):
        r = one(H + "def runtime_checkable(x): pass\n@runtime_checkable\nclass A: pass\n")
        self.assertEqual(r["verdict"], "unknown")
    def test_parse_error_unknown(self):
        self.assertEqual(one("def broken(:\n")["verdict"], "unknown")
    def test_no_sites_never_clean(self):
        self.assertEqual(one("x = 1\n")["verdict"], "no_sites")
    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"a.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan({"a.py": "x=1"}, exclusions="a.py")["verdict"], "bad_input")
    def test_no_sources(self):
        self.assertEqual(scan({})["verdict"], "no_sources")
    def test_identity_line_move_stable(self):
        a = one(H + "@runtime_checkable\nclass A: pass\n")["violations"][0]["identity"]
        b = one("\n\n" + H + "@runtime_checkable\nclass A: pass\n")["violations"][0]["identity"]
        self.assertEqual(a, b)
    def test_no_raw_source_in_identity(self):
        r = one(H + "secret_name = [runtime_checkable]\n")
        self.assertNotIn("secret_name", r["violations"][0]["identity"])
    def test_test_exempt_and_opt_in(self):
        src = H + "@runtime_checkable\nclass A: pass\n"
        r = scan({"tests/test_a.py": src})
        self.assertEqual((r["test_exempt"], r["denominator"]), (1, 0))
        r2 = scan({"tests/test_a.py": src}, include_tests=True)
        self.assertEqual(r2["verdict"], "violations")
    def test_exclusions_counted_unused_named(self):
        r = scan({"gen/a.py": H + "@runtime_checkable\nclass A: pass\n"},
                 exclusions=("gen", "nope"))
        self.assertEqual((r["excluded"], r["unused_exclusions"]), (1, ["nope"]))
    def test_denominator_mixed(self):
        r = one(H + "@runtime_checkable\n" + P + "@runtime_checkable\nclass A: pass\n")
        self.assertEqual((r["denominator"], r["safe"], len(r["violations"])), (2, 1, 1))
    def test_ratchet_ok(self):
        r = one(H + "@runtime_checkable\nclass A: pass\n")
        ids = [v["identity"] for v in r["violations"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
    def test_ratchet_regression(self):
        r = one(H + "@runtime_checkable\nclass A: pass\n")
        out = check_ratchet(r, [])
        self.assertEqual(out["verdict"], "regression"); self.assertEqual(len(out["regressions"]), 1)
    def test_ratchet_stale_named(self):
        r = one(H + "@runtime_checkable\n" + P)
        self.assertEqual(check_ratchet(r, ["old:id"])["stale_baseline"], ["old:id"])
    def test_ratchet_unknown_cannot_pass(self):
        r = one("@runtime_checkable\nclass A: pass\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")
    def test_ratchet_bad_input(self):
        self.assertEqual(check_ratchet(None, [])["verdict"], "bad_input")
        self.assertEqual(check_ratchet({"verdict": "clean"}, "x")["verdict"], "bad_input")

if __name__ == "__main__":
    unittest.main()
