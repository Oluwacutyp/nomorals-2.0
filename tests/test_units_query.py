"""Wave-97 units parity: units_query table/units/dimensions
paging, status, honest errors. Pure local — no network."""
import unittest

from nomorals.tools.units import (convert_units, format_units_query,
                                  units_query)


class UnitsQueryTests(unittest.TestCase):
    def test_convert_provenance_and_new_dimensions(self):
        out = units_query("convert", value=5, from_unit="km",
                          to_unit="mi")
        self.assertTrue(out["ok"])
        self.assertAlmostEqual(out["converted"], 3.10685596, 5)
        self.assertEqual(out["dimension"], "length")
        self.assertIn("computed locally", out["source"])
        self.assertAlmostEqual(
            units_query(value=1, from_unit="atm",
                        to_unit="kpa")["converted"], 101.325)
        self.assertAlmostEqual(
            units_query(value=1, from_unit="kwh",
                        to_unit="mj" if False else "kj"
                        )["converted"], 3600.0)
        self.assertAlmostEqual(convert_units(100, "c", "f"), 212.0)

    def test_table_paging_never_repeats(self):
        pages = [units_query("table", value=1, from_unit="km",
                             limit=5, offset=o)
                 for o in (0, 5, 10, 15)]
        names = [r["unit"] for p in pages for r in p["rows"]]
        self.assertEqual(len(names), pages[0]["total"])
        self.assertEqual(len(set(names)), len(names))
        self.assertIn("higher offset",
                      format_units_query(pages[0]))
        row = next(r for p in pages for r in p["rows"]
                   if r["unit"] == "m")
        self.assertEqual(row["converted"], 1000.0)

    def test_units_and_dimensions_paging(self):
        out = units_query("units", dimension="pressure",
                          limit=2, offset=3)
        self.assertEqual(out["count"], 2)
        self.assertTrue(out["has_more"])
        out = units_query("dimensions", limit=100)
        dims = {r["dimension"] for r in out["dimensions"]}
        self.assertTrue({"length", "temperature", "pressure",
                         "energy", "power", "angle",
                         "frequency"} <= dims)
        self.assertIn("Dimensions:", out["text"])

    def test_status_no_network_shape(self):
        out = units_query("status")
        self.assertTrue(out["ok"])
        self.assertGreater(out["unit_count"], 80)
        self.assertIn("convert", out["actions"])

    def test_bad_input_honest(self):
        for kwargs in ({"action": "bogus"},
                       {"action": "convert", "value": True},
                       {"action": "convert", "value": "x"},
                       {"action": "convert", "value": float("inf")},
                       {"action": "convert", "from_unit": "zzz"},
                       {"action": "convert", "from_unit": "km",
                        "to_unit": "kg"},
                       {"action": "convert", "from_unit": "c",
                        "to_unit": "km"},
                       {"action": "units", "dimension": "zzz"},
                       {"action": "table", "limit": True},
                       {"action": "table", "offset": -1}):
            out = units_query(**kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input", kwargs)

    def test_temperature_table_affine(self):
        out = units_query("table", value=0, from_unit="c",
                          limit=100)
        rows = {r["unit"]: r["converted"] for r in out["rows"]}
        self.assertEqual(rows["f"], 32.0)
        self.assertEqual(rows["k"], 273.15)
        self.assertEqual(out["dimension"], "temperature")

    def test_legacy_import_path(self):
        from nomorals.api.devon_endpoints import (
            convert_units as legacy)
        self.assertAlmostEqual(legacy(1, "kg", "lb"),
                               2.20462262, 5)
