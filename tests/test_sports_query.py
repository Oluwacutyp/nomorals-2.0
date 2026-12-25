"""Wave-90 sports parity composition: sports_query paging/status/home.

Fixture fetchers only — no network. Pins validated paging over a
full-board fetch (pages never repeat/skip, total/has_more honest),
no-network status, home live-now composition with rung states
verbatim, and bad shapes as named bad_input.
"""

from __future__ import annotations

import unittest

from nomorals.tools import sports
from tests.test_sports import _board, _event


def _fetch_board(events):
    def fetch(url):
        return _board(events)
    return fetch


class SportsQueryTests(unittest.TestCase):
    def test_paging_pages_never_repeat(self):
        events = [_event("in", home=f"H{i}", away=f"A{i}")
                  for i in range(5)]
        fetch = _fetch_board(events)
        p1 = sports.sports_query("live", league="premier-league",
                                 limit=2, offset=0, fetcher=fetch)
        p2 = sports.sports_query("live", league="premier-league",
                                 limit=2, offset=2, fetcher=fetch)
        p3 = sports.sports_query("live", league="premier-league",
                                 limit=2, offset=4, fetcher=fetch)
        names = [m["name"] for p in (p1, p2, p3)
                 for m in p["matches"]]
        self.assertEqual(len(names), 5)
        self.assertEqual(len(set(names)), 5)
        self.assertEqual((p1["count"], p1["total"], p1["has_more"]),
                         (2, 5, True))
        self.assertEqual((p3["count"], p3["has_more"]), (1, False))
        self.assertIn("ESPN", p1["source"])

    def test_status_no_network(self):
        def fetch(url):
            raise AssertionError("status must not fetch")
        out = sports.sports_query("status", fetcher=fetch)
        self.assertTrue(out["ok"])
        self.assertIn("home", out["actions"])
        self.assertIn("premier-league", out["football_leagues"])
        self.assertIn("ipl", out["cricket_series"])

    def test_home_live_now_and_counts(self):
        events = [_event("in"), _event("pre"), _event("post"),
                  _event("in", home="Liverpool", away="City")]
        out = sports.sports_query("home", limit=1,
                                  fetcher=_fetch_board(events))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["live_count"], 2)
        self.assertEqual(out["state_counts"],
                         {"pre": 1, "in": 2, "post": 1})
        self.assertEqual((out["count"], out["total"],
                          out["has_more"]), (1, 2, True))
        self.assertTrue(all(m["live"] for m in out["matches"]))

    def test_home_empty_live_said_plainly(self):
        out = sports.sports_query(
            "home", fetcher=_fetch_board([_event("pre")]))
        self.assertTrue(out["ok"])
        self.assertEqual(out["live_count"], 0)
        self.assertIn("No football live", out["text"])

    def test_bad_shapes_named(self):
        for kwargs in ({"limit": 0}, {"offset": -1},
                       {"limit": "x"}, {"offset": True}):
            out = sports.sports_query("live", **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input")
        out = sports.sports_query("bogus")
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("home", out["error"])

    def test_aliases_and_team_paging(self):
        payload = {"teams": [
            {"idTeam": str(i), "strTeam": f"Team{i}",
             "strSport": "Soccer", "strLeague": "EPL",
             "strCountry": "England", "strStadium": "S",
             "intFormedYear": "1900"} for i in range(3)]}
        out = sports.sports_query("search", query="Team", limit=2,
                                  offset=2,
                                  fetcher=lambda url: payload)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["action"], "team")
        self.assertEqual((out["count"], out["total"]), (1, 3))

    def test_format_more_and_error(self):
        self.assertIn("more available", sports.format_sports_query(
            {"ok": True, "text": "x", "has_more": True}))
        self.assertIn("bogus", sports.format_sports_query(
            {"ok": False, "error": "bogus action"}))


if __name__ == "__main__":
    unittest.main()
