"""Tests for the faith organ (tools/faith.py): prayer times computed
locally, Quran lookup quoted exactly. No network: Quran tests run
on fixture payloads through the injectable fetcher; prayer tests
pin computed values cross-checked against the Aladhan reference
calculator for Lagos 2026-12-25 (MWL), agreeing within a minute.
"""

from __future__ import annotations

import random
import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo

from nomorals.tools.faith import (
    METHODS,
    SURAHS,
    TOTAL_AYAHS,
    _random_ref,
    compute_prayer_times,
    hijri_from_gregorian,
    next_prayer,
    parse_quran_ref,
    qibla_bearing,
    quran_ayah,
    quran_search,
    quran_surah,
    surah_by_name,
)

LAGOS = (6.5244, 3.3792, "Africa/Lagos")


def _minutes(hhmm: str) -> int:
    hour, minute = hhmm.split(":")
    return int(hour) * 60 + int(minute)


class PrayerComputationTests(unittest.TestCase):
    def test_lagos_matches_reference_within_a_minute(self) -> None:
        # Aladhan method 3 (MWL) Lagos 25-12-2026: Fajr 05:39,
        # Sunrise 06:54, Dhuhr 12:47, Asr 16:08, Maghrib 18:39,
        # Isha 19:50.
        result = compute_prayer_times(*LAGOS[:2], date(2026, 12, 25),
                                      LAGOS[2], "mwl", 1)
        reference = {"fajr": "05:39", "sunrise": "06:54",
                     "dhuhr": "12:47", "asr": "16:08",
                     "maghrib": "18:39", "isha": "19:50"}
        for name, want in reference.items():
            self.assertLessEqual(
                abs(_minutes(result["times"][name]) - _minutes(want)),
                1, f"{name}: {result['times'][name]} vs {want}")
        self.assertEqual(result["adjusted"], [])

    def test_ordering_holds_across_methods_and_places(self) -> None:
        places = [(21.4225, 39.8262, "Asia/Riyadh"),
                  (51.5074, -0.1278, "Europe/London"),
                  (40.7128, -74.0060, "America/New_York"),
                  (-33.8688, 151.2093, "Australia/Sydney")]
        for lat, lon, tz in places:
            for method in METHODS:
                result = compute_prayer_times(
                    lat, lon, date(2026, 6, 15), tz, method, 1)
                ordered = [_minutes(result["times"][name]) for name in
                           ("fajr", "sunrise", "dhuhr", "asr",
                            "maghrib")]
                self.assertEqual(ordered, sorted(ordered),
                                 f"{method} at {lat},{lon}: {ordered}")
                # Isha may fall after midnight in summer at high
                # latitude (London June ISNA: 00:36 next day).
                isha = _minutes(result["times"]["isha"])
                self.assertTrue(isha > ordered[-1] or isha < ordered[0],
                                f"{method} isha {isha} vs {ordered}")

    def test_makkah_isha_is_ninety_minutes_after_maghrib(self) -> None:
        result = compute_prayer_times(21.4225, 39.8262,
                                      date(2026, 12, 25),
                                      "Asia/Riyadh", "makkah", 1)
        gap = (_minutes(result["times"]["isha"])
               - _minutes(result["times"]["maghrib"]))
        self.assertEqual(gap, 90)

    def test_hanafi_asr_is_later_than_shafii(self) -> None:
        shafii = compute_prayer_times(*LAGOS[:2], date(2026, 12, 25),
                                      LAGOS[2], "mwl", 1)
        hanafi = compute_prayer_times(*LAGOS[:2], date(2026, 12, 25),
                                      LAGOS[2], "mwl", 2)
        self.assertGreater(_minutes(hanafi["times"]["asr"]),
                           _minutes(shafii["times"]["asr"]))

    def test_high_latitude_adjustment_is_named(self) -> None:
        # Tromsoe in June: polar day, nearest-latitude rule, named.
        result = compute_prayer_times(69.65, 18.96, date(2026, 6, 21),
                                      "Europe/Oslo", "mwl", 1)
        self.assertTrue(result["adjusted"])
        self.assertIn("polar", result["adjusted"][0])
        for value in result["times"].values():
            self.assertIsNotNone(value)

    def test_bad_inputs_raise_named_errors(self) -> None:
        with self.assertRaises(ValueError):
            compute_prayer_times(91.0, 0.0, date(2026, 1, 1))
        with self.assertRaises(ValueError):
            compute_prayer_times(0.0, 181.0, date(2026, 1, 1))
        with self.assertRaises(ValueError):
            compute_prayer_times(0.0, 0.0, date(2026, 1, 1),
                                 method="nope")
        with self.assertRaises(ValueError):
            compute_prayer_times(0.0, 0.0, date(2026, 1, 1),
                                 asr_factor=3)

    def test_qibla_bearings(self) -> None:
        self.assertAlmostEqual(qibla_bearing(6.5244, 3.3792), 63.3,
                               delta=1.0)   # Lagos
        self.assertAlmostEqual(qibla_bearing(51.5074, -0.1278), 119.0,
                               delta=1.0)   # London
        self.assertAlmostEqual(qibla_bearing(40.7128, -74.0060), 58.5,
                               delta=1.0)   # New York

    def test_next_prayer_and_wrap(self) -> None:
        result = compute_prayer_times(*LAGOS[:2], date(2026, 12, 25),
                                      LAGOS[2], "mwl", 1)
        zone = ZoneInfo(LAGOS[2])
        morning = datetime(2026, 12, 25, 10, 0, tzinfo=zone)
        upcoming = next_prayer(result, morning)
        self.assertEqual(upcoming["prayer"], "Dhuhr")
        self.assertGreater(upcoming["in_minutes"], 0)
        late = datetime(2026, 12, 25, 23, 30, tzinfo=zone)
        wrapped = next_prayer(result, late)
        self.assertEqual(wrapped["prayer"], "Fajr")
        self.assertTrue(wrapped["tomorrow"])

    def test_hijri_tabular_known_dates(self) -> None:
        ramadan = hijri_from_gregorian(date(2024, 3, 11))
        self.assertEqual((ramadan["day"], ramadan["month"],
                          ramadan["year"]), (1, 9, 1445))
        self.assertIn("tabular", ramadan["calendar"])


