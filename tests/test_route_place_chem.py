"""Route/places/chemistry organ: injected rungs, local tables.

No test touches the network; live shapes were probed against
Nominatim, Overpass, OSRM/FOSSGIS and PubChem before writing.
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


if __name__ == "__main__":
    unittest.main()
