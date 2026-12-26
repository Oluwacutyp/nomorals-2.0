"""Workshop 102: final-contract ratchet seed faults."""
import unittest

from nomorals.agents.final_contract import check_ratchet, scan

HEAD = "from typing import Final, final\n"


def run(src, path="pkg/mod.py", **kw):
    return scan({path: src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class FinalContractTests(unittest.TestCase):
    def test_clean_declaration(self):
        r = run(HEAD + "X: Final[int] = 1\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["final_declaration"], 1)
        self.assertEqual(r["sites"], 1)

    def test_bare_then_assign_once_safe(self):
        r = run(HEAD + "X: Final[int]\nX = 1\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["first_assignment"], 1)

    def test_reassignment(self):
        r = run(HEAD + "X: Final[int] = 1\nX = 2\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_second_assignment_after_bare(self):
        r = run(HEAD + "X: Final[int]\nX = 1\nX = 2\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_augassign(self):
        r = run(HEAD + "X: Final[int] = 1\nX += 1\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_delete(self):
        r = run(HEAD + "X: Final[int] = 1\ndel X\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_tuple_rebind(self):
        r = run(HEAD + "X: Final[int] = 1\nX, Y = 2, 3\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_for_rebind(self):
        r = run(HEAD + "X: Final[int] = 1\nfor X in []:\n    pass\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_walrus_rebind(self):
        r = run(HEAD + "X: Final[int] = 1\nY = (X := 2)\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_def_rebind(self):
        r = run(HEAD + "X: Final[int] = 1\ndef X():\n    pass\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_import_rebind(self):
        r = run(HEAD + "X: Final[int] = 1\nimport os as X\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_redeclaration(self):
        r = run(HEAD + "X: Final[int] = 1\nX: Final[int] = 2\n")
        self.assertEqual(kinds(r), ["final_redeclaration"])

    def test_local_final_reassign(self):
        r = run(HEAD + "def f():\n    x: Final[int] = 1\n    x = 2\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_multi_arg_shape(self):
        r = run(HEAD + "X: Final[int, str] = 1\n")
        self.assertEqual(kinds(r), ["final_annotation_shape"])

    def test_nested_final_shape(self):
        r = run(HEAD + "X: Final[Final[int]] = 1\n")
        self.assertEqual(kinds(r), ["final_annotation_shape"])

    def test_bare_final_ok(self):
        r = run(HEAD + "X: Final = 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_param_position(self):
        r = run(HEAD + "def f(x: Final[int]):\n    pass\n")
        self.assertEqual(kinds(r), ["final_annotation_position"])

    def test_return_position(self):
        r = run(HEAD + "def f() -> Final[int]:\n    return 1\n")
        self.assertEqual(kinds(r), ["final_annotation_position"])

    def test_nested_container_position(self):
        r = run(HEAD + "X: list[Final[int]] = []\n")
        self.assertEqual(kinds(r), ["final_annotation_position"])

    def test_classvar_position(self):
        r = run("from typing import ClassVar, Final\n"
                "class C:\n    x: ClassVar[Final[int]] = 1\n")
        self.assertEqual(kinds(r), ["final_annotation_position"])

    def test_alias_position(self):
        r = run(HEAD + "X = Final[int]\n")
        self.assertEqual(kinds(r), ["final_annotation_position"])

    def test_string_annotation(self):
        r = run(HEAD + "X: 'Final[int]' = 1\nX = 2\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_attribute_marker(self):
        r = run("import typing\nX: typing.Final[int] = 1\nX = 2\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_typing_extensions(self):
        r = run("from typing_extensions import Final\n"
                "X: Final[int] = 1\nX = 2\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_alias_import(self):
        r = run("from typing import Final as F\nX: F[int] = 1\nX = 2\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_final_class_safe(self):
        r = run(HEAD + "@final\nclass C:\n    pass\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["final_class"], 1)

    def test_final_method_safe(self):
        r = run(HEAD + "class C:\n    @final\n    def m(self):\n"
                "        pass\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["final_method"], 1)

    def test_final_call_form(self):
        r = run(HEAD + "@final()\nclass C:\n    pass\n")
        self.assertEqual(kinds(r), ["final_call_form"])

    def test_final_call_form_arg(self):
        r = run(HEAD + "@final(1)\ndef f():\n    pass\n")
        self.assertEqual(kinds(r), ["final_call_form"])

    def test_manual_final_safe(self):
        r = run(HEAD + "def f():\n    pass\nfinal(f)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["manual_final"], 1)

    def test_manual_final_arity(self):
        r = run(HEAD + "final()\n")
        self.assertEqual(kinds(r), ["final_call_form"])

    def test_manual_final_literal(self):
        r = run(HEAD + "final(1)\n")
        self.assertEqual(kinds(r), ["final_call_form"])

    def test_final_abstract_conflict(self):
        r = run("from abc import abstractmethod\nfrom typing import final\n"
                "class C:\n    @final\n    @abstractmethod\n"
                "    def m(self):\n        pass\n")
        self.assertEqual(kinds(r), ["final_abstract_conflict"])

    def test_final_class_abstract_method(self):
        r = run("from abc import abstractmethod\nfrom typing import final\n"
                "@final\nclass C:\n    @abstractmethod\n"
                "    def m(self):\n        pass\n")
        self.assertEqual(kinds(r), ["final_abstract_conflict"])

    def test_subclass_final_class(self):
        r = run(HEAD + "@final\nclass C:\n    pass\nclass D(C):\n"
                "    pass\n")
        self.assertEqual(kinds(r), ["final_class_subclassed"])

    def test_subclass_plain_safe(self):
        r = run(HEAD + "@final\nclass C:\n    pass\nclass D:\n"
                "    pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_override_final_method(self):
        r = run(HEAD + "class C:\n    @final\n    def m(self):\n"
                "        pass\nclass D(C):\n    def m(self):\n"
                "        pass\n")
        self.assertEqual(kinds(r), ["final_method_override"])

    def test_override_transitive(self):
        r = run(HEAD + "class C:\n    @final\n    def m(self):\n"
                "        pass\nclass D(C):\n    pass\n"
                "class E(D):\n    def m(self):\n        pass\n")
        self.assertEqual(kinds(r), ["final_method_override"])

    def test_override_plain_method_safe(self):
        r = run(HEAD + "class C:\n    def m(self):\n        pass\n"
                "class D(C):\n    def m(self):\n        pass\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_override_final_attr(self):
        r = run(HEAD + "class C:\n    x: Final[int] = 1\n"
                "class D(C):\n    x: Final[int] = 2\n")
        self.assertEqual(kinds(r), ["final_attr_override"])

    def test_override_final_attr_assign(self):
        r = run(HEAD + "class C:\n    x: Final[int] = 1\n"
                "class D(C):\n    x = 2\n")
        self.assertEqual(kinds(r), ["final_attr_override"])

    def test_self_assign_bare_in_init_safe(self):
        r = run(HEAD + "class C:\n    x: Final[int]\n"
                "    def __init__(self):\n        self.x = 1\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["safe"]["first_assignment"], 1)

    def test_self_assign_valued_attr(self):
        r = run(HEAD + "class C:\n    x: Final[int] = 1\n"
                "    def __init__(self):\n        self.x = 2\n")
        self.assertEqual(kinds(r), ["final_attr_reassignment"])

    def test_self_assign_second(self):
        r = run(HEAD + "class C:\n    x: Final[int]\n"
                "    def __init__(self):\n        self.x = 1\n"
                "        self.x = 2\n")
        self.assertEqual(kinds(r), ["final_attr_reassignment"])

    def test_self_assign_other_method(self):
        r = run(HEAD + "class C:\n    x: Final[int]\n"
                "    def m(self):\n        self.x = 1\n")
        self.assertEqual(kinds(r), ["final_attr_reassignment"])

    def test_self_augassign(self):
        r = run(HEAD + "class C:\n    x: Final[int]\n"
                "    def __init__(self):\n        self.x += 1\n")
        self.assertEqual(kinds(r), ["final_attr_reassignment"])

    def test_self_delete(self):
        r = run(HEAD + "class C:\n    x: Final[int]\n"
                "    def __init__(self):\n        del self.x\n")
        self.assertEqual(kinds(r), ["final_attr_reassignment"])

    def test_self_declare_in_init_safe(self):
        r = run(HEAD + "class C:\n    def __init__(self):\n"
                "        self.x: Final[int] = 1\n")
        self.assertEqual(r["verdict"], "clean")

    def test_self_declare_other_method(self):
        r = run(HEAD + "class C:\n    def m(self):\n"
                "        self.x: Final[int] = 1\n")
        self.assertEqual(kinds(r), ["final_annotation_position"])

    def test_self_conditional_first_unknown(self):
        r = run(HEAD + "class C:\n    x: Final[int]\n"
                "    def __init__(self, flag):\n"
                "        if flag:\n            self.x = 1\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_class_body_assign_then_init(self):
        r = run(HEAD + "class C:\n    x: Final[int]\n    x = 1\n"
                "    def __init__(self):\n        self.x = 2\n")
        self.assertEqual(kinds(r), ["final_attr_reassignment"])

    def test_final_as_base(self):
        r = run(HEAD + "class C(Final):\n    pass\n")
        self.assertEqual(kinds(r), ["final_as_base"])

    def test_isinstance_final(self):
        r = run(HEAD + "Y = isinstance(1, Final)\n")
        self.assertEqual(kinds(r), ["final_isinstance"])

    def test_issubclass_final_subscript(self):
        r = run(HEAD + "Y = issubclass(int, Final[int])\n")
        self.assertEqual(kinds(r), ["final_isinstance"])

    def test_foreign_outside_denominator(self):
        r = run("from other import Final, final\n"
                "X: Final[int] = 1\nX = 2\n@final\nclass C:\n    pass\n")
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["sites"], 0)

    def test_unimported_unknown(self):
        r = run("X: Final[int] = 1\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_unknown(self):
        r = run(HEAD + "Final = int\nX: Final[int] = 1\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_declaration_unknown(self):
        r = run(HEAD + "if True:\n    X: Final[int] = 1\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_conditional_reassign_still_finding(self):
        r = run(HEAD + "X: Final[int] = 1\nif True:\n    X = 2\n")
        self.assertEqual(kinds(r), ["final_reassignment"])

    def test_parse_error_unknown(self):
        r = run("def broken(:\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = run("X = 1\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({1: "x"})["verdict"], "bad_input")

    def test_no_sources(self):
        self.assertEqual(scan({})["verdict"], "no_sources")

    def test_test_path_exempt_and_opt_in(self):
        src = HEAD + "X: Final[int] = 1\nX = 2\n"
        r = run(src, path="tests/test_mod.py")
        self.assertEqual(r["exempted"], 1)
        self.assertEqual(r["verdict"], "no_sites")
        r2 = run(src, path="tests/test_mod.py", include_tests=True)
        self.assertEqual(kinds(r2), ["final_reassignment"])

    def test_identity_line_move_stable(self):
        a = run(HEAD + "X: Final[int] = 1\nX = 2\n")
        b = run(HEAD + "\n\n\nX: Final[int] = 1\nX = 2\n")
        self.assertEqual(a["findings"][0]["id"],
                         b["findings"][0]["id"])

    def test_exclusions_counted_unused_named(self):
        src = HEAD + "X: Final[int] = 1\nX = 2\n"
        fid = run(src)["findings"][0]["id"]
        r = run(src, exclusions=(fid, "deadbeef"))
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["exclusions_used"], [fid])
        self.assertEqual(r["exclusions_unused"], ["deadbeef"])

    def test_ratchet_ok_regression_unknown(self):
        src = HEAD + "X: Final[int] = 1\nX = 2\n"
        r = run(src)
        fid = r["findings"][0]["id"]
        self.assertTrue(check_ratchet([fid], r)["passed"])
        self.assertEqual(check_ratchet([], r)["verdict"], "regression")
        self.assertEqual(check_ratchet([], run("X: Final[int] = 1\n"))
                         ["verdict"], "unknown_scan")
        self.assertEqual(check_ratchet("x", r)["verdict"], "bad_input")

    def test_denominator_counts_sites(self):
        r = run(HEAD + "X: Final[int] = 1\n@final\nclass C:\n    pass\n"
                "class D(C):\n    pass\n")
        self.assertEqual(r["sites"], 3)
        self.assertEqual(kinds(r), ["final_class_subclassed"])


if __name__ == "__main__":
    unittest.main()