AYAH_FIXTURE = {
    "code": 200, "status": "OK",
    "data": {
        "number": 262,
        "text": "GOD - there is no deity save Him, the Ever-Living, "
                "the Self-Subsistent Fount of All Being.",
        "numberInSurah": 255,
        "surah": {"number": 2, "englishName": "Al-Baqara"},
    },
}

SURAH_FIXTURE = {
    "code": 200, "status": "OK",
    "data": {
        "number": 112, "englishName": "Al-Ikhlas",
        "ayahs": [
            {"number": 6222, "text": "Say: He is the One God;",
             "numberInSurah": 1,
             "surah": {"number": 112, "englishName": "Al-Ikhlas"}},
            {"number": 6223, "text": "God the Eternal, the Uncaused "
                                     "Cause of All Being;",
             "numberInSurah": 2,
             "surah": {"number": 112, "englishName": "Al-Ikhlas"}},
        ],
    },
}

SEARCH_FIXTURE = {
    "code": 200, "status": "OK",
    "data": {
        "count": 1,
        "matches": [
            {"number": 169, "text": "seek help in patience and prayer",
             "numberInSurah": 153,
             "surah": {"number": 2, "englishName": "Al-Baqara"}},
        ],
    },
}


class QuranMetadataTests(unittest.TestCase):
    def test_surah_table_is_complete(self) -> None:
        self.assertEqual(len(SURAHS), 114)
        self.assertEqual(TOTAL_AYAHS, 6236)
        self.assertEqual(SURAHS[0], ("Al-Fatihah", "The Opener", 7))
        self.assertEqual(SURAHS[1][2], 286)
        self.assertEqual(SURAHS[35][0], "Ya-Sin")
        self.assertEqual(SURAHS[113][0], "An-Nas")

    def test_ref_parsing_and_validation(self) -> None:
        self.assertEqual(parse_quran_ref("2:255"), (2, 255, 255))
        self.assertEqual(parse_quran_ref("36:1-5"), (36, 1, 5))
        self.assertEqual(parse_quran_ref("Al-Kahf 10"), (18, 10, 10))
        self.assertEqual(surah_by_name("ya-sin"), 36)
        self.assertEqual(surah_by_name("Baqarah"), 2)
        self.assertIsNone(surah_by_name("not a surah"))
        for bad in ("115:1", "2:287", "2:0", "36:5-1", "hello", ""):
            with self.assertRaises(ValueError, msg=bad):
                parse_quran_ref(bad)

    def test_random_ref_always_valid(self) -> None:
        rng = random.Random(7)
        for _ in range(200):
            surah, first, last = parse_quran_ref(_random_ref(rng))
            self.assertEqual(first, last)
            self.assertLessEqual(first, SURAHS[surah - 1][2])


