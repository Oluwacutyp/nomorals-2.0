"""Places slice 2: GET /v1/devon/places door over places_query.

Fixture/stub only — no network. The handler must delegate to the
slice-1 composition (identical answers by construction), refuse
garbage parameters by name, and map the composition's error kinds
onto honest HTTP statuses (spend gate 403, policy-off 503, provider
down 502, bad input 400).
"""

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.api.devon_endpoints import (
    ROUTE_DOCS, ROUTES, DevonEndpoints, HttpError)


def _service():
    return object.__new__(DevonEndpoints)


def _request(query=None):
    return SimpleNamespace(query=query or {})


def _payload(result):
    status, _ctype, raw = result
    return status, json.loads(raw)


class PlacesWiringTests(unittest.TestCase):
    def test_route_and_doc_registered(self):
        self.assertIn(("GET", "/v1/devon/places", "devon_places"),
                      ROUTES)
        self.assertIn("GET /v1/devon/places", ROUTE_DOCS)
        # Read-only door: no POST route rides along.
        self.assertNotIn(("POST", "/v1/devon/places",
                          "devon_places"), ROUTES)

    def test_bare_request_is_status(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            status, data = _payload(
                _service().h_devon_places(_request()))
        self.assertEqual(status, 200)
        self.assertEqual(data["action"], "status")
        self.assertIn("hotel", data["categories"])
        self.assertFalse(data["federation_permitted"])

    def test_search_delegates_with_parsed_paging(self):
        seen = {}

        def fake_query(**kw):
            seen.update(kw)
            return {"ok": True, "action": kw["action"],
                    "rows": [], "count": 0}

        with mock.patch("nomorals.tools.places.places_query",
                        fake_query):
            status, data = _payload(_service().h_devon_places(
                _request({"category": "hotel", "near": "Lagos",
                          "q": "Eko", "limit": "5",
                          "offset": "10"})))
        self.assertEqual(status, 200)
        self.assertEqual(seen, {"action": "search", "query": "Eko",
                                "category": "hotel",
                                "near": "Lagos", "limit": 5,
                                "offset": 10})

    def test_garbage_parameters_refuse_400(self):
        for query in ({"bogus": "1"},
                      {"query": "a", "q": "b"},
                      {"action": "food", "near": "Lekki",
                       "limit": "1.5"},
                      {"action": "food", "near": "Lekki",
                       "limit": "true"},
                      {"action": "food", "near": "Lekki",
                       "limit": "0"},
                      {"action": "food", "near": "Lekki",
                       "offset": "-1"},
                      {"action": "dance", "near": "Lekki"}):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_places(_request(query))
            self.assertEqual(caught.exception.status, 400, query)
            self.assertEqual(caught.exception.code, "bad_input")

    def test_booking_is_spend_gated_403(self):
        with self.assertRaises(HttpError) as caught:
            _service().h_devon_places(
                _request({"action": "book", "near": "Lagos"}))
        self.assertEqual(caught.exception.status, 403)
        self.assertEqual(caught.exception.code, "spend_gate")

    def test_policy_off_is_503_not_fake_rows(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_places(_request(
                    {"action": "food", "near": "Lekki"}))
        self.assertEqual(caught.exception.status, 503)
        self.assertEqual(caught.exception.code, "not_configured")
        self.assertIn("NM_MAPS_GEOCODE_FEDERATION",
                      caught.exception.message)

    def test_provider_down_maps_502(self):
        def fake_query(**kw):
            return {"ok": False, "error_kind":
                    "provider_unavailable",
                    "error": "place provider unavailable: down"}

        with mock.patch("nomorals.tools.places.places_query",
                        fake_query):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_places(_request(
                    {"action": "food", "near": "Lekki"}))
        self.assertEqual(caught.exception.status, 502)
        self.assertEqual(caught.exception.code,
                         "provider_unavailable")


if __name__ == "__main__":
    unittest.main()
