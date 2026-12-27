"""Sports organ tests (Wave-1 sports parity: cricket + football).

Fixture fetchers only — no network. Pins the honesty contract:
state/clock are the rung's own (scheduled never dressed as
live), empty boards said plainly, league slugs validated to a
single path segment, provenance + freshness on every result,
schema truth at registration.
"""

from __future__ import annotations

import inspect
import unittest

from nomorals.tools import sports


def _event(state="in", home="Arsenal", away="Chelsea",
           home_score="2", away_score="1"):
    return {
        "id": "704843",
        "name": f"{home} vs {away}",
        "date": "2026-12-25T17:30:00Z",
        "competitions": [{
            "venue": {"fullName": "Emirates Stadium"},
            "status": {"displayClock": "67'",
                       "type": {"state": state,
                                "description": "In Progress"
                                if state == "in" else state,
                                "shortDetail": "67'"
                                if state == "in" else ""}},
            "competitors": [
                {"homeAway": "home", "score": home_score,
                 "winner": state == "post",
                 "team": {"displayName": home,
                          "shortDisplayName": home[:3].upper()}},
                {"homeAway": "away", "score": away_score,
                 "winner": False,
                 "team": {"displayName": away,
                          "shortDisplayName": away[:3].upper()}},
            ],
        }],
    }


def _board(events, slug="eng.1", name="English Premier League"):
    return {"leagues": [{"name": name, "slug": slug,
                         "id": slug}],
            "events": events}


class ScoreboardTests(unittest.TestCase):
    def test_live_match_state_clock_provenance(self):
        seen = []

        def fetch(url):
            seen.append(url)
            return _board([_event("in"), _event("pre")])

        out = sports.sports("live", league="premier-league",
                            fetcher=fetch)
        self.assertTrue(out["ok"])
        self.assertIn("soccer/eng.1/scoreboard", seen[0])
        self.assertEqual(out["count"], 1)
        self.assertTrue(out["matches"][0]["live"])
        self.assertEqual(out["matches"][0]["clock"], "67'")
        self.assertEqual(out["matches"][0]["competitors"][0]
                         ["score"], "2")
        self.assertIn("ESPN", out["source"])
        self.assertIn("undocumented", out["source"])
        self.assertTrue(out["retrieved_at"])
        self.assertIn("can lag", out["freshness"])

    def test_scheduled_never_dressed_as_live(self):
        out = sports.sports(
            "scoreboard", league="la-liga",
            fetcher=lambda url: _board([_event("pre")],
                                       slug="esp.1",
                                       name="Spanish LALIGA"))
        self.assertTrue(out["ok"])
        self.assertFalse(out["matches"][0]["live"])
        self.assertEqual(out["live_count"], 0)

    def test_empty_board_said_plainly(self):
        out = sports.sports("live", league="serie-a",
                            fetcher=lambda url: _board(
                                [_event("post")], slug="ita.1",
                                name="Serie A"))
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 0)
        self.assertIn("no live matches", out["text"])

    def test_placeholder_event_not_counted_as_match(self):
        # Live ESPN cricket shape off-season: events=[{}].
        out = sports.sports(
            "scoreboard", sport="cricket", league="ipl",
            fetcher=lambda url: _board([{}], slug="8048",
                                       name="Indian Premier League"))
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 0)
        self.assertEqual(out["board_total"], 0)
        self.assertEqual(out["matches"], [])
        self.assertIn("no scoreboard matches", out["text"])

    def test_placeholder_competitor_not_counted_as_match(self):
        # Striker Breaker 8107910942 variants: empty competitor
        # identity / whitespace-only name is still a placeholder.
        for event in (
                {"competitions": [{"competitors": [{}]}]},
                {"competitions": [{"competitors": [{"team": {}}]}]},
                {"name": "  ", "competitions": [
                    {"competitors": [{"team": {"name": " "}}]}]}):
            out = sports.sports(
                "scoreboard", sport="cricket", league="ipl",
                fetcher=lambda url, e=event: _board(
                    [e], slug="8048", name="Indian Premier League"))
            self.assertTrue(out["ok"], event)
            self.assertEqual(out["count"], 0, event)
            self.assertEqual(out["board_total"], 0, event)
            self.assertEqual(out["matches"], [], event)

    def test_cricket_series_id_and_linescores(self):
        seen = []
        event = _event("in", "Mumbai Indians", "Chennai Super Kings",
                       "186/4", "120/2")
        event["competitions"][0]["competitors"][0]["linescores"] = [
            {"displayValue": "186/4 (20 ov)"}]

        def fetch(url):
            seen.append(url)
            return _board([event], slug="8048", name="IPL")

        out = sports.sports("live", sport="cricket", league="ipl",
                            fetcher=fetch)
        self.assertTrue(out["ok"])
        self.assertIn("cricket/8048/scoreboard", seen[0])
        self.assertEqual(out["matches"][0]["competitors"][0]
                         ["linescores"], ["186/4 (20 ov)"])

    def test_bad_league_date_sport_named_no_url_escape(self):
        for kwargs in ({"league": "../admin"},
                       {"league": "eng.1/scoreboard"},
                       {"date": "25-12-2026"},
                       {"sport": "golf"}):
            out = sports.sports("scoreboard", fetcher=lambda u: {},
                                **kwargs)
            self.assertFalse(out["ok"], kwargs)
            self.assertEqual(out["error_kind"], "bad_input", kwargs)

    def test_rung_failure_and_shape_change_named(self):
        def boom(url):
            raise OSError("down")

        out = sports.sports("scoreboard", fetcher=boom)
        self.assertEqual(out["error_kind"], "rung_failed")
        out = sports.sports("scoreboard",
                            fetcher=lambda url: {"nope": 1})
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("shape changed", out["error"])

    def test_date_passed_through(self):
        seen = []
        sports.sports("results", date="2026-12-24",
                      fetcher=lambda url: seen.append(url)
                      or _board([]))
        self.assertIn("dates=20261224", seen[0])


