"""places local gazetteer rung: fixture gazetteer, no network,
no packs on disk except the empty-shelf default-construction
case."""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.tools import places as places_module
from nomorals.tools.places import format_places_query, places_query


def cand(name, kind, lat, lon, matched_as="exact",
         distance_km=None, pack_id="lagos"):
    return SimpleNamespace(
        name=name, kind=kind, lat=lat, lon=lon,
        matched_as=matched_as, distance_km=distance_km,
        pack_id=pack_id)


class FakeGazetteer:
    """search/reverse over canned candidates, shelf recorded."""

    def __init__(self, by_query=None, reverse_rows=(), fail=None):
        self.by_query = by_query or {}
        self.reverse_rows = list(reverse_rows)
        self.fail = fail
        self.calls = []

    def search(self, query, *, limit=8, packs=None):
        self.calls.append(("search", query, limit, packs))
        if self.fail:
            raise RuntimeError(self.fail)
        rows = self.by_query.get(query, ())
        return SimpleNamespace(candidates=tuple(rows[:limit]))

    def reverse(self, lat, lon, *, limit=8, packs=None):
        self.calls.append(("reverse", lat, lon, limit, packs))
        if self.fail:
            raise RuntimeError(self.fail)
        return SimpleNamespace(
            candidates=tuple(self.reverse_rows[:limit]))


class FakeProvider:
    name = "nominatim"

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.calls = []

    def search(self, text, *, limit=8):
        self.calls.append((text, limit))
        return tuple(self.rows[:limit])


LEKKI = cand("Lekki", "suburb", 6.45, 3.47)
LAGOS = cand("Lagos", "city", 6.52, 3.38)


