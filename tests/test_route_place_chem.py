"""Route/places/chemistry organ: injected rungs, local tables.

No test touches the network; live shapes were probed against
Nominatim, Overpass, OSRM/FOSSGIS, PubChem and Transitous
(MOTIS plan/map-stops/stoptimes/geocode, Berlin) before writing.
"""
from __future__ import annotations

import unittest

from nomorals.tools.route_place_chem import (
    ELEMENTS, molar_mass_of, parse_ask, parse_formula,
    route_place_chem)


def fake_fetch(url, timeout_s=25, post_data=None):
    if "nominatim" in url and "/search" in url:
        return [{"display_name": "Lagos, Nigeria", "lat": "6.5244",
                 "lon": "3.3792", "category": "place", "type": "city",
                 "importance": 0.7, "osm_type": "node",
                 "osm_id": 123, "boundingbox": ["6.3", "6.7", "3.2", "3.5"],
                 "address": {"city": "Lagos", "country": "Nigeria"}}]
    if "nominatim" in url and "/reverse" in url:
        return {"display_name": "Igbobi, Lagos, Nigeria",
                "category": "place", "type": "suburb",
                "osm_type": "node", "osm_id": 456,
                "address": {"suburb": "Igbobi", "city": "Lagos"}}
    if "overpass" in url:
        return {"elements": [
            {"type": "node", "id": 1, "lat": 6.53, "lon": 3.38,
             "tags": {"name": "Far Pharmacy", "amenity": "pharmacy"}},
            {"type": "way", "id": 2,
             "center": {"lat": 6.525, "lon": 3.3795},
             "tags": {"name": "Near Pharmacy",
                      "amenity": "pharmacy"}}]}
    if "/route/" in url:
        return {"code": "Ok",
                "routes": [{"distance": 130890.8, "duration": 5467.4,
                            "legs": [{"distance": 130890.8,
                                      "duration": 5467.4,
                                      "summary": "A1",
                                      "steps": [
                                          {"name": "Ikorodu Road",
                                           "distance": 5000,
                                           "duration": 300,
                                           "maneuver": {
                                               "type": "depart",
                                               "modifier": "straight"}}]}]}],
                "waypoints": [
                    {"location": [3.3792, 6.5244], "name": "A1",
                     "distance": 11.0},
                    {"location": [3.947, 7.3775], "name": "",
                     "distance": 20.0}]}
    if "/table/" in url:
        if "7.4951,9.0579" in url:
            return {"code": "Ok",
                    "durations": [[0, 5467.4, None]],
                    "distances": [[0, 130890.8, None]]}
        import math
        seg = url.split("/table/v1/driving/")[1].split("?")[0]
        pts = [(float(a), float(b)) for a, b in
               (c.split(",") for c in seg.split(";"))]
        speed = 1.4 if "routed-foot" in url else 11.0
        durs, dists = [], []
        for lon, lat in pts:
            dy = (lat - pts[0][1]) * 111320.0
            dx = (lon - pts[0][0]) * 111320.0 * math.cos(
                math.radians(pts[0][1]))
            straight = math.hypot(dx, dy)
            dists.append(straight * 1.2)
            durs.append(straight * 1.2 / speed)
        return {"code": "Ok", "durations": [durs],
                "distances": [dists]}
    if "transitous" in url and "/geocode" in url:
        return [{"type": "STOP", "name": "S+U Alexanderplatz",
                 "id": "de-VBB_de:11000:900100003:1",
                 "lat": 52.5219, "lon": 13.4132,
                 "modes": ["SUBWAY", "TRAM", "BUS"]},
                {"type": "PLACE", "name": "Alexanderplatz",
                 "id": "way/1", "lat": 52.5219,
                 "lon": 13.4132}]
    if "transitous" in url and "/plan" in url:
        place = {"name": "S+U Berlin Hauptbahnhof",
                 "stopId": "de-VBB_de:11000:900003201:3:54",
                 "lat": 52.5251, "lon": 13.3694,
                 "tz": "Europe/Berlin", "track": "15",
                 "modes": ["SUBURBAN", "SUBWAY"],
                 "vertexType": "TRANSIT"}
        dest = dict(place, name="S Hackescher Markt",
                    stopId="de-VBB_de:11000:900100002:1:50",
                    lat=52.5227, lon=13.4025)
        return {"itineraries": [{
            "duration": 720, "transfers": 0,
            "startTime": "2026-12-28T10:00:00Z",
            "endTime": "2026-12-28T10:12:00Z",
            "legs": [
                {"mode": "WALK", "duration": 60,
                 "distance": 5.0, "realTime": False,
                 "startTime": "2026-12-28T10:00:00Z",
                 "endTime": "2026-12-28T10:01:00Z",
                 "from": {"name": "START", "lat": 52.5251,
                          "lon": 13.3694},
                 "to": place, "intermediateStops": []},
                {"mode": "METRO", "routeShortName": "S5",
                 "routeLongName": "",
                 "headsign": "S Strausberg Nord",
                 "agencyName": "S-Bahn Berlin GmbH",
                 "duration": 240, "distance": None,
                 "realTime": False, "cancelled": False,
                 "startTime": "2026-12-28T10:01:00Z",
                 "endTime": "2026-12-28T10:05:00Z",
                 "scheduledStartTime":
                     "2026-12-28T10:01:00Z",
                 "scheduledEndTime": "2026-12-28T10:05:00Z",
                 "from": place, "to": dest,
                 "intermediateStops": [
                     dict(place,
                          name="S+U Friedrichstr. Bhf "
                               "(Berlin)",
                          stopId="de-VBB_x:1",
                          lat=52.5204, lon=13.3872)]}]}]}
    if "transitous" in url and "/map/stops" in url:
        return [
            {"name": "Spandauer Str./Marienkirche",
             "stopId": "de-VBB_a::5", "lat": 52.5209,
             "lon": 13.4062, "tz": "Europe/Berlin",
             "modes": ["TRAM"], "vertexType": "TRANSIT",
             "description": "Tramsteig"},
            {"name": "Rotes Rathaus", "stopId": "de-VBB_b::1",
             "lat": 52.5188, "lon": 13.4079,
             "tz": "Europe/Berlin", "modes": ["BUS"],
             "vertexType": "TRANSIT"},
            {"name": "Far Away", "stopId": "de-VBB_c::1",
             "lat": 52.60, "lon": 13.50,
             "tz": "Europe/Berlin", "modes": ["BUS"],
             "vertexType": "TRANSIT"}]
    if "transitous" in url and "/stoptimes" in url:
        def entry(mode, route, headsign, dep):
            return {"mode": mode, "routeShortName": route,
                    "routeLongName": "", "headsign": headsign,
                    "agencyName": "Berliner Verkehrsbetriebe",
                    "realTime": False, "cancelled": False,
                    "tripCancelled": False,
                    "wheelchairAccessible": True,
                    "bikesAllowed": False,
                    "place": {"name": "Spandauer Str.",
                              "stopId": "de-VBB_a::2",
                              "lat": 52.5205, "lon": 13.4041,
                              "tz": "Europe/Berlin",
                              "departure": dep,
                              "scheduledDeparture": dep,
                              "arrival": dep,
                              "modes": ["TRAM", "BUS"],
                              "vertexType": "TRANSIT"},
                    "tripFrom": {"name": "Clara-Jaschke-Str."},
                    "tripTo": {"name": headsign}}
        return {"stopTimes": [
            entry("TRAM", "M5",
                  "Hohenschönhausen, Zingster Str.",
                  "2026-12-28T10:00:00Z"),
            entry("BUS", "100", "S+U Alexanderplatz",
                  "2026-12-28T10:01:00Z")]}
    if "/nearest/" in url:
        return {"code": "Ok", "waypoints": [
            {"location": [3.3793, 6.5245], "name": "A1",
             "distance": 11.08}]}
    if "pubchem" in url and "/synonyms" in url:
        return {"InformationList": {"Information": [
            {"CID": 2519, "Synonym": ["caffeine", "58-08-2"]}]}}
    if "pubchem" in url and "fastformula" in url:
        return {"PropertyTable": {"Properties": [
            {"CID": 5793, "MolecularFormula": "C6H12O6",
             "MolecularWeight": "180.16",
             "IUPACName": "glucose"}]}}
    if "pubchem" in url:
        return {"PropertyTable": {"Properties": [
            {"CID": 2519, "MolecularFormula": "C8H10N4O2",
             "MolecularWeight": "194.19",
             "IUPACName": "1,3,7-trimethylpurine-2,6-dione",
             "ConnectivitySMILES": "CN1C=NC2=C1C(=O)N(C(=O)N2C)C",
             "XLogP": -0.1, "HBondDonorCount": 0,
             "HBondAcceptorCount": 3, "RotatableBondCount": 0,
             "TPSA": 61.8}]}}
    raise AssertionError(url)


