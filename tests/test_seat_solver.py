import unittest

from nomorals.agents.seat_solver import (
    plan_steal, solve_review_seats, steal_candidates)

NOW = 10_000.0


def member(mid, **kw):
    base = {"id": mid, "presence": "available", "last_seen_s": NOW - 10,
            "load": 0, "capacity": 3, "departments": ["agents"],
            "capabilities": ["seam_review", "surface_review", "breaker"]}
    base.update(kw)
    return base


WORK = {"id": "pr-1", "author": "ana", "department": "agents",
        "seat_requirements": {"seam": ["seam_review"],
                              "surface": ["surface_review"],
                              "breaker": ["breaker"]}}


class SolveSeats(unittest.TestCase):
    def test_staffed_distinct_author_excluded(self):
        r = solve_review_seats(
            WORK, [member("ana"), member("bo"), member("cy"),
                   member("di")], now_s=NOW)
        self.assertEqual(r["verdict"], "staffed")
        holders = [a["member"] for a in r["assignments"].values()]
        self.assertEqual(len(set(holders)), 3)
        self.assertNotIn("ana", holders)
        self.assertTrue(any(e["member"] == "ana"
                            and "author" in e["reasons"]
                            for e in r["exclusions"]))

    def test_small_team_never_silent_double_seat(self):
        # Seed fault rotation misses: one non-author, three seats.
        r = solve_review_seats(WORK, [member("ana"), member("bo")],
                               now_s=NOW)
        self.assertEqual(r["verdict"], "partially_staffed")
        self.assertEqual(len(r["assignments"]), 1)
        self.assertEqual(len(r["unfilled"]), 2)
        self.assertTrue(any("double seat" in u for u in r["unblock"]))

    def test_double_seat_only_when_explicit_and_warned(self):
        r = solve_review_seats(WORK, [member("ana"), member("bo")],
                               now_s=NOW, allow_double_seat=True)
        self.assertEqual(r["verdict"], "staffed")
        self.assertTrue(r["warnings"])

    def test_stale_offline_unknown_presence_excluded_named(self):
        r = solve_review_seats(
            WORK,
            [member("ana"), member("bo", last_seen_s=NOW - 5000),
             member("cy", presence="offline"),
             member("di", presence="unknown")], now_s=NOW)
        self.assertEqual(r["verdict"], "unstaffable")
        reasons = {e["member"]: e["reasons"] for e in r["exclusions"]
                   if e["seat"] == "seam"}
        self.assertTrue(any(x.startswith("stale_presence")
                            for x in reasons["bo"]))
        self.assertIn("offline", reasons["cy"])
        self.assertIn("presence_unknown", reasons["di"])

    def test_at_capacity_and_missing_capability_excluded(self):
        r = solve_review_seats(
            WORK,
            [member("ana"), member("bo", load=3, capacity=3),
             member("cy", capabilities=[]), member("di"),
             member("el"), member("fi")], now_s=NOW)
        self.assertEqual(r["verdict"], "staffed")
        holders = {a["member"] for a in r["assignments"].values()}
        self.assertNotIn("bo", holders)
        self.assertNotIn("cy", holders)

    def test_coauthor_conflict_and_excluded_never_seated(self):
        work = dict(WORK, coauthors=["bo"], excluded=["cy"])
        r = solve_review_seats(
            work,
            [member("ana"), member("bo"), member("cy"),
             member("di", conflicts=["pr-1"]), member("el"),
             member("fi"), member("gi")], now_s=NOW)
        holders = {a["member"] for a in r["assignments"].values()}
        self.assertTrue(holders.isdisjoint({"ana", "bo", "cy", "di"}))
        self.assertEqual(r["verdict"], "staffed")

    def test_reliability_shrunk_and_deterministic(self):
        members = [member("ana"),
                   member("bo", reliability={"success": 1, "total": 1}),
                   member("cy", reliability={"success": 95, "total": 100}),
                   member("di"), member("el")]
        r1 = solve_review_seats(WORK, members, now_s=NOW, seats=("seam",))
        r2 = solve_review_seats(WORK, list(reversed(members)),
                                now_s=NOW, seats=("seam",))
        self.assertEqual(r1["assignments"], r2["assignments"])
        self.assertEqual(r1["assignments"]["seam"]["member"], "cy")

    def test_empty_roster_named_not_bare(self):
        r = solve_review_seats(WORK, [], now_s=NOW)
        self.assertEqual(r["verdict"], "unstaffable")
        self.assertTrue(r["unblock"])

    def test_garbage_refused(self):
        for work, members in [(None, []), (WORK, "nope"),
                              ({"id": "x"}, []),
                              (WORK, [member("bo"), member("bo")]),
                              (WORK, [member("bo", presence="sleepy")]),
                              (WORK, [member("bo", load=-1)])]:
            self.assertEqual(
                solve_review_seats(work, members, now_s=NOW)["verdict"],
                "bad_input")
        self.assertEqual(
            solve_review_seats(WORK, [], now_s="soon")["verdict"],
            "bad_input")


