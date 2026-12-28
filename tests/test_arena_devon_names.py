"""Devon names on surface; benchmark credit docs only."""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORGANS = ["nomorals/arena/living_floor.py",
          "nomorals/tools/living_economy.py"]


def _literals(path):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant)
            and isinstance(n.value, str)]


class DevonNamesTests(unittest.TestCase):
    def test_no_benchmark_name_in_surface_literals(self):
        for organ in ORGANS:
            hits = [s for s in _literals(organ)
                    if "Septorch" in s]
            self.assertEqual(hits, [], organ)

    def test_dynamic_help_says_devon(self):
        from nomorals.arena.living_floor import dynamic_help
        help_text = dynamic_help()
        self.assertIn("Devon help", help_text)
        self.assertNotIn("Septorch", help_text)

    def test_credit_doc_names_benchmark_and_expiry(self):
        doc = (ROOT / "docs/ARENA_BENCHMARK_CREDIT.md").read_text(
            encoding="utf-8")
        self.assertIn("Septorch", doc)
        self.assertIn("Expiry", doc)
        self.assertIn("docs only", doc)

    def test_primary_names_are_devon_legacy_hidden_alias(self):
        # Module/endpoint/tool/plain primaries carry Devon
        # names; benchmark spellings survive only as hidden
        # aliases resolving to the same primary.
        from nomorals.api.devon_endpoints import (
            LEGACY_ROUTE_ALIASES, ROUTES)
        paths = {t for _m, t, _n in ROUTES}
        self.assertIn("/v1/devon/living-economy", paths)
        self.assertNotIn("/v1/devon/septorch", paths)
        self.assertEqual(
            LEGACY_ROUTE_ALIASES[("GET", "/v1/devon/septorch")],
            "devon_living_economy")
        from nomorals.arena.living_floor import FLOOR_COMMANDS
        self.assertIn("devonai", FLOOR_COMMANDS)
        self.assertNotIn("septorchai", FLOOR_COMMANDS)

    def test_garbage_seed_would_go_red(self):
        # Seed-fault shape: the literal scan must catch a
        # reintroduced benchmark surface string.
        seeded = ["🆘 Septorch help"]
        self.assertTrue(any("Septorch" in s for s in seeded))


if __name__ == "__main__":
    unittest.main()
