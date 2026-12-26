"""Route/places/chemistry organ: injected rungs, local tables.

No test touches the network; live shapes were probed against
Nominatim, Overpass, OSRM/FOSSGIS and PubChem before writing.
"""
from __future__ import annotations

import json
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
        return {"code": "Ok", "durations": [[0, 5467.4, None]],
                "distances": [[0, 130890.8, None]]}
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


class TestBreakerSeeds(unittest.TestCase):
    """Breaker PR74 findings: each probe must now refuse/name."""

    def test_convert_nonfinite_result_refused(self):
        out = call(action="convert", value=1e308, from_unit="km",
                   to_unit="mm")
        self.assertFalse(out["ok"])
        self.assertIn("not finite", out["error"])
        out = call(action="convert", value=1e308, from_unit="f",
                   to_unit="k")
        self.assertFalse(out["ok"])

    def test_formula_total_atom_cap(self):
        nested = "((((H10000)10000)10000)10000)10000"
        self.assertFalse(parse_formula(nested)["ok"])
        out = call(action="molar_mass", formula=nested)
        self.assertFalse(out["ok"])
        self.assertIn("total atom count", out["error"])
        # Under the cap still parses.
        self.assertEqual(parse_formula("(H10000)10"), {"H": 100000})

    def test_matrix_shape_refused(self):
        def bad_table(url, timeout_s=25, post_data=None):
            return {"code": "Ok", "durations": [[1]],
                    "distances": []}
        out = route_place_chem(
            action="matrix", origins="6.5,3.3;7.3,3.9",
            destinations="6.5,3.3;7.3,3.9", fetch=bad_table,
            now=0.0)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("matrix rung shape", out["error"])

    def test_route_shape_refused(self):
        def bad_route(url, timeout_s=25, post_data=None):
            return {"code": "Ok", "routes": [
                {"distance": float("inf"), "duration": 1,
                 "legs": []}], "waypoints": []}
        out = route_place_chem(
            action="route", points="6.5,3.3;7.3,3.9",
            fetch=bad_route, now=0.0)
        self.assertFalse(out["ok"])
        self.assertIn("route rung shape", out["error"])

    def test_ask_profile_place_names_do_not_set_mode(self):
        self.assertEqual(
            parse_ask("route from Bike Town to Lagos")["profile"],
            "car")
        self.assertEqual(
            parse_ask("route from Walk Street to Lagos")["profile"],
            "car")
        by_bike = parse_ask("route from Lagos to Ibadan by bike")
        self.assertEqual(by_bike["profile"], "bike")
        self.assertEqual(by_bike["destination"], "Ibadan")
        self.assertEqual(
            parse_ask("walking route from Lagos to Ibadan")
            ["profile"], "foot")
        self.assertEqual(
            parse_ask("route from Lagos to Ibadan on foot")
            ["profile"], "foot")

    def test_compound_synonyms_partial_named(self):
        def no_synonyms(url, timeout_s=25, post_data=None):
            if "/synonyms" in url:
                raise OSError("synonyms rung down")
            return fake_fetch(url, timeout_s, post_data)
        out = route_place_chem(action="compound", query="caffeine",
                               fetch=no_synonyms, now=0.0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["synonyms"], [])
        self.assertTrue(out["partial"])
        self.assertEqual(out["failed_rungs_named"], ["synonyms"])
        whole = call(action="compound", query="caffeine")
        self.assertFalse(whole["partial"])
        self.assertEqual(whole["failed_rungs_named"], [])


def _strict(out):
    # Strict JSON: NaN/Infinity must never reach output.
    return json.dumps(out, allow_nan=False)


def _geo_fetch(**over):
    row = {"display_name": "Lagos, Nigeria", "lat": "6.5244",
           "lon": "3.3792", "category": "place", "type": "city",
           "importance": 0.7, "osm_type": "node", "osm_id": 123,
           "boundingbox": ["6.3", "6.7", "3.2", "3.5"],
           "address": {"city": "Lagos"}}
    row.update(over)

    def fetch(url, timeout_s=25, post_data=None):
        if "/search" in url:
            return [row]
        return fake_fetch(url, timeout_s, post_data)
    return fetch


