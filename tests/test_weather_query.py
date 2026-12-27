"""Wave-85 weather parity: query composition over the keyless organ.

Fixture fetchers only — no network. Pins the honesty contract: the
answering rung is named, fallback-rung dict rows normalise instead
of crashing (the old Weather.now/forecast assumed Open-Meteo
dataclasses), non-US alerts say coverage is US-only rather than
claiming "no alerts", compare names failed places, and any place
words pass through unscreened.
"""

from __future__ import annotations

import unittest

from nomorals.agents.weather import (
    CurrentConditions,
    DayForecast,
    GeocodeUnavailable,
    Place,
    Weather,
    WeatherAlert,
    format_weather_query,
    parse_hourly,
    weather_query,
)

LAGOS = Place("Lagos", 6.52, 3.37, "Africa/Lagos", "Nigeria", "Lagos")
ACCRA = Place("Accra", 5.60, -0.19, "Africa/Accra", "Ghana", "")
MIAMI = Place("Miami", 25.76, -80.19, "America/New_York",
              "United States", "Florida")
PLACES = {"lagos": LAGOS, "accra": ACCRA, "miami": MIAMI}


def geocoder(name):
    return PLACES.get(name.strip().lower())


def forecast_dataclass(lat, lon, days=3, units="metric"):
    return {"timezone": "Africa/Lagos", "source": "open-meteo",
            "current": CurrentConditions(
                temp=31.0, feels_like=34.0, humidity=70, weather_code=2,
                wind_speed=12.0, wind_direction=180.0,
                observed_at="2026-12-25T10:00", units=units),
            "daily": [DayForecast(date=f"2026-12-{25 + i}",
                                  weather_code=61, temp_max=32.0,
                                  temp_min=25.0, precip_prob=60,
                                  units=units)
                      for i in range(days)]}


def forecast_dict(lat, lon, days=3, units="metric"):
    """The wttr.in/met.no fallback shape that used to crash now()."""
    return {"timezone": "UTC", "source": "wttr.in",
            "current": {"temperature": 29.0, "feels_like": 32.0,
                        "humidity": 80, "weather_code": 61,
                        "description": "Light rain", "wind_speed": 9.0,
                        "wind_direction": 200},
            "daily": [{"date": "2026-12-25", "temp_max": 30.0,
                       "temp_min": 24.0,
                       "precipitation_probability": 70,
                       "weather_code": 61}]}


def hourly(lat, lon, hours=24, units="metric"):
    return {"timezone": "Africa/Lagos", "source": "open-meteo",
            "hourly": [{"time": f"2026-12-25T{h:02d}:00", "temp": 28.0,
                        "feels_like": 31.0, "weather_code": 0,
                        "description": "Clear sky", "emoji": "☀️",
                        "precip_prob": 0, "wind_speed": 8.0,
                        "units": units} for h in range(min(hours, 24))]}


def q(action="now", **kw):
    kw.setdefault("geocoder", geocoder)
    kw.setdefault("forecast_fetcher", forecast_dataclass)
    kw.setdefault("hourly_fetcher", hourly)
    return weather_query(action, **kw)


