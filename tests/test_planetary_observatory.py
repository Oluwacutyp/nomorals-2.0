"""Planetary observatory: validation, rungs, provenance, plain words."""

from __future__ import annotations

import unittest
import urllib.parse
import urllib.request
from datetime import date, timedelta

from nomorals.tools.planetary_observatory import (
    _SameHostRedirectHandler,
    parse_ask,
    planetary_observatory,
    strict_number,
)

NOW = 1798262400.0  # fixed clock for provenance assertions


def fake_fetch(url: str):
    if "earthquake.usgs.gov" in url and "/count?" in url:
        return {"count": 1, "maxAllowed": 20000}
    if "earthquake.usgs.gov" in url:
        return {"metadata": {"status": 200, "api": "2.9.0"},
                "features": [{
            "id": "us7000test",
            "properties": {"mag": 5.1, "place": "10km S of Test",
                           "time": 1798260000000, "tsunami": 0,
                           "alert": "green", "status": "reviewed",
                           "updated": 1798261000000,
                           "url": "https://earthquake.usgs.gov/"
                                  "earthquakes/eventpage/us7000test"},
            "geometry": {"coordinates": [3.40, 6.50, 12.0]},
        }]}
    if "air-quality-api" in url:
        # NOW is 2026-12-26T05:20Z; current hour 05:00, hourly
        # anchored so next-24h starts at the current hour.
        times = []
        base = date(2026, 12, 25)
        for d in range(3):
            for h in range(24):
                times.append(f"{base + timedelta(days=d)}T{h:02d}:00")
        idx = times.index("2026-12-26T05:00")
        eu = [10] * len(times)
        eu[idx] = 42
        eu[idx + 3] = 61
        return {"latitude": 6.5, "longitude": 3.375,
                "elevation": 38.0,
                "current": {"time": "2026-12-26T05:00",
                            "european_aqi": 42, "us_aqi": 55,
                            "pm2_5": 18.0, "pm10": 30.0,
                            "ozone": 20.0, "nitrogen_dioxide": 5.0},
                "current_units": {"pm2_5": "ug/m3"},
                "hourly": {"time": times, "european_aqi": eu,
                           "us_aqi": [50] * len(times),
                           "pm2_5": [10.0] * len(times)}}
    if "archive-api" in url:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        start = date.fromisoformat(q["start_date"][0])
        end = date.fromisoformat(q["end_date"][0])
        days = [(start + timedelta(days=i)).isoformat()
                for i in range((end - start).days + 1)]
        warm = start.year == 2020
        return {"latitude": 6.5, "longitude": 3.375,
                "elevation": 38.0,
                "daily": {
                    "time": days,
                    "temperature_2m_mean": [31.0] * len(days)
                    if warm else [28.0] * len(days),
                    "temperature_2m_max": [35.0] * len(days),
                    "temperature_2m_min": [24.0] * len(days),
                    "precipitation_sum": [2.5] * len(days)}}
    if "api.gbif.org" in url:
        return {"count": 1, "results": [{
            "key": 5218906, "datasetKey": "ds-test",
            "scientificName": "Ailurus fulgens",
            "canonicalName": "Ailurus fulgens", "rank": "SPECIES",
            "taxonomicStatus": "ACCEPTED", "kingdom": "Animalia",
            "family": "Ailuridae", "genus": "Ailurus",
            "species": "Ailurus fulgens", "numOccurrences": 100,
            "vernacularNames": [
                {"vernacularName": "Red Panda"}]}]}
    raise AssertionError(url)


