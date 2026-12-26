import unittest
from nomorals.agents.shadow_builtins import scan, ratchet


def run(src, path="pkg/mod.py", **kw):
    r = scan({path: src}, **kw)
    return r, [f["kind"] for f in r["findings"]]


class ShadowBuiltins(unittest.TestCase):
    def test_seed_assignment_red_renamed_green(self):
        _, k = run("list = [1, 2]\n")
        self.assertEqual(k, ["shadow_binding"])
        r, k = run("items = [1, 2]\n")
        self.assertEqual((r["status"], k), ("clean", []))

    def test_definition_def_and_class(self):
        _, k = run("def type(x):\n    return x\nclass Exception:\n    pass\n")
        self.assertEqual(k, ["shadow_definition", "shadow_definition"])

    def test_parameter_all_shapes(self):
        _, k = run("def f(id, *input, format=None, **vars):\n    pass\n")
        self.assertEqual(k, ["shadow_parameter"] * 4)

    def test_lambda_parameter(self):
        _, k = run("f = lambda list: list\n")
        self.assertEqual(k, ["shadow_parameter"])

    def test_binding_shapes(self):
        src = ("for type in []:\n    pass\n"
               "with open('x') as input:\n    pass\n"
               "try:\n    pass\nexcept ValueError as id:\n    pass\n"
               "ys = [format for format in []]\n"
               "if (dir := 1):\n    pass\n")
        _, k = run(src)
        self.assertEqual(k, ["shadow_binding"] * 5)

    def test_match_capture(self):
        src = ("match x:\n    case [list, *type]:\n        pass\n"
               "    case {'a': 1, **id}:\n        pass\n")
        _, k = run(src)
        self.assertEqual(k, ["shadow_binding"] * 3)

    def test_import_shapes(self):
        _, k = run("import os as list\nfrom x import y as type\n"
                   "from x import id\n")
        self.assertEqual(k, ["shadow_import"] * 3)

    def test_builtin_reexport_safe(self):
        r, k = run("from builtins import list\nimport builtins\n")
        self.assertEqual((r["status"], k), ("clean", []))
        _, k = run("from builtins import list as type\n")
        self.assertEqual(k, ["shadow_import"])

    def test_class_body_attributes_safe_method_param_flagged(self):
        src = ("class C:\n    list = []\n    def type(self, id):\n"
               "        return id\n")
        _, k = run(src)
        self.assertEqual(k, ["shadow_parameter"])

    def test_nested_function_in_class_flagged(self):
        src = "class C:\n    def m(self):\n        list = []\n"
        _, k = run(src)
        self.assertEqual(k, ["shadow_binding"])

    def test_keyword_and_attribute_names_safe(self):
        r, k = run("f(id=1, type=2)\nx.list = []\nd = {'list': 1}\n")
        self.assertEqual(k, [])

    def test_tuple_and_starred_targets(self):
        _, k = run("list, *type = [1, 2]\n")
        self.assertEqual(k, ["shadow_binding", "shadow_binding"])

    def test_augassign_and_annassign(self):
        _, k = run("list: int = 1\ntype += 1\n")
        self.assertEqual(k, ["shadow_binding", "shadow_binding"])

    def test_unknown_dynamic_shapes(self):
        for src in ("from x import *\n", "exec(code)\n", "eval(code)\n",
                    "globals()['list'] = []\n",
                    "def f():\n    global list\n    list = []\n"):
            r, _ = run(src)
            self.assertGreaterEqual(r["counts"]["unknown"], 1, src)
            self.assertNotEqual(r["status"], "clean", src)

    def test_walrus_in_class_comprehension_unknown(self):
        src = "class C:\n    ys = [(list := i) for i in []]\n"
        r, k = run(src)
        self.assertEqual(k, [])
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_del_safe_and_denominator(self):
        r, k = run("x = 1\ndel x\ndef f(a, b):\n    return a\n")
        self.assertEqual((r["status"], k), ("clean", []))
        self.assertEqual(r["counts"]["bindings"], 5)
        self.assertEqual(r["counts"]["safe"], 5)

    def test_identity_stable_across_line_moves(self):
        a, _ = run("def f():\n    list = []\n")
        b, _ = run("\n\n\ndef f():\n    list = []\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertEqual(a["findings"][0]["identity"],
                         "pkg/mod.py:f:shadow_binding:list")

    def test_duplicate_sites_occurrence_suffixed(self):
        r, _ = run("list = []\nlist = [1]\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(set(ids)), 2)
        self.assertTrue(ids[1].endswith("#2"))

    def test_garbage_empty_no_bindings_parse(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(run("x = 1  # only safe\n")[0]["status"], "clean")
        self.assertEqual(run("pass\n")[0]["status"], "no_bindings")
        self.assertEqual(run("def broken(:\n")[0]["status"], "unknown")

    def test_exempt_tests_blocks_clean(self):
        r = scan({"tests/test_x.py": "list = []\n",
                  "pkg/mod.py": "x = 1\n"}, exempt_tests=True)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["exempt_tests"], 1)

    def test_exclusions_counted_unused_named(self):
        r, _ = run("list = []\n",
                   exclusions=["pkg/mod.py:<module>:shadow_binding:list",
                               "pkg/mod.py:<module>:shadow_binding:nope"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"],
                         ["pkg/mod.py:<module>:shadow_binding:nope"])

    def test_ratchet_tighten_only(self):
        base, _ = run("list = []\ntype = 1\n")
        ids = [f["identity"] for f in base["findings"]]
        self.assertEqual(ratchet(base, ids)["status"], "ok")
        # Total falls but a new site appears: regression.
        moved, _ = run("id = 1\n")
        out = ratchet(moved, ids)
        self.assertEqual(out["status"], "regression")
        self.assertEqual(len(out["stale"]), 2)
        self.assertEqual(ratchet({"status": "unknown", "findings": []},
                                 ids)["status"], "unknown")
        self.assertEqual(ratchet(base, "not-a-list")["status"],
                         "bad_input")


if __name__ == "__main__":
    unittest.main()
