"""Ocean/food organ tests: injected rungs, local ephemeris, scaling."""

import unittest
from datetime import datetime, timezone
from fractions import Fraction

from nomorals.tools.ocean_food import (
    ocean_food, parse_ask, scale_measure)

NOW = datetime(2026, 12, 26, 5, 0, tzinfo=timezone.utc).timestamp()

MARINE = {
    "latitude": 6.458, "longitude": 3.458,
    "current": {"time": "2026-12-26T05:00", "wave_height": 1.2,
                "wave_direction": 200, "wave_period": 8.0,
                "wind_wave_height": 0.5,
                "wind_wave_direction": 190,
                "wind_wave_period": 4.0,
                "swell_wave_height": 1.0,
                "swell_wave_direction": 210,
                "swell_wave_period": 10.0,
                "sea_surface_temperature": 28.4},
    "hourly": {"time": ["2026-12-26T05:00", "2026-12-26T06:00"],
               "wave_height": [1.2, 1.9],
               "swell_wave_height": [1.0, 1.1]},
}
PREDICTIONS = {"predictions": [
    {"t": "2026-12-26 02:29", "v": "-0.519", "type": "L"},
    {"t": "2026-12-26 09:50", "v": "1.568", "type": "H"},
    {"t": "2026-12-26 14:21", "v": "0.861", "type": "L"},
]}
WATER = {"metadata": {"id": "9414290", "name": "San Francisco"},
         "data": [{"t": "2026-12-26 05:00", "v": "0.267"}]}
MEAL = {"idMeal": "52795", "strMeal": "Chicken Handi",
        "strCategory": "Chicken", "strArea": "India",
        "strMealThumb": "https://example.invalid/x.jpg",
        "strSource": "https://example.invalid",
        "strYoutube": "", "strTags": "Curry",
        "strInstructions": "Cook it.",
        "strIngredient1": "Chicken", "strMeasure1": "1 1/2 kg",
        "strIngredient2": "Onion", "strMeasure2": "2",
        "strIngredient3": "Salt", "strMeasure3": "to taste",
        "strIngredient4": "Oil", "strMeasure4": "½ cup"}
MEAL2 = dict(MEAL, idMeal="52796", strMeal="Chicken Two",
             strIngredient1="Chicken", strMeasure1="500 g",
             strIngredient2="Onion", strMeasure2="1",
             strIngredient3="", strMeasure3="",
             strIngredient4="", strMeasure4="")
OFF = {"hits": [{"product_name": "Jollof Rice",
                     "code": "5070000423005", "brands": "X",
                     "quantity": "400g",
                     "nutriscore_grade": "c", "nova_group": 3,
                     "allergens_tags": ["en:gluten"],
                     "nutriments": {"energy-kcal_100g": 350,
                                    "proteins_100g": 7.5,
                                    "salt_100g": 1.2}}]}


def fetch(url):
    if "marine-api" in url:
        return MARINE
    if "product=predictions" in url:
        return PREDICTIONS
    if "product=water_level" in url:
        return WATER
    if "lookup.php" in url:
        return {"meals": [MEAL2 if "52796" in url else MEAL]}
    if "filter.php" in url:
        return {"meals": [MEAL]}
    if "search.php" in url:
        return {"meals": [MEAL]}
    if "openfoodfacts" in url:
        if "/product/" in url:
            return {"product": OFF["hits"][0]}
        return OFF
    raise AssertionError(url)


def call(*args, **kwargs):
    kwargs.setdefault("_fetch", fetch)
    kwargs.setdefault("_now", lambda: NOW)
    return ocean_food(*args, **kwargs)