def call(**kw):
    kw.setdefault("fetch", fake_fetch)
    kw.setdefault("now", 0.0)
    return route_place_chem(**kw)


class TestLocalTables(unittest.TestCase):
    def test_periodic_table_complete(self):
        self.assertEqual(len(ELEMENTS), 118)
        self.assertEqual(ELEMENTS["Fe"]["atomic_number"], 26)
        self.assertEqual(ELEMENTS["Og"]["atomic_number"], 118)

    def test_element_lookup_forms(self):
        for q in ("Fe", "iron", "26"):
            out = call(action="element", query=q)
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["element"]["symbol"], "Fe")
        self.assertFalse(call(action="element", query="unobtanium")["ok"])
        cr = call(action="element", query="chromium")
        self.assertTrue(cr["element"]["configuration_exception_named"])

    def test_formula_parser_and_molar_mass(self):
        self.assertEqual(parse_formula("Ca(OH)2"),
                         {"Ca": 1, "O": 2, "H": 2})
        self.assertEqual(parse_formula("CuSO4·5H2O"),
                         {"Cu": 1, "S": 1, "O": 9, "H": 10})
        water = molar_mass_of("H2O")
        self.assertAlmostEqual(water["molar_mass_g_per_mol"],
                               18.015, places=3)
        acid = call(action="molar_mass", formula="H2SO4")
        self.assertAlmostEqual(acid["molar_mass_g_per_mol"],
                               98.072, places=3)
        self.assertFalse(call(action="molar_mass",
                              formula="Xx2")["ok"])
        self.assertFalse(call(action="molar_mass",
                              formula="H2O)")["ok"])
        self.assertFalse(call(action="molar_mass",
                              formula="h2o")["ok"])

    def test_constants_exact_vs_measured(self):
        c = call(action="constants", query="speed_of_light")
        self.assertTrue(c["exact"])
        self.assertEqual(c["value"], 299792458)
        g = call(action="constants", query="gravitational")
        self.assertFalse(g["exact"])
        self.assertIn("uncertainty", g)
        self.assertFalse(call(action="constants",
                              query="warp_factor")["ok"])

    def test_convert(self):
        out = call(action="convert", value=5, from_unit="miles",
                   to_unit="km")
        self.assertAlmostEqual(out["result"], 8.04672, places=5)
        temp = call(action="convert", value=100, from_unit="celsius",
                    to_unit="fahrenheit")
        self.assertAlmostEqual(temp["result"], 212.0, places=6)
        self.assertFalse(call(action="convert", value=1,
                              from_unit="km", to_unit="kg")["ok"])
        self.assertFalse(call(action="convert", value=-500,
                              from_unit="c", to_unit="k")["ok"])
        self.assertFalse(call(action="convert", value=1,
                              from_unit="furlong",
                              to_unit="km")["ok"])