LANES = [
    {"id": "lane-expired", "owner": "ana", "state": "active",
     "expires_at_s": NOW - 60, "department": "agents"},
    {"id": "lane-blocked", "owner": "bo", "state": "blocked",
     "expires_at_s": NOW + 600, "department": "agents"},
    {"id": "lane-fresh", "owner": "cy", "state": "active",
     "expires_at_s": NOW + 600, "department": "agents"},
    {"id": "lane-open", "owner": None, "state": "unclaimed",
     "department": "agents"},
    {"id": "lane-noexpiry", "owner": "di", "state": "active",
     "department": "agents"},
]
ROSTER = [member("ana"), member("bo"), member("cy"), member("di"),
          member("el", load=3, capacity=3),
          member("fi", presence="offline")]


class Stealing(unittest.TestCase):
    def test_classification_named(self):
        r = steal_candidates(LANES, ROSTER, now_s=NOW)
        self.assertEqual([s["lane"] for s in r["stealable"]],
                         ["lane-expired"])
        self.assertEqual([c["lane"] for c in r["claimable"]],
                         ["lane-open"])
        held = {h["lane"]: h["reason"] for h in r["held"]}
        self.assertIn("successor", held["lane-blocked"])
        self.assertEqual(held["lane-fresh"], "active_and_fresh")
        self.assertIn("never_steal_blind", held["lane-noexpiry"])
        steal = r["stealable"][0]
        self.assertNotIn(steal["suggested_thief"], ("ana", "el", "fi"))

    def test_fenced_steal_authorized(self):
        r = plan_steal(LANES[0], "bo", ROSTER, now_s=NOW,
                       expected_owner="ana",
                       expected_expires_at_s=NOW - 60)
        self.assertEqual(r["verdict"], "steal_authorized")
        self.assertEqual(r["previous_owner"], "ana")

    def test_steal_refused_when_claim_moved(self):
        # Owner heartbeated: expiry moved since observation.
        lane = dict(LANES[0], expires_at_s=NOW + 900)
        r = plan_steal(lane, "bo", ROSTER, now_s=NOW,
                       expected_owner="ana",
                       expected_expires_at_s=NOW - 60)
        self.assertEqual(r["verdict"], "steal_refused")
        self.assertIn("stale_claim", r["reason"])
        r = plan_steal(LANES[0], "bo", ROSTER, now_s=NOW,
                       expected_owner="someone-else",
                       expected_expires_at_s=NOW - 60)
        self.assertIn("stale_claim", r["reason"])

    def test_steal_refused_unexpired_owner_thief_capacity(self):
        fresh = LANES[2]
        r = plan_steal(fresh, "bo", ROSTER, now_s=NOW,
                       expected_owner="cy",
                       expected_expires_at_s=NOW + 600)
        self.assertIn("claim_not_expired", r["reason"])
        r = plan_steal(LANES[0], "ana", ROSTER, now_s=NOW,
                       expected_owner="ana",
                       expected_expires_at_s=NOW - 60)
        self.assertIn("current_owner", r["reason"])
        r = plan_steal(LANES[0], "el", ROSTER, now_s=NOW,
                       expected_owner="ana",
                       expected_expires_at_s=NOW - 60)
        self.assertIn("at_capacity", r["reason"])
        r = plan_steal(LANES[0], "fi", ROSTER, now_s=NOW,
                       expected_owner="ana",
                       expected_expires_at_s=NOW - 60)
        self.assertIn("not_present", r["reason"])

    def test_steal_garbage_refused(self):
        self.assertEqual(
            steal_candidates("nope", ROSTER, now_s=NOW)["verdict"],
            "bad_input")
        self.assertEqual(
            plan_steal(None, "bo", ROSTER, now_s=NOW,
                       expected_owner="ana",
                       expected_expires_at_s=1)["verdict"], "bad_input")


if __name__ == "__main__":
    unittest.main()