class TestWeatherQuery(unittest.TestCase):
    def test_now_names_rung_and_place(self):
        out = q(place="Lagos")
        self.assertTrue(out["ok"])
        self.assertEqual(out["source"], "open-meteo")
        self.assertEqual(out["place"]["country"], "Nigeria")
        self.assertIn("Lagos", out["text"])
        self.assertIn("31°C", out["text"])

    def test_now_fallback_dict_rows_do_not_crash(self):
        out = q(place="Lagos", forecast_fetcher=forecast_dict)
        self.assertTrue(out["ok"])
        self.assertEqual(out["source"], "wttr.in")
        self.assertIn("Light rain", out["text"])
        out = q("forecast", place="Lagos",
                forecast_fetcher=forecast_dict)
        self.assertTrue(out["ok"])
        self.assertEqual(out["days"][0]["precip_prob"], 70)

    def test_weather_facade_fallback_dict_rows(self):
        import nomorals.agents.weather as wx
        old_geo, old_fc = wx.geocode, wx.fetch_forecast
        wx.geocode = geocoder
        wx.fetch_forecast = forecast_dict
        try:
            self.assertTrue(Weather().now("Lagos")["ok"])
            self.assertTrue(Weather().forecast("Lagos")["ok"])
        finally:
            wx.geocode, wx.fetch_forecast = old_geo, old_fc

    def test_forecast_days_and_imperial(self):
        out = q("forecast", place="Accra", days=5, units="imperial")
        self.assertEqual(out["count"], 5)
        self.assertIn("°F", out["text"])

    def test_hourly_rows_and_cap_note(self):
        out = q("hourly", place="Lagos", hours=12)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 12)
        self.assertIn("next 12 hour(s)", out["text"])

    def test_hourly_all_rungs_down_is_upstream(self):
        out = q("hourly", place="Lagos",
                hourly_fetcher=lambda *a, **k: None)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "upstream")

    def test_places_disambiguation(self):
        cambridge_uk = Place("Cambridge", 52.2, 0.12, "Europe/London",
                             "United Kingdom", "England")
        cambridge_us = Place("Cambridge", 42.37, -71.11,
                             "America/New_York", "United States",
                             "Massachusetts")
        out = q("places", place="Cambridge",
                candidates=lambda name: [cambridge_uk, cambridge_us])
        self.assertEqual(out["count"], 2)
        self.assertIn("Massachusetts", out["text"])
        out = q("places", place="Atlantis", candidates=lambda name: [])
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 0)

    def test_alerts_us_rows(self):
        alert = WeatherAlert(event="Heat Advisory", severity="Moderate",
                             headline="Hot", areas="Miami-Dade")
        out = q("alerts", place="Miami",
                alerts_fetcher=lambda lat, lon: [alert])
        self.assertTrue(out["ok"])
        self.assertEqual(out["coverage"], "us-nws")
        self.assertEqual(out["alerts"][0]["event"], "Heat Advisory")

    def test_alerts_non_us_says_coverage_not_no_alerts(self):
        out = q("alerts", place="Lagos",
                alerts_fetcher=lambda lat, lon: [])
        self.assertTrue(out["ok"])
        self.assertEqual(out["coverage"], "none")
        self.assertIn("covers the US only", out["text"])
        self.assertNotIn("no active alerts", out["text"])

    def test_alerts_source_down_is_upstream(self):
        out = q("alerts", place="Miami",
                alerts_fetcher=lambda lat, lon: None)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "upstream")

    def test_compare_warmest_and_failed_place_named(self):
        def fc(lat, lon, days=1, units="metric"):
            temp = 31.0 if lat > 6 else 27.0
            got = forecast_dataclass(lat, lon, days, units)
            got["current"].temp = temp
            return got
        out = q("compare", places=["Lagos", "Accra", "Atlantis"],
                forecast_fetcher=fc)
        self.assertTrue(out["ok"])
        self.assertIn("Lagos", out["warmest"])
        self.assertIn("Atlantis", out["text"])
        self.assertIn("couldn't find", out["text"])

    def test_compare_needs_two_places(self):
        out = q("compare", places=["Lagos"])
        self.assertEqual(out["error_kind"], "bad_input")

    def test_not_found_vs_unreachable(self):
        out = q(place="Atlantis")
        self.assertEqual(out["error_kind"], "not_found")

        def down(name):
            raise GeocodeUnavailable("geocoding service unreachable")
        out = q(place="Lagos", geocoder=down)
        self.assertEqual(out["error_kind"], "upstream")

    def test_lat_lon_direct_and_range_checked(self):
        out = q(lat=6.52, lon=3.37)
        self.assertTrue(out["ok"])
        self.assertEqual(q(lat=91, lon=0)["error_kind"], "bad_input")
        self.assertEqual(q(lat=6.5)["error_kind"], "bad_input")

    def test_bad_shapes_are_bad_input(self):
        self.assertEqual(q("bogus", place="Lagos")["error_kind"],
                         "bad_input")
        self.assertEqual(q(place="Lagos", units="kelvin")
                         ["error_kind"], "bad_input")
        self.assertEqual(q("forecast", place="Lagos", days=8)
                         ["error_kind"], "bad_input")
        self.assertEqual(q("hourly", place="Lagos", hours=0)
                         ["error_kind"], "bad_input")
        self.assertEqual(q()["error_kind"], "bad_input")

    def test_status_catalog_no_network(self):
        out = weather_query("status")
        self.assertTrue(out["ok"])
        self.assertIn("open-meteo", out["text"])
        self.assertEqual(weather_query("sources")["action"], "status")

    def test_any_place_words_unscreened(self):
        seen = []

        def spy(name):
            seen.append(name)
            return LAGOS
        out = q(place="whatever words the owner typed", geocoder=spy)
        self.assertTrue(out["ok"])
        self.assertEqual(seen, ["whatever words the owner typed"])

    def test_parse_hourly_shape(self):
        rows = parse_hourly({"hourly": {
            "time": ["2026-12-25T10:00"], "temperature_2m": [31.0],
            "apparent_temperature": [34.0], "weather_code": [95],
            "precipitation_probability": [80],
            "wind_speed_10m": [20.0]}})
        self.assertEqual(rows[0]["description"], "Thunderstorm")
        self.assertEqual(rows[0]["precip_prob"], 80)

    def test_format_error_line(self):
        self.assertIn("weather:", format_weather_query(
            {"ok": False, "error": "nope"}))


if __name__ == "__main__":
    unittest.main()