class TestNetworkRungs(unittest.TestCase):
    def test_geocode_reverse(self):
        out = call(action="geocode", query="Lagos")
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["results"][0]["latitude"], 6.5244)
        rev = call(action="reverse", latitude=6.5244, longitude=3.3792)
        self.assertIn("Igbobi", rev["display_name"])
        self.assertFalse(call(action="reverse", latitude=999,
                              longitude=0)["ok"])

    def test_places_sorted_and_vocabulary(self):
        out = call(action="places", category="pharmacy",
                   latitude=6.5244, longitude=3.3792, radius_m=2000)
        self.assertEqual(out["results"][0]["name"], "Near Pharmacy")
        bad = call(action="places", category="casino",
                   latitude=6.5, longitude=3.3)
        self.assertFalse(bad["ok"])
        self.assertIn("vocabulary", bad["error"])
        self.assertFalse(call(action="places", category="cafe",
                              latitude=6.5, longitude=3.3,
                              radius_m=99999)["ok"])

    def test_route_points_and_names(self):
        out = call(action="route",
                   points="6.5244,3.3792;7.3775,3.9470")
        self.assertEqual(out["distance_m"], 130890.8)
        self.assertEqual(out["steps"][0]["road_name"], "Ikorodu Road")
        named = call(action="route", origin="Lagos",
                     destination="Ibadan", profile="foot")
        self.assertTrue(named["ok"])
        self.assertEqual(named["profile"], "foot")
        self.assertFalse(call(action="route",
                              points="6.5,3.3")["ok"])
        self.assertFalse(call(action="route",
                              points="6.5,3.3;7.3,3.9",
                              profile="teleport")["ok"])

    def test_matrix_unreachable_named(self):
        out = call(action="matrix", origins="6.5244,3.3792",
                   destinations="6.5244,3.3792;7.3775,3.9470;9.0579,7.4951")
        self.assertEqual(out["unreachable_pairs_named"], 1)
        self.assertIsNone(out["durations_s"][0][2])

    def test_nearest(self):
        out = call(action="nearest", latitude=6.5244, longitude=3.3792)
        self.assertEqual(out["results"][0]["road_name"], "A1")

    def test_compound_and_formula(self):
        out = call(action="compound", query="caffeine")
        self.assertEqual(out["cid"], 2519)
        self.assertEqual(out["molecular_formula"], "C8H10N4O2")
        self.assertAlmostEqual(out["local_molar_mass_check"],
                               194.194, places=2)
        self.assertIn("caffeine", out["synonyms"])
        f = call(action="formula", formula="C6H12O6", limit=3)
        self.assertEqual(f["results"][0]["cid"], 5793)
        self.assertFalse(call(action="formula",
                              formula="Zz9")["ok"])

    def test_rung_down_named(self):
        def boom(url, timeout_s=25, post_data=None):
            raise OSError("connection refused")
        out = route_place_chem(action="geocode", query="Lagos",
                               fetch=boom, now=0.0)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")

    def test_brief_composition(self):
        out = call(action="brief", query="Lagos", category="pharmacy")
        self.assertTrue(out["ok"])
        self.assertEqual(out["failed_rungs_named"], [])
        self.assertIn("places", out["parts"])