class QuranLookupTests(unittest.TestCase):
    def test_ayah_quoted_exactly_with_attribution(self) -> None:
        seen = []

        def fetch(url: str) -> dict:
            seen.append(url)
            return AYAH_FIXTURE

        result = quran_ayah("2:255", "asad", fetcher=fetch)
        self.assertTrue(result["ok"])
        self.assertEqual(result["ayahs"][0]["reference"], "2:255")
        self.assertIn("Ever-Living", result["text"])
        self.assertIn("en.asad", result["text"])
        self.assertTrue(seen[0].endswith("/ayah/2:255/en.asad"))

    def test_range_cap_and_bad_edition(self) -> None:
        with self.assertRaises(ValueError):
            quran_ayah("2:1-30", fetcher=lambda url: AYAH_FIXTURE)
        with self.assertRaises(ValueError):
            quran_ayah("2:255", "nope", fetcher=lambda url: AYAH_FIXTURE)

    def test_surah_and_search(self) -> None:
        surah = quran_surah(112, fetcher=lambda url: SURAH_FIXTURE)
        self.assertEqual(surah["ayah_count"], 4)
        self.assertIn("Al-Ikhlas", surah["text"])
        search = quran_search("patience",
                              fetcher=lambda url: SEARCH_FIXTURE)
        self.assertEqual(search["count"], 1)
        self.assertEqual(search["matches"][0]["reference"], "2:153")
        with self.assertRaises(ValueError):
            quran_surah(115, fetcher=lambda url: SURAH_FIXTURE)
        with self.assertRaises(ValueError):
            quran_search("  ", fetcher=lambda url: SEARCH_FIXTURE)


