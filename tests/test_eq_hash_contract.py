import unittest

from nomorals.agents.eq_hash_contract import (
    check_ratchet,
    make_baseline,
    scan_eq_hash_contract,
    validate_baseline_transition,
)


def scan(src, path="nomorals/x.py", **kw):
    return scan_eq_hash_contract({path: src}, **kw)


def kinds(result):
    return [s["kind"] for s in result["sites"]]


PAIR = (
    "class P:\n"
    "    def __eq__(self, other):\n"
    "        if not isinstance(other, P):\n"
    "            return NotImplemented\n"
    "        return self.x == other.x\n"
    "    def __hash__(self):\n"
    "        return hash(self.x)\n"
)


class EqHashContractTests(unittest.TestCase):
    def test_seeded_eq_without_hash_red_pair_green(self):
        red = scan(
            "class P:\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and self.x == other.x\n"
        )
        self.assertEqual(kinds(red), ["eq_without_hash"])
        green = scan(PAIR)
        self.assertEqual(green["verdict"], "clean")
        self.assertEqual(green["counts"]["eq_hash_pair"], 1)
        self.assertEqual(green["counts"]["eq_guarded"], 1)
        self.assertEqual(green["denominator"], 1)

    def test_deliberate_unhashable_counted(self):
        src = (
            "class P:\n"
            "    __hash__ = None\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and self.x == other.x\n"
        )
        result = scan(src)
        self.assertEqual(result["verdict"], "clean")
        self.assertEqual(result["counts"]["deliberate_unhashable"], 1)

    def test_hash_without_eq_and_inherited_eq(self):
        red = scan("class P:\n    def __hash__(self):\n        return hash(self.x)\n")
        self.assertEqual(kinds(red), ["hash_without_eq"])
        inherited = scan(
            "class Base:\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, Base) and self.x == other.x\n"
            "    def __hash__(self):\n"
            "        return hash(self.x)\n"
            "class Child(Base):\n"
            "    def __hash__(self):\n"
            "        return hash((self.x, self.y))\n"
        )
        self.assertEqual(inherited["verdict"], "clean")
        self.assertEqual(inherited["counts"]["inherited_eq"], 1)

    def test_hash_only_unknown_base_counted_never_guessed(self):
        result = scan(
            "class P(Imported):\n"
            "    def __hash__(self):\n"
            "        return hash(self.x)\n"
        )
        self.assertEqual(result["verdict"], "clean")
        self.assertEqual(result["counts"]["unknown_base"], 1)
        # but eq-only is flagged even with an unknown base: Python
        # nulls __hash__ in the defining class itself
        eq_only = scan(
            "class P(Imported):\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and self.x == other.x\n"
        )
        self.assertEqual(kinds(eq_only), ["eq_without_hash"])

    def test_hash_fields_not_in_eq(self):
        red = scan(
            "class P:\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and self.x == other.x\n"
            "    def __hash__(self):\n"
            "        return hash((self.x, self.y))\n"
        )
        self.assertEqual(kinds(red), ["hash_fields_not_in_eq"])
        self.assertIn("y", red["sites"][0]["detail"])
        # hash over a strict subset of eq fields is safe
        green = scan(
            "class P:\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and (self.x, self.y) == (other.x, other.y)\n"
            "    def __hash__(self):\n"
            "        return hash(self.x)\n"
        )
        self.assertEqual(green["verdict"], "clean")

    def test_mutable_hash_field(self):
        red = scan(
            "class P:\n"
            "    def __init__(self):\n"
            "        self.items = []\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and self.items == other.items\n"
            "    def __hash__(self):\n"
            "        return hash(tuple(self.items))\n"
        )
        self.assertEqual(kinds(red), ["mutable_hash_field"])
        green = scan(
            "class P:\n"
            "    def __init__(self, items):\n"
            "        self.items = tuple(items)\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and self.items == other.items\n"
            "    def __hash__(self):\n"
            "        return hash(self.items)\n"
        )
        self.assertEqual(green["verdict"], "clean")

    def test_eq_foreign_access_and_guards(self):
        red = scan(
            "class P:\n"
            "    def __eq__(self, other):\n"
            "        return self.x == other.x\n"
            "    def __hash__(self):\n"
            "        return hash(self.x)\n"
        )
        self.assertEqual(kinds(red), ["eq_foreign_access"])
        for guard in (
            "        if type(other) is not P:\n            return NotImplemented\n        return self.x == other.x\n",
            "        return hasattr(other, 'x') and self.x == other.x\n",
        ):
            green = scan(
                "class P:\n    def __eq__(self, other):\n"
                + guard
                + "    def __hash__(self):\n        return hash(self.x)\n"
            )
            self.assertEqual(green["verdict"], "clean", guard)

    def test_ordering_without_eq_and_total_ordering(self):
        red = scan(
            "class P:\n"
            "    def __lt__(self, other):\n"
            "        return self.x < other.x\n"
        )
        self.assertEqual(kinds(red), ["ordering_without_eq"])
        green = scan(
            "from functools import total_ordering\n"
            "@total_ordering\n"
            "class P:\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and self.x == other.x\n"
            "    def __lt__(self, other):\n"
            "        return self.x < other.x\n"
            "    def __hash__(self):\n"
            "        return hash(self.x)\n"
        )
        self.assertEqual(green["verdict"], "clean")
        self.assertEqual(green["counts"]["total_ordering"], 1)
        # total_ordering without eq still disagrees with identity ==
        still_red = scan(
            "from functools import total_ordering\n"
            "@total_ordering\n"
            "class P:\n"
            "    def __lt__(self, other):\n"
            "        return self.x < other.x\n"
        )
        self.assertEqual(kinds(still_red), ["ordering_without_eq"])

    def test_dataclass_namedtuple_enum_generated_counted(self):
        result = scan(
            "from dataclasses import dataclass\n"
            "from typing import NamedTuple\n"
            "from enum import Enum\n"
            "@dataclass(frozen=True)\n"
            "class A:\n    x: int\n"
            "class B(NamedTuple):\n    x: int\n"
            "class C(Enum):\n    X = 1\n"
        )
        self.assertEqual(result["verdict"], "clean")
        self.assertEqual(result["counts"]["dataclass_generated"], 1)
        self.assertEqual(result["counts"]["namedtuple_generated"], 1)
        self.assertEqual(result["counts"]["enum_generated"], 1)
        self.assertEqual(result["denominator"], 3)

    def test_alias_dunder_counted(self):
        result = scan(
            "def _eq(self, other):\n    return self.x == other.x\n"
            "class P:\n"
            "    __eq__ = _eq\n"
            "    def __hash__(self):\n"
            "        return hash(self.x)\n"
        )
        self.assertEqual(result["verdict"], "clean")
        self.assertEqual(result["counts"]["alias_dunder"], 1)

    def test_nested_class_qualname(self):
        red = scan(
            "class Outer:\n"
            "    class Inner:\n"
            "        def __eq__(self, other):\n"
            "            return isinstance(other, Outer.Inner) and self.x == other.x\n"
        )
        self.assertEqual(kinds(red), ["eq_without_hash"])
        self.assertEqual(red["sites"][0]["qualname"], "Outer.Inner")

    def test_test_exemption_opt_in(self):
        src = (
            "class P:\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and self.x == other.x\n"
        )
        exempt = scan(src, path="tests/test_x.py")
        self.assertEqual(exempt["counts"]["test_files_exempt"], 1)
        self.assertEqual(exempt["verdict"], "unknown")
        included = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(kinds(included), ["eq_without_hash"])

    def test_identity_stable_across_line_moves(self):
        src = (
            "class P:\n"
            "    def __eq__(self, other):\n"
            "        return isinstance(other, P) and self.x == other.x\n"
        )
        first = scan(src)["sites"][0]["id"]
        moved = scan("\n\n\n" + src)["sites"][0]["id"]
        self.assertEqual(first, moved)

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_eq_hash_contract("nope")["verdict"], "bad_input")
        self.assertEqual(
            scan_eq_hash_contract({"a.py": 3})["verdict"], "bad_input"
        )
        self.assertEqual(
            scan(PAIR, exclusions="x")["verdict"], "bad_input"
        )
        self.assertEqual(scan_eq_hash_contract({})["verdict"], "no_sources")
        self.assertEqual(scan("class P:\n    pass\n")["verdict"], "no_eq_hash_sites")
        self.assertEqual(scan("def broken(:\n")["verdict"], "unknown")

    def test_exclusions_counted_unused_named(self):
        result = scan_eq_hash_contract(
            {"nomorals/x.py": PAIR, "nomorals/y.py": PAIR},
            exclusions=["nomorals/y.py", "nomorals/z*.py"],
        )
        self.assertEqual(result["counts"]["excluded_files"], 1)
        self.assertEqual(result["unused_exclusions"], ["nomorals/z*.py"])
        all_excluded = scan(PAIR, exclusions=["nomorals/*.py"])
        self.assertEqual(all_excluded["verdict"], "unknown")

    def test_ratchet_falling_total_regression(self):
        two = scan_eq_hash_contract(
            {
                "nomorals/a.py": "class A:\n    def __eq__(self, o):\n        return isinstance(o, A) and self.x == o.x\n",
                "nomorals/b.py": "class B:\n    def __eq__(self, o):\n        return isinstance(o, B) and self.x == o.x\n",
            }
        )
        baseline = make_baseline(two, recorded_at=1000.0)
        # one fixed, one new: total falls, still a regression
        after = scan_eq_hash_contract(
            {
                "nomorals/a.py": PAIR.replace("P", "A"),
                "nomorals/c.py": "class C:\n    def __eq__(self, o):\n        return isinstance(o, C) and self.x == o.x\n",
            }
        )
        result = check_ratchet(after, baseline, now_s=2000.0)
        self.assertEqual(result["verdict"], "regression")
        self.assertEqual(len(result["new_sites"]), 1)
        same = check_ratchet(two, baseline, now_s=2000.0)
        self.assertEqual(same["verdict"], "pass")

    def test_ratchet_stale_future_unknown(self):
        result_scan = scan(PAIR)
        stale = make_baseline(result_scan, recorded_at=0.0)
        self.assertEqual(
            check_ratchet(result_scan, stale, now_s=10**9)["verdict"],
            "stale_baseline",
        )
        future = make_baseline(result_scan, recorded_at=5000.0)
        self.assertEqual(
            check_ratchet(result_scan, future, now_s=2000.0)["verdict"],
            "stale_baseline",
        )
        unknown = scan("def broken(:\n")
        self.assertEqual(
            check_ratchet(unknown, stale, now_s=2000.0)["verdict"], "unknown"
        )
        self.assertEqual(
            check_ratchet(result_scan, {"sites": "x"}, now_s=1.0)["verdict"],
            "bad_input",
        )

    def test_baseline_transition_tighten_only(self):
        old = {"sites": ["a", "b"], "exclusions": []}
        self.assertEqual(
            validate_baseline_transition(old, {"sites": ["a"], "exclusions": []})[
                "verdict"
            ],
            "pass",
        )
        blessed = validate_baseline_transition(
            old, {"sites": ["a", "b", "c"], "exclusions": []}
        )
        self.assertEqual(blessed["verdict"], "regression")
        widened = validate_baseline_transition(
            old, {"sites": ["a"], "exclusions": ["x*.py"]}
        )
        self.assertEqual(widened["verdict"], "regression")
        self.assertEqual(
            validate_baseline_transition(old, "nope")["verdict"], "bad_input"
        )

    def test_multiple_kinds_one_class(self):
        red = scan(
            "class P:\n"
            "    def __init__(self):\n"
            "        self.items = {}\n"
            "    def __hash__(self):\n"
            "        return hash(tuple(self.items))\n"
            "    def __lt__(self, other):\n"
            "        return self.x < other.x\n"
        )
        self.assertEqual(
            sorted(kinds(red)),
            ["hash_without_eq", "mutable_hash_field", "ordering_without_eq"],
        )


if __name__ == "__main__":
    unittest.main()
