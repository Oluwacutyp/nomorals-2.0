"""Wave-95 prayer parity: prayer_query calendar paging/status/
honest errors. Local computation only — no network."""
import unittest
from datetime import date

from nomorals.tools.prayer import (PRAYER_QUERY_METHODS,
                                   format_prayer_query, prayer_query)

LAGOS = {"lat": 6.5244, "lon": 3.3792, "tz": "Africa/Lagos"}


class PrayerQueryTests(unittest.TestCase):
    def test_calendar_paging_never_repeats(self):
        pages = [prayer_query("calendar", on="2026-12-25", days=10,
                              limit=4, offset=o, **LAGOS)
                 for o in (0, 4, 8)]
        dates = [r["date"] for p in pages for r in p["days"]]
        self.assertEqual(len(dates), 10)
        self.assertEqual(len(set(dates)), 10)
        self.assertEqual(dates[0], "2026-12-25")
        self.assertEqual((pages[0]["count"], pages[0]["total"],
                          pages[0]["has_more"]), (4, 10, True))
        self.assertFalse(pages[2]["has_more"])
        self.assertIn("higher offset", format_prayer_query(pages[0]))
        self.assertIn("computed locally", pages[0]["source"])

    def test_today_shape_next_hijri_qibla(self):
        out = prayer_query("today", **LAGOS,
                           today_fn=lambda tz: date(2026, 12, 25))
        self.assertTrue(out["ok"])
        self.assertEqual(set(out["times"]),
                         {"fajr", "sunrise", "dhuhr", "asr",
                          "maghrib", "isha"})
        self.assertIn("label", out["hijri"])
        self.assertIn("prayer", out["next"])
        self.assertIn("Qibla", out["text"])

    def test_status_methods_no_coords(self):
        def boom(place):
            raise AssertionError("no geocode")
        out = prayer_query("status", coords_fn=boom)
        self.assertTrue(out["ok"])
        self.assertIn("mwl", out["methods"])
        self.assertIn("computed locally", out["source"])

    def test_methods_match_faith(self):
        from nomorals.tools.faith import METHODS
        self.assertEqual(PRAYER_QUERY_METHODS, tuple(METHODS))

    def test_bad_input_before_geocode(self):
        def boom(place):
            raise AssertionError("no geocode")
        for kwargs in ({"action": "bogus"},
                       {"action": "today"},
                       {"action": "date", **LAGOS},
                       {"action": "today", "method": "nope", **LAGOS},
                       {"action": "today", "asr_factor": 3, **LAGOS},
                       {"action": "calendar", "days": 0, **LAGOS},
                       {"action": "calendar", "limit": True, **LAGOS},
                       {"action": "today", "lat": 91, "lon": 0},
                       {"action": "today", "on": "25-12-2026",
                        **LAGOS}):
            out = prayer_query(coords_fn=boom, **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input", kwargs)

    def test_place_geocode_and_not_found(self):
        out = prayer_query(
            "qibla", place="Lagos",
            coords_fn=lambda p: (6.5244, 3.3792,
                                 "Africa/Lagos", "Lagos, Nigeria"))
        self.assertTrue(out["ok"])
        self.assertEqual(out["place"], "Lagos, Nigeria")
        self.assertTrue(0 <= out["qibla_degrees"] < 360)

        def missing(place):
            raise ValueError(f"couldn't find a place called {place!r}")
        out = prayer_query("today", place="Nowhereville",
                           coords_fn=missing)
        self.assertEqual(out["error_kind"], "not_found")

    def test_hijri_and_date_actions(self):
        out = prayer_query("hijri", on="2026-12-25")
        self.assertTrue(out["ok"])
        self.assertIn("🌙", out["text"])
        out = prayer_query("date", on="2026-01-01", method="makkah",
                           asr_factor=2, **LAGOS)
        self.assertTrue(out["ok"])
        self.assertEqual(out["date"], "2026-01-01")
        self.assertEqual(out["method"], "makkah")