class StandingsTests(unittest.TestCase):
    def _payload(self):
        return {"children": [{
            "name": "Premier League",
            "standings": {"entries": [{
                "team": {"displayName": "Arsenal"},
                "stats": [
                    {"name": "rank", "displayValue": "1"},
                    {"name": "gamesPlayed", "displayValue": "18"},
                    {"name": "wins", "displayValue": "13"},
                    {"name": "ties", "displayValue": "3"},
                    {"name": "losses", "displayValue": "2"},
                    {"name": "points", "displayValue": "42"},
                    {"name": "pointDifferential",
                     "displayValue": "+25"},
                ]}]}}]}

    def test_football_table_flattened(self):
        seen = []
        out = sports.sports(
            "table", league="premier-league",
            fetcher=lambda url: seen.append(url) or self._payload())
        self.assertTrue(out["ok"])
        self.assertIn("/apis/v2/sports/soccer/eng.1/standings",
                      seen[0])
        row = out["table"][0]
        self.assertEqual((row["team"], row["points"],
                          row["goal_difference"]),
                         ("Arsenal", "42", "+25"))

    def test_cricket_no_table_said_plainly(self):
        out = sports.sports("standings", sport="cricket",
                            league="bbl",
                            fetcher=lambda url: _board(
                                [], slug="8044", name="BBL"))
        self.assertTrue(out["ok"])
        self.assertEqual(out["table"], [])
        self.assertIn("no standings table", out["text"])


class TeamSearchTests(unittest.TestCase):
    def test_team_identity_with_lag_honesty(self):
        out = sports.sports(
            "team", query="Arsenal",
            fetcher=lambda url: {"teams": [{
                "idTeam": "133604", "strTeam": "Arsenal",
                "strSport": "Soccer",
                "strLeague": "English Premier League",
                "strCountry": "England",
                "strStadium": "Emirates Stadium",
                "intFormedYear": "1886"}]})
        self.assertTrue(out["ok"])
        self.assertEqual(out["teams"][0]["stadium"],
                         "Emirates Stadium")
        self.assertIn("can lag", out["freshness"])
        self.assertIn("TheSportsDB", out["source"])

    def test_no_team_and_missing_query(self):
        out = sports.sports("team", query="zzzz",
                            fetcher=lambda url: {"teams": None})
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 0)
        self.assertEqual(sports.sports("team")["error_kind"],
                         "bad_input")

    def test_leagues_listing_and_unknown_action(self):
        out = sports.sports("leagues")
        self.assertIn("premier-league", out["football_leagues"])
        self.assertIn("ipl", out["cricket_series"])
        self.assertEqual(sports.sports("odds")["error_kind"],
                         "bad_input")


class BreakerRegressionTests(unittest.TestCase):
    def test_league_identity_mismatch_refused(self):
        out = sports.sports(
            "scoreboard", league="premier-league",
            fetcher=lambda url: _board([_event("in")],
                                       slug="esp.1",
                                       name="Spanish LALIGA"))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("identity mismatch", out["error"])

    def test_standings_dedupes_root_and_child(self):
        entry = {"team": {"id": "359", "displayName": "Arsenal"},
                 "stats": [{"name": "rank", "displayValue": "1"},
                           {"name": "points",
                            "displayValue": "42"}]}
        payload = {"standings": {"entries": [entry]},
                   "children": [{"name": "Premier League",
                                 "standings": {"entries": [entry]}}]}
        out = sports.sports("table", league="premier-league",
                            fetcher=lambda url: payload)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["table"][0]["group"],
                         "Premier League")

    def test_team_dict_shape_is_rung_failed(self):
        out = sports.sports(
            "team", query="Arsenal",
            fetcher=lambda url: {"teams": {"strTeam": "Arsenal"}})
        self.assertEqual(out["error_kind"], "rung_failed")

    def test_strict_date_shape(self):
        out = sports.sports("scoreboard", date="2026-2-3",
                            fetcher=lambda url: _board([]))
        self.assertEqual(out["error_kind"], "bad_input")

    def test_postponed_not_live(self):
        event = _event("in")
        event["competitions"][0]["status"]["type"]["description"] \
            = "Postponed"
        out = sports.sports("scoreboard", league="premier-league",
                            fetcher=lambda url: _board([event]))
        self.assertFalse(out["matches"][0]["live"])
        self.assertEqual(out["live_count"], 0)

    def test_leagues_action_has_provenance(self):
        out = sports.sports("leagues")
        self.assertTrue(out["source"])
        self.assertTrue(out["retrieved_at"])



class RegistrationTests(unittest.TestCase):
    def test_schema_truth_declared_params_match_handler(self):
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured[name] = kwargs

                def deco(fn):
                    captured[name]["handler"] = fn
                    return fn
                return deco

        sports.register(FakeRegistry())
        self.assertEqual(sorted(captured), ["sports"])
        spec = captured["sports"]
        self.assertEqual(set(spec["parameters"]),
                         set(inspect.signature(
                             spec["handler"]).parameters))
        self.assertIs(spec["needs_brain"], False)
        self.assertTrue(spec["read_only"])
        self.assertIs(spec["annotations"]["idempotent"], True)


if __name__ == "__main__":
    unittest.main()