class BreakerRegressionTests(unittest.TestCase):
    def test_south_polar_uses_southern_hemisphere(self) -> None:
        result = compute_prayer_times(-69.0, 0.0, date(2026, 12, 21),
                                      "UTC", "mwl", 1)
        self.assertEqual(result["latitude"], -48.5)
        self.assertIn("-48.5", result["adjusted"][0])

    def test_unknown_action_and_bad_tz_are_named_errors(self) -> None:
        from nomorals.tools import faith
        from nomorals.tools.registry import ToolRegistry
        registry = ToolRegistry()
        faith.register(registry)
        fn = registry._tools["prayer_times"].fn
        bogus = fn(action="bogus", lat=6.5, lon=3.4, tz="Africa/Lagos")
        self.assertFalse(bogus["ok"])
        self.assertIn("unknown prayer_times action", bogus["error"])
        nodate = fn(action="date", lat=6.5, lon=3.4, tz="Africa/Lagos")
        self.assertFalse(nodate["ok"])
        badtz = fn(action="today", lat=6.5, lon=3.4, tz="Nope/Zone")
        self.assertFalse(badtz["ok"])
        self.assertIn("unknown timezone", badtz["error"])
        hijri = fn(action="hijri", tz="Nope/Zone")
        self.assertFalse(hijri["ok"])
        with self.assertRaises(ValueError):
            compute_prayer_times(6.5, 3.4, date(2026, 12, 25),
                                 "Nope/Zone")

    def test_next_prayer_wrap_uses_tomorrow_fajr(self) -> None:
        result = compute_prayer_times(*LAGOS[:2], date(2026, 12, 25),
                                      LAGOS[2], "mwl", 1)
        zone = ZoneInfo(LAGOS[2])
        wrapped = next_prayer(
            result, datetime(2026, 12, 25, 23, 30, tzinfo=zone))
        tomorrow = compute_prayer_times(*LAGOS[:2], date(2026, 12, 26),
                                        LAGOS[2], "mwl", 1)
        self.assertEqual(wrapped["at"], tomorrow["times"]["fajr"])
        self.assertIsNotNone(wrapped["in_minutes"])
        self.assertGreater(wrapped["in_minutes"], 0)

    def test_quran_payload_mismatch_refused(self) -> None:
        wrong_ayah = {"data": {"text": "x", "numberInSurah": 254,
                               "surah": {"number": 2,
                                         "englishName": "Al-Baqara"}}}
        with self.assertRaises(ValueError):
            quran_ayah("2:255", fetcher=lambda url: wrong_ayah)
        wrong_edition = {"data": {
            "text": "x", "numberInSurah": 255,
            "edition": {"identifier": "en.sahih"},
            "surah": {"number": 2, "englishName": "Al-Baqara"}}}
        with self.assertRaises(ValueError):
            quran_ayah("2:255", "asad",
                       fetcher=lambda url: wrong_edition)
        with self.assertRaises(ValueError):
            quran_surah(112, fetcher=lambda url: {
                "data": {"number": 113, "ayahs": []}})

    def test_range_cap_is_exactly_twenty(self) -> None:
        def fetch(url: str) -> dict:
            ref = url.split("/ayah/")[1].split("/")[0]
            surah, ayah = (int(part) for part in ref.split(":"))
            return {"data": {"text": "x", "numberInSurah": ayah,
                             "surah": {"number": surah,
                                       "englishName": "Al-Baqara"}}}
        result = quran_ayah("2:1-20", fetcher=fetch)
        self.assertEqual(len(result["ayahs"]), 20)
        with self.assertRaises(ValueError):
            quran_ayah("2:1-21", fetcher=fetch)


class FaithRegistrationTests(unittest.TestCase):
    def test_tools_register_with_truthful_schema(self) -> None:
        from nomorals.tools import faith
        from nomorals.tools.registry import ToolRegistry

        registry = ToolRegistry()
        faith.register(registry)
        for name in ("prayer_times", "quran"):
            spec = registry._tools[name]
            self.assertEqual(spec.capability, "net.out")
            self.assertFalse(spec.needs_brain)
        # Handler parameter names match the declared schema keys
        # (schema truth: no declared param the handler rejects).
        import inspect
        for name in ("prayer_times", "quran"):
            spec = registry._tools[name]
            params = set(inspect.signature(spec.fn).parameters)
            self.assertLessEqual(set(spec.parameters), params, name)

    def test_prayer_tool_offline_by_coordinates(self) -> None:
        from nomorals.tools import faith
        from nomorals.tools.registry import ToolRegistry

        registry = ToolRegistry()
        faith.register(registry)
        result = registry._tools["prayer_times"].fn(
            action="date", lat=6.5244, lon=3.3792, tz="Africa/Lagos",
            date="2026-12-25")
        self.assertTrue(result["ok"])
        self.assertEqual(result["times"]["fajr"], "05:39")
        self.assertIn("Fajr 05:39", result["text"])
        missing = registry._tools["prayer_times"].fn(action="today")
        self.assertFalse(missing["ok"])


if __name__ == "__main__":
    unittest.main()
