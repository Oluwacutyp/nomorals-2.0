"""Residual ceiling guard (2026-12-27): categories at ceiling.

Measured exact tree main d054da28, 1221 tools: rejected 3,
undeclared_accepted 40, undeclared_consumed 20->12, swallowed 0,
required_mismatch 3, unknown 37->25 (8 opaque-exempted
unknown-argument-rejection handlers, censused not silent).
"""
import unittest

from nomorals.tools.registry import ToolRegistry
from nomorals.tools.schema_handler_guard import schema_handler_census
from tests.registry_census import SCHEMA_HANDLER_CEILING


class ResidualCeilingTests(unittest.TestCase):
    def test_categories_within_ceiling(self):
        reg = ToolRegistry()
        reg.register_builtins()
        census = schema_handler_census(reg._tools.values())
        for category, ceiling in SCHEMA_HANDLER_CEILING.items():
            if category == "unknown":
                measured = census["status"]["unknown"]
            else:
                measured = census["category_tools"][category]
            self.assertLessEqual(
                measured, ceiling,
                f"{category}: {measured} > ceiling {ceiling}")
        self.assertEqual(
            sorted(census["opaque_exempted"]),
            ["finance_digest", "finance_status", "health",
             "personal_calendar", "personal_finance",
             "personal_health", "places", "weather"])


if __name__ == "__main__":
    unittest.main()
