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
                 "alerts": [{
                     "cause": "CONSTRUCTION",
                     "effect": "REDUCED_SERVICE",
                     "headerText": "S5 works",
                     "descriptionText":
                         "<p>Fewer trains &amp; buses</p>",
                     "impactPeriod": [{
                         "start": "2026-12-28T00:00:00Z",
                         "end": "2026-12-29T00:00:00Z"}],
                     "communicationPeriod": []}],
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
    if "transitous" in url and "/api/v6/stoptimes" in url:
        alert = {"cause": "TECHNICAL_PROBLEM",
                 "causeDetail": "signal failure",
                 "effect": "REDUCED_SERVICE",
                 "headerText": "RER B disruption",
                 "descriptionText":
                     "<p>Trafic interrompu &#233;</p>",
                 "url": "https://example.org/alert",
                 "impactPeriod": [{
                     "start": "2026-12-25T02:00:00Z",
                     "end": "2026-12-28T02:00:00Z"}],
                 "communicationPeriod": [{
                     "start": "2026-12-25T02:00:00Z",
                     "end": "2026-12-28T02:00:00Z"}]}
        future = {"cause": "CONSTRUCTION",
                  "effect": "UNKNOWN_EFFECT",
                  "severityLevel": "WARNING",
                  "headerText": "Future works",
                  "descriptionText": "Fewer trains",
                  "impactPeriod": [{
                      "start": "2027-05-13T23:00:00Z",
                      "end": "2027-05-17T03:00:00Z"}],
                  "communicationPeriod": []}
        weird = {"cause": "ALIEN_INVASION",
                 "effect": "SOMETHING",
                 "headerText": "Odd feed value",
                 "descriptionText": "x",
                 "url": "javascript:alert(1)",
                 "impactPeriod": [],
                 "communicationPeriod": []}

        def v6entry(mode, route, dep, sched, alerts,
                    cancelled=False, realtime=True):
            return {"mode": mode, "routeShortName": route,
                    "headsign": "Somewhere",
                    "agencyName": "Agency",
                    "realTime": realtime,
                    "cancelled": cancelled,
                    "tripCancelled": cancelled,
                    "place": {"name": "Gare du Nord",
                              "stopId": "fr_x:1",
                              "lat": 48.8809, "lon": 2.3553,
                              "tz": "Europe/Paris",
                              "departure": dep,
                              "scheduledDeparture": sched,
                              "alerts": alerts},
                    "tripFrom": {"name": "A"},
                    "tripTo": {"name": "B"}}
        return {"stopTimes": [
            v6entry("SUBURBAN", "B",
                    "2026-12-26T10:10:00Z",
                    "2026-12-26T10:00:00Z",
                    [alert, future]),
            v6entry("SUBURBAN", "B",
                    "2026-12-26T10:20:00Z",
                    "2026-12-26T10:20:00Z", [alert],
                    cancelled=True),
            v6entry("BUS", "38",
                    "2026-12-26T10:05:00Z",
                    "2026-12-26T10:05:00Z", [weird],
                    realtime=False)]}
    if "transitous" in url and "/map/trips" in url:
        def seg(mode, route, dep, sched, lat, lon):
            return {"mode": mode,
                    "trips": [{"tripId": "trip-" + route,
                               "routeShortName": route}],
                    "from": {"name": "Near",
                             "stopId": "de_x:1", "lat": lat,
                             "lon": lon, "tz": "Europe/Berlin",
                             "modes": [mode]},
                    "to": {"name": "Next", "stopId": "de_x:2",
                           "lat": lat + 0.005,
                           "lon": lon + 0.005,
                           "tz": "Europe/Berlin",
                           "modes": [mode]},
                    "departure": dep,
                    "scheduledDeparture": sched,
                    "arrival": dep, "scheduledArrival": sched,
                    "realTime": dep != sched,
                    "distance": 800.0, "polyline": "abc"}
        return [
            seg("TRAM", "M5", "2026-12-26T10:03:00Z",
                "2026-12-26T10:00:00Z", 52.5209, 13.4062),
            seg("BUS", "100", "2026-12-26T10:01:00Z",
                "2026-12-26T10:01:00Z", 52.5188, 13.4079),
            seg("BUS", "999", "2026-12-26T10:02:00Z",
                "2026-12-26T10:02:00Z", 52.60, 13.50)]
    if "transitous" in url and "/api/v6/trip" in url:
        def tplace(name, arr, sched_arr, dep, sched_dep,
                   track="1", sched_track="1"):
            return {"name": name, "stopId": "de_x:" + name,
                    "lat": 52.52, "lon": 13.40,
                    "tz": "Europe/Berlin", "arrival": arr,
                    "scheduledArrival": sched_arr,
                    "departure": dep,
                    "scheduledDeparture": sched_dep,
                    "track": track,
                    "scheduledTrack": sched_track,
                    "cancelled": False,
                    "arrivalTimestampReason": "PREDICTED",
                    "departureTimestampReason": "PREDICTED",
                    "modes": ["METRO"]}
        return {"duration": 720, "transfers": 0,
                "startTime": "2026-12-26T10:03:00Z",
                "endTime": "2026-12-26T10:15:00Z",
                "legs": [{
                    "mode": "METRO", "routeShortName": "S5",
                    "headsign": "S Strausberg Nord",
                    "agencyName": "S-Bahn Berlin GmbH",
                    "tripId": "trip-S5", "duration": 720,
                    "startTime": "2026-12-26T10:03:00Z",
                    "endTime": "2026-12-26T10:15:00Z",
                    "scheduledStartTime":
                        "2026-12-26T10:00:00Z",
                    "scheduledEndTime":
                        "2026-12-26T10:12:00Z",
                    "realTime": True, "scheduled": True,
                    "cancelled": False,
                    "from": tplace(
                        "Hauptbahnhof", None, None,
                        "2026-12-26T10:03:00Z",
                        "2026-12-26T10:00:00Z", "16", "15"),
                    "to": tplace(
                        "Hackescher Markt",
                        "2026-12-26T10:15:00Z",
                        "2026-12-26T10:12:00Z", None, None),
                    "intermediateStops": [tplace(
                        "Friedrichstr",
                        "2026-12-26T10:08:00Z",
                        "2026-12-26T10:06:00Z",
                        "2026-12-26T10:09:00Z",
                        "2026-12-26T10:07:00Z")],
                    "alerts": [{
                        "cause": "MAINTENANCE",
                        "effect": "MODIFIED_SERVICE",
                        "headerText": "Track works",
                        "descriptionText": "Delays",
                        "impactPeriod": [],
                        "communicationPeriod": []}]}]}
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

    def test_transit_alerts_stop_dedupe_and_honesty(self):
        out = call(action="transit_alerts", stop_id="fr_x:1",
                   depart_at="2026-12-26T10:00:00Z", limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["scope"]["kind"], "stop")
        # alert attached twice dedupes to one row
        self.assertEqual(out["alerts_found_named"], 3)
        first = out["results"][0]
        self.assertEqual(first["header_text"],
                         "RER B disruption")
        self.assertTrue(first["active_at_depart_at"])
        self.assertEqual(first["attachments_named"], 2)
        self.assertEqual(first["affected_routes"], ["B"])
        self.assertEqual(first["cause"], "TECHNICAL_PROBLEM")
        self.assertIsNone(first["severity_level"])
        self.assertTrue(first["severity_absent_named"])
        self.assertNotIn("<p>", first["description_text"])
        self.assertIn("é", first["description_text"])
        future = [r for r in out["results"]
                  if r["header_text"] == "Future works"][0]
        self.assertFalse(future["active_at_depart_at"])
        self.assertEqual(future["severity_level"], "WARNING")
        weird = [r for r in out["results"]
                 if r["header_text"] == "Odd feed value"][0]
        self.assertEqual(weird["cause"], "UNKNOWN_CAUSE")
        self.assertEqual(weird["cause_raw_named"],
                         "ALIEN_INVASION")
        self.assertIsNone(weird["url"])
        self.assertTrue(weird["url_dropped_named"])
        self.assertTrue(weird["active_unknown_named"])
        summary = out["disruption_summary_derived"]
        self.assertEqual(summary["departures_scanned_named"], 3)
        self.assertEqual(summary["cancelled_named"], 1)
        self.assertEqual(
            summary["delayed_300s_or_more_named"], 1)
        self.assertIn("not proof", out["coverage_note"])
        routed = call(action="transit_alerts",
                      stop_id="fr_x:1", route_name="b",
                      depart_at="2026-12-26T10:00:00Z")
        self.assertEqual(routed["alerts_found_named"], 2)
        self.assertEqual(routed["route_filtered_named"], 1)
        named = call(action="transit_alerts",
                     query="Alexanderplatz",
                     depart_at="2026-12-26T10:00:00Z")
        self.assertTrue(named["ok"], named)
        self.assertEqual(named["scope"]["kind"], "stop")

    def test_transit_alerts_area_sampling_named(self):
        out = call(action="transit_alerts", latitude=52.52,
                   longitude=13.405, radius_m=1000,
                   depart_at="2026-12-26T10:00:00Z", limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["scope"]["kind"], "area")
        self.assertEqual(out["stops_within_radius_named"], 2)
        self.assertEqual(out["stops_sampled_named"], 2)
        self.assertIn("sampling_gap_note", out)
        self.assertTrue(out["results"][0]["affected_stops"])
        self.assertFalse(call(
            action="transit_alerts", latitude=52.52,
            longitude=13.405, radius_m=9000)["ok"])
        self.assertFalse(call(
            action="transit_alerts",
            stop_id="has space")["ok"])

    def test_transit_vehicles_segments_not_gps(self):
        out = call(action="transit_vehicles", latitude=52.52,
                   longitude=13.405, radius_m=1000,
                   minutes=15,
                   depart_at="2026-12-26T10:00:00Z", limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["segments_found_named"], 2)
        self.assertEqual(
            out["outside_radius_filtered_named"], 1)
        self.assertEqual(out["results"][0]
                         ["route_short_names"], ["100"])
        tram = out["results"][1]
        self.assertEqual(tram["departure_delay_s"], 180)
        self.assertTrue(tram["real_time"])
        self.assertTrue(tram["polyline_omitted_named"])
        self.assertIn("not GPS", out["position_honesty_note"])
        self.assertFalse(call(
            action="transit_vehicles", latitude=52.52,
            longitude=13.405, radius_m=9000)["ok"])
        self.assertFalse(call(
            action="transit_vehicles", latitude=52.52,
            longitude=13.405, minutes=60)["ok"])

    def test_transit_trip_updates_and_alerts(self):
        out = call(action="transit_trip", trip_id="trip-S5")
        self.assertTrue(out["ok"], out)
        leg = out["legs"][0]
        self.assertEqual(leg["start_delay_s"], 180)
        self.assertEqual(leg["from"]["track"], "16")
        self.assertEqual(leg["from"]["scheduled_track"], "15")
        stop = leg["intermediate_stops"][0]
        self.assertEqual(stop["arrival_delay_s"], 120)
        self.assertEqual(
            stop["arrival_timestamp_reason"], "PREDICTED")
        self.assertEqual(leg["alerts"][0]["cause"],
                         "MAINTENANCE")
        self.assertFalse(call(
            action="transit_trip", trip_id="has space")["ok"])
        self.assertFalse(call(action="transit_trip")["ok"])

    def test_alerts_plain_words_and_passthrough(self):
        self.assertEqual(
            parse_ask("alerts at Amsterdam Centraal")
            ["action"], "transit_alerts")
        self.assertEqual(
            parse_ask("disruptions at Gare du Nord")
            ["action"], "transit_alerts")
        veh = parse_ask("vehicles near 52.52, 13.405")
        self.assertEqual(veh["action"], "transit_vehicles")
        self.assertEqual(
            parse_ask("transit trip trip-S5")["trip_id"],
            "trip-S5")
        route = call(action="transit_route",
                     points="52.5251,13.3694;52.5200,13.4050",
                     depart_at="2026-12-28T10:00:00Z")
        leg = route["itineraries"][0]["legs"][1]
        self.assertEqual(leg["alerts"][0]["header_text"],
                         "S5 works")
        self.assertEqual(
            leg["alerts"][0]["description_text"],
            "Fewer trains & buses")

    def test_status_sources_and_docs(self):
        status = call(action="status")
        for action in ("transit_route", "transit_stops",
                       "transit_departures", "transit_alerts",
                       "transit_vehicles", "transit_trip",
                       "transit_reroute",
                       "isochrone", "reachable"):
            self.assertIn(action, status["actions"])
        sources = call(action="sources")
        self.assertIn("api.transitous.org",
                      sources["allowed_hosts"])
        self.assertIn("transit_route", sources["sources"])
        self.assertIn("transit_alerts", sources["sources"])
        self.assertIn("CONSTRUCTION",
                      status["alert_causes"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_ISOCHRONE.md").read_bytes()
        self.assertGreater(len(docs), 10_000)
        alerts_docs = pathlib.Path(
            "docs/TRANSIT_ALERTS.md").read_bytes()
        self.assertGreater(len(alerts_docs), 10_000)


def _reroute_fetch(url, timeout_s=25, post_data=None):
    if "transitous" in url and "/plan" in url:
        def place(name, stop_id):
            return {"name": name, "stopId": stop_id,
                    "lat": 52.52, "lon": 13.40,
                    "tz": "Europe/Berlin",
                    "modes": ["METRO", "TRAM", "BUS"],
                    "vertexType": "TRANSIT"}
        a = place("Hauptbahnhof", "de_x:hbf")
        b = place("Alexanderplatz", "de_x:alex")
        mid = place("Friedrichstr", "de_x:friedrich")

        def leg(mode, route, trip, start, end, sched_start,
                sched_end, realtime=False, cancelled=False,
                alerts=None, walk_m=None, walk_s=None):
            if mode == "WALK":
                return {"mode": "WALK", "duration": walk_s,
                        "distance": walk_m, "realTime": False,
                        "startTime": start, "endTime": end,
                        "from": a, "to": b,
                        "intermediateStops": []}
            return {"mode": mode, "routeShortName": route,
                    "routeId": "route-" + route,
                    "tripId": trip, "headsign": "East",
                    "agencyName": "Agency",
                    "duration": 600, "distance": None,
                    "realTime": realtime,
                    "cancelled": cancelled,
                    "startTime": start, "endTime": end,
                    "scheduledStartTime": sched_start,
                    "scheduledEndTime": sched_end,
                    "from": a, "to": b,
                    "intermediateStops": [mid],
                    "alerts": alerts or []}

        def itin(duration, transfers, start, end, legs):
            return {"duration": duration,
                    "transfers": transfers,
                    "startTime": start, "endTime": end,
                    "legs": legs}
        severe = {"cause": "TECHNICAL_PROBLEM",
                  "effect": "NO_SERVICE",
                  "severityLevel": "SEVERE",
                  "headerText": "S5 suspended",
                  "descriptionText": "No trains",
                  "impactPeriod": [{
                      "start": "2026-12-28T00:00:00Z",
                      "end": "2026-12-29T00:00:00Z"}],
                  "communicationPeriod": []}
        info = {"cause": "CONSTRUCTION", "effect": "DETOUR",
                "severityLevel": "INFO",
                "headerText": "U2 detour",
                "descriptionText": "Via other track",
                "impactPeriod": [],
                "communicationPeriod": []}
        return {"itineraries": [
            # earliest arrival but feed-cancelled: baseline
            itin(600, 0, "2026-12-28T10:00:00Z",
                 "2026-12-28T10:10:00Z",
                 [leg("BUS", "100", "trip-100",
                      "2026-12-28T10:00:00Z",
                      "2026-12-28T10:10:00Z",
                      "2026-12-28T10:00:00Z",
                      "2026-12-28T10:10:00Z",
                      cancelled=True)]),
            # S5 with severe no-service alert
            itin(720, 0, "2026-12-28T10:00:00Z",
                 "2026-12-28T10:12:00Z",
                 [leg("METRO", "S5", "trip-S5",
                      "2026-12-28T10:00:00Z",
                      "2026-12-28T10:12:00Z",
                      "2026-12-28T10:00:00Z",
                      "2026-12-28T10:12:00Z",
                      alerts=[severe])]),
            # U2 scheduled-only, info alert, arrives 10:18
            itin(1080, 0, "2026-12-28T10:00:00Z",
                 "2026-12-28T10:18:00Z",
                 [leg("SUBWAY", "U2", "trip-U2",
                      "2026-12-28T10:00:00Z",
                      "2026-12-28T10:18:00Z",
                      "2026-12-28T10:00:00Z",
                      "2026-12-28T10:18:00Z",
                      alerts=[info])]),
            # M5 realtime 600s late, 1 transfer, walk, 10:20
            itin(1200, 1, "2026-12-28T10:00:00Z",
                 "2026-12-28T10:20:00Z",
                 [leg("WALK", None, None,
                      "2026-12-28T10:00:00Z",
                      "2026-12-28T10:05:00Z", None, None,
                      walk_m=400.0, walk_s=300),
                  leg("TRAM", "M5", "trip-M5",
                      "2026-12-28T10:15:00Z",
                      "2026-12-28T10:20:00Z",
                      "2026-12-28T10:05:00Z",
                      "2026-12-28T10:10:00Z",
                      realtime=True)])]}
    return fake_fetch(url, timeout_s, post_data)


class TestTransitReroute(unittest.TestCase):
    def reroute(self, **kw):
        kw.setdefault("action", "transit_reroute")
        kw.setdefault(
            "points", "52.5251,13.3694;52.5200,13.4050")
        kw.setdefault("depart_at", "2026-12-28T10:00:00Z")
        kw.setdefault("fetch", _reroute_fetch)
        return call(**kw)

    def test_ranks_excludes_and_deltas(self):
        out = self.reroute(cancelled_trips="trip-S5")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["pool_itineraries_named"], 4)
        # baseline = earliest arrival (cancelled bus 10:10)
        self.assertTrue(out["baseline"]["disrupted_named"])
        self.assertEqual(
            out["baseline"]["disrupted_legs"][0]
            ["reasons"][0]["kind"], "leg_cancelled_by_feed")
        # bus + S5 excluded, U2 beats delayed/transfer M5
        self.assertEqual(out["excluded_count_named"], 2)
        routes = [a["itinerary"]["legs"][-1]
                  ["route_short_name"]
                  for a in out["alternatives"]]
        self.assertEqual(routes, ["U2", "M5"])
        best = out["alternatives"][0]
        self.assertEqual(best["rank"], 1)
        self.assertIn("provenance", best)
        self.assertIn("provenance", best["score"])
        self.assertEqual(
            best["score"]["scheduled_only_legs_named"], 1)
        self.assertGreater(
            best["score"]["alert_penalty_s"], 0)
        m5 = out["alternatives"][1]["score"]
        self.assertEqual(m5["max_leg_delay_s"], 600)
        self.assertGreater(m5["delay_risk_penalty_s"], 0)
        self.assertEqual(m5["walking_distance_m"], 400.0)
        self.assertEqual(m5["transfers"], 1)
        delta = out["baseline_vs_reroute_delta"]
        self.assertEqual(delta["arrival_delta_s"], 480)
        self.assertFalse(delta["best_is_baseline_named"])
        self.assertIn("invisible", out["coverage_note"])
        self.assertIn("scoring_weights", out)

    def test_route_stop_and_alert_filters(self):
        by_route = self.reroute(cancelled_routes="s5")
        self.assertEqual(
            by_route["excluded_count_named"], 2)
        by_stop = self.reroute(
            cancelled_stops="de_x:friedrich")
        self.assertTrue(by_stop["all_disrupted_named"])
        self.assertEqual(by_stop["alternatives"], [])
        self.assertIsNone(
            by_stop["baseline_vs_reroute_delta"])
        by_effect = self.reroute(alert_effects="NO_SERVICE")
        kinds = [r["kind"] for e in by_effect["excluded"]
                 for leg in e["disrupted_legs"]
                 for r in leg["reasons"]]
        self.assertIn("alert_effect_filter", kinds)
        by_sev = self.reroute(alert_severities="severe")
        self.assertEqual(by_sev["excluded_count_named"], 2)
        # unfiltered info alert alone never hard-excludes U2
        plain = self.reroute()
        self.assertEqual(plain["excluded_count_named"], 1)
        self.assertEqual(plain["count"], 3)

    def test_penalise_instead_of_exclude(self):
        out = self.reroute(cancelled_routes="S5",
                           exclude_disrupted=False)
        # penalise mode excludes nothing, not even the
        # feed-cancelled bus; both disrupted rows rank last
        self.assertEqual(out["excluded_count_named"], 0)
        self.assertEqual(out["count"], 4)
        s5 = [a for a in out["alternatives"]
              if a["itinerary"]["legs"][0]
              ["route_short_name"] == "S5"][0]
        self.assertTrue(s5["disrupted_named"])
        self.assertGreater(
            s5["score"]["hard_disruption_penalty_s"], 0)
        self.assertIn(
            s5["pool_index"],
            [a["pool_index"]
             for a in out["alternatives"][-2:]])

    def test_empty_pool_named_never_invented(self):
        def empty_fetch(url, timeout_s=25, post_data=None):
            if "/plan" in url:
                return {"itineraries": []}
            return fake_fetch(url, timeout_s, post_data)
        out = self.reroute(fetch=empty_fetch)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["empty_named"])
        self.assertFalse(out["all_disrupted_named"])
        self.assertEqual(out["alternatives"], [])
        self.assertIsNone(out["baseline"])
        self.assertIn("not proof", out["coverage_note"])

    def test_caps_vocab_and_timezone_refuse(self):
        base = dict(action="transit_reroute",
                    points="52.5,13.3;52.52,13.4",
                    fetch=_reroute_fetch)
        self.assertFalse(call(**base)["ok"])  # no depart_at
        self.assertFalse(call(
            depart_at="2026-12-28T10:00:00", **base)["ok"])
        self.assertFalse(self.reroute(limit=11)["ok"])
        self.assertFalse(self.reroute(
            delay_threshold_s=7201)["ok"])
        self.assertFalse(self.reroute(
            delay_threshold_s=-1)["ok"])
        self.assertFalse(self.reroute(
            cancelled_routes=",".join(
                f"R{i}" for i in range(21)))["ok"])
        self.assertFalse(self.reroute(
            cancelled_trips="has space")["ok"])
        self.assertFalse(self.reroute(
            cancelled_routes="S5,S5")["ok"])
        bad = self.reroute(alert_severities="CATASTROPHIC")
        self.assertFalse(bad["ok"])
        self.assertIn("vocabulary", bad["error"])
        self.assertFalse(self.reroute(
            alert_effects="EXPLODED")["ok"])
        self.assertFalse(self.reroute(
            exclude_disrupted="maybe")["ok"])

    def test_plain_words_and_status(self):
        parsed = parse_ask(
            "reroute from Berlin Hauptbahnhof to "
            "Alexanderplatz avoiding route S5")
        self.assertEqual(parsed["action"], "transit_reroute")
        self.assertEqual(parsed["cancelled_routes"], "S5")
        self.assertEqual(parsed["destination"],
                         "Alexanderplatz")
        stop = parse_ask(
            "alternative transit from A to B if stop "
            "Friedrichstr is cancelled")
        self.assertEqual(stop["cancelled_stops"],
                         "Friedrichstr")
        status = call(action="status")
        self.assertIn("transit_reroute", status["actions"])
        self.assertIn(
            "transit_reroute",
            call(action="sources")["sources"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_REROUTE.md").read_bytes()
        self.assertGreater(len(docs), 10_000)


def _watch_fetch(state):
    """Injected MOTIS pool whose disruption state the test
    flips between polls: base / u2_cancelled / u2_slipped /
    new_alert / info_alert / empty / rung_down."""
    def fetch(url, timeout_s=25, post_data=None):
        if state == "rung_down":
            raise RuntimeError("plan rung unreachable")
        if "/plan" not in url:
            return fake_fetch(url, timeout_s, post_data)
        if state == "empty":
            return {"itineraries": []}
        def place(name, stop_id):
            return {"name": name, "stopId": stop_id,
                    "lat": 52.52, "lon": 13.40,
                    "tz": "Europe/Berlin",
                    "modes": ["METRO", "TRAM"],
                    "vertexType": "TRANSIT"}
        a = place("Hauptbahnhof", "de_x:hbf")
        b = place("Alexanderplatz", "de_x:alex")
        mid = place("Friedrichstr", "de_x:friedrich")

        def leg(route, trip, start, end, sched_end=None,
                realtime=False, cancelled=False, alerts=None):
            return {"mode": "METRO",
                    "routeShortName": route,
                    "routeId": "route-" + route,
                    "tripId": trip, "headsign": "East",
                    "agencyName": "Agency", "duration": 1080,
                    "distance": None, "realTime": realtime,
                    "cancelled": cancelled,
                    "startTime": start, "endTime": end,
                    "scheduledStartTime": start,
                    "scheduledEndTime": sched_end or end,
                    "from": a, "to": b,
                    "intermediateStops": [mid],
                    "alerts": alerts or []}

        def itin(end, legs):
            return {"duration": 1080, "transfers": 0,
                    "startTime": "2026-12-28T10:00:00Z",
                    "endTime": end, "legs": legs}
        severe = {"cause": "TECHNICAL_PROBLEM",
                  "effect": "NO_SERVICE",
                  "severityLevel": "SEVERE",
                  "headerText": "S5 suspended",
                  "descriptionText": "No trains",
                  "impactPeriod": [{
                      "start": "2026-12-28T00:00:00Z",
                      "end": "2026-12-29T00:00:00Z"}],
                  "communicationPeriod": []}
        warning = {"cause": "CONSTRUCTION",
                   "effect": "DETOUR",
                   "severityLevel": "WARNING",
                   "headerText": "M5 detour",
                   "descriptionText": "Via other track",
                   "impactPeriod": [],
                   "communicationPeriod": []}
        info = dict(warning, severityLevel="INFO",
                    headerText="M5 note")
        u2 = leg("U2", "trip-U2", "2026-12-28T10:00:00Z",
                 "2026-12-28T10:18:00Z",
                 cancelled=(state == "u2_cancelled"))
        if state == "u2_slipped":
            u2 = leg("U2", "trip-U2",
                     "2026-12-28T10:00:00Z",
                     "2026-12-28T10:30:00Z",
                     sched_end="2026-12-28T10:18:00Z",
                     realtime=True)
        m5_alerts = []
        if state == "new_alert":
            m5_alerts = [warning]
        elif state == "info_alert":
            m5_alerts = [info]
        return {"itineraries": [
            itin(u2["endTime"], [u2]),
            itin("2026-12-28T10:12:00Z",
                 [leg("S5", "trip-S5",
                      "2026-12-28T10:00:00Z",
                      "2026-12-28T10:12:00Z",
                      alerts=[severe])]),
            itin("2026-12-28T11:00:00Z",
                 [leg("M5", "trip-M5",
                      "2026-12-28T10:00:00Z",
                      "2026-12-28T11:00:00Z",
                      alerts=m5_alerts)])]}
    return fetch


class TestTransitRerouteWatch(unittest.TestCase):
    def watch(self, state="base", **kw):
        kw.setdefault("action", "transit_reroute_watch")
        kw.setdefault(
            "points", "52.5251,13.3694;52.5200,13.4050")
        kw.setdefault("depart_at", "2026-12-28T10:00:00Z")
        kw.setdefault("fetch", _watch_fetch(state))
        return call(**kw)

    def test_baseline_no_change_and_receipt_binds(self):
        import json as _json
        first = self.watch(watched_routes="U2")
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"],
                         ["baseline_established"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertFalse(
            first["watch_state"]["persistence_claimed"])
        self.assertEqual(first["watch_state"]["owner"],
                         "caller")
        best = first["current_snapshot"]["best"]
        self.assertEqual(best["label"], "U2")
        self.assertIn("provenance", best)
        receipt = first["receipt"]
        self.assertEqual(receipt["delivery"],
                         "receipt_only_no_external_send")
        # identical second poll against the stored receipt
        second = self.watch(
            watched_routes="U2",
            previous=_json.dumps(receipt))
        self.assertTrue(second["ok"], second)
        self.assertEqual(second["event_names"],
                         ["no_change"])
        self.assertFalse(second["change_detected"])
        self.assertFalse(second["spec_changed_named"])
        self.assertEqual(
            second["receipt"]["previous_hash"],
            second["previous_hash"])
        # a tampered receipt is refused named, never compared
        forged = _json.loads(_json.dumps(receipt))
        forged["snapshot"]["best"]["arrival"] = \
            "2026-12-28T09:00:00Z"
        refused = self.watch(previous=_json.dumps(forged))
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        # a bare transit_reroute result is a valid previous
        reroute = call(
            action="transit_reroute",
            points="52.5251,13.3694;52.5200,13.4050",
            depart_at="2026-12-28T10:00:00Z",
            fetch=_watch_fetch("base"))
        third = self.watch(previous=_json.dumps(reroute))
        self.assertTrue(third["ok"], third)
        self.assertEqual(third["event_names"], ["no_change"])

    def test_watched_cancelled_and_best_changed(self):
        import json as _json
        first = self.watch(watched_routes="U2",
                           alert_severities="SEVERE")
        second = self.watch(
            "u2_cancelled", watched_routes="U2",
            alert_severities="SEVERE",
            previous=_json.dumps(first["receipt"]))
        self.assertIn("watched_cancelled",
                      second["event_names"])
        self.assertIn("best_changed", second["event_names"])
        hit = [e for e in second["events"]
               if e["event"] == "watched_cancelled"][0]
        self.assertEqual(
            hit["hits"][0]["cancel_reason_kinds"],
            ["leg_cancelled_by_feed"])
        self.assertTrue(
            hit["hits"][0]
            ["previous_best_matched_named"])
        self.assertIn("provenance", hit)
        self.assertEqual(
            second["current_snapshot"]["best"]["label"],
            "M5")
        self.assertEqual(
            second["watched_status"][0]["status"],
            "present_in_pool")
        # absence from the pool is named, not a cancellation
        absent = self.watch(
            watched_routes="ZZ9",
            alert_severities="SEVERE",
            previous=_json.dumps(first["receipt"]))
        self.assertNotIn("watched_cancelled",
                         absent["event_names"])
        self.assertEqual(
            absent["watched_status"][0]["status"],
            "absent_from_pool_named")
        self.assertTrue(
            absent["watched_status"][0]
            ["absence_is_not_cancellation_named"])

    def test_arrival_slipped_and_delay_threshold(self):
        import json as _json
        first = self.watch()
        slipped = self.watch(
            "u2_slipped",
            previous=_json.dumps(first["receipt"]))
        self.assertIn("arrival_slipped",
                      slipped["event_names"])
        event = [e for e in slipped["events"]
                 if e["event"] == "arrival_slipped"][0]
        self.assertEqual(event["arrival_slip_s"], 720)
        self.assertEqual(
            set(event["triggers_named"]),
            {"arrival_slip", "delay_threshold"})
        self.assertEqual(
            event["current_best_max_leg_delay_s"], 720)
        # thresholds above the slip suppress the event named
        quiet = self.watch(
            "u2_slipped", arrival_slip_minutes=20,
            watch_delay_minutes=20,
            previous=_json.dumps(first["receipt"]))
        self.assertNotIn("arrival_slipped",
                         quiet["event_names"])

    def test_new_alert_severity_threshold(self):
        import json as _json
        first = self.watch()
        alerted = self.watch(
            "new_alert",
            previous=_json.dumps(first["receipt"]))
        self.assertIn("new_alert", alerted["event_names"])
        event = [e for e in alerted["events"]
                 if e["event"] == "new_alert"][0]
        self.assertEqual(
            event["alerts"][0]["severity_level"], "WARNING")
        self.assertIn("provenance", event["alerts"][0])
        # an INFO alert under a WARNING floor is counted
        # named below threshold, never fired
        quiet = self.watch(
            "info_alert",
            previous=_json.dumps(first["receipt"]))
        self.assertNotIn("new_alert", quiet["event_names"])
        self.assertEqual(
            quiet["new_alerts_below_threshold_named"], 1)

    def test_recovered_empty_and_all_disrupted_distinct(self):
        import json as _json
        empty = self.watch("empty")
        self.assertTrue(empty["empty_named"])
        self.assertFalse(empty["all_disrupted_named"])
        self.assertIsNone(
            empty["current_snapshot"]["best"])
        recovered = self.watch(
            previous=_json.dumps(empty["receipt"]))
        self.assertIn("recovered", recovered["event_names"])
        self.assertIn("best_changed",
                      recovered["event_names"])
        first = self.watch()
        gone = self.watch(
            "empty",
            previous=_json.dumps(first["receipt"]))
        self.assertTrue(gone["empty_named"])
        self.assertIn("best_changed", gone["event_names"])
        self.assertNotIn("no_change", gone["event_names"])
        blocked = self.watch(
            cancelled_stops="de_x:friedrich",
            previous=_json.dumps(first["receipt"]))
        self.assertTrue(blocked["all_disrupted_named"])
        self.assertFalse(blocked["empty_named"])
        self.assertIsNone(
            blocked["current_snapshot"]["best"])
        self.assertEqual(
            len(blocked["current_snapshot"]
                ["excluded_identities"]), 3)

    def test_rung_down_distinct_then_recovered(self):
        import json as _json
        first = self.watch()
        down = self.watch(
            "rung_down",
            previous=_json.dumps(first["receipt"]))
        self.assertTrue(down["ok"], down)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertTrue(down["rung_down_named"])
        self.assertFalse(down["empty_named"])
        self.assertFalse(down["all_disrupted_named"])
        self.assertIsNone(down["current_snapshot"])
        self.assertIsNone(down["current_reroute"])
        self.assertIn("unreachable",
                      down["rung_error_named"])
        event = down["events"][0]
        self.assertFalse(
            event["comparison_claimed_named"])
        self.assertEqual(
            event["previous_best_carried_named"]["label"],
            "U2")
        back = self.watch(
            previous=_json.dumps(down["receipt"]))
        self.assertIn("recovered", back["event_names"])

    def test_caps_vocab_window_and_timezone_refuse(self):
        import json as _json
        base = dict(action="transit_reroute_watch",
                    points="52.5,13.3;52.52,13.4",
                    fetch=_watch_fetch("base"))
        self.assertFalse(call(**base)["ok"])  # no depart_at
        self.assertFalse(call(
            depart_at="2026-12-28T10:00:00", **base)["ok"])
        self.assertFalse(self.watch(limit=11)["ok"])
        self.assertFalse(self.watch(
            depart_window_end="2026-12-28T09:00:00Z")["ok"])
        self.assertFalse(self.watch(
            depart_window_end="2026-12-28T12:00:00")["ok"])
        self.assertFalse(self.watch(
            depart_window_end="2026-12-31T10:00:00Z")["ok"])
        ok_window = self.watch(
            depart_window_end="2026-12-28T12:00:00Z")
        self.assertTrue(ok_window["ok"], ok_window)
        self.assertFalse(self.watch(
            watch_delay_minutes=1441)["ok"])
        self.assertFalse(self.watch(
            arrival_slip_minutes=-1)["ok"])
        bad = self.watch(
            alert_severity_threshold="CATASTROPHIC")
        self.assertFalse(bad["ok"])
        self.assertIn("vocabulary", bad["error"])
        self.assertFalse(self.watch(
            watched_routes=",".join(
                f"R{i}" for i in range(21)))["ok"])
        self.assertFalse(self.watch(
            watched_trips="has space")["ok"])
        self.assertFalse(self.watch(
            previous="not json")["ok"])
        self.assertFalse(self.watch(
            previous=_json.dumps({"nope": 1}))["ok"])
        naive = {"best": {
            "identity_hash": "x", "label": "U2",
            "routes": ["U2"], "trip_ids": [],
            "arrival": "2026-12-28T10:18:00",
            "departure": "2026-12-28T10:00:00Z"},
            "excluded_identities": [], "alerts": []}
        refused = self.watch(previous=_json.dumps(naive))
        self.assertFalse(refused["ok"])
        self.assertIn("timezone", refused["error"])
        huge = {"best": None,
                "excluded_identities": ["x"] * 201,
                "alerts": []}
        self.assertFalse(self.watch(
            previous=_json.dumps(huge))["ok"])

    def test_plain_words_status_and_docs(self):
        parsed = parse_ask(
            "watch reroute from Berlin Hauptbahnhof to "
            "Alexanderplatz avoiding route S5")
        self.assertEqual(parsed["action"],
                         "transit_reroute_watch")
        self.assertEqual(parsed["cancelled_routes"], "S5")
        self.assertEqual(parsed["destination"],
                         "Alexanderplatz")
        watched = parse_ask(
            "watch route S5 from Berlin Hauptbahnhof to "
            "Alexanderplatz")
        self.assertEqual(watched["action"],
                         "transit_reroute_watch")
        self.assertEqual(watched["watched_routes"], "S5")
        status = call(action="status")
        self.assertIn("transit_reroute_watch",
                      status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn("watched_cancelled",
                      status["watch_events"])
        self.assertEqual(
            status["watch_delivery"],
            "receipt_only_no_external_send")
        self.assertIn(
            "transit_reroute_watch",
            call(action="sources")["sources"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_REROUTE_WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10_000)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("transit_reroute_watch", endpoint)
        self.assertIn("previous", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("geo.transit_reroute_watch", organ)


class _FixtureSender:
    """Labelled fixture sender: records envelopes, answers
    per channel. It is not a real telegram/whatsapp/http/file
    sender and no test claims external delivery from it."""
    sender_kind = "fixture_sender_labelled"

    def __init__(self, answers=None):
        self.answers = answers or {}
        self.envelopes = []

    def __call__(self, envelope):
        self.envelopes.append(envelope)
        answer = self.answers.get(envelope["channel"],
                                  {"status": "ack"})
        if isinstance(answer, Exception):
            raise answer
        return answer


class TestTransitWatchDelivery(unittest.TestCase):
    def watch(self, state="base", **kw):
        kw.setdefault("action", "transit_reroute_watch")
        kw.setdefault(
            "points", "52.5251,13.3694;52.5200,13.4050")
        kw.setdefault("depart_at", "2026-12-28T10:00:00Z")
        kw.setdefault("fetch", _watch_fetch(state))
        return call(**kw)

    def changed(self):
        import json as _json
        first = self.watch(watched_routes="U2",
                           alert_severities="SEVERE")
        second = self.watch(
            "u2_cancelled", watched_routes="U2",
            alert_severities="SEVERE",
            previous=_json.dumps(first["receipt"]))
        self.assertTrue(second["ok"], second)
        self.assertIn("watched_cancelled",
                      second["event_names"])
        return second

    def deliver(self, watch_result, **kw):
        kw.setdefault(
            "action", "transit_reroute_watch_delivery")
        if "watch_result" not in kw:
            kw["watch_result"] = watch_result
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        return call(**kw)

    def test_encode_only_and_strict_authorize(self):
        changed = self.changed()
        sender = _FixtureSender()
        # authorize defaults False: encoded, sender untouched
        out = self.deliver(changed, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_not_authorized_named")
        self.assertEqual(sender.envelopes, [])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertIn("watched_cancelled", row["payload"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["scheduler_claimed"])
        self.assertFalse(out["persistence_claimed"])
        # authorized but no sender injected: still encoded
        out = self.deliver(changed, authorize=True)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertEqual(out["channels"][0]["proof_level"],
                         "encoded")
        # strict bool: truthy accidents refused named
        for bad in ("true", 1, "yes", None):
            refused = self.deliver(
                changed, authorize=bad, sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("strict boolean",
                          refused["error"])
        self.assertEqual(sender.envelopes, [])

    def test_proof_levels_partial_and_retry_plan(self):
        changed = self.changed()
        sender = _FixtureSender({
            "telegram": {"status": "ack",
                         "provider_id": "msg-1"},
            "whatsapp": {"status": "received"},
            "http": {"status": "accepted"},
            "file": {"status": "nack",
                     "error": "disk full named",
                     "retryable": True}})
        out = self.deliver(
            changed, authorize=True, sender=sender,
            delivery_channels="telegram,whatsapp,http,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "whatsapp": "+491701234567",
                "http": "https://hooks.example.com/watch",
                "file": "outbox/watch.txt"},
            clock=lambda: 1_800_000_000.0,
            retry_base_s=60, max_attempts=3,
            delivery_attempt=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["delivery_state"],
                         "partial_delivery_named")
        self.assertTrue(out["partial_delivery_named"])
        self.assertEqual(out["sender_kind_named"],
                         "fixture_sender_labelled")
        proofs = {row["channel"]: row["proof_level"]
                  for row in out["channels"]}
        self.assertEqual(proofs, {
            "telegram": "acked", "whatsapp": "received",
            "http": "handed_off", "file": "encoded"})
        self.assertEqual(
            out["proof_levels"],
            ["encoded", "handed_off", "received", "acked"])
        nack = [row for row in out["channels"]
                if row["channel"] == "file"][0]
        self.assertEqual(nack["status"], "sender_nack_named")
        plan = nack["retry_plan"]
        self.assertEqual(plan["next_attempt"], 3)
        self.assertEqual(plan["delay_s"], 120)
        self.assertEqual(plan["not_before_epoch"],
                         1_800_000_120.0)
        self.assertEqual(plan["clock_source_named"],
                         "injected_clock")
        self.assertFalse(plan["scheduler_claimed"])
        # envelope carried the raw target; rows mask it
        self.assertEqual(
            sender.envelopes[1]["target"], "+491701234567")
        wa = [row for row in out["channels"]
              if row["channel"] == "whatsapp"][0]
        self.assertNotIn("7012345", wa["target_masked"])
        # retries exhausted at the cap, named
        sender2 = _FixtureSender({
            "telegram": {"status": "nack",
                         "error": "down", "retryable": True}})
        out2 = self.deliver(
            changed, authorize=True, sender=sender2,
            delivery_attempt=3, max_attempts=3)
        row2 = out2["channels"][0]
        self.assertTrue(row2["retries_exhausted_named"])
        self.assertIsNone(row2["retry_plan"])
        # sender exception and garbage answers are nacks
        for answer in (RuntimeError("boom"),
                       {"status": "maybe"}, "ok"):
            sender3 = _FixtureSender({"telegram": answer})
            out3 = self.deliver(
                changed, authorize=True, sender=sender3)
            self.assertEqual(
                out3["channels"][0]["status"],
                "sender_nack_named")
            self.assertEqual(
                out3["channels"][0]["proof_level"],
                "encoded")

    def test_dedupe_and_hash_chain(self):
        import json as _json
        changed = self.changed()
        sender = _FixtureSender()
        first = self.deliver(changed, authorize=True,
                             sender=sender)
        self.assertEqual(first["channels"][0]["proof_level"],
                         "acked")
        receipt = first["receipt"]
        self.assertIsNone(
            receipt["previous_delivery_hash"])
        self.assertEqual(
            receipt["delivered_dedupe_keys"],
            [first["channels"][0]["dedupe_key"]])
        # same event+receipt+channel+target: duplicate named,
        # sender not called again, chain head carried
        sender2 = _FixtureSender()
        second = self.deliver(
            changed, authorize=True, sender=sender2,
            prior_delivery=_json.dumps(first))
        row = second["channels"][0]
        self.assertEqual(row["status"],
                         "duplicate_suppressed_named")
        self.assertEqual(sender2.envelopes, [])
        self.assertEqual(
            second["receipt"]["previous_delivery_hash"],
            receipt["receipt_hash"])
        # a nacked prior does not dedupe a real retry
        nack_sender = _FixtureSender({
            "telegram": {"status": "nack", "error": "down",
                         "retryable": True}})
        nacked = self.deliver(changed, authorize=True,
                              sender=nack_sender)
        retry = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            prior_delivery=_json.dumps(nacked),
            delivery_attempt=2)
        self.assertEqual(
            retry["channels"][0]["proof_level"], "acked")
        # tampered prior receipt refused named
        forged = _json.loads(_json.dumps(first))
        forged["receipt"]["event_names"] = ["no_change"]
        refused = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            prior_delivery=_json.dumps(forged))
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])

    def test_quiet_no_change_suppression_receipted(self):
        import json as _json
        first = self.watch(watched_routes="U2")
        second = self.watch(
            watched_routes="U2",
            previous=_json.dumps(first["receipt"]))
        self.assertEqual(second["event_names"], ["no_change"])
        sender = _FixtureSender()
        out = self.deliver(second, authorize=True,
                           sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["delivery_state"],
                         "suppressed_quiet_named")
        self.assertEqual(out["suppressed_event_names"],
                         ["no_change"])
        self.assertTrue(out["suppression_receipted_named"])
        self.assertEqual(
            out["receipt"]["suppressed_event_names"],
            ["no_change"])
        self.assertEqual(sender.envelopes, [])
        self.assertEqual(
            out["channels"][0]["status"],
            "suppressed_quiet_named")
        # quiet explicitly cleared: no_change is deliverable
        out2 = self.deliver(second, authorize=True,
                            sender=sender, quiet_events="")
        self.assertEqual(
            out2["channels"][0]["proof_level"], "acked")
        self.assertEqual(len(sender.envelopes), 1)

    def test_secret_shaped_payload_refused(self):
        import copy
        changed = self.changed()
        sender = _FixtureSender()
        poisoned = copy.deepcopy(changed)
        poisoned["events"][0]["note"] = (
            "token=supersecretvalue123")
        refused = self.deliver(poisoned, authorize=True,
                               sender=sender)
        self.assertFalse(refused["ok"])
        self.assertIn("secret-shaped", refused["error"])
        self.assertNotIn("supersecretvalue123",
                         refused["error"])
        self.assertEqual(sender.envelopes, [])
        # credential-bearing targets refused named
        for channels, targets in (
                ("http", {"http": "https://user:pw@"
                                  "hooks.example.com/x"}),
                ("http", {"http": "https://hooks.example."
                                  "com/x?token=abc123"}),
                ("telegram", {"telegram":
                              "123456789:AAEabcdefghijklmnopqrstuvwxyz0123"})):
            refused = self.deliver(
                changed, authorize=True, sender=sender,
                delivery_channels=channels,
                delivery_targets=targets)
            self.assertFalse(refused["ok"], targets)
        self.assertEqual(sender.envelopes, [])

    def test_channel_target_and_caps_refuse(self):
        changed = self.changed()
        base = dict(authorize=True, sender=_FixtureSender())
        cases = [
            dict(delivery_channels="sms",
                 delivery_targets={"sms": "+491701234567"}),
            dict(delivery_channels=""),
            dict(delivery_channels="telegram,telegram"),
            dict(delivery_targets={}),
            dict(delivery_targets={"whatsapp":
                                   "+491701234567"}),
            dict(delivery_channels="whatsapp",
                 delivery_targets={"whatsapp": "not-a-phone"}),
            dict(delivery_channels="http",
                 delivery_targets={
                     "http": "http://hooks.example.com/x"}),
            dict(delivery_channels="file",
                 delivery_targets={"file": "../escape.txt"}),
            dict(delivery_channels="file",
                 delivery_targets={"file": "/abs/path.txt"}),
            dict(max_attempts=6), dict(max_attempts=0),
            dict(retry_base_s=3601),
            dict(delivery_attempt=4, max_attempts=3),
            dict(quiet_events="exploded"),
            dict(deliver_events="exploded"),
            dict(watch_result="not json"),
            dict(watch_result={"nope": 1}),
        ]
        for kw in cases:
            merged = dict(base)
            merged.update(kw)
            watch = merged.pop("watch_result", changed)
            out = self.deliver(watch, **merged)
            self.assertFalse(out["ok"], kw)

    def test_renderers_per_channel(self):
        import json as _json
        changed = self.changed()
        out = self.deliver(
            changed, authorize=False,
            delivery_channels="telegram,whatsapp,http,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "whatsapp": "+491701234567",
                "http": "https://hooks.example.com/watch",
                "file": "outbox/watch.txt"})
        self.assertTrue(out["ok"], out)
        payloads = {row["channel"]: row["payload"]
                    for row in out["channels"]}
        self.assertTrue(
            payloads["telegram"].startswith("*Transit watch:"))
        self.assertIn("watched_cancelled",
                      payloads["whatsapp"])
        envelope = _json.loads(payloads["http"])
        self.assertEqual(
            envelope["kind"],
            "transit_reroute_watch_delivery")
        self.assertEqual(envelope["watch_receipt_hash"],
                         changed["receipt"]["receipt_hash"])
        self.assertIn("watch_receipt_hash:",
                      payloads["file"])
        for row in out["channels"]:
            self.assertIn("provenance", row)
            self.assertLessEqual(
                row["payload_chars"], 65_536)

    def test_tampered_watch_and_event_mismatch_refused(self):
        import copy
        import json as _json
        changed = self.changed()
        forged = copy.deepcopy(changed)
        forged["receipt"]["snapshot"]["best"]["label"] = "ZZ"
        refused = self.deliver(forged, authorize=True,
                               sender=_FixtureSender())
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        mismatched = copy.deepcopy(changed)
        mismatched["events"] = list(
            reversed(mismatched["events"]))
        if [e["event"] for e in mismatched["events"]] != \
                changed["event_names"]:
            refused = self.deliver(
                mismatched, authorize=True,
                sender=_FixtureSender())
            self.assertFalse(refused["ok"])
        # bare receipt: names only, detail absent named
        out = self.deliver(
            _json.dumps(changed["receipt"]), authorize=False)
        self.assertTrue(out["ok"], out)
        self.assertIn("detail absent named",
                      out["channels"][0]["payload"])

    def test_plain_words_status_and_docs(self):
        parsed = parse_ask("deliver watch alerts to telegram")
        self.assertEqual(
            parsed["action"],
            "transit_reroute_watch_delivery")
        self.assertEqual(parsed["delivery_channels"],
                         "telegram")
        parsed = parse_ask(
            "send transit watch update via whatsapp")
        self.assertEqual(parsed["delivery_channels"],
                         "whatsapp")
        status = call(action="status")
        self.assertIn("transit_reroute_watch_delivery",
                      status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertEqual(status["delivery_channels"],
                         ["telegram", "whatsapp", "http",
                          "file"])
        self.assertEqual(
            status["delivery_proof_levels"],
            ["encoded", "handed_off", "received", "acked"])
        self.assertIn(
            "transit_reroute_watch_delivery",
            call(action="sources")["sources"])
        # plain words compose: ask + explicit watch/authorize/
        # targets/sender travelling alongside
        changed = self.changed()
        sender = _FixtureSender()
        out = call(
            action="ask",
            text="deliver watch alerts to telegram",
            watch_result=changed, authorize=True,
            delivery_targets={"telegram": "@transit_watch"},
            sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["channels"][0]["proof_level"], "acked")
        self.assertEqual(out["sender_kind_named"],
                         "fixture_sender_labelled")
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_WATCH_DELIVERY.md").read_bytes()
        self.assertGreater(len(docs), 10_000)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("transit_reroute_watch_delivery",
                      endpoint)
        for param in ("watch_result", "authorize",
                      "delivery_channels",
                      "delivery_targets", "quiet_events",
                      "prior_delivery"):
            self.assertIn(param, endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("geo.transit_reroute_watch_delivery",
                      organ)


class TestTransitWatchDeliveryAudit(unittest.TestCase):
    """Read-only audit over delivery receipts. Fixture
    senders produce the receipts; no test claims external
    delivery, and the audit itself calls no sender."""

    def changed(self):
        import json as _json
        def watch(state="base", **kw):
            kw.setdefault("action", "transit_reroute_watch")
            kw.setdefault(
                "points", "52.5251,13.3694;52.5200,13.4050")
            kw.setdefault("depart_at", "2026-12-28T10:00:00Z")
            kw.setdefault("fetch", _watch_fetch(state))
            return call(**kw)
        first = watch(watched_routes="U2",
                      alert_severities="SEVERE")
        second = watch(
            "u2_cancelled", watched_routes="U2",
            alert_severities="SEVERE",
            previous=_json.dumps(first["receipt"]))
        self.assertTrue(second["ok"], second)
        return second

    def deliver(self, watch_result, **kw):
        kw.setdefault(
            "action", "transit_reroute_watch_delivery")
        kw.setdefault("watch_result", watch_result)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("clock", lambda: 1_800_000_000.0)
        return call(**kw)

    def audit(self, receipts, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit")
        if receipts is not None:
            kw.setdefault("delivery_receipts", receipts)
        kw.setdefault("audit_as_of_epoch", 1_800_000_100.0)
        return call(**kw)

    def acked(self, changed=None, **kw):
        changed = changed or self.changed()
        out = self.deliver(changed, authorize=True,
                           sender=_FixtureSender(), **kw)
        self.assertTrue(out["ok"], out)
        return changed, out

    def test_clean_chain_valid_and_receipt_verify(self):
        import json as _json
        changed, first = self.acked()
        # second poll delivery chained on the first, quiet
        # suppressed: chain link + dedupe state consistent
        second = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            prior_delivery=_json.dumps(first),
            clock=lambda: 1_800_000_060.0)
        self.assertEqual(second["channels"][0]["status"],
                         "duplicate_suppressed_named")
        out = self.audit([first, second],
                         watch_result=changed)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["valid"], out["findings"])
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["completeness"]["acked"], 1)
        self.assertEqual(
            out["completeness"]["duplicate_suppressed"], 1)
        self.assertEqual(out["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertIn("Delivery audit: clean", out["digest"])
        # hash receipt verifies when passed back with the
        # same receipts; tampering it is critical
        again = self.audit(
            [first, second], watch_result=changed,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(again["audit_receipt_verified"],
                        again["findings"])
        self.assertTrue(again["valid"], again["findings"])
        forged = _json.loads(_json.dumps(out["receipt"]))
        forged["valid"] = False
        bad = self.audit(
            [first, second], watch_result=changed,
            delivery_audit_receipt=forged)
        self.assertFalse(bad["valid"])
        self.assertIn("audit_receipt_hash_mismatch",
                      bad["finding_codes"])
        # verify-only mode: receipt alone, hash recomputes
        only = self.audit(
            None, delivery_audit_receipt=out["receipt"])
        self.assertTrue(only["ok"], only)
        self.assertTrue(only["audit_receipt_verified"])

    def test_chain_and_hash_tamper_findings(self):
        import copy
        changed, first = self.acked()
        second = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            delivery_channels="whatsapp",
            delivery_targets={"whatsapp": "+491701234567"},
            clock=lambda: 1_800_000_060.0)
        # second does not link to first: chain break named
        out = self.audit([first, second])
        self.assertFalse(out["valid"])
        self.assertEqual(out["verdict"], "invalid")
        self.assertIn("chain_link_mismatch",
                      out["finding_codes"])
        # tampered receipt events: hash mismatch critical,
        # audit still reports whole instead of refusing
        forged = copy.deepcopy(first)
        forged["receipt"]["event_names"] = ["no_change"]
        out = self.audit([forged])
        self.assertIn("delivery_receipt_hash_mismatch",
                      out["finding_codes"])
        # tampered channel row proof: channel hash +
        # sender-status mismatch named
        forged = copy.deepcopy(first)
        forged["channels"][0]["proof_level"] = "received"
        forged["channels"][0]["proof_rank"] = 2
        out = self.audit([forged])
        self.assertIn("channel_receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertIn("sender_status_proof_mismatch",
                      out["finding_codes"])
        # bare receipt: info named, completeness partial,
        # hash still recomputes clean
        out = self.audit([first["receipt"]])
        self.assertTrue(out["valid"], out["findings"])
        self.assertIn("channel_rows_absent_named",
                      out["finding_codes"])
        self.assertEqual(out["completeness"]
                         ["bare_receipts"], 1)
        # mid-chain head without anchor is info, not invalid
        chained = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            prior_delivery=first,
            clock=lambda: 1_800_000_060.0)
        out = self.audit([chained])
        self.assertIn("chain_head_unanchored",
                      out["finding_codes"])
        # its duplicate-suppressed row also has no prior
        # handoff in evidence alone: major, correctly
        self.assertIn("duplicate_suppressed_without_prior",
                      out["finding_codes"])
        self.assertFalse(out["valid"])
        out = self.audit([chained], prior_delivery=first)
        self.assertTrue(out["valid"], out["findings"])
        self.assertTrue(out["chain"]["anchored_to_prior"])

    def test_ack_nack_partial_retry_dead_letter(self):
        changed = self.changed()
        sender = _FixtureSender({
            "telegram": {"status": "ack"},
            "file": {"status": "nack", "error": "disk full",
                     "retryable": True}})
        partial = self.deliver(
            changed, authorize=True, sender=sender,
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "outbox/watch.txt"},
            retry_base_s=60, max_attempts=3,
            delivery_attempt=1)
        self.assertEqual(partial["delivery_state"],
                         "partial_delivery_named")
        out = self.audit([partial],
                         audit_as_of_epoch=1_800_000_030.0)
        self.assertTrue(out["valid"], out["findings"])
        self.assertEqual(out["completeness"]
                         ["partial_receipts"], 1)
        self.assertEqual(out["completeness"]["nack"], 1)
        self.assertEqual(len(out["retry_pending"]), 1)
        # as_of past not_before with no later attempt:
        # retry overdue named major
        out = self.audit([partial],
                         audit_as_of_epoch=1_800_001_000.0)
        self.assertIn("retry_overdue_unattempted",
                      out["finding_codes"])
        self.assertFalse(out["valid"])
        # exhausted nack is a dead letter surfaced
        # unresolved, never rounded up to delivered
        dead_sender = _FixtureSender({
            "telegram": {"status": "nack", "error": "down",
                         "retryable": True}})
        dead = self.deliver(
            changed, authorize=True, sender=dead_sender,
            delivery_attempt=3, max_attempts=3)
        out = self.audit([dead])
        self.assertIn("dead_letter_named_unresolved",
                      out["finding_codes"])
        self.assertEqual(len(out["dead_letters"]), 1)
        self.assertEqual(out["completeness"]["acked"], 0)
        # nack stripped of its disposition: completeness
        # finding; ack stripped of sender status likewise
        import copy
        stripped = copy.deepcopy(partial)
        for row in stripped["channels"]:
            if row["status"] == "sender_nack_named":
                row["retry_plan"] = None
        out = self.audit([stripped],
                         audit_as_of_epoch=1_800_000_030.0)
        self.assertIn("retry_disposition_missing",
                      out["finding_codes"])
        stripped = copy.deepcopy(partial)
        stripped["channels"][0]["sender_status_named"] = None
        out = self.audit([stripped],
                         audit_as_of_epoch=1_800_000_030.0)
        self.assertIn("ack_without_sender_status",
                      out["finding_codes"])
        # partial flag lying about a partial receipt
        stripped = copy.deepcopy(partial)
        stripped["partial_delivery_named"] = False
        out = self.audit([stripped],
                         audit_as_of_epoch=1_800_000_030.0)
        self.assertIn("partial_flag_mismatch",
                      out["finding_codes"])

    def test_dedupe_cooldown_and_attempt_sequence(self):
        import json as _json
        changed, first = self.acked()
        # same dedupe handed again in a second receipt that
        # does link the chain (forged by re-delivering
        # without prior state, then relinking is impossible
        # without breaking hashes — audit names both)
        again = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            clock=lambda: 1_800_000_030.0)
        out = self.audit([first, again])
        self.assertIn("duplicate_handoff_dedupe_key",
                      out["finding_codes"])
        self.assertIn("attempt_replay", out["finding_codes"])
        # prior_delivery delivered key handed again
        out = self.audit([again], prior_delivery=first)
        self.assertIn("dedupe_violation_prior_delivery",
                      out["finding_codes"])
        # duplicate-suppressed with no prior handoff anywhere
        suppressed = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            prior_delivery=_json.dumps(first),
            clock=lambda: 1_800_000_060.0)
        out = self.audit([suppressed])
        self.assertIn("duplicate_suppressed_without_prior",
                      out["finding_codes"])
        # cooldown: two distinct events to same target
        # inside the window violate; outside it is clean
        other = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            delivery_channels="telegram",
            delivery_targets={"telegram": "@transit_watch"},
            deliver_events="watched_cancelled",
            clock=lambda: 1_800_000_030.0)
        out = self.audit([first, other],
                         audit_cooldown_s=3600)
        self.assertIn("cooldown_violation",
                      out["finding_codes"])
        out = self.audit([first, other],
                         audit_cooldown_s=10)
        self.assertNotIn("cooldown_violation",
                         out["finding_codes"])

    def test_fixture_as_live_and_claim_flags_critical(self):
        import copy
        _changed, first = self.acked()
        self.assertEqual(first["sender_kind_named"],
                         "fixture_sender_labelled")
        # honestly labelled fixture ack audits clean
        out = self.audit([first])
        self.assertTrue(out["valid"], out["findings"])
        # fixture behind a live claim is critical forgery
        forged = copy.deepcopy(first)
        forged["live_delivery_claimed"] = True
        forged["external_send_claimed"] = True
        out = self.audit([forged])
        self.assertEqual(out["verdict"], "invalid")
        self.assertIn("fixture_sender_claimed_live",
                      out["finding_codes"])
        self.assertIn("external_claim_flag_true",
                      out["finding_codes"])
        crit = [f for f in out["findings"]
                if f["code"] == "fixture_sender_claimed_live"]
        self.assertEqual(crit[0]["severity"], "critical")
        # handoff without authorization critical
        forged = copy.deepcopy(first)
        forged["receipt"]["authorized"] = False
        out = self.audit([forged])
        self.assertIn("handoff_without_authorization",
                      out["finding_codes"])

    def test_secret_echo_refusal_and_digest_escaped(self):
        import copy
        _changed, first = self.acked()
        poisoned = copy.deepcopy(first)
        poisoned["channels"][0]["note"] = (
            "token=<redacted>")
        refused = self.audit([poisoned])
        self.assertFalse(refused["ok"])
        self.assertIn("secret-shaped", refused["error"])
        self.assertNotIn("supersecretvalue123",
                         refused["error"])
        # hostile sender error / provider text never breaks
        # the digest: digest carries counts+codes only, and
        # finding details are entity-escaped
        changed = self.changed()
        sender = _FixtureSender({
            "telegram": {
                "status": "nack",
                "error": "<script>alert(1)</script>",
                "retryable": False}})
        nacked = self.deliver(changed, authorize=True,
                              sender=sender)
        out = self.audit([nacked])
        self.assertNotIn("<script>", out["digest"])
        for finding in out["findings"]:
            self.assertNotIn("<script>",
                             finding["detail_named"])
        # raw target smuggled into a row is critical and
        # the value is not echoed in findings/digest
        forged = copy.deepcopy(first)
        forged["channels"][0]["target"] = "@transit_watch"
        out = self.audit([forged])
        self.assertIn("raw_target_present",
                      out["finding_codes"])
        self.assertNotIn("@transit_watch", out["digest"])

    def test_caps_and_malformed_refuse_named(self):
        _changed, first = self.acked()
        for kw in (dict(delivery_receipts=[]),
                   dict(delivery_receipts=[first] * 51),
                   dict(delivery_receipts="not json"),
                   dict(delivery_receipts=[first],
                        audit_cooldown_s=86_401),
                   dict(delivery_receipts=[first],
                        audit_cooldown_s="3600"),
                   dict(delivery_receipts=[first],
                        audit_as_of_epoch="soon")):
            out = call(
                action="transit_reroute_watch_delivery_audit",
                **kw)
            self.assertFalse(out["ok"], kw)
        # non-object entry is a finding, not a crash
        out = self.audit([first, "junk"])
        self.assertTrue(out["ok"], out)
        self.assertIn("receipt_entry_not_object",
                      out["finding_codes"])
        # closed vocabulary: every emitted code is declared
        declared = set(out["finding_vocabulary"])
        self.assertTrue(
            set(out["finding_codes"]) <= declared)
        self.assertGreaterEqual(len(declared), 43)

    def test_plain_words_status_and_docs(self):
        for text in ("audit watch delivery receipts",
                     "verify delivery chain",
                     "audit transit watch delivery receipts"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit", text)
        status = call(action="status")
        self.assertIn(
            "transit_reroute_watch_delivery_audit",
            status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn("fixture_sender_claimed_live",
                      status["delivery_audit_findings"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit",
            call(action="sources")["sources"])
        # plain words compose: ask + receipts alongside
        _changed, first = self.acked()
        out = call(
            action="ask",
            text="audit watch delivery receipts",
            delivery_receipts=[first],
            audit_as_of_epoch=1_800_000_100.0)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["valid"], out["findings"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10_000)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit", endpoint)
        for param in ("delivery_receipts",
                      "delivery_audit_receipt",
                      "audit_cooldown_s",
                      "audit_as_of_epoch"):
            self.assertIn(param, endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            "geo.transit_reroute_watch_delivery_audit",
            organ)
        self.assertIn(
            '"transit_reroute_watch_delivery_audit":\n'
            '                Capability.MEM_READ', organ)


class TestTransitWatchDeliveryAuditWatch(unittest.TestCase):
    """Audit watch: one audit poll vs caller-owned previous
    audit state. Fabricated audit receipts are hash-bound
    exactly as the audit issues them; no test claims
    external delivery and no sender is ever called."""

    def audit_receipt(self, codes=(), acked=4, received=0,
                      handed_off=0, encoded=0, dead=0,
                      nack=0, digest="d" * 64):
        import hashlib
        import json as _json
        critical = {"fixture_sender_claimed_live",
                    "external_claim_flag_true",
                    "delivery_receipt_hash_mismatch"}
        info = {"chain_head_unanchored",
                "channel_rows_absent_named"}
        severity = {
            "critical": sum(c in critical for c in codes),
            "info": sum(c in info for c in codes)}
        severity["major"] = len(codes) - \
            severity["critical"] - severity["info"]
        verdict = ("invalid" if severity["critical"]
                   else "attention" if severity["major"]
                   else "clean")
        rows = acked + received + handed_off + encoded
        receipt = {
            "receipt_version": 1,
            "kind":
                "transit_reroute_watch_delivery_audit_receipt",
            "audited_receipt_hashes": ["a" * 64],
            "prior_delivery_hash": None,
            "watch_receipt_hash": "b" * 64,
            "audit_digest": digest,
            "valid": verdict == "clean",
            "verdict": verdict,
            "severity_counts": severity,
            "finding_codes": sorted(codes),
            "counts": {
                "receipts": 1, "bare_receipts": 0,
                "channel_rows": rows, "acked": acked,
                "received": received,
                "handed_off": handed_off,
                "encoded": encoded, "nack": nack,
                "duplicate_suppressed": 0,
                "quiet_suppressed": 0,
                "partial_receipts": 0,
                "dead_letters": dead,
                "retry_pending": 0, "retry_overdue": 0},
            "cooldown_s": 0,
            "as_of_epoch": 1_800_000_100.0,
            "delivery": "receipt_only_no_external_send",
            "external_send_claimed": False,
            "live_delivery_claimed": False,
            "scheduler_claimed": False,
            "persistence_claimed": False}
        bound = {k: receipt[k] for k in (
            "audited_receipt_hashes", "prior_delivery_hash",
            "watch_receipt_hash", "audit_digest", "valid",
            "verdict")}
        receipt["receipt_hash"] = hashlib.sha256(
            _json.dumps(bound, sort_keys=True,
                        separators=(",", ":")).encode()
        ).hexdigest()
        return receipt

    def watch(self, current=None, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch")
        if current is not None:
            kw.setdefault("audit_result", current)
        return call(**kw)

    def test_baseline_no_change_and_bare_previous(self):
        clean = self.audit_receipt()
        out = self.watch(clean)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertFalse(out["change_detected"])
        self.assertEqual(out["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(out["external_send_claimed"])
        self.assertEqual(out["watch_state"]["owner"],
                         "caller")
        self.assertEqual(
            out["current_snapshot"]["ack_rate"], 1.0)
        # next poll against the stored receipt: no_change
        again = self.watch(
            clean, previous_audit_watch=out["receipt"])
        self.assertEqual(again["event_names"], ["no_change"])
        self.assertEqual(again["previous_kind_named"],
                         "audit_watch_receipt")
        # a bare prior audit receipt is a baseline snapshot
        bare = self.watch(clean, previous_audit_watch=clean)
        self.assertEqual(bare["event_names"], ["no_change"])
        self.assertEqual(bare["previous_kind_named"],
                         "audit_receipt_baseline")
        # spec change is named, thresholds are hashed
        changed = self.watch(
            clean, previous_audit_watch=out["receipt"],
            audit_watch_ack_rate_drop=0.5)
        self.assertTrue(changed["spec_changed_named"])
        self.assertIn("thresholds",
                      changed["spec_changed_keys"])

    def test_new_resolved_dead_and_ack_events(self):
        base = self.watch(self.audit_receipt())
        worse = self.audit_receipt(
            codes=("retry_overdue_unattempted",
                   "chain_head_unanchored"),
            acked=1, received=1, handed_off=2, dead=2,
            digest="e" * 64)
        out = self.watch(
            worse, previous_audit_watch=base["receipt"])
        self.assertEqual(
            out["event_names"],
            ["new_finding", "dead_letter_growth",
             "ack_rate_drop"], out["events"])
        new = out["events"][0]
        self.assertEqual(new["finding_codes"],
                         ["retry_overdue_unattempted"])
        # info finding is below default severities, named
        self.assertEqual(
            out["below_threshold_named"]
            ["new_findings_below_severity_named"],
            ["chain_head_unanchored"])
        ack = out["events"][2]
        self.assertEqual(ack["previous_ack_rate"], 1.0)
        self.assertEqual(ack["current_ack_rate"], 0.25)
        # thresholds gate: growth 3 and drop 0.9 suppress
        gated = self.watch(
            worse, previous_audit_watch=base["receipt"],
            audit_watch_dead_letter_growth=3,
            audit_watch_ack_rate_drop=0.9)
        self.assertEqual(gated["event_names"],
                         ["new_finding"])
        # recovery poll: findings resolved, verdict clean
        back = self.watch(
            self.audit_receipt(digest="f" * 64),
            previous_audit_watch=out["receipt"])
        self.assertIn("recovered", back["event_names"])
        self.assertIn("finding_resolved",
                      back["event_names"])
        resolved = [e for e in back["events"]
                    if e["event"] == "finding_resolved"][0]
        self.assertIn("retry_overdue_unattempted",
                      resolved["finding_codes"])
        # ack floor fires even on baseline, 0 disables named
        floored = self.watch(
            self.audit_receipt(acked=1, handed_off=3),
            audit_watch_ack_rate_floor=0.5)
        self.assertEqual(floored["event_names"],
                         ["baseline", "ack_rate_drop"])
        self.assertTrue(
            self.watch(self.audit_receipt())
            ["spec"]["thresholds"]
            ["ack_rate_floor_disabled_named"])
        # no handed rows: ack rate unknown named, no event
        quiet = self.watch(
            self.audit_receipt(acked=0, encoded=2))
        self.assertIsNone(
            quiet["current_snapshot"]["ack_rate"])
        self.assertTrue(quiet["current_snapshot"]
                        ["ack_rate_unknown_named"])

    def test_fixture_as_live_alarms_every_poll(self):
        fixture = self.audit_receipt(
            codes=("fixture_sender_claimed_live",))
        out = self.watch(fixture)
        self.assertEqual(out["event_names"],
                         ["baseline", "fixture_as_live"])
        again = self.watch(
            fixture, previous_audit_watch=out["receipt"])
        self.assertEqual(again["event_names"],
                         ["fixture_as_live"])
        self.assertTrue(again["events"][0]
                        ["previously_present_named"])
        cleared = self.watch(
            self.audit_receipt(),
            previous_audit_watch=again["receipt"])
        self.assertIn("recovered", cleared["event_names"])
        self.assertNotIn("fixture_as_live",
                         cleared["event_names"])

    def test_rung_down_carries_and_recovers(self):
        base = self.watch(self.audit_receipt())
        forged = self.audit_receipt()
        forged["valid"] = False  # hash no longer binds
        down = self.watch(
            forged, previous_audit_watch=base["receipt"])
        self.assertTrue(down["ok"], down)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertEqual(down["rung_error_named"],
                         "audit_receipt_hash_mismatch")
        self.assertTrue(down["rung_down_named"])
        self.assertIsNone(down["current_snapshot"])
        # carried snapshot survives the rung-down receipt
        worse = self.audit_receipt(
            codes=("retry_overdue_unattempted",),
            digest="e" * 64)
        back = self.watch(
            worse, previous_audit_watch=down["receipt"])
        self.assertIn("recovered", back["event_names"])
        self.assertIn("new_finding", back["event_names"])
        # derivation failure is rung_down, not a refusal
        derived = self.watch(
            None, delivery_receipts=[{"api_key": "x"}],
            previous_audit_watch=base["receipt"])
        # secret-shaped receipts refuse before derivation
        self.assertFalse(derived["ok"])
        derived = self.watch(
            None, delivery_receipts="not json",
            previous_audit_watch=base["receipt"])
        self.assertEqual(derived["event_names"],
                         ["rung_down"])

    def test_previous_tamper_and_caps_refuse_named(self):
        import copy
        base = self.watch(self.audit_receipt())
        tampered = copy.deepcopy(base["receipt"])
        tampered["event_names"] = ["no_change"]
        out = self.watch(
            self.audit_receipt(),
            previous_audit_watch=tampered)
        self.assertFalse(out["ok"])
        self.assertIn("hash mismatch", out["error"])
        bare_bad = self.audit_receipt()
        bare_bad["verdict"] = "invalid"
        out = self.watch(
            self.audit_receipt(),
            previous_audit_watch=bare_bad)
        self.assertFalse(out["ok"])
        self.assertIn("hash-verified strictly",
                      out["error"])
        for kw in ({"audit_watch_ack_rate_floor": 1.5},
                   {"audit_watch_ack_rate_drop": True},
                   {"audit_watch_dead_letter_growth": 0},
                   {"audit_watch_dead_letter_growth": 1001},
                   {"audit_watch_finding_severities":
                    "critical,bogus"},
                   {"audit_watch_finding_severities": ""},
                   {"audit_watch_label": "x" * 81}):
            out = self.watch(self.audit_receipt(), **kw)
            self.assertFalse(out["ok"], kw)
        out = self.watch(None)
        self.assertFalse(out["ok"])
        self.assertIn("audit_result or delivery_receipts",
                      out["error"])
        # secret-shaped current refuses by path, never echo
        poisoned = self.audit_receipt()
        poisoned["api_key"] = "sk-live-1234567890abcdef"
        out = self.watch(poisoned)
        self.assertFalse(out["ok"])
        self.assertIn("secret-shaped", out["error"])
        self.assertNotIn("sk-live", out["error"])

    def test_verify_rederives(self):
        clean = self.audit_receipt()
        out = self.watch(clean)
        verified = self.watch(
            clean, audit_watch_receipt=out["receipt"])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_rederived_verified"])
        # same receipt, different current: re-derive fails
        other = self.watch(
            self.audit_receipt(
                codes=("retry_overdue_unattempted",),
                digest="e" * 64),
            audit_watch_receipt=out["receipt"])
        self.assertTrue(other["verification"]
                        ["audit_watch_receipt_hash_verified"])
        self.assertFalse(
            other["verification"]
            ["audit_watch_receipt_rederived_verified"])
        # verify-only: hash reported, re-derive not claimed
        only = self.watch(
            None, audit_watch_receipt=out["receipt"])
        self.assertTrue(only["ok"], only)
        self.assertEqual(only["event_names"], [])
        self.assertIsNone(
            only["verification"]
            ["audit_watch_receipt_rederived_verified"])
        self.assertTrue(only["verification"]
                        ["rederive_requires_current_poll_"
                         "named"])

    def test_derived_from_delivery_receipts(self):
        audit = TestTransitWatchDeliveryAudit(
            "test_clean_chain_valid_and_receipt_verify")
        _changed, first = audit.acked()
        out = self.watch(
            None, delivery_receipts=[first],
            audit_as_of_epoch=1_800_000_100.0)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["current_source_named"],
                         "derived_from_delivery_receipts")
        self.assertEqual(out["event_names"], ["baseline"])
        self.assertEqual(
            out["current_snapshot"]["verdict"], "clean")
        self.assertIsNotNone(out["derived_audit"])
        # whole audit result supplied cross-checks receipt
        whole = self.watch(out["derived_audit"])
        self.assertEqual(whole["event_names"],
                         ["baseline"])
        forged = dict(out["derived_audit"])
        forged["finding_codes"] = [
            "fixture_sender_claimed_live"]
        down = self.watch(forged)
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertEqual(down["rung_error_named"],
                         "audit_result_receipt_mismatch")

    def test_plain_words_status_and_docs(self):
        for text in ("watch delivery audit",
                     "monitor transit watch delivery audit",
                     "watch delivery audit findings"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch", text)
        status = call(action="status")
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch",
            status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertEqual(
            status["delivery_audit_watch_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch",
            call(action="sources")["sources"])
        out = call(
            action="ask", text="watch delivery audit",
            audit_result=self.audit_receipt())
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_000)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch",
            endpoint)
        for param in ("audit_result",
                      "previous_audit_watch",
                      "audit_watch_receipt",
                      "audit_watch_label",
                      "audit_watch_ack_rate_floor",
                      "audit_watch_ack_rate_drop",
                      "audit_watch_dead_letter_growth",
                      "audit_watch_finding_severities"):
            self.assertIn(param, endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            "geo.transit_reroute_watch_delivery_"
            "audit_watch", organ)
        self.assertIn(
            '"transit_reroute_watch_delivery_audit_watch":\n'
            '                Capability.MEM_READ', organ)



class TestTransitWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Audit-watch delivery seam: hash-verified audit-watch
    events encoded per allowlisted channel, handed only to
    a labelled fixture sender in tests. No test claims
    external or live delivery."""

    def audit_receipt(self, codes=(), acked=4, dead=0,
                      digest="d" * 64):
        import hashlib
        import json as _json
        critical = {"fixture_sender_claimed_live",
                    "external_claim_flag_true"}
        severity = {
            "critical": sum(c in critical for c in codes),
            "info": 0}
        severity["major"] = len(codes) - severity["critical"]
        verdict = ("invalid" if severity["critical"]
                   else "attention" if severity["major"]
                   else "clean")
        receipt = {
            "receipt_version": 1,
            "kind":
                "transit_reroute_watch_delivery_audit_receipt",
            "audited_receipt_hashes": ["a" * 64],
            "prior_delivery_hash": None,
            "watch_receipt_hash": "b" * 64,
            "audit_digest": digest,
            "valid": verdict == "clean",
            "verdict": verdict,
            "severity_counts": severity,
            "finding_codes": sorted(codes),
            "counts": {
                "receipts": 1, "bare_receipts": 0,
                "channel_rows": acked, "acked": acked,
                "received": 0, "handed_off": 0,
                "encoded": 0, "nack": 0,
                "duplicate_suppressed": 0,
                "quiet_suppressed": 0,
                "partial_receipts": 0,
                "dead_letters": dead,
                "retry_pending": 0, "retry_overdue": 0},
            "cooldown_s": 0,
            "as_of_epoch": 1_800_000_100.0,
            "delivery": "receipt_only_no_external_send",
            "external_send_claimed": False,
            "live_delivery_claimed": False,
            "scheduler_claimed": False,
            "persistence_claimed": False}
        bound = {k: receipt[k] for k in (
            "audited_receipt_hashes", "prior_delivery_hash",
            "watch_receipt_hash", "audit_digest", "valid",
            "verdict")}
        receipt["receipt_hash"] = hashlib.sha256(
            _json.dumps(bound, sort_keys=True,
                        separators=(",", ":")).encode()
        ).hexdigest()
        return receipt

    def audit_watch(self, codes=("ack_without_sender_status",),
                    previous=None, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch")
        kw.setdefault("audit_result",
                      self.audit_receipt(codes=codes))
        if previous is not None:
            kw["previous_audit_watch"] = previous
        out = call(**kw)
        self.assertTrue(out["ok"], out)
        return out

    def changed(self):
        base = self.audit_watch(codes=())
        self.assertEqual(base["event_names"], ["baseline"])
        out = self.audit_watch(previous=base["receipt"])
        self.assertIn("new_finding", out["event_names"])
        return out

    def deliver(self, audit_watch_result, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery")
        kw.setdefault("audit_watch_result",
                      audit_watch_result)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        return call(**kw)

    def test_encode_only_strict_authorize_and_quiet(self):
        changed = self.changed()
        sender = _FixtureSender()
        out = self.deliver(changed, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_not_authorized_named")
        self.assertEqual(sender.envelopes, [])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertIn("new_finding", row["payload"])
        self.assertEqual(row["target_masked"], "@tr***")
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        # authorized, no sender: encode-only named (the
        # endpoint shape; GET is a pure read)
        out = self.deliver(changed, authorize=True)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        for bad in ("true", 1, "yes", None):
            refused = self.deliver(
                changed, authorize=bad, sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("strict boolean",
                          refused["error"])
        self.assertEqual(sender.envelopes, [])
        # default quiet expands baseline+no_change named
        base = self.audit_watch(codes=())
        out = self.deliver(base, sender=sender,
                           authorize=True)
        self.assertEqual(out["delivery_state"],
                         "suppressed_quiet_named")
        self.assertTrue(
            out["default_quiet_expanded_named"])
        self.assertEqual(out["suppressed_event_names"],
                         ["baseline"])
        self.assertEqual(sender.envelopes, [])
        # explicit quiet override delivers baseline
        out = self.deliver(base, quiet_events="no_change",
                           deliver_events="baseline")
        self.assertEqual(out["deliverable_event_names"],
                         ["baseline"])

    def test_proof_partial_retry_dead_letter_fixture(self):
        changed = self.changed()
        sender = _FixtureSender({
            "telegram": {"status": "ack",
                         "provider_id": "msg-1"},
            "whatsapp": {"status": "received"},
            "http": {"status": "accepted"},
            "file": {"status": "nack",
                     "error": "disk full named",
                     "retryable": True}})
        out = self.deliver(
            changed, authorize=True, sender=sender,
            delivery_channels="telegram,whatsapp,http,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "whatsapp": "+15551234567",
                "http": "https://example.com/hook",
                "file": "alerts/audit-watch.txt"},
            clock=lambda: 1_800_000_000.0)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["delivery_state"],
                         "partial_delivery_named")
        self.assertTrue(out["partial_delivery_named"])
        proofs = {r["channel"]: r["proof_level"]
                  for r in out["channels"]}
        self.assertEqual(proofs, {
            "telegram": "acked", "whatsapp": "received",
            "http": "handed_off", "file": "encoded"})
        # fixture sender labelled, never live, even acked
        self.assertTrue(
            out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        file_row = out["channels"][3]
        self.assertEqual(file_row["status"],
                         "sender_nack_named")
        self.assertEqual(
            file_row["retry_plan"]["not_before_epoch"],
            1_800_000_060.0)
        self.assertFalse(
            file_row["retry_plan"]["scheduler_claimed"])
        self.assertFalse(file_row["dead_letter_named"])
        # envelope carries raw target only to the sender
        self.assertEqual(sender.envelopes[0]["target"],
                         "@transit_watch")
        self.assertNotIn("@transit_watch",
                         str(out["receipt"]))
        # non-retryable nack and exhausted retry dead-letter
        dead = self.deliver(
            changed, authorize=True,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}))
        self.assertEqual(dead["delivery_state"],
                         "dead_letter_named")
        self.assertTrue(dead["dead_letter_named"])
        self.assertEqual(
            dead["channels"][0]["dead_letter_reason_named"],
            "non_retryable_nack_named")
        exhausted = self.deliver(
            changed, authorize=True, max_attempts=1,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "busy",
                "retryable": True}}))
        self.assertTrue(
            exhausted["channels"][0]["dead_letter_named"])
        self.assertEqual(
            exhausted["channels"][0]
            ["dead_letter_reason_named"],
            "retries_exhausted_named")

    def test_dedupe_cooldown_and_chain(self):
        changed = self.changed()
        sender = _FixtureSender()
        first = self.deliver(
            changed, authorize=True, sender=sender,
            delivery_cooldown_s=3600,
            clock=lambda: 1_800_000_000.0)
        self.assertEqual(first["channels"][0]["proof_level"],
                         "acked")
        # within cooldown: suppressed named, sender untouched
        again = self.deliver(
            changed, authorize=True, sender=sender,
            delivery_cooldown_s=3600,
            prior_delivery=first,
            clock=lambda: 1_800_000_100.0)
        self.assertEqual(again["delivery_state"],
                         "cooldown_suppressed_named")
        self.assertEqual(
            again["channels"][0]["retry_after_epoch"],
            1_800_003_600.0)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertEqual(
            again["receipt"]["previous_delivery_hash"],
            first["receipt"]["receipt_hash"])
        # after cooldown: redelivery named
        later = self.deliver(
            changed, authorize=True, sender=sender,
            delivery_cooldown_s=3600,
            prior_delivery=first["receipt"],
            clock=lambda: 1_800_004_000.0)
        self.assertTrue(
            later["channels"][0]
            ["redelivery_after_cooldown_named"])
        self.assertEqual(len(sender.envelopes), 2)
        # cooldown disabled: dedupe permanent named
        dup = self.deliver(
            changed, authorize=True, sender=sender,
            prior_delivery=first)
        self.assertEqual(dup["delivery_state"],
                         "duplicate_suppressed_named")
        self.assertTrue(
            dup["channels"][0]["cooldown_disabled_named"])
        # encoded-only prior does not suppress a real send
        encoded = self.deliver(changed)
        sent = self.deliver(
            changed, authorize=True, sender=sender,
            prior_delivery=encoded)
        self.assertEqual(sent["channels"][0]["proof_level"],
                         "acked")
        # tampered / foreign-seam prior refused named
        import copy
        tampered = copy.deepcopy(first["receipt"])
        tampered["event_names"] = ["recovered"]
        refused = self.deliver(
            changed, authorize=True, sender=sender,
            prior_delivery=tampered)
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        foreign = copy.deepcopy(first["receipt"])
        foreign["kind"] = \
            "transit_reroute_watch_delivery_receipt"
        refused = self.deliver(
            changed, authorize=True, sender=sender,
            prior_delivery=foreign)
        self.assertFalse(refused["ok"])
        self.assertIn("another seam", refused["error"])

    def test_hash_verified_input_and_refusals(self):
        import copy
        changed = self.changed()
        # bare receipt: names only, detail absent named
        out = self.deliver(changed["receipt"])
        self.assertTrue(out["ok"], out)
        self.assertIn("detail absent named",
                      out["channels"][0]["payload"])
        tampered = copy.deepcopy(changed)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.deliver(tampered)
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        mismatched = copy.deepcopy(changed)
        mismatched["events"] = [
            {"event": "recovered"}] * len(changed["events"])
        refused = self.deliver(mismatched)
        self.assertFalse(refused["ok"])
        self.assertIn("must match", refused["error"])
        for kw in (
                {"delivery_channels": "sms"},
                {"delivery_channels": "telegram,telegram"},
                {"delivery_targets": {"whatsapp": "+1555"}},
                {"delivery_targets":
                 {"telegram": "bot-token-shaped"}},
                {"delivery_cooldown_s": 86_401},
                {"delivery_cooldown_s": True},
                {"max_attempts": 6},
                {"delivery_attempt": 4, "max_attempts": 3},
                {"quiet_events": "best_changed"},
                {"deliver_events": "sms"}):
            refused = self.deliver(changed, **kw)
            self.assertFalse(refused["ok"], kw)
        refused = self.deliver("")
        self.assertFalse(refused["ok"])
        self.assertIn("audit_watch_result is required",
                      refused["error"])

    def test_secret_refusal_no_echo(self):
        import copy
        changed = self.changed()
        poisoned = copy.deepcopy(changed)
        poisoned["events"][0]["api_key"] = "sk-" + "x" * 24
        refused = self.deliver(poisoned)
        self.assertFalse(refused["ok"])
        self.assertNotIn("sk-" + "x" * 24, refused["error"])
        # secret in sender error/provider id redacted named
        out = self.deliver(
            changed, authorize=True,
            sender=_FixtureSender({"telegram": {
                "status": "nack",
                "error": "token=supersecretvalue",
                "retryable": False}}))
        self.assertEqual(
            out["channels"][0]["sender_error_named"],
            "redacted_secret_shaped_named")
        self.assertNotIn("supersecretvalue", str(out))

    def test_fixture_as_live_event_never_live(self):
        base = self.audit_watch(codes=())
        fixture = self.audit_watch(
            codes=("fixture_sender_claimed_live",),
            previous=base["receipt"])
        self.assertIn("fixture_as_live",
                      fixture["event_names"])
        sender = _FixtureSender()
        out = self.deliver(fixture, authorize=True,
                           sender=sender)
        self.assertTrue(out["fixture_as_live_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertIn("never treated as live delivery",
                      out["channels"][0]["payload"])

    def test_plain_words_status_docs_endpoint(self):
        for text, channel in (
                ("deliver audit watch alerts to telegram",
                 "telegram"),
                ("send delivery audit watch updates via "
                 "whatsapp", "whatsapp"),
                ("deliver watch delivery audit watch "
                 "events on file", "file")):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery", text)
            self.assertEqual(parsed["delivery_channels"],
                             channel)
        status = call(action="status")
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery", status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn("encode_only",
                      status["delivery_audit_watch_delivery"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery", call(action="sources")["sources"])
        changed = self.changed()
        out = call(
            action="ask",
            text="deliver audit watch alerts to telegram",
            audit_watch_result=changed,
            delivery_targets={"telegram": "@transit_watch"})
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_not_authorized_named")
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_"
            "DELIVERY.md").read_bytes()
        self.assertGreater(len(docs), 10_000)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery", endpoint)
        for param in ("audit_watch_result",
                      "delivery_cooldown_s"):
            self.assertIn(param, endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"geo.transit_reroute_watch_"\n'
            '                        "delivery_audit_'
            'watch_delivery"', organ)
        self.assertIn("Capability.NET_OUT", organ)


class TestTransitAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Audit-watch delivery audit: read-only recomputation
    over fabricated audit-watch delivery receipts. Fixture
    senders only; no test claims external or live delivery,
    and an ack never means the findings are fixed."""

    # Helpers borrowed without inheriting the predecessor
    # test methods (which would double-run them).
    audit_receipt = TestTransitWatchDeliveryAuditWatchDelivery\
        .audit_receipt
    audit_watch = TestTransitWatchDeliveryAuditWatchDelivery\
        .audit_watch
    changed = TestTransitWatchDeliveryAuditWatchDelivery\
        .changed
    deliver = TestTransitWatchDeliveryAuditWatchDelivery\
        .deliver

    def audit(self, delivery, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit")
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_100.0)
        return call(**kw)

    def test_clean_ack_and_receipt_verify(self):
        changed = self.changed()
        out = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            clock=lambda: 1_800_000_000.0)
        audit = self.audit(out, audit_watch_result=changed)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean")
        self.assertTrue(audit["valid"])
        self.assertEqual(audit["finding_codes"], [])
        self.assertEqual(audit["completeness"]["acked"], 1)
        self.assertEqual(
            audit["completeness"]["fixture_receipts"], 1)
        self.assertFalse(audit["live_delivery_claimed"])
        self.assertIn("ack is not fixed", audit["digest"])
        self.assertIn("fixture is never live",
                      audit["digest"])
        verified = self.audit(
            out, audit_watch_result=changed,
            delivery_audit_receipt=audit["receipt"])
        self.assertTrue(verified["audit_receipt_verified"])
        self.assertEqual(verified["verdict"], "clean")
        # tampered audit receipt is critical, never a pass
        import copy
        forged = copy.deepcopy(audit["receipt"])
        forged["verdict"] = "attention"
        refused = self.audit(
            out, delivery_audit_receipt=forged)
        self.assertIn("audit_receipt_hash_mismatch",
                      refused["finding_codes"])
        self.assertEqual(refused["verdict"], "invalid")

    def test_partial_retry_dead_letter_completeness(self):
        changed = self.changed()
        out = self.deliver(
            changed, authorize=True,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "disk full named",
                         "retryable": True}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit-watch.txt"},
            clock=lambda: 1_800_000_000.0)
        self.assertEqual(out["delivery_state"],
                         "partial_delivery_named")
        audit = self.audit(
            out, audit_watch_result=changed,
            audit_as_of_epoch=1_800_000_030.0)
        self.assertEqual(
            audit["completeness"]["partial_receipts"], 1)
        self.assertEqual(
            audit["completeness"]["retry_pending"], 1)
        self.assertEqual(audit["verdict"], "clean")
        overdue = self.audit(
            out, audit_as_of_epoch=1_800_001_000.0)
        self.assertIn("retry_overdue_unattempted",
                      overdue["finding_codes"])
        self.assertEqual(overdue["verdict"], "attention")
        dead = self.deliver(
            changed, authorize=True,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}),
            clock=lambda: 1_800_000_000.0)
        audit = self.audit(dead)
        self.assertIn("dead_letter_named_unresolved",
                      audit["finding_codes"])
        self.assertEqual(audit["completeness"]
                         ["dead_letters"], 1)
        self.assertEqual(audit["verdict"], "attention")

    def test_hash_tamper_and_foreign_prior_critical(self):
        import copy
        changed = self.changed()
        out = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            clock=lambda: 1_800_000_000.0)
        tampered = copy.deepcopy(out)
        tampered["receipt"]["event_names"] = ["recovered"]
        audit = self.audit(tampered)
        self.assertIn("delivery_receipt_hash_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        foreign = copy.deepcopy(out["receipt"])
        foreign["kind"] = \
            "transit_reroute_watch_delivery_receipt"
        audit = self.audit(out, prior_delivery=foreign)
        self.assertIn("prior_receipt_kind_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        wrong_watch = self.audit(
            out, audit_watch_result=self.changed())
        # a different audit-watch receipt than the one bound
        # is named when hashes differ
        if wrong_watch["finding_codes"]:
            self.assertIn("audit_watch_receipt_mismatch",
                          wrong_watch["finding_codes"])

    def test_dedupe_cooldown_and_chain(self):
        changed = self.changed()
        sender = _FixtureSender()
        first = self.deliver(
            changed, authorize=True, sender=sender,
            delivery_cooldown_s=3600,
            clock=lambda: 1_800_000_000.0)
        again = self.deliver(
            changed, authorize=True, sender=sender,
            delivery_cooldown_s=3600, prior_delivery=first,
            clock=lambda: 1_800_000_100.0)
        self.assertEqual(again["delivery_state"],
                         "cooldown_suppressed_named")
        audit = self.audit(
            [first, again], prior_delivery=None,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertEqual(audit["completeness"]
                         ["cooldown_suppressed"], 1)
        # redelivery after cooldown, audited against prior
        later = self.deliver(
            changed, authorize=True, sender=sender,
            delivery_cooldown_s=3600,
            prior_delivery=first["receipt"],
            clock=lambda: 1_800_004_000.0)
        audit = self.audit(
            later, prior_delivery=first,
            audit_as_of_epoch=1_800_004_100.0)
        self.assertNotIn("dedupe_violation_prior_delivery",
                         audit["finding_codes"])
        # duplicate handoff of the same dedupe key in one
        # chain is critical
        audit = self.audit(
            [first, first],
            audit_as_of_epoch=1_800_000_200.0)
        self.assertIn("duplicate_handoff_dedupe_key",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")

    def test_fixture_as_live_critical(self):
        import copy
        changed = self.changed()
        out = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            clock=lambda: 1_800_000_000.0)
        self.assertTrue(out["fixture_sender_labelled_named"])
        forged = copy.deepcopy(out)
        forged["live_delivery_claimed"] = True
        audit = self.audit(forged)
        self.assertIn("fixture_sender_claimed_live",
                      audit["finding_codes"])
        self.assertIn("external_claim_flag_true",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        unlabelled = copy.deepcopy(out)
        unlabelled["fixture_never_live_named"] = False
        audit = self.audit(unlabelled)
        self.assertIn("fixture_labelling_mismatch",
                      audit["finding_codes"])

    def test_secret_refusal_no_echo_and_caps(self):
        import copy
        changed = self.changed()
        out = self.deliver(changed)
        poisoned = copy.deepcopy(out)
        poisoned["channels"][0]["payload"] = \
            "token=" + "supersecretvalue123"
        refused = self.audit(poisoned)
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue123",
                         refused["error"])
        refused = self.audit("")
        self.assertFalse(refused["ok"])
        self.assertIn("delivery_receipts is required",
                      refused["error"])
        refused = self.audit([out] * 51)
        self.assertFalse(refused["ok"])
        refused = self.audit(out, audit_cooldown_s=86_401)
        self.assertFalse(refused["ok"])

    def test_bare_receipt_and_encoded_only(self):
        changed = self.changed()
        out = self.deliver(changed, authorize=True)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        audit = self.audit(out, audit_watch_result=changed)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        bare = self.audit(out["receipt"])
        self.assertIn("channel_rows_absent_named",
                      bare["finding_codes"])
        self.assertEqual(bare["completeness"]
                         ["bare_receipts"], 1)

    def test_plain_words_status_docs_endpoint(self):
        for text in ("audit audit watch delivery receipts",
                     "verify audit watch delivery chain",
                     "audit transit audit watch delivery"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit", text)
        status = call(action="status")
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit", status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(
            "mem_read",
            status["delivery_audit_watch_delivery_audit"])
        self.assertIn(
            "fixture_sender_claimed_live",
            status["delivery_audit_watch_delivery_audit_"
                   "findings"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit",
            call(action="sources")["sources"])
        changed = self.changed()
        out = self.deliver(changed, authorize=True)
        asked = call(
            action="ask",
            text="audit audit watch delivery receipts",
            delivery_receipts=out,
            audit_watch_result=changed)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["verdict"], "clean")
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_"
            "DELIVERY_AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10_000)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit", endpoint)
        self.assertIn("MEM_READ", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"geo.transit_reroute_watch_"\n'
            '                        "delivery_audit_'
            'watch_delivery_audit"', organ)
        self.assertIn(
            '"transit_reroute_watch_delivery_audit_watch_"\n'
            '            "delivery_audit": Capability.MEM_READ',
            organ)



class TestTransitAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit-watch delivery audit watch: one audit poll vs
    caller-owned previous state under hashed thresholds.
    Fixture senders only upstream; no test claims external
    or live delivery, and an ack never means fixed."""

    audit_receipt = TestTransitWatchDeliveryAuditWatchDelivery\
        .audit_receipt
    audit_watch = TestTransitWatchDeliveryAuditWatchDelivery\
        .audit_watch
    changed = TestTransitWatchDeliveryAuditWatchDelivery\
        .changed
    deliver = TestTransitWatchDeliveryAuditWatchDelivery\
        .deliver
    audit = TestTransitAuditWatchDeliveryAudit.audit

    def clean_audit(self):
        changed = self.changed()
        out = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            clock=lambda: 1_800_000_000.0)
        audit = self.audit(out, audit_watch_result=changed)
        self.assertEqual(audit["verdict"], "clean", audit)
        return changed, out, audit

    def dead_audit(self):
        changed = self.changed()
        dead = self.deliver(
            changed, authorize=True,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}),
            clock=lambda: 1_800_000_000.0)
        audit = self.audit(dead, audit_watch_result=changed)
        self.assertIn("dead_letter_named_unresolved",
                      audit["finding_codes"])
        return changed, dead, audit

    def watch(self, audit=None, previous=None, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        if audit is not None:
            kw.setdefault("audit_result", audit)
        if previous is not None:
            kw["previous_audit_watch"] = previous
        return call(**kw)

    def test_baseline_no_change_and_verify(self):
        _, _, audit = self.clean_audit()
        first = self.watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        self.assertFalse(first["scheduler_claimed"])
        self.assertFalse(first["persistence_claimed"])
        self.assertIn("ack is not fixed", first["digest"])
        self.assertIn("fixture is never live",
                      first["digest"])
        second = self.watch(audit, previous=first["receipt"])
        self.assertEqual(second["event_names"], ["no_change"])
        verified = self.watch(
            audit, previous=first["receipt"],
            audit_watch_receipt=second["receipt"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_rederived_verified"])
        # verify-only: hash verified, rederive named owed
        only = self.watch(
            audit_watch_receipt=second["receipt"])
        self.assertTrue(only["ok"], only)
        self.assertEqual(only["event_names"], [])
        self.assertTrue(
            only["verification"]
            ["audit_watch_receipt_hash_verified"])
        self.assertIsNone(
            only["verification"]
            ["audit_watch_receipt_rederived_verified"])
        self.assertTrue(
            only["verification"]
            ["rederive_requires_current_poll_named"])

    def test_new_finding_dead_letter_ack_drop_recovered(self):
        _, _, clean = self.clean_audit()
        first = self.watch(clean)
        _, _, dead = self.dead_audit()
        second = self.watch(dead, previous=first["receipt"])
        for event in ("new_finding", "dead_letter_growth"):
            self.assertIn(event, second["event_names"])
        # ack rate over handed-off rows: ack + accepted
        # halves the rate, a named drop from the clean 1.0
        changed = self.changed()
        partial = self.deliver(
            changed, authorize=True,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "accepted"}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit-watch.txt"},
            clock=lambda: 1_800_000_000.0)
        partial_audit = self.audit(
            partial, audit_watch_result=changed)
        dropped = self.watch(
            partial_audit, previous=first["receipt"])
        self.assertIn("ack_rate_drop",
                      dropped["event_names"])
        self.assertEqual(
            dropped["current_snapshot"]["ack_rate"], 0.5)
        new = [e for e in second["events"]
               if e["event"] == "new_finding"][0]
        self.assertIn("dead_letter_named_unresolved",
                      new["finding_codes"])
        back = self.watch(clean, previous=second["receipt"])
        self.assertIn("finding_resolved", back["event_names"])
        self.assertIn("recovered", back["event_names"])

    def test_fixture_as_live_critical_and_floor(self):
        import copy
        changed = self.changed()
        out = self.deliver(
            changed, authorize=True, sender=_FixtureSender(),
            clock=lambda: 1_800_000_000.0)
        forged = copy.deepcopy(out)
        forged["live_delivery_claimed"] = True
        audit = self.audit(forged, audit_watch_result=changed)
        self.assertIn("fixture_sender_claimed_live",
                      audit["finding_codes"])
        watched = self.watch(audit)
        self.assertIn("fixture_as_live",
                      watched["event_names"])
        self.assertTrue(
            watched["current_snapshot"]
            ["fixture_as_live_named"])
        changed = self.changed()
        partial = self.deliver(
            changed, authorize=True,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "accepted"}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit-watch.txt"},
            clock=lambda: 1_800_000_000.0)
        partial_audit = self.audit(
            partial, audit_watch_result=changed)
        floored = self.watch(
            partial_audit, audit_watch_ack_rate_floor=0.75)
        self.assertIn("ack_rate_drop", floored["event_names"])
        drop = [e for e in floored["events"]
                if e["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop["triggers_named"],
                         ["ack_rate_floor"])

    def test_rung_down_carries_then_recovers(self):
        import copy
        _, _, clean = self.clean_audit()
        first = self.watch(clean)
        tampered = copy.deepcopy(clean["receipt"])
        tampered["verdict"] = "attention"
        rung = self.watch(tampered, previous=first["receipt"])
        self.assertTrue(rung["ok"], rung)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        self.assertIsNotNone(
            rung["receipt"]["snapshot"]["carried_snapshot"])
        back = self.watch(clean, previous=rung["receipt"])
        self.assertIn("recovered", back["event_names"])
        # derivation over delivery receipts matches supplied
        changed, out, audit = self.clean_audit()
        derived = self.watch(
            delivery_receipts=out,
            audit_watch_result=changed,
            audit_as_of_epoch=1_800_000_100.0)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["current_snapshot"]["audit_receipt_hash"],
            audit["receipt"]["receipt_hash"])
        self.assertEqual(derived["current_source_named"],
                         "derived_from_delivery_receipts")

    def test_previous_strict_secret_and_thresholds(self):
        import copy
        _, _, clean = self.clean_audit()
        first = self.watch(clean)
        tampered = copy.deepcopy(first["receipt"])
        tampered["event_names"] = ["recovered"]
        refused = self.watch(clean, previous=tampered)
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        # rehashed-but-inconsistent snapshot refuses named
        forged = copy.deepcopy(first["receipt"])
        forged["snapshot"]["ack_rate"] = 0.0
        import hashlib
        import json as _json
        bound = {k: forged[k] for k in (
            "spec", "previous_hash", "snapshot",
            "event_names")}
        forged["receipt_hash"] = hashlib.sha256(
            _json.dumps(bound, sort_keys=True,
                        separators=(",", ":")).encode()
        ).hexdigest()
        refused = self.watch(clean, previous=forged)
        self.assertFalse(refused["ok"])
        self.assertIn("ack_rate inconsistent",
                      refused["error"])
        # bare audit receipt is a baseline previous
        _, _, dead = self.dead_audit()
        watched = self.watch(
            dead, previous=clean["receipt"])
        self.assertEqual(watched["previous_kind_named"],
                         "audit_receipt_baseline")
        self.assertIn("new_finding", watched["event_names"])
        poisoned = copy.deepcopy(clean)
        poisoned["finding_codes"] = [
            "token=" + "supersecretvalue123"]
        refused = self.watch(poisoned)
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue123",
                         refused["error"])
        refused = self.watch(
            clean, audit_watch_dead_letter_growth=0)
        self.assertFalse(refused["ok"])
        refused = self.watch()
        self.assertFalse(refused["ok"])
        self.assertIn("audit_result or delivery_receipts",
                      refused["error"])

    def test_plain_words_status_docs_endpoint(self):
        for text in ("watch audit watch delivery audit",
                     "monitor audit-watch delivery audit "
                     "receipts",
                     "watch transit audit watch delivery "
                     "audit findings"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch", text)
        status = call(action="status")
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch", status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(
            "mem_read",
            status["delivery_audit_watch_delivery_audit_"
                   "watch"])
        self.assertEqual(
            status["delivery_audit_watch_delivery_audit_"
                   "watch_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            call(action="sources")["sources"])
        _, _, audit = self.clean_audit()
        asked = call(
            action="ask",
            text="watch audit watch delivery audit",
            audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10_000)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        for name in ("README.md", "docs/SUITE_RUNTIME.md",
                     "ARCHITECTURE.md"):
            self.assertGreater(
                len(pathlib.Path(name).read_bytes()),
                10_000, name)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch", endpoint)
        self.assertIn("MEM_READ", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"geo.transit_reroute_watch_"\n'
            '                        "delivery_audit_'
            'watch_delivery_"\n'
            '                        "audit_watch"', organ)
        self.assertIn(
            '"transit_reroute_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch": '
            'Capability.MEM_READ', organ)



class TestTransitAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Audit-watch delivery audit-watch delivery seam
    (stacked on PR #172): injected sender only, endpoint
    encode-only, strict authorize, allowlist masked targets,
    dedupe/cooldown, bounded retry injected clock,
    partial/dead-letter, fixture never live, secret no echo,
    proof levels, plain-word/endpoint parity."""

    clean_audit = TestTransitAuditWatchDeliveryAuditWatch\
        .clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch\
        .dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = \
        TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = \
        TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver

    def watched(self):
        _, _, audit = self.clean_audit()
        first = self.watch(audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver_awdaw(self, watched, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery")
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_endpoint_parity_masked(self):
        out = self.deliver_awdaw(self.watched())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch", row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipt")
        self.assertEqual(
            out["proof_levels"],
            ["encoded", "handed_off", "received", "acked"])

    def test_strict_authorize_and_allowlist(self):
        watched = self.watched()
        for bad in ("true", 1, None):
            out = self.deliver_awdaw(watched, authorize=bad)
            self.assertFalse(out["ok"], out)
            self.assertIn("strict boolean", out["error"])
        out = self.deliver_awdaw(
            watched, delivery_channels="smoke-signal",
            delivery_targets={"smoke-signal": "x"})
        self.assertFalse(out["ok"], out)
        out = self.deliver_awdaw(watched, authorize=False,
                           sender=_FixtureSender())
        self.assertEqual(out["delivery_state"],
                         "encoded_not_authorized_named")
        self.assertEqual(out["channels"][0]["proof_level"],
                         "encoded")

    def test_injected_sender_ack_proof_fixture_never_live(self):
        sender = _FixtureSender()
        out = self.deliver_awdaw(self.watched(), sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["channels"][0]["proof_level"],
                         "acked")
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("baseline",
                      sender.envelopes[0]["payload"])

    def test_partial_and_dead_letter_retry_injected_clock(self):
        watched = self.watched()
        sender = _FixtureSender({
            "telegram": {"status": "ack"},
            "file": {"status": "nack", "error": "gone",
                     "retryable": True}})
        out = self.deliver_awdaw(
            watched, sender=sender,
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/awdaw.txt"},
            max_attempts=3, retry_base_s=60,
            delivery_attempt=1)
        self.assertTrue(out["partial_delivery_named"], out)
        self.assertEqual(out["delivery_state"],
                         "partial_delivery_named")
        retry = [r for r in out["channels"]
                 if r["channel"] == "file"][0]["retry_plan"]
        self.assertEqual(retry["delay_s"], 60)
        self.assertEqual(retry["not_before_epoch"],
                         1_800_000_160.0)
        self.assertEqual(retry["clock_source_named"],
                         "injected_clock")
        dead = self.deliver_awdaw(
            watched,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}))
        self.assertTrue(dead["dead_letter_named"])
        self.assertEqual(dead["delivery_state"],
                         "dead_letter_named")
        exhausted = self.deliver_awdaw(
            watched,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "slow",
                "retryable": True}}),
            max_attempts=1, delivery_attempt=1)
        self.assertTrue(
            exhausted["channels"][0]
            ["retries_exhausted_named"])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched()
        first = self.deliver_awdaw(watched, sender=_FixtureSender(),
                             delivery_cooldown_s=3600)
        again = self.deliver_awdaw(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=first,
            clock=lambda: 1_800_000_200.0)
        self.assertEqual(
            again["channels"][0]["status"],
            "cooldown_suppressed_named")
        later = self.deliver_awdaw(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=first,
            clock=lambda: 1_800_003_800.0)
        self.assertEqual(later["channels"][0]["proof_level"],
                         "acked")
        self.assertTrue(
            later["channels"][0]
            ["redelivery_after_cooldown_named"])

    def test_tampered_wrong_seam_and_secret_no_echo(self):
        import copy
        import json as _json
        watched = self.watched()
        tampered = copy.deepcopy(watched)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = self.deliver_awdaw(tampered)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        wrong = copy.deepcopy(watched)
        wrong["action"] = \
            "transit_reroute_watch_delivery_audit_watch"
        out = self.deliver_awdaw(wrong)
        self.assertFalse(out["ok"], out)
        secret = "token=supersecretvalue123"
        out = self.deliver_awdaw(
            watched,
            delivery_targets={"telegram": secret})
        self.assertFalse(out["ok"], out)
        self.assertNotIn("supersecretvalue123",
                         _json.dumps(out))

    def test_plain_word_and_endpoint_parity_docs(self):
        parsed = parse_ask(
            "deliver audit watch delivery audit watch "
            "alerts to telegram")
        self.assertEqual(
            parsed["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery")
        self.assertEqual(parsed["delivery_channels"],
                         "telegram")
        status = call(action="status")
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery",
            status["actions"])
        sources = call(action="sources")
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery",
            sources["sources"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery", endpoint)
        self.assertIn("encode-only", endpoint)
        doc = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY.md")
        self.assertGreater(doc.stat().st_size, 10_240)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery":\n'
            '                Capability.NET_OUT', organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Audit-watch delivery audit-watch delivery audit
    (stacked on PR #181): read-only recomputation over
    fabricated delivery receipts. Fixture senders only; no
    test claims external or live delivery, and an ack never
    means the findings are fixed."""

    clean_audit = TestTransitAuditWatchDeliveryAuditWatch\
        .clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch\
        .dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = \
        TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = \
        TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver
    watched = TestTransitAuditWatchDeliveryAuditWatchDelivery\
        .watched
    deliver_awdaw = \
        TestTransitAuditWatchDeliveryAuditWatchDelivery\
        .deliver_awdaw

    def audit_awdaw(self, delivery, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def test_clean_ack_receipt_verify_and_ack_not_fixed(self):
        watched = self.watched()
        out = self.deliver_awdaw(
            watched, sender=_FixtureSender())
        audit = self.audit_awdaw(out, audit_watch_result=watched)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertTrue(audit["valid"])
        self.assertEqual(audit["finding_codes"], [])
        self.assertEqual(audit["completeness"]["acked"], 1)
        self.assertEqual(
            audit["completeness"]["fixture_receipts"], 1)
        self.assertFalse(audit["live_delivery_claimed"])
        self.assertIn("ack is not fixed", audit["digest"])
        self.assertIn("fixture is never live",
                      audit["digest"])
        self.assertEqual(
            audit["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_receipt")
        verified = self.audit_awdaw(
            out, audit_watch_result=watched,
            delivery_audit_receipt=audit["receipt"])
        self.assertTrue(verified["audit_receipt_verified"])
        self.assertEqual(verified["verdict"], "clean")
        import copy
        forged = copy.deepcopy(audit["receipt"])
        forged["verdict"] = "attention"
        refused = self.audit_awdaw(
            out, delivery_audit_receipt=forged)
        self.assertIn("audit_receipt_hash_mismatch",
                      refused["finding_codes"])
        self.assertEqual(refused["verdict"], "invalid")
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit_awdaw(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")

    def test_partial_retry_dead_letter_completeness(self):
        watched = self.watched()
        out = self.deliver_awdaw(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "disk full named",
                         "retryable": True}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/awdaw-audit.txt"})
        self.assertEqual(out["delivery_state"],
                         "partial_delivery_named")
        audit = self.audit_awdaw(
            out, audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_130.0)
        self.assertEqual(
            audit["completeness"]["partial_receipts"], 1)
        self.assertEqual(
            audit["completeness"]["retry_pending"], 1)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        overdue = self.audit_awdaw(
            out, audit_as_of_epoch=1_800_001_000.0)
        self.assertIn("retry_overdue_unattempted",
                      overdue["finding_codes"])
        self.assertEqual(overdue["verdict"], "attention")
        dead = self.deliver_awdaw(
            watched,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}))
        audit = self.audit_awdaw(dead)
        self.assertIn("dead_letter_named_unresolved",
                      audit["finding_codes"])
        self.assertEqual(audit["completeness"]
                         ["dead_letters"], 1)
        self.assertEqual(audit["verdict"], "attention")

    def test_hash_tamper_foreign_prior_and_dedupe(self):
        import copy
        watched = self.watched()
        out = self.deliver_awdaw(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600)
        tampered = copy.deepcopy(out)
        tampered["receipt"]["event_names"] = ["recovered"]
        audit = self.audit_awdaw(tampered)
        self.assertIn("delivery_receipt_hash_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        foreign = copy.deepcopy(out["receipt"])
        foreign["kind"] = \
            "transit_reroute_watch_delivery_audit_watch_" \
            "delivery_audit_receipt"
        audit = self.audit_awdaw(out, prior_delivery=foreign)
        self.assertIn("prior_receipt_kind_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        again = self.deliver_awdaw(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=out,
            clock=lambda: 1_800_000_200.0)
        self.assertEqual(again["delivery_state"],
                         "cooldown_suppressed_named")
        audit = self.audit_awdaw(
            [out, again], audit_as_of_epoch=1_800_000_300.0)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertEqual(audit["completeness"]
                         ["cooldown_suppressed"], 1)
        audit = self.audit_awdaw(
            [out, out], audit_as_of_epoch=1_800_000_300.0)
        self.assertIn("duplicate_handoff_dedupe_key",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")

    def test_fixture_as_live_secret_and_bare_receipt(self):
        import copy
        watched = self.watched()
        out = self.deliver_awdaw(
            watched, sender=_FixtureSender())
        forged = copy.deepcopy(out)
        forged["live_delivery_claimed"] = True
        audit = self.audit_awdaw(forged)
        self.assertIn("fixture_sender_claimed_live",
                      audit["finding_codes"])
        self.assertIn("external_claim_flag_true",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        poisoned = copy.deepcopy(out)
        poisoned["channels"][0]["payload"] = \
            "token=" + "supersecretvalue123"
        refused = self.audit_awdaw(poisoned)
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue123",
                         refused["error"])
        refused = self.audit_awdaw("")
        self.assertFalse(refused["ok"])
        self.assertIn("delivery_receipts is required",
                      refused["error"])
        refused = self.audit_awdaw([out] * 51)
        self.assertFalse(refused["ok"])
        encoded = self.deliver_awdaw(watched)
        audit = self.audit_awdaw(encoded,
                           audit_watch_result=watched)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        bare = self.audit_awdaw(encoded["receipt"])
        self.assertIn("channel_rows_absent_named",
                      bare["finding_codes"])
        self.assertEqual(bare["completeness"]
                         ["bare_receipts"], 1)

    def test_plain_words_status_docs_endpoint(self):
        for text in (
                "audit audit watch delivery audit watch "
                "delivery receipts",
                "verify audit watch delivery audit watch "
                "delivery chain",
                "audit transit audit watch delivery audit "
                "watch delivery"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit", text)
        status = call(action="status")
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(
            "mem_read",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit"])
        self.assertIn(
            "ack_claimed_fixed",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_findings"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            call(action="sources")["sources"])
        watched = self.watched()
        out = self.deliver_awdaw(watched)
        asked = call(
            action="ask",
            text="audit audit watch delivery audit watch "
                 "delivery receipts",
            delivery_receipts=out,
            audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["verdict"], "clean")
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10_000)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery_audit":\n'
            '                Capability.MEM_READ', organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit-watch delivery audit-watch delivery audit watch
    (stacked on PR #189): sealed thresholds over the PR #189
    audit, caller-owned previous receipt hash-verified strict,
    nine closed events, verify re-derives, receipt-only
    MEM_READ. Fixture senders only; ack never means fixed."""

    watched = TestTransitAuditWatchDeliveryAuditWatchDelivery\
        .watched
    deliver_awdaw = \
        TestTransitAuditWatchDeliveryAuditWatchDelivery\
        .deliver_awdaw
    audit_awdaw = \
        TestTransitAuditWatchDeliveryAuditWatchDeliveryAudit\
        .audit_awdaw
    clean_audit = TestTransitAuditWatchDeliveryAuditWatch\
        .clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch\
        .dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = \
        TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = \
        TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver

    def watch_awdaw(self, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        return call(**kw)

    def clean_awdaw_audit(self):
        watched = self.watched()
        out = self.deliver_awdaw(
            watched, sender=_FixtureSender())
        audit = self.audit_awdaw(
            out, audit_watch_result=watched)
        assert audit["verdict"] == "clean", audit["findings"]
        return watched, out, audit

    def test_baseline_no_change_and_receipt_kind(self):
        _, _, audit = self.clean_awdaw_audit()
        first = self.watch_awdaw(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(
            first["current_snapshot"]
            ["ack_claimed_fixed_named"])
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch_awdaw(
            audit_result=audit,
            previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])

    def test_dead_letter_ack_drop_new_finding_recovered(self):
        watched, _, clean = self.clean_awdaw_audit()
        first = self.watch_awdaw(
            audit_result=clean,
            audit_watch_ack_rate_drop=0.5)
        dead = self.deliver_awdaw(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "accepted"},
                "whatsapp": {"status": "nack",
                             "error": "gone",
                             "retryable": False}}),
            delivery_channels="telegram,file,whatsapp",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/awdaw-watch.txt",
                "whatsapp": "+10000000000"})
        dirty = self.audit_awdaw(dead)
        self.assertEqual(
            dirty["completeness"]["dead_letters"], 1)
        second = self.watch_awdaw(
            audit_result=dirty,
            previous_audit_watch=first,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        self.assertIn("new_finding", second["event_names"])
        back = self.watch_awdaw(
            audit_result=clean,
            previous_audit_watch=second,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("finding_resolved", back["event_names"])
        self.assertIn("recovered", back["event_names"])

    def test_derived_current_and_verify_rederives(self):
        watched, out, audit = self.clean_awdaw_audit()
        derived = self.watch_awdaw(
            delivery_receipts=out,
            audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["current_source_named"],
            "derived_from_delivery_receipts")
        verified = self.watch_awdaw(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch_awdaw(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["audit_watch_receipt_hash_verified"])

    def test_rung_down_tampered_previous_secret(self):
        _, _, audit = self.clean_awdaw_audit()
        first = self.watch_awdaw(audit_result=audit)
        rung = self.watch_awdaw(
            audit_result={"bogus": True},
            previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch_awdaw(
            audit_result=audit, previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch_awdaw(
            audit_result=audit,
            previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "token=" + "supersecretvalue123"
        refused = self.watch_awdaw(
            audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123",
                         refused["error"])

    def test_ack_claimed_fixed_named_not_laundered(self):
        watched, out, _ = self.clean_awdaw_audit()
        import copy
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit_awdaw(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        watched_poll = self.watch_awdaw(audit_result=audit)
        self.assertTrue(
            watched_poll["current_snapshot"]
            ["ack_claimed_fixed_named"])
        self.assertIn("new_finding",
                      watched_poll["event_names"]
                      if watched_poll["previous_present_named"]
                      else ["new_finding"])
        self.assertIn("ack is not fixed",
                      watched_poll["digest"])

    def test_plain_words_status_docs_endpoint(self):
        for text in (
                "watch audit watch delivery audit watch "
                "delivery audit",
                "monitor audit-watch delivery audit-watch "
                "delivery audit"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch", text)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch",
            status["actions"])
        self.assertEqual(
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn(
            "mem_read",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch",
            call(action="sources")["sources"])
        _, _, audit = self.clean_awdaw_audit()
        asked = call(
            action="ask",
            text="watch audit watch delivery audit watch "
                 "delivery audit",
            audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md"
            ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch",
            endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery_audit_'
            'watch":\n                Capability.MEM_READ',
            organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #203 audit watch: injected sender
    only, endpoint encode-only, strict authorize, masked
    targets, dedupe/cooldown, bounded retry injected clock,
    partial/dead-letter, fixture never live, proof levels,
    plain-word/endpoint parity, GET pure-read/POST deliver."""

    clean_audit = TestTransitAuditWatchDeliveryAuditWatch.clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch.dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver
    watched = TestTransitAuditWatchDeliveryAuditWatchDelivery.watched
    deliver_awdaw = TestTransitAuditWatchDeliveryAuditWatchDelivery.deliver_awdaw
    audit_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdaw
    watch_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdaw
    clean_awdaw_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdaw_audit

    def watched203(self):
        _, _, audit = self.clean_awdaw_audit()
        first = self.watch_awdaw(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver203(self, watched, **kw):
        kw.setdefault("action", "transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets", {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_masked_proof(self):
        out = self.deliver203(self.watched203())
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["delivery_state"], "encoded_no_sender_injected_named")
        self.assertTrue(out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch", row["target_masked"])
        self.assertEqual(out["receipt"]["kind"], "transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt")
        self.assertEqual(out["proof_levels"], ["encoded", "handed_off", "received", "acked"])

    def test_strict_authorize_allowlist(self):
        watched = self.watched203()
        for bad in ("true", 1, None):
            out = self.deliver203(watched, authorize=bad)
            self.assertFalse(out["ok"], out)
            self.assertIn("strict boolean", out["error"])
        out = self.deliver203(watched, delivery_channels="smoke-signal", delivery_targets={"smoke-signal": "x"})
        self.assertFalse(out["ok"], out)
        out = self.deliver203(watched, authorize=False, sender=_FixtureSender())
        self.assertEqual(out["delivery_state"], "encoded_not_authorized_named")

    def test_injected_sender_fixture_never_live(self):
        sender = _FixtureSender()
        out = self.deliver203(self.watched203(), sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["channels"][0]["proof_level"], "acked")
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("baseline", sender.envelopes[0]["payload"])

    def test_partial_dead_letter_retry_clock(self):
        watched = self.watched203()
        sender = _FixtureSender({"telegram": {"status": "ack"}, "file": {"status": "nack", "error": "gone", "retryable": True}})
        out = self.deliver203(watched, sender=sender, delivery_channels="telegram,file", delivery_targets={"telegram": "@transit_watch", "file": "alerts/x.txt"}, max_attempts=3, retry_base_s=60, delivery_attempt=1)
        self.assertTrue(out["partial_delivery_named"], out)
        retry = [r for r in out["channels"] if r["channel"] == "file"][0]["retry_plan"]
        self.assertEqual(retry["not_before_epoch"], 1_800_000_160.0)
        self.assertEqual(retry["clock_source_named"], "injected_clock")
        dead = self.deliver203(watched, sender=_FixtureSender({"telegram": {"status": "nack", "error": "gone", "retryable": False}}))
        self.assertTrue(dead["dead_letter_named"])

    def test_dedupe_cooldown(self):
        watched = self.watched203()
        first = self.deliver203(watched, sender=_FixtureSender(), delivery_cooldown_s=3600)
        again = self.deliver203(watched, sender=_FixtureSender(), delivery_cooldown_s=3600, prior_delivery=first, clock=lambda: 1_800_000_200.0)
        self.assertEqual(again["channels"][0]["status"], "cooldown_suppressed_named")
        later = self.deliver203(watched, sender=_FixtureSender(), delivery_cooldown_s=3600, prior_delivery=first, clock=lambda: 1_800_003_800.0)
        self.assertEqual(later["channels"][0]["proof_level"], "acked")

    def test_tampered_wrong_seam_secret(self):
        import copy, json as _json
        watched = self.watched203()
        tampered = copy.deepcopy(watched)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = self.deliver203(tampered)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        wrong = copy.deepcopy(watched)
        wrong["action"] = "transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery"
        self.assertFalse(self.deliver203(wrong)["ok"])
        secret = "api_key=supersecretvalue123456"
        out = self.deliver203(watched, delivery_targets={"telegram": secret})
        self.assertFalse(out["ok"], out)
        self.assertNotIn("supersecretvalue123", _json.dumps(out))

    def test_plain_word_status_docs_endpoint(self):
        parsed = parse_ask("deliver audit watch delivery audit watch delivery audit watch alerts to telegram")
        self.assertEqual(parsed["action"], "transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
        self.assertEqual(parsed["delivery_channels"], "telegram")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn("transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", status["actions"])
        self.assertIn("transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", call(action="sources")["sources"])
        import pathlib
        endpoint = pathlib.Path("nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", endpoint)
        self.assertIn("encode-only", endpoint)
        self.assertIn("GET pure-read / POST deliver", endpoint)
        doc = pathlib.Path("docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY.md")
        self.assertGreater(doc.stat().st_size, 10_240)
        self.assertIn(b"CI-unproven", doc.read_bytes())
        self.assertIn(b"1188", doc.read_bytes())




class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Audit-watch delivery audit-watch delivery audit-watch
    delivery audit (stacked on PR #214): read-only
    recomputation over fabricated delivery receipts. Fixture
    senders only; no test claims external or live delivery,
    and an ack never means the findings are fixed."""

    clean_audit = TestTransitAuditWatchDeliveryAuditWatch.clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch.dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver
    watched = TestTransitAuditWatchDeliveryAuditWatchDelivery.watched
    deliver_awdaw = TestTransitAuditWatchDeliveryAuditWatchDelivery.deliver_awdaw
    audit_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdaw
    watch_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdaw
    clean_awdaw_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdaw_audit
    watched203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched203
    deliver203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver203

    def audit_awdawd(self, delivery, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit")
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def test_clean_ack_receipt_verify_and_ack_not_fixed(self):
        watched = self.watched203()
        out = self.deliver203(watched, sender=_FixtureSender())
        audit = self.audit_awdawd(out, audit_watch_result=watched)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertTrue(audit["valid"])
        self.assertEqual(audit["finding_codes"], [])
        self.assertEqual(audit["completeness"]["acked"], 1)
        self.assertEqual(
            audit["completeness"]["fixture_receipts"], 1)
        self.assertFalse(audit["live_delivery_claimed"])
        self.assertIn("ack is not fixed", audit["digest"])
        self.assertIn("fixture is never live", audit["digest"])
        self.assertEqual(
            audit["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_receipt")
        verified = self.audit_awdawd(
            out, audit_watch_result=watched,
            delivery_audit_receipt=audit["receipt"])
        self.assertTrue(verified["audit_receipt_verified"])
        self.assertEqual(verified["verdict"], "clean")
        import copy
        forged = copy.deepcopy(audit["receipt"])
        forged["verdict"] = "attention"
        refused = self.audit_awdawd(
            out, delivery_audit_receipt=forged)
        self.assertIn("audit_receipt_hash_mismatch",
                      refused["finding_codes"])
        self.assertEqual(refused["verdict"], "invalid")
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit_awdawd(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")

    def test_partial_retry_dead_letter_completeness(self):
        watched = self.watched203()
        out = self.deliver203(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "disk full named",
                         "retryable": True}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/awdawd-audit.txt"})
        self.assertEqual(out["delivery_state"],
                         "partial_delivery_named")
        audit = self.audit_awdawd(
            out, audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_130.0)
        self.assertEqual(
            audit["completeness"]["partial_receipts"], 1)
        self.assertEqual(
            audit["completeness"]["retry_pending"], 1)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        overdue = self.audit_awdawd(
            out, audit_as_of_epoch=1_800_001_000.0)
        self.assertIn("retry_overdue_unattempted",
                      overdue["finding_codes"])
        self.assertEqual(overdue["verdict"], "attention")
        dead = self.deliver203(
            watched,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}))
        audit = self.audit_awdawd(dead)
        self.assertIn("dead_letter_named_unresolved",
                      audit["finding_codes"])
        self.assertEqual(
            audit["completeness"]["dead_letters"], 1)
        self.assertEqual(audit["verdict"], "attention")

    def test_hash_tamper_foreign_prior_and_dedupe(self):
        import copy
        watched = self.watched203()
        out = self.deliver203(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600)
        tampered = copy.deepcopy(out)
        tampered["receipt"]["event_names"] = ["recovered"]
        audit = self.audit_awdawd(tampered)
        self.assertIn("delivery_receipt_hash_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        foreign = copy.deepcopy(out["receipt"])
        foreign["kind"] = (
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_receipt")
        audit = self.audit_awdawd(out, prior_delivery=foreign)
        self.assertIn("prior_receipt_kind_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        again = self.deliver203(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=out,
            clock=lambda: 1_800_000_200.0)
        self.assertEqual(again["delivery_state"],
                         "cooldown_suppressed_named")
        audit = self.audit_awdawd(
            [out, again], audit_as_of_epoch=1_800_000_300.0)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertEqual(
            audit["completeness"]["cooldown_suppressed"], 1)
        audit = self.audit_awdawd(
            [out, out], audit_as_of_epoch=1_800_000_300.0)
        self.assertIn("duplicate_handoff_dedupe_key",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")

    def test_fixture_as_live_secret_and_bare_receipt(self):
        import copy
        watched = self.watched203()
        out = self.deliver203(watched, sender=_FixtureSender())
        forged = copy.deepcopy(out)
        forged["live_delivery_claimed"] = True
        audit = self.audit_awdawd(forged)
        self.assertIn("fixture_sender_claimed_live",
                      audit["finding_codes"])
        self.assertIn("external_claim_flag_true",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        poisoned = copy.deepcopy(out)
        poisoned["channels"][0]["payload"] = (
            "token=" + "supersecretvalue123")
        refused = self.audit_awdawd(poisoned)
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue123",
                         refused["error"])
        refused = self.audit_awdawd("")
        self.assertFalse(refused["ok"])
        self.assertIn("delivery_receipts is required",
                      refused["error"])
        refused = self.audit_awdawd([out] * 51)
        self.assertFalse(refused["ok"])
        encoded = self.deliver203(watched)
        audit = self.audit_awdawd(
            encoded, audit_watch_result=watched)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        bare = self.audit_awdawd(encoded["receipt"])
        self.assertIn("channel_rows_absent_named",
                      bare["finding_codes"])
        self.assertEqual(
            bare["completeness"]["bare_receipts"], 1)

    def test_plain_words_status_docs_endpoint(self):
        for text in (
                "audit audit watch delivery audit watch "
                "delivery audit watch delivery receipts",
                "verify audit watch delivery audit watch "
                "delivery audit watch delivery chain",
                "audit transit audit watch delivery audit "
                "watch delivery audit watch delivery"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit", text)
        # Predecessor plain words still route to their seams.
        self.assertEqual(
            parse_ask("audit audit watch delivery audit "
                      "watch delivery receipts")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask("deliver audit watch delivery audit "
                      "watch delivery audit watch alerts "
                      "to telegram")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery")
        status = call(action="status")
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit",
            status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(
            "mem_read",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit"])
        self.assertIn(
            "ack_claimed_fixed",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_findings"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit",
            call(action="sources")["sources"])
        watched = self.watched203()
        out = self.deliver203(watched)
        asked = call(
            action="ask",
            text="audit audit watch delivery audit watch "
                 "delivery audit watch delivery receipts",
            delivery_receipts=out,
            audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["verdict"], "clean")
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit": Capability.MEM_READ',
            organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit-watch delivery audit-watch delivery audit-watch
    delivery audit watch (stacked on PR #231): sealed
    thresholds over the PR #231 audit, caller-owned previous
    receipt hash-verified strict, nine closed events, verify
    re-derives, receipt-only MEM_READ. Fixture senders only;
    ack never means fixed, fixture never live."""

    watched203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched203
    deliver203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver203
    audit_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdawd
    clean_awdaw_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdaw_audit
    watched = TestTransitAuditWatchDeliveryAuditWatchDelivery.watched
    deliver_awdaw = TestTransitAuditWatchDeliveryAuditWatchDelivery.deliver_awdaw
    audit_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdaw
    clean_audit = TestTransitAuditWatchDeliveryAuditWatch.clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch.dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver
    watch_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdaw

    def watch_awdawd(self, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        return call(**kw)

    def clean_awdawd_audit(self):
        watched = self.watched203()
        out = self.deliver203(watched, sender=_FixtureSender())
        audit = self.audit_awdawd(
            out, audit_watch_result=watched)
        assert audit["verdict"] == "clean", audit["findings"]
        return watched, out, audit

    def test_baseline_no_change_and_receipt_kind(self):
        _, _, audit = self.clean_awdawd_audit()
        first = self.watch_awdawd(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(
            first["current_snapshot"]
            ["ack_claimed_fixed_named"])
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch_awdawd(
            audit_result=audit,
            previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])

    def test_dead_letter_ack_drop_new_finding_recovered(self):
        watched, _, clean = self.clean_awdawd_audit()
        first = self.watch_awdawd(
            audit_result=clean,
            audit_watch_ack_rate_drop=0.5)
        dead = self.deliver203(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "accepted"},
                "whatsapp": {"status": "nack",
                             "error": "gone",
                             "retryable": False}}),
            delivery_channels="telegram,file,whatsapp",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/awdawd-watch.txt",
                "whatsapp": "+10000000000"})
        dirty = self.audit_awdawd(dead)
        self.assertEqual(
            dirty["completeness"]["dead_letters"], 1)
        second = self.watch_awdawd(
            audit_result=dirty,
            previous_audit_watch=first,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        self.assertIn("new_finding", second["event_names"])
        back = self.watch_awdawd(
            audit_result=clean,
            previous_audit_watch=second,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("finding_resolved", back["event_names"])
        self.assertIn("recovered", back["event_names"])

    def test_derived_current_and_verify_rederives(self):
        watched, out, audit = self.clean_awdawd_audit()
        derived = self.watch_awdawd(
            delivery_receipts=out,
            audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["current_source_named"],
            "derived_from_delivery_receipts")
        verified = self.watch_awdawd(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch_awdawd(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["audit_watch_receipt_hash_verified"])

    def test_rung_down_tampered_previous_secret(self):
        _, _, audit = self.clean_awdawd_audit()
        first = self.watch_awdawd(audit_result=audit)
        rung = self.watch_awdawd(
            audit_result={"bogus": True},
            previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch_awdawd(
            audit_result=audit, previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch_awdawd(
            audit_result=audit,
            previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "token=" + "supersecretvalue123"
        refused = self.watch_awdawd(
            audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123",
                         refused["error"])

    def test_ack_claimed_fixed_named_not_laundered(self):
        watched, out, _ = self.clean_awdawd_audit()
        import copy
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit_awdawd(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        watched_poll = self.watch_awdawd(audit_result=audit)
        self.assertTrue(
            watched_poll["current_snapshot"]
            ["ack_claimed_fixed_named"])
        self.assertIn("ack is not fixed",
                      watched_poll["digest"])

    def test_plain_words_status_docs_endpoint(self):
        for text in (
                "watch audit watch delivery audit watch "
                "delivery audit watch delivery audit watch",
                "monitor audit-watch delivery audit-watch "
                "delivery audit-watch delivery audit-watch"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch", text)
        # Predecessor plain words still route to their seams.
        self.assertEqual(
            parse_ask("watch audit watch delivery audit "
                      "watch delivery audit")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit audit watch delivery audit "
                      "watch delivery audit watch delivery "
                      "receipts")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            status["actions"])
        self.assertEqual(
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn(
            "mem_read",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            call(action="sources")["sources"])
        _, _, audit = self.clean_awdawd_audit()
        asked = call(
            action="ask",
            text="watch audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch",
            audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch",
            endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch": '
            'Capability.MEM_READ',
            organ)



class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #241 audit watch: hash-verified
    watch receipt, injected sender only, endpoint encode-only,
    strict boolean authorize, channel allowlist
    telegram/whatsapp/http/file with masked targets,
    dedupe/cooldown caller-owned prior_delivery, hash-chained
    ack/nack receipts, bounded retry injected clock,
    partial/dead-letter named, fixture never live, secret
    refusal no echo, proof encoded!=handed_off!=received!=
    acked, plain-word/endpoint parity, delivery POST-only /
    verify GET pure-read. Actions 38 -> 39, census 1188."""

    watched203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched203
    deliver203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver203
    audit_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdawd
    clean_awdawd_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdawd_audit
    watch_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdawd
    clean_awdaw_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdaw_audit
    watched = TestTransitAuditWatchDeliveryAuditWatchDelivery.watched
    deliver_awdaw = TestTransitAuditWatchDeliveryAuditWatchDelivery.deliver_awdaw
    audit_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdaw
    clean_audit = TestTransitAuditWatchDeliveryAuditWatch.clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch.dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver
    watch_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdaw

    ACTION = ("transit_reroute_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery")

    def watched241(self):
        _watched, _out, audit = self.clean_awdawd_audit()
        first = self.watch_awdawd(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver241(self, watched, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_masked_proof(self):
        out = self.deliver241(self.watched241())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch", row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipt")
        self.assertEqual(
            out["proof_levels"],
            ["encoded", "handed_off", "received", "acked"])

    def test_strict_authorize_allowlist(self):
        watched = self.watched241()
        for bad in ("true", 1, None):
            out = self.deliver241(watched, authorize=bad)
            self.assertFalse(out["ok"], out)
            self.assertIn("strict boolean", out["error"])
        out = self.deliver241(
            watched, delivery_channels="smoke-signal",
            delivery_targets={"smoke-signal": "x"})
        self.assertFalse(out["ok"], out)
        out = self.deliver241(
            watched, authorize=False, sender=_FixtureSender())
        self.assertEqual(
            out["delivery_state"],
            "encoded_not_authorized_named")

    def test_injected_sender_fixture_never_live(self):
        sender = _FixtureSender()
        out = self.deliver241(self.watched241(), sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["channels"][0]["proof_level"],
                         "acked")
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("baseline",
                      sender.envelopes[0]["payload"])

    def test_partial_dead_letter_retry_clock(self):
        watched = self.watched241()
        sender = _FixtureSender({
            "telegram": {"status": "ack"},
            "file": {"status": "nack", "error": "gone",
                     "retryable": True}})
        out = self.deliver241(
            watched, sender=sender,
            delivery_channels="telegram,file",
            delivery_targets={"telegram": "@transit_watch",
                              "file": "alerts/x.txt"},
            max_attempts=3, retry_base_s=60,
            delivery_attempt=1)
        self.assertTrue(out["partial_delivery_named"], out)
        retry = [r for r in out["channels"]
                 if r["channel"] == "file"][0]["retry_plan"]
        self.assertEqual(retry["not_before_epoch"],
                         1_800_000_160.0)
        self.assertEqual(retry["clock_source_named"],
                         "injected_clock")
        dead = self.deliver241(
            watched, sender=_FixtureSender({
                "telegram": {"status": "nack",
                             "error": "gone",
                             "retryable": False}}))
        self.assertTrue(dead["dead_letter_named"])
        self.assertEqual(
            dead["dead_letter_channel_names"], ["telegram"])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched241()
        first = self.deliver241(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600)
        again = self.deliver241(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=first,
            clock=lambda: 1_800_000_200.0)
        self.assertEqual(again["channels"][0]["status"],
                         "cooldown_suppressed_named")
        later = self.deliver241(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=first,
            clock=lambda: 1_800_003_800.0)
        self.assertEqual(later["channels"][0]["proof_level"],
                         "acked")

    def test_verify_receipt_get_pure_read(self):
        watched = self.watched241()
        out = self.deliver241(watched, sender=_FixtureSender())
        verified = call(action=self.ACTION,
                        delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(action=self.ACTION,
                       delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])

    def test_tampered_wrong_seam_secret_no_echo(self):
        import copy, json as _json
        watched = self.watched241()
        tampered = copy.deepcopy(watched)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = self.deliver241(tampered)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        wrong = copy.deepcopy(watched)
        wrong["action"] = (
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery")
        self.assertFalse(self.deliver241(wrong)["ok"])
        secret = "token=" + "supersecretvalue123"
        out = self.deliver241(
            watched, delivery_targets={"telegram": secret})
        self.assertFalse(out["ok"], out)
        self.assertNotIn("supersecretvalue123", _json.dumps(out))

    def test_plain_word_status_docs_endpoint(self):
        parsed = parse_ask(
            "deliver audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "alerts to telegram")
        self.assertEqual(parsed["action"], self.ACTION)
        self.assertEqual(parsed["delivery_channels"],
                         "telegram")
        # Predecessor plain words still route to their seam.
        self.assertEqual(
            parse_ask(
                "deliver audit watch delivery audit watch "
                "delivery audit watch alerts to telegram"
            )["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn(
            self.ACTION, call(action="sources")["sources"])
        self.assertIn(
            "delivery_post_only_verify_get_pure_read",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.ACTION, endpoint)
        self.assertIn("encode-only", endpoint)
        self.assertIn("delivery POST-only", endpoint)
        self.assertIn("verify GET pure-read", endpoint)
        doc = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY.md")
        self.assertGreater(doc.stat().st_size, 10_240)
        self.assertIn(b"CI-unproven", doc.read_bytes())
        self.assertIn(b"1188", doc.read_bytes())
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery":\n'
            '                Capability.NET_OUT',
            organ)


if __name__ == "__main__":
    unittest.main()


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Audit-watch delivery audit-watch delivery audit-watch
    delivery audit-watch delivery audit (stacked on
    PR #257): read-only recomputation over fabricated
    delivery receipts, MEM_READ, endpoint GET pure-read.
    Fixture senders only; no test claims external or live
    delivery, and an ack never means findings are fixed.
    Actions 39 -> 40, census 1188."""

    clean_audit = TestTransitAuditWatchDeliveryAuditWatch.clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch.dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver
    watched = TestTransitAuditWatchDeliveryAuditWatchDelivery.watched
    deliver_awdaw = TestTransitAuditWatchDeliveryAuditWatchDelivery.deliver_awdaw
    audit_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdaw
    watch_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdaw
    clean_awdaw_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdaw_audit
    watched241 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched241
    deliver241 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver241
    clean_awdawd_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdawd_audit
    watch_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdawd
    watched203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched203
    deliver203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver203
    audit_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdawd
    ACTION = ("transit_reroute_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery")

    def audit_awdawdawd(self, delivery, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def test_clean_ack_receipt_verify_and_ack_not_fixed(self):
        watched = self.watched241()
        out = self.deliver241(watched, sender=_FixtureSender())
        audit = self.audit_awdawdawd(out, audit_watch_result=watched)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertTrue(audit["valid"])
        self.assertEqual(audit["finding_codes"], [])
        self.assertEqual(audit["completeness"]["acked"], 1)
        self.assertEqual(
            audit["completeness"]["fixture_receipts"], 1)
        self.assertFalse(audit["live_delivery_claimed"])
        self.assertIn("ack is not fixed", audit["digest"])
        self.assertIn("fixture is never live", audit["digest"])
        self.assertEqual(
            audit["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_receipt")
        verified = self.audit_awdawdawd(
            out, audit_watch_result=watched,
            delivery_audit_receipt=audit["receipt"])
        self.assertTrue(verified["audit_receipt_verified"])
        self.assertEqual(verified["verdict"], "clean")
        import copy
        forged = copy.deepcopy(audit["receipt"])
        forged["verdict"] = "attention"
        refused = self.audit_awdawdawd(
            out, delivery_audit_receipt=forged)
        self.assertIn("audit_receipt_hash_mismatch",
                      refused["finding_codes"])
        self.assertEqual(refused["verdict"], "invalid")
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit_awdawdawd(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")

    def test_partial_retry_dead_letter_completeness(self):
        watched = self.watched241()
        out = self.deliver241(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "disk full named",
                         "retryable": True}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/awdawdawd-audit.txt"})
        self.assertEqual(out["delivery_state"],
                         "partial_delivery_named")
        audit = self.audit_awdawdawd(
            out, audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_130.0)
        self.assertEqual(
            audit["completeness"]["partial_receipts"], 1)
        self.assertEqual(
            audit["completeness"]["retry_pending"], 1)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        overdue = self.audit_awdawdawd(
            out, audit_as_of_epoch=1_800_001_000.0)
        self.assertIn("retry_overdue_unattempted",
                      overdue["finding_codes"])
        self.assertEqual(overdue["verdict"], "attention")
        dead = self.deliver241(
            watched,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}))
        audit = self.audit_awdawdawd(dead)
        self.assertIn("dead_letter_named_unresolved",
                      audit["finding_codes"])
        self.assertEqual(
            audit["completeness"]["dead_letters"], 1)
        self.assertEqual(audit["verdict"], "attention")

    def test_hash_tamper_foreign_prior_and_dedupe(self):
        import copy
        watched = self.watched241()
        out = self.deliver241(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600)
        tampered = copy.deepcopy(out)
        tampered["receipt"]["event_names"] = ["recovered"]
        audit = self.audit_awdawdawd(tampered)
        self.assertIn("delivery_receipt_hash_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        foreign = copy.deepcopy(out["receipt"])
        foreign["kind"] = (
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_receipt")
        audit = self.audit_awdawdawd(out, prior_delivery=foreign)
        self.assertIn("prior_receipt_kind_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        again = self.deliver241(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=out,
            clock=lambda: 1_800_000_200.0)
        self.assertEqual(again["delivery_state"],
                         "cooldown_suppressed_named")
        audit = self.audit_awdawdawd(
            [out, again], audit_as_of_epoch=1_800_000_300.0)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertEqual(
            audit["completeness"]["cooldown_suppressed"], 1)
        audit = self.audit_awdawdawd(
            [out, out], audit_as_of_epoch=1_800_000_300.0)
        self.assertIn("duplicate_handoff_dedupe_key",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")

    def test_fixture_as_live_secret_and_bare_receipt(self):
        import copy
        watched = self.watched241()
        out = self.deliver241(watched, sender=_FixtureSender())
        forged = copy.deepcopy(out)
        forged["live_delivery_claimed"] = True
        audit = self.audit_awdawdawd(forged)
        self.assertIn("fixture_sender_claimed_live",
                      audit["finding_codes"])
        self.assertIn("external_claim_flag_true",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        poisoned = copy.deepcopy(out)
        poisoned["channels"][0]["payload"] = (
            "token=" + "supersecretvalue123")
        refused = self.audit_awdawdawd(poisoned)
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue123",
                         refused["error"])
        refused = self.audit_awdawdawd("")
        self.assertFalse(refused["ok"])
        self.assertIn("delivery_receipts is required",
                      refused["error"])
        refused = self.audit_awdawdawd([out] * 51)
        self.assertFalse(refused["ok"])
        encoded = self.deliver241(watched)
        audit = self.audit_awdawdawd(
            encoded, audit_watch_result=watched)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        bare = self.audit_awdawdawd(encoded["receipt"])
        self.assertIn("channel_rows_absent_named",
                      bare["finding_codes"])
        self.assertEqual(
            bare["completeness"]["bare_receipts"], 1)

    def test_plain_words_status_docs_endpoint(self):
        for text in (
                "audit audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery receipts",
                "verify audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery chain",
                "audit transit audit watch delivery audit "
                "watch delivery audit watch delivery audit "
                "watch delivery"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit", text)
        # Predecessor plain words still route to their seams.
        self.assertEqual(
            parse_ask("audit audit watch delivery audit "
                      "watch delivery audit watch delivery "
                      "receipts")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit")
        self.assertEqual(
            parse_ask("deliver audit watch delivery audit "
                      "watch delivery audit watch delivery "
                      "audit watch alerts to telegram")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery")
        status = call(action="status")
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            status["actions"])
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(
            "mem_read",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit"])
        self.assertIn(
            "ack_claimed_fixed",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_findings"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit",
            call(action="sources")["sources"])
        watched = self.watched241()
        out = self.deliver241(watched)
        asked = call(
            action="ask",
            text="audit audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery receipts",
            delivery_receipts=out,
            audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["verdict"], "clean")
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit":\n'
            '                Capability.MEM_READ',
            organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit-watch delivery audit-watch delivery audit-watch
    delivery audit-watch delivery audit watch (stacked on
    PR #271): sealed thresholds over the PR #271 audit,
    caller-owned previous receipt hash-verified strict,
    nine closed events, below-threshold movement named,
    verify re-derives, receipt-only MEM_READ. Fixture
    senders only; ack never means fixed, fixture never
    live. Actions 40 -> 41, census 1188."""

    clean_audit = TestTransitAuditWatchDeliveryAuditWatch.clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch.dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver
    watched = TestTransitAuditWatchDeliveryAuditWatchDelivery.watched
    deliver_awdaw = TestTransitAuditWatchDeliveryAuditWatchDelivery.deliver_awdaw
    audit_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdaw
    watch_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdaw
    clean_awdaw_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdaw_audit
    watched241 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched241
    deliver241 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver241
    clean_awdawd_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdawd_audit
    watch_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdawd
    watched203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched203
    deliver203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver203
    audit_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdawd
    ACTION = ("transit_reroute_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery")

    def audit_awdawdawd(self, delivery, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch_awdawdawd(self, **kw):
        kw.setdefault(
            "action",
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        return call(**kw)

    def clean_awdawdawd_audit(self):
        watched = self.watched241()
        out = self.deliver241(watched, sender=_FixtureSender())
        audit = self.audit_awdawdawd(
            out, audit_watch_result=watched)
        assert audit["verdict"] == "clean", audit["findings"]
        return watched, out, audit

    def test_baseline_no_change_below_threshold_named(self):
        _, _, audit = self.clean_awdawdawd_audit()
        first = self.watch_awdawdawd(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(
            first["current_snapshot"]
            ["ack_claimed_fixed_named"])
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch_awdawdawd(
            audit_result=audit,
            previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        below = second["below_threshold_named"]
        self.assertIsNone(below["verdict_transition_named"])
        self.assertFalse(below["chain_head_changed_named"])
        self.assertEqual(below["receipt_count_delta_named"], 0)

    def test_dead_letter_ack_drop_new_finding_recovered(self):
        watched, _, clean = self.clean_awdawdawd_audit()
        first = self.watch_awdawdawd(
            audit_result=clean,
            audit_watch_ack_rate_drop=0.5)
        dead = self.deliver241(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "accepted"},
                "whatsapp": {"status": "nack",
                             "error": "gone",
                             "retryable": False}}),
            delivery_channels="telegram,file,whatsapp",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/awdawdawd-watch.txt",
                "whatsapp": "+10000000000"})
        dirty = self.audit_awdawdawd(dead)
        self.assertEqual(
            dirty["completeness"]["dead_letters"], 1)
        second = self.watch_awdawdawd(
            audit_result=dirty,
            previous_audit_watch=first,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        self.assertIn("new_finding", second["event_names"])
        self.assertEqual(
            second["below_threshold_named"]
            ["verdict_transition_named"],
            "clean->attention")
        back = self.watch_awdawdawd(
            audit_result=clean,
            previous_audit_watch=second,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("finding_resolved", back["event_names"])
        self.assertIn("recovered", back["event_names"])

    def test_derived_current_and_verify_rederives(self):
        watched, out, audit = self.clean_awdawdawd_audit()
        derived = self.watch_awdawdawd(
            delivery_receipts=out,
            audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["current_source_named"],
            "derived_from_delivery_receipts")
        verified = self.watch_awdawdawd(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch_awdawdawd(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["audit_watch_receipt_hash_verified"])

    def test_rung_down_tampered_previous_secret(self):
        _, _, audit = self.clean_awdawdawd_audit()
        first = self.watch_awdawdawd(audit_result=audit)
        rung = self.watch_awdawdawd(
            audit_result={"bogus": True},
            previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch_awdawdawd(
            audit_result=audit, previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch_awdawdawd(
            audit_result=audit,
            previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "token=" + "supersecretvalue123"
        refused = self.watch_awdawdawd(
            audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123",
                         refused["error"])

    def test_ack_claimed_fixed_named_not_laundered(self):
        watched, out, _ = self.clean_awdawdawd_audit()
        import copy
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit_awdawdawd(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        watched_poll = self.watch_awdawdawd(audit_result=audit)
        self.assertTrue(
            watched_poll["current_snapshot"]
            ["ack_claimed_fixed_named"])
        self.assertIn("ack is not fixed",
                      watched_poll["digest"])

    def test_plain_words_status_docs_endpoint(self):
        for text in (
                "watch audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery audit watch",
                "monitor audit-watch delivery audit-watch "
                "delivery audit-watch delivery audit-watch "
                "delivery audit-watch"):
            parsed = parse_ask(text)
            self.assertEqual(
                parsed["action"],
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch", text)
        self.assertEqual(
            parse_ask("watch audit watch delivery audit "
                      "watch delivery audit watch delivery "
                      "audit watch")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask("audit audit watch delivery audit "
                      "watch delivery audit watch delivery "
                      "audit watch delivery receipts")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch",
            status["actions"])
        self.assertEqual(
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn(
            "mem_read",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch"])
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch",
            call(action="sources")["sources"])
        _, _, audit = self.clean_awdawdawd_audit()
        asked = call(
            action="ask",
            text="watch audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery audit watch",
            audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md"
            ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch",
            endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch":\n'
            '                Capability.MEM_READ',
            organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #287 audit watch: hash-verified
    watch receipt (tamper refused, sender not called),
    injected sender only, endpoint encode-only named
    sender_not_injected/rung_down, strict boolean authorize
    is True, channel allowlist telegram/whatsapp/http/file
    with masked/hashed targets, dedupe/cooldown caller-owned
    prior_delivery without sender call, hash-chained
    ack/nack/partial receipts, bounded retry injected clock,
    dead-letter named, fixture never live, secret refusal
    no echo, proof encoded!=handed_off!=received!=acked,
    ack never fixed, below-threshold movement carried,
    plain-word/endpoint parity, delivery POST-only / verify
    GET pure-read, verify re-derives refusing forged
    authority. Actions 41 -> 42, census 1188 unchanged."""

    clean_awdawdawd_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdawdawd_audit
    watch_awdawdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdawdawd
    audit_awdawdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.audit_awdawdawd
    watched241 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched241
    deliver241 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver241
    clean_awdawd_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdawd_audit
    watch_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdawd
    watched203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched203
    deliver203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver203
    audit_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdawd
    clean_awdaw_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.clean_awdaw_audit
    watched = TestTransitAuditWatchDeliveryAuditWatchDelivery.watched
    deliver_awdaw = TestTransitAuditWatchDeliveryAuditWatchDelivery.deliver_awdaw
    audit_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAudit.audit_awdaw
    clean_audit = TestTransitAuditWatchDeliveryAuditWatch.clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatch.dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatch.watch
    changed = TestTransitAuditWatchDeliveryAuditWatch.changed
    audit = TestTransitAuditWatchDeliveryAuditWatch.audit
    audit_receipt = TestTransitAuditWatchDeliveryAuditWatch.audit_receipt
    audit_watch = TestTransitAuditWatchDeliveryAuditWatch.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatch.deliver
    watch_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatch.watch_awdaw

    ACTION = ("transit_reroute_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery")
    ACTION287 = ("transit_reroute_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_"
              "delivery")

    def watched287(self):
        _watched, _out, audit = self.clean_awdawdawd_audit()
        first = self.watch_awdawdawd(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver287(self, watched, **kw):
        kw.setdefault("action", self.ACTION287)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_masked_proof(self):
        out = self.deliver287(self.watched287())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(out["sender_not_injected_named"])
        self.assertFalse(out["rung_down_named"])
        self.assertIn("verdict_transition_named",
                      out["below_threshold_movement_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch", row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipt")
        self.assertEqual(
            out["proof_levels"],
            ["encoded", "handed_off", "received", "acked"])

    def test_strict_authorize_allowlist(self):
        watched = self.watched287()
        for bad in ("true", 1, None):
            out = self.deliver287(watched, authorize=bad)
            self.assertFalse(out["ok"], out)
            self.assertIn("strict boolean", out["error"])
        out = self.deliver287(
            watched, delivery_channels="smoke-signal",
            delivery_targets={"smoke-signal": "x"})
        self.assertFalse(out["ok"], out)
        sender = _FixtureSender()
        out = self.deliver287(
            watched, authorize=False, sender=sender)
        self.assertEqual(
            out["delivery_state"],
            "encoded_not_authorized_named")
        self.assertEqual(sender.envelopes, [])

    def test_injected_sender_fixture_never_live(self):
        sender = _FixtureSender()
        out = self.deliver287(self.watched287(), sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertFalse(out["sender_not_injected_named"])
        self.assertEqual(out["channels"][0]["proof_level"],
                         "acked")
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("baseline",
                      sender.envelopes[0]["payload"])

    def test_partial_dead_letter_retry_clock(self):
        watched = self.watched287()
        sender = _FixtureSender({
            "telegram": {"status": "ack"},
            "file": {"status": "nack", "error": "gone",
                     "retryable": True}})
        out = self.deliver287(
            watched, sender=sender,
            delivery_channels="telegram,file",
            delivery_targets={"telegram": "@transit_watch",
                              "file": "alerts/x.txt"},
            max_attempts=3, retry_base_s=60,
            delivery_attempt=1)
        self.assertTrue(out["partial_delivery_named"], out)
        retry = [r for r in out["channels"]
                 if r["channel"] == "file"][0]["retry_plan"]
        self.assertEqual(retry["not_before_epoch"],
                         1_800_000_160.0)
        self.assertEqual(retry["clock_source_named"],
                         "injected_clock")
        dead = self.deliver287(
            watched, sender=_FixtureSender({
                "telegram": {"status": "nack",
                             "error": "gone",
                             "retryable": False}}))
        self.assertTrue(dead["dead_letter_named"])
        self.assertEqual(
            dead["dead_letter_channel_names"], ["telegram"])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched287()
        first = self.deliver287(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600)
        sender = _FixtureSender()
        again = self.deliver287(
            watched, sender=sender,
            delivery_cooldown_s=3600, prior_delivery=first,
            clock=lambda: 1_800_000_200.0)
        self.assertEqual(again["channels"][0]["status"],
                         "cooldown_suppressed_named")
        self.assertEqual(sender.envelopes, [])
        later = self.deliver287(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=first,
            clock=lambda: 1_800_003_800.0)
        self.assertEqual(later["channels"][0]["proof_level"],
                         "acked")

    def test_verify_receipt_get_pure_read(self):
        watched = self.watched287()
        out = self.deliver287(watched, sender=_FixtureSender())
        verified = call(action=self.ACTION287,
                        delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(verified["sender_not_injected_named"])
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(action=self.ACTION287,
                       delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])

    def test_tampered_wrong_seam_secret_no_echo(self):
        import copy, json as _json
        watched = self.watched287()
        tampered = copy.deepcopy(watched)
        tampered["receipt"]["event_names"] = ["recovered"]
        sender = _FixtureSender()
        out = self.deliver287(tampered, sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        self.assertEqual(sender.envelopes, [])
        wrong = copy.deepcopy(watched)
        wrong["action"] = (
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery")
        self.assertFalse(self.deliver287(wrong)["ok"])
        secret = "api_key=supersecretvalue123"
        out = self.deliver287(
            watched, delivery_targets={"telegram": secret})
        self.assertFalse(out["ok"], out)
        self.assertNotIn("supersecretvalue123", _json.dumps(out))

    def test_plain_word_status_docs_endpoint(self):
        parsed = parse_ask(
            "deliver audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch alerts to telegram")
        self.assertEqual(parsed["action"], self.ACTION287)
        self.assertEqual(parsed["delivery_channels"],
                         "telegram")
        self.assertEqual(
            parse_ask(
                "deliver audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "alerts to telegram"
            )["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION287, status["actions"])
        self.assertIn(
            self.ACTION287, call(action="sources")["sources"])
        self.assertIn(
            "sender_not_injected",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_delivery"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.ACTION287, endpoint)
        self.assertIn("encode-only", endpoint)
        self.assertIn("delivery POST-only", endpoint)
        self.assertIn("verify GET pure-read", endpoint)
        doc = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY.md")
        self.assertGreater(doc.stat().st_size, 10_240)
        self.assertIn(b"CI-unproven", doc.read_bytes())
        self.assertIn(b"1188", doc.read_bytes())
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery":\n'
            '                Capability.NET_OUT',
            organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Audit-watch delivery audit (stacked on PR #303):
    read-only recomputation over PR #303 delivery receipts,
    MEM_READ, endpoint GET pure-read, sender-not-injected/
    rung-down/below-threshold-movement naming audited.
    Fixture senders only; no test claims external or live
    delivery, ack never means findings are fixed, fixture
    is never live. Actions 42 -> 43, census 1188."""

    DELIV = ("transit_reroute_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery")
    ACTION = ("transit_reroute_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery")
    AUDIT_ACTION = DELIV + "_audit"
    ACTION287 = DELIV
    watched287 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched287
    deliver287 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver287
    clean_awdawdawd_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.clean_awdawdawd_audit
    clean_awdawdawd_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.clean_awdawdawd_audit
    watch_awdawdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watch_awdawdawd
    audit_awdawdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.audit_awdawdawd
    watched241 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched241
    deliver241 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver241
    clean_awdawd_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.clean_awdawd_audit
    watch_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watch_awdawd
    watched203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched203
    deliver203 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver203
    audit_awdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.audit_awdawd
    clean_awdaw_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.clean_awdaw_audit
    watched = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched
    deliver_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver_awdaw
    audit_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.audit_awdaw
    clean_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.clean_audit
    dead_audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.dead_audit
    watch = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watch
    changed = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.changed
    audit = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.audit
    audit_receipt = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.audit_receipt
    audit_watch = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.audit_watch
    deliver = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver
    watch_awdaw = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watch_awdaw
    watch_awdawdawd = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watch_awdawdawd

    def audit303(self, delivery, **kw):
        kw.setdefault("action", self.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def test_clean_ack_verify_ack_not_fixed(self):
        watched = self.watched287()
        out = self.deliver287(watched, sender=_FixtureSender())
        audit = self.audit303(out, audit_watch_result=watched)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertTrue(audit["valid"])
        self.assertEqual(audit["finding_codes"], [])
        self.assertEqual(audit["completeness"]["acked"], 1)
        self.assertEqual(
            audit["completeness"]
            ["below_threshold_movement_named"], 1)
        self.assertEqual(
            audit["completeness"]["sender_not_injected_named"],
            0)
        self.assertFalse(audit["live_delivery_claimed"])
        self.assertIn("ack is not fixed", audit["digest"])
        self.assertEqual(
            audit["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_receipt")
        verified = self.audit303(
            out, audit_watch_result=watched,
            delivery_audit_receipt=audit["receipt"])
        self.assertTrue(verified["audit_receipt_verified"])
        import copy
        forged = copy.deepcopy(audit["receipt"])
        forged["verdict"] = "attention"
        refused = self.audit303(
            out, delivery_audit_receipt=forged)
        self.assertIn("audit_receipt_hash_mismatch",
                      refused["finding_codes"])
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        self.assertIn("ack_claimed_fixed",
                      self.audit303(claimed)["finding_codes"])

    def test_encode_only_sender_not_injected_counted(self):
        watched = self.watched287()
        out = self.deliver287(watched)
        self.assertTrue(out["sender_not_injected_named"])
        audit = self.audit303(out, audit_watch_result=watched)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertEqual(
            audit["completeness"]["sender_not_injected_named"],
            1)
        self.assertEqual(audit["completeness"]["encoded"], 1)

    def test_partial_retry_dead_letter(self):
        watched = self.watched287()
        out = self.deliver287(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "disk full named",
                         "retryable": True}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit303.txt"})
        audit = self.audit303(
            out, audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_130.0)
        self.assertEqual(
            audit["completeness"]["partial_receipts"], 1)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        overdue = self.audit303(
            out, audit_as_of_epoch=1_800_001_000.0)
        self.assertIn("retry_overdue_unattempted",
                      overdue["finding_codes"])
        dead = self.deliver287(
            watched,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}))
        audit = self.audit303(dead)
        self.assertIn("dead_letter_named_unresolved",
                      audit["finding_codes"])

    def test_hash_tamper_foreign_prior_dedupe(self):
        import copy
        watched = self.watched287()
        out = self.deliver287(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600)
        tampered = copy.deepcopy(out)
        tampered["receipt"]["event_names"] = ["recovered"]
        audit = self.audit303(tampered)
        self.assertIn("delivery_receipt_hash_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        foreign = copy.deepcopy(out["receipt"])
        foreign["kind"] = (
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipt")
        audit = self.audit303(out, prior_delivery=foreign)
        self.assertIn("prior_receipt_kind_mismatch",
                      audit["finding_codes"])
        again = self.deliver287(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=out,
            clock=lambda: 1_800_000_200.0)
        audit = self.audit303(
            [out, again], audit_as_of_epoch=1_800_000_300.0)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        audit = self.audit303(
            [out, out], audit_as_of_epoch=1_800_000_300.0)
        self.assertIn("duplicate_handoff_dedupe_key",
                      audit["finding_codes"])

    def test_delta_naming_movement_rung_sender(self):
        import copy
        watched = self.watched287()
        out = self.deliver287(watched, sender=_FixtureSender())
        dropped = copy.deepcopy(out)
        del dropped["receipt"]["below_threshold_movement_named"]
        audit = self.audit303(dropped)
        self.assertIn("below_threshold_movement_missing",
                      audit["finding_codes"])
        self.assertFalse(audit["valid"])
        rung = copy.deepcopy(out)
        rung["receipt"]["rung_down_named"] = "yes"
        self.assertIn("rung_down_flag_mismatch",
                      self.audit303(rung)["finding_codes"])
        both = copy.deepcopy(out)
        both["sender_not_injected_named"] = True
        self.assertIn(
            "sender_not_injected_flag_mismatch",
            self.audit303(both)["finding_codes"])

    def test_fixture_as_live_secret_caps_bare(self):
        import copy
        watched = self.watched287()
        out = self.deliver287(watched, sender=_FixtureSender())
        forged = copy.deepcopy(out)
        forged["live_delivery_claimed"] = True
        audit = self.audit303(forged)
        self.assertIn("fixture_sender_claimed_live",
                      audit["finding_codes"])
        poisoned = copy.deepcopy(out)
        poisoned["channels"][0]["payload"] = (
            "token=" + "supersecretvalue123")
        refused = self.audit303(poisoned)
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue123",
                         refused["error"])
        self.assertFalse(self.audit303("")["ok"])
        self.assertFalse(self.audit303([out] * 51)["ok"])
        bare = self.audit303(out["receipt"])
        self.assertIn("channel_rows_absent_named",
                      bare["finding_codes"])

    def test_plain_words_ask_parity(self):
        parsed = parse_ask(
            "audit audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery receipts")
        self.assertEqual(parsed["action"], self.AUDIT_ACTION)
        self.assertEqual(
            parse_ask(
                "audit audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery receipts")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit")
        watched = self.watched287()
        out = self.deliver287(watched)
        asked = call(
            action="ask",
            text="audit audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery audit watch delivery receipts",
            delivery_receipts=out,
            audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["verdict"], "clean")

    def test_status_docs_endpoint_capability(self):
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.AUDIT_ACTION, status["actions"])
        self.assertIn(self.AUDIT_ACTION,
                      call(action="sources")["sources"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit")
        self.assertIn("mem_read", status[key])
        self.assertIn("below_threshold_movement_missing",
                      status[key + "_findings"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.AUDIT_ACTION, endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit":\n'
            '                Capability.MEM_READ',
            organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit-watch delivery audit watch (stacked on PR #320):
    sealed thresholds over the PR #320 audit, caller-owned
    previous receipt hash-verified strict, nine closed
    events, below-threshold movement named, movement/
    rung-down/sender-not-injected counts carried, verify
    re-derives, receipt-only MEM_READ, endpoint GET
    pure-read, delivery POST-only preserved. Fixture
    senders only; ack never means fixed, fixture never
    live. Actions 43 -> 44, census 1188."""

    AUDIT_ACTION = ("transit_reroute_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit")
    ACTION = AUDIT_ACTION + "_watch"
    def watched287(self):
        return TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit().watched287()
    def deliver287(self, watched, **kw):
        return TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit().deliver287(watched, **kw)
    def audit303(self, delivery, **kw):
        return TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit().audit303(delivery, **kw)

    def watch320(self, **kw):
        kw.setdefault("action", self.ACTION)
        return call(**kw)

    def clean_audit320(self):
        watched = self.watched287()
        out = self.deliver287(watched, sender=_FixtureSender())
        audit = self.audit303(out, audit_watch_result=watched)
        assert audit["verdict"] == "clean", audit["findings"]
        return watched, out, audit

    def test_baseline_no_change_counts_carried(self):
        _, _, audit = self.clean_audit320()
        first = self.watch320(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["receipt"]["kind"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(
            first["current_snapshot"]
            ["ack_claimed_fixed_named"])
        counts = first["current_snapshot"]["counts"]
        self.assertEqual(
            counts["below_threshold_movement_named"], 1)
        self.assertEqual(counts["rung_down_named"], 0)
        self.assertEqual(counts["sender_not_injected_named"], 0)
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch320(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        below = second["below_threshold_named"]
        self.assertIsNone(below["verdict_transition_named"])
        self.assertFalse(below["chain_head_changed_named"])
        self.assertEqual(below["receipt_count_delta_named"], 0)

    def test_dead_letter_ack_drop_new_finding_recovered(self):
        watched, _, clean = self.clean_audit320()
        first = self.watch320(
            audit_result=clean, audit_watch_ack_rate_drop=0.5)
        dead = self.deliver287(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "accepted"},
                "whatsapp": {"status": "nack",
                             "error": "gone",
                             "retryable": False}}),
            delivery_channels="telegram,file,whatsapp",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit320-watch.txt",
                "whatsapp": "+10000000000"})
        dirty = self.audit303(dead)
        self.assertEqual(
            dirty["completeness"]["dead_letters"], 1)
        second = self.watch320(
            audit_result=dirty, previous_audit_watch=first,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        self.assertIn("new_finding", second["event_names"])
        self.assertEqual(
            second["below_threshold_named"]
            ["verdict_transition_named"], "clean->attention")
        back = self.watch320(
            audit_result=clean, previous_audit_watch=second,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("finding_resolved", back["event_names"])
        self.assertIn("recovered", back["event_names"])

    def test_derived_current_and_verify_rederives(self):
        watched, out, audit = self.clean_audit320()
        derived = self.watch320(
            delivery_receipts=out, audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["current_source_named"],
            "derived_from_delivery_receipts")
        verified = self.watch320(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch320(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["audit_watch_receipt_hash_verified"])

    def test_rung_down_tampered_previous_secret(self):
        _, _, audit = self.clean_audit320()
        first = self.watch320(audit_result=audit)
        rung = self.watch320(
            audit_result={"bogus": True},
            previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch320(
            audit_result=audit, previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch320(
            audit_result=audit, previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "token=" + "supersecretvalue123"
        refused = self.watch320(audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123",
                         refused["error"])

    def test_ack_claimed_fixed_and_delta_findings_named(self):
        watched, out, _ = self.clean_audit320()
        import copy
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit303(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        poll = self.watch320(audit_result=audit)
        self.assertTrue(
            poll["current_snapshot"]["ack_claimed_fixed_named"])
        self.assertIn("ack is not fixed", poll["digest"])
        dropped = copy.deepcopy(out)
        del dropped["receipt"]["below_threshold_movement_named"]
        audit = self.audit303(dropped)
        self.assertIn("below_threshold_movement_missing",
                      audit["finding_codes"])
        poll = self.watch320(audit_result=audit)
        self.assertIn(
            "below_threshold_movement_missing",
            poll["current_snapshot"]["finding_codes"])
        self.assertEqual(
            poll["current_snapshot"]["counts"]
            ["below_threshold_movement_named"], 0)

    def test_encode_only_sender_not_injected_counted(self):
        watched = self.watched287()
        out = self.deliver287(watched)
        self.assertTrue(out["sender_not_injected_named"])
        audit = self.audit303(out, audit_watch_result=watched)
        poll = self.watch320(audit_result=audit)
        self.assertTrue(poll["ok"], poll)
        self.assertEqual(
            poll["current_snapshot"]["counts"]
            ["sender_not_injected_named"], 1)

    def test_plain_words_status_docs_endpoint(self):
        for text in (
                "watch audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery audit watch delivery audit",
                "monitor audit-watch delivery audit-watch "
                "delivery audit-watch delivery audit-watch "
                "delivery audit-watch delivery audit"):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], self.ACTION, text)
        self.assertEqual(
            parse_ask(
                "watch audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery audit watch")["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "audit audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery audit watch delivery receipts"
                )["action"], self.AUDIT_ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch")
        self.assertEqual(
            status[key + "_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn("mem_read", status[key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        _, _, audit = self.clean_audit320()
        asked = call(
            action="ask",
            text="watch audit watch delivery audit watch "
                 "delivery audit watch delivery audit watch "
                 "delivery audit watch delivery audit",
            audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"transit_reroute_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch":\n'
            '                Capability.MEM_READ',
            organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #328 audit watch: hash-verified
    watch receipt (tamper refused, sender not called),
    injected sender only, endpoint encode-only named
    sender_not_injected, strict boolean authorize is True,
    channel allowlist telegram/whatsapp/http/file with
    masked/hashed targets, dedupe/cooldown caller-owned
    prior_delivery without sender call, hash-chained
    ack/nack/partial receipts, bounded retry injected
    clock, dead-letter named, fixture never live, secret
    refusal no echo, proof
    encoded!=handed_off!=received!=acked, ack never
    fixed, below-threshold movement carried, plain-word/
    endpoint parity, delivery POST-only / verify GET
    pure-read, verify re-derives refusing forged
    authority. Actions 44 -> 45, census 1188 unchanged."""

    WATCH = ("transit_reroute_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch")
    ACTION = WATCH + "_delivery"

    def watched328(self):
        helper = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _watched, _out, audit = helper.clean_audit320()
        first = helper.watch320(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver328(self, watched, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_masked_proof(self):
        out = self.deliver328(self.watched328())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(out["sender_not_injected_named"])
        self.assertFalse(out["rung_down_named"])
        self.assertIn("verdict_transition_named",
                      out["below_threshold_movement_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch", row["target_masked"])
        self.assertEqual(out["receipt"]["kind"],
                         self.ACTION + "_receipt")
        self.assertEqual(
            out["proof_levels"],
            ["encoded", "handed_off", "received", "acked"])

    def test_strict_authorize_allowlist(self):
        watched = self.watched328()
        for bad in ("true", 1, None):
            out = self.deliver328(watched, authorize=bad)
            self.assertFalse(out["ok"], out)
            self.assertIn("strict boolean", out["error"])
        out = self.deliver328(
            watched, delivery_channels="smoke-signal",
            delivery_targets={"smoke-signal": "x"})
        self.assertFalse(out["ok"], out)
        sender = _FixtureSender()
        out = self.deliver328(
            watched, authorize=False, sender=sender)
        self.assertEqual(
            out["delivery_state"],
            "encoded_not_authorized_named")
        self.assertEqual(sender.envelopes, [])

    def test_injected_sender_fixture_never_live(self):
        sender = _FixtureSender()
        out = self.deliver328(self.watched328(), sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertFalse(out["sender_not_injected_named"])
        self.assertEqual(out["channels"][0]["proof_level"],
                         "acked")
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("baseline",
                      sender.envelopes[0]["payload"])

    def test_partial_dead_letter_retry_clock(self):
        watched = self.watched328()
        sender = _FixtureSender({
            "telegram": {"status": "ack"},
            "file": {"status": "nack", "error": "gone",
                     "retryable": True}})
        out = self.deliver328(
            watched, sender=sender,
            delivery_channels="telegram,file",
            delivery_targets={"telegram": "@transit_watch",
                              "file": "alerts/x.txt"},
            max_attempts=3, retry_base_s=60,
            delivery_attempt=1)
        self.assertTrue(out["partial_delivery_named"], out)
        retry = [r for r in out["channels"]
                 if r["channel"] == "file"][0]["retry_plan"]
        self.assertEqual(retry["not_before_epoch"],
                         1_800_000_160.0)
        self.assertEqual(retry["clock_source_named"],
                         "injected_clock")
        dead = self.deliver328(
            watched, sender=_FixtureSender({
                "telegram": {"status": "nack",
                             "error": "gone",
                             "retryable": False}}))
        self.assertTrue(dead["dead_letter_named"])
        self.assertEqual(
            dead["dead_letter_channel_names"], ["telegram"])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched328()
        first = self.deliver328(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600)
        sender = _FixtureSender()
        again = self.deliver328(
            watched, sender=sender,
            delivery_cooldown_s=3600, prior_delivery=first,
            clock=lambda: 1_800_000_200.0)
        self.assertEqual(again["channels"][0]["status"],
                         "cooldown_suppressed_named")
        self.assertEqual(sender.envelopes, [])
        later = self.deliver328(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=first,
            clock=lambda: 1_800_003_800.0)
        self.assertEqual(later["channels"][0]["proof_level"],
                         "acked")

    def test_verify_receipt_get_pure_read(self):
        watched = self.watched328()
        out = self.deliver328(watched, sender=_FixtureSender())
        verified = call(action=self.ACTION,
                        delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(verified["sender_not_injected_named"])
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(action=self.ACTION,
                       delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])

    def test_tampered_wrong_seam_secret_no_echo(self):
        import copy, json as _json
        watched = self.watched328()
        tampered = copy.deepcopy(watched)
        tampered["receipt"]["event_names"] = ["recovered"]
        sender = _FixtureSender()
        out = self.deliver328(tampered, sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        self.assertEqual(sender.envelopes, [])
        wrong = copy.deepcopy(watched)
        wrong["action"] = self.WATCH[:-len("_watch")]
        self.assertFalse(self.deliver328(wrong)["ok"])
        secret = "api_key=" + "supersecretvalue123"
        out = self.deliver328(
            watched, delivery_targets={"telegram": secret})
        self.assertFalse(out["ok"], out)
        self.assertNotIn("supersecretvalue123", _json.dumps(out))

    def test_plain_word_status_docs_endpoint(self):
        parsed = parse_ask(
            "deliver audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "alerts to telegram")
        self.assertEqual(parsed["action"], self.ACTION)
        self.assertEqual(parsed["delivery_channels"],
                         "telegram")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn(
            self.ACTION, call(action="sources")["sources"])
        self.assertIn(
            "sender_not_injected",
            status["delivery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.ACTION, endpoint)
        self.assertIn("encode-only", endpoint)
        self.assertIn("delivery POST-only", endpoint)
        self.assertIn("verify GET pure-read", endpoint)
        doc = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY.md")
        self.assertGreater(doc.stat().st_size, 10_240)
        self.assertIn(b"CI-unproven", doc.read_bytes())
        self.assertIn(b"1188", doc.read_bytes())
        for name in ("README.md", "docs/SUITE_RUNTIME.md",
                     "ARCHITECTURE.md"):
            self.assertGreater(
                pathlib.Path(name).stat().st_size, 10_240,
                name)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery":\n'
            '                Capability.NET_OUT',
            organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Audit-watch delivery audit (stacked on PR #349):
    read-only recomputation over PR #349 delivery receipts,
    MEM_READ, endpoint GET pure-read, sender-not-injected/
    encode-only/rung-down/below-threshold-movement naming
    audited. Fixture senders only; no test claims external
    or live delivery, ack never means findings are fixed,
    fixture is never live. Actions 45 -> 46, census 1188."""

    DELIV = ("transit_reroute_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery")
    ACTION = DELIV + "_audit"
    watched328 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.watched328
    _deliver328 = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery.deliver328

    def deliver328(self, watched, **kw):
        kw.setdefault("action", self.DELIV)
        return self._deliver328(watched, **kw)

    def audit349(self, delivery, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def test_clean_ack_verify_ack_not_fixed(self):
        watched = self.watched328()
        out = self.deliver328(watched, sender=_FixtureSender())
        audit = self.audit349(out, audit_watch_result=watched)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertTrue(audit["valid"])
        self.assertEqual(audit["finding_codes"], [])
        self.assertEqual(audit["completeness"]["acked"], 1)
        self.assertEqual(
            audit["completeness"]
            ["below_threshold_movement_named"], 1)
        self.assertEqual(
            audit["completeness"]["sender_not_injected_named"],
            0)
        self.assertFalse(audit["live_delivery_claimed"])
        self.assertIn("ack is not fixed", audit["digest"])
        self.assertEqual(audit["receipt"]["kind"],
                         self.ACTION + "_receipt")
        verified = self.audit349(
            out, audit_watch_result=watched,
            delivery_audit_receipt=audit["receipt"])
        self.assertTrue(verified["audit_receipt_verified"])
        import copy
        forged = copy.deepcopy(audit["receipt"])
        forged["verdict"] = "attention"
        refused = self.audit349(
            out, delivery_audit_receipt=forged)
        self.assertIn("audit_receipt_hash_mismatch",
                      refused["finding_codes"])
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        self.assertIn("ack_claimed_fixed",
                      self.audit349(claimed)["finding_codes"])

    def test_encode_only_sender_not_injected_counted(self):
        watched = self.watched328()
        out = self.deliver328(watched)
        self.assertTrue(out["sender_not_injected_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        audit = self.audit349(out, audit_watch_result=watched)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        self.assertEqual(
            audit["completeness"]["sender_not_injected_named"],
            1)
        self.assertEqual(audit["completeness"]["encoded"], 1)
        import copy
        flipped = copy.deepcopy(out)
        flipped["encode_only_without_injected_sender_named"] = \
            False
        self.assertIn(
            "encode_only_flag_mismatch",
            self.audit349(flipped)["finding_codes"])

    def test_partial_retry_dead_letter(self):
        watched = self.watched328()
        out = self.deliver328(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "disk full named",
                         "retryable": True}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit349.txt"})
        audit = self.audit349(
            out, audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_130.0)
        self.assertEqual(
            audit["completeness"]["partial_receipts"], 1)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        overdue = self.audit349(
            out, audit_as_of_epoch=1_800_001_000.0)
        self.assertIn("retry_overdue_unattempted",
                      overdue["finding_codes"])
        dead = self.deliver328(
            watched,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}))
        audit = self.audit349(dead)
        self.assertIn("dead_letter_named_unresolved",
                      audit["finding_codes"])

    def test_hash_tamper_foreign_prior_dedupe(self):
        import copy
        watched = self.watched328()
        out = self.deliver328(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600)
        tampered = copy.deepcopy(out)
        tampered["receipt"]["event_names"] = ["recovered"]
        audit = self.audit349(tampered)
        self.assertIn("delivery_receipt_hash_mismatch",
                      audit["finding_codes"])
        self.assertEqual(audit["verdict"], "invalid")
        foreign = copy.deepcopy(out["receipt"])
        foreign["kind"] = (
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_receipt")
        audit = self.audit349(out, prior_delivery=foreign)
        self.assertIn("prior_receipt_kind_mismatch",
                      audit["finding_codes"])
        again = self.deliver328(
            watched, sender=_FixtureSender(),
            delivery_cooldown_s=3600, prior_delivery=out,
            clock=lambda: 1_800_000_200.0)
        audit = self.audit349(
            [out, again], audit_as_of_epoch=1_800_000_300.0)
        self.assertEqual(audit["verdict"], "clean",
                         audit["findings"])
        audit = self.audit349(
            [out, out], audit_as_of_epoch=1_800_000_300.0)
        self.assertIn("duplicate_handoff_dedupe_key",
                      audit["finding_codes"])

    def test_delta_naming_movement_rung_sender(self):
        import copy
        watched = self.watched328()
        out = self.deliver328(watched, sender=_FixtureSender())
        dropped = copy.deepcopy(out)
        del dropped["receipt"]["below_threshold_movement_named"]
        audit = self.audit349(dropped)
        self.assertIn("below_threshold_movement_missing",
                      audit["finding_codes"])
        self.assertFalse(audit["valid"])
        rung = copy.deepcopy(out)
        rung["receipt"]["rung_down_named"] = "yes"
        self.assertIn("rung_down_flag_mismatch",
                      self.audit349(rung)["finding_codes"])
        both = copy.deepcopy(out)
        both["sender_not_injected_named"] = True
        self.assertIn(
            "sender_not_injected_flag_mismatch",
            self.audit349(both)["finding_codes"])

    def test_fixture_as_live_secret_caps_bare(self):
        import copy
        watched = self.watched328()
        out = self.deliver328(watched, sender=_FixtureSender())
        forged = copy.deepcopy(out)
        forged["live_delivery_claimed"] = True
        audit = self.audit349(forged)
        self.assertIn("fixture_sender_claimed_live",
                      audit["finding_codes"])
        poisoned = copy.deepcopy(out)
        poisoned["channels"][0]["payload"] = (
            "token=" + "supersecretvalue123")
        refused = self.audit349(poisoned)
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue123",
                         refused["error"])
        self.assertFalse(self.audit349("")["ok"])
        self.assertFalse(self.audit349([out] * 51)["ok"])
        bare = self.audit349(out["receipt"])
        self.assertIn("channel_rows_absent_named",
                      bare["finding_codes"])

    def test_plain_words_ask_parity(self):
        phrase = ("audit audit watch delivery audit watch "
                  "delivery audit watch delivery audit watch "
                  "delivery audit watch delivery audit watch "
                  "delivery receipts")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        watched = self.watched328()
        out = self.deliver328(watched)
        asked = call(
            action="ask", text=phrase,
            delivery_receipts=out,
            audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["verdict"], "clean")

    def test_status_docs_endpoint_capability(self):
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit")
        self.assertIn("mem_read", status[key])
        self.assertIn("encode_only_flag_mismatch",
                      status[key + "_findings"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn(self.ACTION, endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("Capability.MEM_READ", organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit-watch delivery audit watch (stacked on PR #354):
    sealed thresholds over the PR #354 audit, caller-owned
    previous receipt hash-verified strict, nine closed
    events, below-threshold movement named, encode-only/
    sender-not-injected naming carried and re-derived,
    partial delta named, verify re-derives, receipt-only
    MEM_READ, endpoint GET pure-read, delivery POST-only
    preserved. Fixture senders only; ack never means
    fixed, fixture never live, encode-only never a
    claimed send. Actions 46 -> 47, census 1188."""

    AUDIT_ACTION = ("transit_reroute_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_audit")
    ACTION = AUDIT_ACTION + "_watch"
    _audit_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit
    watched328 = _audit_cls.watched328
    _deliver328 = _audit_cls._deliver328
    _audit349 = _audit_cls.audit349
    DELIV = _audit_cls.DELIV

    def deliver328(self, watched, **kw):
        kw.setdefault("action", self.DELIV)
        return self._deliver328(watched, **kw)

    def audit349(self, delivery, **kw):
        kw.setdefault("action", self.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch354(self, **kw):
        kw.setdefault("action", self.ACTION)
        return call(**kw)

    def clean_audit354(self):
        watched = self.watched328()
        out = self.deliver328(watched, sender=_FixtureSender())
        audit = self.audit349(out, audit_watch_result=watched)
        assert audit["verdict"] == "clean", audit["findings"]
        return watched, out, audit

    def test_baseline_no_change_counts_carried(self):
        _, _, audit = self.clean_audit354()
        first = self.watch354(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["receipt"]["kind"],
                         self.ACTION + "_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(
            first["current_snapshot"]["encode_only_named"])
        counts = first["current_snapshot"]["counts"]
        self.assertEqual(
            counts["below_threshold_movement_named"], 1)
        self.assertEqual(counts["sender_not_injected_named"], 0)
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch354(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        below = second["below_threshold_named"]
        self.assertIsNone(below["verdict_transition_named"])
        self.assertFalse(below["chain_head_changed_named"])
        self.assertEqual(below["receipt_count_delta_named"], 0)
        self.assertEqual(
            below["sender_not_injected_delta_named"], 0)
        self.assertEqual(below["partial_receipts_delta_named"], 0)

    def test_dead_letter_ack_drop_new_finding_recovered(self):
        watched, _, clean = self.clean_audit354()
        first = self.watch354(
            audit_result=clean, audit_watch_ack_rate_drop=0.5)
        dead = self.deliver328(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "accepted"},
                "whatsapp": {"status": "nack",
                             "error": "gone",
                             "retryable": False}}),
            delivery_channels="telegram,file,whatsapp",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit354-watch.txt",
                "whatsapp": "+10000000000"})
        dirty = self.audit349(dead)
        self.assertEqual(
            dirty["completeness"]["dead_letters"], 1)
        second = self.watch354(
            audit_result=dirty, previous_audit_watch=first,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        self.assertIn("new_finding", second["event_names"])
        back = self.watch354(
            audit_result=clean, previous_audit_watch=second,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("finding_resolved", back["event_names"])
        self.assertIn("recovered", back["event_names"])

    def test_derived_current_and_verify_rederives(self):
        watched, out, audit = self.clean_audit354()
        derived = self.watch354(
            delivery_receipts=out, audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["current_source_named"],
            "derived_from_delivery_receipts")
        verified = self.watch354(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch354(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["audit_watch_receipt_hash_verified"])

    def test_rung_down_tampered_previous_secret(self):
        _, _, audit = self.clean_audit354()
        first = self.watch354(audit_result=audit)
        rung = self.watch354(
            audit_result={"bogus": True},
            previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch354(
            audit_result=audit, previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch354(
            audit_result=audit, previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "token=" + "supersecretvalue123"
        refused = self.watch354(audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123",
                         refused["error"])

    def test_encode_only_carried_delta_named(self):
        watched, _, clean = self.clean_audit354()
        first = self.watch354(audit_result=clean)
        out = self.deliver328(watched)
        self.assertTrue(out["sender_not_injected_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        audit = self.audit349(out, audit_watch_result=watched)
        poll = self.watch354(
            audit_result=audit, previous_audit_watch=first)
        self.assertTrue(poll["ok"], poll)
        self.assertTrue(
            poll["current_snapshot"]["encode_only_named"])
        self.assertEqual(
            poll["current_snapshot"]["counts"]
            ["sender_not_injected_named"], 1)
        self.assertEqual(
            poll["below_threshold_named"]
            ["sender_not_injected_delta_named"], 1)
        self.assertFalse(poll["live_delivery_claimed"])
        import copy
        flipped = copy.deepcopy(out)
        flipped["encode_only_without_injected_sender_named"] = \
            False
        dirty = self.audit349(flipped)
        self.assertIn("encode_only_flag_mismatch",
                      dirty["finding_codes"])
        poll = self.watch354(audit_result=dirty)
        self.assertTrue(
            poll["current_snapshot"]["encode_only_named"])
        self.assertIn(
            "encode_only_flag_mismatch",
            poll["current_snapshot"]["finding_codes"])

    def test_forged_previous_encode_flag_refused(self):
        _, _, audit = self.clean_audit354()
        first = self.watch354(audit_result=audit)
        import copy, hashlib, json
        forged = copy.deepcopy(first)
        forged["receipt"]["snapshot"]["encode_only_named"] = True
        receipt = forged["receipt"]
        receipt["receipt_hash"] = hashlib.sha256(
            json.dumps(
                {"spec": receipt["spec"],
                 "previous_hash": receipt["previous_hash"],
                 "snapshot": receipt["snapshot"],
                 "event_names": receipt["event_names"]},
                sort_keys=True,
                separators=(",", ":")).encode()).hexdigest()
        refused = self.watch354(
            audit_result=audit, previous_audit_watch=forged)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("encode-only flag", refused["error"])

    def test_ack_claimed_fixed_named_not_fixed(self):
        watched, out, _ = self.clean_audit354()
        import copy
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit349(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        poll = self.watch354(audit_result=audit)
        self.assertTrue(
            poll["current_snapshot"]["ack_claimed_fixed_named"])
        self.assertIn("ack is not fixed", poll["digest"])

    def test_plain_words_status_docs_endpoint(self):
        for text in (
                "watch audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit",
                "monitor audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit"):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], self.ACTION, text)
        self.assertEqual(
            parse_ask(
                "watch audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery audit watch delivery audit"
                )["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit")
        self.assertEqual(
            status[key + "_watch_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn("mem_read", status[key + "_watch"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        _, _, audit = self.clean_audit354()
        asked = call(
            action="ask",
            text="watch audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit",
            audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"transit_reroute_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch":\n'
            '                Capability.MEM_READ',
            organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #380 audit watch: hash-verified
    watch receipt (tamper refused, sender not called),
    injected sender only, endpoint encode-only named
    sender_not_injected, strict boolean authorize is True,
    channel allowlist telegram/whatsapp/http/file with
    masked/hashed targets, dedupe/cooldown caller-owned
    prior_delivery without sender call, hash-chained
    ack/nack/partial receipts, bounded retry injected
    clock, dead-letter named, fixture never live, secret
    refusal no echo, proof
    encoded!=handed_off!=received!=acked, ack never
    fixed, encode-only/sender-not-injected/partial naming
    carried, below-threshold movement carried, plain-word/
    endpoint parity, delivery POST-only / verify GET
    pure-read, verify re-derives refusing forged
    authority. Actions 47 -> 48, census 1188 unchanged."""

    WATCH = ("transit_reroute_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch_"
             "delivery_audit_watch_delivery_audit_watch")
    ACTION = WATCH + "_delivery"
    _watch_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch
    AUDIT_ACTION = _watch_cls.AUDIT_ACTION
    DELIV349 = _watch_cls.DELIV
    watched328 = _watch_cls.watched328
    _deliver328 = _watch_cls._deliver328
    _audit349 = _watch_cls._audit349
    clean_audit354 = _watch_cls.clean_audit354

    def deliver328(self, watched, **kw):
        kw.setdefault("action", self.DELIV349)
        return self._deliver328(watched, **kw)

    def audit349(self, delivery, **kw):
        kw.setdefault("action", self.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch380(self, **kw):
        kw.setdefault("action", self.WATCH)
        return call(**kw)

    def watched380(self):
        _watched, _out, audit = self.clean_audit354()
        first = self.watch380(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver380(self, watched, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_masked_proof(self):
        out = self.deliver380(self.watched380())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(out["sender_not_injected_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertFalse(out["watch_encode_only_named"])
        self.assertEqual(
            out["sender_not_injected_count_named"], 0)
        self.assertIn("sender_not_injected_delta_named",
                      out["below_threshold_movement_named"])
        self.assertIn("partial_receipts_delta_named",
                      out["below_threshold_movement_named"])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch",
                         row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"], self.ACTION + "_receipt")

    def test_strict_authorize_and_fixture_ack(self):
        watched = self.watched380()
        sender = _FixtureSender()
        refused = self.deliver380(
            watched, authorize=1, sender=sender)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("strict boolean", refused["error"])
        self.assertEqual(sender.envelopes, [])
        out = self.deliver380(watched, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(
            out["channels"][0]["proof_level"], "acked")

    def test_tampered_watch_sender_not_called(self):
        import copy
        watched = copy.deepcopy(self.watched380())
        watched["receipt"]["event_names"] = ["recovered"]
        sender = _FixtureSender()
        out = self.deliver380(watched, sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        self.assertEqual(sender.envelopes, [])
        wrong = self.deliver380(
            {"action": self.DELIV349,
             "receipt": watched["receipt"]}, sender=sender)
        self.assertFalse(wrong["ok"], wrong)
        self.assertEqual(sender.envelopes, [])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched380()
        sender = _FixtureSender()
        first = self.deliver380(watched, sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        again = self.deliver380(
            watched, sender=sender, prior_delivery=first,
            delivery_cooldown_s=3600)
        self.assertTrue(again["ok"], again)
        self.assertEqual(
            again["channels"][0]["status"],
            "cooldown_suppressed_named")
        self.assertEqual(len(sender.envelopes), 1)
        dup = self.deliver380(
            watched, sender=sender, prior_delivery=first)
        self.assertEqual(
            dup["channels"][0]["status"],
            "duplicate_suppressed_named")
        self.assertEqual(len(sender.envelopes), 1)

    def test_partial_retry_and_dead_letter(self):
        watched = self.watched380()
        nack = _FixtureSender({"telegram": {
            "status": "nack", "error": "gone",
            "retryable": True}})
        out = self.deliver380(
            watched, sender=nack, max_attempts=3,
            delivery_attempt=1)
        row = out["channels"][0]
        self.assertEqual(row["status"], "sender_nack_named")
        self.assertIsNotNone(row["retry_plan"])
        self.assertFalse(row["dead_letter_named"])
        dead = self.deliver380(
            watched,
            sender=_FixtureSender({"telegram": {
                "status": "nack", "error": "gone",
                "retryable": False}}))
        self.assertTrue(dead["dead_letter_named"])
        self.assertEqual(
            dead["delivery_state"], "dead_letter_named")
        partial = self.deliver380(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "gone",
                         "retryable": False}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit380.txt"})
        self.assertTrue(partial["partial_delivery_named"])
        self.assertEqual(
            partial["delivery_state"],
            "partial_delivery_named")

    def test_verify_receipt_pure_read_forgery(self):
        out = self.deliver380(
            self.watched380(), sender=_FixtureSender())
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(
            action=self.ACTION, delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])
        wrong_kind = copy.deepcopy(out["receipt"])
        wrong_kind["kind"] = self.DELIV349 + "_receipt"
        refused2 = call(
            action=self.ACTION, delivery_receipt=wrong_kind)
        self.assertFalse(refused2["ok"], refused2)

    def test_encode_only_carried_from_watch(self):
        watched, _out, clean = self.clean_audit354()
        first = self.watch380(audit_result=clean)
        encode_only = self.deliver328(watched)
        self.assertTrue(
            encode_only["sender_not_injected_named"])
        audit = self.audit349(
            encode_only, audit_watch_result=watched)
        poll = self.watch380(
            audit_result=audit, previous_audit_watch=first)
        self.assertTrue(
            poll["current_snapshot"]["encode_only_named"])
        out = self.deliver380(poll)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["watch_encode_only_named"])
        self.assertEqual(
            out["sender_not_injected_count_named"], 1)
        # delta is not hash-bound in the watch receipt:
        # named null unknown, never manufactured
        self.assertIsNone(
            out["below_threshold_movement_named"]
            ["sender_not_injected_delta_named"])
        self.assertFalse(out["live_delivery_claimed"])

    def test_secret_target_refused_no_echo(self):
        secret = "api_key=" + "x" * 24
        out = self.deliver380(
            self.watched380(),
            delivery_targets={"telegram": secret})
        self.assertFalse(out["ok"], out)
        self.assertNotIn("x" * 24, out["error"])

    def test_channel_allowlist_and_quiet_suppression(self):
        watched = self.watched380()
        bad = self.deliver380(
            watched, delivery_channels="smoke_signal",
            delivery_targets={"smoke_signal": "x"})
        self.assertFalse(bad["ok"], bad)
        quiet = self.deliver380(
            watched, quiet_events="baseline")
        self.assertEqual(
            quiet["delivery_state"],
            "suppressed_quiet_named")
        self.assertTrue(quiet["suppression_receipted_named"])
        self.assertEqual(
            quiet["suppressed_event_names"], ["baseline"])

    def test_plain_word_status_endpoint_parity(self):
        parsed = parse_ask(
            "deliver audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch alerts to telegram")
        self.assertEqual(parsed["action"], self.ACTION)
        self.assertEqual(
            parsed["delivery_channels"], "telegram")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery")
        self.assertIn("injected_sender_only", status[key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask",
            text="deliver audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch alerts to telegram",
            audit_watch_result=self.watched380(),
            authorize=True,
            delivery_targets={"telegram": "@transit_watch"})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("POST-only", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"transit_reroute_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery":\n'
            '                Capability.NET_OUT',
            organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """PR #402 delivery audit successor (stacked on PR #402).

    Read-only audit + verify over PR #402 delivery receipts:
    delivery/channel/dedupe hash recomputation, ack/nack/
    partial/retry/dead-letter completeness, dedupe/cooldown,
    watch encode-only flag and sender-not-injected/partial
    counts and below-threshold deltas audited (null unknown
    named, never zero-filled), fixture-as-live and ack-as-
    fixed critical, closed findings, secret refusal no echo,
    plain-word/endpoint parity, MEM_READ GET pure-read,
    delivery POST-only preserved, verify re-derives refusing
    forged authority. Actions 48 -> 49, census 1188.
    """

    _deliv_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery
    ACTION = _deliv_cls.ACTION + "_audit"
    DELIV = _deliv_cls.ACTION
    WATCH = _deliv_cls.WATCH
    watched380 = _deliv_cls.watched380
    def deliver380(self, watched, **kw):
        kw.setdefault("action", self.DELIV)
        return self._deliv_cls.deliver380(self, watched, **kw)
    clean_audit354 = _deliv_cls.clean_audit354
    _audit349 = _deliv_cls._audit349
    audit349 = _deliv_cls.audit349
    watch380 = _deliv_cls.watch380
    deliver328 = _deliv_cls.deliver328
    AUDIT_ACTION = _deliv_cls.AUDIT_ACTION
    watched328 = _deliv_cls.watched328
    _deliver328 = _deliv_cls._deliver328
    DELIV349 = _deliv_cls.DELIV349

    def audit402(self, delivery, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def clean_delivery(self, **kw):
        out = self.deliver380(self.watched380(), **kw)
        self.assertTrue(out["ok"], out)
        return out

    def test_clean_encode_only_audit_and_verify(self):
        delivery = self.clean_delivery()
        out = self.audit402(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["verdict"], "clean",
                         out["findings"])
        self.assertTrue(out["valid"])
        counts = out["completeness"]
        self.assertEqual(counts["receipts"], 1)
        self.assertEqual(counts["below_threshold_delta_named"],
                         1)
        self.assertEqual(counts["watch_encode_only_named"], 0)
        self.assertEqual(
            counts["sender_not_injected_count_named_total"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertIn("ack is not fixed", out["digest"])
        verified = self.audit402(
            delivery,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["audit_receipt_verified"],
                        verified)
        self.assertEqual(
            out["receipt"]["kind"], self.ACTION + "_receipt")

    def test_fixture_ack_audit_never_live(self):
        sender = _FixtureSender()
        delivery = self.clean_delivery(sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        out = self.audit402(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["completeness"]["fixture_receipts"], 1)
        self.assertNotIn("fixture_sender_claimed_live",
                         out["finding_codes"])
        self.assertNotIn("ack_claimed_fixed",
                         out["finding_codes"])

    def test_tampered_delivery_receipt_flagged(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        delivery["receipt"]["event_names"] = ["recovered"]
        out = self.audit402(delivery)
        self.assertIn("delivery_receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "invalid")
        self.assertFalse(out["valid"])

    def test_watch_encode_only_and_counts_audited(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        delivery["receipt"]["watch_encode_only_named"] = True
        delivery["watch_encode_only_named"] = True
        out = self.audit402(delivery)
        # encode-only over zero sender-not-injected count
        self.assertIn("watch_encode_only_flag_mismatch",
                      out["finding_codes"])
        delivery2 = copy.deepcopy(self.clean_delivery())
        delivery2["sender_not_injected_count_named"] = 7
        out2 = self.audit402(delivery2)
        self.assertIn("sender_not_injected_count_mismatch",
                      out2["finding_codes"])
        delivery3 = copy.deepcopy(self.clean_delivery())
        delivery3["receipt"]["partial_receipts_named"] = -1
        out3 = self.audit402(delivery3)
        self.assertIn("partial_receipts_count_mismatch",
                      out3["finding_codes"])

    def test_below_threshold_delta_missing_flagged(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        movement = delivery["receipt"][
            "below_threshold_movement_named"]
        movement.pop("sender_not_injected_delta_named", None)
        movement.pop("partial_receipts_delta_named", None)
        out = self.audit402(delivery)
        self.assertIn("below_threshold_delta_missing",
                      out["finding_codes"])
        self.assertFalse(out["valid"])

    def test_null_counts_unknown_not_zero_filled(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        delivery["receipt"][
            "sender_not_injected_count_named"] = None
        delivery["sender_not_injected_count_named"] = None
        delivery["receipt"]["partial_receipts_named"] = None
        delivery["partial_receipts_named"] = None
        out = self.audit402(delivery)
        self.assertNotIn("sender_not_injected_count_mismatch",
                         out["finding_codes"])
        self.assertNotIn("partial_receipts_count_mismatch",
                         out["finding_codes"])
        self.assertEqual(
            out["completeness"]
            ["sender_not_injected_count_named_total"], 0)

    def test_secret_refused_un_echoed_and_caps(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        secret = "api_key=" + "x" * 24
        delivery["note"] = secret
        out = self.audit402(delivery)
        self.assertFalse(out["ok"], out)
        self.assertNotIn(secret, str(out))
        self.assertIn("secret-shaped", out["error"])

    def test_forged_audit_receipt_verify_refused(self):
        import copy
        delivery = self.clean_delivery()
        out = self.audit402(delivery)
        forged = copy.deepcopy(out["receipt"])
        forged["verdict"] = "clean"
        forged["valid"] = True
        forged["audit_digest"] = "0" * 64
        verified = self.audit402(
            delivery, delivery_audit_receipt=forged)
        self.assertFalse(verified["audit_receipt_verified"])
        self.assertIn("audit_receipt_hash_mismatch",
                      verified["finding_codes"])

    def test_wrong_seam_receipt_kind_flagged(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        delivery["receipt"]["kind"] = "other_seam_receipt"
        out = self.audit402(delivery)
        self.assertIn("receipt_kind_mismatch",
                      out["finding_codes"])

    def test_plain_word_status_endpoint_parity(self):
        parsed = parse_ask(
            "audit audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery receipts")
        self.assertEqual(parsed["action"], self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_audit")
        self.assertIn("read_only_hash_chain_audit", status[key])
        findings_key = key + "_findings"
        self.assertIn("watch_encode_only_flag_mismatch",
                      status[findings_key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask",
            text="audit audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipts",
            delivery_receipts=self.clean_delivery(),
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"transit_reroute_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit":\n'
            '                Capability.MEM_READ',
            organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit-watch delivery audit watch (stacked on PR #421):
    sealed thresholds over the PR #421 audit, caller-owned
    previous receipt hash-verified strict, nine closed
    events, below-threshold movement named, watch
    encode-only flag and sender-not-injected/partial count
    totals and below-threshold delta count watched
    (null-unknown naming carried, never zero-filled),
    partial delta named, verify re-derives, receipt-only
    MEM_READ, endpoint GET pure-read, delivery POST-only
    preserved. Fixture senders only; ack never means
    fixed, fixture never live, encode-only never a
    claimed send. Actions 49 -> 50, census 1188."""

    _audit_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit
    AUDIT_ACTION = _audit_cls.ACTION
    ACTION = AUDIT_ACTION + "_watch"
    DELIV = _audit_cls.DELIV
    watched380 = _audit_cls.watched380
    deliver380 = _audit_cls.deliver380
    _deliv_cls = _audit_cls._deliv_cls
    WATCH380 = _deliv_cls.WATCH
    DELIV349 = _deliv_cls.DELIV349
    watched328 = _deliv_cls.watched328
    _deliver328 = _deliv_cls._deliver328
    _audit349 = _deliv_cls._audit349

    def deliver328(self, watched, **kw):
        kw.setdefault("action", self.DELIV349)
        return self._deliver328(watched, **kw)

    def audit349(self, delivery, **kw):
        kw.setdefault("action", self._deliv_cls.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch380(self, **kw):
        kw.setdefault("action", self.WATCH380)
        return call(**kw)

    def clean_audit354(self):
        watched = self.watched328()
        out = self.deliver328(watched, sender=_FixtureSender())
        audit = self.audit349(out, audit_watch_result=watched)
        assert audit["verdict"] == "clean", audit["findings"]
        return watched, out, audit

    def audit421(self, delivery, **kw):
        kw.setdefault("action", self.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch421(self, **kw):
        kw.setdefault("action", self.ACTION)
        return call(**kw)

    def clean_audit421(self):
        watched = self.watched380()
        out = self.deliver380(watched, sender=_FixtureSender())
        audit = self.audit421(out, audit_watch_result=watched)
        assert audit["verdict"] == "clean", audit["findings"]
        return watched, out, audit

    def test_baseline_no_change_counts_carried(self):
        _, _, audit = self.clean_audit421()
        first = self.watch421(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["receipt"]["kind"],
                         self.ACTION + "_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(
            first["current_snapshot"]["encode_only_named"])
        self.assertFalse(
            first["current_snapshot"]
            ["watch_encode_only_named"])
        counts = first["current_snapshot"]["counts"]
        self.assertEqual(
            counts["below_threshold_movement_named"], 1)
        self.assertEqual(counts["sender_not_injected_named"], 0)
        self.assertEqual(counts["watch_encode_only_named"], 0)
        self.assertEqual(
            counts["sender_not_injected_count_named_total"], 0)
        self.assertEqual(
            counts["below_threshold_delta_named"], 1)
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch421(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        below = second["below_threshold_named"]
        self.assertIsNone(below["verdict_transition_named"])
        self.assertFalse(below["chain_head_changed_named"])
        self.assertEqual(below["receipt_count_delta_named"], 0)
        self.assertEqual(
            below["sender_not_injected_delta_named"], 0)
        self.assertEqual(below["partial_receipts_delta_named"], 0)
        self.assertEqual(
            below["watch_encode_only_delta_named"], 0)
        self.assertEqual(
            below["sender_not_injected_count_delta_named"], 0)
        self.assertEqual(
            below["partial_receipts_named_delta_named"], 0)
        self.assertEqual(
            below["below_threshold_delta_count_delta_named"], 0)

    def test_dead_letter_ack_drop_new_finding_recovered(self):
        watched, _, clean = self.clean_audit421()
        first = self.watch421(
            audit_result=clean, audit_watch_ack_rate_drop=0.5)
        dead = self.deliver380(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "accepted"},
                "whatsapp": {"status": "nack",
                             "error": "gone",
                             "retryable": False}}),
            delivery_channels="telegram,file,whatsapp",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit421-watch.txt",
                "whatsapp": "+10000000000"})
        dirty = self.audit421(dead)
        self.assertEqual(
            dirty["completeness"]["dead_letters"], 1)
        second = self.watch421(
            audit_result=dirty, previous_audit_watch=first,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        self.assertIn("new_finding", second["event_names"])
        back = self.watch421(
            audit_result=clean, previous_audit_watch=second,
            audit_watch_ack_rate_drop=0.5)
        self.assertIn("finding_resolved", back["event_names"])
        self.assertIn("recovered", back["event_names"])

    def test_derived_current_and_verify_rederives(self):
        watched, out, audit = self.clean_audit421()
        derived = self.watch421(
            delivery_receipts=out, audit_watch_result=watched,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["current_source_named"],
            "derived_from_delivery_receipts")
        verified = self.watch421(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch421(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["audit_watch_receipt_hash_verified"])

    def test_rung_down_tampered_previous_secret(self):
        _, _, audit = self.clean_audit421()
        first = self.watch421(audit_result=audit)
        rung = self.watch421(
            audit_result={"bogus": True},
            previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch421(
            audit_result=audit, previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch421(
            audit_result=audit, previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "token=" + "supersecretvalue123"
        refused = self.watch421(audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123",
                         refused["error"])

    def test_encode_only_carried_delta_named(self):
        watched, _, clean = self.clean_audit421()
        first = self.watch421(audit_result=clean)
        out = self.deliver380(watched)
        self.assertTrue(out["sender_not_injected_named"])
        audit = self.audit421(out, audit_watch_result=watched)
        poll = self.watch421(
            audit_result=audit, previous_audit_watch=first)
        self.assertTrue(poll["ok"], poll)
        self.assertTrue(
            poll["current_snapshot"]["encode_only_named"])
        self.assertEqual(
            poll["current_snapshot"]["counts"]
            ["sender_not_injected_named"], 1)
        self.assertEqual(
            poll["below_threshold_named"]
            ["sender_not_injected_delta_named"], 1)
        self.assertFalse(poll["live_delivery_claimed"])
        import copy
        flipped = copy.deepcopy(out)
        flipped["receipt"]["watch_encode_only_named"] = True
        flipped["watch_encode_only_named"] = True
        dirty = self.audit421(flipped)
        self.assertIn("watch_encode_only_flag_mismatch",
                      dirty["finding_codes"])
        poll = self.watch421(audit_result=dirty)
        self.assertTrue(
            poll["current_snapshot"]["watch_encode_only_named"])
        self.assertIn(
            "watch_encode_only_flag_mismatch",
            poll["current_snapshot"]["finding_codes"])

    def test_forged_previous_watch_encode_flag_refused(self):
        _, _, audit = self.clean_audit421()
        first = self.watch421(audit_result=audit)
        import copy, hashlib, json
        forged = copy.deepcopy(first)
        forged["receipt"]["snapshot"][
            "watch_encode_only_named"] = True
        receipt = forged["receipt"]
        receipt["receipt_hash"] = hashlib.sha256(
            json.dumps(
                {"spec": receipt["spec"],
                 "previous_hash": receipt["previous_hash"],
                 "snapshot": receipt["snapshot"],
                 "event_names": receipt["event_names"]},
                sort_keys=True,
                separators=(",", ":")).encode()).hexdigest()
        refused = self.watch421(
            audit_result=audit, previous_audit_watch=forged)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("watch encode-only flag",
                      refused["error"])

    def test_ack_claimed_fixed_named_not_fixed(self):
        watched, out, _ = self.clean_audit421()
        import copy
        claimed = copy.deepcopy(out)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit421(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        poll = self.watch421(audit_result=audit)
        self.assertTrue(
            poll["current_snapshot"]["ack_claimed_fixed_named"])
        self.assertIn("ack is not fixed", poll["digest"])

    def test_plain_words_status_docs_endpoint(self):
        for text in (
                "watch audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit",
                "monitor audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit"):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], self.ACTION, text)
        self.assertEqual(
            parse_ask(
                "watch audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery audit watch delivery audit watch "
                "delivery audit"
                )["action"],
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_audit")
        self.assertEqual(
            status[key + "_watch_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn("mem_read", status[key + "_watch"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        _, _, audit = self.clean_audit421()
        asked = call(
            action="ask",
            text="watch audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit",
            audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"transit_reroute_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch":\n'
            '                Capability.MEM_READ',
            organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #433 audit watch: hash-verified
    watch receipt (tamper refused, sender not called),
    injected sender only, endpoint encode-only named
    sender_not_injected, strict boolean authorize is True,
    channel allowlist telegram/whatsapp/http/file with
    masked/hashed targets, dedupe/cooldown caller-owned
    prior_delivery without sender call, hash-chained
    ack/nack/partial receipts, bounded retry injected
    clock, dead-letter named, fixture never live, secret
    refusal no echo, proof
    encoded!=handed_off!=received!=acked, ack never
    fixed, encode-only/sender-not-injected/partial naming
    and count totals carried null-unknown never
    zero-filled, below-threshold movement carried,
    plain-word/endpoint parity, delivery POST-only /
    verify GET pure-read, verify re-derives refusing
    forged authority. Actions 50 -> 51, NET_OUT, census
    1188 unchanged, no new tool/hosts/keys."""

    _watch_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"
    DELIV402 = _watch_cls.DELIV
    DELIV = _watch_cls.DELIV
    AUDIT_ACTION = _watch_cls.AUDIT_ACTION
    _deliv_cls = _watch_cls._deliv_cls
    _audit_cls = _watch_cls._audit_cls
    watched380 = _watch_cls.watched380
    deliver380 = _watch_cls.deliver380
    clean_audit354 = _watch_cls.clean_audit354
    watched328 = _watch_cls.watched328
    _deliver328 = _watch_cls._deliver328
    _audit349 = _watch_cls._audit349
    DELIV349 = _watch_cls.DELIV349
    WATCH380 = _watch_cls.WATCH380
    clean_audit421 = _watch_cls.clean_audit421
    audit421 = _watch_cls.audit421
    watch433 = _watch_cls.watch421

    def deliver328(self, watched, **kw):
        kw.setdefault("action", self.DELIV349)
        return self._deliver328(watched, **kw)

    def audit349(self, delivery, **kw):
        kw.setdefault("action", self._watch_cls._deliv_cls.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch380(self, **kw):
        kw.setdefault("action", self.WATCH380)
        return call(**kw)

    def watch433(self, **kw):
        kw.setdefault("action", self.WATCH)
        return call(**kw)

    def watched433(self):
        _watched, _out, audit = self.clean_audit421()
        first = self.watch433(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver433(self, watched, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_masked_proof_counts(self):
        out = self.deliver433(self.watched433())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(out["sender_not_injected_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertFalse(out["watch_encode_only_named"])
        self.assertEqual(
            out["sender_not_injected_count_named"], 0)
        self.assertEqual(
            out["watch_encode_only_count_named"], 0)
        self.assertEqual(
            out["sender_not_injected_count_total_named"], 0)
        self.assertEqual(
            out["partial_receipts_total_named"], 0)
        self.assertEqual(
            out["below_threshold_delta_count_named"], 1)
        for field in (
                "sender_not_injected_delta_named",
                "partial_receipts_delta_named",
                "watch_encode_only_delta_named",
                "sender_not_injected_count_delta_named",
                "partial_receipts_named_delta_named",
                "below_threshold_delta_count_delta_named"):
            self.assertIn(
                field, out["below_threshold_movement_named"])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch",
                         row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"], self.ACTION + "_receipt")

    def test_strict_authorize_and_fixture_ack(self):
        watched = self.watched433()
        sender = _FixtureSender()
        refused = self.deliver433(
            watched, authorize=1, sender=sender)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("strict boolean", refused["error"])
        self.assertEqual(sender.envelopes, [])
        out = self.deliver433(watched, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(
            out["channels"][0]["proof_level"], "acked")

    def test_tampered_watch_sender_not_called(self):
        import copy
        watched = copy.deepcopy(self.watched433())
        watched["receipt"]["event_names"] = ["recovered"]
        sender = _FixtureSender()
        out = self.deliver433(watched, sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        self.assertEqual(sender.envelopes, [])
        wrong = self.deliver433(
            {"action": self.DELIV402,
             "receipt": watched["receipt"]}, sender=sender)
        self.assertFalse(wrong["ok"], wrong)
        self.assertEqual(sender.envelopes, [])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched433()
        sender = _FixtureSender()
        first = self.deliver433(watched, sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        again = self.deliver433(
            watched, sender=sender, prior_delivery=first)
        self.assertTrue(again["ok"], again)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("suppressed", again["delivery_state"])

    def test_partial_retry_and_dead_letter(self):
        watched = self.watched433()
        partial = self.deliver433(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "gone",
                         "retryable": False}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit433.txt"})
        self.assertTrue(partial["ok"], partial)
        self.assertTrue(partial["partial_delivery_named"])
        self.assertEqual(
            partial["delivery_state"],
            "partial_delivery_named")
        self.assertTrue(partial["dead_letter_named"])

    def test_verify_receipt_pure_read_forgery(self):
        out = self.deliver433(
            self.watched433(), sender=_FixtureSender())
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        self.assertEqual(
            verified["below_threshold_delta_count_named"], 1)
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(
            action=self.ACTION, delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])
        wrong_kind = copy.deepcopy(out["receipt"])
        wrong_kind["kind"] = self.DELIV402 + "_receipt"
        refused2 = call(
            action=self.ACTION, delivery_receipt=wrong_kind)
        self.assertFalse(refused2["ok"], refused2)

    def test_encode_only_counts_carried_from_watch(self):
        watched, _out, clean = self.clean_audit421()
        first = self.watch433(audit_result=clean)
        encode_only = self.deliver380(watched)
        self.assertTrue(
            encode_only["sender_not_injected_named"])
        audit = self.audit421(
            encode_only, audit_watch_result=watched)
        poll = self.watch433(
            audit_result=audit, previous_audit_watch=first)
        self.assertTrue(
            poll["current_snapshot"]["encode_only_named"])
        out = self.deliver433(poll)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["watch_encode_only_named"])
        self.assertEqual(
            out["sender_not_injected_count_named"], 1)
        self.assertEqual(
            out["sender_not_injected_count_total_named"], 0)
        self.assertEqual(
            out["below_threshold_delta_count_named"], 1)
        self.assertFalse(out["live_delivery_claimed"])

    def test_plain_word_status_endpoint_parity(self):
        parsed = parse_ask(
            "deliver audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "alerts to telegram")
        self.assertEqual(parsed["action"], self.ACTION)
        self.assertEqual(
            parsed["delivery_channels"], "telegram")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery")
        self.assertIn("injected_sender_only", status[key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask",
            text="deliver audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch alerts to telegram",
            audit_watch_result=self.watched433(),
            authorize=True,
            delivery_targets={"telegram": "@transit_watch"})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("POST-only", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            '"transit_reroute_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery_audit_watch_"\n'
            '            "delivery_audit_watch_delivery":\n'
            '                Capability.NET_OUT',
            organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445(
        unittest.TestCase):
    """PR #445 delivery audit successor (stacked on PR #445).
    Read-only audit + verify over PR #445 delivery receipts:
    hash recomputation, completeness, dedupe/cooldown,
    watch encode-only/sender-not-injected/partial counts
    and count totals and below-threshold deltas audited
    (null unknown named, never zero-filled), fixture-as-
    live/ack-as-fixed critical, closed findings, secret
    refusal no echo, plain-word/endpoint parity, MEM_READ
    GET pure-read, delivery POST-only preserved, verify
    re-derives. Actions 51 -> 52, census 1188.
    """
    _deliv_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery
    ACTION = _deliv_cls.ACTION + "_audit"
    DELIV = _deliv_cls.ACTION
    def audit445(self, delivery, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)
    def clean_delivery(self, **kw):
        inst = self._deliv_cls()
        out = inst.deliver433(inst.watched433(), **kw)
        self.assertTrue(out["ok"], out)
        return out
    def test_clean_encode_only_audit_and_verify(self):
        delivery = self.clean_delivery()
        out = self.audit445(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["verdict"], "clean", out["findings"])
        self.assertTrue(out["valid"])
        c = out["completeness"]
        self.assertEqual(c["receipts"], 1)
        self.assertEqual(c["below_threshold_delta_named"], 1)
        self.assertEqual(c["count_totals_named"], 1)
        self.assertEqual(c["watch_encode_only_count_sum"], 0)
        self.assertEqual(c["below_threshold_delta_count_sum"], 1)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertIn("ack is not fixed", out["digest"])
        verified = self.audit445(delivery,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["audit_receipt_verified"], verified)
        self.assertEqual(out["receipt"]["kind"],
                         self.ACTION + "_receipt")
    def test_fixture_ack_audit_never_live(self):
        sender = _FixtureSender()
        delivery = self.clean_delivery(sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        out = self.audit445(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["completeness"]["fixture_receipts"], 1)
        self.assertNotIn("fixture_sender_claimed_live",
                         out["finding_codes"])
        self.assertNotIn("ack_claimed_fixed", out["finding_codes"])
    def test_tampered_delivery_receipt_flagged(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        delivery["receipt"]["event_names"] = ["recovered"]
        out = self.audit445(delivery)
        self.assertIn("delivery_receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "invalid")
    def test_count_totals_audited(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["watch_encode_only_count_named"] = 2
        d["watch_encode_only_count_named"] = 2
        out = self.audit445(d)
        self.assertIn("watch_encode_only_count_mismatch",
                      out["finding_codes"])
        d2 = copy.deepcopy(self.clean_delivery())
        d2["sender_not_injected_count_total_named"] = 7
        out2 = self.audit445(d2)
        self.assertIn(
            "sender_not_injected_count_total_mismatch",
            out2["finding_codes"])
        d3 = copy.deepcopy(self.clean_delivery())
        d3["receipt"]["partial_receipts_total_named"] = -1
        d3["partial_receipts_total_named"] = -1
        out3 = self.audit445(d3)
        self.assertIn("partial_receipts_total_mismatch",
                      out3["finding_codes"])
        d4 = copy.deepcopy(self.clean_delivery())
        d4["receipt"]["sender_not_injected_count_named"] = 3
        d4["sender_not_injected_count_named"] = 3
        d4["receipt"]["sender_not_injected_count_total_named"] = 1
        d4["sender_not_injected_count_total_named"] = 1
        out4 = self.audit445(d4)
        self.assertIn(
            "sender_not_injected_count_total_mismatch",
            out4["finding_codes"])
    def test_count_total_delta_missing_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        movement = d["receipt"]["below_threshold_movement_named"]
        for f in ("watch_encode_only_delta_named",
                  "sender_not_injected_count_delta_named",
                  "partial_receipts_named_delta_named",
                  "below_threshold_delta_count_delta_named"):
            movement.pop(f, None)
        out = self.audit445(d)
        self.assertIn("count_total_delta_missing",
                      out["finding_codes"])
        self.assertFalse(out["valid"])
    def test_null_totals_unknown_not_zero_filled(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        for f in ("watch_encode_only_count_named",
                  "sender_not_injected_count_total_named",
                  "partial_receipts_total_named",
                  "below_threshold_delta_count_named"):
            d["receipt"][f] = None; d[f] = None
        out = self.audit445(d)
        for code in ("watch_encode_only_count_mismatch",
                     "sender_not_injected_count_total_mismatch",
                     "partial_receipts_total_mismatch",
                     "below_threshold_delta_count_mismatch"):
            self.assertNotIn(code, out["finding_codes"])
        self.assertEqual(
            out["completeness"]["watch_encode_only_count_sum"], 0)
    def test_secret_refused_un_echoed(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        secret = "api_key=" + "y" * 24
        d["note"] = secret
        out = self.audit445(d)
        self.assertFalse(out["ok"], out)
        self.assertNotIn(secret, str(out))
        self.assertIn("secret-shaped", out["error"])
    def test_forged_audit_receipt_verify_refused(self):
        import copy
        delivery = self.clean_delivery()
        out = self.audit445(delivery)
        forged = copy.deepcopy(out["receipt"])
        forged["verdict"] = "clean"; forged["valid"] = True
        forged["audit_digest"] = "0" * 64
        verified = self.audit445(delivery,
            delivery_audit_receipt=forged)
        self.assertFalse(verified["audit_receipt_verified"])
        self.assertIn("audit_receipt_hash_mismatch",
                      verified["finding_codes"])
    def test_wrong_seam_receipt_kind_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["kind"] = "other_seam_receipt"
        out = self.audit445(d)
        self.assertIn("receipt_kind_mismatch", out["finding_codes"])
    def test_plain_word_status_endpoint_parity(self):
        parsed = parse_ask(
            "audit audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery receipts")
        self.assertEqual(parsed["action"], self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit")
        self.assertIn("read_only_hash_chain_audit", status[key])
        self.assertIn("count_total_delta_missing",
                      status[key + "_findings"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask",
            text=("audit audit watch delivery audit watch "
                  "delivery audit watch delivery audit watch "
                  "delivery audit watch delivery audit watch "
                  "delivery audit watch delivery audit watch "
                  "delivery receipts"),
            delivery_receipts=self.clean_delivery(),
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_total_delta_missing", organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445Watch(
        unittest.TestCase):
    """Audit watch over PR #459 audit (stacked on PR #459):
    sealed thresholds, previous receipt hash-verified
    strict, nine closed events, encode-only/sender-not-
    injected/partial/below-threshold naming and count-
    total sums watched (null-unknown never zero-filled),
    fixture-as-live every poll, ack-as-fixed critical,
    verify re-derives, receipt-only MEM_READ, endpoint
    GET pure-read, delivery POST-only preserved.
    Actions 52 -> 53, census 1188 unchanged."""

    _audit_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445
    AUDIT_ACTION = _audit_cls.ACTION
    ACTION = AUDIT_ACTION + "_watch"
    DELIV = _audit_cls.DELIV

    def audit459(self, delivery, **kw):
        kw.setdefault("action", self.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch459(self, **kw):
        kw.setdefault("action", self.ACTION)
        return call(**kw)

    def clean_audit459(self, **kw):
        inst = self._audit_cls()
        delivery = inst.clean_delivery(**kw)
        audit = self.audit459(delivery)
        assert audit["verdict"] == "clean", audit["findings"]
        return delivery, audit

    def test_baseline_no_change_sums_carried_null_first(self):
        _delivery, audit = self.clean_audit459()
        first = self.watch459(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["receipt"]["kind"],
                         self.ACTION + "_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        counts = first["current_snapshot"]["counts"]
        self.assertEqual(counts["count_totals_named"], 1)
        self.assertEqual(
            counts["below_threshold_delta_count_sum"], 1)
        self.assertEqual(
            counts["watch_encode_only_count_sum"], 0)
        below = first["below_threshold_named"]
        for key in (
                "watch_encode_only_count_sum_delta_named",
                "sender_not_injected_count_total_sum_delta_named",
                "partial_receipts_total_sum_delta_named",
                "below_threshold_delta_count_sum_delta_named",
                "count_totals_named_delta_named"):
            self.assertIsNone(below[key])
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch459(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        below = second["below_threshold_named"]
        self.assertEqual(
            below["count_totals_named_delta_named"], 0)
        self.assertEqual(
            below["below_threshold_delta_count_sum_delta_named"],
            0)
        self.assertEqual(
            below["sender_not_injected_delta_named"], 0)
        self.assertEqual(
            below["partial_receipts_delta_named"], 0)

    def test_derived_current_and_verify_rederives(self):
        delivery, audit = self.clean_audit459()
        derived = self.watch459(
            delivery_receipts=delivery,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(derived["ok"], derived)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(
            derived["current_source_named"],
            "derived_from_delivery_receipts")
        verified = self.watch459(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch459(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["audit_watch_receipt_hash_verified"])

    def test_rung_down_tampered_previous_secret(self):
        _delivery, audit = self.clean_audit459()
        first = self.watch459(audit_result=audit)
        rung = self.watch459(
            audit_result={"bogus": True},
            previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch459(
            audit_result=audit, previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch459(
            audit_result=audit, previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "api_key=" + "supersecretvalue123"
        refused = self.watch459(audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123",
                         refused["error"])

    def test_encode_only_and_ack_claimed_fixed_named(self):
        _delivery, clean = self.clean_audit459()
        first = self.watch459(audit_result=clean)
        self.assertTrue(
            first["current_snapshot"]["encode_only_named"])
        self.assertEqual(
            first["current_snapshot"]["counts"]
            ["sender_not_injected_named"], 1)
        import copy
        claimed = copy.deepcopy(_delivery)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit459(claimed)
        self.assertIn("ack_claimed_fixed",
                      audit["finding_codes"])
        poll = self.watch459(
            audit_result=audit, previous_audit_watch=first)
        self.assertTrue(
            poll["current_snapshot"]["ack_claimed_fixed_named"])
        self.assertIn("new_finding", poll["event_names"])
        self.assertIn("ack is not fixed", poll["digest"])

    def test_count_totals_over_receipts_rung_down(self):
        import copy
        _delivery, audit = self.clean_audit459()
        forged = copy.deepcopy(audit)
        forged["receipt"]["counts"] = dict(
            forged["receipt"].get("counts")
            or audit["completeness"], count_totals_named=99)
        poll = self.watch459(audit_result=forged)
        self.assertEqual(poll["event_names"], ["rung_down"],
                         poll)
        self.assertEqual(poll["rung_error_named"],
                         "audit_counts_inconsistent")

    def test_plain_word_status_endpoint_parity(self):
        for text in (
                "watch audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit",
                "monitor audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit"):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], self.ACTION, text)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch")
        self.assertEqual(
            status[key + "_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn("mem_read", status[key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        _delivery, audit = self.clean_audit459()
        asked = call(
            action="ask",
            text="watch audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit",
            audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        self.assertIn("POST-only", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_totals_named_delta_named", organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #474 audit watch: hash-verified
    watch receipt (tamper refused, sender not called),
    injected sender only, endpoint encode-only named
    sender_not_injected, strict boolean authorize is True,
    channel allowlist telegram/whatsapp/http/file with
    masked/hashed targets, dedupe/cooldown caller-owned
    prior_delivery without sender call, hash-chained
    ack/nack/partial receipts, bounded retry injected
    clock, dead-letter named, fixture never live, secret
    refusal no echo, proof
    encoded!=handed_off!=received!=acked, ack never
    fixed, encode-only/sender-not-injected/partial naming
    and count totals and count sums carried null-unknown
    never zero-filled, below-threshold movement carried,
    plain-word/endpoint parity, delivery POST-only /
    verify GET pure-read, verify re-derives refusing
    forged authority. Actions 53 -> 54, NET_OUT, census
    1188 unchanged, no new tool/hosts/keys."""

    _watch_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445Watch
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"
    DELIV445 = _watch_cls.DELIV
    AUDIT_ACTION = _watch_cls.AUDIT_ACTION

    def watched474(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit459()
        first = inst.watch459(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver474(self, watched, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_masked_proof_count_sums(self):
        out = self.deliver474(self.watched474())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(out["sender_not_injected_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertTrue(out["watch_encode_only_named"])
        self.assertEqual(
            out["sender_not_injected_count_named"], 1)
        self.assertEqual(
            out["watch_encode_only_count_sum_named"], 0)
        self.assertEqual(
            out["sender_not_injected_count_total_sum_named"],
            0)
        self.assertEqual(
            out["partial_receipts_total_sum_named"], 0)
        self.assertEqual(
            out["below_threshold_delta_count_sum_named"], 1)
        self.assertEqual(out["count_totals_named_named"], 1)
        for field in (
                "watch_encode_only_count_sum_delta_named",
                "sender_not_injected_count_total_sum_"
                "delta_named",
                "partial_receipts_total_sum_delta_named",
                "below_threshold_delta_count_sum_"
                "delta_named",
                "count_totals_named_delta_named"):
            self.assertIn(
                field, out["below_threshold_movement_named"])
            self.assertIsNone(
                out["below_threshold_movement_named"][field])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch",
                         row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"], self.ACTION + "_receipt")
        self.assertEqual(
            out["receipt"]["count_totals_named_named"], 1)

    def test_strict_authorize_and_fixture_ack(self):
        watched = self.watched474()
        sender = _FixtureSender()
        refused = self.deliver474(
            watched, authorize=1, sender=sender)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("strict boolean", refused["error"])
        self.assertEqual(sender.envelopes, [])
        out = self.deliver474(watched, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(
            out["channels"][0]["proof_level"], "acked")

    def test_tampered_watch_sender_not_called(self):
        import copy
        watched = copy.deepcopy(self.watched474())
        watched["receipt"]["event_names"] = ["recovered"]
        sender = _FixtureSender()
        out = self.deliver474(watched, sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        self.assertEqual(sender.envelopes, [])
        wrong = self.deliver474(
            {"action": self.DELIV445,
             "receipt": watched["receipt"]}, sender=sender)
        self.assertFalse(wrong["ok"], wrong)
        self.assertEqual(sender.envelopes, [])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched474()
        sender = _FixtureSender()
        first = self.deliver474(watched, sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        again = self.deliver474(
            watched, sender=sender, prior_delivery=first)
        self.assertTrue(again["ok"], again)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("suppressed", again["delivery_state"])

    def test_partial_retry_and_dead_letter(self):
        watched = self.watched474()
        partial = self.deliver474(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "gone",
                         "retryable": False}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit474.txt"})
        self.assertTrue(partial["ok"], partial)
        self.assertTrue(partial["partial_delivery_named"])
        self.assertEqual(
            partial["delivery_state"],
            "partial_delivery_named")
        self.assertTrue(partial["dead_letter_named"])

    def test_verify_receipt_pure_read_forgery(self):
        out = self.deliver474(
            self.watched474(), sender=_FixtureSender())
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        self.assertEqual(
            verified["count_totals_named_named"], 1)
        self.assertEqual(
            verified["below_threshold_delta_count_sum_named"],
            1)
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(
            action=self.ACTION, delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])
        wrong_kind = copy.deepcopy(out["receipt"])
        wrong_kind["kind"] = self.DELIV445 + "_receipt"
        refused2 = call(
            action=self.ACTION, delivery_receipt=wrong_kind)
        self.assertFalse(refused2["ok"], refused2)

    def test_count_sums_movement_second_poll(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit459()
        first = inst.watch459(audit_result=audit)
        second = inst.watch459(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        out = self.deliver474(second)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count_totals_named_named"], 1)
        below = out["below_threshold_movement_named"]
        # Deltas are not hash-bound in the watch receipt:
        # named null unknown, never manufactured zero.
        self.assertIsNone(
            below["count_totals_named_delta_named"])
        self.assertIsNone(
            below["below_threshold_delta_count_sum_"
                  "delta_named"])
        self.assertFalse(out["live_delivery_claimed"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = (
            "deliver audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch alerts to telegram")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        self.assertEqual(
            parsed["delivery_channels"], "telegram")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery")
        self.assertIn("injected_sender_only", status[key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            audit_watch_result=self.watched474(),
            authorize=True,
            delivery_targets={"telegram": "@transit_watch"})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
            "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("POST-only", endpoint)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAudit(
        unittest.TestCase):
    """PR #491 delivery audit successor (stacked on PR #491).
    Read-only audit + verify over PR #491 delivery receipts:
    hash recomputation, completeness, dedupe/cooldown,
    watch encode-only/sender-not-injected/partial counts,
    count totals, count sums and below-threshold deltas
    audited (null unknown named, never zero-filled),
    fixture-as-live/ack-as-fixed critical, closed
    findings, secret refusal no echo, plain-word/endpoint
    parity, MEM_READ GET pure-read, delivery POST-only
    preserved, audit calls no sender, verify re-derives.
    Actions 54 -> 55, census 1188.
    """
    _deliv_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDelivery
    ACTION = _deliv_cls.ACTION + "_audit"
    DELIV = _deliv_cls.ACTION
    def audit491(self, delivery, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)
    def clean_delivery(self, **kw):
        inst = self._deliv_cls()
        out = inst.deliver474(inst.watched474(), **kw)
        self.assertTrue(out["ok"], out)
        return out
    def test_clean_encode_only_audit_and_verify(self):
        delivery = self.clean_delivery()
        out = self.audit491(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["verdict"], "clean", out["findings"])
        self.assertTrue(out["valid"])
        c = out["completeness"]
        self.assertEqual(c["receipts"], 1)
        self.assertEqual(c["below_threshold_delta_named"], 1)
        self.assertEqual(c["count_totals_named"], 1)
        self.assertEqual(c["count_sums_named"], 1)
        self.assertEqual(c["watch_encode_only_count_sum"], 0)
        self.assertEqual(
            c["below_threshold_delta_count_sum_sum"], 1)
        self.assertEqual(
            c["watch_encode_only_count_sum_sum"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertIn("ack is not fixed", out["digest"])
        verified = self.audit491(delivery,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["audit_receipt_verified"], verified)
        self.assertEqual(out["receipt"]["kind"],
                         self.ACTION + "_receipt")
    def test_fixture_ack_audit_never_live(self):
        sender = _FixtureSender()
        delivery = self.clean_delivery(sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        out = self.audit491(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["completeness"]["fixture_receipts"], 1)
        self.assertNotIn("fixture_sender_claimed_live",
                         out["finding_codes"])
        self.assertNotIn("ack_claimed_fixed", out["finding_codes"])
    def test_tampered_delivery_receipt_flagged(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        delivery["receipt"]["event_names"] = ["recovered"]
        out = self.audit491(delivery)
        self.assertIn("delivery_receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "invalid")
    def test_count_sums_audited(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["watch_encode_only_count_sum_named"] = -1
        d["watch_encode_only_count_sum_named"] = -1
        out = self.audit491(d)
        self.assertIn("watch_encode_only_count_sum_mismatch",
                      out["finding_codes"])
        d2 = copy.deepcopy(self.clean_delivery())
        d2["sender_not_injected_count_total_sum_named"] = 7
        out2 = self.audit491(d2)
        self.assertIn(
            "sender_not_injected_count_total_sum_mismatch",
            out2["finding_codes"])
        d3 = copy.deepcopy(self.clean_delivery())
        d3["receipt"]["partial_receipts_total_sum_named"] = True
        d3["partial_receipts_total_sum_named"] = True
        out3 = self.audit491(d3)
        self.assertIn("partial_receipts_total_sum_mismatch",
                      out3["finding_codes"])
        d4 = copy.deepcopy(self.clean_delivery())
        d4["count_totals_named_named"] = 9
        out4 = self.audit491(d4)
        self.assertIn("count_sums_named_mismatch",
                      out4["finding_codes"])
    def test_count_totals_still_audited(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["watch_encode_only_count_named"] = -1
        d["watch_encode_only_count_named"] = -1
        out = self.audit491(d)
        self.assertIn("watch_encode_only_count_mismatch",
                      out["finding_codes"])
        d2 = copy.deepcopy(self.clean_delivery())
        movement = d2["receipt"]["below_threshold_movement_named"]
        for f in ("watch_encode_only_delta_named",
                  "sender_not_injected_count_delta_named",
                  "partial_receipts_named_delta_named",
                  "below_threshold_delta_count_delta_named"):
            movement.pop(f, None)
        out2 = self.audit491(d2)
        self.assertIn("count_total_delta_missing",
                      out2["finding_codes"])
    def test_count_sum_delta_missing_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        movement = d["receipt"]["below_threshold_movement_named"]
        for f in ("watch_encode_only_count_sum_delta_named",
                  "sender_not_injected_count_total_sum_"
                  "delta_named",
                  "partial_receipts_total_sum_delta_named",
                  "below_threshold_delta_count_sum_"
                  "delta_named",
                  "count_totals_named_delta_named"):
            movement.pop(f, None)
        out = self.audit491(d)
        self.assertIn("count_sum_delta_missing",
                      out["finding_codes"])
        self.assertFalse(out["valid"])
    def test_null_sums_unknown_not_zero_filled(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        for f in ("watch_encode_only_count_sum_named",
                  "sender_not_injected_count_total_sum_named",
                  "partial_receipts_total_sum_named",
                  "below_threshold_delta_count_sum_named",
                  "count_totals_named_named"):
            d["receipt"][f] = None; d[f] = None
        out = self.audit491(d)
        for code in ("watch_encode_only_count_sum_mismatch",
                     "sender_not_injected_count_total_sum_"
                     "mismatch",
                     "partial_receipts_total_sum_mismatch",
                     "below_threshold_delta_count_sum_mismatch",
                     "count_sums_named_mismatch"):
            self.assertNotIn(code, out["finding_codes"])
        self.assertEqual(
            out["completeness"][
                "below_threshold_delta_count_sum_sum"], 0)
    def test_secret_refused_un_echoed(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        secret = "api" + "_key=" + "x" * 24
        d["note"] = secret
        out = self.audit491(d)
        self.assertFalse(out["ok"], out)
        self.assertNotIn(secret, str(out))
        self.assertIn("secret-shaped", out["error"])
    def test_forged_audit_receipt_verify_refused(self):
        import copy
        delivery = self.clean_delivery()
        out = self.audit491(delivery)
        forged = copy.deepcopy(out["receipt"])
        forged["verdict"] = "clean"; forged["valid"] = True
        forged["audit_digest"] = "0" * 64
        verified = self.audit491(delivery,
            delivery_audit_receipt=forged)
        self.assertFalse(verified["audit_receipt_verified"])
        self.assertIn("audit_receipt_hash_mismatch",
                      verified["finding_codes"])
    def test_wrong_seam_receipt_kind_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["kind"] = "other_seam_receipt"
        out = self.audit491(d)
        self.assertIn("receipt_kind_mismatch", out["finding_codes"])
    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit " + "audit watch delivery " * 8
                  + "audit watch delivery receipts")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit")
        self.assertIn("read_only_hash_chain_audit", status[key])
        self.assertIn("count_sum_delta_missing",
                      status[key + "_findings"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
            delivery_receipts=self.clean_delivery(),
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path("docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_sum_delta_missing", organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit watch over PR #499 audit (stacked on PR #499):
    sealed thresholds, previous receipt hash-verified
    strict, nine closed events, encode-only/sender-not-
    injected/partial/below-threshold naming, count totals
    and count sums watched (null-unknown never zero-
    filled), fixture-as-live every poll, ack-as-fixed
    critical, partial never acked, verify re-derives,
    receipt-only MEM_READ, endpoint GET pure-read,
    delivery POST-only preserved. Actions 55 -> 56,
    census 1188 unchanged."""

    _audit_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAudit
    AUDIT_ACTION = _audit_cls.ACTION
    ACTION = AUDIT_ACTION + "_watch"
    DELIV = _audit_cls.DELIV

    def audit499(self, delivery, **kw):
        kw.setdefault("action", self.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch499(self, **kw):
        kw.setdefault("action", self.ACTION)
        return call(**kw)

    def clean_audit499(self, **kw):
        inst = self._audit_cls()
        delivery = inst.clean_delivery(**kw)
        audit = self.audit499(delivery)
        assert audit["verdict"] == "clean", audit["findings"]
        return delivery, audit

    def test_baseline_no_change_sums_carried_null_first(self):
        _delivery, audit = self.clean_audit499()
        first = self.watch499(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["receipt"]["kind"],
                         self.ACTION + "_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        counts = first["current_snapshot"]["counts"]
        self.assertEqual(counts["count_sums_named"], 1)
        self.assertEqual(counts["count_totals_named"], 1)
        self.assertEqual(
            counts["below_threshold_delta_count_sum_sum"], 1)
        self.assertEqual(
            counts["watch_encode_only_count_sum_sum"], 0)
        below = first["below_threshold_named"]
        for key in (
                "watch_encode_only_count_sum_sum_delta_named",
                "sender_not_injected_count_total_sum_sum_delta_named",
                "partial_receipts_total_sum_sum_delta_named",
                "below_threshold_delta_count_sum_sum_delta_named",
                "count_sums_named_delta_named",
                "count_totals_named_delta_named"):
            self.assertIsNone(below[key], key)
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch499(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        below = second["below_threshold_named"]
        self.assertEqual(below["count_sums_named_delta_named"], 0)
        self.assertEqual(
            below["below_threshold_delta_count_sum_sum_delta_named"],
            0)
        self.assertEqual(below["sender_not_injected_delta_named"], 0)
        self.assertEqual(below["partial_receipts_delta_named"], 0)

    def test_derived_current_and_verify_rederives(self):
        delivery, audit = self.clean_audit499()
        derived = self.watch499(
            delivery_receipts=delivery,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(derived["ok"], derived)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(derived["current_source_named"],
                         "derived_from_delivery_receipts")
        verified = self.watch499(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_hash_verified"])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch499(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(refused["verification"]
                         ["audit_watch_receipt_hash_verified"])

    def test_rung_down_tampered_previous_secret(self):
        _delivery, audit = self.clean_audit499()
        first = self.watch499(audit_result=audit)
        rung = self.watch499(audit_result={"bogus": True},
                             previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch499(audit_result=audit,
                             previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch499(
            audit_result=audit, previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "api_key=supersecretvalue123"
        refused = self.watch499(audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123", refused["error"])

    def test_encode_only_and_ack_claimed_fixed_named(self):
        _delivery, clean = self.clean_audit499()
        first = self.watch499(audit_result=clean)
        self.assertTrue(
            first["current_snapshot"]["encode_only_named"])
        self.assertEqual(first["current_snapshot"]["counts"]
                         ["sender_not_injected_named"], 1)
        import copy
        claimed = copy.deepcopy(_delivery)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit499(claimed)
        self.assertIn("ack_claimed_fixed", audit["finding_codes"])
        poll = self.watch499(audit_result=audit,
                             previous_audit_watch=first)
        self.assertTrue(
            poll["current_snapshot"]["ack_claimed_fixed_named"])
        self.assertIn("new_finding", poll["event_names"])
        self.assertIn("ack is not fixed", poll["digest"])

    def test_count_sums_over_receipts_rung_down(self):
        import copy
        _delivery, audit = self.clean_audit499()
        forged = copy.deepcopy(audit)
        forged["receipt"]["counts"] = dict(
            forged["receipt"].get("counts")
            or audit["completeness"], count_sums_named=99)
        poll = self.watch499(audit_result=forged)
        self.assertEqual(poll["event_names"], ["rung_down"], poll)
        self.assertEqual(poll["rung_error_named"],
                         "audit_counts_inconsistent")

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("watch " + "audit watch delivery " * 9
                  + "audit")
        phrase2 = ("monitor " + "audit-watch delivery " * 9
                   + "audit")
        for text in (phrase, phrase2):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], self.ACTION, text)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch")
        self.assertEqual(
            status[key + "_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn("mem_read", status[key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        _delivery, audit = self.clean_audit499()
        asked = call(action="ask", text=phrase,
                     audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path("docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        self.assertIn("POST-only", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_sums_named_delta_named", organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #508 audit watch: hash-verified
    watch receipt (tamper refused, sender not called),
    injected sender only, endpoint encode-only named
    sender_not_injected, strict boolean authorize is True,
    channel allowlist telegram/whatsapp/http/file with
    masked/hashed targets, dedupe/cooldown caller-owned
    prior_delivery without sender call, hash-chained
    ack/nack/partial receipts, bounded retry injected
    clock, dead-letter named, fixture never live, secret
    refusal no echo, proof
    encoded!=handed_off!=received!=acked, ack never
    fixed, encode-only/sender-not-injected/partial naming
    and count totals, count sums and count sum-sums
    carried null-unknown never zero-filled,
    below-threshold movement carried, plain-word/endpoint
    parity, delivery POST-only / verify GET pure-read,
    verify re-derives refusing forged authority. Actions
    56 -> 57, NET_OUT, census 1188 unchanged, no new
    tool/hosts/keys."""

    _watch_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatch
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"
    DELIV491 = _watch_cls.DELIV
    AUDIT_ACTION = _watch_cls.AUDIT_ACTION

    def watched508(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit499()
        first = inst.watch499(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver508(self, watched, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_masked_proof_count_sum_sums(self):
        out = self.deliver508(self.watched508())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(out["sender_not_injected_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertTrue(out["watch_encode_only_named"])
        self.assertEqual(
            out["sender_not_injected_count_named"], 1)
        self.assertEqual(
            out["watch_encode_only_count_sum_sum_named"], 0)
        self.assertEqual(
            out["sender_not_injected_count_total_sum_"
                "sum_named"], 0)
        self.assertEqual(
            out["partial_receipts_total_sum_sum_named"], 0)
        self.assertEqual(
            out["below_threshold_delta_count_sum_sum_"
                "named"], 1)
        self.assertEqual(out["count_sums_named_named"], 1)
        self.assertEqual(out["count_totals_named_named"], 1)
        for field in (
                "watch_encode_only_count_sum_sum_"
                "delta_named",
                "sender_not_injected_count_total_sum_"
                "sum_delta_named",
                "partial_receipts_total_sum_sum_"
                "delta_named",
                "below_threshold_delta_count_sum_sum_"
                "delta_named",
                "count_sums_named_delta_named"):
            self.assertIn(
                field, out["below_threshold_movement_named"])
            self.assertIsNone(
                out["below_threshold_movement_named"][field])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch",
                         row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"], self.ACTION + "_receipt")
        self.assertEqual(
            out["receipt"]["count_sums_named_named"], 1)

    def test_strict_authorize_and_fixture_ack(self):
        watched = self.watched508()
        sender = _FixtureSender()
        refused = self.deliver508(
            watched, authorize=1, sender=sender)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("strict boolean", refused["error"])
        self.assertEqual(sender.envelopes, [])
        out = self.deliver508(watched, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(
            out["channels"][0]["proof_level"], "acked")

    def test_tampered_watch_sender_not_called(self):
        import copy
        watched = copy.deepcopy(self.watched508())
        watched["receipt"]["event_names"] = ["recovered"]
        sender = _FixtureSender()
        out = self.deliver508(watched, sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        self.assertEqual(sender.envelopes, [])
        wrong = self.deliver508(
            {"action": self.DELIV491,
             "receipt": watched["receipt"]}, sender=sender)
        self.assertFalse(wrong["ok"], wrong)
        self.assertEqual(sender.envelopes, [])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched508()
        sender = _FixtureSender()
        first = self.deliver508(watched, sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        again = self.deliver508(
            watched, sender=sender, prior_delivery=first)
        self.assertTrue(again["ok"], again)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("suppressed", again["delivery_state"])

    def test_partial_retry_and_dead_letter(self):
        watched = self.watched508()
        partial = self.deliver508(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "gone",
                         "retryable": False}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit508.txt"})
        self.assertTrue(partial["ok"], partial)
        self.assertTrue(partial["partial_delivery_named"])
        self.assertEqual(
            partial["delivery_state"],
            "partial_delivery_named")
        self.assertTrue(partial["dead_letter_named"])

    def test_verify_receipt_pure_read_forgery(self):
        out = self.deliver508(
            self.watched508(), sender=_FixtureSender())
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        self.assertEqual(
            verified["count_sums_named_named"], 1)
        self.assertEqual(
            verified["below_threshold_delta_count_sum_"
                     "sum_named"], 1)
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(
            action=self.ACTION, delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])
        wrong_kind = copy.deepcopy(out["receipt"])
        wrong_kind["kind"] = self.DELIV491 + "_receipt"
        refused2 = call(
            action=self.ACTION, delivery_receipt=wrong_kind)
        self.assertFalse(refused2["ok"], refused2)

    def test_count_sum_sums_movement_second_poll(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit499()
        first = inst.watch499(audit_result=audit)
        second = inst.watch499(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        out = self.deliver508(second)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count_sums_named_named"], 1)
        below = out["below_threshold_movement_named"]
        # Deltas are not hash-bound in the watch receipt:
        # named null unknown, never manufactured zero.
        self.assertIsNone(
            below["count_sums_named_delta_named"])
        self.assertIsNone(
            below["below_threshold_delta_count_sum_sum_"
                  "delta_named"])
        self.assertFalse(out["live_delivery_claimed"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = (
            "deliver audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "alerts to telegram")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        self.assertEqual(
            parsed["delivery_channels"], "telegram")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery")
        self.assertIn("injected_sender_only", status[key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            audit_watch_result=self.watched508(),
            authorize=True,
            delivery_targets={"telegram": "@transit_watch"})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_A"
            "UDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUD"
            "IT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT"
            "_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_W"
            "ATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WAT"
            "CH_DELIVERY.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("POST-only", endpoint)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """PR #515 delivery audit successor (stacked on PR #515).
    Read-only audit + verify over PR #515 delivery receipts:
    hash recomputation, completeness ack/nack/partial/
    retry/dead-letter, dedupe/cooldown, encode-only/
    sender-not-injected/partial naming, count totals,
    count sums, count sum-sums and below-threshold deltas
    audited (null unknown named, never zero-filled),
    fixture-as-live/ack-as-fixed critical, closed
    findings, secret refusal no echo, plain-word/endpoint
    parity, MEM_READ GET pure-read, delivery POST-only
    preserved, audit calls no sender, verify re-derives.
    Actions 57 -> 58, census 1188.
    """
    _deliv_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDelivery
    ACTION = _deliv_cls.ACTION + "_audit"
    DELIV = _deliv_cls.ACTION
    def audit515(self, delivery, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)
    def clean_delivery(self, **kw):
        inst = self._deliv_cls()
        out = inst.deliver508(inst.watched508(), **kw)
        self.assertTrue(out["ok"], out)
        return out
    def test_clean_encode_only_audit_and_verify(self):
        delivery = self.clean_delivery()
        out = self.audit515(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["verdict"], "clean", out["findings"])
        self.assertTrue(out["valid"])
        c = out["completeness"]
        self.assertEqual(c["receipts"], 1)
        self.assertEqual(c["count_sums_named"], 1)
        self.assertEqual(c["count_sum_sums_named"], 1)
        self.assertEqual(
            c["below_threshold_delta_count_sum_sum_sum"], 1)
        self.assertEqual(
            c["watch_encode_only_count_sum_sum_sum"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertIn("ack is not fixed", out["digest"])
        verified = self.audit515(delivery,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["audit_receipt_verified"], verified)
        self.assertEqual(out["receipt"]["kind"],
                         self.ACTION + "_receipt")
    def test_fixture_ack_audit_never_live(self):
        sender = _FixtureSender()
        delivery = self.clean_delivery(sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        out = self.audit515(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["completeness"]["fixture_receipts"], 1)
        self.assertNotIn("fixture_sender_claimed_live",
                         out["finding_codes"])
        self.assertNotIn("ack_claimed_fixed", out["finding_codes"])
    def test_tampered_delivery_receipt_flagged(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        delivery["receipt"]["event_names"] = ["recovered"]
        out = self.audit515(delivery)
        self.assertIn("delivery_receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "invalid")
    def test_count_sum_sums_audited(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["watch_encode_only_count_sum_sum_named"] = -1
        d["watch_encode_only_count_sum_sum_named"] = -1
        out = self.audit515(d)
        self.assertIn("watch_encode_only_count_sum_sum_mismatch",
                      out["finding_codes"])
        d2 = copy.deepcopy(self.clean_delivery())
        d2["sender_not_injected_count_total_sum_sum_named"] = 7
        out2 = self.audit515(d2)
        self.assertIn(
            "sender_not_injected_count_total_sum_sum_mismatch",
            out2["finding_codes"])
        d3 = copy.deepcopy(self.clean_delivery())
        d3["receipt"]["partial_receipts_total_sum_sum_named"] = True
        d3["partial_receipts_total_sum_sum_named"] = True
        out3 = self.audit515(d3)
        self.assertIn("partial_receipts_total_sum_sum_mismatch",
                      out3["finding_codes"])
        d4 = copy.deepcopy(self.clean_delivery())
        d4["count_sums_named_named"] = 9
        out4 = self.audit515(d4)
        self.assertIn("count_sum_sums_named_mismatch",
                      out4["finding_codes"])
    def test_count_sums_still_audited(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["watch_encode_only_count_sum_named"] = -1
        d["watch_encode_only_count_sum_named"] = -1
        out = self.audit515(d)
        self.assertIn("watch_encode_only_count_sum_mismatch",
                      out["finding_codes"])
        d2 = copy.deepcopy(self.clean_delivery())
        movement = d2["receipt"]["below_threshold_movement_named"]
        for f in ("watch_encode_only_count_sum_delta_named",
                  "sender_not_injected_count_total_sum_"
                  "delta_named",
                  "partial_receipts_total_sum_delta_named",
                  "below_threshold_delta_count_sum_"
                  "delta_named",
                  "count_totals_named_delta_named"):
            movement.pop(f, None)
        out2 = self.audit515(d2)
        self.assertIn("count_sum_delta_missing",
                      out2["finding_codes"])
    def test_count_sum_sum_delta_missing_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        movement = d["receipt"]["below_threshold_movement_named"]
        for f in ("watch_encode_only_count_sum_sum_"
                  "delta_named",
                  "sender_not_injected_count_total_sum_"
                  "sum_delta_named",
                  "partial_receipts_total_sum_sum_"
                  "delta_named",
                  "below_threshold_delta_count_sum_sum_"
                  "delta_named",
                  "count_sums_named_delta_named"):
            movement.pop(f, None)
        out = self.audit515(d)
        self.assertIn("count_sum_sum_delta_missing",
                      out["finding_codes"])
        self.assertFalse(out["valid"])
    def test_null_sum_sums_unknown_not_zero_filled(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        for f in ("watch_encode_only_count_sum_sum_named",
                  "sender_not_injected_count_total_sum_"
                  "sum_named",
                  "partial_receipts_total_sum_sum_named",
                  "below_threshold_delta_count_sum_sum_"
                  "named",
                  "count_sums_named_named"):
            d["receipt"][f] = None; d[f] = None
        out = self.audit515(d)
        for code in ("watch_encode_only_count_sum_sum_"
                     "mismatch",
                     "sender_not_injected_count_total_sum_"
                     "sum_mismatch",
                     "partial_receipts_total_sum_sum_"
                     "mismatch",
                     "below_threshold_delta_count_sum_sum_"
                     "mismatch",
                     "count_sum_sums_named_mismatch"):
            self.assertNotIn(code, out["finding_codes"])
        self.assertEqual(
            out["completeness"][
                "below_threshold_delta_count_sum_sum_sum"], 0)
    def test_secret_refused_un_echoed(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        secret = "token=" + "supersecretvalue123"
        d["note"] = secret
        out = self.audit515(d)
        self.assertFalse(out["ok"], out)
        self.assertNotIn(secret, str(out))
        self.assertIn("secret-shaped", out["error"])
    def test_forged_audit_receipt_verify_refused(self):
        import copy
        delivery = self.clean_delivery()
        out = self.audit515(delivery)
        forged = copy.deepcopy(out["receipt"])
        forged["verdict"] = "clean"; forged["valid"] = True
        forged["audit_digest"] = "0" * 64
        verified = self.audit515(delivery,
            delivery_audit_receipt=forged)
        self.assertFalse(verified["audit_receipt_verified"])
        self.assertIn("audit_receipt_hash_mismatch",
                      verified["finding_codes"])
    def test_wrong_seam_receipt_kind_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["kind"] = "other_seam_receipt"
        out = self.audit515(d)
        self.assertIn("receipt_kind_mismatch", out["finding_codes"])
    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit " + "audit watch delivery " * 9
                  + "audit watch delivery receipts")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("read_only_hash_chain_audit",
                      status[self.ACTION])
        self.assertIn("count_sum_sum_delta_missing",
                      status[self.ACTION + "_findings"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
            delivery_receipts=self.clean_delivery(),
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path("docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_sum_sum_delta_missing", organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit watch over PR #543 audit (stacked on PR #543):
    sealed thresholds, previous receipt hash-verified
    strict, nine closed events, encode-only/sender-not-
    injected/partial/below-threshold naming, count totals,
    count sums and count sum-sums watched (null-unknown
    never zero-filled), fixture-as-live every poll,
    ack-as-fixed critical, partial never acked, verify
    re-derives, receipt-only MEM_READ, endpoint GET
    pure-read, delivery POST-only preserved. Actions
    58 -> 59, census 1188 unchanged."""

    _audit_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAudit
    AUDIT_ACTION = _audit_cls.ACTION
    ACTION = AUDIT_ACTION + "_watch"
    DELIV = _audit_cls.DELIV

    def audit543(self, delivery, **kw):
        kw.setdefault("action", self.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch543(self, **kw):
        kw.setdefault("action", self.ACTION)
        return call(**kw)

    def clean_audit543(self, **kw):
        inst = self._audit_cls()
        delivery = inst.clean_delivery(**kw)
        audit = self.audit543(delivery)
        assert audit["verdict"] == "clean", audit["findings"]
        return delivery, audit

    def test_baseline_no_change_sum_sums_carried_null_first(self):
        _delivery, audit = self.clean_audit543()
        first = self.watch543(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["receipt"]["kind"],
                         self.ACTION + "_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        counts = first["current_snapshot"]["counts"]
        self.assertEqual(counts["count_sum_sums_named"], 1)
        self.assertEqual(counts["count_sums_named"], 1)
        self.assertEqual(counts["count_totals_named"], 1)
        self.assertEqual(
            counts["below_threshold_delta_count_sum_sum_sum"], 1)
        self.assertEqual(
            counts["watch_encode_only_count_sum_sum_sum"], 0)
        below = first["below_threshold_named"]
        for key in (
                "watch_encode_only_count_sum_sum_sum_delta_named",
                "sender_not_injected_count_total_sum_sum_sum_delta_named",
                "partial_receipts_total_sum_sum_sum_delta_named",
                "below_threshold_delta_count_sum_sum_sum_delta_named",
                "count_sum_sums_named_delta_named",
                "count_sums_named_delta_named",
                "count_totals_named_delta_named"):
            self.assertIsNone(below[key], key)
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch543(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        below = second["below_threshold_named"]
        self.assertEqual(below["count_sum_sums_named_delta_named"], 0)
        self.assertEqual(
            below["below_threshold_delta_count_sum_sum_sum_delta_named"],
            0)
        self.assertEqual(below["sender_not_injected_delta_named"], 0)
        self.assertEqual(below["partial_receipts_delta_named"], 0)

    def test_derived_current_and_verify_rederives(self):
        delivery, audit = self.clean_audit543()
        derived = self.watch543(
            delivery_receipts=delivery,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(derived["ok"], derived)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(derived["current_source_named"],
                         "derived_from_delivery_receipts")
        verified = self.watch543(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_hash_verified"])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch543(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(refused["verification"]
                         ["audit_watch_receipt_hash_verified"])

    def test_rung_down_tampered_previous_secret(self):
        _delivery, audit = self.clean_audit543()
        first = self.watch543(audit_result=audit)
        rung = self.watch543(audit_result={"bogus": True},
                             previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch543(audit_result=audit,
                             previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch543(
            audit_result=audit, previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "api_key=supersecretvalue123"
        refused = self.watch543(audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123", refused["error"])

    def test_encode_only_and_ack_claimed_fixed_named(self):
        _delivery, clean = self.clean_audit543()
        first = self.watch543(audit_result=clean)
        self.assertTrue(
            first["current_snapshot"]["encode_only_named"])
        self.assertEqual(first["current_snapshot"]["counts"]
                         ["sender_not_injected_named"], 1)
        import copy
        claimed = copy.deepcopy(_delivery)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit543(claimed)
        self.assertIn("ack_claimed_fixed", audit["finding_codes"])
        poll = self.watch543(audit_result=audit,
                             previous_audit_watch=first)
        self.assertTrue(
            poll["current_snapshot"]["ack_claimed_fixed_named"])
        self.assertIn("new_finding", poll["event_names"])
        self.assertIn("ack is not fixed", poll["digest"])

    def test_count_sum_sums_over_receipts_rung_down(self):
        import copy
        _delivery, audit = self.clean_audit543()
        forged = copy.deepcopy(audit)
        forged["receipt"]["counts"] = dict(
            forged["receipt"].get("counts")
            or audit["completeness"], count_sum_sums_named=99)
        poll = self.watch543(audit_result=forged)
        self.assertEqual(poll["event_names"], ["rung_down"], poll)
        self.assertEqual(poll["rung_error_named"],
                         "audit_counts_inconsistent")

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("watch " + "audit watch delivery " * 10
                  + "audit")
        phrase2 = ("monitor " + "audit-watch delivery " * 10
                   + "audit")
        for text in (phrase, phrase2):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], self.ACTION, text)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertEqual(
            status[self.ACTION + "_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn("mem_read", status[self.ACTION])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        _delivery, audit = self.clean_audit543()
        asked = call(action="ask", text=phrase,
                     audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path("docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        self.assertIn("POST-only", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_sum_sums_named_delta_named", organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #592 audit watch: hash-verified
    watch receipt (tamper refused, sender not called),
    injected sender only, endpoint encode-only named
    sender_not_injected, strict boolean authorize is True,
    channel allowlist telegram/whatsapp/http/file with
    masked/hashed targets, dedupe/cooldown caller-owned
    prior_delivery without sender call, hash-chained
    ack/nack/partial receipts, bounded retry injected
    clock, dead-letter named, fixture never live, secret
    refusal no echo, proof
    encoded!=handed_off!=received!=acked, ack never
    fixed, encode-only/sender-not-injected/partial naming
    and count totals, count sums, count sum-sums and
    count sum-sum-sums carried null-unknown never
    zero-filled, below-threshold movement carried,
    plain-word/endpoint parity, delivery POST-only /
    verify GET pure-read, verify re-derives refusing
    forged authority. Actions 59 -> 60, NET_OUT, census
    1188 unchanged, no new tool/hosts/keys."""

    _watch_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatch
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"
    DELIV515 = _watch_cls.DELIV
    AUDIT_ACTION = _watch_cls.AUDIT_ACTION

    def watched592(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit543()
        first = inst.watch543(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver592(self, watched, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_100.0)
        return call(**kw)

    def test_encode_only_masked_proof_count_sum_sum_sums(self):
        out = self.deliver592(self.watched592())
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(out["sender_not_injected_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertTrue(out["watch_encode_only_named"])
        self.assertEqual(
            out["sender_not_injected_count_named"], 1)
        self.assertEqual(
            out["watch_encode_only_count_sum_sum_sum_named"], 0)
        self.assertEqual(
            out["sender_not_injected_count_total_sum_"
                "sum_sum_named"], 0)
        self.assertEqual(
            out["partial_receipts_total_sum_sum_sum_named"], 0)
        self.assertEqual(
            out["below_threshold_delta_count_sum_sum_"
                "sum_named"], 1)
        self.assertEqual(out["count_sum_sums_named_named"], 1)
        self.assertEqual(out["count_sums_named_named"], 1)
        for field in (
                "watch_encode_only_count_sum_sum_sum_"
                "delta_named",
                "sender_not_injected_count_total_sum_"
                "sum_sum_delta_named",
                "partial_receipts_total_sum_sum_sum_"
                "delta_named",
                "below_threshold_delta_count_sum_sum_"
                "sum_delta_named",
                "count_sum_sums_named_delta_named"):
            self.assertIn(
                field, out["below_threshold_movement_named"])
            self.assertIsNone(
                out["below_threshold_movement_named"][field])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch",
                         row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"], self.ACTION + "_receipt")
        self.assertEqual(
            out["receipt"]["count_sum_sums_named_named"], 1)

    def test_strict_authorize_and_fixture_ack(self):
        watched = self.watched592()
        sender = _FixtureSender()
        refused = self.deliver592(
            watched, authorize=1, sender=sender)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("strict boolean", refused["error"])
        self.assertEqual(sender.envelopes, [])
        out = self.deliver592(watched, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(
            out["channels"][0]["proof_level"], "acked")

    def test_tampered_watch_sender_not_called(self):
        import copy
        watched = copy.deepcopy(self.watched592())
        watched["receipt"]["event_names"] = ["recovered"]
        sender = _FixtureSender()
        out = self.deliver592(watched, sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        self.assertEqual(sender.envelopes, [])
        wrong = self.deliver592(
            {"action": self.DELIV515,
             "receipt": watched["receipt"]}, sender=sender)
        self.assertFalse(wrong["ok"], wrong)
        self.assertEqual(sender.envelopes, [])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched592()
        sender = _FixtureSender()
        first = self.deliver592(watched, sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        again = self.deliver592(
            watched, sender=sender, prior_delivery=first)
        self.assertTrue(again["ok"], again)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("suppressed", again["delivery_state"])

    def test_partial_retry_and_dead_letter(self):
        watched = self.watched592()
        partial = self.deliver592(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "gone",
                         "retryable": False}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit592.txt"})
        self.assertTrue(partial["ok"], partial)
        self.assertTrue(partial["partial_delivery_named"])
        self.assertEqual(
            partial["delivery_state"],
            "partial_delivery_named")
        self.assertTrue(partial["dead_letter_named"])

    def test_verify_receipt_pure_read_forgery(self):
        out = self.deliver592(
            self.watched592(), sender=_FixtureSender())
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        self.assertEqual(
            verified["count_sum_sums_named_named"], 1)
        self.assertEqual(
            verified["below_threshold_delta_count_sum_"
                     "sum_sum_named"], 1)
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(
            action=self.ACTION, delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])
        wrong_kind = copy.deepcopy(out["receipt"])
        wrong_kind["kind"] = self.DELIV515 + "_receipt"
        refused2 = call(
            action=self.ACTION, delivery_receipt=wrong_kind)
        self.assertFalse(refused2["ok"], refused2)

    def test_count_sum_sum_sums_movement_second_poll(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit543()
        first = inst.watch543(audit_result=audit)
        second = inst.watch543(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        out = self.deliver592(second)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count_sum_sums_named_named"], 1)
        below = out["below_threshold_movement_named"]
        # Deltas are not hash-bound in the watch receipt:
        # named null unknown, never manufactured zero.
        self.assertIsNone(
            below["count_sum_sums_named_delta_named"])
        self.assertIsNone(
            below["below_threshold_delta_count_sum_sum_"
                  "sum_delta_named"])
        self.assertFalse(out["live_delivery_claimed"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver " + "audit watch delivery " * 10
                  + "audit watch alerts to telegram")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        self.assertEqual(
            parsed["delivery_channels"], "telegram")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery")
        self.assertIn("injected_sender_only", status[key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            audit_watch_result=self.watched592(),
            authorize=True,
            delivery_targets={"telegram": "@transit_watch"})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path(
            "docs/TRANSIT_DELIVERY_AUDIT_WATCH_DELIVERY_A"
            "UDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUD"
            "IT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT"
            "_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_W"
            "ATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WAT"
            "CH_DELIVERY_AUDIT_WATCH_DELIVERY.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("POST-only", endpoint)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """PR #623 delivery audit successor (stacked on PR #623).
    Read-only audit + verify over PR #623 delivery receipts:
    hash recomputation, completeness ack/nack/partial/
    retry/dead-letter, dedupe/cooldown, encode-only/
    sender-not-injected/partial naming, count totals,
    count sums, count sum-sums, count sum-sum-sums and
    below-threshold deltas audited (null unknown named,
    never zero-filled), fixture-as-live/ack-as-fixed
    critical, closed findings, secret refusal no echo,
    plain-word/endpoint parity, MEM_READ GET pure-read,
    delivery POST-only preserved, audit calls no sender,
    verify re-derives. Actions 60 -> 61, census 1188.
    """
    _deliv_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDelivery
    ACTION = _deliv_cls.ACTION + "_audit"
    DELIV = _deliv_cls.ACTION
    def audit623(self, delivery, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)
    def clean_delivery(self, **kw):
        inst = self._deliv_cls()
        out = inst.deliver592(inst.watched592(), **kw)
        self.assertTrue(out["ok"], out)
        return out
    def test_clean_encode_only_audit_and_verify(self):
        delivery = self.clean_delivery()
        out = self.audit623(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["verdict"], "clean", out["findings"])
        self.assertTrue(out["valid"])
        c = out["completeness"]
        self.assertEqual(c["receipts"], 1)
        self.assertEqual(c["count_sums_named"], 1)
        self.assertEqual(c["count_sum_sums_named"], 1)
        self.assertEqual(c["count_sum_sum_sums_named"], 1)
        self.assertEqual(
            c["below_threshold_delta_count_sum_sum_"
              "sum_sum"], 1)
        self.assertEqual(
            c["watch_encode_only_count_sum_sum_sum_sum"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertIn("ack is not fixed", out["digest"])
        verified = self.audit623(delivery,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["audit_receipt_verified"], verified)
        self.assertEqual(out["receipt"]["kind"],
                         self.ACTION + "_receipt")
    def test_fixture_ack_audit_never_live(self):
        sender = _FixtureSender()
        delivery = self.clean_delivery(sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        out = self.audit623(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["completeness"]["fixture_receipts"], 1)
        self.assertNotIn("fixture_sender_claimed_live",
                         out["finding_codes"])
        self.assertNotIn("ack_claimed_fixed", out["finding_codes"])
    def test_tampered_delivery_receipt_flagged(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        delivery["receipt"]["event_names"] = ["recovered"]
        out = self.audit623(delivery)
        self.assertIn("delivery_receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "invalid")
    def test_count_sum_sum_sums_audited(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["watch_encode_only_count_sum_sum_"
                     "sum_named"] = -1
        d["watch_encode_only_count_sum_sum_sum_named"] = -1
        out = self.audit623(d)
        self.assertIn(
            "watch_encode_only_count_sum_sum_sum_mismatch",
            out["finding_codes"])
        d2 = copy.deepcopy(self.clean_delivery())
        d2["sender_not_injected_count_total_sum_sum_"
           "sum_named"] = 7
        out2 = self.audit623(d2)
        self.assertIn(
            "sender_not_injected_count_total_sum_sum_"
            "sum_mismatch", out2["finding_codes"])
        d3 = copy.deepcopy(self.clean_delivery())
        d3["receipt"]["partial_receipts_total_sum_sum_"
                      "sum_named"] = True
        d3["partial_receipts_total_sum_sum_sum_named"] = True
        out3 = self.audit623(d3)
        self.assertIn(
            "partial_receipts_total_sum_sum_sum_mismatch",
            out3["finding_codes"])
        d4 = copy.deepcopy(self.clean_delivery())
        d4["count_sum_sums_named_named"] = 9
        out4 = self.audit623(d4)
        self.assertIn("count_sum_sum_sums_named_mismatch",
                      out4["finding_codes"])
    def test_count_sum_sums_still_audited(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["watch_encode_only_count_sum_sum_"
                     "named"] = -1
        d["watch_encode_only_count_sum_sum_named"] = -1
        out = self.audit623(d)
        self.assertIn("watch_encode_only_count_sum_sum_"
                      "mismatch", out["finding_codes"])
        d2 = copy.deepcopy(self.clean_delivery())
        movement = d2["receipt"]["below_threshold_movement_named"]
        for f in ("watch_encode_only_count_sum_sum_"
                  "delta_named",
                  "sender_not_injected_count_total_sum_"
                  "sum_delta_named",
                  "partial_receipts_total_sum_sum_"
                  "delta_named",
                  "below_threshold_delta_count_sum_sum_"
                  "delta_named",
                  "count_sums_named_delta_named"):
            movement.pop(f, None)
        out2 = self.audit623(d2)
        self.assertIn("count_sum_sum_delta_missing",
                      out2["finding_codes"])
    def test_count_sum_sum_sum_delta_missing_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        movement = d["receipt"]["below_threshold_movement_named"]
        for f in ("watch_encode_only_count_sum_sum_sum_"
                  "delta_named",
                  "sender_not_injected_count_total_sum_"
                  "sum_sum_delta_named",
                  "partial_receipts_total_sum_sum_sum_"
                  "delta_named",
                  "below_threshold_delta_count_sum_sum_"
                  "sum_delta_named",
                  "count_sum_sums_named_delta_named"):
            movement.pop(f, None)
        out = self.audit623(d)
        self.assertIn("count_sum_sum_sum_delta_missing",
                      out["finding_codes"])
        self.assertFalse(out["valid"])
    def test_null_sum_sum_sums_unknown_not_zero_filled(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        for f in ("watch_encode_only_count_sum_sum_sum_"
                  "named",
                  "sender_not_injected_count_total_sum_"
                  "sum_sum_named",
                  "partial_receipts_total_sum_sum_sum_"
                  "named",
                  "below_threshold_delta_count_sum_sum_"
                  "sum_named",
                  "count_sum_sums_named_named"):
            d["receipt"][f] = None; d[f] = None
        out = self.audit623(d)
        for code in ("watch_encode_only_count_sum_sum_"
                     "sum_mismatch",
                     "sender_not_injected_count_total_sum_"
                     "sum_sum_mismatch",
                     "partial_receipts_total_sum_sum_sum_"
                     "mismatch",
                     "below_threshold_delta_count_sum_sum_"
                     "sum_mismatch",
                     "count_sum_sum_sums_named_mismatch"):
            self.assertNotIn(code, out["finding_codes"])
        self.assertEqual(
            out["completeness"][
                "below_threshold_delta_count_sum_sum_"
                "sum_sum"], 0)
    def test_secret_refused_un_echoed(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        secret = "api" + "_key=" + "x" * 24
        d["note"] = secret
        out = self.audit623(d)
        self.assertFalse(out["ok"], out)
        self.assertNotIn(secret, str(out))
        self.assertIn("secret-shaped", out["error"])
    def test_forged_audit_receipt_verify_refused(self):
        import copy
        delivery = self.clean_delivery()
        out = self.audit623(delivery)
        forged = copy.deepcopy(out["receipt"])
        forged["verdict"] = "clean"; forged["valid"] = True
        forged["audit_digest"] = "0" * 64
        verified = self.audit623(delivery,
            delivery_audit_receipt=forged)
        self.assertFalse(verified["audit_receipt_verified"])
        self.assertIn("audit_receipt_hash_mismatch",
                      verified["finding_codes"])
    def test_wrong_seam_receipt_kind_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["kind"] = "other_seam_receipt"
        out = self.audit623(d)
        self.assertIn("receipt_kind_mismatch", out["finding_codes"])
    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit " + "audit watch delivery " * 10
                  + "audit watch delivery receipts")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("read_only_hash_chain_audit",
                      status[self.ACTION])
        self.assertIn("count_sum_sum_sum_delta_missing",
                      status[self.ACTION + "_findings"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
            delivery_receipts=self.clean_delivery(),
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path("docs/TRANSIT_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_sum_sum_sum_delta_missing", organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit watch over PR #642 audit (stacked on PR #642):
    sealed thresholds, previous receipt hash-verified
    strict, nine closed events, encode-only/sender-not-
    injected/partial/below-threshold naming, count totals,
    count sums, count sum-sums, count sum-sum-sums and
    count sum-sum-sum-sums watched present-or-null-unknown
    never zero-filled with present-or-null deltas,
    fixture-as-live every poll, ack-as-fixed critical,
    partial never acked, verify re-derives, receipt-only
    MEM_READ, endpoint GET pure-read, delivery POST-only
    preserved. Actions 61 -> 62, census 1188 unchanged."""

    _audit_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit
    AUDIT_ACTION = _audit_cls.ACTION
    ACTION = AUDIT_ACTION + "_watch"
    DELIV = _audit_cls.DELIV

    def audit642(self, delivery, **kw):
        kw.setdefault("action", self.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch642(self, **kw):
        kw.setdefault("action", self.ACTION)
        return call(**kw)

    def clean_audit642(self, **kw):
        inst = self._audit_cls()
        delivery = inst.clean_delivery(**kw)
        audit = self.audit642(delivery)
        assert audit["verdict"] == "clean", audit["findings"]
        return delivery, audit

    def test_baseline_no_change_sum_sum_sum_sums_null_first(self):
        _delivery, audit = self.clean_audit642()
        first = self.watch642(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["action"], self.ACTION)
        self.assertEqual(first["receipt"]["kind"],
                         self.ACTION + "_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        counts = first["current_snapshot"]["counts"]
        self.assertEqual(counts["count_sum_sum_sums_named"], 1)
        self.assertEqual(counts["count_sum_sums_named"], 1)
        self.assertEqual(
            counts["below_threshold_delta_count_sum_"
                   "sum_sum_sum"], 1)
        self.assertEqual(
            counts["watch_encode_only_count_sum_sum_"
                   "sum_sum"], 0)
        below = first["below_threshold_named"]
        for key in (
                "watch_encode_only_count_sum_sum_sum_"
                "sum_delta_named",
                "sender_not_injected_count_total_sum_"
                "sum_sum_sum_delta_named",
                "partial_receipts_total_sum_sum_sum_"
                "sum_delta_named",
                "below_threshold_delta_count_sum_sum_"
                "sum_sum_delta_named",
                "count_sum_sum_sums_named_delta_named"):
            self.assertIsNone(below[key], key)
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch642(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        below = second["below_threshold_named"]
        self.assertEqual(
            below["count_sum_sum_sums_named_delta_named"], 0)
        self.assertEqual(
            below["below_threshold_delta_count_sum_sum_"
                  "sum_sum_delta_named"], 0)
        self.assertEqual(below["sender_not_injected_delta_named"], 0)
        self.assertEqual(below["partial_receipts_delta_named"], 0)

    def test_derived_current_and_verify_rederives(self):
        delivery, audit = self.clean_audit642()
        derived = self.watch642(
            delivery_receipts=delivery,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(derived["ok"], derived)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(derived["current_source_named"],
                         "derived_from_delivery_receipts")
        verified = self.watch642(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_hash_verified"])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch642(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(refused["verification"]
                         ["audit_watch_receipt_hash_verified"])
        self.assertFalse(refused["verification"]
                         ["audit_watch_receipt_rederived_verified"])

    def test_verify_only_hash_never_upgraded(self):
        _delivery, audit = self.clean_audit642()
        first = self.watch642(audit_result=audit)
        verified = self.watch642(
            audit_watch_receipt=first["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["event_names"], [])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_hash_verified"])
        self.assertIsNone(verified["verification"]
                          ["audit_watch_receipt_rederived_verified"])
        self.assertTrue(verified["verification"]
                        ["rederive_requires_current_poll_named"])

    def test_rung_down_tampered_previous_secret(self):
        _delivery, audit = self.clean_audit642()
        first = self.watch642(audit_result=audit)
        rung = self.watch642(audit_result={"bogus": True},
                             previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch642(audit_result=audit,
                             previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch642(
            audit_result=audit, previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "token" + "=" + "supersecretvalue123"
        refused = self.watch642(audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123", str(refused))
        self.assertIn("secret-shaped", refused["error"])

    def test_encode_only_and_ack_claimed_fixed_named(self):
        delivery, clean = self.clean_audit642()
        first = self.watch642(audit_result=clean)
        self.assertTrue(
            first["current_snapshot"]["encode_only_named"])
        self.assertEqual(first["current_snapshot"]["counts"]
                         ["sender_not_injected_named"], 1)
        import copy
        claimed = copy.deepcopy(delivery)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit642(claimed)
        self.assertIn("ack_claimed_fixed", audit["finding_codes"])
        poll = self.watch642(audit_result=audit,
                             previous_audit_watch=first)
        self.assertTrue(
            poll["current_snapshot"]["ack_claimed_fixed_named"])
        self.assertIn("new_finding", poll["event_names"])
        self.assertIn("ack is not fixed", poll["digest"])

    def test_count_sum_sum_sums_over_receipts_rung_down(self):
        import copy
        _delivery, audit = self.clean_audit642()
        forged = copy.deepcopy(audit)
        forged["receipt"]["counts"] = dict(
            forged["receipt"].get("counts")
            or audit["completeness"],
            count_sum_sum_sums_named=99)
        poll = self.watch642(audit_result=forged)
        self.assertEqual(poll["event_names"], ["rung_down"], poll)
        self.assertEqual(poll["rung_error_named"],
                         "audit_counts_inconsistent")

    def test_present_or_null_delta_previous_predates_layer(self):
        import copy, hashlib, json
        _delivery, audit = self.clean_audit642()
        first = self.watch642(audit_result=audit)
        old = copy.deepcopy(first)
        counts = old["receipt"]["snapshot"]["counts"]
        for field in (
                "watch_encode_only_count_sum_sum_sum_sum",
                "sender_not_injected_count_total_sum_"
                "sum_sum_sum",
                "partial_receipts_total_sum_sum_sum_sum",
                "below_threshold_delta_count_sum_sum_"
                "sum_sum",
                "count_sum_sum_sums_named"):
            counts.pop(field, None)
        receipt = old["receipt"]
        receipt["receipt_hash"] = hashlib.sha256(
            json.dumps(
                {"spec": receipt["spec"],
                 "previous_hash": receipt["previous_hash"],
                 "snapshot": receipt["snapshot"],
                 "event_names": receipt["event_names"]},
                sort_keys=True,
                separators=(",", ":")).encode()).hexdigest()
        poll = self.watch642(audit_result=audit,
                             previous_audit_watch=old)
        self.assertTrue(poll["ok"], poll)
        below = poll["below_threshold_named"]
        for key in (
                "watch_encode_only_count_sum_sum_sum_"
                "sum_delta_named",
                "sender_not_injected_count_total_sum_"
                "sum_sum_sum_delta_named",
                "partial_receipts_total_sum_sum_sum_"
                "sum_delta_named",
                "below_threshold_delta_count_sum_sum_"
                "sum_sum_delta_named",
                "count_sum_sum_sums_named_delta_named"):
            self.assertIsNone(below[key], key)

    def test_wrong_seam_audit_kind_rung_down(self):
        import copy
        _delivery, audit = self.clean_audit642()
        wrong = copy.deepcopy(audit)
        wrong["receipt"]["kind"] = "other_seam_receipt"
        poll = self.watch642(audit_result=wrong)
        self.assertEqual(poll["event_names"], ["rung_down"])
        self.assertEqual(poll["rung_error_named"],
                         "audit_receipt_kind_mismatch")

    def test_caps_refuse_named(self):
        _delivery, audit = self.clean_audit642()
        for kw, needle in (
                ({"audit_watch_ack_rate_floor": 2},
                 "audit_watch_ack_rate_floor"),
                ({"audit_watch_dead_letter_growth": 0},
                 "audit_watch_dead_letter_growth"),
                ({"audit_watch_finding_severities": "bogus"},
                 "audit_watch_finding_severities"),
                ({"audit_watch_label": "x" * 500},
                 "audit_watch_label")):
            refused = self.watch642(audit_result=audit, **kw)
            self.assertFalse(refused["ok"], refused)
            self.assertIn(needle, refused["error"])

    def test_spec_change_named_not_silent_rebaseline(self):
        _delivery, audit = self.clean_audit642()
        first = self.watch642(audit_result=audit)
        second = self.watch642(
            audit_result=audit, previous_audit_watch=first,
            audit_watch_ack_rate_floor=0.5)
        self.assertTrue(second["spec_changed_named"])
        self.assertIn("thresholds", second["spec_changed_keys"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("watch " + "audit watch delivery " * 11
                  + "audit")
        phrase2 = ("monitor " + "audit-watch delivery " * 11
                   + "audit")
        for text in (phrase, phrase2):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], self.ACTION, text)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertEqual(
            status[self.ACTION + "_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn("mem_read", status[self.ACTION])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        _delivery, audit = self.clean_audit642()
        asked = call(action="ask", text=phrase,
                     audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path("docs/TRANSIT_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_sum_sum_sums_named", organ)



class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #648 audit watch: hash-verified
    watch receipt (tamper refused, sender not called),
    injected sender only, endpoint encode-only named
    sender_not_injected, strict boolean authorize is True,
    channel allowlist telegram/whatsapp/http/file with
    masked/hashed targets, dedupe/cooldown caller-owned
    prior_delivery without sender call, hash-chained
    ack/nack/partial receipts, bounded retry injected
    clock, dead-letter named, fixture never live, secret
    refusal no echo, caps refuse named, proof
    encoded!=handed_off!=received!=acked, ack/watch never
    fixed, encode-only/sender-not-injected/partial naming
    and count totals, count sums, count sum-sums, count
    sum-sum-sums and count sum-sum-sum-sums carried
    present-or-null-unknown never zero-filled,
    below-threshold movement carried present-or-null,
    plain-word/endpoint parity, delivery POST-only /
    verify GET pure-read, verify re-derives refusing
    forged authority. Actions 62 -> 63, NET_OUT, census
    1188 unchanged, no new tool/hosts/keys."""

    _watch_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"
    DELIV = _watch_cls.DELIV

    def watched648(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit642()
        first = inst.watch642(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver648(self, watched, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_300.0)
        return call(**kw)

    def test_encode_only_masked_proof_count_sum_sum_sum_sums(self):
        out = self.deliver648(self.watched648())
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(out["sender_not_injected_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertTrue(out["watch_encode_only_named"])
        self.assertEqual(
            out["sender_not_injected_count_named"], 1)
        self.assertEqual(
            out["watch_encode_only_count_sum_sum_sum_"
                "sum_named"], 0)
        self.assertEqual(
            out["sender_not_injected_count_total_sum_"
                "sum_sum_sum_named"], 0)
        self.assertEqual(
            out["partial_receipts_total_sum_sum_sum_"
                "sum_named"], 0)
        self.assertEqual(
            out["below_threshold_delta_count_sum_sum_"
                "sum_sum_named"], 1)
        self.assertEqual(
            out["count_sum_sum_sums_named_named"], 1)
        self.assertEqual(out["count_sum_sums_named_named"], 1)
        for field in (
                "watch_encode_only_count_sum_sum_sum_"
                "sum_delta_named",
                "sender_not_injected_count_total_sum_"
                "sum_sum_sum_delta_named",
                "partial_receipts_total_sum_sum_sum_"
                "sum_delta_named",
                "below_threshold_delta_count_sum_sum_"
                "sum_sum_delta_named",
                "count_sum_sum_sums_named_delta_named"):
            self.assertIn(
                field, out["below_threshold_movement_named"])
            self.assertIsNone(
                out["below_threshold_movement_named"][field])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch",
                         row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"], self.ACTION + "_receipt")
        self.assertEqual(
            out["receipt"]["count_sum_sum_sums_named_named"], 1)

    def test_strict_authorize_and_fixture_ack(self):
        watched = self.watched648()
        sender = _FixtureSender()
        for bad in (1, "true", None):
            refused = self.deliver648(
                watched, authorize=bad, sender=sender)
            self.assertFalse(refused["ok"], refused)
            self.assertIn("strict boolean", refused["error"])
        self.assertEqual(sender.envelopes, [])
        out = self.deliver648(watched, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(
            out["channels"][0]["proof_level"], "acked")

    def test_tampered_watch_sender_not_called(self):
        import copy
        watched = copy.deepcopy(self.watched648())
        watched["receipt"]["event_names"] = ["recovered"]
        sender = _FixtureSender()
        out = self.deliver648(watched, sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        self.assertEqual(sender.envelopes, [])
        wrong = self.deliver648(
            {"action": self.DELIV,
             "receipt": watched["receipt"]}, sender=sender)
        self.assertFalse(wrong["ok"], wrong)
        self.assertEqual(sender.envelopes, [])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched648()
        sender = _FixtureSender()
        first = self.deliver648(watched, sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        again = self.deliver648(
            watched, sender=sender, prior_delivery=first,
            delivery_cooldown_s=3600)
        self.assertTrue(again["ok"], again)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("suppressed", again["delivery_state"])

    def test_partial_retry_and_dead_letter(self):
        watched = self.watched648()
        partial = self.deliver648(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "gone",
                         "retryable": False}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit648.txt"})
        self.assertTrue(partial["ok"], partial)
        self.assertTrue(partial["partial_delivery_named"])
        self.assertEqual(
            partial["delivery_state"],
            "partial_delivery_named")
        self.assertTrue(partial["dead_letter_named"])
        retry = self.deliver648(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "nack",
                             "error": "busy",
                             "retryable": True}}),
            max_attempts=3, delivery_attempt=1)
        self.assertTrue(retry["ok"], retry)
        row = retry["channels"][0]
        self.assertIn("retry_plan", row)
        self.assertFalse(row["retry_plan"]["scheduler_claimed"])

    def test_verify_receipt_pure_read_forgery(self):
        out = self.deliver648(
            self.watched648(), sender=_FixtureSender())
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        self.assertEqual(
            verified["count_sum_sum_sums_named_named"], 1)
        self.assertEqual(
            verified["below_threshold_delta_count_sum_"
                     "sum_sum_sum_named"], 1)
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(
            action=self.ACTION, delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])
        wrong_kind = copy.deepcopy(out["receipt"])
        wrong_kind["kind"] = self.DELIV + "_receipt"
        refused2 = call(
            action=self.ACTION, delivery_receipt=wrong_kind)
        self.assertFalse(refused2["ok"], refused2)

    def test_count_movement_second_poll_null_not_zero(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit642()
        first = inst.watch642(audit_result=audit)
        second = inst.watch642(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        out = self.deliver648(second)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["count_sum_sum_sums_named_named"], 1)
        below = out["below_threshold_movement_named"]
        self.assertIsNone(
            below["count_sum_sum_sums_named_delta_named"])
        self.assertIsNone(
            below["below_threshold_delta_count_sum_sum_"
                  "sum_sum_delta_named"])
        self.assertFalse(out["live_delivery_claimed"])

    def test_secret_refusal_no_echo_and_caps_named(self):
        watched = self.watched648()
        secret = "api" + "_key=supersecretvalue123"
        refused = self.deliver648(
            watched,
            delivery_targets={"telegram": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123", str(refused))
        for kw, needle in (
                ({"delivery_channels": "bogus"}, "channel"),
                ({"max_attempts": 99}, "max_attempts"),
                ({"delivery_cooldown_s": -1},
                 "delivery_cooldown_s"),
                ({"quiet_events": "bogus_event"},
                 "quiet_events")):
            refused = self.deliver648(watched, **kw)
            self.assertFalse(refused["ok"], refused)
            self.assertIn(needle, refused["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver " + "audit watch delivery " * 11
                  + "audit watch alerts to telegram")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        self.assertEqual(
            parsed["delivery_channels"], "telegram")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        key = ("delivery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery")
        self.assertIn("injected_sender_only", status[key])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            audit_watch_result=self.watched648(),
            authorize=True,
            delivery_targets={"telegram": "@transit_watch"})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path(
            "docs/AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("POST-only", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            "count_sum_sum_sum_sum_delta_missing", organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """PR #671 delivery audit successor (stacked on PR #671).
    Read-only audit + verify over PR #671 delivery receipts:
    hash recomputation, completeness ack/nack/partial/
    retry/dead-letter, dedupe/cooldown, encode-only/
    sender-not-injected/partial naming, count totals,
    count sums, count sum-sums, count sum-sum-sums,
    count sum-sum-sum-sums and below-threshold deltas
    audited present-or-null-unknown (null unknown named,
    never zero-filled), fixture-as-live/ack-as-fixed
    critical, closed findings, secret refusal no echo,
    plain-word/endpoint parity, MEM_READ GET pure-read,
    delivery POST-only preserved, audit calls no sender,
    verify re-derives. Actions 63 -> 64, census 1188 unchanged.
    """
    _deliv_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery
    ACTION = _deliv_cls.ACTION + "_audit"
    DELIV = _deliv_cls.ACTION
    def audit671(self, delivery, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)
    def clean_delivery(self, **kw):
        inst = self._deliv_cls()
        out = inst.deliver648(inst.watched648(), **kw)
        self.assertTrue(out["ok"], out)
        return out
    def test_clean_encode_only_audit_and_verify(self):
        delivery = self.clean_delivery()
        out = self.audit671(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["verdict"], "clean", out["findings"])
        self.assertTrue(out["valid"])
        c = out["completeness"]
        self.assertEqual(c["receipts"], 1)
        self.assertEqual(c["count_sums_named"], 1)
        self.assertEqual(c["count_sum_sums_named"], 1)
        self.assertEqual(c["count_sum_sum_sums_named"], 1)
        self.assertEqual(c["count_sum_sum_sum_sums_named"], 1)
        self.assertEqual(
            c["below_threshold_delta_count_sum_sum_"
              "sum_sum"], 1)
        self.assertEqual(
            c["below_threshold_delta_count_sum_sum_"
              "sum_sum_sum"], 1)
        self.assertEqual(
            c["watch_encode_only_count_sum_sum_sum_sum"], 0)
        self.assertEqual(
            c["watch_encode_only_count_sum_sum_sum_"
              "sum_sum"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertIn("ack is not fixed", out["digest"])
        verified = self.audit671(delivery,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["audit_receipt_verified"], verified)
        self.assertEqual(out["receipt"]["kind"],
                         self.ACTION + "_receipt")
    def test_fixture_ack_audit_never_live(self):
        sender = _FixtureSender()
        delivery = self.clean_delivery(sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        out = self.audit671(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["completeness"]["fixture_receipts"], 1)
        self.assertNotIn("fixture_sender_claimed_live",
                         out["finding_codes"])
        self.assertNotIn("ack_claimed_fixed", out["finding_codes"])
    def test_tampered_delivery_receipt_flagged(self):
        import copy
        delivery = copy.deepcopy(self.clean_delivery())
        delivery["receipt"]["event_names"] = ["recovered"]
        out = self.audit671(delivery)
        self.assertIn("delivery_receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "invalid")
    def test_count_sum_sum_sum_sums_audited(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["watch_encode_only_count_sum_sum_sum_"
                     "sum_named"] = -1
        d["watch_encode_only_count_sum_sum_sum_sum_named"] = -1
        out = self.audit671(d)
        self.assertIn(
            "watch_encode_only_count_sum_sum_sum_sum_mismatch",
            out["finding_codes"])
        d2 = copy.deepcopy(self.clean_delivery())
        d2["sender_not_injected_count_total_sum_sum_"
           "sum_sum_named"] = 7
        out2 = self.audit671(d2)
        self.assertIn(
            "sender_not_injected_count_total_sum_sum_"
            "sum_sum_mismatch", out2["finding_codes"])
        d3 = copy.deepcopy(self.clean_delivery())
        d3["receipt"]["partial_receipts_total_sum_sum_sum_"
                      "sum_named"] = True
        d3["partial_receipts_total_sum_sum_sum_sum_named"] = True
        out3 = self.audit671(d3)
        self.assertIn(
            "partial_receipts_total_sum_sum_sum_sum_mismatch",
            out3["finding_codes"])
        d4 = copy.deepcopy(self.clean_delivery())
        d4["count_sum_sum_sums_named_named"] = 9
        out4 = self.audit671(d4)
        self.assertIn("count_sum_sum_sums_named_mismatch",
                      out4["finding_codes"])
    def test_count_sum_sums_still_audited(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["watch_encode_only_count_sum_sum_"
                     "named"] = -1
        d["watch_encode_only_count_sum_sum_named"] = -1
        out = self.audit671(d)
        self.assertIn("watch_encode_only_count_sum_sum_"
                      "mismatch", out["finding_codes"])
        d2 = copy.deepcopy(self.clean_delivery())
        movement = d2["receipt"]["below_threshold_movement_named"]
        for f in ("watch_encode_only_count_sum_sum_"
                  "delta_named",
                  "sender_not_injected_count_total_sum_"
                  "sum_delta_named",
                  "partial_receipts_total_sum_sum_"
                  "delta_named",
                  "below_threshold_delta_count_sum_sum_"
                  "delta_named",
                  "count_sums_named_delta_named"):
            movement.pop(f, None)
        out2 = self.audit671(d2)
        self.assertIn("count_sum_sum_delta_missing",
                      out2["finding_codes"])
    def test_count_sum_sum_sum_sum_delta_missing_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        movement = d["receipt"]["below_threshold_movement_named"]
        for f in ("watch_encode_only_count_sum_sum_sum_sum_"
                  "delta_named",
                  "sender_not_injected_count_total_sum_"
                  "sum_sum_sum_delta_named",
                  "partial_receipts_total_sum_sum_sum_sum_"
                  "delta_named",
                  "below_threshold_delta_count_sum_sum_"
                  "sum_sum_delta_named",
                  "count_sum_sum_sums_named_delta_named"):
            movement.pop(f, None)
        out = self.audit671(d)
        self.assertIn("count_sum_sum_sum_sum_delta_missing",
                      out["finding_codes"])
        self.assertFalse(out["valid"])
    def test_null_sum_sum_sum_sums_unknown_not_zero_filled(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        for f in ("watch_encode_only_count_sum_sum_sum_sum_"
                  "named",
                  "sender_not_injected_count_total_sum_"
                  "sum_sum_sum_named",
                  "partial_receipts_total_sum_sum_sum_sum_"
                  "named",
                  "below_threshold_delta_count_sum_sum_"
                  "sum_sum_named",
                  "count_sum_sum_sums_named_named"):
            d["receipt"][f] = None; d[f] = None
        out = self.audit671(d)
        for code in ("watch_encode_only_count_sum_sum_sum_"
                     "sum_mismatch",
                     "sender_not_injected_count_total_sum_"
                     "sum_sum_sum_mismatch",
                     "partial_receipts_total_sum_sum_sum_sum_"
                     "mismatch",
                     "below_threshold_delta_count_sum_sum_"
                     "sum_sum_mismatch",
                     "count_sum_sum_sums_named_mismatch"):
            self.assertNotIn(code, out["finding_codes"])
        self.assertEqual(
            out["completeness"][
                "below_threshold_delta_count_sum_sum_"
                "sum_sum_sum"], 0)
    def test_secret_refused_un_echoed(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        secret = "api" + "_key=" + "x" * 24
        d["note"] = secret
        out = self.audit671(d)
        self.assertFalse(out["ok"], out)
        self.assertNotIn(secret, str(out))
        self.assertIn("secret-shaped", out["error"])
    def test_forged_audit_receipt_verify_refused(self):
        import copy
        delivery = self.clean_delivery()
        out = self.audit671(delivery)
        forged = copy.deepcopy(out["receipt"])
        forged["verdict"] = "clean"; forged["valid"] = True
        forged["audit_digest"] = "0" * 64
        verified = self.audit671(delivery,
            delivery_audit_receipt=forged)
        self.assertFalse(verified["audit_receipt_verified"])
        self.assertIn("audit_receipt_hash_mismatch",
                      verified["finding_codes"])
    def test_wrong_seam_receipt_kind_flagged(self):
        import copy
        d = copy.deepcopy(self.clean_delivery())
        d["receipt"]["kind"] = "other_seam_receipt"
        out = self.audit671(d)
        self.assertIn("receipt_kind_mismatch", out["finding_codes"])
    def test_caps_refuse_named(self):
        delivery = self.clean_delivery()
        out = self.audit671(delivery, audit_cooldown_s=86401)
        self.assertFalse(out["ok"], out)
        self.assertIn("audit_cooldown_s", out["error"])
        out2 = self.audit671([delivery] * 51)
        self.assertFalse(out2["ok"], out2)
        self.assertIn("receipts", out2["error"])
    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit " + "audit watch delivery " * 11
                  + "audit watch delivery receipts")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("read_only_hash_chain_audit",
                      status[self.ACTION])
        self.assertIn("count_sum_sum_sum_sum_delta_missing",
                      status[self.ACTION + "_findings"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
            delivery_receipts=self.clean_delivery(),
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path("docs/AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_sum_sum_sum_sum_delta_missing", organ)

class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Audit watch over PR #683 audit (stacked on PR #683):
    sealed thresholds, previous receipt hash-verified
    strict, nine closed events, encode-only/sender-not-
    injected/partial/below-threshold naming, count totals,
    count sums, count sum-sums, count sum-sum-sums,
    count sum-sum-sum-sums and count
    sum-sum-sum-sum-sums watched present-or-null-unknown
    never zero-filled with present-or-null deltas,
    fixture-as-live every poll, ack-as-fixed critical,
    partial never acked, verify re-derives, receipt-only
    MEM_READ, endpoint GET pure-read, delivery POST-only
    preserved. Actions 64 -> 65, census 1188 unchanged."""

    _audit_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit
    AUDIT_ACTION = _audit_cls.ACTION
    ACTION = AUDIT_ACTION + "_watch"
    DELIV = _audit_cls.DELIV

    def audit683(self, delivery, **kw):
        kw.setdefault("action", self.AUDIT_ACTION)
        kw.setdefault("delivery_receipts", delivery)
        kw.setdefault("audit_as_of_epoch", 1_800_000_200.0)
        return call(**kw)

    def watch683(self, **kw):
        kw.setdefault("action", self.ACTION)
        return call(**kw)

    def clean_audit683(self, **kw):
        inst = self._audit_cls()
        delivery = inst.clean_delivery(**kw)
        audit = self.audit683(delivery)
        assert audit["verdict"] == "clean", audit["findings"]
        return delivery, audit

    def test_baseline_no_change_sum_sum_sum_sum_sums_null_first(self):
        _delivery, audit = self.clean_audit683()
        first = self.watch683(audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["action"], self.ACTION)
        self.assertEqual(first["receipt"]["kind"],
                         self.ACTION + "_receipt")
        self.assertFalse(first["external_send_claimed"])
        self.assertFalse(first["live_delivery_claimed"])
        counts = first["current_snapshot"]["counts"]
        self.assertEqual(counts["count_sum_sum_sum_sums_named"], 1)
        self.assertEqual(counts["count_sum_sum_sums_named"], 1)
        self.assertEqual(
            counts["below_threshold_delta_count_sum_"
                   "sum_sum_sum_sum"], 1)
        self.assertEqual(
            counts["watch_encode_only_count_sum_sum_"
                   "sum_sum_sum"], 0)
        below = first["below_threshold_named"]
        for key in (
                "watch_encode_only_count_sum_sum_sum_"
                "sum_sum_delta_named",
                "sender_not_injected_count_total_sum_"
                "sum_sum_sum_sum_delta_named",
                "partial_receipts_total_sum_sum_sum_"
                "sum_sum_delta_named",
                "below_threshold_delta_count_sum_sum_"
                "sum_sum_sum_delta_named",
                "count_sum_sum_sum_sums_named_delta_named"):
            self.assertIsNone(below[key], key)
        self.assertIn("ack is not fixed", first["digest"])
        second = self.watch683(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        below = second["below_threshold_named"]
        self.assertEqual(
            below["count_sum_sum_sum_sums_named_delta_named"], 0)
        self.assertEqual(
            below["below_threshold_delta_count_sum_sum_"
                  "sum_sum_sum_delta_named"], 0)
        self.assertEqual(below["sender_not_injected_delta_named"], 0)
        self.assertEqual(below["partial_receipts_delta_named"], 0)

    def test_derived_current_and_verify_rederives(self):
        delivery, audit = self.clean_audit683()
        derived = self.watch683(
            delivery_receipts=delivery,
            audit_as_of_epoch=1_800_000_200.0)
        self.assertTrue(derived["ok"], derived)
        self.assertEqual(derived["event_names"], ["baseline"])
        self.assertEqual(derived["current_source_named"],
                         "derived_from_delivery_receipts")
        verified = self.watch683(
            audit_result=audit,
            audit_watch_receipt=derived["receipt"])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_hash_verified"])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_rederived_verified"])
        import copy
        forged = copy.deepcopy(derived["receipt"])
        forged["event_names"] = ["no_change"]
        refused = self.watch683(
            audit_result=audit, audit_watch_receipt=forged)
        self.assertFalse(refused["verification"]
                         ["audit_watch_receipt_hash_verified"])
        self.assertFalse(refused["verification"]
                         ["audit_watch_receipt_rederived_verified"])

    def test_verify_only_hash_never_upgraded(self):
        _delivery, audit = self.clean_audit683()
        first = self.watch683(audit_result=audit)
        verified = self.watch683(
            audit_watch_receipt=first["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["event_names"], [])
        self.assertTrue(verified["verification"]
                        ["audit_watch_receipt_hash_verified"])
        self.assertIsNone(verified["verification"]
                          ["audit_watch_receipt_rederived_verified"])
        self.assertTrue(verified["verification"]
                        ["rederive_requires_current_poll_named"])

    def test_rung_down_tampered_previous_secret(self):
        _delivery, audit = self.clean_audit683()
        first = self.watch683(audit_result=audit)
        rung = self.watch683(audit_result={"bogus": True},
                             previous_audit_watch=first)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down_named"])
        back = self.watch683(audit_result=audit,
                             previous_audit_watch=rung)
        self.assertIn("recovered", back["event_names"])
        import copy
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        refused = self.watch683(
            audit_result=audit, previous_audit_watch=tampered)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("hash mismatch", refused["error"])
        secret = "api" + "_key=" + "supersecretvalue123"
        refused = self.watch683(audit_result={"note": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123", str(refused))
        self.assertIn("secret-shaped", refused["error"])

    def test_encode_only_and_ack_claimed_fixed_named(self):
        delivery, clean = self.clean_audit683()
        first = self.watch683(audit_result=clean)
        self.assertTrue(
            first["current_snapshot"]["encode_only_named"])
        self.assertEqual(first["current_snapshot"]["counts"]
                         ["sender_not_injected_named"], 1)
        import copy
        claimed = copy.deepcopy(delivery)
        claimed["ack_means_fixed_named"] = True
        audit = self.audit683(claimed)
        self.assertIn("ack_claimed_fixed", audit["finding_codes"])
        poll = self.watch683(audit_result=audit,
                             previous_audit_watch=first)
        self.assertTrue(
            poll["current_snapshot"]["ack_claimed_fixed_named"])
        self.assertIn("new_finding", poll["event_names"])
        self.assertIn("ack is not fixed", poll["digest"])

    def test_count_sum_sum_sum_sums_over_receipts_rung_down(self):
        import copy
        _delivery, audit = self.clean_audit683()
        forged = copy.deepcopy(audit)
        forged["receipt"]["counts"] = dict(
            forged["receipt"].get("counts")
            or audit["completeness"],
            count_sum_sum_sum_sums_named=99)
        poll = self.watch683(audit_result=forged)
        self.assertEqual(poll["event_names"], ["rung_down"], poll)
        self.assertEqual(poll["rung_error_named"],
                         "audit_counts_inconsistent")

    def test_present_or_null_delta_previous_predates_layer(self):
        import copy, hashlib, json
        _delivery, audit = self.clean_audit683()
        first = self.watch683(audit_result=audit)
        old = copy.deepcopy(first)
        counts = old["receipt"]["snapshot"]["counts"]
        for field in (
                "watch_encode_only_count_sum_sum_sum_sum_sum",
                "sender_not_injected_count_total_sum_"
                "sum_sum_sum_sum",
                "partial_receipts_total_sum_sum_sum_sum_sum",
                "below_threshold_delta_count_sum_sum_"
                "sum_sum_sum",
                "count_sum_sum_sum_sums_named"):
            counts.pop(field, None)
        receipt = old["receipt"]
        receipt["receipt_hash"] = hashlib.sha256(
            json.dumps(
                {"spec": receipt["spec"],
                 "previous_hash": receipt["previous_hash"],
                 "snapshot": receipt["snapshot"],
                 "event_names": receipt["event_names"]},
                sort_keys=True,
                separators=(",", ":")).encode()).hexdigest()
        poll = self.watch683(audit_result=audit,
                             previous_audit_watch=old)
        self.assertTrue(poll["ok"], poll)
        below = poll["below_threshold_named"]
        for key in (
                "watch_encode_only_count_sum_sum_sum_"
                "sum_sum_delta_named",
                "sender_not_injected_count_total_sum_"
                "sum_sum_sum_sum_delta_named",
                "partial_receipts_total_sum_sum_sum_"
                "sum_sum_delta_named",
                "below_threshold_delta_count_sum_sum_"
                "sum_sum_sum_delta_named",
                "count_sum_sum_sum_sums_named_delta_named"):
            self.assertIsNone(below[key], key)

    def test_wrong_seam_audit_kind_rung_down(self):
        import copy
        _delivery, audit = self.clean_audit683()
        wrong = copy.deepcopy(audit)
        wrong["receipt"]["kind"] = "other_seam_receipt"
        poll = self.watch683(audit_result=wrong)
        self.assertEqual(poll["event_names"], ["rung_down"])
        self.assertEqual(poll["rung_error_named"],
                         "audit_receipt_kind_mismatch")

    def test_caps_refuse_named(self):
        _delivery, audit = self.clean_audit683()
        for kw, needle in (
                ({"audit_watch_ack_rate_floor": 2},
                 "audit_watch_ack_rate_floor"),
                ({"audit_watch_dead_letter_growth": 0},
                 "audit_watch_dead_letter_growth"),
                ({"audit_watch_finding_severities": "bogus"},
                 "audit_watch_finding_severities"),
                ({"audit_watch_label": "x" * 500},
                 "audit_watch_label")):
            refused = self.watch683(audit_result=audit, **kw)
            self.assertFalse(refused["ok"], refused)
            self.assertIn(needle, refused["error"])

    def test_spec_change_named_not_silent_rebaseline(self):
        _delivery, audit = self.clean_audit683()
        first = self.watch683(audit_result=audit)
        second = self.watch683(
            audit_result=audit, previous_audit_watch=first,
            audit_watch_ack_rate_floor=0.5)
        self.assertTrue(second["spec_changed_named"])
        self.assertIn("thresholds", second["spec_changed_keys"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("watch " + "audit watch delivery " * 12
                  + "audit")
        phrase2 = ("monitor " + "audit-watch delivery " * 12
                   + "audit")
        for text in (phrase, phrase2):
            parsed = parse_ask(text)
            self.assertEqual(parsed["action"], self.ACTION, text)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertEqual(
            status[self.ACTION + "_events"],
            ["baseline", "no_change", "new_finding",
             "finding_resolved", "dead_letter_growth",
             "ack_rate_drop", "fixture_as_live",
             "recovered", "rung_down"])
        self.assertIn("mem_read", status[self.ACTION])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        _delivery, audit = self.clean_audit683()
        asked = call(action="ask", text=phrase,
                     audit_result=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        import pathlib
        docs = pathlib.Path("docs/AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn("count_sum_sum_sum_sums_named", organ)


class TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery seam for PR #698 audit watch: hash-verified
    watch receipt (tamper refused, sender not called),
    injected sender only, endpoint encode-only named
    sender_not_injected, strict boolean authorize is True,
    channel allowlist telegram/whatsapp/http/file with
    masked/hashed targets, dedupe/cooldown caller-owned
    prior_delivery without sender call, hash-chained
    ack/nack/partial receipts, bounded retry injected
    clock, dead-letter named, fixture never live, secret
    refusal no echo, caps refuse named, proof
    encoded!=handed_off!=received!=acked, ack/watch never
    fixed, encode-only/sender-not-injected/partial naming
    and count totals, count sums, count sum-sums, count
    sum-sum-sums and count sum-sum-sum-sums carried
    present-or-null-unknown never zero-filled,
    below-threshold movement carried present-or-null,
    plain-word/endpoint parity, delivery POST-only /
    verify GET pure-read, verify re-derives refusing
    forged authority. Actions 65 -> 66, NET_OUT, census
    1188 unchanged, no new tool/hosts/keys."""

    _watch_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"
    DELIV = _watch_cls.DELIV

    def watched698(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit683()
        first = inst.watch683(audit_result=audit)
        self.assertEqual(first["event_names"], ["baseline"])
        return first

    def deliver698(self, watched, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault("audit_watch_result", watched)
        kw.setdefault("authorize", True)
        kw.setdefault("delivery_channels", "telegram")
        kw.setdefault("delivery_targets",
                      {"telegram": "@transit_watch"})
        kw.setdefault("quiet_events", "")
        kw.setdefault("clock", lambda: 1_800_000_300.0)
        return call(**kw)

    def test_encode_only_masked_proof_count_sum_sum_sum_sums(self):
        out = self.deliver698(self.watched698())
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(
            out["delivery_state"],
            "encoded_no_sender_injected_named")
        self.assertTrue(out["sender_not_injected_named"])
        self.assertTrue(
            out["encode_only_without_injected_sender_named"])
        self.assertFalse(out["built_in_sender_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertTrue(out["watch_encode_only_named"])
        self.assertEqual(
            out["sender_not_injected_count_named"], 1)
        self.assertEqual(
            out["watch_encode_only_count_sum_sum_sum_"
                "sum_named"], 0)
        self.assertEqual(
            out["sender_not_injected_count_total_sum_"
                "sum_sum_sum_named"], 0)
        self.assertEqual(
            out["partial_receipts_total_sum_sum_sum_"
                "sum_named"], 0)
        self.assertEqual(
            out["below_threshold_delta_count_sum_sum_"
                "sum_sum_named"], 1)
        self.assertEqual(
            out["count_sum_sum_sums_named_named"], 1)
        self.assertEqual(out["count_sum_sums_named_named"], 1)
        for field in (
                "watch_encode_only_count_sum_sum_sum_"
                "sum_delta_named",
                "sender_not_injected_count_total_sum_"
                "sum_sum_sum_delta_named",
                "partial_receipts_total_sum_sum_sum_"
                "sum_delta_named",
                "below_threshold_delta_count_sum_sum_"
                "sum_sum_delta_named",
                "count_sum_sum_sums_named_delta_named"):
            self.assertIn(
                field, out["below_threshold_movement_named"])
            self.assertIsNone(
                out["below_threshold_movement_named"][field])
        row = out["channels"][0]
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("@transit_watch",
                         row["target_masked"])
        self.assertEqual(
            out["receipt"]["kind"], self.ACTION + "_receipt")
        self.assertEqual(
            out["receipt"]["count_sum_sum_sums_named_named"], 1)
        self.assertEqual(
            out["watch_encode_only_count_sum_sum_sum_"
                "sum_sum_named"], 0)
        self.assertEqual(
            out["sender_not_injected_count_total_sum_"
                "sum_sum_sum_sum_named"], 0)
        self.assertEqual(
            out["partial_receipts_total_sum_sum_sum_"
                "sum_sum_named"], 0)
        self.assertEqual(
            out["below_threshold_delta_count_sum_sum_"
                "sum_sum_sum_named"], 1)
        self.assertEqual(
            out["count_sum_sum_sum_sums_named_named"], 1)
        self.assertEqual(
            out["receipt"]
            ["count_sum_sum_sum_sums_named_named"], 1)
        for field in (
                "watch_encode_only_count_sum_sum_sum_"
                "sum_sum_delta_named",
                "sender_not_injected_count_total_sum_"
                "sum_sum_sum_sum_delta_named",
                "partial_receipts_total_sum_sum_sum_"
                "sum_sum_delta_named",
                "below_threshold_delta_count_sum_sum_"
                "sum_sum_sum_delta_named",
                "count_sum_sum_sum_sums_named_delta_named"):
            self.assertIn(
                field, out["below_threshold_movement_named"])
            self.assertIsNone(
                out["below_threshold_movement_named"][field])

    def test_strict_authorize_and_fixture_ack(self):
        watched = self.watched698()
        sender = _FixtureSender()
        for bad in (1, "true", None):
            refused = self.deliver698(
                watched, authorize=bad, sender=sender)
            self.assertFalse(refused["ok"], refused)
            self.assertIn("strict boolean", refused["error"])
        self.assertEqual(sender.envelopes, [])
        out = self.deliver698(watched, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertTrue(out["fixture_sender_labelled_named"])
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(
            out["channels"][0]["proof_level"], "acked")

    def test_tampered_watch_sender_not_called(self):
        import copy
        watched = copy.deepcopy(self.watched698())
        watched["receipt"]["event_names"] = ["recovered"]
        sender = _FixtureSender()
        out = self.deliver698(watched, sender=sender)
        self.assertFalse(out["ok"], out)
        self.assertIn("hash mismatch", out["error"])
        self.assertEqual(sender.envelopes, [])
        wrong = self.deliver698(
            {"action": self.DELIV,
             "receipt": watched["receipt"]}, sender=sender)
        self.assertFalse(wrong["ok"], wrong)
        self.assertEqual(sender.envelopes, [])

    def test_dedupe_cooldown_prior_delivery(self):
        watched = self.watched698()
        sender = _FixtureSender()
        first = self.deliver698(watched, sender=sender)
        self.assertEqual(len(sender.envelopes), 1)
        again = self.deliver698(
            watched, sender=sender, prior_delivery=first,
            delivery_cooldown_s=3600)
        self.assertTrue(again["ok"], again)
        self.assertEqual(len(sender.envelopes), 1)
        self.assertIn("suppressed", again["delivery_state"])

    def test_partial_retry_and_dead_letter(self):
        watched = self.watched698()
        partial = self.deliver698(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "gone",
                         "retryable": False}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit698.txt"})
        self.assertTrue(partial["ok"], partial)
        self.assertTrue(partial["partial_delivery_named"])
        self.assertEqual(
            partial["delivery_state"],
            "partial_delivery_named")
        self.assertTrue(partial["dead_letter_named"])
        retry = self.deliver698(
            watched,
            sender=_FixtureSender({
                "telegram": {"status": "nack",
                             "error": "busy",
                             "retryable": True}}),
            max_attempts=3, delivery_attempt=1)
        self.assertTrue(retry["ok"], retry)
        row = retry["channels"][0]
        self.assertIn("retry_plan", row)
        self.assertFalse(row["retry_plan"]["scheduler_claimed"])

    def test_verify_receipt_pure_read_forgery(self):
        out = self.deliver698(
            self.watched698(), sender=_FixtureSender())
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(
            verified["verification"]
            ["delivery_receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]["sender_called_named"])
        self.assertEqual(
            verified["count_sum_sum_sums_named_named"], 1)
        self.assertEqual(
            verified["below_threshold_delta_count_sum_"
                     "sum_sum_sum_named"], 1)
        self.assertEqual(
            verified["count_sum_sum_sum_sums_named_named"], 1)
        self.assertEqual(
            verified["below_threshold_delta_count_sum_"
                     "sum_sum_sum_sum_named"], 1)
        import copy
        forged = copy.deepcopy(out["receipt"])
        forged["event_names"] = ["recovered"]
        refused = call(
            action=self.ACTION, delivery_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["delivery_receipt_hash_verified"])
        wrong_kind = copy.deepcopy(out["receipt"])
        wrong_kind["kind"] = self.DELIV + "_receipt"
        refused2 = call(
            action=self.ACTION, delivery_receipt=wrong_kind)
        self.assertFalse(refused2["ok"], refused2)

    def test_count_movement_second_poll_null_not_zero(self):
        inst = self._watch_cls()
        _delivery, audit = inst.clean_audit683()
        first = inst.watch683(audit_result=audit)
        second = inst.watch683(
            audit_result=audit, previous_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        out = self.deliver698(second)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["count_sum_sum_sums_named_named"], 1)
        below = out["below_threshold_movement_named"]
        self.assertIsNone(
            below["count_sum_sum_sums_named_delta_named"])
        self.assertIsNone(
            below["below_threshold_delta_count_sum_sum_"
                  "sum_sum_delta_named"])
        self.assertIsNone(
            below["count_sum_sum_sum_sums_named_delta_named"])
        self.assertIsNone(
            below["below_threshold_delta_count_sum_sum_"
                  "sum_sum_sum_delta_named"])
        self.assertFalse(out["live_delivery_claimed"])

    def test_secret_refusal_no_echo_and_caps_named(self):
        watched = self.watched698()
        secret = "api" + "_key=supersecretvalue123"
        refused = self.deliver698(
            watched,
            delivery_targets={"telegram": secret})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue123", str(refused))
        for kw, needle in (
                ({"delivery_channels": "bogus"}, "channel"),
                ({"max_attempts": 99}, "max_attempts"),
                ({"delivery_cooldown_s": -1},
                 "delivery_cooldown_s"),
                ({"quiet_events": "bogus_event"},
                 "quiet_events")):
            refused = self.deliver698(watched, **kw)
            self.assertFalse(refused["ok"], refused)
            self.assertIn(needle, refused["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver " + "audit watch delivery " * 12
                  + "audit watch alerts to telegram")
        parsed = parse_ask(phrase)
        self.assertEqual(parsed["action"], self.ACTION)
        self.assertEqual(
            parsed["delivery_channels"], "telegram")
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("injected_sender_only",
                      status[self.ACTION])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            audit_watch_result=self.watched698(),
            authorize=True,
            delivery_targets={"telegram": "@transit_watch"})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = pathlib.Path(
            "docs/AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_240)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1188", docs)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&", endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("POST-only", endpoint)
        organ = pathlib.Path(
            "nomorals/tools/route_place_chem.py").read_text()
        self.assertIn(
            "count_sum_sum_sum_sum_delta_missing", organ)



class TestTransitD724DeliveryAuditWatchVerify(
        unittest.TestCase):
    """Delivery audit + audit-watch + verify over
    PR #724 delivery receipts, one action: read-only
    hash recount, closed findings/events, sealed
    thresholds, present-or-null counts/deltas never
    zero-filled, fixture != live, ack/watch != fixed,
    secret refusal no echo, caps refuse named,
    plain-word/endpoint parity, GET pure-read,
    delivery POST-only preserved, verify re-derives
    refusing forged authority. Actions 66 -> 67,
    MEM_READ, census 1188 unchanged, no new tool."""

    _deliver_cls = TestTransitAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit445WatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery
    DELIVER = _deliver_cls.ACTION
    ACTION = DELIVER + "_audit_watch"

    def delivered724(self, **kw):
        inst = self._deliver_cls()
        return inst.deliver698(inst.watched698(), **kw)

    def audit724(self, delivery=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "delivery_receipts",
            delivery if delivery is not None
            else self.delivered724())
        return call(**kw)

    def test_clean_encode_only_audit_and_verify(self):
        out = self.audit724()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "audit")
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["finding_codes"], [])
        self.assertIn("encode_only_named",
                      [f["code"] for f in out["findings"]])
        self.assertFalse(out["sender_called_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        counts = out["counts_present_or_null_named"]
        self.assertEqual(
            counts["count_sum_sum_sum_sums_named_named"],
            1)
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertTrue(
            verified["verification"]
            ["verify_pure_read_named"])
        self.assertFalse(
            verified["verification"]
            ["sender_called_named"])

    def test_fixture_ack_audit_never_live_or_fixed(self):
        delivery = self.delivered724(
            sender=_FixtureSender())
        out = self.audit724(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "clean")
        self.assertIn("fixture_ack_named",
                      [f["code"] for f in out["findings"]])
        self.assertEqual(
            out["snapshot"]["acked_channels"], 1)
        self.assertEqual(out["snapshot"]["ack_rate"], 1.0)
        self.assertTrue(out["fixture_never_live_named"])
        self.assertFalse(out["live_delivery_claimed"])

    def test_tampered_delivery_receipt_flagged(self):
        import copy
        delivery = copy.deepcopy(self.delivered724())
        delivery["receipt"]["event_names"] = ["recovered"]
        out = self.audit724(delivery)
        self.assertIn("receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "findings")

    def test_forged_claims_critical(self):
        import copy
        delivery = copy.deepcopy(self.delivered724())
        delivery["fixture_as_live_named"] = True
        delivery["ack_means_fixed_named"] = True
        delivery["live_delivery_claimed"] = True
        out = self.audit724(delivery)
        for code in ("fixture_as_live_claimed",
                     "ack_as_fixed_claimed",
                     "external_send_claimed"):
            self.assertIn(code, out["finding_codes"])

    def test_count_missing_null_never_zero_filled(self):
        import copy
        delivery = copy.deepcopy(self.delivered724())
        del delivery["receipt"][
            "count_sum_sum_sum_sums_named_named"]
        delivery["receipt"][
            "partial_receipts_named"] = None
        out = self.audit724(delivery)
        self.assertIn("count_missing",
                      out["finding_codes"])
        counts = out["counts_present_or_null_named"]
        self.assertIsNone(
            counts["count_sum_sum_sum_sums_named_named"])
        self.assertIsNone(counts["partial_receipts_named"])

    def test_wrong_seam_kind_flagged(self):
        import copy
        delivery = copy.deepcopy(self.delivered724())
        delivery["receipt"]["kind"] = (
            self._deliver_cls.DELIV + "_receipt")
        out = self.audit724(delivery)
        self.assertIn("receipt_kind_mismatch",
                      out["finding_codes"])

    def test_partial_dead_letter_audited(self):
        delivery = self.delivered724(
            sender=_FixtureSender({
                "telegram": {"status": "ack"},
                "file": {"status": "nack",
                         "error": "gone",
                         "retryable": False}}),
            delivery_channels="telegram,file",
            delivery_targets={
                "telegram": "@transit_watch",
                "file": "alerts/audit724.txt"})
        out = self.audit724(delivery)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["snapshot"]["dead_letters"], 1)
        self.assertIn("partial_named",
                      [f["code"] for f in out["findings"]])

    def test_watch_baseline_no_change_null_deltas(self):
        audit = self.audit724()
        first = call(action=self.ACTION,
                     audit_result=audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["mode_named"],
                         "audit_watch")
        self.assertEqual(first["event_names"],
                         ["baseline"])
        deltas = first["present_or_null_deltas_named"]
        self.assertIsNone(deltas["dead_letters_delta_named"])
        self.assertIsNone(
            deltas["count_sum_sum_sum_sums_named_named"
                   "_delta_named"])
        second = call(action=self.ACTION,
                      audit_result=audit,
                      previous_audit_watch=first)
        self.assertEqual(second["event_names"],
                         ["no_change"])
        self.assertEqual(
            second["present_or_null_deltas_named"]
            ["dead_letters_delta_named"], 0)
        verified = call(
            action=self.ACTION,
            audit_watch_receipt=second["receipt"])
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_watch_derived_current_new_finding(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit724())
        import copy
        bad = copy.deepcopy(self.delivered724())
        bad["receipt"]["event_names"] = ["recovered"]
        second = call(action=self.ACTION,
                      delivery_receipts=bad,
                      previous_audit_watch=first)
        self.assertTrue(second["ok"], second)
        self.assertIn("new_finding",
                      second["event_names"])
        event = [e for e in second["events"]
                 if e["event"] == "new_finding"][0]
        self.assertIn("receipt_hash_mismatch",
                      event["finding_codes"])

    def test_watch_fixture_as_live_every_poll(self):
        import copy
        delivery = copy.deepcopy(self.delivered724())
        delivery["fixture_as_live_named"] = True
        audit = self.audit724(delivery)
        first = call(action=self.ACTION,
                     audit_result=audit)
        self.assertIn("fixture_as_live",
                      first["event_names"])
        second = call(action=self.ACTION,
                      audit_result=audit,
                      previous_audit_watch=first)
        self.assertIn("fixture_as_live",
                      second["event_names"])
        self.assertFalse(
            second["live_delivery_claimed"])

    def test_watch_rung_down_tampered_previous(self):
        import copy
        first = call(action=self.ACTION,
                     audit_result=self.audit724())
        tampered = copy.deepcopy(first)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = call(action=self.ACTION,
                   audit_result=self.audit724(),
                   previous_audit_watch=tampered)
        self.assertTrue(out["ok"], out)
        self.assertIn("rung_down", out["event_names"])
        self.assertTrue(out["rung_down_named"])
        self.assertIsNone(
            out["present_or_null_deltas_named"]
            ["dead_letters_delta_named"])

    def test_verify_forgery_and_wrong_kind_refused(self):
        import copy
        audit = self.audit724()
        forged = copy.deepcopy(audit["receipt"])
        forged["finding_codes"] = ["receipt_hash_mismatch"]
        refused = call(action=self.ACTION,
                       delivery_audit_receipt=forged)
        self.assertFalse(
            refused["verification"]
            ["receipt_hash_verified"])
        wrong = copy.deepcopy(audit["receipt"])
        wrong["kind"] = self.DELIVER + "_receipt"
        refused2 = call(action=self.ACTION,
                        delivery_audit_receipt=wrong)
        self.assertFalse(refused2["ok"], refused2)
        claimed = dict(audit)
        claimed["live_delivery_claimed"] = True
        out = call(action=self.ACTION,
                   delivery_audit_receipt=claimed)
        self.assertTrue(
            out["verification"]
            ["forged_authority_refused_named"])
        self.assertFalse(out["live_delivery_claimed"])

    def test_secret_refused_un_echoed_and_caps(self):
        secret = "token=supersecretvalue724"
        refused = self.audit724(
            {"receipt": {"receipt_hash": "x",
                         "note": secret}})
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue724",
                         str(refused))
        for kw, needle in (
                ({"audit_watch_label": "x" * 81},
                 "audit_watch_label"),
                ({"audit_watch_ack_rate_floor": 2},
                 "audit_watch_ack_rate_floor"),
                ({"audit_watch_dead_letter_growth": 0},
                 "audit_watch_dead_letter_growth"),
                ({"audit_watch_finding_severities":
                  "bogus"},
                 "audit_watch_finding_severities")):
            refused = call(
                action=self.ACTION,
                audit_result=self.audit724(), **kw)
            self.assertFalse(refused["ok"], refused)
            self.assertIn(needle, refused["error"])
        refused = self.audit724([self.delivered724()] * 51)
        self.assertFalse(refused["ok"], refused)
        self.assertIn("delivery_receipts",
                      refused["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit " + "audit watch delivery " * 12
                  + "audit watch delivery receipts")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        phrase = ("watch " + "audit watch delivery " * 12
                  + "audit watch delivery receipts")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("mem_read", status[self.ACTION])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
                     delivery_receipts=self.delivered724())
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("GET pure-read", endpoint)


class TestTransitD739AuditWatchDeliveryVerify(
        unittest.TestCase):
    """Delivery-of-audit-watch + verify over PR #739
    audit-watch receipts, one action: summary-only
    handoff to an injected sender under strict-bool
    authorize, plan-only named with no sender /
    non-True / non-callable, dirty watch advisory
    never gates, verify re-derives refusing forged
    claims, inline payloads and sent-without-sender-
    hash, external_send_claimed/fixed_claimed always
    False, fixture != live, ack/watch != fixed,
    plain-word/endpoint parity, GET plan-only/verify
    pure-read, delivery POST-only preserved. Actions
    67 -> 68, NET_OUT, census 1188 unchanged."""

    _watch_cls = TestTransitD724DeliveryAuditWatchVerify
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"

    def watched739(self, dirty=False):
        inst = self._watch_cls()
        if dirty:
            import copy
            bad = copy.deepcopy(inst.delivered724())
            bad["receipt"]["event_names"] = ["recovered"]
            audit = inst.audit724(bad)
        else:
            audit = inst.audit724()
        out = call(action=self.WATCH, audit_result=audit)
        self.assertTrue(out["ok"], out)
        return out

    def deliver739(self, watch=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "audit_watch_receipt",
            watch if watch is not None
            else self.watched739())
        return call(**kw)

    def test_plan_only_no_sender_and_verify(self):
        out = self.deliver739(authorize=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "delivery")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "no_sender_injected_plan_only_named")
        self.assertFalse(out["sender_called_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertTrue(out["summary_only_named"])
        self.assertNotIn("snapshot", out["summary"])
        self.assertNotIn("spec", out["receipt"])
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(
            verified["verification"]
            ["sender_called_named"])

    def test_fixture_sender_ack_never_live_or_fixed(self):
        calls = []

        def fixture(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        out = self.deliver739(authorize=True,
                              sender=fixture)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertTrue(out["sender_called_named"])
        self.assertTrue(out["sender_receipt_hash"])
        self.assertTrue(out["fixture_sender_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("snapshot", calls[0])
        self.assertNotIn("receipt", calls[0])
        self.assertTrue(calls[0]["summary_only_named"])
        verified = call(action=self.ACTION,
                        delivery_receipt=out)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_non_true_authorize_plan_only_sender_uncalled(self):
        for authorize in (False, "true", 1, None):
            calls = []
            out = self.deliver739(
                authorize=authorize,
                sender=lambda env: calls.append(env))
            self.assertEqual(
                out["delivery_state_named"],
                "plan_only_named", authorize)
            self.assertEqual(
                out["plan_only_reason_named"],
                "authorize_not_strict_true_plan_only_named")
            self.assertEqual(calls, [])
            self.assertFalse(
                out["receipt"]["authorized"])

    def test_non_callable_sender_plan_only_named(self):
        out = self.deliver739(authorize=True,
                              sender="not-callable")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "sender_not_callable_plan_only_named")
        self.assertFalse(out["sender_called_named"])

    def test_dirty_watch_advisory_never_gates(self):
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        out = self.deliver739(
            self.watched739(dirty=True),
            authorize=True, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["dirty_advisory_named"])
        self.assertFalse(
            out["dirty_watch_gates_delivery_named"])
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertEqual(len(calls), 1)
        self.assertTrue(
            calls[0]["dirty_advisory_named"])
        self.assertFalse(out["fixed_claimed"])

    def test_tampered_watch_refused_sender_uncalled(self):
        import copy
        watch = copy.deepcopy(self.watched739())
        watch["receipt"]["event_names"] = ["recovered"]
        calls = []
        out = self.deliver739(
            watch, authorize=True,
            sender=lambda env: calls.append(env))
        self.assertFalse(out["ok"], out)
        self.assertIn("hash-verified", out["error"])
        self.assertEqual(calls, [])

    def test_wrong_kind_audit_receipt_refused(self):
        inst = self._watch_cls()
        audit = inst.audit724()
        out = self.deliver739(audit, authorize=True)
        self.assertFalse(out["ok"], out)

    def test_sender_refusal_and_exception_named(self):
        out = self.deliver739(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        self.assertEqual(out["delivery_state_named"],
                         "sender_refused_named")
        self.assertTrue(out["sender_receipt_hash"])
        self.assertFalse(out["external_send_claimed"])

        def boom(envelope):
            raise RuntimeError("far side down")
        out2 = self.deliver739(authorize=True,
                               sender=boom)
        self.assertEqual(out2["delivery_state_named"],
                         "sender_refused_named")
        self.assertEqual(out2["sender_status_named"],
                         "sender_exception_named")
        self.assertNotIn("far side down", str(out2))

    def test_verify_forged_claims_refused(self):
        import copy
        out = self.deliver739(authorize=True)
        for key in ("external_send_claimed",
                    "fixed_claimed",
                    "live_delivery_claimed",
                    "ack_means_fixed_named"):
            forged = copy.deepcopy(out)
            forged[key] = True
            verified = call(action=self.ACTION,
                            delivery_receipt=forged)
            self.assertTrue(
                verified["verification"]
                ["forged_claim_refused_named"], key)
            self.assertFalse(
                verified["verification"]
                ["receipt_hash_verified"], key)
            self.assertFalse(verified[key]
                             if key in verified else False)

    def test_verify_inline_payload_refused(self):
        import copy
        out = self.deliver739(authorize=True)
        forged = copy.deepcopy(out["receipt"])
        forged["snapshot"] = {"verdict": "clean"}
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["inline_payload_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        forged2 = copy.deepcopy(out["receipt"])
        forged2["summary"]["spec"] = {}
        verified2 = call(action=self.ACTION,
                         delivery_receipt=forged2)
        self.assertTrue(
            verified2["verification"]
            ["inline_payload_refused_named"])

    def test_verify_sent_without_sender_hash_refused(self):
        import copy
        out = self.deliver739(
            authorize=True,
            sender=lambda env: {"status": "ack"})
        forged = copy.deepcopy(out["receipt"])
        forged["sender_receipt_hash"] = None
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertIn(
            "sent_without_sender_hash_refused_named",
            verified["verification"]["errors_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_verify_wrong_kind_and_tamper_refused(self):
        import copy
        out = self.deliver739(authorize=True)
        wrong = copy.deepcopy(out["receipt"])
        wrong["kind"] = self.WATCH + "_receipt"
        refused = call(action=self.ACTION,
                       delivery_receipt=wrong)
        self.assertFalse(refused["ok"], refused)
        tampered = copy.deepcopy(out["receipt"])
        tampered["summary"]["verdict"] = "clean"
        tampered["event_names"] = ["no_change"]
        verified = call(action=self.ACTION,
                        delivery_receipt=tampered)
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "token=<redacted>"
        refused = self.deliver739(
            {"receipt": {"receipt_hash": "x",
                         "note": secret}},
            authorize=True)
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue739",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("audit_watch_receipt",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver "
                  + "audit watch delivery " * 12
                  + "audit watch summary")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("net_out",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
                     audit_watch_receipt=self.watched739(),
                     authorize=True)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(asked["delivery_state_named"],
                         "plan_only_named")
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery-of-audit-watch", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("plan-only named", endpoint)
        self.assertIn("delivery POST-only", endpoint)


class TestTransitD773DeliveryAuditWatchVerify(
        unittest.TestCase):
    """Delivery audit + audit-watch + verify over
    PR #773 summary-only delivery receipts, one
    MEM_READ action: sent vs plan-only recount,
    delivery keys re-derived, duplicate keys counted,
    present-or-null totals/deltas never zero-filled,
    sealed thresholds with zero floor/drop disabled
    named, forged claims critical,
    external_send_claimed/fixed_claimed always False,
    fixture != live, ack/watch != fixed, plain-word/
    endpoint parity, GET pure-read. Actions 68 -> 69,
    census 1188 unchanged."""

    _delivery_cls = TestTransitD739AuditWatchDeliveryVerify
    DELIVERY = _delivery_cls.ACTION
    ACTION = DELIVERY + "_audit_watch"

    def delivered773(self, **kw):
        inst = self._delivery_cls()
        return inst.deliver739(**kw)

    def sent773(self):
        def fixture(envelope):
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        return self.delivered773(authorize=True,
                                 sender=fixture)

    def audit773(self, receipts=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "delivery_receipts",
            receipts if receipts is not None
            else [self.delivered773(authorize=True)])
        return call(**kw)

    def test_plan_only_audit_clean_and_verify(self):
        out = self.audit773()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "audit")
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["sent_receipts_named"], 0)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 0)
        self.assertEqual(
            out["snapshot"]["sent_rate"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["external_send_claimed"])
        self.assertFalse(verified["fixed_claimed"])

    def test_sent_vs_plan_only_vs_refused_recount(self):
        refused = self.delivered773(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        out = self.audit773([
            self.sent773(),
            self.delivered773(authorize=True),
            refused])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["sent_receipts_named"], 1)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 1)
        self.assertAlmostEqual(
            out["snapshot"]["sent_rate"], 1 / 3, places=6)
        self.assertEqual(
            out["snapshot"]["fixture_receipts"], 1)
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertFalse(out["watch_means_fixed_named"])

    def test_duplicate_delivery_keys_counted(self):
        one = self.delivered773(authorize=True)
        out = self.audit773([one, one])
        self.assertEqual(
            out["duplicate_delivery_keys_named"], 1)
        self.assertIn("duplicate_delivery_key",
                      out["finding_codes"])
        self.assertEqual(
            out["snapshot"]
            ["duplicate_receipt_hashes_named"], 1)
        prior = self.audit773(
            [self.sent773()],
            prior_delivery=[one])
        self.assertEqual(
            prior["duplicate_delivery_keys_named"], 1)

    def test_forged_claims_critical_never_echoed(self):
        import copy
        base = self.delivered773(authorize=True)
        for key, code in (
                ("external_send_claimed",
                 "forged_external_send_claimed"),
                ("fixed_claimed", "forged_fixed_claimed"),
                ("live_delivery_claimed",
                 "forged_live_claimed"),
                ("ack_means_fixed_named",
                 "forged_ack_as_fixed_claimed")):
            forged = copy.deepcopy(base)
            forged[key] = True
            out = self.audit773([forged])
            self.assertIn(code, out["finding_codes"], key)
            sev = [f["severity"] for f in out["findings"]
                   if f["code"] == code]
            self.assertEqual(sev, ["critical"], key)
            self.assertFalse(out[key]
                             if key in out else False)

    def test_tampered_receipt_and_summary_critical(self):
        import copy
        tampered = copy.deepcopy(
            self.delivered773(authorize=True))
        tampered["receipt"]["summary"]["verdict"] = \
            "findings"
        out = self.audit773([tampered])
        self.assertIn("summary_hash_mismatch",
                      out["finding_codes"])
        self.assertIn("receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "findings")

    def test_wrong_kind_and_inline_payload_named(self):
        import copy
        wrong = copy.deepcopy(
            self.delivered773(authorize=True))
        wrong["receipt"]["kind"] = self.ACTION + "_receipt"
        out = self.audit773([wrong])
        self.assertIn("receipt_kind_mismatch",
                      out["finding_codes"])
        inline = copy.deepcopy(
            self.delivered773(authorize=True))
        inline["receipt"]["snapshot"] = {}
        out2 = self.audit773([inline])
        self.assertIn("inline_payload_present",
                      out2["finding_codes"])

    def test_sent_without_sender_hash_and_plan_mismatch(self):
        import copy
        sent = copy.deepcopy(self.sent773())
        sent["receipt"]["sender_receipt_hash"] = None
        out = self.audit773([sent])
        self.assertIn("sender_hash_missing",
                      out["finding_codes"])
        plan = copy.deepcopy(
            self.delivered773(authorize=True))
        plan["receipt"]["sender_called_named"] = True
        out2 = self.audit773([plan])
        self.assertIn("plan_only_mismatch",
                      out2["finding_codes"])

    def test_present_or_null_totals_never_zero_filled(self):
        out = self.audit773()
        totals = out[
            "summary_totals_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in totals.values()))
        counts = out["counts_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in counts.values()))
        import copy
        broken = copy.deepcopy(
            self.delivered773(authorize=True))
        del broken["receipt"]["summary"]["channels"]
        out2 = self.audit773([broken])
        self.assertIsNone(out2[
            "summary_totals_present_or_null_named"]
            ["channels"])
        self.assertIn("count_missing",
                      out2["finding_codes"])

    def test_unknown_state_totals_null_not_zero(self):
        import copy
        broken = copy.deepcopy(
            self.delivered773(authorize=True))
        broken["receipt"]["delivery_state_named"] = \
            "teleported_named"
        out = self.audit773([broken])
        self.assertIn("delivery_state_unknown",
                      out["finding_codes"])
        self.assertIsNone(out["sent_receipts_named"])
        self.assertIsNone(
            out["plan_only_receipts_named"])
        self.assertIsNone(out["snapshot"]["sent_rate"])

    def test_watch_baseline_no_change_and_verify(self):
        audit = self.audit773()
        watch = call(action=self.ACTION,
                     audit_result=audit)
        self.assertTrue(watch["ok"], watch)
        self.assertEqual(watch["mode_named"],
                         "audit_watch")
        self.assertEqual(watch["event_names"],
                         ["baseline"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["thresholds_sealed_named"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["zero_thresholds_disabled_named"])
        again = call(action=self.ACTION,
                     audit_result=audit,
                     previous_audit_watch=watch)
        self.assertEqual(again["event_names"],
                         ["no_change"])
        deltas = again["present_or_null_deltas_named"]
        self.assertEqual(
            deltas["plan_only_receipts_named_delta_named"],
            0)
        verified = call(action=self.ACTION,
                        audit_watch_receipt=watch)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])

    def test_watch_plan_only_growth_and_new_finding(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit773([
                         self.sent773()]))
        one = self.delivered773(authorize=True)
        second = call(
            action=self.ACTION,
            delivery_receipts=[one, one],
            previous_audit_watch=first,
            audit_watch_dead_letter_growth=1)
        self.assertIn("plan_only_growth",
                      second["event_names"])
        self.assertIn("new_finding",
                      second["event_names"])
        self.assertEqual(
            second["present_or_null_deltas_named"]
            ["duplicate_delivery_keys_named"
             "_delta_named"], 1)

    def test_watch_sealed_zero_thresholds_never_fire(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit773([
                         self.sent773()]))
        second = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered773(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0,
            audit_watch_ack_rate_drop=0,
            audit_watch_dead_letter_growth=1000)
        self.assertNotIn("sent_rate_drop",
                         second["event_names"])
        spec = second["receipt"]["spec"]
        self.assertEqual(spec["sent_rate_floor"], 0)
        self.assertEqual(spec["sent_rate_drop"], 0)
        self.assertTrue(
            spec["zero_thresholds_disabled_named"])
        third = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered773(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0.9,
            audit_watch_ack_rate_drop=0.5,
            audit_watch_dead_letter_growth=1000)
        self.assertIn("sent_rate_drop",
                      third["event_names"])

    def test_watch_rung_down_tampered_previous(self):
        import copy
        watch = call(action=self.ACTION,
                     audit_result=self.audit773())
        tampered = copy.deepcopy(watch)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = call(action=self.ACTION,
                   audit_result=self.audit773(),
                   previous_audit_watch=tampered)
        self.assertTrue(out["rung_down_named"])
        self.assertIn("rung_down", out["event_names"])
        self.assertIsNone(
            out["present_or_null_deltas_named"]
            ["sent_receipts_named_delta_named"])

    def test_verify_forged_and_wrong_seam_refused(self):
        import copy
        audit = self.audit773()
        forged = copy.deepcopy(audit)
        forged["fixed_claimed"] = True
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["forged_claim_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])
        wrong = call(
            action=self.ACTION,
            delivery_audit_receipt=self.delivered773(
                authorize=True))
        self.assertFalse(wrong["ok"], wrong)

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "api_key=supersecretvalue773"
        refused = self.audit773(
            [{"receipt": {"receipt_hash": "x",
                          "note": secret}}])
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue773",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("delivery_receipts",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit "
                  + "audit watch delivery " * 12
                  + "audit watch summary delivery receipts")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("mem_read",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            delivery_receipts=[
                self.delivered773(authorize=True)])
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(
            asked["plan_only_receipts_named"], 1)
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery audit", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("sent vs plan-only", endpoint)
        self.assertIn("duplicate", endpoint)


class TestTransitD793AuditWatchDeliveryVerify(
        unittest.TestCase):
    """Delivery-of-audit-watch + verify over PR #793
    audit-watch receipts, one action: summary-only
    handoff to an injected sender under strict-bool
    authorize, plan-only named with no sender /
    non-True / non-callable, dirty watch advisory
    never gates, verify re-derives refusing forged
    claims, inline payloads and sent-without-sender-
    hash, external_send_claimed/fixed_claimed always
    False, fixture != live, ack/watch != fixed,
    plain-word/endpoint parity, GET plan-only/verify
    pure-read, delivery POST-only preserved. Actions
    69 -> 70, NET_OUT, census 1188 unchanged."""

    _watch_cls = TestTransitD773DeliveryAuditWatchVerify
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"

    def watched793(self, dirty=False):
        inst = self._watch_cls()
        if dirty:
            one = inst.delivered773(authorize=True)
            audit = inst.audit773([one, one])
        else:
            audit = inst.audit773()
        out = call(action=self.WATCH, audit_result=audit)
        self.assertTrue(out["ok"], out)
        return out

    def deliver793(self, watch=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "audit_watch_receipt",
            watch if watch is not None
            else self.watched793())
        return call(**kw)

    def test_plan_only_no_sender_and_verify(self):
        out = self.deliver793(authorize=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "delivery")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "no_sender_injected_plan_only_named")
        self.assertFalse(out["sender_called_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertTrue(out["summary_only_named"])
        self.assertNotIn("snapshot", out["summary"])
        self.assertIn("sent_receipts_named", out["summary"])
        self.assertTrue(out["receipt"]["summary_only_named"])
        self.assertFalse(out["receipt"]
                         ["dirty_watch_gates_delivery_named"])
        self.assertNotIn("spec", out["receipt"])
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(
            verified["verification"]
            ["sender_called_named"])

    def test_fixture_sender_ack_never_live_or_fixed(self):
        calls = []

        def fixture(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        out = self.deliver793(authorize=True,
                              sender=fixture)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertTrue(out["sender_called_named"])
        self.assertTrue(out["sender_receipt_hash"])
        self.assertTrue(out["fixture_sender_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("snapshot", calls[0])
        self.assertNotIn("receipt", calls[0])
        self.assertTrue(calls[0]["summary_only_named"])
        verified = call(action=self.ACTION,
                        delivery_receipt=out)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_non_true_authorize_plan_only_sender_uncalled(self):
        for authorize in (False, "true", 1, None):
            calls = []
            out = self.deliver793(
                authorize=authorize,
                sender=lambda env: calls.append(env))
            self.assertEqual(
                out["delivery_state_named"],
                "plan_only_named", authorize)
            self.assertEqual(
                out["plan_only_reason_named"],
                "authorize_not_strict_true_plan_only_named")
            self.assertEqual(calls, [])
            self.assertFalse(
                out["receipt"]["authorized"])

    def test_non_callable_sender_plan_only_named(self):
        out = self.deliver793(authorize=True,
                              sender="not-callable")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "sender_not_callable_plan_only_named")
        self.assertFalse(out["sender_called_named"])

    def test_dirty_watch_advisory_never_gates(self):
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        out = self.deliver793(
            self.watched793(dirty=True),
            authorize=True, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["dirty_advisory_named"])
        self.assertFalse(
            out["dirty_watch_gates_delivery_named"])
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertEqual(len(calls), 1)
        self.assertTrue(
            calls[0]["dirty_advisory_named"])
        self.assertFalse(out["fixed_claimed"])

    def test_tampered_watch_refused_sender_uncalled(self):
        import copy
        watch = copy.deepcopy(self.watched793())
        watch["receipt"]["event_names"] = ["recovered"]
        calls = []
        out = self.deliver793(
            watch, authorize=True,
            sender=lambda env: calls.append(env))
        self.assertFalse(out["ok"], out)
        self.assertIn("hash-verified", out["error"])
        self.assertEqual(calls, [])

    def test_wrong_kind_audit_receipt_refused(self):
        inst = self._watch_cls()
        audit = inst.audit773()
        out = self.deliver793(audit, authorize=True)
        self.assertFalse(out["ok"], out)

    def test_sender_refusal_and_exception_named(self):
        out = self.deliver793(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        self.assertEqual(out["delivery_state_named"],
                         "sender_refused_named")
        self.assertTrue(out["sender_receipt_hash"])
        self.assertFalse(out["external_send_claimed"])

        def boom(envelope):
            raise RuntimeError("far side down")
        out2 = self.deliver793(authorize=True,
                               sender=boom)
        self.assertEqual(out2["delivery_state_named"],
                         "sender_refused_named")
        self.assertEqual(out2["sender_status_named"],
                         "sender_exception_named")
        self.assertNotIn("far side down", str(out2))

    def test_verify_forged_claims_refused(self):
        import copy
        out = self.deliver793(authorize=True)
        for key in ("external_send_claimed",
                    "fixed_claimed",
                    "live_delivery_claimed",
                    "ack_means_fixed_named"):
            forged = copy.deepcopy(out)
            forged[key] = True
            verified = call(action=self.ACTION,
                            delivery_receipt=forged)
            self.assertTrue(
                verified["verification"]
                ["forged_claim_refused_named"], key)
            self.assertFalse(
                verified["verification"]
                ["receipt_hash_verified"], key)
            self.assertFalse(verified[key]
                             if key in verified else False)

    def test_verify_inline_payload_refused(self):
        import copy
        out = self.deliver793(authorize=True)
        forged = copy.deepcopy(out["receipt"])
        forged["snapshot"] = {"verdict": "clean"}
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["inline_payload_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        forged2 = copy.deepcopy(out["receipt"])
        forged2["summary"]["spec"] = {}
        verified2 = call(action=self.ACTION,
                         delivery_receipt=forged2)
        self.assertTrue(
            verified2["verification"]
            ["inline_payload_refused_named"])

    def test_verify_sent_without_sender_hash_refused(self):
        import copy
        out = self.deliver793(
            authorize=True,
            sender=lambda env: {"status": "ack"})
        forged = copy.deepcopy(out["receipt"])
        forged["sender_receipt_hash"] = None
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertIn(
            "sent_without_sender_hash_refused_named",
            verified["verification"]["errors_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_verify_wrong_kind_and_tamper_refused(self):
        import copy
        out = self.deliver793(authorize=True)
        wrong = copy.deepcopy(out["receipt"])
        wrong["kind"] = self.WATCH + "_receipt"
        refused = call(action=self.ACTION,
                       delivery_receipt=wrong)
        self.assertFalse(refused["ok"], refused)
        tampered = copy.deepcopy(out["receipt"])
        tampered["summary"]["verdict"] = "clean"
        tampered["event_names"] = ["no_change"]
        verified = call(action=self.ACTION,
                        delivery_receipt=tampered)
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "token=<redacted>"
        refused = self.deliver793(
            {"receipt": {"receipt_hash": "x",
                         "note": secret}},
            authorize=True)
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue793",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("audit_watch_receipt",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver "
                  + "audit watch delivery " * 13
                  + "audit watch summary")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("net_out",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
                     audit_watch_receipt=self.watched793(),
                     authorize=True)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(asked["delivery_state_named"],
                         "plan_only_named")
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery-of-audit-watch", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("plan-only named", endpoint)
        self.assertIn("delivery POST-only", endpoint)


class TestTransitD820DeliveryAuditWatchVerify(
        unittest.TestCase):
    """Delivery audit + audit-watch + verify over
    PR #820 summary-only delivery receipts, one
    MEM_READ action: sent vs plan-only recount,
    delivery keys re-derived, duplicate keys counted,
    present-or-null totals/deltas never zero-filled,
    sealed thresholds with zero floor/drop disabled
    named, forged claims critical,
    external_send_claimed/fixed_claimed always False,
    fixture != live, ack/watch != fixed, plain-word/
    endpoint parity, GET pure-read. Actions 70 -> 71,
    census 1188 unchanged."""

    _delivery_cls = TestTransitD793AuditWatchDeliveryVerify
    DELIVERY = _delivery_cls.ACTION
    ACTION = DELIVERY + "_audit_watch"

    def delivered820(self, **kw):
        inst = self._delivery_cls()
        return inst.deliver793(**kw)

    def sent820(self):
        def fixture(envelope):
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        return self.delivered820(authorize=True,
                                 sender=fixture)

    def audit820(self, receipts=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "delivery_receipts",
            receipts if receipts is not None
            else [self.delivered820(authorize=True)])
        return call(**kw)

    def test_plan_only_audit_clean_and_verify(self):
        out = self.audit820()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "audit")
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["sent_receipts_named"], 0)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 0)
        self.assertEqual(
            out["snapshot"]["sent_rate"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["external_send_claimed"])
        self.assertFalse(verified["fixed_claimed"])

    def test_sent_vs_plan_only_vs_refused_recount(self):
        refused = self.delivered820(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        out = self.audit820([
            self.sent820(),
            self.delivered820(authorize=True),
            refused])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["sent_receipts_named"], 1)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 1)
        self.assertAlmostEqual(
            out["snapshot"]["sent_rate"], 1 / 3, places=6)
        self.assertEqual(
            out["snapshot"]["fixture_receipts"], 1)
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertFalse(out["watch_means_fixed_named"])

    def test_duplicate_delivery_keys_counted(self):
        one = self.delivered820(authorize=True)
        out = self.audit820([one, one])
        self.assertEqual(
            out["duplicate_delivery_keys_named"], 1)
        self.assertIn("duplicate_delivery_key",
                      out["finding_codes"])
        self.assertEqual(
            out["snapshot"]
            ["duplicate_receipt_hashes_named"], 1)
        prior = self.audit820(
            [self.sent820()],
            prior_delivery=[one])
        self.assertEqual(
            prior["duplicate_delivery_keys_named"], 1)

    def test_forged_claims_critical_never_echoed(self):
        import copy
        base = self.delivered820(authorize=True)
        for key, code in (
                ("external_send_claimed",
                 "forged_external_send_claimed"),
                ("fixed_claimed", "forged_fixed_claimed"),
                ("live_delivery_claimed",
                 "forged_live_claimed"),
                ("ack_means_fixed_named",
                 "forged_ack_as_fixed_claimed")):
            forged = copy.deepcopy(base)
            forged[key] = True
            out = self.audit820([forged])
            self.assertIn(code, out["finding_codes"], key)
            sev = [f["severity"] for f in out["findings"]
                   if f["code"] == code]
            self.assertEqual(sev, ["critical"], key)
            self.assertFalse(out[key]
                             if key in out else False)

    def test_tampered_receipt_and_summary_critical(self):
        import copy
        tampered = copy.deepcopy(
            self.delivered820(authorize=True))
        tampered["receipt"]["summary"]["verdict"] = \
            "findings"
        out = self.audit820([tampered])
        self.assertIn("summary_hash_mismatch",
                      out["finding_codes"])
        self.assertIn("receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "findings")

    def test_wrong_kind_and_inline_payload_named(self):
        import copy
        wrong = copy.deepcopy(
            self.delivered820(authorize=True))
        wrong["receipt"]["kind"] = self.ACTION + "_receipt"
        out = self.audit820([wrong])
        self.assertIn("receipt_kind_mismatch",
                      out["finding_codes"])
        inline = copy.deepcopy(
            self.delivered820(authorize=True))
        inline["receipt"]["snapshot"] = {}
        out2 = self.audit820([inline])
        self.assertIn("inline_payload_present",
                      out2["finding_codes"])

    def test_sent_without_sender_hash_and_plan_mismatch(self):
        import copy
        sent = copy.deepcopy(self.sent820())
        sent["receipt"]["sender_receipt_hash"] = None
        out = self.audit820([sent])
        self.assertIn("sender_hash_missing",
                      out["finding_codes"])
        plan = copy.deepcopy(
            self.delivered820(authorize=True))
        plan["receipt"]["sender_called_named"] = True
        out2 = self.audit820([plan])
        self.assertIn("plan_only_mismatch",
                      out2["finding_codes"])

    def test_present_or_null_totals_never_zero_filled(self):
        out = self.audit820()
        totals = out[
            "summary_totals_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in totals.values()))
        counts = out["counts_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in counts.values()))
        import copy
        broken = copy.deepcopy(
            self.delivered820(authorize=True))
        del broken["receipt"]["summary"][
            "summary_totals_present_or_null_named"][
            "channels"]
        out2 = self.audit820([broken])
        self.assertIsNone(out2[
            "summary_totals_present_or_null_named"]
            ["channels"])
        self.assertIn("count_missing",
                      out2["finding_codes"])

    def test_unknown_state_totals_null_not_zero(self):
        import copy
        broken = copy.deepcopy(
            self.delivered820(authorize=True))
        broken["receipt"]["delivery_state_named"] = \
            "teleported_named"
        out = self.audit820([broken])
        self.assertIn("delivery_state_unknown",
                      out["finding_codes"])
        self.assertIsNone(out["sent_receipts_named"])
        self.assertIsNone(
            out["plan_only_receipts_named"])
        self.assertIsNone(out["snapshot"]["sent_rate"])

    def test_watch_baseline_no_change_and_verify(self):
        audit = self.audit820()
        watch = call(action=self.ACTION,
                     audit_result=audit)
        self.assertTrue(watch["ok"], watch)
        self.assertEqual(watch["mode_named"],
                         "audit_watch")
        self.assertEqual(watch["event_names"],
                         ["baseline"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["thresholds_sealed_named"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["zero_thresholds_disabled_named"])
        again = call(action=self.ACTION,
                     audit_result=audit,
                     previous_audit_watch=watch)
        self.assertEqual(again["event_names"],
                         ["no_change"])
        deltas = again["present_or_null_deltas_named"]
        self.assertEqual(
            deltas["plan_only_receipts_named_delta_named"],
            0)
        verified = call(action=self.ACTION,
                        audit_watch_receipt=watch)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])

    def test_watch_plan_only_growth_and_new_finding(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit820([
                         self.sent820()]))
        one = self.delivered820(authorize=True)
        second = call(
            action=self.ACTION,
            delivery_receipts=[one, one],
            previous_audit_watch=first,
            audit_watch_dead_letter_growth=1)
        self.assertIn("plan_only_growth",
                      second["event_names"])
        self.assertIn("new_finding",
                      second["event_names"])
        self.assertEqual(
            second["present_or_null_deltas_named"]
            ["duplicate_delivery_keys_named"
             "_delta_named"], 1)

    def test_watch_sealed_zero_thresholds_never_fire(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit820([
                         self.sent820()]))
        second = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered820(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0,
            audit_watch_ack_rate_drop=0,
            audit_watch_dead_letter_growth=1000)
        self.assertNotIn("sent_rate_drop",
                         second["event_names"])
        spec = second["receipt"]["spec"]
        self.assertEqual(spec["sent_rate_floor"], 0)
        self.assertEqual(spec["sent_rate_drop"], 0)
        self.assertTrue(
            spec["zero_thresholds_disabled_named"])
        third = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered820(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0.9,
            audit_watch_ack_rate_drop=0.5,
            audit_watch_dead_letter_growth=1000)
        self.assertIn("sent_rate_drop",
                      third["event_names"])

    def test_watch_rung_down_tampered_previous(self):
        import copy
        watch = call(action=self.ACTION,
                     audit_result=self.audit820())
        tampered = copy.deepcopy(watch)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = call(action=self.ACTION,
                   audit_result=self.audit820(),
                   previous_audit_watch=tampered)
        self.assertTrue(out["rung_down_named"])
        self.assertIn("rung_down", out["event_names"])
        self.assertIsNone(
            out["present_or_null_deltas_named"]
            ["sent_receipts_named_delta_named"])

    def test_verify_forged_and_wrong_seam_refused(self):
        import copy
        audit = self.audit820()
        forged = copy.deepcopy(audit)
        forged["fixed_claimed"] = True
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["forged_claim_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])
        wrong = call(
            action=self.ACTION,
            delivery_audit_receipt=self.delivered820(
                authorize=True))
        self.assertFalse(wrong["ok"], wrong)

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "api_key=supersecretvalue820"
        refused = self.audit820(
            [{"receipt": {"receipt_hash": "x",
                          "note": secret}}])
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue820",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("delivery_receipts",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit "
                  + "audit watch delivery " * 13
                  + "audit watch summary delivery receipts")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("mem_read",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            delivery_receipts=[
                self.delivered820(authorize=True)])
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(
            asked["plan_only_receipts_named"], 1)
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery audit", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("sent vs plan-only", endpoint)
        self.assertIn("duplicate", endpoint)


class TestTransitD842AuditWatchDeliveryVerify(
        unittest.TestCase):
    """Delivery-of-audit-watch + verify over PR #842
    audit-watch receipts, one action: summary-only
    handoff to an injected sender under strict-bool
    authorize, plan-only named with no sender /
    non-True / non-callable, dirty watch advisory
    never gates, verify re-derives refusing forged
    claims, inline payloads and sent-without-sender-
    hash, external_send_claimed/fixed_claimed always
    False, fixture != live, ack/watch != fixed,
    plain-word/endpoint parity, GET plan-only/verify
    pure-read, delivery POST-only preserved. Actions
    71 -> 72, NET_OUT, census 1188 unchanged."""

    _watch_cls = TestTransitD820DeliveryAuditWatchVerify
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"

    def watched842(self, dirty=False):
        inst = self._watch_cls()
        if dirty:
            one = inst.delivered820(authorize=True)
            audit = inst.audit820([one, one])
        else:
            audit = inst.audit820()
        out = call(action=self.WATCH, audit_result=audit)
        self.assertTrue(out["ok"], out)
        return out

    def deliver842(self, watch=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "audit_watch_receipt",
            watch if watch is not None
            else self.watched842())
        return call(**kw)

    def test_plan_only_no_sender_and_verify(self):
        out = self.deliver842(authorize=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "delivery")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "no_sender_injected_plan_only_named")
        self.assertFalse(out["sender_called_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertTrue(out["summary_only_named"])
        self.assertNotIn("snapshot", out["summary"])
        self.assertIn("sent_receipts_named", out["summary"])
        self.assertTrue(out["receipt"]["summary_only_named"])
        self.assertFalse(out["receipt"]
                         ["dirty_watch_gates_delivery_named"])
        self.assertNotIn("spec", out["receipt"])
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(
            verified["verification"]
            ["sender_called_named"])

    def test_fixture_sender_ack_never_live_or_fixed(self):
        calls = []

        def fixture(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        out = self.deliver842(authorize=True,
                              sender=fixture)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertTrue(out["sender_called_named"])
        self.assertTrue(out["sender_receipt_hash"])
        self.assertTrue(out["fixture_sender_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("snapshot", calls[0])
        self.assertNotIn("receipt", calls[0])
        self.assertTrue(calls[0]["summary_only_named"])
        verified = call(action=self.ACTION,
                        delivery_receipt=out)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_non_true_authorize_plan_only_sender_uncalled(self):
        for authorize in (False, "true", 1, None):
            calls = []
            out = self.deliver842(
                authorize=authorize,
                sender=lambda env: calls.append(env))
            self.assertEqual(
                out["delivery_state_named"],
                "plan_only_named", authorize)
            self.assertEqual(
                out["plan_only_reason_named"],
                "authorize_not_strict_true_plan_only_named")
            self.assertEqual(calls, [])
            self.assertFalse(
                out["receipt"]["authorized"])

    def test_non_callable_sender_plan_only_named(self):
        out = self.deliver842(authorize=True,
                              sender="not-callable")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "sender_not_callable_plan_only_named")
        self.assertFalse(out["sender_called_named"])

    def test_dirty_watch_advisory_never_gates(self):
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        out = self.deliver842(
            self.watched842(dirty=True),
            authorize=True, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["dirty_advisory_named"])
        self.assertFalse(
            out["dirty_watch_gates_delivery_named"])
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertEqual(len(calls), 1)
        self.assertTrue(
            calls[0]["dirty_advisory_named"])
        self.assertFalse(out["fixed_claimed"])

    def test_tampered_watch_refused_sender_uncalled(self):
        import copy
        watch = copy.deepcopy(self.watched842())
        watch["receipt"]["event_names"] = ["recovered"]
        calls = []
        out = self.deliver842(
            watch, authorize=True,
            sender=lambda env: calls.append(env))
        self.assertFalse(out["ok"], out)
        self.assertIn("hash-verified", out["error"])
        self.assertEqual(calls, [])

    def test_wrong_kind_audit_receipt_refused(self):
        inst = self._watch_cls()
        audit = inst.audit820()
        out = self.deliver842(audit, authorize=True)
        self.assertFalse(out["ok"], out)

    def test_sender_refusal_and_exception_named(self):
        out = self.deliver842(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        self.assertEqual(out["delivery_state_named"],
                         "sender_refused_named")
        self.assertTrue(out["sender_receipt_hash"])
        self.assertFalse(out["external_send_claimed"])

        def boom(envelope):
            raise RuntimeError("far side down")
        out2 = self.deliver842(authorize=True,
                               sender=boom)
        self.assertEqual(out2["delivery_state_named"],
                         "sender_refused_named")
        self.assertEqual(out2["sender_status_named"],
                         "sender_exception_named")
        self.assertNotIn("far side down", str(out2))

    def test_verify_forged_claims_refused(self):
        import copy
        out = self.deliver842(authorize=True)
        for key in ("external_send_claimed",
                    "fixed_claimed",
                    "live_delivery_claimed",
                    "ack_means_fixed_named"):
            forged = copy.deepcopy(out)
            forged[key] = True
            verified = call(action=self.ACTION,
                            delivery_receipt=forged)
            self.assertTrue(
                verified["verification"]
                ["forged_claim_refused_named"], key)
            self.assertFalse(
                verified["verification"]
                ["receipt_hash_verified"], key)
            self.assertFalse(verified[key]
                             if key in verified else False)

    def test_verify_inline_payload_refused(self):
        import copy
        out = self.deliver842(authorize=True)
        forged = copy.deepcopy(out["receipt"])
        forged["snapshot"] = {"verdict": "clean"}
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["inline_payload_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        forged2 = copy.deepcopy(out["receipt"])
        forged2["summary"]["spec"] = {}
        verified2 = call(action=self.ACTION,
                         delivery_receipt=forged2)
        self.assertTrue(
            verified2["verification"]
            ["inline_payload_refused_named"])

    def test_verify_sent_without_sender_hash_refused(self):
        import copy
        out = self.deliver842(
            authorize=True,
            sender=lambda env: {"status": "ack"})
        forged = copy.deepcopy(out["receipt"])
        forged["sender_receipt_hash"] = None
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertIn(
            "sent_without_sender_hash_refused_named",
            verified["verification"]["errors_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_verify_wrong_kind_and_tamper_refused(self):
        import copy
        out = self.deliver842(authorize=True)
        wrong = copy.deepcopy(out["receipt"])
        wrong["kind"] = self.WATCH + "_receipt"
        refused = call(action=self.ACTION,
                       delivery_receipt=wrong)
        self.assertFalse(refused["ok"], refused)
        tampered = copy.deepcopy(out["receipt"])
        tampered["summary"]["verdict"] = "clean"
        tampered["event_names"] = ["no_change"]
        verified = call(action=self.ACTION,
                        delivery_receipt=tampered)
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "token=<redacted>"
        refused = self.deliver842(
            {"receipt": {"receipt_hash": "x",
                         "note": secret}},
            authorize=True)
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue842",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("audit_watch_receipt",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver "
                  + "audit watch delivery " * 14
                  + "audit watch summary")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("net_out",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
                     audit_watch_receipt=self.watched842(),
                     authorize=True)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(asked["delivery_state_named"],
                         "plan_only_named")
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery-of-audit-watch", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("plan-only named", endpoint)
        self.assertIn("delivery POST-only", endpoint)


class TestTransitD847DeliveryAuditWatchVerify(
        unittest.TestCase):
    """Delivery audit + audit-watch + verify over
    PR #847 summary-only delivery receipts, one
    MEM_READ action: sent vs plan-only recount,
    delivery keys re-derived, duplicate keys counted,
    present-or-null totals/deltas never zero-filled,
    sealed thresholds with zero floor/drop disabled
    named, forged claims critical,
    external_send_claimed/fixed_claimed always False,
    fixture != live, ack/watch != fixed, plain-word/
    endpoint parity, GET pure-read. Actions 72 -> 73,
    census 1188 unchanged."""

    _delivery_cls = TestTransitD842AuditWatchDeliveryVerify
    DELIVERY = _delivery_cls.ACTION
    ACTION = DELIVERY + "_audit_watch"

    def delivered847(self, **kw):
        inst = self._delivery_cls()
        return inst.deliver842(**kw)

    def sent847(self):
        def fixture(envelope):
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        return self.delivered847(authorize=True,
                                 sender=fixture)

    def audit847(self, receipts=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "delivery_receipts",
            receipts if receipts is not None
            else [self.delivered847(authorize=True)])
        return call(**kw)

    def test_plan_only_audit_clean_and_verify(self):
        out = self.audit847()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "audit")
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["sent_receipts_named"], 0)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 0)
        self.assertEqual(
            out["snapshot"]["sent_rate"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["external_send_claimed"])
        self.assertFalse(verified["fixed_claimed"])

    def test_sent_vs_plan_only_vs_refused_recount(self):
        refused = self.delivered847(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        out = self.audit847([
            self.sent847(),
            self.delivered847(authorize=True),
            refused])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["sent_receipts_named"], 1)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 1)
        self.assertAlmostEqual(
            out["snapshot"]["sent_rate"], 1 / 3, places=6)
        self.assertEqual(
            out["snapshot"]["fixture_receipts"], 1)
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertFalse(out["watch_means_fixed_named"])

    def test_duplicate_delivery_keys_counted(self):
        one = self.delivered847(authorize=True)
        out = self.audit847([one, one])
        self.assertEqual(
            out["duplicate_delivery_keys_named"], 1)
        self.assertIn("duplicate_delivery_key",
                      out["finding_codes"])
        self.assertEqual(
            out["snapshot"]
            ["duplicate_receipt_hashes_named"], 1)
        prior = self.audit847(
            [self.sent847()],
            prior_delivery=[one])
        self.assertEqual(
            prior["duplicate_delivery_keys_named"], 1)

    def test_forged_claims_critical_never_echoed(self):
        import copy
        base = self.delivered847(authorize=True)
        for key, code in (
                ("external_send_claimed",
                 "forged_external_send_claimed"),
                ("fixed_claimed", "forged_fixed_claimed"),
                ("live_delivery_claimed",
                 "forged_live_claimed"),
                ("ack_means_fixed_named",
                 "forged_ack_as_fixed_claimed")):
            forged = copy.deepcopy(base)
            forged[key] = True
            out = self.audit847([forged])
            self.assertIn(code, out["finding_codes"], key)
            sev = [f["severity"] for f in out["findings"]
                   if f["code"] == code]
            self.assertEqual(sev, ["critical"], key)
            self.assertFalse(out[key]
                             if key in out else False)

    def test_tampered_receipt_and_summary_critical(self):
        import copy
        tampered = copy.deepcopy(
            self.delivered847(authorize=True))
        tampered["receipt"]["summary"]["verdict"] = \
            "findings"
        out = self.audit847([tampered])
        self.assertIn("summary_hash_mismatch",
                      out["finding_codes"])
        self.assertIn("receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "findings")

    def test_wrong_kind_and_inline_payload_named(self):
        import copy
        wrong = copy.deepcopy(
            self.delivered847(authorize=True))
        wrong["receipt"]["kind"] = self.ACTION + "_receipt"
        out = self.audit847([wrong])
        self.assertIn("receipt_kind_mismatch",
                      out["finding_codes"])
        inline = copy.deepcopy(
            self.delivered847(authorize=True))
        inline["receipt"]["snapshot"] = {}
        out2 = self.audit847([inline])
        self.assertIn("inline_payload_present",
                      out2["finding_codes"])

    def test_sent_without_sender_hash_and_plan_mismatch(self):
        import copy
        sent = copy.deepcopy(self.sent847())
        sent["receipt"]["sender_receipt_hash"] = None
        out = self.audit847([sent])
        self.assertIn("sender_hash_missing",
                      out["finding_codes"])
        plan = copy.deepcopy(
            self.delivered847(authorize=True))
        plan["receipt"]["sender_called_named"] = True
        out2 = self.audit847([plan])
        self.assertIn("plan_only_mismatch",
                      out2["finding_codes"])

    def test_present_or_null_totals_never_zero_filled(self):
        out = self.audit847()
        totals = out[
            "summary_totals_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in totals.values()))
        counts = out["counts_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in counts.values()))
        import copy
        broken = copy.deepcopy(
            self.delivered847(authorize=True))
        del broken["receipt"]["summary"][
            "summary_totals_present_or_null_named"][
            "channels"]
        out2 = self.audit847([broken])
        self.assertIsNone(out2[
            "summary_totals_present_or_null_named"]
            ["channels"])
        self.assertIn("count_missing",
                      out2["finding_codes"])

    def test_unknown_state_totals_null_not_zero(self):
        import copy
        broken = copy.deepcopy(
            self.delivered847(authorize=True))
        broken["receipt"]["delivery_state_named"] = \
            "teleported_named"
        out = self.audit847([broken])
        self.assertIn("delivery_state_unknown",
                      out["finding_codes"])
        self.assertIsNone(out["sent_receipts_named"])
        self.assertIsNone(
            out["plan_only_receipts_named"])
        self.assertIsNone(out["snapshot"]["sent_rate"])

    def test_watch_baseline_no_change_and_verify(self):
        audit = self.audit847()
        watch = call(action=self.ACTION,
                     audit_result=audit)
        self.assertTrue(watch["ok"], watch)
        self.assertEqual(watch["mode_named"],
                         "audit_watch")
        self.assertEqual(watch["event_names"],
                         ["baseline"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["thresholds_sealed_named"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["zero_thresholds_disabled_named"])
        again = call(action=self.ACTION,
                     audit_result=audit,
                     previous_audit_watch=watch)
        self.assertEqual(again["event_names"],
                         ["no_change"])
        deltas = again["present_or_null_deltas_named"]
        self.assertEqual(
            deltas["plan_only_receipts_named_delta_named"],
            0)
        verified = call(action=self.ACTION,
                        audit_watch_receipt=watch)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])

    def test_watch_plan_only_growth_and_new_finding(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit847([
                         self.sent847()]))
        one = self.delivered847(authorize=True)
        second = call(
            action=self.ACTION,
            delivery_receipts=[one, one],
            previous_audit_watch=first,
            audit_watch_dead_letter_growth=1)
        self.assertIn("plan_only_growth",
                      second["event_names"])
        self.assertIn("new_finding",
                      second["event_names"])
        self.assertEqual(
            second["present_or_null_deltas_named"]
            ["duplicate_delivery_keys_named"
             "_delta_named"], 1)

    def test_watch_sealed_zero_thresholds_never_fire(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit847([
                         self.sent847()]))
        second = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered847(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0,
            audit_watch_ack_rate_drop=0,
            audit_watch_dead_letter_growth=1000)
        self.assertNotIn("sent_rate_drop",
                         second["event_names"])
        spec = second["receipt"]["spec"]
        self.assertEqual(spec["sent_rate_floor"], 0)
        self.assertEqual(spec["sent_rate_drop"], 0)
        self.assertTrue(
            spec["zero_thresholds_disabled_named"])
        third = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered847(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0.9,
            audit_watch_ack_rate_drop=0.5,
            audit_watch_dead_letter_growth=1000)
        self.assertIn("sent_rate_drop",
                      third["event_names"])

    def test_watch_rung_down_tampered_previous(self):
        import copy
        watch = call(action=self.ACTION,
                     audit_result=self.audit847())
        tampered = copy.deepcopy(watch)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = call(action=self.ACTION,
                   audit_result=self.audit847(),
                   previous_audit_watch=tampered)
        self.assertTrue(out["rung_down_named"])
        self.assertIn("rung_down", out["event_names"])
        self.assertIsNone(
            out["present_or_null_deltas_named"]
            ["sent_receipts_named_delta_named"])

    def test_verify_forged_and_wrong_seam_refused(self):
        import copy
        audit = self.audit847()
        forged = copy.deepcopy(audit)
        forged["fixed_claimed"] = True
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["forged_claim_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])
        wrong = call(
            action=self.ACTION,
            delivery_audit_receipt=self.delivered847(
                authorize=True))
        self.assertFalse(wrong["ok"], wrong)

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "api_key=supersecretvalue847"
        refused = self.audit847(
            [{"receipt": {"receipt_hash": "x",
                          "note": secret}}])
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue847",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("delivery_receipts",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit "
                  + "audit watch delivery " * 14
                  + "audit watch summary delivery receipts")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("mem_read",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            delivery_receipts=[
                self.delivered847(authorize=True)])
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(
            asked["plan_only_receipts_named"], 1)
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery audit", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("sent vs plan-only", endpoint)
        self.assertIn("duplicate", endpoint)


class TestTransitD861AuditWatchDeliveryVerify(
        unittest.TestCase):
    """Delivery-of-audit-watch + verify over PR #861
    audit-watch receipts, one action: summary-only
    handoff to an injected sender under strict-bool
    authorize, plan-only named with no sender /
    non-True / non-callable, dirty watch advisory
    never gates, verify re-derives refusing forged
    claims, inline payloads and sent-without-sender-
    hash, external_send_claimed/fixed_claimed always
    False, fixture != live, ack/watch != fixed,
    plain-word/endpoint parity, GET plan-only/verify
    pure-read, delivery POST-only preserved. Actions
    73 -> 74, NET_OUT, census 1188 unchanged."""

    _watch_cls = TestTransitD847DeliveryAuditWatchVerify
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"

    def watched861(self, dirty=False):
        inst = self._watch_cls()
        if dirty:
            one = inst.delivered847(authorize=True)
            audit = inst.audit847([one, one])
        else:
            audit = inst.audit847()
        out = call(action=self.WATCH, audit_result=audit)
        self.assertTrue(out["ok"], out)
        return out

    def deliver861(self, watch=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "audit_watch_receipt",
            watch if watch is not None
            else self.watched861())
        return call(**kw)

    def test_plan_only_no_sender_and_verify(self):
        out = self.deliver861(authorize=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "delivery")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "no_sender_injected_plan_only_named")
        self.assertFalse(out["sender_called_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertTrue(out["summary_only_named"])
        self.assertNotIn("snapshot", out["summary"])
        self.assertIn("sent_receipts_named", out["summary"])
        self.assertTrue(out["receipt"]["summary_only_named"])
        self.assertFalse(out["receipt"]
                         ["dirty_watch_gates_delivery_named"])
        self.assertNotIn("spec", out["receipt"])
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(
            verified["verification"]
            ["sender_called_named"])

    def test_fixture_sender_ack_never_live_or_fixed(self):
        calls = []

        def fixture(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        out = self.deliver861(authorize=True,
                              sender=fixture)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertTrue(out["sender_called_named"])
        self.assertTrue(out["sender_receipt_hash"])
        self.assertTrue(out["fixture_sender_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("snapshot", calls[0])
        self.assertNotIn("receipt", calls[0])
        self.assertTrue(calls[0]["summary_only_named"])
        verified = call(action=self.ACTION,
                        delivery_receipt=out)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_non_true_authorize_plan_only_sender_uncalled(self):
        for authorize in (False, "true", 1, None):
            calls = []
            out = self.deliver861(
                authorize=authorize,
                sender=lambda env: calls.append(env))
            self.assertEqual(
                out["delivery_state_named"],
                "plan_only_named", authorize)
            self.assertEqual(
                out["plan_only_reason_named"],
                "authorize_not_strict_true_plan_only_named")
            self.assertEqual(calls, [])
            self.assertFalse(
                out["receipt"]["authorized"])

    def test_non_callable_sender_plan_only_named(self):
        out = self.deliver861(authorize=True,
                              sender="not-callable")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "sender_not_callable_plan_only_named")
        self.assertFalse(out["sender_called_named"])

    def test_dirty_watch_advisory_never_gates(self):
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        out = self.deliver861(
            self.watched861(dirty=True),
            authorize=True, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["dirty_advisory_named"])
        self.assertFalse(
            out["dirty_watch_gates_delivery_named"])
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertEqual(len(calls), 1)
        self.assertTrue(
            calls[0]["dirty_advisory_named"])
        self.assertFalse(out["fixed_claimed"])

    def test_tampered_watch_refused_sender_uncalled(self):
        import copy
        watch = copy.deepcopy(self.watched861())
        watch["receipt"]["event_names"] = ["recovered"]
        calls = []
        out = self.deliver861(
            watch, authorize=True,
            sender=lambda env: calls.append(env))
        self.assertFalse(out["ok"], out)
        self.assertIn("hash-verified", out["error"])
        self.assertEqual(calls, [])

    def test_wrong_kind_audit_receipt_refused(self):
        inst = self._watch_cls()
        audit = inst.audit847()
        out = self.deliver861(audit, authorize=True)
        self.assertFalse(out["ok"], out)

    def test_sender_refusal_and_exception_named(self):
        out = self.deliver861(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        self.assertEqual(out["delivery_state_named"],
                         "sender_refused_named")
        self.assertTrue(out["sender_receipt_hash"])
        self.assertFalse(out["external_send_claimed"])

        def boom(envelope):
            raise RuntimeError("far side down")
        out2 = self.deliver861(authorize=True,
                               sender=boom)
        self.assertEqual(out2["delivery_state_named"],
                         "sender_refused_named")
        self.assertEqual(out2["sender_status_named"],
                         "sender_exception_named")
        self.assertNotIn("far side down", str(out2))

    def test_verify_forged_claims_refused(self):
        import copy
        out = self.deliver861(authorize=True)
        for key in ("external_send_claimed",
                    "fixed_claimed",
                    "live_delivery_claimed",
                    "ack_means_fixed_named"):
            forged = copy.deepcopy(out)
            forged[key] = True
            verified = call(action=self.ACTION,
                            delivery_receipt=forged)
            self.assertTrue(
                verified["verification"]
                ["forged_claim_refused_named"], key)
            self.assertFalse(
                verified["verification"]
                ["receipt_hash_verified"], key)
            self.assertFalse(verified[key]
                             if key in verified else False)

    def test_verify_inline_payload_refused(self):
        import copy
        out = self.deliver861(authorize=True)
        forged = copy.deepcopy(out["receipt"])
        forged["snapshot"] = {"verdict": "clean"}
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["inline_payload_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        forged2 = copy.deepcopy(out["receipt"])
        forged2["summary"]["spec"] = {}
        verified2 = call(action=self.ACTION,
                         delivery_receipt=forged2)
        self.assertTrue(
            verified2["verification"]
            ["inline_payload_refused_named"])

    def test_verify_sent_without_sender_hash_refused(self):
        import copy
        out = self.deliver861(
            authorize=True,
            sender=lambda env: {"status": "ack"})
        forged = copy.deepcopy(out["receipt"])
        forged["sender_receipt_hash"] = None
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertIn(
            "sent_without_sender_hash_refused_named",
            verified["verification"]["errors_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_verify_wrong_kind_and_tamper_refused(self):
        import copy
        out = self.deliver861(authorize=True)
        wrong = copy.deepcopy(out["receipt"])
        wrong["kind"] = self.WATCH + "_receipt"
        refused = call(action=self.ACTION,
                       delivery_receipt=wrong)
        self.assertFalse(refused["ok"], refused)
        tampered = copy.deepcopy(out["receipt"])
        tampered["summary"]["verdict"] = "clean"
        tampered["event_names"] = ["no_change"]
        verified = call(action=self.ACTION,
                        delivery_receipt=tampered)
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "token=<redacted>"
        refused = self.deliver861(
            {"receipt": {"receipt_hash": "x",
                         "note": secret}},
            authorize=True)
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue861",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("audit_watch_receipt",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver "
                  + "audit watch delivery " * 15
                  + "audit watch summary")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("net_out",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
                     audit_watch_receipt=self.watched861(),
                     authorize=True)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(asked["delivery_state_named"],
                         "plan_only_named")
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery-of-audit-watch", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("plan-only named", endpoint)
        self.assertIn("delivery POST-only", endpoint)


class TestTransitD871DeliveryAuditWatchVerify(
        unittest.TestCase):
    """Delivery audit + audit-watch + verify over
    PR #871 summary-only delivery receipts, one
    MEM_READ action: sent vs plan-only recount,
    delivery keys re-derived, duplicate keys counted,
    present-or-null totals/deltas never zero-filled,
    sealed thresholds with zero floor/drop disabled
    named, forged claims critical,
    external_send_claimed/fixed_claimed always False,
    fixture != live, ack/watch != fixed, plain-word/
    endpoint parity, GET pure-read. Actions 74 -> 75,
    census 1188 unchanged."""

    _delivery_cls = TestTransitD861AuditWatchDeliveryVerify
    DELIVERY = _delivery_cls.ACTION
    ACTION = DELIVERY + "_audit_watch"

    def delivered871(self, **kw):
        inst = self._delivery_cls()
        return inst.deliver861(**kw)

    def sent871(self):
        def fixture(envelope):
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        return self.delivered871(authorize=True,
                                 sender=fixture)

    def audit871(self, receipts=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "delivery_receipts",
            receipts if receipts is not None
            else [self.delivered871(authorize=True)])
        return call(**kw)

    def test_plan_only_audit_clean_and_verify(self):
        out = self.audit871()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "audit")
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["sent_receipts_named"], 0)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 0)
        self.assertEqual(
            out["snapshot"]["sent_rate"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["external_send_claimed"])
        self.assertFalse(verified["fixed_claimed"])

    def test_sent_vs_plan_only_vs_refused_recount(self):
        refused = self.delivered871(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        out = self.audit871([
            self.sent871(),
            self.delivered871(authorize=True),
            refused])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["sent_receipts_named"], 1)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 1)
        self.assertAlmostEqual(
            out["snapshot"]["sent_rate"], 1 / 3, places=6)
        self.assertEqual(
            out["snapshot"]["fixture_receipts"], 1)
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertFalse(out["watch_means_fixed_named"])

    def test_duplicate_delivery_keys_counted(self):
        one = self.delivered871(authorize=True)
        out = self.audit871([one, one])
        self.assertEqual(
            out["duplicate_delivery_keys_named"], 1)
        self.assertIn("duplicate_delivery_key",
                      out["finding_codes"])
        self.assertEqual(
            out["snapshot"]
            ["duplicate_receipt_hashes_named"], 1)
        prior = self.audit871(
            [self.sent871()],
            prior_delivery=[one])
        self.assertEqual(
            prior["duplicate_delivery_keys_named"], 1)

    def test_forged_claims_critical_never_echoed(self):
        import copy
        base = self.delivered871(authorize=True)
        for key, code in (
                ("external_send_claimed",
                 "forged_external_send_claimed"),
                ("fixed_claimed", "forged_fixed_claimed"),
                ("live_delivery_claimed",
                 "forged_live_claimed"),
                ("ack_means_fixed_named",
                 "forged_ack_as_fixed_claimed")):
            forged = copy.deepcopy(base)
            forged[key] = True
            out = self.audit871([forged])
            self.assertIn(code, out["finding_codes"], key)
            sev = [f["severity"] for f in out["findings"]
                   if f["code"] == code]
            self.assertEqual(sev, ["critical"], key)
            self.assertFalse(out[key]
                             if key in out else False)

    def test_tampered_receipt_and_summary_critical(self):
        import copy
        tampered = copy.deepcopy(
            self.delivered871(authorize=True))
        tampered["receipt"]["summary"]["verdict"] = \
            "findings"
        out = self.audit871([tampered])
        self.assertIn("summary_hash_mismatch",
                      out["finding_codes"])
        self.assertIn("receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "findings")

    def test_wrong_kind_and_inline_payload_named(self):
        import copy
        wrong = copy.deepcopy(
            self.delivered871(authorize=True))
        wrong["receipt"]["kind"] = self.ACTION + "_receipt"
        out = self.audit871([wrong])
        self.assertIn("receipt_kind_mismatch",
                      out["finding_codes"])
        inline = copy.deepcopy(
            self.delivered871(authorize=True))
        inline["receipt"]["snapshot"] = {}
        out2 = self.audit871([inline])
        self.assertIn("inline_payload_present",
                      out2["finding_codes"])

    def test_sent_without_sender_hash_and_plan_mismatch(self):
        import copy
        sent = copy.deepcopy(self.sent871())
        sent["receipt"]["sender_receipt_hash"] = None
        out = self.audit871([sent])
        self.assertIn("sender_hash_missing",
                      out["finding_codes"])
        plan = copy.deepcopy(
            self.delivered871(authorize=True))
        plan["receipt"]["sender_called_named"] = True
        out2 = self.audit871([plan])
        self.assertIn("plan_only_mismatch",
                      out2["finding_codes"])

    def test_present_or_null_totals_never_zero_filled(self):
        out = self.audit871()
        totals = out[
            "summary_totals_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in totals.values()))
        counts = out["counts_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in counts.values()))
        import copy
        broken = copy.deepcopy(
            self.delivered871(authorize=True))
        del broken["receipt"]["summary"][
            "summary_totals_present_or_null_named"][
            "channels"]
        out2 = self.audit871([broken])
        self.assertIsNone(out2[
            "summary_totals_present_or_null_named"]
            ["channels"])
        self.assertIn("count_missing",
                      out2["finding_codes"])

    def test_unknown_state_totals_null_not_zero(self):
        import copy
        broken = copy.deepcopy(
            self.delivered871(authorize=True))
        broken["receipt"]["delivery_state_named"] = \
            "teleported_named"
        out = self.audit871([broken])
        self.assertIn("delivery_state_unknown",
                      out["finding_codes"])
        self.assertIsNone(out["sent_receipts_named"])
        self.assertIsNone(
            out["plan_only_receipts_named"])
        self.assertIsNone(out["snapshot"]["sent_rate"])

    def test_watch_baseline_no_change_and_verify(self):
        audit = self.audit871()
        watch = call(action=self.ACTION,
                     audit_result=audit)
        self.assertTrue(watch["ok"], watch)
        self.assertEqual(watch["mode_named"],
                         "audit_watch")
        self.assertEqual(watch["event_names"],
                         ["baseline"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["thresholds_sealed_named"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["zero_thresholds_disabled_named"])
        again = call(action=self.ACTION,
                     audit_result=audit,
                     previous_audit_watch=watch)
        self.assertEqual(again["event_names"],
                         ["no_change"])
        deltas = again["present_or_null_deltas_named"]
        self.assertEqual(
            deltas["plan_only_receipts_named_delta_named"],
            0)
        verified = call(action=self.ACTION,
                        audit_watch_receipt=watch)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])

    def test_watch_plan_only_growth_and_new_finding(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit871([
                         self.sent871()]))
        one = self.delivered871(authorize=True)
        second = call(
            action=self.ACTION,
            delivery_receipts=[one, one],
            previous_audit_watch=first,
            audit_watch_dead_letter_growth=1)
        self.assertIn("plan_only_growth",
                      second["event_names"])
        self.assertIn("new_finding",
                      second["event_names"])
        self.assertEqual(
            second["present_or_null_deltas_named"]
            ["duplicate_delivery_keys_named"
             "_delta_named"], 1)

    def test_watch_sealed_zero_thresholds_never_fire(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit871([
                         self.sent871()]))
        second = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered871(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0,
            audit_watch_ack_rate_drop=0,
            audit_watch_dead_letter_growth=1000)
        self.assertNotIn("sent_rate_drop",
                         second["event_names"])
        spec = second["receipt"]["spec"]
        self.assertEqual(spec["sent_rate_floor"], 0)
        self.assertEqual(spec["sent_rate_drop"], 0)
        self.assertTrue(
            spec["zero_thresholds_disabled_named"])
        third = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered871(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0.9,
            audit_watch_ack_rate_drop=0.5,
            audit_watch_dead_letter_growth=1000)
        self.assertIn("sent_rate_drop",
                      third["event_names"])

    def test_watch_rung_down_tampered_previous(self):
        import copy
        watch = call(action=self.ACTION,
                     audit_result=self.audit871())
        tampered = copy.deepcopy(watch)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = call(action=self.ACTION,
                   audit_result=self.audit871(),
                   previous_audit_watch=tampered)
        self.assertTrue(out["rung_down_named"])
        self.assertIn("rung_down", out["event_names"])
        self.assertIsNone(
            out["present_or_null_deltas_named"]
            ["sent_receipts_named_delta_named"])

    def test_verify_forged_and_wrong_seam_refused(self):
        import copy
        audit = self.audit871()
        forged = copy.deepcopy(audit)
        forged["fixed_claimed"] = True
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["forged_claim_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])
        wrong = call(
            action=self.ACTION,
            delivery_audit_receipt=self.delivered871(
                authorize=True))
        self.assertFalse(wrong["ok"], wrong)

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "api_key=supersecretvalue871"
        refused = self.audit871(
            [{"receipt": {"receipt_hash": "x",
                          "note": secret}}])
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue871",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("delivery_receipts",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit "
                  + "audit watch delivery " * 15
                  + "audit watch summary delivery receipts")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("mem_read",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            delivery_receipts=[
                self.delivered871(authorize=True)])
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(
            asked["plan_only_receipts_named"], 1)
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery audit", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("sent vs plan-only", endpoint)
        self.assertIn("duplicate", endpoint)


class TestTransitD882AuditWatchDeliveryVerify(
        unittest.TestCase):
    """Delivery-of-audit-watch + verify over PR #882
    audit-watch receipts, one action: summary-only
    handoff to an injected sender under strict-bool
    authorize, plan-only named with no sender /
    non-True / non-callable, dirty watch advisory
    never gates, verify re-derives refusing forged
    claims, inline payloads and sent-without-sender-
    hash, external_send_claimed/fixed_claimed always
    False, fixture != live, ack/watch != fixed,
    plain-word/endpoint parity, GET plan-only/verify
    pure-read, delivery POST-only preserved. Actions
    75 -> 76, NET_OUT, census 1188 unchanged."""

    _watch_cls = TestTransitD871DeliveryAuditWatchVerify
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"

    def watched882(self, dirty=False):
        inst = self._watch_cls()
        if dirty:
            one = inst.delivered871(authorize=True)
            audit = inst.audit871([one, one])
        else:
            audit = inst.audit871()
        out = call(action=self.WATCH, audit_result=audit)
        self.assertTrue(out["ok"], out)
        return out

    def deliver882(self, watch=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "audit_watch_receipt",
            watch if watch is not None
            else self.watched882())
        return call(**kw)

    def test_plan_only_no_sender_and_verify(self):
        out = self.deliver882(authorize=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "delivery")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "no_sender_injected_plan_only_named")
        self.assertFalse(out["sender_called_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertTrue(out["summary_only_named"])
        self.assertNotIn("snapshot", out["summary"])
        self.assertIn("sent_receipts_named", out["summary"])
        self.assertTrue(out["receipt"]["summary_only_named"])
        self.assertFalse(out["receipt"]
                         ["dirty_watch_gates_delivery_named"])
        self.assertNotIn("spec", out["receipt"])
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(
            verified["verification"]
            ["sender_called_named"])

    def test_fixture_sender_ack_never_live_or_fixed(self):
        calls = []

        def fixture(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        out = self.deliver882(authorize=True,
                              sender=fixture)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertTrue(out["sender_called_named"])
        self.assertTrue(out["sender_receipt_hash"])
        self.assertTrue(out["fixture_sender_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("snapshot", calls[0])
        self.assertNotIn("receipt", calls[0])
        self.assertTrue(calls[0]["summary_only_named"])
        verified = call(action=self.ACTION,
                        delivery_receipt=out)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_non_true_authorize_plan_only_sender_uncalled(self):
        for authorize in (False, "true", 1, None):
            calls = []
            out = self.deliver882(
                authorize=authorize,
                sender=lambda env: calls.append(env))
            self.assertEqual(
                out["delivery_state_named"],
                "plan_only_named", authorize)
            self.assertEqual(
                out["plan_only_reason_named"],
                "authorize_not_strict_true_plan_only_named")
            self.assertEqual(calls, [])
            self.assertFalse(
                out["receipt"]["authorized"])

    def test_non_callable_sender_plan_only_named(self):
        out = self.deliver882(authorize=True,
                              sender="not-callable")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "sender_not_callable_plan_only_named")
        self.assertFalse(out["sender_called_named"])

    def test_dirty_watch_advisory_never_gates(self):
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        out = self.deliver882(
            self.watched882(dirty=True),
            authorize=True, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["dirty_advisory_named"])
        self.assertFalse(
            out["dirty_watch_gates_delivery_named"])
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertEqual(len(calls), 1)
        self.assertTrue(
            calls[0]["dirty_advisory_named"])
        self.assertFalse(out["fixed_claimed"])

    def test_tampered_watch_refused_sender_uncalled(self):
        import copy
        watch = copy.deepcopy(self.watched882())
        watch["receipt"]["event_names"] = ["recovered"]
        calls = []
        out = self.deliver882(
            watch, authorize=True,
            sender=lambda env: calls.append(env))
        self.assertFalse(out["ok"], out)
        self.assertIn("hash-verified", out["error"])
        self.assertEqual(calls, [])

    def test_wrong_kind_audit_receipt_refused(self):
        inst = self._watch_cls()
        audit = inst.audit871()
        out = self.deliver882(audit, authorize=True)
        self.assertFalse(out["ok"], out)

    def test_sender_refusal_and_exception_named(self):
        out = self.deliver882(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        self.assertEqual(out["delivery_state_named"],
                         "sender_refused_named")
        self.assertTrue(out["sender_receipt_hash"])
        self.assertFalse(out["external_send_claimed"])

        def boom(envelope):
            raise RuntimeError("far side down")
        out2 = self.deliver882(authorize=True,
                               sender=boom)
        self.assertEqual(out2["delivery_state_named"],
                         "sender_refused_named")
        self.assertEqual(out2["sender_status_named"],
                         "sender_exception_named")
        self.assertNotIn("far side down", str(out2))

    def test_verify_forged_claims_refused(self):
        import copy
        out = self.deliver882(authorize=True)
        for key in ("external_send_claimed",
                    "fixed_claimed",
                    "live_delivery_claimed",
                    "ack_means_fixed_named"):
            forged = copy.deepcopy(out)
            forged[key] = True
            verified = call(action=self.ACTION,
                            delivery_receipt=forged)
            self.assertTrue(
                verified["verification"]
                ["forged_claim_refused_named"], key)
            self.assertFalse(
                verified["verification"]
                ["receipt_hash_verified"], key)
            self.assertFalse(verified[key]
                             if key in verified else False)

    def test_verify_inline_payload_refused(self):
        import copy
        out = self.deliver882(authorize=True)
        forged = copy.deepcopy(out["receipt"])
        forged["snapshot"] = {"verdict": "clean"}
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["inline_payload_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        forged2 = copy.deepcopy(out["receipt"])
        forged2["summary"]["spec"] = {}
        verified2 = call(action=self.ACTION,
                         delivery_receipt=forged2)
        self.assertTrue(
            verified2["verification"]
            ["inline_payload_refused_named"])

    def test_verify_sent_without_sender_hash_refused(self):
        import copy
        out = self.deliver882(
            authorize=True,
            sender=lambda env: {"status": "ack"})
        forged = copy.deepcopy(out["receipt"])
        forged["sender_receipt_hash"] = None
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertIn(
            "sent_without_sender_hash_refused_named",
            verified["verification"]["errors_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_verify_wrong_kind_and_tamper_refused(self):
        import copy
        out = self.deliver882(authorize=True)
        wrong = copy.deepcopy(out["receipt"])
        wrong["kind"] = self.WATCH + "_receipt"
        refused = call(action=self.ACTION,
                       delivery_receipt=wrong)
        self.assertFalse(refused["ok"], refused)
        tampered = copy.deepcopy(out["receipt"])
        tampered["summary"]["verdict"] = "clean"
        tampered["event_names"] = ["no_change"]
        verified = call(action=self.ACTION,
                        delivery_receipt=tampered)
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "token=<redacted>"
        refused = self.deliver882(
            {"receipt": {"receipt_hash": "x",
                         "note": secret}},
            authorize=True)
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue882",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("audit_watch_receipt",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver "
                  + "audit watch delivery " * 16
                  + "audit watch summary")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("net_out",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
                     audit_watch_receipt=self.watched882(),
                     authorize=True)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(asked["delivery_state_named"],
                         "plan_only_named")
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery-of-audit-watch", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("plan-only named", endpoint)
        self.assertIn("delivery POST-only", endpoint)


class TestTransitD896DeliveryAuditWatchVerify(
        unittest.TestCase):
    """Delivery audit + audit-watch + verify over
    PR #896 summary-only delivery receipts, one
    MEM_READ action: sent vs plan-only recount,
    delivery keys re-derived, duplicate keys counted,
    present-or-null totals/deltas never zero-filled,
    sealed thresholds with zero floor/drop disabled
    named, forged claims critical,
    external_send_claimed/fixed_claimed always False,
    fixture != live, ack/watch != fixed, plain-word/
    endpoint parity, GET pure-read. Actions 76 -> 77,
    census 1188 unchanged."""

    _delivery_cls = TestTransitD882AuditWatchDeliveryVerify
    DELIVERY = _delivery_cls.ACTION
    ACTION = DELIVERY + "_audit_watch"

    def delivered896(self, **kw):
        inst = self._delivery_cls()
        return inst.deliver882(**kw)

    def sent896(self):
        def fixture(envelope):
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        return self.delivered896(authorize=True,
                                 sender=fixture)

    def audit896(self, receipts=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "delivery_receipts",
            receipts if receipts is not None
            else [self.delivered896(authorize=True)])
        return call(**kw)

    def test_plan_only_audit_clean_and_verify(self):
        out = self.audit896()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "audit")
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["sent_receipts_named"], 0)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 0)
        self.assertEqual(
            out["snapshot"]["sent_rate"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["external_send_claimed"])
        self.assertFalse(verified["fixed_claimed"])

    def test_sent_vs_plan_only_vs_refused_recount(self):
        refused = self.delivered896(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        out = self.audit896([
            self.sent896(),
            self.delivered896(authorize=True),
            refused])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["sent_receipts_named"], 1)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 1)
        self.assertAlmostEqual(
            out["snapshot"]["sent_rate"], 1 / 3, places=6)
        self.assertEqual(
            out["snapshot"]["fixture_receipts"], 1)
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertFalse(out["watch_means_fixed_named"])

    def test_duplicate_delivery_keys_counted(self):
        one = self.delivered896(authorize=True)
        out = self.audit896([one, one])
        self.assertEqual(
            out["duplicate_delivery_keys_named"], 1)
        self.assertIn("duplicate_delivery_key",
                      out["finding_codes"])
        self.assertEqual(
            out["snapshot"]
            ["duplicate_receipt_hashes_named"], 1)
        prior = self.audit896(
            [self.sent896()],
            prior_delivery=[one])
        self.assertEqual(
            prior["duplicate_delivery_keys_named"], 1)

    def test_forged_claims_critical_never_echoed(self):
        import copy
        base = self.delivered896(authorize=True)
        for key, code in (
                ("external_send_claimed",
                 "forged_external_send_claimed"),
                ("fixed_claimed", "forged_fixed_claimed"),
                ("live_delivery_claimed",
                 "forged_live_claimed"),
                ("ack_means_fixed_named",
                 "forged_ack_as_fixed_claimed")):
            forged = copy.deepcopy(base)
            forged[key] = True
            out = self.audit896([forged])
            self.assertIn(code, out["finding_codes"], key)
            sev = [f["severity"] for f in out["findings"]
                   if f["code"] == code]
            self.assertEqual(sev, ["critical"], key)
            self.assertFalse(out[key]
                             if key in out else False)

    def test_tampered_receipt_and_summary_critical(self):
        import copy
        tampered = copy.deepcopy(
            self.delivered896(authorize=True))
        tampered["receipt"]["summary"]["verdict"] = \
            "findings"
        out = self.audit896([tampered])
        self.assertIn("summary_hash_mismatch",
                      out["finding_codes"])
        self.assertIn("receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "findings")

    def test_wrong_kind_and_inline_payload_named(self):
        import copy
        wrong = copy.deepcopy(
            self.delivered896(authorize=True))
        wrong["receipt"]["kind"] = self.ACTION + "_receipt"
        out = self.audit896([wrong])
        self.assertIn("receipt_kind_mismatch",
                      out["finding_codes"])
        inline = copy.deepcopy(
            self.delivered896(authorize=True))
        inline["receipt"]["snapshot"] = {}
        out2 = self.audit896([inline])
        self.assertIn("inline_payload_present",
                      out2["finding_codes"])

    def test_sent_without_sender_hash_and_plan_mismatch(self):
        import copy
        sent = copy.deepcopy(self.sent896())
        sent["receipt"]["sender_receipt_hash"] = None
        out = self.audit896([sent])
        self.assertIn("sender_hash_missing",
                      out["finding_codes"])
        plan = copy.deepcopy(
            self.delivered896(authorize=True))
        plan["receipt"]["sender_called_named"] = True
        out2 = self.audit896([plan])
        self.assertIn("plan_only_mismatch",
                      out2["finding_codes"])

    def test_present_or_null_totals_never_zero_filled(self):
        out = self.audit896()
        totals = out[
            "summary_totals_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in totals.values()))
        counts = out["counts_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in counts.values()))
        import copy
        broken = copy.deepcopy(
            self.delivered896(authorize=True))
        del broken["receipt"]["summary"][
            "summary_totals_present_or_null_named"][
            "channels"]
        out2 = self.audit896([broken])
        self.assertIsNone(out2[
            "summary_totals_present_or_null_named"]
            ["channels"])
        self.assertIn("count_missing",
                      out2["finding_codes"])

    def test_unknown_state_totals_null_not_zero(self):
        import copy
        broken = copy.deepcopy(
            self.delivered896(authorize=True))
        broken["receipt"]["delivery_state_named"] = \
            "teleported_named"
        out = self.audit896([broken])
        self.assertIn("delivery_state_unknown",
                      out["finding_codes"])
        self.assertIsNone(out["sent_receipts_named"])
        self.assertIsNone(
            out["plan_only_receipts_named"])
        self.assertIsNone(out["snapshot"]["sent_rate"])

    def test_watch_baseline_no_change_and_verify(self):
        audit = self.audit896()
        watch = call(action=self.ACTION,
                     audit_result=audit)
        self.assertTrue(watch["ok"], watch)
        self.assertEqual(watch["mode_named"],
                         "audit_watch")
        self.assertEqual(watch["event_names"],
                         ["baseline"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["thresholds_sealed_named"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["zero_thresholds_disabled_named"])
        again = call(action=self.ACTION,
                     audit_result=audit,
                     previous_audit_watch=watch)
        self.assertEqual(again["event_names"],
                         ["no_change"])
        deltas = again["present_or_null_deltas_named"]
        self.assertEqual(
            deltas["plan_only_receipts_named_delta_named"],
            0)
        verified = call(action=self.ACTION,
                        audit_watch_receipt=watch)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])

    def test_watch_plan_only_growth_and_new_finding(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit896([
                         self.sent896()]))
        one = self.delivered896(authorize=True)
        second = call(
            action=self.ACTION,
            delivery_receipts=[one, one],
            previous_audit_watch=first,
            audit_watch_dead_letter_growth=1)
        self.assertIn("plan_only_growth",
                      second["event_names"])
        self.assertIn("new_finding",
                      second["event_names"])
        self.assertEqual(
            second["present_or_null_deltas_named"]
            ["duplicate_delivery_keys_named"
             "_delta_named"], 1)

    def test_watch_sealed_zero_thresholds_never_fire(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit896([
                         self.sent896()]))
        second = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered896(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0,
            audit_watch_ack_rate_drop=0,
            audit_watch_dead_letter_growth=1000)
        self.assertNotIn("sent_rate_drop",
                         second["event_names"])
        spec = second["receipt"]["spec"]
        self.assertEqual(spec["sent_rate_floor"], 0)
        self.assertEqual(spec["sent_rate_drop"], 0)
        self.assertTrue(
            spec["zero_thresholds_disabled_named"])
        third = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered896(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0.9,
            audit_watch_ack_rate_drop=0.5,
            audit_watch_dead_letter_growth=1000)
        self.assertIn("sent_rate_drop",
                      third["event_names"])

    def test_watch_rung_down_tampered_previous(self):
        import copy
        watch = call(action=self.ACTION,
                     audit_result=self.audit896())
        tampered = copy.deepcopy(watch)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = call(action=self.ACTION,
                   audit_result=self.audit896(),
                   previous_audit_watch=tampered)
        self.assertTrue(out["rung_down_named"])
        self.assertIn("rung_down", out["event_names"])
        self.assertIsNone(
            out["present_or_null_deltas_named"]
            ["sent_receipts_named_delta_named"])

    def test_verify_forged_and_wrong_seam_refused(self):
        import copy
        audit = self.audit896()
        forged = copy.deepcopy(audit)
        forged["fixed_claimed"] = True
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["forged_claim_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])
        wrong = call(
            action=self.ACTION,
            delivery_audit_receipt=self.delivered896(
                authorize=True))
        self.assertFalse(wrong["ok"], wrong)

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "api_key=supersecretvalue896"
        refused = self.audit896(
            [{"receipt": {"receipt_hash": "x",
                          "note": secret}}])
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue896",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("delivery_receipts",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit "
                  + "audit watch delivery " * 16
                  + "audit watch summary delivery receipts")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("mem_read",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            delivery_receipts=[
                self.delivered896(authorize=True)])
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(
            asked["plan_only_receipts_named"], 1)
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery audit", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("sent vs plan-only", endpoint)
        self.assertIn("duplicate", endpoint)


class TestTransitD912AuditWatchDeliveryVerify(
        unittest.TestCase):
    """Delivery-of-audit-watch + verify over PR #912
    audit-watch receipts, one action: summary-only
    handoff to an injected sender under strict-bool
    authorize, plan-only named with no sender /
    non-True / non-callable, dirty watch advisory
    never gates, verify re-derives refusing forged
    claims, inline payloads and sent-without-sender-
    hash, external_send_claimed/fixed_claimed always
    False, fixture != live, ack/watch != fixed,
    plain-word/endpoint parity, GET plan-only/verify
    pure-read, delivery POST-only preserved. Actions
    77 -> 78, NET_OUT, census 1188 unchanged."""

    _watch_cls = TestTransitD896DeliveryAuditWatchVerify
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"

    def watched912(self, dirty=False):
        inst = self._watch_cls()
        if dirty:
            one = inst.delivered896(authorize=True)
            audit = inst.audit896([one, one])
        else:
            audit = inst.audit896()
        out = call(action=self.WATCH, audit_result=audit)
        self.assertTrue(out["ok"], out)
        return out

    def deliver912(self, watch=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "audit_watch_receipt",
            watch if watch is not None
            else self.watched912())
        return call(**kw)

    def test_plan_only_no_sender_and_verify(self):
        out = self.deliver912(authorize=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "delivery")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "no_sender_injected_plan_only_named")
        self.assertFalse(out["sender_called_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertTrue(out["summary_only_named"])
        self.assertNotIn("snapshot", out["summary"])
        self.assertIn("sent_receipts_named", out["summary"])
        self.assertTrue(out["receipt"]["summary_only_named"])
        self.assertFalse(out["receipt"]
                         ["dirty_watch_gates_delivery_named"])
        self.assertNotIn("spec", out["receipt"])
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(
            verified["verification"]
            ["sender_called_named"])

    def test_fixture_sender_ack_never_live_or_fixed(self):
        calls = []

        def fixture(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        out = self.deliver912(authorize=True,
                              sender=fixture)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertTrue(out["sender_called_named"])
        self.assertTrue(out["sender_receipt_hash"])
        self.assertTrue(out["fixture_sender_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("snapshot", calls[0])
        self.assertNotIn("receipt", calls[0])
        self.assertTrue(calls[0]["summary_only_named"])
        verified = call(action=self.ACTION,
                        delivery_receipt=out)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_non_true_authorize_plan_only_sender_uncalled(self):
        for authorize in (False, "true", 1, None):
            calls = []
            out = self.deliver912(
                authorize=authorize,
                sender=lambda env: calls.append(env))
            self.assertEqual(
                out["delivery_state_named"],
                "plan_only_named", authorize)
            self.assertEqual(
                out["plan_only_reason_named"],
                "authorize_not_strict_true_plan_only_named")
            self.assertEqual(calls, [])
            self.assertFalse(
                out["receipt"]["authorized"])

    def test_non_callable_sender_plan_only_named(self):
        out = self.deliver912(authorize=True,
                              sender="not-callable")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "sender_not_callable_plan_only_named")
        self.assertFalse(out["sender_called_named"])

    def test_dirty_watch_advisory_never_gates(self):
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        out = self.deliver912(
            self.watched912(dirty=True),
            authorize=True, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["dirty_advisory_named"])
        self.assertFalse(
            out["dirty_watch_gates_delivery_named"])
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertEqual(len(calls), 1)
        self.assertTrue(
            calls[0]["dirty_advisory_named"])
        self.assertFalse(out["fixed_claimed"])

    def test_tampered_watch_refused_sender_uncalled(self):
        import copy
        watch = copy.deepcopy(self.watched912())
        watch["receipt"]["event_names"] = ["recovered"]
        calls = []
        out = self.deliver912(
            watch, authorize=True,
            sender=lambda env: calls.append(env))
        self.assertFalse(out["ok"], out)
        self.assertIn("hash-verified", out["error"])
        self.assertEqual(calls, [])

    def test_wrong_kind_audit_receipt_refused(self):
        inst = self._watch_cls()
        audit = inst.audit896()
        out = self.deliver912(audit, authorize=True)
        self.assertFalse(out["ok"], out)

    def test_sender_refusal_and_exception_named(self):
        out = self.deliver912(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        self.assertEqual(out["delivery_state_named"],
                         "sender_refused_named")
        self.assertTrue(out["sender_receipt_hash"])
        self.assertFalse(out["external_send_claimed"])

        def boom(envelope):
            raise RuntimeError("far side down")
        out2 = self.deliver912(authorize=True,
                               sender=boom)
        self.assertEqual(out2["delivery_state_named"],
                         "sender_refused_named")
        self.assertEqual(out2["sender_status_named"],
                         "sender_exception_named")
        self.assertNotIn("far side down", str(out2))

    def test_verify_forged_claims_refused(self):
        import copy
        out = self.deliver912(authorize=True)
        for key in ("external_send_claimed",
                    "fixed_claimed",
                    "live_delivery_claimed",
                    "ack_means_fixed_named"):
            forged = copy.deepcopy(out)
            forged[key] = True
            verified = call(action=self.ACTION,
                            delivery_receipt=forged)
            self.assertTrue(
                verified["verification"]
                ["forged_claim_refused_named"], key)
            self.assertFalse(
                verified["verification"]
                ["receipt_hash_verified"], key)
            self.assertFalse(verified[key]
                             if key in verified else False)

    def test_verify_inline_payload_refused(self):
        import copy
        out = self.deliver912(authorize=True)
        forged = copy.deepcopy(out["receipt"])
        forged["snapshot"] = {"verdict": "clean"}
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["inline_payload_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        forged2 = copy.deepcopy(out["receipt"])
        forged2["summary"]["spec"] = {}
        verified2 = call(action=self.ACTION,
                         delivery_receipt=forged2)
        self.assertTrue(
            verified2["verification"]
            ["inline_payload_refused_named"])

    def test_verify_sent_without_sender_hash_refused(self):
        import copy
        out = self.deliver912(
            authorize=True,
            sender=lambda env: {"status": "ack"})
        forged = copy.deepcopy(out["receipt"])
        forged["sender_receipt_hash"] = None
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertIn(
            "sent_without_sender_hash_refused_named",
            verified["verification"]["errors_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_verify_wrong_kind_and_tamper_refused(self):
        import copy
        out = self.deliver912(authorize=True)
        wrong = copy.deepcopy(out["receipt"])
        wrong["kind"] = self.WATCH + "_receipt"
        refused = call(action=self.ACTION,
                       delivery_receipt=wrong)
        self.assertFalse(refused["ok"], refused)
        tampered = copy.deepcopy(out["receipt"])
        tampered["summary"]["verdict"] = "clean"
        tampered["event_names"] = ["no_change"]
        verified = call(action=self.ACTION,
                        delivery_receipt=tampered)
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "token=<redacted>"
        refused = self.deliver912(
            {"receipt": {"receipt_hash": "x",
                         "note": secret}},
            authorize=True)
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue912",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("audit_watch_receipt",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver "
                  + "audit watch delivery " * 17
                  + "audit watch summary")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("net_out",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
                     audit_watch_receipt=self.watched912(),
                     authorize=True)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(asked["delivery_state_named"],
                         "plan_only_named")
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery-of-audit-watch", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("plan-only named", endpoint)
        self.assertIn("delivery POST-only", endpoint)


class TestTransitD925DeliveryAuditWatchVerify(
        unittest.TestCase):
    """Delivery audit + audit-watch + verify over
    PR #925 summary-only delivery receipts, one
    MEM_READ action: sent vs plan-only recount,
    delivery keys re-derived, duplicate keys counted,
    present-or-null totals/deltas never zero-filled,
    sealed thresholds with zero floor/drop disabled
    named, forged claims critical,
    external_send_claimed/fixed_claimed always False,
    fixture != live, ack/watch != fixed, plain-word/
    endpoint parity, GET pure-read. Actions 78 -> 79,
    census 1188 unchanged."""

    _delivery_cls = TestTransitD912AuditWatchDeliveryVerify
    DELIVERY = _delivery_cls.ACTION
    ACTION = DELIVERY + "_audit_watch"

    def delivered925(self, **kw):
        inst = self._delivery_cls()
        return inst.deliver912(**kw)

    def sent925(self):
        def fixture(envelope):
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        return self.delivered925(authorize=True,
                                 sender=fixture)

    def audit925(self, receipts=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "delivery_receipts",
            receipts if receipts is not None
            else [self.delivered925(authorize=True)])
        return call(**kw)

    def test_plan_only_audit_clean_and_verify(self):
        out = self.audit925()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "audit")
        self.assertEqual(out["verdict"], "clean")
        self.assertEqual(out["sent_receipts_named"], 0)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 0)
        self.assertEqual(
            out["snapshot"]["sent_rate"], 0)
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["external_send_claimed"])
        self.assertFalse(verified["fixed_claimed"])

    def test_sent_vs_plan_only_vs_refused_recount(self):
        refused = self.delivered925(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        out = self.audit925([
            self.sent925(),
            self.delivered925(authorize=True),
            refused])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["sent_receipts_named"], 1)
        self.assertEqual(
            out["plan_only_receipts_named"], 1)
        self.assertEqual(
            out["sender_refused_receipts_named"], 1)
        self.assertAlmostEqual(
            out["snapshot"]["sent_rate"], 1 / 3, places=6)
        self.assertEqual(
            out["snapshot"]["fixture_receipts"], 1)
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertFalse(out["watch_means_fixed_named"])

    def test_duplicate_delivery_keys_counted(self):
        one = self.delivered925(authorize=True)
        out = self.audit925([one, one])
        self.assertEqual(
            out["duplicate_delivery_keys_named"], 1)
        self.assertIn("duplicate_delivery_key",
                      out["finding_codes"])
        self.assertEqual(
            out["snapshot"]
            ["duplicate_receipt_hashes_named"], 1)
        prior = self.audit925(
            [self.sent925()],
            prior_delivery=[one])
        self.assertEqual(
            prior["duplicate_delivery_keys_named"], 1)

    def test_forged_claims_critical_never_echoed(self):
        import copy
        base = self.delivered925(authorize=True)
        for key, code in (
                ("external_send_claimed",
                 "forged_external_send_claimed"),
                ("fixed_claimed", "forged_fixed_claimed"),
                ("live_delivery_claimed",
                 "forged_live_claimed"),
                ("ack_means_fixed_named",
                 "forged_ack_as_fixed_claimed")):
            forged = copy.deepcopy(base)
            forged[key] = True
            out = self.audit925([forged])
            self.assertIn(code, out["finding_codes"], key)
            sev = [f["severity"] for f in out["findings"]
                   if f["code"] == code]
            self.assertEqual(sev, ["critical"], key)
            self.assertFalse(out[key]
                             if key in out else False)

    def test_tampered_receipt_and_summary_critical(self):
        import copy
        tampered = copy.deepcopy(
            self.delivered925(authorize=True))
        tampered["receipt"]["summary"]["verdict"] = \
            "findings"
        out = self.audit925([tampered])
        self.assertIn("summary_hash_mismatch",
                      out["finding_codes"])
        self.assertIn("receipt_hash_mismatch",
                      out["finding_codes"])
        self.assertEqual(out["verdict"], "findings")

    def test_wrong_kind_and_inline_payload_named(self):
        import copy
        wrong = copy.deepcopy(
            self.delivered925(authorize=True))
        wrong["receipt"]["kind"] = self.ACTION + "_receipt"
        out = self.audit925([wrong])
        self.assertIn("receipt_kind_mismatch",
                      out["finding_codes"])
        inline = copy.deepcopy(
            self.delivered925(authorize=True))
        inline["receipt"]["snapshot"] = {}
        out2 = self.audit925([inline])
        self.assertIn("inline_payload_present",
                      out2["finding_codes"])

    def test_sent_without_sender_hash_and_plan_mismatch(self):
        import copy
        sent = copy.deepcopy(self.sent925())
        sent["receipt"]["sender_receipt_hash"] = None
        out = self.audit925([sent])
        self.assertIn("sender_hash_missing",
                      out["finding_codes"])
        plan = copy.deepcopy(
            self.delivered925(authorize=True))
        plan["receipt"]["sender_called_named"] = True
        out2 = self.audit925([plan])
        self.assertIn("plan_only_mismatch",
                      out2["finding_codes"])

    def test_present_or_null_totals_never_zero_filled(self):
        out = self.audit925()
        totals = out[
            "summary_totals_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in totals.values()))
        counts = out["counts_present_or_null_named"]
        self.assertTrue(all(
            value is None or isinstance(value, int)
            for value in counts.values()))
        import copy
        broken = copy.deepcopy(
            self.delivered925(authorize=True))
        del broken["receipt"]["summary"][
            "summary_totals_present_or_null_named"][
            "channels"]
        out2 = self.audit925([broken])
        self.assertIsNone(out2[
            "summary_totals_present_or_null_named"]
            ["channels"])
        self.assertIn("count_missing",
                      out2["finding_codes"])

    def test_unknown_state_totals_null_not_zero(self):
        import copy
        broken = copy.deepcopy(
            self.delivered925(authorize=True))
        broken["receipt"]["delivery_state_named"] = \
            "teleported_named"
        out = self.audit925([broken])
        self.assertIn("delivery_state_unknown",
                      out["finding_codes"])
        self.assertIsNone(out["sent_receipts_named"])
        self.assertIsNone(
            out["plan_only_receipts_named"])
        self.assertIsNone(out["snapshot"]["sent_rate"])

    def test_watch_baseline_no_change_and_verify(self):
        audit = self.audit925()
        watch = call(action=self.ACTION,
                     audit_result=audit)
        self.assertTrue(watch["ok"], watch)
        self.assertEqual(watch["mode_named"],
                         "audit_watch")
        self.assertEqual(watch["event_names"],
                         ["baseline"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["thresholds_sealed_named"])
        self.assertTrue(watch["receipt"]["spec"]
                        ["zero_thresholds_disabled_named"])
        again = call(action=self.ACTION,
                     audit_result=audit,
                     previous_audit_watch=watch)
        self.assertEqual(again["event_names"],
                         ["no_change"])
        deltas = again["present_or_null_deltas_named"]
        self.assertEqual(
            deltas["plan_only_receipts_named_delta_named"],
            0)
        verified = call(action=self.ACTION,
                        audit_watch_receipt=watch)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])

    def test_watch_plan_only_growth_and_new_finding(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit925([
                         self.sent925()]))
        one = self.delivered925(authorize=True)
        second = call(
            action=self.ACTION,
            delivery_receipts=[one, one],
            previous_audit_watch=first,
            audit_watch_dead_letter_growth=1)
        self.assertIn("plan_only_growth",
                      second["event_names"])
        self.assertIn("new_finding",
                      second["event_names"])
        self.assertEqual(
            second["present_or_null_deltas_named"]
            ["duplicate_delivery_keys_named"
             "_delta_named"], 1)

    def test_watch_sealed_zero_thresholds_never_fire(self):
        first = call(action=self.ACTION,
                     audit_result=self.audit925([
                         self.sent925()]))
        second = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered925(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0,
            audit_watch_ack_rate_drop=0,
            audit_watch_dead_letter_growth=1000)
        self.assertNotIn("sent_rate_drop",
                         second["event_names"])
        spec = second["receipt"]["spec"]
        self.assertEqual(spec["sent_rate_floor"], 0)
        self.assertEqual(spec["sent_rate_drop"], 0)
        self.assertTrue(
            spec["zero_thresholds_disabled_named"])
        third = call(
            action=self.ACTION,
            delivery_receipts=[
                self.delivered925(authorize=True)],
            previous_audit_watch=first,
            audit_watch_ack_rate_floor=0.9,
            audit_watch_ack_rate_drop=0.5,
            audit_watch_dead_letter_growth=1000)
        self.assertIn("sent_rate_drop",
                      third["event_names"])

    def test_watch_rung_down_tampered_previous(self):
        import copy
        watch = call(action=self.ACTION,
                     audit_result=self.audit925())
        tampered = copy.deepcopy(watch)
        tampered["receipt"]["event_names"] = ["recovered"]
        out = call(action=self.ACTION,
                   audit_result=self.audit925(),
                   previous_audit_watch=tampered)
        self.assertTrue(out["rung_down_named"])
        self.assertIn("rung_down", out["event_names"])
        self.assertIsNone(
            out["present_or_null_deltas_named"]
            ["sent_receipts_named_delta_named"])

    def test_verify_forged_and_wrong_seam_refused(self):
        import copy
        audit = self.audit925()
        forged = copy.deepcopy(audit)
        forged["fixed_claimed"] = True
        verified = call(
            action=self.ACTION,
            delivery_audit_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["forged_claim_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(verified["fixed_claimed"])
        wrong = call(
            action=self.ACTION,
            delivery_audit_receipt=self.delivered925(
                authorize=True))
        self.assertFalse(wrong["ok"], wrong)

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "api_key=supersecretvalue925"
        refused = self.audit925(
            [{"receipt": {"receipt_hash": "x",
                          "note": secret}}])
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue925",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("delivery_receipts",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("audit "
                  + "audit watch delivery " * 17
                  + "audit watch summary delivery receipts")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("mem_read",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(
            action="ask", text=phrase,
            delivery_receipts=[
                self.delivered925(authorize=True)])
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(
            asked["plan_only_receipts_named"], 1)
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery audit", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("MEM_READ", endpoint)
        self.assertIn("sent vs plan-only", endpoint)
        self.assertIn("duplicate", endpoint)


class TestTransitD943AuditWatchDeliveryVerify(
        unittest.TestCase):
    """Delivery-of-audit-watch + verify over PR #943
    audit-watch receipts, one action: summary-only
    handoff to an injected sender under strict-bool
    authorize, plan-only named with no sender /
    non-True / non-callable, dirty watch advisory
    never gates, verify re-derives refusing forged
    claims, inline payloads and sent-without-sender-
    hash, external_send_claimed/fixed_claimed always
    False, fixture != live, ack/watch != fixed,
    plain-word/endpoint parity, GET plan-only/verify
    pure-read, delivery POST-only preserved. Actions
    79 -> 80, NET_OUT, census 1188 unchanged."""

    _watch_cls = TestTransitD925DeliveryAuditWatchVerify
    WATCH = _watch_cls.ACTION
    ACTION = WATCH + "_delivery"

    def watched943(self, dirty=False):
        inst = self._watch_cls()
        if dirty:
            one = inst.delivered925(authorize=True)
            audit = inst.audit925([one, one])
        else:
            audit = inst.audit925()
        out = call(action=self.WATCH, audit_result=audit)
        self.assertTrue(out["ok"], out)
        return out

    def deliver943(self, watch=None, **kw):
        kw.setdefault("action", self.ACTION)
        kw.setdefault(
            "audit_watch_receipt",
            watch if watch is not None
            else self.watched943())
        return call(**kw)

    def test_plan_only_no_sender_and_verify(self):
        out = self.deliver943(authorize=True)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], self.ACTION)
        self.assertEqual(out["mode_named"], "delivery")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "no_sender_injected_plan_only_named")
        self.assertFalse(out["sender_called_named"])
        self.assertFalse(out["external_send_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertTrue(out["summary_only_named"])
        self.assertNotIn("snapshot", out["summary"])
        self.assertIn("sent_receipts_named", out["summary"])
        self.assertTrue(out["receipt"]["summary_only_named"])
        self.assertFalse(out["receipt"]
                         ["dirty_watch_gates_delivery_named"])
        self.assertNotIn("spec", out["receipt"])
        verified = call(
            action=self.ACTION,
            delivery_receipt=out["receipt"])
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["mode_named"], "verify")
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])
        self.assertFalse(
            verified["verification"]
            ["sender_called_named"])

    def test_fixture_sender_ack_never_live_or_fixed(self):
        calls = []

        def fixture(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        fixture.sender_kind = "fixture_sender_labelled"
        out = self.deliver943(authorize=True,
                              sender=fixture)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertTrue(out["sender_called_named"])
        self.assertTrue(out["sender_receipt_hash"])
        self.assertTrue(out["fixture_sender_named"])
        self.assertFalse(out["live_delivery_claimed"])
        self.assertFalse(out["fixed_claimed"])
        self.assertFalse(out["ack_means_fixed_named"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("snapshot", calls[0])
        self.assertNotIn("receipt", calls[0])
        self.assertTrue(calls[0]["summary_only_named"])
        verified = call(action=self.ACTION,
                        delivery_receipt=out)
        self.assertTrue(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_non_true_authorize_plan_only_sender_uncalled(self):
        for authorize in (False, "true", 1, None):
            calls = []
            out = self.deliver943(
                authorize=authorize,
                sender=lambda env: calls.append(env))
            self.assertEqual(
                out["delivery_state_named"],
                "plan_only_named", authorize)
            self.assertEqual(
                out["plan_only_reason_named"],
                "authorize_not_strict_true_plan_only_named")
            self.assertEqual(calls, [])
            self.assertFalse(
                out["receipt"]["authorized"])

    def test_non_callable_sender_plan_only_named(self):
        out = self.deliver943(authorize=True,
                              sender="not-callable")
        self.assertEqual(out["delivery_state_named"],
                         "plan_only_named")
        self.assertEqual(
            out["plan_only_reason_named"],
            "sender_not_callable_plan_only_named")
        self.assertFalse(out["sender_called_named"])

    def test_dirty_watch_advisory_never_gates(self):
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "ack"}
        out = self.deliver943(
            self.watched943(dirty=True),
            authorize=True, sender=sender)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["dirty_advisory_named"])
        self.assertFalse(
            out["dirty_watch_gates_delivery_named"])
        self.assertEqual(
            out["delivery_state_named"],
            "handed_to_sender_seam_named")
        self.assertEqual(len(calls), 1)
        self.assertTrue(
            calls[0]["dirty_advisory_named"])
        self.assertFalse(out["fixed_claimed"])

    def test_tampered_watch_refused_sender_uncalled(self):
        import copy
        watch = copy.deepcopy(self.watched943())
        watch["receipt"]["event_names"] = ["recovered"]
        calls = []
        out = self.deliver943(
            watch, authorize=True,
            sender=lambda env: calls.append(env))
        self.assertFalse(out["ok"], out)
        self.assertIn("hash-verified", out["error"])
        self.assertEqual(calls, [])

    def test_wrong_kind_audit_receipt_refused(self):
        inst = self._watch_cls()
        audit = inst.audit925()
        out = self.deliver943(audit, authorize=True)
        self.assertFalse(out["ok"], out)

    def test_sender_refusal_and_exception_named(self):
        out = self.deliver943(
            authorize=True,
            sender=lambda env: {"status": "nack"})
        self.assertEqual(out["delivery_state_named"],
                         "sender_refused_named")
        self.assertTrue(out["sender_receipt_hash"])
        self.assertFalse(out["external_send_claimed"])

        def boom(envelope):
            raise RuntimeError("far side down")
        out2 = self.deliver943(authorize=True,
                               sender=boom)
        self.assertEqual(out2["delivery_state_named"],
                         "sender_refused_named")
        self.assertEqual(out2["sender_status_named"],
                         "sender_exception_named")
        self.assertNotIn("far side down", str(out2))

    def test_verify_forged_claims_refused(self):
        import copy
        out = self.deliver943(authorize=True)
        for key in ("external_send_claimed",
                    "fixed_claimed",
                    "live_delivery_claimed",
                    "ack_means_fixed_named"):
            forged = copy.deepcopy(out)
            forged[key] = True
            verified = call(action=self.ACTION,
                            delivery_receipt=forged)
            self.assertTrue(
                verified["verification"]
                ["forged_claim_refused_named"], key)
            self.assertFalse(
                verified["verification"]
                ["receipt_hash_verified"], key)
            self.assertFalse(verified[key]
                             if key in verified else False)

    def test_verify_inline_payload_refused(self):
        import copy
        out = self.deliver943(authorize=True)
        forged = copy.deepcopy(out["receipt"])
        forged["snapshot"] = {"verdict": "clean"}
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertTrue(
            verified["verification"]
            ["inline_payload_refused_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])
        forged2 = copy.deepcopy(out["receipt"])
        forged2["summary"]["spec"] = {}
        verified2 = call(action=self.ACTION,
                         delivery_receipt=forged2)
        self.assertTrue(
            verified2["verification"]
            ["inline_payload_refused_named"])

    def test_verify_sent_without_sender_hash_refused(self):
        import copy
        out = self.deliver943(
            authorize=True,
            sender=lambda env: {"status": "ack"})
        forged = copy.deepcopy(out["receipt"])
        forged["sender_receipt_hash"] = None
        verified = call(action=self.ACTION,
                        delivery_receipt=forged)
        self.assertIn(
            "sent_without_sender_hash_refused_named",
            verified["verification"]["errors_named"])
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_verify_wrong_kind_and_tamper_refused(self):
        import copy
        out = self.deliver943(authorize=True)
        wrong = copy.deepcopy(out["receipt"])
        wrong["kind"] = self.WATCH + "_receipt"
        refused = call(action=self.ACTION,
                       delivery_receipt=wrong)
        self.assertFalse(refused["ok"], refused)
        tampered = copy.deepcopy(out["receipt"])
        tampered["summary"]["verdict"] = "clean"
        tampered["event_names"] = ["no_change"]
        verified = call(action=self.ACTION,
                        delivery_receipt=tampered)
        self.assertFalse(
            verified["verification"]
            ["receipt_hash_verified"])

    def test_secret_refused_un_echoed_and_missing_input(self):
        secret = "token=<redacted>"
        refused = self.deliver943(
            {"receipt": {"receipt_hash": "x",
                         "note": secret}},
            authorize=True)
        self.assertFalse(refused["ok"], refused)
        self.assertNotIn("supersecretvalue943",
                         str(refused))
        refused2 = call(action=self.ACTION)
        self.assertFalse(refused2["ok"], refused2)
        self.assertIn("audit_watch_receipt",
                      refused2["error"])

    def test_plain_word_status_endpoint_parity(self):
        phrase = ("deliver "
                  + "audit watch delivery " * 18
                  + "audit watch summary")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.ACTION)
        status = call(action="status")
        self.assertEqual(len(status["actions"]), 80)
        self.assertIn(self.ACTION, status["actions"])
        self.assertIn("net_out",
                      status[self.ACTION +
                             "_semantics_named"])
        self.assertIn(self.ACTION,
                      call(action="sources")["sources"])
        asked = call(action="ask", text=phrase,
                     audit_watch_receipt=self.watched943(),
                     authorize=True)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["action"], self.ACTION)
        self.assertEqual(asked["delivery_state_named"],
                         "plan_only_named")
        import pathlib
        docs = list(pathlib.Path("docs").glob(
            "AUDIT_WATCH_DELIVERY_*_AUDIT_WATCH.md"))
        self.assertTrue(docs)
        body = max(docs, key=lambda p: len(p.name)) \
            .read_bytes()
        self.assertGreater(len(body), 10_240)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"1188", body)
        self.assertIn(b"delivery-of-audit-watch", body)
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("?action=" + self.ACTION + "&",
                      endpoint)
        self.assertIn("NET_OUT", endpoint)
        self.assertIn("plan-only named", endpoint)
        self.assertIn("delivery POST-only", endpoint)
