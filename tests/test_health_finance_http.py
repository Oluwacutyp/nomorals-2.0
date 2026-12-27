"""6b health/finance HTTP doors: read-only composition + wiring.

Fixture/stub only -- no store, no network. Writes refuse by
name before any organ is touched (including digest, which
publishes, and balances, which snapshots); garbage refuses
bad_input; handlers delegate to the composition and map its
error kinds onto honest HTTP statuses.
"""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.api.devon_endpoints import (
    ROUTE_DOCS, ROUTES, DevonEndpoints, HttpError)
from nomorals.tools import personal_query as pq


def _service():
    return object.__new__(DevonEndpoints)


def _request(query=None):
    return SimpleNamespace(query=query or {})


def _payload(result):
    status, _ctype, raw = result
    return status, json.loads(raw)


class CompositionTests(unittest.TestCase):
    def test_health_read_delegates_parsed(self):
        seen = []

        def fake(action, **kw):
            seen.append((action, kw))
            return {"ok": True, "text": "summary"}

        with mock.patch.object(pq, "_health_action",
                               lambda: fake):
            out = pq.health_query("summary", days="14",
                                  limit=5)
        self.assertTrue(out["ok"])
        self.assertEqual(seen, [("summary",
                                 {"text": "", "days": 14,
                                  "limit": 5})])

    def test_health_writes_and_garbage_refuse_untouched(self):
        def boom():
            raise AssertionError("organ touched")

        with mock.patch.object(pq, "_health_action", boom):
            for action in ("log", "meal", "form", "route"):
                out = pq.health_query(action, text="x")
                self.assertEqual(out["error_kind"],
                                 "write_gate", action)
            for kw in ({"action": "dance"},
                       {"action": "summary", "days": True},
                       {"action": "summary", "days": -1},
                       {"action": "summary", "days": "1.5"},
                       {"action": "search"},
                       {"action": "status", "path": "/x"},
                       {"action": "status", "bogus": 1}):
                out = pq.health_query(**kw)
                self.assertEqual(out["error_kind"],
                                 "bad_input", kw)

    def test_finance_read_delegates_to_registered_tool(self):
        seen = []

        def fake_summary(context=None, **kw):
            seen.append(kw)
            return {"ok": True, "period": kw["period"]}

        with mock.patch.object(
                pq, "_finance_tools",
                lambda: {"finance_summary": fake_summary}):
            out = pq.personal_finance_query(
                "summary", period="week", category="food")
        self.assertTrue(out["ok"])
        self.assertEqual(seen, [{"period": "week",
                                 "category": "food"}])

    def test_finance_writes_refuse_untouched(self):
        def boom():
            raise AssertionError("store touched")

        with mock.patch.object(pq, "_finance_tools", boom):
            for action in ("log", "set", "import", "cancel",
                           "digest", "balances", "check"):
                out = pq.personal_finance_query(action)
                self.assertEqual(out["error_kind"],
                                 "write_gate", action)
            for action in ("send", "trade", "unlock", "issue"):
                out = pq.personal_finance_query(action)
                self.assertEqual(out["error_kind"],
                                 "spend_gate", action)
            for kw in ({"action": "dance"},
                       {"action": "insights", "days": 0},
                       {"action": "insights", "days": True},
                       {"action": "search"},
                       {"action": "mandate"},
                       {"action": "status", "amount": "5k"}):
                out = pq.personal_finance_query(**kw)
                self.assertEqual(out["error_kind"],
                                 "bad_input", kw)


class WiringTests(unittest.TestCase):
    def test_routes_and_docs_read_only(self):
        for path, name in (
                ("/v1/devon/personal-health", "devon_personal_health"),
                ("/v1/devon/personal-finance",
                 "devon_personal_finance")):
            self.assertIn(("GET", path, name), ROUTES)
            self.assertIn(f"GET {path}", ROUTE_DOCS)
            self.assertNotIn(("POST", path, name), ROUTES)

    def test_bare_is_status_and_q_implies_search(self):
        seen = []

        def fake(action=None, **kw):
            seen.append((action, kw))
            return {"ok": True, "action": action}

        with mock.patch(
                "nomorals.tools.personal_query.health_query",
                fake):
            _payload(_service().h_devon_personal_health(_request()))
            _payload(_service().h_devon_personal_health(
                _request({"q": "sleep", "days": "7"})))
        self.assertEqual(seen, [
            ("status", {}),
            ("search", {"days": 7, "text": "sleep"}),
        ])

    def test_garbage_parameters_refuse_400(self):
        for query in ({"bogus": "1"},
                      {"query": "a", "q": "b"},
                      {"action": "insights", "days": "1.5"},
                      {"action": "search", "limit": "true"}):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_personal_finance(
                    _request(query))
            self.assertEqual(caught.exception.status, 400,
                             query)
            self.assertEqual(caught.exception.code,
                             "bad_input")

    def test_write_maps_403_and_failure_502(self):
        def gated(action=None, **kw):
            return {"ok": False, "error_kind": "spend_gate",
                    "error": "send is not a read"}

        with mock.patch(
                "nomorals.tools.personal_query"
                ".personal_finance_query", gated):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_personal_finance(
                    _request({"action": "send"}))
        self.assertEqual(caught.exception.status, 403)
        self.assertEqual(caught.exception.code, "spend_gate")

        def down(action=None, **kw):
            return {"ok": False,
                    "error_kind": "provider_unavailable",
                    "error": "health organ failed: down"}

        with mock.patch(
                "nomorals.tools.personal_query.health_query",
                down):
            with self.assertRaises(HttpError) as caught:
                _service().h_devon_personal_health(
                    _request({"action": "status"}))
        self.assertEqual(caught.exception.status, 502)


if __name__ == "__main__":
    unittest.main()
