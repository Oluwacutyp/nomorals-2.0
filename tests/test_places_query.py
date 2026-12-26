"""places_query composition + places brain door: fixture
provider only, no network."""

import os
import unittest
from unittest import mock

from nomorals.tools.places import (MAX_WINDOW, format_places_query,
                                   places_query, register)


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


class PlacesRegressionTests(unittest.TestCase):
    """Breaker comment 8099505687: paging past the fetch cap,
    unbounded provider materialization, formatter KeyError,
    unwired door."""

    def test_paging_past_window_refuses_not_lies(self):
        fake = FakeProvider([row(f"P{i}") for i in range(200)])
        for offset, limit in ((60, 10), (45, 10), (50, 1),
                              (0, 51), (10 ** 9, 10)):
            out = places_query("food", near="L", limit=limit,
                               offset=offset, provider=fake)
            self.assertFalse(out["ok"], (offset, limit))
            self.assertEqual(out["error_kind"], "bad_input")
        self.assertEqual(fake.calls, [])
        out = places_query("food", near="L", limit=10,
                           offset=60, provider=fake)
        self.assertIn("window", out["error"])

    def test_paging_inside_window_exact_to_edge(self):
        fake = FakeProvider([row(f"P{i}") for i in range(200)])
        out = places_query("food", near="L", limit=10,
                           offset=40, provider=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual([r["name"] for r in out["rows"]],
                         [f"P{i}" for i in range(40, 50)])
        self.assertTrue(out["has_more"])
        self.assertEqual(fake.calls[-1][1], MAX_WINDOW + 1)
        edge = places_query("food", near="L", limit=1,
                            offset=MAX_WINDOW - 1, provider=fake)
        self.assertEqual([r["name"] for r in edge["rows"]],
                         [f"P{MAX_WINDOW - 1}"])
        self.assertTrue(edge["has_more"])

    def test_provider_materialization_bounded(self):
        pulled = []

        class Gen:
            name = "gen"

            def search(self, text, *, limit=8):
                for i in range(100000):
                    pulled.append(i)
                    yield row(f"P{i}")

        out = places_query("food", near="L", limit=5,
                           provider=Gen())
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count"], 5)
        self.assertLessEqual(len(pulled), 6)
        self.assertLessEqual(out["total"], 6)

    def test_overlong_inputs_refuse_before_provider(self):
        fake = FakeProvider([row("X")])
        for kwargs in ({"query": "q" * 100000},
                       {"near": "n" * 100000},
                       {"category": "c" * 100000}):
            out = places_query("search", provider=fake, **kwargs)
            self.assertFalse(out["ok"], list(kwargs))
            self.assertEqual(out["error_kind"], "bad_input")
            self.assertLess(len(out["error"]), 300)
        self.assertEqual(fake.calls, [])

    def test_row_text_capped_and_echo_bounded(self):
        fake = FakeProvider([row("N" * 100000,
                                 kind="k" * 100000)])
        out = places_query("food", near="L", provider=fake)
        self.assertLessEqual(len(out["rows"][0]["name"]), 201)
        self.assertLessEqual(len(out["rows"][0]["kind"]), 65)
        bad = places_query("x" * 100000, provider=fake)
        self.assertLess(len(bad["error"]), 400)
        self.assertLess(len(bad["action"]), 100)

    def test_formatter_never_raises_on_malformed(self):
        for result in (
                {"ok": True, "rows": [{"name": "X"}]},
                {"ok": True, "rows": "nope"},
                {"ok": True, "rows": [None, 3, {"name": 4}]},
                {"ok": True, "rows": [
                    {"name": "A", "lat": "x", "lon": 2},
                    {"name": "B", "lat": float("nan"),
                     "lon": 2},
                    {"name": "C", "lat": True, "lon": 2}]},
                {"ok": True, "rows": [
                    {"name": "Good", "lat": 6.4, "lon": 3.4}],
                 "has_more": True, "offset": "x",
                 "count": None},
                {"ok": False, "error": 42},
                None, "junk", 7):
            text = format_places_query(result)
            self.assertIsInstance(text, str)
            self.assertTrue(text)
        text = format_places_query(
            {"ok": True, "category": "food", "near": "Lekki",
             "rows": [{"name": "Good", "lat": 6.4, "lon": 3.4},
                      {"name": "Bad"}]})
        self.assertIn("Good", text)
        self.assertIn("skipped", text)

    def test_alias_action_and_spend_gate_order(self):
        fake = FakeProvider([row("Mama Put")])
        out = places_query("restaurant", near="Lekki",
                           provider=fake)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "food")
        out = places_query("book", near="Lagos", bogus=1)
        self.assertEqual(out["error_kind"], "spend_gate")

    def test_status_ignores_paging_garbage(self):
        out = places_query("status", limit=0, offset=-1)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["max_window"], MAX_WINDOW)

    def test_registered_door_policy_gated_no_provider(self):
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                def deco(fn):
                    captured[name] = (kwargs, fn)
                    return fn
                return deco

        register(FakeRegistry())
        self.assertIn("places", captured)
        kwargs, fn = captured["places"]
        self.assertFalse(kwargs["needs_brain"])
        self.assertIn("graph", kwargs["metadata"])
        import inspect
        self.assertNotIn("provider",
                         inspect.signature(fn).parameters)
        with mock.patch.dict(os.environ, {}, clear=True):
            out = fn("food", near="Lekki")
            status = fn("status")
        self.assertEqual(out["error_kind"], "not_configured")
        self.assertIn("places:", out["text"])
        self.assertTrue(status["ok"])


if __name__ == "__main__":
    unittest.main()
