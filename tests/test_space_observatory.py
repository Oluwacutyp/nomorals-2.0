"""Space observatory tests: injected rungs, local orbital math.

Fixtures mirror the live payload shapes probed 2026-12-26 from
CelesTrak / wheretheiss / Launch Library 2 / JPL CAD / SWPC /
Exoplanet Archive. Injected evidence must always read
"injected_fixture", never "live".
"""

import math
import sys
import types
import unittest
from datetime import datetime, timezone
from enum import Enum

from nomorals.tools.space_observatory import (
    ACTIONS, _fetch_json, kepler_eccentric_anomaly, parse_ask,
    propagate_iss, space_observatory)

NOW = datetime(2026, 12, 26, 6, 0, tzinfo=timezone.utc).timestamp()

ELEMENTS = [{
    "OBJECT_NAME": "ISS (ZARYA)", "OBJECT_ID": "1998-067A",
    "EPOCH": "2026-12-25T16:51:43.133184",
    "MEAN_MOTION": 15.4999616, "ECCENTRICITY": 0.0006647,
    "INCLINATION": 51.6324, "RA_OF_ASC_NODE": 72.1812,
    "ARG_OF_PERICENTER": 167.1757, "MEAN_ANOMALY": 192.9402,
    "NORAD_CAT_ID": 25544,
}]
ISS_FIX = {"name": "iss", "id": 25544, "latitude": -1.5835,
           "longitude": 65.6190, "altitude": 413.27,
           "velocity": 27600.0, "visibility": "daylight",
           "footprint": 4473.08, "timestamp": 1798264880}
LAUNCHES = {"count": 469, "next": None, "results": [
    {"id": "517a5db1", "name": "Long March 4B | Unknown Payload",
     "status": {"id": 1, "name": "Go for Launch", "abbrev": "Go"},
     "net": "2026-12-26T11:40:00Z",
     "net_precision": {"id": 2, "name": "Hour", "abbrev": "HR"},
     "lsp_name": "China Aerospace Science and Technology "
                 "Corporation",
     "mission": "Unknown Payload", "mission_type": "Unknown",
     "pad": "Launch Area 94 (SLS-2 / 603)",
     "location": "Jiuquan Satellite Launch Center, People's "
                 "Republic of China",
     "orbit": None, "window_start": "2026-12-26T11:32:00Z",
     "window_end": "2026-12-26T11:54:00Z"},
    {"id": "abc", "name": "Falcon 9 | Starlink",
     "status": {"id": 1, "name": "Go for Launch"},
     "net": "2026-12-27T01:00:00Z",
     "net_precision": {"name": "Minute"},
     "lsp_name": "SpaceX", "mission": "Starlink",
     "mission_type": "Communications", "pad": "SLC-40",
     "location": "Cape Canaveral, FL, USA", "orbit": "LEO",
     "window_start": "2026-12-27T01:00:00Z",
     "window_end": "2026-12-27T05:00:00Z"},
]}
NEO = {"signature": {"source": "NASA/JPL SBDB Close Approach "
                               "Data API", "version": "1.5"},
       "count": 2, "total": 12,
       "fields": ["des", "orbit_id", "jd", "cd", "dist",
                  "dist_min", "dist_max", "v_rel", "v_inf",
                  "t_sigma_f", "h"],
       "data": [
           ["2026 YE1", "2", "2461400.701", "2026-Dec-26 04:50",
            "0.0479754", "0.0477460", "0.0482050", "4.8358",
            "4.8243", "00:05", "25.698"],
           ["2026 YP", "3", "2461401.920", "2026-Dec-27 10:05",
            "0.0100000", "0.0099000", "0.0101000", "9.5",
            "9.4", "00:01", "22.0"],
       ]}
KP = [{"time_tag": "2026-12-26T00:00:00", "Kp": 2.33,
       "a_running": 9, "station_count": 8},
      {"time_tag": "2026-12-26T03:00:00", "Kp": 1.0,
       "a_running": 4, "station_count": 8}]
KP_FORECAST = [
    {"time_tag": "2026-12-26T03:00:00", "kp": 1.0,
     "observed": "observed", "noaa_scale": None},
    {"time_tag": "2026-12-26T06:00:00", "kp": 5.33,
     "observed": "predicted", "noaa_scale": "G1"},
    {"time_tag": "2026-12-26T09:00:00", "kp": 4.0,
     "observed": "predicted", "noaa_scale": None}]