def _route_payload():
    return {"code": "Ok",
            "routes": [{"distance": 1000.0, "duration": 120.0,
                        "legs": [{"distance": 1000.0,
                                  "duration": 120.0,
                                  "summary": "A1",
                                  "steps": [
                                      {"name": "Road",
                                       "distance": 1000.0,
                                       "duration": 120.0,
                                       "maneuver": {
                                           "type": "depart",
                                           "modifier": "straight",
                                           "location": [3.3, 6.5]}}]}]}],
            "waypoints": [
                {"location": [3.3, 6.5], "name": "A1",
                 "distance": 5.0},
                {"location": [3.9, 7.3], "name": "",
                 "distance": 6.0}]}


class TestReBreakerSeeds(unittest.TestCase):
    """Re-Breaker PR74: every-rung validation, partial naming,
    type guards. Each probe must refuse/name, never dress ok."""

    def assertRungRefused(self, out, rung):
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error_kind"], "rung_failed", out)
        self.assertIn(rung, out["error"], out)
        _strict(out)

    def test_geocode_bad_coords_importance_refused(self):
        bad = ([{"lat": v} for v in
                ("nan", "inf", "-inf", "999", 999, None, True,
                 float("nan"), float("inf"))]
               + [{"lon": v} for v in
                  ("nan", "inf", "999", -999, None)]
               + [{"importance": v} for v in
                  (float("nan"), float("inf"), 999, -1, "0.7")])
        for over in bad:
            with self.subTest(over=over):
                out = route_place_chem(
                    action="geocode", query="Lagos",
                    fetch=_geo_fetch(**over), now=0.0)
                self.assertRungRefused(out, "geocode rung shape")
        good = call(action="geocode", query="Lagos")
        self.assertTrue(good["ok"])
        _strict(good)

    def test_brief_bad_geocode_names_failed_rung(self):
        for fetch in (_geo_fetch(lat="999"), _geo_fetch(lat="nan")):
            out = route_place_chem(action="brief", query="Lagos",
                                   fetch=fetch, now=0.0)
            self.assertFalse(out["ok"], out)
            self.assertEqual(out["error_kind"], "rung_failed")
            self.assertEqual(out["failed_rungs_named"], ["geocode"])
            self.assertTrue(out["partial"])
            self.assertIn("geocode", out["error"])
            _strict(out)

        def empty(url, timeout_s=25, post_data=None):
            return []
        out = route_place_chem(action="brief", query="Nowhere",
                               fetch=empty, now=0.0)
        self.assertFalse(out["ok"])
        self.assertEqual(out["failed_rungs_named"], ["geocode"])

    def test_reverse_bad_shape_refused(self):
        base = {"display_name": "Igbobi, Lagos", "lat": "6.52",
                "lon": "3.38", "importance": 0.5,
                "address": {"city": "Lagos"}}
        for over in ({"lat": "999"}, {"lon": "nan"},
                     {"importance": float("inf")},
                     {"address": {"x": float("nan")}},
                     {"display_name": 123}):
            with self.subTest(over=over):
                data = {**base, **over}
                out = route_place_chem(
                    action="reverse", latitude=6.52, longitude=3.38,
                    fetch=lambda *a, **k: data, now=0.0)
                self.assertRungRefused(out, "reverse rung shape")

    def test_nearest_bad_location_distance_refused(self):
        variants = [
            {"name": "A1", "distance": 5.0},  # missing location
            {"location": "3.3,6.5", "distance": 5.0},
            {"location": [float("nan"), 6.5], "distance": 5.0},
            {"location": [float("inf"), 6.5], "distance": 5.0},
            {"location": [999, 6.5], "distance": 5.0},
            {"location": [3.3, 999], "distance": 5.0},
            {"location": ["3.3", "6.5"], "distance": 5.0},
            {"location": [3.3, 6.5], "distance": float("inf")},
            {"location": [3.3, 6.5], "distance": "11"},
            {"location": [3.3, 6.5], "distance": float("nan")},
            {"location": [3.3, 6.5]},  # missing distance
        ]
        for waypoint in variants:
            with self.subTest(waypoint=waypoint):
                payload = {"code": "Ok", "waypoints": [waypoint]}
                out = route_place_chem(
                    action="nearest", latitude=6.5, longitude=3.3,
                    fetch=lambda *a, **k: payload, now=0.0)
                self.assertRungRefused(out, "nearest rung shape")

    def test_route_bad_steps_waypoints_refused(self):
        def mutate(fn):
            payload = _route_payload()
            fn(payload)
            return payload

        leg = lambda p: p["routes"][0]["legs"][0]  # noqa: E731
        step = lambda p: leg(p)["steps"][0]  # noqa: E731
        variants = [
            mutate(lambda p: step(p).update(distance=float("inf"))),
            mutate(lambda p: step(p).update(duration=float("nan"))),
            mutate(lambda p: step(p).update(distance="500")),
            mutate(lambda p: step(p).pop("distance")),
            mutate(lambda p: leg(p).pop("steps")),
            mutate(lambda p: leg(p).update(steps=[])),
            mutate(lambda p: leg(p).update(steps="none")),
            mutate(lambda p: p.pop("waypoints")),
            mutate(lambda p: p.update(waypoints=[])),
            mutate(lambda p: p["waypoints"][0].pop("location")),
            mutate(lambda p: p["waypoints"][0].update(
                distance=float("inf"))),
            mutate(lambda p: p["waypoints"][0].update(
                distance="5")),
            mutate(lambda p: step(p).pop("maneuver")),
        ]
        for payload in variants:
            with self.subTest(payload=str(payload)[:80]):
                out = route_place_chem(
                    action="route", points="6.5,3.3;7.3,3.9",
                    fetch=lambda *a, **k: payload, now=0.0)
                self.assertRungRefused(out, "route rung shape")
        good = route_place_chem(
            action="route", points="6.5,3.3;7.3,3.9",
            fetch=lambda *a, **k: _route_payload(), now=0.0)
        self.assertTrue(good["ok"], good)
        _strict(good)

    def test_places_bad_coords_refused(self):
        def places_fetch(element):
            return lambda *a, **k: {"elements": [element]}

        base = {"type": "node", "id": 1, "lat": 6.53, "lon": 3.38,
                "tags": {"name": "Pharmacy"}}
        for over in ({"lat": 999}, {"lon": 999},
                     {"lat": float("nan")}, {"lon": float("inf")},
                     {"lat": "6.53"}, {"tags": "pharmacy"}):
            with self.subTest(over=over):
                out = route_place_chem(
                    action="places", category="pharmacy",
                    latitude=6.52, longitude=3.38,
                    fetch=places_fetch({**base, **over}), now=0.0)
                self.assertRungRefused(out, "places rung shape")
        for payload in ({}, {"elements": "none"}, {"elements": [42]}):
            out = route_place_chem(
                action="places", category="pharmacy",
                latitude=6.52, longitude=3.38,
                fetch=lambda *a, **k: payload, now=0.0)
            self.assertRungRefused(out, "places rung shape")

    def test_compound_formula_bad_molecular_weight_refused(self):
        def compound_fetch(weight):
            def fetch(url, timeout_s=25, post_data=None):
                if "/synonyms" in url:
                    return fake_fetch(url, timeout_s, post_data)
                return {"PropertyTable": {"Properties": [
                    {"CID": 2519, "MolecularFormula": "C8H10N4O2",
                     "MolecularWeight": weight,
                     "IUPACName": "caffeine", "XLogP": -0.1}]}}
            return fetch

        for weight in (float("inf"), float("nan"), "inf", "nan",
                       -5, 0, None, "heavy"):
            with self.subTest(weight=weight):
                out = route_place_chem(
                    action="compound", query="caffeine",
                    fetch=compound_fetch(weight), now=0.0)
                self.assertRungRefused(out, "compound rung shape")
                self.assertIn("molecular_weight", out["error"])

        def formula_fetch(url, timeout_s=25, post_data=None):
            return {"PropertyTable": {"Properties": [
                {"CID": 5793, "MolecularFormula": "C6H12O6",
                 "MolecularWeight": float("inf"),
                 "IUPACName": "glucose"}]}}
        out = route_place_chem(action="formula", formula="C6H12O6",
                               fetch=formula_fetch, now=0.0)
        self.assertRungRefused(out, "formula rung shape")

    def test_formula_search_limit_cap_enforced_on_rows(self):
        props = [{"CID": 100 + i, "MolecularFormula": "C6H12O6",
                  "MolecularWeight": "180.16",
                  "IUPACName": f"isomer-{i}"} for i in range(5)]

        def fetch(url, timeout_s=25, post_data=None):
            return {"PropertyTable": {"Properties": props}}
        out = route_place_chem(action="formula", formula="C6H12O6",
                               limit=2, fetch=fetch, now=0.0)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count"], 2)
        self.assertEqual(len(out["results"]), 2)
        self.assertTrue(out["truncated_named"])
        _strict(out)

    def test_matrix_distances_null_counts_unreachable(self):
        def matrix_fetch(durations, distances):
            return lambda *a, **k: {
                "code": "Ok", "durations": durations,
                "distances": distances}

        cases = [
            # distances-only null still names the pair unreachable
            ([[0, 10.0]], [[0, None]], 1),
            # both null on the same pair counts once
            ([[0, None]], [[0, None]], 1),
            # nulls on different pairs count each pair
            ([[None, 10.0]], [[0, None]], 2),
            ([[0, 10.0]], [[0, 20.0]], 0),
        ]
        for durations, distances, expected in cases:
            with self.subTest(durations=durations,
                              distances=distances):
                out = route_place_chem(
                    action="matrix", origins="6.5,3.3",
                    destinations="6.5,3.3;7.3,3.9",
                    fetch=matrix_fetch(durations, distances),
                    now=0.0)
                self.assertTrue(out["ok"], out)
                self.assertEqual(out["unreachable_pairs_named"],
                                 expected)

    def test_compound_empty_information_partial_named(self):
        def fetch(url, timeout_s=25, post_data=None):
            if "/synonyms" in url:
                return {"InformationList": {"Information": []}}
            return fake_fetch(url, timeout_s, post_data)
        out = route_place_chem(action="compound", query="caffeine",
                               fetch=fetch, now=0.0)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["synonyms"], [])
        self.assertTrue(out["partial"])
        self.assertEqual(out["failed_rungs_named"], ["synonyms"])
        _strict(out)

    def test_compound_no_cid_never_fetches_none_partial(self):
        for cid_over in ({}, {"CID": None}, {"CID": "2519"},
                         {"CID": 0}):
            with self.subTest(cid_over=cid_over):
                urls = []

                def fetch(url, timeout_s=25, post_data=None):
                    urls.append(url)
                    row = {"MolecularFormula": "C8H10N4O2",
                           "MolecularWeight": "194.19",
                           "IUPACName": "caffeine"}
                    row.update(cid_over)
                    return {"PropertyTable": {"Properties": [row]}}
                out = route_place_chem(
                    action="compound", query="caffeine",
                    fetch=fetch, now=0.0)
                self.assertTrue(out["ok"], out)
                self.assertIsNone(out["cid"])
                self.assertTrue(out["partial"], out)
                self.assertIn("synonyms", out["failed_rungs_named"])
                self.assertFalse(
                    any("cid/None" in u or "/synonyms" in u
                        for u in urls), urls)
                _strict(out)

    def test_non_string_fields_bad_input_not_rung_failed(self):
        cases = [
            {"action": 123}, {"action": None}, {"action": ["route"]},
            {"action": "route", "points": "6.5,3.3;7.3,3.9",
             "profile": 123},
            {"action": "nearest", "latitude": 6.5, "longitude": 3.3,
             "profile": None},
            {"action": "matrix", "origins": "6.5,3.3",
             "destinations": "7.3,3.9", "profile": ["car"]},
            {"action": "places", "category": 123,
             "latitude": 6.5, "longitude": 3.3},
            {"action": "brief", "query": "Lagos", "category": None},
            {"action": "brief", "query": "Lagos", "profile": 42},
            {"action": "convert", "value": 5, "from_unit": 123,
             "to_unit": "km"},
            {"action": "convert", "value": 5, "from_unit": "miles",
             "to_unit": None},
            {"action": "geocode", "query": 123},
            {"action": "ask", "text": 123},
        ]
        for kw in cases:
            with self.subTest(kw=kw):
                out = call(**kw)  # must not raise
                self.assertFalse(out["ok"], out)
                self.assertEqual(out["error_kind"], "bad_input", out)
                _strict(out)
        self.assertFalse(parse_ask(123)["ok"])
        self.assertEqual(parse_ask(123)["error_kind"], "bad_input")

    def test_huge_int_convert_and_point_bad_input(self):
        for value in (10 ** 400, 10 ** 5000, -(10 ** 400)):
            out = call(action="convert", value=value,
                       from_unit="km", to_unit="m")
            self.assertFalse(out["ok"], out)
            self.assertEqual(out["error_kind"], "bad_input", out)
            self.assertLess(len(out["error"]), 200)
        out = call(action="reverse", latitude=10 ** 400,
                   longitude=0)
        self.assertEqual(out["error_kind"], "bad_input")

    def test_bracket_mismatch_and_space_padding_cap(self):
        for formula in ("H2]", "Ca(OH]2", "{H2)", "H2O)"):
            with self.subTest(formula=formula):
                out = parse_formula(formula)
                self.assertFalse(out["ok"], out)
        self.assertIn("bracket type mismatch",
                      parse_formula("(H2]")["error"])
        self.assertIn("bracket type mismatch",
                      parse_formula("Ca(OH]2")["error"])
        self.assertEqual(parse_formula("[Ca(OH)2]"),
                         {"Ca": 1, "O": 2, "H": 2})
        # Space padding cannot bypass the 200-char cap.
        self.assertFalse(parse_formula("H2O" + " " * 300)["ok"])
        self.assertFalse(
            parse_formula("H" + " " * 250 + "2O")["ok"])
        self.assertEqual(parse_formula("H2 O"), {"H": 2, "O": 1})

    def test_ask_by_bike_on_foot_phrases(self):
        by_bike = parse_ask("route By Bike from Lagos to Ibadan")
        self.assertEqual(by_bike["profile"], "bike")
        self.assertEqual(by_bike["origin"], "Lagos")
        self.assertEqual(by_bike["destination"], "Ibadan")
        on_foot = parse_ask("route On Foot from Lagos to Ibadan")
        self.assertEqual(on_foot["profile"], "foot")
        self.assertEqual(on_foot["origin"], "Lagos")
        leading = parse_ask("By Bike, route from Lagos to Ibadan")
        self.assertEqual(leading["profile"], "bike")
        self.assertEqual(leading["origin"], "Lagos")
        # Control: place names still do not set the mode.
        self.assertEqual(
            parse_ask("route from Bike Town to Lagos")["profile"],
            "car")

    def test_ask_convert_scientific_notation(self):
        parsed = parse_ask("convert 1e5 km to m")
        self.assertEqual(parsed["value"], 100000.0)
        out = call(action="ask", text="convert 1e5 km to m")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["result"], 100000000.0)
        self.assertFalse(parse_ask("convert 1e999 km to m")["ok"])

    def test_controls_still_hold_strict_json(self):
        route = call(action="route",
                     points="6.5244,3.3792;7.3775,3.9470")
        self.assertTrue(route["ok"], route)
        self.assertEqual(route["distance_m"], 130890.8)
        acid = call(action="molar_mass", formula="H2SO4")
        self.assertAlmostEqual(acid["molar_mass_g_per_mol"],
                               98.072, places=3)
        for out in (route, acid, call(action="status"),
                    call(action="compound", query="caffeine"),
                    call(action="brief", query="Lagos",
                         category="pharmacy")):
            self.assertTrue(out["ok"], out)
            _strict(out)


if __name__ == "__main__":
    unittest.main()