class PlanetaryObservatoryTests(unittest.TestCase):
    def call(self, *args, **kwargs):
        kwargs.setdefault("_fetch", fake_fetch)
        kwargs.setdefault("_now", lambda: NOW)
        return planetary_observatory(*args, **kwargs)

    def test_status_no_network(self):
        out = planetary_observatory("status", _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIn("earthquakes", out["sources"])

    def test_earthquakes_provenance_distance(self):
        out = self.call("earthquakes", latitude=6.45,
                        longitude=3.39, days=7, min_magnitude=4)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["total"], 1)
        self.assertEqual(out["returned"], 1)
        self.assertFalse(out["truncated"])
        event = out["events"][0]
        self.assertEqual(event["magnitude"], 5.1)
        self.assertGreater(event["distance_km"], 0)
        self.assertIn("USGS", event["provenance"]["source"])

    def test_caps_refuse_not_clamp(self):
        for kwargs in ({"latitude": 91, "longitude": 0},
                       {"latitude": 0},
                       {"days": 31}, {"limit": 0},
                       {"limit": True}, {"radius_km": 5000}):
            out = self.call("earthquakes", **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input")

    def test_air_quality_peak(self):
        out = self.call("air_quality", latitude=6.45,
                        longitude=3.39)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["next_24h_peak"]["european_aqi"], 61)

    def test_climate_delta_vs_baseline(self):
        out = self.call("climate", latitude=6.45, longitude=3.39,
                        start="2020-01-01", end="2020-01-02",
                        baseline_start="2019-01-01",
                        baseline_end="2019-01-02")
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delta_vs_baseline"]["temperature_mean_c_mean"],
            3.0)
        self.assertEqual(out["period"]["expected_days"], 2)
        self.assertEqual(
            out["period"]["temperature_mean_c"]["coverage"], 1.0)

    def test_climate_range_cap(self):
        out = self.call("climate", latitude=0, longitude=0,
                        start="2020-01-01", end="2022-01-01")
        self.assertFalse(out["ok"])

    def test_species_animal_floor_exceeded(self):
        out = self.call("species", query="red panda")
        self.assertTrue(out["ok"], out)
        row = out["results"][0]
        self.assertEqual(row["scientific_name"], "Ailurus fulgens")
        self.assertEqual(row["vernacular_names"], ["Red Panda"])
        self.assertIn("GBIF", row["provenance"]["source"])

    def test_sky_local_labelled_approximation(self):
        out = self.call("sky", latitude=6.45, longitude=3.39,
                        on="2026-12-25")
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["sunrise_utc"].endswith("UTC"))
        self.assertGreater(out["day_length_hours"], 11)
        self.assertIn("approximation",
                      out["provenance"]["note"])
        self.assertIn(out["moon"]["phase"],
                      ("new", "waxing_crescent", "first_quarter",
                       "waxing_gibbous", "full", "waning_gibbous",
                       "last_quarter", "waning_crescent"))

    def test_sky_polar_named(self):
        out = self.call("sky", latitude=89, longitude=0,
                        on="2026-06-21")
        self.assertEqual(out["polar"], "polar_day")
        self.assertIsNone(out["sunrise_utc"])

    def test_place_brief_partial_failure_named(self):
        def flaky(url):
            if "air-quality" in url:
                raise RuntimeError("rung down")
            return fake_fetch(url)
        out = self.call("place_brief", latitude=6.45,
                        longitude=3.39, _fetch=flaky)
        self.assertTrue(out["ok"], out)
        self.assertIn("earthquakes", out)
        self.assertIn("air_quality", out["rungs_failed"])

    def test_rung_failure_not_faked(self):
        def down(url):
            raise RuntimeError("offline")
        out = self.call("species", query="panda", _fetch=down)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")

    def test_plain_words(self):
        self.assertEqual(
            parse_ask("earthquakes near 6.45, 3.39 last 3 days")
            ["days"], 3)
        self.assertEqual(
            parse_ask("animal search for red panda")["query"],
            "red panda")
        out = self.call("ask",
                        text="air quality at 6.45, 3.39")
        self.assertTrue(out["ok"], out)
        self.assertFalse(parse_ask("do a thing")["ok"])
        self.assertFalse(parse_ask("air quality here")["ok"])

    # --- Striker Breaker canaries (PR55 BROKEN findings F1-F9) ---
    def test_f1_malformed_payload_rung_failed_per_source(self):
        def empty(url):
            return {}
        for action, kwargs in (
                ("earthquakes", {}),
                ("air_quality", {"latitude": 6.45, "longitude": 3.39}),
                ("climate", {"latitude": 6.45, "longitude": 3.39,
                             "start": "2020-01-01",
                             "end": "2020-01-02"}),
                ("species", {"query": "panda"})):
            out = self.call(action, _fetch=empty, **kwargs)
            self.assertFalse(out["ok"], (action, out))
            self.assertEqual(out["error_kind"], "rung_failed")
            self.assertIn("schema drift", out["error"])

    def test_f1_future_climate_refused(self):
        out = self.call("climate", latitude=0, longitude=0,
                        start="2999-01-01", end="2999-01-02")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")
        out = self.call("climate", latitude=0, longitude=0,
                        start="1930-01-01", end="1930-01-02")
        self.assertFalse(out["ok"])

    def test_f2_peak_window_anchored_at_current_hour(self):
        def air(url):
            times = [f"2026-12-25T{h:02d}:00" for h in range(24)] + \
                [f"2026-12-26T{h:02d}:00" for h in range(24)] + \
                [f"2026-12-27T{h:02d}:00" for h in range(24)]
            vals = [10] * len(times)
            vals[0] = 999          # past hour, must not count
            idx = times.index("2026-12-26T05:00")
            vals[idx + 2] = 50
            vals[idx + 30] = 888   # beyond next 24h
            return {"latitude": 6.5, "longitude": 3.4,
                    "current": {"time": "2026-12-26T05:00",
                                "european_aqi": 40, "us_aqi": 40,
                                "pm2_5": 10, "pm10": 1, "ozone": 1,
                                "nitrogen_dioxide": 1},
                    "hourly": {"time": times, "european_aqi": vals,
                               "us_aqi": vals, "pm2_5": vals}}
        out = self.call("air_quality", latitude=6.45,
                        longitude=3.39, _fetch=air)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["next_24h_peak"]["european_aqi"], 50)
        self.assertEqual(out["next_24h_coverage"]["european_aqi"]
                         ["coverage"], "24/24")
        self.assertEqual(out["next_24h_window"]["start"],
                         "2026-12-26T05:00")

    def test_f2_stale_current_named(self):
        def air(url):
            data = fake_fetch(url)
            data["current"]["time"] = "2026-12-25T05:00"
            return data
        out = self.call("air_quality", latitude=6.45,
                        longitude=3.39, _fetch=air)
        self.assertTrue(out["ok"], out)
        self.assertTrue(any("stale current" in n
                            for n in out["notes"]))

    def test_f3_redirect_validated_before_following(self):
        handler = _SameHostRedirectHandler()
        req = urllib.request.Request(
            "https://earthquake.usgs.gov/fdsnws/event/1/query")
        for bad in ("https://169.254.169.254/latest/meta-data/",
                    "http://earthquake.usgs.gov/downgrade",
                    "https://api.gbif.org/cross-rung"):
            with self.assertRaises(ValueError):
                handler.redirect_request(
                    req, None, 302, "Found", {}, bad)
        ok = handler.redirect_request(
            req, None, 302, "Found", {},
            "https://earthquake.usgs.gov/fdsnws/event/1/query?x=1")
        self.assertIsNotNone(ok)

    def test_f4_species_pages_partition_reranked_window(self):
        def gbif(url):
            results = [{
                "key": i, "scientificName": f"Sp {i}",
                "canonicalName": f"Sp {i}", "numOccurrences": 1,
                "vernacularNames": [{"vernacularName":
                    "Moon Bear" if i == 30 else f"other {i}"}]}
                for i in range(100)]
            return {"count": 150, "results": results}
        page0 = self.call("species", query="moon bear", limit=5,
                          offset=0, _fetch=gbif)
        page1 = self.call("species", query="moon bear", limit=5,
                          offset=5, _fetch=gbif)
        keys0 = [r["key"] for r in page0["results"]]
        keys1 = [r["key"] for r in page1["results"]]
        self.assertEqual(keys0[0], 30)
        self.assertFalse(set(keys0) & set(keys1))
        self.assertEqual(page0["total"], 150)
        self.assertEqual(page0["window_total"], 100)
        out = self.call("species", query="moon bear", limit=20,
                        offset=90, _fetch=gbif)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")

    def test_f5_climate_delta_refused_below_coverage(self):
        def clim(url):
            q = urllib.parse.parse_qs(
                urllib.parse.urlparse(url).query)
            start = date.fromisoformat(q["start_date"][0])
            end = date.fromisoformat(q["end_date"][0])
            days = [(start + timedelta(days=i)).isoformat()
                    for i in range((end - start).days + 1)]
            sparse = start.year == 2020
            mean = [35.0] + [None] * (len(days) - 1) if sparse \
                else [28.0] * len(days)
            return {"latitude": 0, "longitude": 0, "daily": {
                "time": days, "temperature_2m_mean": mean,
                "temperature_2m_max": [30.0] * len(days),
                "temperature_2m_min": [20.0] * len(days),
                "precipitation_sum": [0.0] * len(days)}}
        out = self.call("climate", latitude=0, longitude=0,
                        start="2020-01-01", end="2020-12-31",
                        baseline_start="2019-01-01",
                        baseline_end="2019-12-31", _fetch=clim)
        self.assertTrue(out["ok"], out)
        self.assertIsNone(
            out["delta_vs_baseline"]["temperature_mean_c_mean"])
        self.assertTrue(any("coverage" in n
                            for n in out["delta_notes"]))
        self.assertEqual(out["period"]["temperature_mean_c"]
                         ["expected_days"], 366)

    def test_f6_earthquake_total_truncated_status_url(self):
        def usgs(url):
            if "/count?" in url:
                return {"count": 500, "maxAllowed": 20000}
            return {"metadata": {"status": 200}, "features": [{
                "id": "x",
                "properties": {"mag": 5, "place": "p", "time": 1,
                               "status": "reviewed", "updated": 2,
                               "url": "javascript:alert(1)"},
                "geometry": {"coordinates": [3, 6, 1]}}]}
        out = self.call("earthquakes", limit=20, _fetch=usgs)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["total"], 500)
        self.assertEqual(out["returned"], 1)
        self.assertTrue(out["truncated"])
        event = out["events"][0]
        self.assertEqual(event["status"], "reviewed")
        self.assertEqual(event["updated_ms"], 2)
        self.assertIsNone(event["url"])
        self.assertIn("url_rejected", event)

    def test_f7_parse_species_prefix_and_named_place(self):
        self.assertEqual(
            parse_ask("animal search for moon bear"),
            {"action": "species", "query": "moon bear"})
        self.assertEqual(
            parse_ask("animal search for earthquake frog")["action"],
            "species")
        out = parse_ask("earthquakes near Lagos")
        self.assertFalse(out["ok"])
        self.assertIn("Lagos", out["error"])
        self.assertEqual(parse_ask("global earthquakes")["action"],
                         "earthquakes")

    def test_f8_strict_number_refuses_bool_and_truncation(self):
        with self.assertRaises(ValueError):
            strict_number("latitude", True)
        with self.assertRaises(ValueError):
            strict_number("days", 7.9, integer=True)
        with self.assertRaises(ValueError):
            strict_number("days", "7.9", integer=True)
        self.assertEqual(strict_number("days", "7", integer=True), 7)
        self.assertEqual(strict_number("latitude", "6.45"), 6.45)

    def test_f9_provenance_per_action_grid_dataset(self):
        status = planetary_observatory("status", _now=lambda: NOW)
        self.assertEqual(status["provenance"]["action"], "status")
        self.assertIn("retrieved_at_iso", status["provenance"])
        sources = planetary_observatory("sources", _now=lambda: NOW)
        self.assertEqual(sources["provenance"]["action"], "sources")
        air = self.call("air_quality", latitude=6.45, longitude=3.39)
        self.assertEqual(air["modeled_point"]["latitude"], 6.5)
        species = self.call("species", query="red panda")
        self.assertEqual(species["results"][0]["dataset_key"],
                         "ds-test")
        brief = self.call("place_brief", latitude=6.45,
                          longitude=3.39)
        self.assertEqual(brief["provenance"]["action"],
                         "place_brief")
        self.assertFalse(brief["partial"])


if __name__ == "__main__":
    unittest.main()
