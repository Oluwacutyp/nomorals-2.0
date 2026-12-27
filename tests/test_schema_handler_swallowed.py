"""Swallowed-15 regression: registered handlers declare flat params.

The 15 tools below advertised flat schema parameters while their
registered handler absorbed them in **kwargs and forwarded a dict,
so the schema-handler census counted every flat parameter as
swallowed_unconsumed (188 params, ceiling 0). Handlers now declare
each schema parameter explicitly; this test pins handler signature
== schema for those tools, with no **kwargs to hide behind.
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    "accounts", "commitments", "datasci", "decisions", "focus",
    "iddocs", "life", "people", "planning", "profile",
    "ta_evidence", "ta_lessons", "ta_meta", "ta_risk", "trading",
}
MODULES = [
    "accounts", "commitments_standalone", "datasci",
    "decisions_standalone", "focus_standalone",
    "identity_standalone", "life_standalone", "people_standalone",
    "planning_standalone", "profile_standalone", "ta", "trading",
]


def _registered():
    found = {}
    for mod in MODULES:
        path = ROOT / "nomorals" / "tools" / f"{mod}.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Call) and dec.args
                        and isinstance(dec.args[0], ast.Constant)
                        and dec.args[0].value in TARGETS):
                    continue
                schema = []
                for kw in dec.keywords:
                    if kw.arg == "parameters":
                        schema = [k.value for k in kw.value.keys]
                handler = [a.arg for a in node.args.args]
                handler += [a.arg for a in node.args.kwonlyargs]
                found[dec.args[0].value] = (
                    schema, handler, node.args.kwarg is not None)
    return found


class SwallowedHandlersTest(unittest.TestCase):
    def test_all_fifteen_found(self):
        self.assertEqual(set(_registered()), TARGETS)

    def test_handler_signature_matches_schema_no_kwargs(self):
        for name, (schema, handler, has_kwargs) in _registered().items():
            with self.subTest(tool=name):
                self.assertFalse(has_kwargs, f"{name} still hides in **kwargs")
                self.assertEqual(handler, schema)

    def test_ceiling_tightened_downward_only(self):
        from tests.registry_census import SCHEMA_HANDLER_CEILING
        self.assertEqual(SCHEMA_HANDLER_CEILING["swallowed_unconsumed"], 0)
        self.assertEqual(SCHEMA_HANDLER_CEILING["required_mismatch"], 3)


if __name__ == "__main__":
    unittest.main()
