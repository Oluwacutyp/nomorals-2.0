"""Lane 6b split: brain ``weather`` tool door parity.

The tool delegates now/forecast/alerts/usa/status to
``weather_query`` (the wave-85 composition) and keeps legacy
shapes.  Fixture fetchers only — no network: the composition's
geocoder/forecast/alerts seams are patched on
``nomorals.agents.weather`` (where ``weather_query`` looks them
up), plus the tool module's own ``fetch_nws_alerts`` binding used
for the legacy ``now`` alert one-liners.

Pinned honesty: garbage/0 days refuse instead of laundering to 3,
unknown kwargs are named not swallowed, non-US alerts name the
US-only coverage instead of a false all-clear, no place + no
configured default refuses instead of silently answering for
"New York", and tz fallbacks label themselves instead of
dressing the owner zone as the requested place's time.
"""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest import mock

import nomorals.agents.weather as wx
import nomorals.tools.weather as tool_mod
from nomorals.agents.weather import (
    CurrentConditions,
    DayForecast,
    GeocodeUnavailable,
    Place,
    WeatherAlert,
)

LAGOS = Place("Lagos", 6.52, 3.37, "Africa/Lagos", "Nigeria", "Lagos")
MIAMI = Place("Miami", 25.76, -80.19, "America/New_York",
              "United States", "Florida")
PLACES = {"lagos": LAGOS, "miami": MIAMI}
ALERT = WeatherAlert(event="Heat Advisory", severity="Moderate",
                     headline="Hot", areas="Miami-Dade",
                     instruction="Stay hydrated.")


def geocoder(name):
    return PLACES.get(name.strip().lower())


def forecast(lat, lon, days=3, units="metric"):
    return {"timezone": "Africa/Lagos", "source": "open-meteo",
            "current": CurrentConditions(
                temp=31.0, feels_like=34.0, humidity=70,
                weather_code=2, wind_speed=12.0,
                wind_direction=180.0,
                observed_at="2026-12-25T10:00", units=units),
            "daily": [DayForecast(date=f"2026-12-{25 + i}",
                                  weather_code=61, temp_max=32.0,
                                  temp_min=25.0, precip_prob=60,
                                  units=units)
                      for i in range(days)]}


class FakeRegistry:
    def __init__(self, settings=None):
        self.context = SimpleNamespace(settings=settings)
        self.fn = None

    def register(self, name, description=None, capability=None,
                 parameters=None):
        def deco(fn):
            self.fn = fn
            return fn
        return deco


def make_tool(settings=None):
    reg = FakeRegistry(settings)
    tool_mod.register(reg)
    assert reg.fn is not None
    return reg.fn


class WeatherDoorTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("DEVON_WEATHER_PLACE", None)
        os.environ.pop("TZ", None)
        self.forecast_calls = []

        def spy_forecast(lat, lon, days=3, units="metric"):
            self.forecast_calls.append((lat, lon, days, units))
            return forecast(lat, lon, days, units)

        self.spy_forecast = spy_forecast
        for target, name, fn in (
                (wx, "geocode", geocoder),
                (wx, "fetch_forecast", spy_forecast),
                (wx, "fetch_nws_alerts",
                 lambda lat=None, lon=None: [ALERT]),
                (tool_mod, "fetch_nws_alerts",
                 lambda lat=None, lon=None: [ALERT])):
            patcher = mock.patch.object(target, name, fn)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tool = make_tool()

    # -- delegation + legacy shapes --------------------------------

    def test_now_lagos_legacy_shape_and_coverage_note(self):
        out = self.tool("now", place="Lagos")
        self.assertTrue(out["ok"])
        self.assertIsInstance(out["place"], str)
        self.assertIn("Lagos", out["place"])
        self.assertEqual(out["place_detail"]["country"], "Nigeria")
        self.assertEqual(out["source"], "open-meteo")
        self.assertIn("current", out)
        self.assertEqual(out["alerts"], [])
        self.assertEqual(out["alert_coverage"], "none")
        self.assertIn("covers the US only", out["alerts_note"])
        self.assertIn("not the same as 'no alerts'",
                      out["alerts_note"])

    def test_now_miami_alert_one_liners_kept(self):
        out = self.tool("now", place="Miami")
        self.assertTrue(out["ok"])
        self.assertEqual(out["alert_coverage"], "us-nws")
        self.assertEqual(len(out["alerts"]), 1)
        self.assertIn("Heat Advisory", out["alerts"][0])
        self.assertIn("Heat Advisory", out["text"])

    def test_now_miami_alerts_down_is_not_all_clear(self):
        with mock.patch.object(tool_mod, "fetch_nws_alerts",
                               lambda lat=None, lon=None: None):
            out = self.tool("now", place="Miami")
        self.assertTrue(out["ok"])
        self.assertEqual(out["alerts"], [])
        self.assertIn("unreachable", out["alerts_note"])
        self.assertIn("not an all-clear", out["alerts_note"])

    def test_forecast_days_honoured_exactly(self):
        out = self.tool("forecast", place="Lagos", days=5)
        self.assertTrue(out["ok"])
        self.assertIsInstance(out["place"], str)
        self.assertEqual(out["count"], 5)
        self.assertEqual(len(out["days"]), 5)
        self.assertEqual(self.forecast_calls[-1][2], 5)
        out = self.tool("forecast", place="Lagos", days="2")
        self.assertEqual(out["count"], 2)

    def test_alerts_lagos_names_us_only_coverage(self):
        out = self.tool("alerts", place="Lagos")
        self.assertTrue(out["ok"])
        self.assertEqual(out["coverage"], "none")
        self.assertEqual(out["count"], 0)
        self.assertEqual(out["alerts"], [])
        self.assertEqual(out["alert_rows"], [])
        self.assertIn("covers the US only", out["text"])
        self.assertNotIn("no active", out["text"])
        self.assertNotIn("✅", out["text"])

    def test_alerts_miami_legacy_lines_and_rows(self):
        out = self.tool("alerts", place="Miami")
        self.assertTrue(out["ok"])
        self.assertEqual(out["coverage"], "us-nws")
        self.assertEqual(out["count"], 1)
        self.assertIn("Heat Advisory", out["alerts"][0])
        self.assertEqual(out["alert_rows"][0]["event"],
                         "Heat Advisory")
        self.assertIn("1 active alert(s)", out["text"])
        self.assertIn("Stay hydrated.", out["text"])

    def test_alerts_miami_answered_none_is_real_all_clear(self):
        with mock.patch.object(wx, "fetch_nws_alerts",
                               lambda lat=None, lon=None: []):
            out = self.tool("alerts", place="Miami")
        self.assertTrue(out["ok"])
        self.assertIn("✅ no active NWS alerts", out["text"])

    def test_alerts_not_found_vs_unreachable(self):
        out = self.tool("alerts", place="Atlantis")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_found")

        def down(name):
            raise GeocodeUnavailable("geocoding service unreachable")

        with mock.patch.object(wx, "geocode", down):
            out = self.tool("alerts", place="Lagos")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "upstream")

    def test_usa_legacy_shape(self):
        out = self.tool("usa")
        self.assertTrue(out["ok"])
        self.assertEqual(out["action"], "usa")
        self.assertEqual(out["alert_count"], 1)
        self.assertTrue(out["top_events"])
        self.assertTrue(out["cities"])
        self.assertIn("USA right now", out["text"])

    def test_status_legacy_strings_plus_unprobed_catalog(self):
        def boom(*a, **k):
            raise AssertionError("status must not touch network seams")

        with mock.patch.object(wx, "geocode", boom), \
                mock.patch.object(wx, "fetch_forecast", boom), \
                mock.patch.object(wx, "fetch_nws_alerts", boom):
            out = self.tool("status")
        self.assertTrue(out["ok"])
        self.assertIn("api.weather.gov alerts (keyless, US)",
                      out["sources"])
        names = [r["name"] for r in out["source_rows"]]
        self.assertIn("wttr.in", names)
        self.assertIn("met.no", names)
        self.assertFalse(out["sources_checked"])
        self.assertIn("does not probe", out["sources_note"])
        self.assertIsNone(out["default_place"])
        self.assertEqual(out["default_place_source"],
                         "none configured")
        self.assertEqual(out["owner_tz"], "UTC")
        self.assertIn("weather-now", out["feed_kinds"])

    # -- garbage refuses, never launders ---------------------------

    def test_garbage_days_refuse_not_laundered_to_3(self):
        for bad in (0, -1, 8, "abc", "", None, True, 2.5, [3]):
            with self.subTest(days=bad):
                out = self.tool("forecast", place="Lagos", days=bad)
                self.assertFalse(out["ok"])
                self.assertEqual(out["error_kind"], "bad_input")
                self.assertIn("days", out["error"])
        self.assertEqual(self.forecast_calls, [])

    def test_garbage_action_refuses_not_crashes(self):
        for bad in (123, ["now"], "bogus", {"a": 1}):
            with self.subTest(action=bad):
                out = self.tool(bad, place="Lagos")
                self.assertFalse(out["ok"])
                self.assertEqual(out["error_kind"], "bad_input")
        # Empty action keeps the legacy default.
        self.assertTrue(self.tool("", place="Lagos")["ok"])
        self.assertTrue(self.tool(None, place="Lagos")["ok"])

    def test_unknown_kwargs_named_not_swallowed(self):
        out = self.tool("now", place="Lagos", units="metric")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("units", out["error"])
        out = self.tool("now", place="Lagos", foo=1, bar=2)
        self.assertIn("bar", out["error"])
        self.assertIn("foo", out["error"])

    def test_huge_days_refuse_not_crash(self):
        # Regression: a digit string past the int-string
        # conversion limit raised ValueError out of the handler
        # instead of refusing structured; so did a huge int
        # (via the refusal's repr) and "²" (isdigit but not
        # int()-parseable).
        for bad in ("9" * 10000, "+" + "9" * 10000,
                    "0" * 5000 + "8", 10 ** 10000, "²"):
            with self.subTest(days=str(type(bad))):
                out = self.tool("forecast", place="Lagos",
                                days=bad)
                self.assertFalse(out["ok"])
                self.assertEqual(out["error_kind"], "bad_input")
                self.assertLess(len(out["error"]), 500)
        self.assertEqual(self.forecast_calls, [])
        # Shapes that worked before still work exactly.
        out = self.tool("forecast", place="Lagos", days="007")
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["days"]), 7)
        out = self.tool("forecast", place="Lagos",
                        days="0" * 5000 + "3")
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["days"]), 3)

    def test_huge_garbage_echo_is_bounded(self):
        # Regression: a 100k-char unknown action (and kin) was
        # reflected whole in the refusal, twice via error+text.
        cases = [
            lambda: self.tool("x" * 100000, place="Lagos"),
            lambda: self.tool("now", place="Lagos",
                              **{"k" * 100000: 1}),
            lambda: self.tool("now", place="Lagos",
                              **{f"k{i}": 1
                                 for i in range(5000)}),
            lambda: self.tool("feed", kinds="k" * 100000),
            lambda: self.tool("convert",
                              time="2026-10-02 15:00",
                              from_tz="Z" * 100000,
                              to_tz="UTC"),
        ]
        for call in cases:
            out = call()
            self.assertFalse(out["ok"])
            self.assertEqual(out["error_kind"], "bad_input")
            self.assertLess(len(out["error"]), 1000)
            self.assertLess(len(out["text"]), 1000)

    def test_garbage_param_types_refuse(self):
        for kw in ({"place": 123}, {"kinds": 123},
                   {"from_tz": 5}, {"time": ["x"]}):
            with self.subTest(kw=kw):
                out = self.tool("now", **kw)
                self.assertFalse(out["ok"])
                self.assertEqual(out["error_kind"], "bad_input")

    # -- default place honesty --------------------------------------

    def test_no_place_no_default_refuses_no_silent_new_york(self):
        for action in ("now", "forecast", "alerts"):
            with self.subTest(action=action):
                out = self.tool(action)
                self.assertFalse(out["ok"])
                self.assertEqual(out["error_kind"], "bad_input")
                self.assertIn("DEVON_WEATHER_PLACE", out["error"])
                self.assertNotIn("New York", out["text"])
        self.assertEqual(self.forecast_calls, [])

    def test_default_place_from_settings_named(self):
        settings = SimpleNamespace(
            weather=SimpleNamespace(location="Lagos"))
        out = make_tool(settings)("now")
        self.assertTrue(out["ok"])
        self.assertIn("Lagos", out["place"])
        self.assertEqual(out["default_place"], "Lagos")
        self.assertIn("settings", out["default_place_source"])

    def test_default_place_from_env_named(self):
        os.environ["DEVON_WEATHER_PLACE"] = "Miami"
        out = self.tool("now")
        self.assertTrue(out["ok"])
        self.assertIn("Miami", out["place"])
        self.assertIn("DEVON_WEATHER_PLACE",
                      out["default_place_source"])

    def test_blank_env_default_is_none_not_empty_place(self):
        os.environ["DEVON_WEATHER_PLACE"] = "   "
        out = self.tool("now")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")

    # -- feed --------------------------------------------------------

    def test_feed_tz_note_needs_no_default_place(self):
        out = self.tool("feed", kinds="tz-note")
        self.assertTrue(out["ok"])
        self.assertEqual([e["kind"] for e in out["entries"]],
                         ["tz-note"])
        self.assertIsNone(out["default_place"])

    def test_feed_weather_briefs_without_default_refuse(self):
        out = self.tool("feed")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("DEVON_WEATHER_PLACE", out["error"])

    def test_feed_unknown_kind_refuses(self):
        out = self.tool("feed", kinds="tz-note,bogus")
        self.assertFalse(out["ok"])
        self.assertIn("bogus", out["error"])

    def test_feed_with_configured_place_legacy_entries(self):
        settings = SimpleNamespace(
            weather=SimpleNamespace(location="Lagos"),
            timezone="Africa/Lagos")
        out = make_tool(settings)(
            "feed", kinds="weather-now,tz-note")
        self.assertTrue(out["ok"])
        self.assertEqual(out["tz"], "Africa/Lagos")
        self.assertEqual(out["default_place"], "Lagos")
        kinds = [e["kind"] for e in out["entries"]]
        self.assertEqual(kinds, ["weather-now", "tz-note"])
        for entry in out["entries"]:
            for key in ("kind", "title", "body", "at", "tz_abbr"):
                self.assertIn(key, entry)
        self.assertTrue(out["text"])

    # -- tz honesty --------------------------------------------------

    def test_tz_place_resolved(self):
        out = self.tool("tz", place="Lagos")
        self.assertTrue(out["ok"])
        self.assertEqual(out["tz"], "Africa/Lagos")
        self.assertFalse(out["fallback"])
        self.assertIn("Lagos", out["text"])

    def test_tz_unknown_place_fallback_labelled_not_mislabelled(self):
        settings = SimpleNamespace(timezone="Africa/Accra")
        out = make_tool(settings)("tz", place="Atlantis")
        self.assertTrue(out["ok"])
        self.assertTrue(out["fallback"])
        self.assertEqual(out["tz"], "Africa/Accra")
        self.assertEqual(out["requested_place"], "Atlantis")
        self.assertIn("no place matching", out["fallback_reason"])
        self.assertIn("owner-zone fallback", out["text"])
        self.assertIn("NOT Atlantis", out["text"])

    def test_tz_geocoder_down_fallback_labelled(self):
        def down(name):
            raise GeocodeUnavailable("geocoding service unreachable")

        with mock.patch.object(wx, "geocode", down):
            out = self.tool("tz", place="Lagos")
        self.assertTrue(out["ok"])
        self.assertTrue(out["fallback"])
        self.assertIn("unreachable", out["fallback_reason"])
        self.assertIn("NOT Lagos", out["text"])

    def test_tz_no_place_unconfigured_names_utc_default(self):
        out = self.tool("tz")
        self.assertTrue(out["ok"])
        self.assertEqual(out["tz"], "UTC")
        self.assertIn("default", out["tz_source"])
        self.assertIn("UTC default", out["text"])
        self.assertIn("no owner timezone configured", out["text"])

    def test_tz_no_place_configured_zone(self):
        settings = SimpleNamespace(timezone="Africa/Lagos")
        out = make_tool(settings)("tz")
        self.assertTrue(out["ok"])
        self.assertEqual(out["tz"], "Africa/Lagos")
        self.assertEqual(out["tz_source"], "settings timezone")
        self.assertNotIn("UTC default", out["text"])

    def test_tz_bogus_configured_zone_falls_back_named(self):
        settings = SimpleNamespace(timezone="Mars/Olympus")
        out = make_tool(settings)("tz")
        self.assertTrue(out["ok"])
        self.assertEqual(out["tz"], "UTC")
        self.assertTrue(out["fallback"])
        self.assertIn("Mars/Olympus", out["text"])
        self.assertIn("not a known IANA zone", out["text"])

    # -- convert ------------------------------------------------------

    def test_convert_legacy_shape(self):
        out = self.tool("convert", time="2026-10-02 15:00",
                        from_tz="America/New_York",
                        to_tz="Europe/London")
        self.assertTrue(out["ok"])
        for key in ("from", "to", "from_tz", "to_tz", "text"):
            self.assertIn(key, out)

    def test_convert_unix_epoch_zero_is_a_time_not_missing(self):
        out = self.tool("convert", time=0, from_tz="UTC",
                        to_tz="Africa/Lagos")
        self.assertTrue(out["ok"])

    def test_convert_missing_and_bogus_refuse(self):
        out = self.tool("convert", time="2026-10-02 15:00")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")
        out = self.tool("convert", time="2026-10-02 15:00",
                        from_tz="Mars/Olympus",
                        to_tz="Europe/London")
        self.assertFalse(out["ok"])
        self.assertIn("Mars/Olympus", out["error"])
        out = self.tool("convert", time="not a time",
                        from_tz="America/New_York",
                        to_tz="Europe/London")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertTrue(out["text"])


if __name__ == "__main__":
    unittest.main()