WIND = [{"proton_speed": 476, "time_tag": "2026-12-26T05:56:00Z"}]
MAG = [{"bt": 3, "bz_gsm": -2, "time_tag": "2026-12-26T05:56:00Z"}]
ALERTS = [{"product_id": "EF3A",
           "issue_datetime": "2026-12-26 05:01:35.787",
           "message": "Space Weather Message Code: ALTEF3\r\n"
                      "Serial Number: 3793\r\n"
                      "Issue Time: 2026 Dec 26 0501 UTC\r\n\r\n"
                      "CONTINUED ALERT: Electron 2MeV Integral "
                      "Flux exceeded 1,000pfu\r\n"}]
EXOPLANETS = [
    {"pl_name": "TRAPPIST-1 e", "hostname": "TRAPPIST-1",
     "disc_year": 2017, "discoverymethod": "Transit",
     "pl_orbper": 6.101, "pl_rade": 0.92, "pl_bmasse": 0.692,
     "sy_dist": 12.43},
    {"pl_name": "HD 120056 b", "hostname": "HD 120056",
     "disc_year": 2026, "discoverymethod": "Radial Velocity",
     "pl_orbper": 324.5, "pl_rade": 12.5, "pl_bmasse": None,
     "sy_dist": 95.5659},
]


def fetch(url):
    if "celestrak.org" in url:
        return ELEMENTS
    if "wheretheiss" in url:
        return ISS_FIX
    if "ll.thespacedevs.com" in url:
        return LAUNCHES
    if "ssd-api.jpl.nasa.gov" in url:
        return NEO
    if "noaa-planetary-k-index-forecast" in url:
        return KP_FORECAST
    if "noaa-planetary-k-index" in url:
        return KP
    if "solar-wind-speed" in url:
        return WIND
    if "solar-wind-mag-field" in url:
        return MAG
    if "alerts.json" in url:
        return ALERTS
    if "exoplanetarchive" in url:
        return EXOPLANETS
    raise AssertionError(url)


def call(*args, **kwargs):
    kwargs.setdefault("_fetch", fetch)
    kwargs.setdefault("_now", lambda: NOW)
    return space_observatory(*args, **kwargs)


