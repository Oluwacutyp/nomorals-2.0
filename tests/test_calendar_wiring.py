"""Calendar slice 2: GET /v1/devon/calendar over calendar_query.

Fixture/stub only — no network, no vault. The handler must
delegate to the slice-1 composition (identical answers by
construction), refuse garbage parameters by name, and map the
composition's error kinds onto honest HTTP statuses (write gate
403, not-connected 503, provider down 502, bad input 400).
"""

import json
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


class CalendarWiringTests(unittest.TestCase):
    def test_route_and_doc_registered(self):
        self.assertIn(("GET", "/v1/devon/calendar",
                       "devon_calendar"), ROUTES)
        self.assertIn("GET /v1/devon/calendar", ROUTE_DOCS)
        # Read-only door: no POST route rides along.
        self.assertNotIn(("POST", "/v1/devon/calendar",
                          "devon_calendar"), ROUTES)

    def test_bare_request_is_status_names_stacks(self):
        status, data = _payload(
            _service().h_devon_calendar(_request()))
        self.assertEqual(status, 200)
        self.assertEqual(data["action"], "status")
        ids = [s["id"] for s in data["stacks"]]
        self.assertIn("gcalendar", ids)
        self.assertIn("household.shared_calendar", ids)
        self.assertIn("/v1/devon/calendar", data["doors"])

    def test_implied_actions_delegate_parsed(self):
        seen = []

        def fake_query(action=None, **kw):
            seen.append((action, kw))
            return {"ok": True, "action": action, "rows": []}

        with mock.patch(
                "nomorals.tools.calendar_query.calendar_query",
                fake_query):
            _payload(_service().h_devon_calendar(_request(
                {"q": "Dentist", "days": "14", "limit": "5",
                 "offset": "10"})))
            _payload(_service().h_devon_calendar(_request(
                {"event_id": "e1"})))
            _payload(_service().h_devon_calendar(_request(
                {"days": "3"})))
        self.assertEqual(seen, [
            ("search", {"days": 14, "limit": 5, "offset": 10,
                        "query": "Dentist"}),
            ("get", {"event_id": "e1"}),
            ("agenda", {"days": 3}),
        ])

    def test_garbage_parameters_refuse_400(self):
        for query in ({"bogus": "1"},
                      {"query": "a", "q": "b"},
                      {"action": "agenda", "days": "1.5"},
                      {"action": "agenda", "days": "true"},
                      {"action": "agenda", "days": "0"},
                      {"action": "agenda", "days": "32"},
                      {"action": "agenda", "limit": "0"},
                      {"action": "agenda", "offset": "-1"},
                      {"action": "status", "days": "3"},
                      {"action": "search"},
                      {"action": "dance"}):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_calendar(_request(query))
            self.assertEqual(caught.exception.status, 400, query)
            self.assertEqual(caught.exception.code, "bad_input")

    def test_write_is_write_gated_403(self):
        for action in ("add", "create_event", "delete_event"):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_calendar(
                    _request({"action": action}))
            self.assertEqual(caught.exception.status, 403)
            self.assertEqual(caught.exception.code, "write_gate")

    def test_not_connected_is_503_not_fake_rows(self):
        def fake_query(action=None, **kw):
            return {"ok": False, "error_kind": "not_configured",
                    "error": "calendar not configured: vault "
                             "locked"}

        with mock.patch(
                "nomorals.tools.calendar_query.calendar_query",
                fake_query):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_calendar(_request(
                    {"action": "agenda"}))
        self.assertEqual(caught.exception.status, 503)
        self.assertEqual(caught.exception.code,
                         "not_configured")

    def test_provider_down_maps_502(self):
        def fake_query(action=None, **kw):
            return {"ok": False,
                    "error_kind": "provider_unavailable",
                    "error": "calendar provider failed: down"}

        with mock.patch(
                "nomorals.tools.calendar_query.calendar_query",
                fake_query):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_calendar(_request(
                    {"action": "agenda"}))
        self.assertEqual(caught.exception.status, 502)
        self.assertEqual(caught.exception.code,
                         "provider_unavailable")


if __name__ == "__main__":
    unittest.main()
