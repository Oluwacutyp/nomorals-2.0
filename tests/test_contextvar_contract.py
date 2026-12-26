"""Seed-fault tests for the contextvar-contract ratchet (Workshop 99)."""
import unittest

from nomorals.agents.contextvar_contract import check_ratchet, scan

IMP = "from contextvars import ContextVar, Context, Token, copy_context\n"


def run(src, **kw):
    return scan({"mod.py": IMP + src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class ConstructionTests(unittest.TestCase):
    def test_plain_construction_clean(self):
        r = run("v = ContextVar('x')\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["var_construction"], 1)

    def test_default_construction_clean(self):
        r = run("v = ContextVar('x', default=1)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_no_args_shape(self):
        r = run("v = ContextVar()\n")
        self.assertIn("construction_shape", kinds(r))

    def test_two_positional_shape(self):
        r = run("v = ContextVar('x', 1)\n")
        self.assertIn("construction_shape", kinds(r))

    def test_name_keyword_shape(self):
        r = run("v = ContextVar(name='x')\n")
        self.assertIn("construction_shape", kinds(r))

    def test_unknown_keyword_shape(self):
        r = run("v = ContextVar('x', extra=1)\n")
        self.assertIn("construction_shape", kinds(r))

    def test_non_str_name(self):
        r = run("v = ContextVar(1)\n")
        self.assertIn("name_not_str", kinds(r))

    def test_bound_non_str_name(self):
        r = run("n = 1\nv = ContextVar(n)\n")
        self.assertIn("name_not_str", kinds(r))

    def test_bound_str_name_clean(self):
        r = run("n = 'x'\nv = ContextVar(n)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_fstring_name_clean(self):
        r = run("v = ContextVar(f'x{1}')\n")
        self.assertEqual(r["verdict"], "clean")

    def test_dynamic_name_unknown(self):
        r = run("def f(n):\n    return ContextVar(n)\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_starred_unknown(self):
        r = run("v = ContextVar(*args)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_splat_unknown(self):
        r = run("v = ContextVar('x', **kw)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_alias_marker(self):
        r = scan({"mod.py": "from contextvars import ContextVar as CV\n"
                            "v = CV(1)\n"})
        self.assertIn("name_not_str", kinds(r))

    def test_attribute_marker(self):
        r = scan({"mod.py": "import contextvars\n"
                            "v = contextvars.ContextVar(1)\n"})
        self.assertIn("name_not_str", kinds(r))

    def test_attribute_alias_marker(self):
        r = scan({"mod.py": "import contextvars as cv\n"
                            "v = cv.ContextVar('x', default=[])\n"})
        self.assertIn("mutable_default", kinds(r))

    def test_foreign_import_shadowed_unknown(self):
        r = scan({"mod.py": "from elsewhere import ContextVar\n"
                            "v = ContextVar(1)\n"})
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_local_def_shadowed_unknown(self):
        r = run("def ContextVar(x):\n    return x\nv = ContextVar(1)\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_no_import_no_sites(self):
        r = scan({"mod.py": "v = ContextVar(1)\n"})
        self.assertEqual(r["verdict"], "no_sites")


class MutableDefaultTests(unittest.TestCase):
    def test_list_default(self):
        r = run("v = ContextVar('x', default=[])\n")
        self.assertIn("mutable_default", kinds(r))

    def test_dict_default(self):
        r = run("v = ContextVar('x', default={})\n")
        self.assertIn("mutable_default", kinds(r))

    def test_set_call_default(self):
        r = run("v = ContextVar('x', default=set())\n")
        self.assertIn("mutable_default", kinds(r))

    def test_bound_mutable_default(self):
        r = run("d = []\nv = ContextVar('x', default=d)\n")
        self.assertIn("mutable_default", kinds(r))

    def test_tuple_of_mutable_default(self):
        r = run("v = ContextVar('x', default=([],))\n")
        self.assertIn("mutable_default", kinds(r))

    def test_immutable_defaults_clean(self):
        for src in ("v = ContextVar('x', default=None)\n",
                    "v = ContextVar('x', default=(1, 2))\n",
                    "v = ContextVar('x', default='s')\n",
                    "v = ContextVar('x', default=frozenset())\n"):
            self.assertEqual(run(src)["verdict"], "clean", src)

    def test_dynamic_default_clean(self):
        r = run("def f(d):\n    return ContextVar('x', default=d)\n")
        self.assertEqual(r["verdict"], "clean")


class MethodTests(unittest.TestCase):
    def test_get_without_default(self):
        r = run("v = ContextVar('x')\ny = v.get()\n")
        self.assertIn("get_without_default", kinds(r))

    def test_get_with_fallback_clean(self):
        r = run("v = ContextVar('x')\ny = v.get(5)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["get"], 1)

    def test_get_with_default_clean(self):
        r = run("v = ContextVar('x', default=1)\ny = v.get()\n")
        self.assertEqual(r["verdict"], "clean")

    def test_get_direct_construction(self):
        r = run("y = ContextVar('x').get()\n")
        self.assertIn("get_without_default", kinds(r))

    def test_get_too_many_args(self):
        r = run("v = ContextVar('x', default=1)\ny = v.get(1, 2)\n")
        self.assertIn("method_shape", kinds(r))

    def test_get_keyword_shape(self):
        r = run("v = ContextVar('x', default=1)\ny = v.get(default=2)\n")
        self.assertIn("method_shape", kinds(r))

    def test_set_shape(self):
        r = run("v = ContextVar('x')\nv.set()\n")
        self.assertIn("method_shape", kinds(r))

    def test_set_keyword_shape(self):
        r = run("v = ContextVar('x')\nv.set(value=1)\n")
        self.assertIn("method_shape", kinds(r))

    def test_set_clean(self):
        r = run("v = ContextVar('x')\nt = v.set(1)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["set"], 1)

    def test_alias_var_get(self):
        r = run("v = ContextVar('x')\nw = v\ny = w.get()\n")
        self.assertIn("get_without_default", kinds(r))

    def test_foreign_receiver_outside_denominator(self):
        r = run("y = other.get()\nother.set(1)\nother.reset(1)\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_param_receiver_outside_denominator(self):
        r = run("def f(v):\n    return v.get()\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_method_starred_unknown(self):
        r = run("v = ContextVar('x')\nv.set(*args)\n")
        self.assertEqual(r["verdict"], "unknown")


class ResetTests(unittest.TestCase):
    def test_reset_own_token_clean(self):
        r = run("v = ContextVar('x')\nt = v.set(1)\nv.reset(t)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["reset"], 1)

    def test_reset_literal_non_token(self):
        r = run("v = ContextVar('x')\nv.reset(1)\n")
        self.assertIn("reset_non_token", kinds(r))

    def test_reset_var_itself_non_token(self):
        r = run("v = ContextVar('x')\nv.reset(v)\n")
        self.assertIn("reset_non_token", kinds(r))

    def test_reset_wrong_var(self):
        r = run("v = ContextVar('x')\nw = ContextVar('y')\n"
                "t = w.set(1)\nv.reset(t)\n")
        self.assertIn("reset_wrong_var", kinds(r))

    def test_reset_same_name_wrong_var(self):
        # Same literal name, still a different variable.
        r = run("v = ContextVar('x')\nw = ContextVar('x')\n"
                "t = w.set(1)\nv.reset(t)\n")
        self.assertIn("reset_wrong_var", kinds(r))

    def test_reset_token_reused(self):
        r = run("v = ContextVar('x')\nt = v.set(1)\n"
                "v.reset(t)\nv.reset(t)\n")
        self.assertIn("reset_token_reused", kinds(r))

    def test_reset_in_branches_not_reuse(self):
        r = run("v = ContextVar('x')\nt = v.set(1)\n"
                "if c:\n    v.reset(t)\nelse:\n    v.reset(t)\n")
        self.assertNotIn("reset_token_reused", kinds(r))

    def test_reset_inline_set_clean(self):
        r = run("v = ContextVar('x')\nv.reset(v.set(1))\n")
        self.assertEqual(r["verdict"], "clean")

    def test_reset_inline_wrong_var(self):
        r = run("v = ContextVar('x')\nw = ContextVar('y')\n"
                "v.reset(w.set(1))\n")
        self.assertIn("reset_wrong_var", kinds(r))

    def test_reset_unknown_arg_unknown(self):
        r = run("v = ContextVar('x')\ndef f(t):\n    v.reset(t)\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_reset_shape(self):
        r = run("v = ContextVar('x')\nv.reset()\n")
        self.assertIn("method_shape", kinds(r))


class OtherMarkerTests(unittest.TestCase):
    def test_token_construction(self):
        r = run("t = Token()\n")
        self.assertIn("token_construction", kinds(r))

    def test_context_clean(self):
        r = run("c = Context()\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["context"], 1)

    def test_context_args_shape(self):
        r = run("c = Context({})\n")
        self.assertIn("context_shape", kinds(r))

    def test_copy_context_clean(self):
        r = run("c = copy_context()\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["copy_context"], 1)

    def test_copy_context_args_shape(self):
        r = run("c = copy_context(1)\n")
        self.assertIn("copy_context_shape", kinds(r))

    def test_subclass_contextvar(self):
        r = run("class S(ContextVar):\n    pass\n")
        self.assertIn("contextvar_subclass", kinds(r))

    def test_subclass_context(self):
        r = run("class S(Context):\n    pass\n")
        self.assertIn("contextvar_subclass", kinds(r))

    def test_subclass_token_attribute(self):
        r = scan({"mod.py": "import contextvars\n"
                            "class S(contextvars.Token):\n    pass\n"})
        self.assertIn("contextvar_subclass", kinds(r))

    def test_nested_subclass_unknown(self):
        r = run("def f():\n    class S(ContextVar):\n        pass\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_readonly_name_assign(self):
        r = run("v = ContextVar('x')\nv.name = 'y'\n")
        self.assertIn("readonly_name_assign", kinds(r))

    def test_readonly_name_delete(self):
        r = run("v = ContextVar('x')\ndel v.name\n")
        self.assertIn("readonly_name_assign", kinds(r))

    def test_name_read_clean(self):
        r = run("v = ContextVar('x')\nn = v.name\n")
        self.assertEqual(r["verdict"], "clean")


class ScanContractTests(unittest.TestCase):
    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({1: "x"})["verdict"], "bad_input")
        self.assertEqual(scan({"a.py": 1})["verdict"], "bad_input")

    def test_no_sources(self):
        self.assertEqual(scan({})["verdict"], "no_sources")

    def test_no_sites_never_clean(self):
        r = scan({"mod.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")

    def test_parse_error_unknown(self):
        r = scan({"mod.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"], 1)

    def test_test_path_exempt_and_counted(self):
        src = IMP + "v = ContextVar(1)\n"
        r = scan({"tests/test_mod.py": src})
        self.assertEqual(r["exempted"], 1)
        self.assertEqual(r["findings"], [])
        r2 = scan({"tests/test_mod.py": src}, include_tests=True)
        self.assertIn("name_not_str", kinds(r2))

    def test_identity_line_move_stable(self):
        a = run("v = ContextVar(1)\n")
        b = run("\n\n\nv = ContextVar(1)\n")
        self.assertEqual(a["findings"][0]["id"],
                         b["findings"][0]["id"])

    def test_exclusions_counted_and_unused_named(self):
        r = run("v = ContextVar(1)\n")
        fid = r["findings"][0]["id"]
        r2 = run("v = ContextVar(1)\n", exclusions=(fid, "deadbeef"))
        self.assertEqual(r2["findings"], [])
        self.assertEqual(r2["exclusions_used"], [fid])
        self.assertEqual(r2["exclusions_unused"], ["deadbeef"])

    def test_denominator_counts_sites(self):
        r = run("v = ContextVar('x', default=1)\ny = v.get()\n"
                "t = v.set(2)\nv.reset(t)\nc = copy_context()\n")
        self.assertEqual(r["sites"], 5)
        self.assertEqual(r["verdict"], "clean")

    def test_ratchet_ok_and_regression(self):
        base = run("v = ContextVar(1)\n")
        ids = [f["id"] for f in base["findings"]]
        self.assertTrue(check_ratchet(ids, base)["passed"])
        worse = run("v = ContextVar(1)\nw = ContextVar(2)\n")
        r = check_ratchet(ids, worse)
        self.assertEqual(r["verdict"], "regression")
        self.assertFalse(r["passed"])

    def test_ratchet_unknown_scan_cannot_pass(self):
        r = run("def f(n):\n    return ContextVar(n)\n")
        out = check_ratchet([], r)
        self.assertEqual(out["verdict"], "unknown_scan")
        self.assertFalse(out["passed"])

    def test_ratchet_bad_input(self):
        self.assertEqual(check_ratchet("x", {})["verdict"],
                         "bad_input")
        self.assertEqual(check_ratchet([], "x")["verdict"],
                         "bad_input")


if __name__ == "__main__":
    unittest.main()