class SpaceObservatoryTests(unittest.TestCase):
    def test_status_no_network(self):
        out = space_observatory("status", _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIn("iss", out["actions"])
        self.assertEqual(out["provenance"]["evidence"],
                         "local_computed")
        self.assertEqual(out["provenance"]["network"],
                         "none claimed")

    def test_sources_keyless_allowlist(self):
        out = call("sources")
        self.assertTrue(out["ok"])
        self.assertIn("celestrak.org", out["allowed_hosts"])
        self.assertIn("none", out["keys_required"])

    def test_kepler_solver(self):
        self.assertAlmostEqual(
            kepler_eccentric_anomaly(1.0, 0.0), 1.0, places=12)
        for ecc in (0.0006647, 0.3, 0.7):
            e_anom = kepler_eccentric_anomaly(2.0, ecc)
            self.assertAlmostEqual(
                e_anom - ecc * math.sin(e_anom), 2.0, places=10)

    def test_propagate_iss_physical_ranges(self):
        when = datetime(2026, 12, 26, 6, 0, tzinfo=timezone.utc)
        out = propagate_iss(ELEMENTS[0], when)
        self.assertTrue(-52 < out["latitude"] < 52)
        self.assertTrue(-180 <= out["longitude"] <= 180)
        self.assertTrue(350 < out["altitude_km"] < 500)
        self.assertTrue(7.4 < out["velocity_km_s"] < 7.9)
        self.assertTrue(90 < out["period_minutes"] < 95)

    def test_iss_position_and_provenance(self):
        out = call("iss")
        self.assertTrue(out["ok"])
        self.assertEqual(out["mode"], "elements_propagated")
        self.assertTrue(12 < out["elements_age_hours"] < 14)
        self.assertIn("secular J2", out["model_note"])
        self.assertIn("not SGP4", out["model_note"])
        prov = out["provenance"]
        self.assertEqual(prov["evidence"], "injected_fixture")
        self.assertIn("celestrak", prov["rung"])
        self.assertEqual(prov["retrieved_at"], NOW)
        self.assertIsNone(out["passes"])

    def test_iss_passes_for_observer(self):
        out = call("iss", latitude=6.45, longitude=3.39, hours=72,
                   min_elevation=10)
        self.assertTrue(out["ok"])
        self.assertIn("elevation_deg", out["observer"])
        self.assertGreaterEqual(len(out["passes"]), 1)
        for row in out["passes"]:
            self.assertGreaterEqual(row["max_elevation_deg"], 10)
            self.assertLessEqual(row["rise_utc"], row["peak_utc"])
            self.assertLessEqual(row["peak_utc"], row["set_utc"])
            self.assertEqual(row["provenance"]["evidence"],
                             "injected_fixture")
        self.assertEqual(out["pass_window"]["scan_step_seconds"],
                         30)

    def test_iss_fallback_named_no_fake_passes(self):
        def fetch_down(url):
            if "celestrak" in url:
                raise ConnectionError("elements down")
            return fetch(url)
        out = space_observatory(
            "iss", latitude=6.45, longitude=3.39,
            _fetch=fetch_down, _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertEqual(out["mode"], "position_fallback")
        self.assertIsNone(out["passes"])
        self.assertIn("not faked", out["passes_note"])
        self.assertIn("wheretheiss", out["provenance"]["rung"])

    def test_iss_stale_elements_passes_refused(self):
        stale = [dict(ELEMENTS[0],
                      EPOCH="2026-12-10T00:00:00")]
        out = space_observatory(
            "iss", latitude=6.45, longitude=3.39,
            _fetch=lambda url: stale, _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIsNone(out["passes"])
        self.assertIn("refused", out["passes_note"])
        self.assertIn("stale_elements_warning", out)

    def test_iss_bad_point_and_caps_refused(self):
        self.assertFalse(call("iss", latitude=999,
                              longitude=3.39)["ok"])
        self.assertFalse(call("iss", latitude=True,
                              longitude=3.39)["ok"])
        self.assertFalse(call("iss", latitude=6.45)["ok"])
        out = call("iss", latitude=6.45, longitude=3.39, hours=73)
        self.assertFalse(out["ok"])
        self.assertIn("hours", out["error"])
        out = call("iss", latitude=6.45, longitude=3.39,
                   min_elevation=81)
        self.assertFalse(out["ok"])

    def test_launches_rows_countdown_provenance(self):
        out = call("launches", limit=2)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["total_upcoming"], 469)
        first = out["launches"][0]
        self.assertEqual(first["provider"],
                         "China Aerospace Science and Technology "
                         "Corporation")
        self.assertEqual(first["countdown_seconds"],
                         int(datetime(2026, 12, 26, 11, 40,
                                      tzinfo=timezone.utc)
                             .timestamp() - NOW))
        self.assertEqual(first["provenance"]["evidence"],
                         "injected_fixture")
        self.assertFalse(call("launches", limit=26)["ok"])

    def test_neo_conversions_closest_diameter(self):
        out = call("neo", days=14, limit=10)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["closest"]["designation"], "2026 YP")
        row = out["approaches"][1]
        self.assertAlmostEqual(row["distance_lunar"],
                               0.01 * 149597870.7 / 384400,
                               places=2)
        est = row["diameter_estimate"]
        self.assertLess(est["min_km"], est["max_km"])
        self.assertIn("estimate", est["basis"])
        self.assertEqual(row["provenance"]["evidence"],
                         "injected_fixture")

    def test_neo_caps_refused_not_clamped(self):
        self.assertFalse(call("neo", days=61)["ok"])
        self.assertFalse(call("neo", days=0)["ok"])
        self.assertFalse(call("neo", max_dist_au=1.0)["ok"])
        self.assertFalse(call("neo", sort="size")["ok"])

    def test_solar_composes_all_subrungs(self):
        out = call("solar")
        self.assertTrue(out["ok"])
        self.assertEqual(out["kp"]["latest"]["kp"], 1.0)
        self.assertEqual(out["kp_forecast"]["max_forecast_kp"],
                         5.33)
        self.assertEqual(out["solar_wind"]["proton_speed_km_s"],
                         476)
        self.assertEqual(out["imf"]["bz_gsm_nt"], -2)
        self.assertIn("southward", out["imf"]["bz_note"])
        self.assertIn("CONTINUED ALERT",
                      out["alerts"][0]["headline"])
        self.assertEqual(out["rungs_failed"], {})

    def test_solar_partial_failure_named(self):
        def fetch_partial(url):
            if "solar-wind-speed" in url:
                raise ConnectionError("wind down")
            return fetch(url)
        out = space_observatory("solar", _fetch=fetch_partial,
                                _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIn("solar_wind", out["rungs_failed"])
        self.assertIn("kp", out)

    def test_solar_all_down_is_rung_failed(self):
        def boom(url):
            raise ConnectionError("down")
        out = space_observatory("solar", _fetch=boom,
                                _now=lambda: NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")

    def test_exoplanet_search_and_recent(self):
        out = call("exoplanet", query="TRAPPIST-1", limit=5)
        self.assertTrue(out["ok"])
        self.assertEqual(out["mode"], "search")
        self.assertAlmostEqual(out["planets"][0]["distance_ly"],
                               round(12.43 * 3.26156, 2))
        out = call("exoplanet", limit=5)
        self.assertEqual(out["mode"], "recent_discoveries")
        self.assertIsNone(out["planets"][1]["mass_earth_masses"])

    def test_exoplanet_injection_guard(self):
        out = call("exoplanet", query="x' or '1'='1")
        self.assertFalse(out["ok"])
        self.assertIn("injection guard", out["error"])
        out = call("exoplanet", query="a; drop table pscomppars")
        self.assertFalse(out["ok"])

    def test_sky_brief_composes_and_names_failures(self):
        out = call("sky_brief", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        for lane in ("iss", "solar", "neo", "launches"):
            self.assertIn(lane, out)
        self.assertEqual(out["rungs_failed"], {})

        def fetch_no_launches(url):
            if "thespacedevs" in url:
                raise ConnectionError("rate limited")
            return fetch(url)
        out = space_observatory(
            "sky_brief", latitude=6.45, longitude=3.39,
            _fetch=fetch_no_launches, _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIn("launches", out["rungs_failed"])
        self.assertIn("iss", out)

    def test_ask_plain_words(self):
        self.assertEqual(parse_ask("where is the iss")["action"],
                         "iss")
        parsed = parse_ask("iss passes at 6.45, 3.39 next 24 hours")
        self.assertEqual(parsed["action"], "iss")
        self.assertEqual(parsed["hours"], 24)
        self.assertEqual(parsed["latitude"], 6.45)
        self.assertEqual(parse_ask("next launches")["action"],
                         "launches")
        parsed = parse_ask("asteroids near earth next 14 days")
        self.assertEqual((parsed["action"], parsed["days"]),
                         ("neo", 14))
        self.assertEqual(parse_ask("space weather")["action"],
                         "solar")
        self.assertEqual(parse_ask("aurora tonight")["action"],
                         "solar")
        parsed = parse_ask("exoplanets for TRAPPIST-1")
        self.assertEqual(parsed["query"], "trappist-1")
        self.assertEqual(parse_ask("sky brief at 6.45, 3.39")
                         ["action"], "sky_brief")
        self.assertFalse(parse_ask("sing me a song")["ok"])
        out = call("ask", text="next launches")
        self.assertTrue(out["ok"])

    def test_rung_failure_named(self):
        def boom(url):
            raise ConnectionError("down")
        out = space_observatory("neo", _fetch=boom,
                                _now=lambda: NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("neo rung failed", out["error"])

    def test_allowlist_guard_no_network(self):
        with self.assertRaises(ValueError):
            _fetch_json("https://evil.example.com/x.json")
        with self.assertRaises(ValueError):
            _fetch_json("http://celestrak.org/x.json")

    def test_unknown_action_refused(self):
        out = call("apod")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")

    def test_register_shape_graph_and_capabilities(self):
        class Capability(Enum):
            NET_OUT = "net.out"
            MEM_READ = "mem.read"

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = Capability
        saved = {k: sys.modules.get(k)
                 for k in ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        captured = {}

        class StubRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def decorator(fn):
                    captured["fn"] = fn
                    return fn
                return decorator

        try:
            from nomorals.tools.space_observatory import register
            register(StubRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        self.assertEqual(captured["name"], "space_observatory")
        self.assertIs(captured["needs_brain"], False)
        self.assertEqual(captured["capability"],
                         Capability.NET_OUT)
        self.assertEqual(set(captured["action_capabilities"]),
                         set(ACTIONS))
        self.assertEqual(
            captured["action_capabilities"]["status"],
            Capability.MEM_READ)
        graph = captured["metadata"]["graph"]
        self.assertEqual(
            set(graph),
            {"inputs", "outputs", "cost", "latency",
             "idempotency", "surfaces"})
        self.assertEqual(graph["idempotency"], "true")
        self.assertEqual(set(graph["surfaces"]),
                         {"brain", "http"})
        self.assertTrue(captured["annotations"]["idempotent"])


if __name__ == "__main__":
    unittest.main()
