import unittest

from nomorals.agents.dataclass_contract import check_ratchet, scan_sources

H = "from dataclasses import dataclass, field, InitVar, MISSING\nfrom typing import ClassVar\n"


def scan(body, **kw):
    return scan_sources({"a.py": H + body}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class DataclassContract(unittest.TestCase):
    def test_clean_fields(self):
        r = scan("@dataclass\nclass A:\n x: int\n y: int = 1\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["denominator"], 1)

    def test_ordering_red(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n y: int\n")
        self.assertEqual(kinds(r), ["field_ordering"])

    def test_kw_only_exempt(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n y: int = field(kw_only=True)\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["counts"]["kw_only"], 1)

    def test_class_kw_only_exempt(self):
        r = scan("@dataclass(kw_only=True)\nclass A:\n x: int = 1\n y: int\n")
        self.assertEqual(r["verdict"], "clean")

    def test_init_false_exempt(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n y: int = field(init=False)\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["counts"]["init_false"], 1)

    def test_factory_counts_default(self):
        r = scan("@dataclass\nclass A:\n x: list = field(default_factory=list)\n y: int\n")
        self.assertEqual(kinds(r), ["field_ordering"])

    def test_default_and_factory(self):
        r = scan("@dataclass\nclass A:\n x: list = field(default=[], default_factory=list)\n")
        self.assertEqual(kinds(r), ["default_and_factory"])

    def test_missing_default_and_factory_safe(self):
        r = scan("@dataclass\nclass A:\n x: list = field(default=MISSING, default_factory=list)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_field_without_annotation(self):
        r = scan("@dataclass\nclass A:\n x = field(default=1)\n")
        self.assertEqual(kinds(r), ["field_without_annotation"])

    def test_invalid_dataclass_argument(self):
        r = scan("@dataclass(unknown=True)\nclass A:\n x: int\n")
        self.assertEqual(kinds(r), ["invalid_dataclass_argument"])

    def test_invalid_field_argument(self):
        r = scan("@dataclass\nclass A:\n x: int = field(unknown=1)\n")
        self.assertEqual(kinds(r), ["invalid_field_argument"])

    def test_field_positional(self):
        r = scan("@dataclass\nclass A:\n x: int = field(1)\n")
        self.assertEqual(kinds(r), ["invalid_field_argument"])

    def test_order_without_eq(self):
        r = scan("@dataclass(order=True, eq=False)\nclass A:\n x: int\n")
        self.assertEqual(kinds(r), ["order_without_eq"])

    def test_order_with_eq_safe(self):
        r = scan("@dataclass(order=True)\nclass A:\n x: int\n")
        self.assertEqual(r["verdict"], "clean")

    def test_factory_not_callable(self):
        r = scan("@dataclass\nclass A:\n x: int = field(default_factory=3)\n")
        self.assertEqual(kinds(r), ["factory_not_callable"])

    def test_factory_lambda_safe(self):
        r = scan("@dataclass\nclass A:\n x: list = field(default_factory=lambda: [])\n")
        self.assertEqual(r["verdict"], "clean")

    def test_duplicate_field(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n x: str = 'a'\n")
        self.assertEqual(kinds(r), ["duplicate_field"])

    def test_method_after_field_collision(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n def x(self): pass\n")
        self.assertEqual(kinds(r), ["field_name_collision"])

    def test_field_after_method_collision(self):
        r = scan("@dataclass\nclass A:\n def x(self): pass\n x: int = 1\n")
        self.assertEqual(kinds(r), ["field_name_collision"])

    def test_assignment_after_field_collision(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n x = 2\n")
        self.assertEqual(kinds(r), ["field_name_collision"])

    def test_post_init_arity(self):
        r = scan("@dataclass\nclass A:\n x: int\n def __post_init__(self, extra): pass\n")
        self.assertEqual(kinds(r), ["post_init_arity"])

    def test_post_init_initvar_safe(self):
        r = scan("@dataclass\nclass A:\n x: int\n y: InitVar[int] = 2\n def __post_init__(self, y): pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_post_init_no_self(self):
        r = scan("@dataclass\nclass A:\n x: int\n def __post_init__(): pass\n")
        self.assertEqual(kinds(r), ["post_init_arity"])

    def test_post_init_defaults_safe(self):
        r = scan("@dataclass\nclass A:\n x: int\n def __post_init__(self, extra=None): pass\n")
        self.assertEqual(r["verdict"], "clean")

    def test_async_post_init(self):
        r = scan("@dataclass\nclass A:\n x: int\n async def __post_init__(self): pass\n")
        self.assertEqual(kinds(r), ["async_post_init"])

    def test_classvar_safe_counted(self):
        r = scan("@dataclass\nclass A:\n x: ClassVar[int] = field(default=1)\n y: int = 2\n")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["counts"]["classvars"], 1)

    def test_string_classvar_safe(self):
        r = scan("@dataclass\nclass A:\n x: 'ClassVar[int]' = 1\n y: int\n")
        self.assertEqual(r["verdict"], "clean")

    def test_non_dataclass_ignored(self):
        r = scan("class A:\n x: int = 1\n y: int\n")
        self.assertEqual(r["verdict"], "no_sites")

    def test_attribute_decorator(self):
        r = scan_sources({"a.py": "import dataclasses\n@dataclasses.dataclass\nclass A:\n x: int = 1\n y: int\n"})
        self.assertEqual(kinds(r), ["field_ordering"])

    def test_shadowed_dataclass_unknown(self):
        r = scan_sources({"a.py": "def dataclass(c): return c\n@dataclass\nclass A:\n x: int = 1\n y: int\n"})
        self.assertEqual(r["verdict"], "unknown"); self.assertEqual(r["findings"], [])

    def test_dynamic_kw_only_unknown(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n y: int = field(kw_only=FLAG)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_inherited_ordering_unknown(self):
        r = scan("@dataclass\nclass A(Base):\n x: int = 1\n y: int\n")
        self.assertEqual(r["verdict"], "unknown"); self.assertEqual(r["findings"], [])

    def test_conditional_unknown(self):
        r = scan("@dataclass\nclass A:\n x: int\n if FLAG:\n  y: int = field(default=1)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_nested_qualname(self):
        r = scan("class Outer:\n @dataclass\n class Inner:\n  x: int = 1\n  y: int\n")
        self.assertEqual(r["findings"][0]["qualname"], "Outer.Inner")

    def test_parse_unknown(self):
        r = scan_sources({"a.py": "class A(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan_sources(None)["verdict"], "bad_input")
        self.assertEqual(scan_sources({"a.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan_sources({})["verdict"], "no_sources")

    def test_identity_line_move_stable(self):
        a = scan("@dataclass\nclass A:\n x: int = 1\n y: int\n")
        b = scan("\n\n\n@dataclass\nclass A:\n x: int = 1\n y: int\n")
        self.assertEqual(a["findings"][0]["identity"], b["findings"][0]["identity"])

    def test_duplicates_distinct(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n y: int\n z: int\n")
        self.assertEqual(len({f["identity"] for f in r["findings"]}), 2)

    def test_test_exemption(self):
        src = {"tests/test_a.py": H + "@dataclass\nclass A:\n x: int = 1\n y: int\n"}
        r = scan_sources(src, exempt_tests=True)
        self.assertEqual(r["counts"]["test_exempt"], 1); self.assertEqual(r["findings"], [])

    def test_exclusions_unused_named(self):
        r = scan("@dataclass\nclass A:\n x: int\n", exclusions=("nope.py",))
        self.assertEqual(r["unused_exclusions"], ["nope.py"])

    def test_findings_plus_unknown_blocks_clean(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n y: int\n@dataclass\nclass B(Base):\n x: int\n")
        self.assertEqual(r["verdict"], "unknown"); self.assertEqual(kinds(r), ["field_ordering"])

    def test_ratchet_ok_and_tighten(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n y: int\n")
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "ok")
        clean = scan("@dataclass\nclass A:\n x: int\n")
        out = check_ratchet(clean, ids)
        self.assertEqual(out["verdict"], "ok"); self.assertEqual(out["removed"], 1)

    def test_ratchet_regression_falling_total(self):
        r = scan("@dataclass\nclass A:\n x: int = 1\n y: int\n z: int\n")
        ids = [r["findings"][0]["identity"], "stale1", "stale2"]
        self.assertEqual(check_ratchet(r, ids)["verdict"], "regression")

    def test_ratchet_unknown_never_passes(self):
        r = scan("@dataclass\nclass A(Base):\n x: int\n")
        self.assertEqual(check_ratchet(r, [])["verdict"], "unknown")
        self.assertEqual(check_ratchet(None, [])["verdict"], "bad_input")


if __name__ == "__main__":
    unittest.main()
