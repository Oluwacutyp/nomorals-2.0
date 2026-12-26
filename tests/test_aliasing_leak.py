"""Seed-fault tests for the Workshop 44 aliasing-leak ratchet.

Every gate must prove it can fail: seeded aliasing shapes go red, the
copied / marked / immutable shapes stay green and counted.
"""

import unittest

from nomorals.agents.aliasing_leak import (
    check_ratchet,
    scan_sources,
    validate_baseline_transition,
)


def scan(src, path="nomorals/example.py", **kw):
    return scan_sources({path: src}, **kw)


def kinds(result):
    return sorted(f["kind"] for f in result["findings"])


class AliasingLeakTests(unittest.TestCase):
    def test_seeded_class_attribute_red_init_green(self):
        red = scan("class Bag:\n    items = []\n")
        self.assertEqual(kinds(red), ["mutable_class_attribute"])
        green = scan(
            "class Bag:\n"
            "    def __init__(self):\n"
            "        self.items = []\n")
        self.assertEqual(green["findings"], [])

    def test_classvar_and_final_counted_deliberate(self):
        result = scan(
            "from typing import ClassVar, Final\n"
            "class Registry:\n"
            "    handlers: ClassVar[dict] = {}\n"
            "    table: Final = {'a': 1}\n")
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["denominator"]["safe_counted"], 2)

    def test_dataclass_shared_default_vs_factory(self):
        red = scan(
            "from dataclasses import dataclass, field\n"
            "@dataclass\n"
            "class Cfg:\n"
            "    tags: list = field(default=[])\n")
        self.assertEqual(kinds(red), ["dataclass_shared_default"])
        green = scan(
            "from dataclasses import dataclass, field\n"
            "@dataclass\n"
            "class Cfg:\n"
            "    tags: list = field(default_factory=list)\n")
        self.assertEqual(green["findings"], [])
        self.assertEqual(green["denominator"]["safe_counted"], 1)

    def test_dataclass_plain_mutable_default(self):
        result = scan(
            "from dataclasses import dataclass\n"
            "@dataclass\n"
            "class Cfg:\n"
            "    tags: list = []\n")
        self.assertEqual(kinds(result), ["dataclass_shared_default"])

    def test_stored_caller_mutable_red_copy_green(self):
        red = scan(
            "class Bag:\n"
            "    def __init__(self, items: list):\n"
            "        self.items = items\n")
        self.assertEqual(kinds(red), ["stored_caller_mutable"])
        for copy_src in ("list(items)", "items.copy()", "[*items]",
                         "tuple(items)"):
            green = scan(
                "class Bag:\n"
                "    def __init__(self, items: list):\n"
                f"        self.items = {copy_src}\n")
            self.assertEqual(green["findings"], [], copy_src)
            self.assertEqual(green["denominator"]["safe_counted"], 1, copy_src)

    def test_annotated_store_and_annotation_only_provenance(self):
        stored = scan(
            "class Bag:\n"
            "    def __init__(self, items: list):\n"
            "        self.items: list = items\n")
        self.assertEqual(kinds(stored), ["stored_caller_mutable"])
        returned = scan(
            "class Bag:\n"
            "    def __init__(self):\n"
            "        self.tags: list\n"
            "    def all(self):\n"
            "        return self.tags\n")
        self.assertEqual(kinds(returned), ["returned_internal_mutable"])

    def test_stored_or_fallback_still_aliases(self):
        result = scan(
            "class Bag:\n"
            "    def __init__(self, items: dict | None = None):\n"
            "        self.items = items or {}\n")
        self.assertEqual(kinds(result), ["stored_caller_mutable"])

    def test_unannotated_and_abstract_params_unknown_never_guessed(self):
        for ann in ("", ": Sequence", ": Iterable"):
            result = scan(
                "class Bag:\n"
                f"    def __init__(self, items{ann}):\n"
                "        self.items = items\n")
            self.assertEqual(result["findings"], [], ann)
            self.assertEqual(result["denominator"]["unknown_counted"], 1, ann)

    def test_immutable_param_stored_safe(self):
        result = scan(
            "class Bag:\n"
            "    def __init__(self, items: tuple):\n"
            "        self.items = items\n")
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["denominator"]["safe_counted"], 1)

    def test_returned_internal_mutable_red_copy_green(self):
        red = scan(
            "class Bag:\n"
            "    def __init__(self):\n"
            "        self.items = []\n"
            "    def all(self):\n"
            "        return self.items\n")
        self.assertEqual(kinds(red), ["returned_internal_mutable"])
        for copy_src in ("list(self.items)", "self.items.copy()",
                         "self.items[:]", "tuple(self.items)",
                         "[x for x in self.items]"):
            green = scan(
                "class Bag:\n"
                "    def __init__(self):\n"
                "        self.items = []\n"
                "    def all(self):\n"
                f"        return {copy_src}\n")
            self.assertEqual(green["findings"], [], copy_src)
            self.assertEqual(green["denominator"]["safe_counted"], 1, copy_src)

    def test_returned_unknown_attr_counted_never_guessed(self):
        result = scan(
            "class Bag:\n"
            "    def all(self):\n"
            "        return self.mystery\n")
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["denominator"]["unknown_counted"], 1)

    def test_returned_annotated_and_class_attr_provenance(self):
        result = scan(
            "class Bag:\n"
            "    cache: dict = {}\n"
            "    def __init__(self):\n"
            "        self.tags: list = load()\n"
            "    def a(self):\n"
            "        return self.cache\n"
            "    def b(self):\n"
            "        return self.tags\n")
        self.assertEqual(kinds(result), [
            "mutable_class_attribute",
            "returned_internal_mutable",
            "returned_internal_mutable",
        ])

    def test_yielded_internal_mutable(self):
        result = scan(
            "class Bag:\n"
            "    def __init__(self):\n"
            "        self.items = {}\n"
            "    def stream(self):\n"
            "        yield self.items\n")
        self.assertEqual(kinds(result), ["yielded_internal_mutable"])

    def test_shared_mutable_targets(self):
        chained = scan(
            "class Bag:\n"
            "    def __init__(self):\n"
            "        self.a = self.b = []\n")
        self.assertEqual(kinds(chained), ["shared_mutable_targets"])
        aliased = scan(
            "class Bag:\n"
            "    def __init__(self):\n"
            "        self.a = []\n"
            "        self.b = self.a\n")
        self.assertEqual(kinds(aliased), ["shared_mutable_targets"])

    def test_mutable_default_argument_covered_by_ruff_not_flagged(self):
        result = scan(
            "def f(items=[]):\n    return items\n"
            "class Bag:\n"
            "    def add(self, seen={}):\n"
            "        return seen\n")
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["denominator"]["covered_by_ruff_b006"], 2)

    def test_test_files_exempt_counted_opt_in(self):
        src = "class Bag:\n    items = []\n"
        exempt = scan(src, path="tests/test_bag.py")
        self.assertEqual(exempt["status"], "unknown")  # all exempt
        self.assertEqual(exempt["denominator"]["files_exempt"], 1)
        opted = scan(src, path="tests/test_bag.py", include_tests=True)
        self.assertEqual(kinds(opted), ["mutable_class_attribute"])

    def test_identity_stable_across_line_moves(self):
        a = scan("class Bag:\n    items = []\n")
        b = scan("\n\n\nclass Bag:\n    items = []\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])
        self.assertNotEqual(a["findings"][0]["line"], b["findings"][0]["line"])

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_sources("nope")["status"], "bad_input")
        self.assertEqual(scan_sources({"x.py": 3})["status"], "bad_input")
        self.assertEqual(scan_sources({})["status"], "no_sources")
        self.assertEqual(scan("class Bag:\n    x = (\n")["status"], "unknown")
        no_sites = scan("def f():\n    return 1\n")
        self.assertEqual(no_sites["status"], "no_alias_sites")

    def test_exclusions_counted_unused_named(self):
        src = "class Bag:\n    items = []\n"
        identity = scan(src)["findings"][0]["identity"]
        result = scan(src, exclusions=[identity, "nope|mutable_class_attribute|X|y"])
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["denominator"]["excluded_counted"], 1)
        self.assertEqual(result["unused_exclusions"],
                         ["nope|mutable_class_attribute|X|y"])

    def test_ratchet_falling_total_still_regresses_on_new_site(self):
        before = scan(
            "class A:\n    x = []\n"
            "class B:\n    y = {}\n")
        baseline = {"version": 1,
                    "sites": [f["identity"] for f in before["findings"]]}
        after = scan("class C:\n    z = []\n")  # total falls 2 -> 1
        verdict = check_ratchet(after, baseline)
        self.assertEqual(verdict["status"], "regressed")
        self.assertEqual(len(verdict["new_sites"]), 1)
        self.assertEqual(len(verdict["stale_baseline"]), 2)
        clean = check_ratchet(before, baseline)
        self.assertEqual(clean["status"], "ok")

    def test_ratchet_stale_future_unknown_widening(self):
        result = scan("class Bag:\n    items = []\n")
        stale = check_ratchet(result, {"version": 1, "sites": [
            result["findings"][0]["identity"], "gone|mutable_class_attribute|G|x"]})
        self.assertEqual(stale["status"], "ok")
        self.assertEqual(stale["stale_baseline"],
                         ["gone|mutable_class_attribute|G|x"])
        future = check_ratchet(result, {"version": 99, "sites": []})
        self.assertEqual(future["status"], "future_baseline")
        unknown = check_ratchet({"status": "unknown", "findings": []}, [])
        self.assertEqual(unknown["status"], "unknown")
        widening = validate_baseline_transition(["a"], ["a", "b"])
        self.assertEqual(widening["status"], "widening_refused")
        tighten = validate_baseline_transition(["a", "b"], ["a"])
        self.assertEqual(tighten["status"], "ok")
        self.assertEqual(tighten["removed"], ["b"])


if __name__ == "__main__":
    unittest.main()
