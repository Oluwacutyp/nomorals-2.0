"""places_query composition: fixture provider only, no network."""

import os
import unittest
from unittest import mock

from nomorals.tools.places import format_places_query, places_query


class FakeProvider:
    name = "nominatim"

    def __init__(self, rows=(), fail=None):
        self.rows = list(rows)
        self.fail = fail
        self.calls = []

    def search(self, text, *, limit=8):
        self.calls.append((text, limit))
        if self.fail:
            raise RuntimeError(self.fail)
        return tuple(self.rows[:limit])


def row(name, lat=6.45, lon=3.47, kind="poi"):
    return {"name": name, "lat": lat, "lon": lon, "kind": kind}


class PlacesQueryTests(unittest.TestCase):
    def test_status_touches_no_provider(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("status")
        self.assertTrue(out["ok"])
        self.assertFalse(out["federation_permitted"])
        self.assertIn("hotel", out["categories"])

    def test_food_search_composes_term_and_near(self):
        fake = FakeProvider([row("Mama Put"), row("Suya Spot")])
        out = places_query("food", near="Lekki", provider=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(fake.calls[0][0], "restaurant in Lekki")
        self.assertEqual([r["name"] for r in out["rows"]],
                         ["Mama Put", "Suya Spot"])
        self.assertEqual(out["rung"], "nominatim")
        for r in out["rows"]:
            self.assertIsNone(r["rating"])
            self.assertIsNone(r["price"])
            self.assertIsNone(r["availability"])

    def test_hotel_alias_and_query_text(self):
        fake = FakeProvider([row("Eko Hotel")])
        out = places_query("search", category="hotels",
                           query="Eko", near="Lagos",
                           provider=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["category"], "hotel")
        self.assertEqual(fake.calls[0][0], "Eko hotel in Lagos")

    def test_garbage_refuses_before_provider(self):
        fake = FakeProvider([row("X")])
        for kwargs in ({"limit": True}, {"limit": 0},
                       {"limit": "5"}, {"offset": -1},
                       {"offset": 1.5}, {"query": 3},
                       {"bogus": 1}):
            out = places_query("food", near="Lekki",
                               provider=fake, **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input")
        self.assertEqual(fake.calls, [])

    def test_unknown_action_and_category_refuse(self):
        fake = FakeProvider()
        self.assertFalse(places_query(
            "dance", provider=fake)["ok"])
        out = places_query("search", category="spaceship",
                           near="Lagos", provider=fake)
        self.assertFalse(out["ok"])
        self.assertEqual(fake.calls, [])

    def test_no_silent_default_city(self):
        fake = FakeProvider([row("X")])
        out = places_query("hotel", provider=fake)
        self.assertFalse(out["ok"])
        self.assertIn("no silent default city", out["error"])
        self.assertEqual(fake.calls, [])

    def test_booking_refuses_spend_gate(self):
        for action in ("book", "reserve", "order", "checkout"):
            out = places_query(action, near="Lagos")
            self.assertFalse(out["ok"])
            self.assertEqual(out["error_kind"], "spend_gate")

    def test_policy_off_is_not_configured_not_fake(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("food", near="Lekki")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_configured")

    def test_provider_failure_named(self):
        fake = FakeProvider(fail="502 at capacity")
        out = places_query("food", near="Lekki", provider=fake)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"],
                         "provider_unavailable")
        self.assertIn("502", out["error"])

    def test_empty_answer_stays_empty(self):
        out = places_query("grocery", near="Nowhere",
                           provider=FakeProvider([]))
        self.assertTrue(out["ok"])
        self.assertEqual(out["rows"], [])
        self.assertIn("nothing invented",
                      format_places_query(out))

    def test_bad_rows_dropped_and_counted(self):
        fake = FakeProvider([
            row("Good"), {"name": "", "lat": 1, "lon": 2},
            {"name": "Offworld", "lat": 999, "lon": 0},
            {"name": "BoolCoord", "lat": True, "lon": 0}])
        out = places_query("place", query="x", provider=fake)
        self.assertEqual([r["name"] for r in out["rows"]],
                         ["Good"])
        self.assertEqual(out["dropped"], 3)

    def test_paging_no_repeat_skip(self):
        fake = FakeProvider([row(f"P{i}") for i in range(7)])
        first = places_query("food", near="L", limit=3,
                             provider=fake)
        second = places_query("food", near="L", limit=3,
                              offset=3, provider=fake)
        names = [r["name"] for r in
                 first["rows"] + second["rows"]]
        self.assertEqual(names, [f"P{i}" for i in range(6)])
        self.assertTrue(first["has_more"])

    def test_format_names_unknowns(self):
        fake = FakeProvider([row("Mama Put")])
        text = format_places_query(
            places_query("food", near="Lekki", provider=fake))
        self.assertIn("Mama Put", text)
        self.assertIn("unknown", text)


if __name__ == "__main__":
    unittest.main()