class TestAskAndCaps(unittest.TestCase):
    def test_parse_ask(self):
        self.assertEqual(parse_ask("route from Lagos to Ibadan"),
                         {"action": "route", "origin": "Lagos",
                          "destination": "Ibadan", "profile": "car"})
        self.assertEqual(
            parse_ask("pharmacies near 6.52, 3.38")["category"],
            "pharmacy")
        self.assertEqual(parse_ask("element iron")["action"],
                         "element")
        self.assertEqual(parse_ask("molar mass of H2SO4")["formula"],
                         "H2SO4")
        conv = parse_ask("convert 5 miles to km")
        self.assertEqual(conv["value"], 5.0)
        self.assertFalse(parse_ask("sing me a song")["ok"])

    def test_ask_end_to_end(self):
        out = call(action="ask", text="compound caffeine")
        self.assertEqual(out["cid"], 2519)
        out = call(action="ask", text="convert 5 miles to km")
        self.assertAlmostEqual(out["result"], 8.04672, places=5)

    def test_caps_refuse_named(self):
        self.assertFalse(call(action="geocode", query="x" * 201)["ok"])
        self.assertFalse(call(action="geocode", query="Lagos",
                              limit=26)["ok"])
        self.assertFalse(call(action="bogus")["ok"])
        status = call(action="status")
        self.assertEqual(status["elements"], 118)