class PlacesGazetteerTests(unittest.TestCase):
    def test_category_near_answers_offline_policy_off(self):
        gaz = FakeGazetteer(
            by_query={"Lekki": [LEKKI]},
            reverse_rows=[
                cand("Suya Spot", "restaurant", 6.451, 3.471,
                     distance_km=0.2),
                cand("Bean Cafe", "cafe", 6.452, 3.472,
                     distance_km=0.4),
                cand("Far Grill", "restaurant", 6.9, 3.9,
                     distance_km=60.0),
                cand("Mama Put", "restaurant", 6.453, 3.473,
                     distance_km=0.6),
            ])
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("food", near="Lekki",
                               gazetteer=gaz)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["rung"], "local gazetteer")
        self.assertEqual(out["posture"], "local")
        self.assertEqual([r["name"] for r in out["rows"]],
                         ["Suya Spot", "Mama Put"])
        self.assertEqual(out["rows"][0]["distance_km"], 0.2)
        self.assertEqual(out["rows"][0]["pack_id"], "lagos")
        self.assertIsNone(out["rows"][0]["rating"])
        self.assertIn("within 25 km of Lekki", out["note"])
        text = format_places_query(out)
        self.assertIn("local gazetteer", text)
        self.assertIn("km away", text)

    def test_named_query_kind_and_anchor_scope(self):
        gaz = FakeGazetteer(by_query={
            "Eko": [
                cand("Eko Hotel", "hotel", 6.43, 3.42,
                     matched_as="prefix"),
                cand("Eko Hotel Abuja", "hotel", 9.06, 7.49,
                     matched_as="prefix"),
                cand("Eko Restaurant", "restaurant", 6.44, 3.43,
                     matched_as="prefix"),
            ],
            "Lagos": [LAGOS],
        })
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("search", category="hotel",
                               query="Eko", near="Lagos",
                               gazetteer=gaz)
        self.assertTrue(out["ok"], out)
        self.assertEqual([r["name"] for r in out["rows"]],
                         ["Eko Hotel"])
        self.assertIn("distance_km", out["rows"][0])

    def test_named_query_no_near_no_category(self):
        gaz = FakeGazetteer(by_query={
            "Ilawe": [cand("Ilawe", "town", 7.62, 5.22)]})
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("place", query="Ilawe",
                               gazetteer=gaz)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["rows"][0]["kind"], "town")

    def test_local_miss_policy_off_names_both_states(self):
        gaz = FakeGazetteer(by_query={"Lekki": [LEKKI]},
                            reverse_rows=[])
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("food", near="Lekki",
                               gazetteer=gaz)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_configured")
        self.assertIn("NM_MAPS_GEOCODE_FEDERATION",
                      out["error"])
        self.assertIn("no indexed food POIs", out["error"])

    def test_unresolved_near_is_local_miss_not_wrong_scope(self):
        gaz = FakeGazetteer(by_query={
            "Eko": [cand("Eko Hotel", "hotel", 6.43, 3.42,
                         matched_as="prefix")]})
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("search", category="hotel",
                               query="Eko", near="Nowhere",
                               gazetteer=gaz)
        self.assertFalse(out["ok"])
        self.assertIn("not in the local Atlas index",
                      out["error"])

    def test_substring_anchor_does_not_scope(self):
        gaz = FakeGazetteer(by_query={
            "Lek": [cand("Lekki", "suburb", 6.45, 3.47,
                         matched_as="substring")]})
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("food", near="Lek",
                               gazetteer=gaz)
        self.assertFalse(out["ok"])
        self.assertEqual(
            [c for c in gaz.calls if c[0] == "reverse"], [])

    def test_local_miss_falls_through_to_federation(self):
        gaz = FakeGazetteer(by_query={"Lekki": [LEKKI]},
                            reverse_rows=[])
        fake = FakeProvider([{"name": "Live Spot", "lat": 6.45,
                              "lon": 3.47, "kind": "poi"}])
        env = {"NM_MAPS_GEOCODE_FEDERATION": "1"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(
                    places_module, "_default_provider",
                    return_value=fake):
            out = places_query("food", near="Lekki",
                               gazetteer=gaz)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["rung"], "nominatim")
        self.assertEqual(out["posture"], "federated")
        self.assertIn("no indexed food POIs", out["note"])
        self.assertEqual(fake.calls[0][0],
                         "restaurant in Lekki")

    def test_injected_provider_skips_local_rung(self):
        gaz = FakeGazetteer(by_query={"Lekki": [LEKKI]})
        fake = FakeProvider([{"name": "Live Spot", "lat": 6.45,
                              "lon": 3.47, "kind": "poi"}])
        out = places_query("food", near="Lekki", provider=fake,
                           gazetteer=gaz)
        self.assertTrue(out["ok"], out)
        self.assertEqual(gaz.calls, [])

    def test_gazetteer_failure_named_not_fatal(self):
        gaz = FakeGazetteer(fail="index locked")
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("food", near="Lekki",
                               gazetteer=gaz)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_configured")
        self.assertIn("local gazetteer unavailable",
                      out["error"])
        self.assertIn("index locked", out["error"])

    def test_garbage_and_booking_refuse_before_gazetteer(self):
        gaz = FakeGazetteer(by_query={"Lekki": [LEKKI]})
        out = places_query("food", near="Lekki", limit=True,
                           gazetteer=gaz)
        self.assertEqual(out["error_kind"], "bad_input")
        out = places_query("book", near="Lekki", gazetteer=gaz)
        self.assertEqual(out["error_kind"], "spend_gate")
        self.assertEqual(gaz.calls, [])

    def test_status_touches_no_gazetteer(self):
        gaz = FakeGazetteer()
        with mock.patch.dict(os.environ, {}, clear=True):
            out = places_query("status", gazetteer=gaz)
        self.assertTrue(out["ok"])
        self.assertIn("local_gazetteer", out)
        self.assertEqual(gaz.calls, [])
        self.assertIn("local Atlas gazetteer first",
                      format_places_query(out))

    def test_empty_shelf_default_construction_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"NM_MAPS_PACKS_DIR":
                   os.path.join(tmp, "packs")}
            with mock.patch.dict(os.environ, env, clear=True):
                out = places_query("food", near="Lekki")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_configured")
        self.assertIn("no map packs installed", out["error"])
        self.assertIn("NM_MAPS_GEOCODE_FEDERATION",
                      out["error"])


if __name__ == "__main__":
    unittest.main()