class OceanFoodTests(unittest.TestCase):
    def test_status_no_network(self):
        out = ocean_food("status", _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIn("ocean", out["actions"])

    def test_ocean_current_and_peak(self):
        out = call("ocean", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        self.assertEqual(out["current"]["wave_height_m"], 1.2)
        self.assertEqual(out["next_24h_peak_wave"]
                         ["wave_height_m"], 1.9)
        self.assertIn("Open-Meteo", out["provenance"]["source"])

    def test_ocean_bad_point_refused(self):
        out = call("ocean", latitude=999, longitude=3.39)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")

    def test_tides_predictions_next_and_observed(self):
        out = call("tides", station="9414290", days=2)
        self.assertTrue(out["ok"])
        self.assertEqual(out["next_high"]["height_m"], 1.568)
        self.assertEqual(out["next_low"]["time_utc"],
                         "2026-12-26 14:21")
        self.assertEqual(out["latest_observed"]["station_name"],
                         "San Francisco")

    def test_tides_station_validated(self):
        out = call("tides", station="lagos")
        self.assertFalse(out["ok"])

    def test_ephemeris_depth(self):
        out = call("ephemeris", latitude=6.45, longitude=3.39,
                   on="2026-12-26")
        self.assertTrue(out["ok"])
        self.assertIsNotNone(out["sunrise_utc"])
        self.assertGreater(out["day_length_seconds"], 40000)
        self.assertLess(out["day_length_seconds"], 46000)
        self.assertIn("civil_begin_utc", out["twilight"])
        self.assertTrue(0 <= out["moon"]["illumination"] <= 1)
        self.assertIn("next_full_moon_utc", out["moon"])
        self.assertTrue(0 <= out["solar_position"]
                        ["azimuth_deg"] < 360)

    def test_ephemeris_polar_named(self):
        out = call("ephemeris", latitude=89.0, longitude=0.0,
                   on="2026-12-26")
        self.assertTrue(out["ok"])
        self.assertIsNone(out["sunrise_utc"])
        self.assertIn("polar", out["polar_note"])

    def test_recipe_search_full(self):
        out = call("recipe", query="chicken")
        self.assertTrue(out["ok"])
        self.assertEqual(out["recipes"][0]["name"], "Chicken Handi")
        self.assertEqual(len(out["recipes"][0]["ingredients"]), 4)

    def test_recipe_ingredient_and_lookup(self):
        out = call("recipe", ingredient="chicken breast")
        self.assertEqual(out["mode"], "ingredient")
        out = call("recipe", meal_id="52795")
        self.assertEqual(out["mode"], "lookup")

    def test_nutrition_search_and_barcode(self):
        out = call("nutrition", query="jollof")
        self.assertEqual(out["products"][0]["per_100g"]
                         ["energy-kcal"], 350)
        out = call("nutrition", barcode="5070000423005")
        self.assertEqual(out["mode"], "barcode")

    def test_scale_measure_fractions(self):
        self.assertEqual(scale_measure("1 1/2 kg", Fraction(2))
                         ["scaled"], "3 kg")
        self.assertEqual(scale_measure("½ cup", Fraction(3))
                         ["scaled"], "1 1/2 cup")
        self.assertFalse(scale_measure("to taste", Fraction(2))
                         ["parseable"])

    def test_meal_plan_scales_and_aggregates(self):
        out = call("meal_plan", meal_ids="52795,52796", factor=2)
        self.assertTrue(out["ok"])
        shopping = {(r["ingredient"], r["unit"]): r["quantity"]
                    for r in out["shopping_list"]}
        self.assertEqual(shopping[("chicken", "kg")], "3")
        self.assertEqual(shopping[("chicken", "g")], "1000")
        self.assertEqual(shopping[("onion", "")], "6")
        self.assertEqual(len(out["unparseable_measures"]), 1)
        self.assertEqual(out["unparseable_measures"][0]["measure"],
                         "to taste")

    def test_meal_plan_caps_refused_not_clamped(self):
        out = call("meal_plan",
                   meal_ids=",".join(str(i) for i in range(9)))
        self.assertFalse(out["ok"])
        out = call("meal_plan", query="chicken", factor=99)
        self.assertFalse(out["ok"])

    def test_coastal_brief_composes_and_names(self):
        out = call("coastal_brief", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        self.assertEqual(out["ocean"]["current"]["wave_height_m"],
                         1.2)
        self.assertIsNone(out["tides"])
        self.assertIn("station-scoped", out["tides_note"])

    def test_ask_plain_words(self):
        self.assertEqual(parse_ask("waves at 6.45, 3.39")["action"],
                         "ocean")
        self.assertEqual(parse_ask("tides at station 9414290")
                         ["station"], "9414290")
        self.assertEqual(parse_ask("recipe for chicken curry")
                         ["query"], "chicken curry")
        self.assertEqual(parse_ask("recipes with chicken breast")
                         ["ingredient"], "chicken_breast")
        self.assertEqual(parse_ask("nutrition for jollof")["action"],
                         "nutrition")
        out = call("ask", text="waves at 6.45, 3.39")
        self.assertTrue(out["ok"])

    def test_rung_failure_named(self):
        def boom(url):
            raise ConnectionError("down")
        out = ocean_food("ocean", latitude=6.45, longitude=3.39,
                         _fetch=boom, _now=lambda: NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")


if __name__ == "__main__":
    unittest.main()
