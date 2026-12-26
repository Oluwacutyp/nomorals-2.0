"""Mutation oracle generator: mutants must be real, bounded, honest."""
import ast
import unittest

from nomorals.agents.mutation_oracle import OPERATORS, generate_mutants

SRC = '''
def gate(age, member):
    if age >= 18 and member:
        return True
    return False

def total(a, b):
    return a + b * 2
'''


class TestGenerateMutants(unittest.TestCase):
    def test_mutants_cover_operators_and_reparse(self):
        out = generate_mutants(SRC)
        self.assertTrue(out["ok"], out)
        ops = {m["operator"] for m in out["mutants"]}
        self.assertTrue(
            {"comparison_flip", "bool_op_swap", "bool_const_flip",
             "int_const_nudge", "return_drop", "arith_swap"} <= ops, ops)
        for m in out["mutants"]:
            ast.parse(m["source"])  # every mutant is valid Python
            self.assertNotEqual(m["source"].strip(), SRC.strip())
            self.assertEqual(len(m["id"]), 16)

    def test_deterministic_ids(self):
        a = generate_mutants(SRC)["mutants"]
        b = generate_mutants(SRC)["mutants"]
        self.assertEqual([m["id"] for m in a], [m["id"] for m in b])

    def test_comparison_flip_changes_boundary(self):
        out = generate_mutants("def f(x):\n    return x >= 18\n",
                               operators=("comparison_flip",))
        self.assertEqual(len(out["mutants"]), 1)
        ns = {}
        exec(out["mutants"][0]["source"], ns)  # noqa: S102 - own mutant
        self.assertFalse(ns["f"](18))  # >= flipped to < : boundary now fails

    def test_limit_truncation_is_named(self):
        out = generate_mutants(SRC, limit=2)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["mutants"]), 2)
        self.assertTrue(out["truncated"])
        self.assertGreater(out["total_found"], 2)

    def test_garbage_refuses_by_name(self):
        for kwargs in ({"limit": 0}, {"limit": True}, {"limit": "3"},
                       {"operators": ("nope",)}, {"operators": ()}):
            out = generate_mutants(SRC, **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error"], "bad_input")
            self.assertEqual(out["mutants"], [])
        self.assertFalse(generate_mutants("")["ok"])
        self.assertFalse(generate_mutants(None)["ok"])

    def test_unparseable_is_named_not_empty_success(self):
        out = generate_mutants("def broken(:\n")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "unparseable_source")

    def test_return_none_not_mutated(self):
        out = generate_mutants("def f():\n    return None\n",
                               operators=("return_drop",))
        self.assertTrue(out["ok"])
        self.assertEqual(out["mutants"], [])
        self.assertEqual(out["total_found"], 0)

    def test_operators_catalogue(self):
        self.assertEqual(len(OPERATORS), 6)


if __name__ == "__main__":
    unittest.main()
