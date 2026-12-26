import unittest

from nomorals.agents.abstract_contract import (
    KINDS, check_ratchet, scan_sources)

ABC = "from abc import ABC, ABCMeta, abstractmethod\n"


def scan(src, **kw):
    return scan_sources({"pkg/mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class AbstractContractTests(unittest.TestCase):
    def test_kinds_named(self):
        self.assertEqual(len(KINDS), 6)

    def test_abstract_without_abc_red(self):
        r = scan(ABC + "class A:\n    @abstractmethod\n"
                       "    def f(self): ...\n")
        self.assertEqual(kinds(r), ["abstract_without_abcmeta"])
        self.assertEqual(r["verdict"], "findings")
        self.assertEqual(r["denominator"], 1)

    def test_abc_base_green(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["enforced_classes"], 1)
        self.assertEqual(r["counts"]["safe"], 1)

    def test_abcmeta_metaclass_green(self):
        r = scan(ABC + "class A(metaclass=ABCMeta):\n"
                       "    @abstractmethod\n    def f(self): ...\n")
        self.assertEqual(r["verdict"], "clean")

    def test_attribute_spelling_green(self):
        r = scan("import abc\nclass A(abc.ABC):\n"
                 "    @abc.abstractmethod\n    def f(self): ...\n")
        self.assertEqual(r["verdict"], "clean")

    def test_alias_spelling_red(self):
        r = scan("from abc import abstractmethod as am\n"
                 "class A:\n    @am\n    def f(self): ...\n")
        self.assertEqual(kinds(r), ["abstract_without_abcmeta"])

    def test_object_and_generic_bases_unenforced(self):
        r = scan(ABC + "from typing import Generic, TypeVar\n"
                       "T = TypeVar('T')\n"
                       "class A(object):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "class B(Generic[T]):\n    @abstractmethod\n"
                       "    def g(self): ...\n")
        self.assertEqual(kinds(r), ["abstract_without_abcmeta"] * 2)

    def test_protocol_base_enforced(self):
        r = scan(ABC + "from typing import Protocol\n"
                       "class A(Protocol):\n    @abstractmethod\n"
                       "    def f(self): ...\n")
        self.assertEqual(r["verdict"], "clean")

    def test_unknown_base_unknown_not_guessed(self):
        r = scan(ABC + "from pkg import Base\n"
                       "class A(Base):\n    @abstractmethod\n"
                       "    def f(self): ...\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["unknown"][0]["reason"],
                         "enforcement_unknown")

    def test_unknown_metaclass_unknown(self):
        r = scan(ABC + "from pkg import Meta\n"
                       "class A(ABC, metaclass=Meta):\n"
                       "    @abstractmethod\n    def f(self): ...\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_same_source_enforced_base_green(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "class B(A):\n    @abstractmethod\n"
                       "    def g(self): ...\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["enforced_classes"], 2)

    def test_same_source_plain_base_unenforced(self):
        r = scan(ABC + "class A:\n    pass\n"
                       "class B(A):\n    @abstractmethod\n"
                       "    def g(self): ...\n")
        self.assertEqual(kinds(r), ["abstract_without_abcmeta"])

    def test_descriptor_order_red(self):
        for desc in ("staticmethod", "classmethod", "property"):
            r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                           "    @%s\n    def f(self): ...\n" % desc)
            self.assertIn("abstract_decorator_order", kinds(r), desc)

    def test_descriptor_order_correct_green(self):
        r = scan(ABC + "class A(ABC):\n    @staticmethod\n"
                       "    @abstractmethod\n    def f(): ...\n"
                       "    @property\n    @abstractmethod\n"
                       "    def x(self): ...\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["descriptor_order_correct"], 2)

    def test_call_form_red(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod()\n"
                       "    def f(self): ...\n")
        self.assertEqual(kinds(r), ["invalid_abstract_decorator_call"])

    def test_call_with_args_unknown(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod(1)\n"
                       "    def f(self): ...\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_overwritten_by_assignment_red(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "    f = lambda self: 9\n")
        self.assertEqual(kinds(r), ["abstract_overwritten"])

    def test_overwritten_by_plain_def_red(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "    def f(self): return 9\n")
        self.assertEqual(kinds(r), ["abstract_overwritten"])

    def test_plain_then_abstract_green(self):
        r = scan(ABC + "class A(ABC):\n"
                       "    def f(self): return 9\n"
                       "    @abstractmethod\n    def f(self): ...\n")
        self.assertEqual(r["verdict"], "clean")

    def test_annotation_only_does_not_overwrite(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n    f: int\n")
        self.assertEqual(r["verdict"], "clean")

    def test_outside_class_red(self):
        r = scan(ABC + "@abstractmethod\ndef f(): ...\n")
        self.assertEqual(kinds(r), ["abstractmethod_outside_class"])

    def test_nested_in_method_red(self):
        r = scan(ABC + "class A:\n    def m(self):\n"
                       "        @abstractmethod\n"
                       "        def f(): ...\n")
        self.assertEqual(kinds(r), ["abstractmethod_outside_class"])

    def test_instantiation_of_abstract_red(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\na = A()\n")
        self.assertEqual(kinds(r), ["abstract_instantiation"])
        self.assertIn("methods=f", r["findings"][0]["detail"])

    def test_instantiation_of_implemented_green(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "class B(A):\n    def f(self): return 1\n"
                       "b = B()\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["concrete_instantiations"], 1)

    def test_instantiation_missing_impl_red(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "class B(A):\n    pass\nb = B()\n")
        self.assertEqual(kinds(r), ["abstract_instantiation"])

    def test_assignment_implements_green(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "class B(A):\n    f = lambda self: 5\n"
                       "b = B()\n")
        self.assertEqual(r["verdict"], "clean")

    def test_reabstract_instantiation_red(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "class B(A):\n    @abstractmethod\n"
                       "    def f(self): ...\nb = B()\n")
        self.assertEqual(kinds(r), ["abstract_instantiation"])

    def test_abstract_subclass_never_instantiated_green(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "class B(A):\n    pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_conditional_instantiation_unknown(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\nif FLAG:\n    a = A()\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_conditional_abstract_unknown(self):
        r = scan(ABC + "class A(ABC):\n    if FLAG:\n"
                       "        @abstractmethod\n"
                       "        def f(self): ...\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_abstractmethod_unknown(self):
        r = scan("from pkg import abstractmethod\n"
                 "class A:\n    @abstractmethod\n"
                 "    def f(self): ...\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_unknown_decorator_over_abstract_unknown(self):
        r = scan(ABC + "from pkg import deco\n"
                       "class A(ABC):\n    @deco\n    @abstractmethod\n"
                       "    def f(self): ...\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_decorator_under_abstract_green(self):
        r = scan(ABC + "from pkg import deco\n"
                       "class A(ABC):\n    @abstractmethod\n"
                       "    @deco\n    def f(self): ...\n")
        self.assertEqual(r["verdict"], "clean")

    def test_cached_property_unknown(self):
        r = scan(ABC + "from functools import cached_property\n"
                       "class A(ABC):\n    @cached_property\n"
                       "    @abstractmethod\n    def x(self): ...\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_dynamic_abstractmethods_unknown(self):
        r = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                       "    def f(self): ...\n"
                       "    __abstractmethods__ = frozenset()\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = scan("class A:\n    def f(self): return 1\n")
        self.assertEqual(r["verdict"], "no_sites")
        self.assertEqual(r["denominator"], 0)

    def test_parse_error_unknown(self):
        r = scan("class A(:\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unknown"][0]["reason"], "parse_error")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan_sources("nope")["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"],
                         "bad_input")

    def test_identity_line_move_stable(self):
        src = ABC + "class A:\n    @abstractmethod\n" \
                    "    def f(self): ...\n"
        moved = "\n\n\n" + src
        self.assertEqual(scan(src)["findings"][0]["identity"],
                         scan(moved)["findings"][0]["identity"])

    def test_duplicates_distinct(self):
        src = ABC + "class A:\n    @abstractmethod\n" \
                    "    def f(self): ...\na = A()\nb = A()\n"
        r = scan(src)
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_no_raw_source_in_findings(self):
        r = scan(ABC + "class A:\n    @abstractmethod\n"
                       "    def secret_name(self): ...\n")
        self.assertNotIn("...", str(r["findings"]))

    def test_test_exempt_counted(self):
        src = ABC + "class A:\n    @abstractmethod\n" \
                    "    def f(self): ...\n"
        r = scan_sources({"tests/test_x.py": src}, exempt_tests=True)
        self.assertEqual(r["counts"]["test_exempt"], 1)
        self.assertEqual(r["verdict"], "no_sites")
        r2 = scan_sources({"tests/test_x.py": src})
        self.assertEqual(r2["verdict"], "findings")

    def test_exclusions_counted_unused_named(self):
        src = ABC + "class A:\n    @abstractmethod\n" \
                    "    def f(self): ...\n"
        r = scan_sources({"pkg/mod.py": src},
                         exclusions=("pkg/mod.py", "pkg/gone.py"))
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["pkg/gone.py"])

    def test_ratchet_ok_and_tighten(self):
        src = ABC + "class A:\n    @abstractmethod\n" \
                    "    def f(self): ...\n"
        r = scan(src)
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
        clean = scan(ABC + "class A(ABC):\n    @abstractmethod\n"
                           "    def f(self): ...\n")
        out = check_ratchet(clean, ids)
        self.assertEqual(out["verdict"], "ok")
        self.assertEqual(out["removed"], 1)

    def test_ratchet_falling_total_regression(self):
        src = ABC + "class A:\n    @abstractmethod\n" \
                    "    def f(self): ...\n" \
                    "class B:\n    @abstractmethod\n" \
                    "    def g(self): ...\n"
        r = scan(src)
        baseline = [r["findings"][0]["identity"], "stale1", "stale2"]
        out = check_ratchet(r, baseline)
        self.assertEqual(out["verdict"], "regression")
        self.assertLess(out["current"], out["baseline"])

    def test_ratchet_unknown_never_passes(self):
        r = scan("class A(:\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")
        self.assertEqual(check_ratchet(r, "nope")["verdict"],
                         "bad_input")

    def test_findings_plus_unknown_blocks_clean(self):
        src = ABC + "class A:\n    @abstractmethod\n" \
                    "    def f(self): ...\n" \
                    "from pkg import Base\n" \
                    "class B(Base):\n    @abstractmethod\n" \
                    "    def g(self): ...\n"
        r = scan(src)
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(kinds(r), ["abstract_without_abcmeta"])


if __name__ == "__main__":
    unittest.main()