class TestTransitIsochrone(unittest.TestCase):
    def test_transit_route_points_and_names(self):
        out = call(action="transit_route",
                   points="52.5251,13.3694;52.5200,13.4050",
                   depart_at="2026-12-28T10:00:00Z", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count"], 1)
        leg = out["itineraries"][0]["legs"][1]
        self.assertEqual(leg["route_short_name"], "S5")
        self.assertEqual(leg["agency"], "S-Bahn Berlin GmbH")
        self.assertFalse(leg["real_time"])
        self.assertEqual(
            leg["intermediate_stops"][0]["name"],
            "S+U Friedrichstr. Bhf (Berlin)")
        self.assertIn("provenance", leg)
        self.assertIn("coverage_note", out)
        named = call(action="transit_route",
                     origin="Berlin Hauptbahnhof",
                     destination="Alexanderplatz",
                     depart_at="2026-12-28T11:00:00+01:00",
                     modes="SUBWAY,METRO")
        self.assertTrue(named["ok"], named)
        self.assertEqual(named["depart_at"],
                         "2026-12-28T10:00:00Z")
        self.assertEqual(named["modes"], ["SUBWAY", "METRO"])

    def test_transit_caps_and_validation(self):
        self.assertFalse(call(
            action="transit_route",
            points="52.5,13.3;52.52,13.4", limit=11)["ok"])
        self.assertFalse(call(
            action="transit_route",
            points="52.5,13.3")["ok"])
        self.assertFalse(call(
            action="transit_route",
            points="52.5,13.3;52.52,13.4",
            depart_at="2026-12-28T10:00:00")["ok"])
        bad_mode = call(action="transit_stops", latitude=52.52,
                        longitude=13.405, modes="TELEPORT")
        self.assertFalse(bad_mode["ok"])
        self.assertIn("vocabulary", bad_mode["error"])
        self.assertFalse(call(
            action="transit_departures",
            stop_id="has space")["ok"])

    def test_transit_stops_radius_and_modes(self):
        out = call(action="transit_stops", latitude=52.52,
                   longitude=13.405, radius_m=1000, limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count"], 2)
        self.assertEqual(
            out["outside_radius_filtered_named"], 1)
        self.assertLessEqual(out["results"][0]["distance_m"],
                             out["results"][1]["distance_m"])
        tram = call(action="transit_stops", latitude=52.52,
                    longitude=13.405, radius_m=1000,
                    modes="TRAM")
        self.assertEqual(tram["count"], 1)
        self.assertEqual(tram["mode_filtered_named"], 1)

    def test_transit_departures_by_id_and_name(self):
        out = call(action="transit_departures",
                   stop_id="de-VBB_de:11000:900100515::5",
                   depart_at="2026-12-28T10:00:00Z", limit=5)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["results"][0]["route_short_name"],
                         "M5")
        self.assertEqual(out["results"][0]["headsign"],
                         "Hohenschönhausen, Zingster Str.")
        self.assertIn("provenance", out["results"][0])
        named = call(action="transit_departures",
                     query="Alexanderplatz",
                     depart_at="2026-12-28T10:00:00Z")
        self.assertTrue(named["ok"], named)
        self.assertTrue(named["stop_id"])
        bus = call(action="transit_departures",
                   stop_id="x", modes="BUS",
                   depart_at="2026-12-28T10:00:00Z")
        self.assertEqual(bus["count"], 1)
        self.assertEqual(bus["mode_filtered_named"], 1)

    def test_isochrone_grid_hull_and_method(self):
        out = call(action="isochrone", latitude=52.52,
                   longitude=13.405, profile="foot",
                   contours="5,10", radius_m=1000, grid=5)
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(out["cells"]), 25)
        small, big = out["contours"]
        self.assertLess(small["reachable_cells"],
                        big["reachable_cells"])
        self.assertGreater(big["area_km2_estimate"], 0)
        ring = big["hull_ring_lon_lat"]
        self.assertGreaterEqual(len(ring), 4)
        self.assertEqual(ring[0], ring[-1])
        self.assertIn("not a network polygon", out["method"])
        self.assertIn("provenance", out["cells"][0])
        self.assertEqual(
            set(big["sector_max_straight_distance_m"]),
            {"N", "NE", "E", "SE", "S", "SW", "W", "NW"})

    def test_isochrone_caps_refuse_named(self):
        for kw in ({"contours": "30,15"}, {"contours": "0"},
                   {"contours": "5,10,15,20,25"},
                   {"grid": 6}, {"grid": 13},
                   {"radius_m": 50}, {"profile": "teleport"}):
            out = call(action="isochrone", latitude=52.52,
                       longitude=13.405, **kw)
            self.assertFalse(out["ok"], kw)

    def test_reachable_filters_by_route_minutes(self):
        out = call(action="reachable", category="pharmacy",
                   latitude=6.5244, longitude=3.3792,
                   radius_m=2000, minutes=2, profile="foot")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["results"][0]["name"],
                         "Near Pharmacy")
        self.assertEqual(
            out["beyond_minutes_filtered_named"], 1)
        self.assertIn("route_duration_s", out["results"][0])
        self.assertFalse(call(
            action="reachable", category="pharmacy",
            latitude=6.5, longitude=3.3, minutes=121)["ok"])
        self.assertFalse(call(
            action="reachable", latitude=6.5,
            longitude=3.3)["ok"])

    def test_transit_ask_plain_words(self):
        parsed = parse_ask(
            "transit from Berlin Hauptbahnhof to "
            "Alexanderplatz")
        self.assertEqual(parsed["action"], "transit_route")
        self.assertEqual(
            parse_ask("departures from Alexanderplatz")
            ["action"], "transit_departures")
        self.assertEqual(
            parse_ask("bus stops near 52.52, 13.405")
            ["action"], "transit_stops")
        iso = parse_ask(
            "isochrone 15,30 minutes walk from 52.52, 13.405")
        self.assertEqual(iso["contours"], "15,30")
        self.assertEqual(iso["profile"], "foot")
        reach = parse_ask(
            "pharmacies within 15 minutes walk from "
            "6.52, 3.38")
        self.assertEqual(reach["action"], "reachable")
        self.assertEqual(reach["category"], "pharmacy")
        self.assertEqual(reach["minutes"], 15)
        out = call(action="ask",
                   text="departures from Alexanderplatz")
        self.assertTrue(out["ok"], out)

    def test_fetch_retries_transient_close_once(self):
        import json as _json
        import urllib.request
        from nomorals.tools import route_place_chem as mod
        calls = {"n": 0}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def geturl(self):
                return "https://api.transitous.org/api/v1/plan"

            def read(self, n):
                return _json.dumps({"ok": 1}).encode()

        def flaky(req, timeout=25):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ConnectionError("remote closed")
            return Resp()

        orig = urllib.request.urlopen
        urllib.request.urlopen = flaky
        try:
            out = mod._fetch_json(
                "https://api.transitous.org/api/v1/plan")
        finally:
            urllib.request.urlopen = orig
        self.assertEqual(out, {"ok": 1})
        self.assertEqual(calls["n"], 2)
        with self.assertRaises(ValueError):
            mod._fetch_json("https://example.com/x")

    def test_status_sources_and_docs(self):
        status = call(action="status")
        for action in ("transit_route", "transit_stops",
                       "transit_departures", "isochrone",
                       "reachable"):
            self.assertIn(action, status["actions"])
        sources = call(action="sources")
        self.assertIn("api.transitous.org",
                      sources["allowed_hosts"])
        self.assertIn("transit_route", sources["sources"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_ISOCHRONE.md").read_bytes()
        self.assertGreater(len(docs), 10_000)


if __name__ == "__main__":
    unittest.main()
